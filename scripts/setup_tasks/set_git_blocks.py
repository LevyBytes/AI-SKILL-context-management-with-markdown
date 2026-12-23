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
    hooks = json.dumps(P.V.strict_json(path.read_bytes(), path.name).get("hooks")) if path.is_file() else ""
    if "context_hooks.py" not in hooks:
        needs = "" if (scripts / "git_guard.py").is_file() else f"{copy}, then "
        return "OPEN", f"{harness}: no hook refuses Git commands. Once the owner approves, run {needs}{install} --apply"
    if P.V.GIT_FLAG in hooks:
        return "OPEN", (f"{harness}: its hook file lets agents change Git, with {P.V.GIT_FLAG}. Once the owner approves, run "
                        f"{install} --replace --apply")
    if not (scripts / "git_guard.py").is_file():
        return "OPEN", (f"{harness}: its hook runs scripts from before the Git blocks, so it refuses none. Once the owner "
                        f"approves, run {copy}")
    return "KEEP", f"{harness}: its hook refuses every Git and gh command that changes something"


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
    scripts, hooks = root / "context" / "scripts", root / P.V.HOOK_FILES["codex"]
    steps = [said(root, "codex")]
    hooks.parent.mkdir()
    hooks.write_bytes(P.I.json_bytes({"hooks": {"Stop": ["python context_hooks.py"]}}))
    steps.append(said(root, "codex"))
    scripts.mkdir(parents=True)
    (scripts / "git_guard.py").write_bytes(b"")
    steps.append(said(root, "codex"))
    hooks.write_bytes(P.I.json_bytes({"hooks": {"Stop": [f"python context_hooks.py {P.V.GIT_FLAG}"]}}))
    steps.append(said(root, "codex"))
    expect("hook_states", [line.split()[0] for line in steps] == ["OPEN", "OPEN", "KEEP", "OPEN"]
           and "copy_tools.py" in steps[0] and "--install codex" in steps[0] and "copy_tools.py" in steps[1]
           and "--install" not in steps[1] and "--replace" in steps[3],
           "a hook that is missing, older than the blocks or told to allow Git is said, with the command that fixes it")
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
