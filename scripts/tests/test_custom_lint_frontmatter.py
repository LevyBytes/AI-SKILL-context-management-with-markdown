#!/usr/bin/env python3
"""Tests for scripts/document_metadata/custom_lint_frontmatter.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("document_metadata/custom_lint_frontmatter.py")
BODY = "# Project features\n\nTruth stays here.\n"


def self_test(work: Path) -> int:
    work.mkdir(parents=True, exist_ok=True)

    class LintTests(unittest.TestCase):
        def test_lint_command(self) -> None:
            lint = Path(S.__file__).resolve()
            writer = lint.with_name("frontmatter.py")
            flags = [sys.executable, "-X", "utf8", "-I", "-B"]
            hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            with tempfile.TemporaryDirectory(prefix="lint-frontmatter-", dir=work, ignore_cleanup_errors=True) as folder:
                document = Path(folder) / "FEATURES.md"
                document.write_bytes(BODY.encode("utf-8"))
                command = [
                    *flags, str(writer), "--project-root", folder, "--document", document.name,
                    "--document-type", "features", "--description", "Open before reviewing features.",
                ]
                plan = subprocess.run(command, capture_output=True, text=True, creationflags=hidden)
                self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
                self.assertIn("PLAN", plan.stdout)
                self.assertEqual(document.read_bytes(), BODY.encode("utf-8"))
                applied = subprocess.run([*command, "--apply"], capture_output=True, text=True, creationflags=hidden)
                self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
                self.assertIn("UPDATED", applied.stdout)
                command = [*flags, str(lint), "--project-root", folder, document.name]
                passing = subprocess.run(command, capture_output=True, text=True, creationflags=hidden)
                self.assertEqual(passing.returncode, 0, passing.stdout + passing.stderr)
                document.write_text(BODY, encoding="utf-8", newline="\n")
                snapshot = document.read_bytes()
                failing = subprocess.run(command, capture_output=True, text=True, creationflags=hidden)
                self.assertEqual(failing.returncode, 1, failing.stdout + failing.stderr)
                self.assertIn("no frontmatter", failing.stdout)
                self.assertEqual(document.read_bytes(), snapshot)

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LintTests)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
