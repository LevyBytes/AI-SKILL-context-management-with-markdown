#!/usr/bin/env python3
"""Link skills kept in one central folder into agents' and projects' skills folders, so every project shares one copy.

Usage:
  python link_skills.py [--skills-root <central folder>] [--project-root <project folder>] [--into <skills folder>]...
                        [--harness claude|codex]... [--skill <name>]... [--exclude <name>]... [--apply]

The central folder defaults to the DEVSKILLS environment variable. Each skill is a direct subfolder of it holding
SKILL.md; every skill is linked unless --skill names some, and --exclude leaves any out. The skills folders are the
--into folders; without --into they are the ones each harness reads: Claude Code's .claude/skills and Codex's
.agents/skills, inside --project-root when it is given and in the user's home folder otherwise. --harness limits those
to one harness.

Without --apply the script prints its plan: each link it would make, each link that is already correct and each
conflict. With --apply it makes the planned links and any missing skills folder: on Windows a directory junction, made
directly rather than through cmd, so no character in a path can break it, and with no administrator rights; elsewhere a
symbolic link. It never deletes, moves or replaces anything: a name that is already a folder, a file or a link to
somewhere else is a conflict, and when any conflict exists it makes no link at all. Links made in a project are not in
its setup manifest, so the script prints the search exclusions that keep VS Code from searching the linked skills; a
project with a manifest lists its links there instead, in skill_sources or skill_links. Exit status 0 means nothing
conflicted, 1 a conflict, 2 refused input.
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/skill-links.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

# The folder each harness reads skills from, inside a project or the user's home folder.
SKILL_FOLDERS = {"claude": Path(".claude") / "skills", "codex": Path(".agents") / "skills"}


class Refusal(ValueError):
    """The input cannot be used; nothing was changed."""


@dataclass
class Step:
    action: str  # "link", "kept" or "conflict"
    skill: str
    link: Path
    target: Path
    detail: str = ""


def through_link(path: Path) -> Path | None:
    """The first existing component of an absolute path that is a junction or symbolic link."""
    for part in (path, *path.parents):
        if part.exists() or part.is_symlink():
            if part.is_symlink() or part.is_junction():
                return part
    return None


def linked_to(path: Path) -> Path | None:
    """Where a junction or symbolic link points, or None when the path is not a link."""
    if not (path.is_symlink() or path.is_junction()):
        return None
    return Path(os.path.realpath(path))


def skills_in(root: Path, wanted: list[str], excluded: list[str]) -> list[str]:
    available = sorted(entry.name for entry in root.iterdir() if entry.is_dir() and (entry / "SKILL.md").is_file())
    for name in (*wanted, *excluded):
        if name in (".", "..") or "/" in name or "\\" in name:
            raise Refusal(f"--skill and --exclude take a skill folder name, not a path: {name}")
    for name in wanted:
        if not (root / name / "SKILL.md").is_file():
            raise Refusal(f"{root / name} is not a skill folder with SKILL.md")
    chosen = [name for name in (list(dict.fromkeys(wanted)) or available) if name not in excluded]
    if not chosen:
        raise Refusal(f"{root} holds no skill folders with SKILL.md to link" + (" after --exclude" if excluded else ""))
    return chosen


def plan(skills_root: Path, targets: list[Path], wanted: list[str], excluded: list[str] | None = None) -> list[Step]:
    root = Path(os.path.abspath(skills_root))
    if not root.is_dir():
        raise Refusal(f"No central skills folder at {root}")
    for path in (root, *(Path(os.path.abspath(target)) for target in targets)):
        hop = through_link(path)
        if hop is not None:
            raise Refusal(f"{path} passes through the link {hop}; name the real folder instead")
    steps = []
    for name in skills_in(root, wanted, excluded or []):
        source = Path(os.path.realpath(root / name))
        for target in targets:
            link = Path(os.path.abspath(target)) / name
            if Path(os.path.realpath(link.parent)) == Path(os.path.realpath(root)) and link.parent.exists():
                raise Refusal(f"{target} is the central folder itself")
            pointed = linked_to(link)
            if pointed is not None:
                if os.path.normcase(str(pointed)) == os.path.normcase(str(source)):
                    steps.append(Step("kept", name, link, source, "already links to the central copy"))
                else:
                    steps.append(Step("conflict", name, link, source, f"a link to {pointed}"))
            elif link.exists():
                steps.append(Step("conflict", name, link, source, "a folder" if link.is_dir() else "a file"))
            else:
                steps.append(Step("link", name, link, source))
    return steps


def default_targets(project: Path | None, harnesses: list[str]) -> list[Path]:
    """The skills folder of each harness, in the project when one is given and in the user's home folder otherwise."""
    base = Path(os.path.abspath(project)) if project is not None else Path.home()
    return [base / SKILL_FOLDERS[harness] for harness in (harnesses or list(SKILL_FOLDERS))]


def make_link(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        # CPython's own junction call: cmd /c mklink /J would parse &, ^ and % in a path as cmd syntax and fail.
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)
    if linked_to(link) is None or os.path.normcase(str(linked_to(link))) != os.path.normcase(str(target)):
        raise OSError(f"{link} does not resolve to {target} after linking")


def search_exclusions(steps: list[Step], project: Path) -> list[str]:
    """The VS Code search.exclude pattern of each link inside the project, relative to the project folder."""
    root = Path(os.path.abspath(project))
    patterns = []
    for step in steps:
        if step.action != "conflict" and step.link.is_relative_to(root):
            patterns.append(step.link.relative_to(root).as_posix())
    return patterns


def run(skills_root: Path, targets: list[Path], wanted: list[str], apply: bool, excluded: list[str] | None = None,
        project: Path | None = None) -> int:
    steps = plan(skills_root, targets, wanted, excluded)
    conflicts = [step for step in steps if step.action == "conflict"]
    for step in steps:
        label = {"link": "LINK" if apply and not conflicts else "PLAN", "kept": "KEPT", "conflict": "CONFLICT"}[step.action]
        detail = f" ({step.detail})" if step.detail else ""
        print(f"{label:9}{step.link} -> {step.target}{detail}")
    if conflicts:
        print(f"SUMMARY  links=0 kept={sum(s.action == 'kept' for s in steps)} conflicts={len(conflicts)}; nothing was linked")
        return 1
    made = 0
    if apply:
        for step in steps:
            if step.action == "link":
                make_link(step.link, step.target)
                made += 1
    if project is not None:
        patterns = search_exclusions(steps, project)
        if patterns:
            print("NOTE     VS Code search follows these links into the skills unless the workspace excludes them; add "
                  "each to search.exclude as true, or list the links in the setup manifest, which adds them: "
                  + ", ".join(patterns))
    planned = sum(step.action == "link" for step in steps)
    verb = "links" if apply else "planned"
    print(f"SUMMARY  {verb}={made if apply else planned} kept={sum(s.action == 'kept' for s in steps)} conflicts=0"
          + ("" if apply else "; add --apply to make them"))
    return 0


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print(f"FAILED   python_version: Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skills-root", type=Path, help="the central folder; each skill is a subfolder holding SKILL.md "
                        "(default: the DEVSKILLS environment variable)")
    parser.add_argument("--project-root", type=Path, help="link into this project's .claude/skills and .agents/skills "
                        "instead of the user's")
    parser.add_argument("--into", type=Path, action="append", help="a skills folder to link into; repeat it for each "
                        "(default: each harness's skills folder in the project or the home folder)")
    parser.add_argument("--harness", choices=sorted(SKILL_FOLDERS), action="append", default=[],
                        help="link only for this harness; repeat it for both (the default)")
    parser.add_argument("--skill", action="append", default=[], help="a skill to link; repeat it, or leave it out for every skill")
    parser.add_argument("--exclude", action="append", default=[], help="a skill to leave out; repeat it for each")
    parser.add_argument("--apply", action="store_true", help="make the planned links")
    args = parser.parse_args(argv)
    skills_root = args.skills_root or (Path(os.environ["DEVSKILLS"]) if os.environ.get("DEVSKILLS") else None)
    if skills_root is None:
        print("FAILED   arguments: pass --skills-root, or set DEVSKILLS to the central skills folder")
        return 2
    if args.project_root is not None and not args.project_root.is_dir():
        print(f"FAILED   arguments: --project-root is not a folder: {args.project_root}")
        return 2
    if args.into and args.harness:
        print("FAILED   arguments: --harness chooses the default skills folders; with --into, name the folders only")
        return 2
    targets = args.into or default_targets(args.project_root, args.harness)
    try:
        return run(skills_root, targets, args.skill, args.apply, args.exclude, args.project_root)
    except (Refusal, OSError) as exc:
        print(f"FAILED   refused: {exc}")
        return 2


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
