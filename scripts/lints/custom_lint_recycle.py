#!/usr/bin/env python3
"""Lint recycled files: every task folder's recycle list still matches what it holds, and no project text still names a recycled path.

recycle.py moves a file and records its SHA-256; what it cannot do is find the routes, links and removal notes that still name the file. This lint rehashes each task folder's recycle folder with recycle.py's own check, then scans the project's text files for a recycled path, either as a path in the text or as a Markdown link that resolves to it. A recycled path that exists again at its original place, because it was restored or replaced, is not reported. The work root is not scanned, because task folders and checkpoints name recycled files on purpose. Folders that hold keys or credentials, links and junctions are pruned from the walk itself and never read.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/recycling.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

HERE = Path(__file__).resolve().parent
# recycle.py sits one folder up in the skill and beside this lint in a project's flat copy of the tools.
_spec = importlib.util.spec_from_file_location("recycle", next(
    (folder / "recycle.py" for folder in (HERE, HERE.parent) if (folder / "recycle.py").is_file()), HERE / "recycle.py"))
recycle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(recycle)

SKIPPED_FOLDERS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
CREDENTIAL_FOLDERS = {"cert", "certs", "secrets", "keys", ".ssh", ".gnupg"}
TEXT_LIMIT = 2 * 1024 * 1024
MARKDOWN_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
FOLD = os.path.normcase("A") == "a"


def key(text: str) -> str:
    return text.lower() if FOLD else text


def task_folders(work_root: Path) -> list[Path]:
    if not work_root.is_dir():
        return []
    return sorted(item for item in work_root.iterdir() if item.is_dir() and not recycle.is_link(item) and (item / "recycle" / recycle.HASH_FILE).is_file())


def recycled_entries(task: Path) -> list[str]:
    entries = []
    for line in (task / "recycle" / recycle.HASH_FILE).read_text(encoding="utf-8").splitlines():
        digest, separator, name = line.partition("  ")
        if separator and len(digest) == 64:
            entries.append(name)
    return entries


def text_files(root: Path, skip: list[Path], excluded: set[str]):
    skip_keys = [os.path.normcase(str(recycle.absolute(item))) for item in skip]
    for current, directories, names in os.walk(root):
        kept = []
        for name in directories:
            path = Path(current, name)
            if key(name) in excluded or recycle.is_link(path) or os.path.normcase(str(recycle.absolute(path))) in skip_keys:
                continue
            kept.append(name)
        directories[:] = kept
        for name in names:
            path = Path(current, name)
            if recycle.is_link(path):
                continue
            try:
                if path.stat().st_size > TEXT_LIMIT:
                    continue
                data = path.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:8192]:
                continue
            yield path, data.decode("utf-8", errors="replace")


def lint(roots: dict[str, Path], work_root: Path, excluded: set[str], out=print) -> int:
    problems = 0
    tasks = task_folders(work_root)
    gone: dict[str, tuple[str, Path]] = {}
    for task in tasks:
        for problem in recycle.verify(task):
            out(f"FAILED   recycle_hash: {task.name}: {problem}")
            problems += 1
        for name in recycled_entries(task):
            root_name, _, relative = name.partition("/")
            root = roots.get(key(root_name))
            if root is None or not relative or (root / relative).exists():
                continue
            gone[os.path.normcase(str(recycle.absolute(root / relative)))] = (relative, root)
    patterns = []
    for relative, root in gone.values():
        spellings = {relative, relative.replace("/", "\\")}
        body = "|".join(re.escape(item) for item in sorted(spellings))
        patterns.append((relative, re.compile(r"(?<![\w./\\-])(?:" + body + r")(?![\w/\\-])", re.I if FOLD else 0)))
    seen: set[tuple[str, int, str]] = set()
    for root in roots.values():
        for path, text in text_files(root, [work_root], excluded):
            lines = text.splitlines()
            for number, line in enumerate(lines, 1):
                for relative, pattern in patterns:
                    if pattern.search(line):
                        seen.add((str(path), number, relative))
                if path.suffix.lower() == ".md":
                    for target in MARKDOWN_LINK.findall(line):
                        target = target.split("#", 1)[0]
                        if not target or "://" in target or target.startswith("mailto:"):
                            continue
                        resolved = os.path.normcase(os.path.normpath(os.path.join(path.parent, target.replace("%20", " "))))
                        if resolved in gone:
                            seen.add((str(path), number, gone[resolved][0]))
    for file, number, relative in sorted(seen):
        out(f"FAILED   recycle_route: {file}:{number}: names recycled {relative}")
    problems += len(seen)
    out(f"SUMMARY  tasks={len(tasks)} recycled={len(gone)} problems={problems}")
    return 1 if problems else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, help="the context root; its work root holds the task folders")
    parser.add_argument("--work-root", type=Path, help="the work root, relative to --root unless absolute (default: work)")
    parser.add_argument("--also-root", type=Path, action="append", default=[], help="another workspace root whose files may have been recycled; repeatable")
    parser.add_argument("--exclude", action="append", default=[], help="another folder name never to walk, such as a credentials folder; repeatable")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.root is None or not args.root.is_dir():
        print("REFUSED  --root must name the context root folder")
        return 2
    root = recycle.absolute(args.root)
    work_root = args.work_root or Path("work")
    work_root = recycle.absolute(work_root if work_root.is_absolute() else root / work_root)
    roots = {key(root.name): root}
    for extra in args.also_root:
        extra = recycle.absolute(extra)
        if not extra.is_dir():
            print(f"REFUSED  {extra} is not a folder")
            return 2
        roots[key(extra.name)] = extra
    excluded = {key(item) for item in CREDENTIAL_FOLDERS | SKIPPED_FOLDERS | set(args.exclude)}
    return lint(roots, work_root, excluded)


if __name__ == "__main__":
    sys.exit(main())
