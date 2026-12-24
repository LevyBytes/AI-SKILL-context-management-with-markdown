#!/usr/bin/env python3
"""Tests for scripts/setup_tasks/set_temp_folders.py."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_task_samples as T  # noqa: E402
import support  # noqa: E402

S = support.load("setup_tasks/set_temp_folders.py")


def self_test(folder: Path, expect: T.Expect) -> None:
    root = T.sample_project(folder / "first")
    args = S.parse_args(["--harness", "claude", "--harness", "codex"])
    T.check_task(expect, S.build, root, args, set(S.P.SETTINGS_FILES.values()))
    folders = {name: root / Path(folder) for name, folder in S.P.TEMP_FOLDERS.items()}
    claude = T.read_json(root / S.P.SETTINGS_FILES["claude"])
    codex = tomllib.loads((root / S.P.SETTINGS_FILES["codex"]).read_text(encoding="utf-8"))
    expect("temp_folders", folders == {"claude": root / "work" / "temp", "codex": root / "work" / "tmp"}
           and all(path.is_dir() for path in folders.values())
           and claude == {"env": {"CLAUDE_CODE_TMPDIR": str(folders["claude"])}}
           and codex == {"sandbox_workspace_write": {"exclude_tmpdir_env_var": True, "exclude_slash_tmp": True},
                         "shell_environment_policy": {"set": dict.fromkeys(S.P.V.CODEX_TEMP_VARIABLES, str(folders["codex"]))}},
           "both folders are made and only the temp settings are written")
    root = T.sample_project(folder / "taken")
    (root / "work").mkdir()
    (root / "work" / "tmp").write_text("a file", encoding="utf-8")
    before = T.files(root)
    status, lines = T.attempt(S.build, root, S.parse_args(["--harness", "claude", "--harness", "codex"]))
    dry, _ = T.attempt(S.build, root, S.parse_args(["--harness", "codex"]), apply=False)
    (root / "work" / "tmp").unlink()
    (root / "work").rmdir()
    (root / "work").write_text("a file", encoding="utf-8")
    above, _ = T.attempt(S.build, root, S.parse_args(["--harness", "codex"]))
    expect("place_taken", status == dry == above == 2 and "work/tmp" in before and not (root / "work").is_dir()
           and any("a file is where a folder must be" in line for line in lines),
           f"a file in the place of a temp folder, or of one above it, is a conflict and nothing is written ({status}, {dry}, {above})")

    root = T.sample_project(folder / "own")
    status, _ = T.attempt(S.build, root, S.parse_args(["--harness", "claude", "--folder", ".agent-temp"]))
    expect("own_folder", status == 0 and T.read_json(root / S.P.SETTINGS_FILES["claude"])["env"]["CLAUDE_CODE_TMPDIR"]
           == str(root / ".agent-temp" / "claude"), "--folder names another folder, with one in it for each agent")
    root = T.sample_project(folder / "refused")
    none, _ = T.attempt(S.build, root, S.parse_args([]))
    outside, _ = T.attempt(S.build, root, S.parse_args(["--harness", "claude", "--folder", "../temp"]))
    expect("refusals", none == 2 and outside == 2 and not (root / ".claude").exists()
           and not (root.parent / "temp").exists(),
           "a project with no agent settings needs --harness, and a folder outside the project is refused")


if __name__ == "__main__":
    raise SystemExit(support.main(lambda work: T.run_self_test(work, self_test)))
