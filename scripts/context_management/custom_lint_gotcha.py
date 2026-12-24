#!/usr/bin/env python3
"""Lint gotcha documents for what hand edits can break and gotcha.py never writes: names, the line limit, frontmatter, entry metadata and failure modes, placement, related files, ids and routes.

gotcha.py refuses any call it cannot carry out correctly, so its own writes pass this lint. An agent may still edit a document by hand, and this lint finds what such an edit broke. It reads the documents with gotcha.py's own parser and checks their values with its own validators, so the two never disagree about the format. It also reports a related file that has moved or gone from the project folder since the entry named it. With --verify-sources it also checks every entry's source against its session log, which reads every cited log; when a log was rewritten after the source cited it, so the cited line no longer holds the message, the copy of the same name under the project's work/codex_sessions may hold it instead, or under the folder --log-copies names when the manifest's context.session_log_copies is another.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/context_management/gotcha.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

HERE = Path(__file__).resolve().parent
TOOL_FILE = "gotcha.py"
_spec = importlib.util.spec_from_file_location("gotcha", HERE / TOOL_FILE)
tool = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = tool
_spec.loader.exec_module(tool)

TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


def documents(docs: Path) -> list[Path]:
    """Every Markdown file in the docs folder whose frontmatter names this tool's Document Type, valid name or not."""
    home = tool.doc_name("", [])   # the home document is read whatever type it claims, so a wrong type is reported
    return sorted(path for path in docs.glob("*.md") if document_type(path) == tool.DOCUMENT_TYPE or path.name == home)


def document_type(path: Path) -> str | None:
    """The Document Type a file's frontmatter names, read leniently so a file the tool would refuse is still found."""
    try:
        lines = path.read_bytes().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return tool.get_field(tool.Doc(path, lines), tool.TYPE_FIELD)


def lint(home: Path, docs: Path, verify_sources: bool = False, out: Callable[[str], None] = print,
         log_copies: Path | None = None) -> int:
    problems: list[tuple[str, str, int, str]] = []
    counts = {"documents": 0, "entries": 0}

    def fail(code: str, path: Path, line: int, detail: str) -> None:
        problems.append((code, tool.portable(path, home), line, detail))

    loaded: dict[str, tuple[Path, Any, str, list[str]]] = {}
    for path in documents(docs):
        counts["documents"] += 1
        parsed = tool.parse_name(path.name)
        if parsed is None:
            fail("name", path, 0, f"not a valid name: <Noun>_..._{tool.KIND}[_<topic>...].md, underscores only, "
                 "one lowercase word per topic and subtopic")
            continue
        try:
            doc = tool.read_doc(path)
        except (tool.Refusal, UnicodeDecodeError, OSError) as exc:   # OSError: a folder with the name, or no access
            fail("text", path, 0, getattr(exc, "message", str(exc)))
            continue
        loaded[path.name] = (path, doc, *parsed)
        if len(doc.lines) > tool.MAX_LINES:
            fail("lines", path, len(doc.lines), f"{len(doc.lines)} lines; a document stays under 100")
        size = len(doc.text)   # the file's own characters: a missing final newline is not counted
        if size > tool.MAX_CHARS:
            fail("chars", path, 0, f"{size} characters; a document stays within {tool.MAX_CHARS}")
        if len(str(path)) > tool.PATH_LIMIT:
            fail("path_limit", path, 0, f"its path passes {tool.PATH_LIMIT} characters")
        for number, line in enumerate(doc.lines, 1):
            if tool.EM_DASH in line:
                fail("text", path, number, "em dash")
    roots: dict[str, str] = {}
    for name, (path, doc, prefix, chain) in loaded.items():
        if tool.frontmatter_end(doc.lines) is None:
            fail("frontmatter", path, 1, "no frontmatter")
            continue
        description, stamp = tool.get_field(doc, "description"), tool.get_field(doc, "last_modified")
        for detail in tool.place_problems(doc, chain, prefix):
            fail("frontmatter", path, 1, detail)
        if not description or not description.startswith("Open ") or not description.endswith(".") \
                or len(description) >= 1024 or "\n" in description:
            fail("frontmatter", path, 1, "description must start with Open, end with a period and stay under 1024 "
                 "characters")
        if not stamp or not TIMESTAMP.fullmatch(stamp):
            fail("frontmatter", path, 1, "last_modified must be a UTC timestamp written YYYY-MM-DDTHH:MM:SSZ")
        value = tool.get_field(doc, "path")
        if not value:
            fail("frontmatter", path, 1, "no path")
            continue
        if not prefix and value != ".":
            fail("frontmatter", path, 1, f"the home project's path is '.', found {value!r}")
        try:
            tool.expand(value, home, "path", literal=True)
        except tool.Refusal as refusal:
            fail("frontmatter", path, 1, refusal.message)
        if not chain:
            roots[prefix] = value
    seen_paths: dict[str, str] = {}
    for prefix, value in sorted(roots.items()):
        try:
            key = os.path.normcase(str(tool.expand(value, home, "path", literal=True)))
        except tool.Refusal:
            continue
        if key in seen_paths:
            path = docs / tool.doc_name(prefix, [])
            fail("frontmatter", path, 1, f"the same folder as {tool.doc_name(seen_paths[key], [])}")
        seen_paths[key] = prefix
    by_topic: dict[tuple[str, str], list[tuple[Path, int, list[str]]]] = {}
    ids: dict[tuple[str, str], tuple[Path, int]] = {}
    for name, (path, doc, prefix, chain) in loaded.items():
        value = tool.get_field(doc, "path")
        if chain and prefix in roots and value != roots[prefix]:
            fail("frontmatter", path, 1, f"path must match its project's main document, {roots[prefix]!r}")
        entry_section = tool.section_bounds(doc.lines, "## Entries")
        for index, line in enumerate(doc.lines):
            inside_entries = entry_section is not None and entry_section[0] < index < entry_section[1]
            if line.startswith(tool.ENTRY_HEAD) and not inside_entries:
                fail("entry", path, index + 1, "an entry outside ## Entries")
        for code, number, detail in tool.hash_problems(doc):
            fail(code, path, number, detail)
        for index in tool.section_items(doc, "## Entries"):
            if not tool.is_entry(doc.lines[index]):
                continue
            counts["entries"] += 1
            try:
                meta, text = tool.parse_entry(doc.lines[index], f"line {index + 1}")
            except tool.Refusal as refusal:
                fail("entry", path, index + 1, refusal.message)
                continue
            for detail in tool.meta_problems(meta, text):
                fail("entry", path, index + 1, detail)
            if isinstance(meta["topic"], str) and isinstance(meta["subtopic"], list):
                by_topic.setdefault((prefix, meta["topic"]), []).append((path, index + 1, meta["subtopic"]))
            if meta["path"] != value:
                fail("entry_path", path, index + 1, f"path {meta['path']!r} differs from the document's {value!r}")
            topics = [meta["topic"], *meta["subtopic"]] if isinstance(meta["subtopic"], list) else [meta["topic"]]
            if topics[:len(chain)] != chain or len(topics) < len(chain):
                fail("placement", path, index + 1, f"topics {' '.join(map(str, topics))} do not belong in this document")
            elif len(topics) > len(chain) and all(isinstance(t, str) for t in topics) and tool.doc_name(prefix, topics[:len(chain) + 1]) in loaded:
                fail("placement", path, index + 1, f"belongs in {tool.doc_name(prefix, topics[:len(chain) + 1])}")
            if isinstance(meta["id"], str):
                earlier = ids.get((prefix, meta["id"]))
                if earlier is not None:
                    fail("duplicate_id", path, index + 1, f"id {meta['id']} is also at "
                         f"{tool.portable(earlier[0], home)}:{earlier[1]}")
                ids.setdefault((prefix, meta["id"]), (path, index + 1))
            if value:
                with contextlib.suppress(tool.Refusal):
                    for detail in tool.live_problems(meta, tool.expand(value, home, "path", literal=True)):
                        fail("codebase", path, index + 1, detail)
            if verify_sources:
                try:
                    tool.check_source(meta["source"], meta["date"], by_hand=True, copies=log_copies or home / tool.LOG_COPIES)
                except tool.Refusal as refusal:
                    fail("source", path, index + 1, refusal.message + (f"; {refusal.fix}" if refusal.fix else ""))
    for topic_key, held in by_topic.items():
        for path, number, subtopic in held if len(held) > 1 else []:
            if not subtopic:
                fail("subtopic", path, number, f"topic {topic_key[1]} is shared by {len(held)} entries; "
                     "each names a subtopic")
    home_name = tool.doc_name("", [])
    for name, (path, doc, prefix, chain) in loaded.items():
        for heading in ("## Topics", "## Projects"):
            if heading == "## Projects" and (prefix or chain) and tool.section_bounds(doc.lines, heading):
                fail("route", path, tool.section_bounds(doc.lines, heading)[0] + 1, "only the home document routes projects")
            for index in tool.section_items(doc, heading):
                match = tool.ROUTE.match(doc.lines[index])
                target = tool.parse_name(match["target"]) if match else None
                expected = target is not None and (
                    (heading == "## Topics" and target[0] == prefix and target[1][:-1] == chain and len(target[1]) ==
                     len(chain) + 1 and match["label"] == target[1][-1])
                    or (heading == "## Projects" and not prefix and not chain and target[0] and not target[1]))
                if not match or not expected:
                    fail("route", path, index + 1, f"not a route to a {heading[3:].lower()[:-1]} of this document")
                elif match["target"] not in loaded:
                    fail("route", path, index + 1, f"{match['target']} does not exist")
        if not chain and not prefix:
            continue
        parent_name = tool.doc_name(prefix, chain[:-1]) if chain else home_name
        parent = loaded.get(parent_name)
        if parent is None:
            fail("route", path, 0, f"no {parent_name} routes to it")
            continue
        heading = "## Topics" if chain else "## Projects"
        routes = [index for index in tool.section_items(parent[1], heading)
                  if (match := tool.ROUTE.match(parent[1].lines[index])) and match["target"] == name]
        if len(routes) != 1:
            fail("route", parent[0], 0, f"{len(routes)} routes to {name} under {heading}; it needs exactly one")
            continue
        description = tool.get_field(doc, "description")
        if tool.ROUTE.match(parent[1].lines[routes[0]])["trigger"] != description:
            fail("route_trigger", parent[0], routes[0] + 1, f"the route to {name} differs from its description")
    for code, where, line, detail in sorted(problems, key=lambda item: (item[1], item[2], item[0])):
        out(f"FAILED   {code}: {where}:{line}: {detail}")
    out(f"SUMMARY  documents={counts['documents']} entries={counts['entries']} problems={len(problems)}")
    return 1 if problems else 0


# Self-test: a tree written by the tool lints clean, and each hand edit below is reported under its code.

def fixture(base: Path) -> tuple[Path, Path, Callable[..., dict[str, Any]]]:
    home = base / "hub" / "Example_HUB"
    docs = home / "context"
    docs.mkdir(parents=True)
    (home / ".git").mkdir()
    project = base / "repos" / "inventory-tracking-with-sqlite"
    (project / ".git").mkdir(parents=True)
    (project / "src").mkdir()
    (project / "src" / "store.py").write_text("STORE = {}\n", encoding="utf-8")
    log = base / "session.jsonl"
    stamp = "2026-11-28T12:00:00.000Z"
    records = [{"type": "user", "timestamp": stamp, "message": {"role": "user", "content": f"Rule {n} applies."}}
               for n in range(200)]
    log.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8", newline="\n")
    day = tool.dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date().isoformat()

    def add(path: str, n: int, topic: str, subtopic: list[str]) -> dict[str, Any]:
        return tool.run({"action": "add", "path": path, "status": "open", "priority": "medium", "date": day,
                         "source": {"log": log.as_posix(), "line": n + 1, "words": f"Rule {n} applies."},
                         "topic": topic, "subtopic": subtopic, "failure": ["No or Incomplete Verification"],
                         "codebase": [] if path == "." else ["src/store.py"],
                         "tests": [], "text": f"Entry {n} works."}, home, docs)

    for call in ({"action": "create", "path": "."}, {"action": "create", "path": str(project)}):
        reply = tool.run(call, home, docs)
        if not reply["ok"]:
            raise AssertionError(reply)
    for n in range(140):
        reply = add(str(project) if n % 5 else ".", n, ["alpha", "beta"][n % 2], ["one", "two"][:1 + n % 2])
        if not reply["ok"]:
            raise AssertionError(reply)
    return home, docs, add


def run_lint(home: Path, docs: Path, verify: bool = False) -> tuple[int, list[str]]:
    lines: list[str] = []
    status = lint(home, docs, verify, lines.append)
    return status, lines


def edit(path: Path, old: str, new: str, count: int = 1) -> None:
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise AssertionError(f"{path.name}: {old!r} not found")
    path.write_bytes(text.replace(old, new, count).encode("utf-8"))


def typed(path: Path, kind: str | None = None) -> None:
    """Write a hand-made file holding only a Document Type, this tool's unless another is given."""
    path.write_bytes(f"---\n{tool.TYPE_FIELD}: {json.dumps(kind or tool.DOCUMENT_TYPE)}\n---\n\n# Notes\n".encode("utf-8"))


def self_test(work: Path) -> int:
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lint-gotcha-", dir=work) as folder:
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
            moved_status = lint(home, docs, True, lines.append)
            copied_status = lint(home, docs, True, lines.append, log_copies=custom)
            if moved_status != 1 or copied_status != 0:
                raise AssertionError(f"--log-copies must verify a rewritten log's citations ({moved_status}, "
                                     f"{copied_status}):\n" + "\n".join(lines[-5:]))
        finally:
            live.write_bytes(kept)
        # A folder with the home document's name is reported, and the other documents are still checked.
        home_doc = docs / tool.doc_name("", [])
        aside = base / "home-document-aside"
        home_doc.rename(aside)
        home_doc.mkdir()
        try:
            lines = []
            status = lint(home, docs, False, lines.append)
        finally:
            home_doc.rmdir()
            aside.rename(home_doc)
        if status != 1 or not any(line.startswith(f"FAILED   text: ") and home_doc.name in line for line in lines) \
                or not lines[-1].startswith("SUMMARY"):
            raise AssertionError("a home document that cannot be read must be reported:\n" + "\n".join(lines[-5:]))
        clean = base / "clean"
        shutil.copytree(docs, clean)
        project_doc = f"Inventory_Tracking_Sqlite_{tool.KIND}.md"
        alpha, beta = f"Inventory_Tracking_Sqlite_{tool.KIND}_alpha.md", f"Inventory_Tracking_Sqlite_{tool.KIND}_beta.md"
        if not (docs / alpha).is_file() or not (docs / beta).is_file():
            raise AssertionError("the fixture must break out by topic: " + ", ".join(p.name for p in docs.glob("*.md")))

        def first_entry(name: str) -> str:
            return next(line for line in (docs / name).read_text(encoding="utf-8").splitlines()
                        if line.startswith(tool.ENTRY_HEAD))

        def meta_edit(name: str, change: Callable[[dict[str, Any]], None]) -> None:
            line = first_entry(name)
            meta, text = tool.parse_entry(line, "")
            change(meta)
            edit(docs / name, line, tool.entry_line(meta, text))

        def copy_entry(source: str, target: str) -> None:
            text = (docs / target).read_text(encoding="utf-8")
            (docs / target).write_bytes((text + first_entry(source) + "\n").encode("utf-8"))

        cases: list[tuple[str, Callable[[], None], bool]] = [
            ("name", lambda: typed(docs / f"{tool.KIND}_Bad-name.md"), False),
            ("name", lambda: typed(docs / "notes.md"), False),
            ("lines", lambda: (docs / alpha).write_bytes(((docs / alpha).read_text(encoding="utf-8")
                                                          + "\n" * 100).encode("utf-8")), False),
            ("chars", lambda: (docs / alpha).write_bytes(((docs / alpha).read_text(encoding="utf-8")
                                                          + "x" * (tool.MAX_CHARS + 1) + "\n")
                                                         .encode("utf-8")), False),
            ("text", lambda: edit(docs / alpha, " works.", " works " + tool.EM_DASH + " well."), False),
            ("frontmatter", lambda: edit(docs / alpha, 'topic: "alpha"', 'topic: "notes"'), False),
            ("frontmatter", lambda: edit(docs / alpha, 'project: "inventory tracking sqlite"', 'project: "ledger"'), False),
            ("frontmatter", lambda: edit(docs / project_doc, "---\n", '---\ntopic: "alpha"\n'), False),
            ("frontmatter", lambda: edit(docs / project_doc, "path: ", "where: "), False),
            ("frontmatter", lambda: edit(docs / project_doc, 'path: "', 'path: "\\u0000'), False),
            ("frontmatter", lambda: edit(docs / tool.doc_name("", []), 'path: "."', 'path: "elsewhere"'), False),
            ("entry", lambda: edit(docs / alpha, "\"status\": \"open\"", "\"status\": \"maybe\""), False),
            ("entry", lambda: meta_edit(alpha, lambda meta: meta.update(codebase=["../store.py"])), False),
            ("codebase", lambda: meta_edit(alpha, lambda meta: meta.update(codebase=["src/gone.py"])), False),
            ("entry", lambda: meta_edit(alpha, lambda meta: meta.update(failure=["Unknown Mode"])), False),
            ("entry", lambda: meta_edit(alpha, lambda meta: meta.update(failure=[])), False),
            ("entry", lambda: meta_edit(alpha, lambda meta: meta.update(repeats=-1)), False),
            ("entry", lambda: edit(docs / alpha, tool.ENTRY_HEAD + "{", tool.ENTRY_HEAD + "{,"), False),
            ("entry", lambda: edit(docs / project_doc, "## Topics", tool.ENTRY_HEAD + "{} --> stray\n\n## Topics"), False),
            ("entry_path", lambda: meta_edit(alpha, lambda meta: meta.update(path="elsewhere")), False),
            ("placement", lambda: copy_entry(beta, alpha), False),
            ("subtopic", lambda: meta_edit(alpha, lambda meta: meta.update(subtopic=[])), False),
            ("duplicate_id", lambda: meta_edit(beta, lambda meta: meta.update(
                id=tool.parse_entry(first_entry(alpha), "")[0]["id"])), False),
            ("route", lambda: (docs / f"Inventory_Tracking_Sqlite_{tool.KIND}_gamma.md").write_bytes(
                (docs / alpha).read_text(encoding="utf-8").replace("alpha", "gamma").encode("utf-8")), False),
            ("route", lambda: edit(docs / project_doc, f"({alpha})", f"(Inventory_Tracking_Sqlite_{tool.KIND}_delta.md)"),
             False),
            ("route_trigger", lambda: edit(docs / project_doc, f"({alpha}): Open when", f"({alpha}): Open whenever"), False),
            ("source", lambda: meta_edit(alpha, lambda meta: meta["source"].update(line=999)), True),
            ("edited", lambda: edit(docs / alpha, " works.", " works well."), False),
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
            (docs / alpha).write_bytes((text + "x" * (tool.MAX_CHARS + extra - len(text))).encode("utf-8"))
            status, lines = run_lint(home, docs)
            if any(line.startswith("FAILED   chars: ") for line in lines) != reported:
                raise AssertionError(f"a document of {tool.MAX_CHARS + extra} characters without a final newline:\n"
                                     + "\n".join(lines))
        shutil.rmtree(docs)
        shutil.copytree(clean, docs)
        typed(docs / f"Notes_{tool.KIND}_other.md", "other")
        status, lines = run_lint(home, docs)
        if status != 0:
            raise AssertionError("a document of another Document Type must be left to its own lint:\n" + "\n".join(lines))
        shutil.rmtree(docs)
        shutil.copytree(clean, docs)
        main_doc = docs / tool.doc_name("", [])
        main_doc.write_text(main_doc.read_text(encoding="utf-8").replace(
            f'Document Type: "{tool.DOCUMENT_TYPE}"', 'Document Type: "other"', 1), encoding="utf-8", newline="\n")
        status, lines = run_lint(home, docs)
        if status != 1 or not any("Document Type" in line for line in lines):
            raise AssertionError("the home document with a wrong Document Type must be reported:\n" + "\n".join(lines))
        shutil.rmtree(docs)
        shutil.copytree(clean, docs)
        edit(docs / alpha, " works.", " works well.")
        tool.run({"action": "frontmatter"}, home, docs)
        status, lines = run_lint(home, docs, verify=True)
        if status != 0 or '"manual edit"' not in (docs / alpha).read_text(encoding="utf-8"):
            raise AssertionError("a hand edit the tool recorded must lint clean:\n" + "\n".join(lines))
        shutil.rmtree(docs)
        shutil.copytree(clean, docs)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = main(["--project-root", str(home)])
        if status != 0 or not output.getvalue().startswith("SUMMARY  documents="):
            raise AssertionError(output.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            status = main(["--project-root", str(base / "missing")])
        if status != 2:
            raise AssertionError("a missing docs folder must be refused")
        # A project reached through a link is saved by its real folder's name, read as written: a $ in it is no variable.
        dollar_real = base / "real$nosuchvariable"
        (dollar_real / ".git").mkdir(parents=True)
        dollar_link = base / "dollar-link"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(dollar_real), str(dollar_link))
        else:
            dollar_link.symlink_to(dollar_real, target_is_directory=True)
        created = tool.run({"action": "create", "path": str(dollar_link)}, home, docs)
        if not created.get("ok") or not created["path"].endswith("real$nosuchvariable"):
            raise AssertionError(f"a project reached through a link must be created: {created}")
        status, lines = run_lint(home, docs)
        if status != 0:
            raise AssertionError("a saved path holding $ must lint clean:\n" + "\n".join(lines))
    print(f"PASS clean tree, {len(cases)} hand edits reported, command line")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--project-root", type=Path, help="the home project's folder")
    parser.add_argument("--docs", default="context", help="the documents' folder, relative to the project root")
    parser.add_argument("--verify-sources", action="store_true", help="also check every source against its session log, or its copy in work/codex_sessions once the log was rewritten")
    parser.add_argument("--log-copies", type=Path, help="the session log copies folder, relative to the project root, when the manifest's context.session_log_copies is not work/codex_sessions")
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample projects")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    args = parser.parse_args(argv)
    if args.self_test:
        if args.work is None:
            parser.error("--self-test needs --work")
        return self_test(args.work)
    if args.project_root is None:
        parser.error("--project-root is required")
    home = Path(os.path.realpath(args.project_root))
    docs = home / args.docs
    if not docs.is_dir():
        print(f"REFUSED  {docs} is not a folder")
        return 2
    copies = None if args.log_copies is None else (args.log_copies if args.log_copies.is_absolute()
                                                   else home / args.log_copies)
    return lint(home, docs, args.verify_sources, log_copies=copies)


if __name__ == "__main__":
    sys.exit(main())
