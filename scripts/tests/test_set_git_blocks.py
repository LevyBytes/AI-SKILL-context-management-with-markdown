#!/usr/bin/env python3
"""Tests for scripts/setup_tasks/set_git_blocks.py."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_task_samples as T  # noqa: E402
import support  # noqa: E402

S = support.load("setup_tasks/set_git_blocks.py")


def self_test(folder: Path, expect: T.Expect) -> None:
    root = T.sample_project(folder / "first")
    settings = root / S.P.SETTINGS_FILES["claude"]
    settings.parent.mkdir()
    settings.write_bytes(S.P.I.json_bytes({"model": "mine", "permissions": {"deny": ["Read(/secret/**)", "Bash(git push *)"]}}))
    args = S.parse_args([])
    T.check_task(expect, S.build, root, args, {S.P.SETTINGS_FILES["claude"]})
    written = T.read_json(settings)
    denied = written["permissions"].pop("deny")
    expect("blocks", denied[:2] == ["Read(/secret/**)", "Bash(git push *)"] and sorted(denied[1:]) == sorted(S.P.V.git_denials())
           and written == {"model": "mine", "permissions": {}},
           f"each block is added once, and the file's own entries and settings stay ({len(denied)} entries)")

    def said(root: Path, harness: str) -> str:
        return next((line for line in T.attempt(S.build, root, S.parse_args(["--harness", harness]), apply=False)[1]
                     if f"{harness}: " in line), "")
    scripts, hooks = root / "context" / "scripts", root / S.P.V.HOOK_FILES["codex"]

    def hook_file(event: str, flag: str = "") -> bytes:
        handler = {"type": "command", "command": f"python context_hooks.py --harness codex --project-root . {flag}".strip()}
        return S.P.I.json_bytes({"hooks": {event: [{"hooks": [handler]}]}})
    steps = [said(root, "codex")]
    hooks.parent.mkdir()
    hooks.write_bytes(hook_file("PreToolUse"))
    steps.append(said(root, "codex"))
    scripts.mkdir(parents=True)
    (scripts / "git_guard.py").write_bytes(b"")
    steps.append(said(root, "codex"))
    for name in S.P.V.HOOK_CHECKER.GIT_PARTS:
        shutil.copyfile(S.P.SCRIPTS / "context_management" / name, scripts / name)
    steps.append(said(root, "codex"))
    hooks.write_bytes(hook_file("PreToolUse", S.P.V.GIT_FLAG))
    steps.append(said(root, "codex"))
    hooks.write_bytes(hook_file("Stop"))
    steps.append(said(root, "codex"))
    expect("hook_states", [line.split()[0] for line in steps] == ["OPEN", "OPEN", "OPEN", "KEEP", "OPEN", "OPEN"]
           and "copy_tools.py" in steps[0] and "--install codex" in steps[0] and "copy_tools.py" in steps[1]
           and "--install" not in steps[1] and "copy_tools.py" in steps[2] and "are trusted" in steps[3]
           and all("--replace" in step and "copy_tools.py" not in step for step in steps[4:]),
           "a hook that is missing, runs broken or older scripts, allows Git or reads no shell command is said, with the "
           "command that fixes it")
    root = T.sample_project(folder / "refused")
    none, _ = T.attempt(S.build, root, S.parse_args([]))
    settings = root / S.P.SETTINGS_FILES["claude"]
    settings.parent.mkdir()
    settings.write_bytes(b'{"permissions": {"deny": [')
    broken, _ = T.attempt(S.build, root, S.parse_args([]))
    expect("refusals", none == 2 and broken == 2 and settings.read_bytes() == b'{"permissions": {"deny": [',
           "a project with no agent settings needs --harness, and a settings file that is not JSON is left alone")


if __name__ == "__main__":
    raise SystemExit(support.main(lambda work: T.run_self_test(work, self_test)))
