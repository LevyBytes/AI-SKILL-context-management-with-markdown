#!/usr/bin/env python3
"""Tests for scripts/initialize-project.py."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("initialize-project.py")

ROUTER_COMMAND = re.compile(r"`([^`]+ -X utf8 -I -B [^`]+)`")
# Each line of SETUP_PARSE_COMMANDS through PowerShell's parser; the exit status counts the lines it refuses.
PARSE_POWERSHELL = (
    "$failed = 0; foreach ($line in ($env:SETUP_PARSE_COMMANDS -split [char]10)) { $errors = $null; "
    "[void][System.Management.Automation.Language.Parser]::ParseInput($line, [ref]$null, [ref]$errors); "
    "if ($errors.Count) { $failed++; $line; $errors[0].Message } }; exit $failed"
)
RUN_POWERSHELL = "Invoke-Expression $env:SETUP_RUN_COMMAND; exit $LASTEXITCODE"


def powershell_program() -> str | None:
    """Windows PowerShell on Windows, or PowerShell 7 where it is installed."""
    return (shutil.which("powershell.exe") if os.name == "nt" else None) or shutil.which("pwsh")


def posix_program() -> str | None:
    """A POSIX sh, such as Git for Windows' or the system's; on Windows never one under the Windows folder, where the
    launchers of WSL live."""
    program = shutil.which("sh")
    windows = os.environ.get("SystemRoot")
    if program and os.name == "nt" and windows and S.V.lexically_within(windows, program):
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
    manifest = substitute(S.V.strict_json((S.ASSETS / template).read_bytes(), template), replacements)
    leftover = S.V.TEMPLATE_PLACEHOLDER.findall(json.dumps(manifest))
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
    path.write_bytes(S.json_bytes(manifest))
    return path, root


def stand_in_venv(folder: Path) -> Path:
    """A folder with the pyvenv.cfg and interpreter file that setup and the validator look for, made in no time."""
    interpreter = Path(S.V.venv_interpreter(str(folder)))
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
        filled = S.V.TEMPLATE_PLACEHOLDER.sub("filled", text)
        if filled != text:
            path.write_bytes(S.text_bytes(filled))


def read_text(path: Path) -> str:
    """A missing file reads as empty, so a self-test check fails instead of the whole self-test."""
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def failed_codes(manifest: Path, root: Path) -> set[str]:
    return set(S.V.validate_setup(manifest, root).failed_codes)


DECISIONS_TRIGGER = (
    "- [context/OWNER_DECISIONS.md](context/OWNER_DECISIONS.md): Open when the owner's intent, authorization or an earlier ruling matters; "
    "it holds the owner's rules as short statements, each with its ID, type, tags, last edited date, origin message and lint."
)
DECISIONS_RULE = "Manage definitions, universal rules, features, blockers, gotchas, debrief entries, vulnerabilities and owner decisions with `context/scripts/<name>.py`, as `context/manuals/<name>.md` shows."
# The rules from universal-defaults.md, in its order, as a new project's UNIVERSAL.md holds them.
EVERY_PROJECT_RULES = (
    "The safety rules outrank every other rule.",
    "Ask the owner before every new install of any kind, and install nothing without the owner's yes.",
    "When an action could harm the host machine or its environment, explain the risk to the owner and wait for the owner's decision before acting.",
    "Current owner instructions control; preserve settled decisions and concurrent work.",
    "Before acting, state the scope.",
    "Do not make uninformed decisions.",
    "Before removing anything, find in the project records why it exists and keep its purpose served; with no record, ask the owner first.",
    "Read and write a project's context only inside that project; other projects stay read only unless the owner asks for edits.",
    "Run no Git command that changes anything, directly or through a script; read-only Git commands are fine. Staging, commits, pushes and publication belong to the owner. Opening a PR is a mutating git command.",
    "LLM settings, hooks, permissions, configuration and PATH changes require exact owner authorization.",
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
    summary = S.V.Report()
    quiet: Callable[[str], None] = lambda _line: None

    def expect(code: str, condition: bool, detail: str) -> None:
        (summary.pass_ if condition else summary.fail)(code, detail)

    # The validator reads Codex's trust from an empty Codex home of the self-test's own, never the user's.
    saved_home = os.environ.get("CODEX_HOME")
    os.environ["CODEX_HOME"] = str(temporary / "codex-home")
    try:
        base = temporary / "hub"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json", hub=3, launcher=True, skill=True, terminal=True)
        status = S.initialize(manifest, root, apply=False, out=quiet)
        expect("init_dry_run", status == 0 and not root.exists(), f"dry run exits 0 and writes nothing (exit {status})")
        printed: list[str] = []
        status = S.initialize(manifest, root, apply=True, out=printed.append)
        codes = failed_codes(manifest, root)
        steps = [line for line in printed if line.startswith("NEXT ")]
        for name in ("AGENTS.md", "CLAUDE.md"):
            def routes(selection):
                return S.task_routes(root / name, root, root / "context", S.command_form({}), selection)
            expect("hook_scope_" + name, "--clients claude" in routes(["claude"])
                   and "--clients codex-cli codex-vscode" in routes(["codex-cli", "codex-vscode"])
                   and "check_hooks.py" not in routes([]) and "[Hooks]" in routes([])
                   and "check_hooks.py" in routes(None) and "--clients" not in routes(None),
                   "router respects explicit, empty and omitted client selections")
        check = S.V.Report()
        for name in ("hooks_claude", "hooks_codex", "codex_project_trust"):
            check.not_run(name, "missing")
        for shell in S.COMMAND_SHELLS:
            scope_file = temporary / f"scope-{shell}.json"
            scope_file.write_text(json.dumps({"context": {"command_shell": shell}}), encoding="utf-8")
            only = " ".join(S.closing_steps(check, scope_file, ["claude"]))
            expect("scope_" + shell, "--install claude" in only and "--clients claude" in only
                   and "codex" not in only.lower() and (only.count("& '") == 2 if shell == "powershell" else "& '" not in only),
                   "only Claude installation and verification in the configured shell")
            expect("no_hooks_" + shell, not S.closing_steps(check, scope_file, []), "no hooks selected")
        expect(
            "init_closing_list",
            len(steps) == 7 and "--install claude --apply" in steps[1] and "--install codex --apply" in steps[1]
            and "trust the project in Codex" in steps[2] and "launcher" in steps[5] and "check_hooks.py" in steps[6],
            "apply ends with what is still open and who does it: placeholders, the hook files, Codex project trust, "
            f"Codex hook trust, Claude Code workspace trust, the launcher and the hook check ({steps})",
        )
        rows = [line for line in printed if line.split(" ", 1)[0] in ("PASSED", "FAILED", "SKIPPED", "NOT-RUN", "WARNING")]
        standalone = S.V.validate_setup(manifest, root)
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
        expect("init_hub_apply", status == S.PLACEHOLDERS_LEFT and codes == {"context_placeholders"}, f"hub setup leaves only placeholders (exit {status}, failed {sorted(codes)})")
        workspace_file = S.V.project_path(root, json.loads(manifest.read_text(encoding="utf-8"))["paths"]["workspace"])
        written = json.loads(workspace_file.read_text(encoding="utf-8"))["settings"]
        command = (written.get(S.V.WINDOWS_PROFILES, {}).get(FIXTURE_PROFILE, {}).get("args") or [""])[-1]
        expect(
            "init_terminal_profile",
            written.get(S.V.WINDOWS_DEFAULT_PROFILE) == FIXTURE_PROFILE and "Launch-VsDevShell.ps1" in command
            and "Activate.ps1" in command and written.get("files.eol") == "\n",
            "the workspace gets LF files.eol and a default Developer PowerShell profile that activates Python",
        )
        launcher_bytes = (root / "open_Fixture_vscode.cmd").read_bytes() if (root / "open_Fixture_vscode.cmd").is_file() else b""
        templates_enable = all(
            S.V.strict_json((S.ASSETS / name).read_bytes(), name)["launcher"]["enabled"] is True
            and S.V.strict_json((S.ASSETS / name).read_bytes(), name)["paths"]["launcher"] == "__LAUNCHER_FILE__"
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
            (root / "context" / S.TASKS_FILE).read_bytes() == S.EMPTY_TASKS.encode("utf-8")
            and all("[Hooks](context/manuals/hooks.md)" in text and "check_hooks.py" in text
                    and "tasks.py" in text for text in routers),
            "setup writes an empty context/TASKS.json, and both routers route it with tasks.py and the hooks manual "
            "with check_hooks.py",
        )
        record = root / "context" / "OWNER_DECISIONS.md"

        def entry_texts(kind: str) -> list[tuple[dict[str, Any], str]]:
            tool = S.TREE_TOOLS[kind]
            return [(meta, text) for path in sorted((root / "context").glob(f"{tool.KIND}*.md")) if tool.parse_name(path.name) is not None
                    for _, meta, text in tool.entries(tool.read_doc(path))]

        universal = entry_texts("universal")
        universal_text = "\n".join(text for _, text in universal)
        expect(
            "init_decision_record",
            all(DECISIONS_TRIGGER in text for text in routers) and DECISIONS_RULE in universal_text
            and S.FRONTMATTER.parse(read_text(record)).body == (S.ASSETS / "decisions.md.template").read_text(encoding="utf-8"),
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
            all(S.FRONTMATTER.check(read_text(root / name), kind) for name, kind in headers.items())
            and all(
                S.V.strict_json((S.ASSETS / name).read_bytes(), name)["context"]["document_frontmatter"] is True
                for name in ("setup-manifest.template.json", "split-root.setup-manifest.template.json")
            ),
            "both manifests enable frontmatter checking, and generated documents carry their type, description and UTC timestamp",
        )
        defaults_lines = {kind: sum(bool(S.DEFAULT_LINE.match(line)) for line in path.read_text(encoding="utf-8").split("\n"))
                          for kind, path in S.DEFAULTS.items()}
        definitions = entry_texts("definitions")
        cited = {kind: sorted(meta["source"].get("line", 0) for meta, _ in items if meta["source"].get("path")
                              == Path(os.path.realpath(S.DEFAULTS[kind])).as_posix())
                 for kind, items in (("universal", universal), ("definitions", definitions))}
        expect(
            "init_seeded_documents",
            [text for _, text in universal] == list(EVERY_PROJECT_RULES)
            and all(len(cited[kind]) == len(set(cited[kind])) == defaults_lines[kind] for kind in S.DEFAULTS)
            and len(universal) == defaults_lines["universal"] and len(definitions) == defaults_lines["definitions"]
            and not S.V.TEMPLATE_PLACEHOLDER.search(universal_text)
            and not any("## Working Rules" in text or "## Editing and Verification" in text or any(rule in text for rule in EVERY_PROJECT_RULES)
                        for text in routers)
            and (root / "work").is_dir() and (root / "work" / "codex_sessions").is_dir(),
            f"context/UNIVERSAL.md holds the skill's universal rule defaults in order and context/DEFINITIONS.md its definitions, "
            f"each citing its line, with the project's paths filled in, the routers hold no rules, and work/ and work/codex_sessions/ exist: cited {cited}, "
            f"defaults {defaults_lines}",
        )
        made = []
        for kind, tool in S.TREE_TOOLS.items():
            name = S.V.main_name(S.V.TREE_LINTS[kind])
            scratch = temporary / "tool-create" / kind / root.name
            (scratch / "context").mkdir(parents=True)
            reply = tool.run(S.V.create_call(S.V.TREE_LINTS[kind]), scratch, scratch / "context")
            stamped = lambda text: [line for line in text.splitlines() if not line.startswith(("last_modified: ", "hash: "))]
            lines: list[str] = []
            clean = S.V.TREE_LINTS[kind].lint(root, root / "context", out=lines.append) == 0
            command = f'{os.sep}scripts{os.sep}{S.V.TREE_LINTS[kind].TOOL_FILE}" --project-root "{root}" --docs context`'
            routed = all(f"- [context/{name}](context/{name}): Open " in text and command in text for text in routers)
            # A seeded document is checked by its lint's hashes and the seeded check above; the others match create.
            same = kind in S.DEFAULTS or stamped(read_text(root / "context" / name)) == stamped(read_text(scratch / "context" / name))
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
            all((copied / name).is_file() and (copied / name).read_bytes() == data for name, data in S.CT.copies().items())
            and in_folders == sorted(S.CT.copies()),
            f"setup copies the skill's {len(S.CT.SCRIPTS)} project tools and {len(S.CT.MANUALS)} manuals into context/scripts/ "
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
        replies = {kind: tool.run(calls[kind], root, root / "context") for kind, tool in S.TREE_TOOLS.items()}
        codes = failed_codes(manifest, root)
        expect(
            "init_main_documents_grow",
            all(reply["ok"] for reply in replies.values()) and codes == {"context_placeholders"},
            f"each tool adds an entry to the document setup wrote, and validation still passes apart from placeholders: {replies} {sorted(codes)}",
        )
        tools = root / "support_scripts"
        copied_tools = root / "context" / "scripts"
        map_problems = S.TM.check(root, [tools, copied_tools], root / "context" / "TOOLS.yaml") if tools.is_dir() else ["no tool folder"]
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
        bad_headers = (S.FRONTMATTER.parse(brief_before).body, bad_description)
        failures = []
        for bad in bad_headers:
            brief.write_bytes(S.text_bytes(bad))
            failures.append(failed_codes(manifest, root))
        brief.write_bytes(S.text_bytes(brief_before))
        expect(
            "init_document_frontmatter_invalid",
            failures == [{"document_frontmatter"}, {"document_frontmatter"}],
            f"setup validation reports only the frontmatter failure for a missing header or a description of 1024 characters: {failures}",
        )
        before = tree_hashes(root)
        plan = S.build_plan(manifest, root)
        status = S.initialize(manifest, root, apply=True, out=quiet)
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
            manifest.write_bytes(S.json_bytes(data))
            outcomes.append((label, S.initialize(manifest, root, apply=True, out=quiet), root.exists()))
        expect(
            "init_retired_manifest_refused",
            all(status == 2 and not exists for _, status, exists in outcomes),
            f"a manifest of the retired feature or issue record system, or one without docs_folder, is refused before writing: {outcomes}",
        )

        base = temporary / "split"
        manifest, root = fixture_manifest(base, "split-root.setup-manifest.template.json")
        status = S.initialize(manifest, root, apply=True, out=quiet)
        codes = failed_codes(manifest, root)
        docs = sorted(item.name for item in (root / "context").iterdir()) if (root / "context").is_dir() else []
        loose = sorted(item.name for item in root.glob("*.md") if item.name not in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", "PROJECT_BRIEF.md"))
        expect(
            "init_split_root",
            status == S.PLACEHOLDERS_LEFT and codes == {"context_placeholders"} and not loose
            and docs == ["BLOCKERS.md", "CHECKPOINT_CLAUDE.md", "CHECKPOINT_CODEX.md", "CHECKPOINT_GEMINI.md", "DEBRIEF.md", "DEFINITIONS.md", "FEATURES.md","GOTCHA.md", "OWNER_DECISIONS.md", "TASKS.json", "TOOLS", "TOOLS.yaml", "UNIVERSAL.md", "VULNERABILITIES.md", "manuals", "scripts"],
            f"setup with separate context and source roots leaves only placeholders and starts context/ with the main documents (failed {sorted(codes)}, docs {docs}, loose {loose})",
        )

        base = temporary / "merge"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        claude_path = root / ".claude" / "settings.json"
        claude_path.parent.mkdir(parents=True)
        claude_path.write_bytes(S.json_bytes({"model": "fixture-model", "permissions": {"deny": ["Bash(fixture *)"]}}))
        status = S.initialize(manifest, root, apply=True, out=quiet)
        merged = json.loads(claude_path.read_text(encoding="utf-8"))
        kept = merged.get("model") == "fixture-model" and "Bash(fixture *)" in merged["permissions"]["deny"]
        expect("init_merge_preserves", status == S.PLACEHOLDERS_LEFT and kept, "Claude keys and denials the manifest does not name are kept in the merge")

        # The Git blocks: on for a manifest that says nothing, said in the plan, and off only when the manifest says so.
        outcomes = {}
        for label, value in (("silent", None), ("off", False), ("wrong", "no")):
            manifest, root = fixture_manifest(temporary / f"git-{label}", "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            shipped = data.pop("git_blocks")
            if value is not None:
                data["git_blocks"] = value
            manifest.write_bytes(S.json_bytes(data))
            lines: list[str] = []
            status = S.initialize(manifest, root, apply=True, out=lines.append)
            settings = root / ".claude" / "settings.json"
            denied = json.loads(settings.read_text(encoding="utf-8"))["permissions"].get("deny", []) if settings.is_file() else None
            outcomes[label] = (status, denied, next((line for line in lines if "Git blocks O" in line), ""),
                               next((line for line in lines if "claude_git_denials" in line), "")[:7], shipped)
        expect(
            "init_git_blocks",
            outcomes["silent"][:2] == (S.PLACEHOLDERS_LEFT, S.V.git_denials()) and "Git blocks ON" in outcomes["silent"][2]
            and outcomes["silent"][3:] == ("PASSED ", True) and outcomes["off"][:2] == (S.PLACEHOLDERS_LEFT, [])
            and "Git blocks OFF" in outcomes["off"][2] and outcomes["off"][3] == "SKIPPED" and outcomes["wrong"][:2] == (2, None),
            f"setup installs the Git blocks unless the manifest turns them off, says which in its plan, and refuses "
            f"another value ({[(name, value[0], len(value[1] or []), value[3]) for name, value in outcomes.items()]})",
        )

        outcomes = []
        for label, relative in (("relative-python", "tools"), ("relative-python-other", "other")):
            manifest, root = fixture_manifest(temporary / label, "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["workspace"]["python_venv"] = {"path": str(stand_in_venv(root / "tools")), "create": False}
            manifest.write_bytes(S.json_bytes(data))
            workspace_file = S.V.project_path(root, data["paths"]["workspace"])
            workspace_file.parent.mkdir(parents=True, exist_ok=True)
            value = S.V.venv_interpreter("${workspaceFolder:Fixture_Project}/" + relative)
            workspace_file.write_bytes(S.json_bytes({
                "folders": [{"name": "Fixture_Project", "path": ".."}],
                "settings": {"python.defaultInterpreterPath": value},
            }))
            status = S.initialize(manifest, root, apply=True, out=quiet)
            kept_value = json.loads(workspace_file.read_text(encoding="utf-8"))["settings"]["python.defaultInterpreterPath"]
            outcomes.append((status, kept_value == value))
        expect(
            "init_relative_python",
            outcomes[0] == (S.PLACEHOLDERS_LEFT, True) and outcomes[1] == (2, True),
            f"a ${{workspaceFolder:...}} interpreter that resolves to the manifest's is kept, and one that resolves elsewhere is refused {outcomes}",
        )

        # The project's venv: asked while undecided, made when the owner says so, and switched in place.
        base = temporary / "venv-ask"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json", venv=S.V.VENV_ASK)
        printed = []
        status = S.initialize(manifest, root, apply=True, out=printed.append)
        questions = [line for line in printed if line.startswith("QUESTION ")]
        expect(
            "init_venv_asked",
            status == 2 and not root.exists() and len(questions) == 2 and S.VENV_EXISTING_QUESTION in questions[0]
            and "Would you like to create a new venv for this project" in questions[1]
            and printed[-1].startswith("REFUSED") and "changes no PATH" in printed[-1],
            f"an undecided venv refuses before writing and prints the two questions for the owner ({printed})",
        )
        # An answer given at the terminal in the --apply run itself: its plan is shown, and a no writes nothing.
        before = manifest.read_bytes()
        printed = []
        asked_at = []
        status = S.initialize(manifest, root, apply=True, out=printed.append,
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
            default = S.default_venv(root, "")
            existing = stand_in_venv(temporary / "venv-existing")

            def scripted(replies: list[str]) -> Callable[[str], str]:
                return lambda _prompt: replies.pop(0)

            answers = {
                "existing": S.ask_venv(default, scripted(["y", str(existing)])),
                "existing-retry": S.ask_venv(default, scripted(["y", str(temporary), "", str(existing)])),
                "create": S.ask_venv(default, scripted(["n", "y"])),
                "shared": S.ask_venv(default, scripted(["", ""])),
            }
            saved_toolkit = S.V.toolkit_venv
            S.V.toolkit_venv = lambda: None   # tools run from no venv: no to both is no venv
            try:
                answers["none"] = S.ask_venv(default, scripted(["", "n"]))
            finally:
                S.V.toolkit_venv = saved_toolkit
            printed = []
            status = S.initialize(manifest, root, apply=False, out=printed.append, venv=answers["create"])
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
                            "create": {"path": str(default), "create": True}, "shared": S.shared_venv(), "none": None}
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
        form = S.CommandForm("powershell", {"DEVTOOLS": devtools})
        outside_python = temporary / "outside-venv" / "Scripts" / "python.exe"
        real_realpath, real_executable = os.path.realpath, sys.executable

        def linked_into_devtools(path: Any, *args: Any, **kwargs: Any) -> str:
            if os.path.abspath(path) == str(outside_python):
                return str(devtools / "Python" / "python.exe")
            return real_realpath(path, *args, **kwargs)
        os.path.realpath, sys.executable = linked_into_devtools, str(outside_python)
        try:
            command = S.tool_command(temporary / "tool.py", form)
            followed = S.portable(outside_python, form)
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
            S.create_venv(late)
            late_refused = False
        except S.SetupError:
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

        real_run = S.run_hidden
        S.run_hidden = ensurepip_fails_once
        try:
            S.create_venv(temporary / "venv-late" / "fallback")
        finally:
            S.run_hidden = real_run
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
                S.create_venv(shared_folder, temporary / "venv-race" / "Second")
                second.append("made")
            except S.SetupError as error:
                second.append(str(error))
            (shared_folder / "pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")

        S.run_hidden = second_run_meanwhile
        try:
            S.create_venv(shared_folder, temporary / "venv-race" / "First")
        finally:
            S.run_hidden = real_run
        expect(
            "init_venv_one_run_takes_the_folder",
            len(second) == 1 and "another setup run has just taken it" in second[0]
            and S.venv_owner(shared_folder) == S.V.canonical(temporary / "venv-race" / "First"),
            f"the second run is refused and the venv names the first run's project ({second}, "
            f"{S.venv_owner(shared_folder)})",
        )
        # Both runs saw the folder empty; the other took it between this run's look and its own claim.
        raced = temporary / "venv-race" / "raced"
        raced.mkdir(parents=True)
        (raced / S.VENV_OWNER).write_text("the other run's project\n", encoding="utf-8")
        real_iterdir = Path.iterdir
        Path.iterdir = lambda self: iter(()) if self == raced else real_iterdir(self)
        try:
            S.create_venv(raced, temporary / "venv-race" / "Late")
            raced_result = "made"
        except S.SetupError as error:
            raced_result = str(error)
        finally:
            Path.iterdir = real_iterdir
        expect(
            "init_venv_claim_is_exclusive",
            "another setup run has just taken it" in raced_result
            and (raced / S.VENV_OWNER).read_text(encoding="utf-8") == "the other run's project\n",
            f"a run that saw the folder empty but finds it claimed is refused and leaves the claim ({raced_result})",
        )

        base = temporary / "venv-create"
        made = base / "made-venv"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json", terminal=True,
                                          venv={"path": str(made), "create": True})
        status = S.initialize(manifest, root, apply=True, out=quiet)
        settings = json.loads(S.V.project_path(root, "_workspace/project.code-workspace").read_text(encoding="utf-8"))["settings"]
        again = S.build_plan(manifest, root)
        expect(
            "init_venv_created",
            status == S.PLACEHOLDERS_LEFT and (made / "pyvenv.cfg").is_file() and Path(S.V.venv_interpreter(str(made))).is_file()
            and settings.get("python.defaultInterpreterPath") == S.V.venv_interpreter(str(made))
            and settings.get(S.V.WINDOWS_TERMINAL_ENV, {}).get("PROJECT_PYTHON_VENV") == str(made)
            and not again.venvs and not again.conflicts,
            f"create true makes the venv with python -m venv, points the interpreter and the terminal at it, and a "
            f"second run keeps it (exit {status}, venvs again {again.venvs}, conflicts {again.conflicts})",
        )

        other = stand_in_venv(base / "other-venv")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["workspace"]["python_venv"] = {"path": str(other), "create": False}
        manifest.write_bytes(S.json_bytes(data))
        printed = []
        refused = S.initialize(manifest, root, apply=False, out=printed.append)
        conflicts = [line for line in printed if line.startswith("CONFLICT")]
        workspace_file = S.V.project_path(root, "_workspace/project.code-workspace")
        workspace = json.loads(workspace_file.read_text(encoding="utf-8"))
        workspace["settings"]["python.defaultInterpreterPath"] = S.V.venv_interpreter(str(other))
        workspace["settings"][S.V.WINDOWS_TERMINAL_ENV]["PROJECT_PYTHON_VENV"] = str(other)
        workspace_file.write_bytes(S.json_bytes(workspace))
        resolved = S.initialize(manifest, root, apply=True, out=quiet)
        expect(
            "init_venv_switched",
            refused == 2 and len(conflicts) == 2 and "Never move or recycle a file" in printed[-1]
            and resolved == S.PLACEHOLDERS_LEFT and (made / "pyvenv.cfg").is_file(),
            f"switching venvs is refused with one conflict for the interpreter and one for the terminal's venv, and "
            f"setting those two values in the workspace file resolves it ({conflicts}, exit {refused} then {resolved})",
        )

        # A switch to no venv leaves the two values the earlier run wrote, named as warnings, never conflicts.
        data["workspace"]["python_venv"] = None
        manifest.write_bytes(S.json_bytes(data))
        dropped = S.build_plan(manifest, root)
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
        manifest.write_bytes(S.json_bytes(data))
        adopting = S.build_plan(manifest, root)
        data["workspace"]["python_venv"] = {"path": str(foreign), "create": False}
        manifest.write_bytes(S.json_bytes(data))
        chosen = S.build_plan(manifest, root)
        expect(
            "init_venv_create_never_adopts",
            any("did not make for this project" in item for item in adopting.conflicts) and not adopting.venvs
            and not any("did not make" in item for item in chosen.conflicts)
            and (made / S.VENV_OWNER).read_text(encoding="utf-8").strip() == S.V.canonical(root),
            f"create true refuses a venv made elsewhere, create false keeps it, and setup's own venv names its project "
            f"({adopting.conflicts}, {chosen.conflicts})",
        )

        # A venv the terminal profile cannot activate is refused only when the manifest has that profile.
        bare = stand_in_venv(base / "bare-venv")
        (Path(S.V.venv_interpreter(str(bare))).parent / "Activate.ps1").unlink()
        data["workspace"]["python_venv"] = {"path": str(bare), "create": False}
        manifest.write_bytes(S.json_bytes(data))
        profiled = S.build_plan(manifest, root)
        terminal = data["workspace"].pop("terminal")
        manifest.write_bytes(S.json_bytes(data))
        plain = S.build_plan(manifest, root)
        data["workspace"]["terminal"] = terminal
        manifest.write_bytes(S.json_bytes(data))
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
            manifest.write_bytes(S.json_bytes(data))
            printed = []
            status = S.initialize(manifest, root, apply=True, out=printed.append)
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
        claude_path.write_bytes(S.json_bytes({"env": {"CLAUDE_CODE_TMPDIR": str(base / "elsewhere")}}))
        before = tree_hashes(root)
        status = S.initialize(manifest, root, apply=True, out=quiet)
        expect("init_conflict_refused", status == 2 and tree_hashes(root) == before, f"a conflicting temp folder is refused with nothing written (exit {status})")

        base = temporary / "toml-comments"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        codex_path = root / ".codex" / "config.toml"
        codex_path.parent.mkdir(parents=True)
        codex_path.write_bytes(b"# reviewed by hand\n[sandbox_workspace_write]\nexclude_tmpdir_env_var = true\n")
        before = tree_hashes(root)
        status = S.initialize(manifest, root, apply=True, out=quiet)
        expect("init_toml_comments_refused", status == 2 and tree_hashes(root) == before, f"a commented Codex file that needs keys is refused (exit {status})")

        base = temporary / "name-prefix"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        prefixed = base / f"Kaizen_{root.name}"
        original = manifest.read_bytes()
        dry = S.initialize(manifest, root, apply=False, out=quiet, name_prefix="Kaizen_")
        dry_ok = dry == 0 and not prefixed.exists() and not root.exists() and manifest.read_bytes() == original
        status = S.initialize(manifest, root, apply=True, out=quiet, name_prefix="Kaizen_")
        saved = json.loads(manifest.read_text(encoding="utf-8"))
        codes = failed_codes(manifest, prefixed)
        applied = (status == S.PLACEHOLDERS_LEFT and prefixed.is_dir() and not root.exists() and saved["project"]["name_prefix"] == "Kaizen_"
                   and saved["project"]["context_root"] == str(prefixed) and saved["workspace"]["folder_order"][0] == str(prefixed)
                   and codes == {"context_placeholders"})
        before, saved_bytes = tree_hashes(prefixed), manifest.read_bytes()
        again = S.initialize(manifest, prefixed, apply=True, out=quiet, name_prefix="Kaizen_")
        repeat = again == S.PLACEHOLDERS_LEFT and tree_hashes(prefixed) == before and manifest.read_bytes() == saved_bytes
        # A title or launcher that repeats the prefix is a warning that gives the name to use.
        warned = []
        for title, name in ((saved["workspace"]["window_title"], saved["paths"]["launcher"]),
                            ("Kaizen_Fixture_Project${separator}${appName}", "open_Kaizen_Fixture_Project_vscode.cmd")):
            other = copy.deepcopy(saved)
            other["workspace"]["window_title"], other["paths"]["launcher"] = title, name
            (base / "repeats-prefix.json").write_bytes(S.json_bytes(other))
            warned.append([check.detail for check in S.V.validate_setup(base / "repeats-prefix.json", prefixed).checks
                           if check.code == "project_prefix_shown"])
        expect(
            "init_prefix_not_shown",
            warned[0] == [] and len(warned[1]) == 1 and "use 'Fixture_Project'" in warned[1][0],
            f"a window title or launcher that repeats the project folder's prefix is a warning ({warned})",
        )
        refusals = []
        manifest, root = fixture_manifest(temporary / "name-prefix-existing", "setup-manifest.template.json")
        root.mkdir(parents=True)
        refusals.append(S.initialize(manifest, root, apply=True, out=quiet, name_prefix="Kaizen_") == 2
                        and not (root.parent / f"Kaizen_{root.name}").exists())
        manifest, root = fixture_manifest(temporary / "name-prefix-other", "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["project"]["name_prefix"] = "KaizenOld_"
        manifest.write_bytes(S.json_bytes(data))
        refusals.append(S.initialize(manifest, root, apply=True, out=quiet, name_prefix="Kaizen_") == 2 and not root.exists())
        refusals.append(S.initialize(manifest, root, apply=True, out=quiet, name_prefix="bad/prefix") == 2 and not root.exists())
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
        manifest.write_bytes(S.json_bytes(data))
        status = S.initialize(manifest, root, apply=True, out=quiet)
        expect("init_claude_root_refused", status == 2 and not root.exists(), f"a Claude root outside the workspace is refused before writing (exit {status})")

        base = temporary / "outside-codex-root"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        stray = base / "not-a-workspace-folder"
        stray.mkdir()
        data["providers"]["codex"]["access_roots"].append(str(stray))
        manifest.write_bytes(S.json_bytes(data))
        status = S.initialize(manifest, root, apply=True, out=quiet)
        expect("init_codex_root_refused", status == 2 and not root.exists(), f"a Codex root outside the workspace is refused before writing (exit {status})")

        base = temporary / "command-shell"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["context"]["command_shell"] = "cmd"
        manifest.write_bytes(S.json_bytes(data))
        status = S.initialize(manifest, root, apply=True, out=quiet)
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
        manifest.write_bytes(S.json_bytes(data))
        status = S.initialize(manifest, root, apply=True, out=quiet)
        codes = failed_codes(manifest, root)
        links = [root / ".claude" / "skills" / "alpha", root / ".agents" / "skills" / "alpha"]
        linked = all(os.path.lexists(link) and S.V.canonical(link) == S.V.canonical(skills / "alpha") for link in links)
        left_out = not any(os.path.lexists(root / folder / "skills" / name) for folder in (".claude", ".agents") for name in ("beta", "notes"))
        workspace_file = S.V.project_path(root, json.loads(manifest.read_text(encoding="utf-8"))["paths"]["workspace"])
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
            other.write_bytes(S.json_bytes(data))
            refusals.append(S.initialize(other, other_root, apply=True, out=quiet) == 2 and not other_root.exists())
        expect(
            "init_skill_sources",
            status == S.PLACEHOLDERS_LEFT and codes == {"context_placeholders"} and linked and left_out and excludes and all(refusals),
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
        manifest.write_bytes(S.json_bytes(data))
        status = S.initialize(manifest, root, apply=True, out=quiet)
        codes = failed_codes(manifest, root)
        expect(
            "init_workspace_folder",
            status == S.PLACEHOLDERS_LEFT and (root / "Fixture.code-workspace").is_file() and not (root / "_workspace").exists()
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
        manifest.write_bytes(S.json_bytes(data))
        status = S.initialize(manifest, root, apply=True, out=quiet)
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
            other.write_bytes(S.json_bytes(data))
            refusals.append(S.initialize(other, other_root, apply=True, out=quiet) == 2 and not other_root.exists())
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
        sections = [name for name, _ in S.V.router_sections(gemini)]
        expect(
            "init_gemini_shares",
            S.V.imported_files(gemini, root / "GEMINI.md") == [S.V.canonical(shared_from)] and "\n@./AGENTS.md\n" in gemini
            and sections == ["Sections for Gemini", *S.V.OWN_SECTIONS]
            and "Its Current Objectives and Resume State belong to Codex; Gemini uses the ones below instead." in gemini
            and "- Test the export plan." in gemini and "(context/CHECKPOINT_GEMINI.md)" in gemini
            and "Current objective: Test the export plan." in read_text(root / "context" / "CHECKPOINT_GEMINI.md")
            and not S.V.imported_files(read_text(shared_from), shared_from)
            and "identical in AGENTS.md and CLAUDE.md;" in read_text(shared_from),
            f"GEMINI.md imports AGENTS.md once and adds its own sections and checkpoint (sections {sections})",
        )

        # Objectives can be shared when all routers have the same one, and GEMINI.md then leaves them out. A shared Resume
        # State or different objectives cannot be, and setup says so before it writes anything.
        same, kept = dict.fromkeys(filled_objectives, "Test the export plan."), []
        for count, (own, given) in enumerate(((["Resume State"], same), (["Resume State"], filled_objectives),
                                              (["Current Objectives"], filled_objectives), ([], same))):
            base = temporary / f"routers-share-{count}"
            manifest, root = fixture_manifest(base, "setup-manifest.template.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["context"].update({"brief": filled_brief, "objectives": given})
            data["context"]["router_parity"]["harness_sections"] = own
            manifest.write_bytes(S.json_bytes(data))
            said: list[str] = []
            status = S.initialize(manifest, root, apply=True, out=said.append)
            written = (root / "GEMINI.md").is_file()
            kept.append((status, [name for name, _ in S.V.router_sections(read_text(root / "GEMINI.md"))] if written else [],
                         [name for name in ("Resume State", "Current Objectives") if f"leaves out {name}" in " ".join(said)]))
        expect(
            "init_gemini_own_sections",
            kept == [(0, ["Sections for Gemini", "Resume State"], []), (2, [], ["Current Objectives"]), (2, [], ["Resume State"]),
                     (2, [], ["Resume State"])],
            f"GEMINI.md has only the sections that harness_sections names, and sections that cannot be shared are refused ({kept})",
        )

        # Separate: with no import and no shared sections declared, each agent gets a full router that may differ.
        base = temporary / "routers-separate"
        manifest, root = fixture_manifest(base, "setup-manifest.template.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["context"].update({"brief": filled_brief, "objectives": filled_objectives, "router_imports": {}, "router_parity": None})
        manifest.write_bytes(S.json_bytes(data))
        status = S.initialize(manifest, root, apply=True, out=quiet)
        texts = {name: read_text(root / name) for name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md")}
        same_headings = len({tuple(name for name, _ in S.V.router_sections(text)) for text in texts.values()}) == 1
        router = root / "GEMINI.md"
        router.write_text(texts["GEMINI.md"].replace("## Project Brief", "## Gemini Rules\n\n- Only Gemini reads this.\n\n## Project Brief"),
                          encoding="utf-8", newline="\n")
        codes = failed_codes(manifest, root)
        expect(
            "init_routers_separate",
            status == 0 and not codes and same_headings and not S.V.imported_files(texts["GEMINI.md"], router)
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
            manifest.write_bytes(S.json_bytes(data))
            status = S.initialize(manifest, root, apply=True, out=quiet)
            launcher = root / "open_Fixture_vscode.cmd"
            outcomes.append((status, launcher.read_bytes() if launcher.is_file() else None, root.exists()))
        named, wrong = outcomes
        expect(
            "init_launcher_code_exe",
            named[0] == S.PLACEHOLDERS_LEFT and named[1] is not None and b'set "VSCODE_EXE=%FIXTURE_TOOLS%\\VSCode\\Code.exe"\n' in named[1]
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
            for shell in S.COMMAND_SHELLS:
                base = homes[shell] = temporary / f"path-variables-{shell}"
                manifest, root = fixture_manifest(base, "setup-manifest.template.json")
                data = json.loads(manifest.read_text(encoding="utf-8"))
                data["context"]["command_shell"] = shell
                os.environ.pop("SETUP_FIXTURE_UNSET", None)
                data["context"]["path_variables"] = ["SETUP_FIXTURE_UNSET"]
                manifest.write_bytes(S.json_bytes(data))
                unset = S.initialize(manifest, root, apply=True, out=quiet), root.exists()
                os.environ.update({"SETUP_FIXTURE_TOP": str(temporary), "SETUP_FIXTURE_HOME": str(base)})
                data["context"]["path_variables"] = ["SETUP_FIXTURE_TOP", "SETUP_FIXTURE_HOME"]
                manifest.write_bytes(S.json_bytes(data))
                status = S.initialize(manifest, root, apply=True, out=quiet)
                written[shell] = (unset, status, [read_text(root / name) if (root / name).is_file() else "" for name in ("AGENTS.md", "CLAUDE.md")])
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        for shell in S.COMMAND_SHELLS:
            unset, status, routers = written[shell]
            expect(
                f"init_path_variables_{shell}",
                unset == (2, False) and status == S.PLACEHOLDERS_LEFT and all(expected[shell] in text for text in routers),
                f"an unset path variable is refused before writing, and in {shell} form the longest folder a set one "
                f"holds names the scripts and the project root in both routers' commands (unset {unset}, exit {status})",
            )

        # Each shell reads every command the routers give: its parser accepts all nine, and the task list's command,
        # run with --schema, finds the interpreter and the script through the variables.
        commands = {shell: sorted({line for text in written[shell][2] for line in ROUTER_COMMAND.findall(text)})
                    for shell in S.COMMAND_SHELLS}
        variables = {shell: {"SETUP_FIXTURE_TOP": str(temporary), "SETUP_FIXTURE_HOME": str(homes[shell])} for shell in S.COMMAND_SHELLS}
        for shell, program in (("powershell", powershell_program()), ("posix", posix_program())):
            if program is None:
                summary.skip(f"init_commands_{shell}", f"no {shell} shell to check the commands with on this system")
                continue
            if shell == "powershell":
                parsed = S.run_hidden([program, "-NoProfile", "-NonInteractive", "-Command", PARSE_POWERSHELL],
                                    {"SETUP_PARSE_COMMANDS": "\n".join(commands[shell])})
                bad = parsed.stdout.strip() if parsed.returncode else ""
            else:
                bad = "; ".join(c for c in commands[shell] if S.run_hidden([program, "-n", "-c", c], {}).returncode)
            task_command = next((c for c in commands[shell] if f"scripts{'/' if shell == 'posix' else sep}tasks.py" in c), "")
            ran = S.run_hidden(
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
        expect("init_toml_round_trip", tomllib.loads(S.dump_toml(sample)) == sample, "the TOML writer reads back the tables, strings and arrays it writes")

        late = S.V.Report()
        late.not_run("setup_idempotence", "not tried")
        changing = S.Plan(root=temporary)
        changing.act("CREATE", temporary / "late.md")
        S.repeat_check(late, lambda _where: changing, temporary)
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
        if os.path.commonpath((S.V.canonical(work), S.V.canonical(temporary))) == S.V.canonical(work):
            shutil.rmtree(temporary, ignore_errors=True)
    S.V.emit(summary)
    return 1 if summary.count("failed") else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
