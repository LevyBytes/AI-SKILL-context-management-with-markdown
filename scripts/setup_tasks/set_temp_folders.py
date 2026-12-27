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
        folder = P.V.project_path(root, f"{args.folder}/{harness}" if args.folder else P.TEMP_FOLDERS[harness])
        P.plan_folder(plan, folder)
        # Codex would otherwise keep the system temp folder, $TMPDIR and /tmp, among the folders it may write to.
        P.plan_harness(plan, harness, temp_dir=str(folder),
                       **({"exclude_tmpdir_env_var": True, "exclude_slash_tmp": True} if harness == "codex" else {}))
    return plan


def self_test(folder: Path, expect: P.Expect) -> None:
    root = P.sample_project(folder / "first")
    args = parse_args(["--harness", "claude", "--harness", "codex"])
    P.check_task(expect, build, root, args, set(P.SETTINGS_FILES.values()))
    folders = {name: root / Path(folder) for name, folder in P.TEMP_FOLDERS.items()}
    claude = P.read_json(root / P.SETTINGS_FILES["claude"])
    codex = tomllib.loads((root / P.SETTINGS_FILES["codex"]).read_text(encoding="utf-8"))
    expect("temp_folders", folders == {"claude": root / "work" / "temp", "codex": root / "work" / "tmp"}
           and all(path.is_dir() for path in folders.values())
           and claude == {"env": {"CLAUDE_CODE_TMPDIR": str(folders["claude"])}}
           and codex == {"sandbox_workspace_write": {"exclude_tmpdir_env_var": True, "exclude_slash_tmp": True},
                         "shell_environment_policy": {"set": dict.fromkeys(P.V.CODEX_TEMP_VARIABLES, str(folders["codex"]))}},
           "both folders are made and only the temp settings are written")
    root = P.sample_project(folder / "taken")
    (root / "work").mkdir()
    (root / "work" / "tmp").write_text("a file", encoding="utf-8")
    before = P.files(root)
    status, lines = P.attempt(build, root, parse_args(["--harness", "claude", "--harness", "codex"]))
    dry, _ = P.attempt(build, root, parse_args(["--harness", "codex"]), apply=False)
    (root / "work" / "tmp").unlink()
    (root / "work").rmdir()
    (root / "work").write_text("a file", encoding="utf-8")
    above, _ = P.attempt(build, root, parse_args(["--harness", "codex"]))
    expect("place_taken", status == dry == above == 2 and "work/tmp" in before and not (root / "work").is_dir()
           and any("a file is where a folder must be" in line for line in lines),
           f"a file in the place of a temp folder, or of one above it, is a conflict and nothing is written ({status}, {dry}, {above})")

    root = P.sample_project(folder / "own")
    status, _ = P.attempt(build, root, parse_args(["--harness", "claude", "--folder", ".agent-temp"]))
    expect("own_folder", status == 0 and P.read_json(root / P.SETTINGS_FILES["claude"])["env"]["CLAUDE_CODE_TMPDIR"]
           == str(root / ".agent-temp" / "claude"), "--folder names another folder, with one in it for each agent")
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
    parser.add_argument("--folder", help="a folder in the project to hold a temp folder for each agent, instead of the "
                        "full setup's work/temp for Claude Code and work/tmp for Codex")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
