#!/usr/bin/env python3
"""Tests for scripts/context_management/tasks.py."""

from __future__ import annotations

import json
import os
import secrets
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("context_management/tasks.py")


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
             {"type": "user", "message": {"role": "user", "content": S.MARKER + " Task has changes"}},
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
    tasks = S.TaskList(root)
    results = []

    def expect(name, call, ok=True, code=None):
        try:
            reply = tasks.run(call)
            passed = ok
        except S.Refusal as refusal:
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
            reply, passed = S.check_origin({"log": str(source), "line": line, "words": words}), ok
        except S.Refusal as refusal:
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
                           ("check_git_no_subcommand_refused", ["git", "--no-pager"], False),
                           ("check_git_c_without_folder_refused", ["git", "-C"], False)):
        try:
            reply, passed = S.check_argv(argv), ok
        except S.Refusal as refusal:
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
        except S.Refusal as error:
            refused = error.code == "checkpoint_taken"
        else:
            refused = False
        results.append({"case": "reserved_" + state, "passed": refused, "reply": {}})
    # A task's growing fields stay within KEPT; what leaves is in its overflow file, word for word, and counted.
    side = S.TaskList(work / "trim")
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
    results.append({"case": "history_trimmed", "passed": len(held_task["history"]) == S.KEPT["history"]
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
    wide = [f"docs/file_{k}.md" for k in range(S.FILES_SHOWN + 5)]
    reply = side.run({"action": "step", "id": trimmed, **t, "text": "many files", "next": "n", "files": wide,
                      "pending": None, "questions": None})
    results.append({"case": "every_listed_file_kept", "passed": side.run({"action": "show", "id": trimmed})["task"]
                    ["files"] == wide and "files" not in reply.get("archived", {}), "reply": reply})
    # Before the hooks run there is no hook block, so a call may leave session out and name the harness only.
    saved = {name: os.environ.pop(name, None) for name in S.SESSION_VARIABLES.values()}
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
    recorded = [i for i in S.read_list(root / "context" / S.LIST_FILE) if i["id"] == first][0]
    if recorded.get("debrief") != {"ids": ["abcdefabcdef"]}:
        raise AssertionError(f"verify must record the debrief ids: {recorded.get('debrief')}")
    expect("verify_check", {"action": "verify", "id": second, **b, "evidence": None,
                            "debrief": "the check covers it; nothing beyond the code"})
    # A restart of the task while its check runs makes a new claim: the earlier call's verdict is refused.
    restarted = expect("add_restarted", {"action": "add", "text": "Restarted while checked", "origin": {"parent": first},
                                         **{**base, "check": check_ok}})["id"]
    expect("start_restarted", {"action": "start", "id": restarted, **b, "next": "run", "checkpoint": None,
                               "switch": None})
    real_gather = S.TaskList.gather_evidence

    def restarted_meanwhile(self, items, call):
        evidence = real_gather(self, items, call)
        with S.locked(self.lock):
            now_items = S.read_list(self.path)
            # Started again in the same millisecond: the start time is the same, the claim is not.
            next(i for i in now_items if i["id"] == call["id"])["claim"]["token"] = secrets.token_hex(8)
            S.write_atomic(self.path, S.dump(now_items))
        return evidence
    S.TaskList.gather_evidence = restarted_meanwhile
    try:
        expect("verify_refused_after_a_restart", {"action": "verify", "id": restarted, **b, "evidence": None,
                                                  "debrief": "nothing beyond the code"}, False, "claim_changed")
    finally:
        S.TaskList.gather_evidence = real_gather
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
    S.TaskList.gather_evidence = removed_meanwhile
    try:
        expect("verify_refused_when_its_debrief_went", {"action": "verify", "id": gone, **b, "evidence": None,
                                                        "debrief": ["abcdefabcdef"]}, False, "debrief")
    finally:
        S.TaskList.gather_evidence = real_gather
        debrief_doc.write_text(kept_debrief, encoding="utf-8", newline="\n")
    expect("verify_debrief_back", {"action": "verify", "id": gone, **b, "evidence": None, "debrief": ["abcdefabcdef"]})
    third = expect("add_failing_check", {"action": "add", "text": "Fourth", "origin": {"parent": first},
                                         **{**base, "check": [sys.executable, "-c", "raise SystemExit(3)"]}})["id"]
    expect("start_failing", {"action": "start", "id": third, **b, "next": "run", "checkpoint": None, "switch": None})
    expect("verify_failing_check", {"action": "verify", "id": third, **b, "evidence": None,
                                    "debrief": "nothing beyond the code"}, False, "check_failed")
    expect("block_owner", {"action": "block", "id": third, **b, "kind": "owner", "reason": "needs an answer",
                           "blocker_id": None})
    legacy = S.read_list(tasks.path)
    blocked = next(item for item in legacy if item["id"] == third)
    blocked["checkpoint"] = "work/blocked.md"
    (root / blocked["checkpoint"]).write_bytes(old.read_bytes())
    S.write_atomic(tasks.path, S.dump(legacy))
    before = tasks.path.read_bytes()
    expect("unblock_keeps_managed", {"action": "unblock", "id": third, **b, "next": "go", "checkpoint": "work/new.md",
           "origin": {"log": str(log), "line": 3, "words": "drop the second task"}}, False, "checkpoint_managed")
    results.append({"case": "blocked_binding_preserved", "passed": before == tasks.path.read_bytes(), "reply": {}})
    blocked["checkpoint"] = str((root / "work/blocked.md").resolve())
    S.write_atomic(tasks.path, S.dump(legacy))
    resume = {"action": "unblock", "id": third, **b, "next": "go",
              "origin": {"log": str(log), "line": 3, "words": "drop the second task"}}
    expect("absolute_managed_stays", {**resume, "checkpoint": "work/new.md"}, False, "checkpoint_managed")
    expect("absolute_rebind_refused", {**resume, "checkpoint": blocked["checkpoint"]}, False, "checkpoint_path")
    expect("absolute_normalized", {**resume, "checkpoint": "work/blocked.md"})
    normalized = next(item for item in S.read_list(tasks.path) if item["id"] == third)
    results.append({"case": "relative_saved", "passed": normalized["checkpoint"] == "work/blocked.md", "reply": {}})
    blocked["checkpoint"] = "context"
    S.write_atomic(tasks.path, S.dump(legacy))
    expect("unblock_directory", {**resume, "checkpoint": "work/new.md"})
    blocked["checkpoint"] = "../legacy.md"
    S.write_atomic(tasks.path, S.dump(legacy))
    results.append({"case": "legacy_path_reported", "passed": any(third in message and "checkpoint" in message
                    for message in S.validate(legacy, root)), "reply": {}})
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
    script = Path(S.__file__).resolve()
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
    kept = S.read_list(tasks.path)
    texts = sorted(i["text"] for i in kept)
    results.append({"case": "parallel_adds_all_kept", "passed": codes == [0] * 24 and len(kept) == 25 and
                    texts == sorted(["Parent"] + [f"Parallel {n}" for n in range(24)]),
                    "reply": {"codes": codes, "tasks": len(kept)}})
    results.append({"case": "no_lock_left", "passed": not tasks.lock.exists(), "reply": {}})
    # The lock is the operating system's: a file left by a call that stopped, or by a process that ended holding it,
    # never blocks; a process that runs and holds it makes a call wait, then refuse as busy.
    probe = root / "context" / ".probe.lock"
    probe.write_text("12345 held", encoding="utf-8")
    with S.locked(probe, wait=0.2):
        left_taken = True
    take = ("import msvcrt, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
            "msvcrt.locking(h, msvcrt.LK_NBLCK, 1)" if os.name == "nt" else
            "import fcntl, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
            "fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)")
    subprocess.run([sys.executable, "-c", take + "; os._exit(0)", str(probe)], check=True, creationflags=flags)
    with S.locked(probe, wait=0.2):
        ended_taken = True
    holder = subprocess.Popen([sys.executable, "-c", take + "; print('held', flush=True); sys.stdin.read()",
                               str(probe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, creationflags=flags)
    try:
        ready = holder.stdout.readline().strip() == "held"
        try:
            with S.locked(probe, wait=0.3):
                live_taken = True
        except S.Refusal:
            live_taken = False
    finally:
        holder.stdin.close()
        holder.wait()
        holder.stdout.close()
    with S.locked(probe, wait=0.2):   # the holder ended: the next call takes the lock and removes the file
        pass
    results.append({"case": "lock_held_only_by_a_running_holder",
                    "passed": left_taken and ended_taken and ready and not live_taken and not probe.exists(),
                    "reply": {"ready": ready, "live_taken": live_taken, "left": probe.exists()}})
    (root / "context" / "READY.json").write_text(json.dumps([{"id": "3a5598bd0505", "action": "Old item",
        "state": "verified", "links": ["docs/feature.md"], "depends_on": [], "checkpoint": "docs/feature.md"}]),
        encoding="utf-8")
    expect("migrate_into_full_list", {"action": "migrate", "from": "context/READY.json"}, False, "not_empty")
    other = S.TaskList(work / "other")
    (work / "other" / "context").mkdir(parents=True)
    (work / "other" / "docs").mkdir()
    (work / "other" / "docs" / "feature.md").write_text("# Feature\n", encoding="utf-8")
    (work / "other" / "context" / "READY.json").write_text((root / "context" / "READY.json").read_text(encoding="utf-8"),
                                                           encoding="utf-8")
    try:
        moved = other.run({"action": "migrate", "from": "context/READY.json"})
        migrated_ok = moved["migrated"] == ["3a5598bd0505"] and S.validate(S.read_list(other.path), other.root) == []
    except S.Refusal as refusal:
        moved, migrated_ok = {"error": refusal.code, "message": refusal.message}, False
    results.append({"case": "migrate_ready_list", "passed": migrated_ok, "reply": moved})
    failed = [r for r in results if not r["passed"]]
    print(json.dumps({"ok": not failed, "cases": len(results), "failed": failed}, indent=1))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
