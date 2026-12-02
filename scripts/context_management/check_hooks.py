#!/usr/bin/env python3
"""Check that this project's Claude Code and Codex hooks are installed as they should be, and that they fire.

Usage:
  python check_hooks.py --project-root <root>                       static and live checks, a table, exit 1 on a failure
  python check_hooks.py --project-root <root> --print-expected claude|codex   the exact hook file to install

The expected hooks run context/scripts/context_hooks.py by absolute paths, with the interpreter that runs this check, so
run it with the project's Python. Claude Code's go in .claude/settings.local.json and Codex's in .codex/hooks.json.
Static checks compare the installed files with the expected ones field by field and read the harness settings that can
stop hooks from loading or make them run twice. The live check reads work/hooks/runs.log for the events each harness has
fired since its hook file last changed, because neither Claude Code's workspace trust nor Codex's trust in each hook can
be read from a file. For Codex it also names the client of each session, such as the VS Code extension or the terminal,
from the session_meta line of the session's rollout file under the Codex sessions folder, so a run in one client is not
taken as proof for another. Codex keeps hook trust per hooks.json path as each client spells it, and on Windows the VS
Code extension spells the drive letter in lower case, so the check counts the trusted handlers under each spelling. The
script reads files only: it starts no process, writes nothing and runs no Git.
"""
import argparse
import json
import os
import re
import sys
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


def interpreter() -> Path:
    """The interpreter running this check, as the hooks should run: absolute, not resolved, since a virtual
    environment's interpreter may be a link to the base one."""
    return Path(os.path.abspath(sys.executable))


def home() -> Path:
    return Path(os.environ.get("USERPROFILE") or os.environ.get("HOME") or "~").expanduser()


def codex_home() -> Path:
    return Path(os.environ["CODEX_HOME"]) if os.environ.get("CODEX_HOME") else home() / ".codex"


def expected(harness: str, root: Path) -> dict:
    py, script = interpreter(), root / "context" / "scripts" / "context_hooks.py"
    if harness == "claude":
        def handler(part=None, block=False):
            args = ["-X", "utf8", "-I", "-B", script.as_posix(), "--harness", "claude", "--project-root", root.as_posix()]
            hook = {"type": "command", "command": py.as_posix(), "args": args + (["--part", part] if part else []),
                    "timeout": 10}
            if block:
                hook["onFailure"] = "block"
            return hook
        edits = "Edit|Write|MultiEdit|NotebookEdit"
        return {"hooks": {
            "SessionStart": [{"hooks": [handler("state"), handler("rules"), handler("rules2")]}],
            "UserPromptSubmit": [{"hooks": [handler()]}],
            "PreToolUse": [{"matcher": edits + "|Bash|PowerShell", "hooks": [handler(block=True)]}],
            "PostToolUse": [{"matcher": edits, "hooks": [handler()]}],
            "Stop": [{"hooks": [handler()]}],
            "PreCompact": [{"hooks": [handler()]}],
            "PostCompact": [{"hooks": [handler()]}],
            "SessionEnd": [{"hooks": [handler()]}]}}

    def command(part=None, timeout=10, message=None, limit=None):
        text = f"{py} -X utf8 -I -B {script} --harness codex --project-root {root}" + (f" --part {part}" if part else "")
        hook = {"type": "command", "command": text, "commandWindows": text, "timeout": timeout}
        if message:
            hook["statusMessage"] = message
        if limit:
            hook["additionalContextLimit"] = limit
        return hook
    return {"description": "Project context hooks: context/scripts/context_hooks.py answers every event from the "
                           "project records; see context/manuals/hooks.md.",
            "hooks": {
                "SessionStart": [{"hooks": [command("state", message="Loading owner rules and tasks", limit=3000),
                                            command("rules", message="Loading universal rules", limit=3000),
                                            command("rules2", message="Loading more universal rules", limit=3000)]}],
                "UserPromptSubmit": [{"hooks": [command(limit=1000)]}],
                "PreToolUse": [{"matcher": "apply_patch|Bash", "hooks": [command(limit=1000)]}],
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


def check(root: Path):
    rows = []

    def row(status, name, detail, fix=""):
        rows.append((status, name, detail, fix))

    py = interpreter()
    script = root / "context" / "scripts" / "context_hooks.py"
    for path, name in ((py, "interpreter"), (script, "hook script")):
        row("PASS" if path.is_file() else "FAIL", name, str(path), "" if path.is_file() else "restore the file")
        if " " in str(path):
            row("FAIL", name + " path", "contains a space", "use a path without spaces; the Codex command is unquoted")
    # Claude Code
    local = root / ".claude" / "settings.local.json"
    data, error = load_json(local)
    if error:
        row("FAIL", "claude hooks file", f"{local}: {error}", "write it from --print-expected claude")
    else:
        diff = differences(data.get("hooks"), expected("claude", root)["hooks"])
        row("FAIL" if diff else "PASS", "claude hooks match", "; ".join(diff[:4]) or "every event and handler",
            "rewrite the hooks object from --print-expected claude" if diff else "")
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
    # Codex
    hooks_file = root / ".codex" / "hooks.json"
    data, error = load_json(hooks_file)
    if error:
        row("FAIL", "codex hooks file", f"{hooks_file}: {error}", "write it from --print-expected codex")
    else:
        diff = differences(data, expected("codex", root), "hooks.json")
        row("FAIL" if diff else "PASS", "codex hooks match", "; ".join(diff[:4]) or "every event and handler",
            "rewrite it from --print-expected codex" if diff else "")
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
    for harness, path, events in (("claude", local, CLAUDE_EVENTS), ("codex", hooks_file, CLAUDE_EVENTS)):
        if not path.exists():
            continue
        since = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        mine = [r for r in runs if r.get("harness") == harness and (task_list.when(r.get("at")) or since) >= since]
        fired = {r.get("event") for r in mine}
        errors = [r for r in mine if str(r.get("result", "")).startswith("error")]
        if errors:
            row("FAIL", f"{harness} hook errors", f"{len(errors)} since install; last: {errors[-1]['result'][:120]}",
                "read work/hooks/runs.log and fix the script")
        missing_turn = [e for e in EVERY_TURN if e not in fired]
        if not fired:
            hint = ("accept the folder's workspace trust and start a new session" if harness == "claude"
                    else "trust the project's hooks in each Codex client you use (codex trust rows), then start a "
                    "new session")
            row("FAIL", f"{harness} hooks fired", "no event has fired since the hook file last changed", hint)
        elif missing_turn:
            row("WARN", f"{harness} hooks fired", f"{len(mine)} runs, so the hooks load; not yet fired: "
                + ", ".join(missing_turn), "send a message, let a turn end and start a new session, then check again")
        else:
            later = [e for e in events if e not in fired]
            row("PASS", f"{harness} hooks fired", f"{len(mine)} runs; " + (
                "not yet: " + ", ".join(later) if later else "every event"), "")
        if harness == "codex":
            clients = codex_clients(root, since, mine)
            # Each client is judged by its newest session, so one started before the hooks were trusted there
            # stops warning once a later session of that client runs them.
            newest = {client.split(" ")[0]: count for _, client, count, _ in clients}
            silent = sorted(name for name, count in newest.items() if count == 0)
            detail = "; ".join(f"session {session[:8]} {client}: {count} runs" for session, client, count, _ in clients)
            row("WARN" if silent or not clients else "PASS", "codex clients",
                detail or "no Codex session has worked here since the hook file last changed",
                f"the newest {', '.join(silent)} session loaded no hook: trust the hooks in that client (codex trust "
                "rows) and start a new session"
                if silent else "" if clients else "start a session in the Codex client you work in, then check again")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--print-expected", choices=("claude", "codex"))
    args = parser.parse_args()
    root = args.project_root.resolve()
    if args.print_expected:
        # Bytes, so Windows does not turn the line endings into CRLF when the output is saved as the hook file.
        sys.stdout.buffer.write((json.dumps(expected(args.print_expected, root), indent=2) + "\n").encode("utf-8"))
        return 0
    rows = check(root)
    width = max(len(r[1]) for r in rows)
    for status, name, detail, fix in rows:
        print(f"{status:<4}  {name:<{width}}  {detail}" + (f"  Fix: {fix}" if fix else ""))
    return 1 if any(r[0] == "FAIL" for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
