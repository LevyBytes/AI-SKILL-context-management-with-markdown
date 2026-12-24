#!/usr/bin/env python3
"""Tests for scripts/context_management/custom_lint_universal.py."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("context_management/custom_lint_universal.py")


def fixture(base: Path) -> tuple[Path, Path, Callable[..., dict[str, Any]]]:
    home = base / "Example_HUB"
    docs = home / "context"
    docs.mkdir(parents=True)
    log = base / "session.jsonl"
    stamp = "2026-11-28T12:00:00.000Z"
    records = [{"type": "user", "timestamp": stamp, "message": {"role": "user", "content": f"Rule {n} applies."}}
               for n in range(200)]
    log.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8", newline="\n")
    day = S.tool.dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date().isoformat()

    def add(n: int, topic: str, subtopic: list[str]) -> dict[str, Any]:
        return S.tool.run({"action": "add", "strength": "SHOULD" if n % 7 == 0 else "MUST",
                         "type": S.tool.TYPES[n % len(S.tool.TYPES)], "tags": ["implementation"],
                         "date": day, "source": {"log": log.as_posix(), "line": n + 1, "words": f"Rule {n} applies."},
                         "topic": topic, "subtopic": subtopic, "lint": "none", "text": f"Rule {n} holds."}, home, docs)

    reply = S.tool.run({"action": "create"}, home, docs)
    if not reply["ok"]:
        raise AssertionError(reply)
    for n in range(140):
        reply = add(n, ["alpha", "beta"][n % 2], ["one", "two"][:1 + n % 2])
        if not reply["ok"]:
            raise AssertionError(reply)
    return home, docs, add


def run_lint(home: Path, docs: Path, verify: bool = False) -> tuple[int, list[str]]:
    lines: list[str] = []
    status = S.lint(home, docs, verify, lines.append)
    return status, lines


def edit(path: Path, old: str, new: str, count: int = 1) -> None:
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise AssertionError(f"{path.name}: {old!r} not found")
    path.write_bytes(text.replace(old, new, count).encode("utf-8"))


def typed(path: Path, kind: str | None = None) -> None:
    """Write a hand-made file holding only a Document Type, this tool's unless another is given."""
    path.write_bytes(f"---\n{S.tool.TYPE_FIELD}: {json.dumps(kind or S.tool.DOCUMENT_TYPE)}\n---\n\n# Notes\n".encode("utf-8"))


def self_test(work: Path) -> int:
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lint-universal-", dir=work, ignore_cleanup_errors=True) as folder:
        base = Path(os.path.realpath(folder))
        home, docs, _ = fixture(base)
        status, lines = run_lint(home, docs)
        if status != 0 or len(lines) != 1:
            raise AssertionError("a tree written by the tool must lint clean:\n" + "\n".join(lines))
        status, lines = run_lint(home, docs, verify=True)
        if status != 0:
            raise AssertionError("sources written by the tool must verify:\n" + "\n".join(lines))
        # A log rewritten since it was cited verifies from the project's copies folder, wherever the manifest puts it.
        live = base / "session.jsonl"
        kept = live.read_bytes()
        custom = home / "logs" / "copies"
        custom.mkdir(parents=True)
        (custom / live.name).write_bytes(kept)
        live.write_bytes(b'{"type": "summary"}\n' + kept)   # every cited line moves down one
        try:
            lines = []
            moved_status = S.lint(home, docs, True, lines.append)
            copied_status = S.lint(home, docs, True, lines.append, log_copies=custom)
            if moved_status != 1 or copied_status != 0:
                raise AssertionError(f"--log-copies must verify a rewritten log's citations ({moved_status}, "
                                     f"{copied_status}):\n" + "\n".join(lines[-5:]))
        finally:
            live.write_bytes(kept)
        # A folder with the home document's name is reported, and the other documents are still checked.
        home_doc = docs / S.tool.doc_name([])
        aside = base / "home-document-aside"
        home_doc.rename(aside)
        home_doc.mkdir()
        try:
            lines = []
            status = S.lint(home, docs, False, lines.append)
        finally:
            home_doc.rmdir()
            aside.rename(home_doc)
        if status != 1 or not any(line.startswith(f"FAILED   text: ") and home_doc.name in line for line in lines) \
                or not lines[-1].startswith("SUMMARY"):
            raise AssertionError("a home document that cannot be read must be reported:\n" + "\n".join(lines[-5:]))
        clean = base / "clean"
        shutil.copytree(docs, clean)
        main_doc = f"{S.tool.KIND}.md"
        alpha, beta = f"{S.tool.KIND}_alpha.md", f"{S.tool.KIND}_beta.md"
        if not (docs / alpha).is_file() or not (docs / beta).is_file():
            raise AssertionError("the fixture must break out by topic: " + ", ".join(p.name for p in docs.glob("*.md")))
        if '"strength": "SHOULD"' not in (docs / alpha).read_text(encoding="utf-8").split(S.tool.ENTRY_HEAD, 2)[1]:
            raise AssertionError("the fixture's first alpha rule must be a SHOULD rule")

        def first_entry(name: str) -> str:
            return next(line for line in (docs / name).read_text(encoding="utf-8").splitlines()
                        if line.startswith(S.tool.ENTRY_HEAD))

        def meta_edit(name: str, change: Callable[[dict[str, Any]], None]) -> None:
            line = first_entry(name)
            meta, text = S.tool.parse_entry(line, "")
            change(meta)
            edit(docs / name, line, S.tool.entry_line(meta, text))

        def copy_entry(source: str, target: str) -> None:
            text = (docs / target).read_text(encoding="utf-8")
            (docs / target).write_bytes((text + first_entry(source) + "\n").encode("utf-8"))

        cases: list[tuple[str, Callable[[], None], bool]] = [
            ("name", lambda: typed(docs / f"Example_{S.tool.KIND}.md"), False),
            ("name", lambda: typed(docs / f"{S.tool.KIND}_Bad-name.md"), False),
            ("name", lambda: typed(docs / "notes.md"), False),
            ("lines", lambda: (docs / alpha).write_bytes(((docs / alpha).read_text(encoding="utf-8")
                                                          + "\n" * 100).encode("utf-8")), False),
            ("chars", lambda: (docs / alpha).write_bytes(((docs / alpha).read_text(encoding="utf-8")
                                                          + "x" * (S.tool.MAX_CHARS + 1) + "\n")
                                                         .encode("utf-8")), False),
            ("text", lambda: edit(docs / alpha, " holds.", " holds " + S.tool.EM_DASH + " well."), False),
            ("frontmatter", lambda: edit(docs / alpha, 'topic: "alpha"', 'topic: "notes"'), False),
            ("frontmatter", lambda: edit(docs / main_doc, "---\n", '---\ntopic: "alpha"\n'), False),
            ("frontmatter", lambda: edit(docs / main_doc, "---\n\n# Universal rules\n",
                                         'path: "."\n---\n\n# Universal rules\n'), False),
            ("entry", lambda: meta_edit(alpha, lambda meta: meta.update(tags=["testing"])), False),
            ("entry", lambda: meta_edit(alpha, lambda meta: meta.update(strength="MUST")), False),
            ("entry", lambda: meta_edit(alpha, lambda meta: meta.update(lint="lint_text")), False),
            ("entry", lambda: meta_edit(alpha, lambda meta: meta.update(type="obligation")), False),
            ("type", lambda: meta_edit(alpha, lambda meta: meta.pop("type")), False),
            ("entry", lambda: edit(docs / alpha, S.tool.ENTRY_HEAD + "{", S.tool.ENTRY_HEAD + "{,"), False),
            ("entry", lambda: edit(docs / main_doc, "## Topics", S.tool.ENTRY_HEAD + "{} --> stray\n\n## Topics"), False),
            ("placement", lambda: copy_entry(beta, alpha), False),
            ("subtopic", lambda: meta_edit(alpha, lambda meta: meta.update(subtopic=[])), False),
            ("duplicate_id", lambda: meta_edit(beta, lambda meta: meta.update(
                id=S.tool.parse_entry(first_entry(alpha), "")[0]["id"])), False),
            ("route", lambda: (docs / f"{S.tool.KIND}_gamma.md").write_bytes(
                (docs / alpha).read_text(encoding="utf-8").replace("alpha", "gamma").encode("utf-8")), False),
            ("route", lambda: edit(docs / main_doc, f"({alpha})", f"({S.tool.KIND}_delta.md)"), False),
            ("route", lambda: edit(docs / main_doc, "## Topics",
                                   f"## Projects\n\n- [Lib](Lib_{S.tool.KIND}.md): Open when working on Lib.\n\n## Topics"),
             False),
            ("route_trigger", lambda: edit(docs / main_doc, f"({alpha}): Open before", f"({alpha}): Open whenever"), False),
            ("source", lambda: meta_edit(alpha, lambda meta: meta["source"].update(line=999)), True),
            ("entry", lambda: meta_edit(alpha, lambda meta: meta.update(source={"manual edit": True})), False),
            ("edited", lambda: edit(docs / alpha, " holds.", " holds well."), False),
            ("count", lambda: edit(docs / alpha, first_entry(alpha) + "\n", ""), False),
            ("unrecorded", lambda: edit(docs / alpha, first_entry(alpha), first_entry(alpha) + "\n- Added by hand."), False),
        ]
        for code, change, verify in cases:
            shutil.rmtree(docs)
            shutil.copytree(clean, docs)
            change()
            status, lines = run_lint(home, docs, verify)
            if status != 1 or not any(line.startswith(f"FAILED   {code}: ") for line in lines):
                raise AssertionError(f"{code} not reported:\n" + "\n".join(lines))
        # The size is the file's own: a document of exactly the limit without a final newline fits, and one more
        # character does not.
        for extra, reported in ((0, False), (1, True)):
            shutil.rmtree(docs)
            shutil.copytree(clean, docs)
            text = (docs / alpha).read_text(encoding="utf-8")
            (docs / alpha).write_bytes((text + "x" * (S.tool.MAX_CHARS + extra - len(text))).encode("utf-8"))
            status, lines = run_lint(home, docs)
            if any(line.startswith("FAILED   chars: ") for line in lines) != reported:
                raise AssertionError(f"a document of {S.tool.MAX_CHARS + extra} characters without a final newline:\n"
                                     + "\n".join(lines))
        shutil.rmtree(docs)
        shutil.copytree(clean, docs)
        typed(docs / f"Notes_{S.tool.KIND}_other.md", "other")
        status, lines = run_lint(home, docs)
        if status != 0:
            raise AssertionError("a document of another Document Type must be left to its own lint:\n" + "\n".join(lines))
        shutil.rmtree(docs)
        shutil.copytree(clean, docs)
        main_doc = docs / S.tool.doc_name([])
        main_doc.write_text(main_doc.read_text(encoding="utf-8").replace(
            f'Document Type: "{S.tool.DOCUMENT_TYPE}"', 'Document Type: "other"', 1), encoding="utf-8", newline="\n")
        status, lines = run_lint(home, docs)
        if status != 1 or not any("Document Type" in line for line in lines):
            raise AssertionError("the home document with a wrong Document Type must be reported:\n" + "\n".join(lines))
        shutil.rmtree(docs)
        shutil.copytree(clean, docs)
        edit(docs / alpha, " holds.", " holds well.")
        S.tool.run({"action": "frontmatter"}, home, docs)
        status, lines = run_lint(home, docs, verify=True)
        if status != 0 or '"manual edit"' not in (docs / alpha).read_text(encoding="utf-8"):
            raise AssertionError("a hand edit the tool recorded must lint clean:\n" + "\n".join(lines))
        shutil.rmtree(docs)
        shutil.copytree(clean, docs)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = S.main(["--project-root", str(home)])
        if status != 0 or not output.getvalue().startswith("SUMMARY  documents="):
            raise AssertionError(output.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            status = S.main(["--project-root", str(base / "missing")])
        if status != 2:
            raise AssertionError("a missing docs folder must be refused")
    print(f"PASS clean tree, {len(cases)} hand edits reported, command line")
    return 0


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
