#!/usr/bin/env python3
"""Tests for scripts/session-log-copy.py."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("session-log-copy.py")


def run_self_test(work: Path) -> int:
    work = S.absolute(work)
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
            return S.run(project, target, None, S.HOURS, environment, claude, codex, None, quiet.append)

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
            return S.run(project, dest, path, S.HOURS, {}, claude, codex, None, quiet.append)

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

        class Interrupted(Exception):
            pass

        def format_interrupted() -> str:
            halted = rollouts / "rollout-2026-01-02T03-04-05-0003.jsonl"
            first, target = dest / halted.name, dest / f"{halted.stem}.format-2.jsonl"
            partial = dest / f"{target.name}{S.PARTIAL}"
            legacy, paginated = rollout_bytes("0003", "legacy", ["a", "b"]), rollout_bytes("0003", "paginated", ["a", "b", "c"])
            halted.write_bytes(legacy)
            assert call_log(halted) == 0
            age(first, 5)
            stamp = first.stat().st_mtime_ns
            halted.write_bytes(paginated)

            def stop(*_: object) -> None:
                raise Interrupted

            saved = S.publish
            S.publish = stop
            try:
                call_log(halted)
                raise AssertionError("the simulated interruption did not stop the run")
            except Interrupted:
                pass
            finally:
                S.publish = saved
            assert not target.exists() and partial.is_file() and first.read_bytes() == legacy
            partial.write_bytes(paginated[: paginated.index(b"\n") + 7])  # stopped partway through a record
            assert call_log(halted) == 0, quiet
            assert target.read_bytes() == paginated and not partial.exists()
            try:
                os.link(target, partial)  # stopped after naming the new copy, before removing its temporary name
            except OSError:
                pass   # a volume without hard links: only this leftover case is left out
            else:
                assert call_log(halted) == 0, quiet
                assert not partial.exists() and target.read_bytes() == paginated
            assert first.read_bytes() == legacy and first.stat().st_mtime_ns == stamp
            assert family(halted) == {first.name, target.name}
            return "an interrupted recovery leaves no new copy, and running again finishes it with the earlier copy intact and no third copy"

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

        def one_run_at_a_time() -> str:
            busy = rollouts / "rollout-2026-01-02T03-04-05-0005.jsonl"
            other = rollouts / "rollout-2026-01-02T03-04-05-0007.jsonl"
            busy.write_bytes(rollout_bytes("0005", "legacy", ["a"]))
            other.write_bytes(rollout_bytes("0007", "legacy", ["b"]))
            dest.mkdir(parents=True, exist_ok=True)
            lock = dest / S.LOCK_NAME
            lock.write_text("left by a run that stopped", encoding="utf-8")   # no one holds it: it never blocks
            assert call_log(busy) == 0 and (dest / busy.name).read_bytes() == busy.read_bytes(), quiet
            assert not lock.exists()
            import subprocess
            take = ("import msvcrt, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
                    "msvcrt.locking(h, msvcrt.LK_NBLCK, 1)" if os.name == "nt" else
                    "import fcntl, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
                    "fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)")
            hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            holder = subprocess.Popen([sys.executable, "-c", take + "; print('held', flush=True); sys.stdin.read()",
                                       str(lock)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                      creationflags=hidden)
            saved_wait, S.LOCK_WAIT = S.LOCK_WAIT, 0.3
            try:
                assert holder.stdout.readline().strip() == "held"
                # Another log's run in the same folder waits too.
                assert call_log(other) == 1 and not (dest / other.name).exists(), quiet
                assert any("another run is copying a log" in line for line in quiet), quiet
            finally:
                S.LOCK_WAIT = saved_wait
                holder.stdin.close()
                holder.wait()
                holder.stdout.close()
            assert call_log(other) == 0 and (dest / other.name).read_bytes() == other.read_bytes(), quiet
            assert not lock.exists()
            return ("a second run in the copies folder while one holds its lock changes nothing, and a lock file no "
                    "one holds never blocks")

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
            ("format_resume", format_resume), ("format_shorter", format_shorter), ("format_interrupted", format_interrupted),
            ("format_unexplained", format_unexplained), ("one_run_at_a_time", one_run_at_a_time),
            ("codex_detection", codex_detection),
            ("no_session", no_session), ("dest_outside", dest_outside),
        ]:
            check(name, test)
        digest = hashlib.sha256(agent.read_bytes()).hexdigest()
        results.append(("logs_read_only", digest == hashlib.sha256(lines("agent")).hexdigest(), "the copied logs keep their bytes"))
    finally:
        if S.within(work, temporary):
            shutil.rmtree(temporary, ignore_errors=True)
    for name, passed, detail in results:
        print(f"{'PASSED' if passed else 'FAILED':8} {name}: {detail}")
    failed = sum(not passed for _, passed, _ in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
