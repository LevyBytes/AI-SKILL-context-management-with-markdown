#!/usr/bin/env python3
"""Tests for scripts/setup_tasks/set_venv.py."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_task_samples as T  # noqa: E402
import support  # noqa: E402
from test_initialize_project import stand_in_venv  # noqa: E402

S = support.load("setup_tasks/set_venv.py")


def self_test(folder: Path, expect: T.Expect) -> None:
    V = S.P.V
    venv = stand_in_venv(folder / "venv")
    root = T.sample_project(folder / "first")
    T.check_task(expect, S.build, root, S.parse_args(["--venv", str(venv)]), {S.P.DEFAULT_WORKSPACE})
    settings = T.read_json(root / S.P.DEFAULT_WORKSPACE)["settings"]
    expect("interpreter_written", settings == {"editor.rulers": [120],
                                               "python.defaultInterpreterPath": V.venv_interpreter(str(venv))},
           "only the workspace's interpreter is set")
    before = T.files(root)
    other = stand_in_venv(folder / "other")
    status, _ = T.attempt(S.build, root, S.parse_args(["--venv", str(other)]))
    expect("switch_refused", status == 2 and T.files(root) == before, "another venv in the workspace is a conflict")

    # On Linux both venvs' python can be a link to one base Python; they are still two venvs.
    real, base = os.path.realpath, str(folder / "base" / "python")
    ours = {os.path.normcase(V.venv_interpreter(str(path))) for path in (venv, other)}
    os.path.realpath = lambda value, *args, **more: base if os.path.normcase(os.path.abspath(value)) in ours else real(
        value, *args, **more)
    try:
        linked, _ = T.attempt(S.build, root, S.parse_args(["--venv", str(other)]))
        again, _ = T.attempt(S.build, root, S.parse_args(["--venv", str(venv.parent / "." / venv.name)]))
    finally:
        os.path.realpath = real
    expect("linked_venv_refused", linked == 2 and again == 0 and T.files(root) == before,
           f"another venv that links to the same base Python is a conflict too, the same one spelled otherwise is not ({linked}, {again})")

    root = T.sample_project(folder / "terminal", {V.WINDOWS_TERMINAL_ENV: {"PROJECT_PYTHON_VENV": str(other)}})
    status, lines = T.attempt(S.build, root, S.parse_args(["--venv", str(venv)]))
    expect("terminal_agrees", status == 2 and any("PROJECT_PYTHON_VENV" in line for line in lines),
           "a terminal that activates another venv is a conflict")

    root = T.sample_project(folder / "create")
    missing, _ = T.attempt(S.build, root, S.parse_args(["--venv", ".venv"]))
    args = S.parse_args(["--venv", ".venv", "--create"])
    planned, _ = T.attempt(S.build, root, args, apply=False)
    untouched = not (root / ".venv").exists()
    made, _ = T.attempt(S.build, root, args)
    again, lines = T.attempt(S.build, root, args)
    expect("venv_created", missing == 2 and planned == 0 and untouched and made == 0 and again == 0
           and (root / ".venv" / "pyvenv.cfg").is_file(),
           f"--create makes a missing venv, relative to the project, once ({missing}, {planned}, {made}, {again}, "
           f"{lines[-1:]})")


if __name__ == "__main__":
    raise SystemExit(support.main(lambda work: T.run_self_test(work, self_test)))
