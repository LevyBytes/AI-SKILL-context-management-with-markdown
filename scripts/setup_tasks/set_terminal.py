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
    return plan


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__, workspace=True)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--venv", help="the project's venv folder; by default the one the workspace's Python "
                        "interpreter is in")
    choice.add_argument("--no-venv", action="store_true", help="activate no Python environment")
    parser.add_argument("--plain", action="store_true", help="leave out the Visual Studio developer shell")
    parser.add_argument("--profile-name", help="the terminal profile's name; by default Developer PowerShell, or "
                        "Project PowerShell with --plain")
    parser.add_argument("--architecture", choices=P.V.TERMINAL_ARCHITECTURES, default="amd64",
                        help="the developer shell's architecture")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build))
