#!/usr/bin/env python3
"""Tests for scripts/context_management/agents_files.py."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("context_management/agents_files.py")


def self_test(work: Path) -> int:
    if work.exists() and any(work.iterdir()):
        print(json.dumps({"ok": False, "error": "work_not_empty"}))
        return 1
    root = work / "project"
    repo = work / "repos" / "alpha"
    repo.mkdir(parents=True)
    (work / "repos" / "beta").mkdir()
    root.mkdir()
    router = ("# Project instructions\n\n## When Documentation and Code Disagree\n\nFollow the code.\n\n"
              "## Context Documents\n\n- [Brief](brief.md): Open before work.\n")
    for name in S.ROUTERS:
        (root / name).write_text(router, encoding="utf-8", newline="\n")
    (repo / "AGENTS.md").write_text(
        "# Alpha rules\n\nIntro.\n\n## Tests\n\n- Run the tests.\n\n```sh\n# not a heading\n## nor this\n```\n\n"
        "Setext title\n============\n\nText.\n\n###### Deep\n", encoding="utf-8", newline="\n")
    (work / "repos" / "beta" / "AGENTS.md").write_text("# Beta\n\nBeta rules.\n", encoding="utf-8", newline="\n")
    results = []

    def call(passes, case, **fields):
        reply = S.answer(root, fields)
        results.append({"case": case, "passed": reply["ok"] == passes, "detail": None if reply["ok"] == passes else reply})
        return reply

    skipped = []   # cases this machine cannot run, each with why

    def expect(case, passed, detail=None):
        results.append({"case": case, "passed": bool(passed), "detail": None if passed else detail})

    def text(name="CLAUDE.md"):
        return (root / name).read_text(encoding="utf-8")

    def sections_of(body):
        """The ## headings outside code blocks, as the validator reads them."""
        return re.findall(r"^## (.+)$", re.sub(r"^```.*?^```", "", body, flags=re.M | re.S), re.M)

    call(False, "bad_trigger", action="add", name="alpha", source="../repos/alpha/AGENTS.md", trigger="Read it")
    for separator in ("\r", "\u2028", "\x85"):
        call(False, "bad_trigger_separator", action="add", name="alpha", source="../repos/alpha/AGENTS.md",
             trigger=f"Open when alpha.{separator}## Repository Rules")
    expect("bad_trigger_left_routers_alone", text() == text("AGENTS.md") and "Repository Rules" not in text(), text())
    # A fenced example of the section's heading, and of the heading it follows, is not taken for either.
    plain = text()
    example = "## Example\n\n```md\n## When Documentation and Code Disagree\n\n## Repository Rules\n```\n\n"
    for name in S.ROUTERS:
        (root / name).write_text(example + plain, encoding="utf-8", newline="\n")
    call(True, "status_with_fenced_example", action="status")
    call(True, "add_with_fenced_example", action="add", name="fenced", source="../repos/beta/AGENTS.md",
         trigger="Open when fenced.")
    expect("fenced_example_left_alone", text().startswith(example) and text().count("\n## Repository Rules") == 2
           and text().index("- fenced rules") > text().index("## When Documentation and Code Disagree\n\n## Repository")
           and sections_of(text()) == ["Example", "When Documentation and Code Disagree", "Repository Rules",
                                       "Context Documents"], text())
    for name in S.ROUTERS:
        (root / name).write_text(plain, encoding="utf-8", newline="\n")
    call(False, "missing_source", action="add", name="alpha", source="../repos/none/AGENTS.md",
         trigger="Open before changing alpha.")
    call(True, "add", action="add", name="alpha", source="../repos/alpha/AGENTS.md",
         trigger="Open before reading or changing code in alpha; it holds alpha's agent rules.")
    sections = re.findall(r"^## (.+)$", text(), re.M)
    expect("section_after_precedence", sections == ["When Documentation and Code Disagree", "Repository Rules",
                                                     "Context Documents"], sections)
    expect("route_line", "- alpha rules (`../repos/alpha/AGENTS.md`): Open before reading" in text(), text())
    expect("routers_identical", text() == text("AGENTS.md"))
    call(False, "name_taken", action="add", name="alpha", source="../repos/beta/AGENTS.md", trigger="Open when x.")
    call(True, "add_second", action="add", name="beta", source="../repos/beta/AGENTS.md", trigger="Open when beta.")
    before = text()
    call(True, "expand", action="expand", name="alpha")
    expanded = text()
    sections = sections_of(expanded)
    expect("expand_keeps_sections", sections == ["When Documentation and Code Disagree", "Repository Rules",
                                                  "Context Documents"], sections)
    expect("headings_moved_down", "### Alpha rules" in expanded and "#### Tests" in expanded
           and "### Setext title" in expanded and "###### Deep" in expanded and "\n## Tests" not in expanded, expanded)
    expect("code_left_alone", "# not a heading\n## nor this\n```" in expanded, expanded)
    expect("copy_header", "### alpha rules\n\nCopied from `../repos/alpha/AGENTS.md`" in expanded, expanded)
    expect("blank_lines_around_block", "\n\n<!-- agents-file begin" in expanded
           and '<!-- agents-file end {"name": "alpha"} -->\n\n' in expanded, expanded)
    expect("both_routers_expanded", expanded == text("AGENTS.md"))
    status = call(True, "status", action="status")
    alpha = next(e for e in status["entries"] if e["name"] == "alpha")
    expect("status_fresh", alpha["state"] == "expanded" and not alpha["source_changed"] and not alpha["copy_edited"]
           and status["routers_agree"], status)
    second = call(True, "expand_second_warns", action="expand", name="beta")
    expect("warning_names_other", any("alpha is already expanded" in w for w in second.get("warnings", [])), second)
    call(True, "collapse_second", action="collapse", name="beta")
    for name in S.ROUTERS:
        path = root / name
        path.write_text(path.read_text(encoding="utf-8").replace("- Run the tests.", "- Run the tests twice."),
                        encoding="utf-8", newline="\n")
    call(False, "edited_copy_refused", action="collapse", name="alpha")
    call(False, "edited_refresh_refused", action="refresh", name="alpha")
    (repo / "AGENTS.md").write_text("# Alpha rules\n\nNew text.\n", encoding="utf-8", newline="\n")
    call(True, "refresh_discarding_edit", action="refresh", name="alpha", discard=True)
    expect("refresh_copies_new_text", "New text." in text() and "twice" not in text(), text())
    status = call(True, "status_after_refresh", action="status")
    expect("refresh_restamps", not next(e for e in status["entries"] if e["name"] == "alpha")["source_changed"], status)
    (repo / "AGENTS.md").write_text("# Alpha rules\n\nNewer text.\n", encoding="utf-8", newline="\n")
    status = call(True, "status_source_changed", action="status")
    expect("source_change_seen", next(e for e in status["entries"] if e["name"] == "alpha")["source_changed"], status)
    call(True, "collapse", action="collapse", name="alpha")
    expect("collapse_restores", text() == before and text("AGENTS.md") == before, text())
    call(False, "remove_expanded_refused_first", action="collapse", name="alpha")
    call(True, "remove", action="remove", name="beta")
    expect("remove_takes_line_out", "beta rules" not in text() and "alpha rules" in text(), text())
    (repo / "AGENTS.md").write_text(f"# Alpha\n\n{S.MARKER} begin {{}} -->\n", encoding="utf-8", newline="\n")
    call(False, "source_with_marker_refused", action="expand", name="alpha")
    call(False, "extra_field", action="status", name="alpha")
    lone = work / "lone"
    lone.mkdir()
    (lone / "CLAUDE.md").write_text("# Lone\n\n## Context Documents\n\n- x\n", encoding="utf-8", newline="\n")
    reply = S.answer(lone, {"action": "add", "name": "alpha", "source": str(work / "repos" / "beta" / "AGENTS.md"),
                          "trigger": "Open when beta."})
    lone_text = (lone / "CLAUDE.md").read_text(encoding="utf-8")
    expect("section_first_without_precedence", reply["ok"] and re.findall(r"^## (.+)$", lone_text, re.M)
           == ["Repository Rules", "Context Documents"], (reply, lone_text))
    # A replacement that fails after the first router was replaced puts that router back: the routers stay as they were.
    pair = work / "pair"
    pair.mkdir()
    for name in S.ROUTERS:
        (pair / name).write_text(router, encoding="utf-8", newline="\n")
    real_replace, count = os.replace, []

    def stop_after_first(source, target):
        if str(target).endswith(S.ROUTERS) and count and Path(source).read_bytes() != router.encode("utf-8"):
            raise OSError("interrupted")
        real_replace(source, target)
        if str(target).endswith(S.ROUTERS):
            count.append(target)
    os.replace = stop_after_first
    try:
        stopped = S.answer(pair, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                "trigger": "Open when alpha."})
    except OSError as error:
        stopped = {"ok": False, "error": str(error)}
    finally:
        os.replace = real_replace
    texts = [(pair / name).read_text(encoding="utf-8") for name in S.ROUTERS]
    expect("failed_replacement_puts_the_first_back", not stopped["ok"] and texts == [router] * len(S.ROUTERS)
           and not list(pair.glob(".agents-files.*.tmp")), stopped)
    added = S.answer(pair, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"), "trigger": "Open when alpha."})
    expect("add_after_a_failed_one_lands", added["ok"] and all("alpha rules" in (pair / name).read_text(encoding="utf-8")
                                                               for name in S.ROUTERS), added)
    # Links planted at the names staging once used are never written through: the files they reach keep their text.
    sibling = pair / "sibling.txt"
    sibling.write_text("keep me", encoding="utf-8")
    planted_names = [pair / "CLAUDE.md.agents-files.tmp"]
    try:
        for name in planted_names:
            os.link(sibling, name)
        can_hard_link = True
    except OSError as error:   # a volume without hard links: only this case is skipped
        can_hard_link = False
        skipped.append({"case": "staging_never_follows_a_planted_link", "why": f"no hard links here: {error}"})
    if can_hard_link:
        original = (pair / "CLAUDE.md").read_bytes()
        S.publish({pair / "CLAUDE.md": original.decode("utf-8") + "<!-- published -->\n"})
        published = (pair / "CLAUDE.md").read_text(encoding="utf-8")
        expect("staging_never_follows_a_planted_link", sibling.read_text(encoding="utf-8") == "keep me"
               and published.endswith("<!-- published -->\n") and not os.path.samefile(pair / "CLAUDE.md", sibling),
               published[-60:])
        (pair / "CLAUDE.md").write_bytes(original)
    for name in planted_names + [sibling]:
        name.unlink(missing_ok=True)
    # Routers whose route lines differ for one entry are refused, not overwritten with one router's line.
    other = (pair / "AGENTS.md").read_text(encoding="utf-8").replace("Open when alpha.", "Open before alpha work.")
    (pair / "AGENTS.md").write_text(other, encoding="utf-8", newline="\n")
    differ = S.answer(pair, {"action": "expand", "name": "alpha"})
    expect("different_route_lines_refused", differ.get("error") == "routers_differ"
           and "Open before alpha work." in (pair / "AGENTS.md").read_text(encoding="utf-8"), differ)
    # A router that links to the other stays a link, and the shared file is written once.
    linked = work / "linked"
    linked.mkdir()
    (linked / "AGENTS.md").write_text(router, encoding="utf-8", newline="\n")
    try:
        os.symlink(linked / "AGENTS.md", linked / "CLAUDE.md")
        can_link = True
    except OSError:
        can_link = False   # Windows without the symbolic-link privilege
    if can_link:
        added = S.answer(linked, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                "trigger": "Open when alpha."})
        expect("linked_router_stays_linked", added["ok"] and (linked / "CLAUDE.md").is_symlink()
               and (linked / "AGENTS.md").read_text(encoding="utf-8").count("- alpha rules") == 1, added)
    # Nothing but this project's routers is written: a target that is not a router is refused before any write.
    outside_file = work / "outside_router.md"
    outside_file.write_text("keep me", encoding="utf-8")
    before_pair = (pair / "CLAUDE.md").read_bytes()
    try:
        S.publish({pair / "CLAUDE.md": "replaced", outside_file: "replaced"})
        escaped = "written"
    except S.Refusal as refusal:
        escaped = refusal.error
    expect("non_router_target_refused", escaped == "router_link" and outside_file.read_text(encoding="utf-8") == "keep me"
           and (pair / "CLAUDE.md").read_bytes() == before_pair, escaped)
    # A router that is a link to a file that is missing is refused, never left out: the other router is not written.
    dangling = work / "dangling"
    dangling.mkdir()
    (dangling / "AGENTS.md").write_text(router, encoding="utf-8", newline="\n")
    real_is_symlink = Path.is_symlink
    Path.is_symlink = lambda self: self.name == "CLAUDE.md" or real_is_symlink(self)   # a stand-in link to nothing
    try:
        broken = S.answer(dangling, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                   "trigger": "Open when alpha."})
    finally:
        Path.is_symlink = real_is_symlink
    expect("dangling_router_link_refused", broken.get("error") == "router_link"
           and (dangling / "AGENTS.md").read_text(encoding="utf-8") == router, broken)
    if can_link:
        os.symlink(dangling / "missing.md", dangling / "CLAUDE.md")
        broken = S.answer(dangling, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                   "trigger": "Open when alpha."})
        expect("real_dangling_router_link_refused", broken.get("error") == "router_link"
               and (dangling / "AGENTS.md").read_text(encoding="utf-8") == router, broken)
    else:
        skipped.append({"case": "real_dangling_router_link_refused", "why": "no symbolic links here"})
    if can_link:
        # A router that links outside the project is refused, and the file it links to keeps its text.
        escaping = work / "escaping"
        escaping.mkdir()
        (escaping / "AGENTS.md").write_text(router, encoding="utf-8", newline="\n")
        os.symlink(outside_file, escaping / "CLAUDE.md")
        linked_out = S.answer(escaping, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                       "trigger": "Open when alpha."})
        expect("router_linking_outside_refused", linked_out.get("error") == "router_link"
               and outside_file.read_text(encoding="utf-8") == "keep me", linked_out)
    else:
        skipped.append({"case": "router_linking_outside_refused", "why": "no symbolic links here"})
    # Two adds at once both land: each call holds the lock from its read to its write.
    import threading
    both = work / "both"
    both.mkdir()
    for name in S.ROUTERS:
        (both / name).write_text(router, encoding="utf-8", newline="\n")
    replies = []
    threads = [threading.Thread(target=lambda n=n, src=src: replies.append(S.answer(both, {
        "action": "add", "name": n, "source": str(src), "trigger": f"Open when {n}."})))
        for n, src in (("alpha", repo / "AGENTS.md"), ("beta", work / "repos" / "beta" / "AGENTS.md"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    final = (both / "CLAUDE.md").read_text(encoding="utf-8")
    expect("concurrent_adds_both_land", all(r["ok"] for r in replies) and len(replies) == 2
           and "- alpha rules" in final and "- beta rules" in final
           and final == (both / "AGENTS.md").read_text(encoding="utf-8"), replies)
    # A fenced route example in the section is text: status lists no entry for it, and remove leaves it.
    shown = work / "fenced_rules"
    shown.mkdir()
    rules = (router + "\n## Repository Rules\n\n- alpha rules (`../repos/alpha/AGENTS.md`): Open when alpha.\n\n"
             "```md\n- example rules (`../repos/example/AGENTS.md`): Open when example.\n```\n")
    for name in S.ROUTERS:
        (shown / name).write_text(rules, encoding="utf-8", newline="\n")
    listed = S.answer(shown, {"action": "status"})
    removed = S.answer(shown, {"action": "remove", "name": "example"})
    expect("fenced_route_example_is_text", listed.get("ok") and [e["name"] for e in listed["entries"]] == ["alpha"]
           and not removed.get("ok") and all((shown / name).read_text(encoding="utf-8") == rules for name in S.ROUTERS),
           [listed, removed])
    # A router that ends inside a code block never closed gets no section there: refused, both routers unchanged.
    unclosed = work / "unclosed"
    unclosed.mkdir()
    open_block = router.replace("\n\n## Context Documents", "\n\n```md\nan example never closed\n\n## Context Documents")
    for name in S.ROUTERS:
        (unclosed / name).write_text(open_block, encoding="utf-8", newline="\n")
    refused = S.answer(unclosed, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                "trigger": "Open when alpha."})
    expect("no_section_in_an_open_code_block", refused.get("error") == "open_code_block"
           and all((unclosed / name).read_text(encoding="utf-8") == open_block for name in S.ROUTERS), refused)
    # A section that already ends inside a code block never closed takes no new entry either.
    open_section = router + "\n## Repository Rules\n\n- alpha rules (`../repos/alpha/AGENTS.md`): Open when alpha.\n\n```md\nnever closed\n"
    for name in S.ROUTERS:
        (unclosed / name).write_text(open_section, encoding="utf-8", newline="\n")
    refused = S.answer(unclosed, {"action": "add", "name": "beta", "source": str(work / "repos" / "beta" / "AGENTS.md"),
                                "trigger": "Open when beta."})
    expect("no_entry_in_an_open_code_block_of_the_section", refused.get("error") == "open_code_block"
           and all((unclosed / name).read_text(encoding="utf-8") == open_section for name in S.ROUTERS), refused)
    # A replacement that fails leaves no staged copy, and the routers as they were.
    stuck = work / "stuck"
    stuck.mkdir()
    for name in S.ROUTERS:
        (stuck / name).write_text(router, encoding="utf-8", newline="\n")
    real_replace = os.replace

    def deny_routers(source, target):
        if Path(target).name in S.ROUTERS:
            raise PermissionError(13, "the router is open in another program")
        return real_replace(source, target)
    os.replace = deny_routers
    try:
        try:
            denied = S.answer(stuck, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                    "trigger": "Open when alpha."})
        except OSError as error:
            denied = {"ok": False, "raised": str(error)}
    finally:
        os.replace = real_replace
    leftovers = sorted(path.name for path in stuck.glob(".agents-files.*.tmp"))
    finished = S.answer(stuck, {"action": "status"})
    expect("failed_replacement_leaves_no_staged_copy", not denied.get("ok") and leftovers == []
           and finished.get("routers_agree") and "alpha rules" not in (stuck / "CLAUDE.md").read_text(encoding="utf-8"),
           [denied, leftovers, finished])
    # A GEMINI.md that imports AGENTS.md is left alone: the import brings it the entry.
    beta = str(work / "repos" / "beta" / "AGENTS.md")
    shared = work / "shared"
    shared.mkdir()
    for name in S.ROUTERS:
        (shared / name).write_text(router, encoding="utf-8", newline="\n")
    importing = "# Gemini\n\n@./AGENTS.md\n\n## Resume State\n\n- x\n"
    (shared / "GEMINI.md").write_text(importing, encoding="utf-8", newline="\n")
    added = S.answer(shared, {"action": "add", "name": "beta", "source": beta, "trigger": "Open when beta."})
    named = S.answer(shared, {"action": "remove", "name": "beta", "routers": ["GEMINI.md"]})
    expect("importing_router_left_alone", added.get("routers") == ["CLAUDE.md", "AGENTS.md"]
           and (shared / "GEMINI.md").read_text(encoding="utf-8") == importing and named.get("error") == "router_imports",
           [added, named])
    # An indented import, or one inside a line, is an import too; one shown as code is not.
    found = {}
    for case, line in (("indented", "  @./AGENTS.md"), ("inline", "Read @AGENTS.md first."), ("fenced", "```\n@./AGENTS.md\n```"),
                       ("code", "Write `@./AGENTS.md` there.")):
        (shared / "GEMINI.md").write_text(f"# Gemini\n\n{line}\n", encoding="utf-8", newline="\n")
        found[case] = S.imported_router(shared)
    expect("import_forms", found == {"indented": "AGENTS.md", "inline": "AGENTS.md", "fenced": None, "code": None}, found)
    # A file that itself imports a router cannot be copied into one: the line would take in this project's router.
    (work / "repos" / "beta" / "GEMINI.md").write_text("# Beta\n\n@./AGENTS.md\n", encoding="utf-8", newline="\n")
    routed = S.answer(shared, {"action": "add", "name": "gem", "source": str(work / "repos" / "beta" / "GEMINI.md"),
                             "trigger": "Open when beta."})
    refused = S.answer(shared, {"action": "expand", "name": "gem"})
    expect("importing_source_refused", routed.get("ok") and refused.get("error") == "source_imports_router"
           and "agents-file begin" not in (shared / "CLAUDE.md").read_text(encoding="utf-8"), [routed, refused])
    # With a context of its own, one agent's router can hold an entry the others do not have.
    own = work / "own"
    own.mkdir()
    for name in S.ROUTERS:
        (own / name).write_text(router, encoding="utf-8", newline="\n")
    only = {"name": "beta", "routers": ["GEMINI.md"]}
    steps = [S.answer(own, {"action": "add", "source": beta, "trigger": "Open when beta.", **only}),
             S.answer(own, {"action": "expand", **only})]
    listed = S.answer(own, {"action": "status"})
    everywhere = S.answer(own, {"action": "collapse", "name": "beta"})
    kept = all((own / name).read_text(encoding="utf-8") == router for name in ("CLAUDE.md", "AGENTS.md"))
    steps += [S.answer(own, {"action": "collapse", **only}), S.answer(own, {"action": "remove", **only})]
    expect("entry_of_one_router", all(step.get("routers") == ["GEMINI.md"] for step in steps) and kept
           and [(e["name"], e["state"], e["routers"]) for e in listed["entries"]] == [("beta", "expanded", ["GEMINI.md"])]
           and listed["routers_agree"] is False and everywhere.get("error") == "unknown_name", [steps, listed, everywhere])
    for bad in ([], ["OTHER.md"], "GEMINI.md"):
        wrong = S.answer(own, {"action": "status", "routers": bad})
        expect("bad_routers", wrong.get("error") == "bad_routers", wrong)
    failed = [r for r in results if not r["passed"]]
    print(json.dumps({"ok": not failed, "cases": len(results), "failed": failed, "skipped": skipped}, indent=1,
                     ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
