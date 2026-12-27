#!/usr/bin/env python3
"""Make a Chrome profile for finding and downloading studies, and open Chrome on it so the user can add the Playwright Extension.

The user chooses the profile's folder with --profile. Chrome keeps the extension inside the profile, so this one folder
holds both. Chrome starts as the user would start it, with the profile and the extension's page in the Chrome Web Store and no
other option. Only the user can add the extension, in that window; running the same command again says whether it is there.

Without --apply the script prints its plan and changes nothing. The exit status is 0 when the work is planned or done, 1 when
it failed and 2 when the script refused.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Mapping

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/setup-tasks.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

EXTENSION = "mmlmfjhmonkocbjadbfplnigmagldckm"   # the Playwright Extension's ID, as Playwright's own server looks it up
STORE_PAGE = f"https://chromewebstore.google.com/detail/playwright-extension/{EXTENSION}"
SUGGESTED = ("tools", "chrome-research-extension")   # under DEVROOT: the folder to suggest to the user


def suggested(devroot: Path) -> Path:
    return devroot.joinpath(*SUGGESTED)


def installed(profile: Path) -> bool:
    """Whether the profile has the extension: its folder, or its entry in the settings, where Playwright's server looks too."""
    home = profile / "Default"
    if (home / "Extensions" / EXTENSION).is_dir():
        return True
    for name in ("Preferences", "Secure Preferences"):
        try:
            settings = json.loads((home / name).read_text(encoding="utf-8"))
            if settings["extensions"]["settings"][EXTENSION]:
                return True
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def problem(profile: Path) -> str:
    """Why the folder cannot be a Chrome profile, or ""."""
    if not profile.is_absolute():
        return f"the profile's folder must be an absolute path: {profile}"
    taken = next((place for place in (profile, *profile.parents) if place.exists() and not place.is_dir()), None)
    if taken:
        return f"a file is where a folder must be: {taken}"
    if profile.is_dir() and any(profile.iterdir()) and not (profile / "Local State").is_file():
        return f"{profile} already holds other files and is no Chrome profile; choose another folder"
    return ""


def find_chrome(windows: bool, env: Mapping[str, str]) -> Path | None:
    """The user's installed Google Chrome."""
    if windows:
        roots = [env.get(name) for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        places = [Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe" for root in roots if root]
        return next((place for place in places if place.is_file()), None)
    found = next(filter(None, (shutil.which(name, path=env.get("PATH", "")) for name in ("google-chrome", "google-chrome-stable"))), None)
    return Path(found) if found else None


def start(chrome: Path, profile: Path) -> None:
    """Open the user's Chrome on the profile, at the extension's page. The window is the user's and stays open."""
    apart = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen([str(chrome), f"--user-data-dir={profile}", STORE_PAGE], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, **apart)


def make(profile: Path, chrome: Path) -> str:
    """Make the profile's folder and open Chrome on it; returns what the user does next."""
    profile.mkdir(parents=True, exist_ok=True)
    start(chrome, profile)
    return f'in the Chrome window that opened, press "Add to Chrome" for the Playwright Extension; the profile is {profile}'


def run(profile: Path | None, chrome: Path | None, apply: bool, out: Callable[[str], None] = print) -> int:
    if profile is None:
        devroot = os.environ.get("DEVROOT")
        shown = f" {suggested(Path(devroot))}" if devroot else f" $DEVROOT/{'/'.join(SUGGESTED)}"
        out(f"REFUSED  --profile must name the folder that the user chose; suggest{shown}")
        return 2
    wrong = problem(profile)
    if wrong:
        out(f"REFUSED  {wrong}")
        return 2
    if installed(profile):
        out(f"KEEP     {profile}: it has the Playwright Extension")
        return 0
    chrome = chrome or find_chrome(os.name == "nt", os.environ)
    if chrome is None or not chrome.is_file():
        out("REFUSED  Google Chrome was not found; install it, which is the user's decision, or name its program with --chrome")
        return 2
    chrome = Path(os.path.abspath(chrome))   # a bare name would be looked for on PATH instead of in this folder
    if not profile.is_dir():
        out(f"MKDIR    {profile}")
    out(f"OPEN     {chrome} on this profile, at {STORE_PAGE}")
    if not apply:
        out("PLAN     nothing was changed; run again with --apply")
        return 0
    try:
        out(f"NEXT     {make(profile, chrome)}. Then run this command again to check it.")
    except OSError as error:
        out(f"FAILED   {error}")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", type=Path, help="the folder that the user chose for the Chrome profile")
    parser.add_argument("--chrome", type=Path, help="Google Chrome's program, when the script does not find it")
    parser.add_argument("--apply", action="store_true", help="make the folder and open Chrome; without it the script only prints its plan")
    args = parser.parse_args(argv)
    if sys.version_info < (3, 12):
        print(f"REFUSED  Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    return run(args.profile, args.chrome, args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
