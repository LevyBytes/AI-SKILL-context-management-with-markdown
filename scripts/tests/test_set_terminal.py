#!/usr/bin/env python3
"""Tests for scripts/setup_tasks/set_terminal.py."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_task_samples as T  # noqa: E402
import support  # noqa: E402
from test_initialize_project import stand_in_venv  # noqa: E402

S = support.load("setup_tasks/set_terminal.py")


def self_test(folder: Path, expect: T.Expect) -> None:
    V = S.P.V
    venv = stand_in_venv(folder / "venv")
    root = T.sample_project(folder / "first")
    args = S.parse_args(["--venv", str(venv)])
    T.check_task(expect, S.build, root, args, {S.P.DEFAULT_WORKSPACE})
    settings = T.read_json(root / S.P.DEFAULT_WORKSPACE)["settings"]
    profile = settings[V.WINDOWS_PROFILES]["Developer PowerShell"]["args"][-1]
    expect("terminal_written", settings[V.WINDOWS_DEFAULT_PROFILE] == "Developer PowerShell"
           and settings[V.WINDOWS_TERMINAL_ENV] == {"PROJECT_TERMINAL_ROOT": "${workspaceFolder:Sample}",
                                                    "PROJECT_PYTHON_VENV": str(venv)}
           and "Launch-VsDevShell.ps1" in profile and "Activate.ps1" in profile and settings["editor.rulers"] == [120],
           "the default profile loads the developer shell, activates the venv and keeps other settings")
    rendered = V.render_terminal({"profile_name": "Developer PowerShell", "developer_shell": True},
                                 "${workspaceFolder:Sample}", str(venv))
    expect("same_as_setup", not V.terminal_problems(settings, rendered), "the profile is the one full setup writes")

    root = T.sample_project(folder / "inferred", {"python.defaultInterpreterPath": V.venv_interpreter(str(venv))})
    status, _ = T.attempt(S.build, root, S.parse_args(["--plain"]))
    settings = T.read_json(root / S.P.DEFAULT_WORKSPACE)["settings"]
    expect("venv_from_workspace", status == 0 and settings[V.WINDOWS_TERMINAL_ENV]["PROJECT_PYTHON_VENV"] == str(venv)
           and "VsDevShell" not in settings[V.WINDOWS_PROFILES]["Project PowerShell"]["args"][-1],
           "without --venv the workspace's interpreter names the venv; --plain leaves the developer shell out")

    root = T.sample_project(folder / "unlisted")
    source = root.parent / "Source"
    source.mkdir()
    path = root / S.P.DEFAULT_WORKSPACE
    path.write_bytes(S.P.I.json_bytes({**T.read_json(path), "folders": [{"name": "Source", "path": str(source)}]}))
    status, _ = T.attempt(S.build, root, S.parse_args(["--no-venv"]))
    settings = T.read_json(path)["settings"]
    expect("project_not_listed", status == 0 and settings["terminal.integrated.cwd"] == str(root)
           and settings[V.WINDOWS_TERMINAL_ENV]["PROJECT_TERMINAL_ROOT"] == str(root),
           "a workspace that does not list the project gets its absolute path, not the name of a folder it lacks")

    root = T.sample_project(folder / "none")
    before = T.files(root)
    refused, _ = T.attempt(S.build, root, S.parse_args([]))
    missing, _ = T.attempt(S.build, root, S.parse_args(["--venv", str(folder / "absent")]))
    expect("venv_required", refused == 2 and missing == 2 and T.files(root) == before,
           "no venv to use, or one that does not exist, is refused with nothing written")
    status, _ = T.attempt(S.build, root, S.parse_args(["--no-venv"]))
    settings = T.read_json(root / S.P.DEFAULT_WORKSPACE)["settings"]
    expect("no_venv", status == 0 and "PROJECT_PYTHON_VENV" not in settings[V.WINDOWS_TERMINAL_ENV],
           "--no-venv gives a terminal without a Python environment")

    root = T.sample_project(folder / "other", {V.WINDOWS_DEFAULT_PROFILE: "Mine"})
    before = T.files(root)
    status, lines = T.attempt(S.build, root, args)
    expect("conflict", status == 2 and T.files(root) == before and any("Mine" in line for line in lines),
           "a workspace that already chose another default terminal is left alone")


if __name__ == "__main__":
    raise SystemExit(support.main(lambda work: T.run_self_test(work, self_test)))
