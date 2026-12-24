#!/usr/bin/env python3
"""Tests for scripts/context_management/freshness.py."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("context_management/freshness.py")


def self_test(work: Path) -> int:
    if work.exists() and any(work.iterdir()):
        print(f"REFUSED  {work} is not empty")
        return 2
    root = work / "project"
    (root / "src").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "ignored").mkdir()
    (root / "src" / "app.py").write_text("def present():\n    return 1\n", encoding="utf-8")
    (root / "src" / "run.sh").write_text("echo\n", encoding="utf-8")
    (root / "src" / "my tool.py").write_text("\n", encoding="utf-8")
    (root / "docs" / "guide.md").write_text("# Guide\n", encoding="utf-8")
    (root / "ignored" / "lib.py").write_text("def hidden():\n    pass\n", encoding="utf-8")
    (root / ".gitignore").write_text("ignored/\n", encoding="utf-8")
    repo = work / "code" / "repo"
    (repo / "crates").mkdir(parents=True)
    (repo / "crates" / "core.rs").write_text("pub fn repo_fn() {}\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "core.rs").write_text("\n", encoding="utf-8")
    (work / "code" / "notes").mkdir()
    (repo / "notes").mkdir()
    (repo / "notes" / "plan.md").write_text("\n", encoding="utf-8")
    (root / ".vscode").mkdir()
    (root / ".vscode" / "p.code-workspace").write_text(
        '{"folders": [{"path": ".."}, {"path": "..\\\\..\\\\code"}]}\n', encoding="utf-8")
    (root / "env" / "Scripts").mkdir(parents=True)
    (root / "env" / "Scripts" / "python.exe").write_bytes(b"")
    os.environ["FRESHNESS_TEST_ROOT"] = str(root)
    os.environ.pop("FRESHNESS_TEST_UNSET", None)
    (root / "CLAUDE.md").write_text("\n".join([
        "# Router",
        "- [Guide](docs/guide.md) and [old guide](docs/old.md) and [site](https://example.com) and [top](#router)",
        "- Edit `src/app.py`, not `src/gone.py`, and see `docs/guide.md#top` and `src/app.py:2`.",
        "- Run `bash src/run.sh --fast` or `bash src/missing.sh`; push with `git push origin/main`.",
        "- Tools: `$FRESHNESS_TEST_ROOT/src/app.py`, `$FRESHNESS_TEST_ROOT/src/nope.py`, `$FRESHNESS_TEST_UNSET/x.py`.",
        "- Placeholders `context/<name>.md` and `src/*.py` and `--root=src/app.py` are fine.",
        "- Call `present()`, `Store.vanished()`, `hidden()` and `repo_fn()`.",
        "- Code: `crates/core.rs`, `crates/gone.rs`, `/docs/guide.md`, `/docs/missing.md`, `env/bin/python`, `plan/`.",
        "- Root first: `src/core.rs` is the root's src, not the repository's.",
        "- A whole folder gone: `context/scripts/tool.py` is checked, `storytold/craft-i18n` is not.",
        "- A workspace folder's notes/ does not hide the repository's `notes/plan.md`.",
        "- Spaces: [spaced](src/my%20tool.py), [angled](<src/my tool.py>), `python \"src/my tool.py\" --tag a#b src/after_hash.py`.",
        "```bash",
        "$ python src/old_tool.py --check",
        "python src/app.py",
        "python src/app.py # retired: src/comment_only.py",
        "```",
        "```json",
        "{\"path\": \"src/never.py\"}",
        "```",
    ]) + "\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("Read [the brief](docs/brief.md).\n", encoding="utf-8")
    report = S.check(root)
    stale = {(item["file"], item["kind"], item["name"]) for item in report["stale"]}
    expected = {
        ("CLAUDE.md", "link", "docs/old.md"), ("CLAUDE.md", "path", "src/gone.py"),
        ("CLAUDE.md", "command", "src/missing.sh"), ("CLAUDE.md", "path", "$FRESHNESS_TEST_ROOT/src/nope.py"),
        ("CLAUDE.md", "function", "vanished()"), ("CLAUDE.md", "function", "hidden()"),
        ("CLAUDE.md", "command", "src/old_tool.py"), ("AGENTS.md", "link", "docs/brief.md"),
        ("CLAUDE.md", "path", "crates/gone.rs"), ("CLAUDE.md", "path", "/docs/missing.md"),
        ("CLAUDE.md", "path", "src/core.rs"), ("CLAUDE.md", "path", "context/scripts/tool.py"),
        ("CLAUDE.md", "command", "src/after_hash.py"),
    }
    results = [
        ("finds_each_stale_name", stale == expected, sorted(stale ^ expected)),
        ("unset_variable_not_checked", report["unchecked"] == 1, report["unchecked"]),
        ("files_found", report["files"] == ["CLAUDE.md", "AGENTS.md"], report["files"]),
    ]
    empty = work / "empty"
    empty.mkdir()
    results.append(("no_instruction_file", S.check(empty)["files"] == [] and S.run(empty) == 0, None))
    results.append(("exit_one_when_stale", S.run(root) == 1, None))
    kept, S.LISTED_BUDGET = S.LISTED_BUDGET, 1
    try:
        cut = S.check(root)
    finally:
        S.LISTED_BUDGET = kept
    cut_functions = {item["name"] for item in cut["stale"] if item["kind"] == "function"}
    results.append(("search_budget_counts_not_checked", not cut_functions and cut["unchecked"] > report["unchecked"],
                    (sorted(cut_functions), cut["unchecked"])))
    (root / "src" / "gone.py").write_text("def vanished():\n    pass\n", encoding="utf-8")
    after = {(item["kind"], item["name"]) for item in S.check(root)["stale"]}
    results.append(("fixed_names_drop_out", ("path", "src/gone.py") not in after and ("function", "vanished()")
                    not in after, sorted(after)))
    rules = work / "code" / "repo" / "AGENTS.md"
    rules.write_text("# Repo rules\n\nSee `crates/only_in_repo.rs`.\n", encoding="utf-8", newline="\n")
    added = S.agents_files.answer(root, {"action": "add", "name": "repo", "source": str(rules),
                                       "trigger": "Open before changing the repository."})
    expanded = S.agents_files.answer(root, {"action": "expand", "name": "repo"})
    inside = S.check(root)
    results.append(("expanded_text_not_checked", added["ok"] and expanded["ok"] and not inside["expansions"] and not any(
        "only_in_repo" in item["name"] for item in inside["stale"]), (added, expanded, inside["expansions"])))
    rules.write_text("# Repo rules\n\nChanged.\n", encoding="utf-8", newline="\n")
    changed = S.check(root)["expansions"]
    results.append(("expanded_copy_stale_when_source_changes", len(changed) == 2 and all(
        item["name"] == "repo" and "changed since it was expanded" in item["why"] for item in changed), changed))
    results.append(("exit_one_when_copy_stale", S.run(root) == 1, None))
    rules.unlink()
    rules.mkdir()   # not a regular file; a FIFO, where one can be made, would block a read
    folder_source = S.check(root)["expansions"]
    results.append(("expanded_source_not_regular_reported", len(folder_source) == 2 and all(
        "is not a regular file" in item["why"] for item in folder_source), folder_source))
    if hasattr(os, "mkfifo"):
        rules.rmdir()
        os.mkfifo(rules)
        fifo_source = S.check(root)["expansions"]
        results.append(("expanded_source_fifo_not_read", len(fifo_source) == 2 and all(
            "is not a regular file" in item["why"] for item in fifo_source), fifo_source))
    # A repository inside a scanned folder keeps its own exclusions, and a linked source file is not read.
    programs = work / "nested" / "programs"
    (programs / "repo" / ".git").mkdir(parents=True)
    (programs / "repo" / ".gitignore").write_bytes(b"# caf\xe9, a Latin-1 comment\ngenerated/\n")   # not UTF-8
    (programs / "repo" / "generated").mkdir()
    (programs / "repo" / "generated" / "stale.py").write_text("def gen_only():\n    pass\n", encoding="utf-8")
    (programs / "repo" / "src").mkdir()
    (programs / "repo" / "src" / "real.py").write_text("def real_fn():\n    pass\n", encoding="utf-8")
    outside = work / "nested" / "outside.py"
    outside.write_text("def link_only():\n    pass\n", encoding="utf-8")
    linked = programs / "repo" / "src" / "linked.py"
    try:
        os.symlink(outside, linked)
        stub = None
    except OSError:   # Windows without the symbolic-link privilege: a stand-in file the check is told is a link
        linked.write_text("def link_only():\n    pass\n", encoding="utf-8")
        stub, real_islink = linked, os.path.islink
        os.path.islink = lambda path: os.path.normcase(str(path)) == os.path.normcase(str(stub)) or real_islink(path)
    try:
        nested_found, nested_complete = S.found_functions([programs], {"gen_only", "real_fn", "link_only"})
    finally:
        if stub is not None:
            os.path.islink = real_islink
    results.append(("child_repository_exclusions_and_links", nested_found == {"real_fn"} and nested_complete,
                    sorted(nested_found)))
    failed = [case for case in results if not case[1]]
    for name, passed, detail in results:
        print(("PASS     " if passed else "FAIL     ") + name + ("" if passed else f": {detail}"))
    print(f"SUMMARY  cases={len(results)} failed={len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
