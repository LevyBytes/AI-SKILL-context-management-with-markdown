#!/usr/bin/env python3
"""Run a codebase's tests: all of them, or only those that new and modified files can affect.

A test is a file test_<name>.py in a folder named tests that runs on its own, or a script with a --self-test option, which
runs as `<script> --self-test --work <its own empty folder>`. They run one at a time, hidden, and write only in the folder
that the environment's temp variable names, TMPDIR, TEMP or TMP; without one, no test runs and a warning says so. Folders
named in the root's .gitignore, and .git, secrets, node_modules and __pycache__, are skipped.
--changed asks Git for every new, modified, renamed or deleted file under the root (staged, unstaged and untracked);
--files names them instead, without Git. A test then runs when it changed or depends on a changed file, directly or
through other files: a Python import, or a string in the code naming the file, such as "tool_map.py" or
"universal-defaults.md". A changed file no test depends on is reported as not covered.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/self-tests.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ALWAYS_SKIPPED = {".git", "secrets", "node_modules", "__pycache__", ".venv", "venv"}
CODE = {".py", ".ps1", ".psm1", ".mjs", ".js", ".cjs", ".ts", ".sh", ".cmd"}
TIMEOUT = 900
TEMP_VARIABLES = ("TMPDIR", "TEMP", "TMP")   # in the order Python's tempfile reads them
NAMED = re.compile(r"""["']([^"'\s]+\.[A-Za-z0-9]+)["']""")


class Refused(Exception):
    pass


class NoTempFolder(Refused):
    pass


def temp_folder(root: Path) -> Path:
    """The folder that the environment names for temporary files, for the tests of the codebase at root."""
    given = next((name for name in TEMP_VARIABLES if os.environ.get(name)), None)
    if given is None:
        raise NoTempFolder(f"no test ran: set {', '.join(TEMP_VARIABLES[:-1])} or {TEMP_VARIABLES[-1]} to the folder for "
                           "temporary files, which the tests write in")
    folder = Path(os.path.realpath(os.environ[given]))
    if not folder.is_dir():
        raise NoTempFolder(f"no test ran: {given} names {folder}, which is not a folder")
    skill = next((place for place in (folder, *folder.parents) if (place / "SKILL.md").is_file()), None)
    if skill is not None or folder == Path(os.path.realpath(root)):
        raise NoTempFolder(f"no test ran: {given} names {folder}, inside the {'skill' if skill else 'codebase'}; tests "
                           "write nothing there")
    return folder


# Which files the codebase holds, and which of its scripts are tests.

def skipped_folders(root: Path, extra: list[str]) -> set[str]:
    """Folder names never searched: the fixed ones, --exclude, and plain folder lines of the root's .gitignore."""
    names = set(ALWAYS_SKIPPED) | set(extra)
    ignore = root / ".gitignore"
    if ignore.is_file():
        for line in ignore.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip().strip("/")
            if line and not line.startswith("#") and not set(line) & set("*?[]!/\\"):
                names.add(line)
    return names


def files_of(root: Path, skipped: set[str]) -> list[str]:
    found = []
    for folder, folders, names in os.walk(root):
        folders[:] = sorted(f for f in folders if f not in skipped)
        base = Path(folder)
        found += [(base / n).relative_to(root).as_posix() for n in sorted(names)]
    return found


def is_test_file(path: str) -> bool:
    return Path(path).name.startswith("test_") and Path(path).parent.name == "tests"


def is_test(root: Path, path: str) -> bool:
    """A test file that runs its tests when started, or a script with a --self-test option."""
    if not path.endswith(".py"):
        return False
    text = (root / path).read_text(encoding="utf-8", errors="replace")
    return bool(re.search(r"^if __name__ == ", text, re.M)) if is_test_file(path) else '"--self-test"' in text


# What each code file depends on: Python imports, and strings in code that name another file.

def named_in(root: Path, path: str) -> tuple[set[str], set[str]]:
    """The module names a file imports and the file names its code strings hold (docstrings and comments left out)."""
    text = (root / path).read_text(encoding="utf-8", errors="replace")
    if not path.endswith(".py"):
        return set(), {Path(s.replace("\\", "/")).name for s in NAMED.findall(text)}
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set(), {Path(s.replace("\\", "/")).name for s in NAMED.findall(text)}
    modules, names, docstrings = set(), set(), set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            docstrings.add(id(body[0].value))
    package = Path(path).parent
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = (package.joinpath(*[".."] * (node.level - 1)).as_posix() + "/") if node.level else ""
            module = base + (node.module or "").replace(".", "/") if node.level else (node.module or "")
            modules.add(module)
            modules |= {f"{module}.{alias.name}" if not node.level else f"{module}/{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            for piece in re.split(r"[\s,;|]+", node.value):
                name = Path(piece.replace("\\", "/")).name
                if "." in name.strip("."):
                    names.add(name)
    return modules, names


def depends(root: Path, files: list[str], changed: set[str]) -> dict[str, set[str]]:
    """For each code file, the files it depends on, among the codebase's files and the changed ones."""
    every = set(files) | changed
    by_name: dict[str, set[str]] = {}
    by_module: dict[str, set[str]] = {}
    for path in every:
        by_name.setdefault(Path(path).name, set()).add(path)
        if path.endswith(".py"):
            stem = path[:-3]
            parts = stem.split("/")
            for start in range(len(parts)):
                by_module.setdefault(".".join(parts[start:]), set()).add(path)
                by_module.setdefault("/".join(parts[start:]), set()).add(path)
    graph = {}
    for path in files:
        if Path(path).suffix not in CODE:
            continue
        modules, names = named_in(root, path)
        found = set()
        for module in modules:
            key = os.path.normpath(module).replace("\\", "/").lstrip("./") if "/" in module else module
            found |= by_module.get(key, set()) | by_module.get(key.replace(".", "/"), set())
        for name in names:
            found |= by_name.get(name, set())
        graph[path] = found - {path}
    return graph


def select(root: Path, files: list[str], changed: set[str]) -> tuple[list[str], list[str]]:
    """The tests to run for these changed files, and the changed files no test depends on."""
    graph = depends(root, files, changed)
    affected = set(changed)
    grew = True
    while grew:
        grew = False
        for path, needs in graph.items():
            if path not in affected and needs & affected:
                affected.add(path)
                grew = True
    tests = [p for p in files if p in affected and is_test(root, p)]
    reach = {p for t in tests for p in closure(graph, t)} | set(tests)
    return tests, sorted(changed - reach)


def closure(graph: dict[str, set[str]], start: str) -> set[str]:
    seen, todo = set(), [start]
    while todo:
        for need in graph.get(todo.pop(), set()):
            if need not in seen:
                seen.add(need)
                todo.append(need)
    return seen


# New and modified files from Git: status lists staged, unstaged and untracked files, never ignored ones.

def find_git() -> str | None:
    return shutil.which("git")


def git_output(git: str, root: Path, args: list[str]) -> bytes:
    done = subprocess.run([git, "-C", str(root), *args], capture_output=True, creationflags=HIDDEN, timeout=120)
    if done.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed: {done.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return done.stdout


def changed_from_status(status: bytes, prefix: str) -> set[str]:
    """Paths under the root from `git status --porcelain=v1 -z`, whose paths start at the repository's top folder.
    A rename or copy lists its new path, then its old one; both count, since code may still name the old file."""
    fields = status.decode("utf-8", "replace").split("\0")
    paths, index = [], 0
    while index < len(fields):
        entry = fields[index]
        index += 1
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if entry[0] in "RC" or entry[1] in "RC":
            paths.append(fields[index])
            index += 1
    return {p[len(prefix):] for p in paths if p.startswith(prefix) and not p.endswith("/")}


def changed_by_git(root: Path, git_run=None) -> set[str]:
    git = find_git()
    if git is None:
        raise Refused("Git was not found on PATH; pass --files with the changed files instead")
    run = git_run or (lambda args: git_output(git, root, args))
    prefix = run(["rev-parse", "--show-prefix"]).decode("utf-8", "replace").strip()
    return changed_from_status(run(["status", "--porcelain=v1", "-z", "--untracked-files=all"]), prefix)


# Running the tests.

def run_tests(root: Path, tests: list[str], work: Path, out=print) -> int:
    """Run each test, and keep the output of one that fails in the work folder."""
    failed = 0
    for number, test in enumerate(tests, 1):
        name = f"{number:03d}_{Path(test).stem}"
        command = [sys.executable, "-X", "utf8", "-I", "-B", str(root / test)]
        if not is_test_file(test):
            command += ["--self-test", "--work", str(work / name)]
        started = time.monotonic()
        try:
            done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=TIMEOUT, creationflags=HIDDEN, cwd=root)
            code, output = done.returncode, done.stdout + done.stderr
        except subprocess.TimeoutExpired as error:
            code, output = "timeout", f"stopped after {TIMEOUT} seconds\n{error.stdout or ''}"
        seconds = time.monotonic() - started
        if code == 0:
            out(f"PASSED   {test}: {seconds:.0f} s")
        else:
            failed += 1
            report = work / f"{name}.txt"
            report.write_text(str(output), encoding="utf-8", newline="\n")
            last = [line for line in str(output).splitlines() if line.strip()][-1:] or ["no output"]
            out(f"FAILED   {test}: exit {code} after {seconds:.0f} s; {last[0][:160]}; see {report}")
    out(f"SUMMARY  tests={len(tests)} passed={len(tests) - failed} failed={failed}")
    return 1 if failed else 0


def run(root: Path, changed: set[str] | None, exclude: list[str], out=print) -> int:
    root = Path(os.path.abspath(root))
    if not root.is_dir():
        raise Refused(f"{root} is not a folder")
    temp = temp_folder(root)
    files = [p for p in files_of(root, skipped_folders(root, exclude)) if temp not in Path(os.path.realpath(root / p)).parents]
    if changed is None:
        tests = [p for p in files if is_test(root, p)]
    else:
        tests, uncovered = select(root, files, changed)
        for path in sorted(changed):
            out(f"CHANGED  {path}")
        for path in uncovered:
            out(f"NOT RUN  {path}: no test depends on it")
        if not tests:
            out("SUMMARY  tests=0; no test depends on the changed files")
            return 0
    work = Path(tempfile.mkdtemp(prefix="tests-", dir=temp))
    failed = run_tests(root, tests, work, out)
    if not failed:   # what a failed test left stays, to be looked at
        shutil.rmtree(work, ignore_errors=True)
    return failed


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, required=True, help="the codebase's folder")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--changed", action="store_true", help="run only tests that new and modified files affect, "
                        "as Git reports them")
    choice.add_argument("--files", nargs="+", help="run only tests these files affect, paths relative to --root")
    parser.add_argument("--exclude", nargs="*", default=[], help="more folder names to skip")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print(f"FAILED   python_version: Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    args = parse_args(argv)
    try:
        changed = changed_by_git(args.root) if args.changed else (
            {p.replace("\\", "/").removeprefix("./") for p in args.files} if args.files else None)
        return run(args.root, changed, args.exclude)
    except NoTempFolder as error:
        print(f"WARNING  {error}")
        return 2
    except Refused as error:
        print(f"FAILED   {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
