#!/usr/bin/env python3
"""Add one folder to a project: to its VS Code workspace and to the folders Claude Code and Codex may write to."""

from __future__ import annotations

import argparse
import os
import sys
import tomllib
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
    if not args.folder:
        raise P.I.SetupError("give the folder to add with --folder")
    folder = Path(os.path.abspath(root / args.folder))
    if not folder.is_dir():
        raise P.I.SetupError(f"{folder} does not exist; this script never creates the folder it adds")
    space = P.Workspace(root, P.workspace_file(root, args.workspace))
    plan = P.I.Plan(root=root)
    name = args.name or space.name_of(folder) or folder.name
    # An entry without a name of its own is already listed under its folder's name, so there is nothing to add.
    listed = space.name_of(folder) == name
    P.I.plan_workspace(plan, space.contract(**({} if listed else {"folder_order": [str(folder)],
                                                                  "folder_names": [name]})))
    if not args.workspace_only:
        for harness in P.chosen_harnesses(root, args.harness):
            P.plan_harness(plan, harness, access_roots=[str(folder)])
    if any(kind in P.CHANGES for kind, _ in plan.actions):
        plan.actions.append(("NOTE", "close the project's VS Code window and open it again, so both agents pick the "
                                     "folder up"))
    return plan


def self_test(folder: Path, expect: P.Expect) -> None:
    extra = folder / "extra"
    extra.mkdir()
    root = P.sample_project(folder / "first")
    args = parse_args(["--folder", str(extra), "--name", "Extra", "--harness", "claude", "--harness", "codex"])
    P.check_task(expect, build, root, args, {P.DEFAULT_WORKSPACE, *P.SETTINGS_FILES.values()})
    data = P.read_json(root / P.DEFAULT_WORKSPACE)
    claude = P.read_json(root / P.SETTINGS_FILES["claude"])
    codex = tomllib.loads((root / P.SETTINGS_FILES["codex"]).read_text(encoding="utf-8"))
    expect("folder_added", [entry["name"] for entry in data["folders"]] == ["Sample", "Extra"]
           and claude == {"permissions": {"additionalDirectories": [str(extra)]}}
           and codex == {"sandbox_workspace_write": {"writable_roots": [str(extra)]}},
           "the folder is in the workspace and both agents' settings, which gain nothing else")

    # Two folders under one label, neither with a name of its own: the one already listed only gains the agent's access.
    root = P.sample_project(folder / "twice")
    for name in ("first", "second"):
        (root / name / "lib").mkdir(parents=True)
    listed = P.read_json(root / P.DEFAULT_WORKSPACE)
    listed["folders"] += [{"path": "../first/lib"}, {"path": "../second/lib"}]
    (root / P.DEFAULT_WORKSPACE).write_bytes(P.I.json_bytes(listed))
    status, lines = P.attempt(build, root, parse_args(["--folder", "first/lib", "--harness", "claude"]))
    expect("same_label_twice", status == 0 and P.read_json(root / P.DEFAULT_WORKSPACE) == listed and P.read_json(
        root / P.SETTINGS_FILES["claude"])["permissions"]["additionalDirectories"] == [str(root / "first" / "lib")],
        f"a listed folder is found by its path, also when another one has its label ({lines[-1:]})")

    root = P.sample_project(folder / "claude")
    settings = root / P.SETTINGS_FILES["claude"]
    settings.parent.mkdir()
    settings.write_bytes(P.I.json_bytes({"model": "kept", "permissions": {"additionalDirectories": ["elsewhere"]}}))
    status, _ = P.attempt(build, root, parse_args(["--folder", str(extra)]))
    expect("harness_found", status == 0 and not (root / ".codex").exists() and P.read_json(settings) == {
        "model": "kept", "permissions": {"additionalDirectories": ["elsewhere", str(extra)]}},
        "without --harness only the settings the project has are changed, and what they hold stays")

    root = P.sample_project(folder / "refused")
    before = P.files(root)
    missing, _ = P.attempt(build, root, parse_args(["--folder", str(folder / "absent")]))
    no_harness, _ = P.attempt(build, root, parse_args(["--folder", str(extra)]))
    unchanged = P.files(root) == before
    only, _ = P.attempt(build, root, parse_args(["--folder", str(extra), "--workspace-only"]))
    blocked = P.sample_project(folder / "blocked")
    (blocked / ".claude").write_bytes(b"mine")
    before, args = P.files(blocked), parse_args(["--folder", str(extra), "--harness", "claude"])
    answers = [P.attempt(build, blocked, args, apply=apply) for apply in (False, True)]
    expect("place_taken", all(status == 2 and any(line.startswith("CONFLICT .claude: a file is where") for line in lines)
                              for status, lines in answers) and P.files(blocked) == before,
           f"a file where the settings folder must be is a conflict before anything is written ({answers[0][1][-2:]})")
    expect("refusals", missing == 2 and no_harness == 2 and unchanged and only == 0,
           "a missing folder and a project with no agent settings are refused; --workspace-only needs no settings")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__, workspace=True)
    parser.add_argument("--folder", help="the existing folder to add, absolute or relative to the project folder")
    parser.add_argument("--name", help="its name in the workspace; by default the folder's own name")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--harness", action="append", choices=P.HARNESSES,
                        help="give this agent access, once for each; by default each agent whose settings the project has")
    choice.add_argument("--workspace-only", action="store_true", help="add it to the workspace alone")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
