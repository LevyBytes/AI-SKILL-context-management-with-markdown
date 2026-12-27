#!/usr/bin/env python3
"""Point a VS Code workspace at a project's Python venv, making the venv first when asked."""

from __future__ import annotations

import argparse
import os
import re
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
    if not args.venv:
        raise P.I.SetupError("give the venv's folder with --venv")
    space = P.Workspace(root, P.workspace_file(root, args.workspace))
    venv = space.venv(args.venv)
    values = {"python_venv": {"path": venv, "create": args.create}}
    plan = P.I.Plan(root=root)
    P.I.plan_venv(plan, {"workspace": {**values, **P.venv_folders(space)}})
    P.I.plan_workspace(plan, space.contract(**values))
    # A terminal profile keeps its own copy of the venv's folder, and the two must name the same venv.
    env = space.settings.get(P.V.WINDOWS_TERMINAL_ENV)
    current = env.get("PROJECT_PYTHON_VENV") if isinstance(env, dict) else None
    if current is not None and current != venv:
        plan.conflict(space.path, f"{P.V.WINDOWS_TERMINAL_ENV}.PROJECT_PYTHON_VENV is {current!r}; the manifest wants "
                                  f"{venv!r}")
    return plan


def self_test(folder: Path, expect: P.Expect) -> None:
    V = P.V
    venv = P.I.stand_in_venv(folder / "venv")
    root = P.sample_project(folder / "first")
    P.check_task(expect, build, root, parse_args(["--venv", str(venv)]), {P.DEFAULT_WORKSPACE})
    settings = P.read_json(root / P.DEFAULT_WORKSPACE)["settings"]
    expect("interpreter_written", settings == {"editor.rulers": [120],
                                               "python.defaultInterpreterPath": V.venv_interpreter(str(venv))},
           "only the workspace's interpreter is set")
    before = P.files(root)
    other = P.I.stand_in_venv(folder / "other")
    status, _ = P.attempt(build, root, parse_args(["--venv", str(other)]))
    expect("switch_refused", status == 2 and P.files(root) == before, "another venv in the workspace is a conflict")

    outcomes = []   # VS Code also takes the venv's folder, or the folder its interpreter is in
    for number, named in enumerate((str(venv), str(Path(V.venv_interpreter(str(venv))).parent), str(other), "python")):
        shown = P.sample_project(folder / f"folder-{number}", {"python.defaultInterpreterPath": named})
        held = P.files(shown)
        status, _ = P.attempt(build, shown, parse_args(["--venv", str(venv)]))
        outcomes.append((status, P.files(shown) == held))
    expect("folder_form", outcomes == [(0, True), (0, True), (2, True), (2, True)],
           f"a workspace that names the venv by its folder keeps that, and another venv's folder or a bare python is a conflict {outcomes}")

    # A venv has its python under more names, each of which starts the same environment; another venv's python3 is another one.
    outcomes = []
    for number, (named, version) in enumerate(((venv, "3"), (venv, "3.12"), (other, "3"))):
        alias = Path(re.sub(r"(?=(?:\.exe)?$)", version, V.venv_interpreter(str(named)), count=1))
        alias.write_bytes(b"")
        shown = P.sample_project(folder / f"alias-{number}", {"python.defaultInterpreterPath": str(alias)})
        held = P.files(shown)
        status, _ = P.attempt(build, shown, parse_args(["--venv", str(venv)]))
        outcomes.append((status, P.files(shown) == held))
        alias.unlink()
        gone, _ = P.attempt(build, shown, parse_args(["--venv", str(venv)]))
        outcomes.append((gone, P.files(shown) == held))
    expect("interpreter_alias", outcomes == [(0, True), (2, True)] * 2 + [(2, True)] * 2,
           f"a workspace that names the venv's python3 or python3.12 keeps that while it exists, and another venv's is a conflict {outcomes}")

    # VS Code names a workspace folder without a name after the folder itself.
    shown = P.sample_project(folder / "unnamed", {"python.defaultInterpreterPath": V.venv_interpreter("${workspaceFolder:Sample}/.venv")})
    P.I.stand_in_venv(shown / ".venv")
    path = shown / P.DEFAULT_WORKSPACE
    path.write_bytes(P.I.json_bytes({**P.read_json(path), "folders": [{"path": ".."}]}))
    held = P.files(shown)
    status, lines = P.attempt(build, shown, parse_args(["--venv", ".venv"]))
    expect("unnamed_folder", status == 0 and P.files(shown) == held,
           f"an interpreter named through a folder without a name of its own is followed ({status}, {lines[-2:]})")

    # Two folders of one name: ${workspaceFolder:Sample} says neither, so it is not taken for the second one.
    twins, outcomes = P.sample_project(folder / "twins", {"python.defaultInterpreterPath": V.venv_interpreter("${workspaceFolder:Sample}/.venv")}), []
    second = twins.parent / "Twin" / "Sample"
    for place in (twins, second):
        P.I.stand_in_venv(place / ".venv")
    path = twins / P.DEFAULT_WORKSPACE
    path.write_bytes(P.I.json_bytes({**P.read_json(path), "folders": [*P.read_json(path)["folders"], {"path": "../../Twin/Sample"}]}))
    held = P.files(twins)
    for given in (".venv", str(second / ".venv"), "${workspaceFolder:Sample}/.venv"):
        outcomes.append((P.attempt(build, twins, parse_args(["--venv", given]))[0], P.files(twins) == held))
    expect("one_name_two_folders", outcomes == [(2, True)] * 3, f"a venv named through a folder name that two folders have is refused {outcomes}")

    # On Linux both venvs' python can be a link to one base Python; they are still two venvs.
    real, base = os.path.realpath, str(folder / "base" / "python")
    ours = {os.path.normcase(V.venv_interpreter(str(path))) for path in (venv, other)}
    os.path.realpath = lambda value, *args, **more: base if os.path.normcase(os.path.abspath(value)) in ours else real(
        value, *args, **more)
    try:
        linked, _ = P.attempt(build, root, parse_args(["--venv", str(other)]))
        again, _ = P.attempt(build, root, parse_args(["--venv", str(venv.parent / "." / venv.name)]))
    finally:
        os.path.realpath = real
    expect("linked_venv_refused", linked == 2 and again == 0 and P.files(root) == before,
           f"another venv that links to the same base Python is a conflict too, the same one spelled otherwise is not ({linked}, {again})")

    root = P.sample_project(folder / "terminal", {V.WINDOWS_TERMINAL_ENV: {"PROJECT_PYTHON_VENV": str(other)}})
    status, lines = P.attempt(build, root, parse_args(["--venv", str(venv)]))
    expect("terminal_agrees", status == 2 and any("PROJECT_PYTHON_VENV" in line for line in lines),
           "a terminal that activates another venv is a conflict")

    root = P.sample_project(folder / "create")
    missing, _ = P.attempt(build, root, parse_args(["--venv", ".venv"]))
    args = parse_args(["--venv", ".venv", "--create"])
    planned, _ = P.attempt(build, root, args, apply=False)
    untouched = not (root / ".venv").exists()
    made, _ = P.attempt(build, root, args)
    again, lines = P.attempt(build, root, args)
    expect("venv_created", missing == 2 and planned == 0 and untouched and made == 0 and again == 0
           and (root / ".venv" / "pyvenv.cfg").is_file(),
           f"--create makes a missing venv, relative to the project, once ({missing}, {planned}, {made}, {again}, "
           f"{lines[-1:]})")
    root = P.sample_project(folder / "occupied")
    (root / "blocked").write_text("mine\n", encoding="utf-8", newline="\n")
    before, said = P.files(root), []
    for place in ("blocked/.venv", "blocked/more/.venv", "blocked", "new/more/.venv"):
        status, lines = P.attempt(build, root, parse_args(["--venv", place, "--create"]), apply=False)
        said.append((status, any(line.startswith("CONFLICT") and "blocked" in line for line in lines)))
    expect("file_above_venv", said == [(2, True)] * 3 + [(0, False)] and P.files(root) == before,
           f"a file where the venv or a folder above it must be is a conflict before anything is written ({said})")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__, workspace=True)
    parser.add_argument("--venv", help="the venv's folder, absolute or relative to the project folder")
    parser.add_argument("--create", action="store_true", help="make the venv with python -m venv when it is missing")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
