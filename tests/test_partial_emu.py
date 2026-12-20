"""Tests for the partial-emulation sample.

Builds the .so with clang if build/libsample.so is missing.
Run from the project root:  python3 -m unittest discover -s tests
"""

import subprocess
import unittest
from pathlib import Path

from emu.partial_emu import PartialEmu
from emu.run_sample import expected_transform, fnv1a

ROOT = Path(__file__).resolve().parent.parent
SO = ROOT / "build" / "libsample.so"


def setUpModule() -> None:
    if not SO.exists():
        subprocess.run(["./build.sh"], cwd=ROOT, check=True)


class PartialEmuTest(unittest.TestCase):
    def setUp(self) -> None:
        self.emu = PartialEmu(SO)

    def test_add(self) -> None:
        self.assertEqual(
            PartialEmu.to_signed(self.emu.call("sample_add", -5, 5)), 0)

    def test_checksum(self) -> None:
        data = bytes(range(256))
        addr = self.emu.write_scratch(data)
        got = self.emu.call("sample_checksum", addr, len(data)) & 0xFFFF_FFFF
        self.assertEqual(got, fnv1a(data))

    def test_magic_pointer(self) -> None:
        self.assertEqual(self.emu.read_cstr(self.emu.call("sample_magic")),
                         "unicorn")

    def test_counter_state(self) -> None:
        self.assertEqual(
            [self.emu.call("sample_bump_counter") for _ in range(2)], [1, 2])

    def test_transform_uses_import_stubs(self) -> None:
        data = b"attack at dawn"
        in_addr = self.emu.write_scratch(data)
        out_addr = self.emu.write_scratch(b"\0" * len(data))
        rc = PartialEmu.to_signed(self.emu.call(
            "sample_transform", in_addr, len(data), out_addr, len(data)))
        self.assertEqual(rc, len(data))
        self.assertEqual(self.emu.read_mem(out_addr, len(data)),
                         expected_transform(data))
        self.assertTrue(
            {"malloc", "memcpy", "strlen", "free"}
            <= set(self.emu.import_calls))

    def test_unknown_symbol(self) -> None:
        with self.assertRaises(KeyError):
            self.emu.call("no_such_function")


if __name__ == "__main__":
    unittest.main()
