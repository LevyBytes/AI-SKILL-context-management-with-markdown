#!/usr/bin/env python3
"""Give a VS Code workspace a Windows terminal that opens in the project folder with the project's Python venv active."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_parts as P  # noqa: E402

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/setup-tasks.md",
    "skill": "context-management-with-markdown",
    "project": False,
}


def build(root: Path, args: argparse.Namespace) -> Any:
    space = P.Workspace(root, P.workspace_file(root, args.workspace))
    venv = None if args.no_venv else space.venv(args.venv)
    if venv is None and not args.no_venv:
        raise P.I.SetupError("the workspace names no Python environment; give the venv's folder with --venv, or pass "
                             "--no-venv for a terminal without one")
    terminal = {"profile_name": args.profile_name or ("Project PowerShell" if args.plain else "Developer PowerShell"),
                "developer_shell": not args.plain, "architecture": args.architecture}
    values: dict[str, Any] = {"terminal": terminal, "terminal_cwd": space.terminal_cwd()}
    if venv is not None:
        values |= {"python_venv": {"path": venv, "create": False}, "automatic_python_activation": False}
    plan = P.I.Plan(root=root)
    if venv is not None:
        P.I.plan_venv(plan, {"workspace": {**values, **P.venv_folders(space)}})
    P.I.plan_workspace(plan, space.contract(**values))
    if os.name != "nt":
        plan.actions.append(("NOTE", "these settings apply only where VS Code runs on Windows"))
    if venv is None:
        plan.actions.append(("NOTE", "the profile activates no Python environment. VS Code's Python extension can still "
                                     "activate the interpreter it has selected: its settings are left as they are"))
    return plan


def self_test(folder: Path, expect: P.Expect) -> None:
    V = P.V
    venv = P.I.stand_in_venv(folder / "venv")
    root = P.sample_project(folder / "first")
    args = parse_args(["--venv", str(venv)])
    P.check_task(expect, build, root, args, {P.DEFAULT_WORKSPACE})
    settings = P.read_json(root / P.DEFAULT_WORKSPACE)["settings"]
    profile = settings[V.WINDOWS_PROFILES]["Developer PowerShell"]["args"][-1]
    expect("terminal_written", settings[V.WINDOWS_DEFAULT_PROFILE] == "Developer PowerShell"
           and settings[V.WINDOWS_TERMINAL_ENV] == {"PROJECT_TERMINAL_ROOT": "${workspaceFolder:Sample}",
                                                    "PROJECT_PYTHON_VENV": str(venv)}
           and "Launch-VsDevShell.ps1" in profile and "Activate.ps1" in profile and settings["editor.rulers"] == [120],
           "the default profile loads the developer shell, activates the venv and keeps other settings")
    rendered = V.render_terminal({"profile_name": "Developer PowerShell", "developer_shell": True},
                                 "${workspaceFolder:Sample}", str(venv))
    expect("same_as_setup", not V.terminal_problems(settings, rendered), "the profile is the one full setup writes")

    root = P.sample_project(folder / "inferred", {"python.defaultInterpreterPath": V.venv_interpreter(str(venv))})
    status, _ = P.attempt(build, root, parse_args(["--plain"]))
    settings = P.read_json(root / P.DEFAULT_WORKSPACE)["settings"]
    expect("venv_from_workspace", status == 0 and settings[V.WINDOWS_TERMINAL_ENV]["PROJECT_PYTHON_VENV"] == str(venv)
           and "VsDevShell" not in settings[V.WINDOWS_PROFILES]["Project PowerShell"]["args"][-1],
           "without --venv the workspace's interpreter names the venv; --plain leaves the developer shell out")

    # VS Code also takes the venv's folder; a bare python or another folder names no venv.
    outcomes, own = [], Path(V.venv_interpreter(str(venv)))
    version = own.with_name("python3.12" + own.suffix)
    version.write_bytes(b"")
    for name, named in (("folder", str(venv)), ("programs", str(own.parent)), ("version", str(version)), ("bare", "python"),
                        ("other-folder", str(folder))):
        root = P.sample_project(folder / f"inferred-{name}", {"python.defaultInterpreterPath": named})
        status, _ = P.attempt(build, root, parse_args(["--plain"]))
        settings = P.read_json(root / P.DEFAULT_WORKSPACE)["settings"]
        outcomes.append((status, settings.get(V.WINDOWS_TERMINAL_ENV, {}).get("PROJECT_PYTHON_VENV"),
                         settings["python.defaultInterpreterPath"] == named))
    expect("venv_from_folder", outcomes == [(0, str(venv), True)] * 3 + [(2, None, True)] * 2,
           f"a workspace that names the venv by its folder or its python3.12 names it for the terminal too {outcomes}")

    # VS Code names a workspace folder without a name after the folder itself, and so does a setting that refers to it.
    root = P.sample_project(folder / "unnamed", {"python.defaultInterpreterPath": V.venv_interpreter("${workspaceFolder:Sample}/.venv")})
    P.I.stand_in_venv(root / ".venv")
    path = root / P.DEFAULT_WORKSPACE
    path.write_bytes(P.I.json_bytes({**P.read_json(path), "folders": [{"path": ".."}]}))
    status, lines = P.attempt(build, root, parse_args(["--plain"]))
    data = P.read_json(path)
    expect("unnamed_folder", status == 0 and data["folders"] == [{"path": ".."}]
           and data["settings"][V.WINDOWS_TERMINAL_ENV]["PROJECT_TERMINAL_ROOT"] == "${workspaceFolder:Sample}",
           f"an interpreter named through a folder without a name of its own is followed, and the entry stays ({status}, {lines[-2:]})")

    # Without a name, ${workspaceFolder} is the workspace's only folder; with two, nothing says which one it is.
    outcomes = []
    for name, more in (("single", []), ("several", [{"name": "Other", "path": "."}]), ("twins", [{"path": "../../Twin/Sample"}])):
        root = P.sample_project(folder / name, {"python.defaultInterpreterPath": "${workspaceFolder}/.venv"})
        P.I.stand_in_venv(root / ".venv")
        if name == "twins":   # both folders have one name, and the second one has a venv too
            P.I.stand_in_venv(root.parent / "Twin" / "Sample" / ".venv")
        path = root / P.DEFAULT_WORKSPACE
        path.write_bytes(P.I.json_bytes({**P.read_json(path), "folders": [*P.read_json(path)["folders"], *more]}))
        status, _ = P.attempt(build, root, parse_args(["--plain"]))
        given, _ = P.attempt(build, root, parse_args(["--plain", "--venv", ".venv"]))
        outcomes.append((status, given, P.read_json(path)["settings"]["python.defaultInterpreterPath"]))
    expect("only_folder", outcomes == [(0, 0, "${workspaceFolder}/.venv")] + [(2, 2, "${workspaceFolder}/.venv")] * 2,
           f"a venv named through ${{workspaceFolder}} is found in a workspace with one folder, and never guessed in one with two, also when "
           f"both have one name {outcomes}")

    root = P.sample_project(folder / "unlisted")
    source = root.parent / "Source"
    source.mkdir()
    path = root / P.DEFAULT_WORKSPACE
    path.write_bytes(P.I.json_bytes({**P.read_json(path), "folders": [{"name": "Source", "path": str(source)}]}))
    status, _ = P.attempt(build, root, parse_args(["--no-venv"]))
    settings = P.read_json(path)["settings"]
    expect("project_not_listed", status == 0 and settings["terminal.integrated.cwd"] == str(root)
           and settings[V.WINDOWS_TERMINAL_ENV]["PROJECT_TERMINAL_ROOT"] == str(root),
           "a workspace that does not list the project gets its absolute path, not the name of a folder it lacks")

    root = P.sample_project(folder / "none")
    before = P.files(root)
    refused, _ = P.attempt(build, root, parse_args([]))
    missing, _ = P.attempt(build, root, parse_args(["--venv", str(folder / "absent")]))
    expect("venv_required", refused == 2 and missing == 2 and P.files(root) == before,
           "no venv to use, or one that does not exist, is refused with nothing written")
    status, _ = P.attempt(build, root, parse_args(["--no-venv"]))
    settings = P.read_json(root / P.DEFAULT_WORKSPACE)["settings"]
    expect("no_venv", status == 0 and "PROJECT_PYTHON_VENV" not in settings[V.WINDOWS_TERMINAL_ENV],
           "--no-venv gives a terminal without a Python environment")

    root = P.sample_project(folder / "other", {V.WINDOWS_DEFAULT_PROFILE: "Mine"})
    before = P.files(root)
    status, lines = P.attempt(build, root, args)
    expect("conflict", status == 2 and P.files(root) == before and any("Mine" in line for line in lines),
           "a workspace that already chose another default terminal is left alone")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__, workspace=True)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--venv", help="the project's venv folder; by default the one the workspace's Python "
                        "interpreter is in")
    choice.add_argument("--no-venv", action="store_true", help="a profile that activates no Python environment; VS Code's "
                        "Python extension can still activate the workspace's interpreter, whose settings stay as they are")
    parser.add_argument("--plain", action="store_true", help="leave out the Visual Studio developer shell")
    parser.add_argument("--profile-name", help="the terminal profile's name; by default Developer PowerShell, or "
                        "Project PowerShell with --plain")
    parser.add_argument("--architecture", choices=P.V.TERMINAL_ARCHITECTURES, default="amd64",
                        help="the developer shell's architecture")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
