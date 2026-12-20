# Unicorn partial-emulation sample

A minimal, self-contained proof of concept for calling selected functions
from an arm64 shared library (`.so`) on Linux — including x86_64 hosts —
by CPU-emulating only those functions with
[Unicorn Engine](https://www.unicorn-engine.org/). No Android framework,
no bionic, no kernel, no NDK.

It contains:

- `native/sample.c` — a small arm64 library written for this sample,
  cross-compiled with clang (`aarch64-linux-android21`, `-nostdlib`).
  It imports `malloc`/`memcpy`/`strlen`/`free`, has a relocated global
  pointer into `.rodata`, and keeps state in `.bss`.
- `emu/partial_emu.py` — a minimal ELF loader (PT_LOAD mapping plus
  RELATIVE/GLOB_DAT/JUMP_SLOT/ABS64 relocations), Python-implemented
  import stubs, and AAPCS64 calls by symbol name (no hard-coded offsets).
- `emu/run_sample.py` — a demo that verifies every result against a
  Python reference implementation.
- `tests/` — a unittest suite (6 tests).

## Quick start

```sh
./build.sh
python3 -m venv .venv
.venv/bin/pip install --index-url https://pypi.flatt.tech/simple/ -r requirements.txt
.venv/bin/python3 -m emu.run_sample --trace-imports
.venv/bin/python3 -m unittest discover -s tests
```

PyPI installs are routed through Takumi Guard; drop the `--index-url`
(and the index block in `pyproject.toml`) to use public PyPI directly.

## Limitations

Integer/pointer arguments only (no FP/vector registers), no threads,
file I/O, syscalls, or JNI unless you add stubs for them, and
`.init_array` constructors are not run. This is a testing/analysis
technique for code you trust — not a security sandbox for untrusted
binaries. See `docs/how-it-works.md` (Japanese) for details.

## License

MIT. Dependencies are not bundled: Unicorn is GPLv2, pyelftools is
public domain.
