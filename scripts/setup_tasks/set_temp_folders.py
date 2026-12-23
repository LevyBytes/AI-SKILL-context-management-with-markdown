#!/usr/bin/env python3
"""Give Claude Code and Codex temp folders of their own inside a project."""

from __future__ import annotations

import argparse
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
    plan = P.I.Plan(root=root)
    for harness in P.chosen_harnesses(root, args.harness):
        folder = P.V.project_path(root, args.folder) / harness
        P.plan_folder(plan, folder)
        # Codex would otherwise keep the system temp folder among the folders it may write to.
        P.plan_harness(plan, harness, temp_dir=str(folder),
                       **({"exclude_tmpdir_env_var": True} if harness == "codex" else {}))
    return plan


def self_test(folder: Path, expect: P.Expect) -> None:
    root = P.sample_project(folder / "first")
    args = parse_args(["--harness", "claude", "--harness", "codex"])
    P.check_task(expect, build, root, args, set(P.SETTINGS_FILES.values()))
    temp = root / ".agent-temp"
    claude = P.read_json(root / P.SETTINGS_FILES["claude"])
    codex = tomllib.loads((root / P.SETTINGS_FILES["codex"]).read_text(encoding="utf-8"))
    expect("temp_folders", (temp / "claude").is_dir() and (temp / "codex").is_dir()
           and claude == {"env": {"CLAUDE_CODE_TMPDIR": str(temp / "claude")}}
           and codex == {"sandbox_workspace_write": {"exclude_tmpdir_env_var": True},
                         "shell_environment_policy": {"set": {"TEMP": str(temp / "codex"), "TMP": str(temp / "codex")}}},
           "both folders are made and only the temp settings are written")
    root = P.sample_project(folder / "refused")
    none, _ = P.attempt(build, root, parse_args([]))
    outside, _ = P.attempt(build, root, parse_args(["--harness", "claude", "--folder", "../temp"]))
    expect("refusals", none == 2 and outside == 2 and not (root / ".claude").exists()
           and not (root.parent / "temp").exists(),
           "a project with no agent settings needs --harness, and a folder outside the project is refused")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__)
    parser.add_argument("--harness", action="append", choices=P.HARNESSES,
                        help="set up this agent, once for each; by default each agent whose settings the project has")
    parser.add_argument("--folder", default=".agent-temp", help="the folder in the project that holds a temp folder "
                        "for each agent")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
