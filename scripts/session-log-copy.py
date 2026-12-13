#!/usr/bin/env python3
"""Append the active session's log to its copy in a session log copies folder once 4 or more hours have passed since the copy was last updated.

Run it whenever context is reconciled so it survives compaction. A copy only grows: it is never deleted, shortened or rewritten, so its lines keep the log's line numbers.
When Codex rewrites a session's log in another history format, so the log opens with the same session id and opening time as the copy but a different history_mode, the copy is kept as it is and a new copy, <log stem>.format-<n>.jsonl, starts from the log's first line. Later runs append to the newest copy.
Without --log, the active session is found this way: in Claude Code, CLAUDE_CODE_SESSION_ID names the session, and its log and subagent logs are copied; otherwise, the newest Codex rollout whose working folder is in the project and that is not a subagent's.
It exits 1 when it reports a problem.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping

TOOL_MAP = {
    "tags": ["runtime"],
    "lint": "none",
    "usage": "references/session-log-copies.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

HOURS = 4.0
CHUNK = 1 << 20
PARTIAL = ".partial"  # the name a new copy has while it is being written


def absolute(path: Path | str) -> Path:
    return Path(os.path.normpath(os.path.abspath(path)))


def within(parent: Path | str, child: Path | str) -> bool:
    parent_text = os.path.normcase(str(absolute(parent)))
    child_text = os.path.normcase(str(absolute(child)))
    return child_text == parent_text or child_text.startswith(parent_text.rstrip("\\/") + os.sep)


def claude_projects(env: Mapping[str, str]) -> Path:
    return Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def codex_sessions(env: Mapping[str, str]) -> Path:
    return Path(env.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"


def claude_pairs(session: str, projects: Path, dest: Path) -> list[tuple[Path, Path]] | None:
    if not projects.is_dir():
        return None
    for folder in sorted(item for item in projects.iterdir() if item.is_dir()):
        log = folder / f"{session}.jsonl"
        if not log.is_file():
            continue
        pairs = [(log, dest / log.name)]
        subagents = folder / session / "subagents"
        if subagents.is_dir():
            for path in sorted(item for item in subagents.rglob("*.jsonl") if item.is_file()):
                pairs.append((path, dest / session / "subagents" / path.relative_to(subagents)))
        return pairs
    return None


def read_first_line(handle) -> bytes:
    handle.seek(0)
    parts = []
    for _ in range(64):
        block = handle.read(CHUNK)
        if not block:
            break
        end = block.find(b"\n")
        parts.append(block if end == -1 else block[:end])
        if end != -1:
            break
    return b"".join(parts)


def first_line(path: Path) -> bytes:
    with path.open("rb") as handle:
        return read_first_line(handle)


def session_meta(line: bytes) -> dict | None:
    """The payload of a Codex session_meta record, or None when the line holds something else."""
    try:
        record = json.loads(line)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    payload = record.get("payload") if isinstance(record, dict) else None
    if not isinstance(payload, dict) or record.get("type") != "session_meta":
        return None
    return payload


def codex_log(sessions: Path, project_root: Path) -> Path | None:
    if not sessions.is_dir():
        return None
    logs = sorted((item for item in sessions.rglob("rollout-*.jsonl") if item.is_file()), key=lambda item: item.stat().st_mtime, reverse=True)
    for path in logs:
        try:
            payload = session_meta(first_line(path))
        except OSError:
            continue
        if payload is None:
            continue
        cwd = str(payload.get("cwd") or "")
        source = payload.get("source")
        if cwd and within(project_root, cwd) and not (isinstance(source, dict) and "subagent" in source):
            return path
    return None


def same_prefix(handle, copy: Path, length: int) -> bool:
    handle.seek(0)
    with copy.open("rb") as other:
        remaining = length
        while remaining:
            size = min(CHUNK, remaining)
            if handle.read(size) != other.read(size):
                return False
            remaining -= size
    return True


def end_of_last_line(handle, size: int, floor: int) -> int:
    position = size
    while position > floor:
        start = max(floor, position - CHUNK)
        handle.seek(start)
        block = handle.read(position - start)
        newline = block.rfind(b"\n")
        if newline != -1:
            return start + newline + 1
        position = start
    return floor


def count_lines(path: Path) -> int:
    lines = 0
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            lines += block.count(b"\n")
    return lines


def format_change(copy: Path, handle) -> tuple[str, str] | None:
    """The copy's and the log's history modes when both open the same Codex session, by id and opening time, in different
    history formats; None when the log's first record does not show that."""
    old, new = session_meta(first_line(copy)), session_meta(read_first_line(handle))
    if old is None or new is None:
        return None
    for key in ("id", "timestamp"):
        if not isinstance(old.get(key), str) or not old[key] or old[key] != new.get(key):
            return None
    modes = old.get("history_mode"), new.get("history_mode")
    if not all(isinstance(mode, str) and mode for mode in modes) or modes[0] == modes[1]:
        return None
    return modes


def same_session(first: Path, other: Path) -> bool:
    """Whether both files open the same Codex session, by id and opening time."""
    try:
        metas = session_meta(first_line(first)), session_meta(first_line(other))
    except OSError:
        return False
    if None in metas:
        return False
    return all(isinstance(metas[0].get(key), str) and metas[0][key] and metas[0][key] == metas[1].get(key)
               for key in ("id", "timestamp"))


def format_copies(first: Path, members: bool = True) -> list[tuple[int, Path]]:
    """The copies started after history format changes, <stem>.format-<n><suffix> beside the first copy, by number.
    Another log can have such a name, given with --log, so with members only the files that open the first copy's
    session count; without, every file with such a name, as when choosing a number no file has."""
    if not first.parent.is_dir() or (members and not first.is_file()):
        return []
    pattern = re.compile(re.escape(first.stem) + r"\.format-([2-9]|[1-9][0-9]+)" + re.escape(first.suffix))
    found = []
    for item in first.parent.iterdir():
        match = pattern.fullmatch(item.name)
        if match and item.is_file() and (not members or same_session(first, item)):
            found.append((int(match.group(1)), item))
    return sorted(found)


def publish(partial: Path, target: Path) -> None:
    """Give a finished new copy its name. A file already there under that name is never replaced."""
    try:
        os.link(partial, target)
    except FileExistsError:
        raise
    except OSError:  # a file system without hard links: the name is reserved first, so nothing made since is replaced
        reserved = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY)   # FileExistsError when a file is there
        os.close(reserved)
        os.replace(partial, target)
        return
    try:
        partial.unlink()
    except OSError:
        pass  # the next run removes the leftover name


def finish_reserved(first: Path, say: Callable[[str], None]) -> None:
    """Finish a new copy that a run without hard links left as its reserved name, an empty file, beside the finished
    copy it had not yet moved there. publish() reserves the name only once the copy is complete, so the copy is moved
    onto it; an empty numbered copy with no finished copy beside it is left as it is."""
    for _, path in format_copies(first, members=False):   # a reserved name is empty: its complete copy shows the session
        partial = path.with_name(path.name + PARTIAL)
        if (path.stat().st_size == 0 and partial.is_file() and not os.path.samefile(partial, path)
                and first.is_file() and same_session(first, partial)):
            os.replace(partial, path)
            say(f"Finished {path.name}, which an interrupted run had reserved but left empty, with its complete copy "
                f"{partial.name}.")


def drop_leftover(copy: Path, say: Callable[[str], None]) -> None:
    """Remove the temporary name a run left when it stopped between naming its new copy and removing that name."""
    partial = copy.with_name(copy.name + PARTIAL)
    if partial.is_file() and os.path.samefile(partial, copy):
        partial.unlink()
        say(f"Removed {partial.name}, a second name for the copy left by an interrupted run.")


def start_over(handle, size: int, previous: Path, target: Path, modes: tuple[str, str], say: Callable[[str], None]) -> int:
    """Start a new copy from the log's first line after a history format change, keeping the previous copy as it is.
    The copy is written under a temporary name and named only once complete, so an interrupted run is simply run again."""
    old, new = (json.dumps(mode) for mode in modes)
    say(f"Codex rewrote the log in another history format, {old} to {new}; its session id and opening time match the copy's.")
    say(f"The earlier copy is kept as it was: {previous}")
    end = end_of_last_line(handle, size, 0)
    if end == 0:
        say("The rewritten log has no complete line yet, so no new copy was started. Nothing changed.")
        return 0
    partial = target.with_name(target.name + PARTIAL)
    try:
        handle.seek(0)
        with partial.open("wb") as out:
            remaining = end
            while remaining:
                block = handle.read(min(CHUNK, remaining))
                if not block:
                    raise OSError("the log got shorter while it was being copied")
                out.write(block)
                remaining -= len(block)
            out.flush()
            os.fsync(out.fileno())
        publish(partial, target)
    except OSError as error:
        say(f"PROBLEM: the new copy could not be written: {error}. The earlier copy is kept as it was, and no new copy was started.")
        return 1
    say(f"Copied {end:,} bytes to a new copy. The copy has {count_lines(target):,} lines, numbered as in the log.")
    say(f"Active copy: {target}")
    return 0


def process_alive(pid: int) -> bool:
    """Whether a process with this id runs now; a lock whose holder runs is never taken as abandoned."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5   # access denied: it runs under another account
        code = ctypes.c_ulong()
        known = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return not known or code.value == 259   # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@contextlib.contextmanager
def takeover(lock: Path):
    """Hold <lock>.takeover with a lock the operating system keeps for this process alone and drops when the process
    ends, so it never goes stale. Yields whether this call holds it: only that caller may remove a stale lock."""
    path = lock.with_name(lock.name + ".takeover")
    try:
        handle = os.open(path, os.O_RDWR | os.O_CREAT)
    except OSError:
        yield False
        return
    held = False
    try:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held = True
        except OSError:
            pass
        yield held
    finally:
        if held and os.name == "nt":
            with contextlib.suppress(OSError):
                os.lseek(handle, 0, os.SEEK_SET)
                msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)
        os.close(handle)


def take_stale(lock: Path, stale: float) -> bool:
    """Remove a lock left by a call that stopped: older than `stale` seconds, and the process id it starts with no
    longer runs. Only the caller holding the takeover lock checks and removes it, in place: a live call never finds its
    lock moved, and the name is never empty while a live call could own it. True when this call removed it."""
    try:   # the age first: reading opens the file, and on Windows an open file cannot be removed by its holder
        if time.time() - lock.stat().st_mtime <= stale:
            return False
        seen = lock.read_bytes()
    except OSError:
        return False
    try:
        holder = int(seen.split()[0])
    except (ValueError, IndexError):
        holder = 0
    if process_alive(holder):
        return False
    with takeover(lock) as held:
        if not held:   # another caller is taking it over now
            return False
        try:
            # Only a takeover holder removes another call's lock, and a live call never rewrites its own, so a lock
            # still holding what was read is the stopped call's.
            if lock.read_bytes() != seen:
                return False
            lock.unlink()
        except OSError:
            return False
        return True


def write_mark(lock: Path, handle: int, mark: bytes) -> bool:
    """Write a new lock's mark and close it; a lock whose mark could not be written is removed, so no caller waits on
    an empty lock. True when the mark is written."""
    try:
        written = os.write(handle, mark) == len(mark)
    except OSError:
        written = False
    os.close(handle)
    if not written:
        with contextlib.suppress(OSError):
            lock.unlink()
    return written


LOCK_STALE = 600   # seconds after which a run's lock whose holder no longer runs is taken as left by it


def update(source: Path, first: Path, hours: float, now: float, say: Callable[[str], None]) -> int:
    """Bring the log's copy up to date, one run at a time: a second run while one holds the copy's lock changes
    nothing, so two runs never write the same copy or temporary file."""
    lock = first.with_name(first.name + ".lock")
    first.parent.mkdir(parents=True, exist_ok=True)
    try:
        take_stale(lock, LOCK_STALE)
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        say(f"PROBLEM: another run is copying this log now ({lock.name}). Nothing changed; run again once it ends.")
        return 1
    mark = f"{os.getpid()} {time.time_ns()}".encode()   # this run's own, so it never removes another run's lock
    if not write_mark(lock, handle, mark):
        say(f"PROBLEM: the lock {lock.name} could not be written, and was removed. Nothing changed; run again.")
        return 1
    try:
        return copy_log(source, first, hours, now, say)
    finally:
        with contextlib.suppress(OSError):
            if lock.read_bytes() == mark:
                lock.unlink()


def copy_log(source: Path, first: Path, hours: float, now: float, say: Callable[[str], None]) -> int:
    finish_reserved(first, say)   # before the active copy is chosen and its age read
    numbered = format_copies(first)
    copies = [path for path in [first, *(path for _, path in numbered)] if path.is_file()]
    copy = copies[-1] if copies else first
    say(f"Log:  {source}")
    say(f"Copy: {copy}")
    for kept in copies[:-1]:
        say(f"Earlier copy, kept as it was: {kept}")
    exists = copy.is_file()
    if not source.is_file():
        say("PROBLEM: the log is no longer on disk; the copy is kept as it is." if exists else "PROBLEM: the log is not on disk, and there is no copy.")
        return 1
    if exists:
        drop_leftover(copy, say)
    copied = copy.stat().st_size if exists else 0
    if exists:
        last = copy.stat().st_mtime
        age = (now - last) / 3600
        due = age >= hours
        verdict = f"{hours:g} or more hours have passed: due." if due else f"less than {hours:g} hours: not due, nothing changed."
        say(f"Last update: {datetime.fromtimestamp(last).strftime('%Y-%m-%d %H:%M')}, {age:.1f} hours ago; {verdict}")
        if not due:
            return 0
    else:
        say("No copy yet: due.")
    with source.open("rb") as handle:
        size = os.fstat(handle.fileno()).st_size
        shorter = size < copied
        if exists and (shorter or not same_prefix(handle, copy, copied)):
            modes = format_change(copy, handle)
            if modes is not None:
                taken = format_copies(first, members=False)
                number = taken[-1][0] + 1 if taken else 2
                return start_over(handle, size, copy, first.with_name(f"{first.stem}.format-{number}{first.suffix}"), modes, say)
            if shorter:
                say(f"PROBLEM: the log ({size:,} bytes) is shorter than the copy ({copied:,} bytes). Nothing changed.")
            else:
                say("PROBLEM: the log no longer starts with the bytes in the copy. Nothing changed.")
            return 1
        end = end_of_last_line(handle, size, copied)
        if end == copied:
            say("The log has no new complete lines. Nothing changed.")
            return 0
        copy.parent.mkdir(parents=True, exist_ok=True)
        handle.seek(copied)
        remaining = end - copied
        with copy.open("ab") as target:
            while remaining:
                block = handle.read(min(CHUNK, remaining))
                if not block:
                    break
                target.write(block)
                remaining -= len(block)
    added = copy.stat().st_size - copied
    say(f"{'Appended' if exists else 'Copied'} {added:,} bytes. The copy has {count_lines(copy):,} lines, numbered as in the log.")
    return 0


def run(
    project_root: Path, dest: Path, log: Path | None, hours: float, env: Mapping[str, str],
    claude_root: Path | None = None, codex_root: Path | None = None, now: float | None = None, say: Callable[[str], None] = print,
) -> int:
    project_root = absolute(project_root)
    dest = absolute(dest if dest.is_absolute() else project_root / dest)
    if not project_root.is_dir():
        say(f"REFUSED  the project root {project_root} is not a folder")
        return 2
    if not within(project_root, dest) or dest == project_root:
        say(f"REFUSED  the copies folder {dest} must be a folder inside the project root {project_root}")
        return 2
    now = time.time() if now is None else now
    pairs: list[tuple[Path, Path]] | None = None
    session = env.get("CLAUDE_CODE_SESSION_ID")
    if log is not None:
        say("Session log given with --log.")
        pairs = [(absolute(log), dest / log.name)]
    elif session:
        say(f"Active Claude Code session {session}, from CLAUDE_CODE_SESSION_ID.")
        pairs = claude_pairs(session, claude_root or claude_projects(env), dest)
        if pairs is None:
            kept = "the copy is kept as it is" if (dest / f"{session}.jsonl").is_file() else "there is no copy"
            say(f"PROBLEM: no Claude Code log is on disk for this session; {kept}.")
            return 1
    else:
        found = codex_log(codex_root or codex_sessions(env), project_root)
        if found is None:
            say("PROBLEM: no Codex session log was found whose working folder is in this project.")
            return 1
        say("Active Codex session: the newest rollout whose working folder is in this project.")
        pairs = [(found, dest / found.name)]
    problems = 0
    for source, copy in pairs:
        problems += update(source, copy, hours, now, say)
    return 1 if problems else 0


def run_self_test(work: Path) -> int:
    work = absolute(work)
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="session-log-copy-self-test-", dir=work))
    results: list[tuple[str, bool, str]] = []
    quiet: list[str] = []

    class Skipped(Exception):
        """A case this volume cannot run, with why."""

    def check(name: str, test: Callable[[], str]) -> None:
        try:
            results.append((name, True, test()))
        except Skipped as skip:
            results.append((name, None, f"skipped: {skip}"))
        except Exception as exc:  # a failed check is reported, not raised
            results.append((name, False, f"{type(exc).__name__}: {exc}"))

    def lines(*texts: str) -> bytes:
        return "".join(json.dumps({"n": text}) + "\n" for text in texts).encode("utf-8")

    def age(path: Path, hours: float) -> None:
        moment = time.time() - hours * 3600
        os.utime(path, (moment, moment))

    try:
        project = temporary / "Project"
        project.mkdir()
        dest = project / "work" / "codex_sessions"
        claude = temporary / "claude" / "projects"
        codex = temporary / "codex" / "sessions"
        folder = claude / "D--work-Project"
        folder.mkdir(parents=True)
        log = folder / "aaaa-1111.jsonl"
        log.write_bytes(lines("one", "two", "three") + b'{"n": "part')
        agent = folder / "aaaa-1111" / "subagents" / "agent-1.jsonl"
        agent.parent.mkdir(parents=True)
        agent.write_bytes(lines("agent"))
        env = {"CLAUDE_CODE_SESSION_ID": "aaaa-1111"}
        copy = dest / log.name

        def call(environment: Mapping[str, str] = env, target: Path = dest) -> int:
            return run(project, target, None, HOURS, environment, claude, codex, None, quiet.append)

        def first_copy() -> str:
            assert call() == 0 and copy.read_bytes() == lines("one", "two", "three")
            return "the first copy takes every complete line and holds back a partial one"

        def subagent_logs() -> str:
            assert (dest / "aaaa-1111" / "subagents" / "agent-1.jsonl").read_bytes() == lines("agent")
            return "the session's subagent logs are copied beside it"

        def not_due() -> str:
            with log.open("ab") as handle:
                handle.write(b'"}\n' + lines("four"))
            before = copy.read_bytes()
            assert call() == 0 and copy.read_bytes() == before
            return "a copy updated less than 4 hours ago is left alone"

        def append_due() -> str:
            age(copy, 5)
            age(dest / "aaaa-1111" / "subagents" / "agent-1.jsonl", 5)
            assert call() == 0 and copy.read_bytes() == log.read_bytes()
            return "after 4 hours only the new complete lines are appended"

        def line_numbers() -> str:
            assert copy.read_bytes().split(b"\n")[3] == log.read_bytes().split(b"\n")[3]
            return "line N of the copy is line N of the log"

        def nothing_new() -> str:
            age(copy, 5)
            before = copy.read_bytes()
            assert call() == 0 and copy.read_bytes() == before
            return "a due copy with no new lines is unchanged"

        def log_rewritten() -> str:
            age(copy, 5)
            before = copy.read_bytes()
            log.write_bytes(b"X" + log.read_bytes()[1:] + lines("five"))
            assert call() == 1 and copy.read_bytes() == before
            return "a log that no longer starts with the copy's bytes is reported, and the copy is unchanged"

        def log_shorter() -> str:
            before = copy.read_bytes()
            log.write_bytes(lines("one"))
            assert call() == 1 and copy.read_bytes() == before
            return "a log shorter than its copy is reported, and the copy is unchanged"

        def log_missing() -> str:
            before = copy.read_bytes()
            log.unlink()
            assert call() == 1 and copy.read_bytes() == before
            return "a log no longer on disk is reported, and the copy is kept"

        rollouts = temporary / "rollouts"
        rollouts.mkdir()

        def rollout_bytes(ident: str, mode: str | None, texts: list[str], opening: str = "2026-01-02T03:04:05.000Z") -> bytes:
            """A Codex log: session_meta, then a record per text. The paginated format numbers every record, so from the
            second record on it differs from the legacy format."""
            meta = {"id": ident, "timestamp": opening, "cwd": str(project), "source": "cli"}
            if mode is not None:
                meta["history_mode"] = mode
            records = [{"timestamp": opening, "type": "session_meta", "payload": meta}]
            records += [{"timestamp": opening, "type": "event_msg", "payload": {"type": "note", "text": text}} for text in texts]
            if mode == "paginated":
                records = [{"ordinal": number, **record} for number, record in enumerate(records)]
            return b"".join(json.dumps(record).encode("utf-8") + b"\n" for record in records)

        def call_log(path: Path) -> int:
            quiet.clear()
            return run(project, dest, path, HOURS, {}, claude, codex, None, quiet.append)

        def family(path: Path) -> set[str]:
            """Every name in the copies folder that belongs to this log's copies, temporary names included."""
            return {item.name for item in dest.iterdir() if item.name.startswith(path.stem + ".")}

        def complete(path: Path) -> bytes:
            data = path.read_bytes()
            return data[: data.rindex(b"\n") + 1]

        changed = rollouts / "rollout-2026-01-02T03-04-05-0001.jsonl"
        changed_first = dest / changed.name
        changed_next = dest / f"{changed.stem}.format-2.jsonl"
        changed_legacy = rollout_bytes("0001", "legacy", ["one", "two"])

        def format_change() -> str:
            changed.write_bytes(changed_legacy)
            assert call_log(changed) == 0 and changed_first.read_bytes() == changed_legacy
            age(changed_first, 5)
            stamp = changed_first.stat().st_mtime_ns
            changed.write_bytes(rollout_bytes("0001", "paginated", ["one", "two", "three"]) + b'{"n": "four')
            assert call_log(changed) == 0, quiet
            assert changed_first.read_bytes() == changed_legacy and changed_first.stat().st_mtime_ns == stamp
            assert changed_next.read_bytes() == complete(changed)
            assert f"Active copy: {changed_next}" in quiet, quiet
            assert family(changed) == {changed_first.name, changed_next.name}
            return "a legacy to paginated change keeps the earlier copy byte for byte and starts a new one from the log's first line"

        def format_resume() -> str:
            stamp = changed_first.stat().st_mtime_ns
            with changed.open("ab") as handle:
                handle.write(b'th"}\n' + json.dumps({"ordinal": 5, "type": "event_msg"}).encode() + b'\n{"n": "si')
            before = changed_next.read_bytes()
            assert call_log(changed) == 0 and changed_next.read_bytes() == before, "appended before 4 hours had passed"
            age(changed_next, 5)
            assert call_log(changed) == 0, quiet
            assert changed_next.read_bytes() == complete(changed) and len(changed_next.read_bytes()) > len(before)
            assert changed_first.read_bytes() == changed_legacy and changed_first.stat().st_mtime_ns == stamp
            assert f"Copy: {changed_next}" in quiet and f"Earlier copy, kept as it was: {changed_first}" in quiet, quiet
            assert family(changed) == {changed_first.name, changed_next.name}
            return "a later run finds the new copy and appends its complete records on the 4-hour schedule, with no third copy"

        def format_shorter() -> str:
            shrunk = rollouts / "rollout-2026-01-02T03-04-05-0002.jsonl"
            legacy = rollout_bytes("0002", "legacy", ["x" * 300, "y" * 300])
            shrunk.write_bytes(legacy)
            assert call_log(shrunk) == 0
            age(dest / shrunk.name, 5)
            paginated = rollout_bytes("0002", "paginated", ["z"])
            assert len(paginated) < len(legacy)
            shrunk.write_bytes(paginated)
            assert call_log(shrunk) == 0, quiet
            assert (dest / shrunk.name).read_bytes() == legacy and (dest / f"{shrunk.stem}.format-2.jsonl").read_bytes() == paginated
            return "a format change that leaves the log shorter than the copy is recovered the same way"

        def explicit_family() -> str:
            explicit = rollouts / "explicit"
            explicit.mkdir()
            numbered_log, plain_log = explicit / "run.format-2.jsonl", explicit / "run.jsonl"
            numbered_bytes = rollout_bytes("0009", "legacy", ["n"])
            numbered_log.write_bytes(numbered_bytes)
            assert call_log(numbered_log) == 0 and (dest / numbered_log.name).read_bytes() == numbered_bytes, quiet
            plain_log.write_bytes(rollout_bytes("0010", "legacy", ["p"]))
            assert call_log(plain_log) == 0, quiet
            assert (dest / plain_log.name).read_bytes() == plain_log.read_bytes(), quiet
            assert (dest / numbered_log.name).read_bytes() == numbered_bytes, "another log's copy was taken as this one's"
            age(dest / plain_log.name, 5)
            plain_log.write_bytes(rollout_bytes("0010", "paginated", ["p", "q"]))
            assert call_log(plain_log) == 0, quiet
            assert (dest / "run.format-3.jsonl").read_bytes() == plain_log.read_bytes(), quiet
            assert (dest / numbered_log.name).read_bytes() == numbered_bytes
            return "a log named like a numbered copy keeps its own copy, and the other log's next copy takes a free number"

        class Interrupted(Exception):
            pass

        def format_interrupted() -> str:
            halted = rollouts / "rollout-2026-01-02T03-04-05-0003.jsonl"
            first, target = dest / halted.name, dest / f"{halted.stem}.format-2.jsonl"
            partial = dest / f"{target.name}{PARTIAL}"
            legacy, paginated = rollout_bytes("0003", "legacy", ["a", "b"]), rollout_bytes("0003", "paginated", ["a", "b", "c"])
            halted.write_bytes(legacy)
            assert call_log(halted) == 0
            age(first, 5)
            stamp = first.stat().st_mtime_ns
            halted.write_bytes(paginated)

            def stop(*_: object) -> None:
                raise Interrupted

            saved = globals()["publish"]
            globals()["publish"] = stop
            try:
                call_log(halted)
                raise AssertionError("the simulated interruption did not stop the run")
            except Interrupted:
                pass
            finally:
                globals()["publish"] = saved
            assert not target.exists() and partial.is_file() and first.read_bytes() == legacy
            partial.write_bytes(paginated[: paginated.index(b"\n") + 7])  # stopped partway through a record
            assert call_log(halted) == 0, quiet
            assert target.read_bytes() == paginated and not partial.exists()
            assert first.read_bytes() == legacy and first.stat().st_mtime_ns == stamp
            assert family(halted) == {first.name, target.name}
            return "an interrupted recovery leaves no new copy, and running again finishes it with the earlier copy intact and no third copy"

        def leftover_name_removed() -> str:
            # A run stopped after naming its new copy, before removing the temporary name, which is a hard link to it.
            halted = rollouts / "rollout-2026-01-02T03-04-05-0003.jsonl"   # format_interrupted's, finished there
            first, target = dest / halted.name, dest / f"{halted.stem}.format-2.jsonl"
            partial = dest / f"{target.name}{PARTIAL}"
            finished, stamp = target.read_bytes(), first.stat().st_mtime_ns
            try:
                os.link(target, partial)
            except OSError as error:
                raise Skipped(f"this volume makes no hard links ({error})") from None
            assert call_log(halted) == 0, quiet
            assert not partial.exists() and target.read_bytes() == finished
            assert first.stat().st_mtime_ns == stamp and family(halted) == {first.name, target.name}
            return "a temporary name left beside the finished copy it links to is removed by the next run"

        def leftover_case_skips_without_links() -> str:
            saved = os.link

            def no_links(*_: object) -> None:
                raise OSError("no hard links here")
            os.link = no_links
            try:
                leftover_name_removed()
                raise AssertionError("the hard-link case ran without hard links")
            except Skipped:
                pass
            finally:
                os.link = saved
            return "the hard-link case is skipped, not failed, on a volume without hard links"

        def reserved_interrupted() -> str:
            # Without hard links a run reserves the new copy's name as an empty file and then moves the finished copy
            # onto it; one stopped between the two leaves both. The next run finishes it, though the empty file is new.
            halted = rollouts / "rollout-2026-01-02T03-04-05-0006.jsonl"
            first, target = dest / halted.name, dest / f"{halted.stem}.format-2.jsonl"
            partial = dest / f"{target.name}{PARTIAL}"
            legacy, paginated = rollout_bytes("0006", "legacy", ["a", "b"]), rollout_bytes("0006", "paginated", ["a", "b", "c"])
            halted.write_bytes(legacy)
            assert call_log(halted) == 0
            age(first, 5)
            halted.write_bytes(paginated)
            partial.write_bytes(paginated)
            target.write_bytes(b"")
            halted.unlink()   # finished even when the live log is gone
            assert call_log(halted) == 1, quiet
            assert target.read_bytes() == paginated and not partial.exists(), (target.read_bytes(), quiet)
            assert any(line.startswith(f"Finished {target.name}") for line in quiet), quiet
            assert first.read_bytes() == legacy and family(halted) == {first.name, target.name}
            return "a new copy reserved but left empty by a run without hard links is finished by the next run"

        def one_run_at_a_time() -> str:
            busy = rollouts / "rollout-2026-01-02T03-04-05-0005.jsonl"
            busy.write_bytes(rollout_bytes("0005", "legacy", ["a"]))
            lock = dest / f"{busy.name}.lock"
            dest.mkdir(parents=True, exist_ok=True)
            lock.write_text("another run", encoding="utf-8")
            assert call_log(busy) == 1 and not (dest / busy.name).exists(), quiet
            assert any("another run is copying this log" in line for line in quiet), quiet
            assert lock.read_text(encoding="utf-8") == "another run"
            os.utime(lock, (time.time() - LOCK_STALE - 5,) * 2)   # left by a run that stopped
            assert call_log(busy) == 0 and (dest / busy.name).read_bytes() == busy.read_bytes() and not lock.exists()
            # Past its age but held by a process that still runs: the lock is kept and the run changes nothing.
            lock.write_text(f"{os.getpid()} running", encoding="utf-8")
            os.utime(lock, (time.time() - LOCK_STALE - 5,) * 2)
            with busy.open("ab") as handle:
                handle.write(b'{"later": 1}\n')
            assert call_log(busy) == 1 and (dest / busy.name).read_bytes() != busy.read_bytes(), quiet
            assert lock.read_text(encoding="utf-8") == f"{os.getpid()} running"
            lock.unlink()
            # Only the run holding the takeover removes a stale lock, in place; a lock whose mark cannot be written goes.
            import subprocess
            ended = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True,
                                   text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            lock.write_text(f"{ended.stdout.strip()} stopped", encoding="utf-8")
            os.utime(lock, (time.time() - LOCK_STALE - 5,) * 2)
            with takeover(lock) as guard:
                assert guard and not take_stale(lock, LOCK_STALE)
                assert lock.read_text(encoding="utf-8") == f"{ended.stdout.strip()} stopped"
            assert take_stale(lock, LOCK_STALE) and not lock.exists()
            real_write = os.write
            os.write = lambda handle, data: (_ for _ in ()).throw(OSError("the disk is full"))
            try:
                assert call_log(busy) == 1 and not lock.exists(), quiet
            finally:
                os.write = real_write
            assert any("could not be written" in line for line in quiet), quiet
            return ("a second run while one holds the copy's lock changes nothing, a stale lock is taken over, and "
                    "an old lock whose holder still runs is kept")

        def publish_without_links() -> str:
            made, taken = dest / "made.partial", dest / "taken.jsonl"
            made.write_bytes(b"new\n")
            taken.write_bytes(b"kept\n")
            saved = os.link

            def no_links(*_: object) -> None:
                raise OSError("no hard links here")
            os.link = no_links
            try:
                try:
                    publish(made, taken)
                    raise AssertionError("an existing copy was replaced")
                except FileExistsError:
                    pass
                assert taken.read_bytes() == b"kept\n" and made.is_file()
                publish(made, dest / "free.jsonl")
            finally:
                os.link = saved
            assert (dest / "free.jsonl").read_bytes() == b"new\n" and not made.exists()
            return "without hard links a copy is published only to a free name, never over a file already there"

        def format_unexplained() -> str:
            drifted = rollouts / "rollout-2026-01-02T03-04-05-0004.jsonl"
            first = dest / drifted.name
            legacy = rollout_bytes("0004", "legacy", ["p", "q"])
            drifted.write_bytes(legacy)
            assert call_log(drifted) == 0
            cases = {
                "same history format": rollout_bytes("0004", "legacy", ["p", "changed", "r"]),
                "another session id": rollout_bytes("0009", "paginated", ["p", "q", "r"]),
                "another opening time": rollout_bytes("0004", "paginated", ["p", "q", "r"], "2026-01-02T09:09:09.000Z"),
                "no history format": rollout_bytes("0004", None, ["p", "q", "r"]),
            }
            for label, rewritten in cases.items():
                assert len(rewritten) > len(legacy), label
                age(first, 5)
                drifted.write_bytes(rewritten)
                assert call_log(drifted) == 1, label
                assert "PROBLEM: the log no longer starts with the bytes in the copy. Nothing changed." in quiet, (label, quiet)
                assert first.read_bytes() == legacy and family(drifted) == {first.name}, label
            return "a rewrite that is not a format change in the same session is still reported, with the copy unchanged and no new copy"

        def codex_detection() -> str:
            day = codex / "2026" / "11" / "24"
            day.mkdir(parents=True)
            wanted = day / "rollout-a-wanted.jsonl"
            wanted.write_bytes(json.dumps({"type": "session_meta", "payload": {"cwd": str(project / "sub"), "source": "vscode"}}).encode() + b"\n" + lines("codex"))
            age(wanted, 2)
            helper = day / "rollout-b-helper.jsonl"
            helper.write_bytes(json.dumps({"type": "session_meta", "payload": {"cwd": str(project), "source": {"subagent": {"other": "x"}}}}).encode() + b"\n")
            age(helper, 1)
            other = day / "rollout-c-other.jsonl"
            other.write_bytes(json.dumps({"type": "session_meta", "payload": {"cwd": str(temporary / "Elsewhere"), "source": "cli"}}).encode() + b"\n")
            assert call({}) == 0 and (dest / wanted.name).read_bytes() == wanted.read_bytes()
            assert not (dest / helper.name).exists() and not (dest / other.name).exists()
            return "Codex copies the newest rollout in the project, skipping subagent and other-folder sessions"

        def no_session() -> str:
            shutil.rmtree(codex)
            assert call({}) == 1
            return "no Claude Code session and no Codex rollout in the project is reported"

        def dest_outside() -> str:
            outside = temporary / "elsewhere"
            assert call(env, outside) == 2 and not outside.exists()
            return "a copies folder outside the project is refused with nothing written"

        for name, test in [
            ("first_copy", first_copy), ("subagent_logs", subagent_logs), ("not_due", not_due), ("append_due", append_due),
            ("line_numbers", line_numbers), ("nothing_new", nothing_new), ("log_rewritten", log_rewritten),
            ("log_shorter", log_shorter), ("log_missing", log_missing), ("format_change", format_change),
            ("format_resume", format_resume), ("format_shorter", format_shorter), ("explicit_family", explicit_family),
            ("format_interrupted", format_interrupted), ("leftover_name_removed", leftover_name_removed),
            ("leftover_case_skips_without_links", leftover_case_skips_without_links),
            ("reserved_interrupted", reserved_interrupted), ("format_unexplained", format_unexplained), ("one_run_at_a_time", one_run_at_a_time),
            ("publish_without_links", publish_without_links), ("codex_detection", codex_detection),
            ("no_session", no_session), ("dest_outside", dest_outside),
        ]:
            check(name, test)
        digest = hashlib.sha256(agent.read_bytes()).hexdigest()
        results.append(("logs_read_only", digest == hashlib.sha256(lines("agent")).hexdigest(), "the copied logs keep their bytes"))
    finally:
        if within(work, temporary):
            shutil.rmtree(temporary)
    for name, passed, detail in results:
        print(f"{'SKIPPED' if passed is None else 'PASSED' if passed else 'FAILED':8} {name}: {detail}")
    failed = sum(passed is False for _, passed, _ in results)
    skipped = sum(passed is None for _, passed, _ in results)
    print(f"SUMMARY passed={len(results) - failed - skipped} failed={failed} skipped={skipped}")
    return 1 if failed else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample logs")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    parser.add_argument("--project-root", type=Path, help="the project's context root")
    parser.add_argument("--dest", type=Path, help="the session log copies folder, relative to the project root or absolute inside it")
    parser.add_argument("--log", type=Path, help="copy this log instead of finding the active session's")
    parser.add_argument("--hours", type=float, default=HOURS, help="hours that must pass between updates (default 4)")
    parser.add_argument("--claude-root", type=Path, help="Claude Code projects folder")
    parser.add_argument("--codex-root", type=Path, help="Codex sessions folder")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print(f"FAILED   python_version: Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    args = parse_args(argv)
    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --self-test needs --work, an approved folder for its sample files")
            return 2
        return run_self_test(args.work)
    if args.project_root is None or args.dest is None:
        print("FAILED   arguments: --project-root and --dest are required, or --self-test --work <folder>")
        return 2
    return run(args.project_root, args.dest, args.log, args.hours, os.environ, args.claude_root, args.codex_root)


if __name__ == "__main__":
    sys.exit(main())
