#!/usr/bin/env python3
"""Tests for scripts/setup_tasks/set_research_browser.py. No test opens a browser: a stand-in records what would be started."""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

B = support.load("setup_tasks/set_research_browser.py")
check = support.Checks()


def attempt(profile: Path | None, chrome: Path | None, apply: bool = True, env: dict | None = None) -> tuple[int, str, list]:
    lines: list[str] = []
    with mock.patch.object(B.subprocess, "Popen") as started, mock.patch.dict(B.os.environ, env or {}):
        status = B.run(profile, chrome, apply, lines.append)
    return status, "\n".join(lines), [call.args[0] for call in started.call_args_list]


def program(folder: Path) -> Path:
    chrome = folder / "chrome.exe"
    chrome.write_bytes(b"")
    return chrome


@check("plan_then_apply", "a dry run changes nothing; --apply makes the folder and opens Chrome with the profile and the store page alone")
def _(folder):
    chrome, profile = program(folder), folder / "tools" / "profile"
    planned = attempt(profile, chrome, apply=False)
    untouched = not profile.parent.exists()
    done = attempt(profile, chrome)
    return (planned[0] == done[0] == 0 and untouched and not planned[2] and profile.is_dir()
            and done[2] == [[str(chrome), f"--user-data-dir={profile}", B.STORE_PAGE]] and "Add to Chrome" in done[1])


@check("relative_chrome", "a Chrome program named by a relative path is started by its full path, not looked for on PATH")
def _(folder):
    chrome = program(folder)
    with contextlib.chdir(folder):
        done = attempt(folder / "profile", Path(chrome.name))
    return done[0] == 0 and Path(done[2][0][0]) == chrome and Path(done[2][0][0]).is_absolute()


@check("extension_found", "the extension counts by its folder or by its entry in either settings file, and Chrome is not opened again")
def _(folder):
    chrome, answers = program(folder), []
    for name in ("folder", "Preferences", "Secure Preferences", "other"):
        home = folder / name / "Default"
        home.mkdir(parents=True)
        (folder / name / "Local State").write_text("{}", encoding="utf-8")
        if name == "folder":
            (home / "Extensions" / B.EXTENSION).mkdir(parents=True)
        else:
            entry = {"another": {"state": 1}} if name == "other" else {B.EXTENSION: {"state": 1}}
            (home / name.replace("other", "Preferences")).write_text(json.dumps({"extensions": {"settings": entry}}), encoding="utf-8")
        status, text, started = attempt(folder / name, chrome)
        answers.append((status, text.startswith("KEEP"), len(started)))
    return answers == [(0, True, 0)] * 3 + [(0, False, 1)]


@check("user_chooses", "without a folder the script chooses none: it refuses and names the one to suggest under DEVROOT")
def _(folder):
    status, text, started = attempt(None, program(folder), env={"DEVROOT": str(folder / "dev")})
    return status == 2 and str(folder / "dev" / "tools" / "chrome-research-extension") in text and not started and not (folder / "dev").exists()


@check("folder_refused", "a relative path, a file in the way and a folder with other files are refused, and nothing is written or opened")
def _(folder):
    chrome = program(folder)
    (folder / "full").mkdir()
    (folder / "full" / "notes.txt").write_text("mine", encoding="utf-8")
    results = [attempt(path, chrome) for path in (Path("profile"), chrome / "profile", folder / "full")]
    return (all(status == 2 and not started for status, _, started in results)
            and [path.name for path in (folder / "full").iterdir()] == ["notes.txt"])


@check("chrome_missing", "without Google Chrome nothing is made, and where it is found depends on the system alone")
def _(folder):
    profile, installed = folder / "profile", folder / "pf" / "Google" / "Chrome" / "Application"
    with mock.patch.object(B, "find_chrome", return_value=None):
        status, text, started = attempt(profile, None)
    nothing = B.find_chrome(True, {"ProgramFiles": str(folder / "pf")})
    installed.mkdir(parents=True)
    chrome = program(installed)
    return (status == 2 and "--chrome" in text and not started and not profile.exists() and nothing is None
            and B.find_chrome(True, {"ProgramFiles": str(folder / "pf")}) == chrome and B.find_chrome(False, {"PATH": str(folder)}) is None)


if __name__ == "__main__":
    raise SystemExit(check.main())
