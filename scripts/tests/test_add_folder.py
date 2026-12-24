#!/usr/bin/env python3
"""Tests for scripts/setup_tasks/add_folder.py."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_task_samples as T  # noqa: E402
import support  # noqa: E402

S = support.load("setup_tasks/add_folder.py")


def self_test(folder: Path, expect: T.Expect) -> None:
    extra = folder / "extra"
    extra.mkdir()
    root = T.sample_project(folder / "first")
    args = S.parse_args(["--folder", str(extra), "--name", "Extra", "--harness", "claude", "--harness", "codex"])
    T.check_task(expect, S.build, root, args, {S.P.DEFAULT_WORKSPACE, *S.P.SETTINGS_FILES.values()})
    data = T.read_json(root / S.P.DEFAULT_WORKSPACE)
    claude = T.read_json(root / S.P.SETTINGS_FILES["claude"])
    codex = tomllib.loads((root / S.P.SETTINGS_FILES["codex"]).read_text(encoding="utf-8"))
    expect("folder_added", [entry["name"] for entry in data["folders"]] == ["Sample", "Extra"]
           and claude == {"permissions": {"additionalDirectories": [str(extra)]}}
           and codex == {"sandbox_workspace_write": {"writable_roots": [str(extra)]}},
           "the folder is in the workspace and both agents' settings, which gain nothing else")

    # Two folders under one label, neither with a name of its own: the one already listed only gains the agent's access.
    root = T.sample_project(folder / "twice")
    for name in ("first", "second"):
        (root / name / "lib").mkdir(parents=True)
    listed = T.read_json(root / S.P.DEFAULT_WORKSPACE)
    listed["folders"] += [{"path": "../first/lib"}, {"path": "../second/lib"}]
    (root / S.P.DEFAULT_WORKSPACE).write_bytes(S.P.I.json_bytes(listed))
    status, lines = T.attempt(S.build, root, S.parse_args(["--folder", "first/lib", "--harness", "claude"]))
    expect("same_label_twice", status == 0 and T.read_json(root / S.P.DEFAULT_WORKSPACE) == listed and T.read_json(
        root / S.P.SETTINGS_FILES["claude"])["permissions"]["additionalDirectories"] == [str(root / "first" / "lib")],
        f"a listed folder is found by its path, also when another one has its label ({lines[-1:]})")

    root = T.sample_project(folder / "claude")
    settings = root / S.P.SETTINGS_FILES["claude"]
    settings.parent.mkdir()
    settings.write_bytes(S.P.I.json_bytes({"model": "kept", "permissions": {"additionalDirectories": ["elsewhere"]}}))
    status, _ = T.attempt(S.build, root, S.parse_args(["--folder", str(extra)]))
    expect("harness_found", status == 0 and not (root / ".codex").exists() and T.read_json(settings) == {
        "model": "kept", "permissions": {"additionalDirectories": ["elsewhere", str(extra)]}},
        "without --harness only the settings the project has are changed, and what they hold stays")

    root = T.sample_project(folder / "refused")
    before = T.files(root)
    missing, _ = T.attempt(S.build, root, S.parse_args(["--folder", str(folder / "absent")]))
    no_harness, _ = T.attempt(S.build, root, S.parse_args(["--folder", str(extra)]))
    unchanged = T.files(root) == before
    only, _ = T.attempt(S.build, root, S.parse_args(["--folder", str(extra), "--workspace-only"]))
    expect("refusals", missing == 2 and no_harness == 2 and unchanged and only == 0,
           "a missing folder and a project with no agent settings are refused; --workspace-only needs no settings")


if __name__ == "__main__":
    raise SystemExit(support.main(lambda work: T.run_self_test(work, self_test)))
