#!/usr/bin/env python3
"""Tests for scripts/testing/wsbctl.py."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("testing/wsbctl.py")


class FakeWsb(S.Wsb):
    """Stands in for wsb.exe: one sandbox, whose exec runs the batch file's effect on the host's mapped folder."""

    def __init__(self, mapped_host: Path, ready_after: int = 0) -> None:
        self.windows = True
        self.exe = "wsb"
        self.calls: list[list[str]] = []
        self.running: list[str] = []
        self.mapped_host = mapped_host
        self.ready_after = ready_after
        self.unseen = 0  # how many coming exec calls find no run folder, as the sandbox's folder cache can
        self.session = False  # the user's session, which connect opens
        self.session_after = 0  # how many session probes fail after connect before the desktop has signed in
        self.logon = ""  # what the logon command writes to logon.log when the session opens
        self.one_window = False  # windows.ps1 prints one window as a JSON object, as ConvertTo-Json can
        self.console_fails = False  # console.ps1 reports that the last step's prompt never came
        self.launched: list[list[str]] = []

    def launch(self, args: list[str], log: Path, timeout: float) -> int:
        self.launched.append(args)
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("", encoding="utf-8")
        self.session = True
        if self.logon:
            (self.mapped_host / S.LOGON_LOG).write_bytes(self.logon.encode("utf-8-sig"))
        return 0

    def run(self, args: list[str], timeout: float = 120) -> subprocess.CompletedProcess:
        self.calls.append(args)
        ok = lambda out="": subprocess.CompletedProcess(args, 0, out, "")  # noqa: E731
        if args[0] == "list":
            return ok(json.dumps({"WindowsSandboxEnvironments": [{"Id": item} for item in self.running]}))
        if args[0] == "start":
            sandbox_id = "12345678-1234-1234-1234-1234567890ab"
            self.running.append(sandbox_id)
            return ok(json.dumps({"Id": sandbox_id}))
        if args[0] == "stop":
            self.running.clear()
            return ok()
        if args[0] == "exec":
            command = args[args.index("-c") + 1]
            if args[-1] == "ExistingLogin" and not self.session:
                return subprocess.CompletedProcess(args, 1, "", "no user is signed in to the sandbox")
            if command.endswith("exit 0") and args[-1] == "ExistingLogin":
                self.session_after -= 1
                return subprocess.CompletedProcess(args, 0 if self.session_after < 0 else 1, "", "")
            if command.endswith("exit 0"):
                self.ready_after -= 1
                return subprocess.CompletedProcess(args, 0 if self.ready_after < 0 else 1, "", "")
            if self.unseen > 0:
                self.unseen -= 1
                return subprocess.CompletedProcess(args, 0, "", "")
            run = command.rsplit("\\", 2)[-2]
            folder = self.mapped_host / "wsbctl" / run
            script = "".join(path.read_text(encoding="utf-8") for path in (folder / "run.cmd", folder / "command.cmd")
                             if path.is_file())
            (folder / "stderr.txt").write_text("", encoding="utf-8")
            if "shot.ps1" in script and (folder / "shot.ps1").is_file():
                (folder / "screen.png").write_bytes(b"\x89PNG\r\n\x1a\n stand-in")
                (folder / "stdout.txt").write_text('{"width":1280,"height":720,"colours":200,"blank":false}\r\n',
                                                   encoding="utf-8")
                (folder / "exit.txt").write_text("0 \n", encoding="utf-8")
                return ok()
            if "windows.ps1" in script and (folder / "windows.ps1").is_file():
                listed = [{"title": "Program Manager", "class": "Progman", "process": "explorer", "pid": 10},
                          {"title": "python-installer.exe - Bad Image", "class": "#32770", "process": "csrss", "pid": 4}]
                printed = listed[1] if self.one_window else listed
                (folder / "stdout.txt").write_text(json.dumps(printed) + "\r\n", encoding="utf-8")
                (folder / "exit.txt").write_text("0 \n", encoding="utf-8")
                return ok()
            if "console.ps1" in script and (folder / "console.ps1").is_file():
                steps = json.loads((folder / "steps.json").read_text(encoding="utf-8"))
                ran = (folder / "console-command.txt").read_text(encoding="utf-8")
                (folder / "console.raw.txt").write_text(f"\x1b[0mran {ran}\n", encoding="utf-8")
                (folder / "console.txt").write_text(f"ran {ran}\n", encoding="utf-8")
                done = len(steps) - 1 if self.console_fails else len(steps)
                summary = {"ok": not self.console_fails, "steps": len(steps), "done": done,
                           "exit": 1 if self.console_fails else 0, "ended": not self.console_fails, "seconds": 2.5,
                           "failed": {"step": done + 1, "why": "it did not appear within 5 seconds"}
                           if self.console_fails else None, "problem": None,
                           "log": [{"step": number, "seconds": number} for number in range(1, done + 1)],
                           "tail": f"ran {ran}"}
                (folder / "stdout.txt").write_text(json.dumps(summary) + "\r\n", encoding="utf-8")
                (folder / "exit.txt").write_text("0 \n", encoding="utf-8")
                return ok()
            (folder / "stdout.txt").write_text("hello from the sandbox\n", encoding="utf-8")
            (folder / "exit.txt").write_text("3 \n" if "fail" in script else "0 \n", encoding="utf-8")
            return subprocess.CompletedProcess(args, 3 if "fail" in script else 0, "", "")
        return ok()


def self_test(work: Path) -> int:
    if work.exists() and any(work.iterdir()):
        print(f"--work must be a new or empty folder: {work}", file=sys.stderr)
        return 2
    work.mkdir(parents=True, exist_ok=True)
    results: list[tuple[str, bool]] = []

    def expect(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, bool(ok)))
        print(f"{'PASS' if ok else 'FAILED'}   {name}" + (f": {detail}" if detail and not ok else ""))

    def refused(call: Callable[[], Any]) -> str:
        try:
            call()
        except S.Refused as exc:
            return str(exc)
        return ""

    def failed_with(call: Callable[[], Any]) -> str:
        try:
            call()
        except S.Failed as exc:
            return str(exc)
        return ""

    # new writes a configuration that start reads back as written.
    box = work / "box"
    made = S.new_sandbox(box, None, 4096, "C:\\t", True, "off")
    config = Path(made["config"])
    parsed = S.read_config(config)
    text = config.read_text(encoding="utf-8")
    expect("new_writes_config", made["ok"] and config.name == "box.wsb" and (box / "state").is_dir()
           and parsed.memory_mb == 4096 and parsed.gpu == "Disable" and parsed.networking == "Enable"
           and [(item.host, item.sandbox, item.read_only) for item in parsed.mapped]
           == [(box / "stage", "C:\\t\\stage", True), (box / "evidence", "C:\\t\\evidence", False)]
           and parsed.logon_log == box / "evidence" / S.LOGON_LOG, json.dumps(made))
    expect("new_turns_smart_app_control_off", "VerifiedAndReputablePolicyState /t REG_DWORD /d 0 /f" in text
           and "CiTool.exe" in text and "-ArgumentList '-r','-json'" in text and "WaitForExit(60000)" in text
           and " -Wait " not in text and S.LOGON_DONE in text and "C:\\t\\evidence\\logon.log" in text
           and "Defender stays on" in text and "Set-MpPreference" not in text and text.isascii())
    kept = S.new_sandbox(work / "kept", "kept-on", 2048, "C:\\k\\", False, "on")
    kept_text = Path(kept["config"]).read_text(encoding="utf-8")
    expect("new_keeps_smart_app_control", "reg.exe" not in kept_text and "CiTool" not in kept_text
           and "Smart App Control state" in kept_text and "<Networking>Disable</Networking>" in kept_text
           and "C:\\k\\evidence\\logon.log" in kept_text and S.read_config(Path(kept["config"])).logon_log is not None)
    expect("new_refuses_existing", "already exists" in refused(lambda: S.new_sandbox(box, None, 4096, "C:\\t", True, "off")))
    expect("new_refuses_bad_input", "without spaces" in refused(
        lambda: S.new_sandbox(work / "x", None, 4096, "C:\\my box", True, "off"))
        and "letters" in refused(lambda: S.new_sandbox(work / "x", "my box", 4096, "C:\\t", True, "off"))
        and "1024" in refused(lambda: S.new_sandbox(work / "x", None, 512, "C:\\t", True, "off")))

    # The reader refuses what Windows Sandbox would skip or cannot start.
    missing = work / "missing.wsb"
    missing.write_text(text.replace(str(box / "stage"), str(work / "nowhere")), encoding="utf-8")
    expect("config_missing_host_refused", "does not exist" in refused(lambda: S.read_config(missing)))
    spaced = work / "spaced.wsb"
    spaced.write_text(text.replace("<SandboxFolder>C:\\t\\stage", "<SandboxFolder>C:\\t\\my stage"), encoding="utf-8")
    expect("config_spaces_refused", "without spaces" in refused(lambda: S.read_config(spaced)))
    variants = {"config_wrong_case_refused": ("<vGPU>Disable</vGPU>", "<VGPU>Disable</VGPU>", "VGPU"),
                "config_processor_refused": ("<Networking>", "<ProcessorCount>2</ProcessorCount><Networking>",
                                             "ProcessorCount"),
                "config_folder_setting_refused": ("<ReadOnly>true</ReadOnly>", "<Readonly>true</Readonly>",
                                                  "MappedFolder/Readonly")}
    for name, (old, new, tag) in variants.items():
        variant = work / f"{name}.wsb"
        variant.write_text(text.replace(old, new, 1), encoding="utf-8")
        reason = refused(lambda: S.read_config(variant))
        expect(name, "skip these settings" in reason and tag in reason, reason)
    expect("off_windows_refused", "only on Windows" in refused(lambda: S.Wsb(windows=False).run(["list"])))

    # A sandbox from the folder: start, wait, connect with the logon command, screenshots, windows and runs.
    evidence = box / "evidence"
    (evidence / S.LOGON_LOG).write_bytes(f"Smart App Control state 1\r\n{S.LOGON_DONE}\r\n".encode("utf-8-sig"))
    an_hour_ago = time.time() - 3600  # an earlier sandbox's log, so the next write has another time
    os.utime(evidence / S.LOGON_LOG, (an_hour_ago, an_hour_ago))
    fake = FakeWsb(evidence, ready_after=2)
    sleeps: list[float] = []
    now = [0.0]

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    controller = S.Controller(box, fake, free_memory=lambda: 30000, sleep=sleeper, clock=lambda: now[0],
                            open_windows=lambda: 0)
    expect("low_memory_refused", "would stay free" in refused(
        lambda: S.Controller(box, FakeWsb(evidence), free_memory=lambda: 10000).start(None, 8)))
    two = work / "two"
    two.mkdir()
    for name in ("a.wsb", "b.wsb"):
        (two / name).write_text(text, encoding="utf-8")
    expect("start_needs_one_config", "2 .wsb files" in refused(lambda: S.Controller(two, FakeWsb(evidence)).start(None, 8)))
    started = controller.start(None, 8)
    expect("start_records_state_in_folder", started["ok"] and started["gpu"] == "Disable"
           and (box / "state" / f"{started['id']}.json").is_file() and started["config"] == str(config.resolve())
           and started["logon_log"] == str(evidence / S.LOGON_LOG) and started["logon_log_before"] is not None
           and fake.calls[-1][:2] == ["start", "--config"] and "<vGPU>Disable</vGPU>" in fake.calls[-1][2])
    expect("second_start_refused", "one at a time" in refused(lambda: controller.start(None, 8)))
    expect("other_folder_has_no_sandbox", "start one from this folder" in refused(
        lambda: S.Controller(work / "kept", fake).exec(None, ["x"], "system", None, 1, 1)))
    waited = controller.wait(None, 60)
    expect("wait_polls", waited["ready"] and waited["tries"] == 3, json.dumps(waited))
    expect("screenshot_needs_session", "run connect first" in failed_with(lambda: controller.screenshot(None, None, 60)))
    fake.session_after, minimized = 1, []
    controller.minimize = lambda: (minimized.append(True), "minimized 1 Windows Sandbox window(s)")[1]
    sleeps.clear()
    stale = failed_with(lambda: controller.connect(None, 20, minimize=True))
    expect("connect_ignores_earlier_logon_log", "did not finish" in stale and sleeps.count(2) >= 5
           and minimized == [True] and "window was minimized" in stale, stale)
    fake.logon = f"logon 2026-01-01T00:00:00\r\nSmart App Control state 0\r\n{S.LOGON_DONE}\r\n"
    fake.session, fake.session_after, minimized[:] = False, 1, []
    connected = controller.connect(None, 60, minimize=True)
    expect("connect_waits_for_session_and_logon", connected["connected"] and connected["tries"] == 2
           and minimized == [True] and fake.launched[-1] == ["connect", "--id", started["id"]]
           and connected["logon"][-2:] == ["Smart App Control state 0", S.LOGON_DONE], json.dumps(connected))
    launches, minimized[:] = len(fake.launched), []
    controller.open_windows = lambda: 1
    again = controller.connect(None, 60, minimize=True)
    controller.open_windows = lambda: 0
    expect("connect_opens_no_second_window", again["connected"] and not again["new_window"]
           and len(fake.launched) == launches and minimized == [True] and connected["new_window"], json.dumps(again))
    shot = controller.screenshot(None, work / "copies" / "desktop.png", 60)
    shot_folder = Path(controller.result(None, shot["run"], 10)["folder"])
    expect("screenshot_png", shot["ok"] and shot["png"] == str(work / "copies" / "desktop.png")
           and (work / "copies" / "desktop.png").read_bytes().startswith(b"\x89PNG") and shot["width"] == 1280
           and (shot_folder / "shot.ps1").is_file() and fake.calls[-1][-1] == "ExistingLogin", json.dumps(shot))
    listed = controller.windows(None, 60)
    expect("windows_finds_dialogs", listed["ok"] and len(listed["windows"]) == 2
           and [item["title"] for item in listed["dialogs"]] == ["python-installer.exe - Bad Image"]
           and fake.calls[-1][-1] == "ExistingLogin", json.dumps(listed))
    fake.one_window = True
    single = controller.windows(None, 60)
    fake.one_window = False
    expect("windows_one_window", len(single["windows"]) == 1 and single["dialogs"] == single["windows"], json.dumps(single))
    steps_file = work / "console-steps.json"
    for bad, why in (("{}", "JSON array"), ('[{"expect": "a"}]', "expect and send"),
                     ('[{"expect": "(", "send": ""}]', "not a regular expression"),
                     ('[{"expect": "a", "send": "", "wait": 1}]', "unknown keys"),
                     ('[{"expect": "a", "send": "", "timeout": 0}]', "above 0")):
        steps_file.write_text(bad, encoding="utf-8")
        said = refused(lambda: controller.console(None, steps_file, ["setup.cmd"], "user", 2, 240, 60, 60))
        expect(f"console_refuses_{why.split()[0]}", why in said, said)
    steps_file.write_text(json.dumps([{"note": "name", "expect": r"Name \[Enter = \w+\] >", "send": "Sample"},
                                      {"expect": "Apply this plan", "send": "y", "timeout": 600}]), encoding="utf-8")
    command = ["cmd.exe", "/d", "/c", "C:\\wsb\\stage\\setup.cmd"]
    answered = controller.console(None, steps_file, command, "user", 2, 240, 60, 60)
    answered_folder = Path(answered["transcript"]).parent
    expect("console_answers_prompts", answered["ok"] and answered["done"] == 2 and answered["exit"] == 0
           and Path(answered["transcript"]).read_text(encoding="utf-8") == "ran cmd.exe /d /c C:\\wsb\\stage\\setup.cmd\n"
           and (answered_folder / "console.ps1").is_file()
           and json.loads((answered_folder / "steps.json").read_text(encoding="utf-8"))[1]["timeout"] == 600
           and "-CommandFile" in (answered_folder / "command.cmd").read_text(encoding="utf-8")
           and fake.calls[-1][-1] == "ExistingLogin", json.dumps(answered))
    fake.console_fails = True
    missed = controller.console(None, steps_file, command, "user", 2, 240, 60, 60)
    fake.console_fails = False
    expect("console_names_missed_step", not missed["ok"] and missed["done"] == 1 and missed["failed"]["step"] == 2,
           json.dumps(missed))
    expect("console_script_text", S.CONSOLE_SCRIPT.isascii() and S.CONSOLE_SCRIPT.count("\n'@\n") == 1
           and "CreatePseudoConsole" in S.CONSOLE_SCRIPT and "ForEach-Object { $_ }" in S.CONSOLE_SCRIPT)
    for name, script, marker in (("shot", S.SHOT_SCRIPT, "$native = '"), ("windows", S.WINDOWS_SCRIPT, "$source = '"),
                                 ("cap", S.CAP_SCRIPT, "$source = '")):
        inner = script.split(marker, 1)[1].split("\n'\n", 1)[0]
        expect(f"{name}_script_quoting", script.isascii() and "'" not in inner)
    sleeps.clear()
    ran = controller.exec(None, ["cmd", "/c", "echo", "hello"], "system", "C:\\t", 60, 4000)
    folder = Path(ran["folder"])
    script, batch = (folder / "run.cmd").read_bytes(), (folder / "command.cmd").read_bytes()
    expect("exec_output", ran["ok"] and ran["exit"] == 0 and "hello from the sandbox" in ran["stdout"]
           and ran["tries"] == 1 and not sleeps and fake.calls[-1][-1] == "System"
           and folder.parent == evidence / "wsbctl", json.dumps(ran))
    expect("exec_cores_job", b"\r\n" in script and b'-File "%~dp0cap.ps1" -Cores 2 -Batch "%~dp0command.cmd"' in script
           and b'cd /d "C:\\t"' in batch and b"cmd /c echo hello" in batch and b"cd /d" not in script
           and b"AssignProcessToJobObject" in (folder / "cap.ps1").read_bytes() and b"0x10" in (folder / "cap.ps1").read_bytes()
           and json.loads((folder / "command.json").read_text(encoding="utf-8"))["cores"] == 2)
    open_run = controller.exec(None, ["cmd", "/c", "echo", "hello"], "system", "C:\\t", 60, 4000, cores=0)
    folder = Path(open_run["folder"])
    script = (folder / "run.cmd").read_bytes()
    expect("exec_without_cores", open_run["ok"] and b'cd /d "C:\\t"' in script
           and b'cmd /c echo hello > "%~dp0stdout.txt"' in script and not (folder / "cap.ps1").exists()
           and not (folder / "command.cmd").exists())
    failed = controller.exec(None, ["fail"], "user", None, 60, 4000)
    expect("exec_failure_and_user", not failed["ok"] and failed["exit"] == 3 and failed["wsb_exit"] == 3
           and fake.calls[-1][-1] == "ExistingLogin")
    again = controller.result(None, ran["run"], 10)
    expect("result_tail", again["exit"] == 0 and len(again["stdout"]) == 10)
    expect("empty_command_refused", "after --" in refused(lambda: controller.exec(None, [], "system", None, 60, 100)))
    expect("negative_cores_refused", "--cores" in refused(lambda: controller.exec(None, ["x"], "system", None, 60, 100, -1)))
    fake.unseen = 1
    retried = controller.exec(None, ["cmd", "/c", "echo", "hello"], "system", None, 60, 4000)
    expect("exec_retries_unseen_run", retried["ok"] and retried["tries"] == 2 and sleeps == [S.FOLDER_CACHE_SECONDS],
           json.dumps(retried))
    fake.unseen, sleeps[:] = 3, []
    lost = controller.exec(None, ["cmd", "/c", "echo", "hello"], "system", None, 60, 4000)
    expect("exec_reports_never_ran", not lost["finished"] and lost["tries"] == 3 and "never ran" in lost["note"]
           and len(sleeps) == 2, json.dumps(lost))

    stopped = controller.stop(None)
    expect("stop", stopped["ok"] and stopped["state"] == "stopped" and not fake.running)
    expect("no_running_state_refused", "give --id" in refused(lambda: controller.exec(None, ["x"], "system", None, 1, 1)))
    parser = S.build_parser()
    expect("folder_defaults", S.sandbox_folder(parser.parse_args(["start", str(config)])) == box
           and S.sandbox_folder(parser.parse_args(["exec", "--folder", str(box), "--", "x"])) == box
           and S.sandbox_folder(parser.parse_args(["status"])) == Path.cwd().resolve())
    expect("operations_listed", set(S.OPERATIONS) == {"operations", "new", "start", "wait", "connect", "screenshot",
                                                    "windows", "console", "exec", "result", "share", "status", "stop"})
    failed_names = [name for name, ok in results if not ok]
    print(f"SUMMARY passed={len(results) - len(failed_names)} failed={len(failed_names)} skipped=0 not-run=0")
    return 1 if failed_names else 0


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
