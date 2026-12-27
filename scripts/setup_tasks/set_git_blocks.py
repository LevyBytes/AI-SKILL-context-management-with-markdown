#!/usr/bin/env python3
"""Keep a project's agents from running Git and gh commands that change something."""

from __future__ import annotations

import argparse
import json
import os
import shutil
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


def hook_state(root: Path, harness: str) -> tuple[str, str]:
    """What the harness's hook does to Git commands now, and what is still to be run when it does not refuse them."""
    scripts = root / "context" / "scripts"
    path = root / P.V.HOOK_FILES[harness]
    copy = f"python scripts/copy_tools.py --project-root {P.quoted(root)} --apply"
    if not any((root / name).is_file() for name in ("CLAUDE.md", "AGENTS.md")):   # copy_tools.py stops without a router
        copy = f"python scripts/setup_tasks/add_context.py --project-root {P.quoted(root)} --harness {harness} --apply"
    install = f"python {P.quoted(scripts / 'check_hooks.py')} --project-root {P.quoted(root)} --install {harness}"
    data = P.V.strict_json(path.read_bytes(), path.name) if path.is_file() else {}
    state, problem = P.V.HOOK_CHECKER.git_hook(harness, data, root), P.V.HOOK_CHECKER.git_scripts_problem(scripts)
    if state == "on" and problem:
        return "OPEN", f"{harness}: {problem}, so its hook refuses no Git command. Once the owner approves, run {copy}"
    if state == "on":   # the file alone does not show that the agent runs it
        trusted = "the project and its hooks are trusted" if harness == "codex" else "the project's folder is trusted"
        return "KEEP", (f"{harness}: its hook file refuses every Git and gh command that changes something. It works once "
                        f"{trusted}, which check_hooks.py checks")
    ours = "context_hooks.py" in json.dumps(data)   # replaced; anyone else's hooks are left for the owner to compare
    what = f"its hook file lets agents change Git, with {P.V.GIT_FLAG}" if state == "off" else (
        "its hook file has no PreToolUse handler that runs this project's context_hooks.py, with its options, for every shell tool" if ours
        else "no hook refuses Git commands")
    return "OPEN", (f"{harness}: {what}. Once the owner approves, run {f'{copy}, then ' if problem else ''}{install}"
                    f"{' --replace' if ours else ''} --apply")


def build(root: Path, args: argparse.Namespace) -> Any:
    plan = P.I.Plan(root=root)
    for harness in P.chosen_harnesses(root, args.harness):
        if harness == "claude":
            P.plan_harness(plan, harness, required_denials=[])   # the blocks come with the list, even an empty one
        plan.actions.append(hook_state(root, harness))
    return plan


def self_test(folder: Path, expect: P.Expect) -> None:
    root = P.sample_project(folder / "first")
    settings = root / P.SETTINGS_FILES["claude"]
    settings.parent.mkdir()
    settings.write_bytes(P.I.json_bytes({"model": "mine", "permissions": {"deny": ["Read(/secret/**)", "Bash(git push *)"]}}))
    args = parse_args([])
    P.check_task(expect, build, root, args, {P.SETTINGS_FILES["claude"]})
    written = P.read_json(settings)
    denied = written["permissions"].pop("deny")
    expect("blocks", denied[:2] == ["Read(/secret/**)", "Bash(git push *)"] and sorted(denied[1:]) == sorted(P.V.git_denials())
           and written == {"model": "mine", "permissions": {}},
           f"each block is added once, and the file's own entries and settings stay ({len(denied)} entries)")

    def said(root: Path, harness: str) -> str:
        return next((line for line in P.attempt(build, root, parse_args(["--harness", harness]), apply=False)[1]
                     if f"{harness}: " in line), "")
    import add_context   # here only, to run the command that a project without a router is given
    bare = P.sample_project(folder / "no-router of $Demo's")
    before = said(bare, "codex")
    made, _ = P.attempt(add_context.build, bare, add_context.parse_args(["--harness", "codex"]))
    after = said(bare, "codex")
    expect("router_first", f"add_context.py --project-root {P.quoted(bare)} --harness codex --apply, then python" in before
           and "copy_tools.py" not in before and made == 0 and "--install codex" in after and "add_context.py" not in after
           and "copy_tools.py" not in after,
           f"a project without a router, which copy_tools.py refuses, is told to add its context first, and that is enough ({after})")
    shown = P.quoted(bare)
    expect("literal_paths", before.count(shown) == 2 and P.quoted(bare / "context" / "scripts" / "check_hooks.py") in before
           and shown[0] == shown[-1] == "'" and shown.count("of $Demo''s" if os.name == "nt" else "of $Demo'\"'\"'s") == 1,
           f"a $ or a quote in a path reaches the command as it is ({shown})")
    (root / "AGENTS.md").write_text("# Router\n", encoding="utf-8", newline="\n")
    scripts, hooks = root / "context" / "scripts", root / P.V.HOOK_FILES["codex"]

    def hook_file(event: str, flag: str = "", at: str = ".") -> bytes:
        handler = {"type": "command", "command": f"python {at}/context/scripts/context_hooks.py --harness codex --project-root {at} {flag}".strip()}
        return P.I.json_bytes({"hooks": {event: [{"hooks": [handler]}]}})
    steps = [said(root, "codex")]
    hooks.parent.mkdir()
    hooks.write_bytes(hook_file("PreToolUse"))
    steps.append(said(root, "codex"))
    scripts.mkdir(parents=True)
    (scripts / "git_guard.py").write_bytes(b"")
    steps.append(said(root, "codex"))
    for name in P.V.HOOK_CHECKER.GIT_PARTS:
        shutil.copyfile(P.SCRIPTS / "context_management" / name, scripts / name)
    steps.append(said(root, "codex"))
    hooks.write_bytes(hook_file("PreToolUse", P.V.GIT_FLAG))
    steps.append(said(root, "codex"))
    hooks.write_bytes(hook_file("Stop"))
    steps.append(said(root, "codex"))
    hooks.write_bytes(hook_file("PreToolUse", at="../moved"))   # as in a project that was moved
    steps.append(said(root, "codex"))
    expect("hook_states", [line.split()[0] for line in steps] == ["OPEN", "OPEN", "OPEN", "KEEP", "OPEN", "OPEN", "OPEN"]
           and "copy_tools.py" in steps[0] and "--install codex" in steps[0] and "copy_tools.py" in steps[1]
           and "--install" not in steps[1] and "copy_tools.py" in steps[2] and "are trusted" in steps[3]
           and all("--replace" in step and "copy_tools.py" not in step for step in steps[4:]),
           "a hook that is missing, runs broken or older scripts or those of another folder, allows Git or reads no shell command "
           "is said, with the command that fixes it")
    root = P.sample_project(folder / "refused")
    none, _ = P.attempt(build, root, parse_args([]))
    settings = root / P.SETTINGS_FILES["claude"]
    settings.parent.mkdir()
    settings.write_bytes(b'{"permissions": {"deny": [')
    broken, _ = P.attempt(build, root, parse_args([]))
    expect("refusals", none == 2 and broken == 2 and settings.read_bytes() == b'{"permissions": {"deny": [',
           "a project with no agent settings needs --harness, and a settings file that is not JSON is left alone")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__)
    parser.add_argument("--harness", action="append", choices=P.HARNESSES,
                        help="block Git for this agent, once for each; by default each agent whose settings the project has")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
