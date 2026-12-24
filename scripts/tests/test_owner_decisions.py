#!/usr/bin/env python3
"""Tests for scripts/owner-decisions.py."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta, timezone
from io import StringIO
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("owner-decisions.py")

FIXED_TZ = timezone(timedelta(hours=-8))


def jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(json.dumps(record, separators=(",", ":")).encode("utf-8") + b"\n" for record in records))


def claude_user(text: Any, stamp: str = "2026-11-24T05:30:00Z", **extra: Any) -> dict[str, Any]:
    record = {"type": "user", "message": {"role": "user", "content": text}, "timestamp": stamp, "cwd": "D:\\work\\Fixture", "origin": {"kind": "human"}}
    record.update(extra)
    return record


def codex_item(text: str, kinds: list[str], stamp: str = "2026-11-24T18:00:00Z", **metadata: Any) -> dict[str, Any]:
    return {
        "type": "response_item",
        "timestamp": stamp,
        "metadata": {"client_authored": False, **metadata},
        "payload": {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": text}],
            "internal_chat_message_metadata_passthrough": {"content_item_kinds": kinds},
        },
    }


def build_logs(base: Path) -> dict[str, Path]:
    claude = base / "claude" / "projects"
    folder = claude / S.claude_folder_name("D:\\work\\Fixture")
    session = folder / "11111111-aaaa.jsonl"
    jsonl(session, [
        {"type": "session-owner", "sessionId": "11111111-aaaa"},
        {"type": "queue-operation", "operation": "enqueue", "timestamp": "2026-11-24T05:29:59Z"},
        claude_user("Use tabs in Makefiles please, i keep fixing this"),
        claude_user([{"type": "text", "text": "<command-caveat>meta</command-caveat>"}], isMeta=True),
        claude_user([{"type": "tool_result", "content": "ok"}], toolUseResult={"stdout": "ok"}),
        {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Done."}]}},
        claude_user("<task-notification>agent finished</task-notification>", origin={"kind": "task-notification"}),
        {"type": "queue-operation", "operation": "enqueue", "content": "also no em dashes in docs", "deliveryId": "d1", "timestamp": "2026-11-24T06:00:00Z"},
        {"type": "attachment", "timestamp": "2026-11-24T06:00:01Z", "cwd": "D:\\work\\Fixture", "attachment": {"type": "queued_command", "prompt": [{"type": "text", "text": "also no em dashes in docs"}], "delivery_id": "d1", "origin": {"kind": "human"}}},
        {"type": "queue-operation", "operation": "remove", "content": "also no em dashes in docs", "deliveryId": "d1", "timestamp": "2026-11-24T06:00:02Z"},
        claude_user([{"type": "text", "text": "<ide_opened_file>The user opened a.txt</ide_opened_file>"}, {"type": "text", "text": "Check the build output first"}], stamp="2026-11-24T07:00:00Z"),
        claude_user("Summary of the earlier conversation", isCompactSummary=True),
        claude_user("<local-command-stdout>done</local-command-stdout>"),
        {"type": "attachment", "timestamp": "2026-11-24T08:00:00Z", "attachment": {"type": "queued_command", "prompt": "<task-notification>x</task-notification>", "origin": {"kind": "task-notification"}}},
    ])
    jsonl(folder / "11111111-aaaa" / "subagents" / "agent-1.jsonl", [claude_user("Subagent prompt text")])
    codex = base / "codex" / "sessions"
    day = codex / "2026" / "11" / "24"
    new = day / "rollout-2026-11-24T10-00-00-new.jsonl"
    jsonl(new, [
        {"type": "session_meta", "timestamp": "2026-11-24T18:00:00Z", "payload": {"id": "new", "cwd": "D:\\work\\Fixture", "source": "vscode"}},
        codex_item("# AGENTS.md instructions for D:\\work\\Fixture", ["agents_md.instructions", "environments.environment_context"]),
        codex_item("Prefer pathlib over os.path in scripts", ["user.text"]),
        codex_item("Prefer pathlib over os.path in scripts", ["user.text"], inherited_user_message=True),
        codex_item("# Files mentioned by the user:\n\n## a.txt: D:\\work\\a.txt\n\n## My request:\nKeep LF endings everywhere", ["user.text"]),
        {"type": "response_item", "timestamp": "2026-11-24T18:01:00Z", "payload": {"type": "message", "role": "assistant", "content": []}},
    ])
    old = day / "rollout-2026-11-24T09-00-00-old.jsonl"
    jsonl(old, [
        {"type": "session_meta", "timestamp": "2026-11-24T17:00:00Z", "payload": {"id": "old", "cwd": "D:\\work\\Other", "source": "cli"}},
        {"type": "response_item", "timestamp": "2026-11-24T17:00:01Z", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Old style rule text"}]}},
        {"type": "event_msg", "timestamp": "2026-11-24T17:00:01Z", "payload": {"type": "user_message", "message": "Old style rule text"}},
    ])
    sub = day / "rollout-2026-11-24T11-00-00-sub.jsonl"
    jsonl(sub, [
        {"type": "session_meta", "timestamp": "2026-11-24T19:00:00Z", "payload": {"id": "sub", "cwd": "D:\\work\\Fixture", "source": {"subagent": {"other": "guardian"}}}},
        codex_item("Subagent copy of a message", ["user.text"]),
    ])
    return {"claude": claude, "codex": codex, "session": session, "new": new, "old": old}


def link(log: Path, line: int) -> str:
    return f"[{log.name}, line {line}]({S.file_url(log)}#L{line})"


def meta(log: Path | None, line: int | None, words: str, identifier: str, edited: str = "2026-11-24", tags: str = "implementation", extra: str = "", lint: str = "none", rule_type: str = "duty") -> str:
    origin = f"log: {S.flow_text(log.as_posix())}, line: {line}" if log is not None else f"log: {S.NOT_ON_DISK}"
    return (
        f"  ```yaml\n  id: {identifier}\n{extra}  type: {rule_type}\n  tags: [{tags}]\n  edited: {edited}\n"
        f"  origin: {{{origin}, words: {json.dumps(words)}}}\n  lint: {lint}\n  ```\n"
    )


def record_text(logs: dict[str, Path], **change: str) -> str:
    claude_meta = change.get("claude", meta(logs["session"], 3, "Use tabs in Makefiles please,", "aaaaaaaaaaa1"))
    codex_meta = meta(logs["new"], 3, "Prefer pathlib over os.path", "bbbbbbbbbbb2", tags="design, implementation", extra="  strength: SHOULD\n")
    return (
        "# Owner decisions\n\nThis record holds the owner's rules.\n\n<!--\n- Not a rule: comments are skipped.\n-->\n\n"
        f"## Build files\n\n- Makefiles indent with tabs.\n{claude_meta}{change.get('extra', '')}"
        f"\n## Scripts\n\n- Scripts use pathlib for paths.\n{codex_meta}"
        f"- Shell scripts start with a shebang line.\n{meta(None, None, 'shebang first', 'ccccccccccc3', edited='2026-10-02', lint='custom_lint_text')}"
        f"{change.get('tail', '')}"
    )


def not_carried_text(logs: dict[str, Path], drop: int | None = None, reason: str = "one-time task") -> str:
    entries = [
        (8, logs["session"], "2026-11-23", "`also no em dashes in docs`", "replaced by a later rule: Documents use no em dashes."),
        (11, logs["session"], "2026-11-23", "`Check the build output first`", reason),
        (5, logs["new"], "2026-11-24", "`Keep LF endings everywhere`", "information"),
        (3, logs["old"], "2026-11-24", "`Old style rule text`", "question"),
    ]
    lines = [f"- {day}: {link(log, line)}, {key}: {why}" for line, log, day, key, why in entries if line != drop or log != logs["session"]]
    return "# Not carried over\n\n" + "\n".join(lines) + "\n"


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="owner-decisions-fixtures-", dir=work))
    results: list[tuple[str, bool, str]] = []

    def check(name: str, test: Callable[[], str]) -> None:
        try:
            results.append((name, True, test()))
        except Exception as exc:  # each check reports on its own
            results.append((name, False, f"{type(exc).__name__}: {exc}"))

    try:
        logs = build_logs(temporary)
        before = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in temporary.rglob("*.jsonl")}
        claude = S.claude_messages(logs["session"])
        codex_new = S.codex_messages(logs["new"])

        def problem_codes(record: str, other: str | None = None, draft: bool = False, index: bool = True, copies: Path | None = None, second: str | None = None,
                          extra: list[dict] | None = None) -> set[str]:
            folder = Path(tempfile.mkdtemp(prefix="case-", dir=temporary))
            (folder / "OWNER_DECISIONS.md").write_text(record, encoding="utf-8", newline="\n")
            records = [folder / "OWNER_DECISIONS.md"]
            if second is not None:
                (folder / "other").mkdir()
                records.append(folder / "other" / "OWNER_DECISIONS.md")
                records[1].write_text(second, encoding="utf-8", newline="\n")
            other_path = folder / "not-carried-over.md"
            other_path.write_text(not_carried_text(logs) if other is None else other, encoding="utf-8", newline="\n")
            index_path = folder / "index.json"
            messages = S.all_messages(logs["claude"], logs["codex"])
            index_path.write_text(json.dumps({"messages": [S.index_entry(item, FIXED_TZ) for item in messages] + (extra or [])}), encoding="utf-8")
            found, _ = S.check_files(records, other_path, index_path if index else None, draft, FIXED_TZ, copies)
            return {item.code for item in found}

        def expect(record: str, codes: set[str], other: str | None = None, draft: bool = False) -> str:
            observed = problem_codes(record, other, draft)
            assert observed == codes, f"expected {sorted(codes)}, observed {sorted(observed)}"
            return f"rejected with only {sorted(codes) or 'no problems'}"

        def folder_name() -> str:
            assert S.claude_folder_name("D:\\work\\My_App") == "D--work-My-App"
            return "D:\\work\\My_App maps to D--work-My-App"

        def claude_index() -> str:
            assert [item.line for item in claude] == [3, 8, 11], [item.line for item in claude]
            return "three owner messages; meta, tool result, task notification, summary and command output skipped"

        def claude_queued() -> str:
            assert claude[1].line == 8 and claude[1].timestamp == "2026-11-24T06:00:00Z"
            return "a queued message cites its earliest line"

        def claude_ide() -> str:
            assert claude[2].text == "Check the build output first", claude[2].text
            return "IDE context parts are not typed text"

        def claude_subagents() -> str:
            found = S.all_messages(logs["claude"], None)
            assert len(found) == 3 and not any("Subagent" in item.text for item in found)
            return "subagent logs are not read"

        def codex_new_format() -> str:
            assert [item.line for item in codex_new] == [3, 5], [item.line for item in codex_new]
            return "user.text items count; instructions and inherited copies do not"

        def codex_ide() -> str:
            assert codex_new[1].text == "Keep LF endings everywhere", codex_new[1].text
            return "the typed text follows the My request line"

        def codex_old_format() -> str:
            found = S.codex_messages(logs["old"])
            assert [item.line for item in found] == [3], [item.line for item in found]
            return "user_message events are used once, without the duplicate item"

        def codex_subagent() -> str:
            found = S.all_messages(None, logs["codex"])
            assert len(found) == 3 and not any("Subagent" in item.text for item in found)
            return "subagent sessions are skipped"

        def harness_markup() -> str:
            folder = temporary / "markup"
            claude_log = folder / "claude" / "33333333-bbbb.jsonl"
            jsonl(claude_log, [
                claude_user("<command-message>model</command-message>\n<command-name>/model</command-name>\n<command-args>opus</command-args>"),
                claude_user('<pasted_content id="a1">\nTraceback: build failed\n</pasted_content>\nplease explain this'),
                claude_user([{"type": "text", "text": "[Request interrupted by user for tool use]"}]),
            ])
            reply = json.dumps([{"questionItemId": "q", "question": "Which folder?", "answer": "Use the docs folder"}])
            codex_log = folder / "codex" / "rollout-2026-11-24T12-00-00-markup.jsonl"
            jsonl(codex_log, [
                {"type": "session_meta", "timestamp": "2026-11-24T18:00:00Z", "payload": {"id": "markup", "cwd": "D:\\work\\Fixture", "source": "vscode"}},
                codex_item(f"{S.QUESTION_REPLY[0]}\n{reply}\n{S.QUESTION_REPLY[1]}", ["user.text"]),
                codex_item('<image name=[Image #1] path="D:\\shot.png"></image>', ["user.text", "user.image"]),
            ])
            claude_texts = [item.text for item in S.claude_messages(claude_log)]
            codex_texts = [item.text for item in S.codex_messages(codex_log)]
            assert claude_texts == ["/model opus", "\nTraceback: build failed\n\nplease explain this"], claude_texts
            assert codex_texts == ["Use the docs folder", ""], codex_texts
            unanswered = json.dumps([{"question": "Which folder?"}])
            assert not S.plain_text(S.QUESTION_REPLY[0] + unanswered + S.QUESTION_REPLY[1])
            assert not S.plain_text(S.QUESTION_REPLY[0] + reply)
            literal = f"Document {S.QUESTION_REPLY[1]} here"
            wrapped = S.QUESTION_REPLY[0] + json.dumps([{"answer": literal}])
            assert S.plain_text(wrapped + S.QUESTION_REPLY[1]) == literal
            assert not S.plain_text(wrapped)
            assert S.codex_typed('# Context from my IDE setup:\n## My request:\n<image name="label"></image>'
                               + wrapped + S.QUESTION_REPLY[1]) == literal
            return "slash commands, pasted text, dialog answers and messages with only an image reduce to what was typed; interruption notices are skipped"

        def session_folder() -> str:
            moved = S.Message("claude", logs["session"], 3, "2026-11-24T05:30:00Z", "s", "D:\\work\\Elsewhere", "Use tabs")
            assert S.select([moved], None, None, ["D:\\work\\Fixture"], FIXED_TZ) == [moved]
            assert S.select([moved], None, None, ["D:\\work\\Other"], FIXED_TZ) == []
            return "--cwd keeps a Claude Code message whose session started in the folder after its working folder moved"

        def local_dates() -> str:
            assert claude[0].local(FIXED_TZ).date().isoformat() == "2026-11-23"
            return "05:30 UTC on 2026-11-24 is 2026-11-23 at UTC-8"

        def source_round_trip() -> str:
            message = S.Message("claude", logs["session"], 3, "2026-11-24T05:30:00Z", "s", "", "Run `make` then tidy up the rest")
            line = "  " + S.source_line(message, FIXED_TZ)
            match = S.SOURCE.match(line)
            assert match and S.span_text(match.group("key")) == "Run `make` then tidy up the", line
            assert S.opening_words("  first words\nsecond line", 6) == "first words"
            return "a key with a backtick survives format and parse; keys end before the first line break"

        def url_round_trip() -> str:
            path = temporary / "a folder (x86)" / "log.jsonl"
            url = S.file_url(path)
            assert " " not in url and "(" not in url and S.url_to_path(url) == Path(os.path.abspath(path))
            return "spaces and parentheses are escaped and resolve back"

        def valid_record() -> str:
            observed = problem_codes(record_text(logs))
            assert not observed, sorted(observed)
            return "record, not-carried-over list and index agree with the logs"

        def wrong_line() -> str:
            return expect(record_text(logs, claude=meta(logs["session"], 4, "Use tabs in Makefiles please,", "aaaaaaaaaaa1")), {"origin_not_owner_message", "coverage_missing"})

        def wrong_words() -> str:
            return expect(record_text(logs, claude=meta(logs["session"], 3, "Use tabs in makefiles", "aaaaaaaaaaa1")), {"origin_words_mismatch"})

        def edited_early() -> str:
            return expect(record_text(logs, claude=meta(logs["session"], 3, "Use tabs in Makefiles please,", "aaaaaaaaaaa1", edited="2026-11-22")), {"edited_before_origin"})

        def missing_log() -> str:
            gone = logs["session"].with_name("22222222-gone.jsonl")
            return expect(record_text(logs, tail=f"- Tabs, not spaces.\n{meta(gone, 7, 'tabs not spaces', 'ddddddddddd4')}"), {"origin_log_missing"})

        def copy_fallback() -> str:
            copies = temporary / "copies"
            gone = logs["session"].with_name("33333333-copied.jsonl")
            (copies / "sub").mkdir(parents=True, exist_ok=True)
            (copies / "sub" / gone.name).write_bytes(logs["session"].read_bytes())
            record = record_text(logs, tail=f"- Tabs in every Makefile.\n{meta(gone, 3, 'Use tabs in Makefiles please,', 'eeeeeeeeeee5')}")
            assert problem_codes(record) == {"origin_log_missing"}
            observed = problem_codes(record, copies=copies)
            assert observed == set(), f"observed {sorted(observed)}"
            return "an origin log no longer on disk is read from its copy with --copies"

        def rewritten_fallback() -> str:
            copies = temporary / "rewritten_copies"
            live = temporary / "rewritten" / "44444444-rewritten.jsonl"   # outside the indexed log folders
            live.parent.mkdir(parents=True, exist_ok=True)
            original = logs["session"].read_bytes()
            (copies / "sub").mkdir(parents=True, exist_ok=True)
            (copies / "sub" / live.name).write_bytes(original)
            first, rest = original.split(b"\n", 1)
            live.write_bytes(first + b"\n" + json.dumps({"type": "summary", "summary": "inserted"}).encode("utf-8") + b"\n" + rest)
            record = record_text(logs, tail=f"- Tabs in each Makefile.\n{meta(live, 3, 'Use tabs in Makefiles please,', 'fffffffffff6')}")
            moved = problem_codes(record)
            assert moved and moved <= {"origin_not_owner_message", "origin_words_mismatch"}, f"observed {sorted(moved)}"
            observed = problem_codes(record, copies=copies)
            assert observed == set(), f"observed {sorted(observed)}"
            (copies / "sub" / live.name).write_bytes(live.read_bytes())
            observed = problem_codes(record, copies=copies)
            assert observed == moved, f"observed {sorted(observed)}"
            return "an origin log rewritten after the rule cited it is read from its copy with --copies"

        def rewritten_other_message_uncovered() -> str:
            copies = temporary / "replaced_copies"
            live = temporary / "replaced" / "55555555-replaced.jsonl"   # outside the indexed log folders
            live.parent.mkdir(parents=True, exist_ok=True)
            original = logs["session"].read_bytes()
            (copies / "sub").mkdir(parents=True, exist_ok=True)
            (copies / "sub" / live.name).write_bytes(original)
            lines = original.split(b"\n")
            assert b"Use tabs in Makefiles please," in lines[2]
            lines[2] = lines[2].replace(b"Use tabs in Makefiles please,", b"Keep the README short please,")
            live.write_bytes(b"\n".join(lines))
            record = record_text(logs, tail=f"- Tabs in all Makefiles.\n{meta(live, 3, 'Use tabs in Makefiles please,', 'fffffffffff7')}")
            assert problem_codes(record, copies=copies) == set()
            said = {message.line: message.text for message in S.messages_in(copies / "sub" / live.name)}[3]
            now_there = {message.line: message.text for message in S.messages_in(live)}[3]
            observed = problem_codes(record, copies=copies, extra=[{"log": str(live), "line": 3, "text": now_there}])
            assert observed == {"coverage_missing"}, f"observed {sorted(observed)}"
            # An index saved before the rewrite names the cited message: the rule covers it.
            observed = problem_codes(record, copies=copies, extra=[{"log": str(live), "line": 3, "text": said}])
            assert observed == set(), f"observed {sorted(observed)}"
            return ("a rule held through a copy covers the message an index saved before the rewrite names, and not "
                    "the other message now at its line in the live log")

        def copies_named_literally() -> str:
            folder = temporary / "bracket_copies"
            (folder / "sub").mkdir(parents=True)
            opening = json.dumps({"type": "session_meta", "payload": {"id": "run", "timestamp": "2026-11-24T18:00:00Z"}})
            for name in ("rollout-run[1].jsonl", "rollout-run[1].format-2.jsonl", "rollout-run1.jsonl"):
                (folder / "sub" / name).write_bytes(opening.encode("utf-8") + b"\n")   # one session's copies
            found = [path.name for path in S.copies_of(temporary / "rollout-run[1].jsonl", folder)]
            assert found == ["rollout-run[1].jsonl", "rollout-run[1].format-2.jsonl"], found
            return "a log name with brackets finds its copies, matched as written"

        def unreadable_copy_skipped() -> str:
            copies = temporary / "unreadable_copies"
            gone = temporary / "gone-unreadable" / "66666666-unreadable.jsonl"   # never on disk
            (copies / "sub").mkdir(parents=True)
            (copies / "sub" / gone.name).write_bytes(logs["session"].read_bytes())
            later = copies / "sub2" / gone.name   # a second copy of the same name, in another folder
            later.parent.mkdir()
            later.write_bytes(logs["session"].read_bytes())
            record = record_text(logs, tail=f"- Tabs in Makefiles.\n{meta(gone, 3, 'Use tabs in Makefiles please,', 'fffffffffff8')}")
            real = S.messages_in

            def failing(path: Path) -> list[S.Message]:
                if S.canonical(path) == S.canonical(copies / "sub" / gone.name):
                    raise PermissionError(13, "Permission denied")
                return real(path)
            S.messages_in = failing
            try:
                held = problem_codes(record, copies=copies)
                later.unlink()
                alone = problem_codes(record, copies=copies)
            finally:
                S.messages_in = real
            assert held == set() and alone == {"origin_log_unreadable"}, (held, alone)
            return "a copy that cannot be read is reported, and a later copy that holds the message still clears it"

        def format_copy_fallback() -> str:
            gone = logs["new"].with_name("rollout-2026-11-24T12-30-00-formatted.jsonl")
            head = [codex_item("# AGENTS.md instructions for D:\\work\\Fixture", ["agents_md.instructions"]), codex_item("Use semantic version tags", ["user.text"])]

            def opening(mode: str) -> dict[str, Any]:
                return {"type": "session_meta", "timestamp": "2026-11-24T18:00:00Z",
                        "payload": {"id": "formatted", "timestamp": "2026-11-24T18:00:00Z", "cwd": "D:\\work\\Fixture", "history_mode": mode}}

            legacy = [opening("legacy"), *head, codex_item("Tag every release", ["user.text"])]
            paginated = [opening("paginated"), *head, codex_item("Keep the changelog current", ["user.text"])]
            paginated = [{"ordinal": number, **record} for number, record in enumerate(paginated)]
            only_earlier, both = temporary / "format_copies_earlier", temporary / "format_copies_both"
            jsonl(only_earlier / gone.name, legacy)
            jsonl(only_earlier / f"{gone.stem}.format-02.jsonl", paginated)   # not a name session-log-copy.py gives
            jsonl(both / gone.name, legacy)
            jsonl(both / "sub" / f"{gone.stem}.format-2.jsonl", paginated)
            record = record_text(logs, tail=f"- Keep the changelog current.\n{meta(gone, 4, 'Keep the changelog current', 'a1a1a1a1a1a1')}")
            assert problem_codes(record) == {"origin_log_missing"}
            earlier = problem_codes(record, copies=only_earlier)
            assert earlier == {"origin_words_mismatch"}, f"observed {sorted(earlier)}"
            observed = problem_codes(record, copies=both)
            assert observed == set(), f"observed {sorted(observed)}"
            # A live log whose folder cannot be searched counts as not on disk: its copy is still read.
            real_is_file = Path.is_file

            def unsearchable(self: Path, *args: Any, **kwargs: Any) -> bool:
                if os.path.realpath(self) == os.path.realpath(gone):
                    raise PermissionError(13, "Permission denied")
                return real_is_file(self, *args, **kwargs)
            Path.is_file = unsearchable
            try:
                hidden, hidden_alone = problem_codes(record, copies=both), problem_codes(record)
            finally:
                Path.is_file = real_is_file
            assert hidden == set() and hidden_alone == {"origin_log_missing"}, (hidden, hidden_alone)
            unsaid = record_text(logs, tail=f"- Keep the changelog current.\n{meta(gone, 4, 'Keep the release notes', 'a1a1a1a1a1a1')}")
            observed = problem_codes(unsaid, copies=both)
            assert observed == {"origin_words_mismatch"}, f"observed {sorted(observed)}"
            return ("a message cited after a Codex history format change is read from the copy started then; other "
                    "names and unsaid words are still reported")

        def quotation() -> str:
            return expect(record_text(logs, extra="\n> Use tabs in Makefiles please, i keep fixing this\n"), {"record_quotation"})

        def no_metadata() -> str:
            return expect(record_text(logs, tail="- Every script has a self-test.\n"), {"rule_without_metadata"})

        def duplicate_id() -> str:
            repeated = f"- Every script has a self-test.\n{meta(None, None, 'self-test please', 'aaaaaaaaaaa1')}"
            observed = expect(record_text(logs, tail=repeated), {"duplicate_id"})
            other = f"# Owner decisions\n\n## Tests\n\n{repeated}"
            assert problem_codes(record_text(logs), second=other) == {"duplicate_id"}
            return observed + "; also across two records with the same file name"

        def bad_metadata() -> str:
            good = meta(logs["session"], 3, "Use tabs in Makefiles please,", "aaaaaaaaaaa1")
            cases = {
                "strength MUST": good.replace("  tags:", "  strength: MUST\n  tags:"),
                "unknown tag": good.replace("[implementation]", "[testing]"),
                "unknown type": good.replace("type: duty", "type: obligation"),
                "capitalized type": good.replace("type: duty", "type: Duty"),
                "short id": good.replace("aaaaaaaaaaa1", "aaaa"),
                "lint name": good.replace("lint: none", "lint: rules"),
                "unknown key": good.replace("  lint: none", "  lint: none\n  approval: owner-approved"),
                "missing edited": good.replace("  edited: 2026-11-24\n", ""),
                "line with not on disk": meta(None, None, "tabs", "aaaaaaaaaaa1").replace(f"log: {S.NOT_ON_DISK}", f"log: {S.NOT_ON_DISK}, line: 3"),
                "unclosed quote": good.replace('words: "Use tabs in Makefiles please,"', 'words: "Use tabs'),
            }
            for label, block in cases.items():
                origin_lost = label in ("line with not on disk", "unclosed quote")
                observed = problem_codes(record_text(logs, claude=block), index=not origin_lost)
                assert observed == {"metadata_format"}, f"{label}: {sorted(observed)}"
            return f"{len(cases)} malformed blocks, each rejected as metadata_format only"

        def untyped_rule() -> str:
            good = meta(logs["session"], 3, "Use tabs in Makefiles please,", "aaaaaaaaaaa1")
            observed = expect(record_text(logs, claude=good.replace("  type: duty\n", "")), {"rule_type"})
            typed, _ = S.parse_record(record_text(logs))
            assert [rule.rule_type for rule in typed] == ["duty", "duty", "duty"], [rule.rule_type for rule in typed]
            return observed + "; a typed rule reads its type back"

        def old_source_line() -> str:
            return expect(record_text(logs, extra=f"  - 2026-11-23: {link(logs['session'], 3)}, `Use tabs in Makefiles please,`\n"), {"old_source_line"})

        def metadata_command() -> str:
            out = temporary / "metadata.yaml"
            roots = ["--claude-root", str(logs["claude"]), "--codex-root", str(logs["codex"])]
            base = ["metadata", "--session", "11111111-aaaa", "--line", "3", "--rule", "Makefiles indent with tabs.", "--type", "duty", "--edited", "2026-11-24", *roots]
            assert S.main([*base, "--tags", "implementation", "--out", str(out)]) == 0
            block = out.read_text(encoding="utf-8")
            expected = S.rule_id("11111111-aaaa.jsonl", 3, "Makefiles indent with tabs.")
            rules, problems = S.parse_record(f"# R\n\n## S\n\n- Makefiles indent with tabs.\n{block}")
            assert not problems and rules[0].id == expected and rules[0].origin.key == "Use tabs in Makefiles please, i", (problems, block)
            assert rules[0].origin.log == logs["session"] and rules[0].origin.anchor == 3 and rules[0].rule_type == "duty"
            untyped = [item for item in base if item not in ("--type", "duty")]
            with redirect_stderr(StringIO()):
                try:
                    S.main([*untyped, "--tags", "implementation"])
                    refused_untyped = False
                except SystemExit as exc:
                    refused_untyped = exc.code == 2
            assert refused_untyped, "the metadata command must refuse a rule without --type"
            assert S.main([*base, "--tags", "implementation", "--id", "aaaaaaaaaaa1", "--should", "--out", str(out)]) == 0
            kept, _ = S.parse_record(f"# R\n\n## S\n\n- Makefiles indent with tabs.\n{out.read_text(encoding='utf-8')}")
            assert kept[0].id == "aaaaaaaaaaa1" and kept[0].strength == "SHOULD"
            assert S.main([*base[:4], "4", *base[5:], "--tags", "implementation"]) == 1
            assert S.main([*base, "--tags", "testing"]) == 2
            codex = S.main(["metadata", "--session", "new", "--line", "3", "--rule", "Scripts use pathlib.", "--type", "prohibition", "--tags", "design", "--edited", "2026-11-24", *roots, "--out", str(out)])
            assert codex == 0 and "rollout-2026-11-24T10-00-00-new.jsonl" in out.read_text(encoding="utf-8")
            assert "  type: prohibition\n" in out.read_text(encoding="utf-8")
            return "computes the ID once, resolves the log path and words, keeps an --id, writes SHOULD and the type, refuses a line the owner did not write, an unknown tag and a missing type"

        def add_command() -> str:
            record = temporary / "add" / "OWNER_DECISIONS.md"
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_bytes(record_text(logs).encode("utf-8"))
            roots = ["--claude-root", str(logs["claude"]), "--codex-root", str(logs["codex"])]
            common = ["--session", "11111111-aaaa", "--type", "duty", "--tags", "implementation", "--edited", "2026-11-24",
                      *roots, "--record", str(record)]
            with redirect_stdout(StringIO()):
                into = S.main(["add", "--subject", "Build files", "--line", "3", "--rule", "Makefiles keep one target per line.", *common])
                new = S.main(["add", "--subject", "Documents", "--line", "8", "--rule", "Documents use no em dashes.", *common])
                again = S.main(["add", "--subject", "Documents", "--line", "8", "--rule", "Documents use no em dashes.", *common])
                dash = S.main(["add", "--subject", "Documents", "--line", "8", "--rule", "Docs \u2014 none.", *common])
                not_owner = S.main(["add", "--subject", "Documents", "--line", "4", "--rule", "A rule from no message.", *common])
            text = record.read_text(encoding="utf-8")
            rules, problems = S.parse_record(text)
            assert (into, new, again, dash, not_owner) == (0, 0, 1, 2, 1), (into, new, again, dash, not_owner)
            assert not problems and "\r" not in text and text.endswith("\n"), problems
            placed = [(rule.subject, rule.text) for rule in rules]
            assert placed == [("Build files", "Makefiles indent with tabs."), ("Build files", "Makefiles keep one target per line."),
                              ("Scripts", "Scripts use pathlib for paths."), ("Scripts", "Shell scripts start with a shebang line."),
                              ("Documents", "Documents use no em dashes.")], placed
            return ("adds a rule with its metadata at the end of its subject's section and a new subject at the end; refuses "
                    "the same rule twice, an em dash and a line with no owner message")

        def flow_round_trip() -> str:
            path = temporary / "a, b {c}" / "log.jsonl"
            words = 'say "no", then: \\ stop'
            message = S.Message("claude", path, 2, "", "s", "", words)
            rules, problems = S.parse_record(f"# R\n\n## S\n\n- A rule.\n{S.metadata_block(message, 'fffffffffff6', ['runtime'], '2026-11-24', 'none', rule_type='duty')}")
            assert not problems and rules[0].origin.log == path and rules[0].origin.key == S.opening_words(words), (problems, rules[0].origin)
            return "a path with commas and braces and words with quotes, a colon and a backslash parse back unchanged"

        def review_note() -> str:
            text = record_text(logs, extra="  - Review note: rests on my reading of the message.\n")
            assert not problem_codes(text, draft=True)
            return expect(text, {"review_note"}) + "; allowed with --draft"

        def coverage_duplicate() -> str:
            other = not_carried_text(logs) + f"- 2026-11-23: {link(logs['session'], 3)}, `Use tabs in`: one-time task\n"
            return expect(record_text(logs), {"coverage_duplicate"}, other)

        def coverage_missing() -> str:
            return expect(record_text(logs), {"coverage_missing"}, not_carried_text(logs, drop=11))

        def reason() -> str:
            return expect(record_text(logs), {"not_carried_reason"}, not_carried_text(logs, reason="seemed minor"))

        def retention() -> str:
            settings = temporary / "claude" / "settings.json"
            unset = S.retention_report(settings, logs["claude"])
            assert "not set" in unset[0] and "logs on disk: 1;" in unset[1], unset
            settings.write_text('{"cleanupPeriodDays": 90}\n', encoding="utf-8", newline="\n")
            assert S.retention_report(settings, logs["claude"])[0] == "cleanupPeriodDays: 90"
            return "reports the setting, or its absence and the 30-day default"

        def cli_index() -> str:
            out = temporary / "index.json"
            code = S.main(["index", "--out", str(out), "--claude-root", str(logs["claude"]), "--codex-root", str(logs["codex"]), "--cwd", "D:\\work\\Fixture"])
            data = out.read_bytes()
            document = json.loads(data)
            assert code == 0 and len(document["messages"]) == 5 and b"\r" not in data and not data.startswith(b"\xef\xbb\xbf")
            return "index writes LF JSON without a BOM and filters by working folder"

        def search_record(text: str, *filters: str) -> tuple[int, str, str]:
            record = temporary / "rule search.md"
            snapshot = text.encode("utf-8")
            record.write_bytes(snapshot)
            mtime = record.stat().st_mtime_ns
            stdout, stderr = StringIO(), StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                status = S.main(["rules", "--record", str(record), *filters])
            assert record.read_bytes() == snapshot and record.stat().st_mtime_ns == mtime
            return status, stdout.getvalue(), stderr.getvalue()

        def rules_text_search() -> str:
            fake_rules = "\n<!--\n- pathlib for paths from a comment.\n-->\n\n~~~\n- pathlib for paths from an example.\n~~~\n"
            status, result, errors = search_record(record_text(logs) + fake_rules, "--query", " pAtHLiB   for paths ")
            assert status == 0 and not errors, (status, result, errors)
            assert result.count("\n") == 2 and result.startswith("- Scripts use pathlib for paths.\n"), result
            assert "[Record line " in result and "rule%20search.md#L" in result, result
            assert link(logs["new"], 3) in result, result
            return "only the rule wording matches, with links to the record and the owner message"

        def rules_tag_search() -> str:
            document = record_text(logs)
            status, result, errors = search_record(document, "--tag", "design")
            assert status == 0 and not errors and result.startswith("- Scripts use pathlib for paths.\n"), result
            assert result.count("\n") == 2, result
            status, result, errors = search_record(document, "--tag", "design", "--query", "Makefiles")
            assert status == 1 and not result and errors == "No matching rules.\n", (status, result, errors)
            return "a tag can be used on its own or narrow the wording matches"

        def rules_legacy_search() -> str:
            source_link = link(temporary / "older (fixture).jsonl", 17)
            document = f"# Decisions\n\n## Documents\n\n- Use LF line endings.\n  - 2026-11-24: {source_link}, `use LF`\n"
            status, result, errors = search_record(document, "--query", "line endings")
            assert status == 0 and not errors and source_link in result, (status, result, errors)
            status, result, errors = search_record(document, "--tag", "design")
            assert status == 1 and not result and "skipped 1 rules without stored tags" in errors, (status, result, errors)
            return "legacy rules remain searchable with their stored links, without opening the cited logs"

        def rules_without_source() -> str:
            status, result, errors = search_record(record_text(logs), "--query", "shebang")
            assert status == 0 and not errors and "Session log unavailable. Opening words `shebang first`." in result, result
            document = "# Decisions\n\n## Documents\n\n- Use LF line endings.\n"
            status, result, errors = search_record(document, "--query", "LF")
            assert status == 0 and not errors and "No owner message recorded." in result, result
            return "a text match remains visible when its owner message is unavailable or unrecorded"

        def rules_missing_query() -> str:
            status, result, errors = search_record(record_text(logs), "--query", " ")
            assert status == 2 and not result and "--query or --tag" in errors, (status, result, errors)
            return "a blank query without a tag reports how to specify a search"

        for name, test in [
            ("folder_name", folder_name), ("claude_index", claude_index), ("claude_queued_earliest", claude_queued),
            ("claude_ide_context", claude_ide), ("claude_subagents_skipped", claude_subagents),
            ("codex_response_items", codex_new_format), ("codex_ide_request", codex_ide), ("codex_user_message_events", codex_old_format),
            ("codex_subagents_skipped", codex_subagent), ("harness_markup", harness_markup), ("session_folder", session_folder), ("local_dates", local_dates), ("source_round_trip", source_round_trip),
            ("url_round_trip", url_round_trip), ("valid_record", valid_record), ("wrong_line", wrong_line), ("wrong_words", wrong_words),
            ("edited_before_origin", edited_early), ("missing_log", missing_log), ("copy_fallback", copy_fallback), ("rewritten_fallback", rewritten_fallback),
            ("copies_named_literally", copies_named_literally), ("unreadable_copy_skipped", unreadable_copy_skipped),
            ("rewritten_other_message_uncovered", rewritten_other_message_uncovered),
            ("format_copy_fallback", format_copy_fallback), ("quotation", quotation),
            ("rule_without_metadata", no_metadata), ("duplicate_id", duplicate_id), ("bad_metadata", bad_metadata), ("untyped_rule", untyped_rule), ("old_source_line", old_source_line),
            ("metadata_command", metadata_command), ("add_command", add_command), ("flow_round_trip", flow_round_trip), ("review_note", review_note),
            ("coverage_duplicate", coverage_duplicate), ("coverage_missing", coverage_missing), ("not_carried_reason", reason),
            ("retention", retention), ("cli_index", cli_index),
            ("rules_text_search", rules_text_search), ("rules_tag_search", rules_tag_search),
            ("rules_legacy_search", rules_legacy_search), ("rules_without_source", rules_without_source),
            ("rules_missing_query", rules_missing_query),
        ]:
            check(name, test)
        after = {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in before}
        results.append(("logs_read_only", before == after, f"{len(before)} sample logs kept their SHA-256 hashes"))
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
