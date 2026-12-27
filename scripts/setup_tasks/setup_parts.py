"""What the setup task scripts share: finding the project's files, printing and applying a plan, and test helpers.

Each script beside this one does one setup task with the planning code of initialize-project.py, so a task done alone
and the same task in a full setup write the same values. No task reads or needs a setup manifest.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
SCRIPTS = Path(__file__).resolve().parent.parent


def load_initializer() -> Any:
    spec = importlib.util.spec_from_file_location("initialize_project", SCRIPTS / "initialize-project.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("initialize-project.py is missing from the skill's scripts folder")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


I = load_initializer()
V = I.V
HARNESSES = ("claude", "codex")
SETTINGS_FILES = {"claude": ".claude/settings.json", "codex": ".codex/config.toml"}
# The full setup's own defaults, read from its manifest template, so a task done alone cannot drift from it.
TEMPLATE = V.strict_json((I.ASSETS / "setup-manifest.template.json").read_bytes(), "setup-manifest.template.json")
DEFAULT_WORKSPACE = TEMPLATE["paths"]["workspace"]
TEMP_FOLDERS = {name: TEMPLATE["providers"][name]["temp_dir"].removeprefix("__PROJECT_ROOT__/") for name in HARNESSES}
INTERPRETER = re.compile(r"[/\\](?:Scripts[/\\]python[\d.]*\.exe|bin[/\\]python[\d.]*)$", re.IGNORECASE)
CHANGES = ("CREATE", "UPDATE", "MKDIR", "LINK")


def shown_name(root: Path, prefix: str) -> str:
    """The project's name in the window title and the launcher: its folder's name without the owner's prefix."""
    if not root.name.startswith(prefix):
        raise I.SetupError(f"--name-prefix is {prefix!r}, but the project folder {root.name!r} does not start with it")
    return V.shown_name(root.name, prefix)


def workspace_file(root: Path, given: str | None, may_create: bool = False) -> str:
    """The project's workspace file, relative to its folder: the one given, or the only one in it or one level down."""
    if given:
        path = Path(os.path.abspath(root / given))
    else:
        found = sorted({*root.glob("*.code-workspace"), *root.glob("*/*.code-workspace")})
        if len(found) > 1:
            names = ", ".join(path.relative_to(root).as_posix() for path in found)
            raise I.SetupError(f"the project has several workspace files, so name one with --workspace: {names}")
        path = found[0] if found else root / DEFAULT_WORKSPACE
    if not V.is_within(root, path):   # also through a link
        raise I.SetupError(f"{path} is outside the project folder {root}")
    if not path.is_file() and not may_create:
        raise I.SetupError(f"{path} does not exist; name the workspace file with --workspace, or make it with "
                           "set_workspace.py")
    return path.relative_to(root).as_posix()


def quoted(path: Any) -> str:
    """A path as one argument of a printed command that the shell takes as it is, also with a $ or a quote in it: PowerShell on
    Windows, where a curly single quote counts as a straight one, and sh elsewhere."""
    return "'" + re.sub("(['\u2018-\u201b])", r"\1\1", str(path)) + "'" if os.name == "nt" else shlex.quote(str(path))


class Workspace:
    """What the workspace file already says; empty while the file does not exist."""

    def __init__(self, root: Path, relative: str) -> None:
        self.root, self.relative, self.path = root, relative, root / relative
        original = I.read_existing(self.path)
        data = V.require_mapping(V.strict_json(original, "VS Code workspace"), "workspace file") if original else {}
        self.settings = V.require_mapping(data.get("settings", {}), "workspace settings")
        self.folders: dict[str, Path] = {}
        self.listed: list[tuple[str, Path]] = []   # every folder, also where two have the same name
        for entry in V.require_list(data.get("folders", []), "workspace folders"):
            if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                folder = Path(os.path.abspath(self.path.parent / entry["path"]))
                self.folders[str(entry.get("name") or folder.name)] = folder
                self.listed.append((str(entry.get("name") or folder.name), folder))

    def name_of(self, folder: Path) -> str | None:
        """The workspace's name for a folder, or None when the workspace does not list it."""
        return next((name for name, path in self.listed if V.canonical(path) == V.canonical(folder)), None)

    def terminal_cwd(self, adding: bool = False) -> str:
        """Where the terminal opens: what the workspace says, else the project by its name in the workspace, which it has
        when the task is adding it, else, also where another folder has the same name, its absolute path."""
        current = self.settings.get("terminal.integrated.cwd")
        if isinstance(current, str) and current:
            return current
        name = self.name_of(self.root) or (self.root.name if adding else None)
        shared = sum(label == name for label, _ in self.listed) > 1
        return f"${{workspaceFolder:{name}}}" if name and not shared else str(self.root)

    def resolved(self, value: str) -> str:
        return V.canonical(V.expand_workspace_value(value, self.folders))

    def venv_of(self, interpreter: Any) -> str | None:
        """The venv folder that python.defaultInterpreterPath names, spelled as there: by its interpreter or, since VS Code takes
        a folder too, by itself or its Scripts or bin folder. None for any other value, such as python."""
        if not isinstance(interpreter, str):
            return None
        if INTERPRETER.search(interpreter):
            return INTERPRETER.sub("", interpreter)
        for folder in (interpreter.rstrip("/\\"), re.sub(r"[/\\](?:Scripts|bin)[/\\]?$", "", interpreter, flags=re.IGNORECASE)):
            try:
                path = V.expand_workspace_value(folder, self.folders)
            except ValueError:   # it names a folder the workspace does not have
                return None
            if os.path.isabs(path) and (Path(path) / "pyvenv.cfg").is_file():
                return folder
        return None

    def venv(self, wanted: str | None) -> str | None:
        """The venv folder to write: the one wanted, relative to the project, or without one the venv the workspace
        names. A spelling the workspace already uses for that folder is kept, so a second run changes nothing."""
        env = self.settings.get(V.WINDOWS_TERMINAL_ENV)
        used = [env.get("PROJECT_PYTHON_VENV") if isinstance(env, dict) else None,
                self.venv_of(self.settings.get("python.defaultInterpreterPath"))]
        used = [item for item in used if isinstance(item, str) and item]
        if wanted is None:
            return used[-1] if used else None
        if not V.WORKSPACE_TOKEN.match(wanted):
            wanted = os.path.abspath(self.root / wanted)
        for item in used:
            try:
                if self.resolved(item) == self.resolved(wanted):
                    return item
            except ValueError:
                continue  # it names a folder the workspace does not have, so it is not this venv
        return wanted

    def contract(self, **values: Any) -> dict[str, Any]:
        """The manifest that gives plan_workspace only these values; what is left out is left alone."""
        return {"paths": {"workspace": self.relative},
                "workspace": {"folder_order": [], "folder_names": [], **values}}


def venv_folders(space: Workspace) -> dict[str, Any]:
    """The folder names that plan_venv uses to resolve a ${workspaceFolder:Name} path."""
    return {"folder_names": list(space.folders), "folder_order": [str(path) for path in space.folders.values()]}


def chosen_harnesses(root: Path, given: list[str] | None) -> list[str]:
    """The harnesses named, or without any the ones whose settings file the project has."""
    chosen = [name for name in HARNESSES if name in given] if given else [
        name for name in HARNESSES if (root / SETTINGS_FILES[name]).is_file()]
    if not chosen:
        raise I.SetupError("the project has neither .claude/settings.json nor .codex/config.toml; name each harness to "
                           "set up with --harness")
    return chosen


def provider_contract(harness: str, **values: Any) -> dict[str, Any]:
    """The manifest that gives a harness's planner only these values; None leaves a setting alone."""
    contract = {"access_roots": None, "temp_dir": None, "block_writes_outside": None, "required_denials": None,
                "exclude_tmpdir_env_var": None, "exclude_slash_tmp": None, "network_access": None, "settings": None, **values}
    key = "claude_settings" if harness == "claude" else "codex_config"
    return {"paths": {key: SETTINGS_FILES[harness]}, "providers": {harness: contract}}


def plan_harness(plan: Any, harness: str, **values: Any) -> None:
    (I.plan_claude if harness == "claude" else I.plan_codex)(plan, provider_contract(harness, **values))


def plan_folder(plan: Any, folder: Path) -> None:
    I.plan_folder(plan, folder)


def run(build: Callable[[], Any], apply: bool, out: Callable[[str], None] = print) -> int:
    """Print the plan and, with apply, carry it out and plan again. 0 planned or done, 1 failed, 2 refused."""
    def say(kind: str, detail: str) -> None:
        out(f"{kind:8} {detail.replace('the manifest', 'this task')}")

    try:
        plan = build()
    except (OSError, ValueError, KeyError) as exc:
        say("REFUSED", str(exc))
        return 2
    I.check_places(plan)
    for kind, detail in plan.actions:
        say(kind, detail)
    for item in plan.conflicts:
        say("CONFLICT", item)
    if plan.conflicts:
        say("REFUSED", "nothing was written. Change each value named above by hand, or give this script the value the "
                       "file already has")
        return 2
    count = sum(kind in CHANGES for kind, _ in plan.actions)
    if not apply:
        say("DRY-RUN", f"nothing was written; rerun with --apply to make {count} changes" if count else
            "nothing to change")
        return 0
    try:
        I.apply_plan(plan)
        again = build()
    except (OSError, ValueError, KeyError) as exc:
        say("FAILED", str(exc))
        return 1
    left = [f"{kind} {detail}" for kind, detail in again.actions if kind in CHANGES] + again.conflicts
    if left:
        say("FAILED", "a second run would still change: " + "; ".join(left[:5]))
        return 1
    say("DONE", f"{count} changes made; a second run would change nothing")
    return 0


def parser(doc: str, workspace: bool = False, prefix: bool = False) -> argparse.ArgumentParser:
    """The options every task has; the task adds its own."""
    made = argparse.ArgumentParser(description=doc.splitlines()[0])
    made.add_argument("--project-root", type=Path, help="the project's folder")
    if workspace:
        made.add_argument("--workspace", help="the VS Code workspace file, relative to the project folder; by default "
                          "the only one in it or one level down")
    if prefix:
        made.add_argument("--name-prefix", default="", help="text the owner puts in front of every project folder's name, "
                          "such as Kaizen_; it is left out of the name this task writes")
    made.add_argument("--apply", action="store_true", help="make the planned changes; without it, only print the plan")
    made.add_argument("--self-test", action="store_true", help="run the self-test on sample projects")
    made.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    return made


def main(args: argparse.Namespace, build: Callable[[Path, argparse.Namespace], Any],
         self_test: Callable[[Path, "Expect"], None]) -> int:
    if sys.version_info < (3, 12):
        print(f"REFUSED  Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    if args.self_test:
        if args.work is None:
            print("REFUSED  --self-test needs --work, an approved folder for its sample files")
            return 2
        return run_self_test(args.work, self_test)
    if args.project_root is None or not args.project_root.is_dir():
        print("REFUSED  --project-root must name the project's folder")
        return 2
    root = Path(os.path.abspath(args.project_root))
    return run(lambda: build(root, args), args.apply)


# Self-test helpers --------------------------------------------------------------------------


class Expect:
    """Collects a self-test's results; call it with a code, whether it held, and what was checked."""

    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def __call__(self, code: str, condition: bool, detail: str) -> None:
        self.results.append((code, bool(condition), detail))


def run_self_test(work: Path, body: Callable[[Path, Expect], None]) -> int:
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="setup-task-", dir=work))
    expect = Expect()
    try:
        body(temporary, expect)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    for code, condition, detail in expect.results:
        print(f"{'PASSED' if condition else 'FAILED':8} {code}: {detail}")
    failed = sum(not condition for _, condition, _ in expect.results)
    print(f"SUMMARY passed={len(expect.results) - failed} failed={failed}")
    return 1 if failed else 0


def sample_project(folder: Path, settings: dict[str, Any] | None = None) -> Path:
    """A project folder whose workspace file holds one unrelated setting that every task must keep."""
    root = folder / "Sample"
    path = root / DEFAULT_WORKSPACE
    path.parent.mkdir(parents=True)
    path.write_bytes(I.json_bytes({"folders": [{"name": "Sample", "path": ".."}],
                                   "settings": {"editor.rulers": [120], **(settings or {})}}))
    return root


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def files(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def attempt(build: Callable[[Path, argparse.Namespace], Any], root: Path, args: argparse.Namespace,
            apply: bool = True) -> tuple[int, list[str]]:
    lines: list[str] = []
    return run(lambda: build(root, args), apply, lines.append), lines


def check_task(expect: Expect, build: Callable[[Path, argparse.Namespace], Any], root: Path, args: argparse.Namespace,
               changed: set[str]) -> None:
    """What every task promises: a dry run writes nothing, --apply writes only the task's files, a second run nothing."""
    before = files(root)
    status, _ = attempt(build, root, args, apply=False)
    expect("dry_run", status == 0 and files(root) == before, f"a dry run writes nothing (exit {status})")
    status, lines = attempt(build, root, args)
    after = files(root)
    touched = {name for name in after if after[name] != before.get(name)}
    expect("apply", status == 0 and touched == changed and set(before) <= set(after),
           f"--apply writes only the task's files ({status}, {sorted(touched)}, {lines[-1:]})")
    status, lines = attempt(build, root, args)
    expect("second_run", status == 0 and files(root) == after, f"a second run changes nothing (exit {status})")
