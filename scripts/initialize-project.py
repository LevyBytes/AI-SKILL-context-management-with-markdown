#!/usr/bin/env python3
"""Create or complete a project's context setup from its setup manifest; it prints a plan unless --apply is given."""

from __future__ import annotations

import argparse
import contextlib
import copy
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

TOOL_MAP = {
    "tags": ["design", "implementation"],
    "lint": "none",
    "usage": "references/initialization.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

SCRIPT_DIR = Path(__file__).resolve().parent
ASSETS = SCRIPT_DIR.parent / "assets"


def load_validator() -> Any:
    sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
    spec = importlib.util.spec_from_file_location("validate_project_setup", SCRIPT_DIR / "validate-project-setup.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("validate-project-setup.py is missing beside this script")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


V = load_validator()
FRONTMATTER = V.FRONTMATTER


def load_tool_map() -> Any:
    spec = importlib.util.spec_from_file_location("tool_map", SCRIPT_DIR / "tool_map.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("tool_map.py is missing beside this script")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TM = load_tool_map()


def load_copies() -> Any:
    spec = importlib.util.spec_from_file_location("copy_tools", SCRIPT_DIR / "copy_tools.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("copy_tools.py is missing beside this script")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CT = load_copies()


TREE_TOOLS = {kind: lint.tool for kind, lint in V.TREE_LINTS.items()}


def tool_folder(root: Path, context: dict[str, Any]) -> Path | None:
    value = context.get("tools_root")
    return V.project_path(root, value) if isinstance(value, str) and value.strip() else None


VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def path_variables(context: dict[str, Any]) -> dict[str, Path]:
    """The folders held by the environment variables context.path_variables names, the longest folder first."""
    folders: dict[str, Path] = {}
    for name in V.require_list(context.get("path_variables") or [], "context.path_variables"):
        if not isinstance(name, str) or not VARIABLE_NAME.fullmatch(name) or name in folders:
            raise SetupError(f"context.path_variables holds {name!r}; name each variable once, in letters, digits and _")
        value = os.environ.get(name, "")
        if not os.path.isabs(value) or not os.path.isdir(value):
            raise SetupError(
                f"context.path_variables names {name}, which does not hold an existing absolute folder; set it once the "
                "owner agrees, as references/path-variables.md describes, or remove it from the list"
            )
        folders[name] = Path(os.path.abspath(value))
    return dict(sorted(folders.items(), key=lambda item: len(str(item[1])), reverse=True))


COMMAND_SHELLS = ("powershell", "posix")


@dataclass(frozen=True)
class CommandForm:
    """How the routers' commands are written: the shell they are written for and the path variables that name folders."""

    shell: str
    variables: dict[str, Path]


def command_form(context: dict[str, Any]) -> CommandForm:
    """context.command_shell, or PowerShell on Windows and a POSIX shell elsewhere when it is left out, with the folders
    of context.path_variables."""
    shell = context.get("command_shell")
    if shell is None:
        shell = "powershell" if os.name == "nt" else "posix"
    if shell not in COMMAND_SHELLS:
        raise SetupError(
            f"context.command_shell is {shell!r}; name {' or '.join(COMMAND_SHELLS)}, or leave it out for PowerShell on "
            "Windows and a POSIX shell elsewhere"
        )
    return CommandForm(shell, path_variables(context))


def escaped(text: str, shell: str) -> str:
    """Text with the characters that shell expands inside double quotes escaped: PowerShell's backtick, $ and ", or a
    POSIX shell's backslash, backtick, $ and "."""
    if shell == "powershell":
        return re.sub(r'([`$"])', r"`\1", text)
    return re.sub(r'([\\`$"])', r"\\\1", text)


def portable(path: Path, form: CommandForm, follow_links: bool = True) -> str:
    """The path as one double-quoted word for form.shell. Under the longest folder a path variable holds it starts with
    the variable, $env:NAME in PowerShell and $NAME in a POSIX shell; otherwise it is the absolute path. The written path
    is compared first, then, with follow_links, the one its links resolve to. PowerShell keeps this system's separator;
    a POSIX shell gets /."""
    separator = os.sep if form.shell == "powershell" else "/"
    for resolve in (os.path.abspath, os.path.realpath) if follow_links else (os.path.abspath,):
        target = resolve(path)
        for name, folder in form.variables.items():
            base = resolve(folder)
            if V.lexically_within(base, target):
                rest = os.path.relpath(target, base)
                rest = "" if rest == "." else separator + rest.replace(os.sep, separator)
                variable = f"$env:{name}" if form.shell == "powershell" else f"${name}"
                return f'"{variable}{escaped(rest, form.shell)}"'
    absolute = os.path.abspath(path)
    return f'"{escaped(absolute if form.shell == "powershell" else Path(absolute).as_posix(), form.shell)}"'


def shell_word(text: str, form: CommandForm) -> str:
    """A plain argument as it is, or double-quoted when it holds anything but letters, digits and _ . / -."""
    return text if re.fullmatch(r"[A-Za-z0-9_./-]+", text) else f'"{escaped(text, form.shell)}"'


def tool_command(script: Path, form: CommandForm) -> str:
    """Run the project's copy of a skill script with the interpreter that runs this setup. PowerShell reads a line that
    starts with a quoted path as a string, so its form starts with the call operator, as in & "<python>" ..."""
    # A venv's python is often a link to the base interpreter, which runs without the venv: keep the path as given.
    run = f"{portable(Path(sys.executable), form, follow_links=False)} -X utf8 -I -B {portable(script, form)}"
    return f"& {run}" if form.shell == "powershell" else run


def code_span(text: str) -> str:
    """Markdown inline code for text, fenced with two backticks when the text holds one, such as a PowerShell escape."""
    return f"`` {text} ``" if "`" in text else f"`{text}`"


class SetupError(ValueError):
    """Raised when the manifest cannot be turned into a safe plan."""


class VenvUndecided(SetupError):
    """Raised when workspace.python_venv still waits for the owner's answer; lines holds the questions to ask."""

    def __init__(self, message: str, lines: list[str]) -> None:
        super().__init__(message)
        self.lines = lines


VENV_EXISTING_QUESTION = "Do you have an already existing venv you would like to use for this project?"
# The answer build_plan gets when nobody was asked; None is an answer, a project with no Python.
NOT_ASKED = object()


def shared_venv() -> dict[str, Any] | None:
    """The answer no to both questions gives: the venv that runs the context tools, shared with the project, or None
    when the tools run from no venv."""
    toolkit = V.toolkit_venv()
    return {"path": str(toolkit), "create": False} if toolkit is not None else None


def default_venv(root: Path, prefix: str) -> Path | None:
    """Where a new venv for the project goes: DEVROOT/Python/venvs/<project name>, or beside the venv that runs this
    script when DEVROOT is not set. The name is the project folder's without its name prefix, in lower case."""
    name = root.name[len(prefix):] if prefix and root.name.startswith(prefix) else root.name
    devroot = os.environ.get("DEVROOT")
    if devroot:
        return Path(devroot) / "Python" / "venvs" / name.lower()
    toolkit = V.toolkit_venv()
    return toolkit.parent / name.lower() if toolkit is not None else None


def venv_create_question(default: Path | None) -> str:
    return (f"Would you like to create a new venv for this project at {default}?" if default is not None else
            "Would you like to create a new venv for this project, and in which folder?")


def venv_questions(root: Path, prefix: str) -> VenvUndecided:
    """The refusal for an undecided venv: the two questions for an agent to put to the owner, and the manifest value
    each answer gives."""
    default = default_venv(root, prefix)
    created = {"path": str(default) if default is not None else "<a new folder>", "create": True}
    shared = shared_venv()
    lines = [
        f"1. {VENV_EXISTING_QUESTION} If yes, set workspace.python_venv to "
        '{"path": "<the venv\'s folder, the one holding pyvenv.cfg>", "create": false}.',
        f"2. If not: {venv_create_question(default)} If yes, set it to {json.dumps(created)}; if no, set it to "
        + (f"{json.dumps(shared)}, and the project shares the venv that runs the context tools." if shared else
           "null, and the project gets no Python environment."),
    ]
    return VenvUndecided("workspace.python_venv is undecided: ask the owner the questions above, record the answer in "
                         "the manifest and run setup again. Setup makes the venv with python -m venv and changes no "
                         "PATH", lines)


def ask_venv(default: Path | None, read: Callable[[str], str]) -> Any:
    """Ask the owner at the terminal which venv the project uses; returns the workspace.python_venv value."""
    yes, no = {"y", "yes"}, {"", "n", "no"}
    while (reply := read(f"{VENV_EXISTING_QUESTION} [y/N] ").strip().lower()) not in yes | no:
        pass
    if reply in yes:
        while True:
            folder = read("The venv's folder, the one holding pyvenv.cfg (Enter to go back): ").strip().strip('"')
            if not folder:
                break
            if (Path(folder) / "pyvenv.cfg").is_file():
                return {"path": os.path.abspath(folder), "create": False}
            read(f"{folder} holds no pyvenv.cfg, so it is no venv. Press Enter to try again. ")
    shared = shared_venv()
    other = f"share {shared['path']}, the venv that runs the context tools" if shared else "none"
    if default is None:
        folder = read(f"{venv_create_question(None)} Give the folder, or Enter to {other}: ").strip().strip('"')
        return {"path": os.path.abspath(folder), "create": True} if folder else shared
    while (reply := read(f"{venv_create_question(default)} n is {other}. [y/N] ").strip().lower()) not in {
            "", "y", "yes", "n", "no"}:
        pass
    return {"path": str(default), "create": True} if reply in {"y", "yes"} else shared


def terminal_read(prompt: str) -> str:
    """Ask on stderr, which --report does not capture, and read the reply from stdin. The end of input is no reply:
    it raises EOFError, which stops setup, where an empty line is Enter."""
    sys.stderr.write(prompt)
    sys.stderr.flush()
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line.rstrip("\r\n")


# The exit status of an --apply that finished with only template placeholders left, so a caller can tell it apart
# from a setup that is done (0) or one with other failures (1).
PLACEHOLDERS_LEFT = 3


@dataclass
class Plan:
    root: Path
    hook_clients: list[str] | None = None
    folders: list[Path] = field(default_factory=list)
    writes: dict[Path, bytes] = field(default_factory=dict)
    links: list[tuple[Path, Path]] = field(default_factory=list)
    venvs: list[Path] = field(default_factory=list)
    actions: list[tuple[str, str]] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)

    def label(self, path: Path) -> str:
        try:
            return os.path.relpath(path, self.root).replace(os.sep, "/")
        except ValueError:
            return str(path)

    def act(self, kind: str, path: Path, detail: str = "") -> None:
        self.actions.append((kind, self.label(path) + (f": {detail}" if detail else "")))

    def conflict(self, path: Path, detail: str) -> None:
        self.conflicts.append(f"{self.label(path)}: {detail}")


def text_bytes(text: str) -> bytes:
    data = text.replace("\r\n", "\n").replace("\r", "\n")
    if not data.endswith("\n"):
        data += "\n"
    return data.encode("utf-8")


def json_bytes(value: Any) -> bytes:
    return text_bytes(json.dumps(value, indent=2, ensure_ascii=False))


BARE_TOML_KEY = re.compile(r"[A-Za-z0-9_-]+")


def toml_key(key: str) -> str:
    return key if BARE_TOML_KEY.fullmatch(key) else json.dumps(key, ensure_ascii=False)


def toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise SetupError("Codex settings cannot hold NaN or infinite numbers")
        return repr(value)
    if isinstance(value, str):
        if "'" not in value and all(char >= " " or char == "\t" for char in value):
            return f"'{value}'"
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        if any(isinstance(item, dict) for item in value):
            raise SetupError("this script cannot write Codex arrays of tables; edit them by hand")
        return "[" + ", ".join(toml_value(item) for item in value) + "]"
    raise SetupError(f"this script cannot write a Codex value of type {type(value).__name__}")


def dump_toml(data: dict[str, Any]) -> str:
    lines: list[str] = []

    def emit(table: dict[str, Any], prefix: list[str]) -> None:
        scalars = [(key, value) for key, value in table.items() if not isinstance(value, dict)]
        tables = [(key, value) for key, value in table.items() if isinstance(value, dict)]
        if prefix and (scalars or not tables):
            lines.append("[" + ".".join(toml_key(part) for part in prefix) + "]")
        for key, value in scalars:
            lines.append(f"{toml_key(key)} = {toml_value(value)}")
        if scalars or (prefix and not tables):
            lines.append("")
        for key, value in tables:
            emit(value, [*prefix, key])

    emit(data, [])
    return "\n".join(lines).rstrip("\n") + "\n"


def merge_value(
    data: dict[str, Any],
    key_path: list[str],
    desired: Any,
    added: list[str],
    conflicts: list[str],
    equal: Callable[[Any, Any], bool] = V.same_value,
) -> None:
    current = data
    for index, part in enumerate(key_path[:-1]):
        child = current.get(part)
        if child is None:
            child = current[part] = {}
        elif not isinstance(child, dict):
            conflicts.append(f"{'.'.join(key_path[: index + 1])} is not an object or table")
            return
        current = child
    leaf = key_path[-1]
    dotted = ".".join(key_path)
    if leaf not in current:
        current[leaf] = copy.deepcopy(desired)
        added.append(dotted)
    elif not equal(current[leaf], desired):
        conflicts.append(f"{dotted} is {current[leaf]!r}; the manifest wants {desired!r}")


def merge_list(
    data: dict[str, Any],
    key_path: list[str],
    desired: Iterable[Any],
    added: list[str],
    conflicts: list[str],
    key: Callable[[Any], Any] = lambda item: item,
) -> None:
    items = list(desired)
    holder: list[str] = []
    merge_value(data, key_path, [], holder, conflicts, equal=lambda existing, _: isinstance(existing, list))
    current: Any = data
    for part in key_path:
        current = current.get(part) if isinstance(current, dict) else None
    if not isinstance(current, list):
        return
    present = {key(item) for item in current}
    for item in items:
        if key(item) not in present:
            current.append(item)
            present.add(key(item))
            added.append(f"{'.'.join(key_path)} += {item!r}")


def native_path(value: Any) -> Any:
    """A path in this system's own form, so a manifest written with / for every system, such as the templates' temp
    folders, gives Windows a path with \\ alone; anything else is returned as it is."""
    return os.path.normpath(value) if isinstance(value, str) and value.strip() else value


def same_path_value(left: Any, right: Any) -> bool:
    return isinstance(left, str) and isinstance(right, str) and V.canonical(left) == V.canonical(right)


def finish_file(plan: Plan, path: Path, original: bytes | None, data: bytes, added: list[str], changed: bool) -> None:
    if original is None:
        plan.writes[path] = data
        plan.act("CREATE", path)
    elif changed:
        plan.writes[path] = data
        plan.act("UPDATE", path, "; ".join(added))
    else:
        plan.act("KEEP", path, "already matches the manifest")


def read_existing(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def folder_reference(workspace_dir: Path, target: str) -> str:
    try:
        relative = os.path.relpath(os.path.abspath(target), workspace_dir)
    except ValueError:
        return os.path.abspath(target).replace("\\", "/")
    return relative.replace("\\", "/")


def plan_workspace(plan: Plan, manifest: dict[str, Any]) -> None:
    path = V.project_path(plan.root, str(manifest["paths"]["workspace"]))
    contract = manifest["workspace"]
    order = [str(item) for item in V.require_list(contract.get("folder_order"), "workspace.folder_order")]
    names = [str(item) for item in V.require_list(contract.get("folder_names"), "workspace.folder_names")]
    if len(order) != len(names):
        raise SetupError("workspace.folder_order and workspace.folder_names must have the same length")
    original = read_existing(path)
    try:
        data = V.require_mapping(V.strict_json(original, "VS Code workspace"), "workspace file") if original else {}
    except ValueError as exc:
        plan.conflict(path, f"existing file is not strict JSON, so it cannot be merged safely: {exc}")
        return
    before = copy.deepcopy(data)
    added: list[str] = []
    conflicts: list[str] = []
    folders = data.setdefault("folders", [])
    if not isinstance(folders, list):
        plan.conflict(path, "folders is not an array")
        return
    existing_by_path: dict[str, dict[str, Any]] = {}
    existing_by_name: dict[str, str] = {}
    for entry in folders:
        if isinstance(entry, dict) and "path" in entry:
            resolved = V.canonical(os.path.abspath(path.parent / str(entry["path"])))
            existing_by_path[resolved] = entry
            existing_by_name[str(entry.get("name", "")).casefold()] = resolved
    for target, name in zip(order, names, strict=True):
        resolved = V.canonical(target)
        entry = existing_by_path.get(resolved)
        if entry is not None:
            if entry.get("name") != name:
                conflicts.append(f"folder {target} is named {entry.get('name')!r}; the manifest names it {name!r}")
            continue
        if existing_by_name.get(name.casefold(), resolved) != resolved:
            conflicts.append(f"folder name {name!r} already belongs to another path")
            continue
        folders.append({"name": name, "path": folder_reference(path.parent, target)})
        added.append(f"folder {name}")
    settings_path = ["settings"]
    desired = [
        ("window.title", contract.get("window_title")),
        ("terminal.integrated.cwd", contract.get("terminal_cwd")),
        ("files.eol", contract.get("file_eol")),
    ]
    if contract.get("automatic_python_activation") is not None:
        desired.append(("python.terminal.activateEnvironment", contract["automatic_python_activation"]))
    for key, value in desired:
        if value is not None:  # a setup task leaves out what it does not set
            merge_value(data, [*settings_path, key], value, added, conflicts)
    venv = V.python_venv(contract)
    venv_path = venv["path"] if isinstance(venv, dict) else None
    if venv_path is not None:
        # An existing ${workspaceFolder:Name} form is kept when it resolves to the venv's interpreter, as the validator accepts.
        folder_paths = {
            str(entry.get("name")): Path(os.path.abspath(path.parent / str(entry["path"])))
            for entry in folders
            if isinstance(entry, dict) and "path" in entry
        }

        def resolves_to(current: Any, wanted: Any) -> bool:
            if not isinstance(current, str) or not isinstance(wanted, str):
                return False
            try:
                return V.interpreter_path(V.expand_workspace_value(current, folder_paths)) == V.interpreter_path(
                    V.expand_workspace_value(wanted, folder_paths))
            except ValueError:
                return False

        merge_value(data, [*settings_path, "python.defaultInterpreterPath"], V.venv_interpreter(venv_path), added, conflicts,
                    resolves_to)
    elif venv is None:
        # A project switched to no venv keeps the values an earlier run wrote; name them, and leave them to the owner.
        settings = data.get("settings") if isinstance(data.get("settings"), dict) else {}
        env = settings.get(V.WINDOWS_TERMINAL_ENV) if isinstance(settings.get(V.WINDOWS_TERMINAL_ENV), dict) else {}
        for key, value in (("python.defaultInterpreterPath", settings.get("python.defaultInterpreterPath")),
                           (f"{V.WINDOWS_TERMINAL_ENV}.PROJECT_PYTHON_VENV", env.get("PROJECT_PYTHON_VENV"))):
            if value is not None:
                plan.actions.append(("WARNING", f"{plan.label(path)}: {key} is {value}, from the venv this project "
                                     "used before workspace.python_venv became null; setup leaves it, remove it if "
                                     "the project no longer uses that venv"))
    # Each project skill link is excluded from search too, or a search walks into the skill folder it points to.
    exclusions = [str(item) for item in V.require_list(contract.get("required_search_exclusions", []), "workspace.required_search_exclusions")]
    exclusions += [entry["link"] for entry in manifest_skill_links(manifest)]
    for pattern in dict.fromkeys(exclusions):
        merge_value(data, [*settings_path, "search.exclude", pattern], True, added, conflicts)
    terminal = V.render_terminal(contract.get("terminal"), contract.get("terminal_cwd"), venv_path)
    if terminal is not None:
        merge_value(data, [*settings_path, V.WINDOWS_DEFAULT_PROFILE], terminal[V.WINDOWS_DEFAULT_PROFILE], added, conflicts)
        for profile_name, profile in terminal[V.WINDOWS_PROFILES].items():
            merge_value(data, [*settings_path, V.WINDOWS_PROFILES, profile_name], profile, added, conflicts)
        for variable, value in terminal[V.WINDOWS_TERMINAL_ENV].items():
            merge_value(data, [*settings_path, V.WINDOWS_TERMINAL_ENV, variable], value, added, conflicts)
    for item in conflicts:
        plan.conflict(path, item)
    if not conflicts:
        finish_file(plan, path, original, json_bytes(data), added, not V.same_value(before, data))


def plan_venv(plan: Plan, manifest: dict[str, Any]) -> None:
    """Keep the project's venv when it exists; plan it with python -m venv when the manifest says to create it."""
    contract = manifest["workspace"]
    venv = V.python_venv(contract)
    if not isinstance(venv, dict):
        return
    folders = {
        str(name): Path(os.path.abspath(str(path)))
        for name, path in zip(contract.get("folder_names", []), contract.get("folder_order", []))
    }
    folder = Path(os.path.abspath(V.expand_workspace_value(venv["path"], folders)))
    # The venv usually sits outside the project, so the plan names it by its full path.
    complete = (folder / "pyvenv.cfg").is_file() and Path(V.venv_interpreter(str(folder))).is_file()
    if complete and venv["create"] and venv_owner(folder) != V.canonical(plan.root):
        # create asks for a venv of the project's own: one made for another project, or the toolkit's, is not reused
        # unless the manifest says so with create false.
        plan.conflicts.append(f"{folder}: already holds a venv that setup did not make for this project; give a new "
                              "folder in workspace.python_venv.path, or set workspace.python_venv.create to false to "
                              "use this venv on purpose")
    elif complete and os.name == "nt" and contract.get("terminal") is not None and not (
            folder / "Scripts" / "Activate.ps1").is_file():
        # The Windows terminal profile activates the venv with this script; without a profile the interpreter is enough.
        plan.conflicts.append(f"{folder}: holds a venv without Scripts/Activate.ps1, which the workspace.terminal "
                              "profile runs; give another venv's folder in workspace.python_venv.path, or remake this "
                              "one with python -m venv")
    elif complete:
        plan.actions.append(("KEEP", f"{folder}: the project's venv exists"))
    elif (folder / "pyvenv.cfg").is_file():
        plan.conflicts.append(f"{folder}: holds pyvenv.cfg but no interpreter, an unfinished venv; give another folder "
                              "in workspace.python_venv.path, or empty this one and setup makes the venv there")
    elif not venv["create"]:
        plan.conflicts.append(f"{folder}: the project's venv does not exist; give an existing venv's folder in "
                      "workspace.python_venv.path, or set workspace.python_venv.create to true and setup makes it")
    elif folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        plan.conflicts.append(f"{folder}: is not empty and holds no venv; setup makes a venv only in a new or empty folder")
    else:
        plan.venvs.append(folder)
        plan.actions.append(("CREATE", f"{folder}: the project's venv, made with python -m venv by {sys.executable}; "
                             "PATH is not changed"))


VENV_OWNER = ".context-management-project"   # in a venv setup made: the project it was made for


def venv_owner(folder: Path) -> str | None:
    """The project a venv was made for by setup, or None for a venv setup did not make."""
    try:
        return (folder / VENV_OWNER).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def create_venv(folder: Path, project: Path | None = None) -> None:
    """Make a venv with the Python that runs setup, hidden. A Python without ensurepip makes one without pip."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        folder.mkdir()
    # The folder is taken by creating its owner marker, which only one run can create: a folder that gained files
    # since the plan was made, or that another setup run has just taken, is not this run's to build in. The marker
    # names the project, so the next run keeps the venv as this project's own.
    marker = folder / VENV_OWNER
    handle = None
    if folder.is_dir() and not any(folder.iterdir()):
        with contextlib.suppress(FileExistsError):
            handle = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    if handle is None:
        raise SetupError(f"{folder}: is no longer a new or empty folder, as it was when setup planned the venv, or "
                         "another setup run has just taken it; nothing was written, so give another folder or empty "
                         "this one and run setup again")
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        out.write((V.canonical(project) if project is not None else "") + "\n")
    try:
        done = run_hidden([sys.executable, "-m", "venv", str(folder)], {})
        if done.returncode != 0 and "ensurepip" in (done.stdout or "") + (done.stderr or ""):
            # Made again over the first run's partial venv without --clear, which would also delete any file put in
            # the folder meanwhile.
            done = run_hidden([sys.executable, "-m", "venv", "--without-pip", str(folder)], {})
    except subprocess.TimeoutExpired:
        raise SetupError(f"python -m venv {folder} ran past two minutes and was stopped; the folder may hold an "
                         "unfinished venv, which the next setup run reports") from None
    if done.returncode != 0 or not (folder / "pyvenv.cfg").is_file():
        raise SetupError(f"python -m venv {folder} failed: {((done.stderr or done.stdout) or '').strip()[-400:]}")


def plan_claude(plan: Plan, manifest: dict[str, Any]) -> None:
    path = V.project_path(plan.root, str(manifest["paths"]["claude_settings"]))
    contract = V.require_mapping(manifest["providers"].get("claude"), "providers.claude")
    original = read_existing(path)
    try:
        data = V.require_mapping(V.strict_json(original, "Claude settings"), "Claude settings") if original else {}
    except ValueError as exc:
        plan.conflict(path, f"existing file is not strict JSON, so it cannot be merged safely: {exc}")
        return
    before = copy.deepcopy(data)
    added: list[str] = []
    conflicts: list[str] = []
    # A setup task gives None for each setting it leaves alone.
    if contract.get("temp_dir") is not None:
        merge_value(data, ["env", "CLAUDE_CODE_TMPDIR"], native_path(contract["temp_dir"]), added, conflicts, same_path_value)
    if contract.get("access_roots", []) is not None:
        merge_list(data, ["permissions", "additionalDirectories"], contract.get("access_roots", []), added, conflicts, V.canonical)
    if contract.get("block_writes_outside") is not None:
        merge_value(data, ["permissions", "blockWritesOutsideWorkingDirectories"], contract["block_writes_outside"], added, conflicts)
    if contract.get("required_denials", []) is not None:
        blocks = V.git_denials() if V.git_blocks(manifest) else []
        denied: list[str] = []
        merge_list(data, ["permissions", "deny"], [*contract.get("required_denials", []), *blocks], denied, conflicts)
        lines = {f"permissions.deny += {item!r}" for item in blocks}
        added += [line for line in denied if line not in lines]
        if count := sum(line in lines for line in denied):   # one line for the plan, not one for each
            added.append(f"permissions.deny += {count} Git and gh blocks")
    extra = V.settings_contract(contract.get("settings"), "providers.claude.settings", V.MANAGED_CLAUDE_SETTINGS) or {}
    for key, value in extra.items():
        merge_value(data, key.split("."), value, added, conflicts)
    for item in conflicts:
        plan.conflict(path, item)
    if not conflicts:
        finish_file(plan, path, original, json_bytes(data), added, not V.same_value(before, data))


def plan_codex(plan: Plan, manifest: dict[str, Any]) -> None:
    path = V.project_path(plan.root, str(manifest["paths"]["codex_config"]))
    contract = V.require_mapping(manifest["providers"].get("codex"), "providers.codex")
    original = read_existing(path)
    try:
        data = tomllib.loads(original.decode("utf-8")) if original else {}
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        plan.conflict(path, f"existing file does not parse as TOML: {exc}")
        return
    before = copy.deepcopy(data)
    added: list[str] = []
    conflicts: list[str] = []
    sandbox = ["sandbox_workspace_write"]
    # A setup task gives None for each setting it leaves alone.
    for key in ("exclude_tmpdir_env_var", "exclude_slash_tmp"):
        if contract.get(key) is not None:
            merge_value(data, [*sandbox, key], contract[key], added, conflicts)
    if contract.get("access_roots", []) is not None:
        merge_list(data, [*sandbox, "writable_roots"], contract.get("access_roots", []), added, conflicts, V.canonical)
    if contract.get("network_access") is not None:
        merge_value(data, [*sandbox, "network_access"], contract["network_access"], added, conflicts)
    for variable in V.CODEX_TEMP_VARIABLES if contract.get("temp_dir") is not None else ():
        merge_value(data, ["shell_environment_policy", "set", variable], native_path(contract["temp_dir"]), added, conflicts, same_path_value)
    extra = V.settings_contract(contract.get("settings"), "providers.codex.settings", V.MANAGED_CODEX_SETTINGS) or {}
    for key, value in extra.items():
        merge_value(data, key.split("."), value, added, conflicts)
    changed = not V.same_value(before, data)
    if original is not None and changed and b"#" in original:
        conflicts.append("the file has comments that a rewrite would drop; add these keys by hand: " + "; ".join(added))
    for item in conflicts:
        plan.conflict(path, item)
    if conflicts:
        return
    rendered = dump_toml(data)
    if not V.same_value(tomllib.loads(rendered), data):
        raise SetupError("the TOML this script wrote did not read back the same; nothing was written")
    finish_file(plan, path, original, text_bytes(rendered), added, changed)


def plan_launcher(plan: Plan, manifest: dict[str, Any]) -> None:
    contract = manifest["launcher"]
    if contract.get("enabled") is not True:
        return
    path = V.project_path(plan.root, str(manifest["paths"].get("launcher") or ""))
    template = (ASSETS / "open-project-vscode.cmd.template").read_text(encoding="utf-8")
    text = template.replace("__WORKSPACE_RELATIVE__", V.launcher_relative(contract["workspace_relative"]))
    text = text.replace("__CLAUDE_TEMP_RELATIVE__", V.launcher_relative(contract["temp_relative"]))
    try:
        text = text.replace("__CODE_EXE__", V.launcher_code_exe(contract))
    except ValueError as exc:
        raise SetupError(str(exc)) from exc
    data = text_bytes(text)
    original = read_existing(path)
    if original is None:
        plan.writes[path] = data
        plan.act("CREATE", path)
    elif original == data:
        plan.act("KEEP", path, "already matches the launcher template")
    else:
        plan.conflict(path, "the launcher differs from the one the template gives; compare and merge them by hand")


def plan_folder(plan: Plan, folder: Path) -> None:
    """Plan a folder that does not exist yet, or a conflict where a file holds its place or that of a folder above it."""
    if folder.is_dir():
        return
    taken = next((path for path in (folder, *folder.parents) if os.path.lexists(path)), None)
    if taken is not None and not taken.is_dir():
        plan.conflict(taken, "a file is where a folder must be; move it or choose another folder")
        return
    plan.folders.append(folder)
    plan.act("MKDIR", folder)


def plan_folders(plan: Plan, manifest: dict[str, Any]) -> None:
    wanted: list[Path] = []
    if not plan.root.is_dir():
        wanted.append(plan.root)
    for item in V.require_list(manifest.get("required_folders"), "required_folders"):
        wanted.append(V.project_path(plan.root, str(item)))
    for key in ("work_root", "session_log_copies", "tools_root"):
        folder = manifest["context"].get(key)
        if isinstance(folder, str) and folder.strip():
            wanted.append(V.project_path(plan.root, folder))
    for provider in ("codex",) if V.cli_only(manifest) else ("claude", "codex"):
        temp = manifest["providers"][provider].get("temp_dir")
        if isinstance(temp, str) and temp.strip():
            if V.lexically_within(plan.root, temp):
                wanted.append(Path(os.path.abspath(temp)))
            else:
                plan.actions.append(("NOTE", f"{provider} temp folder {temp} is outside the context root; create it yourself"))
    for folder in dict.fromkeys(wanted):
        plan_folder(plan, folder)


def manifest_skill_links(manifest: dict[str, Any]) -> list[dict[str, str]]:
    try:
        return V.project_skill_links(manifest)
    except ValueError as exc:
        raise SetupError(str(exc)) from exc


def plan_skill_links(plan: Plan, manifest: dict[str, Any]) -> None:
    links = manifest_skill_links(manifest)
    if not links:
        plan.actions.append(("NOTE", "the manifest declares no project skill links, so skills load only from each harness's "
                                     "user skill folder; add skill_links or skill_sources to link skills into this project"))
    for entry in links:
        try:
            location = V.skill_link_location(plan.root, entry["link"])
        except ValueError as exc:
            raise SetupError(str(exc)) from exc
        target = Path(entry["target"])
        if not target.is_absolute() or not (target / "SKILL.md").is_file():
            raise SetupError(f"skill link target must be an absolute folder holding SKILL.md: {target}")
        if os.path.lexists(location):
            if V.canonical(location) == V.canonical(target):
                plan.act("KEEP", location, "link already resolves to its skill")
            else:
                plan.conflict(location, f"already exists and does not resolve to {target}")
        else:
            plan.links.append((location, target))
            plan.act("LINK", location, str(target))


def relative_link(source: Path, target: Path) -> str:
    return os.path.relpath(target, source.parent).replace(os.sep, "/")


def docs_folder(root: Path, context: dict[str, Any]) -> Path:
    """The folder of the main documents; a manifest of the retired feature or issue record system is refused."""
    retired = V.retired_keys(context)
    if retired:
        raise SetupError(
            f"the manifest keeps the retired {', '.join(retired)}; remove them and set context.docs_folder, whose main "
            f"documents replace them: {V.MAIN_NAMES}"
        )
    value = context.get("docs_folder")
    if not isinstance(value, str) or not value.strip() or os.path.isabs(value):
        raise SetupError(f"context.docs_folder must name the folder, relative to the context root, for {V.MAIN_NAMES}")
    return V.project_path(root, value)


def main_document(kind: str, root: Path, docs: Path, stamp: str) -> tuple[Path, str]:
    """A tree tool's main document, such as FEATURES.md or UNIVERSAL.md, line for line as its create action writes it."""
    tool = TREE_TOOLS[kind]
    workspace = tool.Workspace(root, docs)
    try:
        if V.per_project(V.TREE_LINTS[kind]):
            doc = tool.new_document(workspace, tool.Project("", root, ".", tool.home_words(root)), [])
        else:
            doc = tool.new_document(workspace, [])
    except tool.Refusal as refusal:
        raise SetupError(f"{V.main_name(V.TREE_LINTS[kind])}: {refusal.message}") from refusal
    return doc.path, tool.finish_document(doc, stamp)


TREE_TRIGGERS = {
    "definitions": "Open when a term's meaning matters, to read its one definition",
    "features":"Open before planning, building or reviewing a feature to find its entries, status, priority and tests",
    "blockers": "Open when an agent finds any structural, environmental, or dependency issue with the codebase that blocks progress, even where a workaround lets work continue, or prevents safely reading, changing, or testing code",
    "gotcha": "Open when an agent breaks an owner instruction or rule, takes a logical shortcut to avoid an instruction or rule, acts on an unverified assumption, or contradicts its own plan",
    "debrief": "Open when an agent completes a task, to write its debrief: what the task learned about the code, such as a root cause, an approach that failed, files that change together or a constraint the code depends on",
    "vulnerabilities": "Open when recording or reviewing a suspected weakness in a project's code to find its entries, status, priority and related files",
    "universal": "Open before any work to read the universal rules, which apply to all work in every project, with each rule's strength, tags and lint",
}
# What a route's command records, where its trigger sentence names nothing for "them" to point to.
TREE_RECORDS = {"definitions": "definitions", "blockers": "blockers", "gotcha": "gotchas", "debrief": "debrief entries"}
# The skill defaults files whose entries setup writes into a new project's documents, so no rule goes in a router.
DEFAULTS = {"definitions": ASSETS / "definitions-defaults.md", "universal": ASSETS / "universal-defaults.md"}
DEFAULT_LINE = re.compile(r"^- (?P<text>.+) <!-- (?P<meta>\{.*\}) -->$")


def default_calls(kind: str) -> list[dict[str, Any]]:
    """The add calls that write a skill defaults file's entries, each citing its line and first six words."""
    tool, path = TREE_TOOLS[kind], DEFAULTS[kind]
    day = datetime.now().astimezone().date().isoformat()
    calls = []
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        match = DEFAULT_LINE.match(line)
        if match is None:
            continue
        text = match["text"]
        meta = json.loads(match["meta"])
        call = {"action": "add", **meta, "date": day,
                "source": {"path": path.as_posix(), "line": number, "words": tool.opening(line)}}
        if kind == "definitions":
            call["term"], call["text"] = tool.definition_of(text)
        else:
            call["strength"], call["text"] = meta.get("strength", "MUST"), text
        calls.append(call)
    return calls


def seeded_documents(kind: str, root: Path, docs: Path) -> dict[Path, str]:
    """A tree tool's documents as its create action and the adds of its skill defaults write them, made in a temporary
    folder so that a dry run writes nothing to the project."""
    tool, lint = TREE_TOOLS[kind], V.TREE_LINTS[kind]
    calls = default_calls(kind)
    with tempfile.TemporaryDirectory(prefix="context-defaults-") as folder:
        home = Path(os.path.realpath(folder)) / root.name
        scratch = home / "docs"
        scratch.mkdir(parents=True)
        for call in [V.create_call(lint), *calls]:
            reply = tool.run(call, home, scratch)
            if not reply["ok"]:
                raise SetupError(f"{V.main_name(lint)}: {reply['message']}")
        return {docs / path.name: path.read_text(encoding="utf-8") for path in sorted(scratch.glob("*.md"))}


def tree_route(router: Path, root: Path, docs: Path, document: Path, kind: str, form: CommandForm) -> str:
    """A router line to a main document, with the command that records its entries."""
    folder = os.path.relpath(docs, root).replace(os.sep, "/")
    script = docs / "scripts" / V.TREE_LINTS[kind].TOOL_FILE
    command = f"{tool_command(script, form)} --project-root {portable(root, form)} --docs {shell_word(folder, form)}"
    label = os.path.relpath(document, root).replace(os.sep, "/")
    return (
        f"- [{label}]({relative_link(router, document)}): {TREE_TRIGGERS[kind]}; {code_span(command)} records "
        f"{TREE_RECORDS.get(kind, 'them')} from one JSON call "
        "on stdin, and its `--schema` lists the calls."
    )


TASKS_FILE = "TASKS.json"
EMPTY_TASKS = "[]\n"   # what tasks.py writes for a list with no tasks
TASKS_TRIGGER = ("Open before starting or resuming work to find the task this session holds, its approved scope and next "
                 "action, and the next ready task")
HOOKS_TRIGGER = ("Open when a `[context hooks]` block, prompt line, Stop request or edit denial needs explaining, or before "
                 "changing either harness's hook file")


def task_routes(router: Path, root: Path, docs: Path, form: CommandForm, clients: list[str] | None) -> str:
    """The router lines to the task list and the hooks manual, each with its command; none when the context folder is
    not context/, the only folder tasks.py and the hook scripts read."""
    if V.canonical(docs) != V.canonical(root / "context"):
        return ""
    project = portable(root, form)
    tasks = docs / TASKS_FILE
    label = os.path.relpath(tasks, root).replace(os.sep, "/")
    run = code_span(f"{tool_command(docs / 'scripts' / 'tasks.py', form)} --project-root {project}")
    hook_help = "No hook clients were selected."
    if clients != []:
        scope = " --clients " + " ".join(clients) if clients else ""
        check = code_span(f"{tool_command(docs / 'scripts' / 'check_hooks.py', form)} --project-root {project}{scope}")
        target = "selected clients" if clients else "both harnesses"
        hook_help = f"{check} checks that hooks are installed and firing for {target}."
    return (
        f"- [{label}]({relative_link(router, tasks)}): {TASKS_TRIGGER}; {run} records tasks "
        "from one JSON call on stdin, and its `--schema` lists the calls.\n"
        f"- [Hooks]({relative_link(router, docs / 'manuals' / 'hooks.md')}): {HOOKS_TRIGGER}. {hook_help}\n"
    )


HARNESS_NAMES = {"claude.md": "Claude Code", "agents.md": "Codex", "gemini.md": "Gemini"}


def harness_name(router: str) -> str:
    return HARNESS_NAMES.get(Path(router).name.casefold(), Path(router).stem)


def names_text(names: Any) -> str:
    names = list(names)
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)


# The brief's sections the manifest can fill through context.brief, and the placeholder each one replaces.
BRIEF_SECTIONS = {
    "purpose": "__PURPOSE_AND_NON_GOALS__",
    "boundaries": "__OWNERSHIP_AND_CHANGE_BOUNDARIES__",
    "publication": "__PUBLICATION_CONTROLS__",
}


def manifest_text(value: Any, label: str, one_line: bool = False) -> str | None:
    """Text the manifest gives for a document, or None when it is null and the placeholder stays for later."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise SetupError(f"{label} must be text, or null to leave its placeholder")
    found = V.TEMPLATE_PLACEHOLDER.search(value)
    if found:
        raise SetupError(f"{label} holds the template placeholder {found.group(0)}")
    if one_line and ("\n" in value or "\r" in value):
        raise SetupError(f"{label} must be one line")
    if chr(0x2014) in value:
        raise SetupError(f"{label} holds an em dash; use a comma or a new sentence")
    return value.strip().replace("\r\n", "\n")


def render_context(plan: Plan, manifest: dict[str, Any]) -> dict[Path, str]:
    context = manifest["context"]
    form = command_form(context)
    identity = str(manifest["project"].get("identity") or "")
    documents = V.require_mapping(context.get("documents") or {}, "context.documents")
    root = plan.root
    brief_texts = V.require_mapping(context.get("brief") or {}, "context.brief")
    unknown = sorted(set(brief_texts) - set(BRIEF_SECTIONS))
    if unknown:
        raise SetupError(f"context.brief has unknown keys {unknown}; it takes {sorted(BRIEF_SECTIONS)}")
    brief_texts = {key: manifest_text(value, f"context.brief.{key}") for key, value in brief_texts.items()}
    objectives = V.require_mapping(context.get("objectives") or {}, "context.objectives")
    objectives = {str(key): manifest_text(value, f"context.objectives.{key}", one_line=True) for key, value in objectives.items()}

    def located(value: Any) -> Path | None:
        return V.project_path(root, str(value)) if isinstance(value, str) and value.strip() else None

    brief = located(documents.get("brief"))
    decisions = located(documents.get("decisions"))
    tools_map = located(documents.get("tools"))
    docs = docs_folder(root, context)
    checkpoints = {str(key): V.project_path(root, str(value)) for key, value in (context.get("checkpoints") or {}).items()}
    parity = context.get("router_parity") or {}
    try:
        imports = V.router_imports(context)
    except ValueError as exc:
        raise SetupError(str(exc)) from exc
    repeating = [str(item) for item in parity.get("routers") or []]   # the routers that repeat the shared sections
    routers = list(dict.fromkeys([*repeating, *(str(item) for item in context["router_targets"])]))
    strays = sorted(set(objectives) - set(routers))
    if strays:
        raise SetupError(f"context.objectives names {strays}, which are not routers; it takes {routers}")
    harness_sections = [str(item) for item in parity.get("harness_sections") or []]
    sharing = [name for name in routers if name in repeating or name in imports]
    if parity and context.get("router_ownership") == "hand-maintained" and any(
            not V.project_path(root, name).exists() for name in sharing):
        # Each router that setup writes has these sections of its own, so shared ones would differ.
        if "Resume State" not in harness_sections:
            raise SetupError("context.router_parity.harness_sections leaves out Resume State, but that section links each "
                             "router's own checkpoint; add it to the list")
        texts = {objectives.get(name) for name in repeating} | {objectives[name] for name in imports if name in objectives}
        if "Current Objectives" not in harness_sections and len(texts) > 1:
            raise SetupError("context.router_parity.harness_sections leaves out Current Objectives, but context.objectives "
                             "gives the routers different ones; add it to the list or give them all the same text")
    rendered: dict[Path, str] = {}
    stamp = FRONTMATTER.now()
    trees = {kind: main_document(kind, root, docs, stamp) for kind in TREE_TOOLS}

    def document(path: Path, body: str, kind: str, description: str) -> None:
        rendered[path] = FRONTMATTER.render(body, stamp, kind, description)

    own_sections = harness_sections if parity else list(V.OWN_SECTIONS)
    hand_maintained = context.get("router_ownership") == "hand-maintained"
    owned = "no sections" if parity and not harness_sections else names_text(harness_sections or V.OWN_SECTIONS)
    seeded: dict[Path, str] = {}
    for kind in DEFAULTS:
        seeded.update(seeded_documents(kind, root, docs))

    if hand_maintained:
        full_template = (ASSETS / "context-router.md.template").read_text(encoding="utf-8")
        importing_template = (ASSETS / "importing-router.md.template").read_text(encoding="utf-8")
        for router_name in routers:
            router = V.project_path(root, router_name)
            harness = harness_name(router_name)
            source = imports.get(router_name)
            template = importing_template if source else full_template
            updates = f"After setup {harness} alone updates {owned} here."
            filled_by = "Setup fills initial objectives from owner approved text."
            if source:
                # Gemini CLI also imports a path it finds in a comment, so the note names the file without its @.
                note = (f"Hand-maintained router. The shared sections come from {source}, which this file imports; edit them "
                        f"there and never repeat one here. {filled_by} {updates}")
            elif len(routers) == 1:
                note = f"Hand-maintained router. After setup {harness} updates Current Objectives and Resume State."
            elif router_name in repeating:
                note = (f"Hand-maintained router. Keep every section except {owned} identical in {names_text(repeating)}; "
                        f"{filled_by} {updates}")
            else:
                others = names_text(name for name in routers if name != router_name)
                note = f"Hand-maintained router. It is {harness}'s own and can differ from {others}. {filled_by} {updates}"
            # The document routes in the owner's order: the tree documents as TREE_LINTS lists them, then the decisions.
            tree_routes = "\n".join(tree_route(router, root, docs, trees[kind][0], kind, form) for kind in TREE_TOOLS)
            values = {
                "__PROJECT_NAME__": identity,
                "__ROUTER_OWNERSHIP_NOTE__": note,
                "__HARNESS__": harness,
            }
            if source:
                values["__IMPORT_LINE__"] = V.import_line(router, V.project_path(root, source))
                values["__IMPORT_NAME__"], values["__IMPORT_HARNESS__"] = source, harness_name(source)
                values["__OWN_SECTIONS__"] = owned
            if objectives.get(router_name):
                values["__HARNESS_OBJECTIVE__"] = objectives[router_name]
            if tools_map is not None:
                values["__TOOLS_PATH__"] = relative_link(router, tools_map)
                values["__TOOLS_LABEL__"] = os.path.relpath(tools_map, root).replace(os.sep, "/")
            if brief is not None:
                values["__PROJECT_BRIEF_PATH__"] = relative_link(router, brief)
            if decisions is not None:
                values["__DECISIONS_PATH__"] = relative_link(router, decisions)
                values["__DECISIONS_LABEL__"] = os.path.relpath(decisions, root).replace(os.sep, "/")
            if router_name in checkpoints:
                values["__CHECKPOINT_PATH__"] = relative_link(router, checkpoints[router_name])
            text = template
            if source:   # a section the agents share comes with the import
                for name in (name for name in V.OWN_SECTIONS if name not in own_sections):
                    text = re.sub(rf"(?ms)^## {re.escape(name)}\n.*?(?=^## |\Z)", "", text)
                text = text.rstrip("\n") + "\n"
            text = text.replace("__TREE_ROUTES__", tree_routes)
            text = text.replace("__TASK_ROUTES__\n", task_routes(router, root, docs, form, plan.hook_clients))
            for token, value in values.items():
                text = text.replace(token, value)
            codex_router = next((name for name in routers if Path(name).name.casefold() == "agents.md"), None)
            if harness == "Gemini" and not source and codex_router:
                # Antigravity adds AGENTS.md to GEMINI.md whatever this file says, so Gemini needs to know which one is its own.
                text = text.replace(f"<!-- {note} -->\n", f"<!-- {note} -->\n\nAntigravity also loads `{codex_router}`, which "
                                    "holds Codex's context. Where the two differ, follow this file.\n", 1)
            document(router, text, "router",f"Open before starting or resuming {harness} work in this project.")
    else:
        plan.actions.append(("NOTE", f"routers are generated from {context.get('router_source')}; run their regeneration workflow"))

    if brief is not None:
        workspace = manifest["workspace"]
        order = [str(item) for item in workspace["folder_order"]]
        names = [str(item) for item in workspace["folder_names"]]
        context_root = V.canonical(manifest["project"]["context_root"])
        source_root = V.canonical(manifest["project"]["source_root"])
        lines = []
        for target, name in zip(order, names, strict=True):
            role = " (context root)" if V.canonical(target) == context_root else ""
            if V.canonical(target) == source_root and source_root != context_root:
                role = " (source root)"
            lines.append(f"- `{name}`: `{target}`{role}")
        providers = manifest["providers"]

        def roots_text(roots: list[Any]) -> str:
            if V.canonical_set(roots) == V.canonical_set(order):
                return "the workspace folders above"
            return ", ".join(f"`{item}`" for item in roots)

        access = "\n".join(
            ([] if "claude" not in providers else [
                f"- Claude Code access roots: {roots_text(providers['claude']['access_roots'])}. Claude Code edits and writes only inside workspace folders, so each of its access roots is also a workspace folder.",
                f"- Claude Code temp files: `{native_path(providers['claude']['temp_dir'])}`.",
            ]) + ([] if "codex" not in providers else [
                f"- Codex writable roots: {roots_text(providers['codex']['access_roots'])}. Each is also a workspace folder or inside one.",
                f"- Codex TEMP and TMP: `{native_path(providers['codex']['temp_dir'])}`.",
            ])
            or ["- Each agent's project settings hold its access roots and temp folder: `.claude/settings.json` for "
                "Claude Code and `.codex/config.toml` for Codex."]
        )
        text = (ASSETS / "project-brief.md.template").read_text(encoding="utf-8")
        text = text.replace("__PROJECT_NAME__", identity).replace("__WORKSPACE_ROOTS__", "\n".join(lines))
        for key, token in BRIEF_SECTIONS.items():
            if brief_texts.get(key):
                text = text.replace(token, brief_texts[key])
        document(
            brief, text.replace("__ACCESS_AND_TEMP__", access), "project-brief",
            "Open when checking the project's purpose, scope, workspace roots or provider access.",
        )

    for path, text in trees.values():
        rendered[path] = text
    rendered.update(seeded)

    if decisions is not None:
        document(
            decisions, (ASSETS / "decisions.md.template").read_text(encoding="utf-8"), "owner-decisions",
            "Open when the owner's intent, authorization or an earlier ruling matters.",
        )

    # A real first checkpoint, "setup only", rather than the blank template an agent fills at each hand-off.
    first = (ASSETS / "first-checkpoint.md.template").read_text(encoding="utf-8")
    work_root = context.get("work_root")
    for router_name, path in checkpoints.items():
        if path not in rendered:
            harness = harness_name(router_name)
            objective = objectives.get(router_name)
            reopen = [router_name] + ([os.path.relpath(brief, root).replace(os.sep, "/")] if brief is not None else [])
            filled = {
                "__HARNESS__": harness,
                "__OBJECTIVE__": objective.rstrip(". ") if objective else "none recorded yet; the owner sets the first one",
                "__DATE__": datetime.now().date().isoformat(),
                "__REOPEN__": ", ".join(f"`{item}`" for item in reopen),
                "__WORK_FOLDER__": f"`{work_root}`" if isinstance(work_root, str) and work_root.strip() else "none declared",
            }
            text = first
            for token, value in filled.items():
                text = text.replace(token, value)
            document(
                path, text, "checkpoint",
                f"Open when resuming or handing off {harness} work to find the latest state, evidence and next action.",
            )

    if V.canonical(docs) == V.canonical(root / "context"):
        rendered[docs / TASKS_FILE] = EMPTY_TASKS
    else:
        plan.actions.append(("NOTE", "tasks.py and the hook scripts read context/ only, so the routers name no task list "
                                     "or hooks manual; see the hooks and tasks manuals"))

    known = {V.canonical(path) for path in rendered} | {V.canonical(V.project_path(root, name)) for name in routers}
    for item in context.get("required_documents") or []:
        if V.canonical(V.project_path(root, str(item))) not in known:
            plan.actions.append(("NOTE", f"{item} has no template role in context.documents; write it yourself"))
    return rendered


def plan_context(plan: Plan, manifest: dict[str, Any]) -> None:
    for path, text in render_context(plan, manifest).items():
        if path.is_file():
            plan.act("KEEP", path, "context documents are never overwritten")
        else:
            plan.writes[path] = text_bytes(text)
            plan.act("CREATE", path)


def plan_copies(plan: Plan, manifest: dict[str, Any]) -> None:
    """Copy the skill's project tools and their manuals into the context folder, as copy_tools.py does."""
    docs = docs_folder(plan.root, manifest["context"])
    writes, actions = CT.plan(plan.root, os.path.relpath(docs, plan.root).replace(os.sep, "/"))
    plan.writes.update(writes)
    plan.actions.extend(actions)


def plan_tools(plan: Plan, manifest: dict[str, Any]) -> None:
    """Write the project's tool map from the project's own tools in its tool folder, and from its copies of the
    skill's tools in <docs folder>/scripts, read from the skill so a copy planned in this run is mapped too."""
    context = manifest["context"]
    folder = tool_folder(plan.root, context)
    if folder is None:
        return
    items = {
        V.canonical(path): (path, path.relative_to(plan.root).as_posix()) for path in TM.tool_files(folder)
    } if folder.is_dir() else {}
    documents = context.get("documents") or {}
    value = documents.get("tools") if isinstance(documents, dict) else None
    if not isinstance(value, str) or not value.strip():
        return
    map_path = V.project_path(plan.root, value)
    copies = docs_folder(plan.root, context) / "scripts"
    folders, listed = [folder], {folder: list(items.values())}
    if V.canonical(copies) != V.canonical(folder):
        copied = {rel: (path, rel) for path, rel in TM.folder_items(plan.root, copies)} if copies.is_dir() else {}
        for source, copy in CT.targets().items():
            if copy.startswith("scripts/") and copy.endswith(".py"):
                rel = f"{copies.relative_to(plan.root).as_posix()}/{copy.removeprefix('scripts/')}"
                copied[rel] = (CT.SKILL / source, rel)
        folders.append(copies)
        listed[copies] = list(copied.values())
    maps, problems = TM.build_folders(plan.root, folders, map_path, False, listed)
    if problems:
        plan.conflict(map_path, f"the tool map cannot be built: {problems}")
        return
    for path, text in maps.items():
        data = text_bytes(text)
        original = read_existing(path)
        if original == data:
            plan.act("KEEP", path, "already matches the tool folder")
        else:
            plan.writes[path] = data
            plan.act("CREATE" if original is None else "UPDATE", path, "generated from the tool folder")


def check_manifest(manifest: Any, root: Path) -> dict[str, Any]:
    manifest = V.require_mapping(manifest, "setup manifest")
    if manifest.get("schema_version") != 4:
        raise SetupError("this script reads manifests of schema 4")
    for section in ("project", "paths", "workspace", "providers", "context", "launcher"):
        V.require_mapping(manifest.get(section), section)
    if not isinstance(manifest["context"].get("document_frontmatter", False), bool):
        raise SetupError("context.document_frontmatter must be a boolean")
    command_form(manifest["context"])
    V.git_blocks(manifest)
    project = manifest["project"]
    if V.canonical(project.get("context_root", "")) != V.canonical(root):
        raise SetupError(f"--project-root {root} differs from project.context_root {project.get('context_root')}")
    providers = ("codex",) if V.cli_only(manifest) else ("claude", "codex")
    for provider in providers:
        V.require_mapping(manifest["providers"].get(provider), f"providers.{provider}")
    if V.python_venv(manifest["workspace"]) == V.VENV_ASK:
        raise venv_questions(root, str(project.get("name_prefix") or ""))
    order =[str(item) for item in V.require_list(manifest["workspace"].get("folder_order"), "workspace.folder_order")]
    missing = [item for item in order if V.canonical(item) != V.canonical(root) and not Path(item).is_dir()]
    if missing:
        raise SetupError(f"workspace folders outside the context root must already exist; this script never creates them: {missing}")
    outside = [
        f"{provider}: {item}"
        for provider in providers
        for item in V.require_list(manifest["providers"][provider].get("access_roots"), f"providers.{provider}.access_roots")
        if not any(V.is_within(folder, str(item)) for folder in order)
    ]
    if outside:
        raise SetupError(
            "every folder Claude Code or Codex writes to must also be a workspace folder or inside one; add these "
            f"access roots to workspace.folder_order or remove them: {outside}"
        )
    return manifest


NAME_PREFIX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def with_name_prefix(manifest: Any, root: Path, prefix: str) -> tuple[Path, dict[str, Any] | None]:
    """Put the prefix in front of the project folder's name. Returns the new project root and the manifest with every
    absolute path inside the old root moved to the new one and project.name_prefix set, or None when the manifest
    already says so. Folders outside the project keep their paths, and an existing folder is never renamed."""
    if not NAME_PREFIX.fullmatch(prefix) or prefix.endswith("."):
        raise SetupError(f"--name-prefix {prefix!r} must be letters, digits, '_', '-' or '.', start with a letter or "
                         "digit and not end with '.'")
    project = V.require_mapping(V.require_mapping(manifest, "setup manifest").get("project"), "project")
    declared = project.get("name_prefix", "")
    if declared not in ("", prefix):
        raise SetupError(f"project.name_prefix is {declared!r} and --name-prefix is {prefix!r}; make them the same")
    new_root = root if root.name.startswith(prefix) else root.parent / (prefix + root.name)
    if new_root != root and root.exists():
        raise SetupError(f"{root} already exists, and this script never renames a folder; rename it to {new_root.name} "
                         f"yourself, or pass --project-root {new_root}")

    def moved(value: Any) -> Any:
        if isinstance(value, str) and os.path.isabs(value) and V.is_within(root, value):
            rest = os.path.relpath(value, root)
            result = str(new_root) if rest == "." else os.path.join(str(new_root), rest)
            return result.replace("\\", "/") if "/" in value and "\\" not in value else result
        if isinstance(value, list):
            return [moved(item) for item in value]
        if isinstance(value, dict):
            return {key: moved(item) for key, item in value.items()}
        return value

    updated = moved(manifest)
    updated["project"]["name_prefix"] = prefix
    return new_root, None if updated == manifest else updated


def git_note(manifest: dict[str, Any], clients: list[str] | None) -> str:
    """What the plan says about agents and Git, so nobody has to find out from an empty list."""
    if not V.git_blocks(manifest):
        return ("Git blocks OFF, as the manifest's git_blocks says: agents can commit, push and open pull requests. Setup "
                "removes no deny entry that Claude's settings already have")
    text = ("Git blocks ON: agents may run only Git and gh commands that read. Claude's settings refuse the usual changes, "
            "and the hooks, once installed, refuse every other one")
    bare = [name for name in ("claude", "codex") if name in manifest["providers"] and clients is not None
            and not any(client.startswith(name) for client in clients)]
    if bare:
        text += f". No hook was chosen for {' or '.join(bare)}, so " + (
            "nothing refuses Codex's Git commands" if "codex" in bare else "only the deny entries hold there")
    return text


def build_plan(manifest_path: Path, root: Path, name_prefix: str | None = None, venv: Any = NOT_ASKED) -> Plan:
    """venv is the owner's answer at the terminal, saved in the manifest; NOT_ASKED when nobody was asked."""
    root = Path(os.path.abspath(root))
    data = V.strict_json(manifest_path.read_bytes(), "setup manifest")
    renamed = None
    if name_prefix is not None:
        root, renamed = with_name_prefix(data, root, name_prefix)
    updated = renamed
    changes = [f"project folder {root}, project.name_prefix {name_prefix!r}"] if renamed is not None else []
    if venv is not NOT_ASKED:
        answered = copy.deepcopy(renamed if renamed is not None else data)
        V.require_mapping(answered.get("workspace"), "workspace")["python_venv"] = venv
        if answered != data:
            updated = answered
            changes.append(f"workspace.python_venv {json.dumps(venv)}, the owner's answer")
    manifest = check_manifest(copy.deepcopy(updated) if updated is not None else data, root)
    plan = Plan(root=root, hook_clients=manifest["context"].get("hook_clients"))
    if plan.hook_clients is not None and (not isinstance(plan.hook_clients, list) or
            any(name not in ("claude", "codex-cli", "codex-vscode") for name in plan.hook_clients)):
        raise SetupError("context.hook_clients must list clients from claude, codex-cli and codex-vscode")
    if updated is not None and updated != data:
        plan.writes[manifest_path] = json_bytes(updated)
        plan.act("UPDATE", manifest_path, "; ".join(changes))
    plan.actions.append(("NOTE", git_note(manifest, plan.hook_clients)))
    plan_folders(plan, manifest)
    plan_venv(plan, manifest)
    if not V.cli_only(manifest):
        plan_workspace(plan, manifest)
        plan_claude(plan, manifest)
    plan_codex(plan, manifest)
    plan_launcher(plan, manifest)
    plan_context(plan, manifest)
    plan_copies(plan, manifest)
    plan_tools(plan, manifest)
    plan_skill_links(plan, manifest)
    return plan


def apply_plan(plan: Plan) -> None:
    # The venv comes first: when python -m venv fails, nothing else has been written.
    for folder in plan.venvs:
        create_venv(folder, plan.root)
    for folder in plan.folders:
        folder.mkdir(parents=True, exist_ok=True)
    for path, data in plan.writes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(path.name + ".initializing")
        staged.write_bytes(data)
        os.replace(staged, path)
    for location, target in plan.links:
        V.create_directory_link(location, target)


def initialize(manifest_path: Path, root: Path, apply: bool, out: Callable[[str], None] = print,
               name_prefix: str | None = None, venv: Any = NOT_ASKED,
               confirm: Callable[[], bool] | None = None) -> int:
    """Return 0 when planned or done, 3 when done with only placeholders left to fill, 1 on other validation
    failures or a plan not approved, and 2 on refusal. confirm, when given, is asked after the plan is shown and
    before anything is written."""
    return execute(lambda where=root: build_plan(manifest_path, where, name_prefix, venv), manifest_path, apply, out,
                   confirm)


def repeat_check(report: V.Report, builder: Callable[[Path], Plan], root: Path) -> None:
    """Plan once more after applying and report whether a second run would change anything, in place of the
    validator's not-run setup_idempotence row."""
    try:
        again = builder(root)
    except (OSError, ValueError, KeyError) as exc:
        result = ("failed", f"planning a second run was refused: {type(exc).__name__}: {exc}")
    else:
        changes = [f"{kind} {detail}" for kind, detail in again.actions if kind in ("CREATE", "UPDATE", "MKDIR", "LINK")]
        changes += [f"CONFLICT {item}" for item in again.conflicts]
        result = (("failed", f"a second run would still change: {'; '.join(changes[:5])}") if changes else
                  ("passed", "setup planned again after applying and would change nothing"))
    report.checks[:] = [check for check in report.checks if check.code != "setup_idempotence"]
    report.add(result[0], "setup_idempotence", result[1])


def execute(builder: Callable[..., Plan], manifest_path: Path, apply: bool, out: Callable[[str], None],
            confirm: Callable[[], bool] | None = None) -> int:
    try:
        plan = builder()
    except VenvUndecided as exc:
        for line in exc.lines:
            out(f"QUESTION {line}")
        out(f"REFUSED  {exc}")
        return 2
    except (OSError, ValueError, KeyError) as exc:
        out(f"REFUSED  {type(exc).__name__}: {exc}")
        return 2
    for kind, detail in plan.actions:
        out(f"{kind:8} {detail}")
    for item in plan.conflicts:
        out(f"CONFLICT {item}")
    out(
        f"PLAN create={sum(kind == 'CREATE' for kind, _ in plan.actions)} update={sum(kind == 'UPDATE' for kind, _ in plan.actions)} "
        f"mkdir={len(plan.folders)} link={len(plan.links)} conflicts={len(plan.conflicts)}"
    )
    if plan.conflicts:
        out("REFUSED  nothing was written. Resolve each conflict where it is: change the named file's value to the "
            "manifest's, or the manifest to match the file, then run setup again. Never move or recycle a file to get "
            "past a conflict: setup writes nothing while one is left, so the file would just be gone")
        return 2
    if not apply:
        out("DRY-RUN  nothing was written; rerun with --apply to make these changes")
        return 0
    if confirm is not None and not confirm():
        out("STOPPED  the plan above was not approved; nothing was written")
        return 1
    try:
        apply_plan(plan)
    except (OSError, SetupError) as exc:
        out(f"FAILED   {exc}")
        return 1
    report = V.validate_setup(Path(os.path.abspath(manifest_path)), plan.root, plan.hook_clients)
    repeat_check(report, builder, plan.root)
    for check in report.checks:
        out(f"{check.status.upper():8} {check.code}: {check.detail}")
    out(V.summary_line(report))
    remaining = report.failed_codes - {"context_placeholders"}
    if remaining:
        return 1
    for number, step in enumerate(closing_steps(report, manifest_path, plan.hook_clients), 1):
        out(f"NEXT     {number}. {step}")
    return PLACEHOLDERS_LEFT if "context_placeholders" in report.failed_codes else 0


def closing_steps(report: V.Report, manifest_path: Path, clients=None) -> list[str]:
    """What is still open after setup and who does it, in order: setup writes no hook file and cannot trust the
    project for either harness, because each needs the owner."""
    statuses = {check.code: check.status for check in report.checks}
    try:
        manifest = V.strict_json(manifest_path.read_bytes(), "setup manifest")
        launcher = bool((manifest.get("launcher") or {}).get("enabled"))
    except (OSError, ValueError, AttributeError):
        launcher = False
        manifest = {}
    command = V.hook_command(manifest)
    git_flag = "" if manifest.get("git_blocks", True) else f" {V.GIT_FLAG}"
    if clients is None:
        clients = [name for name in ("claude", "codex-cli", "codex-vscode")
                   if "hooks_" + name.split("-")[0] in statuses]
    harnesses = {name.split("-")[0] for name in clients}
    steps = []
    if statuses.get("context_placeholders") == "failed":
        steps.append("(agent, with the owner's content) replace the listed __PLACEHOLDER__ text, then run "
                     "validate-project-setup.py")
    missing = [harness for harness in ("claude", "codex") if harness in harnesses and statuses.get(f"hooks_{harness}") == "not-run"]
    if missing:
        steps.append("(owner approves, agent runs) install the hook files: " + "; ".join(
            f"{command} --install {harness}{git_flag} --apply" for harness in missing))
    if "codex" in harnesses and "codex_project_trust" in statuses and statuses["codex_project_trust"] != "passed":
        steps.append("(owner) trust the project in Codex, which ignores .codex/config.toml and .codex/hooks.json until then")
    if "codex" in harnesses:
        actions = []
        if "codex-vscode" in clients:
            actions.append("Settings > Hooks or Review hooks in the VS Code extension")
        if "codex-cli" in clients:
            actions.append("/hooks in the CLI")
        steps.append("(owner) allow the project's hooks in " + " and ".join(actions))
    if "claude" in harnesses:
        steps.append("(owner) accept the folder's workspace trust in Claude Code")
    if launcher:
        steps.append("(owner) close the VS Code window and open the project again with its launcher")
    if clients:
        steps.append("(agent) start a new session in each selected client, send a message, let the turn finish "
                     f"and run {command} --clients {' '.join(clients)}")
    return steps


HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run_hidden(command: list[str], extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a child process without a console window or a shell of its own, with extra environment variables, for at
    most two minutes."""
    return subprocess.run(command, env={**os.environ, **extra}, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=HIDDEN, timeout=120)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, help="the setup manifest")
    parser.add_argument("--project-root", type=Path, help="the project's context root; it must equal project.context_root")
    parser.add_argument("--name-prefix", help="text to put in front of the project folder's name, such as Kaizen_; "
                        "setup moves the manifest's paths inside the project to the prefixed folder and saves the manifest")
    parser.add_argument("--apply", action="store_true", help="make the planned changes, then run the validator")
    parser.add_argument("--report", type=Path, help="also save the output to this new file, headed by the command "
                        "line, the interpreter and the exit status")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return V.run_with_report(args.report, lambda: setup_main(args))


def setup_main(args: argparse.Namespace) -> int:
    if sys.version_info < (3, 12):
        print(f"REFUSED  Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    if args.manifest is None or args.project_root is None:
        print("REFUSED  --manifest and --project-root are required")
        return 2
    manifest_path, root = Path(os.path.abspath(args.manifest)), Path(os.path.abspath(args.project_root))
    venv: Any = NOT_ASKED
    if sys.stdin.isatty() and sys.stderr.isatty():
        # Someone is at the terminal: ask the venv questions here. An agent's run gets them as QUESTION lines instead.
        try:
            data = V.strict_json(manifest_path.read_bytes(), "setup manifest")
            undecided = V.python_venv(V.require_mapping(data.get("workspace"), "workspace")) == V.VENV_ASK
        except (OSError, ValueError, AttributeError):
            undecided = False  # planning reports what is wrong with the manifest
        if undecided:
            prefix = args.name_prefix or str((data.get("project") or {}).get("name_prefix") or "")
            try:
                venv = ask_venv(default_venv(root, prefix), terminal_read)
            except EOFError:
                print("STOPPED  the input ended before the venv question was answered; nothing was changed")
                return 1
    for problem in V.machine_problems():
        print(f"WARNING  machine_setup: {problem}. For combined setup run master detection before applying.")
    print("PROJECT ONLY: verify machine and live hooks separately with validate-project-setup.py --clients.")
    if venv is NOT_ASKED:
        return initialize(manifest_path, root, args.apply, name_prefix=args.name_prefix)
    if not args.apply:
        status = initialize(manifest_path, root, False, name_prefix=args.name_prefix, venv=venv)
        print("NOTE     the venv answer is not saved by a dry run; --apply asks again and shows its plan before "
              "writing anything")
        return status
    # The answer was given in this run, so the plan it makes is shown and applied only after a yes.
    return initialize(manifest_path, root, True, name_prefix=args.name_prefix, venv=venv, confirm=approve_plan)


def approve_plan() -> bool:
    """The owner's yes to the plan just printed; the end of input is a no."""
    try:
        while (reply := terminal_read("Apply the plan above? [y/N] ").strip().lower()) not in {"", "y", "yes", "n", "no"}:
            pass
    except EOFError:
        return False
    return reply in {"y", "yes"}


if __name__ == "__main__":
    raise SystemExit(main())
