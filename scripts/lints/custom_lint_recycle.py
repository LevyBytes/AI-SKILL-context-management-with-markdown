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
import tempfile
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


def run_self_test(work: Path) -> int:
    work = recycle.absolute(work)
    work.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="recycle-lint-fixtures-", dir=work))
    results: list[tuple[str, bool, str]] = []
    quiet = lambda _line: None

    def expect(code: str, condition: bool, detail: str) -> None:
        results.append((code, condition, detail))

    def run(root: Path) -> tuple[int, list[str]]:
        lines: list[str] = []
        status = lint({key(root.name): root}, root / "work", {key(item) for item in CREDENTIAL_FOLDERS}, lines.append)
        return status, lines

    root = base / "Project"
    (root / "docs").mkdir(parents=True)
    (root / "cert").mkdir()
    (root / "work" / "202611250000_cleanup").mkdir(parents=True)
    (root / "old.md").write_bytes(b"# Old\n")
    (root / "tools").mkdir()
    (root / "tools" / "gen.py").write_bytes(b"print('x')\n")
    (root / "README.md").write_bytes(b"# Project\n\nSee [old](old.md) and run tools/gen.py.\n")
    (root / "docs" / "guide.md").write_bytes(b"# Guide\n\nThe [old page](../old.md#top) is linked from here.\n")
    (root / "cert" / "notes.md").write_bytes(b"old.md\n")
    (root / "work" / "202611250000_cleanup" / "checkpoint.md").write_bytes(b"Recycled old.md and tools/gen.py.\n")
    (root / "docs" / "folder.md").write_bytes(b"An unrelated docs/old.md mention and old.mdx file.\n")
    task = root / "work" / "202611250000_cleanup"
    status, _ = run(root)
    expect("lint_nothing_recycled", status == 0, "a project with no recycle folder has no problems")
    moved = recycle.run_move(root, task, [root / "old.md", root / "tools" / "gen.py"], apply=True, out=quiet)
    status, lines = run(root)
    routes = [line for line in lines if "recycle_route" in line]
    expect("lint_moved", moved == 0, "the fixture files were recycled")
    expect("lint_text_path", any("README.md:3" in line and "old.md" in line for line in routes) and any("README.md:3" in line and "tools/gen.py" in line for line in routes), "a path left in the text is reported")
    expect("lint_markdown_link", any("guide.md:3" in line for line in routes), "a Markdown link that resolves to a recycled file is reported")
    expect("lint_no_credentials", not any("cert" in line for line in routes), "a folder of credentials is never read")
    expect("lint_no_work_root", not any("checkpoint.md" in line for line in routes), "the work root, where checkpoints name recycled files, is not scanned")
    expect("lint_token_bounds", not any("folder.md" in line for line in routes), "another path or a longer name that contains the recycled path is not reported")
    expect("lint_routes_fail", status == 1 and len(routes) == 3, f"three stale mentions fail the lint ({len(routes)} reported)")
    (root / "README.md").write_bytes(b"# Project\n")
    (root / "docs" / "guide.md").write_bytes(b"# Guide\n")
    status, lines = run(root)
    expect("lint_clean", status == 0 and lines[-1].endswith("problems=0"), "updated routes leave no problems")
    (root / "README.md").write_bytes(b"# Project\n\nSee old.md.\n")
    (root / "old.md").write_bytes(b"# New old\n")
    status, _ = run(root)
    expect("lint_restored", status == 0, "a path that exists again at its original place is not reported")
    (root / "old.md").unlink()
    (root / "README.md").write_bytes(b"# Project\n")
    (task / "recycle" / "Project" / "old.md").write_bytes(b"changed\n")
    status, lines = run(root)
    expect("lint_hash", status == 1 and any("recycle_hash" in line and "changed since it was recycled" in line for line in lines), "a recycled file that changed is reported through recycle.py's check")
    for code, condition, detail in results:
        print(f"{'PASSED' if condition else 'FAILED':8} {code}: {detail}")
    failed = sum(1 for _, condition, _ in results if not condition)
    print(f"SUMMARY passed={len(results) - failed} failed={failed} skipped=0 not-run=0")
    return 1 if failed else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample files")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    parser.add_argument("--root", type=Path, help="the context root; its work root holds the task folders")
    parser.add_argument("--work-root", type=Path, help="the work root, relative to --root unless absolute (default: work)")
    parser.add_argument("--also-root", type=Path, action="append", default=[], help="another workspace root whose files may have been recycled; repeatable")
    parser.add_argument("--exclude", action="append", default=[], help="another folder name never to walk, such as a credentials folder; repeatable")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        if args.work is None:
            print("REFUSED  --self-test needs --work")
            return 2
        return run_self_test(args.work)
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
