#!/usr/bin/env python3
"""Answer Claude Code and Codex hook events from the project's records.

Usage (each harness's hook file runs it for every event, with the event's JSON on stdin):
  python context_hooks.py --harness claude|codex --project-root <root> [--part state|rules|rules2]
  python context_hooks.py --self-test --work <empty folder>

Every run is a separate process that one harness starts for one event of one session. It reads the records
(context/OWNER_DECISIONS.md, context/UNIVERSAL.md, context/TASKS.json) and writes only its own files under
work/hooks/: the session's state, work/hooks/state/<harness>_<session id>.json, a line in work/hooks/runs.log, and
for Claude Code's PostCompact the compaction summary. It never writes a record, starts no child process, uses no
network and runs no Git. The text it sends is copied from record fields; no model wrote it.

Events:
  SessionStart      records the session; --part state sends the owner rules and this session's task, --part rules
                    sends the universal rules tagged runtime that fit in one block, and --part rules2 the rest
  UserPromptSubmit  records the turn's start; sends one line about this session's task and any record changes
  PreToolUse        denies a shell command that holds a heredoc and a direct edit of TASKS.json; warns when the file
                    was changed by another active session
  PostToolUse       records the files an edit tool changed, outside work/ and research/
  Stop              asks once for a TASKS record when this session changed files after its last one
  PreCompact, PostCompact, SessionEnd   record the event; SessionEnd marks the session ended
Several sessions of both harnesses can run at once: each writes only its own state file, under a lock, and reads
the others' to know which are active.
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tasks as task_list  # noqa: E402  the task list's reader, lock and session status

TOOL_MAP = {
    "tags": ["runtime"],
    "lint": "none",
    "usage": "references/context_management/hooks.md",
    "skill": "context-management-with-markdown",
    "project": True,
}
MARKER = task_list.MARKER
BUDGET = 9000          # characters per block: under Claude Code's 10,000 and about 2,250 tokens for Codex
LINE_BUDGET = 600      # characters for the line sent with each prompt
OVERFLOW_ROOM = 200    # characters the second rules block keeps free for its note on rules that fit in neither
RULES_PARTS = ("rules", "rules2")   # the SessionStart parts that send the first and second universal rules blocks
WRITES_KEPT = 50
SKIP_DIRS = ("work", "research")
UNIVERSAL_NAME = re.compile(r"UNIVERSAL(?:_[a-z0-9]+)*\.md")   # the main document and its topic breakouts
EDIT_TOOLS = {"claude": {"Edit", "Write", "MultiEdit", "NotebookEdit"}, "codex": {"apply_patch"}}
SHELL_TOOLS = {"claude": {"Bash", "PowerShell"}, "codex": {"Bash"}}   # Codex names its shell and exec_command Bash
# A heredoc: << or <<- before its delimiter word, which may be quoted or escaped. <<< is a here-string, and a shift
# such as 1<<2 has no word after it.
HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(?:\\|['\"])?[A-Za-z_][A-Za-z0-9_]*")


def now():
    return datetime.now().astimezone()


def stamp():
    return now().isoformat(timespec="milliseconds")


def short_time(text):
    moment = task_list.when(text)
    if not moment:
        return "?"
    local = moment.astimezone()
    return local.strftime("%H:%M") if local.date() == now().date() else local.strftime("%Y-%m-%d %H:%M")


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class Hooks:
    def __init__(self, root: Path, harness: str, data: dict):
        self.root, self.harness, self.data = root, harness, data
        self.session = str(data.get("session_id") or "unknown")
        self.state_path = task_list.state_file(root, harness, self.session)
        self.lock = self.state_path.with_name(self.state_path.name + ".lock")

    # ---- the session's own state -------------------------------------------------------------------------------
    def update_state(self, change):
        with task_list.locked(self.lock, wait=5.0, stale=10.0):
            try:
                state = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {"harness": self.harness, "session": self.session, "started_at": stamp(), "writes": [],
                         "compactions": [], "stop_blocks": 0, "seen": {}}
            change(state)
            state["last_event_at"] = stamp()
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            task_list.write_atomic(self.state_path, json.dumps(state, indent=1, ensure_ascii=False) + "\n")
        return state

    def read_state(self):
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def other_sessions(self):
        """The other sessions' state, with their status, read from work/hooks/state/."""
        folder = self.state_path.parent
        others = []
        for path in folder.glob("*.json") if folder.exists() else []:
            if path == self.state_path:
                continue
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            state["status"] = task_list.session_status(self.root, state.get("harness", ""), state.get("session", ""))
            others.append(state)
        return others

    # ---- records ---------------------------------------------------------------------------------------------------
    def owner_rules(self):
        """[(id, text)] for each rule in OWNER_DECISIONS.md, skipping the format comment."""
        path = self.root / "context" / "OWNER_DECISIONS.md"
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        rules, comment, pending = [], False, None
        for line in lines:
            if line.strip().startswith("<!--"):
                comment = True
            if comment:
                comment = "-->" not in line
                continue
            if line.startswith("- "):
                pending = line[2:].strip()
                continue
            found = re.match(r"\s+id:\s*([0-9a-f]{12})\s*$", line)
            if found and pending:
                rules.append((found.group(1), pending))
                pending = None
            strength = re.match(r"\s+strength:\s*(\w+)", line)
            if strength and rules and rules[-1][1] and not rules[-1][1].startswith("(SHOULD)"):
                if strength.group(1).upper() == "SHOULD":
                    rules[-1] = (rules[-1][0], "(SHOULD) " + rules[-1][1])
        return rules

    def universal_rules(self):
        """[(id, text)] for each runtime rule in UNIVERSAL.md and, depth first in route order, the topic documents
        its `## Topics` sections route, UNIVERSAL_<topic>[_<subtopic>...].md, so the rules keep the order the
        documents give them. A topic document no route reaches is not read."""
        folder = self.root / "context"
        rules, seen = [], set()

        def read(name):
            if name in seen or not UNIVERSAL_NAME.fullmatch(name):
                return
            seen.add(name)
            try:
                lines = (folder / name).read_text(encoding="utf-8").splitlines()
            except OSError:
                return
            routes, section = [], None
            for line in lines:
                if line.startswith("## "):
                    section = line[3:].strip()
                    continue
                route = re.match(r"^- \[[^\]]*\]\(([^)\s]+)\)", line)
                if route and section == "Topics":
                    routes.append(route.group(1))
                found = re.match(r"^- <!-- (\{.*?\}) -->\s*(.*)$", line)
                if not found:
                    continue
                try:
                    meta = json.loads(found.group(1))
                except ValueError:
                    continue
                if "runtime" in meta.get("tags", []):
                    text = found.group(2).strip()
                    if str(meta.get("strength", "MUST")).upper() == "SHOULD":
                        text = "(SHOULD) " + text
                    rules.append((meta.get("id", "?"), text))
            for target in routes:
                read(target)

        read("UNIVERSAL.md")
        return rules

    def tasks(self):
        try:
            return task_list.read_list(self.root / "context" / task_list.LIST_FILE)
        except task_list.Refusal:
            return []

    def mine(self, items):
        return [i for i in items if i.get("state") == "in progress" and (i.get("claim") or {}).get("harness") ==
                self.harness and i["claim"].get("session") == self.session]

    def last_record(self, items):
        """The latest TASKS change this session made, from the tasks' histories."""
        mark = f"{self.harness}:{self.session}"
        times = [task_list.when(h.get("at")) for i in items for h in i.get("history", []) if h.get("by") == mark]
        times = [t for t in times if t]
        return max(times) if times else None

    # ---- text ------------------------------------------------------------------------------------------------------
    def header(self, what):
        event = self.data.get("hook_event_name", "?")
        source = self.data.get("source")
        where = f"{event}, {source}" if source else event
        return (f"{MARKER} {what}, built from the project records at {now().strftime('%Y-%m-%d %H:%M')} for "
                f"{self.harness} session {self.session} ({where}). No model wrote this text.")

    def task_lines(self, item, steps=5):
        origin = item.get("origin") or {}
        if "log" in origin:
            source = f"the owner's message, {Path(origin['log']).name} line {origin['line']}: \"{origin['words']}\""
        elif "parent" in origin:
            source = f"split from task {origin['parent']}"
        else:
            source = f"migrated, {origin.get('migrated')}"
        lines = [f"- [{item['id']}] {item['text']}", f"  Origin: {source}", f"  Target: {item.get('target')}",
                 "  Allowed: " + "; ".join(item.get("allowed", [])),
                 "  Excluded: " + ("; ".join(item.get("excluded", [])) or "nothing named")]
        if item.get("check"):
            lines.append("  Check: " + " ".join(item["check"]))
        for step in item.get("progress", [])[-steps:] if steps else []:
            lines.append(f"  Step {short_time(step.get('at'))}: {step.get('text')}")
        lines.append(f"  Next: {item.get('next') or 'not recorded'}")
        for field, label in (("pending", "Pending"), ("questions", "Open questions"), ("files", "Files")):
            if item.get(field):
                lines.append(f"  {label}: " + "; ".join(item[field]))
        if item.get("checkpoint"):
            lines.append(f"  Checkpoint: {item['checkpoint']}")
        return lines

    def state_block(self):
        items = self.tasks()
        rules = self.owner_rules()
        head = [self.header("Owner rules and this session's task"), "",
                "Owner rules in force, from context/OWNER_DECISIONS.md. Each holds until the owner changes or "
                "withdraws it:"]
        head += [f"- {rid}: {text}" for rid, text in rules] or ["- none recorded"]
        tail = ["", "Tasks are recorded only with context/scripts/tasks.py, naming this session as harness "
                f"{self.harness} and session {self.session}; TASKS.json is never edited directly."]
        mine = self.mine(items)
        others = [i for i in items if i.get("state") == "in progress" and i not in mine]
        counts = {s: sum(1 for i in items if i.get("state") == s) for s in task_list.STATES}
        ready = [i for i in task_list.TaskList(self.root).ready(items)]
        for steps in (5, 3, 1, 0):
            body = ["", "This session's task in progress, from context/TASKS.json:"]
            if mine:
                for item in mine:
                    body += self.task_lines(item, steps)
            else:
                body.append("- none. File changes need a task: add one with its origin, or start a ready one.")
            if others:
                body += ["", "Other sessions' tasks in progress:"]
                for item in others:
                    claim = item.get("claim") or {}
                    status = task_list.session_status(self.root, claim.get("harness", ""), claim.get("session", ""),
                                                      item.get("updated"))
                    body.append(f"- [{item['id']}] {item['text']}: {claim.get('harness')} session "
                                f"{claim.get('session')}, {status}; next: {item.get('next')}")
            if ready:
                body.append(f"\nNext ready: [{ready[0]['id']}] {ready[0]['text']}.")
            body.append("Counts: " + ", ".join(f"{k} {v}" for k, v in counts.items()) + ".")
            text = "\n".join(head + body + tail)
            if len(text) <= BUDGET:
                return text, rules
        return text, rules

    def rules_blocks(self):
        """([first block, second block or None], rules): the runtime universal rules in document order, as many as fit
        in the first block's BUDGET, the rest in the second's, which `--part rules2` sends. Rules that fit in neither
        are left out, and the second block's last line counts them and names where to read them."""
        rules = self.universal_rules()
        lines = [f"- {rid}: {text}" for rid, text in rules] or ["- none tagged runtime"]
        heads = ([self.header("Universal rules tagged runtime"), "",
                  "From context/UNIVERSAL.md and the topic documents it routes, each in force:"],
                 [self.header("Universal rules tagged runtime, continued"), "",
                  "The rest of the rules from those documents, each in force:"])
        blocks, rest = [], lines
        for n, head in enumerate(heads):
            budget = BUDGET - (OVERFLOW_ROOM if n else 0)
            taken, size = [], len("\n".join(head))
            for line in rest:
                if size + 1 + len(line) > budget:
                    break
                taken.append(line)
                size += 1 + len(line)
            rest = rest[len(taken):]
            blocks.append("\n".join(head + taken) if taken else None)
        if rest:
            note = (f"- {len(rest)} more rules tagged runtime did not fit in these two blocks; read them in "
                    "context/UNIVERSAL.md and the topic documents it routes.")
            blocks[1] = (blocks[1] or "\n".join(heads[1])) + "\n" + note
        return blocks, rules

    def prompt_line(self, items, notices):
        mine = self.mine(items)
        who = f"{MARKER} {self.harness} session {self.session}"
        if mine:
            item = mine[0]
            line = (f"{who}: task in progress [{item['id']}] {item['text']}. Next: {item.get('next')}. Allowed: "
                    + "; ".join(item.get("allowed", []))[:160] + ". Excluded: "
                    + ("; ".join(item.get("excluded", [])) or "nothing named")[:160] + ".")
        else:
            ready = task_list.TaskList(self.root).ready(items)
            first = f" Ready: [{ready[0]['id']}] {ready[0]['text']}." if ready else ""
            line = f"{who}: no task in progress.{first} File changes need a task, recorded with context/scripts/tasks.py."
        line = line[:LINE_BUDGET]
        return "\n".join([line] + notices)

    def changes(self, state, kind, rules):
        """Notices for rules added, changed or withdrawn since this session last received them."""
        before = (state.get("seen") or {}).get(kind)
        now_map = {rid: digest(text) for rid, text in rules}
        if before is None:
            return [], now_map
        texts = dict(rules)
        notes = []
        for rid, value in now_map.items():
            if rid not in before:
                notes.append(f"{MARKER} New {kind} rule {rid}: {texts[rid]}")
            elif before[rid] != value:
                notes.append(f"{MARKER} Changed {kind} rule {rid}, now: {texts[rid]}")
        for rid in before:
            if rid not in now_map:
                notes.append(f"{MARKER} The {kind} rule {rid} was withdrawn.")
        return notes, now_map

    # ---- paths -----------------------------------------------------------------------------------------------------
    def edited_paths(self):
        tool_input = self.data.get("tool_input") or {}
        cwd = Path(self.data.get("cwd") or self.root)
        found = []
        if self.harness == "claude":
            for key in ("file_path", "notebook_path"):
                if isinstance(tool_input.get(key), str):
                    found.append(tool_input[key])
        else:
            patch = tool_input.get("command") if isinstance(tool_input.get("command"), str) else ""
            found += re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+?)\s*$", patch, re.M)
            found += re.findall(r"^\*\*\* Move to: (.+?)\s*$", patch, re.M)
        paths = []
        for text in found:
            path = Path(text)
            paths.append(Path(os.path.normpath(path if path.is_absolute() else cwd / path)))
        return paths

    def label(self, path: Path):
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            return str(path)

    def tracked(self, path: Path):
        try:
            parts = path.relative_to(self.root).parts
        except ValueError:
            return True
        return not (parts and parts[0] in SKIP_DIRS)

    def same(self, a: str, b: str):
        return os.path.normcase(a) == os.path.normcase(b)

    # ---- events ----------------------------------------------------------------------------------------------------
    def session_start(self, part):
        if part in RULES_PARTS:
            blocks, rules = self.rules_blocks()
            text = blocks[RULES_PARTS.index(part)]
            key = "universal"
        else:
            text, rules = self.state_block()
            key = "owner"

        def change(state):
            # Each rules part records every rule as received: the two blocks together deliver them all.
            if part not in RULES_PARTS:
                state["source"] = self.data.get("source")
                state["ended_at"] = None
                if self.data.get("source") == "compact":
                    state.setdefault("compactions", []).append({"at": stamp(), "delivered": True})
            state.setdefault("seen", {})[key] = {rid: digest(t) for rid, t in rules}
        self.update_state(change)
        if text is None:
            return None
        return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}

    def user_prompt(self):
        prompt = str(self.data.get("prompt") or "")
        items = self.tasks()
        notices = []

        def change(state):
            if not prompt.lstrip().startswith(MARKER):
                state["last_prompt_at"] = stamp()
            for kind, rules in (("owner", self.owner_rules()), ("universal", self.universal_rules())):
                notes, current = self.changes(state, kind, rules)
                notices.extend(notes)
                state.setdefault("seen", {})[kind] = current
            previous = state.get("task")
            mine = self.mine(items)
            if previous and not any(i["id"] == previous for i in mine):
                item = next((i for i in items if i.get("id") == previous), None)
                where = item.get("state") if item else "archived"
                claim = (item or {}).get("claim") or {}
                by = f", now held by {claim.get('harness')} session {claim.get('session')}" if claim else ""
                notices.append(f"{MARKER} Task [{previous}] is no longer this session's: it is {where}{by}.")
            state["task"] = mine[0]["id"] if mine else None
        self.update_state(change)
        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                       "additionalContext": self.prompt_line(items, notices)}}

    def shell_guard(self):
        """Deny a shell command that holds a heredoc: scripts and text go to a file first, then run by path."""
        command = (self.data.get("tool_input") or {}).get("command")
        if not isinstance(command, str) or not HEREDOC.search(command):
            return None
        writer = "the Write tool" if self.harness == "claude" else "apply_patch"
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": f"{MARKER} Heredocs are blocked in this project: write the script or "
                f"text to a file with {writer}, then run it by its path."}}

    def pre_tool(self):
        if self.data.get("tool_name") in SHELL_TOOLS[self.harness]:
            return self.shell_guard()
        if self.data.get("tool_name") not in EDIT_TOOLS[self.harness]:
            return None
        paths = self.edited_paths()
        guarded = {os.path.normcase(str(self.root / "context" / name))
                   for name in (task_list.LIST_FILE, task_list.ARCHIVE_FILE)}
        for path in paths:
            if os.path.normcase(str(path)) in guarded:
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                        "permissionDecisionReason": f"{MARKER} {self.label(path)} is written only by "
                        "context/scripts/tasks.py; send it a JSON call instead of editing the file."}}
        warnings = []
        items = self.tasks()
        for other in self.other_sessions():
            if other.get("status") != "active":
                continue
            for path in paths:
                label = self.label(path)
                hits = [w for w in other.get("writes", []) if self.same(w.get("path", ""), label)]
                held = [i for i in items if (i.get("claim") or {}).get("session") == other.get("session") and
                        any(self.same(f, label) for f in i.get("files", []))]
                if hits or held:
                    when = f"changed it at {short_time(hits[-1]['at'])}" if hits else "lists it in its task"
                    task = f", holding task [{held[0]['id']}] {held[0]['text']}" if held else ""
                    warnings.append(f"{MARKER} {label}: {other.get('harness')} session {other.get('session')} "
                                    f"{when}{task}. That session is active; read the file's current content before "
                                    "editing it.")
        if not warnings:
            return None
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "\n".join(warnings)}}

    def post_tool(self):
        if self.data.get("tool_name") not in EDIT_TOOLS[self.harness]:
            return None
        labels = [self.label(p) for p in self.edited_paths() if self.tracked(p)]
        if not labels:
            return None

        def change(state):
            at = stamp()
            writes = state.setdefault("writes", [])
            writes += [{"at": at, "path": label} for label in labels]
            del writes[:-WRITES_KEPT]
            state["last_write_at"] = at
        self.update_state(change)
        return None

    def stop(self):
        items = self.tasks()
        state = self.read_state()
        last_write = task_list.when(state.get("last_write_at"))
        last_record = self.last_record(items)
        if not last_write or (last_record and last_write <= last_record):
            return None
        floor = last_record or datetime(1970, 1, 1, tzinfo=timezone.utc)
        files = sorted({w["path"] for w in state.get("writes", []) if (task_list.when(w.get("at")) or last_write) > floor})
        shown = ", ".join(files[:5]) + (f" and {len(files) - 5} more" if len(files) > 5 else "")
        if self.data.get("stop_hook_active"):
            self.update_state(lambda s: s.setdefault("stop_misses", []).append({"at": stamp(), "files": files[:20]}))
            return None
        mine = self.mine(items)
        since = f"its last record at {last_record.strftime('%H:%M')}" if last_record else "any record from this session"
        if mine:
            item = mine[0]
            reason = (f"{MARKER} Task [{item['id']}] {item['text']} has file changes after {since}: {shown}. "
                      f"Record a step with context/scripts/tasks.py (action step, with the next action), or block or "
                      f"verify the task, naming harness {self.harness} and session {self.session}. Then finish.")
        else:
            reason = (f"{MARKER} This session changed files after {since} and holds no task in progress: {shown}. "
                      f"Add the task this work belongs to, with the owner's message as origin, start it and record a "
                      f"step with context/scripts/tasks.py, naming harness {self.harness} and session {self.session}. "
                      "Then finish.")

        def change(state):
            state["stop_blocks"] = state.get("stop_blocks", 0) + 1
        self.update_state(change)
        return {"decision": "block", "reason": reason}

    def compact(self, event):
        summary = self.data.get("compact_summary")

        def change(state):
            entry = {"at": stamp(), "event": event, "trigger": self.data.get("trigger")}
            if isinstance(summary, str) and summary:
                folder = self.root / "work" / "hooks" / "compactions"
                folder.mkdir(parents=True, exist_ok=True)
                name = f"{self.harness}_{task_list.safe(self.session)}_{now().strftime('%Y%m%d%H%M%S')}.md"
                (folder / name).write_text(summary, encoding="utf-8", newline="\n")
                entry["summary"] = f"work/hooks/compactions/{name}"
            state.setdefault("compactions", []).append(entry)
        self.update_state(change)
        return None

    def session_end(self):
        self.update_state(lambda s: s.update({"ended_at": stamp(), "end_reason": self.data.get("reason")}))
        return None

    def handle(self, part):
        event = self.data.get("hook_event_name")
        if event == "SessionStart":
            return self.session_start(part)
        if event == "UserPromptSubmit":
            return self.user_prompt()
        if event == "PreToolUse":
            return self.pre_tool()
        if event == "PostToolUse":
            return self.post_tool()
        if event == "Stop":
            return self.stop()
        if event in ("PreCompact", "PostCompact"):
            return self.compact(event)
        if event == "SessionEnd":
            return self.session_end()
        return None


def log_run(root: Path, record: dict):
    path = root / "work" / "hooks" / "runs.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with task_list.locked(path.with_name("runs.log.lock"), wait=3.0, stale=10.0):
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_hook(root: Path, harness: str, part, raw: str):
    """Handle one event; returns (output object or None, exit code)."""
    started = time.monotonic()
    data = {}
    result, code, output = "ok", 0, None
    try:
        data = json.loads(raw or "{}")
        output = Hooks(root, harness, data).handle(part)
        if output:
            result = "block" if output.get("decision") == "block" else (
                "deny" if (output.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny" else "sent")
    except Exception as error:  # a hook never takes the session down; the failure is logged and, where useful, said
        result = f"error: {type(error).__name__}: {error}"
        event = data.get("hook_event_name") if isinstance(data, dict) else None
        if event == "PreToolUse":
            code = 1
        elif event == "SessionStart":
            output = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext":
                      f"{MARKER} The records could not be read ({type(error).__name__}). Open "
                      "context/OWNER_DECISIONS.md and context/TASKS.json directly."}}
    with contextlib.suppress(Exception):
        log_run(root, {"at": stamp(), "harness": harness, "event": (data or {}).get("hook_event_name"),
                       "session": (data or {}).get("session_id"), "part": part, "result": result,
                       "ms": round((time.monotonic() - started) * 1000)})
    return output, code


def self_test(work: Path) -> int:
    import subprocess
    if work.exists() and any(work.iterdir()):
        print(json.dumps({"ok": False, "error": "work_not_empty"}))
        return 1
    root = work / "project"
    (root / "context").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "docs" / "a.md").write_text("a\n", encoding="utf-8")
    (root / "context" / "OWNER_DECISIONS.md").write_text(
        "# Owner decisions\n\n<!--\n- Rule statement.\n  ```yaml\n  id: 000000000000\n  ```\n-->\n\n## Subject\n\n"
        "- Run no Git command.\n  ```yaml\n  id: aaaaaaaaaaaa\n  tags: [runtime]\n  ```\n"
        "- Prefer short answers.\n  ```yaml\n  id: bbbbbbbbbbbb\n  strength: SHOULD\n  tags: [runtime]\n  ```\n",
        encoding="utf-8")
    (root / "context" / "UNIVERSAL.md").write_text(
        '# Universal\n\n## Entries\n\n- <!-- {"id": "cccccccccccc", "tags": ["runtime"]} --> Use LF.\n'
        '- <!-- {"id": "dddddddddddd", "tags": ["design"]} --> Design only.\n\n## Topics\n\n'
        '- [scope](UNIVERSAL_scope.md): Open before any scope work.\n'
        '- [git](UNIVERSAL_git.md): Open before any git work.\n', encoding="utf-8")
    (root / "context" / "UNIVERSAL_scope.md").write_text(
        '# Universal rules: scope\n\n## Entries\n\n- <!-- {"id": "efefefefefef", "tags": ["runtime"]} --> '
        'State the scope.\n', encoding="utf-8")
    (root / "context" / "UNIVERSAL_git.md").write_text(
        '# Universal rules: git\n\n## Entries\n\n- <!-- {"id": "abababababab", "type": "prohibition", '
        '"tags": ["runtime"]} --> Push nothing.\n', encoding="utf-8")
    (root / "context" / "UNIVERSAL_stale.md").write_text(
        '# Universal rules: stale\n\n## Entries\n\n- <!-- {"id": "fefefefefefe", "tags": ["runtime"]} --> '
        'Routed from nowhere.\n', encoding="utf-8")
    (root / "context" / "UNIVERSAL notes.md").write_text(
        '- <!-- {"id": "cdcdcdcdcdcd", "tags": ["runtime"]} --> Not a universal document.\n', encoding="utf-8")
    log = work / "session.jsonl"
    log.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "rename the list please"}})
                   + "\n", encoding="utf-8")
    tl = task_list.TaskList(root)
    origin = {"log": str(log), "line": 1, "words": "rename the list"}
    base = {"allowed": ["edit docs"], "excluded": ["Git"], "check": None, "depends_on": [], "links": []}
    t1 = tl.run({"action": "add", "text": "Task one", "origin": origin, "target": "docs/a.md", **base})["id"]
    t2 = tl.run({"action": "add", "text": "Task two", "origin": {"parent": t1}, "target": "docs/b.md", **base})["id"]
    results = []

    def hook(harness, event, session, part=None, **fields):
        data = {"hook_event_name": event, "session_id": session, "cwd": str(root), **fields}
        output, code = run_hook(root, harness, part, json.dumps(data))
        return output or {}, code

    def expect(name, passed, detail=None):
        results.append({"case": name, "passed": bool(passed), "detail": detail})

    def ctx(output):
        return (output.get("hookSpecificOutput") or {}).get("additionalContext", "")

    out, _ = hook("claude", "SessionStart", "A", "state", source="startup")
    expect("start_block_has_rules", "aaaaaaaaaaaa: Run no Git command." in ctx(out) and "(SHOULD) Prefer" in ctx(out),
           ctx(out)[:300])
    expect("start_block_skips_format_comment", "000000000000" not in ctx(out))
    expect("start_block_names_session", "claude session A" in ctx(out))
    out, _ = hook("claude", "SessionStart", "A", "rules", source="startup")
    expect("rules_block_runtime_only", "cccccccccccc: Use LF." in ctx(out) and "dddddddddddd" not in ctx(out))
    expect("rules_block_reads_topic_documents", "abababababab: Push nothing." in ctx(out) and "cdcdcdcdcdcd" not in ctx(out)
           and ctx(out).index("cccccccccccc") < ctx(out).index("abababababab"), ctx(out)[-300:])
    expect("rules_block_follows_route_order", "efefefefefef: State the scope." in ctx(out)
           and ctx(out).index("cccccccccccc") < ctx(out).index("efefefefefef") < ctx(out).index("abababababab"),
           ctx(out)[-300:])
    expect("rules_block_skips_unrouted_documents", "fefefefefefe" not in ctx(out), ctx(out)[-300:])
    out, _ = hook("claude", "SessionStart", "A", "rules2", source="startup")
    expect("rules2_silent_when_one_block_holds_all", out == {}, out)
    big = work / "big"
    (big / "context").mkdir(parents=True)
    ids = [f"{n:012x}" for n in range(1, 151)]
    filler = "Keep this rule in force for the split test " + "x" * 100
    (big / "context" / "UNIVERSAL.md").write_text("# Universal\n\n## Entries\n\n" + "".join(
        f'- <!-- {{"id": "{rid}", "tags": ["runtime"]}} --> {filler} {n}.\n' for n, rid in enumerate(ids)),
        encoding="utf-8")
    blocks = []
    for part in RULES_PARTS:
        data = {"hook_event_name": "SessionStart", "session_id": "C", "cwd": str(big), "source": "startup"}
        output, _ = run_hook(big, "claude", part, json.dumps(data))
        blocks.append(ctx(output or {}))
    first = [rid for rid in ids if f"- {rid}:" in blocks[0]]
    second = [rid for rid in ids if f"- {rid}:" in blocks[1]]
    left = len(ids) - len(first) - len(second)
    expect("rules_split_into_two_blocks", first and second and first + second == ids[:len(first) + len(second)]
           and max(map(len, blocks)) <= BUDGET, [len(first), len(second), [len(block) for block in blocks]])
    expect("rules_overflow_counted", left > 0 and f"- {left} more rules tagged runtime did not fit" in blocks[1], left)
    seen = json.loads(task_list.state_file(big, "claude", "C").read_text(encoding="utf-8"))["seen"]["universal"]
    expect("rules_parts_record_every_rule", sorted(seen) == sorted(ids), len(seen))
    hook("codex", "SessionStart", "B", "state", source="startup")
    tl.run({"action": "start", "id": t1, "harness": "claude", "session": "A", "next": "edit a", "checkpoint": None,
            "switch": None})
    tl.run({"action": "start", "id": t2, "harness": "codex", "session": "B", "next": "edit b", "checkpoint": None,
            "switch": None})
    out, _ = hook("claude", "UserPromptSubmit", "A", prompt="go on")
    expect("prompt_line_names_own_task", f"[{t1}] Task one" in ctx(out) and "Task two" not in ctx(out), ctx(out))
    out, _ = hook("codex", "UserPromptSubmit", "B", prompt="go on")
    expect("other_session_sees_its_own_task", f"[{t2}] Task two" in ctx(out), ctx(out))
    out, _ = hook("codex", "SessionStart", "B", "state", source="compact")
    expect("compact_block_lists_other_session", f"[{t1}] Task one: claude session A, active" in ctx(out), ctx(out))
    out, _ = hook("claude", "PreToolUse", "A", tool_name="Edit",
                  tool_input={"file_path": str(root / "context" / "TASKS.json")})
    expect("guard_denies_tasks_edit", (out.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny")
    patch = "*** Begin Patch\n*** Update File: context/TASKS.json\n@@\n-x\n+y\n*** End Patch\n"
    out, _ = hook("codex", "PreToolUse", "B", tool_name="apply_patch", tool_input={"command": patch})
    expect("guard_denies_codex_patch", (out.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny")

    def denied(output):
        return (output.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"
    heredocs = [("claude", "Bash", "python - <<'EOF'\nprint(1)\nEOF"), ("claude", "Bash", 'cat << "END" > a.txt\nx\nEND'),
                ("claude", "Bash", "cat <<-TAB\n\tx\nTAB"), ("claude", "Bash", "cat <<\\EOF\nx\nEOF"),
                ("claude", "PowerShell", 'bash -c "cat <<EOF\nx\nEOF"'), ("codex", "Bash", "cat <<EOF > b.py\nx\nEOF")]
    outs = [hook(h, "PreToolUse", "A" if h == "claude" else "B", tool_name=t, tool_input={"command": c})[0]
            for h, t, c in heredocs]
    expect("heredocs_denied", all(denied(o) for o in outs), [c for (_, _, c), o in zip(heredocs, outs) if not denied(o)])
    plain = ['grep -c x <<< "$text"', "echo $((1<<2))", "ls -la", 'echo "a" > b.txt']
    outs = [hook("claude", "PreToolUse", "A", tool_name="Bash", tool_input={"command": c})[0] for c in plain]
    expect("other_commands_allowed", not any(denied(o) for o in outs), [c for c, o in zip(plain, outs) if denied(o)])
    out, _ = hook("claude", "PreToolUse", "A", tool_name="Read", tool_input={"command": "cat <<EOF"})
    expect("heredoc_guard_only_for_shell_tools", not denied(out))
    hook("claude", "PostToolUse", "A", tool_name="Write", tool_input={"file_path": str(root / "docs" / "a.md")})
    hook("claude", "PostToolUse", "A", tool_name="Write", tool_input={"file_path": str(root / "work" / "x.md")})
    state = json.loads(task_list.state_file(root, "claude", "A").read_text(encoding="utf-8"))
    expect("post_tool_records_tracked_only", [w["path"] for w in state["writes"]] == ["docs/a.md"], state["writes"])
    patch = "*** Begin Patch\n*** Update File: docs/a.md\n@@\n-a\n+b\n*** End Patch\n"
    out, _ = hook("codex", "PreToolUse", "B", tool_name="apply_patch", tool_input={"command": patch})
    expect("warns_about_other_sessions_file", "claude session A changed it" in ctx(out), ctx(out))
    out, _ = hook("claude", "Stop", "A", stop_hook_active=False)
    expect("stop_blocks_after_unrecorded_write", out.get("decision") == "block" and t1 in out.get("reason", ""),
           out.get("reason"))
    out, _ = hook("codex", "Stop", "B", stop_hook_active=False)
    expect("other_session_not_blocked", out == {}, out)
    out, _ = hook("claude", "Stop", "A", stop_hook_active=True)
    expect("stop_lets_go_when_already_continued", out == {}, out)
    time.sleep(1.1)
    tl.run({"action": "step", "id": t1, "harness": "claude", "session": "A", "text": "edited a", "next": "verify",
            "files": ["docs/a.md"], "pending": None, "questions": None})
    out, _ = hook("claude", "Stop", "A", stop_hook_active=False)
    expect("stop_allows_after_step", out == {}, out)
    before = json.loads(task_list.state_file(root, "codex", "B").read_text(encoding="utf-8")).get("last_prompt_at")
    time.sleep(0.01)
    hook("codex", "UserPromptSubmit", "B", prompt=MARKER + " Task has changes")
    after = json.loads(task_list.state_file(root, "codex", "B").read_text(encoding="utf-8")).get("last_prompt_at")
    expect("hook_prompt_not_counted_as_owner", before is not None and before == after, [before, after])
    hook("claude", "PostToolUse", "C", tool_name="Write", tool_input={"file_path": str(root / "docs" / "c.md")})
    out, _ = hook("claude", "Stop", "C", stop_hook_active=False)
    expect("stop_blocks_write_without_task", out.get("decision") == "block" and "holds no task" in out.get("reason", ""))
    with (root / "context" / "OWNER_DECISIONS.md").open("a", encoding="utf-8") as handle:
        handle.write("- Ask in chat.\n  ```yaml\n  id: eeeeeeeeeeee\n  tags: [runtime]\n  ```\n")
    out, _ = hook("codex", "UserPromptSubmit", "B", prompt="next")
    expect("prompt_announces_new_owner_rule", "New owner rule eeeeeeeeeeee: Ask in chat." in ctx(out), ctx(out))
    hook("claude", "PostCompact", "A", trigger="auto", compact_summary="Summary text")
    expect("post_compact_saves_summary", any((root / "work" / "hooks" / "compactions").glob("claude_A_*.md")))
    hook("claude", "SessionEnd", "A", reason="exit")
    out, _ = hook("codex", "SessionStart", "B", "state", source="resume")
    expect("ended_session_shown", "claude session A, ended" in ctx(out), ctx(out))
    out, _ = hook("codex", "SessionStart", "B", "state", source="resume")
    out, code = run_hook(root, "claude", None, "{not json")
    expect("bad_input_is_logged_not_raised", code == 0)
    # Parallel runs of one session: thirty PostToolUse processes at once must all be recorded.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    script = Path(__file__).resolve()
    procs = []
    for n in range(30):
        data = {"hook_event_name": "PostToolUse", "session_id": "P", "cwd": str(root), "tool_name": "Write",
                "tool_input": {"file_path": str(root / "docs" / f"p{n}.md")}}
        proc = subprocess.Popen([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--harness", "claude",
                                 "--project-root", str(root)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, creationflags=flags)
        proc.stdin.write(json.dumps(data).encode())
        proc.stdin.close()
        procs.append(proc)
    codes = [p.wait(60) for p in procs]
    for p in procs:
        p.stdout.close()
        p.stderr.close()
    st = json.loads(task_list.state_file(root, "claude", "P").read_text(encoding="utf-8"))
    errors = [json.loads(l)["result"] for l in (root / "work" / "hooks" / "runs.log").read_text(encoding="utf-8")
              .splitlines() if json.loads(l).get("session") == "P" and json.loads(l)["result"] != "ok"]
    expect("parallel_runs_all_recorded", codes == [0] * 30 and len(st["writes"]) == 30 and not errors,
           {"codes": codes, "writes": len(st["writes"]), "errors": errors[:3]})
    lines = (root / "work" / "hooks" / "runs.log").read_text(encoding="utf-8").splitlines()
    expect("runs_log_lines_whole", all(json.loads(l) for l in lines), len(lines))
    failed = [r for r in results if not r["passed"]]
    print(json.dumps({"ok": not failed, "cases": len(results), "failed": failed}, indent=1, ensure_ascii=False))
    return 0 if not failed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--harness", choices=task_list.HARNESSES)
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--part", choices=("state",) + RULES_PARTS)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    if args.self_test:
        if not args.work:
            parser.error("--self-test needs --work")
        return self_test(args.work.resolve())
    if not args.harness or not args.project_root:
        parser.error("--harness and --project-root are required")
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    output, code = run_hook(args.project_root.resolve(), args.harness, args.part, raw)
    if output:
        sys.stdout.write(json.dumps(output, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
