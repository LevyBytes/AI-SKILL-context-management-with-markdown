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
import tempfile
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


def run_self_test(work: Path) -> int:
    work = absolute(work)
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="recycle-self-test-", dir=work))
    results: list[tuple[str, bool, str]] = []
    quiet: list[str] = []

    def check(name: str, test) -> None:
        try:
            results.append((name, True, test()))
        except Exception as exc:  # a failed check is reported, not raised
            results.append((name, False, f"{type(exc).__name__}: {exc}"))

    try:
        root = temporary / "Project"
        task = root / "work" / "202601011200_cleanup"
        (root / "docs" / "old").mkdir(parents=True)
        task.mkdir(parents=True)
        (root / "docs" / "stale.md").write_bytes(b"stale\n")
        (root / "docs" / "old" / "a.md").write_bytes(b"a\n")
        (root / "docs" / "old" / "b.md").write_bytes(b"b\n")
        (root / "keep.md").write_bytes(b"keep\n")
        outside = temporary / "outside.md"
        outside.write_bytes(b"outside\n")

        def dry_run() -> str:
            code = run_move(root, task, [root / "docs" / "stale.md"], False, quiet.append)
            assert code == 0 and (root / "docs" / "stale.md").is_file() and not (task / "recycle").exists()
            return "a plan moves and writes nothing"

        def move_file() -> str:
            code = run_move(root, task, [root / "docs" / "stale.md"], True, quiet.append)
            target = task / "recycle" / "Project" / "docs" / "stale.md"
            assert code == 0 and not (root / "docs" / "stale.md").exists() and target.read_bytes() == b"stale\n"
            line = (task / "recycle" / HASH_FILE).read_text(encoding="utf-8")
            assert line == f"{hashlib.sha256(b'stale' + bytes([10])).hexdigest()}  Project/docs/stale.md\n"
            return "a file moves to recycle/<root>/<relative path> with its hash line"

        def move_folder() -> str:
            code = run_move(root, task, [root / "docs" / "old"], True, quiet.append)
            names = [line.split("  ", 1)[1] for line in (task / "recycle" / HASH_FILE).read_text(encoding="utf-8").splitlines()]
            assert code == 0 and not (root / "docs" / "old").exists()
            assert names == ["Project/docs/stale.md", "Project/docs/old/a.md", "Project/docs/old/b.md"]
            return "a folder moves whole, with one hash line per file"

        def verify_passes() -> str:
            assert verify(task) == []
            return "verify hashes every listed file again"

        def lf_listing() -> str:
            data = (task / "recycle" / HASH_FILE).read_bytes()
            assert b"\r" not in data and data.endswith(b"\n") and not data.startswith(b"\xef\xbb\xbf")
            return "the hash list is LF without a BOM"

        def existing_target() -> str:
            (root / "docs" / "stale.md").write_bytes(b"new\n")
            code = run_move(root, task, [root / "docs" / "stale.md"], True, quiet.append)
            assert code == 1 and (root / "docs" / "stale.md").read_bytes() == b"new\n"
            return "a path already in the recycle folder is refused"

        def all_or_nothing() -> str:
            code = run_move(root, task, [root / "keep.md", outside], True, quiet.append)
            assert code == 1 and (root / "keep.md").is_file() and outside.is_file()
            return "one refused path leaves every path in place"

        def refuse_outside() -> str:
            assert run_move(root, task, [outside], True, quiet.append) == 1 and outside.is_file()
            return "a path outside the root is refused"

        def refuse_missing() -> str:
            assert run_move(root, task, [root / "missing.md"], True, quiet.append) == 1
            return "a missing path is refused"

        def refuse_root() -> str:
            assert run_move(root, task, [root], True, quiet.append) == 1 and root.is_dir()
            return "the root itself is refused"

        def refuse_task() -> str:
            assert run_move(root, task, [task / "recycle" / HASH_FILE], True, quiet.append) == 1
            return "a path inside the task folder is refused"

        def refuse_overlap() -> str:
            (root / "pair").mkdir()
            (root / "pair" / "x.md").write_bytes(b"x\n")
            code = run_move(root, task, [root / "pair", root / "pair" / "x.md"], True, quiet.append)
            assert code == 1 and (root / "pair" / "x.md").is_file()
            return "overlapping paths in one call are refused"

        def refuse_link() -> str:
            target = root / "linked"
            target.mkdir()
            link = root / "link"
            if os.name == "nt":
                import _winapi

                _winapi.CreateJunction(str(target), str(link))
            else:
                os.symlink(target, link)
            holder = root / "holder"
            holder.mkdir()
            inner = holder / "inner"
            if os.name == "nt":
                _winapi.CreateJunction(str(target), str(inner))
            else:
                os.symlink(target, inner)
            assert run_move(root, task, [link], True, quiet.append) == 1 and is_link(link)
            assert run_move(root, task, [holder], True, quiet.append) == 1 and is_link(inner)
            return "a link, or a folder holding one, is refused"

        def verify_changed() -> str:
            (task / "recycle" / "Project" / "docs" / "old" / "a.md").write_bytes(b"edited\n")
            assert verify(task) == ["Project/docs/old/a.md changed since it was recycled"]
            return "verify reports a changed file"

        def verify_missing_unlisted() -> str:
            (task / "recycle" / "Project" / "docs" / "old" / "a.md").write_bytes(b"a\n")
            (task / "recycle" / "Project" / "docs" / "old" / "b.md").rename(task / "recycle" / "Project" / "docs" / "old" / "c.md")
            assert verify(task) == ["Project/docs/old/b.md is listed but missing", "Project/docs/old/c.md is not listed"]
            return "verify reports missing and unlisted files"

        for name, test in [
            ("dry_run", dry_run), ("move_file", move_file), ("move_folder", move_folder), ("verify_passes", verify_passes),
            ("lf_listing", lf_listing), ("existing_target", existing_target), ("all_or_nothing", all_or_nothing),
            ("refuse_outside", refuse_outside), ("refuse_missing", refuse_missing), ("refuse_root", refuse_root),
            ("refuse_task", refuse_task), ("refuse_overlap", refuse_overlap), ("refuse_link", refuse_link),
            ("verify_changed", verify_changed), ("verify_missing_unlisted", verify_missing_unlisted),
        ]:
            check(name, test)
    finally:
        for current, directories, _ in os.walk(temporary):
            for name in directories:
                if is_link(Path(current, name)):
                    os.rmdir(Path(current, name)) if os.name == "nt" else os.unlink(Path(current, name))
        if within(work, temporary):
            shutil.rmtree(temporary)
    for name, passed, detail in results:
        print(f"{'PASSED' if passed else 'FAILED':8} {name}: {detail}")
    failed = sum(not passed for _, passed, _ in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample files")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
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
    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --self-test needs --work, an approved folder for its sample files")
            return 2
        return run_self_test(args.work)
    if args.command == "move":
        return run_move(args.root, args.task, args.paths, args.apply)
    if args.command == "verify":
        return run_verify(args.task)
    print("FAILED   arguments: choose move or verify, or --self-test --work <folder>")
    return 2


if __name__ == "__main__":
    sys.exit(main())
