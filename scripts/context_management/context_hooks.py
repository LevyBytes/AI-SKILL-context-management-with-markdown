#!/usr/bin/env python3
"""Answer Claude Code and Codex hook events from the project's records.

Usage (each harness's hook file runs it for every event, with the event's JSON on stdin):
  python context_hooks.py --harness claude|codex --project-root <root> [--part state|rules|rules2]
                          [--allow-git-changes]
  python context_hooks.py --self-test --work <empty folder>

Every run is a separate process that one harness starts for one event of one session. It reads the records
(context/OWNER_DECISIONS.md, context/UNIVERSAL.md, context/TASKS.json) and writes only its own files under
work/hooks/: the session's state, work/hooks/state/<harness>_<session id>.json, a line in work/hooks/runs.log, and
for Claude Code's PostCompact the compaction summary. It never writes a record, starts no child process, uses no
network and runs no Git. The text it sends is copied from record fields; no model wrote it.

Events:
  SessionStart      records the session; --part state sends this session's task and the owner rules, with the
                    task's constraints and the rules kept whole, --part state2 what did not fit in that block,
                    --part rules the safety rules first, then the other universal rules tagged runtime that fit in
                    one block, and --part rules2 the rest. No block passes its budget, and a block names what it
                    left out
  UserPromptSubmit  records the turn's start; sends the safety rules, one line about this session's task and any
                    record changes
  PreToolUse        denies a shell command that holds a heredoc, a Git or gh command that could change something,
                    unless --allow-git-changes is given, and a direct edit of TASKS.json; warns when the file
                    was changed by another active session; sends the debrief, gotcha and blocker entries that name
                    the file a call reads or edits, once per session and again after a compaction
  PostToolUse       records the files an edit tool changed, outside work/ and the research store RESEARCH names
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
import git_guard  # noqa: E402  which Git and gh commands only read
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
NOTE_ROOM = 500        # characters the first state block keeps free for its line on what fit in neither state block
STEPS_SENT = 5         # a task's newest steps sent in the state blocks; the rest are read with tasks.py show
SENT_KEPT = 60         # the records of blocks sent that a session's state keeps
RULES_PARTS = ("rules", "rules2")   # the SessionStart parts that send the first and second universal rules blocks
STATE_PARTS = ("state", "state2")   # the SessionStart parts that send the first and second state blocks
CHECKPOINT_NOTE = "<!-- Written only by context/scripts/checkpoint.py"   # the note checkpoint.py's create writes
CHECKPOINT_PART = "checkpoint"       # the SessionStart part that sends the checkpoint this session's task names
# After a compaction the first call that is not a read is refused once, with the state as the reason. A read cannot
# change anything, so reads pass; a shell command can, and cannot be told from a read, so Codex, which reads through
# its shell, has no read tools here. ToolSearch only loads tool descriptions; holding it would spend the hold on a
# call that acts on nothing.
READ_TOOLS = {"claude": {"Read", "Grep", "Glob", "LS", "NotebookRead", "ToolSearch"}, "codex": set()}
# The harnesses the held call is switched on for. Codex stays off until its hooks are shown to fire and a refusal's
# reason is shown to reach its model.
GATE_HARNESSES = {"claude"}
GATE_BUDGET = 14400      # characters for a held call's reason: 14,473 were measured to reach the model whole
GATE_ALSO_HELD = 14      # other calls refused once each while a hold is open, before it gives up holding
TRANSCRIPT_TAIL = 1 << 20  # bytes read from the end of the transcript to find the message a held call came in
REMIND_CALLS = 60        # tool calls since the last delivery before the task's constraints are sent again. Every prompt and held call restarts the count; replayed on real sessions, 60 gives a median of two a window
REMIND_BUDGET = BUDGET   # characters for that reminder: the constraints are sent whole when a block can hold them
# The universal rules with this topic outrank every other rule. They are sent first at session start and again with
# every prompt, whatever their tags, each whole, as many as a block holds; the rest are counted and named.
SAFETY_TOPIC = "safety"
SAFETY_HEADING = "Safety rules, which outrank every other rule:"
WRITES_KEPT = 50
GIT_BLOCKS = 3   # the version of the Git blocks: raise it here and in check_hooks.py, git_guard.py and tasks.py together, see check_hooks.py
SKIP_DIRS = ("work",)   # the project's task folders and evidence, which need no task record
UNIVERSAL_NAME = re.compile(r"UNIVERSAL(?:_[a-z0-9]+)*\.md")   # the main document and its topic breakouts
EDIT_TOOLS = {"claude": {"Edit", "Write", "MultiEdit", "NotebookEdit"}, "codex": {"apply_patch"}}
SHELL_TOOLS = {"claude": {"Bash", "PowerShell"}, "codex": {"Bash"}}   # Codex names its shell and exec_command Bash
# The tools whose command the Git guard reads, and the shells it reads it as. Codex names every shell Bash, so its
# commands are read both ways.
GIT_SHELLS = {"claude": {"Bash": ("sh",), "Monitor": ("sh",), "PowerShell": ("ps",)}, "codex": {"Bash": ("sh", "ps")}}
# Debrief delivery: the tools whose file a record can name. Codex reads files through its shell, which names no file
# the hook can rely on, so in Codex entries arrive with apply_patch only.
DELIVER_TOOLS = {"claude": {"Read", "NotebookRead"} | EDIT_TOOLS["claude"], "codex": EDIT_TOOLS["codex"]}
DELIVER_BUDGET = 3000    # characters sent with one call; entries left out are sent at the file's next read or edit
# check_hooks.py gives Codex's PreToolUse handler an additionalContextLimit of 1,000 tokens; at most one token per UTF-8
# byte, so a Codex tool call carries at most 1,000 bytes of everything the hook adds.
CODEX_CALL_LIMIT = 1000
TOO_LONG_NAMED = 4       # entries too long for the call named in one closing line; the rest wait for a later call
TOO_LONG_ROOM = 120      # room kept for that line: four ids of 12 characters and its words
MIN_ROOM = 400          # characters a delivery or reminder needs left in the call's block to be sent with it
FRESHNESS_NAME = 120      # characters of a name the freshness line shows; the command it names lists it whole
DELIVERED_KEPT = 500     # entry ids a session's state keeps as sent
# The records sent with a file: Document Type, the label each line starts with, and the statuses that are sent.
DELIVERED_RECORDS = {"debrief": ("debrief", {"current"}), "gotcha": ("gotcha", {"open", "solved", "deferred"}),
                     "blockers": ("blocker", {"open", "deferred"})}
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


def resolved_key(path):
    """A path's resolved form for comparison, or None when it cannot be resolved, as with a NUL in a hand edit."""
    try:
        return os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError):
        return None


class Hooks:
    def __init__(self, root: Path, harness: str, data: dict, git_changes: bool = False):
        self.root, self.harness, self.data = root, harness, data
        self.git_changes = git_changes   # the project lets agents run Git commands that change something
        self.session = str(data.get("session_id") or "unknown")
        self.state_path = task_list.state_file(root, harness, self.session)
        self.lock = self.state_path.with_name(self.state_path.name + ".lock")

    # ---- the session's own state -------------------------------------------------------------------------------
    def update_state(self, change):
        with task_list.locked(self.lock, wait=5.0):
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

    def universal_rules(self, safety=False):
        """[(id, text)] for each runtime rule in UNIVERSAL.md and, depth first in route order, the topic documents
        its `## Topics` sections route, UNIVERSAL_<topic>[_<subtopic>...].md, so the rules keep the order the
        documents give them. A topic document no route reaches is not read. With safety, the rules whose topic is
        SAFETY_TOPIC instead, whatever their tags."""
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
                if (meta.get("topic") == SAFETY_TOPIC) if safety else ("runtime" in meta.get("tags", [])):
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

    def constraint_lines(self, item):
        """A task's lines that are never cut: what it is, the approval behind it, what that allows and leaves out,
        its check, its next action and its checkpoint."""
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
        lines.append(f"  Next: {item.get('next') or 'not recorded'}")
        if item.get("checkpoint"):
            lines.append(f"  Checkpoint: {item['checkpoint']}")
        return lines

    def state_sections(self, items, rules):
        """[(name, heading, lines, kept whole)] in the order the state blocks send them. The task's constraints and
        the owner's rules are kept whole: a line of theirs is never shortened or dropped while either block has room.
        The other sections are detail that tasks.py show also gives, sent while room is left."""
        mine = self.mine(items)
        others = [i for i in items if i.get("state") == "in progress" and i not in mine]
        task = []
        for item in mine:
            task += self.constraint_lines(item)
        sections = [
            ("task", "This session's task in progress, from context/TASKS.json:",
             task or ["- none. File changes need a task: add one with its origin, or start a ready one."], True),
            ("owner rules", "Owner rules in force, from context/OWNER_DECISIONS.md. Each holds until the owner "
             "changes or withdraws it:", [f"- {rid}: {text}" for rid, text in rules] or ["- none recorded"], True)]
        def more(item, field):
            """What the task's overflow file holds of a list the record keeps only the first entries of."""
            count = (item.get("archived") or {}).get(field, 0)
            where = f"context/{task_list.OVERFLOW_DIR}/{task_list.safe(item['id'])}.jsonl"
            return f", and {count} more in {where}" if count else ""

        for item in mine:
            steps = item.get("progress", [])
            total = len(steps) + (item.get("archived") or {}).get("progress", 0)
            sections += [
                ("open questions", f"The task's open questions{more(item, 'questions')}:",
                 [f"- {q}" for q in item.get("questions", [])], False),
                ("steps", f"The task's newest steps, of {total}:",
                 [f"- {short_time(s.get('at'))}: {s.get('text')}" for s in steps[-STEPS_SENT:]], False),
                ("pending items", f"The task's pending items{more(item, 'pending')}:",
                 [f"- {p}" for p in item.get("pending", [])], False)]
        lines = []
        for item in others:
            claim = item.get("claim") or {}
            status = task_list.session_status(self.root, claim.get("harness", ""), claim.get("session", ""),
                                              item.get("updated"))
            lines.append(f"- [{item['id']}] {item['text']}: {claim.get('harness')} session {claim.get('session')}, "
                         f"{status}; next: {item.get('next')}")
        sections.append(("other sessions' tasks", "Other sessions' tasks in progress:", lines, False))
        for item in mine:
            files = item.get("files", [])
            rest = len(files) - task_list.FILES_SHOWN
            # A record trimmed before tasks.py kept every file still counts its files in the overflow file.
            beyond = f", and {rest} more in context/{task_list.LIST_FILE}" if rest > 0 else more(item, "files")
            sections.append(("files", f"The task's files{beyond}:",
                             [f"- {f}" for f in files[:task_list.FILES_SHOWN]], False))
        return [s for s in sections if s[2]], mine

    def state_blocks(self):
        """([first block, second block or None], rules, what was left out): the task's constraints, then the owner's
        rules, then the task's detail, filled into the first block and continued in the second, which `--part state2`
        sends. No block passes BUDGET. Lines that fit in neither are counted by section in `left`, and the first
        block's second line names them and where to read them, so a cut is never silent."""
        items = self.tasks()
        rules = self.owner_rules()
        sections, mine = self.state_sections(items, rules)
        counts = {s: sum(1 for i in items if i.get("state") == s) for s in task_list.STATES}
        ready = task_list.TaskList(self.root).ready(items)
        tail = [""]
        if ready:
            tail.append(f"Next ready: [{ready[0]['id']}] {ready[0]['text']}.")
        stale = self.freshness_line()
        if stale:
            tail.append(stale)
        tail += ["Counts: " + ", ".join(f"{k} {v}" for k, v in counts.items()) + ".",
                 "Tasks are recorded only with context/scripts/tasks.py, naming this session as harness "
                 f"{self.harness} and session {self.session}; TASKS.json is never edited directly."]
        blocks = [[self.header("This session's task and the owner rules")],
                  [self.header("This session's task and the owner rules, continued")]]
        sizes = [len(blocks[0][0]) + len("\n".join(tail)) + 1 + NOTE_ROOM, len(blocks[1][0])]
        left, at = {}, 0
        for name, heading, lines, _whole in sections:
            sent, opened = 0, None
            while sent < len(lines):
                title = heading if not sent else heading[:-1] + ", continued:"
                need = len(lines[sent]) + 1 + (0 if opened == at else len(title) + 2)
                if sizes[at] + need <= BUDGET:
                    if opened != at:
                        blocks[at] += ["", title]
                        opened = at
                    blocks[at].append(lines[sent])
                    sizes[at] += need
                    sent += 1
                elif at == 0:
                    at = 1
                else:
                    break
            if sent < len(lines):
                left[name] = len(lines) - sent
        if left:
            whole = {name for name, _, _, kept in sections if kept}
            def counted(name, count):
                """`3 pending items`, `1 pending item`, `2 task lines`: the kind in the singular for one."""
                name = "task lines" if name == "task" else name
                return f"{count} {name[:-1] if count == 1 else name}"
            parts = [counted(name, count) for name, count in left.items()]
            where = []
            if "owner rules" in left:
                where.append("read context/OWNER_DECISIONS.md")
            if any(name != "owner rules" for name in left):
                show = f'{{"action": "show", "id": "{mine[0]["id"]}"}}' if mine else '{"action": "list"}'
                where.append(f"send context/scripts/tasks.py the call {show}")
            if whole & set(left):
                # Constraints or owner rules are missing: the line says so first and what to read before acting.
                note = (f"{MARKER} NOT COMPLETE: " + ", ".join(parts) + " fit in neither of these two blocks. Before "
                        "acting, " + " and ".join(where) + ". The task's constraints and the owner rules are in force "
                        "whether sent or not.")
            else:
                note = (f"{MARKER} Not sent, because these two blocks were full: " + ", ".join(parts)
                        + ". For them, " + " and ".join(where) + ".")
            blocks[0].insert(1, note[:NOTE_ROOM])
        blocks[0] += tail
        texts = ["\n".join(blocks[0]), "\n".join(blocks[1]) if len(blocks[1]) > 1 else None]
        return texts, rules, left

    def freshness_line(self):
        """One line when the instruction files name file paths, functions or commands that no longer exist, or hold
        an expanded repository agent file whose source changed, from the sibling freshness.py; None when nothing is
        stale or the check cannot run, so the state block never fails."""
        try:
            import freshness  # noqa: PLC0415  the sibling script; loaded only at session start
            report = freshness.check(self.root)
        except Exception:  # noqa: BLE001  a failed check must not stop the state block
            return None
        stale, copies = report["stale"], report.get("expansions", [])
        if not stale and not copies:
            return None
        script = Path(freshness.__file__).resolve()
        with contextlib.suppress(ValueError):
            script = script.relative_to(self.root.resolve())
        def clip(text):
            text = str(text)
            return text if len(text) <= FRESHNESS_NAME else text[:FRESHNESS_NAME - 3] + "..."

        parts = []
        if stale:
            first = stale[0]
            parts.append(f"{len(stale)} name{'s' if len(stale) > 1 else ''} in the instruction files no longer "
                         f"exist{'s' if len(stale) == 1 else ''}, the first {clip(first['name'])} at "
                         f"{clip(first['file'])}:{first['line']}")
        if copies:
            names = sorted({str(item["name"]) for item in copies})
            shown = [clip(name) for name in names[:3]] + ([f"{len(names) - 3} more"] if len(names) > 3 else [])
            parts.append(f"the expanded {', '.join(shown)} rules {'are' if len(names) > 1 else 'is'} out of date "
                         "with the source")
        return (f"Freshness: {'; '.join(parts)}. Fix or remove each name and refresh each expanded copy; "
                f"{script.as_posix()} --project-root . lists them.")

    def checkpoint_block(self, items=None):
        """The checkpoint this session's task names, whole when it is within its budget, so recovery after a
        compaction does not wait for the agent to open the file. None when the task names no checkpoint. items is the
        task list as the caller read it, so one text never mixes two reads of the list. A checkpoint that is also
        another task's in progress, through a link made since the tasks started, is not sent."""
        if items is None:
            items = self.tasks()
        mine = self.mine(items)
        name = mine[0].get("checkpoint") if mine else None
        if not name:
            return None
        head = self.header(f"This session's checkpoint, {name}")
        shared = [i for i in items if i not in mine and i.get("state") == "in progress" and i.get("checkpoint")
                  and task_list.same_file(self.root / i["checkpoint"], self.root / name)]
        if shared:
            claim = shared[0].get("claim") or {}
            return (f"{head}\n\n{MARKER} {name} is the same file as {shared[0]['checkpoint']}, the checkpoint of task "
                    f"[{shared[0]['id']}], which {claim.get('harness')} session {claim.get('session')} holds, so it "
                    "is not sent and neither session can change it. Give one of the two tasks a checkpoint of its own.")
        path = (self.root / name).resolve()
        try:
            if self.root.resolve() not in path.parents:
                raise OSError("outside the project")
            body = path.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):   # ValueError: bytes that are not UTF-8
            return f"{head}\n\n{MARKER} The task names this checkpoint, and it cannot be read."
        front = body.split("\n---", 1)[0] if body.startswith("---") else ""
        if CHECKPOINT_NOTE not in body and not re.search(r'^Document Type: "checkpoint"$', front, re.M):
            # Only a checkpoint is sent unasked: one checkpoint.py keeps, or one whose frontmatter names it a checkpoint.
            return (f"{head}\n\n{MARKER} The task names {name}, which is not a checkpoint: it has neither "
                    "checkpoint.py's note nor frontmatter with Document Type \"checkpoint\", so it is not sent. "
                    "Open it yourself only if it is this task's checkpoint.")
        room = BUDGET - len(head) - 2 - NOTE_ROOM
        if len(body) <= room:
            return f"{head}\n\n{body}"
        kept, size = [], 0
        for line in body.split("\n"):
            if size + len(line) + 1 > room:
                break
            kept.append(line)
            size += len(line) + 1
        note = (f"{MARKER} Cut here: the file holds {len(body)} characters, more than one block carries. Read the "
                "rest in the file. A checkpoint kept with context/scripts/checkpoint.py stays within its budget.")
        return head + "\n\n" + "\n".join(kept) + "\n" + note[:NOTE_ROOM]

    def rules_blocks(self):
        """([first block, second block or None], rules): the safety rules first, each whole, then the other runtime
        universal rules in document order, as many as fit in the first block's BUDGET, the rest in the second's, which
        `--part rules2` sends. Rules that fit in neither are left out, and the second block's last line counts them
        and names where to read them."""
        rules = self.universal_rules()
        safety = self.universal_rules(safety=True)
        sent_first = {rid for rid, _ in safety}
        safety_lines = [f"- {rid}: {text}" for rid, text in safety]
        lines = [f"- {rid}: {text}" for rid, text in rules if rid not in sent_first] or ["- none tagged runtime"]
        top = [self.header("Universal rules tagged runtime"), ""]
        intro = "From context/UNIVERSAL.md and the topic documents it routes, each in force:"
        if safety:
            # The safety rules come first and take both blocks before any other rule, as many as fit.
            lines = [SAFETY_HEADING, *safety_lines, "",
                     "The other rules from context/UNIVERSAL.md and the topic documents it routes, each in force:",
                     *lines]
            intro = None
        heads = (top + ([intro] if intro else []),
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
        rest = [line for line in rest if line.startswith("- ") and line != "- none tagged runtime"]
        if rest:
            unsent = sum(line in safety_lines for line in rest)
            note = (f"- {len(rest)} more rules tagged runtime did not fit in these two blocks; read them in "
                    "context/UNIVERSAL.md and the topic documents it routes.")
            if unsent:
                note = (f"- NOT COMPLETE: {unsent} safety rules and {len(rest) - unsent} other rules did not fit in "
                        "these two blocks. Before acting, read the safety rules in context/UNIVERSAL.md and the topic "
                        "documents it routes.")
            blocks[1] = (blocks[1] or "\n".join(heads[1])) + "\n" + note
        return blocks, safety + [(rid, text) for rid, text in rules if rid not in sent_first]

    def received_rules(self):
        """The universal rules a session receives, and is told about when they change: the safety rules whatever their
        tags, then the other rules tagged runtime, each once."""
        safety = self.universal_rules(safety=True)
        first = {rid for rid, _ in safety}
        return safety + [(rid, text) for rid, text in self.universal_rules() if rid not in first]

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
        safety = [f"- {rid}: {text}" for rid, text in self.universal_rules(safety=True)]
        first = [f"{MARKER} {SAFETY_HEADING}"] if safety else []
        # The safety rules first, as many as fit in one block with the task line; the rest are counted and named.
        # OVERFLOW_ROOM holds the safety rules' closing line; the notices' closing line has its own room set aside
        # first, so the two together never pass BUDGET.
        more = f"{MARKER} More rules changed than fit here; read context/UNIVERSAL.md and context/OWNER_DECISIONS.md."
        room = (BUDGET - OVERFLOW_ROOM - len(line) - 1 - len(first[0] if first else "")
                - (len(more) + 1 if notices else 0))
        for n, rule in enumerate(safety):
            if len(rule) + 1 > room:
                first.append(f"- NOT COMPLETE: {len(safety) - n} more safety rules did not fit. Before acting, read "
                             "them in context/UNIVERSAL.md and the topic documents it routes.")
                break
            first.append(rule)
            room -= len(rule) + 1
        tail = [line]
        for n, notice in enumerate(notices):   # rule change notices take what room is left
            last = n == len(notices) - 1
            if len(notice) + 1 > room + (len(more) + 1 if last else 0):   # the last one may use the set-aside room
                tail.append(more)
                break
            tail.append(notice)
            room -= len(notice) + 1
        return "\n".join(first + tail)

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

    def inside(self, path: Path):
        """A path as seen from the project's root, also when a link outside the project leads into it, or None."""
        for base, edited in ((self.root, path), (Path(os.path.realpath(self.root)), Path(os.path.realpath(path)))):
            with contextlib.suppress(ValueError):
                return edited.relative_to(base)
        return None

    def label(self, path: Path):
        relative = self.inside(path)
        return str(path) if relative is None else relative.as_posix()

    def tracked(self, path: Path):
        """Whether an edit needs a task record: not under the project's work folder, and not in the research store
        that RESEARCH names, which every project shares and which holds copies of other people's work."""
        research = os.environ.get("RESEARCH", "").strip()
        if research:   # links are followed: one in the store can lead into the project, and that edit is the project's
            store, edited, project = (os.path.normcase(os.path.realpath(p)) for p in (research, path, self.root))

            def within(folder, place):
                with contextlib.suppress(ValueError):   # paths on different drives share no folder
                    return os.path.commonpath([folder, place]) == folder
                return False
            if within(store, edited) and not (within(store, project) and within(project, edited)):   # a store can hold the project too
                return False
        parts = getattr(self.inside(path), "parts", None)
        return parts is None or not (parts and parts[0] in SKIP_DIRS)

    def same(self, a: str, b: str):
        return os.path.normcase(a) == os.path.normcase(b)

    # ---- events ----------------------------------------------------------------------------------------------------
    def session_start(self, part):
        if part == CHECKPOINT_PART:
            text = self.checkpoint_block()

            def sent_checkpoint(state):
                sent = state.setdefault("sent", [])
                sent.append({"at": stamp(), "part": part, "source": self.data.get("source"),
                             "chars": len(text) if text else 0, "left": {}})
                del sent[:-SENT_KEPT]
            self.update_state(sent_checkpoint)
            if text is None:
                return None
            return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
        if part in RULES_PARTS:
            blocks, rules = self.rules_blocks()
            text = blocks[RULES_PARTS.index(part)]
            key = "universal"
        else:
            blocks, rules, left = self.state_blocks()
            text = blocks[STATE_PARTS.index(part or "state")]
            key = "owner"

        def change(state):
            # Each rules part records every rule as received: the two blocks together deliver them all.
            if part not in RULES_PARTS and part != "state2":
                state["source"] = self.data.get("source")
                state["ended_at"] = None
                if self.data.get("source") == "compact":
                    # What this run handed to the harness. Whether the harness showed it to the model is not known
                    # here, so the entry records sizes and what was left out, never "delivered".
                    state.setdefault("compactions", []).append(
                        {"at": stamp(), "event": "SessionStart", "sent_chars": [len(b) if b else 0 for b in blocks],
                         "budget": BUDGET, "left": left})
                    if self.harness in GATE_HARNESSES:   # the first call that is not a read is held once
                        state["gate"] = {"armed_at": stamp()}
                    state["delivered"] = []   # the summary may have dropped them: each file's entries go again
                state["calls"] = 0
            if part not in RULES_PARTS:
                sent = state.setdefault("sent", [])
                sent.append({"at": stamp(), "part": part or "state", "source": self.data.get("source"),
                             "chars": len(text) if text else 0, "left": left})
                del sent[:-SENT_KEPT]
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
            for kind, rules in (("owner", self.owner_rules()), ("universal", self.received_rules())):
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
            state["calls"] = 0   # the prompt line below is a delivery, so the reminder count starts again
            if (state.get("gate") or {}).get("held") is not None:   # an open hold ends with the owner's next prompt
                state["gate"] = None
                if state.get("gate_firings"):
                    state["gate_firings"][-1]["closed_by"] = "prompt"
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

    def git_block(self):
        """Deny a Git or gh command that could change something: the owner runs those."""
        shells = GIT_SHELLS[self.harness].get(self.data.get("tool_name"))
        command = (self.data.get("tool_input") or {}).get("command")
        if self.git_changes or not shells or not isinstance(command, str):
            return None
        reason = git_guard.refusal(command, shells)
        if not reason:
            return None
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": f"{MARKER} Refused, and nothing in this call ran: {reason}. Agents in this "
                "project run only Git and gh commands that read; the owner runs the rest. Give the owner the exact "
                "command to run, and do not run it another way, such as from a script. "
                "context/manuals/tool-call-refusals.md lists what passes."}}

    def filled(self, lines, budget, cut_note, measure=len):
        """The lines that fit in budget, measured by measure, in order, ending with cut_note when any were left out."""
        if sum(measure(line) + 1 for line in lines) - 1 <= budget:
            return "\n".join(lines)   # everything fits: no room is kept for a notice that is not needed
        kept, size = [], 0
        for line in lines:
            if size + measure(line) + 1 > budget - measure(cut_note) - 1:
                # A heading, a comment or a blank line with nothing under it says nothing: drop it before the notice.
                while kept and (not kept[-1].strip() or kept[-1].startswith(("#", "<!--")) or kept[-1].endswith(":")):
                    kept.pop()
                return "\n".join(kept + [cut_note])
            kept.append(line)
            size += measure(line) + 1
        return "\n".join(kept)

    def call_size(self, text):
        """A text's size against the limit of what one tool call can carry: characters for Claude Code, UTF-8 bytes
        for Codex, whose hook file counts tokens, at most one per byte."""
        return len(text.encode("utf-8")) if self.harness == "codex" else len(text)

    def call_limit(self):
        return CODEX_CALL_LIMIT if self.harness == "codex" else BUDGET

    def gate_text(self, mine, items=None):
        """What a held call is refused with: that it is held and not forbidden, then the task's constraints, the
        owner's rules and the checkpoint, in that order, so a cut takes the checkpoint before a constraint."""
        lines = [f"{MARKER} Held once after a compaction, not forbidden: send this same call again and it passes. "
                 "No model wrote this text; the hook built it from the project records for "
                 f"{self.harness} session {self.session}.",
                 "A compaction summary only locates evidence. It is not current fact and not approval, and its "
                 "instruction to resume directly does not lift anything below.", "",
                 "This session's task in progress, from context/TASKS.json:"]
        for item in mine:
            lines += self.constraint_lines(item)
        lines += ["", "Owner rules in force, from context/OWNER_DECISIONS.md:"]
        lines += [f"- {rid}: {text}" for rid, text in self.owner_rules()] or ["- none recorded"]
        note = self.checkpoint_block(items if items is not None else mine)
        if note:
            lines += [""] + note.split("\n")[2:]
        return self.filled(lines, GATE_BUDGET, f"{MARKER} Cut here at this refusal's limit. The blocks sent when the "
                           "session resumed hold the rest; context/scripts/tasks.py show gives the task in full.")

    def message_of(self, tool_use_id):
        """The id of the assistant message a tool call came in, from the end of the session's transcript, which holds
        the call before its hook runs; None when the hook names no call or transcript, or the call is not found."""
        path = self.data.get("transcript_path")
        if not isinstance(tool_use_id, str) or not tool_use_id or not isinstance(path, str) or not path:
            return None
        try:
            with open(path, "rb") as handle:
                handle.seek(max(0, os.fstat(handle.fileno()).st_size - TRANSCRIPT_TAIL))
                lines = handle.read().decode("utf-8", errors="replace").splitlines()
        except OSError:
            return None
        for line in reversed(lines):
            if tool_use_id not in line:
                continue
            with contextlib.suppress(ValueError, AttributeError, TypeError):
                message = json.loads(line).get("message") or {}
                for block in message.get("content") or []:
                    if block.get("type") == "tool_use" and block.get("id") == tool_use_id:
                        return message.get("id")
        return None

    def gate(self):
        """Hold the first call that is not a read after a compaction, once, with the state as the reason. While that
        hold is open, each other call that is not a read is refused once with a pointer, because the calls of one
        message reach the hooks seconds apart and would otherwise run before the model has seen the refusal. The hold
        ends when a refused call comes back, after GATE_ALSO_HELD such refusals, or with the owner's next prompt. No
        clock decides anything. Every call is counted for the reminder, and what followed a held call is recorded, so
        what the session did with the state can be measured.

        A hold belongs to the task claim its text was built from and to the assistant message the held call came in.
        A copy of a held call sent in that same message is a parallel call, not a return, and is refused again; a
        returning call after the task changed is held anew with the new task's state."""
        tool = self.data.get("tool_name")
        read = tool in READ_TOOLS[self.harness]
        call = digest(json.dumps([tool, self.data.get("tool_input")], sort_keys=True, default=str))
        open_gate = self.read_state().get("gate") or {}
        active = not read and bool(open_gate.get("armed_at") or open_gate.get("held") is not None)
        items = self.tasks() if active else []
        mine = self.mine(items)
        text = self.gate_text(mine, items) if mine else None
        claims = [[i["id"], json.dumps(i.get("claim"), sort_keys=True)] for i in mine]
        # A task switch while the text was built would pair one claim's constraints with another's state: this call
        # is not held, and the next one is held with a text built from one read of the list.
        stale = text is not None and [[i["id"], json.dumps(i.get("claim"), sort_keys=True)]
                                      for i in self.mine(self.tasks())] != claims
        message = self.message_of(self.data.get("tool_use_id")) if active else None
        box = {}

        def change(state):
            state["calls"] = state.get("calls", 0) + 1
            firings = state.setdefault("gate_firings", [])
            last = firings[-1] if firings else None
            gate = state.get("gate") or {}

            def hold():
                # Each refused call with the message it came in: a copy in that same message is not a return.
                state["gate"] = {"fired_at": stamp(), "held": [call], "claims": claims, "messages": {call: message}}
                firings.append({"at": stamp(), "tool": tool, "call": call, "chars": len(text), "batch": 1})
                del firings[:-SENT_KEPT]
                state["calls"] = 0
                box["reason"] = text

            if stale and not read and (gate.get("armed_at") or gate.get("held") is not None):
                return
            if gate.get("armed_at") and not read:
                if text is None:            # no task in progress: there is no state to hold a call for
                    state["gate"] = None
                    return
                hold()
            elif gate.get("held") is not None and not read and last:
                fired = task_list.when(gate.get("fired_at"))
                after = round((now() - fired).total_seconds(), 1) if fired else None
                if call in gate["held"] and message is not None and message == (gate.get("messages") or {}).get(call):
                    # A copy of a held call in the same message: the model has not seen the refusal yet.
                    last["batch"] = last.get("batch", 1) + 1
                    last.setdefault("also_held", []).append({"tool": tool, "after_s": after, "copy": True})
                    box["reason"] = (f"{MARKER} Held once, not forbidden: the same call in this message was just "
                                     "refused with this session's task and its constraints, which hold for this "
                                     "call too. Send it again in your next message and it passes.")
                elif call in gate["held"] and text is not None and claims != gate.get("claims", claims):
                    # The task changed since the hold: the state the refusal gave is no longer this session's.
                    last["closed_by"] = "task changed"
                    hold()
                elif call in gate["held"]:
                    # A refused call sent again: the session has the refusal, so it passes and the hold ends.
                    state["gate"] = None
                    last["returned"] = {"at": stamp(), "tool": tool, "same_call": call == last.get("call"),
                                        "after_s": after}
                    last.setdefault("next", {"at": stamp(), "tool": tool, "same_call": call == last.get("call"),
                                             "read": False})
                elif len(gate["held"]) <= GATE_ALSO_HELD:
                    gate["held"].append(call)
                    gate.setdefault("messages", {})[call] = message
                    last["batch"] = last.get("batch", 1) + 1
                    last.setdefault("also_held", []).append({"tool": tool, "after_s": after})
                    box["reason"] = (f"{MARKER} Held once, not forbidden: another call was just refused with this "
                                     "session's task and its constraints, which hold for this call too. Send this "
                                     "call again and it passes.")
                else:                       # too many refusals without one coming back: stop holding
                    state["gate"] = None
                    last["closed_by"] = "limit"
                    last.setdefault("next", {"at": stamp(), "tool": tool, "same_call": False, "read": False})
            elif last and "next" not in last:
                last["next"] = {"at": stamp(), "tool": tool, "same_call": call == last.get("call"), "read": read}
        self.update_state(change)
        if "reason" not in box:
            return None
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": box["reason"]}}

    def reminder(self, room=REMIND_BUDGET):
        """Once REMIND_CALLS tool calls have passed since the last delivery of any kind (a session-start block, a
        prompt line, a held call or a reminder), send the task's constraints again with the call about to run."""
        count = self.read_state().get("calls", 0)
        if count < REMIND_CALLS:
            return None
        mine = self.mine(self.tasks())
        lines = [f"{MARKER} {count} tool calls since this session was last sent its task. It still holds, with "
                 "its constraints. No model wrote this text."]
        for item in mine:
            lines += self.constraint_lines(item)
        text = self.filled(lines, room, f"{MARKER} Cut here; context/scripts/tasks.py show gives the rest.",
                           self.call_size)

        def change(state):
            state["calls"] = 0
            if mine:
                sent = state.setdefault("reminders", [])
                sent.append({"at": stamp(), "calls": count, "chars": len(text)})
                del sent[:-SENT_KEPT]
        self.update_state(change)
        if not mine:
            return None
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}}

    def coded_entries(self):
        """The debrief, gotcha and blocker entries in the context folder, each as (label, metadata, prose), from the
        entry lines of every document whose Document Type is one of them. A line that does not parse is skipped."""
        found = []
        folder = self.root / "context"
        for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            try:   # one path that is not a readable file never keeps the other documents' entries back
                if not path.is_file():
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            head = text.split("\n---", 1)[0] if text.startswith("---") else ""
            kind = re.search(r'^Document Type: "([a-z]+)"$', head, re.M)
            if not kind or kind[1] not in DELIVERED_RECORDS:
                continue
            label, statuses = DELIVERED_RECORDS[kind[1]]
            for line in text.split("\n"):
                if not line.startswith("- <!-- ") or " --> " not in line:
                    continue
                try:
                    meta = json.loads(line[len("- <!-- "):line.index(" --> ")])
                except ValueError:
                    continue
                if isinstance(meta, dict) and isinstance(meta.get("status"), str) and meta["status"] in statuses and isinstance(meta.get("id"), str) \
                        and isinstance(meta.get("codebase"), list):
                    found.append((label, meta, line[line.index(" --> ") + 5:]))
        return found

    def delivery(self, budget=DELIVER_BUDGET):
        """The debrief, gotcha and blocker entries that name the file this call reads or edits, each sent once per
        session and again after a compaction, within the budget. A debrief entry whose files have changed since their
        hashes were stamped says so, and is sent again when a file changes after it was sent. An entry left out waits
        for the file's next read or edit; one too long for any block is named in a closing line instead. The hook only
        reads the records."""
        if self.data.get("tool_name") not in DELIVER_TOOLS[self.harness]:
            return None
        targets = {os.path.normcase(str(path)): path for path in self.edited_paths()}
        if not targets:
            return None
        resolved = {resolved_key(path) for path in targets.values()} - {None}   # a link and its target are one file
        state_now = self.read_state()
        sent = set(state_now.get("delivered") or [])
        # The hash last seen of each file of a debrief entry, by entry revision and file: a change back to a hash
        # reported before is a new change when a read at another hash came between.
        observed = dict(state_now.get("observed") or {})
        seen = {}
        names = ", ".join(self.label(path) for path in targets.values())
        if self.call_size(names) > 200:   # bytes for Codex, whose limit counts them
            names = f"{len(targets)} files in this call"
        header = (f"{MARKER} Recorded about {names} by earlier AI sessions, not endorsed by the owner; check each "
                  "against the code before relying on it. No model wrote this text.")
        # The header and the closing line for entries too long to send take their room first.
        budget -= self.call_size(header) + 1 + TOO_LONG_ROOM
        # The longest entry any delivery could carry: the whole allowance of an empty call, less what the header and
        # the closing line take. A longer one is named instead; a shorter one that does not fit now waits.
        longest = min(DELIVER_BUDGET, self.call_limit()) - self.call_size(header) - 1 - TOO_LONG_ROOM
        lines, ids, size, too_long, due = [], [], 0, [], []
        for label, meta, text in self.coded_entries():
            base = self.root / str(meta.get("path") or ".")
            hits = [(index, item) for index, item in enumerate(meta["codebase"])
                    if isinstance(item, str) and (os.path.normcase(os.path.normpath(base / item)) in targets
                                                  or resolved_key(base / item) in resolved)]
            if not hits:
                continue
            changed = []
            hashes = meta.get("hashes")
            # the entry's revision, so a correction that keeps its id is sent again, and each changed file by its own
            # path and new hash, so a change to another file is never taken as sent
            revision = hashlib.sha256((json.dumps(meta, sort_keys=True) + text).encode("utf-8")).hexdigest()[:12]
            looked = {}
            if label == "debrief" and isinstance(hashes, list):
                for index, item in hits:
                    real = base / item
                    with contextlib.suppress(OSError):
                        now = hashlib.sha256(real.read_bytes()).hexdigest()[:16] if real.is_file() else None
                        if now:
                            looked[f"{meta['id']}#{revision}!{os.path.normcase(os.path.normpath(real))}"] = now
                        if now and index < len(hashes) and now != hashes[index]:
                            changed.append((item, now))
            key = f"{meta['id']}#{revision}" + "".join(f"!{os.path.normcase(os.path.normpath(base / item))}@{digest}"
                                         for item, digest in changed)
            again = any(observed.get(f"{meta['id']}#{revision}!{os.path.normcase(os.path.normpath(base / item))}")
                        not in (None, digest) for item, digest in changed)
            # Every hash read is observed, whether this entry goes now, waits for room or is named as too long; a hash
            # other than the one observed before makes this hash's entry due again, even if sent before, until it goes.
            seen.update(looked)
            if again:
                due.append(key)
            if (key in sent and not again) or key in ids:
                continue
            detail = meta.get("kind") if label == "debrief" else meta.get("status")
            note = "".join(f" {item} has changed since this was recorded; check it against the code."
                           for item, _ in changed)
            line = f"- {label} {meta['id']} ({detail}, {meta.get('date')}): {text}{note}"
            if self.call_size(line) + 1 > longest:
                if len(too_long) < TOO_LONG_NAMED:
                    too_long.append(meta["id"])
                    ids.append(key)
                continue
            if size + self.call_size(line) + 1 > budget:
                break
            lines.append(line)
            ids.append(key)
            size += self.call_size(line) + 1
        if too_long:
            lines.append(f"- {', '.join(too_long)}: too long to send here; read them in the context documents.")
        if not lines and all(observed.get(name) == digest for name, digest in seen.items()):
            return None

        def change(state):
            delivered = state.setdefault("delivered", [])
            delivered[:] = [key for key in delivered if key not in due]
            delivered += ids
            del delivered[:-DELIVERED_KEPT]
            kept = state.setdefault("observed", {})
            for name, digest in seen.items():
                kept.pop(name, None)   # the newest last, so the oldest go first
                kept[name] = digest
            for name in list(kept)[:-DELIVERED_KEPT]:
                del kept[name]
        self.update_state(change)
        return "\n".join([header] + lines) if lines else None

    def pre_tool(self):
        """The gate first, then the guards, then the debrief delivery and the reminder. The gate, the delivery and the
        reminder see every tool, so an error in any of them lets the call through and is logged, instead of stopping
        every tool in the session. A refusal is returned alone; the guards' warnings, the delivery and the reminder
        are sent together."""
        try:
            held = self.gate()
        except Exception as error:
            held = None
            self.failed = f"gate: {type(error).__name__}: {error}"
        if held:
            return held
        answer = self.guards()
        if answer and (answer.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny":
            return answer
        parts = [self.fit_warnings(answer["hookSpecificOutput"]["additionalContext"])] if answer else []
        for name, step, most in (("delivery", self.delivery, DELIVER_BUDGET), ("reminder", self.reminder, REMIND_BUDGET)):
            # all parts share what one call can carry: one block in Claude Code, Codex's smaller PreToolUse limit
            room = min(most, self.call_limit() - sum(self.call_size(part) + 1 for part in parts))
            if room < MIN_ROOM:
                continue   # nothing is marked sent or reset: it goes with a later call
            try:
                result = step(room)
            except Exception as error:
                self.failed = f"{name}: {type(error).__name__}: {error}"
                continue
            if isinstance(result, dict):
                result = (result.get("hookSpecificOutput") or {}).get("additionalContext")
            if result:
                parts.append(result)
        if not parts:
            return None
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "\n".join(parts)}}

    def fit_warnings(self, text):
        """The guards' warnings that fit one call, whole lines first to last, and a line counting the ones left out."""
        if self.call_size(text) <= self.call_limit():
            return text
        lines, kept = text.split("\n"), []

        def closing(left):
            return (f"{MARKER} {left} more warning{'s' if left != 1 else ''} left out to fit this call; read each "
                    "file's current content before editing it.")
        for line in lines:
            if self.call_size("\n".join(kept + [line, closing(len(lines) - len(kept) - 1)])) > self.call_limit():
                break
            kept.append(line)
        return "\n".join(kept + [closing(len(lines) - len(kept))])

    def guards(self):
        if self.data.get("tool_name") in SHELL_TOOLS[self.harness] and (denied := self.shell_guard()):
            return denied
        if denied := self.git_block():
            return denied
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
    with task_list.locked(path.with_name("runs.log.lock"), wait=3.0):
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_hook(root: Path, harness: str, part, raw: str, git_changes: bool = False):
    """Handle one event; returns (output object or None, exit code)."""
    started = time.monotonic()
    data = {}
    result, code, output = "ok", 0, None
    try:
        data = json.loads(raw or "{}")
        hooks = Hooks(root, harness, data, git_changes)
        output = hooks.handle(part)
        failed = getattr(hooks, "failed", None)
        if output:
            result = "block" if output.get("decision") == "block" else (
                "deny" if (output.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny" else "sent")
        if failed:   # the gate, the delivery or the reminder failed; a guard may still have denied the call
            result += (", step failed: " if result in ("deny", "block") else ", let through after ") + failed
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
    # Routed last, so the safety rules coming first shows they are picked by topic, not by route order. The first is
    # not tagged runtime, and the second is, so it must not be sent twice.
    with (root / "context" / "UNIVERSAL.md").open("a", encoding="utf-8") as handle:
        handle.write('- [safety](UNIVERSAL_safety.md): Open before any safety work.\n')
    (root / "context" / "UNIVERSAL_safety.md").write_text(
        '# Universal rules: safety\n\n## Entries\n\n- <!-- {"id": "5afe5afe0001", "tags": ["implementation"], '
        '"topic": "safety"} --> Ask before any install.\n- <!-- {"id": "5afe5afe0002", "tags": ["runtime"], '
        '"topic": "safety"} --> Explain the risk first.\n', encoding="utf-8")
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

    def in_order(text, *parts):
        places = [text.find(part) for part in parts]
        return -1 not in places and places == sorted(places)

    out, _ = hook("claude", "SessionStart", "A", "state", source="startup")
    expect("start_block_has_rules", "aaaaaaaaaaaa: Run no Git command." in ctx(out) and "(SHOULD) Prefer" in ctx(out),
           ctx(out)[:300])
    expect("start_block_skips_format_comment", "000000000000" not in ctx(out))
    expect("start_block_names_session", "claude session A" in ctx(out))
    expect("start_block_no_freshness_line_when_fresh", "Freshness:" not in ctx(out))
    (root / "CLAUDE.md").write_text("- Read [docs/a.md](docs/a.md), `docs/gone.md` and `docs/old.md`.\n",
                                    encoding="utf-8")
    out, _ = hook("claude", "SessionStart", "A", "state", source="startup")
    expect("start_block_freshness_line", "Freshness: 2 names in the instruction files no longer exist, the first "
           "docs/gone.md at CLAUDE.md:1." in ctx(out) and "freshness.py --project-root ." in ctx(out), ctx(out)[-500:])
    # A stale name longer than the whole block is cut; the count, its place and the command stay.
    (root / "CLAUDE.md").write_text("- Read `docs/" + "x" * 9001 + ".md`.\n", encoding="utf-8")
    out, _ = hook("claude", "SessionStart", "A", "state", source="startup")
    expect("start_block_freshness_line_bounded", len(ctx(out)) <= BUDGET and "Freshness: 1 name in the instruction "
           "files no longer exists, the first docs/" in ctx(out) and "... at CLAUDE.md:1." in ctx(out)
           and "freshness.py --project-root . lists them." in ctx(out), [len(ctx(out)), ctx(out)[-400:]])
    (root / "CLAUDE.md").write_text(
        '## Repository Rules\n\n<!-- agents-file begin {"name": "docs", "source": "docs/a.md", "sha256": "0", '
        '"copy_sha256": "0", "expanded": "2026-01-01", "route": "- docs rules (`docs/a.md`): Open when x."} -->\n'
        '### docs rules\n<!-- agents-file end {"name": "docs"} -->\n', encoding="utf-8")
    out, _ = hook("claude", "SessionStart", "A", "state", source="startup")
    expect("start_block_freshness_expanded_copy", "the expanded docs rules is out of date with the source" in ctx(out),
           ctx(out)[-500:])
    (root / "CLAUDE.md").unlink()
    out, _ = hook("claude", "SessionStart", "A", "rules", source="startup")
    expect("rules_block_runtime_only", "cccccccccccc: Use LF." in ctx(out) and "dddddddddddd" not in ctx(out))
    expect("rules_block_reads_topic_documents", "abababababab: Push nothing." in ctx(out) and "cdcdcdcdcdcd" not in ctx(out)
           and ctx(out).index("cccccccccccc") < ctx(out).index("abababababab"), ctx(out)[-300:])
    expect("rules_block_follows_route_order", "efefefefefef: State the scope." in ctx(out)
           and ctx(out).index("cccccccccccc") < ctx(out).index("efefefefefef") < ctx(out).index("abababababab"),
           ctx(out)[-300:])
    expect("rules_block_skips_unrouted_documents", "fefefefefefe" not in ctx(out), ctx(out)[-300:])
    expect("rules_block_sends_safety_first", in_order(ctx(out), SAFETY_HEADING, "5afe5afe0001: Ask before any install.",
           "5afe5afe0002: Explain the risk first.", "cccccccccccc: Use LF."), ctx(out)[:500])
    expect("rules_block_sends_safety_once", ctx(out).count("5afe5afe0002") == 1, ctx(out).count("5afe5afe0002"))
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
    expect("rules_block_no_safety_heading_without_safety_rules", SAFETY_HEADING not in blocks[0], blocks[0][:300])
    seen = json.loads(task_list.state_file(big, "claude", "C").read_text(encoding="utf-8"))["seen"]["universal"]
    expect("rules_parts_record_every_rule", sorted(seen) == sorted(ids), len(seen))
    out, _ = hook("claude", "SessionStart", "A", "state2", source="startup")
    expect("state2_silent_when_one_block_holds_all", out == {}, out)

    # The shared oversized fixture: 13 owner rules of 300 characters; one task in progress with 6 allowed and 6
    # excluded items of 300, a next action of 300, 35 pending items and 5 questions of 400, 20 files and 273 steps of
    # 200. Every text is "<field> <number> " then x up to its length.
    def pad(field, n, size):
        return f"{field} {n} ".ljust(size, "x")

    def rules_file(folder, count):
        (folder / "context").mkdir(parents=True, exist_ok=True)
        (folder / "context" / "OWNER_DECISIONS.md").write_text("# Owner decisions\n\n## Subject\n\n" + "".join(
            f"- {pad('rule', n, 300)}\n  ```yaml\n  id: {n:012x}\n  ```\n" for n in range(1, count + 1)),
            encoding="utf-8")

    over = work / "oversized"
    rules_file(over, 13)
    (over / "context" / "UNIVERSAL.md").write_text("# Universal\n\n## Entries\n\n", encoding="utf-8")
    otl = task_list.TaskList(over)
    allowed = [pad("allowed", n, 300) for n in range(1, 7)]
    excluded = [pad("excluded", n, 300) for n in range(1, 7)]
    big_id = otl.run({"action": "add", "text": "Oversized task", "origin": origin, "target": "docs/a.md",
                   "allowed": allowed, "excluded": excluded, "check": None, "depends_on": [], "links": []})["id"]
    import checkpoint as checkpoints  # the sibling script that writes a checkpoint within its budget
    note_name = "work/task/checkpoint.md"
    checkpoints.answer(over, {"action": "create", "file": note_name})
    for kind, text in (("objective", "Finish the oversized task"), ("constraint", "No Git; the owner's line 1"),
                       ("dead_end", "Editing the list by hand is refused")):
        checkpoints.answer(over, {"action": "add", "file": note_name, "harness": "claude", "session": "O", "kind": kind,
                                  "text": text})
    otl.run({"action": "start", "id": big_id, "harness": "claude", "session": "O", "next": "begin",
             "checkpoint": note_name, "switch": None})
    pending = [pad("pending", n, 400) for n in range(1, 36)]
    questions = [pad("question", n, 400) for n in range(1, 6)]
    for n in range(1, 274):
        last = n == 273
        otl.run({"action": "step", "id": big_id, "harness": "claude", "session": "O", "text": pad("step", n, 200),
                 "next": pad("next", 1, 300), "files": [f"docs/file_{k}.md" for k in range(1, 21)] if last else None,
                 "pending": pending if last else None, "questions": questions if last else None})

    def state_parts(folder, session, source):
        texts = []
        for part in STATE_PARTS:
            data = {"hook_event_name": "SessionStart", "session_id": session, "cwd": str(folder), "source": source}
            output, _ = run_hook(folder, "claude", part, json.dumps(data))
            texts.append(ctx(output or {}))
        return texts

    parts = state_parts(over, "O", "compact")
    both = "\n".join(parts)
    expect("oversized_blocks_within_budget", 0 < len(parts[0]) <= BUDGET and 0 < len(parts[1]) <= BUDGET,
           [len(p) for p in parts])
    whole = allowed + excluded + [pad("next", 1, 300)]
    expect("oversized_constraints_sent_whole", all(text in parts[0] for text in whole),
           [text[:20] for text in whole if text not in parts[0]])
    expect("oversized_owner_rules_all_sent", all(f"- {n:012x}: {pad('rule', n, 300)}" in both for n in range(1, 14)),
           [n for n in range(1, 14) if f"- {n:012x}:" not in both])
    ostate = json.loads(task_list.state_file(over, "claude", "O").read_text(encoding="utf-8"))
    entry = ostate["compactions"][-1]
    # The task record keeps 12 of the 35 pending items and 20 of the 273 steps; the blocks say where the rest are.
    cut = entry.get("left", {}).get("pending items", 0)
    kept_pending = task_list.KEPT["pending"]
    expect("oversized_pending_sent_or_counted", sum(text in both for text in pending) == kept_pending - cut and
           all(text in both for text in pending[:kept_pending - cut]), entry.get("left"))
    expect("oversized_archived_pending_named", f"The task's pending items, and {35 - kept_pending} more in "
           f"context/TASKS_overflow/{big_id}.jsonl:" in both, [l for l in both.split("\n") if "pending items" in l])
    lines = parts[0].split("\n")
    expect("oversized_nothing_cut_silently", (not entry.get("left") and not lines[1].startswith(f"{MARKER} Not sent"))
           or (lines[1].startswith(f"{MARKER} Not sent") and f'"id": "{big_id}"' in lines[1]), lines[1])
    expect("oversized_steps_newest_sent", pad("step", 273, 200) in both and pad("step", 268, 200) not in both
           and "The task's newest steps, of 273:" in both)
    expect("compaction_entry_records_sizes_not_delivery", "delivered" not in entry and entry.get("event") ==
           "SessionStart" and entry.get("sent_chars") == [len(parts[0]), len(parts[1])] and entry.get("budget") ==
           BUDGET, entry)
    expect("sent_record_kept_per_part", [s["part"] for s in ostate["sent"][-2:]] == ["state", "state2"]
           and ostate["sent"][-2]["chars"] == len(parts[0]), ostate["sent"][-2:])
    out, _ = hook("claude", "SessionStart", "A", CHECKPOINT_PART, source="startup")
    expect("checkpoint_part_silent_without_a_task", out == {}, out)
    data = {"hook_event_name": "SessionStart", "session_id": "O", "cwd": str(over), "source": "compact"}
    sent = ctx(run_hook(over, "claude", CHECKPOINT_PART, json.dumps(data))[0] or {})
    expect("checkpoint_sent_whole", all(text in sent for text in ("Finish the oversized task", "No Git; the owner's "
           "line 1", "Editing the list by hand is refused", "## Dead ends", note_name)) and "Cut here" not in sent
           and len(sent) <= BUDGET, sent[:400])
    # A link made after both tasks started can make two tasks' checkpoints one file: it is sent to neither.
    alias_name, linked = "work/task/alias_checkpoint.md", True
    try:
        os.link(over / note_name, over / alias_name)
    except OSError as error:   # a file system without hard links: only this case is left out
        linked = False
        print(f"SKIPPED  checkpoint_shared_through_a_link_not_sent: {error}", file=sys.stderr)
    o_probe = Hooks(over, "claude", {"session_id": "O", "hook_event_name": "SessionStart"})
    listed = o_probe.tasks()
    other_task = {"id": "000000000abc", "text": "Other", "state": "in progress", "checkpoint": alias_name,
                  "claim": {"harness": "codex", "session": "P"}}
    shared_block = o_probe.checkpoint_block(listed + [other_task])
    alone_block = o_probe.checkpoint_block(listed)
    (over / alias_name).unlink(missing_ok=True)
    expect("checkpoint_shared_through_a_link_not_sent", "Finish the oversized task" in alone_block and (not linked or f"is the same file as {alias_name}" in shared_block
           and "codex session P" in shared_block and "Finish the oversized task" not in shared_block), shared_block[-300:])
    (over / note_name).write_text("---\nDocument Type: \"checkpoint\"\n---\n\n# Checkpoint\n\n" + "".join(f"- hand line {n} " + "y" * 180 + "\n"
                                                              for n in range(80)), encoding="utf-8")
    sent = ctx(run_hook(over, "claude", CHECKPOINT_PART, json.dumps(data))[0] or {})
    expect("oversized_checkpoint_cut_and_named", len(sent) <= BUDGET and "hand line 0 " in sent and
           "hand line 79 " not in sent and f"{MARKER} Cut here" in sent, [len(sent), sent[-300:]])
    (over / note_name).write_text("# Notes\n\nPROJECT TEXT THAT IS NOT A CHECKPOINT\n", encoding="utf-8")
    sent = ctx(run_hook(over, "claude", CHECKPOINT_PART, json.dumps(data))[0] or {})
    expect("non_checkpoint_named_not_sent", "is not a checkpoint" in sent and "NOT A CHECKPOINT" not in sent, sent)
    (over / note_name).write_bytes(b"\xff\xfe not UTF-8 \x80\n")
    reply, code = run_hook(over, "claude", CHECKPOINT_PART, json.dumps(data))
    expect("undecodable_checkpoint_said", code == 0 and "cannot be read" in ctx(reply or {}), [code, reply])
    (over / note_name).unlink()
    sent = ctx(run_hook(over, "claude", CHECKPOINT_PART, json.dumps(data))[0] or {})
    expect("missing_checkpoint_said", "cannot be read" in sent, sent)

    # The held call: session O was compacted above, so its first call that is not a read is refused once.
    global GATE_ALSO_HELD, REMIND_CALLS, GATE_BUDGET
    checkpoints.answer(over, {"action": "create", "file": note_name})
    checkpoints.answer(over, {"action": "add", "file": note_name, "harness": "claude", "session": "O",
                              "kind": "dead_end", "text": "Tried it by hand"})

    def tool(folder, session, name, harness="claude", **tool_input):
        data = {"hook_event_name": "PreToolUse", "session_id": session, "cwd": str(folder), "tool_name": name,
                "tool_input": tool_input}
        output, _ = run_hook(folder, harness, None, json.dumps(data))
        special = (output or {}).get("hookSpecificOutput") or {}
        return special.get("permissionDecision"), special.get("permissionDecisionReason") or "", \
            special.get("additionalContext") or ""

    def o_state():
        return json.loads(task_list.state_file(over, "claude", "O").read_text(encoding="utf-8"))

    decision, _, _ = tool(over, "O", "Read", file_path="docs/a.md")
    expect("gate_lets_reads_through", decision is None and o_state()["gate"].get("armed_at"), decision)
    passed = [tool(over, "O", name, query="select:Edit")[0] for name in ("Grep", "Glob", "LS", "NotebookRead", "ToolSearch")]
    expect("gate_lets_every_read_tool_through", passed == [None] * 5 and o_state()["gate"].get("armed_at"), passed)
    decision, reason, _ = tool(over, "O", "mcp__game__press", key="w")
    expect("gate_holds_first_call_any_tool", decision == "deny" and "Held once after a compaction, not forbidden"
           in reason and "No model wrote this text" in reason, reason[:200])
    expect("gate_reason_within_budget_constraints_then_rules", all(text in reason for text in whole) and
           all(f"- {n:012x}:" in reason for n in range(1, 14)) and len(reason) <= GATE_BUDGET and
           reason.index(pad("allowed", 1, 300)) < reason.index("- 000000000001:") and
           ("Tried it by hand" in reason or f"{MARKER} Cut here at this refusal's limit" in reason), len(reason))
    saved_budget, GATE_BUDGET = GATE_BUDGET, 20000
    probe = Hooks(over, "claude", {"session_id": "O", "hook_event_name": "PreToolUse"})
    roomy = probe.gate_text(probe.mine(probe.tasks()))
    GATE_BUDGET = 3000
    short = probe.gate_text(probe.mine(probe.tasks()))
    GATE_BUDGET = saved_budget
    expect("gate_reason_cut_to_its_budget", len(short) <= 3000 and short.startswith(f"{MARKER} Held once") and
           short.endswith("gives the task in full.") and f"{MARKER} Cut here at this refusal's limit" in short,
           [len(short), short[-200:]])
    GATE_BUDGET = len(roomy) - 60    # room for everything but the checkpoint's last entry: the cut falls inside it
    bare = probe.gate_text(probe.mine(probe.tasks())).split("\n")
    GATE_BUDGET = saved_budget
    expect("cut_reason_leaves_no_bare_heading", bare[-1].startswith(f"{MARKER} Cut here") and bare[-2].strip() and
           not bare[-2].startswith(("#", "<!--")) and not bare[-2].endswith(":") and "Tried it by hand" not in
           "\n".join(bare), bare[-3:])
    expect("gate_reason_ends_with_the_checkpoint", "Cut here" not in roomy and "## Dead ends" in roomy and
           roomy.index("- 00000000000d:") < roomy.index("Tried it by hand"), roomy[-300:])
    decision, reason, _ = tool(over, "O", "Bash", command="ls")
    expect("gate_holds_parallel_batch_with_pointer", decision == "deny" and "another call was just refused" in reason
           and len(reason) < 400, reason)
    decision, _, _ = tool(over, "O", "mcp__game__press", key="w")
    firing = o_state()["gate_firings"][-1]
    expect("gate_passes_the_repeated_call", decision is None, decision)
    expect("gate_firing_logged_with_what_followed", firing["tool"] == "mcp__game__press" and firing["batch"] == 2
           and firing["chars"] > 4000 and firing["next"] == {"at": firing["next"]["at"], "tool": "mcp__game__press",
                                                              "same_call": True, "read": False}, firing)
    decision, _, _ = tool(over, "O", "Bash", command="ls")
    expect("gate_fires_once_per_compaction", decision is None and len(o_state()["gate_firings"]) == 1)

    def compacted():
        run_hook(over, "claude", "state", json.dumps({"hook_event_name": "SessionStart", "session_id": "O",
                                                      "cwd": str(over), "source": "compact"}))

    # The hold does not depend on time: a second call is refused once however late it comes, and the hold ends when
    # either refused call comes back.
    compacted()
    tool(over, "O", "Bash", command="echo a")
    time.sleep(2.2)
    late, reason, _ = tool(over, "O", "Bash", command="echo b")
    back, _, _ = tool(over, "O", "Bash", command="echo b")
    first_again, _, _ = tool(over, "O", "Bash", command="echo a")
    firing = o_state()["gate_firings"][-1]
    expect("hold_refuses_a_late_sibling_once", late == "deny" and "another call was just refused" in reason
           and firing["also_held"][0]["after_s"] >= 2, [late, firing.get("also_held")])
    expect("hold_ends_when_any_refused_call_returns", back is None and first_again is None and
           firing["returned"]["same_call"] is False and o_state()["gate"] is None, firing)
    compacted()
    tool(over, "O", "Bash", command="echo a")
    run_hook(over, "claude", None, json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "O",
                                               "cwd": str(over), "prompt": "do something else"}))
    other, _, _ = tool(over, "O", "Bash", command="echo c")
    expect("hold_ends_with_the_owners_prompt", other is None and o_state()["gate_firings"][-1].get("closed_by") ==
           "prompt", o_state()["gate_firings"][-1])
    saved_held, GATE_ALSO_HELD = GATE_ALSO_HELD, 2
    compacted()
    got = [tool(over, "O", "Bash", command=f"echo {n}")[0] for n in range(5)]
    GATE_ALSO_HELD = saved_held
    expect("hold_gives_up_after_its_limit", got == ["deny", "deny", "deny", None, None] and
           o_state()["gate_firings"][-1].get("closed_by") == "limit", got)
    # A held call's text comes from one read of the task list, and a hold belongs to its claim and its message.
    saved_o = task_list.state_file(over, "claude", "O").read_bytes()
    real_tasks = Hooks.tasks
    probe = Hooks(over, "claude", {"session_id": "O", "hook_event_name": "PreToolUse"})
    snapshot = probe.mine(probe.tasks())
    reads = []
    Hooks.tasks = lambda self: reads.append(1) or real_tasks(self)
    probe.gate_text(snapshot, real_tasks(probe))
    Hooks.tasks = real_tasks
    expect("gate_text_from_one_read", snapshot and not reads, len(reads))
    switched = [dict(i, claim={**i["claim"], "switched": True}) if i in snapshot else i for i in real_tasks(probe)]
    transcript = over / "work" / "transcript.jsonl"

    def said(message, *ids):
        with transcript.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "assistant", "message": {"id": message, "content": [
                {"type": "tool_use", "id": t, "name": "Bash", "input": {"command": "y"}} for t in ids]}}) + "\n")

    def gated(use, reads_of_list=None):
        if reads_of_list is not None:
            turns = iter(reads_of_list)
            Hooks.tasks = lambda self: next(turns, None) or real_tasks(self)
        try:
            out = Hooks(over, "claude", {"session_id": "O", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                                         "tool_input": {"command": "y"}, "tool_use_id": use,
                                         "transcript_path": str(transcript)}).gate()
        finally:
            Hooks.tasks = real_tasks
        return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecisionReason")

    arm = lambda: probe.update_state(lambda s: s.update(gate={"armed_at": stamp()}))
    arm()
    said("m0", "t0")
    changing = gated("t0", [None, switched])
    expect("gate_not_held_while_the_task_changes", changing is None and probe.read_state()["gate"].get("armed_at"),
           changing)
    said("m1", "t1", "t2")
    first, copy = gated("t1"), gated("t2")
    said("m2", "t3")
    back = gated("t3")
    expect("gate_copy_in_the_same_message_held_again", first and "Held once after a compaction" in first and copy
           and "in this message was just refused" in copy and back is None, [first and first[:60], copy, back])
    # A different call refused while the hold is open keeps its own message: its copy there is held too.
    arm()
    said("m6", "t7")
    opened = gated("t7")
    with transcript.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"type": "assistant", "message": {"id": "m7", "content": [
            {"type": "tool_use", "id": t, "name": "Bash", "input": {"command": "z"}} for t in ("t8", "t9")]}}) + "\n")

    def gated_z(use):
        out = Hooks(over, "claude", {"session_id": "O", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                                     "tool_input": {"command": "z"}, "tool_use_id": use,
                                     "transcript_path": str(transcript)}).gate()
        return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecisionReason")

    sibling, sibling_copy = gated_z("t8"), gated_z("t9")
    expect("gate_every_refused_call_keeps_its_message", opened and sibling and sibling_copy
           and "in this message was just refused" in sibling_copy, [bool(opened), sibling and sibling[:50],
                                                                   sibling_copy and sibling_copy[:50]])
    arm()
    said("m3", "t4")
    before = gated("t4")
    said("m4", "t5")
    again = gated("t5", [switched] * 4)
    said("m5", "t6")
    after = gated("t6", [switched] * 4)
    expect("gate_held_anew_after_a_task_switch", before and again and "Held once after a compaction" in again
           and after is None and o_state()["gate_firings"][-2].get("closed_by") == "task changed",
           [bool(before), again and again[:60], after])
    task_list.state_file(over, "claude", "O").write_bytes(saved_o)
    hook("claude", "SessionStart", "C", "state", source="compact")
    decision, _, _ = tool(root, "C", "Bash", command="ls")
    expect("gate_off_without_a_task", decision is None and not json.loads(
        task_list.state_file(root, "claude", "C").read_text(encoding="utf-8")).get("gate"), decision)
    data = {"hook_event_name": "SessionStart", "session_id": "OX", "cwd": str(over), "source": "compact"}
    run_hook(over, "codex", "state", json.dumps(data))
    expect("gate_off_for_codex", "gate" not in json.loads(
        task_list.state_file(over, "codex", "OX").read_text(encoding="utf-8")))
    # A failure in the gate lets the call through and is logged.
    data["session_id"] = "O"
    run_hook(over, "claude", "state", json.dumps(data))
    real_text = Hooks.gate_text
    Hooks.gate_text = lambda self, mine, items=None: 1 // 0
    decision, _, _ = tool(over, "O", "Bash", command="ls")
    Hooks.gate_text = real_text
    last_run = json.loads((over / "work" / "hooks" / "runs.log").read_text(encoding="utf-8").splitlines()[-1])
    expect("gate_failure_lets_the_call_through", decision is None and "let through after gate: ZeroDivisionError"
           in last_run["result"], last_run)
    # A call a guard denies while the gate fails is logged as denied, with the failed step, never as let through.
    Hooks.gate_text = lambda self, mine, items=None: 1 // 0
    decision, _, _ = tool(over, "O", "Edit", file_path=str(over / "context" / task_list.LIST_FILE))
    Hooks.gate_text = real_text
    last_run = json.loads((over / "work" / "hooks" / "runs.log").read_text(encoding="utf-8").splitlines()[-1])
    expect("gate_failure_on_a_denied_call_logged_as_denied", decision == "deny"
           and last_run["result"].startswith("deny, step failed: gate: ZeroDivisionError")
           and "let through" not in last_run["result"], last_run)
    decision, reason, _ = tool(over, "O", "Bash", command="ls")
    expect("gate_still_armed_after_its_failure", decision == "deny" and "Held once" in reason)
    # The reminder: after REMIND_CALLS calls with no delivery, the constraints go with the next call, once.
    saved_calls, REMIND_CALLS = REMIND_CALLS, 5
    notes = [tool(over, "O", "Read", file_path=f"docs/{n}.md")[2] for n in range(7)]
    followed = o_state()["gate_firings"][-1].get("next") or {}
    expect("gate_records_a_different_next_call", followed.get("tool") == "Read" and followed.get("read") is True
           and followed.get("same_call") is False, followed)
    told = [n for n, note in enumerate(notes) if note]
    expect("reminder_sent_once_after_the_count", told == [4] and "tool calls since this session was last sent"
           in notes[4] and all(text in notes[4] for text in whole[:3]) and len(notes[4]) <= REMIND_BUDGET,
           [told, len(notes[4])])
    expect("reminder_recorded", len(o_state().get("reminders", [])) == 1 and o_state()["calls"] == 2, o_state()["calls"])
    hook_out = run_hook(over, "claude", None, json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "O",
                                                          "cwd": str(over), "prompt": "go on"}))
    expect("prompt_restarts_the_reminder_count", hook_out[0] and o_state()["calls"] == 0, o_state()["calls"])
    # A text is cut only when it does not fit: one that fills its budget exactly is sent whole, without the notice.
    filler = Hooks(over, "claude", {"session_id": "O"})
    exact = ["x" * 99] * 10   # 10 lines of 99 characters and 9 newlines: 999 characters
    expect("text_that_fits_its_budget_is_not_cut", filler.filled(exact, 999, "CUT " * 20) == "\n".join(exact))
    cut = filler.filled(exact, 998, "CUT " * 20)
    expect("text_over_its_budget_is_cut_and_says_so", len(cut) <= 998 and cut.endswith("CUT " * 20)
           and cut.startswith("x" * 99), len(cut))
    REMIND_CALLS = saved_calls
    flood = work / "flood"
    rules_file(flood, 80)
    (flood / "context" / "UNIVERSAL.md").write_text("# Universal\n\n## Entries\n\n", encoding="utf-8")
    parts = state_parts(flood, "F", "startup")
    sent_rules = sum(f"- {n:012x}:" in "\n".join(parts) for n in range(1, 81))
    lines = parts[0].split("\n")
    expect("rules_past_both_blocks_are_named", max(map(len, parts)) <= BUDGET and 0 < sent_rules < 80 and
           f"{80 - sent_rules} owner rules" in lines[1] and "context/OWNER_DECISIONS.md" in lines[1] and
           "in force whether sent or not" in lines[1] and "NOT COMPLETE" in lines[1] and "Before acting, read" in
           lines[1], [len(p) for p in parts] + [sent_rules, lines[1]])

    # Safety rules past one block take the second, and those past both are counted and named, never sent over BUDGET.
    unsafe = work / "many-safety"
    (unsafe / "context").mkdir(parents=True, exist_ok=True)
    (unsafe / "context" / "UNIVERSAL.md").write_text("# Universal\n\n## Entries\n\n" + "".join(
        f'- <!-- {{"id": "5afe{n:08x}", "tags": ["runtime"], "topic": "safety"}} --> {pad("safety", n, 300)}\n'
        for n in range(1, 81)) + '- <!-- {"id": "0the00000001", "tags": ["runtime"], "topic": "scope"} --> Other.\n',
        encoding="utf-8")
    many = Hooks(unsafe, "claude", {"session_id": "S"})
    blocks, _ = many.rules_blocks()
    joined = "\n".join(block for block in blocks if block)
    sent_safety = [n for n in range(1, 81) if f"- 5afe{n:08x}:" in joined]
    prompt = many.prompt_line([], [])
    in_prompt = sum(f"- 5afe{n:08x}:" in prompt for n in range(1, 81))
    expect("safety_rules_past_both_blocks_are_named",
           all(block and len(block) <= BUDGET for block in blocks) and sent_safety == list(range(1, len(sent_safety) + 1))
           and 0 < len(sent_safety) < 80 and f"NOT COMPLETE: {80 - len(sent_safety)} safety rules and 1 other" in blocks[1]
           and SAFETY_HEADING in blocks[0],
           [len(block or "") for block in blocks] + [len(sent_safety), (blocks[1] or "")[-200:]])
    # Both closing lines fit whatever room the safety rules leave: rule lengths are swept so every remainder occurs.
    changes = [f"{MARKER} rule {n} changed: " + "w" * 300 for n in range(40)]
    saved_rules, longest_prompt, both = many.universal_rules, 0, False
    try:
        for size in range(150, 420):
            many.universal_rules = lambda safety=False, size=size: (
                [(f"5afe{n:08x}", "s" * size) for n in range(60)] if safety else [])
            crowded = many.prompt_line([], changes)
            longest_prompt = max(longest_prompt, len(crowded))
            both = both or ("NOT COMPLETE" in crowded and "More rules changed than fit here" in crowded)
    finally:
        many.universal_rules = saved_rules
    expect("prompt_closing_lines_both_fit", longest_prompt <= BUDGET and both, [longest_prompt, both])
    expect("prompt_safety_rules_within_budget", len(prompt) <= BUDGET and 0 < in_prompt < 80
           and f"NOT COMPLETE: {80 - in_prompt} more safety rules" in prompt, [len(prompt), in_prompt])

    tight = work / "tight"
    rules_file(tight, 30)
    (tight / "context" / "UNIVERSAL.md").write_text("# Universal\n\n## Entries\n\n", encoding="utf-8")
    ttl = task_list.TaskList(tight)
    tight_id = ttl.run({"action": "add", "text": "Tight task", "origin": origin, "target": "docs/a.md", **base})["id"]
    ttl.run({"action": "start", "id": tight_id, "harness": "claude", "session": "T", "next": "n", "checkpoint": None,
             "switch": None})
    ttl.run({"action": "step", "id": tight_id, "harness": "claude", "session": "T", "text": "s", "next": "n",
             "files": None, "pending": [pad("pending", n, 400) for n in range(12)],
             "questions": [pad("question", n, 400) for n in range(8)]})
    parts = state_parts(tight, "T", "startup")
    left = json.loads(task_list.state_file(tight, "claude", "T").read_text(encoding="utf-8"))["sent"][-1]["left"]
    lines = parts[0].split("\n")
    expect("detail_cut_is_counted_and_named", max(map(len, parts)) <= BUDGET and left.get("pending items", 0) > 0
           and "owner rules" not in left and f"{left.get('pending items')} pending item" in lines[1]
           and f'"id": "{tight_id}"' in lines[1] and "in force whether sent or not" not in lines[1]
           and "NOT COMPLETE" not in lines[1] and "Not sent, because these two blocks were full" in lines[1]
           and sum(pad("pending", n, 400) in "\n".join(parts) for n in range(12)) == 12 - left.get("pending items", 0),
           [left, lines[1]])

    # With one entry left out, the notice names it in the singular. Shorten the pending list until exactly one is cut.
    second_line = None
    for count in range(11, 0, -1):
        ttl.run({"action": "step", "id": tight_id, "harness": "claude", "session": "T", "text": "s", "next": "n",
                 "files": None, "pending": [pad("pending", n, 400) for n in range(count)], "questions": None})
        parts = state_parts(tight, "T", "startup")
        left = json.loads(task_list.state_file(tight, "claude", "T").read_text(encoding="utf-8"))["sent"][-1]["left"]
        if left == {"pending items": 1}:
            second_line = parts[0].split("\n")[1]
            break
    expect("cut_notice_singular_for_one", second_line is not None and "full: 1 pending item. For" in second_line,
           second_line)

    hook("codex", "SessionStart", "B", "state", source="startup")
    tl.run({"action": "start", "id": t1, "harness": "claude", "session": "A", "next": "edit a", "checkpoint": None,
            "switch": None})
    tl.run({"action": "start", "id": t2, "harness": "codex", "session": "B", "next": "edit b", "checkpoint": None,
            "switch": None})
    out, _ = hook("claude", "UserPromptSubmit", "A", prompt="go on")
    expect("prompt_line_names_own_task", f"[{t1}] Task one" in ctx(out) and "Task two" not in ctx(out), ctx(out))
    expect("prompt_sends_safety_rules_first", in_order(ctx(out), f"{MARKER} {SAFETY_HEADING}",
           "- 5afe5afe0001: Ask before any install.", "- 5afe5afe0002: Explain the risk first.", f"[{t1}] Task one"),
           ctx(out))
    # A safety rule not tagged runtime is announced when it is withdrawn, and again when it comes back.
    safety_doc = root / "context" / "UNIVERSAL_safety.md"
    kept_safety = safety_doc.read_text(encoding="utf-8")
    safety_doc.write_text("\n".join(line for line in kept_safety.split("\n") if "5afe5afe0001" not in line),
                          encoding="utf-8")
    out, _ = hook("claude", "UserPromptSubmit", "A", prompt="go on")
    withdrawn = ctx(out)
    safety_doc.write_text(kept_safety, encoding="utf-8")
    out, _ = hook("claude", "UserPromptSubmit", "A", prompt="go on")
    expect("prompt_announces_safety_rule_withdrawn", "The universal rule 5afe5afe0001 was withdrawn." in withdrawn
           and "New universal rule 5afe5afe0001: Ask before any install." in ctx(out)
           and "5afe5afe0002" not in withdrawn.split(SAFETY_HEADING, 1)[0], [withdrawn, ctx(out)])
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
    changing = [("claude", "Bash", "git status && git push"), ("claude", "PowerShell", "& git commit -m x"),
                ("claude", "Monitor", "git fetch"), ("claude", "Bash", "gh pr create --draft"),
                ("codex", "Bash", "$x = git push"), ("codex", "Bash", "X=1 git push")]
    outs = [hook(h, "PreToolUse", "A" if h == "claude" else "B", tool_name=t, tool_input={"command": c})[0]
            for h, t, c in changing]
    said = [(o.get("hookSpecificOutput") or {}).get("permissionDecisionReason", "") for o in outs]
    expect("git_changes_denied", all(denied(o) for o in outs) and "git push is not" in said[0]
           and all("Give the owner the exact command" in text for text in said),
           [c for (_, _, c), o in zip(changing, outs) if not denied(o)])
    reading = [("claude", "Bash", "git status; gh pr view 4"), ("claude", "PowerShell", "$x = git log -1"),
               ("codex", "Bash", "git diff"), ("claude", "Read", "git push"), ("claude", "Bash", None)]
    outs = [hook(h, "PreToolUse", "A" if h == "claude" else "B", tool_name=t, tool_input={"command": c})
            for h, t, c in reading]
    expect("git_reads_allowed", not any(denied(o) or code for o, code in outs), outs)
    allowed = [run_hook(root, h, None, json.dumps({
        "hook_event_name": "PreToolUse", "session_id": "A" if h == "claude" else "B", "cwd": str(root), "tool_name": t,
        "tool_input": {"command": c}}), git_changes=True)[0] or {} for h, t, c in changing + [heredocs[0]]]
    expect("git_changes_allowed_when_told", [denied(o) for o in allowed] == [False] * len(changing) + [True],
           [denied(o) for o in allowed])
    hook("claude", "PostToolUse", "A", tool_name="Write", tool_input={"file_path": str(root / "docs" / "a.md")})
    hook("claude", "PostToolUse", "A", tool_name="Write", tool_input={"file_path": str(root / "work" / "x.md")})
    # The shared research store is outside the project: an edit there is skipped, one beside it is recorded.
    store, beside = work / "RESEARCH", work / "RESEARCH-notes"
    saved = os.environ.get("RESEARCH")
    os.environ["RESEARCH"] = str(store)
    try:
        hook("claude", "PostToolUse", "A", tool_name="Write",
             tool_input={"file_path": str(store / "studies" / "s" / "SUMMARY_x.md")})
        hook("claude", "PostToolUse", "A", tool_name="Write", tool_input={"file_path": str(beside / "n.md")})
        store.mkdir(exist_ok=True)   # a link in the store that leads into the project: the edit is the project's
        (root / "docs").mkdir(exist_ok=True)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(root / "docs"), str(store / "linked"))
        else:
            (store / "linked").symlink_to(root / "docs", target_is_directory=True)
        hook("claude", "PostToolUse", "A", tool_name="Write", tool_input={"file_path": str(store / "linked" / "b.md")})
        os.environ["RESEARCH"] = str(root.parent)   # a store that holds the project: only what is beside the project is the store's
        for edited in (root / "docs" / "c.md", root.parent / "studies" / "SUMMARY_y.md"):
            hook("claude", "PostToolUse", "A", tool_name="Write", tool_input={"file_path": str(edited)})
        os.environ["RESEARCH"] = str(root / "docs" / "store")   # and a store inside the project
        hook("claude", "PostToolUse", "A", tool_name="Write", tool_input={"file_path": str(root / "docs" / "store" / "SUMMARY_z.md")})
    finally:
        if saved is None:
            os.environ.pop("RESEARCH", None)
        else:
            os.environ["RESEARCH"] = saved
    state = json.loads(task_list.state_file(root, "claude", "A").read_text(encoding="utf-8"))
    expect("post_tool_records_tracked_only", [w["path"] for w in state["writes"]]
           == ["docs/a.md", str(beside / "n.md"), "docs/b.md", "docs/c.md"],
           state["writes"])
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
    # Every file a task lists is guarded, past the ones its hook block names.
    listed = [f"docs/listed_{k}.md" for k in range(task_list.FILES_SHOWN)] + ["docs/listed_last.md"]
    tl.run({"action": "step", "id": t1, "harness": "claude", "session": "A", "text": "listed", "next": "n",
            "files": listed, "pending": None, "questions": None})
    out, _ = hook("codex", "PreToolUse", "B", tool_name="apply_patch",
                  tool_input={"command": patch.replace("docs/a.md", "docs/listed_last.md")})
    expect("warns_about_every_listed_file", "lists it in its task" in ctx(out), ctx(out))
    out, _ = hook("claude", "SessionStart", "A", "state", source="resume")
    expect("files_block_names_shown_and_counts_rest", "The task's files, and 1 more in context/TASKS.json:" in ctx(out)
           and "docs/listed_last.md" not in ctx(out), ctx(out))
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
    # Debrief delivery: the entries that name a file arrive with its read or edit, once per session.
    (root / "src").mkdir()
    store, other_file = root / "src" / "store.py", root / "src" / "other.py"
    store.write_bytes(b"STORE = {}\n")
    other_file.write_bytes(b"OTHER = 1\n")
    sha = hashlib.sha256(store.read_bytes()).hexdigest()[:16]

    def record(name, kind, entries):
        lines = [f'- <!-- {json.dumps(meta)} --> {text}' for meta, text in entries]
        (root / "context" / name).write_text(f'---\nDocument Type: "{kind}"\n---\n\n# {kind}\n\n## Entries\n\n'
                                             + "\n".join(lines) + "\n", encoding="utf-8")
    record("DEBRIEF.md", "debrief", [
        ({"id": "de0000000001", "path": ".", "kind": "root-cause", "status": "current", "date": "2026-12-12",
          "codebase": ["src/store.py"], "hashes": [sha]}, "The store loses writes without its lock."),
        ({"id": "de0000000002", "path": ".", "kind": "dead-end", "status": "superseded", "date": "2026-12-12",
          "codebase": ["src/store.py"], "hashes": [sha]}, "A superseded finding.")])
    record("GOTCHA.md", "gotcha", [({"id": "90000000000a", "path": ".", "status": "solved", "date": "2026-12-12",
                                     "codebase": ["src/store.py"]}, "Read the store before editing it.")])
    record("BLOCKERS.md", "blockers", [
        ({"id": "b0000000000b", "path": ".", "status": "solved", "date": "2026-12-12", "codebase": ["src/store.py"]},
         "A solved blocker."),
        ({"id": "b0000000000c", "path": ".", "status": "open", "date": "2026-12-12", "codebase": ["src/other.py"]},
         "The other module fails to import.")])
    record("FEATURES.md", "features", [({"id": "fe0000000001", "path": ".", "status": "done", "date": "2026-12-12",
                                         "codebase": ["src/store.py"]}, "Not a delivered record.")])
    out, _ = hook("claude", "PreToolUse", "D", tool_name="Read", tool_input={"file_path": str(store)})
    first = ctx(out)
    expect("delivery_sends_entries_for_file", "de0000000001 (root-cause, 2026-12-12): The store loses writes" in first
           and "gotcha 90000000000a (solved" in first and "src/store.py by earlier AI sessions" in first, first)
    expect("delivery_skips_other_records", not any(i in first for i in ("de0000000002", "b0000000000b", "b0000000000c",
                                                                        "fe0000000001", "has changed")), first)
    out, _ = hook("claude", "PreToolUse", "D", tool_name="Edit", tool_input={"file_path": "src/store.py"})
    expect("delivery_once_per_session", "de0000000001" not in ctx(out), ctx(out))
    store.write_bytes(b"STORE = {1: 2}\n")
    out, _ = hook("claude", "PreToolUse", "D2", tool_name="Read", tool_input={"file_path": str(store)})
    expect("delivery_warns_changed_file", "de0000000001" in ctx(out) and "src/store.py has changed since" in ctx(out),
           ctx(out))
    # Two files of one entry changed to the same bytes are two changes: the second is sent too.
    pair_a, pair_b = root / "src" / "pair_a.py", root / "src" / "pair_b.py"
    pair_a.write_bytes(b"A = 1\n")
    pair_b.write_bytes(b"B = 1\n")
    record("DEBRIEF.md", "debrief", [
        ({"id": "de0000000001", "path": ".", "kind": "root-cause", "status": "current", "date": "2026-12-12",
          "codebase": ["src/store.py"], "hashes": [sha]}, "The store loses writes without its lock."),
        ({"id": "de0000000003", "path": ".", "kind": "co-change", "status": "current", "date": "2026-12-12",
          "codebase": ["src/pair_a.py", "src/pair_b.py"],
          "hashes": [hashlib.sha256(p.read_bytes()).hexdigest()[:16] for p in (pair_a, pair_b)]},
         "The two pair files change together.")])
    hook("claude", "PreToolUse", "D4", tool_name="Read", tool_input={"file_path": str(pair_a)})
    pair_a.write_bytes(b"SAME = 1\n")
    out, _ = hook("claude", "PreToolUse", "D4", tool_name="Read", tool_input={"file_path": str(pair_a)})
    first_change = ctx(out)
    pair_a.write_bytes(b"A = 1\n")
    pair_b.write_bytes(b"SAME = 1\n")
    out, _ = hook("claude", "PreToolUse", "D4", tool_name="Read", tool_input={"file_path": str(pair_b)})
    expect("delivery_keyed_by_file_and_hash", "src/pair_a.py has changed since" in first_change
           and "src/pair_b.py has changed since" in ctx(out), [first_change, ctx(out)])
    # An entry naming a link inside the project reaches a call on its target, and one naming the target a call on the link.
    kept_debrief = (root / "context" / "DEBRIEF.md").read_bytes()
    alias = root / "alias"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(root / "src"), str(alias))
    else:
        alias.symlink_to(root / "src", target_is_directory=True)
    record("DEBRIEF.md", "debrief", [
        ({"id": "de0000000005", "path": ".", "kind": "root-cause", "status": "current", "date": "2026-12-12",
          "codebase": ["alias/pair_a.py"]}, "Named through the link."),
        ({"id": "de0000000006", "path": ".", "kind": "root-cause", "status": "current", "date": "2026-12-12",
          "codebase": ["src/pair_b.py"]}, "Named at the target.")])
    out, _ = hook("claude", "PreToolUse", "D5", tool_name="Read", tool_input={"file_path": str(pair_a)})
    through_link = ctx(out)
    out, _ = hook("claude", "PreToolUse", "D5", tool_name="Read", tool_input={"file_path": str(alias / "pair_b.py")})
    expect("delivery_matches_resolved_paths", "de0000000005" in through_link and "de0000000006" in ctx(out),
           [through_link, ctx(out)])
    if os.name == "nt":
        os.rmdir(alias)
    else:
        alias.unlink()
    (root / "context" / "DEBRIEF.md").write_bytes(kept_debrief)
    # A file that changes back to a hash reported before, after a read at the recorded hash, is reported again.
    kept_pair = pair_a.read_bytes()
    pair_a.write_bytes(b"A = 1\n")
    record("DEBRIEF.md", "debrief", [
        ({"id": "de0000000007", "path": ".", "kind": "root-cause", "status": "current", "date": "2026-12-12",
          "codebase": ["src/pair_a.py"], "hashes": [hashlib.sha256(b"A = 1\n").hexdigest()[:16]]}, "Seen at each hash.")])
    seen_reads = []
    for content in (b"A = 1\n", b"X = 1\n", b"A = 1\n", b"X = 1\n", b"X = 1\n"):
        pair_a.write_bytes(content)
        out, _ = hook("claude", "PreToolUse", "D7", tool_name="Read", tool_input={"file_path": str(pair_a)})
        seen_reads.append(("de0000000007" in ctx(out), "has changed" in ctx(out)))
    expect("delivery_reports_a_change_back_again", seen_reads == [(True, False), (True, True), (False, False),
                                                                  (True, True), (False, False)], seen_reads)
    # A hash read while its entry waits for room is still observed: with two entries on one file and room for one
    # per Codex call, a return to an earlier hash is reported once the waiting entry goes.
    entries_on_a = [({"id": f"de00000000e{n}", "path": ".", "kind": "root-cause", "status": "current",
                      "date": "2026-12-12", "codebase": ["src/pair_a.py"],
                      "hashes": [hashlib.sha256(b"A = 1\n").hexdigest()[:16]]}, f"entry e{n} " + "\u00e9" * 200)
                    for n in (1, 2)]
    record("DEBRIEF.md", "debrief", entries_on_a)
    patch_a = {"command": "*** Begin Patch\n*** Update File: src/pair_a.py\n*** End Patch\n"}
    waits = []
    for content in (b"X = 1\n", b"X = 1\n", b"Y = 1\n", b"X = 1\n", b"X = 1\n"):
        pair_a.write_bytes(content)
        sent_now = ctx(hook("codex", "PreToolUse", "WAIT", tool_name="apply_patch", tool_input=patch_a)[0])
        waits.append(tuple(f"de00000000e{n}" in sent_now for n in (1, 2)))
    expect("delivery_observes_a_hash_while_its_entry_waits",
           waits == [(True, False), (False, True), (True, False), (True, False), (False, True)], waits)
    # An entry that fits at its recorded hash but not with the change note is named once for the changed hash: the
    # same bytes read again send nothing.
    def fits(length: int, session: str) -> bool:
        record("DEBRIEF.md", "debrief", [({"id": "de00000000f1", "path": ".", "kind": "root-cause", "status": "current",
                                           "date": "2026-12-12", "codebase": ["src/pair_a.py"],
                                           "hashes": [hashlib.sha256(b"A = 1\n").hexdigest()[:16]]}, "n" * length)])
        sent_now = ctx(hook("claude", "PreToolUse", session, tool_name="Read", tool_input={"file_path": str(pair_a)})[0])
        return "de00000000f1 (root-cause" in sent_now
    pair_a.write_bytes(b"A = 1\n")
    low, high = 100, DELIVER_BUDGET
    while high - low > 1:   # the longest text sent whole at the recorded hash
        middle = (low + high) // 2
        low, high = (middle, high) if fits(middle, f"FIT{middle}") else (low, middle)
    fits(low, "NOTE")
    pair_a.write_bytes(b"X = 1\n")
    named = [ctx(hook("claude", "PreToolUse", "NOTE", tool_name="Read", tool_input={"file_path": str(pair_a)})[0])
             for _ in range(2)]
    expect("too_long_notice_once_per_hash", "de00000000f1: too long to send here" in named[0]
           and "de00000000f1" not in named[1], [low, named[0][-200:], named[1][-200:]])
    pair_a.write_bytes(kept_pair)
    (root / "context" / "DEBRIEF.md").write_bytes(kept_debrief)
    out, _ = hook("codex", "PreToolUse", "E", tool_name="apply_patch",
                  tool_input={"command": "*** Begin Patch\n*** Update File: src/other.py\n@@\n-x\n+y\n*** End Patch\n"})
    expect("delivery_on_codex_patch", "blocker b0000000000c (open" in ctx(out), ctx(out))
    out, _ = hook("codex", "PreToolUse", "E2", tool_name="Bash", tool_input={"command": "cat src/store.py"})
    expect("delivery_not_on_shell", "de0000000001" not in ctx(out), ctx(out))
    hook("claude", "SessionStart", "D", "state", source="compact")
    out, _ = hook("claude", "PreToolUse", "D", tool_name="Read", tool_input={"file_path": str(store)})
    expect("delivery_again_after_compaction", "de0000000001" in ctx(out) and not denied(out), ctx(out))
    # Codex carries at most CODEX_CALL_LIMIT bytes with a call: two-byte text counts double, an entry that fits waits
    # for the next call, and one longer than any call is named instead.
    saved_debrief = (root / "context" / "DEBRIEF.md").read_bytes()
    record("DEBRIEF.md", "debrief", [
        ({"id": f"de00000000c{n}", "path": ".", "kind": "root-cause", "status": "current", "date": "2026-12-12",
          "codebase": ["src/store.py"]}, f"entry {n} " + "é" * size) for n, size in ((1, 300), (2, 300), (3, 700))])
    patch = {"command": "*** Begin Patch\n*** Update File: src/store.py\n*** End Patch\n"}
    first = ctx(hook("codex", "PreToolUse", "CX", tool_name="apply_patch", tool_input=patch)[0])
    second = ctx(hook("codex", "PreToolUse", "CX", tool_name="apply_patch", tool_input=patch)[0])
    claude_once = ctx(hook("claude", "PreToolUse", "CC", tool_name="Edit", tool_input={"file_path": str(store)})[0])
    (root / "context" / "DEBRIEF.md").write_bytes(saved_debrief)
    expect("codex_call_within_its_limit",
           len(first.encode("utf-8")) <= CODEX_CALL_LIMIT and len(second.encode("utf-8")) <= CODEX_CALL_LIMIT
           and "entry 1 " in first and "entry 2 " not in first and "de00000000c3: too long to send here" in second
           and "entry 2 " in second and "entry 3 " not in first + second
           and all(f"entry {n} " in claude_once for n in (1, 2, 3)),
           [len(first.encode("utf-8")), len(second.encode("utf-8")), first[-200:], second[-200:]])
    # The guards' warnings fit the call too: those that do not are counted in a closing line.
    crowded = Hooks(root, "codex", {"session_id": "FW", "hook_event_name": "PreToolUse", "tool_name": "apply_patch",
                                    "tool_input": {"command": "*** Begin Patch\n*** Update File: docs/none.md\n*** End Patch\n"}})
    crowded.gate = lambda: None
    crowded.guards = lambda: {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "\n".join(
        f"{MARKER} docs/f{k}.md: codex session other changed it at 10:00. That session is active; read the file's "
        "current content before editing it." for k in range(25))}}
    fitted = ctx(crowded.pre_tool() or {})
    expect("guard_warnings_fit_the_call", len(fitted.encode("utf-8")) <= CODEX_CALL_LIMIT and "docs/f0.md" in fitted
           and "more warnings left out to fit this call" in fitted and "docs/f24.md" not in fitted,
           [len(fitted.encode("utf-8")), fitted[-200:]])
    # A folder named like a document never keeps the other documents' entries back.
    (root / "context" / "notes.md").mkdir()
    out, code = hook("claude", "PreToolUse", "DIR", tool_name="Read", tool_input={"file_path": str(store)})
    (root / "context" / "notes.md").rmdir()
    expect("delivery_past_a_folder_named_md", code == 0 and "de0000000001" in ctx(out), ctx(out))
    # A corrected entry keeps its id and is sent again to a session that got the original.
    hook("claude", "PreToolUse", "REV", tool_name="Read", tool_input={"file_path": str(store)})
    original = (root / "context" / "DEBRIEF.md").read_text(encoding="utf-8")
    (root / "context" / "DEBRIEF.md").write_text(original.replace("loses writes without its lock",
                                                                  "loses writes without its lock or its retry"),
                                                 encoding="utf-8")
    out, _ = hook("claude", "PreToolUse", "REV", tool_name="Read", tool_input={"file_path": str(store)})
    (root / "context" / "DEBRIEF.md").write_text(original, encoding="utf-8")
    expect("corrected_entry_sent_again", "or its retry" in ctx(out), ctx(out))
    # An entry that fits an empty delivery but not beside its header is named, not left to block every later call;
    # what is sent stays within the delivery allowance; Codex names files in bytes.
    record("DEBRIEF.md", "debrief", [
        ({"id": "de00000000d1", "path": ".", "kind": "root-cause", "status": "current", "date": "2026-12-12",
          "codebase": ["src/store.py"]}, "long " + "z" * 2800),
        ({"id": "de00000000d2", "path": ".", "kind": "root-cause", "status": "current", "date": "2026-12-12",
          "codebase": ["src/store.py"]}, "short entry after the long one"),
        ({"id": "de00000000d3", "path": ".", "kind": "root-cause", "status": "current", "date": "2026-12-12",
          "codebase": ["\U0001f600" * 80 + ".py"]}, "entry about a file with a wide name")])
    once = ctx(hook("claude", "PreToolUse", "BIG", tool_name="Read", tool_input={"file_path": str(store)})[0])
    again = ctx(hook("claude", "PreToolUse", "BIG", tool_name="Read", tool_input={"file_path": str(store)})[0])
    wide = Hooks(root, "codex", {"session_id": "W", "tool_name": "apply_patch"})
    wide.edited_paths = lambda: [root / ("\U0001f600" * 80 + ".py")]
    wide_block = wide.delivery(CODEX_CALL_LIMIT) or ""
    (root / "context" / "DEBRIEF.md").write_bytes(saved_debrief)
    expect("delivery_names_what_no_call_can_carry",
           "de00000000d1: too long to send here" in once and "short entry after the long one" in once
           and len(once) <= DELIVER_BUDGET and "long zzz" not in once + again and again == "",
           [len(once), once[-300:], again[:200]])
    expect("codex_header_names_counted_in_bytes", "1 files in this call" in wide_block
           and "a file with a wide name" in wide_block
           and len(wide_block.encode("utf-8")) <= CODEX_CALL_LIMIT, [len(wide_block.encode("utf-8")), wide_block[:200]])
    (root / "context" / "DEBRIEF.md").write_text('---\nDocument Type: "debrief"\n---\n\n- <!-- {broken --> x\n',
                                                 encoding="utf-8")
    out, code = hook("claude", "PreToolUse", "D3", tool_name="Read", tool_input={"file_path": str(store)})
    expect("delivery_skips_unreadable_line", code == 0 and "gotcha 90000000000a" in ctx(out), ctx(out))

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
    parser.add_argument("--part", choices=STATE_PARTS + (CHECKPOINT_PART,) + RULES_PARTS)
    parser.add_argument("--allow-git-changes", action="store_true",
                        help="let agents run Git and gh commands that change something")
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
    output, code = run_hook(args.project_root.resolve(), args.harness, args.part, raw, args.allow_git_changes)
    if output:
        sys.stdout.write(json.dumps(output, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
