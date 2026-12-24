#!/usr/bin/env python3
"""Add one folder to a project: to its VS Code workspace and to the folders Claude Code and Codex may write to."""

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
    raise SystemExit(P.main(parse_args(None), build))
