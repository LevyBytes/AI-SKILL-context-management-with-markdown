#!/usr/bin/env python3
"""Create a project's VS Code workspace file, or add its missing title, terminal folder and LF setting."""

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
    space = P.Workspace(root, P.workspace_file(root, args.workspace, may_create=True))
    title = P.TEMPLATE["workspace"]["window_title"].replace("__PROJECT_IDENTITY__", P.shown_name(root, args.name_prefix))
    values = {"window_title": title, "terminal_cwd": space.terminal_cwd(adding=True),
              "file_eol": "\n"}
    keys = {"window_title": "window.title", "terminal_cwd": "terminal.integrated.cwd", "file_eol": "files.eol"}
    # A value the workspace already has is the owner's choice; this task only fills in what is missing.
    values = {name: value for name, value in values.items() if keys[name] not in space.settings}
    if space.name_of(root) is None:
        values |= {"folder_order": [str(root)], "folder_names": [root.name]}
    plan = P.I.Plan(root=root)
    P.I.plan_workspace(plan, space.contract(**values))
    return plan


def self_test(folder: Path, expect: P.Expect) -> None:
    root = folder / "New"
    root.mkdir()
    P.check_task(expect, build, root, parse_args([]), {P.DEFAULT_WORKSPACE})
    data = P.read_json(root / P.DEFAULT_WORKSPACE)
    expect("workspace_created", data == {
        "folders": [{"name": "New", "path": ".."}],
        "settings": {"window.title": "New${separator}${dirty}${activeEditorShort}${separator}${appName}",
                     "terminal.integrated.cwd": "${workspaceFolder:New}", "files.eol": "\n"}},
           "a new workspace lists the project and sets the title, terminal folder and LF")
    root = folder / "prefix" / "Mine_New"
    root.mkdir(parents=True)
    status, _ = P.attempt(build, root, parse_args(["--name-prefix", "Mine_"]))
    data = P.read_json(root / P.DEFAULT_WORKSPACE)
    wrong, _ = P.attempt(build, root, parse_args(["--name-prefix", "Other_"]))
    expect("prefix_left_out", status == 0 and data["settings"]["window.title"].startswith("New${separator}")
           and data["folders"][0]["name"] == "Mine_New" and wrong == 2,
           "the title leaves the owner's prefix out, the folder keeps it, and a prefix the folder lacks is refused")
    root = P.sample_project(folder / "existing", {"window.title": "Mine"})
    status, _ = P.attempt(build, root, parse_args([]))
    settings = P.read_json(root / P.DEFAULT_WORKSPACE)["settings"]
    expect("existing_kept", status == 0 and settings["window.title"] == "Mine" and settings["editor.rulers"] == [120]
           and settings["files.eol"] == "\n", "values the workspace already has stay as they are")
    # A folder without a name of its own has its folder's name, which no second folder may get.
    clash = []
    for number, entry in enumerate(({"path": "../../other/App"}, {"name": "app", "path": "../../other/Else"}, {"name": "Else", "path": "../../other/App"})):
        root = folder / f"clash-{number}" / "App"
        path = root / P.DEFAULT_WORKSPACE
        path.parent.mkdir(parents=True)
        path.write_bytes(P.I.json_bytes({"folders": [entry]}))
        status, lines = P.attempt(build, root, parse_args([]))
        clash.append((status, len(P.read_json(path)["folders"]), any("give that folder another" in line for line in lines)))
    expect("name_taken", clash == [(2, 1, True), (2, 1, True), (0, 2, False)],
           f"a workspace that has another folder of the project's name, also without a name of its own, is left alone {clash}")
    root = folder / "existing" / "Sample"
    (root / "second.code-workspace").write_text("{}\n", encoding="utf-8")
    several, _ = P.attempt(build, root, parse_args([]))
    outside, _ = P.attempt(build, root, parse_args(["--workspace", "../other.code-workspace"]))
    expect("workspace_choice", several == 2 and outside == 2 and not (root.parent / "other.code-workspace").exists(),
           "several workspace files need --workspace, and one outside the project is refused")
    # The only workspace file stands in a folder that a link in the project leads to.
    root, elsewhere = folder / "linked" / "Sample", folder / "elsewhere"
    root.mkdir(parents=True)
    elsewhere.mkdir()
    (elsewhere / "theirs.code-workspace").write_text("not JSON", encoding="utf-8")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(elsewhere), str(root / "link"))
    else:
        (root / "link").symlink_to(elsewhere, target_is_directory=True)
    status, lines = P.attempt(build, root, parse_args([]), apply=False)
    expect("workspace_behind_link", status == 2 and "is outside the project folder" in lines[-1],
           f"a workspace file that a link reaches outside the project is refused before it is read ({lines[-1:]})")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    return P.parser(__doc__, workspace=True, prefix=True).parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
