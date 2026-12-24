#!/usr/bin/env python3
"""Tests for scripts/install/setup.py."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tarfile
import urllib.error
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("install/setup.py")


class FakeNet(S.Net):
    def __init__(self, files: dict[str, bytes], down: tuple[str, ...] = ()) -> None:
        self.files = files
        self.down = down
        self.asked: list[str] = []

    def reachable(self, url: str) -> str | None:
        return "no route to host" if url in self.down else None

    def fetch(self, url: str) -> bytes:
        self.asked.append(url)
        if url not in self.files:
            raise S.StepFailed(f"no fake for {url}")
        return self.files[url]

    def download(self, url: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.fetch(url))


class FakeRunner(S.Runner):
    """Records each command; installers make the files a real one would, and the skill's scripts really run."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.commands: list[list[str]] = []

    def run(self, command: list[str], env: dict[str, str] | None = None, console: bool = False,
            cwd: Path | None = None) -> subprocess.CompletedProcess:
        self.commands.append(command)
        if len(command) > 1 and command[1] == "install" and "claude" in Path(command[0]).name:
            (self.home / ".local" / "bin").mkdir(parents=True, exist_ok=True)
            (self.home / ".local" / "bin" / "claude").write_text("#!/bin/sh\n", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "installed", "")
        if "--install-extension" in command or command[0] in ("sudo", "apt-get"):
            return subprocess.CompletedProcess(command, 0, "ok", "")
        if command[1:] == ["-c", S.PYTHON_PROBE] and Path(command[0]).is_file():
            # A fixture interpreter is a text file naming the version it stands for.
            fixture = re.fullmatch(r"fixture python (\d+ \d+)\s*", Path(command[0]).read_text(errors="replace"))
            if fixture:
                return subprocess.CompletedProcess(command, 0, fixture.group(1) + "\n", "")
        return super().run(command, env=env, console=False, cwd=cwd)


def tar_bytes(files: dict[str, bytes]) -> bytes:
    import io
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            bundle.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def self_test(work: Path) -> int:
    if work.exists() and any(work.iterdir()):
        print(f"--work must be a new or empty folder: {work}", file=sys.stderr)
        return 2
    work.mkdir(parents=True, exist_ok=True)
    results: list[tuple[str, bool, str]] = []
    skipped: list[str] = []

    def expect(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, bool(ok), detail))
        print(f"{'PASS' if ok else 'FAILED'}   {name}" + (f": {detail}" if detail and not ok else ""))

    def skip(names: tuple[str, ...], reason: str) -> None:
        for name in names:
            skipped.append(name)
            print(f"SKIPPED   {name}: {reason}")

    def machine(name: str, **extra: Any) -> S.Machine:
        home = work / name / "home"
        home.mkdir(parents=True, exist_ok=True)
        # ProgramFiles is set so a made-up Windows machine never finds the tools installed on the machine running this.
        env = {"PATH": str(work / name / "empty-bin"), "HOME": str(home),
               "ProgramFiles": str(work / name / "Program Files")}
        env.update(extra.pop("env", {}))
        return S.Machine(extra.pop("system", "linux"), home, env, **extra)

    def stop_message(call: Callable[[], Any]) -> str:
        try:
            call()
        except S.SetupStop as exc:
            return str(exc)
        return ""

    # Answers: forms, refusals and missing answers.
    sample = machine("maintenance", system="windows",
                     env={"DEVTOOLS": str(work / "inventory"), "DEVROOT": str(work / "dev")})
    cache = sample.home / "AppData" / "Local" / "pip" / "cache"
    cache.mkdir(parents=True)
    (cache / "item").write_bytes(b"test")
    report = S.maintenance(sample)
    expect("optional_inventory", "optional_on_path" not in report and "adb" in S.maintenance(sample, True)["optional_on_path"])
    expect("single_extension", S.selected_extensions(S.Session(sample, {"vscode_extensions": "claude"}))
           == ["anthropic.claude-code"] and not S.selected_extensions(S.Session(sample, {"vscode_extensions": "n"})))
    solo = S.Session(sample, {"project": "y", "hooks": "codex", "codex_clients": "cli"})
    expect("selected_clients", S.hook_clients(solo) == ["codex-cli"] and S.closing(solo, 0).endswith("--clients codex-cli")
           and "Claude Code:" not in S.closing(solo, 0) and "VS Code:" not in S.closing(solo, 0))
    cli_root = work / "cli" / "Startup"
    cli_research = work / "cli" / "research-store"   # setup makes RESEARCH before the project, which needs it to exist
    cli_research.mkdir(parents=True, exist_ok=True)
    cli = S.Session(machine("cli", system="windows" if os.name == "nt" else "linux", env={"RESEARCH": str(cli_research)}), {
        "project": "y", "project_mode": "codex-cli", "project_folder": str(cli_root), "name_prefix": "Start", "hooks": "y",
        "project_skills": "none", "purpose": "Record the environment.", "boundaries": "This folder.",
        "publication": "Local only.", "objective_codex": "Check the interpreter.", "project_venv": str(sys.prefix)})
    cli.paths["project"] = cli_root
    expect("cli_questions", all(not S.QUESTIONS_BY_ID[key].applies(cli)
                                for key in ("workspace_file", "objective_claude", "gemini", "objective_gemini",
                                            "agent_context", "codex_clients")))
    expect("cli_opener", "Open Codex CLI" in S.closing(cli, 0) and "vscode" not in S.closing(cli, 0).lower())
    S.check_initializer(S.SKILL_ROOT / "scripts/initialize-project.py", True)
    cli_data = S.project_manifest(cli)
    expect("cli_hooks", cli_data["context"]["hook_clients"] == ["codex-cli"])
    cli.answers["hooks"] = "n"
    expect("cli_no_hooks", S.project_manifest(cli)["context"]["hook_clients"] == [])
    if sys.prefix == sys.base_prefix:
        cli_data["workspace"]["python_venv"] = None
    cli_manifest = work / "cli" / "setup-manifest.json"
    cli_manifest.write_text(json.dumps(cli_data), encoding="utf-8")
    cli_env = {**os.environ, "CODEX_HOME": str(cli.m.home / ".codex")}
    for name in S.VARIABLES:
        directory = work / "cli" / name
        directory.mkdir()
        cli_env[name] = str(directory)
    missing = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B",
                              str(S.SKILL_ROOT / "scripts/validate-project-setup.py"), "--project-root",
                              str(cli_root), "--clients", "codex-cli"], env={**cli_env, "DEVTOOLS": ""},
                             capture_output=True, text=True, encoding="utf-8")
    expect("cli_incomplete", missing.returncode == 1 and "INCOMPLETE" in missing.stdout
           and "missing --manifest" in missing.stdout and "DEVTOOLS is missing" in missing.stdout, missing.stdout)
    args = S.initialize_command(cli, cli_manifest, False)
    def cli_run(*extra):
        return subprocess.run([*args, *extra], env=cli_env, capture_output=True, text=True, encoding="utf-8")
    applied = cli_run("--apply")
    expect("cli_apply", applied.returncode == 0, (applied.stdout + applied.stderr)[-2800:])
    expect("cli_files", all((cli_root / name).is_file() for name in (
        ".codex/config.toml", "AGENTS.md", "context/CHECKPOINT_CODEX.md", "context/scripts/tasks.py"))
        and not any((cli_root / name).exists() for name in (
            "CLAUDE.md", ".claude", "work/temp", "context/CHECKPOINT_CLAUDE.md", "_workspace", "GEMINI.md",
            "context/CHECKPOINT_GEMINI.md"))
        and not list(cli_root.glob("*.cmd")))
    router = cli_root / "AGENTS.md"
    expect("cli_router", router.is_file() and "Codex updates Current Objectives and Resume State."
           in router.read_text(encoding="utf-8"))
    repeated = cli_run()
    expect("cli_repeat", repeated.returncode == 0 and "PLAN create=0 update=0 mkdir=0 link=0 conflicts=0"
           in repeated.stdout, (repeated.stdout + repeated.stderr)[-500:])
    # The initializer returned an empty plan, but the only manifest so far is outside the project.
    cli.answers["hooks"] = "y"
    recovery = S.project_change(cli, repeated.stdout)
    expect("cli_manifest_plan", recovery is not None and not list(cli_root.glob("work/*_context_setup/setup-manifest.json")))
    if recovery and repeated.returncode == 0:
        recovery.act()
        saved = cli.paths["manifest"]
        expect("cli_manifest_restored", json.loads(saved.read_text(encoding="utf-8")) == S.project_manifest(cli)
               and str(saved) in S.closing(cli, 0) and S.project_change(cli, repeated.stdout) is None)
        saved.write_text("{}", encoding="utf-8")
        replacement = S.project_change(cli, repeated.stdout)
        if replacement:
            replacement.act()
        expect("cli_preserve_history", saved.read_text(encoding="utf-8") == "{}"
               and cli.paths["manifest"] != saved and S.project_change(cli, repeated.stdout) is None)
    sample_root = work / "existing-settings"
    settings = sample_root / ".claude" / "settings.local.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"permissions": {}}', encoding="utf-8")
    inspect = S.Session(sample)
    from unittest.mock import patch
    expect("permissions_only", S.hook_change_needed(inspect, sample_root, "claude")
           and settings.read_text(encoding="utf-8") == '{"permissions": {}}')
    checker = S.skill_script(inspect, "scripts/context_management/check_hooks.py")
    S.run_checked(inspect, S.python_command(inspect, checker, "--project-root", str(sample_root),
                "--install", "claude", "--apply"), "install fixture hooks")
    with patch.object(inspect, "venv_python", return_value=Path(sys.executable)):
        expect("keep_installed", not S.hook_change_needed(inspect, sample_root, "claude")
               and json.loads(settings.read_bytes())["permissions"] == {})
    kept = S.Session(machine("kept-checker", env={"DEVSKILLS": str(work / "retained"),
                   "DEVTOOLS": str(work / "inventory")}, system="windows"), {"skill_copy": "keep"})
    relative_checker = "scripts/context_management/check_hooks.py"
    legacy = kept.skill_target() / relative_checker
    legacy.parent.mkdir(parents=True)
    legacy.write_text("raise SystemExit('unsupported --planned-python')", encoding="utf-8")
    settings.write_text('{"permissions": {}}', encoding="utf-8")
    expect("legacy_permissions_only", S.skill_script(kept, relative_checker) == legacy
           and S.hook_change_needed(kept, sample_root, "claude"))
    for harness, relative in (("claude", ".claude/settings.local.json"), ("codex", ".codex/hooks.json")):
        path = sample_root / relative
        path.parent.mkdir(exist_ok=True)
        preview = S.python_command(inspect, checker, "--project-root", str(sample_root), "--print-expected", harness,
                                 "--planned-python", str(inspect.venv_python()))
        path.write_text(S.run_checked(inspect, preview, "preview fixture hooks") + "\n", encoding="utf-8", newline="\n")
        expect("kept_preview_" + harness, not S.hook_change_needed(kept, sample_root, harness))
        expect("recreate_venv_" + harness, not inspect.venv_python().exists()
               and not S.hook_change_needed(inspect, sample_root, harness))
        path.write_text('{"hooks": {}}', encoding="utf-8")
        expect("kept_conflict_" + harness, "REFUSED" in stop_message(
            lambda: S.hook_change_needed(kept, sample_root, harness)))
        expect("planned_conflict_" + harness, "REFUSED" in stop_message(
            lambda: S.hook_change_needed(inspect, sample_root, harness)))
    denied = inspect.runner.run(S.python_command(inspect, checker, "--project-root", str(sample_root),
                                "--install", "codex", "--planned-python", str(inspect.venv_python()), "--apply"),
                                env=S.child_env(inspect))
    expect("planned_preview_only", denied.returncode == 2 and "--planned-python" in denied.stderr
           and path.read_text(encoding="utf-8") == '{"hooks": {}}')
    expect("selected_hooks", S.hook_targets(S.Session(sample, {"hooks": "claude"})) == ["claude"]
           and S.hook_targets(S.Session(sample, {"hooks": "n"})) == []
           and S.hook_targets(S.Session(sample, {"hooks": "y"})) == ["claude", "codex"])
    expect("inventory_read_only", report["cache_bytes"][str(cache)] == 4 and not (work / "inventory").exists()
           and report["updates"] == "not checked" and (cache / "item").read_bytes() == b"test")
    record = Path(report["preferences"]["path"])
    record.parent.mkdir(parents=True)
    record.write_text("{", encoding="utf-8")
    expect("invalid_preferences", "invalid" in S.preferences(sample)["status"])
    record.write_text(json.dumps({"schema": 1, "account": str(sample.home),
                                 "choices": {"DEVROOT": {"value": str(work / "old"), "source": "owner message"}}}),
                      encoding="utf-8")
    expect("preference_conflict", S.preferences(sample)["conflicts"] == ["DEVROOT"] and not S.Session(sample).answers)
    other = machine("other", env={"DEVTOOLS": sample.env["DEVTOOLS"]})
    expect("separate_preferences", S.preferences(other)["status"] == "absent")
    expect("no_claude_folder", "custom install" in stop_message(lambda: S.check_answer(
        S.Session(sample), S.QUESTIONS_BY_ID["claude"], {"folder": str(work / "other")})))
    m = machine("answers")
    s = S.Session(m)
    default_folder, own_folder = work / "answers" / "tools" / "VSCode", work / "answers" / "Code"
    expect("tool_answers", S.normalize_tool("Y", default_folder) == {"action": "install", "folder": str(default_folder)}
           and S.normalize_tool({"folder": str(own_folder)}, default_folder)["folder"] == str(own_folder)
           and S.normalize_tool("n", None) == {"action": "skip"})
    expect("tool_answer_refused", "tool answer" in stop_message(lambda: S.normalize_tool("maybe", None))
           and "absolute" in stop_message(lambda: S.normalize_tool({"folder": "relative"}, default_folder)))
    expect("existing_path_refused", "no Codex installation" in stop_message(
        lambda: S.check_answer(s, S.QUESTIONS_BY_ID["codex"], {"existing": str(work)})))
    message = stop_message(lambda: S.collect(S.Session(m), {"DEVROOT": "y"}))
    expect("missing_answers_stop", message.startswith("no answer for:") and "DEVSKILLS" in message and "project" in message,
           message)
    expect("unknown_answer_stops", "unknown answer ids" in stop_message(lambda: S.collect(S.Session(m), {"colour": "y"})))
    expect("variable_declined_stops", "declined" in stop_message(
        lambda: S.check_answer(s, S.QUESTIONS_BY_ID["DEVROOT"], "n")))
    expect("name_refused", "letters" in stop_message(lambda: S.check_answer(s, S.QUESTIONS_BY_ID["project_name"], "my project")))
    expect("objective_one_line", "one line" in stop_message(
        lambda: S.check_answer(s, S.QUESTIONS_BY_ID["objective_claude"], "a\nb")))

    # Detection finds tools by file, never by running them.
    m = machine("detect")
    tools = work / "detect" / "tools"
    (m.home / ".local" / "bin").mkdir(parents=True)
    (m.home / ".local" / "bin" / "claude").write_text("x", encoding="utf-8")
    (tools / "Codex" / "0.1.0" / "bin").mkdir(parents=True)
    (tools / "Codex" / "0.1.0" / "bin" / "codex").write_text("x", encoding="utf-8")
    expect("detect_known_folders", S.find_tool(m, "claude", tools) == m.home / ".local" / "bin" / "claude"
           and S.find_tool(m, "codex", tools) == tools / "Codex" / "0.1.0" / "bin" / "codex"
           and S.find_tool(m, "vscode", tools) is None)
    m.env["DEVTOOLS"] = str(tools)
    report = S.detect(S.Session(m))
    recorded = work / "recorded"
    exe = S.Session(m).interpreter(recorded)
    exe.parent.mkdir(parents=True)
    exe.touch()
    marker = tools.joinpath(*S.TOOLS_VENV_FILE)
    marker.parent.mkdir(exist_ok=True)
    marker.write_text(str(recorded), encoding="utf-8")
    inspector = S.Session(m, runner=FakeRunner(m.home))
    expect("detect_no_marker_execution", S.detect(inspector)["venv"] == str(exe) and not inspector.runner.commands)
    by_id = {q["id"]: q for q in report["questions"]}
    expect("detect_questions", not by_id["claude"]["applies_now"] and by_id["vscode"]["applies_now"]
           and by_id["DEVROOT"]["applies_now"] and not by_id["DEVTOOLS"]["applies_now"]
           and by_id["project_name"]["suggested"] is None and report["tools"]["codex"], json.dumps(by_id["claude"]))
    windows = machine("windows", system="windows", env={"DEVROOT": "D:/dev", "DEVSKILLS": "D:/dev/SKILLS",
                                                        "DEVTOOLS": "D:/tools"})
    ws = S.Session(windows, {"git": "y", "claude": "y", "path": "n"})
    on_path = S.Session(windows, {"git": "y", "claude": "y", "path": "y"})
    expect("windows_git_bash", S.git_bash(ws) == Path("D:/tools/Git/bin/bash.exe")
           and S.QUESTIONS_BY_ID["claude_git_bash"].applies(ws)
           and not S.QUESTIONS_BY_ID["claude_git_bash"].applies(on_path)
           and Path("D:/tools/Git/cmd") in ws.path_folders())
    expect("codex_and_claude_targets", S.codex_target(windows) == "x86_64-pc-windows-msvc"
           and S.codex_target(S.Machine("linux", m.home, {}, arch="arm64")) == "aarch64-unknown-linux-musl"
           and S.claude_platform(S.Machine("linux", m.home, {}, musl=True)) == "linux-x64-musl")

    # VS Code's own extensions.json says which extensions are there, so a second run asks only for missing ones.
    m = machine("vscode_ext")
    ext_root = work / "vscode_ext"
    m.env.update({"DEVROOT": str(ext_root / "dev"), "DEVSKILLS": str(ext_root / "dev" / "SKILLS"),
                  "DEVTOOLS": str(ext_root / "tools")})
    code_root = ext_root / "tools" / "VSCode" / "VSCode-linux-x64"
    (code_root / "bin").mkdir(parents=True)
    (code_root / "bin" / "code").write_text("x", encoding="utf-8")
    listed = m.home / ".vscode" / "extensions"

    def listing(folder: Path, *ids: str) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        entries = [{"identifier": {"id": extension}, "version": "1.0.0"} for extension in ids]
        (folder / "extensions.json").write_text(json.dumps(entries), encoding="utf-8")

    quiet = {"vscode_extensions": "y", "git": "n", "claude": "n", "codex": "n", "skills": "none", "project": "n"}
    listing(listed, "Anthropic.Claude-Code")
    runner = FakeRunner(m.home)
    one = S.Session(m, quiet, runner=runner)
    titles = [step.title for step in S.build_plan(one)]
    installed = S.install_extensions(one)
    expect("extensions_missing_one", S.missing_extensions(one) == ["openai.chatgpt"]
           and S.QUESTIONS_BY_ID["vscode_extensions"].applies(one) and "the Codex extension in" in S.extensions_text(one)
           and "Install the VS Code extensions openai.chatgpt" in titles and installed == "installed openai.chatgpt"
           and [command[-1] for command in runner.commands if "--install-extension" in command] == ["openai.chatgpt"],
           json.dumps(titles))
    listing(listed, "anthropic.claude-code", "openai.chatgpt", "openai.codex-audio")
    runner = FakeRunner(m.home)
    both = S.Session(m, quiet, runner=runner)
    expect("extensions_all_listed", S.missing_extensions(both) == []
           and not S.QUESTIONS_BY_ID["vscode_extensions"].applies(both)
           and not any(step.title.startswith("Install the VS Code extensions") for step in S.build_plan(both))
           and S.install_extensions(both).startswith("already installed") and not runner.commands)
    before = S.Session(machine("vscode_none"), {"vscode": "y"})
    expect("extensions_before_vscode", S.missing_extensions(before) == list(S.EXTENSIONS)
           and S.QUESTIONS_BY_ID["vscode_extensions"].applies(before)
           and "the Claude Code and Codex extensions in" in S.extensions_text(before))
    listing(code_root / "data" / "extensions", "anthropic.claude-code", "openai.chatgpt")
    listing(listed, "anthropic.claude-code")
    portable_missing = S.missing_extensions(S.Session(m, quiet))
    m.env["VSCODE_EXTENSIONS"] = str(ext_root / "elsewhere")
    listing(ext_root / "elsewhere", "openai.chatgpt")
    moved_missing = S.missing_extensions(S.Session(m, quiet))
    del m.env["VSCODE_EXTENSIONS"]
    (code_root / "data" / "extensions" / "extensions.json").write_text("not json", encoding="utf-8")
    broken_missing = S.missing_extensions(S.Session(m, quiet))
    expect("extensions_folder_and_bad_list", portable_missing == [] and moved_missing == ["anthropic.claude-code"]
           and broken_missing == list(S.EXTENSIONS), json.dumps([portable_missing, moved_missing, broken_missing]))

    # A different copy that is kept keeps its path, so links that already reach it need no new step.
    m = machine("links_kept")
    m.env["DEVSKILLS"] = str(work / "links_kept" / "SKILLS")
    copy = work / "links_kept" / "SKILLS" / S.skill_name(S.SKILL_ROOT)
    copy.mkdir(parents=True)
    (copy / "SKILL.md").write_text(f"---\nname: {copy.name}\n---\n", encoding="utf-8")
    kept = S.Session(m, {"skills": "all", "skill_harnesses": "both", "skill_copy": "keep"})
    state = S.tree_state(S.SKILL_ROOT, copy)
    needed: list[bool] = []
    for harness in (".claude", ".agents"):
        folder = m.home / harness / "skills"
        folder.mkdir(parents=True)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(copy), str(folder / copy.name))
        else:
            os.symlink(copy, folder / copy.name, target_is_directory=True)
        needed.append(S.links_needed(kept, state))
    expect("links_kept_for_different_copy", state == "different" and needed == [True, False], f"{state} {needed}")

    # Plan replacements with this copy. Older retained copies can lack either manifest setting.
    old = copy / "scripts" / "initialize-project.py"
    old.parent.mkdir(parents=True)
    old.write_text("# reads workspace.python_interpreter; python_venv is a later setting\n", encoding="utf-8")
    (old.parent / "validate-project-setup.py").write_text("def python_interpreter(c):\n    pass\n", encoding="utf-8")
    replacing = S.Session(m, {"skills": "all", "skill_harnesses": "both", "skill_copy": "replace"})
    planned = S.skill_script(replacing, "scripts/initialize-project.py")
    kept_script = S.skill_script(kept, "scripts/initialize-project.py")
    S.check_initializer(planned)
    expect("replace_plans_with_incoming_initializer", planned == S.SKILL_ROOT / "scripts" / "initialize-project.py"
           and kept_script == old, f"{planned} {kept_script}")
    def expect_missing(setting, apply):
        try:
            S.initialize_command(kept, work / "manifest.json", apply)
        except S.StepFailed as exc:
            expect("retained_missing_" + setting + str(apply), setting in str(exc), str(exc))
        else:
            expect("retained_missing_" + setting + str(apply), False, "accepted incompatible initializer")
    expect_missing("workspace.python_venv", False)
    old.write_text("venv = V.python_venv(contract)\n", encoding="utf-8")
    (old.parent / "validate-project-setup.py").write_text("\ndef python_venv(c):\n    pass\n", encoding="utf-8")
    expect_missing("context.hook_clients", False)
    expect_missing("context.hook_clients", True)
    old.write_text('venv = V.python_venv(contract)\nclients = manifest["context"].get("hook_clients")\n', encoding="utf-8")
    expect_missing("context.router_imports", False)
    old.write_text(old.read_text(encoding="utf-8") + "imports = V.router_imports(context)\n", encoding="utf-8")
    with (old.parent / "validate-project-setup.py").open("a", encoding="utf-8") as handle:
        handle.write("\ndef router_imports(c):\n    pass\n")
    expect_missing("git_blocks", False)

    # Profile blocks and PATH lists change once and keep everything else.
    text = S.profile_block("export A=1\n", "variables", ["export DEVROOT='/x'"])
    again = S.profile_block(text, "variables", ["export DEVROOT='/y'"])
    expect("profile_block", text.startswith("export A=1\n") and again.count(S.PROFILE_MARK) == 2
           and "'/y'" in again and "'/x'" not in again)
    a, b, c = (str(work / "path" / name) for name in ("a", "b", "c"))
    expect("joined_path", S.joined_path(os.pathsep.join([a, b]), [Path(b), Path(c)], os.pathsep)
           == os.pathsep.join([a, b, c]))
    expect("sh_quote", S.sh_quote("it's") == "'it'\"'\"'s'")

    # A whole Linux run from answers: variables, venv, Claude Code and Codex from fake downloads, the skill copy,
    # user links, a project through the real initialize-project.py, and its hooks.
    m = machine("linux_run", interactive=False)
    devroot, skills, devtools = work / "linux_run" / "dev", work / "linux_run" / "dev" / "SKILLS", work / "linux_run" / "tools"
    claude_binary = b"#!/bin/sh\necho claude\n"
    codex_package = tar_bytes({"bin/codex": b"#!/bin/sh\necho codex\n", "codex-package.json": b"{}"})
    net = FakeNet({
        f"{S.CLAUDE_BASE}/latest": b"9.9.9\n",
        f"{S.CLAUDE_BASE}/9.9.9/manifest.json": json.dumps({"platforms": {"linux-x64": {
            "checksum": hashlib.sha256(claude_binary).hexdigest()}}}).encode(),
        f"{S.CLAUDE_BASE}/9.9.9/linux-x64/claude": claude_binary,
        S.GITHUB_LATEST.format("openai/codex"): json.dumps({"tag_name": "rust-v9.9.0", "assets": [{
            "name": "codex-package-x86_64-unknown-linux-musl.tar.gz", "browser_download_url": "https://x/codex.tgz",
            "digest": "sha256:" + hashlib.sha256(codex_package).hexdigest()}]}).encode(),
        "https://x/codex.tgz": codex_package,
    })
    runner = FakeRunner(m.home)
    answers = {"DEVROOT": str(devroot), "DEVSKILLS": str(skills), "DEVTOOLS": str(devtools),
               "RESEARCH": str(devroot / "RESEARCH"), "vscode": "n",
               "git": "n", "claude": "y", "codex": "y", "path": "y", "skills": "all", "skill_harnesses": "both",
               "project": "y", "project_name": "Sample", "project_folder": str(devroot / "PROJECTS" / "Sample"),
               "name_prefix": "", "layout": "single", "workspace_file": "_workspace/Sample.code-workspace",
               "tools_venv": "n", "project_venv": "n", "project_venv_create": "y", "purpose": "Try the setup.", "boundaries": "Only this folder.", "publication": "None.",
               "objective_claude": "Read the brief.", "objective_codex": "Read the brief.",
               "objective_gemini": "Read the brief.", "project_skills": "none", "hooks": "y"}
    answers_file = work / "linux_run" / "answers.json"
    answers_file.write_text(json.dumps(answers), encoding="utf-8")
    plan_only = argparse.Namespace(detect=False, answers=answers_file, apply=False)
    status = S.run(plan_only, m, net=net, runner=runner)
    expect("plan_writes_nothing", status == 0 and not devroot.exists() and not (m.home / ".profile").exists(),
           f"status {status}")
    if os.name == "nt":
        # The run makes a real venv, real links and runs the skill's scripts with it, so it needs a Linux host.
        skip(("linux_run_status", "linux_run_variables", "linux_run_venv", "linux_run_tools", "linux_run_skill_copy",
              "linux_run_user_links", "linux_run_project", "linux_run_manifest", "linux_run_router_commands",
              "linux_run_hooks", "linux_second_plan_empty"), "a whole Linux run needs a Linux host; run it there")
    else:
        status = S.run(argparse.Namespace(detect=False, answers=answers_file, apply=True), m, net=net, runner=runner)
        project = devroot / "PROJECTS" / "Sample"
        profile = (m.home / ".profile").read_text(encoding="utf-8") if (m.home / ".profile").is_file() else ""
        expect("linux_run_status", status == 0, f"status {status}")
        expect("linux_run_variables", f"export DEVTOOLS='{devtools}'" in profile and "export PATH=" in profile
               and str(devtools / "Codex" / "9.9.0" / "bin") in profile, profile)
        venv = S.Session(m).venv_python()
        expect("linux_run_venv", venv.is_file(), str(venv))
        expect("linux_run_tools", (m.home / ".local" / "bin" / "claude").is_file()
               and (devtools / "Codex" / "9.9.0" / "bin" / "codex").is_file()
               and not any(S.downloads(S.Session(m)).glob("*")))
        expect("linux_run_skill_copy", S.tree_state(S.SKILL_ROOT, skills / S.skill_name(S.SKILL_ROOT)) == "equal")
        linked = m.home / ".claude" / "skills" / S.skill_name(S.SKILL_ROOT)
        expect("linux_run_user_links", linked.is_symlink()
               and (m.home / ".agents" / "skills" / S.skill_name(S.SKILL_ROOT)).is_symlink())
        manifests = list(project.glob("work/*_context_setup/setup-manifest.json"))
        expect("linux_run_project", (project / "CLAUDE.md").is_file() and (project / "AGENTS.md").is_file()
               and len(manifests) == 1 and (project / "context" / "scripts" / "tasks.py").is_file())
        if manifests:
            manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
            expect("linux_run_manifest", manifest["launcher"]["enabled"] is False and manifest["paths"]["launcher"] is None
                   and manifest["context"]["brief"]["purpose"] == "Try the setup."
                   and manifest["context"]["path_variables"] == list(S.VARIABLES)
                   and manifest["project"]["auxiliary_roots"] == [str(devroot / "RESEARCH")])
        router = (project / "CLAUDE.md").read_text(encoding="utf-8") if (project / "CLAUDE.md").is_file() else ""
        expect("linux_run_router_commands", "$DEVTOOLS/Python/venvs/cm/bin/python" in router, router[:600])
        expect("linux_run_hooks", (project / ".claude" / "settings.local.json").is_file()
               and (project / ".codex" / "hooks.json").is_file())
        again = S.Session(m, net=net, runner=runner)
        S.collect(again, json.loads(answers_file.read_text(encoding="utf-8")))
        second_steps = S.build_plan(again)
        expect("linux_second_plan_empty", not second_steps and "create=0 update=0" in again.project_dry_run,
               str([step.title for step in second_steps]))

    # An answers file from before RESEARCH was asked still works: the plan names the usual folder and says so.
    old = S.Session(machine("old_answers", interactive=False))
    before = {"DEVROOT": str(work / "old" / "dev"), "DEVSKILLS": str(work / "old" / "skills"), "DEVTOOLS": str(work / "old" / "tools")}
    left = stop_message(lambda: S.collect(old, before))
    old.answers |= {q.id: "n" for q in S.QUESTIONS if q.id not in old.answers and q.kind in ("tool", "yn", "venv")}
    title = S.build_plan(old)[0].title if "RESEARCH" not in left else left
    expect("answers_before_research", old.answers.get("RESEARCH") == str(Path(before["DEVROOT"]) / "RESEARCH")
           and "DEVROOT" not in left and f"RESEARCH={Path(before['DEVROOT']) / 'RESEARCH'}" in title
           and "RESEARCH: not in the answers file" in title, title)
    without_root = stop_message(lambda: S.collect(S.Session(machine("old_answers_2", interactive=False)), {}))
    expect("other_answers_still_needed", "DEVROOT, DEVSKILLS, DEVTOOLS" in without_root and "RESEARCH" not in without_root,
           without_root)

    # The console: a path variable declined twice stops; Enter, y, a folder and c for another folder are taken.
    m = machine("console", interactive=True)
    replies = iter(["n", "n"])
    message = stop_message(lambda: S.console_ask(S.Session(m), lambda prompt: next(replies)))
    expect("console_declined_twice", "declined" in message, message)
    codex_folder = str(work / "console" / "codex")
    replies = iter(["", "y", str(work / "console" / "tools"), "", "", "n", "n", "n", "c", codex_folder, "n", "none",
                    "n"])
    s = S.Session(m)
    S.console_ask(s, lambda prompt: next(replies))
    expect("console_answers", s.answers.get("DEVROOT") == str(m.home / "dev")
           and s.answers.get("DEVSKILLS") == str(m.home / "dev" / "SKILLS")
           and s.answers.get("RESEARCH") == str(m.home / "dev" / "RESEARCH")
           and s.answers.get("codex") == {"folder": codex_folder} and s.answers.get("path") == "n"
           and s.answers.get("project") == "n" and s.answers.get("tools_venv") == "n", json.dumps(s.answers))

    # p, then Enter: with nothing found the question comes back; an installation made meanwhile is taken.
    def feed(items: list[str], record: list[str], meanwhile: Callable[[str], None] = lambda prompt: None
             ) -> Callable[[str], str]:
        left = iter(items)

        def read(prompt: str) -> str:
            record.append(prompt)
            meanwhile(prompt)
            try:
                return next(left)
            except StopIteration:
                raise S.SetupStop("the replies ran out") from None
        return read

    m = machine("console_p", interactive=True)
    replies = ["", "", "", "", "", "p", "", "n", "n", "n", "n", "none", "n"]
    prompts: list[str] = []
    back = S.Session(m)
    stopped = stop_message(lambda: S.console_ask(back, feed(replies, prompts)))
    expect("console_p_goes_back", not stopped and back.answers.get("vscode") == "n"
           and sum(prompt.startswith("Path to VS Code") for prompt in prompts) == 1, stopped or json.dumps(prompts))
    code = m.home / "tools" / "VSCode" / "VSCode-linux-x64" / "bin" / "code"

    def install_meanwhile(prompt: str) -> None:
        if prompt.startswith("Path to VS Code"):
            code.parent.mkdir(parents=True, exist_ok=True)
            code.write_text("x", encoding="utf-8")

    taken = S.Session(m)
    stopped = stop_message(lambda: S.console_ask(taken, feed(replies, [], install_meanwhile)))
    expect("console_p_takes_found", not stopped and taken.answers.get("vscode") == {"existing": str(code)},
           stopped or json.dumps(taken.answers))

    # A download whose digest differs is deleted and the step fails; the run goes on and exits 1.
    m = machine("bad_digest", env={"DEVROOT": str(devroot), "DEVSKILLS": str(skills), "DEVTOOLS": str(work / "bad_digest" / "tools")})
    bad = FakeNet(dict(net.files))
    bad.files[f"{S.CLAUDE_BASE}/9.9.9/linux-x64/claude"] = b"tampered"
    s = S.Session(m, {"claude": "y"}, net=bad, runner=FakeRunner(m.home))
    try:
        S.install_claude(s, {"action": "install", "folder": None})
        message = ""
    except S.StepFailed as exc:
        message = str(exc)
    expect("digest_mismatch_refused", "does not match" in message and not any(S.downloads(s).glob("claude-*")), message)

    # Checks before anything is written: room, network, sudo and target folders.
    @dataclass
    class Commands(S.Machine):
        commands: tuple[str, ...] = ()

        def which(self, name: str) -> Path | None:
            return Path("/usr/bin") / name if name in self.commands else None

    class SudoRunner(FakeRunner):
        def run(self, command: list[str], env: dict[str, str] | None = None, console: bool = False,
                cwd: Path | None = None) -> subprocess.CompletedProcess:
            self.commands.append(command)
            return subprocess.CompletedProcess(command, 1, "", "sudo: a password is required")

    base = machine("preflight", env={"DEVROOT": str(devroot), "DEVSKILLS": str(skills),
                                     "DEVTOOLS": str(work / "preflight" / "tools"),
                                     "RESEARCH": str(work / "preflight" / "RESEARCH")})
    roomy = lambda path: (1, 10 ** 6)  # noqa: E731
    s = S.Session(base, {"vscode": "n", "git": "n", "claude": "y", "codex": "y"}, net=FakeNet({}, down=(S.TOOL_HOSTS["claude"][0],)))
    s.free = roomy
    found = S.preflight(s)
    expect("preflight_network", any("downloads.claude.ai" in item and "cannot be reached" in item for item in found)
           and not any("github.com" in item for item in found), json.dumps(found))

    class Answer:
        def __init__(self, body: bytes) -> None:
            self.body = body

        def __enter__(self) -> "Answer":
            return self

        def __exit__(self, *exc: Any) -> None:
            return None

        def read(self, size: int = -1) -> bytes:
            body, self.body = self.body, b""
            return body

    opened: list[str] = []
    contexts: list[Any] = []
    fetched_roots: list[str] = []

    def unverified_once(request: urllib.request.Request, timeout: float, context: Any = None) -> Answer:
        opened.append(request.full_url)
        contexts.append(context)
        if len(opened) == 1:
            raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "unable to get local issuer certificate"))
        return Answer(b"body")

    retrying = S.Net(windows=True, fetch_roots=fetched_roots.append, opener=unverified_once)
    got = retrying.fetch("https://tools.example/latest")
    # The second try must read Windows' store again, so it gets a context of its own.
    fresh = (len(contexts) == 2 and all(isinstance(item, ssl.SSLContext) for item in contexts)
             and contexts[0] is not contexts[1])
    elsewhere = S.Net(windows=False, fetch_roots=fetched_roots.append, opener=unverified_once)
    opened.clear()
    try:
        elsewhere.fetch("https://tools.example/latest")
        stood = False
    except urllib.error.URLError:
        stood = True
    expect("certificate_fetched_on_windows", got == b"body" and fetched_roots == ["https://tools.example/latest"]
           and fresh and stood and len(opened) == 1, json.dumps(fetched_roots))
    s = S.Session(base, {"vscode": "n", "git": "n", "claude": "y", "codex": "n"}, net=FakeNet({}))
    s.free = lambda path: (1, 600)
    found = S.preflight(s)
    expect("preflight_room", any("MB free" in item and "Claude Code" in item for item in found), json.dumps(found))
    (base.home / "venv-junk").mkdir()
    (base.home / "venv-junk" / "notes.txt").write_text("x", encoding="utf-8")
    expect("preflight_folder", "already holds other files" in (S.folder_problem(base.home / "venv-junk", "The venv folder") or "")
           and S.folder_problem(base.home / "nothing-yet", "The venv folder") is None
           and S.folder_problem(base.home / "venv-junk", "The venv folder", lambda path: True) is None)
    common = dict(env=base.env, root_user=False)
    no_sudo = Commands("linux", base.home, interactive=False, commands=("apt-get",), **common)
    with_sudo = Commands("linux", base.home, interactive=False, commands=("apt-get", "sudo"), **common)
    console = Commands("linux", base.home, interactive=True, commands=("apt-get", "sudo"), **common)
    none = Commands("linux", base.home, interactive=True, commands=(), **common)
    expect("preflight_sudo", "sudo is missing" in " ".join(S.sudo_problems(S.Session(no_sudo, runner=FakeRunner(base.home))))
           and "cannot type one" in " ".join(S.sudo_problems(S.Session(with_sudo, runner=SudoRunner(base.home))))
           and not S.sudo_problems(S.Session(console, runner=SudoRunner(base.home)))
           and not S.sudo_problems(S.Session(with_sudo, runner=FakeRunner(base.home)))
           and "none of" in " ".join(S.sudo_problems(S.Session(none, runner=FakeRunner(base.home)))))
    report = S.detect(S.Session(base))
    expect("detect_free_space", set(report["free_space_mb"]) == {*S.VARIABLES, "home"}
           and isinstance(report["free_space_mb"]["home"]["free"], int), json.dumps(report["free_space_mb"]))
    down_net = FakeNet(dict(net.files), down=(S.TOOL_HOSTS["codex"][0],))
    blocked_answers = dict(answers, DEVTOOLS=str(work / "blocked" / "tools"), DEVROOT=str(work / "blocked" / "dev"),
                           DEVSKILLS=str(work / "blocked" / "dev" / "SKILLS"),
                           RESEARCH=str(work / "blocked" / "dev" / "RESEARCH"), project="n")
    for key in ("project_name", "project_folder", "name_prefix", "layout", "workspace_file", "purpose", "boundaries",
                "publication", "objective_claude", "objective_codex", "objective_gemini", "project_skills", "hooks"):
        blocked_answers.pop(key)
    blocked_file = work / "blocked.json"
    blocked_file.write_text(json.dumps(blocked_answers), encoding="utf-8")
    blocked = machine("blocked", interactive=False)
    status = S.run(argparse.Namespace(detect=False, answers=blocked_file, apply=True), blocked, net=down_net,
                 runner=FakeRunner(blocked.home))
    expect("preflight_stops_apply", status == 2 and not (work / "blocked" / "tools").exists()
           and not (blocked.home / ".profile").exists(), f"status {status}")

    # Claude settings keep their other keys.
    m = machine("settings", system="windows", env={"DEVROOT": "D:/dev", "DEVSKILLS": "D:/dev/SKILLS", "DEVTOOLS": "D:/tools"})
    (m.home / ".claude").mkdir(parents=True)
    (m.home / ".claude" / "settings.json").write_text('{"model": "x", "env": {"A": "1"}}', encoding="utf-8")
    S.claude_git_bash(S.Session(m, {"git": "y"}))
    data = json.loads((m.home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    expect("claude_settings_merged", data["model"] == "x" and data["env"]["A"] == "1"
           and data["env"]["CLAUDE_CODE_GIT_BASH_PATH"].replace("\\", "/") == "D:/tools/Git/bin/bash.exe", json.dumps(data))

    # The Windows manifest: launcher on, its paths in CMD form, Code.exe named.
    m = machine("windows_manifest", system="windows", env={"DEVROOT": "D:/dev", "DEVSKILLS": "D:/dev/SKILLS",
                                                         "DEVTOOLS": "D:/tools", "RESEARCH": "D:/dev/RESEARCH"})
    s = S.Session(m, {"project": "y", "project_name": "Win", "project_folder": "D:/dev/PROJECTS/Win", "name_prefix": "K_",
                    "layout": "single", "project_skills": "all"})
    s.paths["vscode"] = Path("D:/tools/VSCode/Code.exe")
    manifest = S.project_manifest(s)
    shipped = json.loads((S.SKILL_ROOT / "assets/setup-manifest.template.json").read_text(encoding="utf-8"))
    opened = S.Session(m, dict(s.answers))
    opened.paths["project"] = Path("D:/dev/PROJECTS/K_Win")
    expect("windows_manifest", manifest["project"]["name_prefix"] == "K_"
           and manifest["launcher"]["enabled"] is True
           and manifest["paths"]["workspace"] == S.DEFAULT_WORKSPACE == shipped["paths"]["workspace"]
           and manifest["launcher"]["workspace_relative"] == "_workspace\\project.code-workspace"
           and manifest["launcher"]["temp_relative"] == "work/temp"
           and manifest["paths"]["launcher"] == "open_Win_vscode.cmd" and manifest["project"]["identity"] == "Win"
           and manifest["workspace"]["window_title"].startswith("Win${separator}")
           and manifest["workspace"]["folder_names"][0] == "K_Win"
           and "open_Win_vscode.cmd" in S.closing(opened, 0)
           and manifest["launcher"]["code_exe"] == str(Path("D:/tools/VSCode/Code.exe"))
           and manifest["skill_sources"] == [{"root": str(Path("D:/dev/SKILLS"))}]
           and manifest["context"]["brief"]["purpose"] is None, json.dumps(manifest["launcher"]))
    shared = manifest["context"]
    s.answers["gemini"] = "n"
    without = S.project_manifest(s)["context"]
    s.answers.update({"gemini": "y", "objective_gemini": "Read the brief.", "agent_context": "separate"})
    separate = S.project_manifest(s)["context"]
    expect("gemini_and_separate", shared["router_imports"] == {"GEMINI.md": "AGENTS.md"} and shared["router_parity"]
           and "GEMINI" not in json.dumps(without) and without["router_imports"] == {} and without["router_parity"]
           and separate["router_imports"] == {} and separate["router_parity"] is None
           and separate["objectives"]["GEMINI.md"] == "Read the brief."
           and separate["checkpoints"]["GEMINI.md"] == "context/CHECKPOINT_GEMINI.md",
           "GEMINI.md imports AGENTS.md by default, is left out when declined, and stands alone when each agent has its own context")
    vswhere = m.home / "x86" / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    vswhere.parent.mkdir(parents=True)
    vswhere.write_bytes(b"")
    m.env["ProgramFiles(x86)"] = str(m.home / "x86")
    with_studio = S.project_manifest(s)["workspace"]["terminal"]
    del m.env["ProgramFiles(x86)"]
    expect("windows_terminal", manifest["workspace"]["terminal"]["profile_name"] == "Developer PowerShell"
           and manifest["workspace"]["terminal"]["developer_shell"] is False and with_studio["developer_shell"] is True
           and manifest["workspace"]["automatic_python_activation"] is False,
           "a Windows project gets a terminal, with the developer shell only where Visual Studio is installed")
    # The shared research store: an auxiliary root, a workspace folder named RESEARCH and a write root for both agents.
    research = str(Path("D:/dev/RESEARCH"))
    expect("research_root", manifest["project"]["auxiliary_roots"] == [research]
           and manifest["workspace"]["folder_order"][-1] == research
           and manifest["workspace"]["folder_names"][-1] == S.RESEARCH_FOLDER_NAME
           and all(manifest["providers"][p]["access_roots"][-1] == research for p in ("claude", "codex")),
           json.dumps(manifest["project"]))
    named = [S.project_manifest(S.Session(m, {**s.answers, "project_name": "Research", "name_prefix": "",
                                          "project_folder": "D:/dev/PROJECTS/Research", **more}))["workspace"]["folder_names"]
             for more in ({}, {"layout": "split", "project_folder": "D:/dev/PROJECTS/Hub", "source_root": "D:/src/RESEARCH"})]
    expect("research_name_free", all(len({name.casefold() for name in names}) == len(names) and names[-1] == S.RESEARCH_OTHER_NAME
                                     for names in named), f"a project or source folder named RESEARCH keeps its name ({named})")
    # The project's venv: the tools' venv shared by default, an existing one when named, or a new one under DEVROOT.
    tools_venv = str(S.Session(m).venv_python().parent.parent)
    expect("venv_default_shared", manifest["workspace"]["python_venv"] == {"path": tools_venv, "create": False},
           json.dumps(manifest["workspace"]["python_venv"]))
    existing = work / "venv_answer" / "existing"
    existing.mkdir(parents=True, exist_ok=True)
    (existing / "pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8")
    venv_answers = {"project": "y", "project_name": "Win", "project_folder": "D:/dev/PROJECTS/Win", "layout": "single",
                    "workspace_file": "_workspace/Win.code-workspace", "project_skills": "none"}
    chosen = S.project_manifest(S.Session(m, {**venv_answers, "project_venv": str(existing)}))["workspace"]["python_venv"]
    declined = S.project_manifest(S.Session(m, {**venv_answers, "project_venv": "n", "project_venv_create": "n"}))
    created = S.project_manifest(S.Session(m, {**venv_answers, "project_venv": "n", "project_venv_create": "y"}))
    s = S.Session(m, venv_answers)
    refused = stop_message(lambda: S.check_answer(s, S.QUESTIONS_BY_ID["project_venv"], str(work)))
    expect("venv_answers", chosen == {"path": str(existing), "create": False}
           and declined["workspace"]["python_venv"] == {"path": tools_venv, "create": False}
           and created["workspace"]["python_venv"] == {"path": str(Path("D:/dev/Python/venvs/win")), "create": True}
           and "pyvenv.cfg" in refused
           and S.check_answer(s, S.QUESTIONS_BY_ID["project_venv"], "") == "n"
           and not S.QUESTIONS_BY_ID["project_venv_create"].applies(S.Session(m, {**venv_answers, "project_venv": str(existing)})),
           f"{chosen}, {declined['workspace']['python_venv']}, {refused}")

    # The tools' venv: asked on Linux while none exists; an existing one is saved, used, and not asked for again.
    lm = machine("tools_venv", env={"DEVROOT": str(work / "tv" / "dev"), "DEVSKILLS": str(work / "tv" / "skills"),
                                    "DEVTOOLS": str(work / "tv" / "tools"), "RESEARCH": str(work / "tv" / "RESEARCH")})
    tv = FakeRunner(lm.home)   # answers the version probe for the fixture interpreters below

    def fixture_venv(name: str, version: str) -> Path:
        folder = work / "tv" / name
        (folder / "bin").mkdir(parents=True, exist_ok=True)
        (folder / "pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8")
        (folder / "bin" / "python").write_text(f"fixture python {version}\n", encoding="utf-8")
        return folder

    own = fixture_venv("own-venv", "3 12")
    question = S.QUESTIONS_BY_ID["tools_venv"]
    asked = question.applies(S.Session(lm, runner=tv))
    chosen_s = S.Session(lm, {"tools_venv": S.check_answer(S.Session(lm, runner=tv), question, str(own))}, runner=tv)
    titles = [step.title for step in S.build_plan(chosen_s)]
    default_titles = [step.title for step in S.build_plan(S.Session(lm, {"tools_venv": "n"}, runner=tv))]
    saved = S.save_tools_venv(chosen_s, own)
    later = S.Session(lm, runner=tv)
    expect("tools_venv_asked_and_saved",
           asked and chosen_s.venv_python() == own / "bin" / "python"
           and any(title.startswith(f"Run the context tools with the venv {own}") for title in titles)
           and not any(title.startswith("Make the venv") for title in titles)
           and any(title.startswith("Make the venv") and title.endswith(str(Path("Python/venvs/cm")))
                   for title in default_titles)
           and "the tools run with" in saved and later.venv_python() == own / "bin" / "python"
           and not question.applies(later)
           and S.project_manifest(S.Session(lm, {**venv_answers, "project_folder": str(work / "tv" / "dev" / "P"),
                                             "project_venv": "n", "project_venv_create": "n"}, runner=tv))["workspace"]
           ["python_venv"] == {"path": str(own), "create": False},
           f"{asked}, {titles}, {default_titles}, {later.venv_python()}")

    alternative = fixture_venv("alternate-venv", "3 12")
    quiet_answers = {"vscode": "n", "git": "n", "codex": "n", "claude": "n", "project": "n", "skills": "none"}
    explicit = S.Session(lm, runner=tv)
    S.collect(explicit, {**quiet_answers, "tools_venv": str(alternative)})
    expect("explicit_venv_beats_saved", explicit.tools_venv() == alternative and
           any(step.title.startswith(f"Run the context tools with the venv {alternative}") for step in S.build_plan(explicit))
           and explicit.recorded_venv() == own)
    reuse = S.Session(lm, runner=tv)
    S.collect(reuse, {**quiet_answers, "tools_venv": str(own)})
    expect("same_venv_no_resave", not any(step.title.startswith("Run the context tools") for step in S.build_plan(reuse)))
    expect("reject_invalid_override", "pyvenv.cfg" in stop_message(lambda: S.collect(
        S.Session(lm, runner=tv), {**quiet_answers, "tools_venv": str(work / "missing")})))

    # A venv of Python older than 3.12 is refused as an answer and is never saved; a saved one that became older, or
    # stopped running, is no longer used, so the question comes back.
    old = fixture_venv("old-venv", "3 11")
    try:
        S.check_answer(S.Session(lm, runner=tv), question, str(old))
        answer_refused = ""
    except S.SetupStop as stop:
        answer_refused = str(stop)
    try:
        S.save_tools_venv(S.Session(lm, {"tools_venv": str(old)}, runner=tv), old)
        save_refused = ""
    except S.StepFailed as failed:
        save_refused = str(failed)
    kept_choice = S.Session(lm, runner=tv).tools_dir().joinpath(*S.TOOLS_VENV_FILE).read_text(encoding="utf-8")
    (own / "bin" / "python").write_text("fixture python 3 11\n", encoding="utf-8")
    aged = S.Session(lm, runner=tv)
    before = len(tv.commands)
    detection = next(q for q in S.detect(aged)["questions"] if q["id"] == "tools_venv")
    expect("unverified_venv_question", detection["applies_now"] and detection["status"] == "unverified"
           and detection["saved"] == str(own) and len(tv.commands) == before)
    expect("tools_venv_needs_python_3_12",
           "Python 3.11" in answer_refused and "Python 3.11" in save_refused and kept_choice.strip() == str(own)
           and aged.tools_venv() != own and question.applies(aged),
           f"{answer_refused!r}, {save_refused!r}, {kept_choice!r}, {aged.tools_venv()}")

    failed = [name for name, ok, _ in results if not ok]
    print(f"SUMMARY passed={len(results) - len(failed)} failed={len(failed)} skipped={len(skipped)} not-run=0")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
