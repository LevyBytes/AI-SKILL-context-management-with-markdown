#!/usr/bin/env python3
"""Tests for scripts/context_management/gotcha.py."""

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

S = support.load("context_management/gotcha.py")


def self_test(work: Path) -> int:
    from unittest import TestCase

    work.mkdir(parents=True, exist_ok=True)
    checks = TestCase()
    checks.maxDiff = None
    saved = (S.MAX_LINES, S.PATH_LIMIT, S.LOCK_WAIT, os.environ.get("FIXTURE_ROOT"))
    results = []
    try:
        for name, expected in [("inventory-tracking-with-sqlite", ["Inventory", "Tracking", "Sqlite"]),
                               ("critical-path-planner", ["Path", "Planner"]), ("release-3-14", ["Release"]),
                               ("MyServicePlanner", ["Service", "Planner"]), ("the-of-and", [])]:
            checks.assertEqual(S.folder_nouns(name), expected, name)
        results.append("nouns")

        with tempfile.TemporaryDirectory(prefix="gotcha-", dir=work, ignore_cleanup_errors=True) as folder:
            base = Path(os.path.realpath(folder))
            os.environ["FIXTURE_ROOT"] = str(base)
            home = base / "hub" / "Example_HUB"
            docs = home / "context"
            docs.mkdir(parents=True)
            (home / ".git").mkdir()
            (home / "support").mkdir()
            (home / "support" / "tool.py").write_text("print(1)\n", encoding="utf-8")
            (home / "vendor" / "lib" / ".git").mkdir(parents=True)
            (home / "vendor" / "lib" / "src").mkdir()
            inventory = base / "repos" / "inventory-tracking-with-sqlite"
            (inventory / "scripts" / "deep").mkdir(parents=True)
            (inventory / ".git").mkdir()
            (inventory / "src").mkdir()
            (inventory / "tests").mkdir()
            (inventory / "src" / "store.py").write_text("STORE = {}\n", encoding="utf-8")
            (inventory / "tests" / "test_store.py").write_text("import store\n", encoding="utf-8")
            outside = base / "repos" / "outside.py"
            outside.write_text("x = 1\n", encoding="utf-8")
            other = base / "repos" / "release-3-14"
            (other / ".git").mkdir(parents=True)
            twin = base / "repos" / "release-3-15"
            (twin / ".git").mkdir(parents=True)
            loose = base / "loose"
            loose.mkdir()
            log = base / "session.jsonl"
            stamp = "2026-11-28T12:00:00.000Z"
            day = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date().isoformat()
            records: list[dict[str, Any]] = [
                {"type": "user", "timestamp": stamp, "message": {"role": "user", "content": f"Rule {n} applies."}}
                for n in range(400)]
            records[1] = {"type": "assistant", "timestamp": stamp, "message": {"content": [
                {"type": "text", "text": "The build fails with error E42 in store.py.\nIt fails again after the retry."}]}}
            records[2] = {"type": "user", "timestamp": stamp, "toolUseResult": {"stdout": "x"}, "message": {"content": [
                {"type": "tool_result", "content": "Traceback: KeyError 'sku' at store.py line 9"}]}}
            records[3] = {"type": "summary", "summary": "No timestamp on this record."}
            records[4] = {"type": "assistant", "timestamp": stamp, "message": {"content": [
                {"type": "text", "text": "Retry " + S.EM_DASH + " same failure."}]}}
            log.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8", newline="\n")

            def call(**fields: Any) -> dict[str, Any]:
                return S.run(fields, home, docs)

            def entry(path: str, n: int, topic: str, subtopic: list[str], codebase: list[str] | None = None,
                      text: str | None = None) -> dict[str, Any]:
                return call(action="add", path=path, status="open", priority="medium", date=day,
                            source={"log": log.as_posix(), "line": n + 1, "words": f"Rule {n} applies."}, topic=topic,
                            subtopic=subtopic, failure=["No or Incomplete Verification"],
                            codebase=codebase or [], tests=[], text=text or f"Gotcha {n} stops work.")

            def refused(reply: dict[str, Any], error: str) -> None:
                checks.assertFalse(reply["ok"], reply)
                checks.assertEqual(reply["error"], error, reply)

            refused(entry(".", 10, "core", ["start"]), "unknown_project")
            refused(call(action="create", path=str(inventory)), "no_home")
            home_reply = call(action="create", path=".")
            checks.assertTrue(home_reply["ok"], home_reply)
            checks.assertEqual(home_reply["document"], "context/GOTCHA.md")
            checks.assertIn('description: "Open when an agent breaks an owner instruction or rule',
                            (docs / "GOTCHA.md").read_text(encoding="utf-8"))
            refused(call(action="create", path="."), "exists")
            refused(call(action="create", path=str(home / "support")), "inside_home")
            nested = call(action="create", path=str(home / "vendor" / "lib" / "src"))
            refused(nested, "inside_repository")
            checks.assertEqual(nested["fix"], "send the call again with path vendor/lib")
            checks.assertTrue(call(action="create", path="vendor/lib")["ok"])
            deep = call(action="create", path=str(inventory / "scripts" / "deep"))
            refused(deep, "inside_repository")
            checks.assertEqual(deep["fix"], "send the call again with path ../../repos/inventory-tracking-with-sqlite")
            created = call(action="create", path="$FIXTURE_ROOT/repos/inventory-tracking-with-sqlite")
            checks.assertTrue(created["ok"], created)
            checks.assertEqual((created["document"], created["path"]), ("context/Inventory_Tracking_Sqlite_GOTCHA.md",
                                                                       "../../repos/inventory-tracking-with-sqlite"))
            checks.assertIn("- [Inventory Tracking Sqlite](Inventory_Tracking_Sqlite_GOTCHA.md): Open when working on "
                            "Inventory Tracking Sqlite and an agent breaks an owner instruction or rule",
                            (docs / "GOTCHA.md").read_text(encoding="utf-8"))
            refused(call(action="create", path=str(inventory)), "exists")
            refused(call(action="create", path=str(inventory / "scripts")), "inside_project")
            refused(call(action="create", path=str(other), nouns=["Release"]), "nouns_not_needed")
            checks.assertTrue(call(action="create", path=str(other))["ok"])
            refused(call(action="create", path=str(twin)), "name_taken")
            checks.assertTrue(call(action="create", path=str(twin), nouns=["Release", "Next"])["ok"])
            refused(call(action="create", path=str(loose / "missing")), "path_missing")
            refused(call(action="create", path=str(log)), "path_not_folder")
            ledger = base / "the-of"
            ledger.mkdir()
            refused(call(action="create", path=str(ledger)), "no_nouns")
            # The document kind is never a project noun: a name made with it could not be read back.
            refused(call(action="create", path=str(ledger), nouns=[S.KIND]), "invalid_value")
            checks.assertTrue(call(action="create", path=str(ledger), nouns=["Ledger"])["ok"])
            # A project reached through a link is saved by its real folder's name, read back as written: a $ in it is
            # no variable, and later calls, which read every project's path, still work.
            dollar_real = base / "real$nosuchvariable"
            dollar_real.mkdir()
            (dollar_real / "a.py").write_text("A = 1\n", encoding="utf-8")
            dollar_link = base / "dollar-link"
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(dollar_real), str(dollar_link))
            else:
                dollar_link.symlink_to(dollar_real, target_is_directory=True)
            dollar_reply = call(action="create", path=str(dollar_link))
            checks.assertTrue(dollar_reply["ok"], dollar_reply)
            checks.assertTrue(dollar_reply["path"].endswith("real$nosuchvariable"), dollar_reply)
            refused(call(action="create", path=str(ledger), nouns=["Ledger"]), "exists")
            results.append("create, project roots and names")

            first = entry(str(inventory / "scripts" / "deep"), 10, "store", ["keys"], ["src/store.py", "tests/test_store.py"])
            checks.assertTrue(first["ok"], first)
            checks.assertEqual((first["path"], first["document"]), ("../../repos/inventory-tracking-with-sqlite",
                                                                   "context/Inventory_Tracking_Sqlite_GOTCHA.md"))
            first_meta = S.parse_entry(S.read_doc(docs / "Inventory_Tracking_Sqlite_GOTCHA.md").lines[first["line"] - 1],
                                     "")[0]
            checks.assertEqual(tuple(first_meta), S.META_KEYS)
            checks.assertEqual(first_meta["codebase"], ["src/store.py", "tests/test_store.py"])
            refused(entry(str(inventory), 10, "store", ["keys"], ["src/store.py", "tests/test_store.py"]), "duplicate")
            refused(entry(str(loose), 11, "core", ["start"]), "unknown_project")
            checks.assertTrue(entry(".", 11, "home", ["notes"], ["support/tool.py"])["ok"])
            bad = {"action": "add", "path": str(inventory), "status": "open", "priority": "medium", "date": day,
                   "source": {"log": log.as_posix(), "line": 2, "words": "error E42 in store.py"}, "topic": "store",
                   "subtopic": ["keys"], "failure": ["No or Incomplete Verification"], "codebase": ["src/store.py"],
                   "tests": [], "text": "Valid text."}
            for change, error in [({"extra": 1}, "unknown_field"), ({"status": "planned"}, "invalid_value"),
                                  ({"topic": "Core"}, "invalid_value"), ({"topic": "core_store"}, "invalid_value"),
                                  ({"subtopic": ["core_store"]}, "invalid_value"), ({"priority": "urgent"}, "invalid_value"),
                                  ({"text": "Bad " + S.EM_DASH + " text."}, "invalid_value"),
                                  ({"text": "Two\nlines."}, "invalid_value"), ({"date": "2026-02-30"}, "invalid_value"),
                                  ({"tests": "pytest"}, "invalid_value"), ({"codebase": "src/store.py"}, "invalid_value"),
                                  ({"failure": []}, "invalid_value"), ({"failure": "Step Repetition"}, "invalid_value"),
                                  ({"failure": ["Unknown Mode"]}, "invalid_value"),
                                  ({"failure": ["FM-3.2"]}, "invalid_value"),
                                  ({"failure": ["Step Repetition", "Step Repetition"]}, "invalid_value"),
                                  ({"codebase": ["../outside.py"]}, "invalid_value"),
                                  ({"codebase": ["/src/store.py"]}, "invalid_value"),
                                  ({"codebase": ["src\\store.py"]}, "invalid_value"),
                                  ({"codebase": ["C:/src/store.py"]}, "invalid_value"),
                                  ({"codebase": ["src//store.py"]}, "invalid_value"),
                                  ({"codebase": ["src/store.py", "src/store.py"]}, "invalid_value"),
                                  ({"codebase": ["src/missing.py"]}, "codebase_missing"),
                                  ({"codebase": ["src"]}, "codebase_missing"),
                                  ({"codebase": ["src/nul\u0000.py"]}, "invalid_value"),
                                  ({"source": {**bad["source"], "words": "E43"}}, "source_words"),
                                  ({"source": {**bad["source"], "words": "x" * (S.EXCERPT_LIMIT + 1)}}, "invalid_value"),
                                  ({"source": {**bad["source"], "words": " error E42"}}, "invalid_value"),
                                  ({"source": {**bad["source"], "extra": 1}}, "invalid_value"),
                                  ({"source": {**bad["source"], "line": "2"}}, "invalid_value"),
                                  ({"source": {**bad["source"], "log": "session.jsonl"}}, "invalid_value"),
                                  ({"source": {**bad["source"], "log": str(base / "gone.jsonl")}}, "source_missing"),
                                  ({"source": {**bad["source"], "line": 9999}}, "source_words"),
                                  ({"source": {"log": log.as_posix(), "line": 4, "words": "No timestamp"}}, "source_time"),
                                  ({"date": "2001-01-01"}, "source_date")]:
                refused(S.run({**bad, **change}, home, docs), error)
            moved = S.run({**bad, "source": {**bad["source"], "line": 7}}, home, docs)
            refused(moved, "source_words")
            checks.assertTrue(moved["fix"].startswith("the excerpt is at line 2;"), moved)
            # A hand-edited related path with a NUL is skipped by the live check, which still reports the others.
            checks.assertEqual(S.live_problems({"codebase": ["src/nul\u0000.py", "src/gone.py"]}, base),
                               ["src/gone.py is not a file in the project folder"])
            missing = dict(bad)
            del missing["codebase"]
            refused(S.run(missing, home, docs), "missing_field")
            no_failure = dict(bad)
            del no_failure["failure"]
            refused(S.run(no_failure, home, docs), "missing_field")
            checks.assertEqual(len(S.SCHEMA["add"]["failure"]), 14)
            checks.assertEqual(first_meta["failure"], ["No or Incomplete Verification"])
            checks.assertEqual(first_meta["repeats"], 0)
            assistant = S.run(bad, home, docs)
            tool_output = S.run({**bad, "source": {"log": log.as_posix(), "line": 3, "words": "KeyError 'sku' at store.py"},
                               "text": "The store has no sku key."}, home, docs)
            dash = S.run({**bad, "source": {"log": "$FIXTURE_ROOT/session.jsonl", "line": 5,
                                          "words": "Retry " + S.EM_DASH + " same failure."}, "text": "Retries fail."}, home, docs)
            checks.assertTrue(assistant["ok"] and tool_output["ok"] and dash["ok"], (assistant, tool_output, dash))
            project_doc = docs / "Inventory_Tracking_Sqlite_GOTCHA.md"
            checks.assertNotIn(S.EM_DASH.encode("utf-8"), project_doc.read_bytes())
            dash_meta = S.parse_entry(S.read_doc(project_doc).lines[dash["line"] - 1], "")[0]
            checks.assertEqual(dash_meta["source"]["words"], "Retry " + S.EM_DASH + " same failure.")
            marked = S.run({**bad, "tests": ["tool --check > out.txt"], "text": "Prose may hold --> and <b>."}, home, docs)
            checks.assertTrue(marked["ok"], marked)
            marked_line = S.read_doc(project_doc).lines[marked["line"] - 1]
            checks.assertNotIn(">", marked_line.split(S.ENTRY_TAIL, 1)[0][len(S.ENTRY_HEAD):])
            marked_meta, marked_text = S.parse_entry(marked_line, "")
            checks.assertEqual((marked_meta["tests"], marked_text), (["tool --check > out.txt"],
                                                                     "Prose may hold --> and <b>."))
            checks.assertEqual(S.meta_problems(marked_meta, marked_text), [])
            for log_text, count in (("/home/user/session.jsonl", 0), ("C:/Users/user/session.jsonl", 0),
                                    ("session.jsonl", 1), ("/home/user/session.txt", 1)):
                moved_source = {**marked_meta, "source": {**marked_meta["source"], "log": log_text}}
                checks.assertEqual(len(S.meta_problems(moved_source, marked_text)), count, log_text)
            checks.assertEqual(len(S.meta_problems({**marked_meta, "status": "planned", "date": "2026-13-01",
                                                  "codebase": ["../x.py"], "failure": ["Unknown Mode"]}, "")), 5)
            checks.assertEqual(S.live_problems(marked_meta, inventory), [])
            (inventory / "src" / "store.py").rename(inventory / "src" / "kept.py")
            checks.assertEqual(S.live_problems(marked_meta, inventory), ["src/store.py is not a file in the project folder"])
            (inventory / "src" / "kept.py").rename(inventory / "src" / "store.py")
            refused(S.run({"action": "remove"}, home, docs), "unknown_action")
            refused(S.run([], home, docs), "invalid_call")
            results.append("add, failure modes, repeats, codebase, sources and field refusals")

            for n in range(10, 100):
                reply = entry(str(ledger), n, ["alpha", "beta", "gamma"][n % 3], ["one"])
                checks.assertTrue(reply["ok"], reply)
                checks.assertIn(f'"id": "{reply["id"]}"', (docs / Path(reply["document"]).name).read_text(encoding="utf-8").split("\n")[reply["line"] - 1], reply)   # the line after finishing
            checks.assertEqual(sorted(path.name for path in docs.glob("Ledger_GOTCHA*.md")),
                               ["Ledger_GOTCHA.md", "Ledger_GOTCHA_alpha.md", "Ledger_GOTCHA_beta.md",
                                "Ledger_GOTCHA_gamma.md"])
            root_text = (docs / "Ledger_GOTCHA.md").read_text(encoding="utf-8")
            checks.assertIn("- [alpha](Ledger_GOTCHA_alpha.md): Open when working on Ledger alpha and "
                            "an agent breaks an owner instruction or rule", root_text)
            checks.assertNotIn("## Entries", root_text)
            results.append("breakout by topic")

            for n in range(100, 400):
                reply = entry(str(other), n, "core", [f"s{n % 4}"] + (["deep"] if n % 2 else []))
                checks.assertTrue(reply["ok"], reply)
                checks.assertIn(f'"id": "{reply["id"]}"', (docs / Path(reply["document"]).name).read_text(encoding="utf-8").split("\n")[reply["line"] - 1], reply)   # the line after finishing
            release_docs = sorted(path.name for path in docs.glob("Release_GOTCHA*.md"))
            checks.assertIn("Release_GOTCHA_core.md", release_docs)
            checks.assertIn("Release_GOTCHA_core_s0.md", release_docs)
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
            for n in range(12, 60):
                reply = entry(".", n + 300, "flat", ["only"], text=f"Flat gotcha {n}.")
                if not reply["ok"]:
                    full = reply
                    break
            checks.assertIsNotNone(full)
            checks.assertEqual(full["error"], "document_full", full)
            checks.assertIn("Open when working on flat and an agent breaks an owner instruction or rule",
                            (docs / "GOTCHA.md").read_text(encoding="utf-8"))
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

            identifier = first["id"]
            updated = call(action="update", path=str(inventory), id=identifier,
                           set={"status": "solved", "failure": ["No or Incomplete Verification", "Disobey Task Specification"],
                                "codebase": ["src/store.py"], "tests": ["tool -q"]})
            checks.assertTrue(updated["ok"], updated)
            meta, text = S.parse_entry(S.read_doc(project_doc).lines[updated["line"] - 1], "")
            checks.assertEqual((meta["status"], meta["codebase"], meta["tests"], text),
                               ("solved", ["src/store.py"], ["tool -q"], "Gotcha 10 stops work."))
            checks.assertEqual(meta["failure"], ["No or Incomplete Verification", "Disobey Task Specification"])
            repeated = call(action="repeat", path=str(inventory), id=identifier)
            checks.assertEqual((repeated["ok"], repeated["repeats"]), (True, 1), repeated)
            checks.assertEqual(call(action="repeat", path=str(inventory), id=identifier)["repeats"], 2)
            meta, _ = S.parse_entry(S.read_doc(project_doc).lines[repeated["line"] - 1], "")
            checks.assertEqual((meta["repeats"], meta["status"]), (2, "solved"))
            # At exactly the size limit, a count that grows by a digit must not leave the document over it.
            checks.assertTrue(call(action="update", path=str(inventory), id=identifier, set={"repeats": 9})["ok"])
            saved_chars, S.MAX_CHARS = S.MAX_CHARS, len(project_doc.read_text(encoding="utf-8"))
            try:
                before = project_doc.read_bytes()
                tenth = call(action="repeat", path=str(inventory), id=identifier)
                if tenth["ok"]:
                    checks.assertTrue(all(len(path.read_text(encoding="utf-8")) <= S.MAX_CHARS
                                          for path in project_doc.parent.glob("*.md")), tenth)
                else:
                    checks.assertEqual((tenth["error"], project_doc.read_bytes()), ("document_full", before))
            finally:
                S.MAX_CHARS = saved_chars
            checks.assertTrue(call(action="update", path=str(inventory), id=identifier, set={"repeats": 2})["ok"])
            refused(call(action="repeat", path=str(inventory), id="0" * 12), "unknown_id")
            refused(call(action="repeat", path=str(inventory), id=identifier, set={}), "unknown_field")
            for bad_count in (-1, True, 1.5, "2"):
                refused(call(action="update", path=str(inventory), id=identifier, set={"repeats": bad_count}),
                        "invalid_value")
            checks.assertTrue(call(action="update", path=str(inventory), id=identifier, set={"repeats": 0})["ok"])
            refused(call(action="update", path=str(inventory), id=identifier, set={"failure": ["Unknown Mode"]}),
                    "invalid_value")
            refused(call(action="update", path=str(inventory), id=identifier, set={"codebase": ["src/gone.py"]}),
                    "codebase_missing")
            refused(call(action="update", path=str(inventory), id=identifier, set={"status": "done"}), "invalid_value")
            refused(call(action="update", path=str(inventory), id=identifier, set={"topic": "other"}), "not_updatable")
            refused(call(action="update", path=str(inventory), id="0" * 12, set={"status": "solved"}), "unknown_id")
            refused(call(action="update", path=str(other), id=identifier, set={"status": "solved"}), "unknown_id")
            results.append("update")

            described = call(action="frontmatter", path=str(ledger), topic="alpha", subtopic=[],
                             description="Open when the Ledger alpha import stops.")
            checks.assertTrue(described["ok"], described)
            checks.assertIn("- [alpha](Ledger_GOTCHA_alpha.md): Open when the Ledger alpha import stops.",
                            (docs / "Ledger_GOTCHA.md").read_text(encoding="utf-8"))
            checks.assertEqual(S.get_field(S.read_doc(docs / "Ledger_GOTCHA_alpha.md"), "description"),
                               "Open when the Ledger alpha import stops.")
            refused(call(action="frontmatter", path=str(ledger), topic="omega", subtopic=[],
                         description="Open when x."), "unknown_document")
            checks.assertTrue(call(action="frontmatter", path=str(ledger), topic=None, subtopic=[],
                                   description="Open when the Ledger stops.")["ok"])
            checks.assertIn("- [Ledger](Ledger_GOTCHA.md): Open when the Ledger stops.",
                            (docs / "GOTCHA.md").read_text(encoding="utf-8"))
            results.append("frontmatter and routes")

            S.PATH_LIMIT = len(str(docs / "Ledger_GOTCHA_alpha.md")) + 3
            S.MAX_LINES = 20
            refused(entry(str(ledger), 399, "alpha", ["longword"]), "path_limit")
            S.MAX_LINES, S.PATH_LIMIT = saved[0], saved[1]
            for literal in (True, False):   # NUL names no file: refused, never an error from the file system
                with checks.assertRaises(S.Refusal) as nul:
                    S.expand("missing\0name", base, literal=literal)
                checks.assertEqual(nul.exception.error, "invalid_value")
            results.append("path limit")

            S.LOCK_WAIT = 0.3
            with S.locked(docs):   # another call holds the lock
                refused(entry(str(inventory), 12, "store", ["keys"]), "busy")
            checks.assertTrue(entry(str(inventory), 12, "store", ["keys"])["ok"])
            saved_update = S.ACTIONS["update"]
            S.ACTIONS["update"] = lambda workspace, call: 1 / 0
            try:
                refused(call(action="update", path=".", id="0" * 12, set={"status": "solved"}), "internal_error")
            finally:
                S.ACTIONS["update"] = saved_update
            checks.assertFalse((docs / f".{S.LABEL}.lock").exists())
            results.append("lock and internal errors")

            today = dt.date.today().isoformat()
            for path in sorted(docs.glob("*.md")):
                if S.parse_name(path.name) is not None:
                    written = S.read_doc(path)
                    checks.assertEqual(S.hash_problems(written), [], path.name)
                    checks.assertTrue(written.lines[1].startswith("hash: "), path.name)
                    checks.assertTrue(all(written.lines[index].startswith(S.HASH_HEAD)
                                          for index in S.section_items(written, "## Entries")), path.name)
            hand = S.run({**bad, "text": "An entry to edit by hand."}, home, docs)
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

            rewrite(" --> An entry to edit by hand.", " --> An entry edited by hand.")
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
            edited_line = hand_line(" --> An entry edited by hand.")
            meta, _ = S.parse_entry(edited_line, "")
            checks.assertEqual((meta["id"], meta["source"], meta["date"], S.entry_edited(edited_line)),
                               (hand["id"], S.MANUAL_EDIT, today, False))
            checks.assertEqual(codes(), [])
            checks.assertNotIn("hand_edits", touch())
            rewrite(edited_line, edited_line + "\n- A line added by hand.")
            checks.assertEqual(codes(), ["edited", "unrecorded"])
            added = touch()["hand_edits"][0]
            checks.assertEqual((added["count"], added["edited"], [item["text"] for item in added["added"]]),
                               ([held, held], [], ["A line added by hand."]))
            checks.assertEqual(codes(), ["unrecorded"])
            adopt = {key: value for key, value in bad.items() if key not in ("date", "source")}
            checks.assertEqual(sorted(S.SCHEMA["adopt"]), sorted(adopt))
            refused(S.run({**adopt, "action": "adopt", "text": "A line nobody added."}, home, docs), "unknown_line")
            refused(S.run({**adopt, "action": "adopt", "date": day, "text": "A line added by hand."}, home, docs),
                    "unknown_field")
            adopted = S.run({**adopt, "action": "adopt", "text": "A line added by hand."}, home, docs)
            checks.assertTrue(adopted["ok"], adopted)
            adopted_doc = S.read_doc(docs / adopted["document"].removeprefix("context/"))
            meta, text = S.parse_entry(adopted_doc.lines[adopted["line"] - 1], "")
            checks.assertEqual((meta["source"], meta["date"], text), (S.MANUAL_EDIT, today, "A line added by hand."))
            checks.assertEqual((codes(), S.hash_problems(adopted_doc)), ([], []))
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
            defaults.write_text("# Defaults\n\n- Default entry one holds in every project.\n", encoding="utf-8",
                                newline="\n")
            default = {"path": defaults.as_posix(), "line": 3, "words": "- Default entry one holds in"}
            seeded = S.run({**bad, "source": default, "text": "Default entry one holds in every project."}, home, docs)
            checks.assertTrue(seeded["ok"], seeded)
            seeded_doc = S.read_doc(docs / seeded["document"].removeprefix("context/"))
            checks.assertEqual(S.parse_entry(seeded_doc.lines[seeded["line"] - 1], "")[0]["source"],
                               {**default, "path": Path(os.path.realpath(defaults)).as_posix()})
            for change, error in [({"words": "- Default entry"}, "source_words"), ({"line": 2}, "source_line"),
                                  ({"line": 9}, "source_line"), ({"path": "defaults.md"}, "invalid_value"),
                                  ({"path": str(base / "gone.md")}, "source_missing"),
                                  ({"log": log.as_posix()}, "invalid_value")]:
                refused(S.run({**bad, "source": {**default, **change}, "text": "Another default."}, home, docs), error)
            refused(S.run({**bad, "source": S.MANUAL_EDIT, "text": "A manual entry."}, home, docs), "source_manual")
            refused(S.run({**bad, "source": {"manual edit": {"time stamp": "2026-11-28T12:00:00Z"}}, "text": "A manual entry."},
                        home, docs), "invalid_value")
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
            moved = base / "moved.jsonl"
            cited = {"log": moved.as_posix(), "line": 2, "words": "error E42 in store.py"}
            copies = base / "log_copies"
            (copies / "claude").mkdir(parents=True)
            (copies / "claude" / moved.name).write_bytes(log.read_bytes())
            first, rest = log.read_bytes().split(b"\n", 1)
            inserted = json.dumps({"type": "summary", "summary": "Inserted when the log was rewritten."}).encode("utf-8")
            moved.write_bytes(first + b"\n" + inserted + b"\n" + rest)
            for where in (None, base / "no_copies"):
                with checks.assertRaises(S.Refusal) as caught:
                    S.check_source(cited, day, by_hand=True, copies=where)
                checks.assertEqual(caught.exception.error, "source_words")
            checks.assertEqual(S.check_source(cited, day, by_hand=True, copies=copies)["line"], 2)
            # A live log that cannot be read is no stop: its copy still verifies the citation, and without copies the
            # refusal names the log.
            real_check = S.check_record

            def unreadable_live(path: Path, *args: Any) -> None:
                if os.path.realpath(path) == os.path.realpath(moved):
                    raise PermissionError(13, "Permission denied")
                real_check(path, *args)
            S.check_record = unreadable_live
            try:
                checks.assertEqual(S.check_source(cited, day, by_hand=True, copies=copies)["line"], 2)
                with checks.assertRaises(S.Refusal) as caught:
                    S.check_source(cited, day, by_hand=True)
                checks.assertEqual(caught.exception.error, "source_unreadable")
            finally:
                S.check_record = real_check
            # A live log whose folder cannot be searched counts as not on disk: its copy is still tried.
            real_is_file = Path.is_file

            def unsearchable(self: Path, *args: Any, **kwargs: Any) -> bool:
                if os.path.realpath(self) == os.path.realpath(moved):
                    raise PermissionError(13, "Permission denied")
                return real_is_file(self, *args, **kwargs)
            Path.is_file = unsearchable
            try:
                checks.assertEqual(S.check_source(cited, day, by_hand=True, copies=copies)["line"], 2)
                with checks.assertRaises(S.Refusal) as caught:
                    S.check_source(cited, day, by_hand=True)
                checks.assertEqual(caught.exception.error, "source_missing")
            finally:
                Path.is_file = real_is_file
            (copies / "claude" / moved.name).write_bytes(moved.read_bytes())
            with checks.assertRaises(S.Refusal) as caught:
                S.check_source(cited, day, by_hand=True, copies=copies)
            checks.assertEqual(caught.exception.error, "source_words")
            (copies / "claude" / f"{moved.stem}.format-02.jsonl").write_bytes(log.read_bytes())  # not a name the copier gives
            with checks.assertRaises(S.Refusal) as caught:
                S.check_source(cited, day, by_hand=True, copies=copies)
            checks.assertEqual(caught.exception.error, "source_words")
            (copies / "claude" / moved.name).write_bytes(log.read_bytes())
            # The live log gone, a copy still verifies the citation for the lint; without copies it is missing.
            moved.unlink()
            checks.assertEqual(S.check_source(cited, day, by_hand=True, copies=copies)["line"], 2)
            with checks.assertRaises(S.Refusal) as caught:
                S.check_source(cited, day, by_hand=True)
            checks.assertEqual(caught.exception.error, "source_missing")
            # A saved path is read as written: a $ in a file name is no variable.
            dollar = base / "run$nosuchvariable.jsonl"
            dollar.write_bytes(log.read_bytes())
            checks.assertEqual(S.check_source({**cited, "log": dollar.as_posix()}, day, by_hand=True)["line"], 2)
            # It is read as written once the live log is gone too, so its copy is found.
            (copies / "claude" / dollar.name).write_bytes(dollar.read_bytes())
            dollar.unlink()
            checks.assertEqual(S.check_source({**cited, "log": dollar.as_posix()}, day, by_hand=True, copies=copies)["line"], 2)
            # A log name with brackets finds its copies: the name is matched as written, not as a pattern.
            bracket_copies = base / "bracket_copies"
            (bracket_copies / "claude").mkdir(parents=True)
            opening = json.dumps({"type": "session_meta", "payload": {"id": "run", "timestamp": "2026-12-12T00:00:00Z"}})
            for name in ("run[1].jsonl", "run[1].format-2.jsonl", "run1.jsonl"):
                (bracket_copies / "claude" / name).write_bytes(opening.encode("utf-8") + b"\n")   # one session's copies
            checks.assertEqual([found.name for found in S.log_copies(base / "run[1].jsonl", bracket_copies)],
                               ["run[1].jsonl", "run[1].format-2.jsonl"])
            # A copy that cannot be read is skipped for a later one that holds the record, and named when none does.
            unreadable_copy, real_record_at = copies / "claude" / dollar.name, S.record_at

            def failing_record_at(path: Path, line: int) -> dict[str, Any] | None:
                if Path(path) == unreadable_copy:
                    raise PermissionError(13, "Permission denied")
                return real_record_at(path, line)
            S.record_at = failing_record_at
            try:
                later_copy = copies / "later" / dollar.name   # a second copy of the same name, in another folder
                later_copy.parent.mkdir(exist_ok=True)
                later_copy.write_bytes(unreadable_copy.read_bytes())
                checks.assertEqual(S.check_source({**cited, "log": dollar.as_posix()}, day, by_hand=True, copies=copies)["line"], 2)
                later_copy.unlink()
                with checks.assertRaises(S.Refusal) as caught:
                    S.check_source({**cited, "log": dollar.as_posix()}, day, by_hand=True, copies=copies)
                checks.assertIn(f"copies that could not be read: {dollar.name} (Permission denied)", caught.exception.message)
            finally:
                S.record_at = real_record_at
            # A moved record whose serializer escaped the excerpt's letters is still found by the relocation search.
            lines = log.read_bytes().split(b"\n")
            checks.assertIn(b"error E42", lines[1])
            escaped = base / "escaped.jsonl"
            escaped.write_bytes(b"\n".join([lines[0], inserted, lines[1].replace(b"error E42", b"\\u0065rror E42"), *lines[2:]]))
            checks.assertEqual(S.excerpt_lines(escaped, cited["words"]), [3])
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
            call_file.write_text(json.dumps({"action": "update", "path": ".", "id": "0" * 12, "set": {"status": "solved"}}),
                                 encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                status = S.main(["--project-root", str(home), "--input", str(call_file)])
            checks.assertEqual((status, json.loads(output.getvalue())["error"]), (1, "unknown_id"))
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
