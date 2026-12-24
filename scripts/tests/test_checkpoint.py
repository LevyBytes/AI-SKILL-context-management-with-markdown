#!/usr/bin/env python3
"""Tests for scripts/context_management/checkpoint.py."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("context_management/checkpoint.py")


def self_test(work: Path) -> int:
    if work.exists() and any(work.iterdir()):
        print(json.dumps({"ok": False, "error": "work_not_empty"}))
        return 1
    root = work / "project"
    root.mkdir(parents=True)
    name = "work/task/checkpoint.md"
    results = []

    def call(passes, case, **fields):
        if fields.get("action") in ("add", "supersede", "resolve"):
            fields = {"harness": "claude", "session": "A", **fields}
        reply = S.answer(root, fields)
        results.append({"case": case, "passed": reply["ok"] == passes, "detail": None if reply["ok"] == passes else reply})
        return reply

    def expect(case, passed, detail=None):
        results.append({"case": case, "passed": bool(passed), "detail": detail})

    call(False, "add_before_create", action="add", file=name, kind="objective", text="x")
    call(True, "create", action="create", file=name)
    call(False, "create_twice", action="create", file=name)
    call(False, "outside_project", action="create", file="../elsewhere.md")
    first = call(True, "add_objective", action="add", file=name, kind="objective", text="Ship the page")
    second = call(True, "objective_takes_the_place", action="add", file=name, kind="objective", text="Ship two pages")
    path, archive = root / name, root / "work/task/checkpoint_archive.md"
    text = path.read_text(encoding="utf-8")
    expect("one_objective_in_file", "Ship two pages" in text and "Ship the page" not in text, text)
    old = archive.read_text(encoding="utf-8")
    expect("old_objective_archived_word_for_word", "--> Ship the page\n" in old and
           f"superseded by {second['id']}" in old and first["id"] in old, old)
    call(False, "unknown_kind", action="add", file=name, kind="plan", text="x")
    call(False, "two_lines", action="add", file=name, kind="constraint", text="a\nb")
    call(False, "too_long", action="add", file=name, kind="constraint", text="x" * 401)
    call(False, "extra_field", action="add", file=name, kind="constraint", text="x", note="y")
    rule = call(True, "add_constraint", action="add", file=name, kind="constraint", text="No Git; owner line 12")
    goal = call(True, "add_subgoal", action="add", file=name, kind="subgoal", text="Link the page from the README")
    new = call(True, "supersede", action="supersede", file=name, id=rule["id"], text="No Git and no installs")
    text = path.read_text(encoding="utf-8")
    expect("superseded_text_replaced", "No Git and no installs" in text and "owner line 12" not in text)
    old = archive.read_text(encoding="utf-8")
    expect("superseded_entry_archived_word_for_word", "--> No Git; owner line 12\n" in old and
           f"superseded by {new['id']}" in old and rule["id"] in old, old)
    call(False, "supersede_unknown", action="supersede", file=name, id="ffffffff", text="x")
    call(True, "resolve", action="resolve", file=name, id=goal["id"], reason="linked")
    expect("resolved_entry_archived_with_reason", "Link the page from the README" not in
           path.read_text(encoding="utf-8") and "resolved: linked" in archive.read_text(encoding="utf-8"))
    # Budget: observations are archived oldest first, word for word, and the steering entries stay.
    seen = [("observation %03d " % n).ljust(380, "x") for n in range(40)]
    archived = []
    for line in seen:
        reply = call(True, "add_observation", action="add", file=name, kind="observation", text=line)
        archived += reply.get("archived_for_room", [])
    text, old = path.read_text(encoding="utf-8"), archive.read_text(encoding="utf-8")
    kept = [line for line in seen if line in text]
    expect("file_within_budget", len(text) <= S.BUDGET, len(text))
    expect("oldest_archived_newest_kept", kept and kept == seen[-len(kept):] and len(archived) == 40 - len(kept),
           [len(kept), len(archived)])
    expect("archived_word_for_word", all(f"--> {line}\n" in old for line in seen[:40 - len(kept)]))
    expect("steering_entries_stay", "No Git and no installs" in text and "Ship two pages" in text)
    shown = call(True, "show", action="show", file=name)
    expect("show_lists_entries", len(shown["entries"]) == len(kept) + 2 and shown["chars"] == len(text), shown["chars"])
    call(True, "check_clean", action="check", file=name)
    # Only steering entries: the add is refused instead of dropping one of them.
    full = "work/task/full.md"
    call(True, "create_full", action="create", file=full)
    for n in range(12):
        call(True, "fill_constraints", action="add", file=full, kind="constraint", text=("constraint %d " % n).ljust(400, "x"))
    refused = call(False, "full_refused", action="add", file=full, kind="constraint", text="one more".ljust(400, "x"))
    expect("full_names_the_fix", refused.get("error") == "full" and "supersede" in (refused.get("fix") or ""), refused)
    expect("full_changes_nothing", "one more" not in (root / full).read_text(encoding="utf-8")
           and not (root / "work/task/full_archive.md").exists())
    # An observation that fits only by leaving at once is refused, not added straight to the archive.
    tight = "work/task/tight.md"
    call(True, "create_tight", action="create", file=tight)
    for n in range(12):
        call(True, "fill_tight", action="add", file=tight, kind="constraint", text=("rule %d " % n).ljust(400, "x"))
    room = S.BUDGET - len((root / tight).read_text(encoding="utf-8"))
    seen_late = call(False, "observation_too_big", action="add", file=tight, kind="observation",
                     text="late sight ".ljust(400, "y"))
    expect("new_entry_never_archived_at_once", seen_late.get("error") == "full"
           and not (root / "work/task/tight_archive.md").exists()
           and "late sight" not in (root / tight).read_text(encoding="utf-8") and room < 400, [room, seen_late])
    # A checkpoint write that fails after its entries were archived is sent again: the archive gets no second row.
    retry = "work/retry/checkpoint.md"
    call(True, "create_retry", action="create", file=retry)
    gone = call(True, "add_retry", action="add", file=retry, kind="subgoal", text="finish the retry case")
    real_write = S.task_list.write_atomic

    def fail_once(target, text):   # the archive is written; the checkpoint's own write fails once
        if target.name.endswith("_archive.md"):
            return real_write(target, text)
        S.task_list.write_atomic = real_write
        raise OSError("the disk is full")
    S.task_list.write_atomic = fail_once
    try:
        failed = S.answer(root, {"action": "resolve", "file": retry, "harness": "claude", "session": "A",
                               "id": gone["id"], "reason": "done"})
    finally:
        S.task_list.write_atomic = real_write
    expect("write_failure_is_a_refusal", failed.get("error") == "write_failed" and "send the same call again"
           in (failed.get("fix") or ""), failed)
    call(True, "resolve_retried", action="resolve", file=retry, id=gone["id"], reason="done")
    rows = (root / "work/retry/checkpoint_archive.md").read_text(encoding="utf-8").count(gone["id"])
    expect("retry_archives_once", rows == 1, rows)
    # A supersede retried after a failed checkpoint write: the archive names only the replacement that took effect.
    old = call(True, "add_for_supersede", action="add", file=retry, kind="subgoal", text="first wording")
    S.task_list.write_atomic = fail_once
    try:
        S.answer(root, {"action": "supersede", "file": retry, "harness": "claude", "session": "A", "id": old["id"],
                      "text": "second wording"})
    finally:
        S.task_list.write_atomic = real_write
    __import__("time").sleep(0.002)   # the retry's replacement gets a later time, so another id
    took = call(True, "supersede_retried", action="supersede", file=retry, id=old["id"], text="second wording")
    archived = [line for line in (root / "work/retry/checkpoint_archive.md").read_text(encoding="utf-8").splitlines()
                if old["id"] in line]
    expect("retried_supersede_names_the_replacement_that_took_effect",
           len(archived) == 1 and f"superseded by {took['id']}" in archived[0], archived)
    # The archive's last line keeps its text: a whole row without its final newline, and a row cut short by an
    # older append, each stay as a line of their own, and the next row follows them.
    archive = root / "work/retry/checkpoint_archive.md"
    whole_rows = archive.read_text(encoding="utf-8")
    archive.write_text(whole_rows.rstrip("\n"), encoding="utf-8", newline="\n")
    more = call(True, "add_after_no_newline", action="add", file=retry, kind="observation", text="seen once")
    call(True, "resolve_after_no_newline", action="resolve", file=retry, id=more["id"], reason="seen")
    kept_rows = archive.read_text(encoding="utf-8")
    expect("whole_last_row_kept_without_newline", kept_rows.startswith(whole_rows) and more["id"] in
           kept_rows.split(whole_rows, 1)[1], kept_rows[-300:])
    archive.write_text(kept_rows + '- <!-- {"id": "partial', encoding="utf-8", newline="\n")
    call(True, "resolve_after_partial", action="resolve", file=retry, id=took["id"], reason="done")
    repaired = archive.read_text(encoding="utf-8")
    expect("partial_archive_row_kept", repaired.startswith(kept_rows + '- <!-- {"id": "partial\n')
           and repaired.endswith("\n") and took["id"] in repaired.split("partial\n", 1)[1], repaired[-300:])
    # A move whose checkpoint write failed is undone in the archive by the next write, whichever entry it changes,
    # and a reason holding ' --> ' is read whole, so a retry still leaves one row.
    stays = call(True, "add_stays", action="add", file=retry, kind="observation", text="stays in the checkpoint")
    S.task_list.write_atomic = fail_once
    try:
        S.answer(root, {"action": "resolve", "file": retry, "harness": "claude", "session": "A", "id": stays["id"],
                      "reason": "marker } --> in reason"})
    finally:
        S.task_list.write_atomic = real_write
    left = archive.read_text(encoding="utf-8").count(stays["id"])
    call(True, "add_other_after_failure", action="add", file=retry, kind="observation", text="another sight")
    reconciled = archive.read_text(encoding="utf-8").count(stays["id"])
    S.task_list.write_atomic = fail_once
    try:
        S.answer(root, {"action": "resolve", "file": retry, "harness": "claude", "session": "A", "id": stays["id"],
                      "reason": "marker } --> in reason"})
    finally:
        S.task_list.write_atomic = real_write
    call(True, "resolve_marker_retried", action="resolve", file=retry, id=stays["id"], reason="marker } --> in reason")
    expect("failed_move_reconciled_and_marker_read_whole", left == 1 and reconciled == 0
           and archive.read_text(encoding="utf-8").count(stays["id"]) == 1
           and S.split_entry('- <!-- {"why": "a } --> b"} --> text') == ({"why": "a } --> b"}, "text"),
           [left, reconciled, archive.read_text(encoding="utf-8").count(stays["id"])])
    # show and check describe one read of the file.
    reads = []
    real_read = Path.read_text

    def counted(self, *args, **kwargs):
        if self.name == "checkpoint.md" and "retry" in self.parts:
            reads.append(1)
        return real_read(self, *args, **kwargs)
    Path.read_text = counted
    try:
        shown = call(True, "show_one_read", action="show", file=retry)
        checked = call(True, "check_one_read", action="check", file=retry)
    finally:
        Path.read_text = real_read
    expect("show_and_check_read_once", len(reads) == 2 and shown["chars"] == len(real_read(root / retry))
           and checked["chars"] == shown["chars"], [len(reads), shown.get("chars"), checked.get("chars")])
    # A hand edit is found, and stops further writes until removed.
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("\n## Addition 2026-01-01\n\n- free prose\n")
    bad = call(False, "check_finds_hand_edit", action="check", file=name)
    expect("hand_edit_named", "unknown section" in bad.get("message", "") and "not an entry" in bad.get("message", ""),
           bad.get("message"))
    call(False, "add_refused_after_hand_edit", action="add", file=name, kind="observation", text="x")
    expect("hand_edit_fix_keeps_text", "keep each line's text" in (bad.get("fix") or ""), bad.get("fix"))
    # A hand-written checkpoint, such as the one setup writes for a router, is refused whole and left as it is.
    prose = root / "work" / "prose.md"
    prose.write_text("---\nDocument Type: \"checkpoint\"\n---\n\n# Claude checkpoint\n\n## Next\n\n- Resume.\n",
                     encoding="utf-8", newline="\n")
    before = prose.read_bytes()
    written = call(False, "hand_written_refused", action="add", file="work/prose.md", kind="observation", text="x")
    expect("hand_written_named", written.get("error") == "hand_written" and "edit it by hand" in (written.get("fix") or "")
           and "remove" not in (written.get("fix") or "") and prose.read_bytes() == before, written)
    # Only the session holding the task that names a checkpoint may change it; anyone may read it.
    held = "work/held/checkpoint.md"
    call(True, "create_held", action="create", file=held)
    call(False, "no_harness", action="add", file=held, harness="other", session="A", kind="observation", text="x")
    call(True, "open_before_a_task_names_it", action="add", file=held, session="B", kind="observation", text="by B")
    tl = S.task_list.TaskList(root)
    log = work / "session.jsonl"
    log.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "do it please"}}) + "\n",
                   encoding="utf-8")
    task = tl.run({"action": "add", "text": "Held task", "target": "docs/a.md", "depends_on": [], "links": [],
                   "check": None, "allowed": ["edit docs/a.md"], "excluded": ["Git"],
                   "origin": {"log": str(log), "line": 1, "words": "do it"}})
    started = tl.run({"action": "start", "id": task.get("id"), "harness": "claude", "session": "A", "next": "n",
                      "checkpoint": held, "switch": None})
    expect("task_names_the_checkpoint", started.get("state") == "in progress", [task, started])
    other = call(False, "other_session_refused", action="add", file=held, session="B", kind="observation", text="B again")
    expect("refusal_names_the_holder", other.get("error") == "not_claimed" and "session A" in other.get("message", "")
           and "B again" not in (root / held).read_text(encoding="utf-8"), other)
    call(False, "other_harness_refused", action="add", file=held, harness="codex", kind="observation", text="x")
    mine = call(True, "holder_adds", action="add", file=held, kind="constraint", text="Holder's entry")
    call(False, "other_session_cannot_resolve", action="resolve", file=held, session="B", id=mine["id"], reason="x")
    call(False, "other_session_cannot_supersede", action="supersede", file=held, session="B", id=mine["id"], text="x")
    call(True, "other_session_reads", action="show", file=held)
    # A second name for the same file, made after the task started, is the same checkpoint.
    alias = Path(held).with_name("alias_checkpoint.md").as_posix()
    os.link(root / held, root / alias)
    call(False, "hard_link_alias_refused", action="add", file=alias, session="B", kind="observation", text="via alias")
    # Even the holder writes only through the task's own name: a write through the other would replace only that name.
    through = call(False, "holder_alias_refused", action="add", file=alias, kind="observation", text="via alias")
    expect("alias_names_the_path_to_use", through.get("error") == "other_name" and held in (through.get("fix") or "")
           and "via alias" not in (root / held).read_text(encoding="utf-8"), through)
    (root / alias).unlink()
    call(True, "create_free", action="create", file="work/free/checkpoint.md")
    call(True, "a_checkpoint_no_task_names_stays_open", action="add", file="work/free/checkpoint.md", session="B",
         kind="observation", text="B's own")
    # A generic title is not the writer's mark: only the note create writes makes a file managed.
    titled = root / "work" / "titled.md"
    titled.write_text(f"{S.TITLE}\n\n## Objective\n\n", encoding="utf-8", newline="\n")
    refused = call(False, "title_alone_is_hand_written", action="add", file="work/titled.md", kind="observation",
                   text="x")
    expect("title_alone_named_hand_written", refused.get("error") == "hand_written", refused)
    # A handover that commits while a write waits for the task list wins: the outgoing holder's write is refused.
    import threading
    gate = threading.Event()
    reply = {}

    def outgoing_write():
        gate.wait()
        reply.update(S.answer(root, {"action": "add", "file": held, "harness": "claude", "session": "A",
                                   "kind": "observation", "text": "late write by A"}))
    with S.task_list.locked(tl.lock):
        writer = threading.Thread(target=outgoing_write)
        writer.start()
        gate.set()
        writer.join(0.5)
        expect("write_waits_for_the_task_list", writer.is_alive() and not reply, reply)
        items = S.task_list.read_list(tl.path)
        for item in items:
            if item["id"] == task["id"]:
                item["claim"] = {"harness": "claude", "session": "C", "at": S.task_list.now()}
        S.task_list.write_atomic(tl.path, json.dumps(items, indent=1, ensure_ascii=False) + "\n")
    writer.join(15)
    expect("outgoing_write_refused_after_handover", reply.get("error") == "not_claimed"
           and "late write by A" not in (root / held).read_text(encoding="utf-8"), reply)
    # Unblocking checks the checkpoint again: another task may have taken it while this one was blocked.
    blocked = tl.run({"action": "block", "id": task["id"], "harness": "claude", "session": "C", "kind": "dependency",
                      "reason": "waits", "blocker_id": None})
    if blocked.get("state") == "blocked":
        second = tl.run({"action": "add", "text": "Second task", "target": "docs/b.md", "depends_on": [], "links": [],
                         "check": None, "allowed": ["edit docs/b.md"], "excluded": ["Git"],
                         "origin": {"log": str(log), "line": 1, "words": "do it"}})
        took = tl.run({"action": "start", "id": second["id"], "harness": "claude", "session": "D", "next": "n",
                       "checkpoint": held, "switch": None})
        try:
            tl.run({"action": "unblock", "id": task["id"], "harness": "claude", "session": "C", "next": "n",
                    "origin": None})
            unblocked = "accepted"
        except S.task_list.Refusal as refusal:
            unblocked = refusal.code
        expect("unblock_refuses_a_taken_checkpoint", took.get("state") == "in progress"
               and unblocked == "checkpoint_taken"
               and next(i for i in S.task_list.read_list(tl.path) if i["id"] == task["id"])["state"] == "blocked",
               [took, unblocked])
        # A second name for a checkpoint in progress, such as a hard link, is the same checkpoint.
        taken_alias = Path(held).with_name("alias_of_taken.md").as_posix()
        os.link(root / held, root / taken_alias)
        third = tl.run({"action": "add", "text": "Third task", "target": "docs/c.md", "depends_on": [], "links": [],
                        "check": None, "allowed": ["edit docs/c.md"], "excluded": ["Git"],
                        "origin": {"log": str(log), "line": 1, "words": "do it"}})
        try:
            tl.run({"action": "start", "id": third["id"], "harness": "claude", "session": "E", "next": "n",
                    "checkpoint": taken_alias, "switch": None})
            aliased = "accepted"
        except S.task_list.Refusal as refusal:
            aliased = refusal.code
        expect("start_refuses_a_second_name_for_a_taken_checkpoint", aliased == "checkpoint_taken", aliased)
    else:
        expect("unblock_refuses_a_taken_checkpoint", False, blocked)
    failed = [r for r in results if not r["passed"]]
    print(json.dumps({"ok": not failed, "cases": len(results), "failed": failed}, indent=1, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
