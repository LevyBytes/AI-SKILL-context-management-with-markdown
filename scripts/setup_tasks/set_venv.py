#!/usr/bin/env python3
"""Point a VS Code workspace at a project's Python venv, making the venv first when asked."""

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


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__, workspace=True)
    parser.add_argument("--venv", help="the venv's folder, absolute or relative to the project folder")
    parser.add_argument("--create", action="store_true", help="make the venv with python -m venv when it is missing")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build))
