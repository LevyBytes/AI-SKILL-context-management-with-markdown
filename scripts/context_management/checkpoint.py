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
checks, paths) move word for word to the archive beside the file, <name>_archive.md, which only grows. Entries of the
kinds that steer the work (objective, constraints, subgoals, first command, processes) are never moved on their own:
when they alone fill the file the add is refused, and one of them is superseded or resolved first. A superseded or
resolved entry goes to the archive with the reason, so nothing is lost. It writes only the checkpoint, its archive and
its lock, starts no child process, uses no network and runs no Git.
"""
import argparse
import hashlib
import json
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
ENTRY = re.compile(r"^- <!-- (\{.*?\}) --> (.*)$")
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
        """[(kind, meta, text)] in file order, and the problems a hand edit left."""
        entries, problems, kind = [], [], None
        if not self.path.exists():
            raise Refusal("missing", f"{self.path.name} does not exist", "file", "send the create call first")
        lines = self.path.read_text(encoding="utf-8").splitlines()
        if TITLE not in lines and NOTE not in lines:   # not made by create, such as the checkpoint setup writes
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
            found = ENTRY.match(line)
            try:
                meta = json.loads(found.group(1)) if found else None
            except ValueError:
                meta = None
            if not found or kind is None or not isinstance(meta, dict) or not meta.get("id"):
                problems.append(f"line {number}: not an entry this script wrote")
                continue
            entries.append((kind, meta, found.group(2)))
        return entries, problems

    def render(self, entries):
        lines = [TITLE, "", NOTE]
        for kind, (heading, _, _) in KINDS.items():
            mine = [(meta, text) for k, meta, text in entries if k == kind]
            if mine:
                lines += ["", f"## {heading}", ""]
                lines += [f"- <!-- {json.dumps(meta, ensure_ascii=False)} --> {text}" for meta, text in mine]
        return "\n".join(lines) + "\n"

    def to_archive(self, moved):
        """Append entries to the archive, word for word, each with why it left the checkpoint."""
        if not moved:
            return
        head = "" if self.archive.exists() else (f"# Checkpoint archive\n\n<!-- Entries moved out of "
                                                  f"{self.path.name}, oldest first. This file only grows. -->\n\n")
        with self.archive.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(head + "".join(
                f"- <!-- {json.dumps({**meta, 'kind': kind, 'archived': task_list.now(), 'why': why}, ensure_ascii=False)}"
                f" --> {text}\n" for kind, meta, text, why in moved))

    def save(self, entries, moved):
        """Fit the entries in the budget by archiving the oldest that only record what was seen, then write."""
        made_room = []
        while len(self.render(entries)) > BUDGET:
            old = [e for e in entries if not KINDS[e[0]][2]]
            if not old:
                raise Refusal("full", f"{self.path.name} would pass {BUDGET} characters with only entries that steer "
                              "the work", "text", "supersede one with shorter text, or resolve one that no longer "
                              "applies, then add again")
            first = min(old, key=lambda e: e[1].get("at", ""))
            entries.remove(first)
            made_room.append(first + ("made room within the budget",))
        self.to_archive(moved + made_room)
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
            if item.get("state") != "in progress" or not name or (self.root / name).resolve() != self.path:
                continue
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
                    "chars": len(self.path.read_text(encoding="utf-8")), "budget": BUDGET, "problems": problems}
        if action == "check":
            entries, problems = self.read()
            size = len(self.path.read_text(encoding="utf-8"))
            if size > BUDGET:
                problems.append(f"{size} characters, over the budget of {BUDGET}")
            for kind, (heading, single, _) in KINDS.items():
                if single and sum(1 for e in entries if e[0] == kind) > 1:
                    problems.append(f"more than one entry under {heading}")
            if problems:
                raise Refusal("invalid", "; ".join(problems), "file", "keep each line's text, delete the line, then "
                              "send it with add as an entry; change entries only with this script")
            return {"entries": len(entries), "chars": size, "budget": BUDGET}
        self.holder(call)
        with task_list.locked(self.lock):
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
            archived = self.save(entries, moved)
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
        return {"ok": True, "action": call["action"], **Checkpoint(root, call["file"]).run(call)}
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
    call(True, "create_free", action="create", file="work/free/checkpoint.md")
    call(True, "a_checkpoint_no_task_names_stays_open", action="add", file="work/free/checkpoint.md", session="B",
         kind="observation", text="B's own")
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
