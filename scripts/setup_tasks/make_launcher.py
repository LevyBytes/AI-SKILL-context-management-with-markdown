#!/usr/bin/env python3
"""Write the Windows launcher that opens a project's workspace with the project's own Claude temp folder."""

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


CODE_EXE = re.compile(rb'^set "VSCODE_EXE=([^"\r\n]+)"', re.MULTILINE)


def code_exe(launcher: Path) -> str | None:
    """The Code.exe an existing launcher names, so running the task again without --code-exe keeps it."""
    found = CODE_EXE.search(P.I.read_existing(launcher) or b"")
    return found.group(1).decode("utf-8", "replace") if found else None


def build(root: Path, args: argparse.Namespace) -> Any:
    workspace = P.workspace_file(root, args.workspace)
    temp = P.V.project_path(root, args.temp_folder)
    launcher = f"open_{root.name}_vscode.cmd"
    plan = P.I.Plan(root=root)
    P.I.plan_launcher(plan, {
        "paths": {"launcher": launcher},
        "launcher": {"enabled": True, "workspace_relative": workspace, "temp_relative": os.path.relpath(temp, root),
                     "code_exe": args.code_exe or code_exe(root / launcher)},
    })
    if os.name != "nt":
        plan.actions.append(("NOTE", "the launcher runs only on Windows"))
    return plan


def self_test(folder: Path, expect: P.Expect) -> None:
    root = P.sample_project(folder / "first")
    launcher = "open_Sample_vscode.cmd"
    P.check_task(expect, build, root, parse_args([]), {launcher})
    text = (root / launcher).read_text(encoding="utf-8")
    expect("launcher_written", r"%~dp0.vscode\project.code-workspace" in text and r"%~dp0.agent-temp\claude" in text
           and not P.V.TEMPLATE_PLACEHOLDER.search(text), "the launcher names the workspace and the temp folder")
    status, _ = P.attempt(build, root, parse_args(["--code-exe", r"C:\VS Code\Code.exe"]))
    expect("launcher_kept", status == 2 and (root / launcher).read_text(encoding="utf-8") == text,
           "a launcher that differs is never overwritten")
    (root / launcher).unlink()
    made, _ = P.attempt(build, root, parse_args(["--code-exe", r"C:\VS Code\Code.exe"]))
    again, lines = P.attempt(build, root, parse_args([]))
    expect("code_exe_kept", made == 0 and again == 0 and any(line.startswith("KEEP") for line in lines),
           "a launcher that names its Code.exe matches again without --code-exe")
    (root / P.DEFAULT_WORKSPACE).unlink()
    status, _ = P.attempt(build, root, parse_args([]))
    expect("workspace_required", status == 2, "a project without a workspace file is refused")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__, workspace=True)
    parser.add_argument("--temp-folder", default=".agent-temp/claude", help="Claude Code's temp folder in the project")
    parser.add_argument("--code-exe", help="the path to Code.exe, for a VS Code the launcher would not find itself")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
