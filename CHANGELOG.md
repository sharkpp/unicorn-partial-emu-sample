# Changelog

## 0.1.0 - 2026-12-20

- Initial release.
- Self-made arm64 sample library (`native/sample.c`) cross-compiled with
  clang, no NDK required.
- Minimal ELF loader with dynamic relocation support
  (RELATIVE / GLOB_DAT / JUMP_SLOT / ABS64).
- Python-implemented import stubs (malloc/calloc/free, memcpy/memmove/
  memset/memcmp, strlen/strcmp, sysconf, pthread mutex no-ops, ...).
- AAPCS64 function calls by symbol name, with instruction-count limit.
- Demo runner with result verification and a unittest suite (6 tests).
- Documentation in Japanese (`README.md`, `docs/how-it-works.md`) and a
  short English summary (`README.en.md`).
