#!/usr/bin/env python3
"""Check a project's context setup on Windows against its setup manifest."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from document_metadata import frontmatter as FRONTMATTER

TOOL_MAP = {
    "tags": ["design", "implementation"],
    "lint": "none",
    "usage": "references/validation.md",
    "skill": "context-management-with-markdown",
    "project": False,
}


# A warning names something the owner should know about; it is no failure and changes no exit status.
STATUSES = ("passed", "failed", "skipped", "not-run", "warning")


def load_owner_decisions() -> Any:
    sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
    spec = importlib.util.spec_from_file_location("owner_decisions", Path(__file__).resolve().parent / "owner-decisions.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("owner-decisions.py is missing beside this script")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


OWNER_DECISIONS = load_owner_decisions()


def load_tool_map() -> Any:
    spec = importlib.util.spec_from_file_location("tool_map", Path(__file__).resolve().parent / "tool_map.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("tool_map.py is missing beside this script")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TOOL_MAP_MODULE = load_tool_map()


def load_tree_lints() -> dict[str, Any]:
    """The lints of definitions.py, universal.py, features.py, blockers.py, gotcha.py, debrief.py and vulnerabilities.py, in the order
    the routers route their documents; each reads its documents with its own tool's parser."""
    folder = Path(__file__).resolve().parent / "context_management"
    lints = {}
    for kind in ("definitions", "universal", "features", "blockers", "gotcha", "debrief", "vulnerabilities"):
        spec = importlib.util.spec_from_file_location(f"custom_lint_{kind}", folder / f"custom_lint_{kind}.py")
        if spec is None or spec.loader is None:
            raise RuntimeError(f"custom_lint_{kind}.py is missing from {folder}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        lints[kind] = module
    return lints


TREE_LINTS = load_tree_lints()


def per_project(lint: Any) -> bool:
    """Whether a tree tool keeps one tree per project; definitions and universal rules apply to every project and name
    none."""
    return "path" in lint.tool.SCHEMA["create"]


def main_name(lint: Any) -> str:
    return lint.tool.doc_name("", []) if per_project(lint) else lint.tool.doc_name([])


def create_call(lint: Any) -> dict[str, str]:
    """The call that writes a tree tool's main document in the project given as --project-root."""
    return {"action": "create", "path": "."} if per_project(lint) else {"action": "create"}


MAIN_NAMES = ", ".join(main_name(lint) for lint in TREE_LINTS.values())


class StrictJsonError(ValueError):
    """Raised when a settings file's JSON has a duplicate key or a constant the JSON standard does not have."""


def reject_constant(value: str) -> None:
    raise StrictJsonError(f"{value} is not a JSON constant")


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrictJsonError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def strict_json(data: bytes, label: str) -> Any:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise StrictJsonError(f"{label} is not UTF-8: {exc}") from exc
    try:
        return json.loads(
            text,
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )
    except (json.JSONDecodeError, StrictJsonError) as exc:
        raise StrictJsonError(f"{label}: {exc}") from exc


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(path: str | Path) -> str:
    absolute = os.path.abspath(os.fspath(path))
    return os.path.normcase(os.path.normpath(os.path.realpath(absolute)))


def is_within(root: str | Path, candidate: str | Path) -> bool:
    try:
        return os.path.commonpath((canonical(root), canonical(candidate))) == canonical(root)
    except ValueError:
        return False


def same_path(left: str | Path, right: str | Path) -> bool:
    return canonical(left) == canonical(right)


def project_path(root: Path, relative: str) -> Path:
    candidate_text = relative.replace("/", os.sep)
    candidate = Path(candidate_text)
    if candidate.is_absolute():
        raise ValueError(f"project-relative path is absolute: {relative}")
    resolved = Path(os.path.abspath(root / candidate))
    if not is_within(root, resolved):
        raise ValueError(f"project-relative path leads outside the root: {relative}")
    return resolved


def require_mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def require_list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be an array")
    return value


@dataclass(frozen=True)
class Check:
    status: str
    code: str
    detail: str


class Report:
    def __init__(self) -> None:
        self.checks: list[Check] = []

    def add(self, status: str, code: str, detail: str) -> None:
        if status not in STATUSES:
            raise ValueError(f"unknown status: {status}")
        self.checks.append(Check(status, code, detail))

    def pass_(self, code: str, detail: str) -> None:
        self.add("passed", code, detail)

    def fail(self, code: str, detail: str) -> None:
        self.add("failed", code, detail)

    def skip(self, code: str, detail: str) -> None:
        self.add("skipped", code, detail)

    def not_run(self, code: str, detail: str) -> None:
        self.add("not-run", code, detail)

    def warn(self, code: str, detail: str) -> None:
        self.add("warning", code, detail)

    def count(self, status: str) -> int:
        return sum(check.status == status for check in self.checks)

    @property
    def failed_codes(self) -> set[str]:
        return {check.code for check in self.checks if check.status == "failed"}


class Inputs:
    def __init__(self) -> None:
        self.initial: dict[Path, str] = {}

    def read(self, path: Path) -> bytes:
        data = path.read_bytes()
        self.initial.setdefault(path, sha256(data))
        return data

    def unchanged(self, report: Report) -> None:
        changed: list[str] = []
        missing: list[str] = []
        for path, before in self.initial.items():
            if not path.is_file():
                missing.append(str(path))
                continue
            if sha256(path.read_bytes()) != before:
                changed.append(str(path))
        if missing or changed:
            report.fail(
                "validation_read_only",
                f"files read during the check changed or went missing; changed={changed}, missing={missing}",
            )
        else:
            report.pass_(
                "validation_read_only",
                f"all {len(self.initial)} files read during the check kept their SHA-256 hashes",
            )


def load_json(path: Path, label: str, inputs: Inputs, report: Report, code: str) -> Any:
    try:
        value = strict_json(inputs.read(path), label)
    except (OSError, StrictJsonError) as exc:
        report.fail(code, str(exc))
        return None
    report.pass_(code, f"{label} parsed as strict JSON")
    return value


def load_toml(path: Path, inputs: Inputs, report: Report) -> Any:
    try:
        value = tomllib.loads(inputs.read(path).decode("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        report.fail("codex_toml", f"Codex's settings file does not parse as TOML: {exc}")
        return None
    report.pass_("codex_toml", "Codex's settings file parses with Python's tomllib")
    return value


def compare(report: Report, code: str, actual: Any, expected: Any, detail: str) -> None:
    if type(actual) is type(expected) and actual == expected:   # to Python, a settings file's 1 is also true
        report.pass_(code, detail)
    else:
        report.fail(code, f"{detail}; expected={expected!r}, actual={actual!r}")


def check_codex_tmpdir(report: Report, shell_set: dict[str, Any], expected: str) -> None:
    given = shell_set.get("TMPDIR")
    compare(report, "codex_tmpdir", canonical(given) if isinstance(given, str) and given.strip() else "not set", expected,
            "Codex TMPDIR matches the manifest, since its commands cannot write to /tmp")


def interpreter_path(path: str | Path) -> str:
    """An interpreter's path with its folders resolved but the file itself not followed: a venv's python can be a
    symbolic link to the base Python, and each one selects its own environment. A venv's python3 or python3.12 is its python."""
    folder, name = os.path.split(os.path.abspath(os.fspath(path)))
    folder = os.path.realpath(folder)
    if os.path.isfile(os.path.join(folder, name)) and os.path.isfile(os.path.join(os.path.dirname(folder), "pyvenv.cfg")):
        name = re.sub(r"^python\d[\d.]*(?=(?:\.exe)?$)", "python", name)
    return os.path.normcase(os.path.normpath(os.path.join(folder, name)))


def named_interpreter(value: str) -> str:
    """The interpreter that python.defaultInterpreterPath names. VS Code takes a folder there too: for a venv's folder, or a
    folder with an interpreter in it, this is that interpreter. Any other value, such as python, is returned as it is."""
    if os.path.isabs(value) and os.path.isdir(value):
        interpreter = venv_interpreter(value)
        beside = os.path.join(value, os.path.basename(interpreter))
        if os.path.isfile(os.path.join(value, "pyvenv.cfg")):
            return interpreter
        if os.path.isfile(beside):
            return beside
    return value


def canonical_list(values: Iterable[Any]) -> list[str]:
    return [canonical(str(value)) for value in values]


def canonical_set(values: Iterable[Any]) -> set[str]:
    return set(canonical_list(values))


def compare_unique_path_set(
    report: Report,
    code: str,
    actual: Iterable[Any],
    expected: Iterable[Any],
    detail: str,
) -> None:
    actual_paths = canonical_list(actual)
    expected_paths = canonical_list(expected)
    actual_duplicates = sorted({path for path in actual_paths if actual_paths.count(path) > 1})
    expected_duplicates = sorted({path for path in expected_paths if expected_paths.count(path) > 1})
    if actual_duplicates or expected_duplicates:
        report.fail(
            f"{code}_duplicates",
            f"each harness access root must be listed once; settings={actual_duplicates}, manifest={expected_duplicates}",
        )
    else:
        report.pass_(f"{code}_duplicates", "each harness access root is listed once, in the settings and in the manifest")
    compare(report, code, set(actual_paths), set(expected_paths), detail)


def compare_with_workspace(report: Report, code: str, agent: str, roots: Iterable[Any], workspace_roots: list[str]) -> None:
    """Every folder an agent writes to must be a VS Code workspace folder or inside one, besides being in its settings."""
    if not workspace_roots:
        report.not_run(code, f"workspace folders were not resolved, so {agent}'s roots were not compared with them")
        return
    outside = [str(value) for value in roots if not any(is_within(folder, str(value)) for folder in workspace_roots)]
    if outside:
        report.fail(
            code,
            f"a folder {agent} writes to must also be a VS Code workspace folder or inside one; these access roots "
            f"are not: {outside}",
        )
    else:
        report.pass_(code, f"every {agent} access root is a workspace folder or inside one")


WORKSPACE_TOKEN = re.compile(r"\$\{workspaceFolder(?::([^}]+))?\}")


def named_folders(listed: Iterable[tuple[str, Path]]) -> dict[str, Path | None]:
    """The workspace's folders by name, for expand_workspace_value. A name that two different folders have says neither: None."""
    folders: dict[str, Path | None] = {}
    for name, path in listed:
        other = folders.get(name, path)
        folders[name] = path if other is not None and canonical(other) == canonical(path) else None
    return folders


def expand_workspace_value(value: str, folders: Mapping[str, Path | None]) -> str:
    """A setting with its workspace folders written out, which named_folders gives. VS Code and its Python extension take
    ${workspaceFolder} without a name for the folder at hand, which is only certain in a workspace with one folder."""
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name is None and len(folders) == 1:
            name = next(iter(folders))
        if name is None:
            raise ValueError(f"${{workspaceFolder}} without a name fits none of {len(folders)} workspace folders alone")
        if name not in folders:
            raise ValueError(f"unknown workspace folder token: {name}")
        if folders[name] is None:
            raise ValueError(f"two workspace folders are named {name}, so ${{workspaceFolder}} says neither")
        return str(folders[name])

    return WORKSPACE_TOKEN.sub(replace, value)


PERSISTENT_PATH_PATTERNS = (
    re.compile(r"\bsetx(?:\.exe)?\b[^\r\n]*\bpath\b", re.IGNORECASE),
    re.compile(
        r"SetEnvironmentVariable\s*\([^\r\n]*['\"]Path['\"][^\r\n]*(?:['\"](?:User|Machine)['\"]|EnvironmentVariableTarget\]::(?:User|Machine))",
        re.IGNORECASE,
    ),
    re.compile(r"\breg(?:\.exe)?\s+add\b[^\r\n]*\bpath\b", re.IGNORECASE),
)
PROCESS_PATH_PATTERNS = (
    re.compile(r"\$env:Path\s*(?:\+|-|\*|/)?=", re.IGNORECASE),
    re.compile(r"\$\{\s*env:Path\s*\}\s*(?:\+|-|\*|/)?=", re.IGNORECASE),
    re.compile(r"\bset\s+\"?PATH\s*=", re.IGNORECASE),
    # The CMD `path` command; a preceding hyphen marks a PowerShell name such as Join-Path or Test-Path instead.
    re.compile(r"(?<![\w.:$-])@?path(?:\.exe)?(?:\s*=|\s+)(?=[^\s\r\n])", re.IGNORECASE),
    re.compile(
        r"\b(?:Set|New|Remove|Clear)-(?:Item|Content)\b[^\r\n]*(?:Env:Path|Env:\{Path\})",
        re.IGNORECASE,
    ),
    re.compile(
        r"SetEnvironmentVariable\s*\([^\r\n]*['\"]Path['\"][^\r\n]*(?:['\"]Process['\"]|EnvironmentVariableTarget\]::Process)",
        re.IGNORECASE,
    ),
)


def matching_patterns(text: str, patterns: Iterable[re.Pattern[str]]) -> list[str]:
    return [pattern.pattern for pattern in patterns if pattern.search(text)]


INLINE_MARKDOWN_LINK = re.compile(
    r"(?<!!)\[[^\]\n]+\]\(\s*(?:<([^>\n]+)>|([^\s)\n]+))"
    r"(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\)))?\s*\)"
)


def strip_inline_code(line: str) -> str:
    visible: list[str] = []
    index = 0
    while index < len(line):
        if line[index] != "`":
            visible.append(line[index])
            index += 1
            continue
        end = index
        while end < len(line) and line[end] == "`":
            end += 1
        delimiter = line[index:end]
        closing = line.find(delimiter, end)
        if closing < 0:
            visible.append(delimiter)
            index = end
            continue
        visible.append(" " * (closing + len(delimiter) - index))
        index = closing + len(delimiter)
    return "".join(visible)


def markdown_fences(lines: list[str]) -> Iterable[tuple[int, int | None, str]]:
    """Yield the opening line, optional closing line and info string of each outer fence."""
    fence: tuple[int, str, str] | None = None
    for index, line in enumerate(lines):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if marker is None:
            continue
        run, info = marker.groups()
        if fence is None:
            fence = (index, run, info.strip())
        elif run.startswith(fence[1]) and not info.strip():
            yield fence[0], index, fence[2]
            fence = None
    if fence is not None:
        yield fence[0], None, fence[2]


def visible_markdown_lines(text: str, keep_inline_code: bool = False) -> list[str]:
    """Return lines outside comments and fenced blocks, with inline code blanked unless kept."""
    lines = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL).splitlines()
    visible_lines: list[str] = []
    cursor = 0
    for start, end, _ in markdown_fences(lines):
        visible_lines.extend(lines[cursor:start])
        cursor = len(lines) if end is None else end + 1
    visible_lines.extend(lines[cursor:])
    return visible_lines if keep_inline_code else [strip_inline_code(line) for line in visible_lines]


TEMPLATE_PLACEHOLDER = re.compile(r"__[A-Z][A-Z0-9_]*[A-Z0-9]__")


def unresolved_placeholders(text: str) -> list[str]:
    return sorted(set(TEMPLATE_PLACEHOLDER.findall("\n".join(visible_markdown_lines(text)))))


def router_sections(text: str) -> list[tuple[str, str]]:
    """Split a router into its ## sections, leaving out the text before the first one."""
    sections: list[tuple[str, list[str]]] = []
    for line in visible_markdown_lines(text, keep_inline_code=True):
        heading = re.match(r"^## +(.+?)\s*#*\s*$", line)
        if heading:
            sections.append((heading.group(1), []))
        elif sections:
            sections[-1][1].append(line.rstrip())
    return [(name, "\n".join(body).strip()) for name, body in sections]


def check_document_frontmatter(root: Path, context: dict[str, Any], inputs: Inputs, report: Report) -> None:
    enabled = context.get("document_frontmatter", False)
    if enabled is False:
        report.skip("document_frontmatter", "manifest does not require document frontmatter")
        return
    if enabled is not True:
        report.fail("document_frontmatter", "context.document_frontmatter must be a boolean")
        return

    documents = context.get("documents") or {}
    declarations = [(item, None) for item in context["required_documents"]]
    declarations.extend((item, "router") for item in (context.get("router_targets") or {}))
    declarations.extend((item, "checkpoint") for item in (context.get("checkpoints") or {}).values())
    declarations.extend((documents.get(role), kind) for role, kind in (("brief", "project-brief"), ("decisions", "owner-decisions")))
    declarations.append((context.get("router_source"), None))
    checked: dict[Path, str | None] = {}
    for relative, kind in declarations:
        if isinstance(relative, str) and Path(relative).suffix.lower() == ".md":
            path = project_path(root, relative)
            if path not in checked or kind is not None:
                checked[path] = kind

    problems = []
    for path, expected_type in checked.items():
        try:
            FRONTMATTER.check(inputs.read(path).decode("utf-8"), expected_type)
        except (OSError, ValueError) as exc:
            problems.append(f"{path.relative_to(root).as_posix()}: {exc}")
    if problems:
        report.fail("document_frontmatter", "\n".join(problems))
    else:
        report.pass_("document_frontmatter", f"{len(checked)} project documents have valid frontmatter")


MANAGED_CLAUDE_SETTINGS = (
    "env.CLAUDE_CODE_TMPDIR",
    "permissions.additionalDirectories",
    "permissions.blockWritesOutsideWorkingDirectories",
    "permissions.deny",
)
# The variables that give Codex's commands their temp folder. Off Windows most tools read TMPDIR alone, and without it
# they would use /tmp, which exclude_slash_tmp keeps them from writing to.
CODEX_TEMP_VARIABLES = ("TEMP", "TMP") if os.name == "nt" else ("TEMP", "TMP", "TMPDIR")
MANAGED_CODEX_SETTINGS = (
    "sandbox_workspace_write.writable_roots",
    "sandbox_workspace_write.exclude_tmpdir_env_var",
    "sandbox_workspace_write.exclude_slash_tmp",
    "sandbox_workspace_write.network_access",
    "shell_environment_policy.set.TEMP",
    "shell_environment_policy.set.TMP",
)


def settings_contract(value: Any, label: str, managed: Iterable[str]) -> dict[str, Any] | None:
    """Return a provider settings map of dotted keys, or None when the manifest declares none."""
    if value is None:
        return None
    mapping = require_mapping(value, label)
    for key in mapping:
        parts = key.split(".")
        if not key or any(not part.strip() for part in parts):
            raise ValueError(f"{label} keys must be dotted names without empty parts: {key!r}")
        for owned in managed:
            if key == owned or key.startswith(owned + ".") or owned.startswith(key + "."):
                raise ValueError(f"{label} key {key!r} overlaps {owned!r}, which the provider's own fields already set")
        if len(parts) > 1 and parts[-1].casefold() == "path" and parts[-2].casefold() in {"env", "set"}:
            raise ValueError(f"{label} key {key!r} would replace PATH")
    return mapping


WINDOWS_DEFAULT_PROFILE = "terminal.integrated.defaultProfile.windows"
WINDOWS_PROFILES = "terminal.integrated.profiles.windows"
WINDOWS_TERMINAL_ENV = "terminal.integrated.env.windows"
TERMINAL_ARCHITECTURES = ("amd64", "x86")
TERMINAL_RESERVED_VARIABLES = ("PROJECT_TERMINAL_ROOT", "PROJECT_PYTHON_VENV")
TERMINAL_KEYS = {"profile_name", "developer_shell", "architecture", "environment"}
# workspace.python_venv while the owner has not yet said which venv the project uses.
VENV_ASK = "ask"
VENV_KEYS = {"path", "create"}


def venv_interpreter(venv: str) -> str:
    """The interpreter inside a venv folder, written in the folder's own separator so ${workspaceFolder:...} stays."""
    separator = "\\" if "\\" in venv and "/" not in venv else "/"
    tail = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
    return venv.rstrip("/\\") + separator + separator.join(tail)


def replacement_venv(contract: dict[str, Any]) -> Any:
    """What workspace.python_venv should hold for a manifest written with the two fields it replaces."""
    terminal = contract.get("terminal") if isinstance(contract.get("terminal"), dict) else {}
    folder = terminal.get("python_venv")
    interpreter = contract.get("python_interpreter")
    if not folder and isinstance(interpreter, str) and interpreter:
        folder = str(Path(interpreter).parent.parent)
    return {"path": folder, "create": False} if folder else None


def python_venv(contract: dict[str, Any]) -> Any:
    """The project's Python environment from workspace.python_venv: VENV_ASK while undecided, None for none, or
    {"path", "create"}. The workspace interpreter and the terminal's venv both come from it, so they cannot differ."""
    terminal = contract.get("terminal")
    if "python_interpreter" in contract or (isinstance(terminal, dict) and "python_venv" in terminal):
        raise ValueError(
            "workspace.python_interpreter and workspace.terminal.python_venv are replaced by workspace.python_venv, "
            "from which setup derives both; remove them and set workspace.python_venv to "
            + json.dumps(replacement_venv(contract))
        )
    if "python_venv" not in contract:
        return VENV_ASK
    value = contract["python_venv"]
    if value is None or value == VENV_ASK:
        return value
    mapping = require_mapping(value, "workspace.python_venv")
    if set(mapping) != VENV_KEYS:
        raise ValueError(f'workspace.python_venv must be null, "{VENV_ASK}" or {{"path": ..., "create": true or false}}')
    if not isinstance(mapping["path"], str) or not mapping["path"].strip():
        raise ValueError("workspace.python_venv.path must be the venv's folder")
    absolute = os.path.isabs(mapping["path"]) and (os.name != "nt" or bool(os.path.splitdrive(mapping["path"])[0]))
    if not absolute and not WORKSPACE_TOKEN.match(mapping["path"]):
        raise ValueError("workspace.python_venv.path must be absolute, with its drive on Windows, or start with "
                         f"${{workspaceFolder:<name>}}; a bare relative path such as {mapping['path']} would name "
                         "another folder for each folder or drive setup runs from")
    if not isinstance(mapping["create"], bool):
        raise ValueError("workspace.python_venv.create must be true or false")
    return {"path": mapping["path"], "create": mapping["create"]}


def toolkit_venv() -> Path | None:
    """The venv that runs the context scripts, when they run from one."""
    return Path(sys.prefix) if sys.prefix != sys.base_prefix else None


def render_terminal(value: Any, terminal_cwd: Any, venv: str | None = None) -> dict[str, Any] | None:
    """Return the Windows terminal settings that workspace.terminal selects, or None when it is absent.

    The profile starts PowerShell, loads the newest Visual Studio Developer PowerShell that vswhere finds unless
    one is already loaded, activates the project's venv, the folder workspace.python_venv names, and changes to the
    terminal folder. It never assigns PATH; Launch-VsDevShell adds Visual Studio tool folders to that terminal
    process only.
    """
    if value is None:
        return None
    contract = require_mapping(value, "workspace.terminal")
    if "python_venv" in contract:
        raise ValueError("workspace.terminal.python_venv is replaced by workspace.python_venv; move the folder there")
    unknown = sorted(set(contract) - TERMINAL_KEYS)
    if unknown:
        raise ValueError(f"workspace.terminal has unknown keys: {unknown}")
    name = contract.get("profile_name")
    if not isinstance(name, str) or not name.strip() or name.strip().casefold() == "powershell":
        raise ValueError("workspace.terminal.profile_name must be a nonempty name other than PowerShell")
    developer_shell = contract.get("developer_shell", False)
    if not isinstance(developer_shell, bool):
        raise ValueError("workspace.terminal.developer_shell must be true or false")
    architecture = contract.get("architecture", "amd64")
    if architecture not in TERMINAL_ARCHITECTURES:
        raise ValueError(f"workspace.terminal.architecture must be one of {list(TERMINAL_ARCHITECTURES)}")
    environment =require_mapping(contract.get("environment") or {}, "workspace.terminal.environment")
    for key, item in environment.items():
        if not key or key.casefold() == "path" or key.upper() in TERMINAL_RESERVED_VARIABLES or not isinstance(item, str):
            raise ValueError(
                f"workspace.terminal.environment cannot set {key!r}: values are strings, and PATH and "
                f"{', '.join(TERMINAL_RESERVED_VARIABLES)} are not allowed"
            )
    if not isinstance(terminal_cwd, str) or not terminal_cwd:
        raise ValueError("workspace.terminal needs workspace.terminal_cwd")
    steps = []
    if developer_shell:
        steps.append(
            "if (-not $env:VSCMD_VER) { "
            "$vsWhere=Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) "
            "'Microsoft Visual Studio/Installer/vswhere.exe'; $vsRoot=$null; "
            "if (Test-Path -LiteralPath $vsWhere) { $vsRoot=& $vsWhere -latest -products '*' -property installationPath "
            "| Select-Object -First 1 }; $devShell=$null; "
            "if ($vsRoot) { $devShell=Join-Path $vsRoot 'Common7/Tools/Launch-VsDevShell.ps1' }; "
            f"if ($devShell -and (Test-Path -LiteralPath $devShell)) {{ & $devShell -Arch {architecture} "
            f"-HostArch {architecture} -SkipAutomaticLocation }} "
            "else { Write-Warning 'Visual Studio Developer PowerShell was not found.' } }"
        )
    if venv is not None:
        steps.append(
            "$pythonActivate=Join-Path $env:PROJECT_PYTHON_VENV 'Scripts/Activate.ps1'; "
            "if (Test-Path -LiteralPath $pythonActivate) { & $pythonActivate } "
            "else { Write-Warning 'The project Python environment was not found.' }"
        )
    steps.append("Set-Location -LiteralPath $env:PROJECT_TERMINAL_ROOT")
    variables = {"PROJECT_TERMINAL_ROOT": terminal_cwd}
    if venv is not None:
        variables["PROJECT_PYTHON_VENV"] = venv
    variables.update(environment)
    profile = {"path": "powershell.exe", "args": ["-NoExit", "-ExecutionPolicy", "Bypass", "-Command", "; ".join(steps)]}
    return {
        WINDOWS_DEFAULT_PROFILE: name,
        WINDOWS_PROFILES: {name: profile, "PowerShell": {"source": "PowerShell"}},
        WINDOWS_TERMINAL_ENV: variables,
    }


def terminal_problems(settings: dict[str, Any], rendered: dict[str, Any]) -> list[str]:
    """List how the workspace settings differ from the Windows terminal profile the manifest declares."""
    problems = []
    name = rendered[WINDOWS_DEFAULT_PROFILE]
    if settings.get(WINDOWS_DEFAULT_PROFILE) != name:
        problems.append(f"default Windows profile is {settings.get(WINDOWS_DEFAULT_PROFILE)!r}, not {name!r}")
    profiles = settings.get(WINDOWS_PROFILES)
    for profile_name, profile in rendered[WINDOWS_PROFILES].items():
        if not isinstance(profiles, dict) or not same_value(profiles.get(profile_name), profile):
            problems.append(f"profile {profile_name!r} differs from the manifest declaration")
    variables = settings.get(WINDOWS_TERMINAL_ENV)
    for key, expected in rendered[WINDOWS_TERMINAL_ENV].items():
        if not isinstance(variables, dict) or variables.get(key) != expected:
            problems.append(f"terminal variable {key} is not {expected!r}")
    return problems


def lookup_setting(data: Any, key: str) -> tuple[bool, Any]:
    current = data
    for part in key.split("."):
        if not isinstance(current, dict) or part not in current:
            return False, None
        current = current[part]
    return True, current


def same_value(left: Any, right: Any) -> bool:
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def check_settings(report: Report, code: str, data: Any, contract: dict[str, Any], label: str) -> None:
    differences: list[str] = []
    for key, expected in contract.items():
        found, actual = lookup_setting(data, key)
        if not found:
            differences.append(f"{key} is missing")
        elif not same_value(actual, expected):
            differences.append(f"{key}: expected={expected!r}, actual={actual!r}")
    if differences:
        report.fail(code, f"{label} settings differ from the manifest: {differences}")
    else:
        report.pass_(code, f"all {len(contract)} manifest-declared {label} settings match")


def lexical_path(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(path))))


def lexically_within(root: str | Path, candidate: str | Path) -> bool:
    try:
        return os.path.commonpath((lexical_path(root), lexical_path(candidate))) == lexical_path(root)
    except ValueError:
        return False


def skill_link_location(root: Path, relative: str) -> Path:
    """Resolve where a skill link sits without following links; the link itself points outside the root. A link must
    be a skill folder directly in .claude/skills or .agents/skills, the folders Claude Code and Codex read project
    skills from; anywhere else, such as .codex/skills, it would load in neither."""
    candidate = Path(relative.replace("/", os.sep))
    if not relative.strip() or candidate.is_absolute():
        raise ValueError(f"skill link must be a nonempty project-relative path: {relative!r}")
    location = Path(os.path.abspath(root / candidate))
    if not lexically_within(root, location) or lexical_path(location) == lexical_path(root):
        raise ValueError(f"skill link escapes the context root: {relative}")
    folder = Path(os.path.relpath(location.parent, os.path.abspath(root))).as_posix()
    if folder not in SKILL_FOLDERS.values():
        raise ValueError(
            f"skill link {relative} is not a skill folder directly in .claude/skills or .agents/skills, where Claude "
            "Code and Codex read project skills, so it would load in neither"
        )
    if not is_within(root, location.parent):
        raise ValueError(f"skill link parent folder resolves outside the context root: {relative}")
    return location


# The folder in a project that each harness reads skills from.
SKILL_FOLDERS = {"claude": ".claude/skills", "codex": ".agents/skills"}
SKILL_SOURCE_KEYS = {"root", "harnesses", "include", "exclude"}


def expand_folder(value: str, label: str) -> Path:
    """An absolute folder, or one written as $NAME or $NAME/<rest> with an environment variable, such as $DEVSKILLS."""
    match = re.fullmatch(r"\$([A-Za-z_][A-Za-z0-9_]*)((?:[\\/].*)?)", value)
    if match:
        base = os.environ.get(match.group(1), "")
        if not os.path.isabs(base):
            raise ValueError(f"{label} names ${match.group(1)}, which is not set to an absolute folder")
        rest = match.group(2).strip("\\/")
        return Path(base) / rest if rest else Path(base)
    if not os.path.isabs(value):
        raise ValueError(f"{label} must be an absolute folder or start with $NAME: {value}")
    return Path(value)


def project_skill_links(manifest: dict[str, Any]) -> list[dict[str, str]]:
    """Every project skill link the manifest declares, as {link, target}: the skill_links entries, then for each
    skill_sources entry each skill folder in its root that holds SKILL.md, every one unless include names some and
    without the ones exclude names, in the skills folder of each harness it names (both when it names none). A link
    declared twice with different targets is refused."""
    links: dict[str, str] = {}

    def add(link: str, target: str) -> None:
        key = link.replace("\\", "/")
        if key in links and canonical(links[key]) != canonical(target):
            raise ValueError(f"skill link {key} is declared for both {links[key]} and {target}")
        links.setdefault(key, target)

    for value in require_list(manifest.get("skill_links") or [], "skill_links"):
        entry = require_mapping(value, "skill link")
        link, target = entry.get("link"), entry.get("target")
        if not isinstance(link, str) or not isinstance(target, str) or not target.strip():
            raise ValueError("each skill link needs string link and target fields")
        add(link, target)
    for value in require_list(manifest.get("skill_sources") or [], "skill_sources"):
        entry = require_mapping(value, "skill source")
        unknown = sorted(set(entry) - SKILL_SOURCE_KEYS)
        if unknown:
            raise ValueError(f"a skill source has unknown keys {unknown}; it takes {sorted(SKILL_SOURCE_KEYS)}")
        root_value = entry.get("root")
        if not isinstance(root_value, str) or not root_value.strip():
            raise ValueError("each skill source needs root, the folder that holds the skills")
        root = expand_folder(root_value, "skill source root")
        if not root.is_dir():
            raise ValueError(f"skill source root {root_value} is not a folder: {root}")
        harnesses = [str(item) for item in require_list(entry.get("harnesses") or list(SKILL_FOLDERS), "skill source harnesses")]
        if any(harness not in SKILL_FOLDERS for harness in harnesses):
            raise ValueError(f"skill source harnesses must name claude, codex or both: {harnesses}")
        include = [str(item) for item in require_list(entry.get("include") or [], "skill source include")]
        exclude = {str(item) for item in require_list(entry.get("exclude") or [], "skill source exclude")}
        available = sorted(path.name for path in root.iterdir() if path.is_dir() and (path / "SKILL.md").is_file())
        unknown_skills = [name for name in include if name not in available]
        if unknown_skills:
            raise ValueError(f"skill source {root_value} has no skill folder named {unknown_skills}")
        for name in include or available:
            if name not in exclude:
                for harness in harnesses:
                    add(f"{SKILL_FOLDERS[harness]}/{name}", str(root / name))
    return [{"link": link, "target": target} for link, target in links.items()]


# The hook file each harness reads, which setup writes for the clients in context.hook_clients.
HOOK_FILES = {"claude": ".claude/settings.local.json", "codex": ".codex/hooks.json"}
HOOK_CLIENTS = ("claude", "codex-cli", "codex-vscode")


def load_hook_checker() -> Any:
    """The skill's own check_hooks.py, never Python from the project being checked."""
    source = Path(__file__).resolve().parent / "context_management" / "check_hooks.py"
    spec = importlib.util.spec_from_file_location("setup_hooks", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"check_hooks.py is missing from {source.parent}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HOOK_CHECKER = load_hook_checker()
GIT_FLAG = HOOK_CHECKER.GIT_FLAG   # what check_hooks.py writes in a hook file that turns the Git blocks off
CLAUDE_SETTINGS_TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "claude-settings.template.json"


def git_blocks(manifest: dict[str, Any]) -> bool:
    """Whether agents are kept from Git and gh commands that change something: yes, unless git_blocks is false."""
    value = manifest.get("git_blocks", True)
    if not isinstance(value, bool):
        raise ValueError("git_blocks must be true or false")
    return value


def coderabbit_reviews(manifest: dict[str, Any]) -> bool:
    """Whether CodeRabbit reviews the project's pull requests: only when coderabbit_reviews is true."""
    value = manifest.get("coderabbit_reviews", False)
    if not isinstance(value, bool):
        raise ValueError("coderabbit_reviews must be true or false")
    return value


def git_denials() -> list[str]:
    """The Git and gh commands that Claude Code's settings refuse while the blocks are on, from the settings template."""
    return json.loads(CLAUDE_SETTINGS_TEMPLATE.read_text(encoding="utf-8"))["permissions"]["deny"]


def check_git_hook(report: Report, harness: str, relative: str, data: Any, manifest: dict[str, Any], root: Path) -> None:
    """Whether an installed hook file does to Git commands what the manifest's git_blocks says."""
    code, blocked = f"git_blocks_{harness}", manifest.get("git_blocks", True) is not False
    state = HOOK_CHECKER.git_hook(harness, data, root)
    # First the scripts: context_hooks.py loads git_guard.py whether the blocks are on or off.
    if problem := HOOK_CHECKER.git_scripts_problem(root / "context" / "scripts"):
        report.fail(code, f"{problem}, so the hook cannot do its work; copy the skill's scripts again with copy_tools.py")
    elif blocked != (state == "on"):
        flag, does = "" if blocked else f" {GIT_FLAG}", {
            "on": "still refuses Git changes", "off": "lets agents change Git",
            "none": "has no PreToolUse handler that runs this project's context_hooks.py, with its options, for every shell tool, so it refuses "
                    "no Git command"}
        report.fail(code, f"git_blocks is {json.dumps(blocked)} for this project, but {relative} {does[state]}; once the "
                          f"owner approves, run {hook_command(manifest)} --install {harness}{flag} --replace --apply")
    elif not blocked:
        report.skip(code, f"git_blocks is false in the manifest, so {harness} can commit, push and open pull requests")
    else:
        report.pass_(code, f"{relative} is set up to refuse Git and gh commands that change something; check_hooks.py checks "
                           "whether it fires")


def codex_home() -> Path:
    value = os.environ.get("CODEX_HOME")
    return Path(value) if value else Path(os.path.expanduser("~")) / ".codex"


def hook_command(manifest=None) -> str:
    """Run from the project root with the tools venv, retaining a symlink to its interpreter."""
    shell = ((manifest or {}).get("context") or {}).get("command_shell")
    if shell == "powershell" or (shell is None and os.name == "nt"):
        executable = "& '" + sys.executable.replace("'", "''") + "'"
    else:
        import shlex
        executable = shlex.quote(Path(sys.executable).as_posix())
    return f"{executable} -X utf8 -I -B context/scripts/check_hooks.py --project-root ."


def hook_harnesses(manifest: dict[str, Any], root: Path) -> list[str]:
    """The declared harnesses whose hooks the manifest asks for: those that context.hook_clients names or, with no list,
    all of them. So a project goes without hooks only when its manifest says so."""
    context = manifest.get("context") or {}
    clients, docs = context.get("hook_clients"), context.get("docs_folder")
    if clients is not None and (not isinstance(clients, list) or any(name not in HOOK_CLIENTS for name in clients)):
        raise ValueError("context.hook_clients must list clients from claude, codex-cli and codex-vscode")
    wanted = [harness for harness in HOOK_FILES if harness in (manifest.get("providers") or {})
              and (clients is None or any(name.startswith(harness) for name in clients))]
    if wanted and isinstance(docs, str) and canonical(root / docs) != canonical(root / "context"):
        raise ValueError(f"the hooks read context/ only, and context.docs_folder is {docs!r}: set context.hook_clients to "
                         "[] for a project without hooks, or keep its documents in context/")
    return wanted


def check_hook_setup(report: Report, manifest: dict[str, Any], root: Path, clients=None) -> None:
    """Each harness's hook file and Codex's trust in the project. A hook file that the manifest asks for and that is
    missing, runs no hook of ours or cannot be read fails. The trust is the owner's step after setup, so it is not run
    until it is given. check_hooks.py compares every handler and whether the hooks fire."""
    providers = manifest.get("providers") if isinstance(manifest.get("providers"), dict) else {}
    ignored = unselected(clients) if clients is not None else set()
    try:
        wanted, files = hook_harnesses(manifest, root), HOOK_FILES
    except ValueError as exc:
        report.fail("hook_clients", str(exc))
        wanted, files = [], {}
    for harness, relative in files.items():
        if harness not in providers:
            continue
        code, path = f"hooks_{harness}", root / relative
        if manifest.get("git_blocks", True) and not path.is_file() and harness not in wanted:
            report.warn(f"git_blocks_{harness}", f"the manifest asks for no {harness} hook, so " + (
                "only the deny entries in Claude's settings hold, and a Git command they do not name runs"
                if harness == "claude" else "nothing refuses a Git command that Codex runs"))
        if code in ignored:
            report.skip(code, "client outside the requested scope")
            continue
        flag = "" if manifest.get("git_blocks", True) else f" {GIT_FLAG}"
        install = (f"run {hook_command(manifest)} --install {harness}{flag} --apply (a request to initialize the project "
                   "covers it; at any other time the owner approves it first)")
        if not path.is_file():
            if harness in wanted:
                report.fail(code, f"{relative} is missing, so no {harness} hook runs and none refuses a Git command; {install}, "
                                  f"or leave {harness} out of context.hook_clients for a project without its hooks")
            else:
                report.skip(code, f"context.hook_clients asks for no {harness} hook")
            continue
        try:
            data = json.loads(path.read_bytes().decode("utf-8"))
        except OSError as exc:
            report.fail(code, f"cannot read {relative}: {exc}")
            continue
        except (UnicodeDecodeError, ValueError) as exc:
            report.fail(code, f"{relative} is not UTF-8 JSON without a byte order mark, so {harness} reads no hook from "
                              f"it ({exc}); {install}, which rewrites it")
            continue
        hooks = data.get("hooks") if isinstance(data, dict) else None
        if "context_hooks.py" in json.dumps(hooks or {}):   # without the hooks at session start, an agent gets no task and no rules
            missing = HOOK_CHECKER.missing_events(harness, data, root)
            if missing and harness in wanted:
                report.fail(code, f"{relative} does not run this project's context_hooks.py at {', '.join(missing)}; once the owner approves, run "
                                  f"{hook_command(manifest)} --install {harness}{flag} --replace --apply")
            else:
                report.pass_(code, f"{relative} runs context_hooks.py; check_hooks.py compares each handler and whether they fire")
            check_git_hook(report, harness, relative, data, manifest, root)
        elif harness in wanted:
            report.fail(code, f"{relative} holds no hook that runs context_hooks.py; {install}")
        else:
            report.skip(code, f"context.hook_clients asks for no {harness} hook")
    if "codex" not in providers:
        return
    if "codex_project_trust" in ignored:
        report.skip("codex_project_trust", "client outside the requested scope")
        return
    config = codex_home() / "config.toml"
    effect = ("Codex ignores the project's .codex/config.toml and .codex/hooks.json until the project is trusted, so "
              "the writable roots, TEMP and TMP checked above are not in effect yet")
    try:
        projects = tomllib.loads(config.read_text(encoding="utf-8")).get("projects", {})
    except FileNotFoundError:
        report.not_run("codex_project_trust", f"{config} does not exist yet. {effect}: trust the project when Codex first opens it")
        return
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        report.not_run("codex_project_trust", f"{config} could not be read ({exc}), so the project's trust is unknown. {effect}")
        return
    here = os.path.normcase(os.path.normpath(str(root)))
    trusted = isinstance(projects, dict) and any(
        isinstance(entry, dict) and entry.get("trust_level") == "trusted"
        and os.path.normcase(os.path.normpath(str(path))) == here
        for path, entry in projects.items()
    )
    if trusted:
        report.pass_("codex_project_trust", f"{config} trusts the project, so Codex reads its .codex settings and hooks")
    else:
        report.not_run("codex_project_trust", f"{config} does not trust the project. {effect}: trust the project in Codex")


# Where the launcher looks for Code.exe after launcher.code_exe: beside the code.cmd that PATH finds, then the per-user
# and the system installation folders.
LAUNCHER_FINDERS = (
    "if not defined VSCODE_EXE for /f \"delims=\" %%I in ('where code.cmd 2^>nul') do if exist \"%%~dpI..\\Code.exe\" "
    "set \"VSCODE_EXE=%%~dpI..\\Code.exe\"",
    'if not defined VSCODE_EXE if exist "%LOCALAPPDATA%\\Programs\\Microsoft VS Code\\Code.exe" '
    'set "VSCODE_EXE=%LOCALAPPDATA%\\Programs\\Microsoft VS Code\\Code.exe"',
    'if not defined VSCODE_EXE if exist "%ProgramFiles%\\Microsoft VS Code\\Code.exe" '
    'set "VSCODE_EXE=%ProgramFiles%\\Microsoft VS Code\\Code.exe"',
)
LAUNCHER_CODE_EXE = re.compile(r"(?:[A-Za-z]:\\|%[A-Za-z_][A-Za-z0-9_]*%\\)[^\"%\r\n]*\\Code\.exe", re.IGNORECASE)


def launcher_relative(value: Any) -> str:
    """A path beside the launcher as a CMD file writes it: with backslashes, and a % of its own doubled, since CMD would
    otherwise read %NAME% in a folder's name as a variable."""
    return str(value).replace("/", "\\").replace("%", "%%")


def launcher_code_exe(contract: dict[str, Any]) -> str:
    """launcher.code_exe as the launcher writes it: empty when it is null or left out, or else a Windows path to
    Code.exe, absolute or starting with a %NAME%\\ variable that CMD expands when the launcher runs, such as a portable
    VS Code that is not on PATH."""
    value = contract.get("code_exe")
    if value is None:
        return ""
    if not isinstance(value, str) or not LAUNCHER_CODE_EXE.fullmatch(value):
        raise ValueError(
            f"launcher.code_exe is {value!r}; give null, or a path to Code.exe that is absolute or starts with %NAME%\\, "
            "with no quotes or other % signs"
        )
    return value


def create_directory_link(link: Path, target: Path) -> None:
    """Create a directory junction on Windows, or a directory symbolic link elsewhere."""
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


EXPANDED_BEGIN = re.compile(r"^<!-- agents-file begin .*-->\s*$")
EXPANDED_END = re.compile(r"^<!-- agents-file end .*-->\s*$")


def without_expanded_copies(text: str) -> str:
    """The text without the copies agents_files.py expanded from other repositories. Lines are split on any line
    ending, so a CRLF router is read the same; a marker inside a fenced code block is an example, not a marker."""
    lines = text.splitlines()
    fenced: set[int] = set()
    for start, end, _ in markdown_fences(lines):
        fenced.update(range(start, len(lines) if end is None else end + 1))
    kept, inside = [], False
    for index, line in enumerate(lines):
        if inside:
            inside = not (index not in fenced and EXPANDED_END.match(line))
        elif index not in fenced and EXPANDED_BEGIN.match(line):
            inside = True
        else:
            kept.append(line)
    return "\n".join(kept)


def markdown_link_targets(text: str, router: Path, root: Path) -> set[str]:
    """The router's local link targets, leaving out the copies agents_files.py expanded from other repositories,
    whose links belong to their own repository."""
    visible_lines = visible_markdown_lines(without_expanded_copies(text))
    targets: set[str] = set()
    for match in INLINE_MARKDOWN_LINK.finditer("\n".join(visible_lines)):
        destination = (match.group(1) or match.group(2)).split("#", 1)[0]
        if not destination or "://" in destination or destination.startswith(("mailto:", "#")):
            continue
        candidate = Path(destination.replace("/", os.sep))
        if candidate.is_absolute():
            raise ValueError(f"router contains an absolute local link: {destination}")
        resolved = Path(os.path.abspath(router.parent / candidate))
        if not is_within(root, resolved):
            raise ValueError(f"router link escapes the context root: {destination}")
        targets.add(canonical(resolved))
    return targets


RETIRED_KEYS = ("features_index", "feature_documents", "issue_records")


def retired_keys(context: dict[str, Any]) -> list[str]:
    """The manifest keys of the retired feature and issue record systems that a context still declares."""
    retired = [f"context.{key}" for key in RETIRED_KEYS if key in context]
    documents = context.get("documents")
    if isinstance(documents, dict) and "workspace_feature" in documents:
        retired.append("context.documents.workspace_feature")
    return retired


def check_main_documents(root: Path, context: dict[str, Any], inputs: Inputs, report: Report) -> None:
    """The project's main documents of each tree tool live in context.docs_folder; each tool's own lint checks its
    documents, and every router links every main document."""
    retired = retired_keys(context)
    value = context.get("docs_folder")
    docs = None
    if not isinstance(value, str) or not value.strip() or os.path.isabs(value):
        problem = f"context.docs_folder must name the folder, relative to the context root, of {MAIN_NAMES}"
    else:
        try:
            docs = project_path(root, value)
            problem = "" if docs.is_dir() else f"the documents folder {value} is missing"
        except ValueError as exc:
            problem = str(exc)
    if retired:
        problem = "; ".join(filter(None, [problem, f"remove the retired {', '.join(retired)}: the documents in context.docs_folder replace them"]))
    if problem:
        report.fail("docs_folder", problem)
    else:
        report.pass_("docs_folder", f"{value} holds {MAIN_NAMES}")
    if docs is None or not docs.is_dir():
        return
    home = Path(os.path.realpath(root))
    folder = Path(os.path.realpath(docs))
    homes = []
    for kind, lint in TREE_LINTS.items():
        name = main_name(lint)
        homes.append(docs / name)
        if not (folder / name).is_file():
            report.fail(f"{kind}_documents", f"{value}/{name} is missing; create it with {lint.TOOL_FILE} and the call {json.dumps(create_call(lint))}")
            continue
        lines: list[str] = []
        if lint.lint(home, folder, out=lines.append):
            report.fail(f"{kind}_documents", "\n".join(line.removeprefix("FAILED").strip() for line in lines if line.startswith("FAILED")))
        else:
            report.pass_(f"{kind}_documents", f"{lint.TOOL_FILE} documents lint clean: {lines[-1].removeprefix('SUMMARY').strip()}")
    try:
        # A router that imports another gets these links with the import, so only full routers are read.
        imports = router_imports(context)
        full = [name for name in require_mapping(context.get("router_targets"), "context.router_targets") if name not in imports]
        links = {}
        for relative in full:
            router = project_path(root, relative)
            links[relative] = markdown_link_targets(inputs.read(router).decode("utf-8"), router, root)
        existing = [path for path in homes if path.is_file()]
        if len(full) > 1 and context.get("router_parity") is None:
            # Each agent has its own context, so one agent's router can leave out a document another one routes.
            missing = [path.name for path in existing if not any(canonical(path) in found for found in links.values())]
            passed = f"the routers differ, and between them they link {MAIN_NAMES}"
        else:
            missing = [f"{relative} -> {path.name}" for relative, found in links.items() for path in existing if canonical(path) not in found]
            passed = f"every router links {MAIN_NAMES}"
        if missing:
            report.fail("main_document_routes", f"routers need links to the main documents: {missing}")
        else:
            report.pass_("main_document_routes", passed)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        report.fail("main_document_routes", str(exc))


OWN_SECTIONS = ("Current Objectives", "Resume State")  # each agent's own, unless context.router_parity names others


def router_imports(context: dict[str, Any]) -> dict[str, str]:
    """Each router that imports another one's shared sections instead of repeating them, with the router it imports."""
    imports = require_mapping(context.get("router_imports") or {}, "context.router_imports")
    if not imports:
        return {}
    targets = require_mapping(context.get("router_targets"), "context.router_targets")
    parity = require_mapping(context.get("router_parity") or {}, "context.router_parity")
    repeating = require_list(parity.get("routers") or [], "context.router_parity.routers")
    for router, source in imports.items():
        if not isinstance(source, str) or router not in targets or source not in targets:
            raise ValueError(f"context.router_imports: {router} and the router it imports, {source}, must both be in context.router_targets")
        if source in imports:
            raise ValueError(f"context.router_imports: {router} imports {source}, which itself imports another router")
        if router in repeating:
            raise ValueError(f"{router} cannot be in both context.router_imports and context.router_parity.routers: "
                             "it either imports the shared sections or repeats them")
        if re.search(r"\s", source):
            raise ValueError(f"context.router_imports: an import ends at the first space, so {source!r} cannot be imported")
    return dict(imports)


def import_line(router: Path, source: Path) -> str:
    """The line that imports source into router. Gemini CLI puts the file's text in its place, and Antigravity, which
    loads both files by itself, reads it as a mention of the file."""
    return "@./" + os.path.relpath(source, router.parent).replace(os.sep, "/")


def imported_files(text: str, router: Path) -> list[str]:
    """The files Gemini CLI would put into a router's text. Like Gemini CLI, this skips code but not comments. Its import code
    knows code by backticks alone, so an import between ~~~ lines counts."""
    plain = re.sub(r"(`+)[\s\S]*?\1", lambda code: "`" * len(code.group()), text)
    return [canonical(router.parent / word) for word in re.findall(r"(?<!\S)@([./A-Za-z]\S*)", plain)]


def import_problems(root: Path, router_name: str, source_name: str, own: list[str], inputs: Inputs) -> list[str]:
    """What keeps a router from adding only its own sections to the shared ones it imports."""
    router, source = project_path(root, router_name), project_path(root, source_name)
    absent = [name for name, path in ((router_name, router), (source_name, source)) if not path.is_file()]
    if absent:
        return [f"{name} is missing" for name in absent]
    text = inputs.read(router).decode("utf-8")
    line = import_line(router, source)
    count = imported_files(text, router).count(canonical(source))
    problems = []
    if count != 1 or line not in [item.strip() for item in visible_markdown_lines(text)]:
        problems.append(f"{router_name} must import {source_name} once, with the line {line} outside code and comments "
                        f"(imports found: {count})")
    names = [name for name, _ in router_sections(text)]
    shared = [name for name, _ in router_sections(inputs.read(source).decode("utf-8")) if name not in own]
    problems.extend(f"{router_name} lacks its own section {name!r}" for name in own if name not in names)
    problems.extend(f"{router_name} repeats the shared section {name!r}, which would load twice" for name in names if name in shared)
    return problems


def cli_only(manifest: dict[str, Any]) -> bool:
    """Old manifests describe a full workspace. Hook selection is independent of the project layout."""
    context = manifest["context"]
    mode = context.get("project_mode", "full")
    if mode not in ("full", "codex-cli"):
        raise ValueError("context.project_mode must be full or codex-cli")
    if mode == "full":
        return False
    if (set(manifest["providers"]) != {"codex"} or manifest["launcher"].get("enabled") is not False
            or context.get("hook_clients") not in ([], ["codex-cli"])
            or set(require_mapping(context.get("router_targets"), "router targets")) != {"AGENTS.md"}):
        raise ValueError("codex-cli requires only Codex, AGENTS.md, no launcher and CLI hooks or no hooks")
    return True


def shown_name(folder: str, prefix: str) -> str:
    """A project's name as its window title, launcher and documents show it: the folder's name without the owner's prefix."""
    return folder.removeprefix(prefix) or folder


def machine_problems():
    """Inspect configuration without executing a recorded interpreter."""
    problems = []
    for key in ("DEVROOT", "DEVSKILLS", "DEVTOOLS"):
        value = os.environ.get(key, "")
        if not value or not Path(value).is_absolute() or not Path(value).is_dir():
            problems.append(f"{key} is missing or not an absolute directory")
    tools = os.environ.get("DEVTOOLS")
    if tools and Path(tools).is_absolute():
        marker = Path(tools) / "cm-setup" / "tools-venv.txt"
        venv = Path(tools) / "Python" / "venvs" / "cm"
        try:
            if marker.exists():
                venv = Path(marker.read_text(encoding="utf-8-sig").strip())
            if not venv.is_absolute() or not (venv / "pyvenv.cfg").is_file():
                problems.append(f"missing tools venv or invalid selection at {marker}")
            elif not same_path(sys.prefix, venv):
                problems.append(f"run this check with the selected tools venv {venv}, currently {sys.prefix}")
        except (OSError, ValueError) as error:
            problems.append(f"cannot read {marker}: {error}")
    return problems


def combined_checks(report, root, clients):
    problems = machine_problems()
    for client in clients:
        if client == "codex-cli" and not shutil.which("codex"):
            problems.append("codex is missing from PATH for the requested CLI")
    if problems:
        report.fail("machine_setup", "; ".join(problems) + ". Run master setup detection first")
    else:
        report.pass_("machine_setup", "roots and selected tools interpreter match")
    if "manifest_json" in report.failed_codes or not root.is_dir():
        report.not_run("live_hooks", "repair the manifest and project root first")
        return
    for status, name, detail, fix in HOOK_CHECKER.check(root, clients):
        code = "live_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
        report.add({"PASS": "passed", "FAIL": "failed", "WARN": "not-run"}[status], code,
                   detail + (f". Next: {fix}" if fix else ""))


def unselected(clients):
    ignored = set()
    if "claude" not in clients:
        ignored.add("hooks_claude")
    if not any(client.startswith("codex") for client in clients):
        ignored.update(("hooks_codex", "codex_project_trust"))
    return ignored


def incomplete(report, clients):
    ignored = unselected(clients) | {"terminal_runtime", "setup_idempotence"}
    return any(row.status in ("failed", "not-run") and row.code not in ignored for row in report.checks)


def validate_setup(manifest_path: Path, project_root: Path, clients=None) -> Report:
    report = Report()
    # Reported here rather than by main, so the validation setup runs after --apply counts the same checks.
    report.pass_("python_version", f"validator ran with Python {sys.version.split()[0]}")
    inputs = Inputs()
    root = Path(os.path.abspath(project_root))

    manifest = load_json(manifest_path, "setup manifest", inputs, report, "manifest_json")
    if manifest is None:
        inputs.unchanged(report)
        return report

    try:
        manifest = require_mapping(manifest, "setup manifest")
        compare(report, "manifest_schema", manifest.get("schema_version"), 4, "manifest schema version is supported")
        project = require_mapping(manifest.get("project"), "project")
        paths = require_mapping(manifest.get("paths"), "paths")
        workspace_contract = require_mapping(manifest.get("workspace"), "workspace")
        providers = require_mapping(manifest.get("providers"), "providers")
        context = require_mapping(manifest.get("context"), "context")
        launcher_contract = require_mapping(manifest.get("launcher"), "launcher")
        path_policy = require_mapping(manifest.get("path_policy"), "path_policy")
        preservation = require_mapping(manifest.get("preservation"), "preservation")
        router_imports(context)
        blocked = git_blocks(manifest)
        coderabbit_reviews(manifest)
        cli = cli_only(manifest)
        if cli:
            if clients and set(clients) != {"codex-cli"}:
                raise ValueError("a codex-cli project can verify only the Codex CLI")
            if clients is None:
                clients = context["hook_clients"]
    except ValueError as exc:
        report.fail("manifest_shape", str(exc))
        inputs.unchanged(report)
        return report
    report.pass_("manifest_shape", "required manifest sections are objects")

    try:
        context_root = str(project.get("context_root", ""))
        source = str(project.get("source_root", ""))
        name_prefix = project.get("name_prefix")
        auxiliaries = require_list(project.get("auxiliary_roots", []), "project.auxiliary_roots")
        if not context_root or not source:
            raise ValueError("project.context_root and project.source_root must be nonempty")
        if not isinstance(name_prefix, str):
            raise ValueError("project.name_prefix must be a string; use an empty string for the public default")
        context_canonical = canonical(context_root)
        source_canonical = canonical(source)
        auxiliary_values = [str(value) for value in auxiliaries]
        auxiliary_canonical = canonical_list(auxiliary_values)
        duplicated_auxiliaries = sorted({path for path in auxiliary_canonical if auxiliary_canonical.count(path) > 1})
        role_collisions = sorted(
            path for path in set(auxiliary_canonical) if path in {context_canonical, source_canonical}
        )
        if duplicated_auxiliaries or role_collisions:
            raise ValueError(
                "auxiliary roots must each be listed once and differ from the context and source roots; "
                f"duplicates={duplicated_auxiliaries}, role_collisions={role_collisions}"
            )
        expected_roots = [context_root]
        if source_canonical != context_canonical:
            expected_roots.append(source)
        expected_roots.extend(auxiliary_values)
        declared_order = require_list(workspace_contract.get("folder_order", []), "workspace.folder_order")
    except ValueError as exc:
        root_error = str(exc)
        if "auxiliary roots" in root_error:
            root_code = "manifest_auxiliary_roots"
        elif "name_prefix" in root_error:
            root_code = "project_name_prefix"
        else:
            root_code = "manifest_root_fields"
        report.fail(root_code, root_error)
        inputs.unchanged(report)
        return report
    compare(report, "project_root", canonical(root), canonical(context_root), "--project-root matches project.context_root")
    folder_name = Path(context_root).name
    if name_prefix and not folder_name.startswith(name_prefix):
        report.fail("project_name_prefix", f"project.name_prefix is {name_prefix!r}, but the project folder "
                    f"{folder_name!r} does not start with it")
    else:
        report.pass_("project_name_prefix", f"the project folder {folder_name!r} starts with project.name_prefix "
                     f"{name_prefix!r}" if name_prefix else "the project folder has no name prefix")
    shown = {"workspace.window_title": workspace_contract.get("window_title"), "paths.launcher": paths.get("launcher")}
    repeated = [name for name, value in shown.items() if name_prefix and isinstance(value, str)
                and value.startswith((name_prefix, f"open_{name_prefix}"))]
    if repeated:
        report.warn("project_prefix_shown", f"{' and '.join(repeated)} repeat the prefix {name_prefix!r}, which belongs to the "
                    f"project folder only; use {shown_name(folder_name, name_prefix)!r}")
    compare(
        report,
        "manifest_root_order",
        canonical_list(declared_order),
        canonical_list(expected_roots),
        "the manifest lists the context root, a separate source root and the approved auxiliary roots, in that order",
    )
    missing_topology_roots = [value for value in expected_roots if not Path(os.path.abspath(value)).is_dir()]
    if missing_topology_roots:
        report.fail("topology_roots_exist", f"declared roots are missing or are not folders: {missing_topology_roots}")
    else:
        report.pass_("topology_roots_exist", "every declared root exists as a folder")
    required_providers = ("codex",) if cli else ("claude", "codex")
    missing_provider_contracts = [name for name in required_providers if not isinstance(providers.get(name), dict)]
    if missing_provider_contracts:
        report.fail("manifest_provider_contracts", f"the manifest needs a providers object for each harness; missing: {missing_provider_contracts}")
    else:
        report.pass_("manifest_provider_contracts", "each selected provider has a configuration object")

    try:
        workspace_path = None if cli else project_path(root, str(paths["workspace"]))
        claude_path = None if cli else project_path(root, str(paths["claude_settings"]))
        codex_path = project_path(root, str(paths["codex_config"]))
        launcher_enabled = launcher_contract.get("enabled")
        if not isinstance(launcher_enabled, bool):
            raise ValueError("launcher.enabled must be a boolean")
        launcher_path: Path | None = None
        if launcher_enabled:
            launcher_value = paths.get("launcher")
            if not isinstance(launcher_value, str) or not launcher_value.strip():
                raise ValueError("enabled launcher requires paths.launcher")
            launcher_path = project_path(root, launcher_value)
    except (KeyError, ValueError) as exc:
        report.fail("launcher_path" if "launcher" in str(exc) else "configured_paths", str(exc))
        inputs.unchanged(report)
        return report
    report.pass_("configured_paths", "the settings files and any enabled launcher are inside the context root")

    workspace = None if cli else load_json(workspace_path, "VS Code workspace", inputs, report, "workspace_json")
    claude = None if cli else load_json(claude_path, "Claude settings", inputs, report, "claude_json")
    codex = load_toml(codex_path, inputs, report)

    workspace_raw = ""
    claude_raw = ""
    codex_raw = ""
    launcher_raw = ""
    workspace_folders: dict[str, Path] = {}
    workspace_folder_roots: list[str] = list(expected_roots) if cli else []
    if cli:
        try:
            choice = python_venv(workspace_contract)
            if choice == VENV_ASK:
                report.fail("python_venv", "select the project venv before setup")
            elif choice:
                names = require_list(workspace_contract.get("folder_names"), "workspace.folder_names")
                roots = {str(name): Path(str(path)) for name, path in zip(names, declared_order, strict=True)}
                folder = Path(expand_workspace_value(choice["path"], roots))
                if (folder / "pyvenv.cfg").is_file() and Path(venv_interpreter(str(folder))).is_file():
                    report.pass_("python_venv", f"project interpreter exists in {folder}")
                else:
                    report.fail("python_venv", f"missing project venv or interpreter at {folder}")
        except ValueError as exc:
            report.fail("python_venv", str(exc))
    if workspace is not None:
        try:
            workspace_raw = inputs.read(workspace_path).decode("utf-8")
            workspace = require_mapping(workspace, "workspace file")
            folder_entries = require_list(workspace.get("folders"), "workspace.folders")
            actual_roots: list[str] = []
            actual_names: list[str] = []
            seen_folder_names: set[str] = set()
            for entry_value in folder_entries:
                entry = require_mapping(entry_value, "workspace folder")
                name = str(entry["name"])
                folded_name = name.strip().casefold()
                if not folded_name or folded_name in seen_folder_names:
                    raise ValueError(f"workspace folder names must be nonempty and unique: {name!r}")
                seen_folder_names.add(folded_name)
                resolved = Path(os.path.abspath(workspace_path.parent / str(entry["path"])))
                actual_names.append(name)
                actual_roots.append(canonical(resolved))
                workspace_folders[name] = resolved
            workspace_folder_roots = list(actual_roots)
            expected_canonical = canonical_list(declared_order)
            compare(report, "workspace_root_order", actual_roots, expected_canonical, "the workspace folders resolve to the manifest's roots, in its order")
            authorized = canonical_set(expected_roots)
            unexpected = [value for value in actual_roots if value not in authorized]
            if unexpected:
                report.fail("workspace_authorized_roots", f"the workspace has roots the manifest does not approve: {unexpected}")
            elif len(actual_roots) != len(expected_roots):
                report.fail("workspace_authorized_roots", "the workspace has a different number of roots than the manifest approves")
            else:
                report.pass_("workspace_authorized_roots", "the workspace holds only the context root, a separate source root and the approved auxiliary roots")
            compare(
                report,
                "workspace_folder_names",
                actual_names,
                require_list(workspace_contract.get("folder_names", []), "workspace.folder_names"),
                "workspace folder names match the manifest",
            )
            settings = require_mapping(workspace.get("settings"), "workspace.settings")
            compare(report, "window_title", settings.get("window.title"), workspace_contract.get("window_title"), "window title has the manifest identity")
            terminal_value = settings.get("terminal.integrated.cwd")
            compare(report, "terminal_cwd_value", terminal_value, workspace_contract.get("terminal_cwd"), "terminal cwd setting matches the manifest")
            file_eol_expected = workspace_contract.get("file_eol")
            if file_eol_expected != "\n":
                report.fail("workspace_file_eol_policy", "workspace.file_eol must select LF as the portable default")
            else:
                report.pass_("workspace_file_eol_policy", "manifest selects LF as the portable text default")
                compare(
                    report,
                    "workspace_file_eol",
                    settings.get("files.eol"),
                    file_eol_expected,
                    "VS Code files.eol matches the manifest LF default",
                )
            try:
                terminal_resolved = expand_workspace_value(str(terminal_value), workspace_folders)
                terminal_expected = workspace_contract.get("terminal_cwd_resolved")
                if not isinstance(terminal_expected, str) or not terminal_expected:
                    raise ValueError("workspace.terminal_cwd_resolved must be a nonempty path")
                compare(report, "terminal_cwd_resolved", canonical(terminal_resolved), canonical(terminal_expected), "the terminal folder resolves to the manifest's path")
            except ValueError as exc:
                report.fail("terminal_cwd_resolved", str(exc))
            venv: Any = None
            try:
                venv = python_venv(workspace_contract)
            except ValueError as exc:
                report.fail("python_venv", str(exc))
                venv = False
            python_expected = None
            if venv is False:
                pass
            elif venv == VENV_ASK:
                report.fail("python_venv", "workspace.python_venv is undecided; run initialize-project.py, which asks "
                            "the owner for an existing venv or a new one and records the answer")
            elif venv is None:
                report.skip("python_venv", "manifest gives the project no Python environment")
            else:
                try:
                    venv_folder = Path(expand_workspace_value(venv["path"], workspace_folders))
                except ValueError as exc:
                    report.fail("python_venv", str(exc))
                else:
                    python_expected = venv_interpreter(str(venv_folder))   # expanded, as the workspace value is
                    if ((venv_folder / "pyvenv.cfg").is_file() and os.name == "nt"
                            and workspace_contract.get("terminal") is not None
                            and not (venv_folder / "Scripts" / "Activate.ps1").is_file()):
                        # The Windows terminal profile activates the venv with this script, as setup requires.
                        report.fail("python_venv", f"the project's venv has no Scripts/Activate.ps1, which the "
                                    f"workspace.terminal profile runs: {venv_folder}; remake it with python -m venv "
                                    "or give another venv's folder")
                    elif (venv_folder / "pyvenv.cfg").is_file():
                        report.pass_("python_venv", f"the project's venv exists: {venv_folder}")
                    else:
                        report.fail("python_venv", f"the project's venv is missing: {venv_folder} holds no pyvenv.cfg"
                                    + ("" if venv["create"] else "; set create to true and setup makes it"))
            if python_expected is None:
                report.skip("python_path_resolved", "the manifest names no venv to check")
                report.skip("python_interpreter_exists", "the manifest names no venv to check")
            else:
                python_value = str(settings.get("python.defaultInterpreterPath", ""))
                try:
                    python_resolved = named_interpreter(expand_workspace_value(python_value, workspace_folders))
                    compare(
                        report,
                        "python_path_resolved",
                        interpreter_path(python_resolved),
                        interpreter_path(python_expected),
                        "the workspace's Python path resolves to the manifest's interpreter",
                    )
                    if Path(python_resolved).is_file():
                        report.pass_("python_interpreter_exists", f"configured interpreter exists: {python_resolved}")
                    else:
                        report.fail("python_interpreter_exists", f"configured interpreter is missing: {python_resolved}")
                except ValueError as exc:
                    report.fail("python_path_resolved", str(exc))
            activation_expected = workspace_contract.get("automatic_python_activation")
            if activation_expected is None:
                report.skip("python_auto_activation", "manifest does not select an automatic Python activation policy")
            elif not isinstance(activation_expected, bool):
                report.fail("python_auto_activation", "workspace.automatic_python_activation must be null or a boolean")
            else:
                compare(
                    report,
                    "python_auto_activation",
                    settings.get("python.terminal.activateEnvironment"),
                    activation_expected,
                    "automatic Python activation matches the manifest",
                )
            exclusions = require_mapping(settings.get("search.exclude", {}), "settings.search.exclude")
            try:
                # Each project skill link is excluded on its own, because search would follow it into the skill.
                link_exclusions = [entry["link"] for entry in project_skill_links(manifest)]
            except ValueError:
                link_exclusions = []  # the skill_links check reports the manifest's problem
            missing_exclusions = [
                item
                for item in [
                    *require_list(workspace_contract.get("required_search_exclusions", []), "workspace.required_search_exclusions"),
                    *link_exclusions,
                ]
                if exclusions.get(item) is not True
            ]
            if missing_exclusions:
                report.fail("search_exclusions", f"required search exclusions are absent or false: {missing_exclusions}")
            else:
                report.pass_("search_exclusions", "every search exclusion the manifest requires, and one for each skill link, is on")
            try:
                terminal_settings = render_terminal(workspace_contract.get("terminal"), workspace_contract.get("terminal_cwd"),
                                                    venv["path"] if isinstance(venv, dict) else None)
            except ValueError as exc:
                report.fail("workspace_terminal", str(exc))
            else:
                if terminal_settings is None and os.name == "nt" and WINDOWS_DEFAULT_PROFILE not in settings:
                    report.warn("workspace_terminal", "no Windows terminal profile is set up, so terminals open "
                                "without the project's Python environment; add one with "
                                "scripts/setup_tasks/set_terminal.py, or declare workspace.terminal in the manifest")
                elif terminal_settings is None:
                    report.skip("workspace_terminal", "manifest declares no Windows terminal profile")
                elif problems := terminal_problems(settings, terminal_settings):
                    report.fail("workspace_terminal", "; ".join(problems))
                else:
                    report.pass_(
                        "workspace_terminal",
                        f"Windows terminal profile {terminal_settings[WINDOWS_DEFAULT_PROFILE]!r} matches the manifest",
                    )
        except (KeyError, TypeError, ValueError) as exc:
            report.fail("workspace_folder_names" if "workspace folder names" in str(exc) else "workspace_contract", str(exc))

    claude_contract = providers.get("claude")
    if claude is not None and isinstance(claude_contract, dict):
        try:
            claude_raw = inputs.read(claude_path).decode("utf-8")
            permissions = require_mapping(claude.get("permissions"), "Claude permissions")
            env = require_mapping(claude.get("env"), "Claude env")
            actual_roots = require_list(permissions.get("additionalDirectories"), "Claude additionalDirectories")
            expected_access = require_list(claude_contract.get("access_roots"), "Claude manifest access_roots")
            compare_unique_path_set(report, "claude_access", actual_roots, expected_access, "Claude's access roots match providers.claude")
            compare_with_workspace(report, "claude_workspace_folders", "Claude", actual_roots, workspace_folder_roots)
            actual_temp = env.get("CLAUDE_CODE_TMPDIR")
            expected_temp = claude_contract.get("temp_dir")
            if not isinstance(actual_temp, str) or not actual_temp.strip() or not isinstance(expected_temp, str) or not expected_temp.strip():
                raise ValueError("Claude's temp folder must be set in its settings and in the manifest")
            compare(report, "claude_temp", canonical(actual_temp), canonical(expected_temp), "Claude temp directory matches the manifest")
            compare(report, "claude_write_block", permissions.get("blockWritesOutsideWorkingDirectories"), claude_contract.get("block_writes_outside"), "whether Claude blocks writes outside its access roots matches the manifest")
            actual_denials = require_list(permissions.get("deny"), "Claude deny")
            required_denials = require_list(claude_contract.get("required_denials"), "Claude required_denials")
            wanted_denials = [*required_denials, *(git_denials() if blocked else [])]
            missing_denials = [item for item in wanted_denials if item not in actual_denials]
            if missing_denials:
                shown = ", ".join(missing_denials[:4]) + (f" and {len(missing_denials) - 4} more" if len(missing_denials) > 4 else "")
                report.fail("claude_git_denials", f"Claude's settings lack {len(missing_denials)} of the {len(wanted_denials)} "
                            f"denials this project needs: {shown}. The skill's scripts/setup_tasks/set_git_blocks.py adds the Git "
                            "blocks; only a manifest with git_blocks set to false goes without them")
            elif not blocked:
                report.skip("claude_git_denials", "git_blocks is false in the manifest, so Claude's settings need not stop agents "
                            f"from changing Git; the {len(required_denials)} other denials the manifest requires are there")
            else:
                report.pass_("claude_git_denials", f"Claude's settings hold all {len(wanted_denials)} denials this project needs, "
                             "the Git blocks among them")
            try:
                claude_settings = settings_contract(claude_contract.get("settings"), "providers.claude.settings", MANAGED_CLAUDE_SETTINGS)
                if claude_settings is None:
                    report.skip("claude_settings_values", "manifest declares no additional Claude settings")
                else:
                    check_settings(report, "claude_settings_values", claude, claude_settings, "Claude")
            except ValueError as exc:
                report.fail("claude_settings_values", str(exc))
        except (TypeError, ValueError) as exc:
            report.fail("claude_contract", str(exc))
    elif claude is not None:
        report.fail("claude_contract", "providers.claude must be an object")

    codex_contract = providers.get("codex")
    if codex is not None and isinstance(codex_contract, dict):
        try:
            codex_raw = inputs.read(codex_path).decode("utf-8")
            sandbox = require_mapping(codex.get("sandbox_workspace_write"), "Codex sandbox_workspace_write")
            shell_set = require_mapping(
                require_mapping(codex.get("shell_environment_policy"), "Codex shell_environment_policy").get("set"),
                "Codex shell_environment_policy.set",
            )
            actual_roots = require_list(sandbox.get("writable_roots"), "Codex writable_roots")
            expected_access = require_list(codex_contract.get("access_roots"), "Codex manifest access_roots")
            compare_unique_path_set(report, "codex_access", actual_roots, expected_access, "Codex's writable roots match providers.codex")
            compare_with_workspace(report, "codex_workspace_folders", "Codex", actual_roots, workspace_folder_roots)
            exclude_tmpdir_expected = codex_contract.get("exclude_tmpdir_env_var")
            if not isinstance(exclude_tmpdir_expected, bool):
                raise ValueError("Codex manifest exclude_tmpdir_env_var must be a boolean")
            compare(
                report,
                "codex_exclude_tmpdir_env",
                sandbox.get("exclude_tmpdir_env_var"),
                exclude_tmpdir_expected,
                "Codex's exclude_tmpdir_env_var matches the manifest",
            )
            if "exclude_slash_tmp" in codex_contract:   # a manifest from before the key says nothing about /tmp
                if not isinstance(codex_contract["exclude_slash_tmp"], bool):
                    raise ValueError("Codex manifest exclude_slash_tmp must be a boolean")
                compare(report, "codex_exclude_slash_tmp", sandbox.get("exclude_slash_tmp"), codex_contract["exclude_slash_tmp"],
                        "Codex's exclude_slash_tmp matches the manifest")
            configured_temp = shell_set.get("TEMP")
            configured_tmp = shell_set.get("TMP")
            manifest_temp = codex_contract.get("temp_dir")
            if (
                not isinstance(configured_temp, str)
                or not configured_temp.strip()
                or not isinstance(configured_tmp, str)
                or not configured_tmp.strip()
                or not isinstance(manifest_temp, str)
                or not manifest_temp.strip()
            ):
                raise ValueError("Codex's TEMP and TMP settings and the manifest's temp folder must be set")
            expected_temp = canonical(manifest_temp)
            compare(report, "codex_temp", canonical(configured_temp), expected_temp, "Codex TEMP matches the manifest")
            compare(report, "codex_tmp", canonical(configured_tmp), expected_temp, "Codex TMP matches the manifest")
            if "TMPDIR" in CODEX_TEMP_VARIABLES and codex_contract.get("exclude_slash_tmp") is True:
                check_codex_tmpdir(report, shell_set, expected_temp)
            network_expected = codex_contract.get("network_access")
            if network_expected is None:
                report.skip("codex_network", "manifest leaves Codex network access as a project decision")
            else:
                compare(report, "codex_network", sandbox.get("network_access"), network_expected, "Codex network decision matches the manifest")
            try:
                codex_settings = settings_contract(codex_contract.get("settings"), "providers.codex.settings", MANAGED_CODEX_SETTINGS)
                if codex_settings is None:
                    report.skip("codex_settings_values", "manifest declares no additional Codex settings")
                else:
                    check_settings(report, "codex_settings_values", codex, codex_settings, "Codex")
            except ValueError as exc:
                report.fail("codex_settings_values", str(exc))
        except (TypeError, ValueError) as exc:
            report.fail("codex_contract", str(exc))
    elif codex is not None:
        report.fail("codex_contract", "providers.codex must be an object")

    try:
        required_folders = require_list(manifest.get("required_folders"), "required_folders")
        missing_folders = [item for item in required_folders if not project_path(root, str(item)).is_dir()]
        if missing_folders:
            report.fail("required_folders", f"required folders are missing: {missing_folders}")
        else:
            report.pass_("required_folders", "every folder the manifest requires exists")
    except ValueError as exc:
        report.fail("required_folders", str(exc))

    required_documents: list[Any] = []
    try:
        required_documents = require_list(context.get("required_documents"), "context.required_documents")
    except ValueError as exc:
        report.fail("required_context_documents", str(exc))
    check_main_documents(root, context, inputs, report)

    for code, role in (("work_root", "task folders and their recycle folders"), ("session_log_copies", "append-only session log copies"), ("tools_root", "the project's own tools")):
        try:
            folder_value = context.get(code)
            if folder_value is None:
                report.skip(code, f"manifest declares no folder for {role}")
                continue
            if not isinstance(folder_value, str) or not folder_value.strip() or os.path.isabs(folder_value):
                raise ValueError(f"context.{code} must be a nonempty path relative to the context root")
            folder = project_path(root, folder_value)
            if not lexically_within(root, folder) or canonical(folder) == canonical(root):
                raise ValueError(f"context.{code} must be a folder inside the context root")
            if folder.is_dir():
                report.pass_(code, f"{role} go under {folder_value}")
            else:
                report.fail(code, f"declared folder for {role} is missing: {folder_value}")
        except (TypeError, ValueError) as exc:
            report.fail(code, str(exc))

    try:
        router_ownership = context.get("router_ownership")
        if router_ownership not in {"generated", "hand-maintained"}:
            raise ValueError("context.router_ownership must be 'generated' or 'hand-maintained'")
        report.pass_("router_ownership", f"context.router_ownership is {router_ownership}")
        router_source_value = context.get("router_source")
        if router_ownership == "generated":
            if not isinstance(router_source_value, str) or not router_source_value.strip():
                raise ValueError("generated routers need context.router_source, the file they are generated from")
            router_source = project_path(root, router_source_value)
            if router_source.is_file():
                report.pass_("router_source", f"the routers' source file exists: {router_source}")
            else:
                report.fail("router_source", f"the routers' source file is missing: {router_source}")
        elif router_source_value is None:
            report.skip("router_source", "the routers are kept by hand and have no source file")
        else:
            raise ValueError("context.router_source must be null when the routers are kept by hand")
        missing_documents = [item for item in required_documents if not project_path(root, str(item)).is_file()]
        if missing_documents:
            report.fail("required_context_documents", f"required context documents are missing: {missing_documents}")
        else:
            report.pass_("required_context_documents", "all required context documents exist")
        router_targets = require_mapping(context.get("router_targets"), "context.router_targets")
        missing_targets: dict[str, list[str]] = {}
        for router_name, target_values in router_targets.items():
            router = project_path(root, str(router_name))
            if not router.is_file():
                missing_targets[str(router_name)] = ["<router missing>"]
                continue
            router_text = inputs.read(router).decode("utf-8")
            linked_targets = markdown_link_targets(router_text, router, root)
            absent: list[str] = []
            for target in require_list(target_values, f"router targets for {router_name}"):
                target_name = str(target)
                target_path = project_path(root, target_name)
                if not target_path.is_file():
                    absent.append(f"{target_name} (target file missing)")
                elif canonical(target_path) not in linked_targets:
                    absent.append(f"{target_name} (no Markdown link to it)")
            if absent:
                missing_targets[str(router_name)] = absent
        if missing_targets:
            report.fail("router_targets", f"router targets are missing: {missing_targets}")
        else:
            report.pass_("router_targets", "every router links each file the manifest requires")

        parity_value = context.get("router_parity")
        if parity_value is None:
            report.skip("router_parity", "manifest declares no shared router sections")
        else:
            parity = require_mapping(parity_value, "context.router_parity")
            parity_routers = [str(item) for item in require_list(parity.get("routers"), "context.router_parity.routers")]
            harness_sections = [
                str(item) for item in require_list(parity.get("harness_sections"), "context.router_parity.harness_sections")
            ]
            if len(parity_routers) < 2 or len(set(parity_routers)) != len(parity_routers):
                raise ValueError("context.router_parity.routers must name at least two distinct routers")
            parity_problems: list[str] = []
            parsed: dict[str, list[tuple[str, str]]] = {}
            for router_name in parity_routers:
                router = project_path(root, router_name)
                if not router.is_file():
                    parity_problems.append(f"{router_name} is missing")
                    continue
                parsed[router_name] = router_sections(inputs.read(router).decode("utf-8"))
            if parsed:
                first_name = next(iter(parsed))
                first_headings = [name for name, _ in parsed[first_name]]
                if len(set(first_headings)) != len(first_headings):
                    parity_problems.append(f"{first_name} repeats a section heading")
                for section in harness_sections:
                    for router_name, sections in parsed.items():
                        if section not in [name for name, _ in sections]:
                            parity_problems.append(f"{router_name} lacks harness section {section!r}")
                for router_name, sections in parsed.items():
                    if router_name == first_name:
                        continue
                    headings = [name for name, _ in sections]
                    if headings != first_headings:
                        parity_problems.append(f"{router_name} sections {headings} differ from {first_name} sections {first_headings}")
                        continue
                    drifted = [
                        name
                        for (name, body), (_, first_body) in zip(sections, parsed[first_name], strict=True)
                        if name not in harness_sections and body != first_body
                    ]
                    if drifted:
                        parity_problems.append(f"{router_name} shared sections differ from {first_name}: {drifted}")
            if parity_problems:
                report.fail("router_parity", f"routers do not share their common sections: {parity_problems}")
            else:
                report.pass_(
                    "router_parity",
                    f"routers share every section except their own {harness_sections}",
                )

        imports = router_imports(context)
        if not imports:
            report.skip("router_imports", "manifest declares no router that imports another")
        else:
            own_sections = [str(item) for item in (parity_value["harness_sections"] if parity_value else OWN_SECTIONS)]
            import_failures = [problem for router_name, source_name in imports.items()
                               for problem in import_problems(root, router_name, source_name, own_sections, inputs)]
            if import_failures:
                report.fail("router_imports", f"a router that imports another adds only its own sections: {import_failures}")
            else:
                report.pass_("router_imports", "each importing router has one import line and its own sections: "
                             + ", ".join(f"{router_name} imports {source_name}" for router_name, source_name in imports.items()))

        checkpoints_value = context.get("checkpoints")
        if checkpoints_value is None:
            report.skip("router_checkpoints", "manifest declares no per-harness checkpoints")
        else:
            checkpoints = require_mapping(checkpoints_value, "context.checkpoints")
            checkpoint_problems: list[str] = []
            owners: dict[str, str] = {}
            for router_name, checkpoint_value in checkpoints.items():
                if not isinstance(checkpoint_value, str) or not checkpoint_value.strip():
                    raise ValueError(f"context.checkpoints entry for {router_name} must be a nonempty path")
                checkpoint = project_path(root, checkpoint_value)
                key = canonical(checkpoint)
                if key in owners:
                    checkpoint_problems.append(f"{router_name} and {owners[key]} share {checkpoint_value}")
                owners.setdefault(key, str(router_name))
                if not checkpoint.is_file():
                    checkpoint_problems.append(f"{checkpoint_value} is missing")
                router = project_path(root, str(router_name))
                if not router.is_file():
                    checkpoint_problems.append(f"{router_name} is missing")
                elif key not in markdown_link_targets(inputs.read(router).decode("utf-8"), router, root):
                    checkpoint_problems.append(f"{router_name} does not link its checkpoint {checkpoint_value}")
            if checkpoint_problems:
                report.fail("router_checkpoints", f"each router needs its own linked checkpoint: {checkpoint_problems}")
            else:
                report.pass_("router_checkpoints", "each router links its own checkpoint, and no two routers share one")

        scanned: dict[str, Path] = {}
        for item in [*router_targets.keys(), *required_documents, *(checkpoints_value or {}).values()]:
            document = project_path(root, str(item))
            if document.is_file():
                scanned.setdefault(canonical(document), document)
        unfilled: dict[str, list[str]] = {}
        for document in scanned.values():
            found = unresolved_placeholders(inputs.read(document).decode("utf-8"))
            if found:
                unfilled[os.path.relpath(document, root).replace(os.sep, "/")] = found
        if unfilled:
            report.fail("context_placeholders", f"template placeholders remain unfilled: {unfilled}")
        else:
            report.pass_("context_placeholders", f"no template placeholders remain in {len(scanned)} context documents")

        check_document_frontmatter(root, context, inputs, report)

        documents_value = context.get("documents")
        tools_value = documents_value.get("tools") if isinstance(documents_value, dict) else None
        tools_root_value = context.get("tools_root")
        if not isinstance(tools_value, str) or not tools_value.strip():
            report.skip("tool_map", "manifest declares no tool map")
        elif not isinstance(tools_root_value, str) or not tools_root_value.strip():
            report.fail("tool_map", "context.documents.tools needs context.tools_root, the folder the map lists")
        elif not project_path(root, tools_root_value).is_dir():
            report.fail("tool_map", f"the tool folder for {tools_value} is missing: {tools_root_value}")
        else:
            # The map covers the project's own tools and its copies of the skill's tools in <docs folder>/scripts.
            folders = [project_path(root, tools_root_value)]
            docs_value = context.get("docs_folder")
            copies = project_path(root, docs_value) / "scripts" if isinstance(docs_value, str) and docs_value.strip() else None
            if copies is not None and copies.is_dir() and canonical(copies) != canonical(folders[0]):
                folders.append(copies)
            covered = " and ".join(os.path.relpath(folder, root).replace(os.sep, "/") for folder in folders)
            map_problems = TOOL_MAP_MODULE.check(root, folders, project_path(root, tools_value))
            if map_problems:
                report.fail("tool_map", f"{tools_value} does not match {covered}: {map_problems[:4]}")
            else:
                report.pass_("tool_map", f"{tools_value} matches every tool in {covered}")
        decisions_value = documents_value.get("decisions") if isinstance(documents_value, dict) else None
        if not isinstance(decisions_value, str) or not decisions_value.strip():
            report.skip("decision_record", "manifest declares no decision record")
        else:
            record = project_path(root, decisions_value)
            if not record.is_file():
                report.fail("decision_record", f"declared decision record is missing: {decisions_value}")
            else:
                rules, problems = OWNER_DECISIONS.record_problems(inputs.read(record).decode("utf-8"))
                if problems:
                    shown = [f"{item.code} at line {item.where.rsplit(':', 1)[-1]}" for item in problems[:8]]
                    more = f" and {len(problems) - 8} more" if len(problems) > 8 else ""
                    report.fail("decision_record", f"{decisions_value} is not up to the record standard: {shown}{more}")
                else:
                    report.pass_(
                        "decision_record",
                        f"{decisions_value} holds {len(rules)} rules, each with its metadata block, and no quotations or review notes",
                    )
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        report.fail("context_contract", str(exc))

    launcher_bytes = b""
    launcher_raw = ""
    if launcher_enabled:
        assert launcher_path is not None
        if launcher_path.suffix.casefold() == ".cmd":
            report.pass_("launcher_extension", "enabled Windows launcher uses the .cmd suffix")
        else:
            report.fail("launcher_extension", f"enabled Windows launcher must use the .cmd suffix: {launcher_path}")
        if same_path(launcher_path.parent, root):
            report.pass_("launcher_root", "launcher is stored directly in the context root")
        else:
            report.fail("launcher_root", f"launcher must be stored directly in the context root: {launcher_path}")
        workspace_relative_value = launcher_contract.get("workspace_relative")
        try:
            if not isinstance(workspace_relative_value, str) or not workspace_relative_value.strip():
                raise ValueError("launcher.workspace_relative must be a nonempty relative path")
            # The launcher is a CMD file, so its relative paths may use backslashes; read them the same on every system.
            launcher_workspace_target = project_path(launcher_path.parent, workspace_relative_value.replace("\\", "/"))
            compare(
                report,
                "launcher_workspace_target",
                canonical(launcher_workspace_target),
                canonical(workspace_path),
                "launcher workspace target matches paths.workspace",
            )
        except ValueError as exc:
            report.fail("launcher_workspace_target", str(exc))
        temp_relative_value = launcher_contract.get("temp_relative")
        try:
            if not isinstance(temp_relative_value, str) or not temp_relative_value.strip():
                raise ValueError("launcher.temp_relative must be a nonempty relative path")
            launcher_temp_target = project_path(launcher_path.parent, temp_relative_value.replace("\\", "/"))
            if not isinstance(claude_contract, dict):
                raise ValueError("checking the launcher's temp folder needs providers.claude")
            claude_temp_target = claude_contract.get("temp_dir")
            if not isinstance(claude_temp_target, str) or not claude_temp_target.strip():
                raise ValueError("providers.claude.temp_dir must be a nonempty path")
            compare(
                report,
                "launcher_temp_target",
                canonical(launcher_temp_target),
                canonical(claude_temp_target),
                "launcher temp target matches providers.claude.temp_dir",
            )
        except ValueError as exc:
            report.fail("launcher_temp_target", str(exc))
        if launcher_path.is_file():
            try:
                launcher_bytes = inputs.read(launcher_path)
                launcher_raw = launcher_bytes.decode("utf-8")
                report.pass_("launcher_utf8", "the launcher is valid UTF-8")
            except (OSError, UnicodeDecodeError) as exc:
                report.fail("launcher_utf8", str(exc))
        else:
            report.fail("launcher_exists", f"launcher is missing: {launcher_path}")
        if launcher_bytes:
            if launcher_contract.get("require_bomless") is not True:
                report.fail("launcher_bom_policy", "the manifest must require a launcher without a BOM")
            elif launcher_bytes.startswith(b"\xef\xbb\xbf"):
                report.fail("launcher_bom", "launcher has a UTF-8 byte order mark")
            else:
                report.pass_("launcher_bom", "the launcher has no BOM")
            lf_ok = b"\n" in launcher_bytes and b"\r" not in launcher_bytes
            if launcher_contract.get("line_endings") != "lf":
                report.fail("launcher_lf_policy", "the manifest must require LF line endings in the launcher")
            elif not lf_ok:
                report.fail("launcher_lf", "launcher must use LF line endings without carriage returns")
            else:
                report.pass_("launcher_lf", "launcher uses LF without carriage returns")
            relative_workspace, relative_temp = launcher_relative(workspace_relative_value), launcher_relative(temp_relative_value)
            launcher_lines = [line.strip() for line in launcher_raw.splitlines() if line.strip()]
            executable_lines = [
                line
                for line in launcher_lines
                if not line.casefold().startswith(("rem ", "::", "echo "))
            ]
            absent: list[str] = []
            try:
                code_exe = launcher_code_exe(launcher_contract)
            except ValueError as exc:
                code_exe = ""
                absent.append(str(exc))
            if launcher_contract.get("resolve_code_from_code_cmd") is not True:
                absent.append("manifest resolve_code_from_code_cmd=true")
            # The template's command lines in order: launcher.code_exe, then the finders, and with no Code.exe a stop
            # that says so. There is no fallback that opens the workspace file, because that window would not get the
            # launcher's environment.
            expected_lines = [
                "@echo off",
                "setlocal EnableExtensions DisableDelayedExpansion",
                f'set "WS=%~dp0{relative_workspace}"',
                'cd /d "%~dp0"',
                f'set "CLAUDE_CODE_TMPDIR=%~dp0{relative_temp}"',
                'if not exist "%CLAUDE_CODE_TMPDIR%\\" mkdir "%CLAUDE_CODE_TMPDIR%"',
                f'set "VSCODE_EXE={code_exe}"',
                'if not exist "%VSCODE_EXE%" set "VSCODE_EXE="',
                *LAUNCHER_FINDERS,
                "if not defined VSCODE_EXE (",
                "pause",
                "exit /b 1",
                ")",
                'start "" "%VSCODE_EXE%" --preserve-env "%WS%"',
                "endlocal",
            ]
            folded_expected = [line.casefold() for line in expected_lines]
            folded_executable = [line.casefold() for line in executable_lines]
            if folded_executable != folded_expected:
                missing = [line for line in expected_lines if line.casefold() not in folded_executable]
                extra = [line for line in executable_lines if line.casefold() not in folded_expected]
                absent.append(
                    f"the template's {len(expected_lines)} command lines in order (found {len(executable_lines)}); "
                    f"missing {missing}; unexpected {extra}"
                )
            start_count = sum(line.casefold().startswith("start ") for line in executable_lines)
            call_count = sum(line.casefold().startswith("call ") for line in executable_lines)
            if start_count != 1 or call_count:
                absent.append(
                    f"exactly one start command, Code.exe with --preserve-env, and no call, which would hold the console "
                    f"open; found {start_count} start and {call_count} call"
                )
            if absent:
                report.fail("launcher_behavior", f"the launcher lacks required command lines: {absent}")
            else:
                report.pass_("launcher_behavior", "the launcher has every command line the manifest requires")
        if launcher_contract.get("launch_during_validation") is False:
            report.skip("gui_launch", "the manifest keeps validation from opening a window")
        else:
            report.fail("gui_launch_policy", "validation never opens a window; set launch_during_validation to false")
    else:
        report.skip("launcher_extension", "launcher validation is disabled by the manifest")
        report.skip("launcher_root", "launcher validation is disabled by the manifest")
        report.skip("launcher_workspace_target", "launcher validation is disabled by the manifest")
        report.skip("launcher_temp_target", "launcher validation is disabled by the manifest")
        report.skip("launcher_utf8", "launcher validation is disabled by the manifest")
        report.skip("launcher_bom", "launcher validation is disabled by the manifest")
        report.skip("launcher_lf", "launcher validation is disabled by the manifest")
        report.skip("launcher_behavior", "launcher validation is disabled by the manifest")
        report.skip("gui_launch", "no launcher is configured")
    report.not_run("terminal_runtime", "the harness terminals and Developer PowerShell were not started")

    approved_mutations: dict[str, str] = {}
    try:
        approval_entries = require_list(
            path_policy.get("approved_existing_process_mutations", []),
            "approved_existing_process_mutations",
        )
        for value in approval_entries:
            entry = require_mapping(value, "an approved_existing_process_mutations entry")
            relative = str(entry.get("file", "")).replace("\\", "/").casefold()
            expected_hash = str(entry.get("sha256", "")).casefold()
            if not relative or not re.fullmatch(r"[a-f0-9]{64}", expected_hash):
                raise ValueError("an approved process PATH change needs its file and a lowercase SHA-256")
            if relative in approved_mutations:
                raise ValueError(f"two approved process PATH changes name the same file: {relative}")
            project_path(root, relative)
            approved_mutations[relative] = expected_hash
        report.pass_("process_path_approval_shape", "each approved process PATH change names its file and SHA-256")
    except (TypeError, ValueError) as exc:
        report.fail("process_path_approval_shape", str(exc))
    if path_policy.get("allow_persistent_mutation") is not False:
        report.fail("persistent_path_policy", "allow_persistent_mutation must be false: a manifest cannot approve persistent PATH changes, the owner authorizes each one")
    else:
        report.pass_("persistent_path_policy", "the manifest forbids persistent PATH changes")
    path_sources = {str(paths["codex_config"]).replace("\\", "/"): codex_raw}
    if not cli:
        path_sources[str(paths["workspace"]).replace("\\", "/")] = workspace_raw
        path_sources[str(paths["claude_settings"]).replace("\\", "/")] = claude_raw
    if launcher_enabled:
        path_sources[str(paths.get("launcher", "")).replace("\\", "/")] = launcher_raw
    configured_path_keys: dict[str, list[str]] = {relative: [] for relative in path_sources}
    if isinstance(workspace, dict) and isinstance(workspace.get("settings"), dict):
        workspace_settings = workspace["settings"]
        workspace_path_settings: list[str] = []
        for setting_name, setting_value in workspace_settings.items():
            folded_name = str(setting_name).casefold()
            if folded_name in {
                "terminal.integrated.env.windows",
                "terminal.integrated.env.linux",
                "terminal.integrated.env.osx",
            } and isinstance(setting_value, dict):
                if any(str(key).casefold() == "path" for key in setting_value):
                    workspace_path_settings.append(str(setting_name))
            if folded_name.startswith("terminal.integrated.profiles.") and isinstance(setting_value, dict):
                for profile_name, profile_value in setting_value.items():
                    profile_env = profile_value.get("env") if isinstance(profile_value, dict) else None
                    if isinstance(profile_env, dict) and any(str(key).casefold() == "path" for key in profile_env):
                        workspace_path_settings.append(f"{setting_name}.{profile_name}.env")
            if folded_name.startswith("terminal.integrated.automationprofile.") and isinstance(setting_value, dict):
                automation_env = setting_value.get("env")
                if isinstance(automation_env, dict) and any(str(key).casefold() == "path" for key in automation_env):
                    workspace_path_settings.append(f"{setting_name}.env")
        if workspace_path_settings:
            configured_path_keys[str(paths.get("workspace", "")).replace("\\", "/")].extend(
                f"VS Code {setting}.PATH" for setting in workspace_path_settings
            )
    if isinstance(claude, dict) and isinstance(claude.get("env"), dict):
        if any(str(key).casefold() == "path" for key in claude["env"]):
            configured_path_keys[str(paths.get("claude_settings", "")).replace("\\", "/")].append("Claude env.PATH")
    if isinstance(codex, dict):
        shell_policy = codex.get("shell_environment_policy")
        shell_set = shell_policy.get("set") if isinstance(shell_policy, dict) else None
        if isinstance(shell_set, dict) and any(str(key).casefold() == "path" for key in shell_set):
            configured_path_keys[str(paths.get("codex_config", "")).replace("\\", "/")].append("Codex shell_environment_policy.set.PATH")
    used_approvals: set[str] = set()
    for relative, text in path_sources.items():
        persistent = matching_patterns(text, PERSISTENT_PATH_PATTERNS)
        if persistent:
            report.fail("persistent_path_mutation", f"{relative} changes PATH persistently: {persistent}")
        else:
            report.pass_(f"persistent_path_absent_{Path(relative).name}", f"{relative} makes no persistent PATH change")
        process = matching_patterns(text, PROCESS_PATH_PATTERNS) + configured_path_keys.get(relative, [])
        normalized_relative = relative.casefold()
        if process and launcher_path is not None and same_path(project_path(root, relative), launcher_path):
            report.fail("launcher_path_mutation", f"the launcher changes PATH for its process: {process}")
        elif process and normalized_relative in approved_mutations:
            actual_hash = sha256(inputs.read(project_path(root, relative)))
            if actual_hash == approved_mutations[normalized_relative]:
                used_approvals.add(normalized_relative)
                report.pass_("approved_existing_process_path", f"{relative} still matches the reviewed SHA-256 of its approved process PATH change")
            else:
                report.fail(
                    "changed_process_path_approval",
                    f"{relative}, which changes PATH for its process, changed since it was reviewed; expected={approved_mutations[normalized_relative]}, actual={actual_hash}",
                )
        elif process:
            report.fail("unapproved_process_path_mutation", f"{relative} changes PATH for its process without approval: {process}")
        else:
            report.pass_(f"process_path_absent_{Path(relative).name}", f"{relative} does not change PATH for its process")
    stale_approvals = sorted(set(approved_mutations) - used_approvals)
    if stale_approvals:
        report.fail("stale_process_path_approval", f"approved process PATH changes that no file makes any more: {stale_approvals}")

    try:
        compare(report, "preserve_unlisted_content", preservation.get("preserve_unlisted_content"), True, "the manifest requires setup to keep content it does not list")
        compare(report, "idempotence_expectation", preservation.get("setup_is_idempotent"), True, "the manifest requires a second setup run to change nothing")
        must_exist = require_list(preservation.get("must_exist", []), "preservation.must_exist")
        missing_preserved = [item for item in must_exist if not project_path(root, str(item)).exists()]
        if missing_preserved:
            report.fail("preserved_paths", f"paths the manifest keeps are missing: {missing_preserved}")
        else:
            report.pass_("preserved_paths", "every path the manifest keeps is still there")
    except ValueError as exc:
        report.fail("preservation_contract", str(exc))

    try:
        declared_links = project_skill_links(manifest)
        if not declared_links:
            report.skip("skill_links", "manifest declares no project skill links or skill sources")
        else:
            link_problems: list[str] = []
            for entry in declared_links:
                link_value, target_value = entry["link"], entry["target"]
                location = skill_link_location(root, link_value)
                if not Path(target_value).is_absolute():
                    raise ValueError(f"skill link target must be absolute: {target_value}")
                if not (Path(target_value) / "SKILL.md").is_file():
                    link_problems.append(f"{target_value} has no SKILL.md")
                if not os.path.lexists(location):
                    link_problems.append(f"{link_value} is missing")
                elif canonical(location) != canonical(target_value):
                    link_problems.append(f"{link_value} resolves to {os.path.realpath(location)}, not {target_value}")
            if link_problems:
                report.fail("skill_links", f"project skill links do not match the manifest: {link_problems}")
            else:
                report.pass_("skill_links", "every manifest skill link resolves to its skill folder")
    except ValueError as exc:
        report.fail("skill_links", str(exc))
    check_hook_setup(report, manifest, root, clients)
    report.not_run("setup_idempotence", "setup was not run a second time; only the manifest's statement that a second run changes nothing was checked")

    inputs.unchanged(report)
    return report


def run_with_report(report_file: Path | None, body: Callable[[], int]) -> int:
    """Run body as usual; with --report, also save what it printed to that new file as UTF-8 with LF, headed by the
    command line, the interpreter and the exit status, so the evidence needs no shell redirection. An existing file
    is refused, so earlier evidence is never overwritten."""
    if report_file is None:
        return body()
    target = Path(os.path.abspath(report_file))
    if target.exists() or not target.parent.is_dir():
        reason = "it already exists; name a new file" if target.exists() else "its folder does not exist"
        print(f"REFUSED  --report {target}: {reason}")
        return 2
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        status = body()
    captured = buffer.getvalue()
    sys.stdout.write(captured)
    command = subprocess.list2cmdline(sys.orig_argv) if os.name == "nt" else shlex.join(sys.orig_argv)
    header = (f"command: {command}\npython: {sys.version.split()[0]} ({sys.executable})\n"
              f"finished: {datetime.now().astimezone().isoformat(timespec='seconds')}\nexit: {status}\n\n")
    # A new name each time, so that nothing already there, such as a link that leads elsewhere, is written to.
    partial = target.with_name(f"{os.urandom(8).hex()}.partial")   # short, since the target's own name can be as long as one may be
    handle = open(partial, "xb")   # before the try: a file that is there already is not this call's to delete
    try:
        with handle:
            handle.write((header + captured).replace("\r\n", "\n").encode("utf-8"))
        os.replace(partial, target)
    except OSError:
        partial.unlink(missing_ok=True)
        raise
    return status


def emit(report: Report, prefix: str = "") -> None:
    for check in report.checks:
        print(f"{prefix}{check.status.upper():8} {check.code}: {check.detail}")
    print(f"{prefix}{summary_line(report)}")


def summary_line(report: Report) -> str:
    return (f"SUMMARY passed={report.count('passed')} failed={report.count('failed')} skipped={report.count('skipped')} "
            f"not-run={report.count('not-run')} warning={report.count('warning')}")


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


# A portable VS Code under a tools folder variable, as launcher.code_exe names one.
FIXTURE_CODE_EXE = "%FIXTURE_TOOLS%\\VSCode\\Code.exe"


def build_fixture(container: Path, mutation: str | None) -> tuple[Path, Path]:
    project = container / "project"
    # The project's skill links: the manifest declares them, setup makes them and the workspace excludes each from search.
    fixture_links = {
        "skill-sources": [".agents/skills/fixture-skill"],
        "skill-link-wrong-folder": [".codex/skills/fixture-skill"],
    }.get(str(mutation), [".claude/skills/fixture-skill"])
    source = project if mutation == "single-root" else container / "source"
    auxiliary = container / "auxiliary"
    rogue = container / "rogue"
    claude_temp = project / ".agent-temp" / "claude"
    codex_temp = project / ".agent-temp" / "codex"
    fixture_folders = [
        project / ".claude",
        project / ".codex",
        project / "context",
        project / "_workspace",
        project / "keep",
        claude_temp,
        codex_temp,
    ]
    if mutation != "work-root-missing":
        fixture_folders.append(project / "work")
        if mutation != "session-log-copies-missing":
            fixture_folders.append(project / "work" / "codex_sessions")
    if source != project and mutation != "missing-source-root":
        fixture_folders.append(source)
    if mutation != "missing-auxiliary-root":
        fixture_folders.append(auxiliary)
    for folder in fixture_folders:
        folder.mkdir(parents=True, exist_ok=True)
    # A stand-in for the project's venv: its pyvenv.cfg and interpreter file are all the validator reads.
    fixture_venv = container / "venv"
    fixture_python = Path(venv_interpreter(str(fixture_venv)))
    if mutation != "venv-missing":
        fixture_python.parent.mkdir(parents=True, exist_ok=True)
        fixture_python.write_bytes(b"")
        if mutation != "terminal-profile-no-activate":
            (fixture_python.parent / "Activate.ps1").write_bytes(b"")
        (fixture_venv / "pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8", newline="\n")

    folder_entries = [{"name": "Fixture", "path": ".."}]
    if source != project:
        folder_entries.append({"name": "source", "path": "../../source"})
    folder_entries.append({"name": "auxiliary", "path": "../../auxiliary"})
    if mutation == "wrong-root-order":
        folder_entries[0], folder_entries[1] = folder_entries[1], folder_entries[0]
    if mutation == "unauthorized-root":
        rogue.mkdir(parents=True, exist_ok=True)
        folder_entries.append({"name": "rogue", "path": "../../rogue"})
    if mutation == "duplicate-workspace-name":
        folder_entries[-1]["name"] = "fixture"
    workspace = {
        "folders": folder_entries,
        "settings": {
            "window.title": "fixture${separator}${appName}",
            "terminal.integrated.cwd": "${workspaceFolder:Fixture}",
            "files.eol": "\n",
            "python.defaultInterpreterPath": sys.executable if mutation == "venv-interpreter-mismatch" else str(fixture_python),
            "python.terminal.activateEnvironment": False,
            "search.exclude": {"**/scratch": True, **({} if mutation == "skill-link-unexcluded" else {link: True for link in fixture_links})},
        },
    }
    if mutation == "workspace-crlf-eol":
        workspace["settings"]["files.eol"] = "\r\n"
    if mutation == "workspace-path-append":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "powershell.exe", "args": ["-Command", "$env:Path += ';C:\\bad'"]}
        }
    if mutation == "workspace-terminal-path-key":
        workspace["settings"]["terminal.integrated.env.windows"] = {"PATH": "C:\\bad"}
    if mutation == "workspace-profile-path-key":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "powershell.exe", "env": {"PATH": "C:\\bad"}}
        }
    if mutation == "workspace-automation-path-key":
        workspace["settings"]["terminal.integrated.automationProfile.windows"] = {
            "path": "powershell.exe",
            "env": {"PATH": "C:\\bad"},
        }
    if mutation == "workspace-cmd-path-command":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "cmd.exe", "args": ["/k", "path C:\\bad"]}
        }
    if mutation == "workspace-braced-env-path":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "powershell.exe", "args": ["-Command", "${env:Path} = 'C:\\bad'"]}
        }
    if mutation == "workspace-set-item-env-path":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "powershell.exe", "args": ["-Command", "Set-Item Env:Path 'C:\\bad'"]}
        }
    if mutation == "typed-persistent-path":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {
                "path": "powershell.exe",
                "args": [
                    "-Command",
                    "[Environment]::SetEnvironmentVariable('Path','C:\\bad',[EnvironmentVariableTarget]::User)",
                ],
            }
        }
    fixture_terminal = None
    if mutation in {"terminal-profile", "terminal-profile-drift", "terminal-profile-no-activate"}:
        fixture_terminal = {
            "profile_name": "Fixture Developer PowerShell",
            "developer_shell": True,
            "environment": {"FIXTURE_PROJECT_ROOT": "${workspaceFolder:Fixture}"},
        }
        workspace["settings"].update(json.loads(json.dumps(
            render_terminal(fixture_terminal, "${workspaceFolder:Fixture}", str(fixture_venv)))))
        if mutation == "terminal-profile-drift":
            workspace["settings"][WINDOWS_PROFILES]["Fixture Developer PowerShell"]["args"][-1] += "; Write-Host drift"
    workspace_relative = "_workspace/project.code-workspace"
    workspace_path = project / "_workspace" / "project.code-workspace"
    if mutation == "invalid-json":
        workspace_path.write_text('{"folders": [}\n', encoding="utf-8", newline="\n")
    else:
        write_json(workspace_path, workspace)

    claude_env = {"CLAUDE_CODE_TMPDIR": str(claude_temp)}
    if mutation == "provider-path-key":
        claude_env["PATH"] = "C:\\bad"
    provider_roots = list(dict.fromkeys((project, source, auxiliary)))
    configured_provider_roots = (
        [*provider_roots, provider_roots[0]] if mutation == "duplicate-provider-root" else provider_roots
    )
    claude_roots = list(configured_provider_roots)
    codex_roots = list(configured_provider_roots)
    outside_root = container / "outside-workspace"
    if mutation == "claude-root-not-workspace":
        outside_root.mkdir(parents=True, exist_ok=True)
        claude_roots.append(outside_root)
    if mutation == "valid-claude-subfolder-root":
        claude_roots.append(project / "keep")
    if mutation == "codex-root-not-workspace":
        outside_root.mkdir(parents=True, exist_ok=True)
        codex_roots.append(outside_root)
    if mutation == "valid-codex-subfolder-root":
        codex_roots.append(project / "keep")
    write_json(
        project / ".claude" / "settings.json",
        {
            "idleCompaction": mutation == "claude-setting-mismatch",
            "env": claude_env,
            "permissions": {
                "additionalDirectories": [str(path) for path in claude_roots],
                "blockWritesOutsideWorkingDirectories": True,
                "deny": {"single-root": [], "git-blocks-missing": [], "git-block-one-missing": git_denials()[1:]}.get(
                    str(mutation), ["Read(/secret/**)", *git_denials()]),
            },
        },
    )
    quoted_roots = ", ".join(json.dumps(str(item)) for item in codex_roots)
    exclude_tmpdir = "false" if mutation == "codex-tmpdir-inheritance" else "true"
    exclude_slash = {"codex-slash-tmp": "", "codex-slash-tmp-number": "exclude_slash_tmp = 1\n"}.get(str(mutation), "exclude_slash_tmp = true\n")
    codex_text = (
        ("" if mutation == "codex-setting-missing" else 'personality = "pragmatic"\n\n')
        + "[sandbox_workspace_write]\n"
        f"exclude_tmpdir_env_var = {exclude_tmpdir}\n{exclude_slash}"
        "network_access = true\n"
        f"writable_roots = [{quoted_roots}]\n\n"
        "[shell_environment_policy.set]\n"
        f"TEMP = {json.dumps(str(codex_temp))}\n"
        f"TMP = {json.dumps(str(codex_temp))}\n"
        f"TMPDIR = {json.dumps(str(codex_temp))}\n"
    )
    (project / ".codex" / "config.toml").write_text(codex_text, encoding="utf-8", newline="\n")

    launcher_enabled = mutation != "launcher-disabled"
    launcher_filename = "open_fixture_vscode.txt" if mutation == "launcher-wrong-extension" else "open_fixture_vscode.cmd"
    if launcher_enabled:
        # The template's lines; each launcher mutation breaks one thing the validator must catch.
        finders = list(LAUNCHER_FINDERS)
        if mutation == "inert-launcher-behavior":
            finders[0] = "rem where code.cmd"
        if mutation == "launcher-resolver-injection":
            finders[0] += " & echo injected"
        start = 'start "" "%VSCODE_EXE%" --preserve-env "%WS%"'
        if mutation == "inert-launcher-behavior":
            start = 'start "" "C:\\Windows\\notepad.exe"'
        elif mutation == "launcher-without-preserve-env":
            # Without the flag, a running VS Code drops the launcher's variables for the window it opens.
            start = 'start "" "%VSCODE_EXE%" "%WS%"'
        opening = [
            "@echo off",
            "setlocal EnableExtensions DisableDelayedExpansion",
            'set "WS=%~dp0_workspace\\project.code-workspace"',
            'cd /d "%~dp0"',
            'set "CLAUDE_CODE_TMPDIR=%~dp0.agent-temp\\claude"',
            'if not exist "%CLAUDE_CODE_TMPDIR%\\" mkdir "%CLAUDE_CODE_TMPDIR%"',
        ]
        launcher_lines = [
            *opening,
            f'set "VSCODE_EXE={FIXTURE_CODE_EXE if mutation == "launcher-code-exe" else ""}"',
            'if not exist "%VSCODE_EXE%" set "VSCODE_EXE="',
            *finders,
            "if not defined VSCODE_EXE (",
            "  echo Code.exe was not found, so VS Code was not started.",
            "  pause",
            "  exit /b 1",
            ")",
        ]
        if mutation == "launcher-path-mutation":
            launcher_lines.append('set "PATH=C:\\unapproved"')
        if mutation == "launcher-cmd-path-mutation":
            launcher_lines.append("path C:\\unapproved")
        launcher_lines.append(start)
        if mutation == "launcher-double-start":
            launcher_lines.append('start "" "%WS%"')
        launcher_lines.append("endlocal")
        if mutation == "launcher-call-code-cmd":
            # Calling code.cmd from the launcher keeps the launcher's console window open.
            launcher_lines[-2] = 'call code.cmd "%WS%"'
        if mutation == "launcher-silent-fallback":
            # The earlier template: with no Code.exe on PATH it opened the workspace file, whose window lacks the
            # launcher's environment, without saying so.
            launcher_lines = [
                *opening,
                'set "VSCODE_EXE="',
                "for /f \"delims=\" %%I in ('where code.cmd 2^>nul') do if exist \"%%~dpI..\\Code.exe\" set \"VSCODE_EXE=%%~dpI..\\Code.exe\"",
                "if defined VSCODE_EXE (",
                'start "" "%VSCODE_EXE%" --preserve-env "%WS%"',
                ") else (",
                'start "" "%WS%"',
                ")",
                "endlocal",
            ]
        newline = "\r\n" if mutation == "launcher-crlf" else "\n"
        (project / launcher_filename).write_bytes((newline.join(launcher_lines) + newline).encode("utf-8"))

    tree_documents = [f"context/{main_name(lint)}" for lint in TREE_LINTS.values()]
    if mutation == "trees-missing-gotcha":
        tree_documents.remove("context/GOTCHA.md")
    routed_trees = [item for item in tree_documents if not (mutation == "trees-unrouted" and item == "context/BLOCKERS.md")]
    context_documents = (
        "PROJECT_BRIEF.md",
        *routed_trees,
        "context/OWNER_DECISIONS.md",
    )
    checkpoints = {"AGENTS.md": "context/CHECKPOINT_CODEX.md", "CLAUDE.md": "context/CHECKPOINT_CLAUDE.md"}
    if mutation == "shared-checkpoint":
        checkpoints["CLAUDE.md"] = checkpoints["AGENTS.md"]
    for relative in (*context_documents, *checkpoints.values()):
        if relative in tree_documents:
            continue
        path = project / Path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {Path(relative).stem}\n", encoding="utf-8", newline="\n")
    brief_body = "Inline code such as `__NOT_A_PLACEHOLDER__` is not template text.\n"
    if mutation == "unfilled-placeholder":
        brief_body += "\n__PURPOSE_AND_NON_GOALS__\n"
    (project / "PROJECT_BRIEF.md").write_text(f"# PROJECT_BRIEF\n\n{brief_body}", encoding="utf-8", newline="\n")
    for lint in TREE_LINTS.values():
        if f"context/{main_name(lint)}" in tree_documents:
            reply = lint.tool.run(create_call(lint), project, project / "context")
            if not reply["ok"]:
                raise RuntimeError(f"{lint.TOOL_FILE} could not create the fixture's main document: {reply}")
    if mutation == "trees-features-hand-edit":
        path = project / "context" / "FEATURES.md"
        text = path.read_text(encoding="utf-8")
        if text.count('description: "Open when') != 1:
            raise RuntimeError("the fixture's FEATURES.md description changed form")
        path.write_text(text.replace('description: "Open when', 'description: "Read when'), encoding="utf-8", newline="\n")
    if mutation == "trees-blockers-bad-name":
        (project / "context" / "Blockers_list.md").write_text('---\nDocument Type: "blockers"\n---\n\n# Blockers list\n',
                                                              encoding="utf-8", newline="\n")
    if mutation == "trees-vulnerabilities-hand-edit":
        path = project / "context" / "VULNERABILITIES.md"
        text = path.read_text(encoding="utf-8")
        if text.count('Document Type: "vulnerabilities"\n') != 1:
            raise RuntimeError("the fixture's VULNERABILITIES.md Document Type changed form")
        path.write_text(text.replace('Document Type: "vulnerabilities"\n', 'Document Type: "vulnerabilities"\nproject: "example"\n'),
                        encoding="utf-8", newline="\n")
    if mutation == "trees-universal-prefixed":
        (project / "context" / "Example_UNIVERSAL.md").write_text(
            '---\nDocument Type: "universal"\n---\n\n# Example universal rules\n', encoding="utf-8", newline="\n")
    router_source = "context/ROUTER_SOURCE.md"
    if mutation == "frontmatter-generated-router":
        router_source = "context/ROUTER_SOURCE.json"
        write_json(project / router_source, {"title": "Router source"})
    else:
        (project / router_source).write_text("# Router source\n", encoding="utf-8", newline="\n")
    router_text = "\n".join(f"- [{Path(item).stem}]({item})" for item in context_documents) + "\n"
    if mutation == "router-comment-only":
        router_text = f"<!-- [{Path(context_documents[0]).stem}]({context_documents[0]}) -->\n" + "\n".join(
            f"- [{Path(item).stem}]({item})" for item in context_documents[1:]
        ) + "\n"
    if mutation == "router-fenced-only":
        router_text = f"```markdown\n[{Path(context_documents[0]).stem}]({context_documents[0]})\n```\n" + "\n".join(
            f"- [{Path(item).stem}]({item})" for item in context_documents[1:]
        ) + "\n"
    if mutation == "router-inline-code-only":
        router_text = f"`[{Path(context_documents[0]).stem}]({context_documents[0]})`\n" + "\n".join(
            f"- [{Path(item).stem}]({item})" for item in context_documents[1:]
        ) + "\n"
    if mutation == "router-malformed-link":
        router_text = f"[{Path(context_documents[0]).stem}]({context_documents[0]}\n" + "\n".join(
            f"- [{Path(item).stem}]({item})" for item in context_documents[1:]
        ) + "\n"
    if mutation == "router-nested-fence-length":
        router_text = (
            f"````markdown\n```markdown\n[{Path(context_documents[0]).stem}]({context_documents[0]})\n```\n````\n"
            + "\n".join(f"- [{Path(item).stem}]({item})" for item in context_documents[1:])
            + "\n"
        )
    for router_name, harness in (("AGENTS.md", "Codex"), ("CLAUDE.md", "Claude Code")):
        shared_body = router_text
        if mutation == "router-shared-drift" and router_name == "CLAUDE.md":
            shared_body += "- An extra rule only one harness has.\n"
        objectives = "" if mutation == "router-missing-harness-section" else (
            f"## Current Objectives\n\n- {harness} owns this objective.\n\n"
        )
        checkpoint = checkpoints[router_name]
        (project / router_name).write_text(
            f"# Fixture {harness} instructions\n\n## Shared Routes\n\n{shared_body}\n{objectives}"
            f"## Resume State\n\n- [{harness} checkpoint]({checkpoint}): {harness} resume state.\n",
            encoding="utf-8",
            newline="\n",
        )
    skill_target = container / "skills" / "fixture-skill"
    skill_target.mkdir(parents=True, exist_ok=True)
    (skill_target / "SKILL.md").write_text("---\nname: fixture-skill\n---\n", encoding="utf-8", newline="\n")
    other_target = container / "skills" / "other-skill"
    other_target.mkdir(parents=True, exist_ok=True)
    (other_target / "SKILL.md").write_text("---\nname: other-skill\n---\n", encoding="utf-8", newline="\n")
    if mutation != "skill-link-missing":
        linked = other_target if mutation == "skill-link-wrong-target" else skill_target
        for link in fixture_links:
            create_directory_link(project / Path(link), linked)
    skill_sources = {
        # every skill in the folder but other-skill, for Codex only
        "skill-sources": [{"root": str(container / "skills"), "harnesses": ["codex"], "exclude": ["other-skill"]}],
        "skill-source-unknown-include": [{"root": str(container / "skills"), "include": ["missing-skill"]}],
    }.get(str(mutation), [])

    workspace_roots = [str(project)]
    workspace_names = ["Fixture"]
    if source != project:
        workspace_roots.append(str(source))
        workspace_names.append("source")
    workspace_roots.append(str(auxiliary))
    workspace_names.append("auxiliary")
    fixture_denials = [] if mutation in {"single-root", "git-blocks-missing", "git-block-one-missing"} else ["Read(/secret/**)"]
    required_context_documents = list(context_documents)
    router_targets = {
        router_name: [*required_context_documents, checkpoint] for router_name, checkpoint in checkpoints.items()
    }
    required_context_documents.extend(dict.fromkeys(checkpoints.values()))
    manifest = {
        "schema_version": 3 if mutation == "legacy-schema-3" else 4,
        **({"git_blocks": False} if mutation == "single-root" else {}),   # a manifest that says nothing has them on
        "project": {
            "identity": "fixture",
            "name_prefix": {"invalid-name-prefix": None, "name-prefix-not-on-folder": "Kaizen_"}.get(mutation, ""),
            "context_root": str(project),
            "source_root": str(source),
            "auxiliary_roots": [str(source)] if mutation == "duplicate-auxiliary-root" else [str(auxiliary)],
        },
        "paths": {
            "workspace": workspace_relative,
            "claude_settings": ".claude/settings.json",
            "codex_config": ".codex/config.toml",
            "launcher": None if mutation in {"launcher-disabled", "enabled-launcher-missing-path"} else launcher_filename,
        },
        "workspace": {
            "folder_order": workspace_roots,
            "folder_names": workspace_names,
            "window_title": "fixture${separator}${appName}",
            "terminal_cwd": "${workspaceFolder:Fixture}",
            "terminal_cwd_resolved": str(project),
            "file_eol": "\n",
            **({"python_interpreter": sys.executable} if mutation == "legacy-python-interpreter" else {
                "python_venv": None if mutation == "launcher-disabled" else VENV_ASK if mutation == "venv-undecided"
                else {"path": "${workspaceFolder:Fixture}/../venv" if mutation == "venv-tokenized"
                      else ".venv" if mutation == "venv-relative"
                      else ("\\venvs\\project" if os.name == "nt" else ".venv") if mutation == "venv-drive-relative"
                      else str(fixture_venv),
                      "create": False}}),
            "automatic_python_activation": None if mutation == "launcher-disabled" else False,
            "required_search_exclusions": ["**/scratch"],
        },
        "providers": {
            "claude": {
                "access_roots": [str(path) for path in dict.fromkeys(claude_roots)],
                "temp_dir": str(claude_temp),
                "block_writes_outside": True,
                "required_denials": fixture_denials,
                "settings": {"idleCompaction": False},
            },
            "codex": {
                "access_roots": [str(path) for path in dict.fromkeys(codex_roots)],
                "temp_dir": str(codex_temp),
                "exclude_tmpdir_env_var": True,
                "exclude_slash_tmp": True,
                "network_access": True,
                "settings": {"personality": "pragmatic"},
            },
        },
        "skill_links": [] if skill_sources else [{"link": fixture_links[0], "target": str(skill_target)}],
        "skill_sources": skill_sources,
        "required_folders": [".claude", ".codex", "context", "_workspace", ".agent-temp/claude", ".agent-temp/codex"],
        "context": {
            "router_ownership": "hand-maintained" if mutation == "hand-maintained-router" else "generated",
            "router_source": None if mutation == "hand-maintained-router" else router_source,
            "work_root": "../outside-work" if mutation == "work-root-outside" else "work",
            "session_log_copies": None if mutation == "work-root-missing" else "work/codex_sessions",
            "docs_folder": "context",
            # The samples have no hooks, and say so; hook_rows and hook_choice check the hooks themselves.
            "hook_clients": ["claude", "codex-cli"] if mutation == "hooks-missing" else [],
            "required_documents": required_context_documents,
            "router_targets": router_targets,
            "router_parity": {
                "routers": ["AGENTS.md", "CLAUDE.md"],
                "harness_sections": ["Current Objectives", "Resume State"],
            },
            "checkpoints": checkpoints,
        },
        "launcher": {
            "enabled": False if mutation == "launcher-disabled" else True,
            "workspace_relative": "_workspace\\project.code-workspace",
            "temp_relative": ".agent-temp\\claude",
            "require_bomless": True,
            "line_endings": "lf",
            "resolve_code_from_code_cmd": True,
            "code_exe": {
                "launcher-code-exe": FIXTURE_CODE_EXE,
                "launcher-code-exe-mismatch": FIXTURE_CODE_EXE,
                "launcher-code-exe-invalid": "C:\\Tools\\notepad.exe",
            }.get(mutation),
            "launch_during_validation": False,
        },
        "path_policy": {
            "allow_persistent_mutation": False,
            "approved_existing_process_mutations": [],
        },
        "preservation": {
            "setup_is_idempotent": True,
            "preserve_unlisted_content": True,
            "must_exist": ["keep"],
        },
    }
    if mutation == "enabled-launcher-missing-path":
        manifest["launcher"]["enabled"] = True
    if mutation == "launcher-workspace-mismatch":
        manifest["launcher"]["workspace_relative"] = "_workspace\\different.code-workspace"
    if mutation == "launcher-temp-traversal":
        manifest["launcher"]["temp_relative"] = "..\\outside-temp"
    if mutation == "router-missing-target":
        manifest["context"]["router_targets"]["AGENTS.md"].append("context/MISSING.md")
    if mutation in ROUTER_IMPORTS:
        before_import, after_import = ROUTER_IMPORTS[mutation]
        checkpoint = "context/CHECKPOINT_GEMINI.md"
        (project / checkpoint).write_text("# CHECKPOINT_GEMINI\n", encoding="utf-8", newline="\n")
        (project / "GEMINI.md").write_text(
            f"# Fixture Gemini instructions\n\n{before_import}\n\n{after_import}## Current Objectives\n\n- Gemini owns this "
            f"objective.\n\n## Resume State\n\n- [Gemini checkpoint]({checkpoint}): Gemini resume state.\n",
            encoding="utf-8", newline="\n")
        manifest["context"]["required_documents"].append(checkpoint)
        manifest["context"]["router_targets"]["GEMINI.md"] = [checkpoint]
        manifest["context"]["checkpoints"]["GEMINI.md"] = checkpoint
        manifest["context"]["router_imports"] = {"GEMINI.md": "AGENTS.md"}
        if mutation == "router-import-none-own":
            manifest["context"]["router_parity"]["harness_sections"] = []
        if mutation == "router-import-in-parity":
            manifest["context"]["router_parity"]["routers"].append("GEMINI.md")
        if mutation == "router-import-parity-text":
            manifest["context"]["router_parity"] = "AGENTS.md"
    if mutation in {"routers-differ", "routers-differ-unrouted"}:
        # Each agent has its own context: Claude Code's router leaves out a document that Codex's still routes.
        manifest["context"]["router_parity"] = None
        for router_name in ["CLAUDE.md"] + (["AGENTS.md"] if mutation == "routers-differ-unrouted" else []):
            manifest["context"]["router_targets"][router_name].remove("context/GOTCHA.md")
            router = project / router_name
            text = router.read_text(encoding="utf-8")
            if text.count("- [GOTCHA](context/GOTCHA.md)\n") != 1:
                raise RuntimeError(f"the fixture's {router_name} route to GOTCHA.md changed form")
            router.write_text(text.replace("- [GOTCHA](context/GOTCHA.md)\n", ""), encoding="utf-8", newline="\n")
    if mutation == "trees-missing-docs-folder":
        del manifest["context"]["docs_folder"]
    if mutation == "trees-retired-keys":
        manifest["context"]["features_index"] = "FEATURES.md"
    if mutation == "trees-retired-issue-records":
        manifest["context"]["issue_records"] = {"context/VULNERABILITIES.md": []}
    if mutation == "missing-provider-matrix":
        del manifest["providers"]["claude"]
    if mutation == "managed-setting-override":
        manifest["providers"]["claude"]["settings"]["permissions.deny"] = []
    if fixture_terminal is not None:
        manifest["workspace"]["terminal"] = fixture_terminal
    if mutation in DECISION_RECORDS:
        manifest["context"]["documents"] = {"decisions": "context/OWNER_DECISIONS.md"}
        (project / "context" / "OWNER_DECISIONS.md").write_text(DECISION_RECORDS[mutation], encoding="utf-8", newline="\n")
    if mutation == "frontmatter-generated-router":
        manifest["context"]["document_frontmatter"] = True
        document_types = {
            **dict.fromkeys((item for item in required_context_documents if item not in tree_documents), "context-document"),
            **dict.fromkeys(router_targets, "router"),
            **dict.fromkeys(checkpoints.values(), "checkpoint"),
        }
        stamp = FRONTMATTER.now()
        for relative, kind in document_types.items():
            path = project / relative
            text = FRONTMATTER.render(path.read_text(encoding="utf-8"), stamp, kind, f"Context for {path.stem}.")
            path.write_text(text, encoding="utf-8", newline="\n")
    if mutation in {"tool-map", "tool-map-stale"}:
        manifest["context"]["tools_root"] = "tools"
        manifest["context"].setdefault("documents", {})["tools"] = "context/TOOLS.yaml"
        (project / "tools").mkdir(parents=True, exist_ok=True)
        (project / "tools" / "fixture_tool.py").write_text(FIXTURE_TOOL, encoding="utf-8", newline="\n")
        text, _ = TOOL_MAP_MODULE.build(TOOL_MAP_MODULE.folder_items(project, project / "tools"), False)
        if mutation == "tool-map-stale":
            text = text.replace("[--apply]", "--apply")
        (project / "context" / "TOOLS.yaml").write_text(text, encoding="utf-8", newline="\n")
    manifest_path = container / "manifest.json"
    write_json(manifest_path, manifest)
    return manifest_path, project


# The fixture's GEMINI.md: the text around its import line, and what comes before its own sections.
ROUTER_IMPORTS = {
    "router-import": ("@./AGENTS.md", "## Gemini Notes\n\n- A section only this router has. `@./AGENTS.md` in code imports nothing.\n\n"
                      "```markdown\n@./AGENTS.md\n```\n\n"),
    "router-import-tildes-too": ("~~~\n@./AGENTS.md\n~~~\n\n@./AGENTS.md", ""),
    "router-import-missing": ("Read AGENTS.md first.", ""),
    "router-import-code-only": ("`@./AGENTS.md`", ""),
    "router-import-comment-too": ("<!-- This file has @./AGENTS.md in it. -->\n\n@./AGENTS.md", ""),
    "router-import-repeats-shared": ("@./AGENTS.md", "## Shared Routes\n\n- A copy of a section AGENTS.md already brings.\n\n"),
    "router-import-none-own": ("@./AGENTS.md", ""),
    "router-import-in-parity": ("@./AGENTS.md", ""),
    "router-import-parity-text": ("@./AGENTS.md", ""),
}
FIXTURE_TOOL = (
    '"""Fixture project tool."""\nimport argparse\n\n'
    'TOOL_MAP = {"tags": ["implementation"], "lint": "none", "usage": "references/fixture.md", "skill": "fixture-skill", "project": True}\n\n\n'
    "def main(argv=None):\n    parser = argparse.ArgumentParser()\n    parser.add_argument(\"--apply\", action=\"store_true\")\n"
    "    parser.parse_args(argv)\n\n\nif __name__ == \"__main__\":\n    main()\n"
)


DECISION_RECORD_HEAD = (
    "# Owner decisions\n\nThis record holds the owner's rules.\n\n## Build files\n\n- Makefiles indent with tabs.\n"
    "  ```yaml\n  id: 4dc67b6eea2a\n  type: duty\n  tags: [implementation]\n  edited: 2026-11-24\n"
    "  origin: {log: D:/logs/11111111-aaaa.jsonl, line: 3, words: \"Use tabs in Makefiles\"}\n  lint: none\n  ```\n"
    "- Shell scripts start with a shebang line.\n"
    "  ```yaml\n  id: 9b1e5c0d7a23\n  strength: SHOULD\n  type: duty\n  tags: [implementation, runtime]\n  edited: 2026-10-02\n"
    "  origin: {log: not on disk, words: \"shebang first\"}\n  lint: none\n  ```\n"
)
DECISION_RECORDS = {
    "decision-record": DECISION_RECORD_HEAD,
    "decision-record-quoted": DECISION_RECORD_HEAD + "\n> Use tabs in Makefiles please, i keep fixing this\n",
    "decision-record-unsourced": DECISION_RECORD_HEAD + "- Every script has a self-test.\n",
    "decision-record-old-sources": DECISION_RECORD_HEAD + "- Every script has a self-test.\n  - 2026-11-24: [11111111-aaaa.jsonl, line 5](file:///D:/logs/11111111-aaaa.jsonl#L5), `self-test please`\n",
}


def physical_containment_fixture(root: Path) -> bool:
    lexical_candidate = os.path.abspath(root / "linked-config" / "project.code-workspace")
    outside_candidate = os.path.abspath(root.parent / "outside-config" / "project.code-workspace")
    original_realpath = os.path.realpath

    def simulated_realpath(value: str | bytes | os.PathLike[str] | os.PathLike[bytes]) -> str:
        absolute = os.path.abspath(os.fspath(value))
        if os.path.normcase(absolute) == os.path.normcase(lexical_candidate):
            return outside_candidate
        return original_realpath(absolute)

    with mock.patch("os.path.realpath", side_effect=simulated_realpath):
        try:
            project_path(root, "linked-config/project.code-workspace")
        except ValueError as exc:
            return "leads outside the root" in str(exc)
    return False


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="project-setup-fixtures-", dir=work))
    if os.path.commonpath((canonical(work), canonical(temporary))) != canonical(work):
        raise RuntimeError("a sample folder is outside the --work folder")
    summary = Report()
    probe = Report()
    probe.pass_("context_placeholders", "filled")
    probe.not_run("hooks_codex", "not selected")
    independent = not incomplete(probe, ["claude"]) and incomplete(probe, ["codex-cli"])
    probe.not_run("live_claude_hooks_fired", "missing")
    (summary.pass_ if independent and incomplete(probe, ["claude"]) else summary.fail)(
        "combined_scope", "require missing live evidence only for selected clients")
    probe.fail("machine_setup", "missing DEVTOOLS")
    (summary.pass_ if incomplete(probe, ["codex-cli"]) else summary.fail)(
        "machine_missing", "project success cannot conceal missing machine state")
    (summary.pass_ if "--project-root ." in hook_command() and "-I -B" in hook_command() else summary.fail)(
        "resolved_command", hook_command())
    temp_rows = Report()   # Codex reads TMPDIR only off Windows, and its temp folder can be the project folder itself
    for given in (str(Path.cwd()), None, " ", str(temporary)):
        check_codex_tmpdir(temp_rows, {} if given is None else {"TMPDIR": given}, canonical(Path.cwd()))
    states = [row.status for row in temp_rows.checks]
    (summary.pass_ if states == ["passed", "failed", "failed", "failed"] else summary.fail)(
        "codex_tmpdir", f"a TMPDIR that is missing, empty or another folder is reported, also in the project folder ({states})")
    # A folder name that two folders have says neither; the same folder listed twice is still one.
    here, there, read = Path.cwd(), temporary / "twin", []
    for listed in ([("A", here)], [("A", here), ("A", here)], [("A", here), ("A", there)], [("A", here), ("A", there), ("A", here)],
                   [("A", here), ("B", there)]):
        for value in ("${workspaceFolder:A}", "${workspaceFolder}"):
            try:
                read.append(expand_workspace_value(value, named_folders(listed)) == str(here))
            except ValueError as error:
                read.append("says neither" if "says neither" in str(error) else "alone")
    (summary.pass_ if read == [True] * 4 + ["says neither"] * 4 + [True, "alone"] else summary.fail)(
        "folder_names_read", f"a folder name that two folders have is refused, and one folder listed twice is not ({read})")
    # A skill source's root may name its folder through an environment variable, which must hold an absolute folder.
    saved = os.environ.get("FIXTURE_SKILLS_ROOT")
    try:
        os.environ["FIXTURE_SKILLS_ROOT"] = str(temporary)
        named = expand_folder("$FIXTURE_SKILLS_ROOT/group", "root") == temporary / "group"
        refused = []
        for value in ("$FIXTURE_SKILLS_UNSET", "relative/skills"):
            try:
                expand_folder(value, "root")
            except ValueError:
                refused.append(value)
    finally:
        if saved is None:
            os.environ.pop("FIXTURE_SKILLS_ROOT", None)
        else:
            os.environ["FIXTURE_SKILLS_ROOT"] = saved
    (summary.pass_ if named and len(refused) == 2 else summary.fail)(
        "skill_source_root",
        f"a skill source root written as $NAME/<rest> expands, and an unset variable and a relative folder are refused (refused {refused})",
    )
    # A venv's interpreter that is a symbolic link to the base Python is not the base Python: the comparison follows
    # the folders' links, never the interpreter file's own.
    venv_python, base_python = temporary / "venv" / "bin" / "python", temporary / "base" / "python3"
    real_realpath = os.path.realpath
    os.path.realpath = lambda value, *args, **kwargs: (os.fspath(base_python) if os.path.abspath(os.fspath(value))
                                                       == os.fspath(venv_python) else real_realpath(value, *args, **kwargs))
    try:
        followed = canonical(venv_python) == canonical(base_python)
        kept = interpreter_path(venv_python) != interpreter_path(base_python)
        same = interpreter_path(venv_python) == interpreter_path(str(temporary / "venv" / "." / "bin" / "python"))
    finally:
        os.path.realpath = real_realpath
    (summary.pass_ if followed and kept and same else summary.fail)(
        "interpreter_symlink_kept",
        f"a venv python linking to the base Python is compared as itself (canonical follows: {followed}, kept apart: "
        f"{kept}, same path written two ways: {same})",
    )
    # An expanded repository copy's links are not router links, in a CRLF router too; a marker inside a fenced
    # example is not a marker, so the router links after it are still checked.
    router_file = temporary / "router" / "CLAUDE.md"
    router_file.parent.mkdir()
    copy = "<!-- agents-file begin {\"name\": \"r\"} -->\n[far](../../elsewhere/x.md)\n<!-- agents-file end {\"name\": \"r\"} -->\n"
    example = "```md\n<!-- agents-file begin {\"name\": \"e\"} -->\n```\n"
    try:
        crlf = markdown_link_targets(("# R\n\n" + copy + "\n- [a](a.md)\n").replace("\n", "\r\n"), router_file,
                                     router_file.parent)
        fenced = markdown_link_targets("# R\n\n" + example + "- [a](a.md)\n" + copy + "- [b](b.md)\n", router_file,
                                       router_file.parent)
        expanded_ok = len(crlf) == 1 and len(fenced) == 2
    except ValueError as error:
        expanded_ok, crlf, fenced = False, str(error), None
    (summary.pass_ if expanded_ok else summary.fail)(
        "expanded_copy_links", f"expanded copies are left out of router links in LF and CRLF routers, and a fenced "
        f"example marker hides nothing ({crlf}, {fenced})")
    # A hook file that the manifest asks for fails while it is missing or unreadable. Codex's trust is the owner's step after
    # setup: not run until taken, passed once taken.
    saved = os.environ.get("CODEX_HOME")
    hook_root, codex_folder = temporary / "hook-rows", temporary / "hook-rows-codex"
    options = b" --harness codex --project-root ."
    handler = json.dumps({"hooks": {event: [{"hooks": [{"type": "command", "command": "python context/scripts/context_hooks.py" + options.decode()}]}]
                                    for event in HOOK_CHECKER.CLAUDE_EVENTS}}).encode("utf-8")

    def hook_rows(**manifest: Any) -> dict[str, str]:
        report = Report()
        check_hook_setup(report, {"providers": {"claude": {}, "codex": {}}, **manifest}, hook_root)
        return {check.code: check.status for check in report.checks}

    try:
        for folder in (hook_root / ".claude", hook_root / ".codex", codex_folder):
            folder.mkdir(parents=True)
        os.environ["CODEX_HOME"] = str(codex_folder)
        before = hook_rows()
        choices = {"claude alone": hook_rows(context={"hook_clients": ["claude"]}), "none": hook_rows(context={"hook_clients": []}),
                   "not a list": hook_rows(context={"hook_clients": "claude"}),
                   "unknown": hook_rows(context={"hook_clients": ["claude", "cursor"]}), "docs": hook_rows(context={"docs_folder": "docs"}),
                   "docs, none": hook_rows(context={"docs_folder": "docs", "hook_clients": []})}
        (hook_root / ".codex" / "hooks.json").write_bytes(b'{"hooks": {"Stop": []}}')
        choices.update({"other hooks": hook_rows(), "other hooks, none": hook_rows(context={"hook_clients": []})})
        chosen = {name: [rows.get(code) for code in ("hook_clients", "hooks_claude", "hooks_codex")] for name, rows in choices.items()}
        (summary.pass_ if chosen == {
            "claude alone": [None, "failed", "skipped"], "none": [None, "skipped", "skipped"], "not a list": ["failed", None, None],
            "unknown": ["failed", None, None], "docs": ["failed", None, None], "docs, none": [None, "skipped", "skipped"],
            "other hooks": [None, "failed", "failed"], "other hooks, none": [None, "skipped", "skipped"]} else summary.fail)(
            "hook_choice", f"missing hooks fail unless context.hook_clients leaves them out ({chosen})")
        both = {"claude": {}, "codex": {}}
        harnesses = [hook_harnesses({"providers": providers, "context": context}, hook_root) for providers, context in (
            (both, {}), ({"codex": {}}, {}), (both, {"hook_clients": ["codex-vscode"]}), (both, {"docs_folder": "./context/"}))]
        (summary.pass_ if harnesses == [["claude", "codex"], ["codex"], ["codex"], ["claude", "codex"]] else summary.fail)(
            "hook_harnesses", f"with no list, every declared harness gets its hooks ({harnesses})")
        (hook_root / ".claude" / "settings.local.json").write_bytes(b"\xef\xbb\xbf" + handler)
        (hook_root / ".codex" / "hooks.json").write_bytes(handler)
        (codex_folder / "config.toml").write_bytes(f"[projects.'{hook_root}']\ntrust_level = \"trusted\"\n".encode("utf-8"))
        unguarded = hook_rows()
        (hook_root / "context" / "scripts").mkdir(parents=True)
        project_scripts = hook_root / "context" / "scripts"
        for name in HOOK_CHECKER.GIT_PARTS:
            shutil.copyfile(Path(__file__).resolve().parent / "context_management" / name, project_scripts / name)
        after = hook_rows()
        rows = {"unguarded": unguarded, "off, still refusing": hook_rows(git_blocks=False)}
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(b"PreToolUse", b"Other"))
        rows.update({"on, but no PreToolUse": hook_rows(), "off, no PreToolUse": hook_rows(git_blocks=False)})
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(b"SessionStart", b"Other"))
        some = [hook_rows(context={"hook_clients": clients})["hooks_codex"] for clients in (["codex-cli"], [])]
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(b"--project-root .", b"--project-root ../moved"))
        rows["on, for another folder"] = hook_rows()
        some.append(rows["on, for another folder"]["hooks_codex"])
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(
            b"context/scripts/context_hooks.py", b"'x " + GIT_FLAG.encode() + b"/../context/scripts/context_hooks.py'"))
        rows["on, flag in a path"] = hook_rows()
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(options, b""))
        rows["on, without options"] = hook_rows()
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(b"context_hooks.py", b"context_hooks.py " + GIT_FLAG.encode()))
        rows.update({"on, but allowed": hook_rows(), "off": hook_rows(git_blocks=False)})
        (project_scripts / "git_guard.py").write_bytes(b"")
        rows["off, broken guard"] = hook_rows(git_blocks=False)
        shutil.copyfile(Path(__file__).resolve().parent / "context_management" / "git_guard.py", project_scripts / "git_guard.py")
        (hook_root / ".codex" / "hooks.json").unlink()
        rows["no hooks"] = hook_rows(context={"hook_clients": []})
        (hook_root / ".codex" / "hooks.json").write_bytes(handler)
        said = {name: value.get("git_blocks_codex") for name, value in rows.items()}
        (summary.pass_ if said == {"unguarded": "failed", "off, still refusing": "failed", "no hooks": "warning",
                                   "on, but no PreToolUse": "failed", "off, no PreToolUse": "skipped", "on, flag in a path": "passed", "on, for another folder": "failed",
                                   "on, without options": "failed",
                                   "on, but allowed": "failed", "off": "skipped", "off, broken guard": "failed"} else summary.fail)(
            "git_block_rows", f"the hook file and the manifest must agree on whether agents may change Git ({said})")
        (summary.pass_ if some == ["failed", "passed", "failed"] and rows["on, but no PreToolUse"]["hooks_codex"] == "failed" else summary.fail)(
            "hook_events", f"a hook file that the manifest asks for and that leaves an event out, or serves another folder, fails ({some})")
        from unittest.mock import patch
        original_read = Path.read_bytes
        attempts = []
        def deny_codex(path):
            if path.name == "hooks.json":
                attempts.append(path)
                raise PermissionError("fixture")
            return original_read(path)
        with patch.object(Path, "read_bytes", deny_codex):
            scoped = Report()
            check_hook_setup(scoped, {"providers": {"codex": {}}}, hook_root, ["claude"])
            skipped = not attempts and scoped.count("skipped") == 2
            check_hook_setup(scoped, {"providers": {"codex": {}}}, hook_root, ["codex-cli"])
        (summary.pass_ if skipped and "hooks_codex" in scoped.failed_codes else summary.fail)(
            "selected_hook_reads", "only a selected unreadable file fails")
        with patch.dict(os.environ, DEVTOOLS=str(temporary)):
            marker = temporary / "cm-setup" / "tools-venv.txt"
            marker.parent.mkdir()
            selected = temporary / "venv"
            (selected / "alias").mkdir(parents=True)
            (selected / "pyvenv.cfg").touch()
            marker.write_text(str(selected / "alias" / ".."), encoding="utf-8")
            with patch.object(sys, "prefix", str(selected)):
                matched = not any("selected tools venv" in problem for problem in machine_problems())
            with patch.object(sys, "prefix", str(temporary)):
                matched = matched and any("selected tools venv" in problem for problem in machine_problems())
        (summary.pass_ if matched else summary.fail)("venv_alias", "equivalent directory spellings match")
    finally:
        if saved is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = saved
    wanted_before = {"hooks_claude": "failed", "hooks_codex": "failed", "codex_project_trust": "not-run"}
    wanted_after = {"hooks_claude": "failed", "hooks_codex": "passed", "git_blocks_codex": "passed", "codex_project_trust": "passed"}
    (summary.pass_ if before == wanted_before and after == wanted_after else summary.fail)(
        "hook_setup_rows",
        "missing hook files fail and an untrusted project is not run; a hook file that runs context_hooks.py and a trusted "
        f"project pass, and a hook file with a byte order mark fails (before {before}, after {after})",
    )
    # --report saves the output with its command line, interpreter and exit status, and never overwrites a file.
    report_path = temporary / "evidence" / "report.txt"
    report_path.parent.mkdir()
    # A file that waits under a temporary name can be a link; a hard link shows it without Windows rights.
    mine, planted = temporary / "mine.txt", report_path.with_name("report.txt.partial")
    mine.write_bytes(b"mine")
    try:
        os.link(mine, planted)
    except OSError as error:   # a file system without hard links: a plain file waits there instead
        planted.write_bytes(b"mine")
        summary.skip("report_link", f"no hard links here, so a plain file waited under a temporary name instead: {error}")
    with contextlib.redirect_stdout(io.StringIO()):
        first = run_with_report(report_path, lambda: (print("PASSED   sample: one"), 1)[1])
        again = run_with_report(report_path, lambda: 0)
    saved_bytes = report_path.read_bytes()
    (summary.pass_ if first == 1 and again == 2 and saved_bytes.startswith(b"command: ") and b"\npython: " in saved_bytes
     and b"\nexit: 1\n\nPASSED   sample: one\n" in saved_bytes and b"\r" not in saved_bytes else summary.fail)(
        "report_file",
        f"--report saves the output after the command line, interpreter and exit status, with LF, and refuses an existing "
        f"file (exit {first}, then {again}; {saved_bytes[:60]!r})",
    )
    theirs, draw, kept = report_path.with_name("0" * 16 + ".partial"), os.urandom, False
    theirs.write_bytes(b"theirs")
    os.urandom = bytes
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            run_with_report(report_path.with_name("taken.txt"), lambda: 0)
    except FileExistsError:
        kept = theirs.read_bytes() == b"theirs" and not report_path.with_name("taken.txt").exists()
    finally:
        os.urandom = draw
    theirs.unlink(missing_ok=True)
    (summary.pass_ if kept else summary.fail)("report_taken_name", "a file that already has the name drawn for a report stays as it is")
    (summary.pass_ if mine.read_bytes() == b"mine" and list(report_path.parent.glob("*.partial")) == [planted] else summary.fail)(
        "report_never_through_a_link", "a file that stands under a temporary name is never written to, and none of ours is left behind")
    if physical_containment_fixture(temporary):
        summary.pass_(
            "fixture_configured_path_link_escape",
            "a path that resolves outside the context root was refused",
        )
    else:
        summary.fail(
            "fixture_configured_path_link_escape",
            "a junction or symbolic link that leads outside the context root was not refused",
        )
    cases = [
        ("valid", None, None),
        ("valid-frontmatter-generated-router", "frontmatter-generated-router", None),
        ("valid-single-root", "single-root", None),
        ("valid-launcher-disabled", "launcher-disabled", None),
        ("valid-launcher-code-exe", "launcher-code-exe", None),
        ("valid-hand-maintained-router", "hand-maintained-router", None),
        ("git-blocks-missing", "git-blocks-missing", "claude_git_denials"),
        ("hooks-missing", "hooks-missing", "hooks_claude"),
        ("git-block-one-missing", "git-block-one-missing", "claude_git_denials"),
        ("legacy-schema-3", "legacy-schema-3", "manifest_schema"),
        ("trees-missing-docs-folder", "trees-missing-docs-folder", "docs_folder"),
        ("trees-retired-keys", "trees-retired-keys", "docs_folder"),
        ("trees-missing-gotcha", "trees-missing-gotcha", "gotcha_documents"),
        ("trees-features-hand-edit", "trees-features-hand-edit", "features_documents"),
        ("trees-blockers-bad-name", "trees-blockers-bad-name", "blockers_documents"),
        ("trees-unrouted", "trees-unrouted", "main_document_routes"),
        ("trees-vulnerabilities-hand-edit", "trees-vulnerabilities-hand-edit", "vulnerabilities_documents"),
        ("trees-universal-prefixed", "trees-universal-prefixed", "universal_documents"),
        ("trees-retired-issue-records", "trees-retired-issue-records", "docs_folder"),
        ("invalid-json", "invalid-json", "workspace_json"),
        ("invalid-name-prefix", "invalid-name-prefix", "project_name_prefix"),
        ("name-prefix-not-on-folder", "name-prefix-not-on-folder", "project_name_prefix"),
        ("wrong-root-order", "wrong-root-order", "workspace_root_order"),
        ("unauthorized-root", "unauthorized-root", "workspace_authorized_roots"),
        ("missing-source-root", "missing-source-root", "topology_roots_exist"),
        ("missing-auxiliary-root", "missing-auxiliary-root", "topology_roots_exist"),
        ("duplicate-workspace-name", "duplicate-workspace-name", "workspace_folder_names"),
        ("duplicate-provider-root", "duplicate-provider-root", "claude_access_duplicates"),
        ("duplicate-auxiliary-root", "duplicate-auxiliary-root", "manifest_auxiliary_roots"),
        ("workspace-crlf-eol", "workspace-crlf-eol", "workspace_file_eol"),
        ("enabled-launcher-missing-path", "enabled-launcher-missing-path", "launcher_path"),
        ("launcher-wrong-extension", "launcher-wrong-extension", "launcher_extension"),
        ("launcher-crlf", "launcher-crlf", "launcher_lf"),
        ("launcher-workspace-mismatch", "launcher-workspace-mismatch", "launcher_workspace_target"),
        ("launcher-temp-traversal", "launcher-temp-traversal", "launcher_temp_target"),
        ("launcher-double-start", "launcher-double-start", "launcher_behavior"),
        ("launcher-without-preserve-env", "launcher-without-preserve-env", "launcher_behavior"),
        ("launcher-call-code-cmd", "launcher-call-code-cmd", "launcher_behavior"),
        ("launcher-resolver-injection", "launcher-resolver-injection", "launcher_behavior"),
        ("launcher-path-mutation", "launcher-path-mutation", "launcher_path_mutation"),
        ("launcher-cmd-path-mutation", "launcher-cmd-path-mutation", "launcher_path_mutation"),
        ("inert-launcher-behavior", "inert-launcher-behavior", "launcher_behavior"),
        ("launcher-silent-fallback", "launcher-silent-fallback", "launcher_behavior"),
        ("launcher-code-exe-mismatch", "launcher-code-exe-mismatch", "launcher_behavior"),
        ("launcher-code-exe-invalid", "launcher-code-exe-invalid", "launcher_behavior"),
        ("workspace-path-append", "workspace-path-append", "unapproved_process_path_mutation"),
        ("workspace-terminal-path-key", "workspace-terminal-path-key", "unapproved_process_path_mutation"),
        ("workspace-profile-path-key", "workspace-profile-path-key", "unapproved_process_path_mutation"),
        ("workspace-automation-path-key", "workspace-automation-path-key", "unapproved_process_path_mutation"),
        ("workspace-cmd-path-command", "workspace-cmd-path-command", "unapproved_process_path_mutation"),
        ("workspace-braced-env-path", "workspace-braced-env-path", "unapproved_process_path_mutation"),
        ("workspace-set-item-env-path", "workspace-set-item-env-path", "unapproved_process_path_mutation"),
        ("typed-persistent-path", "typed-persistent-path", "persistent_path_mutation"),
        ("provider-path-key", "provider-path-key", "unapproved_process_path_mutation"),
        ("router-missing-target", "router-missing-target", "router_targets"),
        ("router-comment-only", "router-comment-only", "router_targets"),
        ("router-fenced-only", "router-fenced-only", "router_targets"),
        ("router-inline-code-only", "router-inline-code-only", "router_targets"),
        ("router-malformed-link", "router-malformed-link", "router_targets"),
        ("router-nested-fence-length", "router-nested-fence-length", "router_targets"),
        ("codex-tmpdir-inheritance", "codex-tmpdir-inheritance", "codex_exclude_tmpdir_env"),
        ("codex-slash-tmp", "codex-slash-tmp", "codex_exclude_slash_tmp"),
        ("codex-slash-tmp-number", "codex-slash-tmp-number", "codex_exclude_slash_tmp"),
        ("missing-provider-matrix", "missing-provider-matrix", "manifest_provider_contracts"),
        ("valid-claude-subfolder-root", "valid-claude-subfolder-root", None),
        ("valid-codex-subfolder-root", "valid-codex-subfolder-root", None),
        ("claude-root-not-workspace", "claude-root-not-workspace", "claude_workspace_folders"),
        ("codex-root-not-workspace", "codex-root-not-workspace", "codex_workspace_folders"),
        ("router-shared-drift", "router-shared-drift", "router_parity"),
        ("router-missing-harness-section", "router-missing-harness-section", "router_parity"),
        ("valid-router-import", "router-import", None),
        ("router-import-missing", "router-import-missing", "router_imports"),
        ("router-import-code-only", "router-import-code-only", "router_imports"),
        ("router-import-tildes-too", "router-import-tildes-too", "router_imports"),
        ("router-import-comment-too", "router-import-comment-too", "router_imports"),
        ("router-import-repeats-shared", "router-import-repeats-shared", "router_imports"),
        ("router-import-none-own", "router-import-none-own", "router_imports"),
        ("router-import-in-parity", "router-import-in-parity", "manifest_shape"),
        ("router-import-parity-text", "router-import-parity-text", "manifest_shape"),
        ("valid-routers-differ", "routers-differ", None),
        ("routers-differ-unrouted", "routers-differ-unrouted", "main_document_routes"),
        ("shared-checkpoint", "shared-checkpoint", "router_checkpoints"),
        ("unfilled-placeholder", "unfilled-placeholder", "context_placeholders"),
        ("claude-setting-mismatch", "claude-setting-mismatch", "claude_settings_values"),
        ("codex-setting-missing", "codex-setting-missing", "codex_settings_values"),
        ("managed-setting-override", "managed-setting-override", "claude_settings_values"),
        ("skill-link-missing", "skill-link-missing", "skill_links"),
        ("skill-link-wrong-target", "skill-link-wrong-target", "skill_links"),
        ("valid-skill-sources", "skill-sources", None),
        ("skill-link-wrong-folder", "skill-link-wrong-folder", "skill_links"),
        ("skill-link-unexcluded", "skill-link-unexcluded", "search_exclusions"),
        ("skill-source-unknown-include", "skill-source-unknown-include", "skill_links"),
        ("valid-terminal-profile", "terminal-profile", None),
        ("terminal-profile-drift", "terminal-profile-drift", "workspace_terminal"),
        ("terminal-profile-no-activate", "terminal-profile-no-activate", "python_venv" if os.name == "nt" else None),
        ("venv-missing", "venv-missing", "python_venv"),
        ("venv-interpreter-mismatch", "venv-interpreter-mismatch", "python_path_resolved"),
        ("venv-undecided", "venv-undecided", "python_venv"),
        ("venv-relative", "venv-relative", "python_venv"),
        ("venv-drive-relative", "venv-drive-relative", "python_venv"),
        ("legacy-python-interpreter", "legacy-python-interpreter", "python_venv"),
        ("valid-venv-shared", "venv-toolkit", None),
        ("valid-venv-tokenized", "venv-tokenized", None),
        ("valid-decision-record", "decision-record", None),
        ("decision-record-quoted", "decision-record-quoted", "decision_record"),
        ("decision-record-unsourced", "decision-record-unsourced", "decision_record"),
        ("decision-record-old-sources", "decision-record-old-sources", "decision_record"),
        ("work-root-missing", "work-root-missing", "work_root"),
        ("work-root-outside", "work-root-outside", "work_root"),
        ("session-log-copies-missing", "session-log-copies-missing", "session_log_copies"),
        ("valid-tool-map", "tool-map", None),
        ("tool-map-stale", "tool-map-stale", "tool_map"),
    ]
    exact_failure_codes = {
        "work-root-missing": {"work_root"},
        "work-root-outside": {"work_root"},
        "session-log-copies-missing": {"session_log_copies"},
        "tool-map-stale": {"tool_map"},
        "terminal-profile-drift": {"workspace_terminal"},
        "venv-missing": {"python_venv", "python_interpreter_exists"},
        "venv-interpreter-mismatch": {"python_path_resolved"},
        "venv-undecided": {"python_venv"},
        "legacy-python-interpreter": {"python_venv"},
        "decision-record-quoted": {"decision_record"},
        "decision-record-unsourced": {"decision_record"},
        "decision-record-old-sources": {"decision_record"},
        "claude-root-not-workspace": {"claude_workspace_folders"},
        "codex-root-not-workspace": {"codex_workspace_folders"},
        "router-shared-drift": {"router_parity"},
        "router-missing-harness-section": {"router_parity"},
        "router-import-missing": {"router_imports"},
        "router-import-code-only": {"router_imports"},
        "router-import-tildes-too": {"router_imports"},
        "router-import-comment-too": {"router_imports"},
        "router-import-repeats-shared": {"router_imports"},
        "router-import-none-own": {"router_imports", "router_parity"},
        "router-import-in-parity": {"manifest_shape"},
        "router-import-parity-text": {"manifest_shape"},
        "routers-differ-unrouted": {"main_document_routes"},
        "shared-checkpoint": {"router_checkpoints"},
        "unfilled-placeholder": {"context_placeholders"},
        "claude-setting-mismatch": {"claude_settings_values"},
        "codex-setting-missing": {"codex_settings_values"},
        "managed-setting-override": {"claude_settings_values"},
        "skill-link-missing": {"skill_links"},
        "skill-link-wrong-target": {"skill_links"},
        "skill-link-wrong-folder": {"skill_links"},
        "skill-link-unexcluded": {"search_exclusions"},
        "skill-source-unknown-include": {"skill_links"},
        "git-blocks-missing": {"claude_git_denials"},
        "hooks-missing": {"hooks_claude", "hooks_codex"},
        "git-block-one-missing": {"claude_git_denials"},
        "legacy-schema-3": {"manifest_schema"},
        "trees-missing-docs-folder": {"docs_folder"},
        "trees-retired-keys": {"docs_folder"},
        "trees-missing-gotcha": {"gotcha_documents"},
        "trees-features-hand-edit": {"features_documents"},
        "trees-blockers-bad-name": {"blockers_documents"},
        "trees-unrouted": {"main_document_routes"},
        "trees-vulnerabilities-hand-edit": {"vulnerabilities_documents"},
        "trees-universal-prefixed": {"universal_documents"},
        "trees-retired-issue-records": {"docs_folder"},
    }
    tree_codes = {"docs_folder", "main_document_routes", *(f"{kind}_documents" for kind in TREE_LINTS)}
    # The samples read an empty Codex home of their own, never the user's.
    saved_home = os.environ.get("CODEX_HOME")
    os.environ["CODEX_HOME"] = str(temporary / "codex-home")
    try:
        for name, mutation, expected_failure in cases:
            case_root = temporary / name
            manifest, project = build_fixture(case_root, mutation)
            if mutation == "venv-toolkit":
                # The sample's venv stands in for the one running the context scripts: a shared venv validates clean.
                saved_toolkit = globals()["toolkit_venv"]
                globals()["toolkit_venv"] = lambda: case_root / "venv"
                try:
                    result = validate_setup(manifest, project)
                finally:
                    globals()["toolkit_venv"] = saved_toolkit
            else:
                result = validate_setup(manifest, project)
            failures = [check for check in result.checks if check.status == "failed"]
            if expected_failure is None:
                if failures:
                    summary.fail(f"fixture_{name}", f"the valid sample failed: {[check.code for check in failures]}")
                elif any(check.status == "warning" and "venv" in check.code for check in result.checks):
                    summary.fail(f"fixture_{name}", "a project sharing a venv, the tools' included, was warned")
                elif name == "valid" and not tree_codes <= {check.code for check in result.checks if check.status == "passed"}:
                    summary.fail(f"fixture_{name}", f"the document tree checks did not all pass: {sorted(tree_codes)}")
                elif os.name == "nt" and name in ("valid", "valid-terminal-profile") and not any(
                        check.code == "workspace_terminal" and check.status == ("warning" if name == "valid" else "passed")
                        for check in result.checks):
                    summary.fail(f"fixture_{name}", "a workspace without a terminal profile must be warned, and one "
                                 "with the declared profile must pass")
                else:
                    summary.pass_(f"fixture_{name}", "the valid sample passed")
            elif expected_failure in result.failed_codes:
                for check in failures:
                    print(f"EXPECTED FAILED {name}/{check.code}: {check.detail}")
                expected_codes = exact_failure_codes.get(name)
                observed_codes = set(result.failed_codes)
                # Some samples fail with a code another fault shares, so their reason is checked as well.
                reason = {"legacy-python-interpreter": "replaced by workspace.python_venv",
                          "venv-undecided": "undecided", "venv-relative": "bare relative path", "venv-drive-relative": "bare relative path"}.get(name)
                details = " ".join(check.detail for check in failures if check.code == expected_failure)
                if expected_codes is not None and observed_codes != expected_codes:
                    summary.fail(
                        f"fixture_{name}",
                        f"expected only the failures {sorted(expected_codes)}; got {sorted(observed_codes)}",
                    )
                elif reason is not None and reason not in details:
                    summary.fail(f"fixture_{name}", f"the failure does not say {reason!r}: {details}")
                else:
                    summary.pass_(f"fixture_{name}", f"the sample was refused with the expected code {expected_failure}")
            else:
                summary.fail(
                    f"fixture_{name}",
                    f"the expected failure {expected_failure} did not occur; got {sorted(result.failed_codes)}",
                )
    finally:
        if saved_home is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = saved_home
        if os.path.commonpath((canonical(work), canonical(temporary))) == canonical(work):
            shutil.rmtree(temporary)
    emit(summary)
    return 1 if summary.count("failed") else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", nargs="+", choices=("claude", "codex-cli", "codex-vscode"),
                        help="add machine and live checks for these clients and fail on missing evidence")
    parser.add_argument("--manifest", type=Path, help="the setup manifest")
    parser.add_argument("--project-root", type=Path, help="the project's context root; it must equal project.context_root")
    parser.add_argument("--report", type=Path, help="also save the output to this new file, headed by the command "
                        "line, the interpreter and the exit status")
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample projects")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return run_with_report(args.report, lambda: validate_main(args))


def validate_main(args: argparse.Namespace) -> int:
    if sys.version_info < (3, 12):
        print(f"FAILED   python_version: Python 3.12+ required; running {sys.version.split()[0]}")
        print("SUMMARY passed=0 failed=1 skipped=0 not-run=0")
        return 2
    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --self-test needs --work, an approved folder for its sample files")
            print("SUMMARY passed=0 failed=1 skipped=0 not-run=0")
            return 2
        try:
            return run_self_test(args.work)
        except Exception as exc:  # Keep malformed fixture/tool failures inside the status contract.
            print(f"FAILED   self_test_exception: {type(exc).__name__}: {exc}")
            print("SUMMARY passed=0 failed=1 skipped=0 not-run=0")
            return 2
    if args.clients and args.manifest is None and args.project_root is not None:
        report = Report()
        report.fail("manifest_json", "missing --manifest. Run master setup and keep its setup-manifest.json")
        combined_checks(report, args.project_root.resolve(), args.clients)
        emit(report)
        print("MACHINE + PROJECT + CLIENTS: INCOMPLETE")
        return 1
    if args.manifest is None or args.project_root is None:
        print("FAILED   arguments: --manifest and --project-root are required unless --self-test is used")
        print("SUMMARY passed=0 failed=1 skipped=0 not-run=0")
        return 2
    try:
        report = validate_setup(Path(os.path.abspath(args.manifest)), Path(os.path.abspath(args.project_root)), args.clients)
        if args.clients:
            combined_checks(report, args.project_root.resolve(), args.clients)
    except Exception as exc:  # Refuse unsafe input without emitting a traceback-only result.
        print(f"FAILED   validator_exception: {type(exc).__name__}: {exc}")
        print("SUMMARY passed=0 failed=1 skipped=0 not-run=0")
        return 2
    emit(report)
    if args.clients:
        pending = incomplete(report, args.clients)
        print("MACHINE + PROJECT + CLIENTS:", "INCOMPLETE" if pending else "CHECKS PASSED",
              "(terminal, repeat apply and owner decisions require separate evidence)")
        return int(pending)
    print("PROJECT ONLY: machine and client execution were not verified. Use --clients for combined checks.")
    return 1 if report.count("failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
