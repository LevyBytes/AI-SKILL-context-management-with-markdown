#!/usr/bin/env python3
"""Recycle project files into a task folder instead of deleting them, and verify what a task folder holds.

move prints a plan unless --apply is given, which moves the files. Each file goes to <task>/recycle/<root folder name>/<path relative to the root>, and its SHA-256 is appended to <task>/recycle/recycle.sha256.
verify hashes every listed file again and reports the files that changed, are missing or are not listed.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
from pathlib import Path

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "custom_lint_recycle",
    "usage": "references/recycling.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

HASH_FILE = "recycle.sha256"


class Refused(Exception):
    pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def absolute(path: Path) -> Path:
    return Path(os.path.normpath(os.path.abspath(path)))


def within(parent: Path, child: Path) -> bool:
    parent_text = os.path.normcase(str(absolute(parent)))
    child_text = os.path.normcase(str(absolute(child)))
    return child_text == parent_text or child_text.startswith(parent_text.rstrip("\\/") + os.sep)


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def files_under(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    found: list[Path] = []
    for current, directories, names in os.walk(path):
        for name in [*directories, *names]:
            if is_link(Path(current, name)):
                raise Refused(f"{Path(current, name)} is a link or junction; change the link by hand")
        found.extend(Path(current, name) for name in names)
    return sorted(found)


def plan_moves(root: Path, task: Path, paths: list[Path]) -> list[tuple[Path, Path, list[tuple[Path, str]]]]:
    root = absolute(root)
    task = absolute(task)
    if not root.is_dir():
        raise Refused(f"root {root} is not a folder")
    recycle = task / "recycle"
    moves = []
    seen: set[str] = set()
    for value in paths:
        source = absolute(value)
        if not within(root, source) or source == root:
            raise Refused(f"{source} is not inside the root {root}")
        if within(task, source):
            raise Refused(f"{source} is inside the task folder {task}")
        if is_link(source):
            raise Refused(f"{source} is a link or junction; change the link by hand")
        if not source.exists():
            raise Refused(f"{source} does not exist")
        relative = source.relative_to(root)
        target = recycle / root.name / relative
        key = os.path.normcase(str(target))
        if key in seen or any(within(Path(other), target) or within(target, Path(other)) for other in seen):
            raise Refused(f"{source} overlaps another path in this call")
        seen.add(key)
        if target.exists():
            raise Refused(f"{target} already exists in the recycle folder")
        hashes = [(item, sha256(item)) for item in files_under(source)]
        moves.append((source, target, hashes))
    return moves


def run_move(root: Path, task: Path, paths: list[Path], apply: bool, out=print) -> int:
    try:
        moves = plan_moves(root, task, paths)
    except Refused as exc:
        out(f"REFUSED  {exc}; nothing was moved")
        return 1
    recycle = absolute(task) / "recycle"
    for source, target, hashes in moves:
        out(f"RECYCLE  {source} -> {target} ({len(hashes)} files)")
    if not apply:
        out("PLAN     nothing written; rerun with --apply to move these files")
        return 0
    lines = []
    for source, target, hashes in moves:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        for item, digest in hashes:
            moved = target if source.is_file() or item == source else target / item.relative_to(source)
            if sha256(moved) != digest:
                out(f"FAILED   {moved} changed while it was moved")
                return 1
            lines.append(f"{digest}  {moved.relative_to(recycle).as_posix()}\n")
    with (recycle / HASH_FILE).open("ab") as handle:
        handle.write("".join(lines).encode("utf-8"))
    out(f"MOVED    {len(moves)} paths, {len(lines)} files; hashes appended to {recycle / HASH_FILE}")
    return 0


def verify(task: Path) -> list[str]:
    recycle = absolute(task) / "recycle"
    listing = recycle / HASH_FILE
    if not listing.is_file():
        return [f"{listing} is missing"]
    problems = []
    listed: set[str] = set()
    for number, line in enumerate(listing.read_text(encoding="utf-8").splitlines(), 1):
        digest, separator, name = line.partition("  ")
        if not separator or len(digest) != 64:
            problems.append(f"line {number} is not '<sha256>  <path>'")
            continue
        listed.add(os.path.normcase(name))
        path = recycle / name
        if not path.is_file():
            problems.append(f"{name} is listed but missing")
        elif sha256(path) != digest:
            problems.append(f"{name} changed since it was recycled")
    for path in sorted(item for item in recycle.rglob("*") if item.is_file() and item.name != HASH_FILE):
        if os.path.normcase(path.relative_to(recycle).as_posix()) not in listed:
            problems.append(f"{path.relative_to(recycle).as_posix()} is not listed")
    return problems


def run_verify(task: Path, out=print) -> int:
    problems = verify(task)
    for problem in problems:
        out(f"FAILED   {problem}")
    out(f"SUMMARY  problems={len(problems)}")
    return 1 if problems else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    move = commands.add_parser("move", help="move files into the task folder's recycle folder")
    move.add_argument("--root", type=Path, required=True, help="the workspace root the paths belong to")
    move.add_argument("--task", type=Path, required=True, help="the current task folder")
    move.add_argument("--apply", action="store_true", help="move the files; without it, only print the plan")
    move.add_argument("paths", nargs="+", type=Path)
    check = commands.add_parser("verify", help="hash a task folder's recycled files again and report what changed")
    check.add_argument("--task", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print(f"FAILED   python_version: Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    args = parse_args(argv)
    if args.command == "move":
        return run_move(args.root, args.task, args.paths, args.apply)
    if args.command == "verify":
        return run_verify(args.task)
    print("FAILED   arguments: choose move or verify")
    return 2


if __name__ == "__main__":
    sys.exit(main())
