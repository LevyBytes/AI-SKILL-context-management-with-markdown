#!/usr/bin/env python3
"""Tests for scripts/context_management/definitions.py."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("context_management/definitions.py")


def self_test(work: Path) -> int:
    from unittest import TestCase

    work.mkdir(parents=True, exist_ok=True)
    checks = TestCase()
    checks.maxDiff = None
    saved = (S.MAX_LINES, S.PATH_LIMIT, S.LOCK_WAIT, os.environ.get("FIXTURE_ROOT"))
    results = []
    try:
        for name, expected in [("DEFINITIONS.md", []), ("DEFINITIONS_models.md", ["models"]),
                               ("DEFINITIONS_models_host.md", ["models", "host"]), ("Example_DEFINITIONS.md", None),
                               ("DEFINITIONS_Models.md", None), ("DEFINITIONS_models-host.md", None),
                               ("FEATURES.md", None), ("DEFINITIONS_models.txt", None)]:
            checks.assertEqual(S.parse_name(name), expected, name)
        checks.assertEqual(S.doc_name(["models", "host"]), "DEFINITIONS_models_host.md")
        for term, valid in [("Harness", True), ("MUST", True), ("Fail-closed result", True), ("Code line 2", True),
                            ("", False), (" Harness", False), ("Two  spaces", False), ("2nd term", False),
                            ("Bold*term", False), ("Term.", False), ("x" * (S.TERM_LIMIT + 1), False), (["Harness"], False)]:
            try:
                S.term_of(term)
                checks.assertTrue(valid, term)
            except S.Refusal:
                checks.assertFalse(valid, term)
        checks.assertEqual(S.definition_of("**Harness**: A control surface."), ("Harness", "A control surface."))
        checks.assertIsNone(S.defined_term("Harness: A control surface."))
        checks.assertIsNone(S.defined_term("**Harness**:A control surface."))
        checks.assertIsNone(S.defined_term("**Bad*term**: A control surface."))
        results.append("names and terms")

        with tempfile.TemporaryDirectory(prefix="definitions-", dir=work, ignore_cleanup_errors=True) as folder:
            base = Path(os.path.realpath(folder))
            os.environ["FIXTURE_ROOT"] = str(base)
            home = base / "Example_HUB"
            docs = home / "context"
            docs.mkdir(parents=True)
            log = base / "session.jsonl"
            stamp = "2026-11-28T12:00:00.000Z"
            day = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date().isoformat()
            records = [{"type": "user", "timestamp": stamp, "message": {"role": "user", "content": f"Define term {n}."}}
                       for n in range(400)]
            records[1] = {"type": "assistant", "timestamp": stamp, "message": {"content": [{"type": "text", "text": "Define"}]}}
            log.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8", newline="\n")

            def call(**fields: Any) -> dict[str, Any]:
                return S.run(fields, home, docs)

            def define(n: int, topic: str, subtopic: list[str], text: str | None = None,
                       term: str | None = None) -> dict[str, Any]:
                return call(action="add", term=term or f"Term {n}", date=day,
                            source={"log": log.as_posix(), "line": n + 1, "words": f"Define term {n}."}, topic=topic,
                            subtopic=subtopic, text=text or f"The meaning term {n} has in all work.")

            def refused(reply: dict[str, Any], error: str) -> None:
                checks.assertFalse(reply["ok"], reply)
                checks.assertEqual(reply["error"], error, reply)

            def entry_at(name: str, line: int) -> tuple[dict[str, Any], str]:
                return S.parse_entry(S.read_doc(docs / name).lines[line - 1], "")

            refused(define(0, "core", ["start"]), "no_document")
            created = call(action="create")
            checks.assertTrue(created["ok"], created)
            checks.assertEqual(created["document"], "context/DEFINITIONS.md")
            refused(call(action="create"), "exists")
            refused(call(action="create", path="."), "unknown_field")
            main_doc = S.read_doc(docs / "DEFINITIONS.md")
            checks.assertTrue(main_doc.lines[1].startswith("hash: "))
            checks.assertEqual([main_doc.lines[0], *main_doc.lines[2:4]],
                               ["---", f"{S.TYPE_FIELD}: {json.dumps(S.DOCUMENT_TYPE)}", f"description: {json.dumps(S.trigger([]))}"])
            checks.assertEqual((S.get_field(main_doc, "path"), main_doc.lines[-1]), (None, "# Definitions"))
            results.append("create")

            first = define(0, "core", ["start"])
            checks.assertTrue(first["ok"], first)
            checks.assertEqual(first["document"], "context/DEFINITIONS.md")
            first_meta, first_text = entry_at("DEFINITIONS.md", first["line"])
            checks.assertEqual((tuple(first_meta), first_text), (S.META_KEYS, "**Term 0**: The meaning term 0 has in all work."))
            refused(define(0, "core", ["start"]), "duplicate")
            refused(define(5, "core", ["start"], term="term 0"), "duplicate_term")
            refused(define(5, "core", ["start"], term="TERM 0"), "duplicate_term")
            checks.assertTrue(define(5, "core", ["start"])["ok"])
            bad = {"action": "add", "term": "Valid term", "date": day,
                   "source": {"log": log.as_posix(), "line": 7, "words": "Define term 6."}, "topic": "core",
                   "subtopic": ["start"], "text": "Valid text."}
            for change, error in [({"extra": 1}, "unknown_field"), ({"path": "."}, "unknown_field"),
                                  ({"lint": "none"}, "unknown_field"), ({"term": ""}, "invalid_value"),
                                  ({"term": "Bad*term"}, "invalid_value"), ({"term": ["Valid term"]}, "invalid_value"),
                                  ({"term": "x" * (S.TERM_LIMIT + 1)}, "invalid_value"),
                                  ({"text": "**Valid term**: Valid text."}, "invalid_value"),
                                  ({"topic": "Core"}, "invalid_value"), ({"topic": "core_store"}, "invalid_value"),
                                  ({"subtopic": ["core_store"]}, "invalid_value"), ({"subtopic": "start"}, "invalid_value"),
                                  ({"text": "Bad " + S.EM_DASH + " text."}, "invalid_value"),
                                  ({"text": "Two\nlines."}, "invalid_value"), ({"text": " padded"}, "invalid_value"),
                                  ({"date": "28-11-2026"}, "invalid_value"), ({"date": "2026-02-30"}, "invalid_value"),
                                  ({"source": {**bad["source"], "words": "Define term"}}, "source_words"),
                                  ({"source": {**bad["source"], "extra": 1}}, "invalid_value"),
                                  ({"source": {**bad["source"], "log": "session.jsonl"}}, "invalid_value"),
                                  ({"source": {**bad["source"], "log": str(base / "gone.jsonl")}}, "source_missing"),
                                  ({"source": {**bad["source"], "line": 2}}, "source_not_owner"),
                                  ({"date": "2001-01-01"}, "source_date")]:
                refused(S.run({**bad, **change}, home, docs), error)
            missing = dict(bad)
            del missing["term"]
            refused(S.run(missing, home, docs), "missing_field")
            marked = S.run({**bad, "term": "Marked term", "text": "Prose may hold --> and <b>."}, home, docs)
            checks.assertTrue(marked["ok"], marked)
            marked_line = S.read_doc(docs / "DEFINITIONS.md").lines[marked["line"] - 1]
            checks.assertNotIn(">", marked_line.split(S.ENTRY_TAIL, 1)[0][len(S.ENTRY_HEAD):])
            marked_meta, marked_text = S.parse_entry(marked_line, "")
            checks.assertEqual((marked_meta["source"]["log"], marked_text),
                               (log.as_posix(), "**Marked term**: Prose may hold --> and <b>."))
            checks.assertEqual(S.meta_problems(marked_meta, marked_text), [])
            checks.assertEqual(len(S.meta_problems(marked_meta, "Prose that defines no term.")), 1)
            checks.assertEqual(len(S.meta_problems({**marked_meta, "topic": "X", "date": "2026-13-01"}, "")), 3)
            with checks.assertRaises(S.Refusal):
                S.parse_entry(S.entry_line({"term": "Marked term", **marked_meta}, marked_text), "")
            refused(S.run({"action": "remove"}, home, docs), "unknown_action")
            refused(S.run([], home, docs), "invalid_call")
            results.append("add, terms, sources and field refusals")

            for n in range(10, 100):
                reply = define(n, ["alpha", "beta", "gamma"][n % 3], ["one"])
                checks.assertTrue(reply["ok"], reply)
                checks.assertIn(f'"id": "{reply["id"]}"', (docs / Path(reply["document"]).name).read_text(encoding="utf-8").split("\n")[reply["line"] - 1], reply)   # the line after finishing
            checks.assertEqual(sorted(path.name for path in docs.glob("DEFINITIONS*.md")),
                               ["DEFINITIONS.md", "DEFINITIONS_alpha.md", "DEFINITIONS_beta.md", "DEFINITIONS_core.md",
                                "DEFINITIONS_gamma.md"])
            root_text = (docs / "DEFINITIONS.md").read_text(encoding="utf-8")
            checks.assertIn("- [alpha](DEFINITIONS_alpha.md): Open when the meaning of any alpha term matters.", root_text)
            checks.assertNotIn("## Entries", root_text)
            checks.assertNotIn("## Projects", root_text)
            alpha = [line for line in (docs / "DEFINITIONS_alpha.md").read_text(encoding="utf-8").splitlines()
                     if line.startswith(S.ENTRY_HEAD)]
            checks.assertEqual([S.parse_entry(line, "")[1] for line in alpha][:3],
                               ["**Term 12**: The meaning term 12 has in all work.",
                                "**Term 15**: The meaning term 15 has in all work.",
                                "**Term 18**: The meaning term 18 has in all work."])
            checks.assertIn("# Definitions: alpha", S.read_doc(docs / "DEFINITIONS_alpha.md").lines)
            results.append("breakout by topic")

            for n in range(100, 400):
                reply = define(n, "deep", [f"s{n % 4}"] + (["more"] if n % 2 else []))
                checks.assertTrue(reply["ok"], reply)
                checks.assertIn(f'"id": "{reply["id"]}"', (docs / Path(reply["document"]).name).read_text(encoding="utf-8").split("\n")[reply["line"] - 1], reply)   # the line after finishing
            deep_docs = sorted(path.name for path in docs.glob("DEFINITIONS_deep*.md"))
            checks.assertIn("DEFINITIONS_deep.md", deep_docs)
            checks.assertIn("DEFINITIONS_deep_s0.md", deep_docs)
            for path in docs.glob("*.md"):
                checks.assertLessEqual(len(path.read_text(encoding="utf-8").splitlines()), S.MAX_LINES, path.name)
                checks.assertNotIn(b"\r", path.read_bytes())
            results.append("breakout in two steps")
            # A write that fails while swapping documents in puts back the ones it swapped: the tree stays as it was.
            names = sorted(path.name for path in docs.glob("*.md"))[:2]
            before = {name: (docs / name).read_bytes() for name in names}
            failing = S.Workspace(home, docs)
            for name in names:
                failing.doc(name).changed = True
            real_replace, swaps = os.replace, []

            def second_swap_fails(source, target):   # only swaps of a staged text in; putting back still works
                if Path(source).name.startswith(".w") and swaps:
                    raise OSError("the disk is full")
                real_replace(source, target)
                if Path(source).name.startswith(".w"):
                    swaps.append(target)
            os.replace = second_swap_fails
            try:
                failing.write()
                checks.fail("a failed swap was reported as written")
            except OSError:
                pass
            finally:
                os.replace = real_replace
            checks.assertEqual({name: (docs / name).read_bytes() for name in names}, before)
            checks.assertEqual(sorted(path.name for path in docs.glob(".[wb]*.tmp")), [])
            results.append("a failed swap puts back what it swapped")
            # A move swaps in the document that gains the entry first, so a stop between the two swaps leaves the
            # entry in both documents, never in neither.
            moving = S.Workspace(home, docs)
            source = next(doc for doc in S.tool_documents(moving)
                          if any(S.is_entry(doc.lines[i]) for i in S.section_items(doc, "## Entries")))
            gaining = next(doc for doc in S.tool_documents(moving) if doc.name > source.name)   # swapped later by name
            moved_line = source.lines.pop(next(i for i in S.section_items(source, "## Entries") if S.is_entry(source.lines[i])))
            S.append_item(gaining, "## Entries", moved_line)
            source.changed = gaining.changed = True
            order = []

            def first_swap_stops(source_path, target):
                order.append(Path(target).name)
                raise OSError("stopped")
            os.replace = first_swap_stops
            try:
                with checks.assertRaises(OSError):
                    moving.write()
            finally:
                os.replace = real_replace
            checks.assertEqual(order, [gaining.name])
            # A destination that passes more entries on than it gained, as a move followed by a breakout does, still
            # goes before the source: tiers order by the entries moved, not by net counts.
            chain = [("source", {"a"}, set()), ("middle", {"b", "c"}, {"a"}), ("end", set(), {"b", "c"})]
            checks.assertEqual([name for name, *_ in sorted(chain, key=lambda item: S.swap_tier(item[1], item[2]))],
                               ["end", "middle", "source"])
            checks.assertEqual(sorted(path.name for path in docs.glob(".w*.tmp")), [])
            results.append("a move swaps in the document that gains the entry first")
            # The temporary name is short whatever the document's, and a new document honors the caller's umask.
            created = []
            real_mkstemp = tempfile.mkstemp

            def recording_mkstemp(*args, **kwargs):
                handle, made = real_mkstemp(*args, **kwargs)
                created.append(Path(made).name)
                return handle, made
            tempfile.mkstemp = recording_mkstemp
            try:
                failing = S.Workspace(home, docs)
                failing.doc(names[0]).changed = True
                failing.write()
            finally:
                tempfile.mkstemp = real_mkstemp
            checks.assertTrue(created and all(len(made) < 24 and names[0] not in made for made in created), created)
            if os.name != "nt":
                saved_umask = os.umask(0o077)
                try:
                    checks.assertEqual(S.new_file_mode(), 0o600)
                finally:
                    os.umask(saved_umask)
            results.append("short temporary names and the umask's mode")
            # The lock is the operating system's: a file left by a call that stopped, or by a process that ended while
            # it held the lock, never blocks the next call, and a call leaves no lock file behind.
            held = docs / f".{S.LABEL}.lock"
            held.write_bytes(b"12345 left by a call that stopped")
            with S.locked(docs):
                pass
            checks.assertFalse(held.exists())
            import subprocess
            import threading
            take = ("import msvcrt, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
                    "msvcrt.locking(h, msvcrt.LK_NBLCK, 1)" if os.name == "nt" else
                    "import fcntl, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
                    "fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)")
            hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run([sys.executable, "-c", take + "; os._exit(0)", str(held)], check=True, creationflags=hidden)
            with S.locked(docs):
                pass
            checks.assertFalse(held.exists())
            # Held by a process that runs, the lock makes a call wait, then refuse as busy, and stays with its holder.
            holder = subprocess.Popen([sys.executable, "-c", take + "; print('held', flush=True); sys.stdin.read()",
                                       str(held)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                      creationflags=hidden)
            try:
                checks.assertEqual(holder.stdout.readline().strip(), "held")
                saved_wait, S.LOCK_WAIT = S.LOCK_WAIT, 0.3
                try:
                    with checks.assertRaises(S.Refusal):
                        with S.locked(docs):
                            pass
                finally:
                    S.LOCK_WAIT = saved_wait
                checks.assertTrue(held.exists())
            finally:
                holder.stdin.close()
                holder.wait()
                holder.stdout.close()
            with S.locked(docs):
                pass
            # Callers that arrive together run one at a time, each with its own handle, and leave no lock file.
            inside, overlaps, entered = [], [], []

            def enter() -> None:
                for _ in range(15):
                    with S.locked(docs):
                        inside.append(1)
                        entered.append(1)
                        if len(inside) > 1:
                            overlaps.append(len(inside))
                        time.sleep(0.002)
                        inside.pop()
            workers = [threading.Thread(target=enter) for _ in range(4)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
            checks.assertEqual((overlaps, len(entered)), ([], 60))   # every worker finished all 15 of its calls
            checks.assertFalse(held.exists())
            results.append("an operating-system lock: never stale, one holder at a time, no file left")
            # The path saved for a log is its real one, so a .jsonl name leading to another file is refused.
            real_realpath = os.path.realpath
            os.path.realpath = lambda value, *args, **kwargs: str(Path(str(value)).with_suffix(".txt"))
            try:
                with checks.assertRaises(S.Refusal):
                    S.log_path(str(log))
            finally:
                os.path.realpath = real_realpath
            results.append("own lock only, and real log paths")

            S.MAX_LINES = 30
            full = None
            for n in range(5, 60):
                reply = define(n + 300, "flat", ["only"], text=f"Flat definition {n}.", term=f"Flat term {n}")
                if not reply["ok"]:
                    full = reply
                    break
            checks.assertIsNotNone(full)
            checks.assertEqual(full["error"], "document_full", full)
            S.MAX_LINES = saved[0]
            # A document without frontmatter is measured as written, frontmatter added.
            checks.assertTrue(S.full(["# Title"] * (S.MAX_LINES - 2)))   # `full` here is a reply
            checks.assertFalse(S.full(["# Title"] * 10))
            results.append("full document refusal")

            # The size limit counts characters, so a document of long lines is full well under the line limit.
            long_line, over_limit = "x" * 999, S.full   # this test has a local named full
            checks.assertFalse(over_limit([long_line] * (S.MAX_CHARS // 1000 - 1)))   # room for the frontmatter
            checks.assertTrue(over_limit([long_line] * (S.MAX_CHARS // 1000 + 1)))
            checks.assertLess(S.MAX_CHARS // 1000 + 1, S.MAX_LINES)
            # The size is measured as the document is written: a finished document of exactly MAX_CHARS fits, and one
            # more character does not, with the hash, last_modified and count finish_document adds counted at their width.
            head = ["---", 'description: "Open when testing sizes."', "---", "", "# Sizes", ""]

            def finished_size(lines):
                probe = S.Doc(Path(S.PROBE_NAME), list(lines))
                S.finish_document(probe, S.PROBE_STAMP)
                return sum(len(line) + 1 for line in probe.lines)
            filler = S.MAX_CHARS - finished_size(head + [""])
            checks.assertEqual(finished_size(head + ["y" * filler]), S.MAX_CHARS)
            checks.assertFalse(over_limit(head + ["y" * filler]))
            checks.assertTrue(over_limit(head + ["y" * (filler + 1)]))
            results.append("full by size under the line limit")

            reply = define(6, "core", ["start"])
            identifier = reply["id"]
            document = reply["document"].removeprefix("context/")
            updated = call(action="update", id=identifier, set={"term": "Renamed term"})
            checks.assertTrue(updated["ok"], updated)
            meta, text = entry_at(document, updated["line"])
            checks.assertEqual((tuple(meta), text), (S.META_KEYS, "**Renamed term**: The meaning term 6 has in all work."))
            checks.assertTrue(call(action="update", id=identifier, set={"term": "renamed term"})["ok"])
            refused(call(action="update", id=identifier, set={"term": "Term 0"}), "duplicate_term")
            moved = call(action="update", id=identifier, set={
                "source": {"log": log.as_posix(), "line": 9, "words": "Define term 8."}, "date": day,
                "text": "Term 6 as the owner changed it."})
            checks.assertTrue(moved["ok"], moved)
            meta, text = entry_at(document, moved["line"])
            checks.assertEqual((tuple(meta), meta["id"], meta["source"]["line"], text),
                               (S.META_KEYS, identifier, 9, "**renamed term**: Term 6 as the owner changed it."))
            refused(call(action="update", id=identifier, set={"source": meta["source"]}), "invalid_value")
            refused(call(action="update", id=identifier, set={"date": day}), "invalid_value")
            refused(call(action="update", id=identifier, set={"source": {**meta["source"], "words": "Define"}, "date": day}),
                    "source_words")
            refused(call(action="update", id=identifier, set={"topic": "other"}), "not_updatable")
            refused(call(action="update", id=identifier, set={"term": "Bad*term"}), "invalid_value")
            refused(call(action="update", id=identifier, set={"text": "**Other**: Its definition."}), "invalid_value")
            refused(call(action="update", id=identifier, set={}), "invalid_value")
            refused(call(action="update", id="0" * 12, set={"text": "Any definition."}), "unknown_id")
            refused(call(action="update", path=".", id=identifier, set={"text": "Any definition."}), "unknown_field")
            results.append("update")

            lone = define(390, "solo", [], text="The one solo meaning.", term="Solo one")
            checks.assertTrue(lone["ok"], lone)
            refused(define(391, "solo", ["second"], text="The two solo meaning.", term="Solo two"), "subtopic_required")
            checks.assertTrue(call(action="update", id=lone["id"], set={"subtopic": ["first"]})["ok"])
            refused(define(392, "solo", [], text="The three solo meaning.", term="Solo three"), "subtopic_required")
            checks.assertTrue(define(391, "solo", ["second"], text="The two solo meaning.", term="Solo two")["ok"])
            refused(call(action="update", id=lone["id"], set={"subtopic": []}), "subtopic_required")
            moving = define(393, "deep", ["s3"], text="The moving solo meaning.", term="Solo moving")
            moved = call(action="update", id=moving["id"], set={"subtopic": ["s2"]})
            checks.assertEqual((moved["ok"], moved["document"]), (True, "context/DEFINITIONS_deep_s2.md"), moved)
            results.append("topics and subtopics")

            described = call(action="frontmatter", topic="alpha", subtopic=[],
                             description="Open before naming any alpha thing.")
            checks.assertTrue(described["ok"], described)
            checks.assertEqual(described["route"], "DEFINITIONS.md")
            checks.assertIn("- [alpha](DEFINITIONS_alpha.md): Open before naming any alpha thing.",
                            (docs / "DEFINITIONS.md").read_text(encoding="utf-8"))
            checks.assertEqual(S.get_field(S.read_doc(docs / "DEFINITIONS_alpha.md"), "description"),
                               "Open before naming any alpha thing.")
            refused(call(action="frontmatter", topic="omega", subtopic=[], description="Open when x."), "unknown_document")
            refused(call(action="frontmatter", topic=None, subtopic=[], description="When x."), "invalid_value")
            refused(call(action="frontmatter", topic=None, subtopic=["one"], description="Open when x."), "invalid_value")
            main_described = call(action="frontmatter", topic=None, subtopic=[], description="Open before any task at all.")
            checks.assertEqual((main_described["ok"], main_described["route"]), (True, None))
            checks.assertEqual(S.get_field(S.read_doc(docs / "DEFINITIONS.md"), "description"), "Open before any task at all.")
            results.append("frontmatter and routes")

            S.PATH_LIMIT = len(str(docs / "DEFINITIONS_alpha.md")) + 3
            S.MAX_LINES = 20
            refused(define(399, "alpha", ["longword"], text="A definition for the path limit.", term="Path term"),
                    "path_limit")
            S.MAX_LINES, S.PATH_LIMIT = saved[0], saved[1]
            results.append("path limit")

            S.LOCK_WAIT = 0.3
            with S.locked(docs):   # another call holds the lock
                refused(define(7, "core", ["start"]), "busy")
            checks.assertTrue(define(7, "core", ["start"])["ok"])
            results.append("lock")

            saved_update = S.ACTIONS["update"]
            S.ACTIONS["update"] = lambda workspace, call: 1 / 0
            try:
                refused(call(action="update", id="0" * 12, set={"text": "Any definition."}), "internal_error")
            finally:
                S.ACTIONS["update"] = saved_update
            checks.assertFalse((docs / f".{S.LABEL}.lock").exists())
            results.append("internal errors")

            today = dt.date.today().isoformat()
            for path in sorted(docs.glob("*.md")):
                if S.parse_name(path.name) is not None:
                    written = S.read_doc(path)
                    checks.assertEqual(S.hash_problems(written), [], path.name)
                    checks.assertTrue(written.lines[1].startswith("hash: "), path.name)
                    checks.assertTrue(all(written.lines[index].startswith(S.HASH_HEAD)
                                          for index in S.section_items(written, "## Entries")), path.name)
            hand = S.run({**bad, "term": "Hand term", "text": "An entry to edit by hand."}, home, docs)
            checks.assertTrue(hand["ok"], hand)
            hand_doc = docs / hand["document"].removeprefix("context/")
            held = S.entry_count(S.read_doc(hand_doc))

            def rewrite(old: str, new: str) -> None:
                text = hand_doc.read_text(encoding="utf-8")
                checks.assertEqual(text.count(old), 1, old)
                hand_doc.write_bytes(text.replace(old, new).encode("utf-8"))

            def hand_line(ending: str) -> str:
                return next(line for line in hand_doc.read_text(encoding="utf-8").split("\n") if line.endswith(ending))

            def touch() -> dict[str, Any]:
                return S.run({"action": "frontmatter"}, home, docs)

            def codes() -> list[str]:
                return [code for code, _, _ in S.hash_problems(S.read_doc(hand_doc))]

            rewrite("**: An entry to edit by hand.", "**: An entry edited by hand.")
            checks.assertEqual(codes(), ["edited", "edited"])
            # Recording the edit would pass the size limit: the call is refused and writes nothing; a finished
            # document of exactly the limit is written.
            as_found = hand_doc.read_bytes()
            touch()
            finished = sum(len(line) + 1 for line in S.read_doc(hand_doc).lines)
            hand_doc.write_bytes(as_found)
            saved_chars = S.MAX_CHARS
            try:
                S.MAX_CHARS = finished - 1
                over = touch()
                checks.assertEqual((over.get("error"), hand_doc.read_bytes()), ("document_full", as_found), over)
                checks.assertIn(hand_doc.name, over["message"])
                S.MAX_CHARS = finished
                checks.assertEqual(touch()["hand_edits"][0]["edited"], [hand["id"]])
                checks.assertNotEqual(hand_doc.read_bytes(), as_found)
            finally:
                S.MAX_CHARS = saved_chars
            hand_doc.write_bytes(as_found)
            noted = touch()
            refused(noted, "missing_field")
            checks.assertEqual(noted["hand_edits"], [{"document": hand["document"], "count": [held, held],
                                                      "edited": [hand["id"]], "added": [], "malformed": []}])
            edited_line = hand_line("**: An entry edited by hand.")
            meta, _ = S.parse_entry(edited_line, "")
            checks.assertEqual((meta["id"], meta["source"], meta["date"], S.entry_edited(edited_line)),
                               (hand["id"], S.MANUAL_EDIT, today, False))
            checks.assertEqual(codes(), [])
            checks.assertNotIn("hand_edits", touch())
            rewrite(edited_line, edited_line + "\n- **Added term**: A line added by hand.\n- A plain line.")
            checks.assertEqual(codes(), ["edited", "unrecorded", "unrecorded"])
            added = touch()["hand_edits"][0]
            checks.assertEqual((added["count"], added["edited"], [item["text"] for item in added["added"]]),
                               ([held, held], [], ["**Added term**: A line added by hand.", "A plain line."]))
            checks.assertEqual(codes(), ["unrecorded", "unrecorded"])
            adopt = {key: value for key, value in bad.items() if key not in ("term", "date", "source")}
            checks.assertEqual(sorted(S.SCHEMA["adopt"]), sorted(adopt))
            refused(S.run({**adopt, "action": "adopt", "text": "**Nobody**: A line nobody added."}, home, docs),
                    "unknown_line")
            refused(S.run({**adopt, "action": "adopt", "date": day, "text": "**Added term**: A line added by hand."},
                        home, docs), "unknown_field")
            refused(S.run({**adopt, "action": "adopt", "term": "Added term", "text": "**Added term**: A line added by hand."},
                        home, docs), "unknown_field")
            refused(S.run({**adopt, "action": "adopt", "text": "A plain line."}, home, docs), "invalid_value")
            adopted = S.run({**adopt, "action": "adopt", "text": "**Added term**: A line added by hand."}, home, docs)
            checks.assertTrue(adopted["ok"], adopted)
            adopted_path = docs / adopted["document"].removeprefix("context/")
            meta, text = S.parse_entry(S.read_doc(adopted_path).lines[adopted["line"] - 1], "")
            checks.assertEqual((meta["source"], meta["date"], text),
                               (S.MANUAL_EDIT, today, "**Added term**: A line added by hand."))
            checks.assertEqual(codes(), ["unrecorded"])
            rewrite("\n- A plain line.", "")
            checks.assertEqual(codes(), ["edited"])
            checks.assertEqual(touch()["hand_edits"][0]["added"], [])
            checks.assertEqual((codes(), S.hash_problems(S.read_doc(adopted_path))), ([], []))
            held = S.entry_count(S.read_doc(hand_doc))
            rewrite(edited_line + "\n", "")
            checks.assertEqual(codes(), ["edited", "count"])
            removed = touch()["hand_edits"][0]
            checks.assertEqual((removed["count"], removed["edited"], removed["added"]), ([held, held - 1], [], []))
            checks.assertEqual(codes(), [])
            before = hand_doc.read_text(encoding="utf-8").split("\n")
            legacy = [S.split_hash(line)[1] for line in before if not line.startswith(("hash: ", S.COUNT + ": "))]
            hand_doc.write_bytes("\n".join(legacy).encode("utf-8"))
            sources = [S.parse_entry(line, "")[0]["source"] for line in legacy if S.is_entry(line)]
            checks.assertNotIn("hand_edits", touch())
            after = hand_doc.read_text(encoding="utf-8").split("\n")
            checks.assertEqual([S.parse_entry(line, "")[0]["source"] for line in after if S.is_entry(line)], sources)
            checks.assertEqual(codes(), [])
            defaults = base / "defaults.md"
            defaults.write_text("# Defaults\n\n- **Default term**: Default entry one holds in every project.\n",
                                encoding="utf-8", newline="\n")
            default = {"path": defaults.as_posix(), "line": 3, "words": "- **Default term**: Default entry one"}
            seeded = S.run({**bad, "term": "Default term", "source": default,
                          "text": "Default entry one holds in every project."}, home, docs)
            checks.assertTrue(seeded["ok"], seeded)
            seeded_doc = S.read_doc(docs / seeded["document"].removeprefix("context/"))
            checks.assertEqual(S.parse_entry(seeded_doc.lines[seeded["line"] - 1], "")[0]["source"],
                               {**default, "path": Path(os.path.realpath(defaults)).as_posix()})
            for change, error in [({"words": "- **Default term**:"}, "source_words"), ({"line": 2}, "source_line"),
                                  ({"line": 9}, "source_line"), ({"path": "defaults.md"}, "invalid_value"),
                                  ({"path": str(base / "gone.md")}, "source_missing"),
                                  ({"log": log.as_posix()}, "invalid_value")]:
                refused(S.run({**bad, "term": "Another term", "source": {**default, **change}, "text": "Another default."},
                            home, docs), error)
            refused(S.run({**bad, "term": "Manual term", "source": S.MANUAL_EDIT, "text": "A manual entry."}, home, docs),
                    "source_manual")
            refused(S.run({**bad, "term": "Manual term", "source": {"manual edit": {"time stamp": "2026-11-28T12:00:00Z"}},
                         "text": "A manual entry."}, home, docs), "invalid_value")
            checks.assertEqual(S.check_source(S.MANUAL_EDIT, day, by_hand=True), S.MANUAL_EDIT)
            # An update of the skill that moves a cited default keeps a saved citation, whose words open one line.
            default_lines = defaults.read_text(encoding="utf-8").split("\n")
            moved_defaults = base / "moved-defaults.md"
            moved_defaults.write_text("\n".join(default_lines[:default["line"] - 1] + ["- A rule added above."]
                                                + default_lines[default["line"] - 1:]), encoding="utf-8", newline="\n")
            moved_cite = {**default, "path": Path(os.path.realpath(moved_defaults)).as_posix()}
            checks.assertEqual(S.check_source(moved_cite, day, by_hand=True)["line"], default["line"] + 1)
            with checks.assertRaises(S.Refusal) as caught:
                S.check_source(moved_cite, day)   # a new call names the line
            checks.assertEqual(caught.exception.error, "source_words")
            with moved_defaults.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write("\n" + default_lines[default["line"] - 1] + "\n")
            with checks.assertRaises(S.Refusal) as caught:
                S.check_source(moved_cite, day, by_hand=True)   # words that open two lines name no one default
            checks.assertEqual(caught.exception.error, "source_words")
            # A saved path is read as written, a $ in a file name being no variable, also once the live log is gone and
            # only its copy holds the message.
            dollar = base / "run$nosuchvariable.jsonl"
            dollar.write_bytes(log.read_bytes())
            saved_cite = {"log": dollar.as_posix(), "line": 3, "words": "Define term 2."}
            checks.assertEqual(S.check_source(saved_cite, day, by_hand=True)["line"], 3)
            literal_copies = base / "literal_copies"
            (literal_copies / "claude").mkdir(parents=True)
            (literal_copies / "claude" / dollar.name).write_bytes(dollar.read_bytes())
            dollar.unlink()
            checks.assertEqual(S.check_source(saved_cite, day, by_hand=True, copies=literal_copies)["line"], 3)
            # A live log whose folder cannot be searched counts as not on disk: its copy is still tried.
            real_is_file = Path.is_file

            def unsearchable(self: Path, *args: Any, **kwargs: Any) -> bool:
                if os.path.realpath(self) == os.path.realpath(dollar):
                    raise PermissionError(13, "Permission denied")
                return real_is_file(self, *args, **kwargs)
            Path.is_file = unsearchable
            try:
                checks.assertEqual(S.check_source(saved_cite, day, by_hand=True, copies=literal_copies)["line"], 3)
                with checks.assertRaises(S.Refusal) as caught:
                    S.check_source(saved_cite, day, by_hand=True)
                checks.assertEqual(caught.exception.error, "source_missing")
            finally:
                Path.is_file = real_is_file
            # A copy that cannot be read is skipped for a later one that holds the message, and named when none does.
            unreadable_copy, real_messages = literal_copies / "claude" / dollar.name, S.owner_tool().messages_in

            def failing_messages(path: Path) -> list[Any]:
                if Path(path) == unreadable_copy:
                    raise PermissionError(13, "Permission denied")
                return real_messages(path)
            S.owner_tool().messages_in = failing_messages
            try:
                later_copy = literal_copies / "later" / dollar.name   # a second copy of the same name
                later_copy.parent.mkdir(exist_ok=True)
                later_copy.write_bytes(unreadable_copy.read_bytes())
                checks.assertEqual(S.check_source(saved_cite, day, by_hand=True, copies=literal_copies)["line"], 3)
                later_copy.unlink()
                with checks.assertRaises(S.Refusal) as caught:
                    S.check_source(saved_cite, day, by_hand=True, copies=literal_copies)
                checks.assertIn(f"copies that could not be read: {dollar.name} (Permission denied)", caught.exception.message)
            finally:
                S.owner_tool().messages_in = real_messages
            refused(call(action="update", id=seeded["id"], set={"source": S.MANUAL_EDIT, "date": day}),
                    "source_manual")
            # Line separators in metadata are escaped, so an entry stays on one line; a count int() refuses is no count.
            one = S.entry_line({"id": "0" * 12, "words": "first\u2028second\u2029third\x85fourth"}, "A prose line.")
            checks.assertEqual(len(one.splitlines()), 1)
            checks.assertIn("\\u2028", one)
            checks.assertIsNone(S.recorded_count(S.Doc(Path("count.md"), ["---", f"{S.COUNT}: \u00b2", "---"])))
            results.append("hashes, hand edits, adopt and skill defaults")

            with contextlib.redirect_stdout(io.StringIO()) as output:
                status = S.main(["--project-root", str(home), "--input", str(base / "missing.json")])
            checks.assertEqual((status, json.loads(output.getvalue())["error"]), (1, "invalid_json"))
            call_file = base / "call.json"
            call_file.write_text(json.dumps({"action": "update", "id": "0" * 12, "set": {"text": "Any definition."}}),
                                 encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                status = S.main(["--project-root", str(home), "--input", str(call_file)])
            checks.assertEqual((status, json.loads(output.getvalue())["error"]), (1, "unknown_id"))
            with contextlib.redirect_stdout(io.StringIO()) as output:
                status = S.main(["--schema"])
            checks.assertEqual((status, json.loads(output.getvalue())["create"]), (0, {"action": "create"}))
            results.append("command line")
    finally:
        S.MAX_LINES, S.PATH_LIMIT, S.LOCK_WAIT = saved[0], saved[1], saved[2]
        if saved[3] is None:
            os.environ.pop("FIXTURE_ROOT", None)
        else:
            os.environ["FIXTURE_ROOT"] = saved[3]
    print("PASS " + ", ".join(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
