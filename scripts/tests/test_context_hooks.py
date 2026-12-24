#!/usr/bin/env python3
"""Tests for scripts/context_management/context_hooks.py."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("context_management/context_hooks.py")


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
    tl = S.task_list.TaskList(root)
    origin = {"log": str(log), "line": 1, "words": "rename the list"}
    base = {"allowed": ["edit docs"], "excluded": ["Git"], "check": None, "depends_on": [], "links": []}
    t1 = tl.run({"action": "add", "text": "Task one", "origin": origin, "target": "docs/a.md", **base})["id"]
    t2 = tl.run({"action": "add", "text": "Task two", "origin": {"parent": t1}, "target": "docs/b.md", **base})["id"]
    results = []

    def hook(harness, event, session, part=None, **fields):
        data = {"hook_event_name": event, "session_id": session, "cwd": str(root), **fields}
        output, code = S.run_hook(root, harness, part, json.dumps(data))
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
    expect("start_block_freshness_line_bounded", len(ctx(out)) <= S.BUDGET and "Freshness: 1 name in the instruction "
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
    expect("rules_block_sends_safety_first", in_order(ctx(out), S.SAFETY_HEADING, "5afe5afe0001: Ask before any install.",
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
    for part in S.RULES_PARTS:
        data = {"hook_event_name": "SessionStart", "session_id": "C", "cwd": str(big), "source": "startup"}
        output, _ = S.run_hook(big, "claude", part, json.dumps(data))
        blocks.append(ctx(output or {}))
    first = [rid for rid in ids if f"- {rid}:" in blocks[0]]
    second = [rid for rid in ids if f"- {rid}:" in blocks[1]]
    left = len(ids) - len(first) - len(second)
    expect("rules_split_into_two_blocks", first and second and first + second == ids[:len(first) + len(second)]
           and max(map(len, blocks)) <= S.BUDGET, [len(first), len(second), [len(block) for block in blocks]])
    expect("rules_overflow_counted", left > 0 and f"- {left} more rules tagged runtime did not fit" in blocks[1], left)
    expect("rules_block_no_safety_heading_without_safety_rules", S.SAFETY_HEADING not in blocks[0], blocks[0][:300])
    seen = json.loads(S.task_list.state_file(big, "claude", "C").read_text(encoding="utf-8"))["seen"]["universal"]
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
    otl = S.task_list.TaskList(over)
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
        for part in S.STATE_PARTS:
            data = {"hook_event_name": "SessionStart", "session_id": session, "cwd": str(folder), "source": source}
            output, _ = S.run_hook(folder, "claude", part, json.dumps(data))
            texts.append(ctx(output or {}))
        return texts

    parts = state_parts(over, "O", "compact")
    both = "\n".join(parts)
    expect("oversized_blocks_within_budget", 0 < len(parts[0]) <= S.BUDGET and 0 < len(parts[1]) <= S.BUDGET,
           [len(p) for p in parts])
    whole = allowed + excluded + [pad("next", 1, 300)]
    expect("oversized_constraints_sent_whole", all(text in parts[0] for text in whole),
           [text[:20] for text in whole if text not in parts[0]])
    expect("oversized_owner_rules_all_sent", all(f"- {n:012x}: {pad('rule', n, 300)}" in both for n in range(1, 14)),
           [n for n in range(1, 14) if f"- {n:012x}:" not in both])
    ostate = json.loads(S.task_list.state_file(over, "claude", "O").read_text(encoding="utf-8"))
    entry = ostate["compactions"][-1]
    # The task record keeps 12 of the 35 pending items and 20 of the 273 steps; the blocks say where the rest are.
    cut = entry.get("left", {}).get("pending items", 0)
    kept_pending = S.task_list.KEPT["pending"]
    expect("oversized_pending_sent_or_counted", sum(text in both for text in pending) == kept_pending - cut and
           all(text in both for text in pending[:kept_pending - cut]), entry.get("left"))
    expect("oversized_archived_pending_named", f"The task's pending items, and {35 - kept_pending} more in "
           f"context/TASKS_overflow/{big_id}.jsonl:" in both, [l for l in both.split("\n") if "pending items" in l])
    lines = parts[0].split("\n")
    expect("oversized_nothing_cut_silently", (not entry.get("left") and not lines[1].startswith(f"{S.MARKER} Not sent"))
           or (lines[1].startswith(f"{S.MARKER} Not sent") and f'"id": "{big_id}"' in lines[1]), lines[1])
    expect("oversized_steps_newest_sent", pad("step", 273, 200) in both and pad("step", 268, 200) not in both
           and "The task's newest steps, of 273:" in both)
    expect("compaction_entry_records_sizes_not_delivery", "delivered" not in entry and entry.get("event") ==
           "SessionStart" and entry.get("sent_chars") == [len(parts[0]), len(parts[1])] and entry.get("budget") ==
           S.BUDGET, entry)
    expect("sent_record_kept_per_part", [s["part"] for s in ostate["sent"][-2:]] == ["state", "state2"]
           and ostate["sent"][-2]["chars"] == len(parts[0]), ostate["sent"][-2:])
    out, _ = hook("claude", "SessionStart", "A", S.CHECKPOINT_PART, source="startup")
    expect("checkpoint_part_silent_without_a_task", out == {}, out)
    data = {"hook_event_name": "SessionStart", "session_id": "O", "cwd": str(over), "source": "compact"}
    sent = ctx(S.run_hook(over, "claude", S.CHECKPOINT_PART, json.dumps(data))[0] or {})
    expect("checkpoint_sent_whole", all(text in sent for text in ("Finish the oversized task", "No Git; the owner's "
           "line 1", "Editing the list by hand is refused", "## Dead ends", note_name)) and "Cut here" not in sent
           and len(sent) <= S.BUDGET, sent[:400])
    # A link made after both tasks started can make two tasks' checkpoints one file: it is sent to neither.
    alias_name = "work/task/alias_checkpoint.md"
    os.link(over / note_name, over / alias_name)
    o_probe = S.Hooks(over, "claude", {"session_id": "O", "hook_event_name": "SessionStart"})
    listed = o_probe.tasks()
    other_task = {"id": "000000000abc", "text": "Other", "state": "in progress", "checkpoint": alias_name,
                  "claim": {"harness": "codex", "session": "P"}}
    shared_block = o_probe.checkpoint_block(listed + [other_task])
    alone_block = o_probe.checkpoint_block(listed)
    (over / alias_name).unlink()
    expect("checkpoint_shared_through_a_link_not_sent", f"is the same file as {alias_name}" in shared_block
           and "codex session P" in shared_block and "Finish the oversized task" not in shared_block
           and "Finish the oversized task" in alone_block, shared_block[-300:])
    (over / note_name).write_text("---\nDocument Type: \"checkpoint\"\n---\n\n# Checkpoint\n\n" + "".join(f"- hand line {n} " + "y" * 180 + "\n"
                                                              for n in range(80)), encoding="utf-8")
    sent = ctx(S.run_hook(over, "claude", S.CHECKPOINT_PART, json.dumps(data))[0] or {})
    expect("oversized_checkpoint_cut_and_named", len(sent) <= S.BUDGET and "hand line 0 " in sent and
           "hand line 79 " not in sent and f"{S.MARKER} Cut here" in sent, [len(sent), sent[-300:]])
    (over / note_name).write_text("# Notes\n\nPROJECT TEXT THAT IS NOT A CHECKPOINT\n", encoding="utf-8")
    sent = ctx(S.run_hook(over, "claude", S.CHECKPOINT_PART, json.dumps(data))[0] or {})
    expect("non_checkpoint_named_not_sent", "is not a checkpoint" in sent and "NOT A CHECKPOINT" not in sent, sent)
    (over / note_name).write_bytes(b"\xff\xfe not UTF-8 \x80\n")
    reply, code = S.run_hook(over, "claude", S.CHECKPOINT_PART, json.dumps(data))
    expect("undecodable_checkpoint_said", code == 0 and "cannot be read" in ctx(reply or {}), [code, reply])
    (over / note_name).unlink()
    sent = ctx(S.run_hook(over, "claude", S.CHECKPOINT_PART, json.dumps(data))[0] or {})
    expect("missing_checkpoint_said", "cannot be read" in sent, sent)

    # The held call: session O was compacted above, so its first call that is not a read is refused once.
    checkpoints.answer(over, {"action": "create", "file": note_name})
    checkpoints.answer(over, {"action": "add", "file": note_name, "harness": "claude", "session": "O",
                              "kind": "dead_end", "text": "Tried it by hand"})

    def tool(folder, session, name, harness="claude", **tool_input):
        data = {"hook_event_name": "PreToolUse", "session_id": session, "cwd": str(folder), "tool_name": name,
                "tool_input": tool_input}
        output, _ = S.run_hook(folder, harness, None, json.dumps(data))
        special = (output or {}).get("hookSpecificOutput") or {}
        return special.get("permissionDecision"), special.get("permissionDecisionReason") or "", \
            special.get("additionalContext") or ""

    def o_state():
        return json.loads(S.task_list.state_file(over, "claude", "O").read_text(encoding="utf-8"))

    decision, _, _ = tool(over, "O", "Read", file_path="docs/a.md")
    expect("gate_lets_reads_through", decision is None and o_state()["gate"].get("armed_at"), decision)
    passed = [tool(over, "O", name, query="select:Edit")[0] for name in ("Grep", "Glob", "LS", "NotebookRead", "ToolSearch")]
    expect("gate_lets_every_read_tool_through", passed == [None] * 5 and o_state()["gate"].get("armed_at"), passed)
    decision, reason, _ = tool(over, "O", "mcp__game__press", key="w")
    expect("gate_holds_first_call_any_tool", decision == "deny" and "Held once after a compaction, not forbidden"
           in reason and "No model wrote this text" in reason, reason[:200])
    expect("gate_reason_within_budget_constraints_then_rules", all(text in reason for text in whole) and
           all(f"- {n:012x}:" in reason for n in range(1, 14)) and len(reason) <= S.GATE_BUDGET and
           reason.index(pad("allowed", 1, 300)) < reason.index("- 000000000001:") and
           ("Tried it by hand" in reason or f"{S.MARKER} Cut here at this refusal's limit" in reason), len(reason))
    saved_budget, S.GATE_BUDGET = S.GATE_BUDGET, 20000
    probe = S.Hooks(over, "claude", {"session_id": "O", "hook_event_name": "PreToolUse"})
    roomy = probe.gate_text(probe.mine(probe.tasks()))
    S.GATE_BUDGET = 3000
    short = probe.gate_text(probe.mine(probe.tasks()))
    S.GATE_BUDGET = saved_budget
    expect("gate_reason_cut_to_its_budget", len(short) <= 3000 and short.startswith(f"{S.MARKER} Held once") and
           short.endswith("gives the task in full.") and f"{S.MARKER} Cut here at this refusal's limit" in short,
           [len(short), short[-200:]])
    S.GATE_BUDGET = len(roomy) - 60    # room for everything but the checkpoint's last entry: the cut falls inside it
    bare = probe.gate_text(probe.mine(probe.tasks())).split("\n")
    S.GATE_BUDGET = saved_budget
    expect("cut_reason_leaves_no_bare_heading", bare[-1].startswith(f"{S.MARKER} Cut here") and bare[-2].strip() and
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
        S.run_hook(over, "claude", "state", json.dumps({"hook_event_name": "SessionStart", "session_id": "O",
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
    S.run_hook(over, "claude", None, json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "O",
                                               "cwd": str(over), "prompt": "do something else"}))
    other, _, _ = tool(over, "O", "Bash", command="echo c")
    expect("hold_ends_with_the_owners_prompt", other is None and o_state()["gate_firings"][-1].get("closed_by") ==
           "prompt", o_state()["gate_firings"][-1])
    saved_held, S.GATE_ALSO_HELD = S.GATE_ALSO_HELD, 2
    compacted()
    got = [tool(over, "O", "Bash", command=f"echo {n}")[0] for n in range(5)]
    S.GATE_ALSO_HELD = saved_held
    expect("hold_gives_up_after_its_limit", got == ["deny", "deny", "deny", None, None] and
           o_state()["gate_firings"][-1].get("closed_by") == "limit", got)
    # A held call's text comes from one read of the task list, and a hold belongs to its claim and its message.
    saved_o = S.task_list.state_file(over, "claude", "O").read_bytes()
    real_tasks = S.Hooks.tasks
    probe = S.Hooks(over, "claude", {"session_id": "O", "hook_event_name": "PreToolUse"})
    snapshot = probe.mine(probe.tasks())
    reads = []
    S.Hooks.tasks = lambda self: reads.append(1) or real_tasks(self)
    probe.gate_text(snapshot, real_tasks(probe))
    S.Hooks.tasks = real_tasks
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
            S.Hooks.tasks = lambda self: next(turns, None) or real_tasks(self)
        try:
            out = S.Hooks(over, "claude", {"session_id": "O", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                                         "tool_input": {"command": "y"}, "tool_use_id": use,
                                         "transcript_path": str(transcript)}).gate()
        finally:
            S.Hooks.tasks = real_tasks
        return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecisionReason")

    arm = lambda: probe.update_state(lambda s: s.update(gate={"armed_at": S.stamp()}))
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
        out = S.Hooks(over, "claude", {"session_id": "O", "hook_event_name": "PreToolUse", "tool_name": "Bash",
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
    S.task_list.state_file(over, "claude", "O").write_bytes(saved_o)
    hook("claude", "SessionStart", "C", "state", source="compact")
    decision, _, _ = tool(root, "C", "Bash", command="ls")
    expect("gate_off_without_a_task", decision is None and not json.loads(
        S.task_list.state_file(root, "claude", "C").read_text(encoding="utf-8")).get("gate"), decision)
    data = {"hook_event_name": "SessionStart", "session_id": "OX", "cwd": str(over), "source": "compact"}
    S.run_hook(over, "codex", "state", json.dumps(data))
    expect("gate_off_for_codex", "gate" not in json.loads(
        S.task_list.state_file(over, "codex", "OX").read_text(encoding="utf-8")))
    # A failure in the gate lets the call through and is logged.
    data["session_id"] = "O"
    S.run_hook(over, "claude", "state", json.dumps(data))
    real_text = S.Hooks.gate_text
    S.Hooks.gate_text = lambda self, mine, items=None: 1 // 0
    decision, _, _ = tool(over, "O", "Bash", command="ls")
    S.Hooks.gate_text = real_text
    last_run = json.loads((over / "work" / "hooks" / "runs.log").read_text(encoding="utf-8").splitlines()[-1])
    expect("gate_failure_lets_the_call_through", decision is None and "let through after gate: ZeroDivisionError"
           in last_run["result"], last_run)
    # A call a guard denies while the gate fails is logged as denied, with the failed step, never as let through.
    S.Hooks.gate_text = lambda self, mine, items=None: 1 // 0
    decision, _, _ = tool(over, "O", "Edit", file_path=str(over / "context" / S.task_list.LIST_FILE))
    S.Hooks.gate_text = real_text
    last_run = json.loads((over / "work" / "hooks" / "runs.log").read_text(encoding="utf-8").splitlines()[-1])
    expect("gate_failure_on_a_denied_call_logged_as_denied", decision == "deny"
           and last_run["result"].startswith("deny, step failed: gate: ZeroDivisionError")
           and "let through" not in last_run["result"], last_run)
    decision, reason, _ = tool(over, "O", "Bash", command="ls")
    expect("gate_still_armed_after_its_failure", decision == "deny" and "Held once" in reason)
    # The reminder: after REMIND_CALLS calls with no delivery, the constraints go with the next call, once.
    saved_calls, S.REMIND_CALLS = S.REMIND_CALLS, 5
    notes = [tool(over, "O", "Read", file_path=f"docs/{n}.md")[2] for n in range(7)]
    followed = o_state()["gate_firings"][-1].get("next") or {}
    expect("gate_records_a_different_next_call", followed.get("tool") == "Read" and followed.get("read") is True
           and followed.get("same_call") is False, followed)
    told = [n for n, note in enumerate(notes) if note]
    expect("reminder_sent_once_after_the_count", told == [4] and "tool calls since this session was last sent"
           in notes[4] and all(text in notes[4] for text in whole[:3]) and len(notes[4]) <= S.REMIND_BUDGET,
           [told, len(notes[4])])
    expect("reminder_recorded", len(o_state().get("reminders", [])) == 1 and o_state()["calls"] == 2, o_state()["calls"])
    hook_out = S.run_hook(over, "claude", None, json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "O",
                                                          "cwd": str(over), "prompt": "go on"}))
    expect("prompt_restarts_the_reminder_count", hook_out[0] and o_state()["calls"] == 0, o_state()["calls"])
    # A text is cut only when it does not fit: one that fills its budget exactly is sent whole, without the notice.
    filler = S.Hooks(over, "claude", {"session_id": "O"})
    exact = ["x" * 99] * 10   # 10 lines of 99 characters and 9 newlines: 999 characters
    expect("text_that_fits_its_budget_is_not_cut", filler.filled(exact, 999, "CUT " * 20) == "\n".join(exact))
    cut = filler.filled(exact, 998, "CUT " * 20)
    expect("text_over_its_budget_is_cut_and_says_so", len(cut) <= 998 and cut.endswith("CUT " * 20)
           and cut.startswith("x" * 99), len(cut))
    S.REMIND_CALLS = saved_calls
    flood = work / "flood"
    rules_file(flood, 80)
    (flood / "context" / "UNIVERSAL.md").write_text("# Universal\n\n## Entries\n\n", encoding="utf-8")
    parts = state_parts(flood, "F", "startup")
    sent_rules = sum(f"- {n:012x}:" in "\n".join(parts) for n in range(1, 81))
    lines = parts[0].split("\n")
    expect("rules_past_both_blocks_are_named", max(map(len, parts)) <= S.BUDGET and 0 < sent_rules < 80 and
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
    many = S.Hooks(unsafe, "claude", {"session_id": "S"})
    blocks, _ = many.rules_blocks()
    joined = "\n".join(block for block in blocks if block)
    sent_safety = [n for n in range(1, 81) if f"- 5afe{n:08x}:" in joined]
    prompt = many.prompt_line([], [])
    in_prompt = sum(f"- 5afe{n:08x}:" in prompt for n in range(1, 81))
    expect("safety_rules_past_both_blocks_are_named",
           all(block and len(block) <= S.BUDGET for block in blocks) and sent_safety == list(range(1, len(sent_safety) + 1))
           and 0 < len(sent_safety) < 80 and f"NOT COMPLETE: {80 - len(sent_safety)} safety rules and 1 other" in blocks[1]
           and S.SAFETY_HEADING in blocks[0],
           [len(block or "") for block in blocks] + [len(sent_safety), (blocks[1] or "")[-200:]])
    # Both closing lines fit whatever room the safety rules leave: rule lengths are swept so every remainder occurs.
    changes = [f"{S.MARKER} rule {n} changed: " + "w" * 300 for n in range(40)]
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
    expect("prompt_closing_lines_both_fit", longest_prompt <= S.BUDGET and both, [longest_prompt, both])
    expect("prompt_safety_rules_within_budget", len(prompt) <= S.BUDGET and 0 < in_prompt < 80
           and f"NOT COMPLETE: {80 - in_prompt} more safety rules" in prompt, [len(prompt), in_prompt])

    tight = work / "tight"
    rules_file(tight, 30)
    (tight / "context" / "UNIVERSAL.md").write_text("# Universal\n\n## Entries\n\n", encoding="utf-8")
    ttl = S.task_list.TaskList(tight)
    tight_id = ttl.run({"action": "add", "text": "Tight task", "origin": origin, "target": "docs/a.md", **base})["id"]
    ttl.run({"action": "start", "id": tight_id, "harness": "claude", "session": "T", "next": "n", "checkpoint": None,
             "switch": None})
    ttl.run({"action": "step", "id": tight_id, "harness": "claude", "session": "T", "text": "s", "next": "n",
             "files": None, "pending": [pad("pending", n, 400) for n in range(12)],
             "questions": [pad("question", n, 400) for n in range(8)]})
    parts = state_parts(tight, "T", "startup")
    left = json.loads(S.task_list.state_file(tight, "claude", "T").read_text(encoding="utf-8"))["sent"][-1]["left"]
    lines = parts[0].split("\n")
    expect("detail_cut_is_counted_and_named", max(map(len, parts)) <= S.BUDGET and left.get("pending items", 0) > 0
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
        left = json.loads(S.task_list.state_file(tight, "claude", "T").read_text(encoding="utf-8"))["sent"][-1]["left"]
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
    expect("prompt_sends_safety_rules_first", in_order(ctx(out), f"{S.MARKER} {S.SAFETY_HEADING}",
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
           and "5afe5afe0002" not in withdrawn.split(S.SAFETY_HEADING, 1)[0], [withdrawn, ctx(out)])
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
    allowed = [S.run_hook(root, h, None, json.dumps({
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
    finally:
        if saved is None:
            os.environ.pop("RESEARCH", None)
        else:
            os.environ["RESEARCH"] = saved
    state = json.loads(S.task_list.state_file(root, "claude", "A").read_text(encoding="utf-8"))
    expect("post_tool_records_tracked_only", [w["path"] for w in state["writes"]]
           == ["docs/a.md", str(beside / "n.md"), "docs/b.md"],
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
    listed = [f"docs/listed_{k}.md" for k in range(S.task_list.FILES_SHOWN)] + ["docs/listed_last.md"]
    tl.run({"action": "step", "id": t1, "harness": "claude", "session": "A", "text": "listed", "next": "n",
            "files": listed, "pending": None, "questions": None})
    out, _ = hook("codex", "PreToolUse", "B", tool_name="apply_patch",
                  tool_input={"command": patch.replace("docs/a.md", "docs/listed_last.md")})
    expect("warns_about_every_listed_file", "lists it in its task" in ctx(out), ctx(out))
    out, _ = hook("claude", "SessionStart", "A", "state", source="resume")
    expect("files_block_names_shown_and_counts_rest", "The task's files, and 1 more in context/TASKS.json:" in ctx(out)
           and "docs/listed_last.md" not in ctx(out), ctx(out))
    before = json.loads(S.task_list.state_file(root, "codex", "B").read_text(encoding="utf-8")).get("last_prompt_at")
    time.sleep(0.01)
    hook("codex", "UserPromptSubmit", "B", prompt=S.MARKER + " Task has changes")
    after = json.loads(S.task_list.state_file(root, "codex", "B").read_text(encoding="utf-8")).get("last_prompt_at")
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
    out, code = S.run_hook(root, "claude", None, "{not json")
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
    low, high = 100, S.DELIVER_BUDGET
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
           len(first.encode("utf-8")) <= S.CODEX_CALL_LIMIT and len(second.encode("utf-8")) <= S.CODEX_CALL_LIMIT
           and "entry 1 " in first and "entry 2 " not in first and "de00000000c3: too long to send here" in second
           and "entry 2 " in second and "entry 3 " not in first + second
           and all(f"entry {n} " in claude_once for n in (1, 2, 3)),
           [len(first.encode("utf-8")), len(second.encode("utf-8")), first[-200:], second[-200:]])
    # The guards' warnings fit the call too: those that do not are counted in a closing line.
    crowded = S.Hooks(root, "codex", {"session_id": "FW", "hook_event_name": "PreToolUse", "tool_name": "apply_patch",
                                    "tool_input": {"command": "*** Begin Patch\n*** Update File: docs/none.md\n*** End Patch\n"}})
    crowded.gate = lambda: None
    crowded.guards = lambda: {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "\n".join(
        f"{S.MARKER} docs/f{k}.md: codex session other changed it at 10:00. That session is active; read the file's "
        "current content before editing it." for k in range(25))}}
    fitted = ctx(crowded.pre_tool() or {})
    expect("guard_warnings_fit_the_call", len(fitted.encode("utf-8")) <= S.CODEX_CALL_LIMIT and "docs/f0.md" in fitted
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
    wide = S.Hooks(root, "codex", {"session_id": "W", "tool_name": "apply_patch"})
    wide.edited_paths = lambda: [root / ("\U0001f600" * 80 + ".py")]
    wide_block = wide.delivery(S.CODEX_CALL_LIMIT) or ""
    (root / "context" / "DEBRIEF.md").write_bytes(saved_debrief)
    expect("delivery_names_what_no_call_can_carry",
           "de00000000d1: too long to send here" in once and "short entry after the long one" in once
           and len(once) <= S.DELIVER_BUDGET and "long zzz" not in once + again and again == "",
           [len(once), once[-300:], again[:200]])
    expect("codex_header_names_counted_in_bytes", "1 files in this call" in wide_block
           and "a file with a wide name" in wide_block
           and len(wide_block.encode("utf-8")) <= S.CODEX_CALL_LIMIT, [len(wide_block.encode("utf-8")), wide_block[:200]])
    (root / "context" / "DEBRIEF.md").write_text('---\nDocument Type: "debrief"\n---\n\n- <!-- {broken --> x\n',
                                                 encoding="utf-8")
    out, code = hook("claude", "PreToolUse", "D3", tool_name="Read", tool_input={"file_path": str(store)})
    expect("delivery_skips_unreadable_line", code == 0 and "gotcha 90000000000a" in ctx(out), ctx(out))

    # Parallel runs of one session: thirty PostToolUse processes at once must all be recorded.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    script = Path(S.__file__).resolve()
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
    st = json.loads(S.task_list.state_file(root, "claude", "P").read_text(encoding="utf-8"))
    errors = [json.loads(l)["result"] for l in (root / "work" / "hooks" / "runs.log").read_text(encoding="utf-8")
              .splitlines() if json.loads(l).get("session") == "P" and json.loads(l)["result"] != "ok"]
    expect("parallel_runs_all_recorded", codes == [0] * 30 and len(st["writes"]) == 30 and not errors,
           {"codes": codes, "writes": len(st["writes"]), "errors": errors[:3]})
    lines = (root / "work" / "hooks" / "runs.log").read_text(encoding="utf-8").splitlines()
    expect("runs_log_lines_whole", all(json.loads(l) for l in lines), len(lines))
    failed = [r for r in results if not r["passed"]]
    print(json.dumps({"ok": not failed, "cases": len(results), "failed": failed}, indent=1, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
