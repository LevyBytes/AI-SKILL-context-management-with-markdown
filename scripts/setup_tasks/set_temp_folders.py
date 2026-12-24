#!/usr/bin/env python3
"""Give Claude Code and Codex temp folders of their own inside a project."""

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
    plan = P.I.Plan(root=root)
    for harness in P.chosen_harnesses(root, args.harness):
        folder = P.V.project_path(root, f"{args.folder}/{harness}" if args.folder else P.TEMP_FOLDERS[harness])
        P.plan_folder(plan, folder)
        # Codex would otherwise keep the system temp folder, $TMPDIR and /tmp, among the folders it may write to.
        P.plan_harness(plan, harness, temp_dir=str(folder),
                       **({"exclude_tmpdir_env_var": True, "exclude_slash_tmp": True} if harness == "codex" else {}))
    return plan


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__)
    parser.add_argument("--harness", action="append", choices=P.HARNESSES,
                        help="set up this agent, once for each; by default each agent whose settings the project has")
    parser.add_argument("--folder", help="a folder in the project to hold a temp folder for each agent, instead of the "
                        "full setup's work/temp for Claude Code and work/tmp for Codex")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build))
