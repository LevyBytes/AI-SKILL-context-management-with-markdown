#!/usr/bin/env python3
"""Link skills kept in one central folder into agents' and projects' skills folders, so every project shares one copy.

Usage:
  python link_skills.py [--skills-root <central folder>] [--project-root <project folder>] [--into <skills folder>]...
                        [--harness claude|codex]... [--skill <name>]... [--exclude <name>]... [--apply]
  python link_skills.py --self-test --work <fixture folder>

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
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/skill-links.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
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


# Self-test over disposable folders.

def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="link-skills-", dir=work))
    results: list[tuple[str, bool, str]] = []

    def check(name: str, test) -> None:
        try:
            results.append((name, True, test()))
        except Exception as exc:  # each check reports on its own
            results.append((name, False, f"{type(exc).__name__}: {exc}"))

    central = base / "skills"
    for name in ("alpha", "beta"):
        (central / name).mkdir(parents=True)
        (central / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8", newline="\n")
    (central / "notes").mkdir()
    agents = base / "agent" / "skills"
    project = base / "project" / ".claude" / "skills"
    can_link = True
    try:
        probe = base / "probe"
        make_link(probe, central / "alpha")
        os.rmdir(probe) if os.name == "nt" else probe.unlink()
    except OSError:
        can_link = False

    def planning() -> str:
        steps = plan(central, [agents], [])
        assert [(s.action, s.skill) for s in steps] == [("link", "alpha"), ("link", "beta")], steps
        assert not agents.exists(), "planning created the target folder"
        return "plans one link per skill with SKILL.md, skips other folders and changes nothing"

    def applying() -> str:
        if not can_link:
            return "SKIPPED: this platform could not create a junction or symlink without privilege"
        assert run(central, [agents, project], [], True) == 0
        for folder in (agents, project):
            for name in ("alpha", "beta"):
                assert linked_to(folder / name) == Path(os.path.realpath(central / name)), folder / name
                assert (folder / name / "SKILL.md").read_text(encoding="utf-8").startswith("---")
        return "links every skill into each target, and each link resolves to the central copy"

    def repeated() -> str:
        if not can_link:
            return "SKIPPED: no links on this platform"
        steps = plan(central, [agents], [])
        assert all(step.action == "kept" for step in steps), steps
        assert run(central, [agents], [], True) == 0
        return "a second run keeps the existing links and makes none"

    def conflicts() -> str:
        target = base / "conflicts"
        (target / "alpha").mkdir(parents=True)
        (target / "beta").write_text("file", encoding="utf-8")
        steps = plan(central, [target], [])
        assert [(s.action, s.detail) for s in steps] == [("conflict", "a folder"), ("conflict", "a file")], steps
        assert run(central, [target], [], True) == 1
        assert (target / "alpha").is_dir() and not linked_to(target / "alpha") and (target / "beta").is_file()
        detail = "a folder and a file are conflicts, nothing is linked and both stay as they were"
        if can_link:
            other = base / "other"
            (other / "gamma").mkdir(parents=True)
            elsewhere = base / "elsewhere"
            make_link(elsewhere / "alpha", other / "gamma")
            assert plan(central, [elsewhere], ["alpha"])[0].action == "conflict"
            detail += "; so is a link to another folder"
        return detail

    def choosing() -> str:
        steps = plan(central, [base / "single"], ["beta"])
        assert [(s.action, s.skill) for s in steps] == [("link", "beta")], steps
        steps = plan(central, [base / "single"], [], ["alpha"])
        assert [(s.action, s.skill) for s in steps] == [("link", "beta")], steps
        return "--skill limits the plan to that skill, and --exclude leaves one out"

    def project_mode() -> str:
        folder = base / "proj"
        folder.mkdir()
        targets = default_targets(folder, [])
        assert targets == [folder / ".claude" / "skills", folder / ".agents" / "skills"], targets
        assert default_targets(folder, ["codex"]) == [folder / ".agents" / "skills"]
        assert default_targets(None, ["claude"]) == [Path.home() / ".claude" / "skills"]
        patterns = search_exclusions(plan(central, targets, ["alpha"]), folder)
        assert patterns == [".claude/skills/alpha", ".agents/skills/alpha"], patterns
        return ("--project-root links into the project's .claude/skills and .agents/skills, --harness limits them to "
                "one, and the search exclusions name each link inside the project")

    def refusals() -> str:
        for args, text in (((base / "missing", [agents], []), "No central skills folder"),
                           ((central, [agents], ["notes"]), "not a skill folder"),
                           ((central, [agents], ["../alpha"]), "not a path"),
                           ((central, [agents], [], ["alpha", "beta"]), "after --exclude"),
                           ((central, [central], []), "central folder itself")):
            try:
                plan(*args)
            except Refusal as exc:
                assert text in str(exc), exc
            else:
                raise AssertionError(f"accepted {args}")
        detail = ("refuses a missing central folder, a folder without SKILL.md, a path for --skill, an --exclude that "
                  "leaves nothing and the central folder as a target")
        if can_link:
            linked_root = base / "linked-root"
            make_link(linked_root, central)
            try:
                plan(linked_root, [agents], [])
            except Refusal as exc:
                assert "passes through the link" in str(exc)
                detail += ", and a central folder reached through a link"
            else:
                raise AssertionError("accepted a linked central folder")
        return detail

    def command_line() -> str:
        script = Path(__file__).resolve()
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        shown = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--skills-root", str(central), "--into", str(base / "cli")],
                               capture_output=True, text=True, env=env, creationflags=HIDDEN)
        assert shown.returncode == 0 and "add --apply" in shown.stdout and not (base / "cli").exists(), shown.stdout + shown.stderr
        refused = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--skills-root", str(base / "none"), "--into", str(base / "cli")],
                                 capture_output=True, text=True, env=env, creationflags=HIDDEN)
        assert refused.returncode == 2, refused.stdout + refused.stderr
        folder = base / "cli-project"
        folder.mkdir()
        listed = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--skills-root", str(central),
                                 "--project-root", str(folder), "--skill", "alpha"],
                                capture_output=True, text=True, env=env, creationflags=HIDDEN)
        assert listed.returncode == 0 and ".claude/skills/alpha, .agents/skills/alpha" in listed.stdout \
            and not (folder / ".claude").exists(), listed.stdout + listed.stderr
        return ("prints the plan without --apply, names the search exclusions for a project's links, and exits 2 on "
                "refused input")

    def special_characters() -> str:
        if not can_link:
            return "SKIPPED: no links on this platform"
        odd = base / "R&D %PATH% ^x"
        (odd / "central" / "gamma").mkdir(parents=True)
        (odd / "central" / "gamma" / "SKILL.md").write_text("---\nname: gamma\n---\n", encoding="utf-8", newline="\n")
        assert run(odd / "central", [odd / "into"], [], True) == 0
        assert linked_to(odd / "into" / "gamma") == Path(os.path.realpath(odd / "central" / "gamma"))
        assert (odd / "into" / "gamma" / "SKILL.md").is_file()
        return "links a skill whose path holds &, % and ^, which cmd would read as its own syntax"

    def defaults() -> str:
        script = Path(__file__).resolve()
        home = base / "home"
        home.mkdir()
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "DEVSKILLS": str(central), "USERPROFILE": str(home),
               "HOME": str(home)}
        command = [sys.executable, "-X", "utf8", "-I", "-B", str(script), "--skill", "alpha"]
        planned = subprocess.run(command, capture_output=True, text=True, env=env, creationflags=HIDDEN)
        assert planned.returncode == 0 and str(home / ".claude" / "skills" / "alpha") in planned.stdout \
            and str(home / ".agents" / "skills" / "alpha") in planned.stdout, planned.stdout + planned.stderr
        detail = "takes the central folder from DEVSKILLS and plans links into ~/.claude/skills and ~/.agents/skills"
        if can_link:
            applied = subprocess.run(command + ["--apply"], capture_output=True, text=True, env=env, creationflags=HIDDEN)
            assert applied.returncode == 0, applied.stdout + applied.stderr
            for folder in (home / ".claude" / "skills", home / ".agents" / "skills"):
                assert linked_to(folder / "alpha") == Path(os.path.realpath(central / "alpha")), folder
            detail += ", makes both folders and links on --apply"
        unset = {key: value for key, value in env.items() if key != "DEVSKILLS"}
        missing = subprocess.run(command, capture_output=True, text=True, env=unset, creationflags=HIDDEN)
        assert missing.returncode == 2 and "DEVSKILLS" in missing.stdout, missing.stdout + missing.stderr
        return detail + ", and refuses when neither --skills-root nor DEVSKILLS names the central folder"

    try:
        for name, test in (("plan", planning), ("apply", applying), ("repeat", repeated), ("conflicts", conflicts),
                           ("choose", choosing), ("project", project_mode), ("refusals", refusals),
                           ("command_line", command_line), ("special_characters", special_characters),
                           ("defaults", defaults)):
            check(name, test)
    finally:
        for folder, _, _ in sorted(os.walk(base), key=lambda item: -len(item[0])):
            for entry in Path(folder).iterdir():
                if entry.is_symlink() or entry.is_junction():
                    os.rmdir(entry) if os.name == "nt" else entry.unlink()
        shutil.rmtree(base, ignore_errors=True)
    for name, passed, detail in results:
        label = "SKIPPED" if passed and detail.startswith("SKIPPED") else ("PASSED" if passed else "FAILED")
        print(f"{label:8} {name}: {detail}")
    failed = sum(not passed for _, passed, _ in results)
    skipped = sum(passed and detail.startswith("SKIPPED") for _, passed, detail in results)
    print(f"SUMMARY passed={len(results) - failed - skipped} failed={failed} skipped={skipped} not-run=0")
    return 1 if failed else 0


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
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path, help="approved folder for --self-test fixtures")
    args = parser.parse_args(argv)
    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --work is required so fixtures stay under an approved folder")
            return 2
        return run_self_test(args.work)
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
