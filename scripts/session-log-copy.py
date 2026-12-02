#!/usr/bin/env python3
"""Append the active session's log to its copy in a session log copies folder once 4 or more hours have passed since the copy was last updated.

Run it whenever context is reconciled so it survives compaction. A copy only grows: it is never deleted, shortened or rewritten, so its lines keep the log's line numbers.
Without --log, the active session is found this way: in Claude Code, CLAUDE_CODE_SESSION_ID names the session, and its log and subagent logs are copied; otherwise, the newest Codex rollout whose working folder is in the project and that is not a subagent's.
It exits 1 when it reports a problem.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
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


def first_line(path: Path) -> bytes:
    parts = []
    with path.open("rb") as handle:
        for _ in range(64):
            block = handle.read(CHUNK)
            if not block:
                break
            end = block.find(b"\n")
            parts.append(block if end == -1 else block[:end])
            if end != -1:
                break
    return b"".join(parts)


def codex_log(sessions: Path, project_root: Path) -> Path | None:
    if not sessions.is_dir():
        return None
    logs = sorted((item for item in sessions.rglob("rollout-*.jsonl") if item.is_file()), key=lambda item: item.stat().st_mtime, reverse=True)
    for path in logs:
        try:
            record = json.loads(first_line(path))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        payload = record.get("payload") if isinstance(record, dict) else None
        if not isinstance(payload, dict) or record.get("type") != "session_meta":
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


def update(source: Path, copy: Path, hours: float, now: float, say: Callable[[str], None]) -> int:
    say(f"Log:  {source}")
    say(f"Copy: {copy}")
    exists = copy.is_file()
    if not source.is_file():
        say("PROBLEM: the log is no longer on disk; the copy is kept as it is." if exists else "PROBLEM: the log is not on disk, and there is no copy.")
        return 1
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
        if size < copied:
            say(f"PROBLEM: the log ({size:,} bytes) is shorter than the copy ({copied:,} bytes). Nothing changed.")
            return 1
        if exists and not same_prefix(handle, copy, copied):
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

    def check(name: str, test: Callable[[], str]) -> None:
        try:
            results.append((name, True, test()))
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
            ("log_shorter", log_shorter), ("log_missing", log_missing), ("codex_detection", codex_detection),
            ("no_session", no_session), ("dest_outside", dest_outside),
        ]:
            check(name, test)
        digest = hashlib.sha256(agent.read_bytes()).hexdigest()
        results.append(("logs_read_only", digest == hashlib.sha256(lines("agent")).hexdigest(), "the copied logs keep their bytes"))
    finally:
        if within(work, temporary):
            shutil.rmtree(temporary)
    for name, passed, detail in results:
        print(f"{'PASSED' if passed else 'FAILED':8} {name}: {detail}")
    failed = sum(not passed for _, passed, _ in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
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
