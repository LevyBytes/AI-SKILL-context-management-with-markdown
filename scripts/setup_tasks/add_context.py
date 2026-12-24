#!/usr/bin/env python3
"""Add a project's missing context documents: its routers, brief, checkpoints and records, with the scripts they use."""

from __future__ import annotations

import argparse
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

ROUTERS = {"claude": "CLAUDE.md", "codex": "AGENTS.md", "gemini": "GEMINI.md"}
CLIENTS = {"claude": ["claude"], "codex": ["codex-cli", "codex-vscode"], "gemini": []}


def build(root: Path, args: argparse.Namespace) -> Any:
    harnesses = [name for name in ROUTERS if not args.harness or name in args.harness]
    routers = [ROUTERS[name] for name in harnesses]
    template = P.I.ASSETS / "setup-manifest.template.json"
    context = P.V.strict_json(template.read_bytes(), template.name)["context"]
    imports = {} if args.separate else {name: source for name, source in context["router_imports"].items() if name in routers}
    for name, source in imports.items():
        if source not in routers:
            if not (root / source).is_file():
                raise P.I.SetupError(f"{name} imports the shared sections from {source}, which the project does not have; "
                                     "add --harness codex to write it too, or --separate for a file that stands alone")
            routers.append(source)   # it exists, so it is kept as it is
    for field in ("objectives", "router_targets", "checkpoints"):
        context[field] = {name: value for name, value in context[field].items() if name in routers}
    context["checkpoints"] = {name: value for name, value in context["checkpoints"].items()
                              if name in [ROUTERS[harness] for harness in harnesses]}
    context["required_documents"] = []
    context["router_imports"] = imports
    if args.separate or not set(context["router_parity"]["routers"]) <= set(routers):
        context["router_parity"] = None
    space = P.Workspace(root, P.workspace_file(root, args.workspace, may_create=True))
    folders = space.folders or {root.name: root}
    manifest = {
        "project": {"identity": P.shown_name(root, args.name_prefix), "context_root": str(root), "source_root": str(root)},
        "workspace": {"folder_order": [str(path) for path in folders.values()], "folder_names": list(folders)},
        "providers": {},
        "context": context,
    }
    plan = P.I.Plan(root=root, hook_clients=[client for name in harnesses for client in CLIENTS[name]])
    for name in ("work_root", "tools_root"):
        P.plan_folder(plan, root / context[name])
    P.I.plan_context(plan, manifest)
    P.I.plan_copies(plan, manifest)
    P.I.plan_tools(plan, manifest)
    plan.actions.append(("NOTE", "fill in the __PLACEHOLDER__ text in the new brief and routers with the owner's words; "
                                 "context/scripts/check_hooks.py installs the hooks when the owner approves them"))
    return plan


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__, workspace=True, prefix=True)
    parser.add_argument("--harness", action="append", choices=tuple(ROUTERS),
                        help="write this agent's router and checkpoint, once for each; by default all three")
    parser.add_argument("--separate", action="store_true",
                        help="write a full router for each agent, free to differ, instead of a GEMINI.md that imports AGENTS.md")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build))
