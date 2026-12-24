#!/usr/bin/env python3
"""Copy the skill's project tools and their manuals into a project, so its agents and rules use them by project paths.

Usage:
  copy_tools.py --project-root <folder with CLAUDE.md or AGENTS.md> [--docs context] [--apply]   plan, or write the copies

A project tool is a script whose TOOL_MAP says "project": True, one that works on the project's own files; this script,
which runs from the skill, is the one exception. Each project tool is copied unchanged to <docs>/scripts/, and the
manual its TOOL_MAP names as its usage to <docs>/manuals/, each directly in that folder under its own name. Five more
manuals come with them: rule-metadata.md, which owner-decisions.md links to for each rule's metadata;
codex-compaction-prompt.md, tool-call-refusals.md and several-sessions.md, which hooks.md links to; and
features-hand-edits.md, which the record manuals link to. A manual's links are rewritten for the
copy: a link to a copied script or manual points to the copy, and a link to a skill file that is not copied keeps its
text without the link. Links inside code are left as written.

The project root is the folder that holds the project's CLAUDE.md or AGENTS.md; a folder with neither is refused. A
missing context folder is made. A missing copy is created, a copy that matches the skill is kept, and a copy that
differs from the skill is updated to it. The script writes nothing but the copies, and only with --apply; without it,
it prints the plan. Project setup runs the same plan.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
from pathlib import Path

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/initialization.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

SKILL = Path(__file__).resolve().parent.parent
SELF = Path(__file__).resolve().relative_to(SKILL / "scripts").as_posix()
ROUTERS = ("CLAUDE.md", "AGENTS.md")
EXTRA_MANUALS = ("rule-metadata.md", "context_management/codex-compaction-prompt.md",
                 "context_management/tool-call-refusals.md", "context_management/several-sessions.md",
                 "context_management/features-hand-edits.md")
SKIPPED_FOLDERS = {"__pycache__", "drafting"}
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
CODE = re.compile(r"(`+)(?:.+?)\1")
LINK = re.compile(r"\[((?:[^\]`]|`[^`]*`)+)\]\(([^)\s]+)\)")


def tool_map(path: Path) -> dict | None:
    """A script's TOOL_MAP, read from its source without running it; None when it has none."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "TOOL_MAP" for t in node.targets):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                return None
            return value if isinstance(value, dict) else None
    return None


def project_tools(skill: Path = SKILL) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The project tools' paths under scripts/ and the manuals' paths under references/, each sorted."""
    base = skill / "scripts"
    scripts, manuals = [], set(EXTRA_MANUALS)
    for path in sorted(base.rglob("*.py")):
        relative = path.relative_to(base)
        if SKIPPED_FOLDERS.intersection(relative.parts) or relative.as_posix() == SELF:
            continue
        found = tool_map(path)
        if not found or found.get("project") is not True:
            continue
        usage = str(found.get("usage", ""))
        if not (usage.startswith("references/") and usage.endswith(".md") and (skill / usage).is_file()):
            raise RuntimeError(f"scripts/{relative.as_posix()}: its TOOL_MAP usage {usage!r} is not a manual in references/")
        scripts.append(relative.as_posix())
        manuals.add(usage.removeprefix("references/"))
    return tuple(scripts), tuple(sorted(manuals))


SCRIPTS, MANUALS = project_tools()


def targets() -> dict[str, str]:
    """Each copied skill file, by its path in the skill, and where its copy sits under the context folder."""
    copied = {f"scripts/{name}": f"scripts/{Path(name).name}" for name in SCRIPTS}
    copied.update({f"references/{name}": f"manuals/{Path(name).name}" for name in MANUALS})
    seen: dict[str, str] = {}
    for source, copy in copied.items():
        if copy in seen:
            raise RuntimeError(f"{seen[copy]} and {source} would both be copied to {copy}; rename one in the skill")
        seen[copy] = source
    return copied


def relink(source: str, text: str) -> str:
    """A manual's text with each relative link outside code pointing to the copy, or turned into plain text."""
    copied = targets()
    here = os.path.dirname(copied[source])

    def rewrite(match: re.Match[str]) -> str:
        label, target = match.group(1), match.group(2)
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
            return match.group(0)
        path, _, anchor = target.partition("#")
        resolved = os.path.normpath(os.path.join(os.path.dirname(source), path)).replace(os.sep, "/")
        if resolved in copied:
            new = os.path.relpath(copied[resolved], here or ".").replace(os.sep, "/")
            return f"[{label}]({new}{'#' + anchor if anchor else ''})"
        return label if (SKILL / resolved).exists() else match.group(0)

    lines, fenced = [], False
    for line in text.split("\n"):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            spans = [(code.start(), code.end()) for code in CODE.finditer(line)]
            line = LINK.sub(lambda m: m.group(0) if any(a <= m.start() < b for a, b in spans) else rewrite(m), line)
        lines.append(line)
    return "\n".join(lines)


def copies(skill: Path = SKILL) -> dict[str, bytes]:
    """Each copy's path under the context folder and its bytes."""
    out = {}
    for source, copy in targets().items():
        data = (skill / source).read_bytes()
        out[copy] = relink(source, data.decode("utf-8")).encode("utf-8") if source.endswith(".md") else data
    return out


def plan(root: Path, docs: str) -> tuple[dict[Path, bytes], list[tuple[str, str]]]:
    """The writes and actions that make the project's copies match the skill's."""
    folder = root / docs
    writes: dict[Path, bytes] = {}
    actions: list[tuple[str, str]] = []
    for name, data in copies().items():
        target = folder / name
        label = f"{docs}/{name}"
        if not target.is_file():
            writes[target] = data
            actions.append(("CREATE", f"{label}: copied from the skill"))
        elif target.read_bytes() == data:
            actions.append(("KEEP", f"{label}: matches the skill"))
        else:
            writes[target] = data
            actions.append(("UPDATE", f"{label}: differs from the skill and is copied again"))
    return writes, actions


def apply(writes: dict[Path, bytes]) -> None:
    for path, data in writes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(path.name + ".copying")
        staged.write_bytes(data)
        os.replace(staged, path)


def run(root: Path, docs: str, write: bool, out=print) -> int:
    root = Path(os.path.abspath(root))
    if not any((root / name).is_file() for name in ROUTERS):
        out(f"REFUSED  {root} holds neither CLAUDE.md nor AGENTS.md; pass the folder that holds the project's "
            "CLAUDE.md or AGENTS.md")
        return 2
    folder = Path(os.path.abspath(root / docs))
    if not folder.is_relative_to(root) or folder == root:
        out(f"REFUSED  --docs {docs!r} must name a folder inside the project, such as context")
        return 2
    if folder.exists() and not folder.is_dir():
        out(f"REFUSED  {docs} in {root} is a file, not the context folder")
        return 2
    if not folder.is_dir():
        out(f"CREATE   {docs}/: the project's context folder")
    writes, actions = plan(root, docs)
    for kind, detail in actions:
        out(f"{kind:8} {detail}")
    if write:
        apply(writes)
        out(f"WROTE    {len(writes)} files")
    else:
        out(f"PLAN     nothing written; rerun with --apply to write {len(writes)} files")
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", type=Path, help="the project's folder, the one that holds its CLAUDE.md or AGENTS.md")
    parser.add_argument("--docs", default="context", help="the project's context folder, relative to the project root")
    parser.add_argument("--apply", action="store_true", help="write the copies; without it, only print the plan")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.project_root is None:
        print("REFUSED  --project-root is required")
        return 2
    root = Path(os.path.abspath(args.project_root))
    if not root.is_dir():
        print(f"REFUSED  {root} is not a folder")
        return 2
    return run(root, args.docs, args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
