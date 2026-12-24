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
import errno
import json
import os
import re
import sys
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


def format_copies(first: Path) -> list[tuple[int, Path]]:
    """The copies started after history format changes, <stem>.format-<n><suffix> beside the first copy, by number."""
    if not first.parent.is_dir():
        return []
    pattern = re.compile(re.escape(first.stem) + r"\.format-([2-9]|[1-9][0-9]+)" + re.escape(first.suffix))
    found = []
    for item in first.parent.iterdir():
        match = pattern.fullmatch(item.name)
        if match and item.is_file():
            found.append((int(match.group(1)), item))
    return sorted(found)


def publish(partial: Path, target: Path) -> None:
    """Give a finished new copy its name. A file already there under that name is never replaced."""
    try:
        os.link(partial, target)
    except FileExistsError:
        raise
    except OSError:  # a file system without hard links; on Windows a rename also refuses a name in use
        if target.exists():
            raise FileExistsError(errno.EEXIST, "a file of that name is already there", str(target))
        os.rename(partial, target)
        return
    try:
        partial.unlink()
    except OSError:
        pass  # the next run removes the leftover name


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


def hold_lock(handle: int) -> bool:
    """Take the operating system's lock on an open file without waiting; True when this handle now holds it. The
    system drops the lock when the process ends, so a run that stops never leaves it held."""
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
    """Drop the lock and remove its name. POSIX removes the name while the lock is still held, so a run that was
    waiting on the old file finds the name gone and opens it again. Windows cannot remove a file another handle has
    open, so it drops the lock first and leaves the name to the run that has it open."""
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


LOCK_NAME = ".session-log-copy.lock"   # one per copies folder
LOCK_WAIT = 10.0   # seconds a run waits while another run works in the same copies folder


def update(source: Path, first: Path, hours: float, now: float, say: Callable[[str], None]) -> int:
    """Bring the log's copy up to date, one run at a time per copies folder, so two runs never append the same
    lines to one copy. A run waits up to LOCK_WAIT seconds for another, then changes nothing."""
    first.parent.mkdir(parents=True, exist_ok=True)
    lock = first.parent / LOCK_NAME
    deadline = time.monotonic() + LOCK_WAIT
    problem = None
    while True:
        try:
            handle = os.open(lock, os.O_RDONLY | os.O_CREAT, 0o666)
        except OSError as error:   # on Windows, also a name being removed, until it is gone
            problem, handle = error, None
        if handle is not None:
            if hold_lock(handle) and lock_named(handle, lock):
                break
            os.close(handle)   # held by another run, or removed by its holder: open the name again
        if time.monotonic() > deadline:
            if handle is None and problem is not None:
                say(f"PROBLEM: the lock {lock} cannot be opened ({problem.strerror or problem}). Nothing changed.")
            else:
                say(f"PROBLEM: another run is copying a log in {first.parent} now ({LOCK_NAME}). Nothing changed; "
                    "run again once it ends.")
            return 1
        time.sleep(0.05)
    try:
        return copy_log(source, first, hours, now, say)
    finally:
        release_lock(handle, lock)


def copy_log(source: Path, first: Path, hours: float, now: float, say: Callable[[str], None]) -> int:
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
                number = numbered[-1][0] + 1 if numbered else 2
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


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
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
    if args.project_root is None or args.dest is None:
        print("FAILED   arguments: --project-root and --dest are required")
        return 2
    return run(args.project_root, args.dest, args.log, args.hours, os.environ, args.claude_root, args.codex_root)


if __name__ == "__main__":
    sys.exit(main())
