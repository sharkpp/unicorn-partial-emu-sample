"""Run the sample .so under partial emulation and verify the results.

Usage:
    ./build.sh
    python3 -m emu.run_sample [--so build/libsample.so] [--trace-imports]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from emu.partial_emu import PartialEmu

MAGIC = b"unicorn"


def fnv1a(data: bytes) -> int:
    hash_ = 2166136261
    for byte in data:
        hash_ = ((hash_ ^ byte) * 16777619) & 0xFFFF_FFFF
    return hash_


def expected_transform(data: bytes) -> bytes:
    xored = bytes(b ^ MAGIC[i % len(MAGIC)] for i, b in enumerate(data))
    return xored[::-1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--so", default="build/libsample.so")
    parser.add_argument("--trace-imports", action="store_true",
                        help="print each Python-implemented import stub call")
    args = parser.parse_args()

    if not Path(args.so).exists():
        print(f"{args.so} not found; run ./build.sh first", file=sys.stderr)
        return 1

    emu = PartialEmu(args.so, trace_imports=args.trace_imports)
    print(f"exports: {sorted(emu.exports)}")

    # 1. Pure integer function.
    result = PartialEmu.to_signed(emu.call("sample_add", 19, 23))
    print(f"sample_add(19, 23) = {result}")
    assert result == 42

    # 2. Buffer in, value out (FNV-1a checksum).
    payload = b"hello, partial emulation"
    addr = emu.write_scratch(payload)
    checksum = emu.call("sample_checksum", addr, len(payload)) & 0xFFFF_FFFF
    print(f"sample_checksum({payload!r}) = 0x{checksum:08x}")
    assert checksum == fnv1a(payload)

    # 3. Pointer return value: read a C string out of guest memory.
    magic_addr = emu.call("sample_magic")
    magic = emu.read_cstr(magic_addr)
    print(f"sample_magic() -> {magic!r} (guest addr 0x{magic_addr:x})")
    assert magic == MAGIC.decode()

    # 4. .bss state persists across calls in the same instance.
    counts = [emu.call("sample_bump_counter") for _ in range(3)]
    print(f"sample_bump_counter() x3 = {counts}")
    assert counts == [1, 2, 3]

    # 5. Function using malloc/memcpy/strlen/free import stubs.
    emu.reset_scratch()
    in_addr = emu.write_scratch(payload)
    out_addr = emu.write_scratch(b"\0" * len(payload))
    written = PartialEmu.to_signed(
        emu.call("sample_transform", in_addr, len(payload),
                 out_addr, len(payload)))
    transformed = emu.read_mem(out_addr, len(payload))
    print(f"sample_transform(...) wrote {written} bytes: {transformed.hex()}")
    print(f"import stubs called: {emu.import_calls}")
    assert written == len(payload)
    assert transformed == expected_transform(payload)
    assert {"malloc", "memcpy", "strlen", "free"} <= set(emu.import_calls)

    # 6. Error path: output capacity too small returns -1.
    emu.reset_scratch()
    in_addr = emu.write_scratch(payload)
    out_addr = emu.write_scratch(b"\0" * 4)
    rc = PartialEmu.to_signed(
        emu.call("sample_transform", in_addr, len(payload), out_addr, 4))
    print(f"sample_transform(cap=4) = {rc}")
    assert rc == -1

    print("PASS: all partial-emulation checks succeeded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
