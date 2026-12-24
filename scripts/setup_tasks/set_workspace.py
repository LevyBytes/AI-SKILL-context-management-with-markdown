#!/usr/bin/env python3
"""Create a project's VS Code workspace file, or add its missing title, terminal folder and LF setting."""

from __future__ import annotations

import argparse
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


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    return P.parser(__doc__, workspace=True, prefix=True).parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build))
