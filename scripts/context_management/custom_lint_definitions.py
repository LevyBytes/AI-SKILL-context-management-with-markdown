#!/usr/bin/env python3
"""Lint definition documents for what hand edits can break and definitions.py never writes: names, the line limit, frontmatter, entry metadata and placement, ids, terms and routes.

definitions.py refuses any call it cannot carry out correctly, so its own writes pass this lint. An agent may still edit a document by hand, and this lint finds what such an edit broke. It reads the documents with definitions.py's own parser and checks their values with its own validators, so the two never disagree about the format, and it reports a term defined twice, whatever its case. With --verify-sources it also checks every entry's source against what it cites: the owner's message in its session log, or the line of a skill's defaults file. It also reports what a hand edit left for the next call to record: a document or definition whose hash no longer matches, a count of definitions that changed, and a line added by hand.
"""

from __future__ import annotations

import argparse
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
    "usage": "references/context_management/definitions.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

HERE = Path(__file__).resolve().parent
TOOL_FILE = "definitions.py"
_spec = importlib.util.spec_from_file_location("definitions", HERE / TOOL_FILE)
tool = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = tool
_spec.loader.exec_module(tool)

TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


def documents(docs: Path) -> list[Path]:
    """Every Markdown file in the docs folder whose frontmatter names this tool's Document Type, valid name or not."""
    home = tool.doc_name([])   # the home document is read whatever type it claims, so a wrong type is reported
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

    loaded: dict[str, tuple[Path, Any, list[str]]] = {}
    for path in documents(docs):
        counts["documents"] += 1
        chain = tool.parse_name(path.name)
        if chain is None:
            fail("name", path, 0, f"not a valid name: {tool.KIND}[_<topic>...].md with no project prefix, underscores only, "
                 "one lowercase word per topic and subtopic")
            continue
        try:
            doc = tool.read_doc(path)
        except (tool.Refusal, UnicodeDecodeError, OSError) as exc:   # OSError: a folder with the name, or no access
            fail("text", path, 0, getattr(exc, "message", str(exc)))
            continue
        loaded[path.name] = (path, doc, chain)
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
    by_topic: dict[str, list[tuple[Path, int, list[str]]]] = {}
    ids: dict[str, tuple[Path, int]] = {}
    terms: dict[str, tuple[Path, int]] = {}
    for name, (path, doc, chain) in loaded.items():
        if tool.frontmatter_end(doc.lines) is None:
            fail("frontmatter", path, 1, "no frontmatter")
        else:
            description, stamp = tool.get_field(doc, "description"), tool.get_field(doc, "last_modified")
            for detail in tool.place_problems(doc, chain):
                fail("frontmatter", path, 1, detail)
            if not description or not description.startswith("Open ") or not description.endswith(".") \
                    or len(description) >= 1024 or "\n" in description:
                fail("frontmatter", path, 1, "description must start with Open, end with a period and stay under 1024 "
                     "characters")
            if not stamp or not TIMESTAMP.fullmatch(stamp):
                fail("frontmatter", path, 1, "last_modified must be a UTC timestamp written YYYY-MM-DDTHH:MM:SSZ")
            if tool.get_field(doc, "path") is not None:
                fail("frontmatter", path, 1, "a definitions document names no project path")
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
                by_topic.setdefault(meta["topic"], []).append((path, index + 1, meta["subtopic"]))
            topics = [meta["topic"], *meta["subtopic"]] if isinstance(meta["subtopic"], list) else [meta["topic"]]
            if topics[:len(chain)] != chain or len(topics) < len(chain):
                fail("placement", path, index + 1, f"topics {' '.join(map(str, topics))} do not belong in this document")
            elif len(topics) > len(chain) and all(isinstance(t, str) for t in topics) and tool.doc_name(topics[:len(chain) + 1]) in loaded:
                fail("placement", path, index + 1, f"belongs in {tool.doc_name(topics[:len(chain) + 1])}")
            if isinstance(meta["id"], str):
                earlier = ids.get(meta["id"])
                if earlier is not None:
                    fail("duplicate_id", path, index + 1, f"id {meta['id']} is also at "
                         f"{tool.portable(earlier[0], home)}:{earlier[1]}")
                ids.setdefault(meta["id"], (path, index + 1))
            term = tool.defined_term(text)
            if term is not None:
                earlier = terms.get(term.casefold())
                if earlier is not None:
                    fail("duplicate_term", path, index + 1, f"{term} is also defined at "
                         f"{tool.portable(earlier[0], home)}:{earlier[1]}")
                terms.setdefault(term.casefold(), (path, index + 1))
            if verify_sources:
                try:
                    tool.check_source(meta["source"], meta["date"], by_hand=True, copies=log_copies or home / tool.LOG_COPIES)
                except tool.Refusal as refusal:
                    fail("source", path, index + 1, refusal.message + (f"; {refusal.fix}" if refusal.fix else ""))
    for topic_key, held in by_topic.items():
        for path, number, subtopic in held if len(held) > 1 else []:
            if not subtopic:
                fail("subtopic", path, number, f"topic {topic_key} is shared by {len(held)} entries; "
                     "each names a subtopic")
    for name, (path, doc, chain) in loaded.items():
        projects = tool.section_bounds(doc.lines, "## Projects")
        if projects is not None:
            fail("route", path, projects[0] + 1, "definitions documents route no projects")
        for index in tool.section_items(doc, "## Topics"):
            match = tool.ROUTE.match(doc.lines[index])
            target = tool.parse_name(match["target"]) if match else None
            if not match or target is None or len(target) != len(chain) + 1 or target[:-1] != chain \
                    or match["label"] != target[-1]:
                fail("route", path, index + 1, "not a route to a topic of this document")
            elif match["target"] not in loaded:
                fail("route", path, index + 1, f"{match['target']} does not exist")
        if not chain:
            continue
        parent_name = tool.doc_name(chain[:-1])
        parent = loaded.get(parent_name)
        if parent is None:
            fail("route", path, 0, f"no {parent_name} routes to it")
            continue
        routes = [index for index in tool.section_items(parent[1], "## Topics")
                  if (match := tool.ROUTE.match(parent[1].lines[index])) and match["target"] == name]
        if len(routes) != 1:
            fail("route", parent[0], 0, f"{len(routes)} routes to {name} under ## Topics; it needs exactly one")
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
    parser.add_argument("--project-root", type=Path, help="the project's folder")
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
