#!/usr/bin/env python3
"""Check that this project's Claude Code and Codex hooks are installed as they should be, and that they fire.

Usage:
  python check_hooks.py --project-root <root>                       static and live checks, a table, exit 1 on a failure
  python check_hooks.py --project-root <root> --print-expected claude|codex   the exact hook file to install
  python check_hooks.py --project-root <root> --install claude|codex [--replace] [--apply]   write that hook file
  python check_hooks.py ... --install claude|codex --allow-git-changes   the same, with the Git blocks turned off
  python check_hooks.py --self-test --work <folder>

The expected hooks run context/scripts/context_hooks.py by absolute paths, with the interpreter that runs this check, so
run it with the project's Python. Claude Code's go in .claude/settings.local.json and Codex's in .codex/hooks.json.
Static checks compare the installed files with the expected ones field by field and read the harness settings that can
stop hooks from loading or make them run twice. The live check reads work/hooks/runs.log for the events each harness has
fired since the latest hook or tools environment change, because neither Claude Code's workspace trust nor Codex's trust in each hook can
be read from a file. For Codex it also names the client of each session, such as the VS Code extension or the terminal,
from the session_meta line of the session's rollout file under the Codex sessions folder, so a run in one client is not
taken as proof for another. Codex keeps hook trust per hooks.json path as each client spells it, and on Windows the VS
Code extension spells the drive letter in lower case, so the check counts the trusted handlers under each spelling.

--install plans the harness's hook file from the expected one and, with --apply, writes it: UTF-8 without a byte order
mark, with LF, by atomic replace, so no shell can change its bytes on the way. In .claude/settings.local.json it replaces
only the hooks object and keeps the other settings. Hooks that differ from the expected ones are refused unless --replace
is given, and a Claude settings file that is not valid JSON is always refused. A file that holds the expected hooks in a
byte order mark, UTF-16 or carriage returns, as Windows PowerShell 5.1's > and Out-File write, is rewritten clean.

The hooks refuse Git and gh commands that change something. --allow-git-changes writes a hook file that lets them run,
for a project whose owner wants that; the check accepts such a file and says that the blocks are off.

--report <file> also saves the output to that new file, headed by the command line, the interpreter and the exit status.

Apart from those two files, the script reads files only: it starts no process, writes nothing and runs no Git.
"""
import argparse
import ast
import contextlib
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
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tasks as task_list  # noqa: E402

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/context_management/hooks.md",
    "skill": "context-management-with-markdown",
    "project": True,
}
CLAUDE_MIN = (2, 1, 295)   # onFailure needs this Claude Code version
CLAUDE_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "PreCompact",
                 "PostCompact", "SessionEnd")
EVERY_TURN = ("SessionStart", "UserPromptSubmit", "Stop")
GIT_FLAG = "--allow-git-changes"   # in the PreToolUse handler of a project that turned the Git blocks off
HOOK_PARTS = ("state", "state2", "checkpoint", "rules", "rules2")   # what context_hooks.py takes as --part, in the order they are sent
SHELL_TOOLS = {"claude": {"Bash", "Monitor", "PowerShell"}, "codex": {"Bash"}}   # the tools that run shell commands
# What each script of a project must define for the hook to refuse Git changes, and the version of the Git blocks that these scripts
# and this check make together. Each of the four names it: raise it in all of them whenever what they refuse changes, so that a set
# of which only a part was copied is told from a whole one.
GIT_BLOCKS = 5
GIT_PARTS = {"context_hooks.py": "git_block", "git_guard.py": "refusal", "tasks.py": "git_change_reason"}


def interpreter() -> Path:
    """The interpreter running this check, as the hooks should run: absolute, not resolved, since a virtual
    environment's interpreter may be a link to the base one."""
    return Path(os.path.abspath(sys.executable))


def home() -> Path:
    return Path(os.environ.get("USERPROFILE") or os.environ.get("HOME") or "~").expanduser()


def codex_home() -> Path:
    return Path(os.environ["CODEX_HOME"]) if os.environ.get("CODEX_HOME") else home() / ".codex"


def expected(harness: str, root: Path, planned_python: Path | None = None, git_changes: bool = False) -> dict:
    py, script = planned_python or interpreter(), root / "context" / "scripts" / "context_hooks.py"
    if harness == "claude":
        def handler(part=None, block=False):
            args = ["-X", "utf8", "-I", "-B", script.as_posix(), "--harness", "claude", "--project-root", root.as_posix()]
            hook = {"type": "command", "command": py.as_posix(), "args": args + (["--part", part] if part else []),
                    "timeout": 10}
            if block:
                hook["onFailure"] = "block"
                hook["args"] += [GIT_FLAG] if git_changes else []
            return hook
        edits = "Edit|Write|MultiEdit|NotebookEdit"
        return {"hooks": {
            "SessionStart": [{"hooks": [handler(part) for part in HOOK_PARTS]}],
            "UserPromptSubmit": [{"hooks": [handler()]}],
            # Every tool, MCP tools included: the call held after a compaction and the reminder count need them all.
            "PreToolUse": [{"matcher": "*", "hooks": [handler(block=True)]}],
            "PostToolUse": [{"matcher": edits, "hooks": [handler()]}],
            "Stop": [{"hooks": [handler()]}],
            "PreCompact": [{"hooks": [handler()]}],
            "PostCompact": [{"hooks": [handler()]}],
            "SessionEnd": [{"hooks": [handler()]}]}}

    def command(part=None, timeout=10, message=None, limit=None, flag=""):
        text = f"{py} -X utf8 -I -B {script} --harness codex --project-root {root}" + (f" --part {part}" if part else "")
        text += flag
        hook = {"type": "command", "command": text, "commandWindows": text, "timeout": timeout}
        if message:
            hook["statusMessage"] = message
        if limit:
            hook["additionalContextLimit"] = limit
        return hook
    return {"description": "Project context hooks: context/scripts/context_hooks.py answers every event from the "
                           "project records; see context/manuals/hooks.md.",
            "hooks": {
                "SessionStart": [{"hooks": [command("state", message="Loading the task and owner rules", limit=3000),
                                            command("state2", message="Loading more of the task and owner rules",
                                                    limit=3000),
                                            command("checkpoint", message="Loading the checkpoint", limit=3000),
                                            command("rules", message="Loading universal rules", limit=3000),
                                            command("rules2", message="Loading more universal rules", limit=3000)]}],
                # 3000, as for SessionStart: the safety rules go with every prompt. PreToolUse gets 1000, which
                # context_hooks.py keeps everything it adds to one call under, counted in UTF-8 bytes.
                "UserPromptSubmit": [{"hooks": [command(limit=3000)]}],
                "PreToolUse": [{"matcher": "apply_patch|Bash", "hooks": [
                    command(limit=1000, flag=f" {GIT_FLAG}" if git_changes else "")]}],
                "PostToolUse": [{"matcher": "apply_patch", "hooks": [command()]}],
                "Stop": [{"hooks": [command()]}],
                "PreCompact": [{"hooks": [command()]}],
                "PostCompact": [{"hooks": [command()]}],
                "SessionEnd": [{"hooks": [command(timeout=3)]}]}}


def version_tuple(text):
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(n) for n in found.groups()) if found else None


def claude_version(root: Path):
    folder = home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root))
    logs = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime) if folder.exists() else []
    for log in reversed(logs[-3:]):
        with log.open("rb") as handle:
            handle.seek(max(0, log.stat().st_size - 200_000))
            found = re.findall(rb'"version":"(\d+\.\d+\.\d+)"', handle.read())
        if found:
            return found[-1].decode()
    return None


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, "missing"
    except ValueError as error:
        return None, f"not valid JSON: {error}"


def load_toml(path: Path):
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, "missing"
    except tomllib.TOMLDecodeError as error:
        return None, f"not valid TOML: {error}"


def differences(installed, wanted, where="hooks"):
    """Field-by-field differences between two JSON values, as short lines."""
    if type(installed) is not type(wanted):
        return [f"{where}: {json.dumps(installed)[:80]} instead of {json.dumps(wanted)[:80]}"]
    if isinstance(wanted, dict):
        lines = []
        for key in sorted(set(installed) | set(wanted)):
            if key not in installed:
                lines.append(f"{where}.{key}: missing")
            elif key not in wanted:
                lines.append(f"{where}.{key}: not expected")
            else:
                lines += differences(installed[key], wanted[key], f"{where}.{key}")
        return lines
    if isinstance(wanted, list):
        if len(installed) != len(wanted):
            return [f"{where}: {len(installed)} entries instead of {len(wanted)}"]
        return [line for n, (a, b) in enumerate(zip(installed, wanted)) for line in differences(a, b, f"{where}[{n}]")]
    return [] if installed == wanted else [f"{where}: {installed!r} instead of {wanted!r}"]


def mentions_script(value) -> bool:
    return "context_hooks.py" in json.dumps(value)


def command_words(handler) -> list:
    """The words of each command line a handler gives, such as a Codex handler's command and commandWindows."""
    if not isinstance(handler, dict):
        return []
    if isinstance(handler.get("args"), list):
        return [[str(word) for word in (handler.get("command"), *handler["args"])]]
    lines = []
    for text in (handler.get("command"), handler.get("commandWindows")):
        if isinstance(text, str):
            try:
                words = shlex.split(text, posix=False)   # a Windows path keeps its backslashes
            except ValueError:
                words = text.split()
            lines.append([word.strip("\"'") for word in words])
    return lines


def script_place(words: list):
    """Where the script stands that a command line has Python run; None when its program is no Python, or when Python runs
    something else, as with -c or -m."""
    if not words or not re.fullmatch(r"(?:python[\w.]*|py)(?:\.exe)?", re.split(r"[/\\]", words[0])[-1], re.I):
        return None
    at = 1
    while at < len(words) and words[at].startswith("-"):
        if not re.fullmatch(r"-(?:[bBdEiIOPqRsSuvx]+|[XW].*|[23][\d.]*(?:-\d+)?)", words[at]):
            return None
        at += 2 if words[at] in ("-X", "-W") else 1
    return at if at < len(words) else None


def real_place(text, root: Path) -> str:
    """Where a path in a hook's command line leads, links followed. Clients start hooks in the project's folder, and Claude Code puts
    that folder in the place of CLAUDE_PROJECT_DIR."""
    text = re.sub(r"\$\{CLAUDE_PROJECT_DIR\}|\$CLAUDE_PROJECT_DIR\b|%CLAUDE_PROJECT_DIR%", lambda _: str(root), str(text))
    return os.path.normcase(os.path.realpath(os.path.join(root, text)))


def runs_hook(harness: str, words: list, root: Path | None = None) -> bool:
    """Whether a command line has Python run context_hooks.py with the two options it stops without and with no option or
    value that it does not know, which stops it too. A line that only names the script, as echo does, runs nothing. With root, the
    script and the project it is given must be that project's own: the hooks of a project that was moved still name the old folder."""
    at = script_place(words)
    if at is None or re.split(r"[/\\]", words[at])[-1] != "context_hooks.py":
        return False
    if root and (real_place(words[at], root) != real_place("context/scripts/context_hooks.py", root)
                 or os.path.isabs(words[0]) and not os.path.isfile(words[0])):
        return False
    given, rest = set(), iter(words[at + 1:])
    for word in rest:
        option, equals, value = word.partition("=")
        if word == GIT_FLAG:
            continue
        value = value if equals else next(rest, "")
        if option == "--project-root":
            taken = value and (equals or not value.startswith("-")) and (not root or real_place(value, root) == real_place(".", root))
        else:
            taken = value in {"--harness": (harness,), "--part": HOOK_PARTS}.get(option, ())
        if not taken:
            return False
        given.add(option)
    return {"--harness", "--project-root"} <= given


def our_handlers(harness: str, data, event: str, root: Path | None = None) -> list:
    """The matcher and command lines of each handler that runs context_hooks.py, with root the one of that project, at an event,
    every time, and that the agent waits for: one with async or asyncRewake cannot refuse a call, and one with if does not see each.
    Only a handler of the type command runs its command: a prompt that kept one asks a model instead."""
    hooks = data.get("hooks") if isinstance(data, dict) and data.get("disableAllHooks") is not True else None
    groups, found = hooks.get(event) if isinstance(hooks, dict) else None, []
    for group in groups if isinstance(groups, list) else []:
        handlers = group.get("hooks") if isinstance(group, dict) else None
        for handler in handlers if isinstance(handlers, list) else []:
            lines = command_words(handler) if isinstance(handler, dict) and handler.get("type") == "command" else []
            if lines and all(runs_hook(harness, words, root) for words in lines) and not any(
                    handler.get(key) for key in ("async", "asyncRewake", "if")):
                found.append((group.get("matcher"), lines))
    return found


def missing_events(harness: str, data, root: Path) -> list:
    """The events of the expected hook file at which this one does not run the project's context_hooks.py."""
    return [event for event in expected(harness, root)["hooks"] if not our_handlers(harness, data, event, root)]


def git_hook(harness: str, data, root: Path | None = None) -> str:
    """What a hook file does when an agent sends a Git command that changes something: "on" when a PreToolUse handler
    refuses it in every shell tool, "off" when one lets it through by GIT_FLAG, and "none" when no handler looks, also
    because it lacks an option that context_hooks.py needs, the agent does not wait for it, or, with root, it runs the script of
    another folder."""
    refused, allowed = set(), set()
    for matcher, lines in our_handlers(harness, data, "PreToolUse", root):
        try:
            tools = {tool for tool in SHELL_TOOLS[harness] if matcher in (None, "", "*") or re.fullmatch(matcher, tool)}
        except (re.error, TypeError):
            continue
        (allowed if any(GIT_FLAG in words for words in lines) else refused).update(tools)
    return "on" if refused == SHELL_TOOLS[harness] else "off" if allowed and not refused else "none"


def git_scripts_problem(scripts: Path):
    """What keeps a project's scripts from refusing Git changes, or None. They are parsed and not run, since a check
    never runs Python from the project it checks."""
    for name, needed in GIT_PARTS.items():
        try:
            tree = ast.parse((scripts / name).read_bytes())
        except FileNotFoundError:
            return f"context/scripts/{name} is missing"
        except (OSError, SyntaxError, ValueError) as error:
            return f"context/scripts/{name} cannot be read as Python ({type(error).__name__})"
        if not any(isinstance(node, ast.FunctionDef) and node.name == needed for node in ast.walk(tree)):
            return f"context/scripts/{name} is damaged or from before the Git blocks: it has no {needed}()"
        versions = [node.value.value for node in tree.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                    and any(isinstance(target, ast.Name) and target.id == "GIT_BLOCKS" for target in node.targets)]
        if versions != [GIT_BLOCKS]:
            return (f"context/scripts/{name} is from another version of the Git blocks than this check, "
                    f"{versions[-1] if versions else 'an earlier one'} instead of {GIT_BLOCKS}")
    return None


def git_row(harness: str, root: Path, data):
    """The row that says whether the installed hooks refuse Git and gh commands that change something."""
    name, state = f"{harness} git blocks", git_hook(harness, data, root)
    # First the scripts: context_hooks.py loads git_guard.py whether the blocks are on or off.
    if problem := git_scripts_problem(root / "context" / "scripts"):
        return "FAIL", name, f"{problem}, so the hook cannot do its work", (
            "copy the skill's scripts again with copy_tools.py")
    if state == "off":
        return "PASS", name, f"OFF, by {GIT_FLAG} in the hook file: agents can commit, push and open pull requests", ""
    if state == "none":
        return "FAIL", name, ("no PreToolUse handler runs this project's context_hooks.py, with its options, for every shell "
                              "tool, so no Git command is refused"), (
            f"install the hooks again with --install {harness} --replace --apply")
    return "PASS", name, "on: Git and gh commands that change something are refused", ""


def handler_keys(root: Path):
    """The trust key suffix of every handler the expected Codex hook file declares, as Codex numbers them:
    <event in snake case>:<matcher group index>:<handler index>."""
    keys = []
    for event, groups in expected("codex", root)["hooks"].items():
        name = re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower()
        for group_index, group in enumerate(groups):
            keys += [f"{name}:{group_index}:{index}" for index in range(len(group["hooks"]))]
    return keys


def trust_forms(root: Path):
    """[(client label, how the client spells the hooks.json path)]. Codex compares the path in a trust key exactly,
    and on Windows the VS Code extension spells the drive letter in lower case while a terminal usually spells it in
    upper case, so each spelling needs its own trust entries."""
    source = str(root / ".codex" / "hooks.json")
    if re.match(r"^[A-Za-z]:", source):
        return [("terminal", source[0].upper() + source[1:]), ("VS Code extension", source[0].lower() + source[1:])]
    return [("every client", source)]


def trust_rows(root: Path, user_config: dict):
    """One row per client spelling: how many expected handlers have a trust entry under that spelling."""
    states = (user_config.get("hooks") or {}).get("state") or {}
    wanted = handler_keys(root)
    rows, complete = [], 0
    for label, source in trust_forms(root):
        held = [key for key in wanted if (states.get(f"{source}:{key}") or {}).get("trusted_hash")]
        missing = [key for key in wanted if key not in held]
        complete += not missing
        how = ("in the VS Code extension open Settings > Hooks, or Review hooks beside the composer, and allow this "
               "project's hooks" if label == "VS Code extension" else "open /hooks in the Codex CLI started in "
               f"{source[:2]}\\ and trust this project's hooks")
        rows.append(["PASS" if not missing else "WARN", f"codex trust, {label}",
                     f"{len(held)} of {len(wanted)} handlers trusted under {source[:3]}..." +
                     (f"; untrusted: {', '.join(missing[:4])}" + (" and more" if len(missing) > 4 else "")
                      if missing else ""), how if missing else ""])
    if not complete:
        for row in rows:
            row[0] = "FAIL"
    return [tuple(row) for row in rows]


def rollout_meta(path: Path):
    """The session_meta payload a Codex rollout file opens with, or None."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            first = json.loads(handle.readline())
    except (OSError, ValueError):
        return None
    return first.get("payload") if isinstance(first, dict) and first.get("type") == "session_meta" else None


def codex_clients(root: Path, since: datetime, runs: list):
    """[(session id, client, hook runs, start time)] for each Codex session that worked in this project since
    `since`, oldest first: its
    rollout file under the Codex sessions folder changed since then and names a working folder in the project. The
    client is the rollout's originator and version, such as codex_vscode for the VS Code extension and codex-tui for
    the terminal, and the start time is the rollout's session_meta timestamp. A session with hook runs and no
    rollout file found is listed as unknown, with no start time."""
    counts = {}
    for run in runs:
        counts[str(run.get("session"))] = counts.get(str(run.get("session")), 0) + 1
    here = os.path.normcase(os.path.normpath(str(root)))
    folder = codex_home() / "sessions"
    sessions = {}
    for path in folder.rglob("rollout-*.jsonl") if folder.is_dir() else []:
        try:
            if path.stat().st_mtime < since.timestamp():
                continue
        except OSError:
            continue
        meta = rollout_meta(path) or {}
        cwd = os.path.normcase(os.path.normpath(str(meta.get("cwd") or "")))
        if meta and (cwd == here or cwd.startswith(here + os.sep)):
            sessions[str(meta.get("id") or meta.get("session_id"))] = (
                f"{meta.get('originator', 'unknown client')} {meta.get('cli_version', '')}".strip(),
                str(meta.get("timestamp") or ""))
    for session in counts:
        sessions.setdefault(session, ("unknown client, no rollout file found", ""))
    return sorted(((session, client, counts.get(session, 0), started) for session, (client, started) in
                   sessions.items()), key=lambda item: (item[3], item[0]))


CLIENT_NAMES = {"codex-cli": {"codex-tui", "codex_cli_rs", "codex_cli", "codex_exec"},
                "codex-vscode": {"codex_vscode"}}


def selected_sessions(sessions, requested):
    """Sessions are oldest first. Keep the latest for each requested client, including silent sessions."""
    newest = {}
    for session, client, _, _ in sessions:
        for key, origins in CLIENT_NAMES.items():
            if key in requested and client.split(" ")[0] in origins:
                newest[key] = session
    return newest


def client_evidence(newest, requested, runs):
    for key in CLIENT_NAMES:
        if key not in requested:
            continue
        session = newest.get(key)
        events = [r.get("event") for r in runs if session and r.get("session") == session]
        missing = [event for event in EVERY_TURN if event not in events]
        detail = f"{session[:8]}: {len(events)} runs" if session else "no session observed"
        if missing:
            detail += "; missing " + ", ".join(missing)
        yield ("WARN" if missing else "PASS", key + " session", detail,
               "allow hooks, start a fresh session, send a message and let it finish" if missing else "")


def selected_rows(rows, clients):
    """Retain shared checks and evidence for each requested client only."""
    labels = {"terminal": "codex-cli", "VS Code extension": "codex-vscode"}
    for status, name, detail, fix in rows:
        if name.startswith("claude ") and "claude" not in clients:
            continue
        if name.startswith(("codex ", "codex-")) and not set(clients).intersection(CLIENT_NAMES):
            continue
        if name.startswith("codex trust, ") and labels.get(name.split(", ")[1], "all") not in (*clients, "all"):
            continue
        if name == "codex clients":
            continue
        yield status, name, detail, fix


def check_claude(root, local, row):
    data, error = load_json(local)
    if error:
        row("FAIL", "claude hooks file", f"{local}: {error}", "write it from --print-expected claude")
    else:
        diff = differences(data.get("hooks"), expected("claude", root, None, git_hook("claude", data) == "off")["hooks"])
        row("FAIL" if diff else "PASS", "claude hooks match", "; ".join(diff[:4]) or "every event and handler",
            "rewrite the hooks object from --print-expected claude" if diff else "")
        if mentions_script(data.get("hooks")):
            row(*git_row("claude", root, data))
    for other in (root / ".claude" / "settings.json", home() / ".claude" / "settings.json"):
        content, error = load_json(other)
        if content is None:
            continue
        if mentions_script(content.get("hooks", {})):
            row("FAIL", "claude double run", f"{other} also runs context_hooks.py", "remove it there")
        if content.get("disableAllHooks") is True:
            row("FAIL", "claude hooks disabled", f"{other} sets disableAllHooks", "remove the setting")
    if data and data.get("disableAllHooks") is True:
        row("FAIL", "claude hooks disabled", f"{local} sets disableAllHooks", "remove the setting")
    version = claude_version(root)
    parsed = version_tuple(version)
    if parsed is None:
        row("WARN", "claude version", "no session log found to read it from", "start a Claude Code session here")
    else:
        ok = parsed >= CLAUDE_MIN
        row("PASS" if ok else "FAIL", "claude version", f"{version}; onFailure needs 2.1.295",
            "" if ok else "update Claude Code")


def check_codex(root, hooks_file, row):
    data, error = load_json(hooks_file)
    if error:
        row("FAIL", "codex hooks file", f"{hooks_file}: {error}", "write it from --print-expected codex")
    else:
        diff = differences(data, expected("codex", root, None, git_hook("codex", data) == "off"), "hooks.json")
        row("FAIL" if diff else "PASS", "codex hooks match", "; ".join(diff[:4]) or "every event and handler",
            "rewrite it from --print-expected codex" if diff else "")
        if mentions_script(data):
            row(*git_row("codex", root, data))
    project_config, error = load_toml(root / ".codex" / "config.toml")
    if project_config is not None:
        if "hooks" in project_config:
            row("FAIL", "codex double load", ".codex/config.toml has a [hooks] table beside hooks.json",
                "keep the hooks in hooks.json only")
        stale = [k for k in ("compact_prompt", "experimental_compact_prompt_file") if k in project_config]
        row("WARN" if stale else "PASS", "codex compaction prompt", ", ".join(stale) + " set; the OpenAI provider "
            "ignores it (context/manuals/codex-compaction-prompt.md)" if stale else "not set", "remove it" if stale else "")
    user_config, error = load_toml(codex_home() / "config.toml")
    if user_config is None:
        row("WARN", "codex user config", f"{codex_home() / 'config.toml'}: {error}", "")
    else:
        projects = user_config.get("projects", {})
        trusted = any(os.path.normcase(os.path.normpath(k)) == os.path.normcase(str(root)) and
                      v.get("trust_level") == "trusted" for k, v in projects.items())
        row("PASS" if trusted else "FAIL", "codex project trust", "trusted" if trusted else "not trusted",
            "" if trusted else "trust the project in Codex")
        for status, name, detail, fix in trust_rows(root, user_config):
            row(status, name, detail, fix)
        if (user_config.get("features") or {}).get("hooks") is False:
            row("FAIL", "codex hooks feature", "[features] hooks = false in the user config", "remove it")
        if mentions_script(user_config.get("hooks", {})):
            row("FAIL", "codex double run", "the user config also runs context_hooks.py", "remove it there")
    user_hooks, _ = load_json(codex_home() / "hooks.json")
    if user_hooks and mentions_script(user_hooks):
        row("FAIL", "codex double run", f"{codex_home() / 'hooks.json'} also runs context_hooks.py", "remove it there")


def check(root: Path, requested=()):
    rows = []

    def row(status, name, detail, fix=""):
        rows.append((status, name, detail, fix))

    claude = not requested or "claude" in requested
    codex = not requested or bool(set(requested).intersection(CLIENT_NAMES))
    py = interpreter()
    script = root / "context" / "scripts" / "context_hooks.py"
    for path, name in ((py, "interpreter"), (script, "hook script")):
        row("PASS" if path.is_file() else "FAIL", name, str(path), "" if path.is_file() else "restore the file")
        if codex and " " in str(path):
            row("FAIL", name + " path", "contains a space", "use a path without spaces; the Codex command is unquoted")
    local = root / HOOK_FILES["claude"]
    hooks_file = root / HOOK_FILES["codex"]
    if claude:
        check_claude(root, local, row)
    if codex:
        check_codex(root, hooks_file, row)
    # Records
    try:
        problems = task_list.validate(task_list.read_list(root / "context" / task_list.LIST_FILE), root)
        row("FAIL" if problems else "PASS", "task list", "; ".join(problems[:3]) or "valid",
            "fix with tasks.py calls" if problems else "")
    except task_list.Refusal as refusal:
        row("FAIL", "task list", refusal.message, refusal.fix or "")
    # Live
    log = root / "work" / "hooks" / "runs.log"
    runs = []
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                runs.append(json.loads(line))
            except ValueError:
                continue
    # Recreating a venv can leave identical hook commands but invalidates the old runtime evidence.
    config = Path(sys.prefix) / "pyvenv.cfg"
    environment_time = config.stat().st_mtime if config.is_file() else 0
    for harness, path, events in (("claude", local, CLAUDE_EVENTS), ("codex", hooks_file, CLAUDE_EVENTS)):
        if (harness == "claude" and not claude) or (harness == "codex" and not codex) or not path.exists():
            continue
        hook_time = path.stat().st_mtime
        since = datetime.fromtimestamp(max(hook_time, environment_time)).astimezone()
        mine = [r for r in runs if r.get("harness") == harness and (at := task_list.when(r.get("at")))
                and at.tzinfo is not None and at >= since]
        if harness == "codex":
            clients = codex_clients(root, since, mine)
            if requested:
                latest = selected_sessions(clients, requested)
                mine = [r for r in mine if r.get("session") in latest.values()]
                for evidence in client_evidence(latest, requested, mine):
                    row(*evidence)
        fired = {r.get("event") for r in mine}
        window = "in selected sessions" if harness == "codex" and requested else "since install"
        if environment_time > hook_time:
            window = "since tools environment change"
        errors = [r for r in mine if str(r.get("result", "")).startswith("error")]
        if errors:
            row("FAIL", f"{harness} hook errors", f"{len(errors)} {window}; last: {errors[-1]['result'][:120]}",
                "read work/hooks/runs.log and fix the script")
        step = re.compile(r", (?:let through after|step failed:) ")   # whether the call ran or a guard denied it
        let_through = [r for r in mine if step.search(str(r.get("result", "")))]
        if let_through:   # a gate, delivery or reminder failure: the decision stood, but that step did not run
            row("WARN", f"{harness} hook steps failed", f"{len(let_through)} {window}; last: "
                f"{step.split(let_through[-1]['result'], 1)[1][:120]}",
                "read work/hooks/runs.log and fix the script")
        if harness == "codex" and requested:
            continue   # Each requested session already has its own event check.
        missing_turn = [e for e in EVERY_TURN if e not in fired]
        if not fired:
            hint = ("accept the folder's workspace trust and start a new session" if harness == "claude"
                    else "trust the project's hooks in each Codex client you use (codex trust rows), then start a "
                    "new session")
            row("FAIL", f"{harness} hooks fired", "no event observed since the latest hook or tools environment change", hint)
        elif missing_turn:
            row("WARN", f"{harness} hooks fired", f"{len(mine)} runs, so the hooks load; not yet fired: "
                + ", ".join(missing_turn), "send a message, let a turn end and start a new session, then check again")
        else:
            later = [e for e in events if e not in fired]
            row("PASS", f"{harness} hooks fired", f"{len(mine)} runs; " + (
                "not yet: " + ", ".join(later) if later else "every event"), "")
        if harness == "codex":
            # Each client is judged by its newest session, so one started before the hooks were trusted there
            # stops warning once a later session of that client runs them.
            newest = {client.split(" ")[0]: count for _, client, count, _ in clients}
            silent = sorted(name for name, count in newest.items() if count == 0)
            detail = "; ".join(f"session {session[:8]} {client}: {count} runs" for session, client, count, _ in clients)
            row("WARN" if silent or not clients else "PASS", "codex clients",
                detail or "no Codex session observed since the latest hook or tools environment change",
                f"the newest {', '.join(silent)} session loaded no hook: trust the hooks in that client (codex trust "
                "rows) and start a new session"
                if silent else "" if clients else "start a session in the Codex client you work in, then check again")
    return list(selected_rows(rows, requested)) if requested else rows


HOOK_FILES = {"claude": Path(".claude") / "settings.local.json", "codex": Path(".codex") / "hooks.json"}
NEXT_STEPS = {
    "claude": "Next: accept the folder's workspace trust in Claude Code, start a new session there, then run this check "
              "without --install.",
    "codex": "Next: trust the project in Codex, allow each hook in every Codex client you use (Settings > Hooks or "
             "Review hooks in the VS Code extension, /hooks in the CLI), start a new session there, then run this check "
             "without --install.",
}


def file_bytes(value) -> bytes:
    """A JSON value as a hook file holds it: two-space indent, UTF-8 without a byte order mark, LF."""
    return (json.dumps(value, indent=2) + "\n").encode("utf-8")


def decode_json_bytes(raw: bytes):
    """The text of a JSON file and what is wrong with its bytes: a UTF-8 byte order mark, UTF-16 or carriage returns,
    which Windows PowerShell 5.1's > and Out-File write. Raises ValueError when the bytes are not text."""
    problems = []
    if raw.startswith(b"\xef\xbb\xbf"):
        text, problems = raw[3:].decode("utf-8"), ["a UTF-8 byte order mark"]
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text, problems = raw.decode("utf-16"), ["UTF-16"]
    else:
        text = raw.decode("utf-8")
    if "\r" in text:
        problems.append("carriage returns")
    return text, problems


def install_plan(harness: str, root: Path, replace: bool, planned_python: Path | None = None, git_changes: bool = False,
                 pending: bytes | None = None):
    """What --install does to the harness's hook file: (action, path, the bytes to write or None, why). The action is
    CREATE, UPDATE, REPAIR, KEEP or REFUSED. pending is what a setup run is about to write to that file, read in its place."""
    wanted = expected(harness, root, planned_python, git_changes)
    path = root / HOOK_FILES[harness]
    spaced = [str(place) for place in (planned_python or interpreter(), root) if " " in str(place)]
    if harness == "codex" and spaced:
        return "REFUSED", path, None, (f"the Codex command is unquoted, and {' and '.join(spaced)} "
                                       f"contain{'s' if len(spaced) == 1 else ''} a space; use a path without spaces")
    if pending is None and not path.exists():
        return "CREATE", path, file_bytes(wanted), "from the expected hooks"
    try:
        text, problems = decode_json_bytes(path.read_bytes() if pending is None else pending)
        current = json.loads(text)
    except ValueError as error:
        if harness == "codex" and replace:
            return "UPDATE", path, file_bytes(wanted), f"replacing a file that is not valid JSON ({error})"
        return "REFUSED", path, None, (
            f"not valid JSON ({error}); fix it by hand, since it holds other settings" if harness == "claude"
            else f"not valid JSON ({error}); fix it by hand, or rerun with --replace to replace the whole file")
    if harness == "claude":
        if not isinstance(current, dict):
            return "REFUSED", path, None, "its JSON is not an object; fix it by hand"
        if current.get("hooks") == wanted["hooks"]:
            new = current
        elif "hooks" in current and not replace:
            diff = differences(current["hooks"], wanted["hooks"])
            return "REFUSED", path, None, (f"its hooks differ from the expected ones ({'; '.join(diff[:3])}); compare "
                                           "them, then rerun with --replace to replace only the hooks object")
        else:
            new = {**current, "hooks": wanted["hooks"]}
    elif current == wanted:
        new = current
    elif not replace:
        diff = differences(current, wanted, "hooks.json")
        return "REFUSED", path, None, (f"it differs from the expected file ({'; '.join(diff[:3])}); compare them, then "
                                       "rerun with --replace to replace it")
    else:
        new = wanted
    if new is current:
        if problems:
            return "REPAIR", path, file_bytes(current), f"it holds the expected hooks; rewriting it without {' and '.join(problems)}"
        return "KEEP", path, None, "it already holds the expected hooks"
    return "UPDATE", path, file_bytes(new), ("replacing the hooks object and keeping the other settings"
                                             if harness == "claude" else "replacing the file")


def install(harness: str, root: Path, replace: bool, apply: bool, out=print, *, planned_python=None,
            git_changes=False) -> int:
    """Print the plan for the harness's hook file and, with apply, write it. Exit status 1 when it is refused."""
    action, path, data, detail = install_plan(harness, root, replace, planned_python, git_changes)
    out(f"{action:<8} {path}: {detail}")
    if action == "REFUSED":
        out("Nothing was written.")
        return 1
    if data is None:
        return 0
    if not apply:
        out("DRY-RUN  nothing was written; rerun with --apply to write it")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    # A new name each time, so that nothing already there, such as a link that leads outside the project, is written to.
    pending = path.with_name(f"{path.name}.{os.urandom(4).hex()}.writing")
    handle = open(pending, "xb")   # before the try: a file that is there already is not this call's to delete
    try:
        with handle:
            handle.write(data)
        os.replace(pending, path)
    except OSError:
        pending.unlink(missing_ok=True)
        raise
    out(f"WROTE    {path}")
    out(NEXT_STEPS[harness])
    return 0


def run_self_test(work: Path) -> int:
    """Install both hook files in a sample project under work and check each plan, the bytes written and the refusals."""
    work = Path(os.path.abspath(work))
    if spaced := [str(place) for place in (work, interpreter()) if " " in str(place)]:
        print(f"REFUSED  {' and '.join(spaced)}: the samples install Codex hooks, whose command is unquoted, so give --work a folder, "
              "and run this with a Python, whose path holds no space")
        return 2
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="check-hooks-", dir=work))
    results = []

    def expect(name, ok, detail):
        results.append((name, bool(ok), detail))

    def quiet(_line):
        pass

    def hard_link(source, name):
        """The link a check needs, or on a file system without hard links a plain file, beside which the rest is still checked."""
        try:
            os.link(source, name)
        except OSError as error:
            name.write_bytes(source.read_bytes())
            print(f"SKIPPED  that {name.name} is a link: {error}")

    try:
        sessions = [("one", "codex-tui 1", 3, "1"), ("two", "codex_vscode 2", 1, "2")]
        runs = [{"session": "one", "event": event} for event in EVERY_TURN]
        runs.append({"session": "two", "event": "SessionStart", "result": "error"})
        latest = selected_sessions(sessions, CLIENT_NAMES)
        states = list(client_evidence(latest, CLIENT_NAMES, runs))
        expect("separate_clients", [r[0] for r in states] == ["PASS", "WARN"] and "Stop" in states[1][2], str(states))
        expect("missing_client", list(client_evidence({}, ["codex-cli"], runs))[0][0] == "WARN", "no live evidence")
        latest = selected_sessions(sessions + [("three", "codex-tui 1", 0, "3")], ["codex-cli"])
        expect("newest_session", list(client_evidence(latest, ["codex-cli"], runs))[0][0] == "WARN",
               "old activity cannot mask a silent session")
        latest = selected_sessions(sessions + [("exec", "codex_exec 0.177.4", 3, "3")], CLIENT_NAMES)
        expect("cli_exec", latest == {"codex-cli": "exec", "codex-vscode": "two"}, str(latest))
        expect("claude_only", not list(selected_rows(states, ["claude"])), "no Codex requirement")
        only = check(temporary / "project with spaces", ("claude",))
        expect("claude_without_codex", not any("codex" in name or name.endswith(" path") for _, name, _, _ in only),
               "no Codex configuration or command path restrictions for Claude alone")
        spaced = [install_plan(harness, temporary / "project with spaces", False)[0] for harness in HOOK_FILES]
        root = temporary / "project"
        expect("install_codex_space", spaced == ["CREATE", "REFUSED"]
               and install_plan("codex", root, False, temporary / "with space" / "python")[0] == "REFUSED"
               and install_plan("codex", root, False, temporary / "python")[0] == "CREATE",
               f"Codex's unquoted command is refused for a project or an interpreter whose path holds a space ({spaced})")
        (root / "context" / "scripts").mkdir(parents=True)
        claude_file, codex_file = root / HOOK_FILES["claude"], root / HOOK_FILES["codex"]
        wanted = {harness: expected(harness, root) for harness in HOOK_FILES}
        written = {harness: file_bytes(value) for harness, value in wanted.items()}

        def parts(harness):
            start = wanted[harness]["hooks"]["SessionStart"][0]["hooks"]
            texts = [" ".join(h.get("args", [])) if "args" in h else h["command"] for h in start]
            return [text.rsplit("--part ", 1)[1] for text in texts if "--part " in text]
        order = ["state", "state2", "checkpoint", "rules", "rules2"]
        expect("expected_session_start_parts", parts("claude") == order and parts("codex") == order,
               f"both harnesses send the parts {order} at session start (claude {parts('claude')}, codex "
               f"{parts('codex')})")
        expect("expected_claude_matcher_every_tool", wanted["claude"]["hooks"]["PreToolUse"][0]["matcher"] == "*",
               "Claude Code's PreToolUse hook sees every tool, so the held call and the reminder count cover MCP tools")

        status = install("claude", root, False, False, quiet)
        expect("install_dry_run", status == 0 and not claude_file.exists(), "without --apply nothing is written")
        statuses = [install(harness, root, False, True, quiet) for harness in HOOK_FILES]
        expect("install_create",
               statuses == [0, 0] and claude_file.read_bytes() == written["claude"]
               and codex_file.read_bytes() == written["codex"] and load_json(claude_file)[1] is None
               and not differences(load_json(codex_file)[0], wanted["codex"], "hooks.json"),
               "both files are written as --print-expected prints them, and the check reads them back")
        before = {path: path.read_bytes() for path in (claude_file, codex_file)}
        plans = [install_plan(harness, root, False)[0] for harness in HOOK_FILES]
        again = [install(harness, root, False, True, quiet) for harness in HOOK_FILES]
        expect("install_keep", plans == ["KEEP", "KEEP"] and again == [0, 0]
               and all(path.read_bytes() == data for path, data in before.items()),
               f"a second run keeps both files byte for byte (plans {plans})")

        other = {"permissions": {"allow": ["Read"]}, "env": {"EXAMPLE": "1"}}
        claude_file.write_bytes(file_bytes(other))
        status = install("claude", root, False, True, quiet)
        expect("install_merge", status == 0 and json.loads(claude_file.read_text(encoding="utf-8"))
               == {**other, "hooks": wanted["claude"]["hooks"]},
               "hooks are added to an existing Claude settings file, and its other settings stay")

        changed = {**other, "hooks": {"Stop": []}}
        claude_file.write_bytes(file_bytes(changed))
        refused = install("claude", root, False, True, quiet), claude_file.read_bytes() == file_bytes(changed)
        replaced = install("claude", root, True, True, quiet)
        expect("install_replace", refused == (1, True) and replaced == 0
               and json.loads(claude_file.read_text(encoding="utf-8")) == {**other, "hooks": wanted["claude"]["hooks"]},
               f"different hooks are refused and left alone, then --replace replaces only the hooks object "
               f"(refused {refused}, replaced {replaced})")

        # What Windows PowerShell 5.1 writes for `--print-expected claude > file`: UTF-16 with a byte order mark and
        # CRLF, or UTF-8 with one when a profile sets Out-File's encoding.
        text = json.dumps(wanted["claude"], indent=2).replace("\n", "\r\n") + "\r\n"
        for name, raw in (("utf16", b"\xff\xfe" + text.encode("utf-16-le")), ("utf8_bom", b"\xef\xbb\xbf" + text.encode("utf-8"))):
            claude_file.write_bytes(raw)
            broken = load_json(claude_file)[1] is not None
            plan = install_plan("claude", root, False)[0]
            status = install("claude", root, False, True, quiet)
            expect(f"install_repair_{name}", broken and plan == "REPAIR" and status == 0
                   and claude_file.read_bytes() == written["claude"],
                   f"a file the check cannot read ({name}) is rewritten clean (plan {plan}, exit {status})")

        claude_file.write_bytes(b"{not json")
        status = install("claude", root, True, True, quiet)
        expect("install_claude_unreadable", status == 1 and claude_file.read_bytes() == b"{not json",
               "a Claude settings file that is not valid JSON is refused, even with --replace, and left alone")

        codex_file.write_bytes(file_bytes({"hooks": {}}))
        refused = install("codex", root, False, True, quiet)
        replaced = install("codex", root, True, True, quiet)
        expect("install_codex_replace", refused == 1 and replaced == 0 and codex_file.read_bytes() == written["codex"],
               f"a different Codex file is refused, then replaced with --replace (exits {refused} and {replaced})")
        # The Git blocks: on in the expected files, reported missing without the guard, and off only by the flag.
        claude_file.write_bytes(file_bytes(other))   # the file that is not valid JSON, above, is always refused
        install("claude", root, True, True, quiet)
        rows = lambda: {name: (status, detail) for status, name, detail, _ in check(root)}
        missing = rows()
        scripts = root / "context" / "scripts"
        for name in GIT_PARTS:
            shutil.copyfile(Path(__file__).resolve().with_name(name), scripts / name)
        on = rows()
        refused = [install(harness, root, False, True, quiet, git_changes=True) for harness in HOOK_FILES]
        turned = [install(harness, root, True, True, quiet, git_changes=True) for harness in HOOK_FILES]
        off = rows()
        texts = [path.read_text(encoding="utf-8") for path in (claude_file, codex_file)]
        back = [install(harness, root, True, True, quiet) for harness in HOOK_FILES]
        names = [f"{harness} git blocks" for harness in HOOK_FILES]
        expect("git_blocks", all(missing[n][0] == "FAIL" and on[n] == ("PASS", "on: Git and gh commands that change "
               "something are refused") and off[n][1].startswith("OFF") for n in names) and refused == [1, 1]
               and turned == back == [0, 0] and texts[0].count(GIT_FLAG) == 1 and texts[1].count(GIT_FLAG) == 2
               and off["claude hooks match"][0] == off["codex hooks match"][0] == "PASS"
               and codex_file.read_bytes() == written["codex"],
               f"the check says whether Git changes are refused, and only --allow-git-changes turns that off ({missing[names[0]]}, "
               f"{off[names[1]]}, refused {refused})")
        # What a hook file does is read from its PreToolUse handlers' own words, not from text anywhere in the file.
        states = {}
        for harness in HOOK_FILES:
            for name, flag in (("on", False), ("off", True)):
                for case, base in (("", root), (" in a folder named like the flag", temporary / f"a {GIT_FLAG} b")):
                    states[harness, name + case] = git_hook(harness, expected(harness, base, None, flag))
            hooks = wanted[harness]["hooks"]
            states[harness, "none: Stop only"] = git_hook(harness, {"hooks": {"Stop": hooks["PreToolUse"]}})
            states[harness, "none: edits only"] = git_hook(harness, {"hooks": {"PreToolUse": hooks["PostToolUse"]}})
            states[harness, "none: broken"] = git_hook(harness, {"hooks": {"PreToolUse": [{"matcher": "(", "hooks": 1}, 2]}})
        states["claude", "none: one shell tool"] = git_hook("claude", {"hooks": {"PreToolUse": [
            {**wanted["claude"]["hooks"]["PreToolUse"][0], "matcher": "Bash"}]}})
        for harness in HOOK_FILES:
            for option in ("--harness", "--project-root"):   # context_hooks.py stops without either one
                hooks = json.dumps(wanted[harness]["hooks"]["PreToolUse"])
                states[harness, f"none: no {option}"] = git_hook(harness, {"hooks": {"PreToolUse": json.loads(
                    hooks.replace(option, "--part"))}})
            other = json.dumps(wanted[harness]).replace(f"--harness {harness}", "--harness x").replace(
                f'"--harness", "{harness}"', '"--harness", "x"')
            states[harness, "none: another harness"] = git_hook(harness, json.loads(other))
            run = [str(interpreter()), "-X", "utf8", "-I", "-B", "/p/context/scripts/context_hooks.py", "--harness", harness,
                   "--project-root", "/p"]
            for case, words in {"on: run": run, "on: the py launcher": ["py", "-3.12", *run[5:]], "none: echo": ["echo", *run[5:]],
                                "none: -c": [run[0], "-c", "pass", *run[5:]], "none: -m": [run[0], "-m", "x", *run[5:]],
                                "none: another script first": [run[0], "x.py", *run[5:]], "none: no script": run[:5],
                                "none: an unknown option": [*run, "--x"], "none: a second command": [*run, ";", "ls"],
                                "on: a part": [*run, "--part", "rules2"], "on: a part with =": [*run, "--part=state"],
                                "none: an unknown part": [*run, "--part", "invalid"], "none: a part without its value": [*run, "--part"],
                                "none: a flag for a part": [*run, "--part", GIT_FLAG], "none: a root without its value": [
                                    *run[:-1], "--part", "state"], "none: a flag for a root": [*run[:-1], GIT_FLAG],
                                "on: a root with =": [*run[:-2], "--project-root=-p"], "none: two parts, one unknown": [*run, "--part=x", "--part=state"]}.items():
                handler = {"type": "command", **({"command": words[0], "args": words[1:]} if harness == "claude" else {"command": " ".join(words)})}
                states[harness, case] = git_hook(harness, {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [handler]}]}})
        states["claude", "none: disabled"] = git_hook("claude", {**wanted["claude"], "disableAllHooks": True})
        for key, value, state in (("async", True, "none"), ("asyncRewake", True, "none"), ("if", "Bash(git *)", "none"), ("async", False, "on"),
                                  ("type", "prompt", "none"), ("type", None, "none")):
            group = wanted["claude"]["hooks"]["PreToolUse"][0]
            states["claude", f"{state}: {key} {value}"] = git_hook("claude", {"hooks": {"PreToolUse": [
                {**group, "hooks": [{**group["hooks"][0], key: value}]}]}})
        wrong = {key: state for key, state in states.items() if state != re.split(r"\W", key[1])[0]}
        # Codex runs its command as plain text, so a project folder with a space is refused before this check.
        expect("git_hook_states", set(wrong) <= {("codex", f"{name} in a folder named like the flag") for name in ("on", "off")},
               f"wrong: {wrong}")
        lacking = [missing_events(harness, {"hooks": {event: groups for event, groups in wanted[harness]["hooks"].items() if event not in left}}, root)
                   for harness in HOOK_FILES for left in ((), ("PreCompact", "SessionStart"))]
        expect("missing_events", lacking == [[], ["SessionStart", "PreCompact"]] * 2 and set(missing_events("codex", None, root)) == set(CLAUDE_EVENTS),
               f"a hook file that leaves an event out is told from a whole one ({lacking})")
        # The hook file of a project that was moved or copied still names the folder it was made for.
        places, script = {}, "context/scripts/context_hooks.py"
        for case, (program, path, folder) in {
                "on: relative": ("python", script, "."), "on: Claude's own variable": ("python", "${CLAUDE_PROJECT_DIR}/" + script, "$CLAUDE_PROJECT_DIR"),
                "on: spelled otherwise": ("python", root / "context" / ".." / script, f"{root}{os.sep}"), "none: another project's script": (
                    "python", temporary / "moved" / script, root), "none: another project": ("python", script, temporary / "moved"),
                "none: another script of that name": ("python", "context_hooks.py", "."), "none: a Python that is gone": (temporary / "gone" / "python", script, ".")}.items():
            handler = {"type": "command", "command": str(program), "args": [str(path), "--harness", "claude", "--project-root", str(folder)]}
            places[case] = git_hook("claude", {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [handler]}]}}, root)
        for harness in HOOK_FILES:
            places[f"on: {harness} here"] = git_hook(harness, wanted[harness], root)
            places[f"none: {harness} moved"] = git_hook(harness, expected(harness, temporary / "moved"), root)
        moved = missing_events("claude", expected("claude", temporary / "moved"), root)
        expect("hooks_of_another_place", all(state == case.split(":")[0] for case, state in places.items()) and moved == list(wanted["claude"]["hooks"]),
               f"a hook file whose commands name another folder runs no hook of this project ({places})")
        guard, kept = scripts / "git_guard.py", (scripts / "git_guard.py").read_bytes()
        problems, mixed = [], []
        for name in GIT_PARTS:   # as after an update that stopped, where one script is still the earlier one
            raw = (scripts / name).read_bytes()
            for other in (b"", b"GIT_BLOCKS = 1"):
                (scripts / name).write_bytes(re.sub(rb"(?m)^GIT_BLOCKS = \d+", other, raw))
                mixed.append((name in str(git_scripts_problem(scripts)), rows()["claude git blocks"][0]))
            (scripts / name).write_bytes(raw)
        expect("git_scripts_mixed", mixed == [(True, "FAIL")] * 6, f"a script from another version of the Git blocks fails ({mixed})")
        for raw in (b"", f"GIT_BLOCKS = {GIT_BLOCKS}\n".encode(), b"def refusal(:", None):
            guard.unlink() if raw is None else guard.write_bytes(raw)
            problems.append(git_scripts_problem(scripts))
            install("claude", root, True, True, quiet, git_changes=raw is None)   # also with the blocks off
            problems.append(rows()["claude git blocks"][0])
        guard.write_bytes(kept)
        install("claude", root, True, True, quiet)
        expect("git_scripts", all(problems) and problems[1::2] == ["FAIL"] * 4 and git_scripts_problem(scripts) is None,
               f"an empty, cut short, broken or missing git_guard.py fails, with the blocks on or off ({problems[::2]})")
        expect("install_no_leftovers", not list(root.rglob("*.writing")), "no partly written file is left behind")
        import context_hooks   # here only: the check itself must work beside a damaged one
        expect("hook_parts", HOOK_PARTS == (*context_hooks.STATE_PARTS, context_hooks.CHECKPOINT_PART, *context_hooks.RULES_PARTS),
               "the parts that a hook file can name are the ones that context_hooks.py takes")
        # A file that waits under the name an interrupted run used can be a link; a hard link shows it without Windows rights.
        mine, planted = temporary / "mine.txt", codex_file.with_name(codex_file.name + ".writing")
        mine.write_bytes(b"mine")
        hard_link(mine, planted)
        codex_file.unlink()
        status = install("codex", root, True, True, quiet)
        expect("install_never_through_a_link", status == 0 and mine.read_bytes() == b"mine" and codex_file.read_bytes() == written["codex"]
               and list(root.rglob("*.writing")) == [planted], "a file that stands under a temporary name is never written to")
        planted.unlink()
        # Nor is one deleted that got the very name drawn for this write.
        theirs, name = codex_file.with_name(codex_file.name + ".00000000.writing"), temporary / ("0" * 16 + ".partial")
        theirs.write_bytes(b"theirs")
        name.write_bytes(b"theirs")
        codex_file.unlink()
        refused, draw, os.urandom = 0, os.urandom, bytes
        try:
            for write in (lambda: install("codex", root, True, True, quiet), lambda: run_with_report(temporary / "taken.txt", lambda: 0)):
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        write()
                except FileExistsError:
                    refused += 1
        finally:
            os.urandom = draw
        expect("taken_name_kept", refused == 2 and theirs.read_bytes() == name.read_bytes() == b"theirs" and not codex_file.exists()
               and not (temporary / "taken.txt").exists(), "a file that already has the name drawn for a write stays as it is")
        theirs.unlink()
        name.unlink()
        install("codex", root, True, True, quiet)
        # A failed step is warned about whether the call ran or a guard denied it.
        (root / "work" / "hooks").mkdir(parents=True, exist_ok=True)
        # Stamped after the install, as check() compares it with the hook file's own time, which is finer than a
        # millisecond: a run in the install's millisecond would otherwise count as before it.
        after = datetime.fromtimestamp(claude_file.stat().st_mtime + 1).astimezone().isoformat(timespec="milliseconds")
        (root / "work" / "hooks" / "runs.log").write_text("".join(json.dumps(
            {"at": after, "harness": "claude", "event": "PreToolUse", "result": result}) + "\n" for result in (
            "sent, let through after delivery: OSError", "deny, step failed: gate: ZeroDivisionError")), encoding="utf-8")
        steps = [r for r in check(root) if r[1] == "claude hook steps failed"]
        expect("failed_steps_counted_for_denied_calls", steps and steps[0][2].startswith("2 since install; last: gate: "
               "ZeroDivisionError"), f"a failed step is counted whether the call ran or was denied ({steps})")

        from unittest.mock import patch
        after = datetime.fromtimestamp(codex_file.stat().st_mtime + 1).astimezone().isoformat()
        (root / "work" / "hooks" / "runs.log").write_text("".join(
            json.dumps(dict(r, harness="codex", at=after)) + "\n" for r in runs), encoding="utf-8")
        with patch.dict(check.__globals__, codex_clients=lambda *_: sessions):
            cli = check(root, ["codex-cli"])
            both = check(root, list(CLIENT_NAMES))
        expect("scoped_errors", not any(r[1] == "codex hook errors" for r in cli)
               and any(r[1] == "codex hook errors" for r in both)
               and any(r[:2] == ("WARN", "codex-vscode session") for r in both),
               "an incomplete or failing extension does not veto a complete CLI session")

        config = temporary / "pyvenv.cfg"
        config.touch()
        reset = max(claude_file.stat().st_mtime, codex_file.stat().st_mtime) + 5
        os.utime(config, (reset, reset))
        def write_turns(stamp):
            (root / "work" / "hooks" / "runs.log").write_text("".join(json.dumps(
                {"at": datetime.fromtimestamp(stamp).astimezone().isoformat(), "harness": harness, "event": event,
                 "session": "one", "result": "ok"}) + "\n" for harness in HOOK_FILES for event in EVERY_TURN),
                encoding="utf-8")
        with patch.object(sys, "prefix", str(temporary)), patch.dict(check.__globals__, codex_clients=lambda *_: sessions):
            for offset, passed in ((-1, False), (1, True)):
                write_turns(reset + offset)
                observed = {row[1]: row[0] for row in check(root, ["claude", "codex-cli"])}
                for key in ("claude hooks fired", "codex-cli session"):
                    expect(f"venv_window_{offset}_{key}", key in observed and (observed[key] == "PASS") == passed,
                           "only events after venv recreation can certify readiness")

        report_path, planted = temporary / "report.txt", temporary / "report.txt.partial"
        hard_link(mine, planted)
        with contextlib.redirect_stdout(io.StringIO()):
            first = run_with_report(report_path, lambda: (print("PASS  sample  one"), 1)[1])
            again = run_with_report(report_path, lambda: 0)
        saved = report_path.read_bytes()
        expect("report_file", first == 1 and again == 2 and saved.startswith(b"command: ")
               and b"\nexit: 1\n\nPASS  sample  one\n" in saved and b"\r" not in saved,
               f"--report saves the output after the command line, interpreter and exit status, with LF, and refuses an "
               f"existing file (exit {first}, then {again})")
        expect("report_never_through_a_link", mine.read_bytes() == b"mine" and list(temporary.glob("*.partial")) == [planted],
               "a file that stands under a temporary name is never written to, and none of ours is left behind")
    finally:
        if os.path.commonpath((os.path.normcase(work), os.path.normcase(temporary))) == os.path.normcase(work):
            shutil.rmtree(temporary)
    for name, ok, detail in results:
        print(f"{'PASSED' if ok else 'FAILED':<8} {name}: {detail}")
    failed = sum(not ok for _, ok, _ in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed} skipped=0 not-run=0")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--clients", nargs="+", choices=["claude", *CLIENT_NAMES],
                        help="require live evidence for these clients only")
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--planned-python", type=Path, help="absolute interpreter path for a preview only")
    parser.add_argument("--print-expected", choices=("claude", "codex"))
    parser.add_argument("--install", choices=("claude", "codex"),
                        help="plan that harness's hook file from the expected one; --apply writes it")
    parser.add_argument("--replace", action="store_true", help="with --install, replace hooks that differ")
    parser.add_argument("--apply", action="store_true", help="with --install, write the planned file")
    parser.add_argument(GIT_FLAG, dest="git_changes", action="store_true", help="with --install or --print-expected, a hook "
                        "file that lets agents run Git and gh commands that change something")
    parser.add_argument("--report", type=Path, help="also save the output to this new file, headed by the command "
                        "line, the interpreter and the exit status")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path, help="approved folder for --self-test fixtures")
    args = parser.parse_args()
    if args.report is not None and args.print_expected:
        parser.error("--report does not combine with --print-expected, whose output is the hook file itself")
    return run_with_report(args.report, lambda: run(parser, args))


def run_with_report(report_file, body) -> int:
    """Run body as usual; with --report, also save what it printed to that new file as UTF-8 with LF, headed by the
    command line, the interpreter and the exit status. An existing file is refused, so earlier evidence stays."""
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


def run(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.self_test:
        if args.work is None:
            parser.error("--self-test needs --work, an approved folder for its sample files")
        return run_self_test(args.work)
    if args.project_root is None:
        parser.error("--project-root is required")
    root = args.project_root.resolve()
    if args.clients and (args.install or args.print_expected):
        parser.error("--clients is for verification only")
    if args.planned_python is not None and (args.apply or not args.planned_python.is_absolute()
                                            or not (args.install or args.print_expected)):
        parser.error("--planned-python needs an absolute path and --install or --print-expected without --apply")
    if args.git_changes and not (args.install or args.print_expected):
        parser.error(f"{GIT_FLAG} is for --install and --print-expected only")
    if args.install:
        return install(args.install, root, args.replace, args.apply, planned_python=args.planned_python,
                       git_changes=args.git_changes)
    if args.print_expected:
        # Bytes, so Windows does not turn the line endings into CRLF when the output is saved as the hook file.
        wanted = expected(args.print_expected, root, args.planned_python, args.git_changes)
        sys.stdout.buffer.write((json.dumps(wanted, indent=2) + "\n").encode("utf-8"))
        return 0
    rows = check(root, args.clients or ())
    width = max(len(r[1]) for r in rows)
    for status, name, detail, fix in rows:
        print(f"{status:<4}  {name:<{width}}  {detail}" + (f"  Fix: {fix}" if fix else ""))
    return 1 if any(r[0] == "FAIL" or (args.clients and r[0] == "WARN") for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
