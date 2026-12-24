# Self-tests

Open when running or writing a codebase's tests, or when a test warns about the temp folder: every test before a first deployment, or afterward only the tests that new and modified files affect.

## What runs

The skill keeps its tests in `scripts/tests/`, one file for each script: `test_blockers.py` tests `blockers.py`. A project's copies of the scripts hold no test code.

[`scripts/testing/self_tests.py`](../scripts/testing/self_tests.py) runs the tests of any codebase, one at a time, hidden, with the Python that runs the runner and at most 15 minutes each. It counts as a test:

- a file `test_<name>.py` in a folder named `tests` that runs its tests when Python starts it, through `if __name__ == "__main__"`;
- any other script with a `--self-test` option, which it runs as `<script> --self-test --work <its own empty folder>`.

It searches the codebase without these folders: each plain folder line of the root's `.gitignore`, such as `work/`; each name `--exclude` gives; and `.git`, `secrets`, `node_modules`, `__pycache__`, `.venv` and `venv`.

On Windows, `scripts/tests/test_setup.ps1` tests `setup.ps1`. It runs in PowerShell and not through the runner, as [Master setup](master-setup.md#tests) shows.

## The temp folder

Tests write only in the folder that the environment's `TMPDIR`, `TEMP` or `TMP` names, the first that is set, so each terminal, venv or agent can have its own. Each test makes a new folder there and removes it afterwards; a sample file that another program holds open does not fail the test. Nothing is ever written inside a skill.

No test runs, and a `WARNING` says why, when none of the three is set, when the folder does not exist, or when it is inside a skill or is the codebase itself.

## Only what changed

- `--changed` asks Git for the new, modified, renamed and deleted files under the root, with `git status --porcelain=v1 -z --untracked-files=all`: staged, unstaged and untracked files count, and ignored ones do not. A rename counts both names. It needs Git on PATH.
- `--files <path>...` names the changed files instead, relative to `--root`, for an agent that runs no Git or a list from elsewhere.
- A test runs when it changed, or when it depends on a changed file directly or through other files. A file depends on another when it imports it as a Python module, or when a string in its code names the other file, such as `"tool_map.py"` or `"universal-defaults.md"`. A file named only in a docstring or a comment is not a dependency.
- Each changed file is listed as `CHANGED`, and one that no test depends on as `NOT RUN`. With no test to run, the runner exits 0.

## Commands

[`scripts/testing/self_tests.py`](../scripts/testing/self_tests.py) needs Python 3.12 or newer and only the standard library. It starts Python for each test, and Git for `--changed`. In a project, its copy is `context/scripts/self_tests.py`, and the root is the project folder.

```sh
python scripts/testing/self_tests.py --root <codebase>
python scripts/testing/self_tests.py --root <codebase> --changed
python scripts/testing/self_tests.py --root <codebase> --files <path>...
python scripts/tests/test_<script>.py
```

## Output and exit codes

- `PASSED <test>: <seconds> s` or `FAILED <test>: exit <code> after <seconds> s; <last output line>; see <output file>`, then `SUMMARY tests=<n> passed=<n> failed=<n>`.
- Exit 0 when every test passed or none was needed, 1 when a test failed, and 2 for a bad argument, no usable temp folder, or Git missing or failing.
- The output of a failed test stays in the temp folder, in the file its line names.
- `scripts/tests/test_self_tests.py` checks the runner on a sample codebase, with Git replaced by sample status output.
