#!/usr/bin/env python3
"""Tests for scripts/update-release-body.py."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update-release-body.py"
SPEC = importlib.util.spec_from_file_location("update_release_body", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

SOURCE_BLOCKS = """\
asset=proot-x86_64-static
repo=https://github.com/proot-me/proot
ref=v5.5.0
commit=25dc6a3134891f98a79f57ce1c2c1b23ff15cad1
compiler=Ubuntu clang version 23.1.8
talloc=2.6.0

asset=proot-aarch64-static
repo=https://github.com/proot-me/proot
ref=v5.5.0
commit=25dc6a3134891f98a79f57ce1c2c1b23ff15cad1
compiler=Ubuntu clang version 23.1.8
talloc=2.6.0

asset=proot-riscv64-static
repo=https://github.com/Jer6y/proot
ref=43b61ac308b41442cacd5eb045f0a06b47317e0d
commit=43b61ac308b41442cacd5eb045f0a06b47317e0d
compiler=Ubuntu clang version 21.1.6
talloc=2.6.0
patches=riscv64-tracee-mem-include.patch
"""


class ReleaseBodyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.entries = MODULE.parse_sources(SOURCE_BLOCKS)
        self.block = MODULE.render_section(self.entries)

    def test_table_lists_assets_sources_and_commits(self) -> None:
        self.assertIn("| `proot-x86_64-static` |", self.block)
        self.assertIn("| `proot-aarch64-static` |", self.block)
        self.assertIn("| `proot-riscv64-static` |", self.block)
        self.assertIn(
            "[proot-me/proot](https://github.com/proot-me/proot) | `v5.5.0`",
            self.block,
        )
        self.assertIn(
            "[Jer6y/proot](https://github.com/Jer6y/proot)", self.block
        )
        self.assertIn(
            "https://github.com/Jer6y/proot/commit/"
            "43b61ac308b41442cacd5eb045f0a06b47317e0d",
            self.block,
        )
        self.assertIn("PR #375", self.block)
        self.assertIn(
            "applies `riscv64-tracee-mem-include.patch`", self.block
        )
        self.assertTrue(self.block.startswith(MODULE.START_MARKER))
        self.assertTrue(self.block.endswith(MODULE.END_MARKER))

    def test_empty_body(self) -> None:
        result = MODULE.update_body("", self.entries)
        self.assertEqual(result, self.block + "\n")

    def test_whitespace_body(self) -> None:
        result = MODULE.update_body("\n", self.entries)
        self.assertEqual(result, self.block + "\n")

    def test_appends_to_user_notes_without_changing_them(self) -> None:
        notes = "## Changes\n\n- fixed a thing\n"
        result = MODULE.update_body(notes, self.entries)
        self.assertTrue(result.startswith(notes + "\n" + MODULE.START_MARKER))
        self.assertTrue(result.endswith(MODULE.END_MARKER + "\n"))

    def test_appends_to_notes_without_trailing_newline(self) -> None:
        notes = "## Changes\n\n- fixed a thing"
        result = MODULE.update_body(notes, self.entries)
        self.assertEqual(result, notes + "\n\n" + self.block + "\n")

    def test_replaces_existing_block_preserving_surroundings(self) -> None:
        body = (
            "Intro notes\n\n"
            + MODULE.START_MARKER
            + "\nold content\n"
            + MODULE.END_MARKER
            + "\n\nFooter notes\n"
        )
        result = MODULE.update_body(body, self.entries)
        self.assertEqual(
            result,
            "Intro notes\n\n" + self.block + "\n\nFooter notes\n",
        )

    def test_rerun_is_idempotent(self) -> None:
        first = MODULE.update_body("User notes.\n", self.entries)
        second = MODULE.update_body(first, self.entries)
        self.assertEqual(first, second)

    def test_rejects_partial_markers(self) -> None:
        with self.assertRaises(ValueError):
            MODULE.update_body(
                "notes\n" + MODULE.START_MARKER + "\n", self.entries
            )
        with self.assertRaises(ValueError):
            MODULE.update_body(
                "notes\n" + MODULE.END_MARKER + "\n", self.entries
            )
        with self.assertRaises(ValueError):
            MODULE.update_body(
                MODULE.END_MARKER + "\n" + MODULE.START_MARKER, self.entries
            )

    def test_rejects_duplicate_markers(self) -> None:
        block_twice = self.block + "\n\n" + self.block
        with self.assertRaises(ValueError):
            MODULE.update_body(block_twice, self.entries)

    def test_rejects_bad_sources(self) -> None:
        with self.assertRaises(ValueError):
            MODULE.parse_sources("")
        with self.assertRaises(ValueError):
            MODULE.parse_sources("asset=proot-x86_64-static\n")
        with self.assertRaises(ValueError):
            MODULE.parse_sources(SOURCE_BLOCKS + "\nasset=other\nrepo=x\nref=y\ncommit=abc\n")

    def test_cli_file_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sources = tmp_path / "SOURCES"
            body = tmp_path / "body.md"
            output = tmp_path / "out.md"
            sources.write_text(SOURCE_BLOCKS, encoding="utf-8")
            body.write_text("Existing notes.\n", encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--sources",
                    str(sources),
                    "--body",
                    str(body),
                    "--output",
                    str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.stderr, "")
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                "Existing notes.\n\n" + self.block + "\n",
            )

    def test_cli_stdin_and_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sources = tmp_path / "SOURCES"
            output = tmp_path / "out.md"
            sources.write_text(SOURCE_BLOCKS, encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--sources",
                    str(sources),
                    "--output",
                    str(output),
                ],
                input="",
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.stderr, "")
            self.assertEqual(
                output.read_text(encoding="utf-8"), self.block + "\n"
            )

            bad = tmp_path / "BAD"
            bad.write_text("bad\n", encoding="utf-8")
            failed = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--sources",
                    str(bad),
                    "--output",
                    str(output),
                ],
                input="",
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("error:", failed.stderr)


if __name__ == "__main__":
    unittest.main()
