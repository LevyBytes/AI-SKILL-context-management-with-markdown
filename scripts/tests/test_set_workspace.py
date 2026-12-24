#!/usr/bin/env python3
"""Tests for scripts/setup_tasks/set_workspace.py."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_task_samples as T  # noqa: E402
import support  # noqa: E402

S = support.load("setup_tasks/set_workspace.py")


def self_test(folder: Path, expect: T.Expect) -> None:
    root = folder / "New"
    root.mkdir()
    T.check_task(expect, S.build, root, S.parse_args([]), {S.P.DEFAULT_WORKSPACE})
    data = T.read_json(root / S.P.DEFAULT_WORKSPACE)
    expect("workspace_created", data == {
        "folders": [{"name": "New", "path": ".."}],
        "settings": {"window.title": "New${separator}${dirty}${activeEditorShort}${separator}${appName}",
                     "terminal.integrated.cwd": "${workspaceFolder:New}", "files.eol": "\n"}},
           "a new workspace lists the project and sets the title, terminal folder and LF")
    root = folder / "prefix" / "Mine_New"
    root.mkdir(parents=True)
    status, _ = T.attempt(S.build, root, S.parse_args(["--name-prefix", "Mine_"]))
    data = T.read_json(root / S.P.DEFAULT_WORKSPACE)
    wrong, _ = T.attempt(S.build, root, S.parse_args(["--name-prefix", "Other_"]))
    expect("prefix_left_out", status == 0 and data["settings"]["window.title"].startswith("New${separator}")
           and data["folders"][0]["name"] == "Mine_New" and wrong == 2,
           "the title leaves the owner's prefix out, the folder keeps it, and a prefix the folder lacks is refused")
    root = T.sample_project(folder / "existing", {"window.title": "Mine"})
    status, _ = T.attempt(S.build, root, S.parse_args([]))
    settings = T.read_json(root / S.P.DEFAULT_WORKSPACE)["settings"]
    expect("existing_kept", status == 0 and settings["window.title"] == "Mine" and settings["editor.rulers"] == [120]
           and settings["files.eol"] == "\n", "values the workspace already has stay as they are")
    (root / "second.code-workspace").write_text("{}\n", encoding="utf-8")
    several, _ = T.attempt(S.build, root, S.parse_args([]))
    outside, _ = T.attempt(S.build, root, S.parse_args(["--workspace", "../other.code-workspace"]))
    expect("workspace_choice", several == 2 and outside == 2 and not (root.parent / "other.code-workspace").exists(),
           "several workspace files need --workspace, and one outside the project is refused")


if __name__ == "__main__":
    raise SystemExit(support.main(lambda work: T.run_self_test(work, self_test)))
