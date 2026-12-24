#!/usr/bin/env python3
"""Tests for scripts/document_metadata/frontmatter.py."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("document_metadata/frontmatter.py")


def self_test(work: Path) -> int:
    class FrontmatterTests(unittest.TestCase):
        stamp = "2020-02-29T12:34:56Z"
        body = "# Fixture\n\nThe example stays intact.\n"

        def test_description_boundary(self) -> None:
            valid = S.render(self.body, self.stamp, "features", "a" * 1023)
            self.assertEqual(len(S.check(valid)["description"]), 1023)
            with self.assertRaisesRegex(ValueError, "under 1024"):
                S.render(self.body, self.stamp, "features", "a" * 1024)
            with self.assertRaisesRegex(ValueError, "not empty"):
                S.render(self.body, self.stamp, "features", " ")

        def test_unicode_and_punctuation(self) -> None:
            description = 'Open before editing "caf\u00e9: settings" or reviewing #tags.'
            rendered = S.render(self.body, self.stamp, "features", description)
            self.assertEqual(S.check(rendered)["description"], description)
            self.assertTrue(rendered.endswith(self.body))

        def test_malformed(self) -> None:
            rendered = S.render(self.body, self.stamp, "features", "Open when reading the fixture.")
            for text, expected in (
                (self.body, "no frontmatter"), ("---\nDocument Type: router\n", "no closing"),
                (rendered.replace("description:", "Document Type: unused\ndescription:", 1), "repeats Document Type"),
                (rendered.replace(self.stamp, "2020-02-30T12:34:56Z"), "calendar timestamp"),
                (rendered.replace('"Open when reading the fixture."', "[not, a, string]"), "YAML string"),
            ):
                with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                    S.check(text)
            with self.assertRaisesRegex(ValueError, "Document Type must be 'router'"):
                S.check(rendered, "router")

        def test_all_documents(self) -> None:
            # A project with two stale headers, a document without one, and a linked skill folder outside it.
            folder = Path(tempfile.mkdtemp(prefix="frontmatter-all-", dir=work))
            project, skill = folder / "project", folder / "skill"
            managed = S.render(self.body, self.stamp, "features", "Open when reading the fixture.")
            for path, text in ((project / "stale.md", managed), (project / "sub" / "deep.md", managed),
                               (project / "plain.md", self.body), (skill / "SKILL.md", managed)):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(text.encode("utf-8"))
            link = project / "linked"
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(skill), str(link))
            else:
                link.symlink_to(skill, target_is_directory=True)
            with contextlib.redirect_stdout(io.StringIO()) as first:
                self.assertEqual(S.main(["--project-root", str(project), "--all", "--apply"]), 0)
            with contextlib.redirect_stdout(io.StringIO()) as second:
                self.assertEqual(S.main(["--project-root", str(project), "--all", "--apply"]), 0)
            for path in (project / "stale.md", project / "sub" / "deep.md"):
                self.assertEqual(S.check(path.read_text(encoding="utf-8"))["last_modified"],
                                 S.timestamp(path.stat().st_mtime_ns // 1_000_000_000))
            self.assertEqual((project / "plain.md").read_bytes(), self.body.encode("utf-8"))
            self.assertEqual((skill / "SKILL.md").read_bytes(), managed.encode("utf-8"))
            self.assertIn("UPDATED  sub/deep.md", first.getvalue())
            self.assertNotIn("linked", first.getvalue())
            self.assertIn("SUMMARY  documents=2 updated=2 refused=0", first.getvalue())
            self.assertNotIn("UPDATED", second.getvalue())
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                S.main(["--project-root", str(project), "--all", "--description", "Open when reading."])

        def test_keep_extra_fields_and_body(self) -> None:
            legacy = "---\n# Retain this comment\nauthor: Owner\ntags: [one]\n---\n\n" + self.body
            revised = S.render(legacy, self.stamp, "router", "Open before work.")
            self.assertIn("# Retain this comment\nauthor: Owner\ntags: [one]\n", revised)
            self.assertTrue(revised.endswith(self.body))
            self.assertEqual(S.parse(revised).body, self.body)
            self.assertEqual(S.render(revised, self.stamp), revised)

        def test_repair_single_line_fields(self) -> None:
            legacy = '---\n"Document Type": router\ndescription: \nlast_modified: [invalid]\n---\n\n' + self.body
            revised = S.render(legacy, self.stamp, description="Open before work.")
            self.assertEqual(S.check(revised, "router")["last_modified"], self.stamp)
            self.assertEqual(S.parse(revised).body, self.body)
            self.assertIn('"Document Type": router', revised)

        def test_apply_and_refresh(self) -> None:
            with tempfile.TemporaryDirectory(prefix="frontmatter-", dir=work, ignore_cleanup_errors=True) as folder:
                path = Path(folder) / "FEATURES.md"
                path.write_text(self.body, encoding="utf-8", newline="\n")
                old_ns = 1_580_000_000_125_000_000
                os.utime(path, ns=(old_ns, old_ns))
                old_ns = path.stat().st_mtime_ns
                self.assertTrue(S.update(path, "features", "Open before reading features.", apply=False))
                self.assertEqual(path.read_bytes(), self.body.encode("utf-8"))
                self.assertTrue(S.update(path, "features", "Open before reading features.", apply=True))
                self.assertEqual(path.stat().st_mtime_ns, old_ns)
                initial = S.check(path.read_text(encoding="utf-8"))
                self.assertEqual(initial["last_modified"], S.timestamp(old_ns // 1_000_000_000))
                self.assertFalse(S.update(path, None, None, apply=True))
                content = path.read_bytes() + b"\nAn authored edit.\n"
                path.write_bytes(content)
                new_ns = old_ns + 5_000_000_000
                os.utime(path, ns=(new_ns, new_ns))
                self.assertTrue(S.update(path, None, None, apply=True))
                self.assertEqual(path.stat().st_mtime_ns, new_ns)
                self.assertEqual(S.check(path.read_text(encoding="utf-8"))["last_modified"], S.timestamp(new_ns // 1_000_000_000))
                self.assertTrue(path.read_bytes().endswith(b"\nAn authored edit.\n"))

        def test_project_path(self) -> None:
            for relative in ("../outside.md", "docs/info.txt"):
                with self.subTest(path=relative), self.assertRaisesRegex(ValueError, "relative to --project-root"):
                    S.document_path(work, Path(relative))

    work.mkdir(parents=True, exist_ok=True)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FrontmatterTests)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
