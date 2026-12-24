#!/usr/bin/env python3
"""Tests for scripts/install/link_skills.py."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("install/link_skills.py")

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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
        S.make_link(probe, central / "alpha")
        os.rmdir(probe) if os.name == "nt" else probe.unlink()
    except OSError:
        can_link = False

    def planning() -> str:
        steps = S.plan(central, [agents], [])
        assert [(s.action, s.skill) for s in steps] == [("link", "alpha"), ("link", "beta")], steps
        assert not agents.exists(), "planning created the target folder"
        return "plans one link per skill with SKILL.md, skips other folders and changes nothing"

    def applying() -> str:
        if not can_link:
            return "SKIPPED: this platform could not create a junction or symlink without privilege"
        assert S.run(central, [agents, project], [], True) == 0
        for folder in (agents, project):
            for name in ("alpha", "beta"):
                assert S.linked_to(folder / name) == Path(os.path.realpath(central / name)), folder / name
                assert (folder / name / "SKILL.md").read_text(encoding="utf-8").startswith("---")
        return "links every skill into each target, and each link resolves to the central copy"

    def repeated() -> str:
        if not can_link:
            return "SKIPPED: no links on this platform"
        steps = S.plan(central, [agents], [])
        assert all(step.action == "kept" for step in steps), steps
        assert S.run(central, [agents], [], True) == 0
        return "a second run keeps the existing links and makes none"

    def conflicts() -> str:
        target = base / "conflicts"
        (target / "alpha").mkdir(parents=True)
        (target / "beta").write_text("file", encoding="utf-8")
        steps = S.plan(central, [target], [])
        assert [(s.action, s.detail) for s in steps] == [("conflict", "a folder"), ("conflict", "a file")], steps
        assert S.run(central, [target], [], True) == 1
        assert (target / "alpha").is_dir() and not S.linked_to(target / "alpha") and (target / "beta").is_file()
        detail = "a folder and a file are conflicts, nothing is linked and both stay as they were"
        if can_link:
            other = base / "other"
            (other / "gamma").mkdir(parents=True)
            elsewhere = base / "elsewhere"
            S.make_link(elsewhere / "alpha", other / "gamma")
            assert S.plan(central, [elsewhere], ["alpha"])[0].action == "conflict"
            detail += "; so is a link to another folder"
        return detail

    def choosing() -> str:
        steps = S.plan(central, [base / "single"], ["beta"])
        assert [(s.action, s.skill) for s in steps] == [("link", "beta")], steps
        steps = S.plan(central, [base / "single"], [], ["alpha"])
        assert [(s.action, s.skill) for s in steps] == [("link", "beta")], steps
        return "--skill limits the plan to that skill, and --exclude leaves one out"

    def project_mode() -> str:
        folder = base / "proj"
        folder.mkdir()
        targets = S.default_targets(folder, [])
        assert targets == [folder / ".claude" / "skills", folder / ".agents" / "skills"], targets
        assert S.default_targets(folder, ["codex"]) == [folder / ".agents" / "skills"]
        assert S.default_targets(None, ["claude"]) == [Path.home() / ".claude" / "skills"]
        patterns = S.search_exclusions(S.plan(central, targets, ["alpha"]), folder)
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
                S.plan(*args)
            except S.Refusal as exc:
                assert text in str(exc), exc
            else:
                raise AssertionError(f"accepted {args}")
        detail = ("refuses a missing central folder, a folder without SKILL.md, a path for --skill, an --exclude that "
                  "leaves nothing and the central folder as a target")
        if can_link:
            linked_root = base / "linked-root"
            S.make_link(linked_root, central)
            try:
                S.plan(linked_root, [agents], [])
            except S.Refusal as exc:
                assert "passes through the link" in str(exc)
                detail += ", and a central folder reached through a link"
            else:
                raise AssertionError("accepted a linked central folder")
        return detail

    def command_line() -> str:
        script = Path(S.__file__).resolve()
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
        assert S.run(odd / "central", [odd / "into"], [], True) == 0
        assert S.linked_to(odd / "into" / "gamma") == Path(os.path.realpath(odd / "central" / "gamma"))
        assert (odd / "into" / "gamma" / "SKILL.md").is_file()
        return "links a skill whose path holds &, % and ^, which cmd would read as its own syntax"

    def defaults() -> str:
        script = Path(S.__file__).resolve()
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
                assert S.linked_to(folder / "alpha") == Path(os.path.realpath(central / "alpha")), folder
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


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
