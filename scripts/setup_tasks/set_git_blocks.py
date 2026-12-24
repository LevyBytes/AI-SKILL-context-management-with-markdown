#!/usr/bin/env python3
"""Keep a project's agents from running Git and gh commands that change something."""

from __future__ import annotations

import argparse
import json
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
    copy = f'python scripts/copy_tools.py --project-root "{root}" --apply'
    install = f'python "{scripts / "check_hooks.py"}" --project-root "{root}" --install {harness}'
    data = P.V.strict_json(path.read_bytes(), path.name) if path.is_file() else {}
    state, problem = P.V.HOOK_CHECKER.git_hook(harness, data), P.V.HOOK_CHECKER.git_scripts_problem(scripts)
    if state == "on" and problem:
        return "OPEN", f"{harness}: {problem}, so its hook refuses no Git command. Once the owner approves, run {copy}"
    if state == "on":   # the file alone does not show that the agent runs it
        trusted = "the project and its hooks are trusted" if harness == "codex" else "the project's folder is trusted"
        return "KEEP", (f"{harness}: its hook file refuses every Git and gh command that changes something. It works once "
                        f"{trusted}, which check_hooks.py checks")
    ours = "context_hooks.py" in json.dumps(data)   # replaced; anyone else's hooks are left for the owner to compare
    what = f"its hook file lets agents change Git, with {P.V.GIT_FLAG}" if state == "off" else (
        "its hook file has no PreToolUse handler that runs context_hooks.py, with its options, for every shell tool" if ours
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


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__)
    parser.add_argument("--harness", action="append", choices=P.HARNESSES,
                        help="block Git for this agent, once for each; by default each agent whose settings the project has")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build))
