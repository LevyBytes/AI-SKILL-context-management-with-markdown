#!/usr/bin/env python3
"""Lint vulnerability documents for what hand edits can break and vulnerabilities.py never writes: names, the line limit, frontmatter, entry metadata and placement, related files, ids and routes.

vulnerabilities.py refuses any call it cannot carry out correctly, so its own writes pass this lint. An agent may still edit a document by hand, and this lint finds what such an edit broke. It reads the documents with vulnerabilities.py's own parser and checks their values with its own validators, so the two never disagree about the format. It also reports a related file that has moved or gone from the project folder since the entry named it. With --verify-sources it also checks every entry's source against its session log, which reads every cited log; when a log was rewritten after the source cited it, so the cited line no longer holds the message, the copy of the same name under the project's work/codex_sessions may hold it instead, or under the folder --log-copies names when the manifest's context.session_log_copies is another.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/context_management/vulnerabilities.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

HERE = Path(__file__).resolve().parent
TOOL_FILE = "vulnerabilities.py"
_spec = importlib.util.spec_from_file_location("vulnerabilities", HERE / TOOL_FILE)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--project-root", type=Path, help="the home project's folder")
    parser.add_argument("--docs", default="context", help="the documents' folder, relative to the project root")
    parser.add_argument("--verify-sources", action="store_true", help="also check every source against its session log, or its copy in work/codex_sessions once the log was rewritten")
    parser.add_argument("--log-copies", type=Path, help="the session log copies folder, relative to the project root, when the manifest's context.session_log_copies is not work/codex_sessions")
    args = parser.parse_args(argv)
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
