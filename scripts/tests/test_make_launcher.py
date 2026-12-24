#!/usr/bin/env python3
"""Tests for scripts/setup_tasks/make_launcher.py."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_task_samples as T  # noqa: E402
import support  # noqa: E402

S = support.load("setup_tasks/make_launcher.py")


def self_test(folder: Path, expect: T.Expect) -> None:
    root = T.sample_project(folder / "first")
    launcher = "open_Sample_vscode.cmd"
    T.check_task(expect, S.build, root, S.parse_args([]), {launcher})
    text = (root / launcher).read_text(encoding="utf-8")
    expect("launcher_written", r"%~dp0_workspace\project.code-workspace" in text and r"%~dp0work\temp" in text
           and not S.P.V.TEMPLATE_PLACEHOLDER.search(text), "the launcher names the workspace and the temp folder")
    status, _ = T.attempt(S.build, root, S.parse_args(["--code-exe", r"C:\VS Code\Code.exe"]))
    expect("launcher_kept", status == 2 and (root / launcher).read_text(encoding="utf-8") == text,
           "a launcher that differs is never overwritten")
    (root / launcher).unlink()
    made, _ = T.attempt(S.build, root, S.parse_args(["--code-exe", r"C:\VS Code\Code.exe"]))
    again, lines = T.attempt(S.build, root, S.parse_args([]))
    expect("code_exe_kept", made == 0 and again == 0 and any(line.startswith("KEEP") for line in lines),
           "a launcher that names its Code.exe matches again without --code-exe")
    # A folder may have a % in its name, which CMD would read as the start of a variable.
    marked = T.sample_project(folder / "marked")
    odd = marked / "_workspace" / "notes%TEMP%.code-workspace"
    (marked / S.P.DEFAULT_WORKSPACE).rename(odd)
    status, _ = T.attempt(S.build, marked, S.parse_args(["--temp-folder", "work/50%OFF%"]))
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
    prefixed = root.rename(root.with_name("Mine_Sample"))
    (prefixed / launcher).unlink()
    status, _ = T.attempt(S.build, prefixed, S.parse_args(["--name-prefix", "Mine_"]))
    wrong, _ = T.attempt(S.build, prefixed, S.parse_args(["--name-prefix", "Other_"]))
    expect("prefix_left_out", status == 0 and wrong == 2 and [path.name for path in prefixed.glob("*.cmd")] == [launcher],
           "the launcher's name leaves the owner's prefix out, and a prefix the folder lacks is refused")
    root = prefixed.rename(root)
    (root / S.P.DEFAULT_WORKSPACE).unlink()
    status, _ = T.attempt(S.build, root, S.parse_args([]))
    expect("workspace_required", status == 2, "a project without a workspace file is refused")


if __name__ == "__main__":
    raise SystemExit(support.main(lambda work: T.run_self_test(work, self_test)))
