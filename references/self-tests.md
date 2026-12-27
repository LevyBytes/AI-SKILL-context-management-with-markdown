# Self-tests

Open when running a codebase's tests with the self-test runner: every test before a first deployment, or afterward only the tests that new and modified files affect.

## What runs

[`scripts/testing/self_tests.py`](../scripts/testing/self_tests.py) runs a codebase's tests one at a time, hidden, with the Python that runs the runner and at most 15 minutes each. Each test's output stays in `<work>/<number>_<name>/output.txt`. It counts as a test:

- a script with a `--self-test` option, which it runs as `<script> --self-test --work <its own empty folder>`;
- a file `test_<name>.py` in a folder named `tests` that runs its tests when Python starts it, through `if __name__ == "__main__"`, with any spacing and either kind of quotes.

The skill's own test files are in `scripts/tests/`, one for each script they test. They write only in the folder that the environment's `TMPDIR`, `TEMP` or `TMP` names, the first that is set, and remove what they wrote. When none is set, or the folder does not exist or is inside a skill, they run nothing, say so in a `WARNING` and exit 2, which the runner reports as a failure. So is a file whose every check was skipped.

It searches the codebase without these folders: each plain folder line of the root's `.gitignore`, such as `work/`; each name `--exclude` gives; and `.git`, `secrets`, `node_modules`, `__pycache__`, `.venv` and `venv`.

## Only what changed

- `--changed` asks Git for the new, modified, renamed and deleted files under the root, with `git status --porcelain=v1 -z --untracked-files=all`: staged, unstaged and untracked files count, and ignored ones do not. A rename counts both names. It needs Git on PATH.
- `--files <path>...` names the changed files instead, relative to `--root`, for an agent that runs no Git or a list from elsewhere.
- A test runs when it changed, or when it depends on a changed file directly or through other files. A file depends on another when it imports it as a Python module, or when a string in its code names the other file, such as `"tool_map.py"` or `"universal-defaults.md"`. A file named only in a docstring or a comment is not a dependency.
- Each changed file is listed as `CHANGED`, and one that no test depends on as `NOT RUN`. With no test to run, the runner exits 0.

## Commands

[`scripts/testing/self_tests.py`](../scripts/testing/self_tests.py) needs Python 3.12 or newer and only the standard library. It starts Python for each test, and Git for `--changed`, and writes only under `--work`. In a project, its copy is `context/scripts/self_tests.py`, and the root is the project folder.

```sh
python scripts/testing/self_tests.py --root <codebase> --work <new folder>
python scripts/testing/self_tests.py --root <codebase> --work <new folder> --changed
python scripts/testing/self_tests.py --root <codebase> --work <new folder> --files <path>...
python scripts/testing/self_tests.py --self-test --work <new folder>
```

`--work` must be a new or empty folder, outside the codebase or in a folder it skips, such as a project's `work/`.

A test names each case that its folder's file system cannot show, such as a hard link on exFAT, in a `SKIPPED` line or, when its report is JSON, under `skipped`, and goes on with the rest.

## Output and exit codes

- `PASSED <test>: <seconds> s` or `FAILED <test>: exit <code> after <seconds> s; <last output line>; see <output file>`, then `SUMMARY tests=<n> passed=<n> failed=<n>`.
- Exit 0 when every test passed or none was needed, 1 when a test failed, and 2 for a bad argument, a `--work` folder inside the codebase, or Git missing or failing.
- `--self-test` runs the runner's own checks on a sample codebase, with Git replaced by sample status output.
