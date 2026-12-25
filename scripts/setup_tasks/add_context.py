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


def self_test(folder: Path, expect: P.Expect) -> None:
    root = P.sample_project(folder / "both")
    (root / "PROJECT_BRIEF.md").write_text("# Mine\n", encoding="utf-8", newline="\n")
    before = P.files(root)
    args = parse_args([])
    status, _ = P.attempt(build, root, args, apply=False)
    expect("dry_run", status == 0 and P.files(root) == before, f"a dry run writes nothing (exit {status})")
    status, lines = P.attempt(build, root, args)
    after = P.files(root)
    expect("apply", status == 0 and all(after[name] == data for name, data in before.items())
           and {"CLAUDE.md", "AGENTS.md", "GEMINI.md", "context/CHECKPOINT_GEMINI.md", "context/TASKS.json", "context/TOOLS.yaml", "context/scripts/tasks.py"} <= set(after)
           and not (root / ".claude").exists() and not (root / ".codex").exists(),
           f"the missing documents and their scripts are added, existing ones and agent settings left alone ({lines[-1:]})")
    status, _ = P.attempt(build, root, args)
    expect("second_run", status == 0 and P.files(root) == after, "a second run changes nothing")
    taken = P.sample_project(folder / "taken")
    (taken / "CLAUDE.md").mkdir()
    before = P.files(taken)
    status, lines = P.attempt(build, taken, args)
    expect("place_taken", status == 2 and P.files(taken) == before and any(
        line.startswith("CONFLICT CLAUDE.md: a folder is where") for line in lines),
        f"a folder where a router must be is a conflict before anything is written ({lines[-2:]})")

    for harness, other in (("claude", "codex"), ("codex", "claude")):
        root = P.sample_project(folder / harness)
        status, lines = P.attempt(build, root, parse_args(["--harness", harness]))
        router = (root / ROUTERS[harness]).read_text(encoding="utf-8") if status == 0 else ""
        brief = (root / "PROJECT_BRIEF.md").read_text(encoding="utf-8") if status == 0 else ""
        linked = P.V.markdown_link_targets(router, root / ROUTERS[harness], root)
        broken = [name for name in linked if not (root / name).exists()]
        expect(f"only_{harness}", status == 0 and not (root / ROUTERS[other]).exists() and linked and not broken
               and f"context/CHECKPOINT_{harness.upper()}.md" in router
               and not (root / f"context/CHECKPOINT_{other.upper()}.md").exists() and "`Sample`" in brief
               and not (root / "GEMINI.md").exists() and not (root / "context/CHECKPOINT_GEMINI.md").exists(),
               f"--harness {harness} writes that router and checkpoint alone ({lines[-1:]})")

    # GEMINI.md added to a project whose AGENTS.md exists: that file is imported and kept, and no other agent's files appear.
    root = P.sample_project(folder / "gemini")
    refused, _ = P.attempt(build, root, parse_args(["--harness", "gemini"]))
    nothing = not (root / "GEMINI.md").exists() and not (root / "context").exists()
    (root / "AGENTS.md").write_text("# Mine\n\n## Rules\n\n- Keep this.\n", encoding="utf-8", newline="\n")
    status, lines = P.attempt(build, root, parse_args(["--harness", "gemini"]))
    gemini = (root / "GEMINI.md").read_text(encoding="utf-8") if status == 0 else ""
    expect("only_gemini", refused != 0 and nothing and status == 0 and "\n@./AGENTS.md\n" in gemini
           and (root / "AGENTS.md").read_text(encoding="utf-8") == "# Mine\n\n## Rules\n\n- Keep this.\n"
           and (root / "context/CHECKPOINT_GEMINI.md").is_file() and not (root / "CLAUDE.md").exists()
           and not (root / "context/CHECKPOINT_CODEX.md").exists(),
           f"--harness gemini needs an AGENTS.md to import, then adds GEMINI.md and its checkpoint alone ({lines[-1:]})")

    root = P.sample_project(folder / "prefix")
    root = root.rename(root.with_name("Mine_Sample"))
    status, _ = P.attempt(build, root, parse_args(["--harness", "claude", "--name-prefix", "Mine_"]))
    headings = [(root / name).read_text(encoding="utf-8") for name in ("CLAUDE.md", "PROJECT_BRIEF.md")] if status == 0 else []
    expect("prefix_left_out", len(headings) == 2 and "\n# Sample instructions\n" in headings[0] and "\n# Sample\n" in headings[1],
           "the router's and the brief's headings leave the owner's prefix out")

    root = P.sample_project(folder / "separate")
    status, lines = P.attempt(build, root, parse_args(["--separate"]))
    texts = {name: (root / name).read_text(encoding="utf-8") if status == 0 else "" for name in ROUTERS.values()}
    expect("separate", status == 0 and all("## Context Documents" in text and "can differ from" in text for text in texts.values())
           and not P.V.imported_files(texts["GEMINI.md"], root / "GEMINI.md"),
           f"--separate writes a full router for each agent, with no import ({lines[-1:]})")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = P.parser(__doc__, workspace=True, prefix=True)
    parser.add_argument("--harness", action="append", choices=tuple(ROUTERS),
                        help="write this agent's router and checkpoint, once for each; by default all three")
    parser.add_argument("--separate", action="store_true",
                        help="write a full router for each agent, free to differ, instead of a GEMINI.md that imports AGENTS.md")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(P.main(parse_args(None), build, self_test))
