#!/usr/bin/env python3
"""Keep a project's task list, context/TASKS.json, one JSON call at a time.

Usage:
  python tasks.py --project-root <root> [--input <call.json>]   one call, on stdin or in the file
  python tasks.py --schema                                      every action's fields
  python tasks.py --self-test --work <empty folder>             run every action on throwaway sample data

Each task holds its origin (the owner's message, checked word for word against the session log), its target, what the
approval allows and excludes, an optional check command, its state, the session that claims it, its steps, next action,
pending work, open questions and files, and a history of every change with the session that made it. Only this script
writes the list: it takes a lock file beside the list and writes each change to a temporary file that then replaces the
list in one step, so Claude Code and Codex sessions can call it at the same time. Sessions are named by harness and
session id, which context_hooks.py states at the start of every session. A session is active while its hook state shows
events within the last ACTIVE_HOURS hours and no session end. The script starts a child process only to run a task's
check command, hidden, without a shell. A check may run Git only for a read-only subcommand, such as status, diff, log
or rev-parse; a Git command that could change anything is refused. Replies are one JSON object; a refusal names the
field and the fix, and the exit code is 1.
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

TOOL_MAP = {
    "tags": ["implementation", "runtime"],
    "lint": "none",
    "usage": "references/context_management/tasks.md",
    "skill": "context-management-with-markdown",
    "project": True,
}
STATES = ("queued", "in progress", "blocked", "verified", "dropped")
HARNESSES = ("claude", "codex")
# The variable each harness sets in its tool shells to the session's id, read when a call leaves session out.
SESSION_VARIABLES = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID"}
BLOCK_KINDS = ("owner", "blocker", "dependency")
ACTIVE_HOURS = 2
CHECK_TIMEOUT = 600
# The Git subcommands a check may run, each of which only reads. Any other subcommand is refused, since it could
# change a repository, its configuration or another file. git_guard.py holds every agent's shell to the same list.
READ_ONLY_GIT = frozenset({
    "annotate", "blame", "cat-file", "check-attr", "check-ignore", "check-ref-format", "cherry", "count-objects",
    "describe", "diff", "diff-files", "diff-index", "diff-tree", "for-each-ref", "grep", "log", "ls-files",
    "ls-remote", "ls-tree", "merge-base", "name-rev", "range-diff", "rev-list", "rev-parse", "shortlog", "show",
    "show-branch", "show-ref", "status", "var", "verify-commit", "verify-tag", "version", "whatchanged"})
# The options a check may give Git before the subcommand, besides -C <folder>. Any other is refused: -c, --config-env
# and --exec-path, for example, can make Git run another program.
GIT_GLOBAL_FLAGS = frozenset({"--no-pager", "-P", "--no-optional-locks", "--literal-pathspecs", "--glob-pathspecs",
                              "--noglob-pathspecs", "--icase-pathspecs", "--no-replace-objects", "--bare"})
GIT_GLOBAL_VALUES = ("--git-dir=", "--work-tree=", "--namespace=")
# Subcommand options that make Git run another program: grep's pager, ls-remote's upload-pack under its two names, and
# the diff drivers and text converters a repository's settings name. Git also takes some of them cut short.
GIT_RUNS_PROGRAM = ("--open-files-in-pager", "--upload-pack", "--ext-diff", "--textconv")
GIT_BLOCKS = 3   # the version of the Git blocks: raise it here and in check_hooks.py, context_hooks.py and git_guard.py together, see check_hooks.py
GREP_PAGER = re.compile(r"-[^-efmABC]*O")   # -O alone or in a group such as -nO; e, f, m, A, B and C end a group
GREP_VALUE = re.compile(r"-[^-efmABCO]*[ef]")   # -e or -f, alone or ending a group: the next argument is its value
LOG_VALUES = ("--grep", "--author", "--committer")   # the same for git log: a text to look for
MARKER = "[context hooks]"
LIST_FILE = "TASKS.json"
ARCHIVE_FILE = "TASKS_archive.json"
OVERFLOW_DIR = "TASKS_overflow"   # one <task id>.jsonl per task: what its record no longer holds, word for word
# How many entries of each growing field a task's record keeps. The rest are in the task's overflow file.
KEPT = {"progress": 20, "history": 40, "pending": 12, "questions": 8}
# A task keeps every file it lists, since the edit guard warns other sessions about each one; the hooks' blocks name
# this many and count the rest.
FILES_SHOWN = 30
LOG_FIELDS = ("progress", "history")
DEBRIEF_TOOL = None   # debrief.py, loaded when a verify first reads the debrief documents

SCHEMA = {
    "add": {"action": "add", "text": "the work in a few words, one line", "origin": {"one of": [
        {"log": "the session log's absolute path", "line": "the line of the owner's message, counting from 1",
         "words": "an exact excerpt of that message, one line of at most 200 characters"},
        {"parent": "the id of the task this one was split from"}]},
        "target": "the concrete thing the work changes: files, a folder, a record or a service",
        "allowed": ["what the owner's approval covers, one line each"],
        "excluded": ["what it leaves out, one line each; [] when the owner named nothing"],
        "check": "null, or a command as a list of arguments whose exit code 0 shows the work is done",
        "depends_on": ["ids of tasks that must be verified first"], "links": ["project-relative paths"],
        "position": "optional: the place in the priority order, counting from 1; the end when left out"},
    "start": {"action": "start", "id": "the task's id, or null for the first ready task", "harness": list(HARNESSES),
              "session": "optional: the session id the hook block states; left out or null, the id in "
              "CLAUDE_CODE_SESSION_ID for claude or CODEX_THREAD_ID for codex", "next": "the next action, one line",
              "checkpoint": "null or a project-relative path", "switch": "null, or the reason for pausing this "
              "session's other task in progress",
              "handover": "optional: null, or the owner's message handing this session a task that another active "
              "session holds, as {log, line, words}"},
    "step": {"action": "step", "id": "", "harness": list(HARNESSES), "session": "", "text": "what was done, one line",
             "next": "the next action, one line", "files": "null to keep, or the list of files changed",
             "pending": "null to keep, or the list of pending items", "questions": "null to keep, or the list of "
             "open questions for the owner"},
    "block": {"action": "block", "id": "", "harness": list(HARNESSES), "session": "", "kind": list(BLOCK_KINDS),
              "reason": "one line", "blocker_id": "a BLOCKERS.md id for kind blocker, else null"},
    "unblock": {"action": "unblock", "id": "", "harness": list(HARNESSES), "session": "", "next": "one line",
                "origin": "for kind owner, the owner's answer as {log, line, words}; else null"},
    "verify": {"action": "verify", "id": "", "harness": list(HARNESSES), "session": "",
               "evidence": "null when the task has a check; else a project-relative file newer than the start",
               "debrief": "the ids of the DEBRIEF.md entries this task recorded with debrief.py, or one line saying "
               "why it learned nothing about the code that the code does not show"},
    "drop": {"action": "drop", "id": "", "origin": "the owner's message withdrawing it, as {log, line, words}"},
    "move": {"action": "move", "id": "", "position": "the place in the priority order, counting from 1", "reason": "one line"},
    "relink": {"action": "relink", "id": "", "links": ["project-relative paths that exist"], "reason": "one line"},
    "list": {"action": "list", "state": "null for every task, or one of " + ", ".join(STATES)},
    "show": {"action": "show", "id": ""},
    "check": {"action": "check"},
    "archive": {"action": "archive", "days": "verified and dropped tasks unchanged for this many days move to "
                + ARCHIVE_FILE},
    "migrate": {"action": "migrate", "from": "a project-relative ready list, such as context/READY.json; only "
                "into an empty task list"},
}
SCHEMA["step"]["checkpoint"] = "optional: attach a checkpoint or correct a handwritten or invalid path"
SCHEMA["unblock"]["checkpoint"] = "optional: correct the blocked task's checkpoint when resuming"
FIELDS = {name: set(spec) - {"action"} for name, spec in SCHEMA.items()}
OPTIONAL = {"add": {"position"}, "start": {"handover", "session"}, "step": {"session", "checkpoint"}, "block": {"session"},
            "unblock": {"session", "checkpoint"}, "verify": {"session"}}


class Refusal(Exception):
    def __init__(self, code, message, field=None, fix=None):
        super().__init__(message)
        self.code, self.message, self.field, self.fix = code, message, field, fix


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def new_claim(who) -> dict:
    """A session's claim on a task: its harness, session, start time and a token of its own, so a claim made again in
    the same millisecond is still another claim."""
    return {"harness": who["harness"], "session": who["session"], "at": now(), "token": secrets.token_hex(8)}


def claim_identity(item):
    """What tells a task's claim from any other: its token, or for a claim made before tokens, its start time."""
    claim = item.get("claim") or {}
    return claim.get("token") or claim.get("at")


def when(text):
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


def safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(name))[:100]


def checkpoint_inside(root: Path, chosen: str, *, stored=False) -> bool:
    try:
        path = Path(chosen)
        return (not path.anchor or (stored and path.is_absolute())) and root.resolve() in (root / path).resolve().parents
    except (TypeError, ValueError, OSError, RuntimeError):
        return False


def same_file(first: Path, second: Path) -> bool:
    """Whether two paths name one file: the same path once links are resolved, or one file under two names, such as
    a hard link. Checked whenever a checkpoint is claimed, written or sent, since links can change between those."""
    if first.resolve() == second.resolve():
        return True
    try:
        return os.path.samefile(first, second)
    except OSError:   # one of them does not exist: two names for nothing are not one file
        return False


def state_file(root: Path, harness: str, session: str) -> Path:
    return root / "work" / "hooks" / "state" / f"{harness}_{safe(session)}.json"


def session_status(root: Path, harness: str, session: str, fallback=None) -> str:
    """active, ended, stale or unknown, from the session's hook state; fallback is a time to judge an unknown one."""
    path = state_file(root, harness, session)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if data:
        if data.get("ended_at"):
            return "ended"
        last = when(data.get("last_event_at"))
        if last and datetime.now().astimezone() - last < timedelta(hours=ACTIVE_HOURS):
            return "active"
        return "stale"
    seen = when(fallback)
    if seen and datetime.now().astimezone() - seen < timedelta(hours=ACTIVE_HOURS):
        return "active"
    return "unknown"


def hold_lock(handle: int) -> bool:
    """Take the operating system's lock on an open file without waiting; True when this handle now holds it. The
    system drops the lock when the process ends, so a call that stops never leaves it held."""
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def lock_named(handle: int, path: Path) -> bool:
    """Whether the name still leads to the file this handle has open."""
    try:
        return os.path.samestat(os.fstat(handle), os.stat(path))
    except OSError:
        return False


def release_lock(handle: int, lock: Path) -> None:
    """Drop the lock and remove its name. POSIX removes the name while the lock is still held, so a caller that was
    waiting on the old file finds the name gone and opens it again. Windows cannot remove a file another handle has
    open, so it drops the lock first and leaves the name to the caller that has it open."""
    if os.name == "nt":
        import msvcrt
        with contextlib.suppress(OSError):
            os.lseek(handle, 0, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)
        os.close(handle)
        with contextlib.suppress(OSError):
            lock.unlink()
    else:
        with contextlib.suppress(OSError):
            lock.unlink()
        os.close(handle)


@contextlib.contextmanager
def locked(path: Path, wait=10.0):
    """Hold <path> as a lock: the operating system's, for the whole critical section, dropped when the process ends,
    so it never goes stale and no caller removes another's. The file exists only while a call holds or waits for it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait
    problem = None
    while True:
        try:
            handle = os.open(path, os.O_RDONLY | os.O_CREAT, 0o666)
        except OSError as error:   # on Windows, also a name being removed, until it is gone
            problem, handle = error, None
        if handle is not None:
            if hold_lock(handle) and lock_named(handle, path):
                break
            os.close(handle)   # held by another call, or removed by its holder: open the name again
        if time.monotonic() > deadline:
            if handle is None and problem is not None:
                raise Refusal("busy", f"the lock {path.name} cannot be opened ({problem.strerror or problem})", None,
                              "make its folder writable, then send the call again")
            raise Refusal("busy", f"{path.name} is held by another update", None, "send the call again")
        time.sleep(0.02)
    try:
        yield
    finally:
        release_lock(handle, path)


def debrief_tool():
    """debrief.py from beside this script, loaded once: the reader of the debrief documents."""
    global DEBRIEF_TOOL
    if DEBRIEF_TOOL is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("context_debrief", Path(__file__).resolve().with_name("debrief.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        DEBRIEF_TOOL = module
    return DEBRIEF_TOOL


def write_atomic(path: Path, text: str) -> None:
    """Write beside the target, under a new name each time so that no link waiting there is written through, and replace
    it; on Windows a reader holding the file open delays the replace."""
    temp = path.with_name(f".{os.urandom(8).hex()}.tmp")   # short, since the target's own name can be as long as one may be
    handle = open(temp, "x", encoding="utf-8", newline="\n")   # before the try: a file that is there already is not this call's to delete
    try:
        with handle:
            handle.write(text)
        for attempt in range(60):
            try:
                os.replace(temp, path)
                return
            except PermissionError:
                time.sleep(0.05)
    finally:
        temp.unlink(missing_ok=True)
    raise Refusal("busy", f"{path.name} stayed open in another process", None, "send the call again")


def read_list(path: Path) -> list:
    for attempt in range(40):
        try:
            if not path.exists():
                return []
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise Refusal("damaged", f"{path.name} is not a JSON array", None, "restore it from the recycle area")
            return data
        except PermissionError:
            time.sleep(0.05)
        except ValueError as error:
            raise Refusal("damaged", f"{path.name} is not valid JSON: {error}", None, "restore it from the recycle area")
    raise Refusal("busy", f"{path.name} could not be read", None, "send the call again")


def dump(items) -> str:
    return json.dumps(items, indent=1, ensure_ascii=False) + "\n"


def one_line(value, field, limit=400):
    if not isinstance(value, str) or not value.strip():
        raise Refusal("missing", f"{field} must be text, not empty", field, f"give {field} as one line")
    if len(f"x{value}x".splitlines()) > 1:   # every separator a reader splitting lines would split at
        raise Refusal("lines", f"{field} must be one line", field, "join it into one line")
    if chr(0x2014) in value:
        raise Refusal("em_dash", f"{field} holds an em dash", field, "use a comma or a new sentence")
    if len(value) > limit:
        raise Refusal("long", f"{field} is longer than {limit} characters", field, "shorten it")
    return value.strip()


def line_list(value, field, allow_empty=True):
    if not isinstance(value, list) or (not allow_empty and not value):
        raise Refusal("missing", f"{field} must be a list" + ("" if allow_empty else " with at least one item"),
                      field, f"give {field} as a list of items of one line each")
    return [one_line(item, field) for item in value]


def expand(path_text: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(path_text)))


def content_text(content):
    """The typed text of a Claude Code message's content, a string or a list of parts, or None without any."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = [part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text"]
        return "\n".join(texts) if texts else None
    return None


def codex_text(text: str):
    """Exclude attachment labels, IDE context and dialog questions from task citations."""
    image_labels = re.compile(r"\A(?:\s*<image\b[^>]*>\s*</image>)+\s*")
    text = image_labels.sub("", text)
    if text.lstrip().startswith(("# Files mentioned by the user:", "# Context from my IDE setup:")):
        sections = re.split(r"^## My request(?: for Codex)?:[ \t]*\r?\n", text, flags=re.MULTILINE)
        if len(sections) == 1:
            return None
        text = image_labels.sub("", sections[-1])
    start, end = "<send_user_message_question_reply>", "</send_user_message_question_reply>"
    if text.lstrip().startswith(start):
        body = text.lstrip()[len(start):].lstrip()
        try:
            items, offset = json.JSONDecoder().raw_decode(body)
        except ValueError:
            return None
        if not isinstance(items, list) or not body[offset:].lstrip().startswith(end):
            return None
        answers = [item["answer"] for item in items if isinstance(item, dict) and isinstance(item.get("answer"), str)]
        return "\n\n".join(answers).strip() or None
    return text or None


def owner_text(record: dict):
    """The text of an owner's message in a Claude Code or Codex session log record, or None for anything else."""
    if record.get("type") == "user" and not record.get("isMeta"):
        message = record.get("message") or {}
        if message.get("role") != "user":
            return None
        return content_text(message.get("content"))
    # Claude Code logs a message the owner sends while a turn runs as a queued_command attachment. Task notifications
    # arrive the same way with another origin kind; as in owner-decisions.py, only a human origin, or none, is the owner.
    attachment = record.get("attachment") if record.get("type") == "attachment" else None
    if isinstance(attachment, dict) and attachment.get("type") == "queued_command":
        origin = attachment.get("origin")
        if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
            return None
        return content_text(attachment.get("prompt"))
    payload = record.get("payload")
    if not isinstance(payload, dict):
        return None
    if record.get("type") == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
        # Codex also stores injected instructions as user messages. Only typed parts establish an origin.
        metadata = record.get("metadata", {})
        source = payload.get("internal_chat_message_metadata_passthrough")
        kinds = source.get("content_item_kinds") if isinstance(source, dict) else None
        parts = payload.get("content")
        if (not isinstance(metadata, dict) or metadata.get("inherited_user_message")
                or not isinstance(kinds, list) or "user.text" not in kinds
                or any(kind not in ("user.text", "user.image") for kind in kinds)
                or not isinstance(parts, list)):
            return None
        texts = [p["text"] for p in parts if isinstance(p, dict) and p.get("type") == "input_text"
                 and isinstance(p.get("text"), str)]
        if len(texts) != kinds.count("user.text"):
            return None
        return codex_text("".join(texts))
    if record.get("type") == "event_msg" and payload.get("type") == "user_message":
        return codex_text(payload["message"]) if isinstance(payload.get("message"), str) else None
    return None


def check_origin(origin, field="origin"):
    if not isinstance(origin, dict) or set(origin) != {"log", "line", "words"}:
        raise Refusal("origin", f"{field} must be {{log, line, words}}", field, "name the owner's message by its log line")
    words = one_line(origin["words"], f"{field}.words", 200)
    line = origin["line"]
    if not isinstance(line, int) or line < 1:
        raise Refusal("origin", f"{field}.line must be a whole number from 1", field, "give the log line")
    log = expand(str(origin["log"]))
    if not log.is_file():
        raise Refusal("origin", f"{log} is not on disk", field, "give the session log's absolute path")
    with log.open(encoding="utf-8", errors="replace") as handle:
        for number, text in enumerate(handle, 1):
            if number == 1 and "session_meta" in text:
                try:
                    header = json.loads(text)
                except ValueError:
                    header = None
                if isinstance(header, dict) and header.get("type") == "session_meta":
                    meta = header.get("payload")
                    source = meta.get("source") if isinstance(meta, dict) else None
                    if isinstance(source, dict) and "subagent" in source:
                        raise Refusal("origin", "subagent logs hold no owner messages", field,
                                      "cite the owner's request in the parent session")
            if number == line:
                break
        else:
            raise Refusal("origin", f"{log.name} has no line {line}", field, "give the line of the owner's message")
    try:
        message = owner_text(json.loads(text))
    except ValueError:
        message = None
    if message is None or message.lstrip().startswith(MARKER):
        raise Refusal("origin", f"line {line} of {log.name} is not an owner's message", field,
                      "give the line where the owner's message is recorded")
    squash = lambda s: re.sub(r"\s+", " ", s).strip()
    if squash(words) not in squash(message):
        raise Refusal("origin", f"the words are not in line {line} of {log.name}", field,
                      "copy an exact excerpt of the owner's message")
    return {"log": str(origin["log"]), "line": line, "words": words}


def check_argv(value):
    if value is None:
        return None
    if not isinstance(value, list) or not value or not all(isinstance(a, str) and a for a in value):
        raise Refusal("check", "check must be null or a list of arguments", "check",
                      "give the program and its arguments as a list")
    if Path(value[0]).stem.lower() == "git":
        reason = git_change_reason(value)
        if reason:
            raise Refusal("check", f"a check may run only a read-only Git command: {reason}", "check",
                          "use a read-only Git command such as status, diff, log or rev-parse, or check the result "
                          "another way")
    return value


def git_change_reason(argv):
    """Why a Git command line could change something, or None when it only reads."""
    rest = argv[1:]
    while rest and rest[0].startswith("-"):
        if rest[0] == "-C":
            if len(rest) < 2:
                return "-C names no folder"
            rest = rest[2:]
        elif rest[0] in GIT_GLOBAL_FLAGS or rest[0].startswith(GIT_GLOBAL_VALUES):
            rest = rest[1:]
        else:
            return f"the option {rest[0]} before the subcommand is not on the read-only list"
    if not rest:
        return "it names no subcommand"
    if rest[0] not in READ_ONLY_GIT:
        return f"git {rest[0]} is not a read-only subcommand"
    value = False   # whether this argument is the value of the option before it, such as a pattern
    for arg in rest[1:]:
        if value:
            value = False
            continue
        if arg == "--":
            break
        value = bool(GREP_VALUE.fullmatch(arg)) if rest[0] == "grep" else rest[0] == "log" and arg in LOG_VALUES
        if arg == "--output" or arg.startswith("--output="):
            return f"{arg} writes a file"
        name = arg.split("=", 1)[0]
        # --text only shows a binary file as text, but to cat-file, which has no such option, it is --textconv cut short.
        if ((len(name) > 2 and (name != "--text" or rest[0] == "cat-file") and any(option.startswith(name) for option in GIT_RUNS_PROGRAM))
                or (rest[0] == "ls-remote" and (arg.startswith("-u") or (name.startswith("--e") and "--exec".startswith(name))))
                or (rest[0] == "grep" and GREP_PAGER.match(arg))
                # cat-file's --filters, also cut short, unlike the newer --filter=<spec>, which only leaves objects out
                or (rest[0] == "cat-file" and len(name) > 3 and "--filters".startswith(name) and not arg.startswith("--filter="))):
            return f"{arg} makes Git run another program"
    return None


class TaskList:
    def __init__(self, root: Path):
        self.root = root
        self.path = root / "context" / LIST_FILE
        self.archive = root / "context" / ARCHIVE_FILE
        self.lock = root / "context" / f".{LIST_FILE}.lock"

    def find(self, items, task_id):
        for item in items:
            if item.get("id") == task_id:
                return item
        raise Refusal("unknown", f"no task has id {task_id}", "id", "read the list with the list action")

    def by(self, call):
        harness = call.get("harness")
        if harness not in HARNESSES:
            raise Refusal("harness", "harness must be claude or codex", "harness", "name the harness")
        session = call.get("session")
        if session is None:
            # Before the hooks run there is no hook block to read the id from, but the harness's shell holds it.
            variable = SESSION_VARIABLES[harness]
            session = os.environ.get(variable)
            if not session:
                raise Refusal("session", f"session is left out and {variable} is not set", "session",
                              "give the session id the hook block states, or call from the harness's own shell")
        return {"harness": harness, "session": one_line(session, "session", 200)}

    def holds(self, item, who):
        claim = item.get("claim") or {}
        if claim.get("harness") != who["harness"] or claim.get("session") != who["session"]:
            raise Refusal("not_claimed", f"task {item['id']} is not claimed by this session", "session",
                          "start the task first, or give this session's id as the hook block states it")

    def mark(self, item, state, who, note=None):
        stamp = now()
        item["state"], item["updated"] = state, stamp
        entry = {"at": stamp, "state": state, "by": f"{who['harness']}:{who['session']}" if who else None}
        if note:
            entry["note"] = note
        item.setdefault("history", []).append(entry)
        self.trim(item)

    def overflow_file(self, task_id) -> Path:
        return self.root / "context" / OVERFLOW_DIR / f"{safe(task_id)}.jsonl"

    def trim(self, item):
        """Keep a task's growing fields within KEPT, so the list stays small enough to read and to send. Steps and
        history are logs: the oldest leave. Pending items and questions are lists the session orders: the first
        stay. What leaves goes word for word to the task's overflow file, which only grows, and the task's
        `archived` counts it: for the logs every entry ever moved, for the lists the entries of the current list."""
        counts = item.setdefault("archived", {})
        moved = []
        for field, kept in KEPT.items():
            values = item.get(field) or []
            if len(values) <= kept:
                continue
            if field in LOG_FIELDS:
                out, item[field] = values[:-kept], values[-kept:]
                counts[field] = counts.get(field, 0) + len(out)
            else:
                out, item[field] = values[kept:], values[:kept]
                counts[field] = len(out)
            moved += [(field, value) for value in out]
        if not moved:
            return
        path = self.overflow_file(item["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        have = set()
        if path.exists() and any(field not in LOG_FIELDS for field, _ in moved):
            for line in path.read_text(encoding="utf-8").splitlines():
                with contextlib.suppress(ValueError):
                    entry = json.loads(line)
                    have.add((entry.get("field"), json.dumps(entry.get("value"), sort_keys=True)))
        stamp = now()
        cut = False   # a last row a call that stopped cut short: the next rows start on a line of their own
        if path.exists() and path.stat().st_size:
            with path.open("rb") as tail:
                tail.seek(-1, os.SEEK_END)
                cut = tail.read(1) != b"\n"
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            if cut:
                handle.write("\n")
            for field, value in moved:
                key = (field, json.dumps(value, sort_keys=True))
                if field in LOG_FIELDS or key not in have:
                    handle.write(json.dumps({"field": field, "moved": stamp, "value": value}, ensure_ascii=False) + "\n")
                    have.add(key)   # a list value repeated in this call is written once

    def claim_status(self, item):
        claim = item.get("claim") or {}
        if not claim:
            return None
        return session_status(self.root, claim["harness"], claim["session"], item.get("updated"))

    def ready(self, items):
        done = {i["id"] for i in items if i.get("state") == "verified"}
        return [i for i in items if i.get("state") == "queued" and all(d in done for d in i.get("depends_on", []))]

    def run(self, call: dict) -> dict:
        if not isinstance(call, dict) or call.get("action") not in SCHEMA:
            raise Refusal("action", "action must be one of " + ", ".join(SCHEMA), "action", "send --schema to see them")
        name = call["action"]
        given = set(call) - {"action"}
        unknown = given - FIELDS[name]
        missing = FIELDS[name] - given - OPTIONAL.get(name, set())
        if unknown:
            raise Refusal("unknown_field", "unknown fields: " + ", ".join(sorted(unknown)), sorted(unknown)[0],
                          "remove them")
        if missing:
            raise Refusal("missing", "missing fields: " + ", ".join(sorted(missing)), sorted(missing)[0],
                          "give every field the schema lists")
        if name in ("list", "show", "check"):
            return getattr(self, "do_" + name)(read_list(self.path), call)
        if name == "verify":
            # The check can run for minutes, so it runs before the lock is taken; the claim is checked again under it.
            # The debrief is checked first, so a missing one is refused before a long check runs.
            call = {**call, "_debrief": self.debrief_of(call["debrief"], call.get("id"))}
            before = read_list(self.path)
            # The claim this check is for: a restart of the task while the check runs makes a new one.
            call["_claim"] = claim_identity(self.find(before, call["id"]))
            call["_evidence"] = self.gather_evidence(before, call)
        with locked(self.lock):
            items = read_list(self.path)
            reply = getattr(self, "do_" + name)(items, call)
            write_atomic(self.path, dump(items))
        return reply

    def do_add(self, items, call):
        origin = call["origin"]
        if isinstance(origin, dict) and set(origin) == {"parent"}:
            self.find(items, origin["parent"])
        else:
            origin = check_origin(origin)
        text = one_line(call["text"], "text")
        for item in items:
            if item.get("text") == text and item.get("state") not in ("verified", "dropped"):
                raise Refusal("duplicate", f"task {item['id']} already holds this work", "text",
                              "record it as a step of that task")
        known = {i["id"] for i in items}
        for dep in call["depends_on"]:
            if dep not in known:
                raise Refusal("unknown", f"depends_on names {dep}, which is not in the list", "depends_on", "fix the id")
        links = line_list(call["links"], "links")
        for link in links:
            if not (self.root / link.split("#")[0]).exists():
                raise Refusal("link", f"{link} does not exist", "links", "give a project-relative path that exists")
        task_id = secrets.token_hex(6)
        while task_id in known:
            task_id = secrets.token_hex(6)
        item = {"id": task_id, "text": text, "origin": origin, "target": one_line(call["target"], "target"),
                "allowed": line_list(call["allowed"], "allowed", False), "excluded": line_list(call["excluded"], "excluded"),
                "check": check_argv(call["check"]), "depends_on": list(call["depends_on"]), "links": links,
                "checkpoint": None, "state": "queued", "claim": None, "next": None, "progress": [], "pending": [],
                "questions": [], "files": [], "blocked": None, "evidence": None, "dropped": None, "created": now()}
        self.mark(item, "queued", None)
        position = call.get("position")
        if position is None:
            items.append(item)
        else:
            if not isinstance(position, int) or not 1 <= position <= len(items) + 1:
                raise Refusal("position", "position is outside the list", "position", f"give 1 to {len(items) + 1}")
            items.insert(position - 1, item)
        return {"id": task_id, "position": items.index(item) + 1}

    def do_start(self, items, call):
        who = self.by(call)
        mine = [i for i in items if i.get("state") == "in progress" and (i.get("claim") or {}).get("harness") ==
                who["harness"] and i["claim"].get("session") == who["session"]]
        if call["id"] is None:
            choices = [i for i in self.ready(items) if self.claim_status(i) != "active"]
            if not choices:
                raise Refusal("nothing_ready", "no queued task has all its dependencies verified", "id",
                              "add a task or finish a dependency")
            item = choices[0]
        else:
            item = self.find(items, call["id"])
        nxt = one_line(call["next"], "next")
        if item in mine:
            raise Refusal("already", f"this session already holds task {item['id']}", "id", "record a step instead")
        if item.get("state") not in ("queued", "in progress"):
            raise Refusal("state", f"task {item['id']} is {item.get('state')}", "id", "start a queued task")
        done = {i["id"] for i in items if i.get("state") == "verified"}
        waiting = [d for d in item.get("depends_on", []) if d not in done]
        if waiting:
            raise Refusal("dependency", "dependencies not verified: " + ", ".join(waiting), "id", "finish them first")
        handover = None if call.get("handover") is None else check_origin(call["handover"], "handover")
        takeover = None
        if item.get("state") == "in progress":
            status = self.claim_status(item)
            claim = item.get("claim") or {}
            if status == "active" and handover is None:
                raise Refusal("claimed", f"task {item['id']} is held by {claim.get('harness')} session "
                              f"{claim.get('session')}, which is active", "id",
                              "work on another task, or give handover with the owner's message handing it to you")
            takeover = f"taken over from {claim.get('harness')} session {claim.get('session')} ({status})"
            if handover is not None:
                takeover += (f", handed over by the owner's message \"{handover['words']}\" (line {handover['line']} "
                             f"of {Path(handover['log']).name})")
        chosen = call["checkpoint"] if call["checkpoint"] is not None else item.get("checkpoint")
        if chosen is not None:
            self.checkpoint_free(items, item, one_line(chosen, "checkpoint"), mine)
        if mine:
            if call["switch"] is None:
                raise Refusal("one_in_progress", f"this session already holds task {mine[0]['id']}", "switch",
                              "finish, block or verify it, or give switch with the reason for pausing it")
            other = mine[0]
            other["progress"].append({"at": now(), "text": "paused: " + one_line(call["switch"], "switch")})
            other["claim"] = None
            self.mark(other, "queued", who, "paused")
        item["claim"] = new_claim(who)
        item["next"] = nxt
        if call["checkpoint"] is not None:
            item["checkpoint"] = one_line(call["checkpoint"], "checkpoint")
        if takeover:
            item["progress"].append({"at": now(), "text": takeover})
        self.mark(item, "in progress", who, takeover)
        return {"id": item["id"], "state": "in progress"}

    def do_step(self, items, call):
        who = self.by(call)
        item = self.find(items, call["id"])
        if item.get("state") != "in progress":
            raise Refusal("state", f"task {item['id']} is {item.get('state')}", "id", "start it first")
        self.holds(item, who)
        if "checkpoint" in call:
            self.correct_checkpoint(items, item, call["checkpoint"])
        item["progress"].append({"at": now(), "text": one_line(call["text"], "text")})
        item["next"] = one_line(call["next"], "next")
        for field in ("files", "pending", "questions"):
            if call[field] is not None:
                item[field] = line_list(call[field], field)
                item.setdefault("archived", {})[field] = 0   # a new list: counted again when it is trimmed
        self.mark(item, "in progress", who, "step")
        archived = {field: count for field, count in item.get("archived", {}).items() if count}
        reply = {"id": item["id"], "steps": len(item["progress"]) + archived.get("progress", 0)}
        if archived:
            reply["archived"] = archived
            reply["overflow"] = f"context/{OVERFLOW_DIR}/{safe(item['id'])}.jsonl"
        return reply

    def do_block(self, items, call):
        who = self.by(call)
        item = self.find(items, call["id"])
        if item.get("state") not in ("queued", "in progress"):
            raise Refusal("state", f"task {item['id']} is {item.get('state')}", "id", "block a queued or started task")
        if item.get("state") == "in progress":
            self.holds(item, who)
        if call["kind"] not in BLOCK_KINDS:
            raise Refusal("kind", "kind must be owner, blocker or dependency", "kind", "choose one")
        blocker = call["blocker_id"]
        if call["kind"] == "blocker" and not (isinstance(blocker, str) and re.fullmatch(r"[0-9a-f]{12}", blocker)):
            raise Refusal("blocker_id", "kind blocker needs the BLOCKERS.md entry's id", "blocker_id", "record the blocker first")
        item["blocked"] = {"kind": call["kind"], "reason": one_line(call["reason"], "reason"),
                           "blocker_id": blocker if call["kind"] == "blocker" else None, "at": now()}
        self.mark(item, "blocked", who, call["kind"])
        return {"id": item["id"], "state": "blocked"}

    def correct_checkpoint(self, items, item, value):
        """Correct a binding under the same task lock that checkpoint.py holds through each write."""
        chosen = one_line(value, "checkpoint")
        previous = item.get("checkpoint")
        self.checkpoint_free(items, item, chosen, correcting=True)
        # Older lists may spell a managed checkpoint as an absolute path inside the project.
        if previous and checkpoint_inside(self.root, previous, stored=True):
            old = self.root / previous
            # Atomic writes replace a directory entry. Hard links with different names are distinct targets.
            try:
                # Do not open a directory, device or pipe while holding the shared task lock.
                if old.resolve() == (self.root / chosen).resolve() or not stat.S_ISREG(old.stat().st_mode):
                    item["checkpoint"] = chosen
                    return
                with old.open("rb") as stream:
                    managed = any(line.startswith(b"<!-- Written only by context/scripts/checkpoint.py") for line in stream)
            except (FileNotFoundError, NotADirectoryError):
                managed = False
            except OSError as exc:
                raise Refusal("checkpoint_unreadable", f"cannot inspect {previous}: {exc}", "checkpoint",
                              "restore read access to the current checkpoint and retry") from exc
            if managed:
                raise Refusal("checkpoint_managed", "cannot detach a managed checkpoint",
                              "checkpoint", "keep the current checkpoint and update its entries with checkpoint.py")
        item["checkpoint"] = chosen

    def checkpoint_free(self, items, item, chosen, leaving=(), correcting=False):
        """A correction cannot take another unfinished task's recovery file."""
        if not checkpoint_inside(self.root, chosen):
            raise Refusal("checkpoint_path", "checkpoint must stay inside the project", "checkpoint",
                          "use a project relative path such as work/task/checkpoint.md")
        reserved = ("in progress", "blocked", "queued") if correcting else ("in progress",)
        for other in items:
            if other is item or other in leaving or other.get("state") not in reserved:
                continue
            name = other.get("checkpoint")
            if name and same_file(self.root / name, self.root / chosen):
                raise Refusal("checkpoint_taken", f"{chosen} belongs to {other['state']} task {other['id']}",
                              "checkpoint", "give this task a checkpoint of its own")

    def do_unblock(self, items, call):
        who = self.by(call)
        item = self.find(items, call["id"])
        if item.get("state") != "blocked":
            raise Refusal("state", f"task {item['id']} is {item.get('state')}", "id", "unblock a blocked task")
        note = "unblocked"
        if item["blocked"]["kind"] == "owner":
            if call["origin"] is None:
                raise Refusal("origin", "a task waiting for the owner needs the owner's answer as origin", "origin",
                              "name the answer by its log line")
            answer = check_origin(call["origin"])
            note = f"unblocked by the owner's answer, line {answer['line']}"
        busy = [i for i in items if i is not item and i.get("state") == "in progress" and
                (i.get("claim") or {}).get("harness") == who["harness"] and i["claim"].get("session") == who["session"]]
        if busy:
            raise Refusal("one_in_progress", f"this session already holds task {busy[0]['id']}", "id",
                          "finish, block or verify it first")
        if "checkpoint" in call:
            self.correct_checkpoint(items, item, call["checkpoint"])
        elif item.get("checkpoint"):   # another task may have taken the checkpoint while this one was blocked
            self.checkpoint_free(items, item, item["checkpoint"])
        item["blocked"] = None
        item["claim"] = new_claim(who)
        item["next"] = one_line(call["next"], "next")
        item["progress"].append({"at": now(), "text": note})
        self.mark(item, "in progress", who, note)
        return {"id": item["id"], "state": "in progress"}

    def do_verify(self, items, call):
        who = self.by(call)
        item = self.find(items, call["id"])
        if item.get("state") != "in progress":
            raise Refusal("state", f"task {item['id']} is {item.get('state')}", "id", "verify a started task")
        self.holds(item, who)
        if claim_identity(item) != call.get("_claim"):
            raise Refusal("claim_changed", f"task {item['id']} was started again while its evidence was checked, so "
                          "that evidence and debrief belong to the earlier claim", "id",
                          "send verify again for the claim the task holds now")
        debrief = self.debrief_of(call["debrief"], call.get("id"))   # again: an entry may have gone while the check ran
        item["evidence"] = call["_evidence"]
        item["debrief"] = debrief
        item["claim"] = None
        self.mark(item, "verified", who)
        return {"id": item["id"], "state": "verified", "evidence": item["evidence"]}

    def debrief_ids(self):
        """{id: task} for every entry in the context folder's debrief documents, read with debrief.py's own reader:
        its document names, its entry lines under ## Entries and its metadata keys. A line it cannot read as an entry
        is no entry."""
        tool = debrief_tool()
        docs, found = self.root / "context", {}
        for path in sorted(docs.glob("*.md")) if docs.is_dir() else []:
            if tool.parse_name(path.name) is None or not path.is_file():
                continue   # another kind's document, or a folder named like a document
            try:
                doc = tool.read_doc(path)
            except (tool.Refusal, OSError, UnicodeDecodeError) as error:
                why = getattr(error, "message", None) or getattr(error, "strerror", None) or error
                raise Refusal("debrief", f"context/{path.name} cannot be read: {why}", "debrief",
                              f"make context/{path.name} readable, or move it out of the context folder") from None
            for index in tool.section_items(doc, "## Entries"):
                if not tool.is_entry(doc.lines[index]):
                    continue
                with contextlib.suppress(tool.Refusal):
                    meta, _ = tool.parse_entry(doc.lines[index], f"{path.name} line {index + 1}")
                    if isinstance(meta["id"], str):
                        found[meta["id"]] = meta["task"]
        return found

    def debrief_of(self, value, task=None):
        """What the task learned: the DEBRIEF.md ids it recorded, each one that exists, or one line saying why none."""
        if isinstance(value, str):
            return {"none": one_line(value, "debrief")}
        if not isinstance(value, list) or not value or not all(isinstance(i, str) and re.fullmatch(r"[0-9a-f]{12}", i)
                                                                for i in value):
            raise Refusal("debrief", "debrief must be a list of DEBRIEF.md entry ids or one line saying why there are "
                          "none", "debrief", "record what the task learned about the code with debrief.py first: a "
                          "root cause, a dead end, files that change together or a constraint; then give the ids")
        known = self.debrief_ids()
        missing = [i for i in value if i not in known]
        if missing:
            raise Refusal("debrief", f"no DEBRIEF.md entry {missing[0]}", "debrief",
                          "give ids that debrief.py returned for this project")
        other = [i for i in value if known[i] not in (None, task)]
        if other:
            raise Refusal("debrief", f"DEBRIEF.md entry {other[0]} was recorded for task {known[other[0]]}", "debrief",
                          "give the ids recorded for this task, or ones recorded with no task")
        return {"ids": list(dict.fromkeys(value))}

    def gather_evidence(self, items, call):
        """Run the task's check, or confirm its evidence file, before the list is locked."""
        who = self.by(call)
        item = self.find(items, call["id"])
        if item.get("state") != "in progress":
            raise Refusal("state", f"task {item['id']} is {item.get('state')}", "id", "verify a started task")
        self.holds(item, who)
        stamp = now()
        if item.get("check"):
            out_dir = self.root / "work" / "tasks" / "evidence" / item["id"]
            out_dir.mkdir(parents=True, exist_ok=True)
            out = out_dir / (stamp.replace(":", "").replace("+", "_") + ".txt")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            # GIT_OPTIONAL_LOCKS=0 stops git status, here or in a script the check runs, from refreshing the index.
            environment = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
            try:
                done = subprocess.run(item["check"], cwd=self.root, capture_output=True, timeout=CHECK_TIMEOUT,
                                      creationflags=flags, env=environment)
                code, output = done.returncode, done.stdout + b"\n--- stderr ---\n" + done.stderr
            except (OSError, subprocess.TimeoutExpired) as error:
                code, output = None, str(error).encode()
            out.write_bytes(output)
            relative = out.relative_to(self.root).as_posix()
            if code != 0:
                raise Refusal("check_failed", f"the check ended with {code}; its output is {relative}", "id",
                              "fix the work, record a step, and verify again")
            return {"kind": "check", "argv": item["check"], "exit": 0, "at": stamp,
                    "sha256": hashlib.sha256(output).hexdigest(), "output": relative}
        else:
            if call["evidence"] is None:
                raise Refusal("evidence", "this task has no check, so verify needs an evidence file", "evidence",
                              "give the project-relative path of the saved result")
            path = self.root / one_line(call["evidence"], "evidence")
            started = when((item.get("claim") or {}).get("at"))
            if not path.is_file():
                raise Refusal("evidence", f"{call['evidence']} does not exist", "evidence", "save the result first")
            if started and datetime.fromtimestamp(path.stat().st_mtime).astimezone() < started:
                raise Refusal("evidence", "the evidence file is older than the task's start", "evidence",
                              "save a result produced by this work")
            return {"kind": "file", "path": call["evidence"], "at": stamp,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def do_drop(self, items, call):
        item = self.find(items, call["id"])
        if item.get("state") in ("verified", "dropped"):
            raise Refusal("state", f"task {item['id']} is already {item['state']}", "id", "nothing to drop")
        item["dropped"] = {"origin": check_origin(call["origin"]), "at": now()}
        item["claim"] = None
        self.mark(item, "dropped", None, "withdrawn by the owner")
        return {"id": item["id"], "state": "dropped"}

    def do_move(self, items, call):
        item = self.find(items, call["id"])
        position = call["position"]
        if not isinstance(position, int) or not 1 <= position <= len(items):
            raise Refusal("position", "position is outside the list", "position", f"give 1 to {len(items)}")
        items.remove(item)
        items.insert(position - 1, item)
        item.setdefault("history", []).append({"at": now(), "state": item["state"], "by": None,
                                               "note": "moved to " + str(position) + ": " + one_line(call["reason"], "reason")})
        self.trim(item)
        return {"id": item["id"], "position": position}

    def do_relink(self, items, call):
        item = self.find(items, call["id"])
        links = line_list(call["links"], "links")
        for link in links:
            if not (self.root / link.split("#")[0]).exists():
                raise Refusal("link", f"{link} does not exist", "links", "give a project-relative path that exists")
        reason = one_line(call["reason"], "reason")
        item.setdefault("history", []).append({"at": now(), "state": item["state"], "by": None,
                                               "note": f"links {item.get('links')} replaced: {reason}"})
        item["links"] = links
        self.trim(item)
        return {"id": item["id"], "links": links}

    def do_list(self, items, call):
        state = call["state"]
        if state is not None and state not in STATES:
            raise Refusal("state", "state must be null or one of " + ", ".join(STATES), "state", "choose one")
        rows = []
        for position, item in enumerate(items, 1):
            if state is None or item.get("state") == state:
                claim = item.get("claim") or {}
                rows.append({"position": position, "id": item["id"], "state": item["state"], "text": item["text"],
                             "claim": f"{claim['harness']}:{claim['session']}" if claim else None,
                             "next": item.get("next")})
        return {"tasks": rows}

    def do_show(self, items, call):
        return {"task": self.find(items, call["id"])}

    def do_check(self, items, call):
        problems = validate(items, self.root)
        return {"problems": problems, "tasks": len(items)}

    def do_archive(self, items, call):
        days = call["days"]
        if not isinstance(days, int) or days < 0:
            raise Refusal("days", "days must be a whole number from 0", "days", "give a number of days")
        limit = datetime.now().astimezone() - timedelta(days=days)
        old = [i for i in items if i.get("state") in ("verified", "dropped") and (when(i.get("updated")) or limit) <= limit]
        if old:
            kept = read_list(self.archive)
            write_atomic(self.archive, dump(kept + old))
            for item in old:
                items.remove(item)
        return {"archived": [i["id"] for i in old]}

    def do_migrate(self, items, call):
        if items:
            raise Refusal("not_empty", "the task list already has tasks", "from", "migrate only into an empty list")
        source = self.root / one_line(call["from"], "from")
        old = read_list(source)
        mapping = {"queued": "queued", "in-progress": "queued", "blocked": "blocked", "verified": "verified"}
        for entry in old:
            state = mapping.get(entry.get("state"), "queued")
            item = {"id": entry.get("id") or secrets.token_hex(6), "text": entry.get("action", "migrated item"),
                    "origin": {"migrated": f"{call['from']}#{entry.get('id')}"}, "target": "as recorded in its links",
                    "allowed": ["as recorded in the linked entries"], "excluded": [], "check": None,
                    "depends_on": entry.get("depends_on", []), "links": entry.get("links", []),
                    "checkpoint": entry.get("checkpoint"), "state": state, "claim": None, "next": None, "progress": [],
                    "pending": [], "questions": [], "files": [], "created": now(), "dropped": None,
                    "blocked": {"kind": "dependency", "reason": entry.get("blocked_reason", "blocked when migrated"),
                                "blocker_id": None, "at": now()} if state == "blocked" else None,
                    "evidence": {"kind": "migrated", "path": entry.get("checkpoint"), "at": now()}
                    if state == "verified" else None}
            self.mark(item, state, None, "migrated from " + call["from"])
            items.append(item)
        return {"migrated": [i["id"] for i in items]}


def validate(items, root: Path):
    """Problems in the list: each task's fields for its state, ids, dependencies, links and claims."""
    problems = []
    ids = [i.get("id") for i in items]
    for task_id in {i for i in ids if ids.count(i) > 1}:
        problems.append(f"{task_id}: id used more than once")
    known = set(ids)
    claims = {}
    for item in items:
        tid = item.get("id", "?")
        if not re.fullmatch(r"[0-9a-f]{12}", str(tid)):
            problems.append(f"{tid}: id is not 12 hexadecimal characters")
        state = item.get("state")
        if state in ("queued", "in progress", "blocked") and item.get("checkpoint") and not checkpoint_inside(root, item["checkpoint"]):
            problems.append(f"{tid}: checkpoint must stay inside the project; correct it on start, step or unblock")
        if state not in STATES:
            problems.append(f"{tid}: state {state!r} is not one of {', '.join(STATES)}")
        for field in ("text", "target"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                problems.append(f"{tid}: {field} is missing")
        origin = item.get("origin") or {}
        if not (set(origin) in ({"log", "line", "words"}, {"parent"}, {"migrated"})):
            problems.append(f"{tid}: origin is not a log line, a parent or a migration")
        if "parent" in origin and origin["parent"] not in known:
            problems.append(f"{tid}: parent {origin['parent']} is not in the list")
        if not item.get("allowed"):
            problems.append(f"{tid}: allowed is empty")
        for dep in item.get("depends_on", []):
            if dep not in known:
                problems.append(f"{tid}: depends on {dep}, which is not in the list")
        for link in item.get("links", []):
            if not (root / link.split("#")[0]).exists():
                problems.append(f"{tid}: link {link} does not exist")
        if state == "in progress":
            claim = item.get("claim") or {}
            if claim.get("harness") not in HARNESSES or not claim.get("session"):
                problems.append(f"{tid}: in progress without a claim")
            else:
                key = (claim["harness"], claim["session"])
                if key in claims:
                    problems.append(f"{tid}: session {key[0]}:{key[1]} also holds {claims[key]}")
                claims[key] = tid
            if not item.get("next"):
                problems.append(f"{tid}: in progress without a next action")
        if state == "blocked" and not (item.get("blocked") or {}).get("reason"):
            problems.append(f"{tid}: blocked without a reason")
        if state == "verified" and not item.get("evidence"):
            problems.append(f"{tid}: verified without evidence")
        if state == "dropped" and not item.get("dropped"):
            problems.append(f"{tid}: dropped without the owner's origin")
    graph = {i.get("id"): list(i.get("depends_on", [])) for i in items}

    def cycle(node, seen):
        if node in seen:
            return True
        return any(cycle(n, seen | {node}) for n in graph.get(node, []))
    for node in graph:
        if cycle(node, set()):
            problems.append(f"{node}: its dependencies form a cycle")
    return problems


def self_test(work: Path) -> int:
    """Run every action on a disposable project under <work> and report each expectation."""
    if work.exists() and any(work.iterdir()):
        print(json.dumps({"ok": False, "error": "work_not_empty", "message": f"{work} is not empty"}))
        return 1
    root = work / "project"
    (root / "context").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "docs" / "feature.md").write_text("# Feature\n", encoding="utf-8")
    log = work / "session.jsonl"
    lines = [{"type": "user", "message": {"role": "user", "content": "please rename the ready list to tasks"}},
             {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "x"}]}},
             {"type": "event_msg", "payload": {"type": "user_message", "message": "drop the second task"}},
             {"type": "user", "message": {"role": "user", "content": MARKER + " Task has changes"}},
             {"type": "user", "message": {"role": "user", "content": "this session takes over the other one's work"}},
             {"type": "attachment", "attachment": {"type": "queued_command", "origin": {"kind": "human"},
                                                   "prompt": [{"type": "text", "text": "also fix the queued message"}]}},
             {"type": "attachment", "attachment": {"type": "queued_command", "origin": {"kind": "task-notification"},
                                                   "prompt": "<task-notification>agent finished</task-notification>"}}]
    typed = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "approve checklist"}]}
    source_key = "internal_chat_message_metadata_passthrough"
    request = {"type": "response_item", "payload": {**typed, source_key: {"content_item_kinds": ["user.text"]}}}
    ide = {**typed, source_key: {"content_item_kinds": ["user.text"]}, "content": [{
        "type": "input_text", "text": "# Context from my IDE setup:\nunrelated file\n## My request:\ncheck links"}]}
    lines.extend([request,
                  {**request, "metadata": {"inherited_user_message": True}},
                  {**request, "payload": {**typed, source_key: {"content_item_kinds": ["agents_md.instructions"]}}},
                  {**request, "payload": typed}, {**request, "payload": ide}])
    def codex_line(text, kinds, *extra):
        return {"type": "response_item", "payload": {**typed, source_key: {"content_item_kinds": kinds},
                "content": [{"type": "input_text", "text": text}, *extra]}}
    dialog = '<send_user_message_question_reply>[{"question":"Publish now?","answer":"Wait for review"}]</send_user_message_question_reply>'
    lines.extend([
        codex_line(dialog, ["user.text"]),
        {"type": "event_msg", "payload": {"type": "user_message", "message": dialog}},
        codex_line('<send_user_message_question_reply>[{"question":"Publish now?"}]</send_user_message_question_reply>', ["user.text"]),
        codex_line('Review this screenshot', ["user.text", "user.image"], {"type": "input_image"}),
        codex_line('<image name="screenshot"></image>Check the notes', ["user.text", "user.image"]),
        codex_line("Reject this context", ["user.text", "agents_md.instructions"]),
        codex_line("Review the check", ["user.text", "user.text"], {"type": "input_text", "text": "list"}),
        codex_line("<send_user_message_question_reply>Publish now?", ["user.text"]),
        codex_line("Unattributed", ["user.text"], {"type": "input_text", "text": "extra"}),
        codex_line('<image name="screenshot"></image>', ["user.text", "user.image"]),
        codex_line(dialog.replace("Wait for review", "Document </send_user_message_question_reply> here"), ["user.text"]),
        codex_line('# Context from my IDE setup:\n## My request:\n<image name="label"></image>Check notes',
                   ["user.text", "user.image"]),
    ])
    child = work / "child.jsonl"
    meta = {"type": "session_meta", "payload": {"source": {"subagent": {}}}}
    child.write_text(json.dumps(meta) + "\n" + json.dumps(request), encoding="utf-8")
    log.write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")
    tasks = TaskList(root)
    results = []

    def expect(name, call, ok=True, code=None):
        try:
            reply = tasks.run(call)
            passed = ok
        except Refusal as refusal:
            reply = {"error": refusal.code, "message": refusal.message}
            passed = (not ok) and (code is None or refusal.code == code)
        results.append({"case": name, "passed": passed, "reply": reply})
        return reply

    origin = {"log": str(log), "line": 1, "words": "rename the ready list"}
    base = {"target": "docs/feature.md", "allowed": ["edit docs"], "excluded": ["Git"], "check": None,
            "depends_on": [], "links": ["docs/feature.md"]}
    first = expect("add", {"action": "add", "text": "Rename the list", "origin": origin, **base})["id"]
    expect("add_bad_words", {"action": "add", "text": "Other", "origin": {**origin, "words": "not said"}, **base},
           False, "origin")
    expect("add_tool_result_line", {"action": "add", "text": "Other", "origin": {**origin, "line": 2, "words": "x"},
                                    **base}, False, "origin")
    expect("add_hook_prompt_line", {"action": "add", "text": "Other", "origin": {**origin, "line": 4,
           "words": "Task has changes"}, **base}, False, "origin")
    for case, line, words, ok in (("origin_queued_owner_message", 6, "fix the queued message", True),
                                  ("origin_task_notification_refused", 7, "agent finished", False),
                                   ("codex_typed", 8, "approve checklist", True),
                                   ("codex_inherited", 9, "approve checklist", False),
                                   ("codex_injected", 10, "approve checklist", False),
                                   ("codex_unknown", 11, "approve checklist", False),
                                   ("codex_ide_context", 12, "unrelated file", False),
                                   ("codex_ide_request", 12, "check links", True),
                                   ("dialog_question", 13, "Publish now", False),
                                   ("dialog_answer", 13, "Wait for review", True),
                                   ("event_question", 14, "Publish now", False),
                                   ("event_answer", 14, "Wait for review", True),
                                   ("dialog_unanswered", 15, "Publish now", False),
                                   ("image_caption", 16, "Review this screenshot", True),
                                   ("image_label", 17, "screenshot", False),
                                   ("image_tagged_text", 17, "Check the notes", True),
                                   ("codex_mixed", 18, "Reject this context", False),
                                   ("codex_parts", 19, "Review the checklist", True),
                                   ("dialog_truncated", 20, "Publish now", False),
                                   ("codex_mismatched_parts", 21, "extra", False),
                                   ("codex_image_only", 22, "screenshot", False),
                                   ("dialog_literal_end", 23, "Document </send_user_message_question_reply> here", True),
                                   ("ide_image_label", 24, "label", False),
                                   ("ide_image_text", 24, "Check notes", True),
                                   ("codex_child", 2, "approve checklist", False)):
        try:
            source = child if case == "codex_child" else log
            reply, passed = check_origin({"log": str(source), "line": line, "words": words}), ok
        except Refusal as refusal:
            reply, passed = {"error": refusal.code, "message": refusal.message}, not ok
        results.append({"case": case, "passed": passed, "reply": reply})
    expect("add_duplicate", {"action": "add", "text": "Rename the list", "origin": origin, **base}, False, "duplicate")
    # The check passes only when it runs with Git's optional index writes turned off.
    check_ok = [sys.executable, "-c", "import os; raise SystemExit(os.environ.get('GIT_OPTIONAL_LOCKS') != '0')"]
    second = expect("add_with_check", {"action": "add", "text": "Second", "origin": {"parent": first},
                                       **{**base, "check": check_ok}})["id"]
    expect("add_git_check", {"action": "add", "text": "Third", "origin": {"parent": first},
                             **{**base, "check": ["git", "commit", "-m", "done"]}}, False, "check")
    for case, argv, ok in (("check_git_status", ["git", "status", "--porcelain"], True),
                           ("check_git_global_options", ["C:/Git/cmd/git.exe", "-C", "repo", "--no-pager",
                                                         "--git-dir=repo/.git", "log", "-1", "--format=%H"], True),
                           ("check_git_pathspec_after_separator", ["git", "diff", "--quiet", "--", "--output"], True),
                           ("check_git_add_refused", ["git", "add", "."], False),
                           ("check_git_unlisted_refused", ["git", "stash", "list"], False),
                           ("check_git_config_override_refused", ["git", "-c", "core.pager=less", "log"], False),
                           ("check_git_output_refused", ["git", "diff", "--output=patch.txt"], False),
                           ("check_git_log_text", ["git", "log", "--text", "-1"], True),
                           ("check_git_cat_file_text_refused", ["git", "cat-file", "--text", "--path=a", "HEAD:a"], False),
                           ("check_git_no_subcommand_refused", ["git", "--no-pager"], False),
                           ("check_git_c_without_folder_refused", ["git", "-C"], False)):
        try:
            reply, passed = check_argv(argv), ok
        except Refusal as refusal:
            reply, passed = {"error": refusal.code, "message": refusal.message}, not ok
        results.append({"case": case, "passed": passed, "reply": reply})
    a = {"harness": "claude", "session": "session-a"}
    b = {"harness": "codex", "session": "session-b"}
    expect("start_a", {"action": "start", "id": first, **a, "next": "edit", "checkpoint": None, "switch": None})
    expect("start_b_same", {"action": "start", "id": first, **b, "next": "edit", "checkpoint": None, "switch": None},
           False, "claimed")
    expect("start_b_other", {"action": "start", "id": second, **b, "next": "run", "checkpoint": None, "switch": None})
    expect("start_a_second_task", {"action": "start", "id": None, **a, "next": "x", "checkpoint": None,
                                   "switch": None}, False)
    expect("step_wrong_session", {"action": "step", "id": first, **b, "text": "t", "next": "n", "files": None,
                                  "pending": None, "questions": None}, False, "not_claimed")
    expect("step_a", {"action": "step", "id": first, **a, "text": "edited", "next": "verify", "files": ["docs/feature.md"],
                      "pending": [], "questions": []})
    correction = {"action": "step", "id": first, **a, "text": "moved", "next": "verify", "files": None,
                  "pending": None, "questions": None, "checkpoint": "work/task/checkpoint.md"}
    expect("checkpoint_wrong_holder", {**correction, **b}, False, "not_claimed")
    expect("checkpoint_outside", {**correction, "checkpoint": "../other.md"}, False, "checkpoint_path")
    handwritten = root / "context" / "CHECKPOINT_CLAUDE.md"
    handwritten.write_text("# Resume here", encoding="utf-8")
    expect("checkpoint_directory", {**correction, "checkpoint": "context"})
    expect("checkpoint_handwritten", {**correction, "checkpoint": "context/CHECKPOINT_CLAUDE.md"})
    expect("checkpoint_corrected", correction)
    old = root / correction["checkpoint"]
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text("<!-- Written only by context/scripts/checkpoint.py: fixture -->", encoding="utf-8")
    expect("managed_checkpoint_stays", {**correction, "checkpoint": "work/other.md"}, False, "checkpoint_managed")
    expect("same_checkpoint", correction)
    expect("equivalent_checkpoint", {**correction, "checkpoint": "work/task/./checkpoint.md"})
    from unittest.mock import patch
    original_open = Path.open
    def unreadable(path, *args, **kwargs):
        if path == old:
            raise PermissionError("fixture")
        return original_open(path, *args, **kwargs)
    before = tasks.path.read_bytes()
    with patch.object(Path, "open", unreadable):
        expect("checkpoint_unreadable", {**correction, "checkpoint": "work/other.md"}, False, "checkpoint_unreadable")
    results.append({"case": "unreadable_unchanged", "passed": before == tasks.path.read_bytes(), "reply": {}})
    fifo = root / "work" / "pipe"
    original_stat = Path.stat
    # Windows can report a missing file where POSIX reports a non-directory parent.
    def child_stat(path, *args, **kwargs):
        if path == old / "child.md":
            raise NotADirectoryError(str(path))
        return original_stat(path, *args, **kwargs)
    with patch.object(Path, "stat", child_stat):
        for state in ("in progress", "blocked"):
            item = {"state": state, "checkpoint": str(old.relative_to(root) / "child.md")}
            tasks.correct_checkpoint([item], item, "work/new.md")
            results.append({"case": "correct_file_parent_" + state, "passed": item["checkpoint"] == "work/new.md",
                            "reply": {}})
    def pipe_stat(path, *args, **kwargs):
        if path == fifo:
            return os.stat_result((stat.S_IFIFO, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        return original_stat(path, *args, **kwargs)
    with patch.object(Path, "stat", pipe_stat), patch.object(Path, "open", side_effect=AssertionError("opened pipe")):
        for state in ("in progress", "blocked"):
            item = {"state": state, "checkpoint": "work/pipe"}
            tasks.correct_checkpoint([item], item, "work/new.md")
            results.append({"case": "correct_pipe_" + state, "passed": item["checkpoint"] == "work/new.md", "reply": {}})
    for state in ("queued", "blocked"):
        other = {"state": state, "id": second, "checkpoint": "work/other.md"}
        try:
            tasks.correct_checkpoint([other], {}, "work/other.md")
        except Refusal as error:
            refused = error.code == "checkpoint_taken"
        else:
            refused = False
        results.append({"case": "reserved_" + state, "passed": refused, "reply": {}})
    # A task's growing fields stay within KEPT; what leaves is in its overflow file, word for word, and counted.
    side = TaskList(work / "trim")
    (work / "trim" / "context").mkdir(parents=True)
    t = {"harness": "claude", "session": "session-t"}
    trimmed = side.run({"action": "add", "text": "Trim task", "origin": origin, **{**base, "links": []}})["id"]
    side.run({"action": "start", "id": trimmed, **t, "next": "n", "checkpoint": None, "switch": None})
    many = [f"pending item {n}" for n in range(15)]
    for n in range(45):
        reply = side.run({"action": "step", "id": trimmed, **t, "text": f"step {n}", "next": "n", "files": None,
                          "pending": many if n in (42, 43) else None, "questions": None})
    held_task = side.run({"action": "show", "id": trimmed})["task"]
    overflow = [json.loads(line) for line in side.overflow_file(trimmed).read_text(encoding="utf-8").splitlines()]
    old_steps = [e["value"]["text"] for e in overflow if e["field"] == "progress"]
    results.append({"case": "steps_trimmed_oldest_to_overflow", "passed":
                    [s["text"] for s in held_task["progress"]] == [f"step {n}" for n in range(25, 45)]
                    and old_steps == [f"step {n}" for n in range(25)] and reply["steps"] == 45
                    and held_task["archived"]["progress"] == 25, "reply": reply})
    results.append({"case": "pending_trimmed_first_kept_no_duplicates", "passed": held_task["pending"] == many[:12]
                    and [e["value"] for e in overflow if e["field"] == "pending"] == many[12:]
                    and reply["archived"]["pending"] == 3 and reply["overflow"].endswith(f"{trimmed}.jsonl"),
                    "reply": reply})
    results.append({"case": "history_trimmed", "passed": len(held_task["history"]) == KEPT["history"]
                    and held_task["archived"]["history"] > 0, "reply": len(held_task["history"])})
    reply = side.run({"action": "step", "id": trimmed, **t, "text": "short list", "next": "n", "files": None,
                      "pending": ["one"], "questions": None})
    results.append({"case": "new_short_list_resets_its_count", "passed": "pending" not in reply.get("archived", {})
                    and side.run({"action": "show", "id": trimmed})["task"]["pending"] == ["one"], "reply": reply})
    results.append({"case": "trimmed_list_still_valid", "passed": not side.run({"action": "check"})["problems"],
                    "reply": side.run({"action": "check"})})
    # A row cut short by a call that stopped leaves every later row whole and readable.
    with side.overflow_file(trimmed).open("ab") as handle:
        handle.write(b'{"field": "progress", "moved": "x", "va')
    side.run({"action": "step", "id": trimmed, **t, "text": "after a cut row", "next": "n", "files": None,
              "pending": None, "questions": None})
    rows = side.overflow_file(trimmed).read_text(encoding="utf-8").splitlines()
    unreadable = []
    for row in rows:
        try:
            json.loads(row)
        except ValueError:
            unreadable.append(row)
    results.append({"case": "cut_overflow_row_leaves_later_rows_whole", "passed":
                    unreadable == ['{"field": "progress", "moved": "x", "va'], "reply": unreadable})
    # A list value repeated within one call is written once, as it is across calls.
    for repeats in (["R", "R"], ["R"]):
        side.run({"action": "step", "id": trimmed, **t, "text": "repeats", "next": "n", "files": None,
                  "pending": many[:12] + repeats, "questions": None})
    written = [json.loads(row) for row in side.overflow_file(trimmed).read_text(encoding="utf-8").splitlines()
               if row.startswith('{"field": "pending"') and row.endswith("}")]
    results.append({"case": "list_value_repeated_in_one_call_written_once", "passed":
                    [row["value"] for row in written].count("R") == 1, "reply": [row["value"] for row in written]})
    wide = [f"docs/file_{k}.md" for k in range(FILES_SHOWN + 5)]
    reply = side.run({"action": "step", "id": trimmed, **t, "text": "many files", "next": "n", "files": wide,
                      "pending": None, "questions": None})
    results.append({"case": "every_listed_file_kept", "passed": side.run({"action": "show", "id": trimmed})["task"]
                    ["files"] == wide and "files" not in reply.get("archived", {}), "reply": reply})
    # Before the hooks run there is no hook block, so a call may leave session out and name the harness only.
    saved = {name: os.environ.pop(name, None) for name in SESSION_VARIABLES.values()}
    try:
        os.environ["CLAUDE_CODE_SESSION_ID"] = "session-a"
        expect("step_session_from_variable", {"action": "step", "id": first, "harness": "claude", "text": "noted",
                                              "next": "verify", "files": None, "pending": None, "questions": None})
        expect("step_session_variable_unset", {"action": "step", "id": second, "harness": "codex", "text": "noted",
                                               "next": "run", "files": None, "pending": None, "questions": None},
               False, "session")
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    expect("verify_without_debrief", {"action": "verify", "id": first, **a, "evidence": None}, False, "missing")
    expect("verify_debrief_empty", {"action": "verify", "id": first, **a, "evidence": None, "debrief": []}, False,
           "debrief")
    expect("verify_debrief_unknown", {"action": "verify", "id": first, **a, "evidence": None,
                                      "debrief": ["0" * 12]}, False, "debrief")
    expect("verify_without_evidence", {"action": "verify", "id": first, **a, "evidence": None,
                                       "debrief": "nothing beyond the code"}, False, "evidence")
    expect("verify_with_old_file", {"action": "verify", "id": first, **a, "evidence": "docs/feature.md",
                                    "debrief": "nothing beyond the code"}, False, "evidence")
    (root / "context" / "DEBRIEF.md").write_text(
        '---\nDocument Type: "debrief"\n---\n\n# Debrief\n\n## Notes\n\n'
        '- <!-- {"id": "badbadbadbad", "path": ".", "kind": "x", "status": "x", "date": "x", "source": "x", '
        '"task": null, "topic": null, "subtopic": null, "codebase": null, "hashes": {}} --> Shaped like an entry.\n\n'
        '## Entries\n\n'
        '- <!-- {"hash": "00000000", "id": "abcdefabcdef", "path": ".", "kind": "x", "status": "x", "date": "x", '
        '"source": "x", "task": null, "topic": null, "subtopic": null, "codebase": null, "hashes": {}} --> '
        'The store needs its lock.\n'
        '- <!-- {"id": "cafecafecafe", "task": null} --> Not every key, so not an entry.\n\n## Later\n\n'
        '- <!-- {"id": "badbadbadbad", "path": ".", "kind": "x", "status": "x", "date": "x", "source": "x", '
        '"task": null, "topic": null, "subtopic": null, "codebase": null, "hashes": {}} --> Past the entries.\n',
        encoding="utf-8", newline="\n")
    (root / "context" / "notes.md").mkdir()   # a folder named like a document does not stop the scan
    (root / "context" / "OTHER.md").write_text(
        '---\nDocument Type: "gotcha"\n---\n\n- <!-- {"id": "fedcbafedcba"} --> Not a debrief.\n', encoding="utf-8")
    # Debrief documents are what debrief.py reads: its names, its frontmatter and its entries, quoted or not.
    entry_keys = ('"path": ".", "kind": "x", "status": "x", "date": "x", "source": "x", "task": null, "topic": null, '
                  '"subtopic": null, "codebase": null, "hashes": {}')
    (root / "context" / "SCRATCH.md").write_text(
        'Document Type: "debrief"\n\n## Entries\n\n- <!-- {"id": "0123456789ab", ' + entry_keys + '} --> No debrief '
        'name.\n', encoding="utf-8", newline="\n")
    (root / "context" / "Ledger_DEBRIEF.md").write_text(
        '---\nDocument Type: debrief\n---\n\n# Ledger debrief\n\n## Entries\n\n- <!-- {"id": "9876543210ab", '
        + entry_keys + '} --> Read as debrief.py reads it.\n', encoding="utf-8", newline="\n")
    known = tasks.debrief_ids()
    results.append({"case": "debrief_documents_as_debrief_reads_them", "passed": known.get("9876543210ab", 0) is None
                    and not {"0123456789ab", "fedcbafedcba", "badbadbadbad", "cafecafecafe"} & set(known)
                    and "abcdefabcdef" in known, "reply": sorted(known)})
    (root / "context" / "SCRATCH.md").unlink()
    (root / "context" / "Ledger_DEBRIEF.md").unlink()
    (root / "docs" / "result.txt").write_text("passed\n", encoding="utf-8")
    # Linux stamps files from a coarse clock that can read a few milliseconds behind the start time just recorded,
    # so the evidence is dated a second later to test "written after the start" without depending on that tick.
    later = time.time() + 1
    os.utime(root / "docs" / "result.txt", (later, later))
    expect("verify_debrief_other_type", {"action": "verify", "id": first, **a, "evidence": "docs/result.txt",
                                         "debrief": ["fedcbafedcba"]}, False, "debrief")
    expect("verify_debrief_outside_entries", {"action": "verify", "id": first, **a, "evidence": "docs/result.txt",
                                              "debrief": ["badbadbadbad"]}, False, "debrief")
    expect("verify_debrief_without_its_keys", {"action": "verify", "id": first, **a, "evidence": "docs/result.txt",
                                               "debrief": ["cafecafecafe"]}, False, "debrief")
    expect("verify_with_new_file", {"action": "verify", "id": first, **a, "evidence": "docs/result.txt",
                                    "debrief": ["abcdefabcdef"]})
    recorded = [i for i in read_list(root / "context" / LIST_FILE) if i["id"] == first][0]
    if recorded.get("debrief") != {"ids": ["abcdefabcdef"]}:
        raise AssertionError(f"verify must record the debrief ids: {recorded.get('debrief')}")
    expect("verify_check", {"action": "verify", "id": second, **b, "evidence": None,
                            "debrief": "the check covers it; nothing beyond the code"})
    # A restart of the task while its check runs makes a new claim: the earlier call's verdict is refused.
    restarted = expect("add_restarted", {"action": "add", "text": "Restarted while checked", "origin": {"parent": first},
                                         **{**base, "check": check_ok}})["id"]
    expect("start_restarted", {"action": "start", "id": restarted, **b, "next": "run", "checkpoint": None,
                               "switch": None})
    real_gather = TaskList.gather_evidence

    def restarted_meanwhile(self, items, call):
        evidence = real_gather(self, items, call)
        with locked(self.lock):
            now_items = read_list(self.path)
            # Started again in the same millisecond: the start time is the same, the claim is not.
            next(i for i in now_items if i["id"] == call["id"])["claim"]["token"] = secrets.token_hex(8)
            write_atomic(self.path, dump(now_items))
        return evidence
    TaskList.gather_evidence = restarted_meanwhile
    try:
        expect("verify_refused_after_a_restart", {"action": "verify", "id": restarted, **b, "evidence": None,
                                                  "debrief": "nothing beyond the code"}, False, "claim_changed")
    finally:
        TaskList.gather_evidence = real_gather
    expect("verify_for_the_claim_held_now", {"action": "verify", "id": restarted, **b, "evidence": None,
                                             "debrief": "nothing beyond the code"})
    # A debrief entry removed while the check runs is refused at commit, never recorded.
    gone = expect("add_debrief_gone", {"action": "add", "text": "Debrief removed while checked", "origin": {"parent": first},
                                       **{**base, "check": check_ok}})["id"]
    expect("start_debrief_gone", {"action": "start", "id": gone, **b, "next": "run", "checkpoint": None, "switch": None})
    debrief_doc = root / "context" / "DEBRIEF.md"
    kept_debrief = debrief_doc.read_text(encoding="utf-8")

    def removed_meanwhile(self, items, call):
        evidence = real_gather(self, items, call)
        debrief_doc.write_text(kept_debrief.replace('"id": "abcdefabcdef"', '"id": "abcdef000000"'), encoding="utf-8",
                               newline="\n")
        return evidence
    TaskList.gather_evidence = removed_meanwhile
    try:
        expect("verify_refused_when_its_debrief_went", {"action": "verify", "id": gone, **b, "evidence": None,
                                                        "debrief": ["abcdefabcdef"]}, False, "debrief")
    finally:
        TaskList.gather_evidence = real_gather
        debrief_doc.write_text(kept_debrief, encoding="utf-8", newline="\n")
    expect("verify_debrief_back", {"action": "verify", "id": gone, **b, "evidence": None, "debrief": ["abcdefabcdef"]})
    third = expect("add_failing_check", {"action": "add", "text": "Fourth", "origin": {"parent": first},
                                         **{**base, "check": [sys.executable, "-c", "raise SystemExit(3)"]}})["id"]
    expect("start_failing", {"action": "start", "id": third, **b, "next": "run", "checkpoint": None, "switch": None})
    expect("verify_failing_check", {"action": "verify", "id": third, **b, "evidence": None,
                                    "debrief": "nothing beyond the code"}, False, "check_failed")
    expect("block_owner", {"action": "block", "id": third, **b, "kind": "owner", "reason": "needs an answer",
                           "blocker_id": None})
    legacy = read_list(tasks.path)
    blocked = next(item for item in legacy if item["id"] == third)
    blocked["checkpoint"] = "work/blocked.md"
    (root / blocked["checkpoint"]).write_bytes(old.read_bytes())
    write_atomic(tasks.path, dump(legacy))
    before = tasks.path.read_bytes()
    expect("unblock_keeps_managed", {"action": "unblock", "id": third, **b, "next": "go", "checkpoint": "work/new.md",
           "origin": {"log": str(log), "line": 3, "words": "drop the second task"}}, False, "checkpoint_managed")
    results.append({"case": "blocked_binding_preserved", "passed": before == tasks.path.read_bytes(), "reply": {}})
    blocked["checkpoint"] = str((root / "work/blocked.md").resolve())
    write_atomic(tasks.path, dump(legacy))
    resume = {"action": "unblock", "id": third, **b, "next": "go",
              "origin": {"log": str(log), "line": 3, "words": "drop the second task"}}
    expect("absolute_managed_stays", {**resume, "checkpoint": "work/new.md"}, False, "checkpoint_managed")
    expect("absolute_rebind_refused", {**resume, "checkpoint": blocked["checkpoint"]}, False, "checkpoint_path")
    expect("absolute_normalized", {**resume, "checkpoint": "work/blocked.md"})
    normalized = next(item for item in read_list(tasks.path) if item["id"] == third)
    results.append({"case": "relative_saved", "passed": normalized["checkpoint"] == "work/blocked.md", "reply": {}})
    blocked["checkpoint"] = "context"
    write_atomic(tasks.path, dump(legacy))
    expect("unblock_directory", {**resume, "checkpoint": "work/new.md"})
    blocked["checkpoint"] = "../legacy.md"
    write_atomic(tasks.path, dump(legacy))
    results.append({"case": "legacy_path_reported", "passed": any(third in message and "checkpoint" in message
                    for message in validate(legacy, root)), "reply": {}})
    expect("unblock_without_answer", {"action": "unblock", "id": third, **b, "next": "go", "origin": None,
                                      "checkpoint": "work/new.md"}, False,
           "origin")
    expect("unblock_invalid_legacy", {"action": "unblock", "id": third, **b, "next": "go",
           "origin": {"log": str(log), "line": 3, "words": "drop the second task"}}, False, "checkpoint_path")
    expect("unblock_with_answer", {"action": "unblock", "id": third, **b, "next": "go", "checkpoint": "work/new.md",
                                   "origin": {"log": str(log), "line": 3, "words": "drop the second task"}})
    expect("drop", {"action": "drop", "id": third, "origin": {"log": str(log), "line": 3, "words": "drop the second"}})
    expect("relink_missing", {"action": "relink", "id": third, "links": ["docs/none.md"], "reason": "moved"}, False,
           "link")
    expect("relink", {"action": "relink", "id": third, "links": ["docs/result.txt"], "reason": "the old link moved"})
    # Handover: a task that an active session holds goes to another session only on the owner's word.
    held = expect("add_handover_task", {"action": "add", "text": "Handover", "origin": {"parent": first}, **base})["id"]
    expect("start_a_handover_task", {"action": "start", "id": held, **a, "next": "edit", "checkpoint": None,
                                     "switch": None})
    expect("start_b_held_without_handover", {"action": "start", "id": held, **b, "next": "edit", "checkpoint": None,
                                             "switch": None}, False, "claimed")
    expect("start_b_handover_bad_words", {"action": "start", "id": held, **b, "next": "edit", "checkpoint": None,
                                          "switch": None, "handover": {**origin, "line": 5, "words": "not said"}},
           False, "origin")
    expect("start_b_handover", {"action": "start", "id": held, **b, "next": "edit", "checkpoint": None, "switch": None,
                                "handover": {"log": str(log), "line": 5, "words": "takes over the other one's work"}})
    handed = expect("show_handed_over", {"action": "show", "id": held}).get("task") or {}
    results.append({"case": "handover_recorded", "passed": (handed.get("claim") or {}).get("session") == "session-b"
                    and "handed over by the owner's message" in (handed.get("progress") or [{}])[-1].get("text", ""),
                    "reply": handed.get("progress")})
    expect("step_a_after_handover", {"action": "step", "id": held, **a, "text": "t", "next": "n", "files": None,
                                     "pending": None, "questions": None}, False, "not_claimed")
    expect("drop_handover_task", {"action": "drop", "id": held,
                                  "origin": {"log": str(log), "line": 3, "words": "drop the second"}})
    expect("unknown_field", {"action": "list", "state": None, "extra": 1}, False, "unknown_field")
    check = expect("check_clean", {"action": "check"})
    results.append({"case": "check_has_no_problems", "passed": check.get("problems") == [], "reply": check})
    expect("archive", {"action": "archive", "days": 0})
    listed = expect("list_after_archive", {"action": "list", "state": None})
    results.append({"case": "archive_emptied_list", "passed": listed.get("tasks") == [], "reply": listed})
    # Concurrent writers: twenty-four processes add a task each at the same moment; every task must be kept.
    parent = expect("add_parent", {"action": "add", "text": "Parent", "origin": origin, **base})["id"]
    script = Path(__file__).resolve()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    procs = []
    for n in range(24):
        call = {"action": "add", "text": f"Parallel {n}", "origin": {"parent": parent}, **base}
        procs.append(subprocess.Popen([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--project-root",
                                       str(root)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, creationflags=flags))
        procs[-1].stdin.write(json.dumps(call).encode())
        procs[-1].stdin.close()
    codes = [p.wait(60) for p in procs]
    for p in procs:
        p.stdout.close()
        p.stderr.close()
    kept = read_list(tasks.path)
    texts = sorted(i["text"] for i in kept)
    results.append({"case": "parallel_adds_all_kept", "passed": codes == [0] * 24 and len(kept) == 25 and
                    texts == sorted(["Parent"] + [f"Parallel {n}" for n in range(24)]),
                    "reply": {"codes": codes, "tasks": len(kept)}})
    results.append({"case": "no_lock_left", "passed": not tasks.lock.exists(), "reply": {}})
    # The lock is the operating system's: a file left by a call that stopped, or by a process that ended holding it,
    # never blocks; a process that runs and holds it makes a call wait, then refuse as busy.
    probe = root / "context" / ".probe.lock"
    probe.write_text("12345 held", encoding="utf-8")
    with locked(probe, wait=0.2):
        left_taken = True
    take = ("import msvcrt, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
            "msvcrt.locking(h, msvcrt.LK_NBLCK, 1)" if os.name == "nt" else
            "import fcntl, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
            "fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)")
    subprocess.run([sys.executable, "-c", take + "; os._exit(0)", str(probe)], check=True, creationflags=flags)
    with locked(probe, wait=0.2):
        ended_taken = True
    holder = subprocess.Popen([sys.executable, "-c", take + "; print('held', flush=True); sys.stdin.read()",
                               str(probe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, creationflags=flags)
    try:
        ready = holder.stdout.readline().strip() == "held"
        try:
            with locked(probe, wait=0.3):
                live_taken = True
        except Refusal:
            live_taken = False
    finally:
        holder.stdin.close()
        holder.wait()
        holder.stdout.close()
    with locked(probe, wait=0.2):   # the holder ended: the next call takes the lock and removes the file
        pass
    results.append({"case": "lock_held_only_by_a_running_holder",
                    "passed": left_taken and ended_taken and ready and not live_taken and not probe.exists(),
                    "reply": {"ready": ready, "live_taken": live_taken, "left": probe.exists()}})
    (root / "context" / "READY.json").write_text(json.dumps([{"id": "3a5598bd0505", "action": "Old item",
        "state": "verified", "links": ["docs/feature.md"], "depends_on": [], "checkpoint": "docs/feature.md"}]),
        encoding="utf-8")
    expect("migrate_into_full_list", {"action": "migrate", "from": "context/READY.json"}, False, "not_empty")
    other = TaskList(work / "other")
    (work / "other" / "context").mkdir(parents=True)
    (work / "other" / "docs").mkdir()
    (work / "other" / "docs" / "feature.md").write_text("# Feature\n", encoding="utf-8")
    (work / "other" / "context" / "READY.json").write_text((root / "context" / "READY.json").read_text(encoding="utf-8"),
                                                           encoding="utf-8")
    try:
        moved = other.run({"action": "migrate", "from": "context/READY.json"})
        migrated_ok = moved["migrated"] == ["3a5598bd0505"] and validate(read_list(other.path), other.root) == []
    except Refusal as refusal:
        moved, migrated_ok = {"error": refusal.code, "message": refusal.message}, False
    results.append({"case": "migrate_ready_list", "passed": migrated_ok, "reply": moved})
    # A file that waits under a temporary name can be a link; a hard link shows it without Windows rights.
    mine, written = work / "mine.txt", work / "written.json"
    planted = written.with_name(f".{written.name}.{os.getpid()}.tmp")
    mine.write_bytes(b"mine")
    try:
        os.link(mine, planted)
    except OSError as error:   # a file system without hard links: a plain file waits there instead
        planted.write_bytes(b"mine")
        print(f"SKIPPED  never_written_through_a_link, as a link: {error}", file=sys.stderr)
    used, replace = [], os.replace
    os.replace = lambda source, target: (used.append(Path(source).name), replace(source, target))
    try:
        write_atomic(written, "[]\n")
        write_atomic(written, "[]\n")
    finally:
        os.replace = replace
    results.append({"case": "never_written_through_a_link", "reply": {},
                    "passed": mine.read_bytes() == b"mine" and written.read_bytes() == b"[]\n"
                    and sorted(work.glob(".*.tmp")) == [planted]})
    theirs, kept = written.with_name("." + "0" * 16 + ".tmp"), False
    theirs.write_bytes(b"theirs")
    draw, os.urandom = os.urandom, bytes
    try:
        write_atomic(written, "[1]\n")
    except FileExistsError:
        kept = theirs.read_bytes() == b"theirs" and written.read_bytes() == b"[]\n"
    finally:
        os.urandom = draw
    results.append({"case": "taken_name_kept", "passed": kept, "reply": {}})
    results.append({"case": "temporary_name_new_and_short", "reply": used,
                    "passed": len(set(used)) == 2 and all(written.name not in name and len(name) < 30 for name in used)})
    failed = [r for r in results if not r["passed"]]
    print(json.dumps({"ok": not failed, "cases": len(results), "failed": failed}, indent=1))
    return 0 if not failed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--schema", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    if args.schema:
        print(json.dumps(SCHEMA, indent=2))
        return 0
    if args.self_test:
        if not args.work:
            parser.error("--self-test needs --work")
        return self_test(args.work.resolve())
    if not args.project_root:
        parser.error("--project-root is required")
    raw = args.input.read_text(encoding="utf-8") if args.input else sys.stdin.read()
    try:
        call = json.loads(raw)
        reply = TaskList(args.project_root.resolve()).run(call)
        print(json.dumps({"ok": True, "action": call["action"], **reply}, ensure_ascii=False))
        return 0
    except ValueError as error:
        print(json.dumps({"ok": False, "error": "json", "message": str(error), "field": None,
                          "fix": "send one JSON object"}))
        return 1
    except Refusal as refusal:
        print(json.dumps({"ok": False, "action": (call or {}).get("action") if isinstance(call, dict) else None,
                          "error": refusal.code, "message": refusal.message, "field": refusal.field,
                          "fix": refusal.fix}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
