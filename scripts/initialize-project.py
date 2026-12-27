#!/usr/bin/env python3
"""Create or complete a project's context setup from its setup manifest; it prints a plan unless --apply is given."""

from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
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


def folder_label(entry: dict[str, Any], workspace_dir: Path) -> str:
    """The name of a workspace folder, which ${workspaceFolder:Name} takes: its own or, as VS Code does, its folder's."""
    return str(entry.get("name") or Path(os.path.abspath(workspace_dir / str(entry["path"]))).name)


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
            existing_by_name[folder_label(entry, path.parent).casefold()] = resolved
    for target, name in zip(order, names, strict=True):
        resolved = V.canonical(target)
        entry = existing_by_path.get(resolved)
        if entry is not None:
            if entry.get("name") != name:
                conflicts.append(f"folder {target} is named {entry.get('name')!r}; the manifest names it {name!r}")
            continue
        if existing_by_name.get(name.casefold(), resolved) != resolved:
            conflicts.append(f"folder name {name!r} already belongs to another path, {existing_by_name[name.casefold()]}; give that "
                             "folder another \"name\" in the workspace file first")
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
        # An existing ${workspaceFolder:Name} form, or the venv's folder, is kept when it leads to the venv's interpreter, as
        # the validator accepts.
        folder_paths = V.named_folders((folder_label(entry, path.parent), Path(os.path.abspath(path.parent / str(entry["path"]))))
                                       for entry in folders if isinstance(entry, dict) and "path" in entry)

        def resolves_to(current: Any, wanted: Any) -> bool:
            if not isinstance(current, str) or not isinstance(wanted, str):
                return False
            try:
                return V.interpreter_path(V.named_interpreter(V.expand_workspace_value(current, folder_paths))) == (
                    V.interpreter_path(V.expand_workspace_value(wanted, folder_paths)))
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
    folders = V.named_folders((str(name), Path(os.path.abspath(str(path))))
                              for name, path in zip(contract.get("folder_names", []), contract.get("folder_order", [])))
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
    extra = V.settings_contract(contract.get("settings"), "providers.codex.settings", V.MANAGED_CODEX_SETTINGS) or {}
    for variable in V.CODEX_TEMP_VARIABLES if contract.get("temp_dir") is not None else ():
        name = f"shell_environment_policy.set.{variable}"
        if variable == "TMPDIR" and name in extra:   # the manifest's own, which must be the temp folder only when /tmp is closed
            if contract.get("exclude_slash_tmp") is True and not same_path_value(extra[name], contract["temp_dir"]):
                conflicts.append(f"the manifest's providers.codex.settings gives {name} as {extra[name]!r}, but with exclude_slash_tmp "
                                 f"Codex can write only to its temp_dir, {contract['temp_dir']!r}")
            continue
        merge_value(data, name.split("."), native_path(contract["temp_dir"]), added, conflicts, same_path_value)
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


def check_places(plan: Plan) -> None:
    """A conflict for each planned file or link whose place cannot take it, because a folder is there or a file is where a
    folder above it must be, on disk or in the plan itself, so that a plan never stops halfway through its writes."""
    def place(path: Path) -> Path:   # where it is on disk, also when a folder above it is a link; what it is itself does not count
        return Path(os.path.normcase(os.path.join(os.path.realpath(path.parent), path.name)))
    placed = [*plan.writes, *(location for location, _ in plan.links)]
    folders = {folder for path in map(place, (*plan.folders, *plan.venvs)) for folder in (path, *path.parents)}
    folders.update(folder for path in placed for folder in place(path).parents)
    for folder in plan.venvs:
        above = next((path for path in (folder, *folder.parents) if os.path.lexists(path)), None)
        if above is not None and not above.is_dir():
            plan.conflict(above, "a file is where a folder of the project's venv must be; move it or give another folder")
    for path in placed:
        if place(path) in folders:
            plan.conflict(path, "the plan makes both a folder and a file or link here; give one of them another place")
            continue
        above = next((folder for folder in path.parents if os.path.lexists(folder)), None)
        if path in plan.writes and path.is_dir():
            taken, detail = path, "a folder is where this file must be; move it"
        elif above is not None and not above.is_dir():
            taken, detail = above, "a file is where a folder must be; move it or choose another folder"
        else:
            continue
        if f"{plan.label(taken)}: {detail}" not in plan.conflicts:
            plan.conflict(taken, detail)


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


# A default that only some projects get names its condition as "when": the manifest's answer to it.
CONDITIONS = {"coderabbit_reviews": lambda manifest: V.coderabbit_reviews(manifest)}


def default_calls(kind: str, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """The add calls that write a skill defaults file's entries, each citing its line and first six words. An entry with a
    condition is left out where the manifest does not meet it."""
    tool, path = TREE_TOOLS[kind], DEFAULTS[kind]
    day = datetime.now().astimezone().date().isoformat()
    calls = []
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        match = DEFAULT_LINE.match(line)
        if match is None:
            continue
        text = match["text"]
        meta = json.loads(match["meta"])
        condition = meta.pop("when", None)
        if condition and not CONDITIONS[condition](manifest):
            continue
        call = {"action": "add", **meta, "date": day,
                "source": {"path": path.as_posix(), "line": number, "words": tool.opening(line)}}
        if kind == "definitions":
            call["term"], call["text"] = tool.definition_of(text)
        else:
            call["strength"], call["text"] = meta.get("strength", "MUST"), text
        calls.append(call)
    return calls


def seeded_documents(kind: str, root: Path, docs: Path, manifest: dict[str, Any]) -> dict[Path, str]:
    """A tree tool's documents as its create action and the adds of its skill defaults write them, made in a temporary
    folder so that a dry run writes nothing to the project."""
    tool, lint = TREE_TOOLS[kind], V.TREE_LINTS[kind]
    calls = default_calls(kind, manifest)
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
        seeded.update(seeded_documents(kind, root, docs, manifest))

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
            if source:   # with the sections of its own, as a full router has them; one the agents share comes with the import
                text = "\n".join([text] + [section.rstrip("\n") + "\n" for section in re.findall(r"(?ms)^## .*?(?=^## |\Z)", full_template)
                                          if section[3:].partition("\n")[0] in own_sections])
            text = text.replace("__TREE_ROUTES__", tree_routes)
            text = text.replace("__TASK_ROUTES__\n", task_routes(router, root, docs, form, plan.hook_clients))
            for token, value in values.items():
                text = text.replace(token, value)
            codex_router = next((name for name in routers if Path(name).name.casefold() == "agents.md"),
                                "AGENTS.md" if (root / "AGENTS.md").is_file() else None)   # one that another run wrote counts too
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
    V.coderabbit_reviews(manifest)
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


def our_hooks_problem(harness: str, raw: bytes, root: Path, blocks: bool) -> str | None:
    """What a hook file that runs context_hooks.py, read as its harness reads it, does not do for this project, "" when it does all;
    None when it never runs that script."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(data, dict) or not V.HOOK_CHECKER.mentions_script(data.get("hooks")):
        return None
    if missing := V.HOOK_CHECKER.missing_events(harness, data, root):
        return f"its hooks do not run this project's context_hooks.py at {', '.join(missing)}"
    state = V.HOOK_CHECKER.git_hook(harness, data, root)
    if state == ("on" if blocks else "off"):
        return ""
    does = {"on": "refuse Git changes", "off": "let agents change Git"}.get(state, "do not see every shell command, so they refuse no Git change")
    return f"its hooks {does}, but git_blocks is {json.dumps(blocks)} for this project"


def plan_hooks(plan: Plan, manifest: dict[str, Any], hooked: list[str]) -> None:
    """Plan each hook file that the manifest asks for, as check_hooks.py --install writes it. They come last, because a hook
    whose scripts are not there yet refuses every call. Setup never replaces hooks that are already there."""
    for harness in hooked:
        path = plan.root / V.HOOK_FILES[harness]
        if path.is_dir():
            plan.conflict(path, "a folder is where this file must be; move it")
            continue
        # The manifest can name the same file for the agent's settings, which are planned already and stay in it.
        planned = next((key for key in plan.writes if V.same_path(key, path)), None)
        if planned is not None and os.path.normcase(planned) != os.path.normcase(path):   # each write would put a file in the link's place
            plan.conflict(path, f"a link makes this the same file as {plan.label(planned)}, which setup writes too; name one path for both "
                                "in the manifest, or remove the link")
            continue
        pending, blocks = plan.writes[planned] if planned is not None else None, V.git_blocks(manifest)
        flag = "" if blocks else f" {V.GIT_FLAG}"
        action, _, data, detail = V.HOOK_CHECKER.install_plan(harness, plan.root.resolve(), False, git_changes=not blocks, pending=pending)
        if data is not None:
            plan.writes.pop(planned, None)   # so that it is still written last
            plan.writes[path] = data
            plan.act("CREATE" if action == "CREATE" else "UPDATE", path, f"the {harness} hooks, {detail}")
            continue
        if action == "KEEP":
            plan.act("KEEP", path, detail)
            continue
        problem = our_hooks_problem(harness, path.read_bytes() if pending is None and path.is_file() else pending or b"", plan.root, blocks)
        if problem:
            plan.conflict(path, f"{problem}; compare them with check_hooks.py --print-expected {harness}{flag}, replace them with "
                                f"--install {harness}{flag} --replace --apply, or leave {harness} out of context.hook_clients")
        elif problem is not None:
            plan.act("KEEP", path, "it already runs context_hooks.py at every event; check_hooks.py compares each handler")
        else:
            plan.conflict(path, f"setup cannot add the project's hooks: {detail.rpartition(';')[0]}; put that right, or leave "
                                f"{harness} out of context.hook_clients")


def git_note(manifest: dict[str, Any], hooked: list[str]) -> str:
    """What the plan says about agents and Git, so nobody has to find out from an empty list."""
    if not V.git_blocks(manifest):
        return ("Git blocks OFF, as the manifest's git_blocks says: agents can commit, push and open pull requests. Setup "
                "removes no deny entry that Claude's settings already have")
    text = ("Git blocks ON: agents may run only Git and gh commands that read. Claude's settings refuse the usual changes, "
            "and the hooks, once trusted, refuse every other one")
    bare = [name for name in V.HOOK_FILES if name in manifest["providers"] and name not in hooked]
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
    hooked = V.hook_harnesses(manifest, root)
    if updated is not None and updated != data:
        plan.writes[manifest_path] = json_bytes(updated)
        plan.act("UPDATE", manifest_path, "; ".join(changes))
    plan.actions.append(("NOTE", git_note(manifest, hooked)))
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
    plan_hooks(plan, manifest, hooked)
    return plan


def write_whole(path: Path, data: bytes) -> None:
    """Put a file in its place in one step. It is written under a new name each time, so nothing already there, such as a link
    that leads outside the project, is written to, and what a stopped run left behind is in nobody's way."""
    staged = path.with_name(f"{os.urandom(8).hex()}.initializing")   # short, since the file's own name can be as long as one may be
    handle = open(staged, "xb")   # before the try: a file that is there already is not this call's to delete
    try:
        with handle:
            handle.write(data)
        os.replace(staged, path)
    except OSError:
        staged.unlink(missing_ok=True)
        raise


def apply_plan(plan: Plan) -> None:
    # The venv comes first: when python -m venv fails, nothing else has been written.
    for folder in plan.venvs:
        create_venv(folder, plan.root)
    for folder in plan.folders:
        folder.mkdir(parents=True, exist_ok=True)
    for path, data in plan.writes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        write_whole(path, data)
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
    check_places(plan)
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
    """What is still open after setup and who does it, in order: setup writes the hook files and cannot trust them, or
    the project, for either harness, because that needs the owner."""
    statuses = {check.code: check.status for check in report.checks}
    try:
        manifest = V.strict_json(manifest_path.read_bytes(), "setup manifest")
        launcher = bool((manifest.get("launcher") or {}).get("enabled"))
    except (OSError, ValueError, AttributeError):
        launcher = False
        manifest = {}
    command = V.hook_command(manifest)
    if clients is None:
        clients = [name for name in ("claude", "codex-cli", "codex-vscode")
                   if "hooks_" + name.split("-")[0] in statuses]
    harnesses = {name.split("-")[0] for name in clients}
    steps = []
    if statuses.get("context_placeholders") == "failed":
        steps.append("(agent, with the owner's content) replace the listed __PLACEHOLDER__ text, then run "
                     "validate-project-setup.py")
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


# Self-test fixtures -------------------------------------------------------------------------


ROUTER_COMMAND = re.compile(r"`([^`]+ -X utf8 -I -B [^`]+)`")
# Each line of SETUP_PARSE_COMMANDS through PowerShell's parser; the exit status counts the lines it refuses.
PARSE_POWERSHELL = (
    "$failed = 0; foreach ($line in ($env:SETUP_PARSE_COMMANDS -split [char]10)) { $errors = $null; "
    "[void][System.Management.Automation.Language.Parser]::ParseInput($line, [ref]$null, [ref]$errors); "
    "if ($errors.Count) { $failed++; $line; $errors[0].Message } }; exit $failed"
)
RUN_POWERSHELL = "Invoke-Expression $env:SETUP_RUN_COMMAND; exit $LASTEXITCODE"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run_hidden(command: list[str], extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a self-test child without a console window or a shell of its own, with extra environment variables, for at
    most two minutes."""
    return subprocess.run(command, env={**os.environ, **extra}, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=HIDDEN, timeout=120)


def powershell_program() -> str | None:
    """Windows PowerShell on Windows, or PowerShell 7 where it is installed."""
    return (shutil.which("powershell.exe") if os.name == "nt" else None) or shutil.which("pwsh")


def posix_program() -> str | None:
    """A POSIX sh, such as Git for Windows' or the system's; on Windows never one under the Windows folder, where the
    launchers of WSL live."""
    program = shutil.which("sh")
    windows = os.environ.get("SystemRoot")
    if program and os.name == "nt" and windows and V.lexically_within(windows, program):
        return None
    return program


def substitute(value: Any, replacements: dict[str, str]) -> Any:
    if isinstance(value, str):
        for token, replacement in replacements.items():
            value = value.replace(token, replacement)
        return value
    if isinstance(value, list):
        return [substitute(item, replacements) for item in value]
    if isinstance(value, dict):
        return {key: substitute(item, replacements) for key, item in value.items()}
    return value


FIXTURE_PROFILE = "Fixture Developer PowerShell"


def fixture_manifest(
    base: Path, template: str, hub: int = 0, launcher: bool = False, skill: bool = False, terminal: bool = False,
    venv: Any = None,
) -> tuple[Path, Path]:
    """venv is the manifest's workspace.python_venv; with terminal, a stand-in venv of the fixture's own when None."""
    base.mkdir(parents=True, exist_ok=True)
    root = base / "Fixture_Project"
    source = base / "fixture-source"
    if template.startswith("split-root"):
        source.mkdir(parents=True, exist_ok=True)
    replacements = {
        "__PROJECT_IDENTITY__": "Fixture",
        "__PROJECT_ROOT__": str(root),
        "__CONTEXT_ROOT__": str(root),
        "__SOURCE_ROOT__": str(source),
        "__PROJECT_NAME__": "Fixture_Project",
        "__CONTEXT_NAME__": "Fixture_Project",
        "__SOURCE_NAME__": "fixture-source",
        "__LAUNCHER_FILE__": "open_Fixture_vscode.cmd",
    }
    manifest = substitute(V.strict_json((ASSETS / template).read_bytes(), template), replacements)
    leftover = V.TEMPLATE_PLACEHOLDER.findall(json.dumps(manifest))
    if leftover:
        raise RuntimeError(f"manifest template kept placeholders: {leftover}")
    dependencies = [base / f"dependency-{index}" for index in range(hub)]
    for folder in dependencies:
        folder.mkdir(parents=True, exist_ok=True)
    manifest["project"]["auxiliary_roots"] = [str(folder) for folder in dependencies]
    manifest["workspace"]["folder_order"] += [str(folder) for folder in dependencies]
    manifest["workspace"]["folder_names"] += [folder.name for folder in dependencies]
    for provider in ("claude", "codex"):
        manifest["providers"][provider]["access_roots"] += [str(folder) for folder in dependencies]
    manifest["providers"]["claude"]["settings"] = {"idleCompaction": False}
    manifest["providers"]["codex"]["settings"] = {"personality": "pragmatic", "model_auto_compact_token_limit": 420000}
    if not launcher:
        manifest["paths"]["launcher"] = None
        manifest["launcher"]["enabled"] = False
    # The templates declare a terminal; a sample has one only when its test asks for it.
    manifest["workspace"]["terminal"] = None
    manifest["workspace"]["automatic_python_activation"] = None
    if terminal:
        manifest["workspace"]["terminal"] = {
            "profile_name": FIXTURE_PROFILE,
            "developer_shell": True,
            "environment": {"FIXTURE_PROJECT_ROOT": manifest["workspace"]["terminal_cwd"]},
        }
        if venv is None:
            venv = {"path": str(stand_in_venv(base / "venv")), "create": False}
    manifest["workspace"]["python_venv"] = venv
    if skill:
        target = base / "skills" / "fixture-skill"
        target.mkdir(parents=True, exist_ok=True)
        (target / "SKILL.md").write_text("---\nname: fixture-skill\n---\n", encoding="utf-8", newline="\n")
        manifest["skill_links"] = [{"link": ".claude/skills/fixture-skill", "target": str(target)}]
    path = base / "manifest.json"
    path.write_bytes(json_bytes(manifest))
    return path, root


def stand_in_venv(folder: Path) -> Path:
    """A folder with the pyvenv.cfg and interpreter file that setup and the validator look for, made in no time."""
    interpreter = Path(V.venv_interpreter(str(folder)))
    interpreter.parent.mkdir(parents=True, exist_ok=True)
    interpreter.write_bytes(b"")
    (interpreter.parent / "Activate.ps1").write_bytes(b"")
    (folder / "pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8", newline="\n")
    return folder


def tree_hashes(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for current, directories, files in os.walk(root):
        directories[:] = [name for name in directories if not Path(current, name).is_junction() and not Path(current, name).is_symlink()]
        for name in files:
            path = Path(current, name)
            result[os.path.relpath(path, root)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def fill_placeholders(root: Path) -> None:
    for path in root.rglob("*.md"):
        if ".claude" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        filled = V.TEMPLATE_PLACEHOLDER.sub("filled", text)
        if filled != text:
            path.write_bytes(text_bytes(filled))


def read_text(path: Path) -> str:
    """A missing file reads as empty, so a self-test check fails instead of the whole self-test."""
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def failed_codes(manifest: Path, root: Path) -> set[str]:
    return set(V.validate_setup(manifest, root).failed_codes)


DECISIONS_TRIGGER = (
    "- [context/OWNER_DECISIONS.md](context/OWNER_DECISIONS.md): Open when the owner's intent, authorization or an earlier ruling matters; "
    "it holds the owner's rules as short statements, each with its ID, type, tags, last edited date, origin message and lint."
)
DECISIONS_RULE = "Manage definitions, universal rules, features, blockers, gotchas, debrief entries, vulnerabilities and owner decisions with `context/scripts/<name>.py`, as `context/manuals/<name>.md` shows."
# The rules from universal-defaults.md that every project gets, in its order, as a new project's UNIVERSAL.md holds them.
EVERY_PROJECT_RULES = (
    "The safety rules outrank every other rule.",
    "Ask the owner before every new install of any kind, and install nothing without the owner's yes.",
    "When an action could harm the host machine or its environment, explain the risk to the owner and wait for the owner's decision before acting.",
    "Every removal script or command given to the owner echoes each item just before deleting it, and stops as soon as any key is pressed, not only Ctrl+C.",
    "Current owner instructions control; preserve settled decisions and concurrent work.",
    "Before acting, state the scope.",
    "Do not make uninformed decisions.",
    "Before removing anything, find in the project records why it exists and keep its purpose served; with no record, ask the owner first.",
    "Read and write a project's context only inside that project; other projects stay read only unless the owner asks for edits.",
    "Run no Git command that changes anything, directly or through a script; read-only Git commands are fine. Staging, commits, pushes and publication belong to the owner. Opening a PR is a mutating git command.",
    "LLM settings, hooks, permissions, configuration and PATH changes require exact owner authorization. A request to initialize a project covers installing its hooks.",
    "Start child processes hidden and browsers headless unless the owner asks for a window.",
    "Close every process you started once it is no longer needed.",
    "No subagents unless the owner explicitly asks for them.",
    "Before authorized delegation, define the allowed and forbidden paths, decisions, scope and limits.",
    "After compaction, reopen the project's AGENTS.md or CLAUDE.md, its Resume State and the evidence a summary points to before acting.",
    "Own every problem you find and fix its cause: inside the scope, fix it; outside, propose the fix and make it once approved. Keep working through authorized tasks.",
    "Unless owner explicitly approves duplication with proper attribution, do not duplicate copyrighted code or prose.",
    DECISIONS_RULE,
    "Ask questions directly in chat as numbered complete questions with options and a recommendation.",
    "Don't ask what the owner's answers, the codebase's direction or approved references already settle.",
    "Track work through the project's context routers.",
    "When a router file is stale, say so plainly and update it.",
    "Fix producing generators or source before generated outputs. Preserve exact technical meaning, identifiers, commands, links, numbers and working examples.",
    "Author through file-edit tools.",
    "Write text files as UTF-8 with LF, no BOM and no em dashes; check each changed file for carriage returns.",
    "Resolve roots and harness-state paths from the environment or the setup manifest.",
    "Bound searches and reads, include ignored folders, and report files examined. Reopen truncated or cited evidence before relying on it.",
    "Before reporting a change, run only the checks it can affect and fix failures; run the full suite before a first deployment, and afterward only the tests covering the changed files. Run long checks in the background and act on the result when it arrives. Review a change's meaning after its detectors pass.",
    "When a document passes its line limit, split it by context.",
)


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="project-initializer-fixtures-", dir=work))
    summary = V.Report()
    quiet: Callable[[str], None] = lambda _line: None

    def expect(code: str, condition: bool, detail: str) -> None:
        (summary.pass_ if condition else summary.fail)(code, detail)

    # The validator reads Codex's trust from an empty Codex home of the self-test's own, never the user's.
    saved_home = os.environ.get("CODEX_HOME")
    os.environ["CODEX_HOME"] = str(temporary / "codex-home")
    try:
        base = temporary / "hub"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json", hub=3, launcher=True, skill=True, terminal=True)
        status = initialize(manifest, root, apply=False, out=quiet)
        expect("init_dry_run", status == 0 and not root.exists(), f"dry run exits 0 and writes nothing (exit {status})")
        printed: list[str] = []
        status = initialize(manifest, root, apply=True, out=printed.append)
        codes = failed_codes(manifest, root)
        steps = [line for line in printed if line.startswith("NEXT ")]
        for name in ("AGENTS.md", "CLAUDE.md"):
            def routes(selection):
                return task_routes(root / name, root, root / "context", command_form({}), selection)
            expect("hook_scope_" + name, "--clients claude" in routes(["claude"])
                   and "--clients codex-cli codex-vscode" in routes(["codex-cli", "codex-vscode"])
                   and "check_hooks.py" not in routes([]) and "[Hooks]" in routes([])
                   and "check_hooks.py" in routes(None) and "--clients" not in routes(None),
                   "router respects explicit, empty and omitted client selections")
        check = V.Report()
        for name in ("hooks_claude", "hooks_codex", "codex_project_trust"):
            check.not_run(name, "missing")
        for shell in COMMAND_SHELLS:
            scope_file = temporary / f"scope-{shell}.json"
            scope_file.write_text(json.dumps({"context": {"command_shell": shell}}), encoding="utf-8")
            only = " ".join(closing_steps(check, scope_file, ["claude"]))
            expect("scope_" + shell, "--install" not in only and "--clients claude" in only
                   and "codex" not in only.lower() and (only.count("& '") == 1 if shell == "powershell" else "& '" not in only),
                   "only Claude's own steps and check, in the configured shell")
            expect("no_hooks_" + shell, not closing_steps(check, scope_file, []), "no hooks selected")
        expect(
            "init_closing_list",
            len(steps) == 6 and "--install" not in " ".join(steps) and "trust the project in Codex" in steps[1]
            and "launcher" in steps[4] and "check_hooks.py" in steps[5],
            "apply ends with what is still open and who does it: placeholders, Codex project trust, Codex hook trust, "
            f"Claude Code workspace trust, the launcher and the hook check ({steps})",
        )
        # The hooks come with the project. They are the plan's last writes, after the scripts that they run.
        installed = [V.HOOK_CHECKER.install_plan(harness, root.resolve(), False)[0] for harness in V.HOOK_FILES]
        rows = {check.code for check in V.validate_setup(manifest, root).checks if check.status == "passed"}
        planned = [line.split()[1].rstrip(":") for line in printed if line.startswith("CREATE") and " hooks, " in line]
        fresh, fresh_root = fixture_manifest(temporary / "hook-order", "setup-manifest.template.json")
        order = list(build_plan(fresh, fresh_root).writes)
        expect(
            "init_hooks",
            installed == ["KEEP", "KEEP"] and {"hooks_claude", "hooks_codex", "git_blocks_claude", "git_blocks_codex"} <= rows
            and planned == list(V.HOOK_FILES.values())
            and order[-2:] == [fresh_root / relative for relative in V.HOOK_FILES.values()],
            f"setup plans and writes both hook files as check_hooks.py --install would, after everything else ({installed}, {planned})",
        )

        def hook_plan(name: str, harness: str, data: bytes | None = None, blocks: bool = True) -> tuple[list[str], list[str], bytes]:
            """The actions, the conflicts and the bytes planned for one hook file in a folder that already holds data there."""
            plan = Plan(root=temporary / name)
            path = plan.root / V.HOOK_FILES[harness]
            path.parent.mkdir(parents=True, exist_ok=True)
            if data is not None:
                path.write_bytes(data)
            plan_hooks(plan, {"git_blocks": blocks}, [harness])
            return [kind for kind, _ in plan.actions], plan.conflicts, plan.writes.get(path, b"")

        def stop_hook(command: str) -> bytes:
            return json_bytes({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}})

        def conflict(found: tuple[list[str], list[str], bytes], words: str) -> bool:
            return not found[0] and not found[2] and len(found[1]) == 1 and words in found[1][0]

        def ours(harness: str, name: str, changes: bool = False) -> bytes:   # with a timeout of the owner's own
            return json_bytes(V.HOOK_CHECKER.expected(harness, temporary / name, None, changes)).replace(b'"timeout": 10', b'"timeout": 20')
        part = {harness: json_bytes({"hooks": {"PreToolUse": json.loads(ours(harness, "hook-part"))["hooks"]["PreToolUse"]}}) for harness in V.HOOK_FILES}
        only_bash = json.loads(ours("claude", "hook-bash"))
        only_bash["hooks"]["PreToolUse"][0]["matcher"] = "Bash"
        # Two paths of one file: a link beside the folder that holds the hooks.
        linked = temporary / "hook-linked"
        (linked / ".claude").mkdir(parents=True)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(linked / ".claude"), str(linked / "same"))
        else:
            (linked / "same").symlink_to(linked / ".claude", target_is_directory=True)
        two = Plan(root=linked, writes={linked / "same" / "settings.local.json": b"{}\n"})
        plan_hooks(two, {}, ["claude"])
        settings = hook_plan("hook-settings", "claude", json_bytes({"permissions": {"allow": ["Read"]}}))
        (temporary / "hook-folder" / V.HOOK_FILES["codex"]).mkdir(parents=True)
        off = [hook_plan("hook-off", harness, blocks=False)[2] for harness in V.HOOK_FILES]
        checks = {
            "other settings stay": settings[0] == ["UPDATE"] and set(json.loads(settings[2])) == {"permissions", "hooks"},
            "our earlier hooks stay": all(hook_plan("hook-ours", harness, ours(harness, "hook-ours", off), not off) == (["KEEP"], [], b"")
                                          for harness in V.HOOK_FILES for off in (False, True)),
            "our hooks for another folder": all(conflict(hook_plan("hook-moved", harness, ours(harness, "elsewhere")), "do not run this project's")
                                                for harness in V.HOOK_FILES),
            "our hooks with another Git policy": all(conflict(hook_plan("hook-git", harness, ours(harness, "hook-git", blocks), blocks), words)
                                                     and hook_plan("hook-git", harness, ours(harness, "hook-git", blocks), blocks)[1][0].count(
                                                         f"{harness} {V.GIT_FLAG}") == (0 if blocks else 2)
                                                     for harness in V.HOOK_FILES for blocks, words in (
                                                         (True, "let agents change Git, but git_blocks is true"), (False, "refuse Git changes, but git_blocks is false"))),
            "our hooks for one shell": conflict(hook_plan("hook-bash", "claude", json_bytes(only_bash)), "do not see every shell command"),
            "one file under two paths": two.conflicts == [
                ".claude/settings.local.json: a link makes this the same file as same/settings.local.json, which setup writes too; name one path for "
                "both in the manifest, or remove the link"] and list(two.writes) == [linked / "same" / "settings.local.json"],
            "our hooks at some events only": all(conflict(hook_plan("hook-part", harness, part[harness]), "at SessionStart, UserPromptSubmit, "
                                                          "PostToolUse, Stop, PreCompact, PostCompact, SessionEnd;") for harness in part),
            "our hooks that stop": conflict(hook_plan("hook-stop", "codex", stop_hook("python context/scripts/context_hooks.py")), "at SessionStart"),
            "other hooks": all(conflict(hook_plan("hook-other", harness, stop_hook("echo done")), f"leave {harness} out of")
                               for harness in V.HOOK_FILES),
            "not JSON": conflict(hook_plan("hook-broken", "claude", b"{"), "not valid JSON"),
            "our earlier hooks behind a byte order mark": conflict(hook_plan("hook-mark", "claude", b"\xef\xbb\xbf" + ours("claude", "hook-mark")), "differ"),
            "a folder in its place": conflict(hook_plan("hook-folder", "codex"), "a folder is where"),
            "a space": conflict(hook_plan("hook space", "codex"), "a space") and hook_plan("hook space", "claude")[0] == ["CREATE"],
            "Git blocks off": all(V.GIT_FLAG.encode() in data for data in off) and V.GIT_FLAG.encode() not in settings[2],
        }
        expect("init_hook_files", all(checks.values()),
               f"setup adds hooks to a file that has none, never replaces any, and says why it cannot ({checks})")

        # The manifest can keep Claude's settings in the file that holds its hooks: both are written, also over one that is there.
        merged = []
        for label, there in (("new", None), ("there", {"model": "mine"}), ("again", None)):
            both, both_root = (both, both_root) if label == "again" else fixture_manifest(temporary / f"one-file-{label}", "setup-manifest.template.json")
            target = both_root / V.HOOK_FILES["claude"]
            if label != "again":
                data = json.loads(both.read_text(encoding="utf-8"))
                data["paths"]["claude_settings"] = V.HOOK_FILES["claude"]
                both.write_bytes(json_bytes(data))
            if there is not None:
                target.parent.mkdir(parents=True)
                target.write_bytes(json_bytes(there))
            raw = target.read_bytes() if label == "again" else b""
            lines = []
            ended = initialize(both, both_root, apply=True, out=lines.append)
            written = json.loads(target.read_text(encoding="utf-8"))
            merged.append((ended, {"env", "hooks", "permissions"} <= set(written), written.get("model"), set(V.git_denials()) <= set(written["permissions"]["deny"]),
                           V.HOOK_CHECKER.git_hook("claude", written), not any(line.startswith("FAILED") and "placeholders" not in line for line in lines),
                           label != "again" or raw == target.read_bytes()))
        expect("init_hooks_beside_settings", merged == [(PLACEHOLDERS_LEFT, True, model, True, "on", True, True) for model in (None, "mine", "mine")],
               f"settings planned for the file that holds the hooks stay in it, and a second run changes nothing ({merged})")

        # Going without hooks is a choice that the manifest writes down.
        outcomes = {}
        for label, context, apply in (("claude alone", {"hook_clients": ["claude"]}, True), ("unknown", {"hook_clients": ["cursor"]}, False),
                                      ("docs", {"docs_folder": "docs"}, False), ("docs, none", {"docs_folder": "docs", "hook_clients": []}, False)):
            choice, choice_root = fixture_manifest(temporary / f"hooks-{label.replace(', ', '-').replace(' ', '-')}", "setup-manifest.template.json")
            data = json.loads(choice.read_text(encoding="utf-8"))
            shipped = data["context"]["hook_clients"]
            data["context"].update(context)
            choice.write_bytes(json_bytes(data))
            lines = []
            ended = initialize(choice, choice_root, apply=apply, out=lines.append)
            outcomes[label] = (ended, [(choice_root / relative).is_file() for relative in V.HOOK_FILES.values()],
                               sum(line.startswith("CREATE") and " hooks, " in line for line in lines), " ".join(lines), shipped)
        expect(
            "init_hook_choice",
            outcomes["claude alone"][:3] == (PLACEHOLDERS_LEFT, [True, False], 1)
            and "No hook was chosen for codex" in outcomes["claude alone"][3]
            and outcomes["unknown"][0] == 2 and "must list clients" in outcomes["unknown"][3]
            and outcomes["docs"][0] == 2 and "set context.hook_clients to []" in outcomes["docs"][3]
            and outcomes["docs, none"][::2][:2] == (0, 0)
            and all(value[4] == list(V.HOOK_CLIENTS) for value in outcomes.values()),
            f"the template asks for every client's hooks, and setup leaves out only what the list leaves out "
            f"({ {name: value[:3] for name, value in outcomes.items()} })",
        )
        rows = [line for line in printed if line.split(" ", 1)[0] in ("PASSED", "FAILED", "SKIPPED", "NOT-RUN", "WARNING")]
        standalone = V.validate_setup(manifest, root)
        repeated = [line for line in rows if " setup_idempotence:" in line]
        expect(
            "init_repeat_checked",
            len(rows) == len(standalone.checks) and len(repeated) == 1 and repeated[0].startswith("PASSED"),
            "apply plans a second run itself and reports setup_idempotence as passed, and its validation counts the "
            f"same checks as the validator run alone ({len(rows)} and {len(standalone.checks)}; {repeated})",
        )
        claude_temp = json.loads(read_text(root / ".claude" / "settings.json") or "{}").get("env", {}).get("CLAUDE_CODE_TMPDIR", "")
        expect(
            "init_temp_native",
            claude_temp == os.path.normpath(claude_temp) and claude_temp.endswith(os.path.join("work", "temp")),
            f"the template's temp folder, written with /, reaches Claude's settings in this system's own form ({claude_temp})",
        )
        expect("init_hub_apply", status == PLACEHOLDERS_LEFT and codes == {"context_placeholders"}, f"hub setup leaves only placeholders (exit {status}, failed {sorted(codes)})")
        workspace_file = V.project_path(root, json.loads(manifest.read_text(encoding="utf-8"))["paths"]["workspace"])
        written = json.loads(workspace_file.read_text(encoding="utf-8"))["settings"]
        command = (written.get(V.WINDOWS_PROFILES, {}).get(FIXTURE_PROFILE, {}).get("args") or [""])[-1]
        expect(
            "init_terminal_profile",
            written.get(V.WINDOWS_DEFAULT_PROFILE) == FIXTURE_PROFILE and "Launch-VsDevShell.ps1" in command
            and "Activate.ps1" in command and written.get("files.eol") == "\n",
            "the workspace gets LF files.eol and a default Developer PowerShell profile that activates Python",
        )
        launcher_bytes = (root / "open_Fixture_vscode.cmd").read_bytes() if (root / "open_Fixture_vscode.cmd").is_file() else b""
        templates_enable = all(
            V.strict_json((ASSETS / name).read_bytes(), name)["launcher"]["enabled"] is True
            and V.strict_json((ASSETS / name).read_bytes(), name)["paths"]["launcher"] == "__LAUNCHER_FILE__"
            for name in ("setup-manifest.template.json", "split-root.setup-manifest.template.json")
        )
        expect(
            "init_launcher",
            templates_enable
            and launcher_bytes.count(b'start "') == 1
            and b'start "" "%VSCODE_EXE%" --preserve-env "%WS%"\n' in launcher_bytes
            and b'set "CLAUDE_CODE_TMPDIR=%~dp0work\\temp"\n' in launcher_bytes
            and b'set "WS=%~dp0_workspace\\project.code-workspace"\n' in launcher_bytes
            and b'set "VSCODE_EXE="\n' in launcher_bytes and b"exit /b 1\n" in launcher_bytes
            and b"call " not in launcher_bytes and b"\r" not in launcher_bytes,
            "both manifest templates enable the launcher, and setup renders it with the Claude temp folder, one "
            "Code.exe --preserve-env start that does not wait, and a stop instead of opening the workspace without "
            "the flag when no Code.exe is found, LF only",
        )
        routers = [read_text(root / name) for name in ("AGENTS.md", "CLAUDE.md")]
        routed = [
            re.findall(r"^- \[context/([^\]]+)\]", text.split("## Context Documents\n\n", 1)[-1].split("\n\n", 1)[0], re.M)
            for text in routers
        ]
        expect(
            "init_document_routes",
            all(names == ["DEFINITIONS.md", "UNIVERSAL.md", "FEATURES.md", "BLOCKERS.md", "GOTCHA.md", "DEBRIEF.md", "VULNERABILITIES.md",
                          "OWNER_DECISIONS.md", "TASKS.json"] for names in routed),
            f"both routers open with the context document routes in the owner's order: {routed}",
        )
        first_sections = [re.findall(r"^## (.+)$", text, re.M)[:2] for text in routers]
        expect(
            "init_code_precedence_first",
            all(sections == ["When Documentation and Code Disagree", "Context Documents"] for sections in first_sections)
            and all("follow the conventions used in the existing code" in text
                    and "The owner's rules and requests are not documentation" in text for text in routers),
            f"both routers open with the documentation and code section, then Context Documents: {first_sections}",
        )
        expect(
            "init_tasks_and_hooks",
            (root / "context" / TASKS_FILE).read_bytes() == EMPTY_TASKS.encode("utf-8")
            and all("[Hooks](context/manuals/hooks.md)" in text and "check_hooks.py" in text
                    and "tasks.py" in text for text in routers),
            "setup writes an empty context/TASKS.json, and both routers route it with tasks.py and the hooks manual "
            "with check_hooks.py",
        )
        record = root / "context" / "OWNER_DECISIONS.md"

        def entry_texts(kind: str) -> list[tuple[dict[str, Any], str]]:
            tool = TREE_TOOLS[kind]
            return [(meta, text) for path in sorted((root / "context").glob(f"{tool.KIND}*.md")) if tool.parse_name(path.name) is not None
                    for _, meta, text in tool.entries(tool.read_doc(path))]

        universal = entry_texts("universal")
        universal_text = "\n".join(text for _, text in universal)
        expect(
            "init_decision_record",
            all(DECISIONS_TRIGGER in text for text in routers) and DECISIONS_RULE in universal_text
            and FRONTMATTER.parse(read_text(record)).body == (ASSETS / "decisions.md.template").read_text(encoding="utf-8"),
            "both routers route to context/OWNER_DECISIONS.md, context/UNIVERSAL.md holds the rule that names the tools' manuals and scripts, "
            "and the record opens with the standard and no rules",
        )
        headers = {
            "AGENTS.md": "router", "CLAUDE.md": "router", "GEMINI.md": "router", "PROJECT_BRIEF.md": "project-brief",
            "context/DEFINITIONS.md": "definitions",
            "context/FEATURES.md": "features", "context/BLOCKERS.md": "blockers", "context/GOTCHA.md": "gotcha", "context/DEBRIEF.md": "debrief",
            "context/VULNERABILITIES.md": "vulnerabilities", "context/UNIVERSAL.md": "universal",
            "context/OWNER_DECISIONS.md": "owner-decisions", "context/CHECKPOINT_CLAUDE.md": "checkpoint", "context/CHECKPOINT_CODEX.md": "checkpoint",
            "context/CHECKPOINT_GEMINI.md": "checkpoint",
        }
        expect(
            "init_document_frontmatter",
            all(FRONTMATTER.check(read_text(root / name), kind) for name, kind in headers.items())
            and all(
                V.strict_json((ASSETS / name).read_bytes(), name)["context"]["document_frontmatter"] is True
                for name in ("setup-manifest.template.json", "split-root.setup-manifest.template.json")
            ),
            "both manifests enable frontmatter checking, and generated documents carry their type, description and UTC timestamp",
        )
        defaults_lines = {kind: len(default_calls(kind, {})) for kind in DEFAULTS}
        definitions = entry_texts("definitions")
        cited = {kind: sorted(meta["source"].get("line", 0) for meta, _ in items if meta["source"].get("path")
                              == Path(os.path.realpath(DEFAULTS[kind])).as_posix())
                 for kind, items in (("universal", universal), ("definitions", definitions))}
        expect(
            "init_seeded_documents",
            [text for _, text in universal] == list(EVERY_PROJECT_RULES)
            and all(len(cited[kind]) == len(set(cited[kind])) == defaults_lines[kind] for kind in DEFAULTS)
            and len(universal) == defaults_lines["universal"] and len(definitions) == defaults_lines["definitions"]
            and not V.TEMPLATE_PLACEHOLDER.search(universal_text)
            and not any("## Working Rules" in text or "## Editing and Verification" in text or any(rule in text for rule in EVERY_PROJECT_RULES)
                        for text in routers)
            and (root / "work").is_dir() and (root / "work" / "codex_sessions").is_dir(),
            f"context/UNIVERSAL.md holds the skill's universal rule defaults in order and context/DEFINITIONS.md its definitions, "
            f"each citing its line, with the project's paths filled in, the routers hold no rules, and work/ and work/codex_sessions/ exist: cited {cited}, "
            f"defaults {defaults_lines}",
        )
        made = []
        for kind, tool in TREE_TOOLS.items():
            name = V.main_name(V.TREE_LINTS[kind])
            scratch = temporary / "tool-create" / kind / root.name
            (scratch / "context").mkdir(parents=True)
            reply = tool.run(V.create_call(V.TREE_LINTS[kind]), scratch, scratch / "context")
            stamped = lambda text: [line for line in text.splitlines() if not line.startswith(("last_modified: ", "hash: "))]
            lines: list[str] = []
            clean = V.TREE_LINTS[kind].lint(root, root / "context", out=lines.append) == 0
            command = f'{os.sep}scripts{os.sep}{V.TREE_LINTS[kind].TOOL_FILE}" --project-root "{root}" --docs context`'
            routed = all(f"- [context/{name}](context/{name}): Open " in text and command in text for text in routers)
            # A seeded document is checked by its lint's hashes and the seeded check above; the others match create.
            same = kind in DEFAULTS or stamped(read_text(root / "context" / name)) == stamped(read_text(scratch / "context" / name))
            made.append((name, reply["ok"] and same, clean, routed))
        expect(
            "init_main_documents",
            all(all(item[1:]) for item in made),
            f"setup writes each main document in context/ as its tool writes it, each lints clean, "
            f"and both routers route to them with the tool's command (document, same, clean, routed): {made}",
        )
        copied = root / "context"
        in_folders = sorted(path.relative_to(copied).as_posix() for folder in ("scripts", "manuals")
                            for path in (copied / folder).rglob("*") if path.is_file())
        expect(
            "init_tool_copies",
            all((copied / name).is_file() and (copied / name).read_bytes() == data for name, data in CT.copies().items())
            and in_folders == sorted(CT.copies()),
            f"setup copies the skill's {len(CT.SCRIPTS)} project tools and {len(CT.MANUALS)} manuals into context/scripts/ "
            "and context/manuals/ and writes no other file for them",
        )
        session = temporary / "session.jsonl"
        moment = "2026-11-28T12:00:00.000Z"
        day = datetime.fromisoformat(moment.replace("Z", "+00:00")).astimezone().date().isoformat()
        session.write_text("\n".join(json.dumps(record) for record in (
            {"type": "user", "timestamp": moment, "message": {"role": "user", "content": "Keep the export format stable."}},
            {"type": "assistant", "timestamp": moment, "message": {"content": [{"type": "text", "text": "The export check passed."}]}},
        )) + "\n", encoding="utf-8", newline="\n")
        common = {"action": "add", "path": ".", "priority": "medium", "date": day, "topic": "export", "subtopic": ["format"], "tests": []}
        calls = {
            "features": {**common, "status": "planned", "text": "Exports keep their format.",
                         "source": {"log": session.as_posix(), "line": 1, "words": "Keep the export format stable."}},
            "blockers": {**common, "status": "open", "codebase": [], "text": "The export format has no fixture.",
                         "source": {"log": session.as_posix(), "line": 2, "words": "The export check passed."}},
            "gotcha": {**common, "status": "open", "failure": ["No or Incomplete Verification"], "codebase": [], "text": "A check was claimed without running it.",
                       "source": {"log": session.as_posix(), "line": 2, "words": "The export check passed."}},
            "debrief": {"action": "add", "path": ".", "kind": "constraint", "date": day, "task": None, "topic": "export",
                        "subtopic": ["format"], "codebase": ["CLAUDE.md"], "text": "The export format is fixed by its readers.",
                        "source": {"log": session.as_posix(), "line": 1, "words": "Keep the export format stable."}},
            "vulnerabilities": {**common, "status": "open", "codebase": [], "text": "The export path is built from request text.",
                                "source": {"log": session.as_posix(), "line": 2, "words": "The export check passed."}},
            "universal": {"action": "add", "strength": "MUST", "type": "duty", "tags": ["implementation"], "date": day,
                          "topic": "export", "subtopic": ["format"], "lint": "none",
                          "text": "Exports keep their format in every project.",
                          "source": {"log": session.as_posix(), "line": 1, "words": "Keep the export format stable."}},
            "definitions": {"action": "add", "term": "Export format", "date": day, "topic": "export", "subtopic": ["format"],
                            "text": "The layout of the records an export writes.",
                            "source": {"log": session.as_posix(), "line": 1, "words": "Keep the export format stable."}},
        }
        replies = {kind: tool.run(calls[kind], root, root / "context") for kind, tool in TREE_TOOLS.items()}
        codes = failed_codes(manifest, root)
        expect(
            "init_main_documents_grow",
            all(reply["ok"] for reply in replies.values()) and codes == {"context_placeholders"},
            f"each tool adds an entry to the document setup wrote, and validation still passes apart from placeholders: {replies} {sorted(codes)}",
        )
        tools = root / "support_scripts"
        copied_tools = root / "context" / "scripts"
        map_problems = TM.check(root, [tools, copied_tools], root / "context" / "TOOLS.yaml") if tools.is_dir() else ["no tool folder"]
        copies_map = read_text(root / "context" / "TOOLS" / "context_scripts.yaml")
        expect(
            "init_project_tools",
            tools.is_dir() and not any(tools.rglob("*.py")) and not map_problems
            and "path: context/scripts/tasks.py" in copies_map and "path: context/scripts/owner-decisions.py" in copies_map
            and "  - context/TOOLS/context_scripts.yaml" in read_text(root / "context" / "TOOLS.yaml")
            and all("- [context/TOOLS.yaml](context/TOOLS.yaml): Open before running" in text for text in routers),
            f"setup puts no tools in support_scripts/, and context/TOOLS.yaml maps it and lists context/TOOLS/context_scripts.yaml, "
            f"the map of the copies in context/scripts, both matching the lint ({map_problems}); both routers route to it",
        )
        written = [path for path in root.rglob("*") if path.is_file() and ".claude" + os.sep + "skills" not in str(path)]
        clean = all(b"\r" not in path.read_bytes() and not path.read_bytes().startswith(b"\xef\xbb\xbf") for path in written)
        expect("init_lf_bytes", bool(written) and clean, f"all {len(written)} written files are LF without a BOM")
        fill_placeholders(root)
        codes = failed_codes(manifest, root)
        expect("init_hub_filled", not codes, f"hub setup validates once placeholders are filled (failed {sorted(codes)})")
        brief = root / "PROJECT_BRIEF.md"
        brief_before = read_text(brief)
        bad_description = re.sub(r'^description: .*$', f'description: "{"x" * 1024}"', brief_before, count=1, flags=re.M)
        bad_headers = (FRONTMATTER.parse(brief_before).body, bad_description)
        failures = []
        for bad in bad_headers:
            brief.write_bytes(text_bytes(bad))
            failures.append(failed_codes(manifest, root))
        brief.write_bytes(text_bytes(brief_before))
        expect(
            "init_document_frontmatter_invalid",
            failures == [{"document_frontmatter"}, {"document_frontmatter"}],
            f"setup validation reports only the frontmatter failure for a missing header or a description of 1024 characters: {failures}",
        )
        before = tree_hashes(root)
        plan = build_plan(manifest, root)
        status = initialize(manifest, root, apply=True, out=quiet)
        expect(
            "init_idempotent",
            status == 0 and not plan.writes and not plan.links and not plan.folders and tree_hashes(root) == before,
            "a second run plans no change and leaves every byte as it was",
        )

        outcomes = []
        for label, change in (
            ("retired-index", lambda context: context.update(features_index="FEATURES.md")),
            ("retired-breakouts", lambda context: context.update(feature_documents=[])),
            ("retired-workspace", lambda context: context["documents"].update(workspace_feature=None)),
            ("no-docs-folder", lambda context: context.pop("docs_folder")),
            ("retired-issue-records", lambda context: context.update(issue_records={"context/VULNERABILITIES.md": []})),
        ):
            manifest, root = fixture_manifest(temporary / label, "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            change(data["context"])
            manifest.write_bytes(json_bytes(data))
            outcomes.append((label, initialize(manifest, root, apply=True, out=quiet), root.exists()))
        expect(
            "init_retired_manifest_refused",
            all(status == 2 and not exists for _, status, exists in outcomes),
            f"a manifest of the retired feature or issue record system, or one without docs_folder, is refused before writing: {outcomes}",
        )

        base = temporary / "split"
        manifest, root = fixture_manifest(base, "split-root.setup-manifest.template.json")
        status = initialize(manifest, root, apply=True, out=quiet)
        codes = failed_codes(manifest, root)
        docs = sorted(item.name for item in (root / "context").iterdir()) if (root / "context").is_dir() else []
        loose = sorted(item.name for item in root.glob("*.md") if item.name not in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", "PROJECT_BRIEF.md"))
        expect(
            "init_split_root",
            status == PLACEHOLDERS_LEFT and codes == {"context_placeholders"} and not loose
            and docs == ["BLOCKERS.md", "CHECKPOINT_CLAUDE.md", "CHECKPOINT_CODEX.md", "CHECKPOINT_GEMINI.md", "DEBRIEF.md", "DEFINITIONS.md", "FEATURES.md","GOTCHA.md", "OWNER_DECISIONS.md", "TASKS.json", "TOOLS", "TOOLS.yaml", "UNIVERSAL.md", "VULNERABILITIES.md", "manuals", "scripts"],
            f"setup with separate context and source roots leaves only placeholders and starts context/ with the main documents (failed {sorted(codes)}, docs {docs}, loose {loose})",
        )

        base = temporary / "merge"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        claude_path = root / ".claude" / "settings.json"
        claude_path.parent.mkdir(parents=True)
        claude_path.write_bytes(json_bytes({"model": "fixture-model", "permissions": {"deny": ["Bash(fixture *)"]}}))
        status = initialize(manifest, root, apply=True, out=quiet)
        merged = json.loads(claude_path.read_text(encoding="utf-8"))
        kept = merged.get("model") == "fixture-model" and "Bash(fixture *)" in merged["permissions"]["deny"]
        expect("init_merge_preserves", status == PLACEHOLDERS_LEFT and kept, "Claude keys and denials the manifest does not name are kept in the merge")

        # The Git blocks: on for a manifest that says nothing, said in the plan, and off only when the manifest says so.
        outcomes = {}
        for label, value in (("silent", None), ("off", False), ("wrong", "no")):
            manifest, root = fixture_manifest(temporary / f"git-{label}", "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            shipped = data.pop("git_blocks")
            if value is not None:
                data["git_blocks"] = value
            manifest.write_bytes(json_bytes(data))
            lines: list[str] = []
            status = initialize(manifest, root, apply=True, out=lines.append)
            settings = root / ".claude" / "settings.json"
            denied = json.loads(settings.read_text(encoding="utf-8"))["permissions"].get("deny", []) if settings.is_file() else None
            outcomes[label] = (status, denied, next((line for line in lines if "Git blocks O" in line), ""),
                               next((line for line in lines if "claude_git_denials" in line), "")[:7], shipped)
        expect(
            "init_git_blocks",
            outcomes["silent"][:2] == (PLACEHOLDERS_LEFT, V.git_denials()) and "Git blocks ON" in outcomes["silent"][2]
            and outcomes["silent"][3:] == ("PASSED ", True) and outcomes["off"][:2] == (PLACEHOLDERS_LEFT, [])
            and "Git blocks OFF" in outcomes["off"][2] and outcomes["off"][3] == "SKIPPED" and outcomes["wrong"][:2] == (2, None),
            f"setup installs the Git blocks unless the manifest turns them off, says which in its plan, and refuses "
            f"another value ({[(name, value[0], len(value[1] or []), value[3]) for name, value in outcomes.items()]})",
        )

        outcomes = []
        for label, relative in (("relative-python", "tools"), ("relative-python-other", "other"), ("folder-python", "tools"),
                                ("folder-python-other", "other"), ("bare-python", "")):
            manifest, root = fixture_manifest(temporary / label, "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["workspace"]["python_venv"] = {"path": str(stand_in_venv(root / "tools")), "create": False}
            manifest.write_bytes(json_bytes(data))
            workspace_file = V.project_path(root, data["paths"]["workspace"])
            workspace_file.parent.mkdir(parents=True, exist_ok=True)
            value = "${workspaceFolder:Fixture_Project}/" + relative if relative else "python"
            if label.endswith("other"):
                stand_in_venv(root / relative)
            if label.startswith("relative"):
                value = V.venv_interpreter(value)
            workspace_file.write_bytes(json_bytes({
                "folders": [{"name": "Fixture_Project", "path": ".."}],
                "settings": {"python.defaultInterpreterPath": value},
            }))
            status = initialize(manifest, root, apply=True, out=quiet)
            kept_value = json.loads(workspace_file.read_text(encoding="utf-8"))["settings"]["python.defaultInterpreterPath"]
            outcomes.append((status, kept_value == value))
        expect(
            "init_relative_python",
            outcomes == [(PLACEHOLDERS_LEFT, True), (2, True)] * 2 + [(2, True)],
            f"a ${{workspaceFolder:...}} interpreter, or its venv's folder, that leads to the manifest's is kept, and one that leads "
            f"elsewhere, or names no folder, is refused {outcomes}",
        )

        # The project's venv: asked while undecided, made when the owner says so, and switched in place.
        base = temporary / "venv-ask"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json", venv=V.VENV_ASK)
        printed = []
        status = initialize(manifest, root, apply=True, out=printed.append)
        questions = [line for line in printed if line.startswith("QUESTION ")]
        expect(
            "init_venv_asked",
            status == 2 and not root.exists() and len(questions) == 2 and VENV_EXISTING_QUESTION in questions[0]
            and "Would you like to create a new venv for this project" in questions[1]
            and printed[-1].startswith("REFUSED") and "changes no PATH" in printed[-1],
            f"an undecided venv refuses before writing and prints the two questions for the owner ({printed})",
        )
        # An answer given at the terminal in the --apply run itself: its plan is shown, and a no writes nothing.
        before = manifest.read_bytes()
        printed = []
        asked_at = []
        status = initialize(manifest, root, apply=True, out=printed.append,
                            venv={"path": str(stand_in_venv(base / "answered-venv")), "create": False},
                            confirm=lambda: asked_at.append(len(printed)) or False)
        expect(
            "init_venv_answer_applied_only_after_yes",
            status == 1 and not root.exists() and manifest.read_bytes() == before and asked_at
            and printed[asked_at[0] - 1].startswith("PLAN ") and printed[-1].startswith("STOPPED"),
            f"the plan made with the terminal answer is shown before the yes is asked, and a no writes nothing "
            f"({status}, {asked_at}, {printed[-3:]})",
        )
        saved_devroot = os.environ.get("DEVROOT")
        os.environ["DEVROOT"] = str(temporary / "devroot")
        try:
            default = default_venv(root, "")
            existing = stand_in_venv(temporary / "venv-existing")

            def scripted(replies: list[str]) -> Callable[[str], str]:
                return lambda _prompt: replies.pop(0)

            answers = {
                "existing": ask_venv(default, scripted(["y", str(existing)])),
                "existing-retry": ask_venv(default, scripted(["y", str(temporary), "", str(existing)])),
                "create": ask_venv(default, scripted(["n", "y"])),
                "shared": ask_venv(default, scripted(["", ""])),
            }
            saved_toolkit = V.toolkit_venv
            V.toolkit_venv = lambda: None   # tools run from no venv: no to both is no venv
            try:
                answers["none"] = ask_venv(default, scripted(["", "n"]))
            finally:
                V.toolkit_venv = saved_toolkit
            printed = []
            status = initialize(manifest, root, apply=False, out=printed.append, venv=answers["create"])
        finally:
            if saved_devroot is None:
                os.environ.pop("DEVROOT", None)
            else:
                os.environ["DEVROOT"] = saved_devroot
        wanted_existing = {"path": str(existing), "create": False}
        expect(
            "init_venv_answers",
            default == temporary / "devroot" / "Python" / "venvs" / "fixture_project"
            and answers == {"existing": wanted_existing, "existing-retry": wanted_existing,
                            "create": {"path": str(default), "create": True}, "shared": shared_venv(), "none": None}
            and status == 0 and not root.exists()
            and any(line.startswith("UPDATE") and "the owner's answer" in line for line in printed)
            and any(line.startswith("CREATE") and str(default) in line and "PATH is not changed" in line for line in printed),
            f"the terminal answers give an existing venv, a new one under DEVROOT, the tools' venv shared, or none "
            f"when the tools run from no venv, and the plan saves the "
            f"answer and makes the venv only with --apply ({answers}, {default}, exit {status})",
        )

        # The interpreter in a router command keeps the path it was given, even when it links into a folder a path
        # variable names: written as that base interpreter, the command would run without the venv.
        devtools = temporary / "devtools-form"
        devtools.mkdir()
        form = CommandForm("powershell", {"DEVTOOLS": devtools})
        outside_python = temporary / "outside-venv" / "Scripts" / "python.exe"
        real_realpath, real_executable = os.path.realpath, sys.executable

        def linked_into_devtools(path: Any, *args: Any, **kwargs: Any) -> str:
            if os.path.abspath(path) == str(outside_python):
                return str(devtools / "Python" / "python.exe")
            return real_realpath(path, *args, **kwargs)
        os.path.realpath, sys.executable = linked_into_devtools, str(outside_python)
        try:
            command = tool_command(temporary / "tool.py", form)
            followed = portable(outside_python, form)
        finally:
            os.path.realpath, sys.executable = real_realpath, real_executable
        expect(
            "init_interpreter_path_kept_as_written",
            command.startswith(f'& "{outside_python}" -X utf8') and followed.startswith('"$env:DEVTOOLS'),
            f"the router command runs the venv's own python, not the base one it links to ({command}, {followed})",
        )

        # setup takes the venv's folder when it applies: a file put there after the plan stops it before writing, and
        # the fallback for a Python without ensurepip makes the venv again without --clear, keeping what arrived.
        late = temporary / "venv-late" / "venv"
        late.mkdir(parents=True)
        (late / "late.txt").write_text("keep\n", encoding="utf-8")
        try:
            create_venv(late)
            late_refused = False
        except SetupError:
            late_refused = True
        calls: list[list[str]] = []

        def ensurepip_fails_once(command: list[str], extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
            calls.append(command)
            target = Path(command[-1])
            if len(calls) == 1:
                (target / "arrived.txt").write_text("keep\n", encoding="utf-8")
                return subprocess.CompletedProcess(command, 1, "", "Error: ensurepip failed")
            (target / "pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")

        real_run = globals()["run_hidden"]
        globals()["run_hidden"] = ensurepip_fails_once
        try:
            create_venv(temporary / "venv-late" / "fallback")
        finally:
            globals()["run_hidden"] = real_run
        expect(
            "init_venv_folder_taken_at_apply",
            late_refused and (late / "late.txt").is_file() and len(calls) == 2 and "--clear" not in calls[1]
            and "--without-pip" in calls[1] and (temporary / "venv-late" / "fallback" / "arrived.txt").is_file(),
            f"a folder that gained a file after the plan is refused and kept, and the fallback keeps what arrived "
            f"({late_refused}, {calls})",
        )

        # Two setup runs planned the same new folder: the one that takes it first makes the venv; the other, starting
        # while the first's python -m venv runs, is refused before it writes anything.
        shared_folder = temporary / "venv-race" / "venv"
        second: list[str] = []

        def second_run_meanwhile(command: list[str], extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
            try:
                create_venv(shared_folder, temporary / "venv-race" / "Second")
                second.append("made")
            except SetupError as error:
                second.append(str(error))
            (shared_folder / "pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")

        globals()["run_hidden"] = second_run_meanwhile
        try:
            create_venv(shared_folder, temporary / "venv-race" / "First")
        finally:
            globals()["run_hidden"] = real_run
        expect(
            "init_venv_one_run_takes_the_folder",
            len(second) == 1 and "another setup run has just taken it" in second[0]
            and venv_owner(shared_folder) == V.canonical(temporary / "venv-race" / "First"),
            f"the second run is refused and the venv names the first run's project ({second}, "
            f"{venv_owner(shared_folder)})",
        )
        # Both runs saw the folder empty; the other took it between this run's look and its own claim.
        raced = temporary / "venv-race" / "raced"
        raced.mkdir(parents=True)
        (raced / VENV_OWNER).write_text("the other run's project\n", encoding="utf-8")
        real_iterdir = Path.iterdir
        Path.iterdir = lambda self: iter(()) if self == raced else real_iterdir(self)
        try:
            create_venv(raced, temporary / "venv-race" / "Late")
            raced_result = "made"
        except SetupError as error:
            raced_result = str(error)
        finally:
            Path.iterdir = real_iterdir
        expect(
            "init_venv_claim_is_exclusive",
            "another setup run has just taken it" in raced_result
            and (raced / VENV_OWNER).read_text(encoding="utf-8") == "the other run's project\n",
            f"a run that saw the folder empty but finds it claimed is refused and leaves the claim ({raced_result})",
        )

        base = temporary / "venv-create"
        made = base / "made-venv"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json", terminal=True,
                                          venv={"path": str(made), "create": True})
        status = initialize(manifest, root, apply=True, out=quiet)
        settings = json.loads(V.project_path(root, "_workspace/project.code-workspace").read_text(encoding="utf-8"))["settings"]
        again = build_plan(manifest, root)
        expect(
            "init_venv_created",
            status == PLACEHOLDERS_LEFT and (made / "pyvenv.cfg").is_file() and Path(V.venv_interpreter(str(made))).is_file()
            and settings.get("python.defaultInterpreterPath") == V.venv_interpreter(str(made))
            and settings.get(V.WINDOWS_TERMINAL_ENV, {}).get("PROJECT_PYTHON_VENV") == str(made)
            and not again.venvs and not again.conflicts,
            f"create true makes the venv with python -m venv, points the interpreter and the terminal at it, and a "
            f"second run keeps it (exit {status}, venvs again {again.venvs}, conflicts {again.conflicts})",
        )

        other = stand_in_venv(base / "other-venv")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["workspace"]["python_venv"] = {"path": str(other), "create": False}
        manifest.write_bytes(json_bytes(data))
        printed = []
        refused = initialize(manifest, root, apply=False, out=printed.append)
        conflicts = [line for line in printed if line.startswith("CONFLICT")]
        workspace_file = V.project_path(root, "_workspace/project.code-workspace")
        workspace = json.loads(workspace_file.read_text(encoding="utf-8"))
        workspace["settings"]["python.defaultInterpreterPath"] = V.venv_interpreter(str(other))
        workspace["settings"][V.WINDOWS_TERMINAL_ENV]["PROJECT_PYTHON_VENV"] = str(other)
        workspace_file.write_bytes(json_bytes(workspace))
        resolved = initialize(manifest, root, apply=True, out=quiet)
        expect(
            "init_venv_switched",
            refused == 2 and len(conflicts) == 2 and "Never move or recycle a file" in printed[-1]
            and resolved == PLACEHOLDERS_LEFT and (made / "pyvenv.cfg").is_file(),
            f"switching venvs is refused with one conflict for the interpreter and one for the terminal's venv, and "
            f"setting those two values in the workspace file resolves it ({conflicts}, exit {refused} then {resolved})",
        )

        # A switch to no venv leaves the two values the earlier run wrote, named as warnings, never conflicts.
        data["workspace"]["python_venv"] = None
        manifest.write_bytes(json_bytes(data))
        dropped = build_plan(manifest, root)
        warned = [detail for kind, detail in dropped.actions if kind == "WARNING"]
        expect(
            "init_venv_null_warns_leftovers",
            len(warned) == 2 and "python.defaultInterpreterPath" in warned[0] and "PROJECT_PYTHON_VENV" in warned[1]
            and all("setup leaves it" in item for item in warned)
            and not any(": settings.python.defaultInterpreterPath" in item or "env.windows.PROJECT_PYTHON_VENV is" in item
                        for item in dropped.conflicts),
            f"null names the interpreter and the terminal's venv left from before as warnings, not conflicts ({warned}, "
            f"{dropped.conflicts})",
        )

        # create true never adopts a venv setup did not make for this project, such as another project's or the
        # toolkit's; create false chooses one on purpose.
        foreign = stand_in_venv(base / "foreign-venv")
        data["workspace"]["python_venv"] = {"path": str(foreign), "create": True}
        manifest.write_bytes(json_bytes(data))
        adopting = build_plan(manifest, root)
        data["workspace"]["python_venv"] = {"path": str(foreign), "create": False}
        manifest.write_bytes(json_bytes(data))
        chosen = build_plan(manifest, root)
        expect(
            "init_venv_create_never_adopts",
            any("did not make for this project" in item for item in adopting.conflicts) and not adopting.venvs
            and not any("did not make" in item for item in chosen.conflicts)
            and (made / VENV_OWNER).read_text(encoding="utf-8").strip() == V.canonical(root),
            f"create true refuses a venv made elsewhere, create false keeps it, and setup's own venv names its project "
            f"({adopting.conflicts}, {chosen.conflicts})",
        )

        # A venv the terminal profile cannot activate is refused only when the manifest has that profile.
        bare = stand_in_venv(base / "bare-venv")
        (Path(V.venv_interpreter(str(bare))).parent / "Activate.ps1").unlink()
        data["workspace"]["python_venv"] = {"path": str(bare), "create": False}
        manifest.write_bytes(json_bytes(data))
        profiled = build_plan(manifest, root)
        terminal = data["workspace"].pop("terminal")
        manifest.write_bytes(json_bytes(data))
        plain = build_plan(manifest, root)
        data["workspace"]["terminal"] = terminal
        manifest.write_bytes(json_bytes(data))
        refused = any("without Scripts/Activate.ps1" in item for item in profiled.conflicts)
        expect(
            "init_venv_needs_activation_for_profile",
            refused == (os.name == "nt") and not any("Activate.ps1" in item for item in plain.conflicts),
            f"a Windows terminal profile needs the venv's Activate.ps1; without the profile the interpreter is enough "
            f"({profiled.conflicts}, {plain.conflicts})",
        )

        outcomes = []
        for label, venv_value, legacy in (
            ("venv-missing", {"path": "missing-venv", "create": False}, None),
            ("venv-not-empty", {"path": "full", "create": True}, None),
            ("venv-legacy", None, {"python_interpreter": sys.executable}),
            ("venv-bad", {"path": "x"}, None),
        ):
            base = temporary / label
            manifest, root = fixture_manifest(base, "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if venv_value is not None and "path" in venv_value:
                venv_value["path"] = str(base / venv_value["path"])
            if label == "venv-not-empty":
                (base / "full").mkdir()
                (base / "full" / "keep.txt").write_text("keep\n", encoding="utf-8")
            data["workspace"].pop("python_venv")
            data["workspace"].update(legacy or {"python_venv": venv_value})
            manifest.write_bytes(json_bytes(data))
            printed = []
            status = initialize(manifest, root, apply=True, out=printed.append)
            outcomes.append((label, status, root.exists(), printed[-1][:200]))
        expect(
            "init_venv_refused",
            all(status == 2 and not exists for _, status, exists, _ in outcomes)
            and "replaced by workspace.python_venv" in outcomes[2][3],
            f"a missing venv, a full folder to make one in, the replaced python_interpreter and a malformed value are "
            f"refused before writing: {outcomes}",
        )

        base = temporary / "conflict"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        claude_path = root / ".claude" / "settings.json"
        claude_path.parent.mkdir(parents=True)
        claude_path.write_bytes(json_bytes({"env": {"CLAUDE_CODE_TMPDIR": str(base / "elsewhere")}}))
        before = tree_hashes(root)
        status = initialize(manifest, root, apply=True, out=quiet)
        expect("init_conflict_refused", status == 2 and tree_hashes(root) == before, f"a conflicting temp folder is refused with nothing written (exit {status})")

        manifest, root = fixture_manifest(temporary / "taken", "setup-manifest.template.json")
        (root / "CLAUDE.md").mkdir(parents=True)
        before, said = tree_hashes(root), []
        status = initialize(manifest, root, apply=True, out=said.append)
        expect(
            "init_place_taken",
            status == 2 and tree_hashes(root) == before and any(line.startswith("CONFLICT CLAUDE.md: a folder is where") for line in said),
            f"a folder where a router must be is refused with nothing written (exit {status})",
        )

        outcomes = []
        for label, folders, workspace in (
                ("same", ["work", "CLAUDE.md"], None), ("below", ["work", "CLAUDE.md/notes"], None),
                ("file-below", ["work"], "CLAUDE.md/project.code-workspace"), ("linked", ["work", "linked/tasks.py"], None),
                ("linked-file", ["work", "context/scripts/project.code-workspace"], "linked/project.code-workspace"),
                ("linked-below", ["work"], "linked/tasks.py/project.code-workspace")):
            manifest, root = fixture_manifest(temporary / f"clash-{label}", "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["required_folders"] = folders
            if label.startswith("linked"):   # another path of the folder that the tools are copied to
                (root / "context" / "scripts").mkdir(parents=True)
                if os.name == "nt":
                    import _winapi
                    _winapi.CreateJunction(str(root / "context" / "scripts"), str(root / "linked"))
                else:
                    (root / "linked").symlink_to(root / "context" / "scripts", target_is_directory=True)
            if workspace:
                data["paths"]["workspace"] = workspace
            manifest.write_bytes(json_bytes(data))
            said = []
            status = initialize(manifest, root, apply=True, out=said.append)
            both = [line.split(":")[0] for line in said if ": the plan makes both" in line]
            outcomes.append((status, sorted(path.name for path in root.rglob("*")) if root.exists() else [], both))
        expect("init_plan_clash", outcomes == [(2, [], ["CONFLICT CLAUDE.md"])] * 3 + [
                   (2, ["context", "linked", "scripts"], ["CONFLICT " + name]) for name in (
                       "context/scripts/tasks.py", "linked/project.code-workspace", "context/scripts/tasks.py")],
               f"a manifest that wants a folder where setup writes a file, or a folder or file below that file, also by another path of its "
               f"folder, is refused with nothing written {outcomes}")

        # What stands under a temporary name can be a link that leads outside; a hard link shows it without Windows rights.
        manifest, root = fixture_manifest(temporary / "planted", "setup-manifest.template.json")
        mine, planted = temporary / "planted" / "mine.txt", root / "CLAUDE.md.initializing"
        mine.write_bytes(b"mine")
        root.mkdir(exist_ok=True)
        try:
            os.link(mine, planted)
        except OSError as error:   # a file system without hard links: a plain file waits there instead
            planted.write_bytes(b"mine")
            print(f"SKIPPED  init_never_through_a_link, as a link: {error}")
        status = initialize(manifest, root, apply=True, out=quiet)
        expect("init_never_through_a_link", status == PLACEHOLDERS_LEFT and mine.read_bytes() == b"mine"
               and (root / "CLAUDE.md").is_file() and list(root.rglob("*.initializing")) == [planted],
               f"a file that stands under a temporary name is never written to, and none is left behind (exit {status})")
        theirs, draw, kept = root / ("0" * 16 + ".initializing"), os.urandom, False
        theirs.write_bytes(b"theirs")
        os.urandom = bytes
        try:
            write_whole(root / "taken.md", b"new")
        except FileExistsError:
            kept = theirs.read_bytes() == b"theirs" and not (root / "taken.md").exists()
        finally:
            os.urandom = draw
        expect("init_taken_name_kept", kept, "a file that already has the name drawn for a write stays as it is")

        # Off Windows, TMPDIR is set beside TEMP and TMP. A manifest's own TMPDIR stays unless Codex cannot write to /tmp.
        outcomes, variables = [], V.CODEX_TEMP_VARIABLES
        V.CODEX_TEMP_VARIABLES = ("TEMP", "TMP", "TMPDIR")
        try:
            for closed, own in ((False, None), (True, None), (False, "build-tmp"), (None, "build-tmp"), (True, "build-tmp"),
                                (True, "work/../tmp")):
                folder = temporary / "tmpdir"
                contract = {"temp_dir": str(folder / "tmp"), "settings": None if own is None else {
                    "shell_environment_policy.set.TMPDIR": str(folder / own)}, **({} if closed is None else {"exclude_slash_tmp": closed})}
                plan = Plan(root=folder)
                plan_codex(plan, {"paths": {"codex_config": ".codex/config.toml"}, "providers": {"codex": contract}})
                made = tomllib.loads(next(iter(plan.writes.values()), b"").decode("utf-8"))
                given = made.get("shell_environment_policy", {}).get("set", {}).get("TMPDIR", "")
                outcomes.append((V.canonical(given) == V.canonical(folder / (own or "tmp")) if given else False, len(plan.conflicts)))
        finally:
            V.CODEX_TEMP_VARIABLES = variables
        expect("init_own_tmpdir", outcomes == [(True, 0)] * 4 + [(False, 1), (True, 0)],
               f"Codex's TMPDIR is the temp folder unless the manifest gives its own, which is refused only where /tmp is closed {outcomes}")

        base = temporary / "toml-comments"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        codex_path = root / ".codex" / "config.toml"
        codex_path.parent.mkdir(parents=True)
        codex_path.write_bytes(b"# reviewed by hand\n[sandbox_workspace_write]\nexclude_tmpdir_env_var = true\n")
        before = tree_hashes(root)
        status = initialize(manifest, root, apply=True, out=quiet)
        expect("init_toml_comments_refused", status == 2 and tree_hashes(root) == before, f"a commented Codex file that needs keys is refused (exit {status})")

        base = temporary / "name-prefix"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        prefixed = base / f"Kaizen_{root.name}"
        original = manifest.read_bytes()
        dry = initialize(manifest, root, apply=False, out=quiet, name_prefix="Kaizen_")
        dry_ok = dry == 0 and not prefixed.exists() and not root.exists() and manifest.read_bytes() == original
        status = initialize(manifest, root, apply=True, out=quiet, name_prefix="Kaizen_")
        saved = json.loads(manifest.read_text(encoding="utf-8"))
        codes = failed_codes(manifest, prefixed)
        applied = (status == PLACEHOLDERS_LEFT and prefixed.is_dir() and not root.exists() and saved["project"]["name_prefix"] == "Kaizen_"
                   and saved["project"]["context_root"] == str(prefixed) and saved["workspace"]["folder_order"][0] == str(prefixed)
                   and codes == {"context_placeholders"})
        before, saved_bytes = tree_hashes(prefixed), manifest.read_bytes()
        again = initialize(manifest, prefixed, apply=True, out=quiet, name_prefix="Kaizen_")
        repeat = again == PLACEHOLDERS_LEFT and tree_hashes(prefixed) == before and manifest.read_bytes() == saved_bytes
        # A title or launcher that repeats the prefix is a warning that gives the name to use.
        warned = []
        for title, name in ((saved["workspace"]["window_title"], saved["paths"]["launcher"]),
                            ("Kaizen_Fixture_Project${separator}${appName}", "open_Kaizen_Fixture_Project_vscode.cmd")):
            other = copy.deepcopy(saved)
            other["workspace"]["window_title"], other["paths"]["launcher"] = title, name
            (base / "repeats-prefix.json").write_bytes(json_bytes(other))
            warned.append([check.detail for check in V.validate_setup(base / "repeats-prefix.json", prefixed).checks
                           if check.code == "project_prefix_shown"])
        expect(
            "init_prefix_not_shown",
            warned[0] == [] and len(warned[1]) == 1 and "use 'Fixture_Project'" in warned[1][0],
            f"a window title or launcher that repeats the project folder's prefix is a warning ({warned})",
        )
        refusals = []
        manifest, root = fixture_manifest(temporary / "name-prefix-existing", "setup-manifest.template.json")
        root.mkdir(parents=True)
        refusals.append(initialize(manifest, root, apply=True, out=quiet, name_prefix="Kaizen_") == 2
                        and not (root.parent / f"Kaizen_{root.name}").exists())
        manifest, root = fixture_manifest(temporary / "name-prefix-other", "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["project"]["name_prefix"] = "KaizenOld_"
        manifest.write_bytes(json_bytes(data))
        refusals.append(initialize(manifest, root, apply=True, out=quiet, name_prefix="Kaizen_") == 2 and not root.exists())
        refusals.append(initialize(manifest, root, apply=True, out=quiet, name_prefix="bad/prefix") == 2 and not root.exists())
        expect(
            "init_name_prefix",
            dry_ok and applied and repeat and all(refusals),
            "--name-prefix Kaizen_ plans the prefixed folder without writing, then creates it, saves the manifest with "
            f"its paths moved and validates apart from placeholders; a second run changes nothing; an existing unprefixed "
            f"folder, a different declared prefix and a prefix with a slash are refused (dry {dry_ok}, applied {applied}, "
            f"failed {sorted(codes)}, repeat {repeat}, refusals {refusals})",
        )

        base = temporary / "outside-root"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        stray = base / "not-a-workspace-folder"
        stray.mkdir()
        data["providers"]["claude"]["access_roots"].append(str(stray))
        manifest.write_bytes(json_bytes(data))
        status = initialize(manifest, root, apply=True, out=quiet)
        expect("init_claude_root_refused", status == 2 and not root.exists(), f"a Claude root outside the workspace is refused before writing (exit {status})")

        base = temporary / "outside-codex-root"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        stray = base / "not-a-workspace-folder"
        stray.mkdir()
        data["providers"]["codex"]["access_roots"].append(str(stray))
        manifest.write_bytes(json_bytes(data))
        status = initialize(manifest, root, apply=True, out=quiet)
        expect("init_codex_root_refused", status == 2 and not root.exists(), f"a Codex root outside the workspace is refused before writing (exit {status})")

        base = temporary / "command-shell"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["context"]["command_shell"] = "cmd"
        manifest.write_bytes(json_bytes(data))
        status = initialize(manifest, root, apply=True, out=quiet)
        expect("init_command_shell_refused", status == 2 and not root.exists(), f"a command shell other than powershell or posix is refused before writing (exit {status})")

        # A skill source links each of its skills into both harness folders, less the excluded ones, and the workspace
        # excludes each link from search. An unknown included skill and a link outside both skill folders are refused.
        base = temporary / "skill-sources"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        skills = base / "skills"
        for name in ("alpha", "beta"):
            (skills / name).mkdir(parents=True)
            (skills / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8", newline="\n")
        (skills / "notes").mkdir()
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["skill_sources"] = [{"root": str(skills), "exclude": ["beta"]}]
        manifest.write_bytes(json_bytes(data))
        status = initialize(manifest, root, apply=True, out=quiet)
        codes = failed_codes(manifest, root)
        links = [root / ".claude" / "skills" / "alpha", root / ".agents" / "skills" / "alpha"]
        linked = all(os.path.lexists(link) and V.canonical(link) == V.canonical(skills / "alpha") for link in links)
        left_out = not any(os.path.lexists(root / folder / "skills" / name) for folder in (".claude", ".agents") for name in ("beta", "notes"))
        workspace_file = V.project_path(root, json.loads(manifest.read_text(encoding="utf-8"))["paths"]["workspace"])
        excluded = json.loads(read_text(workspace_file) or "{}").get("settings", {}).get("search.exclude", {})
        excludes = all(excluded.get(link) is True for link in (".claude/skills/alpha", ".agents/skills/alpha"))
        refusals = []
        for name, change in (
            ("unknown-include", {"skill_sources": [{"root": str(skills), "include": ["gamma"]}]}),
            ("wrong-folder", {"skill_links": [{"link": ".codex/skills/alpha", "target": str(skills / "alpha")}]}),
        ):
            other, other_root = fixture_manifest(temporary / f"skill-sources-{name}", "setup-manifest.template.json")
            data = json.loads(other.read_text(encoding="utf-8"))
            data.update(change)
            other.write_bytes(json_bytes(data))
            refusals.append(initialize(other, other_root, apply=True, out=quiet) == 2 and not other_root.exists())
        expect(
            "init_skill_sources",
            status == PLACEHOLDERS_LEFT and codes == {"context_placeholders"} and linked and left_out and excludes and all(refusals),
            "a skill source links alpha into .claude/skills and .agents/skills, leaves out the excluded skill and a folder "
            "without SKILL.md, and excludes both links from search; an unknown included skill and a link in .codex/skills "
            f"are refused before writing (exit {status}, failed {sorted(codes)}, linked {linked}, left out {left_out}, "
            f"excluded {excludes}, refusals {refusals})",
        )

        # The workspace file's folder comes from paths.workspace: a workspace file in the project folder leaves no
        # empty _workspace behind.
        base = temporary / "workspace-in-root"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["paths"]["workspace"] = "Fixture.code-workspace"
        manifest.write_bytes(json_bytes(data))
        status = initialize(manifest, root, apply=True, out=quiet)
        codes = failed_codes(manifest, root)
        expect(
            "init_workspace_folder",
            status == PLACEHOLDERS_LEFT and (root / "Fixture.code-workspace").is_file() and not (root / "_workspace").exists()
            and codes == {"context_placeholders"},
            f"a workspace file in the project folder makes no _workspace folder (exit {status}, _workspace "
            f"{(root / '_workspace').exists()}, failed {sorted(codes)})",
        )

        # A manifest that gives the brief's sections and each harness's first objective leaves no placeholder, so a
        # fresh setup ends with nothing failed and exit 0; bad values are refused before writing.
        filled_brief = {"purpose": "Plan the fixture's exports.", "boundaries": "Only the fixture folder changes.",
                        "publication": "Nothing is published."}
        filled_objectives = {"AGENTS.md": "Draft the export plan.", "CLAUDE.md": "Review the export plan.",
                             "GEMINI.md": "Test the export plan."}
        base = temporary / "brief-filled"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["context"]["brief"], data["context"]["objectives"] = filled_brief, filled_objectives
        manifest.write_bytes(json_bytes(data))
        status = initialize(manifest, root, apply=True, out=quiet)
        codes = failed_codes(manifest, root)
        claude_checkpoint = read_text(root / "context" / "CHECKPOINT_CLAUDE.md")
        written_ok = (
            "Plan the fixture's exports." in read_text(root / "PROJECT_BRIEF.md")
            and "- Review the export plan." in read_text(root / "CLAUDE.md")
            and "- Draft the export plan." in read_text(root / "AGENTS.md")
            and "Current objective: Review the export plan." in claude_checkpoint
            and "Initial checkpoint, setup only" in claude_checkpoint
        )
        refusals = []
        for name, change in (
            ("objective-two-lines", {"objectives": {"CLAUDE.md": "one\ntwo"}}),
            ("objective-not-router", {"objectives": {"OTHER.md": "Plan."}}),
            ("import-not-router", {"router_imports": {"GEMINI.md": "OTHER.md"}}),
            ("brief-placeholder", {"brief": {"purpose": "__PURPOSE_AND_NON_GOALS__"}}),
            ("brief-unknown", {"brief": {"audience": "Owners."}}),
        ):
            other, other_root = fixture_manifest(temporary / f"brief-{name}", "setup-manifest.template.json")
            data = json.loads(other.read_text(encoding="utf-8"))
            data["context"].update(change)
            other.write_bytes(json_bytes(data))
            refusals.append(initialize(other, other_root, apply=True, out=quiet) == 2 and not other_root.exists())
        expect(
            "init_brief_and_objectives",
            status == 0 and not codes and written_ok and all(refusals),
            "context.brief and context.objectives fill the brief, the routers and a first checkpoint that says setup "
            "only, so setup ends with nothing failed and exit 0; an objective of two lines or for a router that does not "
            "exist, an import of a router that does not exist, a placeholder and an unknown brief key are refused "
            f"(exit {status}, failed {sorted(codes)}, written {written_ok}, refusals {refusals})",
        )

        # Shared: GEMINI.md imports AGENTS.md once and adds Gemini's own sections, with nothing said twice.
        gemini, shared_from = read_text(root / "GEMINI.md"), root / "AGENTS.md"
        sections = [name for name, _ in V.router_sections(gemini)]
        expect(
            "init_gemini_shares",
            V.imported_files(gemini, root / "GEMINI.md") == [V.canonical(shared_from)] and "\n@./AGENTS.md\n" in gemini
            and sections == ["Sections for Gemini", *V.OWN_SECTIONS]
            and "Its Current Objectives and Resume State belong to Codex; Gemini uses the ones below instead." in gemini
            and "- Test the export plan." in gemini and "(context/CHECKPOINT_GEMINI.md)" in gemini
            and "Current objective: Test the export plan." in read_text(root / "context" / "CHECKPOINT_GEMINI.md")
            and not V.imported_files(read_text(shared_from), shared_from)
            and "identical in AGENTS.md and CLAUDE.md;" in read_text(shared_from),
            f"GEMINI.md imports AGENTS.md once and adds its own sections and checkpoint (sections {sections})",
        )

        # Objectives can be shared when all routers have the same one, and GEMINI.md then leaves them out. A shared Resume
        # State or different objectives cannot be, and setup says so before it writes anything.
        same, kept = dict.fromkeys(filled_objectives, "Test the export plan."), []
        for count, (own, given) in enumerate(((["Resume State"], same), (["Resume State"], filled_objectives),
                                              (["Current Objectives"], filled_objectives), ([], same),
                                              (["Resume State", "Context Documents", "Project Brief", "Document Triggers"], same))):
            base = temporary / f"routers-share-{count}"
            manifest, root = fixture_manifest(base, "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["context"].update({"brief": filled_brief, "objectives": given})
            data["context"]["router_parity"]["harness_sections"] = own
            manifest.write_bytes(json_bytes(data))
            said: list[str] = []
            status = initialize(manifest, root, apply=True, out=said.append)
            written = (root / "GEMINI.md").is_file()
            codes = failed_codes(manifest, root) if written else []
            kept.append((status, [name for name, _ in V.router_sections(read_text(root / "GEMINI.md"))] if written else [],
                         [name for name in ("Resume State", "Current Objectives") if f"leaves out {name}" in " ".join(said)]))
        gemini = read_text(root / "GEMINI.md")
        expect(
            "init_gemini_own_sections",
            kept == [(0, ["Sections for Gemini", "Resume State"], []), (2, [], ["Current Objectives"]), (2, [], ["Resume State"]),
                     (2, [], ["Resume State"]),
                     (0, ["Sections for Gemini", "Context Documents", "Project Brief", "Document Triggers", "Resume State"], [])]
            and not codes and not V.unresolved_placeholders(gemini) and "](context/TASKS.json)" in gemini and "\n\n\n" not in gemini
            and gemini.endswith("only Gemini updates it.\n"),
            f"GEMINI.md has only the sections that harness_sections names, each as a full router has it, and sections that cannot be "
            f"shared are refused ({kept}, failed {sorted(codes)})",
        )

        # Separate: with no import and no shared sections declared, each agent gets a full router that may differ.
        base = temporary / "routers-separate"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["context"].update({"brief": filled_brief, "objectives": filled_objectives, "router_imports": {}, "router_parity": None})
        manifest.write_bytes(json_bytes(data))
        status = initialize(manifest, root, apply=True, out=quiet)
        texts = {name: read_text(root / name) for name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md")}
        same_headings = len({tuple(name for name, _ in V.router_sections(text)) for text in texts.values()}) == 1
        router = root / "GEMINI.md"
        router.write_text(texts["GEMINI.md"].replace("## Project Brief", "## Gemini Rules\n\n- Only Gemini reads this.\n\n## Project Brief"),
                          encoding="utf-8", newline="\n")
        codes = failed_codes(manifest, root)
        expect(
            "init_routers_separate",
            status == 0 and not codes and same_headings and not V.imported_files(texts["GEMINI.md"], router)
            and all("can differ from" in text for text in texts.values())
            and [name for name, text in texts.items() if "Antigravity also loads `AGENTS.md`" in text] == ["GEMINI.md"],
            "with router_imports empty and router_parity null each agent gets a full router, and one that then differs "
            f"still validates (exit {status}, failed {sorted(codes)}, same headings at first {same_headings})",
        )

        # A portable VS Code that is not on PATH: launcher.code_exe goes into the launcher as given; a path that is not
        # Code.exe is refused before writing.
        outcomes = []
        for name, value in (("named", "%FIXTURE_TOOLS%\\VSCode\\Code.exe"), ("wrong", "C:\\Tools\\notepad.exe")):
            base = temporary / f"launcher-code-exe-{name}"
            manifest, root = fixture_manifest(base, "setup-manifest.template.json", launcher=True)
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["launcher"]["code_exe"] = value
            manifest.write_bytes(json_bytes(data))
            status = initialize(manifest, root, apply=True, out=quiet)
            launcher = root / "open_Fixture_vscode.cmd"
            outcomes.append((status, launcher.read_bytes() if launcher.is_file() else None, root.exists()))
        named, wrong = outcomes
        expect(
            "init_launcher_code_exe",
            named[0] == PLACEHOLDERS_LEFT and named[1] is not None and b'set "VSCODE_EXE=%FIXTURE_TOOLS%\\VSCode\\Code.exe"\n' in named[1]
            and wrong[0] == 2 and not wrong[2],
            "launcher.code_exe is written into the launcher as given, and a path that is not Code.exe is refused "
            f"before writing (exits {named[0]} and {wrong[0]})",
        )

        # Path variables, once for each shell: an unset one is refused, and a set one names the scripts and the project
        # root in that shell's form.
        sep = os.sep
        expected = {
            "powershell": (f'`& "{sys.executable}" -X utf8 -I -B "$env:SETUP_FIXTURE_HOME{sep}Fixture_Project{sep}context'
                           f'{sep}scripts{sep}features.py" --project-root "$env:SETUP_FIXTURE_HOME{sep}Fixture_Project" '
                           "--docs context`"),
            "posix": (f'`"{Path(sys.executable).as_posix()}" -X utf8 -I -B "$SETUP_FIXTURE_HOME/Fixture_Project/context/'
                      'scripts/features.py" --project-root "$SETUP_FIXTURE_HOME/Fixture_Project" --docs context`'),
        }
        homes: dict[str, Path] = {}
        written: dict[str, tuple[Any, int, list[str]]] = {}
        saved = {name: os.environ.get(name) for name in ("SETUP_FIXTURE_TOP", "SETUP_FIXTURE_HOME", "SETUP_FIXTURE_UNSET")}
        try:
            for shell in COMMAND_SHELLS:
                base = homes[shell] = temporary / f"path-variables-{shell}"
                manifest, root = fixture_manifest(base, "setup-manifest.template.json")
                data = json.loads(manifest.read_text(encoding="utf-8"))
                data["context"]["command_shell"] = shell
                os.environ.pop("SETUP_FIXTURE_UNSET", None)
                data["context"]["path_variables"] = ["SETUP_FIXTURE_UNSET"]
                manifest.write_bytes(json_bytes(data))
                unset = initialize(manifest, root, apply=True, out=quiet), root.exists()
                os.environ.update({"SETUP_FIXTURE_TOP": str(temporary), "SETUP_FIXTURE_HOME": str(base)})
                data["context"]["path_variables"] = ["SETUP_FIXTURE_TOP", "SETUP_FIXTURE_HOME"]
                manifest.write_bytes(json_bytes(data))
                status = initialize(manifest, root, apply=True, out=quiet)
                written[shell] = (unset, status, [read_text(root / name) if (root / name).is_file() else "" for name in ("AGENTS.md", "CLAUDE.md")])
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        for shell in COMMAND_SHELLS:
            unset, status, routers = written[shell]
            expect(
                f"init_path_variables_{shell}",
                unset == (2, False) and status == PLACEHOLDERS_LEFT and all(expected[shell] in text for text in routers),
                f"an unset path variable is refused before writing, and in {shell} form the longest folder a set one "
                f"holds names the scripts and the project root in both routers' commands (unset {unset}, exit {status})",
            )

        # Each shell reads every command the routers give: its parser accepts all nine, and the task list's command,
        # run with --schema, finds the interpreter and the script through the variables.
        commands = {shell: sorted({line for text in written[shell][2] for line in ROUTER_COMMAND.findall(text)})
                    for shell in COMMAND_SHELLS}
        variables = {shell: {"SETUP_FIXTURE_TOP": str(temporary), "SETUP_FIXTURE_HOME": str(homes[shell])} for shell in COMMAND_SHELLS}
        for shell, program in (("powershell", powershell_program()), ("posix", posix_program())):
            if program is None:
                summary.skip(f"init_commands_{shell}", f"no {shell} shell to check the commands with on this system")
                continue
            if shell == "powershell":
                parsed = run_hidden([program, "-NoProfile", "-NonInteractive", "-Command", PARSE_POWERSHELL],
                                    {"SETUP_PARSE_COMMANDS": "\n".join(commands[shell])})
                bad = parsed.stdout.strip() if parsed.returncode else ""
            else:
                bad = "; ".join(c for c in commands[shell] if run_hidden([program, "-n", "-c", c], {}).returncode)
            task_command = next((c for c in commands[shell] if f"scripts{'/' if shell == 'posix' else sep}tasks.py" in c), "")
            ran = run_hidden(
                [program, "-NoProfile", "-NonInteractive", "-Command", RUN_POWERSHELL] if shell == "powershell"
                else [program, "-c", 'eval "$SETUP_RUN_COMMAND"'],
                {**variables[shell], "SETUP_RUN_COMMAND": f"{task_command} --schema"},
            )
            expect(
                f"init_commands_{shell}",
                len(commands[shell]) == 9 and not bad and ran.returncode == 0 and ran.stdout.lstrip().startswith("{"),
                f"{program} parses all {len(commands[shell])} router commands and runs the task list's with --schema "
                f"(parse errors: {bad[:200] or 'none'}; run exit {ran.returncode}: {(ran.stderr or ran.stdout).strip()[:200]})",
            )

        sample = {"top": 1, "name": "it's", "path": "C:\\x", "nested": {"flag": True, "list": ["a", 2], "deeper": {"value": 1.5}}}
        expect("init_toml_round_trip", tomllib.loads(dump_toml(sample)) == sample, "the TOML writer reads back the tables, strings and arrays it writes")

        late = V.Report()
        late.not_run("setup_idempotence", "not tried")
        changing = Plan(root=temporary)
        changing.act("CREATE", temporary / "late.md")
        repeat_check(late, lambda _where: changing, temporary)
        expect(
            "init_repeat_change_fails",
            [(check.status, check.code) for check in late.checks] == [("failed", "setup_idempotence")],
            f"a second plan that would still create a file fails setup_idempotence ({late.checks})",
        )
    finally:
        if saved_home is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = saved_home
        if os.path.commonpath((V.canonical(work), V.canonical(temporary))) == V.canonical(work):
            shutil.rmtree(temporary)
    V.emit(summary)
    return 1 if summary.count("failed") else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, help="the setup manifest")
    parser.add_argument("--project-root", type=Path, help="the project's context root; it must equal project.context_root")
    parser.add_argument("--name-prefix", help="text to put in front of the project folder's name, such as Kaizen_; "
                        "setup moves the manifest's paths inside the project to the prefixed folder and saves the manifest")
    parser.add_argument("--apply", action="store_true", help="make the planned changes, then run the validator")
    parser.add_argument("--report", type=Path, help="also save the output to this new file, headed by the command "
                        "line, the interpreter and the exit status")
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample projects")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return V.run_with_report(args.report, lambda: setup_main(args))


def setup_main(args: argparse.Namespace) -> int:
    if sys.version_info < (3, 12):
        print(f"REFUSED  Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    if args.self_test:
        if args.work is None:
            print("REFUSED  --self-test needs --work, an approved folder for its sample files")
            return 2
        return run_self_test(args.work)
    if args.manifest is None or args.project_root is None:
        print("REFUSED  --manifest and --project-root are required unless --self-test is used")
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
