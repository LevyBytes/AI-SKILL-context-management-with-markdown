#!/usr/bin/env python3
"""Tests for scripts/testing/self_tests.py."""

from __future__ import annotations

import contextlib
import io
import os
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("testing/self_tests.py")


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
        # A test file runs on its own; one that only holds helpers, or that another program must start, is none.
        "tests/test_helpers.py": "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).parents[1]))\n"
                                 "from lib.helpers import VALUE\nif __name__ == '__main__':\n    sys.exit(len(sys.argv) - VALUE)\n",
        "tests/test_other_runner.py": "def test_a():\n    pass\n",
        "tests/samples.py": "if __name__ == '__main__':\n    pass\n",
        ".gitignore": "ignored/\n*.log\n",
    }
    for path, text in sample.items():
        (base / path).parent.mkdir(parents=True, exist_ok=True)
        (base / path).write_text(text, encoding="utf-8", newline="\n")
    temp = work / "temp"
    temp.mkdir()
    results: list[tuple[str, bool, str]] = []

    def expect(name: str, ok: bool, detail: str) -> None:
        results.append((name, ok, detail))

    files = S.files_of(base, S.skipped_folders(base, []))
    tests = [p for p in files if S.is_test(base, p)]
    expect("finds_tests", tests == ["fails.py", "loads_tool.py", "reads_data.py", "uses_helpers.py", "tests/test_helpers.py"],
           f"test files that run on their own and scripts with --self-test, without ignored/ (from .gitignore) or secrets/: {tests}")
    cases = [({"lib/helpers.py"}, ["loads_tool.py", "uses_helpers.py", "tests/test_helpers.py"], [], "an imported module "
              "runs its importers, and a script that names one"),
             ({"data.json"}, ["reads_data.py"], [], "a data file runs the script whose code names it"),
             ({"README.md"}, [], ["README.md"], "a file named only in a docstring runs nothing"),
             ({"fails.py", "new/notes.md"}, ["fails.py"], ["new/notes.md"], "a changed test runs itself")]
    for changed, want, uncovered, detail in cases:
        got = S.select(base, files, changed)
        expect(f"select_{sorted(changed)[0].replace('/', '_').replace('.', '_')}", got == (want, uncovered),
               f"{detail}: {got}")
    status = (b" M sub/lib/helpers.py\0?? sub/new.py\0R  sub/renamed.py\0sub/old.py\0 D sub/gone.py\0"
              b"M  other/outside.py\0")
    parsed = S.changed_from_status(status, "sub/")
    expect("git_status", parsed == {"lib/helpers.py", "new.py", "renamed.py", "old.py", "gone.py"},
           f"modified, new, renamed (both paths) and deleted files under the root's prefix: {sorted(parsed)}")
    with mock.patch.dict(os.environ, dict.fromkeys(S.TEMP_VARIABLES, str(temp))):
        saved = S.find_git
        S.find_git = lambda: "git"
        try:
            fake = {("rev-parse", "--show-prefix"): b"\n", ("status", "--porcelain=v1", "-z", "--untracked-files=all"):
                    b" M data.json\0"}
            lines: list[str] = []
            code = S.run(base, S.changed_by_git(base, lambda args: fake[tuple(args)]), [], lines.append)
            expect("changed_runs_one", code == 0 and any(l.startswith("PASSED   reads_data.py") for l in lines)
                   and sum(l.startswith(("PASSED", "FAILED")) for l in lines) == 1, f"--changed with Git replaced: {lines}")
            S.find_git = lambda: None
            try:
                S.changed_by_git(base)
                expect("no_git_refused", False, "no refusal without Git")
            except S.Refused as error:
                expect("no_git_refused", "--files" in str(error), str(error))
        finally:
            S.find_git = saved
        lines = []
        code = S.run(base, None, [], lines.append)
        expect("full_run", code == 1 and any(l.startswith("FAILED   fails.py: exit 3") for l in lines)
               and lines[-1] == "SUMMARY  tests=5 passed=4 failed=1", f"every test, one failing: {lines[-1]}")
        left = sorted(p.name for p in temp.rglob("*.txt"))
        expect("failed_output_kept", left == ["001_fails.txt"], f"only the output of a failed test stays in the temp folder: {left}")
        lines = []
        code = S.run(base, {"README.md"}, [], lines.append)
        expect("nothing_to_run", code == 0 and lines[-1].startswith("SUMMARY  tests=0"), f"{lines}")
    skill = work / "skill"
    (skill / "scripts").mkdir(parents=True)
    (skill / "SKILL.md").write_text("# Sample\n", encoding="utf-8", newline="\n")
    for name, given, words in (("no_temp_folder", {}, "set TMPDIR, TEMP or TMP"),
                               ("temp_folder_missing", {"TEMP": str(work / "none")}, "TEMP names"),
                               ("temp_in_a_skill", {"TMP": str(skill / "scripts")}, "inside the skill"),
                               ("temp_is_the_codebase", {"TMPDIR": str(base)}, "inside the codebase")):
        lines, shown = [], io.StringIO()
        with mock.patch.dict(os.environ, given), contextlib.redirect_stdout(shown):
            for variable in set(S.TEMP_VARIABLES) - set(given):
                os.environ.pop(variable, None)
            code = S.main(["--root", str(base)])
        said = shown.getvalue()
        expect(name, code == 2 and said.startswith("WARNING  no test ran: ") and words in said and said.count("\n") == 1, said.strip())
    failed = 0
    for name, ok, detail in results:
        failed += not ok
        print(f"{'PASSED' if ok else 'FAILED':8} {name}: {detail}")
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
