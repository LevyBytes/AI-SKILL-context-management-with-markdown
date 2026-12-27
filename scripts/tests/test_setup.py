#!/usr/bin/env python3
"""Tests for scripts/install/setup.py: the questions about the research browser and CodeRabbit.

The script's own --self-test holds the checks of everything else.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("install/setup.py")
check = support.Checks()


def session(folder: Path, chrome: bool = True, **answers: str) -> "S.Session":
    """A made-up Windows machine that has all its variables and, when asked, Google Chrome."""
    env = {name: str(folder / name) for name in S.VARIABLES} | {"ProgramFiles": str(folder / "pf"), "PATH": str(folder)}
    if chrome:
        program = folder / "pf" / "Google" / "Chrome" / "Application" / "chrome.exe"
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_bytes(b"")
    (folder / "home").mkdir(parents=True, exist_ok=True)
    return S.Session(S.Machine("windows", folder / "home", env), {"project": "n", "skills": "none", **answers})


def titles(s: "S.Session") -> list[str]:
    s.answers |= {tool: "n" for tool in ("vscode", "git", "claude", "codex")}
    with mock.patch.object(S.Session, "found", lambda self, tool: None):
        return [step.title for step in S.build_plan(s) if "Chrome" in step.title]


def refusal(s: "S.Session", raw: str) -> str:
    try:
        S.check_answer(s, S.QUESTIONS_BY_ID["research_browser"], raw)
    except S.SetupStop as error:
        return str(error)
    return ""


@check("browser_asked", "the profile is asked for where Chrome is found, with the folder to suggest, until that folder has the extension")
def _(folder):
    question, s = S.QUESTIONS_BY_ID["research_browser"], session(folder)
    place = folder / "DEVROOT" / "tools" / "chrome-research-extension"
    asked, shown = question.applies(s), question.suggest(s) == str(place)
    (place / "Default" / "Extensions" / S.BROWSER.EXTENSION).mkdir(parents=True)
    return asked and shown and not question.applies(s) and not question.applies(session(folder / "none", chrome=False))


@check("browser_folder", "y takes the suggested folder, another folder is taken as given, and n, a relative path or a full folder opens nothing")
def _(folder):
    s, question = session(folder), S.QUESTIONS_BY_ID["research_browser"]
    (folder / "full").mkdir()
    (folder / "full" / "notes.txt").write_text("mine", encoding="utf-8")
    taken = [S.check_answer(s, question, raw) for raw in ("y", str(folder / "own"), "n", "")]
    return (taken == [question.suggest(s), str(folder / "own"), "n", "n"]
            and "absolute path" in refusal(s, "profile") and "already holds other files" in refusal(s, str(folder / "full")))


@check("browser_step", "only an answer that names a folder puts Chrome into the plan, and the step opens it on that folder")
def _(folder):
    own = str(folder / "own")
    silent, declined = titles(session(folder)), titles(session(folder, research_browser="n"))
    planned = session(folder, research_browser=own)
    shown = titles(planned)
    with mock.patch.object(S.BROWSER, "start") as started:
        said = S.research_browser(planned, Path(own))
    return (silent == declined == [] and len(shown) == 1 and own in shown[0] and "Add to Chrome" in said
            and started.call_args.args[1] == Path(own))


@check("coderabbit_answer", "y is written into the manifest, and any other answer leaves the manifest as earlier setups wrote it")
def _(folder):
    given = {"project": "y", "project_name": "Sample", "project_folder": str(folder / "Sample"), "name_prefix": ""}
    with mock.patch.object(S.Session, "found", lambda self, tool: None):
        made = [S.project_manifest(session(folder, **given, **more)).get("coderabbit_reviews", "none")
                for more in ({"coderabbit": "y"}, {"coderabbit": "n"}, {})]
    return made == [True, "none", "none"]


@check("coderabbit_kept_copy", "a kept copy of the skill that does not know the condition is refused only where the rule is wanted")
def _(folder):
    texts = {name: (S.SKILL_ROOT / "scripts" / name).read_text(encoding="utf-8").replace("coderabbit_reviews", "other")
             for name in ("initialize-project.py", "validate-project-setup.py")}
    for name, text in texts.items():
        (folder / name).write_text(text, encoding="utf-8")
    S.check_initializer(folder / "initialize-project.py")
    try:
        S.check_initializer(folder / "initialize-project.py", reviews=True)
    except S.StepFailed as error:
        return "coderabbit_reviews" in str(error)
    return False


if __name__ == "__main__":
    raise SystemExit(check.main())
