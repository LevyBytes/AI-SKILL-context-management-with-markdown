#!/usr/bin/env python3
"""Write the Windows launcher that opens a project's workspace with the project's own Claude temp folder."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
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
    taken = next((place for place in (temp, *temp.parents) if os.path.lexists(place)), None)   # the launcher makes the folders below it
    if taken is not None and not taken.is_dir():
        raise P.I.SetupError(f"{taken} is a file where Claude Code's temp folder must be; move it, or give another folder with --temp-folder")
    launcher = f"open_{P.shown_name(root, args.name_prefix)}_vscode.cmd"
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
    expect("launcher_written", r"%~dp0_workspace\project.code-workspace" in text and r"%~dp0work\temp" in text
           and not P.V.TEMPLATE_PLACEHOLDER.search(text), "the launcher names the workspace and the temp folder")
    status, _ = P.attempt(build, root, parse_args(["--code-exe", r"C:\VS Code\Code.exe"]))
    expect("launcher_kept", status == 2 and (root / launcher).read_text(encoding="utf-8") == text,
           "a launcher that differs is never overwritten")
    (root / launcher).unlink()
    made, _ = P.attempt(build, root, parse_args(["--code-exe", r"C:\VS Code\Code.exe"]))
    again, lines = P.attempt(build, root, parse_args([]))
    expect("code_exe_kept", made == 0 and again == 0 and any(line.startswith("KEEP") for line in lines),
           "a launcher that names its Code.exe matches again without --code-exe")
    # A folder may have a % in its name, which CMD would read as the start of a variable.
    marked = P.sample_project(folder / "marked")
    odd = marked / "_workspace" / "notes%TEMP%.code-workspace"
    (marked / P.DEFAULT_WORKSPACE).rename(odd)
    status, _ = P.attempt(build, marked, parse_args(["--temp-folder", "work/50%OFF%"]))
    text = (marked / launcher).read_text(encoding="utf-8")
    shown = ""
    if os.name == "nt":   # what CMD itself makes of the two lines, without starting VS Code
        lines = [line for line in text.splitlines() if line.startswith(('set "WS=', 'set "CLAUDE_CODE_TMPDIR='))]
        probe = marked / "probe.cmd"
        probe.write_bytes("\n".join(["@echo off", *lines, 'echo "%WS%" "%CLAUDE_CODE_TMPDIR%"', ""]).encode("utf-8"))
        shown = subprocess.run([os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(probe)], capture_output=True, text=True,
                               creationflags=subprocess.CREATE_NO_WINDOW).stdout
    expect("percent_kept", status == 0 and r"_workspace\notes%%TEMP%%.code-workspace" in text and r"work\50%%OFF%%" in text
           and (os.name != "nt" or f'"{odd}" "{marked / "work" / "50%OFF%"}"' in shown),
           f"a % in the workspace's or the temp folder's name reaches VS Code as it is {shown.strip()}")
    blocked = P.sample_project(folder / "blocked")
    (blocked / "work").write_text("mine", encoding="utf-8")
    first, lines = P.attempt(build, blocked, parse_args([]))
    (blocked / "work").unlink()
    (blocked / "work").mkdir()
    (blocked / "work" / "temp").write_text("mine", encoding="utf-8")
    second, _ = P.attempt(build, blocked, parse_args([]))
    other, _ = P.attempt(build, blocked, parse_args(["--temp-folder", "work/other/deep"]))
    expect("temp_folder_taken", (first, second, other) == (2, 2, 0) and "--temp-folder" in "\n".join(lines) and not (blocked / "work" / "other").exists(),
           f"a file at the temp folder's place, or above it, is refused with nothing written, and a missing folder is not {(first, second, other)}")
    prefixed = root.rename(root.with_name("Mine_Sample"))
    (prefixed / launcher).unlink()
    status, _ = P.attempt(build, prefixed, parse_args(["--name-prefix", "Mine_"]))
    wrong, _ = P.attempt(build, prefixed, parse_args(["--name-prefix", "Other_"]))
    expect("prefix_left_out", status == 0 and wrong == 2 and [path.name for path in prefixed.glob("*.cmd")] == [launcher],
           "the launcher's name leaves the owner's prefix out, and a prefix the folder lacks is refused")
    root = prefixed.rename(root)
    (root / P.DEFAULT_WORKSPACE).unlink()
    status, _ = P.attempt(build, root, parse_args([]))
    expect("workspace_required", status == 2, "a project without a workspace file is refused")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__, workspace=True, prefix=True)
    parser.add_argument("--temp-folder", default=P.TEMP_FOLDERS["claude"], help="Claude Code's temp folder in the project")
    parser.add_argument("--code-exe", help="the path to Code.exe, for a VS Code the launcher would not find itself")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
