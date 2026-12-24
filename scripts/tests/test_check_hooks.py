#!/usr/bin/env python3
"""Tests for scripts/context_management/check_hooks.py."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("context_management/check_hooks.py")


def run_self_test(work: Path) -> int:
    """Install both hook files in a sample project under work and check each plan, the bytes written and the refusals."""
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="check-hooks-", dir=work))
    results = []

    def expect(name, ok, detail):
        results.append((name, bool(ok), detail))

    def quiet(_line):
        pass

    try:
        sessions = [("one", "codex-tui 1", 3, "1"), ("two", "codex_vscode 2", 1, "2")]
        runs = [{"session": "one", "event": event} for event in S.EVERY_TURN]
        runs.append({"session": "two", "event": "SessionStart", "result": "error"})
        latest = S.selected_sessions(sessions, S.CLIENT_NAMES)
        states = list(S.client_evidence(latest, S.CLIENT_NAMES, runs))
        expect("separate_clients", [r[0] for r in states] == ["PASS", "WARN"] and "Stop" in states[1][2], str(states))
        expect("missing_client", list(S.client_evidence({}, ["codex-cli"], runs))[0][0] == "WARN", "no live evidence")
        latest = S.selected_sessions(sessions + [("three", "codex-tui 1", 0, "3")], ["codex-cli"])
        expect("newest_session", list(S.client_evidence(latest, ["codex-cli"], runs))[0][0] == "WARN",
               "old activity cannot mask a silent session")
        latest = S.selected_sessions(sessions + [("exec", "codex_exec 0.177.4", 3, "3")], S.CLIENT_NAMES)
        expect("cli_exec", latest == {"codex-cli": "exec", "codex-vscode": "two"}, str(latest))
        expect("claude_only", not list(S.selected_rows(states, ["claude"])), "no Codex requirement")
        only = S.check(temporary / "project with spaces", ("claude",))
        expect("claude_without_codex", not any("codex" in name or name.endswith(" path") for _, name, _, _ in only),
               "no Codex configuration or command path restrictions for Claude alone")
        root = temporary / "project"
        (root / "context" / "scripts").mkdir(parents=True)
        claude_file, codex_file = root / S.HOOK_FILES["claude"], root / S.HOOK_FILES["codex"]
        wanted = {harness: S.expected(harness, root) for harness in S.HOOK_FILES}
        written = {harness: S.file_bytes(value) for harness, value in wanted.items()}

        def parts(harness):
            start = wanted[harness]["hooks"]["SessionStart"][0]["hooks"]
            texts = [" ".join(h.get("args", [])) if "args" in h else h["command"] for h in start]
            return [text.rsplit("--part ", 1)[1] for text in texts if "--part " in text]
        order = ["state", "state2", "checkpoint", "rules", "rules2"]
        expect("expected_session_start_parts", parts("claude") == order and parts("codex") == order,
               f"both harnesses send the parts {order} at session start (claude {parts('claude')}, codex "
               f"{parts('codex')})")
        expect("expected_claude_matcher_every_tool", wanted["claude"]["hooks"]["PreToolUse"][0]["matcher"] == "*",
               "Claude Code's PreToolUse hook sees every tool, so the held call and the reminder count cover MCP tools")

        status = S.install("claude", root, False, False, quiet)
        expect("install_dry_run", status == 0 and not claude_file.exists(), "without --apply nothing is written")
        statuses = [S.install(harness, root, False, True, quiet) for harness in S.HOOK_FILES]
        expect("install_create",
               statuses == [0, 0] and claude_file.read_bytes() == written["claude"]
               and codex_file.read_bytes() == written["codex"] and S.load_json(claude_file)[1] is None
               and not S.differences(S.load_json(codex_file)[0], wanted["codex"], "hooks.json"),
               "both files are written as --print-expected prints them, and the check reads them back")
        before = {path: path.read_bytes() for path in (claude_file, codex_file)}
        plans = [S.install_plan(harness, root, False)[0] for harness in S.HOOK_FILES]
        again = [S.install(harness, root, False, True, quiet) for harness in S.HOOK_FILES]
        expect("install_keep", plans == ["KEEP", "KEEP"] and again == [0, 0]
               and all(path.read_bytes() == data for path, data in before.items()),
               f"a second run keeps both files byte for byte (plans {plans})")

        other = {"permissions": {"allow": ["Read"]}, "env": {"EXAMPLE": "1"}}
        claude_file.write_bytes(S.file_bytes(other))
        status = S.install("claude", root, False, True, quiet)
        expect("install_merge", status == 0 and json.loads(claude_file.read_text(encoding="utf-8"))
               == {**other, "hooks": wanted["claude"]["hooks"]},
               "hooks are added to an existing Claude settings file, and its other settings stay")

        changed = {**other, "hooks": {"Stop": []}}
        claude_file.write_bytes(S.file_bytes(changed))
        refused = S.install("claude", root, False, True, quiet), claude_file.read_bytes() == S.file_bytes(changed)
        replaced = S.install("claude", root, True, True, quiet)
        expect("install_replace", refused == (1, True) and replaced == 0
               and json.loads(claude_file.read_text(encoding="utf-8")) == {**other, "hooks": wanted["claude"]["hooks"]},
               f"different hooks are refused and left alone, then --replace replaces only the hooks object "
               f"(refused {refused}, replaced {replaced})")

        # What Windows PowerShell 5.1 writes for `--print-expected claude > file`: UTF-16 with a byte order mark and
        # CRLF, or UTF-8 with one when a profile sets Out-File's encoding.
        text = json.dumps(wanted["claude"], indent=2).replace("\n", "\r\n") + "\r\n"
        for name, raw in (("utf16", b"\xff\xfe" + text.encode("utf-16-le")), ("utf8_bom", b"\xef\xbb\xbf" + text.encode("utf-8"))):
            claude_file.write_bytes(raw)
            broken = S.load_json(claude_file)[1] is not None
            plan = S.install_plan("claude", root, False)[0]
            status = S.install("claude", root, False, True, quiet)
            expect(f"install_repair_{name}", broken and plan == "REPAIR" and status == 0
                   and claude_file.read_bytes() == written["claude"],
                   f"a file the check cannot read ({name}) is rewritten clean (plan {plan}, exit {status})")

        claude_file.write_bytes(b"{not json")
        status = S.install("claude", root, True, True, quiet)
        expect("install_claude_unreadable", status == 1 and claude_file.read_bytes() == b"{not json",
               "a Claude settings file that is not valid JSON is refused, even with --replace, and left alone")

        codex_file.write_bytes(S.file_bytes({"hooks": {}}))
        refused = S.install("codex", root, False, True, quiet)
        replaced = S.install("codex", root, True, True, quiet)
        expect("install_codex_replace", refused == 1 and replaced == 0 and codex_file.read_bytes() == written["codex"],
               f"a different Codex file is refused, then replaced with --replace (exits {refused} and {replaced})")
        # The Git blocks: on in the expected files, reported missing without the guard, and off only by the flag.
        claude_file.write_bytes(S.file_bytes(other))   # the file that is not valid JSON, above, is always refused
        S.install("claude", root, True, True, quiet)
        rows = lambda: {name: (status, detail) for status, name, detail, _ in S.check(root)}
        missing = rows()
        scripts = root / "context" / "scripts"
        for name in S.GIT_PARTS:
            shutil.copyfile(Path(S.__file__).resolve().with_name(name), scripts / name)
        on = rows()
        refused = [S.install(harness, root, False, True, quiet, git_changes=True) for harness in S.HOOK_FILES]
        turned = [S.install(harness, root, True, True, quiet, git_changes=True) for harness in S.HOOK_FILES]
        off = rows()
        texts = [path.read_text(encoding="utf-8") for path in (claude_file, codex_file)]
        back = [S.install(harness, root, True, True, quiet) for harness in S.HOOK_FILES]
        names = [f"{harness} git blocks" for harness in S.HOOK_FILES]
        expect("git_blocks", all(missing[n][0] == "FAIL" and on[n] == ("PASS", "on: Git and gh commands that change "
               "something are refused") and off[n][1].startswith("OFF") for n in names) and refused == [1, 1]
               and turned == back == [0, 0] and texts[0].count(S.GIT_FLAG) == 1 and texts[1].count(S.GIT_FLAG) == 2
               and off["claude hooks match"][0] == off["codex hooks match"][0] == "PASS"
               and codex_file.read_bytes() == written["codex"],
               f"the check says whether Git changes are refused, and only --allow-git-changes turns that off ({missing[names[0]]}, "
               f"{off[names[1]]}, refused {refused})")
        # What a hook file does is read from its PreToolUse handlers' own words, not from text anywhere in the file.
        states = {}
        for harness in S.HOOK_FILES:
            for name, flag in (("on", False), ("off", True)):
                for case, base in (("", root), (" in a folder named like the flag", temporary / f"a {S.GIT_FLAG} b")):
                    states[harness, name + case] = S.git_hook(harness, S.expected(harness, base, None, flag))
            hooks = wanted[harness]["hooks"]
            states[harness, "none: Stop only"] = S.git_hook(harness, {"hooks": {"Stop": hooks["PreToolUse"]}})
            states[harness, "none: edits only"] = S.git_hook(harness, {"hooks": {"PreToolUse": hooks["PostToolUse"]}})
            states[harness, "none: broken"] = S.git_hook(harness, {"hooks": {"PreToolUse": [{"matcher": "(", "hooks": 1}, 2]}})
        states["claude", "none: one shell tool"] = S.git_hook("claude", {"hooks": {"PreToolUse": [
            {**wanted["claude"]["hooks"]["PreToolUse"][0], "matcher": "Bash"}]}})
        for harness in S.HOOK_FILES:
            for option in ("--harness", "--project-root"):   # context_hooks.py stops without either one
                hooks = json.dumps(wanted[harness]["hooks"]["PreToolUse"])
                states[harness, f"none: no {option}"] = S.git_hook(harness, {"hooks": {"PreToolUse": json.loads(
                    hooks.replace(option, "--part"))}})
            other = json.dumps(wanted[harness]).replace(f"--harness {harness}", "--harness x").replace(
                f'"--harness", "{harness}"', '"--harness", "x"')
            states[harness, "none: another harness"] = S.git_hook(harness, json.loads(other))
        states["claude", "none: disabled"] = S.git_hook("claude", {**wanted["claude"], "disableAllHooks": True})
        wrong = {key: state for key, state in states.items() if state != re.split(r"\W", key[1])[0]}
        # Codex runs its command as plain text, so a project folder with a space is refused before this check.
        expect("git_hook_states", set(wrong) <= {("codex", "on in a folder named like the flag")}, f"wrong: {wrong}")
        guard, kept = scripts / "git_guard.py", (scripts / "git_guard.py").read_bytes()
        problems = []
        for raw in (b"", b"def refusal(:", None):
            guard.unlink() if raw is None else guard.write_bytes(raw)
            problems.append(S.git_scripts_problem(scripts))
            S.install("claude", root, True, True, quiet, git_changes=raw is None)   # also with the blocks off
            problems.append(rows()["claude git blocks"][0])
        guard.write_bytes(kept)
        S.install("claude", root, True, True, quiet)
        expect("git_scripts", all(problems) and problems[1::2] == ["FAIL"] * 3 and S.git_scripts_problem(scripts) is None,
               f"an empty, broken or missing git_guard.py fails, with the blocks on or off ({problems[::2]})")
        expect("install_no_leftovers", not list(root.rglob("*.writing")), "no partly written file is left behind")
        # A failed step is warned about whether the call ran or a guard denied it.
        (root / "work" / "hooks").mkdir(parents=True, exist_ok=True)
        # Stamped after the install, as check() compares it with the hook file's own time, which is finer than a
        # millisecond: a run in the install's millisecond would otherwise count as before it.
        after = datetime.fromtimestamp(claude_file.stat().st_mtime + 1).astimezone().isoformat(timespec="milliseconds")
        (root / "work" / "hooks" / "runs.log").write_text("".join(json.dumps(
            {"at": after, "harness": "claude", "event": "PreToolUse", "result": result}) + "\n" for result in (
            "sent, let through after delivery: OSError", "deny, step failed: gate: ZeroDivisionError")), encoding="utf-8")
        steps = [r for r in S.check(root) if r[1] == "claude hook steps failed"]
        expect("failed_steps_counted_for_denied_calls", steps and steps[0][2].startswith("2 since install; last: gate: "
               "ZeroDivisionError"), f"a failed step is counted whether the call ran or was denied ({steps})")

        from unittest.mock import patch
        after = datetime.fromtimestamp(codex_file.stat().st_mtime + 1).astimezone().isoformat()
        (root / "work" / "hooks" / "runs.log").write_text("".join(
            json.dumps(dict(r, harness="codex", at=after)) + "\n" for r in runs), encoding="utf-8")
        with patch.dict(S.check.__globals__, codex_clients=lambda *_: sessions):
            cli = S.check(root, ["codex-cli"])
            both = S.check(root, list(S.CLIENT_NAMES))
        expect("scoped_errors", not any(r[1] == "codex hook errors" for r in cli)
               and any(r[1] == "codex hook errors" for r in both)
               and any(r[:2] == ("WARN", "codex-vscode session") for r in both),
               "an incomplete or failing extension does not veto a complete CLI session")

        config = temporary / "pyvenv.cfg"
        config.touch()
        reset = max(claude_file.stat().st_mtime, codex_file.stat().st_mtime) + 5
        os.utime(config, (reset, reset))
        def write_turns(stamp):
            (root / "work" / "hooks" / "runs.log").write_text("".join(json.dumps(
                {"at": datetime.fromtimestamp(stamp).astimezone().isoformat(), "harness": harness, "event": event,
                 "session": "one", "result": "ok"}) + "\n" for harness in S.HOOK_FILES for event in S.EVERY_TURN),
                encoding="utf-8")
        with patch.object(sys, "prefix", str(temporary)), patch.dict(S.check.__globals__, codex_clients=lambda *_: sessions):
            for offset, passed in ((-1, False), (1, True)):
                write_turns(reset + offset)
                observed = {row[1]: row[0] for row in S.check(root, ["claude", "codex-cli"])}
                for key in ("claude hooks fired", "codex-cli session"):
                    expect(f"venv_window_{offset}_{key}", key in observed and (observed[key] == "PASS") == passed,
                           "only events after venv recreation can certify readiness")

        report_path = temporary / "report.txt"
        with contextlib.redirect_stdout(io.StringIO()):
            first = S.run_with_report(report_path, lambda: (print("PASS  sample  one"), 1)[1])
            again = S.run_with_report(report_path, lambda: 0)
        saved = report_path.read_bytes()
        expect("report_file", first == 1 and again == 2 and saved.startswith(b"command: ")
               and b"\nexit: 1\n\nPASS  sample  one\n" in saved and b"\r" not in saved,
               f"--report saves the output after the command line, interpreter and exit status, with LF, and refuses an "
               f"existing file (exit {first}, then {again})")
    finally:
        if os.path.commonpath((os.path.normcase(work), os.path.normcase(temporary))) == os.path.normcase(work):
            shutil.rmtree(temporary, ignore_errors=True)
    for name, ok, detail in results:
        print(f"{'PASSED' if ok else 'FAILED':<8} {name}: {detail}")
    failed = sum(not ok for _, ok, _ in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed} skipped=0 not-run=0")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
