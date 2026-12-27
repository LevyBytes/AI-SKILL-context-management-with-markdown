#!/usr/bin/env python3
"""Run the self-tests of a codebase's scripts: all of them, or only those that new and modified files can affect.

A test is a file test_<name>.py in a folder named tests that runs on its own, or a script with a --self-test option, which
runs as `<script> --self-test --work <its own empty folder>`. They run one at a time, hidden. Folders named in the root's
.gitignore, and .git, secrets, node_modules and __pycache__, are skipped.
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
NAMED = re.compile(r"""["']([^"'\s]+\.[A-Za-z0-9]+)["']""")


class Refused(Exception):
    pass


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


def runs_itself(text: str) -> bool:
    """Whether a file does something of its own when Python starts it: an if outside every function that compares __name__ with
    "__main__", however it is written. A file that cannot be read as Python counts when it names both, so that its run shows the error."""
    try:
        tests = [ast.walk(node.test) for node in ast.parse(text).body if isinstance(node, ast.If)]
    except (SyntaxError, ValueError):
        return "__name__" in text and "__main__" in text
    return any({"__name__", "__main__"} <= {getattr(part, "id", None) or getattr(part, "value", None) for part in parts
                                            if isinstance(part, (ast.Name, ast.Constant))} for parts in tests)


def is_test(root: Path, path: str) -> bool:
    """A test file that runs its tests when started, or a script with a --self-test option."""
    if not path.endswith(".py"):
        return False
    text = (root / path).read_text(encoding="utf-8", errors="replace")
    return runs_itself(text) if is_test_file(path) else bool(re.search(r"""(["'])--self-test\1""", text))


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
    failed = 0
    for number, test in enumerate(tests, 1):
        folder = work / f"{number:03d}_{Path(test).stem}"
        folder.mkdir(parents=True)
        started = time.monotonic()
        words = [] if is_test_file(test) else ["--self-test", "--work", str(folder / "work")]
        try:
            done = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(root / test), *words], capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT, creationflags=HIDDEN, cwd=root)
            code, output = done.returncode, done.stdout + done.stderr
        except subprocess.TimeoutExpired as error:
            code, output = "timeout", f"stopped after {TIMEOUT} seconds\n{error.stdout or ''}"
        (folder / "output.txt").write_text(str(output), encoding="utf-8", newline="\n")
        seconds = time.monotonic() - started
        if code == 0:
            out(f"PASSED   {test}: {seconds:.0f} s")
        else:
            failed += 1
            last = [line for line in str(output).splitlines() if line.strip()][-1:] or ["no output"]
            out(f"FAILED   {test}: exit {code} after {seconds:.0f} s; {last[0][:160]}; see {folder / 'output.txt'}")
    out(f"SUMMARY  tests={len(tests)} passed={len(tests) - failed} failed={failed}")
    return 1 if failed else 0


def run(root: Path, work: Path, changed: set[str] | None, exclude: list[str], out=print) -> int:
    root, work = Path(os.path.abspath(root)), Path(os.path.abspath(work))
    if not root.is_dir():
        raise Refused(f"{root} is not a folder")
    if work.exists() and any(work.iterdir()):
        raise Refused(f"{work} is not empty; give a new folder for the test output")
    if work == root or root in work.parents and work.relative_to(root).parts[0] not in skipped_folders(root, exclude):
        raise Refused(f"{work} is inside the codebase; give a folder outside it or in an ignored one")
    files = files_of(root, skipped_folders(root, exclude))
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
    work.mkdir(parents=True, exist_ok=True)
    return run_tests(root, tests, work, out)


# Self-test over a sample codebase. Git is replaced by sample status output, so no Git runs.

def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    if work.exists() and any(work.iterdir()):
        print(f"FAILED   self_test_work: {work} is not empty")
        return 2
    base = work / "codebase"
    sample = {
        "lib/helpers.py": "VALUE = 1\n",
        "lib/__init__.py": "",
        # Tests run with -I, which leaves a script's folder off sys.path, so the sample adds it as real scripts do.
        "uses_helpers.py": 'import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).parent))\n'
                           'from lib.helpers import VALUE\n'
                           'sys.exit(0 if "--self-test" in sys.argv and VALUE == 1 else 1)\n',
        "reads_data.py": 'import sys\nDATA = "data.json"\nsys.exit(0 if "--self-test" in sys.argv else 1)\n',
        "data.json": "{}\n",
        "fails.py": 'import sys\nsys.exit(3 if "--self-test" in sys.argv else 0)\n',
        "loads_tool.py": '"""Mentions README.md only here."""\nimport sys\nTOOL = "uses_helpers.py"\n'
                         'sys.exit(0 if "--self-test" in sys.argv else 1)\n',
        "README.md": "# Sample\n",
        "ignored/hidden.py": 'import sys\nsys.exit(0 if "--self-test" in sys.argv else 1)\n',
        "secrets/key.py": 'import sys\nsys.exit(0 if "--self-test" in sys.argv else 1)\n',
        "tests/test_tool.py": 'import sys\nTOOL = "notes.txt"\nif __name__ == "__main__":\n    sys.exit(len(sys.argv) - 1)\n',
        "tests/test_words.py": "WORDS = 1\n",
        "tests/test_tight.py": 'import sys\nif __name__=="__main__":sys.exit(0)\n',
        "tests/test_turned.py": "import sys\nif ('__main__' == __name__):\n    sys.exit(0)\n",
        "tests/test_named.py": '"""Run it by hand: if __name__ == is missing."""\nNAME = __name__\nif NAME:\n    MAIN = "__main__"\n',
        "single.py": "import sys\nsys.exit(0 if '--self-test' in sys.argv else 1)\n",
        "notes.txt": "x\n",
        ".gitignore": "ignored/\n*.log\n",
    }
    for path, text in sample.items():
        (base / path).parent.mkdir(parents=True, exist_ok=True)
        (base / path).write_text(text, encoding="utf-8", newline="\n")
    results: list[tuple[str, bool, str]] = []

    def expect(name: str, ok: bool, detail: str) -> None:
        results.append((name, ok, detail))

    files = files_of(base, skipped_folders(base, []))
    tests = [p for p in files if is_test(base, p)]
    expect("finds_tests", tests == ["fails.py", "loads_tool.py", "reads_data.py", "single.py", "uses_helpers.py", "tests/test_tight.py",
                                    "tests/test_tool.py", "tests/test_turned.py"],
           "scripts with --self-test and test files that run on their own, however their code is spaced and quoted, "
           f"without ignored/ (from .gitignore) or secrets/: {tests}")
    cases = [({"lib/helpers.py"}, ["loads_tool.py", "uses_helpers.py"], [], "an imported module runs its importer, "
              "and a script that names the importer"),
             ({"data.json"}, ["reads_data.py"], [], "a data file runs the script whose code names it"),
             ({"README.md"}, [], ["README.md"], "a file named only in a docstring runs nothing"),
             ({"notes.txt"}, ["tests/test_tool.py"], [], "a file that a test file's code names runs that test file"),
             ({"fails.py", "new/notes.md"}, ["fails.py"], ["new/notes.md"], "a changed test runs itself")]
    for changed, want, uncovered, detail in cases:
        got = select(base, files, changed)
        expect(f"select_{sorted(changed)[0].replace('/', '_').replace('.', '_')}", got == (want, uncovered),
               f"{detail}: {got}")
    status = (b" M sub/lib/helpers.py\0?? sub/new.py\0R  sub/renamed.py\0sub/old.py\0 D sub/gone.py\0"
              b"M  other/outside.py\0")
    parsed = changed_from_status(status, "sub/")
    expect("git_status", parsed == {"lib/helpers.py", "new.py", "renamed.py", "old.py", "gone.py"},
           f"modified, new, renamed (both paths) and deleted files under the root's prefix: {sorted(parsed)}")
    saved = globals()["find_git"]
    globals()["find_git"] = lambda: "git"
    try:
        fake = {("rev-parse", "--show-prefix"): b"\n", ("status", "--porcelain=v1", "-z", "--untracked-files=all"):
                b" M data.json\0"}
        lines: list[str] = []
        code = run(base, work / "changed", changed_by_git(base, lambda args: fake[tuple(args)]), [], lines.append)
        expect("changed_runs_one", code == 0 and any(l.startswith("PASSED   reads_data.py") for l in lines)
               and sum(l.startswith(("PASSED", "FAILED")) for l in lines) == 1, f"--changed with Git replaced: {lines}")
        globals()["find_git"] = lambda: None
        try:
            changed_by_git(base)
            expect("no_git_refused", False, "no refusal without Git")
        except Refused as error:
            expect("no_git_refused", "--files" in str(error), str(error))
    finally:
        globals()["find_git"] = saved
    lines = []
    code = run(base, work / "all", None, [], lines.append)
    expect("full_run", code == 1 and any(l.startswith("FAILED   fails.py: exit 3") for l in lines)
           and any(l.startswith("PASSED   tests/test_tool.py") for l in lines)
           and lines[-1] == "SUMMARY  tests=8 passed=7 failed=1", f"every test, one failing, a test file without arguments: {lines[-1]}")
    lines = []
    code = run(base, work / "none", {"README.md"}, [], lines.append)
    expect("nothing_to_run", code == 0 and lines[-1].startswith("SUMMARY  tests=0"), f"{lines}")
    try:
        run(base, base / "inside", None, [], print)
        expect("work_inside_refused", False, "a work folder inside the codebase was accepted")
    except Refused as error:
        expect("work_inside_refused", True, str(error))
    failed = 0
    for name, ok, detail in results:
        failed += not ok
        print(f"{'PASSED' if ok else 'FAILED':8} {name}: {detail}")
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, help="the codebase's folder")
    parser.add_argument("--work", type=Path, help="a new empty folder for each test's output, outside the codebase")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--changed", action="store_true", help="run only tests that new and modified files affect, "
                        "as Git reports them")
    choice.add_argument("--files", nargs="+", help="run only tests these files affect, paths relative to --root")
    parser.add_argument("--exclude", nargs="*", default=[], help="more folder names to skip")
    parser.add_argument("--self-test", action="store_true", help="run this script's own checks on a sample codebase")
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
    if args.root is None or args.work is None:
        print("FAILED   arguments: give --root and --work, or --self-test --work <folder>")
        return 2
    try:
        changed = changed_by_git(args.root) if args.changed else (
            {p.replace("\\", "/").removeprefix("./") for p in args.files} if args.files else None)
        return run(args.root, args.work, changed, args.exclude)
    except Refused as error:
        print(f"FAILED   {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
