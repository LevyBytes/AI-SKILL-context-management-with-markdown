#!/usr/bin/env python3
"""Keep a harness's checkpoint as dated single entries inside a character budget, one JSON call at a time.

Usage:
  python checkpoint.py --project-root <root> [--input call.json]    one JSON call on stdin or in the file
  python checkpoint.py --schema
  python checkpoint.py --self-test --work <empty folder>

A checkpoint is one Markdown file of sections, each a list of entries, one line each, with the entry's id and time in
a comment before its text. Entries are added, superseded and resolved singly; the file is never rewritten as prose.
The whole file stays within BUDGET characters, so the hooks can send it in one block after a compaction. When an add
would pass the budget, the oldest entries of the kinds that record what was seen (observations, facts, dead ends,
checks, paths) move word for word to the archive beside the file, <name>_archive.md, which keeps every entry that left. Entries of the
kinds that steer the work (objective, constraints, subgoals, first command, processes) are never moved on their own:
when they alone fill the file the add is refused, and one of them is superseded or resolved first. A superseded or
resolved entry goes to the archive with the reason, so nothing is lost. It writes only the checkpoint, its archive and
its lock, starts no child process, uses no network and runs no Git.
"""
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tasks as task_list  # noqa: E402  the lock, the atomic write, the one-line check and the refusal

TOOL_MAP = {
    "tags": ["implementation", "runtime"],
    "lint": "none",
    "usage": "references/context_management/checkpoint.md",
    "skill": "context-management-with-markdown",
    "project": True,
}
Refusal = task_list.Refusal
BUDGET = 6000   # characters for the whole file: one hook block of 9,000 less its header and a notice
TITLE = "# Checkpoint"
NOTE = ("<!-- Written only by context/scripts/checkpoint.py: add, supersede or resolve one entry at a time. Older "
        "entries are in the archive beside this file. -->")
# kind: (section heading, one entry only, steers the work and so is never archived to make room)
KINDS = {
    "objective": ("Objective", True, True),
    "constraint": ("Constraints and approvals", False, True),
    "subgoal": ("Unresolved subgoals", False, True),
    "command": ("First safe command", True, True),
    "process": ("Running processes", False, True),
    "observation": ("Recent observations", False, False),
    "verified": ("Verified facts", False, False),
    "tentative": ("Tentative facts", False, False),
    "dead_end": ("Dead ends", False, False),
    "check": ("Checks by result", False, False),
    "reopen": ("Paths to reopen", False, False),
}
HEADINGS = {heading: kind for kind, (heading, _, _) in KINDS.items()}
ENTRY_HEAD, ENTRY_TAIL = "- <!-- ", " --> "
WHO = {"harness": list(task_list.HARNESSES), "session": "the session id the hook block states, or null to read it "
       "from the harness's shell"}
SCHEMA = {
    "create": {"action": "create", "file": "the checkpoint's project-relative path, ending .md"},
    "add": {"action": "add", "file": "", **WHO, "kind": sorted(KINDS), "text": "the entry, one line of at most 400 "
            "characters; for objective and command it takes the place of the entry there"},
    "supersede": {"action": "supersede", "file": "", **WHO, "id": "the entry's id",
                  "text": "the text that takes its place"},
    "resolve": {"action": "resolve", "file": "", **WHO, "id": "the entry's id",
                "reason": "why it no longer applies, one line"},
    "show": {"action": "show", "file": ""},
    "check": {"action": "check", "file": ""},
}


def split_entry(line: str):
    """(metadata, text) of an entry line, its metadata read as one whole JSON object, so a value that holds ' --> '
    never ends it; None when the line is no entry."""
    if not line.startswith(ENTRY_HEAD + "{"):
        return None
    try:
        meta, end = json.JSONDecoder().raw_decode(line, len(ENTRY_HEAD))
    except ValueError:
        return None
    if not isinstance(meta, dict) or not line.startswith(ENTRY_TAIL, end):
        return None
    return meta, line[end + len(ENTRY_TAIL):]


def entry_id(kind, text, at):
    return hashlib.sha256(f"{kind}\n{text}\n{at}".encode("utf-8")).hexdigest()[:8]


class Checkpoint:
    def __init__(self, root: Path, name):
        name = task_list.one_line(name, "file")
        self.path = (root / name).resolve()
        if root.resolve() not in self.path.parents or self.path.suffix != ".md":
            raise Refusal("path", "file must be a .md path inside the project", "file",
                          "give the checkpoint's project-relative path")
        if self.path.stem.endswith("_archive"):   # <name>_archive.md is the archive of <name>.md
            raise Refusal("path", "a checkpoint's name may not end _archive.md, which names a checkpoint's archive",
                          "file", "pick another name")
        self.root = root
        self.archive = self.path.with_name(self.path.stem + "_archive.md")
        self.lock = self.path.with_name("." + self.path.name + ".lock")

    # ---- the file ----------------------------------------------------------------------------------------------
    def read(self):
        """[(kind, meta, text)] in file order, the problems a hand edit left, and the size of the text they come from,
        all from one read."""
        entries, problems, kind = [], [], None
        if not self.path.exists():
            raise Refusal("missing", f"{self.path.name} does not exist", "file", "send the create call first")
        whole = self.path.read_text(encoding="utf-8")
        self.size = len(whole)
        lines = whole.splitlines()
        if NOTE not in lines:   # the note only create writes; a hand-written file, such as setup's checkpoint, lacks it
            raise Refusal("hand_written", f"{self.path.name} is a hand-written checkpoint, which this script does not "
                          "keep", "file", "edit it by hand, or send create for a checkpoint of the task's own")
        for number, line in enumerate(lines, 1):
            if not line.strip() or line == TITLE or line == NOTE:
                continue
            if line.startswith("## "):
                kind = HEADINGS.get(line[3:].strip())
                if kind is None:
                    problems.append(f"line {number}: unknown section {line[3:].strip()!r}")
                continue
            found = split_entry(line)
            meta = found[0] if found else None
            if not found or kind is None or not meta.get("id"):
                problems.append(f"line {number}: not an entry this script wrote")
                continue
            entries.append((kind, meta, found[1]))
        return entries, problems

    def render(self, entries):
        lines = [TITLE, "", NOTE]
        for kind, (heading, _, _) in KINDS.items():
            mine = [(meta, text) for k, meta, text in entries if k == kind]
            if mine:
                lines += ["", f"## {heading}", ""]
                lines += [f"- <!-- {json.dumps(meta, ensure_ascii=False)} --> {text}" for meta, text in mine]
        return "\n".join(lines) + "\n"

    def to_archive(self, moved, live):
        """Bring the archive in line with the checkpoint this call writes: add the entries moved out, word for word,
        each with why it left; and drop each row for an entry still in the checkpoint (live) or moved again now, which
        a call whose checkpoint write then failed left behind, so the archive names only moves that took effect. The
        whole archive is written beside it and swapped in, so a failed write never leaves part of a row."""
        drop = {m[1].get("id") for m in moved} | live
        if self.archive.exists():
            whole = self.archive.read_text(encoding="utf-8")
            if whole and not whole.endswith("\n"):
                # The last line keeps its text: a whole row gets its newline back, and a row cut short, as by an
                # append before this script wrote whole archives, stays as a line of its own.
                whole += "\n"
            kept = [line for line in whole.splitlines(keepends=True)
                    if (row := split_entry(line.rstrip("\n"))) is None or row[0].get("id") not in drop]
            if not moved and len(kept) == len(whole.splitlines()):
                return   # nothing to add and nothing to drop: the archive stays as it is
            whole = "".join(kept)
        elif not moved:
            return
        else:
            whole = (f"# Checkpoint archive\n\n<!-- Entries moved out of {self.path.name}, oldest first. A move "
                     "retried after a failed checkpoint write replaces its earlier row. -->\n\n")
        task_list.write_atomic(self.archive, whole + "".join(
            f"- <!-- {json.dumps({**meta, 'kind': kind, 'archived': task_list.now(), 'why': why}, ensure_ascii=False)}"
            f" --> {text}\n" for kind, meta, text, why in moved))

    def save(self, entries, moved, keep=None):
        """Fit the entries in the budget by archiving the oldest that only record what was seen, then write. The entry
        this call adds (keep) is never the one moved: when it fits only by leaving, the call is refused instead."""
        made_room = []
        while len(self.render(entries)) > BUDGET:
            old = [e for e in entries if not KINDS[e[0]][2] and e is not keep]
            if not old:
                raise Refusal("full", f"{self.path.name} would pass {BUDGET} characters with only entries that steer "
                              "the work", "text", "supersede one with shorter text, or resolve one that no longer "
                              "applies, then add again")
            first = min(old, key=lambda e: e[1].get("at", ""))
            entries.remove(first)
            made_room.append(first + ("made room within the budget",))
        self.to_archive(moved + made_room, {entry[1].get("id") for entry in entries})
        task_list.write_atomic(self.path, self.render(entries))
        return [m[1]["id"] for m in made_room]

    def find(self, entries, ident):
        for entry in entries:
            if entry[1].get("id") == ident:
                return entry
        raise Refusal("unknown", f"no entry {ident} in {self.path.name}", "id", "send show for the ids")

    def holder(self, call):
        """Refuse a change from a session that does not hold the task in progress that names this checkpoint, so one
        session cannot rewrite what another will recover from. A checkpoint no task in progress names is open."""
        who = task_list.TaskList(self.root).by(call)
        for item in task_list.read_list(self.root / "context" / task_list.LIST_FILE):
            name = item.get("checkpoint")
            if item.get("state") != "in progress" or not name or not task_list.same_file(self.root / name, self.path):
                continue
            if (self.root / name).resolve() != self.path:
                # A write would replace only this name, and the task and the hooks read the other.
                raise Refusal("other_name", f"{self.path.name} is another name for {name}, the checkpoint of task "
                              f"{item['id']}", "file", f"send the call with file {name}")
            claim = item.get("claim") or {}
            if claim.get("harness") != who["harness"] or claim.get("session") != who["session"]:
                raise Refusal("not_claimed", f"{self.path.name} is the checkpoint of task {item['id']}, which "
                              f"{claim.get('harness')} session {claim.get('session')} holds", "session",
                              "give this session's id as the hook block states it; another session's checkpoint is "
                              "read with show, never changed")

    # ---- calls -------------------------------------------------------------------------------------------------
    def run(self, call):
        action = call.get("action")
        if action == "create":
            with task_list.locked(self.lock):
                if self.path.exists():
                    raise Refusal("exists", f"{self.path.name} already exists", "file", "add entries to it")
                self.path.parent.mkdir(parents=True, exist_ok=True)
                task_list.write_atomic(self.path, self.render([]))
            return {"file": self.path.name, "chars": len(self.render([])), "budget": BUDGET}
        if action == "show":
            entries, problems = self.read()
            return {"entries": [{"kind": k, **meta, "text": text} for k, meta, text in entries],
                    "chars": self.size, "budget": BUDGET, "problems": problems}
        if action == "check":
            entries, problems = self.read()
            size = self.size
            if size > BUDGET:
                problems.append(f"{size} characters, over the budget of {BUDGET}")
            for kind, (heading, single, _) in KINDS.items():
                if single and sum(1 for e in entries if e[0] == kind) > 1:
                    problems.append(f"more than one entry under {heading}")
            if problems:
                raise Refusal("invalid", "; ".join(problems), "file", "keep each line's text, delete the line, then "
                              "send it with add as an entry; change entries only with this script")
            return {"entries": len(entries), "chars": size, "budget": BUDGET}
        # The task list's lock is held from the claim check through the write, always before the checkpoint's own, so a
        # handover in tasks.py cannot fall between them and an outgoing holder's write cannot land after it.
        with task_list.locked(task_list.TaskList(self.root).lock), task_list.locked(self.lock):
            self.holder(call)
            entries, problems = self.read()
            if problems:
                raise Refusal("invalid", "; ".join(problems), "file", "keep each line's text, delete the line, then "
                              "send it with add as an entry")
            moved = []
            if action == "add":
                kind = call.get("kind")
                if not isinstance(kind, str) or kind not in KINDS:
                    raise Refusal("invalid_value", "kind must be one of " + ", ".join(sorted(KINDS)), "kind",
                                  "name the kind of entry")
                text = task_list.one_line(call.get("text"), "text")
                at = task_list.now()
                new = (kind, {"id": entry_id(kind, text, at), "at": at}, text)
                if KINDS[kind][1]:
                    for old in [e for e in entries if e[0] == kind]:
                        entries.remove(old)
                        moved.append(old + (f"superseded by {new[1]['id']}",))
                entries.append(new)
            elif action == "supersede":
                old = self.find(entries, call.get("id"))
                text = task_list.one_line(call.get("text"), "text")
                at = task_list.now()
                new = (old[0], {"id": entry_id(old[0], text, at), "at": at}, text)
                entries[entries.index(old)] = new
                moved.append(old + (f"superseded by {new[1]['id']}",))
            elif action == "resolve":
                old = self.find(entries, call.get("id"))
                reason = task_list.one_line(call.get("reason"), "reason")
                entries.remove(old)
                moved.append(old + ("resolved: " + reason,))
                new = old
            else:
                raise Refusal("unknown_action", f"unknown action {action!r}", "action", "run --schema for the calls")
            archived = self.save(entries, moved, None if action == "resolve" else new)
            return {"id": new[1]["id"], "chars": len(self.render(entries)), "budget": BUDGET,
                    "archived_for_room": archived}


def answer(root: Path, call) -> dict:
    try:
        if not isinstance(call, dict) or not isinstance(call.get("action"), str) or call["action"] not in SCHEMA:
            raise Refusal("unknown_action", "the call must be an object with a known action", "action",
                          "run --schema for the calls")
        extra = set(call) - set(SCHEMA[call["action"]])
        missing = set(SCHEMA[call["action"]]) - set(call)
        if extra or missing:
            raise Refusal("fields", f"unknown fields {sorted(extra)}, missing fields {sorted(missing)}", None,
                          "send exactly the fields --schema lists for this action")
        try:
            return {"ok": True, "action": call["action"], **Checkpoint(root, call["file"]).run(call)}
        except OSError as error:
            raise Refusal("write_failed", f"the checkpoint or its archive could not be written: {error}. The archive may "
                          "already hold the entries this call moved out", None, "fix the cause, then send the same "
                          "call again; the archive gets no second row for an entry it already holds") from None
    except Refusal as refusal:
        return {"ok": False, "action": call.get("action") if isinstance(call, dict) else None, "error": refusal.code,
                "message": refusal.message, "field": refusal.field, "fix": refusal.fix}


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
        reply = answer(root, fields)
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
    expect("file_within_budget", len(text) <= BUDGET, len(text))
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
    room = BUDGET - len((root / tight).read_text(encoding="utf-8"))
    seen_late = call(False, "observation_too_big", action="add", file=tight, kind="observation",
                     text="late sight ".ljust(400, "y"))
    expect("new_entry_never_archived_at_once", seen_late.get("error") == "full"
           and not (root / "work/task/tight_archive.md").exists()
           and "late sight" not in (root / tight).read_text(encoding="utf-8") and room < 400, [room, seen_late])
    # A checkpoint write that fails after its entries were archived is sent again: the archive gets no second row.
    retry = "work/retry/checkpoint.md"
    call(True, "create_retry", action="create", file=retry)
    gone = call(True, "add_retry", action="add", file=retry, kind="subgoal", text="finish the retry case")
    real_write = task_list.write_atomic

    def fail_once(target, text):   # the archive is written; the checkpoint's own write fails once
        if target.name.endswith("_archive.md"):
            return real_write(target, text)
        task_list.write_atomic = real_write
        raise OSError("the disk is full")
    task_list.write_atomic = fail_once
    try:
        failed = answer(root, {"action": "resolve", "file": retry, "harness": "claude", "session": "A",
                               "id": gone["id"], "reason": "done"})
    finally:
        task_list.write_atomic = real_write
    expect("write_failure_is_a_refusal", failed.get("error") == "write_failed" and "send the same call again"
           in (failed.get("fix") or ""), failed)
    call(True, "resolve_retried", action="resolve", file=retry, id=gone["id"], reason="done")
    rows = (root / "work/retry/checkpoint_archive.md").read_text(encoding="utf-8").count(gone["id"])
    expect("retry_archives_once", rows == 1, rows)
    # A supersede retried after a failed checkpoint write: the archive names only the replacement that took effect.
    old = call(True, "add_for_supersede", action="add", file=retry, kind="subgoal", text="first wording")
    task_list.write_atomic = fail_once
    try:
        answer(root, {"action": "supersede", "file": retry, "harness": "claude", "session": "A", "id": old["id"],
                      "text": "second wording"})
    finally:
        task_list.write_atomic = real_write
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
    task_list.write_atomic = fail_once
    try:
        answer(root, {"action": "resolve", "file": retry, "harness": "claude", "session": "A", "id": stays["id"],
                      "reason": "marker } --> in reason"})
    finally:
        task_list.write_atomic = real_write
    left = archive.read_text(encoding="utf-8").count(stays["id"])
    call(True, "add_other_after_failure", action="add", file=retry, kind="observation", text="another sight")
    reconciled = archive.read_text(encoding="utf-8").count(stays["id"])
    task_list.write_atomic = fail_once
    try:
        answer(root, {"action": "resolve", "file": retry, "harness": "claude", "session": "A", "id": stays["id"],
                      "reason": "marker } --> in reason"})
    finally:
        task_list.write_atomic = real_write
    call(True, "resolve_marker_retried", action="resolve", file=retry, id=stays["id"], reason="marker } --> in reason")
    expect("failed_move_reconciled_and_marker_read_whole", left == 1 and reconciled == 0
           and archive.read_text(encoding="utf-8").count(stays["id"]) == 1
           and split_entry('- <!-- {"why": "a } --> b"} --> text') == ({"why": "a } --> b"}, "text"),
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
    tl = task_list.TaskList(root)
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

    def hard_link(name):
        try:
            os.link(root / held, root / name)
            return True
        except OSError as error:   # a file system without hard links: only the cases that need one are left out
            print(f"SKIPPED  the cases with {Path(name).name}: {error}", file=sys.stderr)
            return False
    if hard_link(alias):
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
    titled.write_text(f"{TITLE}\n\n## Objective\n\n", encoding="utf-8", newline="\n")
    refused = call(False, "title_alone_is_hand_written", action="add", file="work/titled.md", kind="observation",
                   text="x")
    expect("title_alone_named_hand_written", refused.get("error") == "hand_written", refused)
    # A handover that commits while a write waits for the task list wins: the outgoing holder's write is refused.
    import threading
    gate = threading.Event()
    reply = {}

    def outgoing_write():
        gate.wait()
        reply.update(answer(root, {"action": "add", "file": held, "harness": "claude", "session": "A",
                                   "kind": "observation", "text": "late write by A"}))
    with task_list.locked(tl.lock):
        writer = threading.Thread(target=outgoing_write)
        writer.start()
        gate.set()
        writer.join(0.5)
        expect("write_waits_for_the_task_list", writer.is_alive() and not reply, reply)
        items = task_list.read_list(tl.path)
        for item in items:
            if item["id"] == task["id"]:
                item["claim"] = {"harness": "claude", "session": "C", "at": task_list.now()}
        task_list.write_atomic(tl.path, json.dumps(items, indent=1, ensure_ascii=False) + "\n")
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
        except task_list.Refusal as refusal:
            unblocked = refusal.code
        expect("unblock_refuses_a_taken_checkpoint", took.get("state") == "in progress"
               and unblocked == "checkpoint_taken"
               and next(i for i in task_list.read_list(tl.path) if i["id"] == task["id"])["state"] == "blocked",
               [took, unblocked])
        # A second name for a checkpoint in progress, such as a hard link, is the same checkpoint.
        taken_alias = Path(held).with_name("alias_of_taken.md").as_posix()
        linked = hard_link(taken_alias)
        third = tl.run({"action": "add", "text": "Third task", "target": "docs/c.md", "depends_on": [], "links": [],
                        "check": None, "allowed": ["edit docs/c.md"], "excluded": ["Git"],
                        "origin": {"log": str(log), "line": 1, "words": "do it"}})
        try:
            tl.run({"action": "start", "id": third["id"], "harness": "claude", "session": "E", "next": "n",
                    "checkpoint": taken_alias if linked else held, "switch": None})
            aliased = "accepted"
        except task_list.Refusal as refusal:
            aliased = refusal.code
        expect("start_refuses_a_second_name_for_a_taken_checkpoint", aliased == "checkpoint_taken", aliased)
    else:
        expect("unblock_refuses_a_taken_checkpoint", False, blocked)
    failed = [r for r in results if not r["passed"]]
    print(json.dumps({"ok": not failed, "cases": len(results), "failed": failed}, indent=1, ensure_ascii=False))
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
        print(json.dumps(SCHEMA, indent=1, ensure_ascii=False))
        return 0
    if args.self_test:
        if not args.work:
            parser.error("--self-test needs --work")
        return self_test(args.work.resolve())
    if not args.project_root:
        parser.error("--project-root is required")
    raw = args.input.read_text(encoding="utf-8") if args.input else sys.stdin.buffer.read().decode("utf-8")
    try:
        call = json.loads(raw)
    except ValueError:
        call = None
    reply = answer(args.project_root.resolve(), call)
    print(json.dumps(reply, ensure_ascii=False))
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
