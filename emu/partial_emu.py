"""Minimal partial emulator for arm64 shared libraries.

Loads an AArch64 ELF shared object (.so) into Unicorn, applies its
dynamic relocations, supplies undefined symbols (libc imports such as
malloc/memcpy) as Python-implemented stubs, and calls exported
functions by name using the AAPCS64 calling convention.

This is function-level emulation: no Android framework, no bionic,
no kernel. It works for functions that are (mostly) pure computation
plus a small, stubbable set of imports.
"""

from __future__ import annotations

import io
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection
from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm64_const import (
    UC_ARM64_REG_LR,
    UC_ARM64_REG_PC,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_TPIDR_EL0,
    UC_ARM64_REG_X0,
)

# Guest memory map. Everything is page aligned and far apart so that
# a wild pointer lands in unmapped memory and faults loudly.
BASE = 0x1000_0000       # .so image
STUB_BASE = 0x2000_0000  # one slot per undefined symbol
HEAP_BASE = 0x3000_0000  # bump-allocator heap for malloc stubs
STACK_BASE = 0x4000_0000
SCRATCH_BASE = 0x5000_0000  # host<->guest data exchange
SENTINEL = 0x6000_0000      # LR points here; reaching it ends the call
TLS_BASE = 0x7000_0000      # TPIDR_EL0, for stack-canary style reads

HEAP_SIZE = 0x10_0000
STACK_SIZE = 0x10_0000
SCRATCH_SIZE = 0x10_0000
PAGE = 0x1000

# AArch64 relocation types we know how to apply.
R_AARCH64_NONE = 0
R_AARCH64_ABS64 = 257
R_AARCH64_GLOB_DAT = 1025
R_AARCH64_JUMP_SLOT = 1026
R_AARCH64_RELATIVE = 1027


def _align(value: int, alignment: int = PAGE) -> int:
    return (value + alignment - 1) & ~(alignment - 1)


class PartialEmu:
    """One loaded .so plus the stub environment it runs against."""

    def __init__(self, so_path: str | Path, *, trace_imports: bool = False):
        self.trace_imports = trace_imports
        self.import_calls: list[str] = []
        self._heap_ptr = HEAP_BASE
        self._scratch_ptr = SCRATCH_BASE
        self.exports: dict[str, int] = {}
        self._imports: dict[int, str] = {}  # stub address -> symbol name

        data = Path(so_path).read_bytes()
        elf = ELFFile(io.BytesIO(data))
        if elf["e_machine"] != "EM_AARCH64":
            raise ValueError(f"not an AArch64 ELF: e_machine={elf['e_machine']}")

        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self._map_image(elf)
        self._collect_symbols(elf)
        self._apply_relocations(elf)

        for base, size in (
            (HEAP_BASE, HEAP_SIZE),
            (STACK_BASE, STACK_SIZE),
            (SCRATCH_BASE, SCRATCH_SIZE),
            (SENTINEL, PAGE),
            (TLS_BASE, PAGE),
        ):
            self.uc.mem_map(base, size)
        # Some code reads the stack canary via TPIDR_EL0; give it a
        # mapped, zeroed page instead of faulting.
        self.uc.reg_write(UC_ARM64_REG_TPIDR_EL0, TLS_BASE)
        self.uc.hook_add(UC_HOOK_CODE, self._on_code)

    # -- loading ------------------------------------------------------

    def _map_image(self, elf: ELFFile) -> None:
        loads = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        if not loads:
            raise ValueError("no PT_LOAD segments")
        image_end = max(s["p_vaddr"] + s["p_memsz"] for s in loads)
        self.uc.mem_map(BASE, _align(image_end))
        for seg in loads:
            self.uc.mem_write(BASE + seg["p_vaddr"], seg.data())
            # p_memsz may exceed p_filesz (.bss); Unicorn memory starts
            # zeroed, so nothing more to do.

    def _collect_symbols(self, elf: ELFFile) -> None:
        dynsym = elf.get_section_by_name(".dynsym")
        if dynsym is None:
            raise ValueError("no .dynsym; is this a shared library?")
        stub = STUB_BASE
        for sym in dynsym.iter_symbols():
            if not sym.name:
                continue
            if sym["st_shndx"] != "SHN_UNDEF":
                self.exports[sym.name] = BASE + sym["st_value"]
            else:
                self._imports[stub] = sym.name
                stub += 16
        if self._imports:
            self.uc.mem_map(STUB_BASE, _align(stub - STUB_BASE))

    def _symbol_value(self, elf: ELFFile, symtab, index: int) -> int:
        sym = symtab.get_symbol(index)
        if sym["st_shndx"] != "SHN_UNDEF":
            return BASE + sym["st_value"]
        for addr, name in self._imports.items():
            if name == sym.name:
                return addr
        raise ValueError(f"undefined symbol not allocated a stub: {sym.name}")

    def _apply_relocations(self, elf: ELFFile) -> None:
        for section in elf.iter_sections():
            if not isinstance(section, RelocationSection):
                continue
            if not section.is_RELA():
                raise ValueError("only RELA relocations are supported")
            symtab = elf.get_section(section["sh_link"])
            for rel in section.iter_relocations():
                rtype = rel["r_info_type"]
                offset = BASE + rel["r_offset"]
                addend = rel["r_addend"]
                if rtype == R_AARCH64_NONE:
                    continue
                if rtype == R_AARCH64_RELATIVE:
                    value = BASE + addend
                elif rtype in (R_AARCH64_ABS64, R_AARCH64_GLOB_DAT,
                               R_AARCH64_JUMP_SLOT):
                    value = self._symbol_value(
                        elf, symtab, rel["r_info_sym"]) + addend
                else:
                    raise ValueError(
                        f"unsupported relocation type {rtype}; "
                        "extend PartialEmu._apply_relocations")
                self.uc.mem_write(offset, struct.pack("<Q", value & (1 << 64) - 1))

    # -- host <-> guest memory ----------------------------------------

    def write_scratch(self, data: bytes) -> int:
        """Copy bytes into guest scratch memory; returns the address."""
        addr = _align(self._scratch_ptr, 16)
        if addr + len(data) > SCRATCH_BASE + SCRATCH_SIZE:
            raise MemoryError("scratch area exhausted; call reset_scratch()")
        self.uc.mem_write(addr, data)
        self._scratch_ptr = addr + len(data)
        return addr

    def reset_scratch(self) -> None:
        self._scratch_ptr = SCRATCH_BASE

    def read_mem(self, addr: int, size: int) -> bytes:
        return bytes(self.uc.mem_read(addr, size))

    def read_cstr(self, addr: int, limit: int = 4096) -> str:
        raw = self.read_mem(addr, limit)
        return raw.split(b"\0", 1)[0].decode("utf-8", "replace")

    # -- calling -------------------------------------------------------

    def call(self, name: str, *args: int, max_instructions: int = 10_000_000) -> int:
        """Call an exported function with integer/pointer arguments.

        Returns the raw 64-bit x0. Use to_signed() if the C return
        type is signed. Float/vector arguments are not supported.
        """
        if name not in self.exports:
            raise KeyError(f"no exported symbol {name!r}; "
                           f"exports: {sorted(self.exports)}")
        if len(args) > 8:
            raise ValueError("AAPCS64 passes at most 8 integer args in x0-x7")
        self.uc.reg_write(UC_ARM64_REG_SP, STACK_BASE + STACK_SIZE - 16)
        self.uc.reg_write(UC_ARM64_REG_LR, SENTINEL)
        for i, arg in enumerate(args):
            self.uc.reg_write(UC_ARM64_REG_X0 + i, arg & (1 << 64) - 1)
        self.uc.emu_start(self.exports[name], SENTINEL,
                          count=max_instructions)
        if self.uc.reg_read(UC_ARM64_REG_PC) != SENTINEL:
            raise RuntimeError(
                f"{name} did not return within {max_instructions} instructions")
        return self.uc.reg_read(UC_ARM64_REG_X0)

    @staticmethod
    def to_signed(value: int, bits: int = 32) -> int:
        value &= (1 << bits) - 1
        return value - (1 << bits) if value >> (bits - 1) else value

    # -- import stubs ---------------------------------------------------

    def _on_code(self, uc: Uc, address: int, size: int, _data) -> None:
        name = self._imports.get(address)
        if name is None:
            return
        args = [uc.reg_read(UC_ARM64_REG_X0 + i) for i in range(4)]
        result = self._handle_import(name, args)
        uc.reg_write(UC_ARM64_REG_X0, result & (1 << 64) - 1)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_LR))

    def _alloc(self, size: int) -> int:
        addr = _align(self._heap_ptr, 16)
        if addr + size > HEAP_BASE + HEAP_SIZE:
            return 0  # malloc failure, as C code expects
        self._heap_ptr = addr + max(size, 1)
        return addr

    def _handle_import(self, name: str, args: list[int]) -> int:
        self.import_calls.append(name)
        if self.trace_imports:
            print(f"  [stub] {name}({', '.join(hex(a) for a in args)})")
        uc = self.uc
        if name == "malloc":
            return self._alloc(args[0])
        if name == "calloc":
            addr = self._alloc(args[0] * args[1])
            if addr:
                uc.mem_write(addr, b"\0" * (args[0] * args[1]))
            return addr
        if name in ("memcpy", "memmove", "__memcpy_chk"):
            uc.mem_write(args[0], bytes(uc.mem_read(args[1], args[2])))
            return args[0]
        if name in ("memset", "__memset_chk"):
            uc.mem_write(args[0], bytes([args[1] & 0xFF]) * args[2])
            return args[0]
        if name == "memcmp":
            left = bytes(uc.mem_read(args[0], args[2]))
            right = bytes(uc.mem_read(args[1], args[2]))
            return (left > right) - (left < right)
        if name == "strlen":
            return len(self.read_cstr(args[0]))
        if name == "strcmp":
            left, right = self.read_cstr(args[0]), self.read_cstr(args[1])
            return (left > right) - (left < right)
        if name == "sysconf":
            return PAGE
        if name in ("free", "pthread_mutex_lock", "pthread_mutex_unlock",
                    "mprotect", "__clear_cache"):
            return 0
        if name in ("abort", "__stack_chk_fail"):
            raise RuntimeError(f"guest called {name}()")
        raise RuntimeError(
            f"no stub for imported symbol {name!r}; "
            "add one in PartialEmu._handle_import")
