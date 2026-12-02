#!/usr/bin/env python3
"""Create or complete a project's context setup from its setup manifest; it prints a plan unless --apply is given."""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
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


def portable(path: Path, variables: dict[str, Path]) -> str:
    """The path as $NAME/<rest> under the longest folder a path variable holds, quoted when it holds a space, or else
    the quoted absolute path. The written path is compared first, then the one its links resolve to."""
    for form in (os.path.abspath, os.path.realpath):
        target = form(path)
        for name, folder in variables.items():
            base = form(folder)
            if V.lexically_within(base, target):
                rest = os.path.relpath(target, base).replace(os.sep, "/")
                text = f"${name}" if rest == "." else f"${name}/{rest}"
                return f'"{text}"' if " " in text else text
    return f'"{path}"'


def tool_command(script: Path, variables: dict[str, Path]) -> str:
    """Run the project's copy of a skill script with the interpreter that runs this setup."""
    return f"{portable(Path(sys.executable), variables)} -X utf8 -I -B {portable(script, variables)}"


class SetupError(ValueError):
    """Raised when the manifest cannot be turned into a safe plan."""


@dataclass
class Plan:
    root: Path
    folders: list[Path] = field(default_factory=list)
    writes: dict[Path, bytes] = field(default_factory=dict)
    links: list[tuple[Path, Path]] = field(default_factory=list)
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
        merge_value(data, [*settings_path, key], value, added, conflicts)
    if contract.get("python_interpreter") is not None:
        # An existing ${workspaceFolder:Name} form is kept when it resolves to the manifest interpreter, as the validator accepts.
        folder_paths = {
            str(entry.get("name")): Path(os.path.abspath(path.parent / str(entry["path"])))
            for entry in folders
            if isinstance(entry, dict) and "path" in entry
        }

        def resolves_to(current: Any, wanted: Any) -> bool:
            if not isinstance(current, str) or not isinstance(wanted, str):
                return False
            try:
                return V.canonical(V.expand_workspace_value(current, folder_paths)) == V.canonical(wanted)
            except ValueError:
                return False

        merge_value(data, [*settings_path, "python.defaultInterpreterPath"], contract["python_interpreter"], added, conflicts, resolves_to)
    for pattern in V.require_list(contract.get("required_search_exclusions", []), "workspace.required_search_exclusions"):
        merge_value(data, [*settings_path, "search.exclude", str(pattern)], True, added, conflicts)
    terminal = V.render_terminal(contract.get("terminal"), contract.get("terminal_cwd"))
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
    merge_value(data, ["env", "CLAUDE_CODE_TMPDIR"], contract.get("temp_dir"), added, conflicts, same_path_value)
    merge_list(data, ["permissions", "additionalDirectories"], contract.get("access_roots", []), added, conflicts, V.canonical)
    merge_value(data, ["permissions", "blockWritesOutsideWorkingDirectories"], contract.get("block_writes_outside"), added, conflicts)
    merge_list(data, ["permissions", "deny"], contract.get("required_denials", []), added, conflicts)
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
    merge_value(data, [*sandbox, "exclude_tmpdir_env_var"], contract.get("exclude_tmpdir_env_var"), added, conflicts)
    merge_list(data, [*sandbox, "writable_roots"], contract.get("access_roots", []), added, conflicts, V.canonical)
    if contract.get("network_access") is not None:
        merge_value(data, [*sandbox, "network_access"], contract["network_access"], added, conflicts)
    for variable in ("TEMP", "TMP"):
        merge_value(data, ["shell_environment_policy", "set", variable], contract.get("temp_dir"), added, conflicts, same_path_value)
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
    text = template.replace("__WORKSPACE_RELATIVE__", str(contract["workspace_relative"]).replace("/", "\\"))
    text = text.replace("__CLAUDE_TEMP_RELATIVE__", str(contract["temp_relative"]).replace("/", "\\"))
    data = text_bytes(text)
    original = read_existing(path)
    if original is None:
        plan.writes[path] = data
        plan.act("CREATE", path)
    elif original == data:
        plan.act("KEEP", path, "already matches the launcher template")
    else:
        plan.conflict(path, "the launcher differs from the one the template gives; compare and merge them by hand")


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
    for provider in ("claude", "codex"):
        temp = manifest["providers"][provider].get("temp_dir")
        if isinstance(temp, str) and temp.strip():
            if V.lexically_within(plan.root, temp):
                wanted.append(Path(os.path.abspath(temp)))
            else:
                plan.actions.append(("NOTE", f"{provider} temp folder {temp} is outside the context root; create it yourself"))
    for folder in dict.fromkeys(wanted):
        if not folder.is_dir():
            plan.folders.append(folder)
            plan.act("MKDIR", folder)


def plan_skill_links(plan: Plan, manifest: dict[str, Any]) -> None:
    for value in V.require_list(manifest.get("skill_links") or [], "skill_links"):
        entry = V.require_mapping(value, "skill link")
        location = V.skill_link_location(plan.root, str(entry.get("link", "")))
        target = Path(str(entry.get("target", "")))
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
    "vulnerabilities": "Open when recording or reviewing a suspected weakness in a project's code to find its entries, status, priority and related files",
    "universal": "Open before any work to read the universal rules, which apply to all work in every project, with each rule's strength, tags and lint",
}
# What a route's command records, where its trigger sentence names nothing for "them" to point to.
TREE_RECORDS = {"definitions": "definitions", "blockers": "blockers", "gotcha": "gotchas"}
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


def tree_route(router: Path, root: Path, docs: Path, document: Path, kind: str, variables: dict[str, Path]) -> str:
    """A router line to a main document, with the command that records its entries."""
    folder = os.path.relpath(docs, root).replace(os.sep, "/")
    script = docs / "scripts" / V.TREE_LINTS[kind].TOOL_FILE
    command = f"{tool_command(script, variables)} --project-root {portable(root, variables)} --docs {folder}"
    label = os.path.relpath(document, root).replace(os.sep, "/")
    return (
        f"- [{label}]({relative_link(router, document)}): {TREE_TRIGGERS[kind]}; `{command}` records "
        f"{TREE_RECORDS.get(kind, 'them')} from one JSON call "
        "on stdin, and its `--schema` lists the calls."
    )


TASKS_FILE = "TASKS.json"
EMPTY_TASKS = "[]\n"   # what tasks.py writes for a list with no tasks
TASKS_TRIGGER = ("Open before starting or resuming work to find the task this session holds, its approved scope and next "
                 "action, and the next ready task")
HOOKS_TRIGGER = ("Open when a `[context hooks]` block, prompt line, Stop request or edit denial needs explaining, or before "
                 "changing either harness's hook file")


def task_routes(router: Path, root: Path, docs: Path, variables: dict[str, Path]) -> str:
    """The router lines to the task list and the hooks manual, each with its command; none when the context folder is
    not context/, the only folder tasks.py and the hook scripts read."""
    if V.canonical(docs) != V.canonical(root / "context"):
        return ""
    project = portable(root, variables)
    tasks = docs / TASKS_FILE
    label = os.path.relpath(tasks, root).replace(os.sep, "/")
    run = tool_command(docs / "scripts" / "tasks.py", variables)
    check = tool_command(docs / "scripts" / "check_hooks.py", variables)
    return (
        f"- [{label}]({relative_link(router, tasks)}): {TASKS_TRIGGER}; `{run} --project-root {project}` records tasks "
        "from one JSON call on stdin, and its `--schema` lists the calls.\n"
        f"- [Hooks]({relative_link(router, docs / 'manuals' / 'hooks.md')}): {HOOKS_TRIGGER}; `{check} --project-root "
        f"{project}` checks that both harnesses' hooks are installed and firing.\n"
    )


HARNESS_NAMES = {"claude.md": "Claude Code", "agents.md": "Codex"}


def harness_name(router: str) -> str:
    return HARNESS_NAMES.get(Path(router).name.casefold(), Path(router).stem)


def render_context(plan: Plan, manifest: dict[str, Any]) -> dict[Path, str]:
    context = manifest["context"]
    variables = path_variables(context)
    identity = str(manifest["project"].get("identity") or "")
    documents = V.require_mapping(context.get("documents") or {}, "context.documents")
    root = plan.root

    def located(value: Any) -> Path | None:
        return V.project_path(root, str(value)) if isinstance(value, str) and value.strip() else None

    brief = located(documents.get("brief"))
    decisions = located(documents.get("decisions"))
    tools_map = located(documents.get("tools"))
    docs = docs_folder(root, context)
    checkpoints = {str(key): V.project_path(root, str(value)) for key, value in (context.get("checkpoints") or {}).items()}
    parity = context.get("router_parity") or {}
    routers = [str(item) for item in parity.get("routers") or V.require_list(list(context["router_targets"].keys()), "routers")]
    harness_sections = [str(item) for item in parity.get("harness_sections") or []]
    rendered: dict[Path, str] = {}
    stamp = FRONTMATTER.now()
    trees = {kind: main_document(kind, root, docs, stamp) for kind in TREE_TOOLS}

    def document(path: Path, body: str, kind: str, description: str) -> None:
        rendered[path] = FRONTMATTER.render(body, stamp, kind, description)

    hand_maintained = context.get("router_ownership") == "hand-maintained"
    owned = " and ".join(harness_sections) if harness_sections else "no sections"
    router_list = ", ".join(routers[:-1]) + " and " + routers[-1] if len(routers) > 1 else "".join(routers)
    seeded: dict[Path, str] = {}
    for kind in DEFAULTS:
        seeded.update(seeded_documents(kind, root, docs))

    if hand_maintained:
        template = (ASSETS / "context-router.md.template").read_text(encoding="utf-8")
        for router_name in routers:
            router = V.project_path(root, router_name)
            harness = harness_name(router_name)
            note = (
                f"Hand-maintained router. Keep every section except {owned} identical in {router_list}; "
                f"{harness} alone updates {owned} here."
            )
            # The document routes in the owner's order: the tree documents as TREE_LINTS lists them, then the decisions.
            tree_routes = "\n".join(tree_route(router, root, docs, trees[kind][0], kind, variables) for kind in TREE_TOOLS)
            values = {
                "__PROJECT_NAME__": identity,
                "__ROUTER_OWNERSHIP_NOTE__": note,
                "__HARNESS__": harness,
            }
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
            text = text.replace("__TREE_ROUTES__", tree_routes)
            text = text.replace("__TASK_ROUTES__\n", task_routes(router, root, docs, variables))
            for token, value in values.items():
                text = text.replace(token, value)
            document(router, text, "router", f"Open before starting or resuming {harness} work in this project.")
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
            [
                f"- Claude Code access roots: {roots_text(providers['claude']['access_roots'])}. Claude Code edits and writes only inside workspace folders, so each of its access roots is also a workspace folder.",
                f"- Claude Code temp files: `{providers['claude']['temp_dir']}`.",
                f"- Codex writable roots: {roots_text(providers['codex']['access_roots'])}.",
                f"- Codex TEMP and TMP: `{providers['codex']['temp_dir']}`.",
            ]
        )
        text = (ASSETS / "project-brief.md.template").read_text(encoding="utf-8")
        text = text.replace("__PROJECT_NAME__", identity).replace("__WORKSPACE_ROOTS__", "\n".join(lines))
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

    checkpoint_template = (ASSETS / "checkpoint.md.template").read_text(encoding="utf-8")
    for router_name, path in checkpoints.items():
        if path not in rendered:
            harness = harness_name(router_name)
            document(
                path, checkpoint_template.replace("# Current checkpoint", f"# {harness} checkpoint", 1), "checkpoint",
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
    """Write the project's tool map from the project's own tools in its tool folder."""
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
    maps, problems = TM.build_maps(plan.root, list(items.values()), folder.relative_to(plan.root).as_posix(), map_path, False)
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
    path_variables(manifest["context"])
    project = manifest["project"]
    if V.canonical(project.get("context_root", "")) != V.canonical(root):
        raise SetupError(f"--project-root {root} differs from project.context_root {project.get('context_root')}")
    for provider in ("claude", "codex"):
        V.require_mapping(manifest["providers"].get(provider), f"providers.{provider}")
    order = [str(item) for item in V.require_list(manifest["workspace"].get("folder_order"), "workspace.folder_order")]
    missing = [item for item in order if V.canonical(item) != V.canonical(root) and not Path(item).is_dir()]
    if missing:
        raise SetupError(f"workspace folders outside the context root must already exist; this script never creates them: {missing}")
    outside = [
        str(item)
        for item in V.require_list(manifest["providers"]["claude"].get("access_roots"), "providers.claude.access_roots")
        if not any(V.is_within(folder, str(item)) for folder in order)
    ]
    if outside:
        raise SetupError(
            "Claude Code edits and writes only inside workspace folders; add these access roots to "
            f"workspace.folder_order or remove them: {outside}"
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


def build_plan(manifest_path: Path, root: Path, name_prefix: str | None = None) -> Plan:
    root = Path(os.path.abspath(root))
    data = V.strict_json(manifest_path.read_bytes(), "setup manifest")
    renamed = None
    if name_prefix is not None:
        root, renamed = with_name_prefix(data, root, name_prefix)
    manifest = check_manifest(copy.deepcopy(renamed) if renamed is not None else data, root)
    plan = Plan(root=root)
    if renamed is not None:
        plan.writes[manifest_path] = json_bytes(renamed)
        plan.act("UPDATE", manifest_path, f"project folder {root}, project.name_prefix {name_prefix!r}")
    plan_folders(plan, manifest)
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
               name_prefix: str | None = None) -> int:
    """Return 0 when done (or planned) with only placeholders left, 1 on other validation failures, 2 on refusal."""
    return execute(lambda: build_plan(manifest_path, root, name_prefix), manifest_path, apply, out)


def execute(builder: Callable[[], Plan], manifest_path: Path, apply: bool, out: Callable[[str], None]) -> int:
    try:
        plan = builder()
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
        out("REFUSED  resolve the conflicts above; nothing was written")
        return 2
    if not apply:
        out("DRY-RUN  nothing was written; rerun with --apply to make these changes")
        return 0
    apply_plan(plan)
    report = V.validate_setup(Path(os.path.abspath(manifest_path)), plan.root)
    for check in report.checks:
        out(f"{check.status.upper():8} {check.code}: {check.detail}")
    out(f"SUMMARY passed={report.count('passed')} failed={report.count('failed')} skipped={report.count('skipped')} not-run={report.count('not-run')}")
    remaining = report.failed_codes - {"context_placeholders"}
    if remaining:
        return 1
    if "context_placeholders" in report.failed_codes:
        out("NEXT     replace the listed __PLACEHOLDER__ text with project content, then run validate-project-setup.py")
    return 0


# Self-test fixtures -------------------------------------------------------------------------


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
) -> tuple[Path, Path]:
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
        "__WINDOW_TITLE__": "Fixture${separator}${appName}",
        "__WORKSPACE_RELATIVE_TO_LAUNCHER__": ".vscode\\project.code-workspace",
        "__CLAUDE_TEMP_RELATIVE_TO_LAUNCHER__": ".agent-temp\\claude",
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
    if terminal:
        manifest["workspace"]["terminal"] = {
            "profile_name": FIXTURE_PROFILE,
            "developer_shell": True,
            "python_venv": str(Path(sys.executable).parent.parent),
            "environment": {"FIXTURE_PROJECT_ROOT": manifest["workspace"]["terminal_cwd"]},
        }
    if skill:
        target = base / "skills" / "fixture-skill"
        target.mkdir(parents=True, exist_ok=True)
        (target / "SKILL.md").write_text("---\nname: fixture-skill\n---\n", encoding="utf-8", newline="\n")
        manifest["skill_links"] = [{"link": ".claude/skills/fixture-skill", "target": str(target)}]
    path = base / "manifest.json"
    path.write_bytes(json_bytes(manifest))
    return path, root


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
DECISIONS_RULE = "For managing owner decisions, see `context/manuals/owner-decisions.md` and use `context/scripts/owner-decisions.py` as that manual's examples show."
# The rules from universal-defaults.md, in its order, as a new project's UNIVERSAL.md holds them.
EVERY_PROJECT_RULES = (
    "Current owner instructions control; preserve settled decisions and concurrent work.",
    "Before acting, state the scope.",
    "Do not make uninformed decisions.",
    "Before removing something from a codebase, research the project records of why it was in the codebase and use that context to decide whether it stays, goes or is replaced, and how its purpose is still served; when no history is found, inform and ask the owner before acting on the removal.",
    "A project's context is read and written only inside that project; other projects are always read only unless the owner explicitly asks for edits.",
    "Staging, commits, pushes and publication belong to the owner.",
    "LLM settings, hooks, permissions, configuration and PATH changes require exact owner authorization.",
    "Unless the owner explicitly asks for a visible window, every child process starts hidden and every browser runs headless.",
    "Track and close the processes this task started.",
    "Close no process this task did not start.",
    "No subagents unless the owner explicitly asks for them.",
    "Before authorized delegation, define the allowed and forbidden paths, decisions, scope and limits.",
    "After compaction, reopen the project's AGENTS.md or CLAUDE.md, its Resume State and the evidence a summary points to before acting.",
    "Own every problem you find, whoever caused it and whenever. Fix it when it is inside the scope; otherwise present the fix and make it once the owner approves.",
    "Before applying or auditing a requirement, verify what the user acts on and where they go to perform the action. Apply the requirement at those entry points. Include subordinate pages or components only when they support the action independently or the owner explicitly includes them.",
    "Keep working through authorized tasks and fix their failures. When something is broken, find what is wrong and fix it.",
    "For managing term definitions, see `context/manuals/definitions.md` and use `context/scripts/definitions.py` as that manual's examples show.",
    "For managing universal rules, see `context/manuals/universal.md` and use `context/scripts/universal.py` as that manual's examples show.",
    "For managing project features, see `context/manuals/features.md` and use `context/scripts/features.py` as that manual's examples show.",
    "For managing blockers, see `context/manuals/blockers.md` and use `context/scripts/blockers.py` as that manual's examples show.",
    "For managing gotchas, see `context/manuals/gotcha.md` and use `context/scripts/gotcha.py` as that manual's examples show.",
    "For managing suspected vulnerabilities, see `context/manuals/vulnerabilities.md` and use `context/scripts/vulnerabilities.py` as that manual's examples show.",
    DECISIONS_RULE,
    "Ask questions directly in chat as numbered complete questions with options and a recommendation.",
    "Don't ask questions whose answers are obvious from owner's answers, codebase development trajectory, and approved reference materials.",
    "Track work through the project's context routers.",
    "When a router file is stale, say so plainly and update it.",
    "Fix producing generators or source before generated outputs. Preserve exact technical meaning, identifiers, commands, links, numbers and working examples.",
    "Author through file-edit tools.",
    "Write text files as UTF-8 with LF line endings and no BOM, no em dashes, and check every changed file for carriage returns.",
    "Resolve roots and harness-state paths from the environment or the setup manifest.",
    "Bound searches and reads, include ignored folders, and report files examined. Reopen truncated or cited evidence before relying on it.",
    "During iterative work, run focused checks on what each change can affect and fix failures; run the full suite when preparing for deployment. Run long tests, suites and scripts in the background with completion detection, keep working with the owner, and act on the result when it arrives. Review a change's meaning after its detectors pass.",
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

    try:
        base = temporary / "hub"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json", hub=3, launcher=True, skill=True, terminal=True)
        status = initialize(manifest, root, apply=False, out=quiet)
        expect("init_dry_run", status == 0 and not root.exists(), f"dry run exits 0 and writes nothing (exit {status})")
        status = initialize(manifest, root, apply=True, out=quiet)
        codes = failed_codes(manifest, root)
        expect("init_hub_apply", status == 0 and codes == {"context_placeholders"}, f"hub setup leaves only placeholders (exit {status}, failed {sorted(codes)})")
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
            and b'start "" "%VSCODE_EXE%" --preserve-env "%WS%"\n' in launcher_bytes
            and b'set "CLAUDE_CODE_TMPDIR=%~dp0.agent-temp\\claude"\n' in launcher_bytes
            and b"call " not in launcher_bytes and b"\r" not in launcher_bytes,
            "both manifest templates enable the launcher, and setup renders it with the Claude temp folder and a "
            "Code.exe --preserve-env start that does not wait, LF only",
        )
        routers = [read_text(root / name) for name in ("AGENTS.md", "CLAUDE.md")]
        routed = [
            re.findall(r"^- \[context/([^\]]+)\]", text.split("## Context Documents\n\n", 1)[-1].split("\n\n", 1)[0], re.M)
            for text in routers
        ]
        expect(
            "init_document_routes",
            all(names == ["DEFINITIONS.md", "UNIVERSAL.md", "FEATURES.md", "BLOCKERS.md", "GOTCHA.md", "VULNERABILITIES.md",
                          "OWNER_DECISIONS.md", "TASKS.json"] for names in routed),
            f"both routers open with the context document routes in the owner's order: {routed}",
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
            "both routers route to context/OWNER_DECISIONS.md, context/UNIVERSAL.md holds the rule that names its manual and script, "
            "and the record opens with the standard and no rules",
        )
        headers = {
            "AGENTS.md": "router", "CLAUDE.md": "router", "PROJECT_BRIEF.md": "project-brief",
            "context/DEFINITIONS.md": "definitions",
            "context/FEATURES.md": "features", "context/BLOCKERS.md": "blockers", "context/GOTCHA.md": "gotcha",
            "context/VULNERABILITIES.md": "vulnerabilities", "context/UNIVERSAL.md": "universal",
            "context/OWNER_DECISIONS.md": "owner-decisions", "context/CHECKPOINT_CLAUDE.md": "checkpoint", "context/CHECKPOINT_CODEX.md": "checkpoint",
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
        defaults_lines = {kind: sum(bool(DEFAULT_LINE.match(line)) for line in path.read_text(encoding="utf-8").split("\n"))
                          for kind, path in DEFAULTS.items()}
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
        map_problems = TM.check(root, tools, root / "context" / "TOOLS.yaml") if tools.is_dir() else ["no tool folder"]
        expect(
            "init_project_tools",
            tools.is_dir() and not any(tools.rglob("*.py")) and not map_problems
            and all("- [context/TOOLS.yaml](context/TOOLS.yaml): Open before running" in text for text in routers),
            f"setup puts no tools in support_scripts/, context/TOOLS.yaml matches the empty support_scripts/ ({map_problems}), and both routers "
            "route to it",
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
        loose = sorted(item.name for item in root.glob("*.md") if item.name not in ("AGENTS.md", "CLAUDE.md", "PROJECT_BRIEF.md"))
        expect(
            "init_split_root",
            status == 0 and codes == {"context_placeholders"} and not loose
            and docs == ["BLOCKERS.md", "CHECKPOINT_CLAUDE.md", "CHECKPOINT_CODEX.md", "DEFINITIONS.md", "FEATURES.md","GOTCHA.md", "OWNER_DECISIONS.md", "TASKS.json", "TOOLS.yaml", "UNIVERSAL.md", "VULNERABILITIES.md", "manuals", "scripts"],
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
        expect("init_merge_preserves", status == 0 and kept, "Claude keys and denials the manifest does not name are kept in the merge")

        outcomes = []
        for label, relative in (("relative-python", "tools/python.exe"), ("relative-python-other", "other/python.exe")):
            manifest, root = fixture_manifest(temporary / label, "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            interpreter = root / "tools" / "python.exe"
            interpreter.parent.mkdir(parents=True)
            interpreter.write_bytes(b"")
            data["workspace"]["python_interpreter"] = str(interpreter)
            manifest.write_bytes(json_bytes(data))
            workspace_file = V.project_path(root, data["paths"]["workspace"])
            workspace_file.parent.mkdir(parents=True, exist_ok=True)
            value = "${workspaceFolder:Fixture_Project}/" + relative
            workspace_file.write_bytes(json_bytes({
                "folders": [{"name": "Fixture_Project", "path": ".."}],
                "settings": {"python.defaultInterpreterPath": value},
            }))
            status = initialize(manifest, root, apply=True, out=quiet)
            kept_value = json.loads(workspace_file.read_text(encoding="utf-8"))["settings"]["python.defaultInterpreterPath"]
            outcomes.append((status, kept_value == value))
        expect(
            "init_relative_python",
            outcomes[0] == (0, True) and outcomes[1] == (2, True),
            f"a ${{workspaceFolder:...}} interpreter that resolves to the manifest's is kept, and one that resolves elsewhere is refused {outcomes}",
        )

        base = temporary / "conflict"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        claude_path = root / ".claude" / "settings.json"
        claude_path.parent.mkdir(parents=True)
        claude_path.write_bytes(json_bytes({"env": {"CLAUDE_CODE_TMPDIR": str(base / "elsewhere")}}))
        before = tree_hashes(root)
        status = initialize(manifest, root, apply=True, out=quiet)
        expect("init_conflict_refused", status == 2 and tree_hashes(root) == before, f"a conflicting temp folder is refused with nothing written (exit {status})")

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
        applied = (status == 0 and prefixed.is_dir() and not root.exists() and saved["project"]["name_prefix"] == "Kaizen_"
                   and saved["project"]["context_root"] == str(prefixed) and saved["workspace"]["folder_order"][0] == str(prefixed)
                   and codes == {"context_placeholders"})
        before, saved_bytes = tree_hashes(prefixed), manifest.read_bytes()
        again = initialize(manifest, prefixed, apply=True, out=quiet, name_prefix="Kaizen_")
        repeat = again == 0 and tree_hashes(prefixed) == before and manifest.read_bytes() == saved_bytes
        refusals = []
        manifest, root = fixture_manifest(temporary / "name-prefix-existing", "setup-manifest.template.json")
        root.mkdir(parents=True)
        refusals.append(initialize(manifest, root, apply=True, out=quiet, name_prefix="Kaizen_") == 2
                        and not (root.parent / f"Kaizen_{root.name}").exists())
        manifest, root = fixture_manifest(temporary / "name-prefix-other", "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["project"]["name_prefix"] = "Acme_"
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

        base = temporary / "path-variables"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        names = {"SETUP_FIXTURE_TOP": temporary, "SETUP_FIXTURE_HOME": base}
        saved = {name: os.environ.get(name) for name in [*names, "SETUP_FIXTURE_UNSET"]}
        try:
            os.environ.pop("SETUP_FIXTURE_UNSET", None)
            data["context"]["path_variables"] = ["SETUP_FIXTURE_UNSET"]
            manifest.write_bytes(json_bytes(data))
            unset = initialize(manifest, root, apply=True, out=quiet), root.exists()
            os.environ.update({name: str(folder) for name, folder in names.items()})
            data["context"]["path_variables"] = list(names)
            manifest.write_bytes(json_bytes(data))
            status = initialize(manifest, root, apply=True, out=quiet)
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        routers = [read_text(root / name) if (root / name).is_file() else "" for name in ("AGENTS.md", "CLAUDE.md")]
        expected = (" -X utf8 -I -B $SETUP_FIXTURE_HOME/Fixture_Project/context/scripts/features.py "
                    "--project-root $SETUP_FIXTURE_HOME/Fixture_Project --docs context`")
        expect(
            "init_path_variables",
            unset == (2, False) and status == 0 and all(expected in text for text in routers),
            "an unset path variable is refused before writing, and the longest folder a set one holds names the "
            f"scripts and the project root in both routers' commands (unset {unset}, exit {status})",
        )

        sample = {"top": 1, "name": "it's", "path": "C:\\x", "nested": {"flag": True, "list": ["a", 2], "deeper": {"value": 1.5}}}
        expect("init_toml_round_trip", tomllib.loads(dump_toml(sample)) == sample, "the TOML writer reads back the tables, strings and arrays it writes")
    finally:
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
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample projects")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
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
    return initialize(Path(os.path.abspath(args.manifest)), Path(os.path.abspath(args.project_root)), args.apply,
                      name_prefix=args.name_prefix)


if __name__ == "__main__":
    raise SystemExit(main())
