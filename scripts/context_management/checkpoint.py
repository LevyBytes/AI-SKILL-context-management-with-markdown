#!/usr/bin/env python3
"""Keep a harness's checkpoint as dated single entries inside a character budget, one JSON call at a time.

Usage:
  python checkpoint.py --project-root <root> [--input call.json]    one JSON call on stdin or in the file
  python checkpoint.py --schema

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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--schema", action="store_true")
    args = parser.parse_args()
    if args.schema:
        print(json.dumps(SCHEMA, indent=1, ensure_ascii=False))
        return 0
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
