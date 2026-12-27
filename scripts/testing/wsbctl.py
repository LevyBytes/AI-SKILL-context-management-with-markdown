#!/usr/bin/env python3
r"""Control a throwaway Windows Sandbox for tests: write its .wsb, start it, run commands with their output kept, answer a console program's prompts, take screenshots, list its windows and stop it.

Usage:
  python wsbctl.py operations                        each operation and its arguments, as JSON
  python wsbctl.py new [--folder DIR] [--name NAME] [--memory-mb 4096] [--inside C:\wsb] [--no-network]
                       [--smart-app-control off|on]
  python wsbctl.py start [CONFIG.wsb] [--folder DIR] [--min-free-gb 8]
  python wsbctl.py wait [--folder DIR] [--id ID] [--timeout 300]
  python wsbctl.py connect [--folder DIR] [--id ID] [--minimize] [--timeout 120]
  python wsbctl.py screenshot [--folder DIR] [--id ID] [--out FILE.png] [--timeout 120]
  python wsbctl.py windows [--folder DIR] [--id ID] [--timeout 120]
  python wsbctl.py exec [--folder DIR] [--id ID] [--as system|user] [--cwd DIR] [--cores 2] [--timeout 3600]
                        [--tail 4000] -- <command...>
  python wsbctl.py console --steps STEPS.json [--folder DIR] [--id ID] [--as user|system] [--cores 2] [--columns 240]
                           [--rows 60] [--timeout 3600] -- <command...>
  python wsbctl.py result <run> [--folder DIR] [--id ID] [--tail 4000]
  python wsbctl.py share <host folder> <sandbox folder> [--folder DIR] [--id ID] [--write]
  python wsbctl.py status [--folder DIR] [--id ID]
  python wsbctl.py stop [--folder DIR] [--id ID]
  python wsbctl.py --self-test --work <new folder>

A sandbox folder holds <name>.wsb, stage\ (read only inside the sandbox), evidence\ (the one folder the sandbox can
write) and state\ (this script's records, never mapped). --folder names it and defaults to the current folder; start
with a .wsb file and no --folder uses that file's folder. new writes the .wsb: 4096 MB, no GPU, networking on, no
audio, video, printer or clipboard, and a logon command that turns Smart App Control off inside the sandbox, records its
state in evidence\logon.log and leaves Defender alone; --smart-app-control on only records the state.

Every operation prints one JSON object with "ok" and exits 0 when it worked, 1 when it failed and 2 when it refused its
input. Windows Sandbox's own command, wsb (Windows 11 24H2 and later), does the work; elsewhere the operations that need
it refuse. wsb returns a command's exit status but not its output, so exec writes a batch file into a run folder in
the writable mapped folder, evidence\wsbctl\<run>\, runs it as System or as the signed-in user, and reads stdout.txt,
stderr.txt and exit.txt back on the host. The command is a line of that batch file, so batch rules apply, such as
doubling %. Commands run as the user are elevated, as that user is an administrator.

start reads the configuration with Windows Sandbox's own element names, which are case-sensitive, and refuses a
setting it would skip without a word, such as <VGPU> or a processor count, which Windows Sandbox lacks. Mapped host
folders must exist and sandbox paths may not hold spaces. It refuses while another Windows Sandbox runs, since only one
runs at a time outside Windows Enterprise multi-session, and when free memory would fall under --min-free-gb.

exec holds each command to the last --cores of the sandbox's processors (2; 0 for no limit) with a job object inside
the sandbox, because Windows Sandbox has no processor setting and Windows refuses even an administrator CPU sets on the
host process behind it. Everything the command starts joins the job; work Windows does in its own services, such as
the Windows Installer service, is outside it. The sandbox reads mapped folders through a cache that can hide a run
folder for about 10 seconds; wsb then reports success though nothing ran, so exec waits and runs it again, up to twice.

connect opens the sandbox's desktop window, which signs the user in, and waits until commands run in that session;
--minimize then minimizes the window. While a sandbox window is open, connect opens no other, as a second wsb connect
would open a second window for the same sandbox. Closing the window leaves the sandbox running; stop ends it. When the
logon command writes evidence\logon.log and ends with the line "logon command finished", as the one new writes does,
connect also waits for that line, and fails when it does not come.
screenshot captures the desktop in that session as Print Screen does, even with the window minimized, and windows
lists its visible top-level windows, so a dialog that holds up an installer shows as class #32770.

console runs a console program in a pseudo console in that session, as a terminal would, and answers its prompts from
a steps file: a JSON array of {"note", "expect", "send", "timeout"}. Each step waits up to timeout seconds (120) for
expect, a regular expression in the syntax Python and .NET share, in the output after the previous step's match, with
terminal sequences removed and each run of whitespace made one space; then it types send and Enter. The run folder keeps console.txt, the output as
read, and console.raw.txt, as written; the result names the step that failed. A program still running after the last
step gets 120 seconds to end and is then ended with its child processes.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/test-machines.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
INSIDE = re.compile(r"[A-Za-z]:(\\[A-Za-z0-9._-]+)+")
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
DEFAULT_MEMORY_MB = 4096  # Windows Sandbox's default capacity
LOGON_LOG = "logon.log"
LOGON_DONE = "logon command finished"
SAC_KEY = r"HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy"
# The elements Windows Sandbox reads (its configuration classes go through XmlSerializer, which matches names by case
# and skips any it does not know).
SETTINGS = {"DisplayName", "MappedFolders", "LogonCommand", "vGPU", "Networking", "AudioInput", "VideoInput",
            "PrinterRedirection", "ClipboardRedirection", "MemoryInMB", "ProtectedClient", "SmartCardRedirection",
            "FullScreenMode", "RdpTransport", "RailMode", "TargetDisplay", "RebootSupport", "PersistenceSupport",
            "AccountUser", "AccountPassword", "WorkingDirectory"}
FOLDER_SETTINGS = {"HostFolder", "SandboxFolder", "ReadOnly", "AllowWrite"}
FOLDER_ARG = {"--folder": "the sandbox folder (the current folder)"}
OPERATIONS = {
    "operations": {"args": {}, "does": "list the operations and their arguments"},
    "new": {"args": {**FOLDER_ARG, "--name": "the .wsb file's name (the folder's name)",
                     "--memory-mb": "memory in MB (4096)", "--inside": "where the folders appear in the sandbox (C:\\wsb)",
                     "--no-network": "start without networking",
                     "--smart-app-control": "off (turn it off at logon) or on (keep it; record its state)"},
            "does": "write the .wsb file and make the stage, evidence and state folders"},
    "start": {"args": {"config": "a .wsb file (the folder's one .wsb)", **FOLDER_ARG,
                       "--min-free-gb": "free memory to keep on the host (8)"},
              "does": "start a sandbox; refuses while another runs or when memory is short"},
    "wait": {"args": {**FOLDER_ARG, "--id": "sandbox ID", "--timeout": "seconds (300)"},
             "does": "wait until commands run"},
    "connect": {"args": {**FOLDER_ARG, "--id": "sandbox ID", "--minimize": "minimize the window once the session is open",
                         "--timeout": "seconds to wait for the session and the logon command (120)"},
                "does": "open the sandbox desktop, which signs the user in; opens no second window"},
    "screenshot": {"args": {**FOLDER_ARG, "--id": "sandbox ID", "--out": "also copy the PNG to this host file",
                            "--timeout": "seconds (120)"},
                   "does": "capture the sandbox desktop as a PNG; needs the session connect opens"},
    "windows": {"args": {**FOLDER_ARG, "--id": "sandbox ID", "--timeout": "seconds (120)"},
                "does": "list the visible windows in the user's session; dialogs have class #32770"},
    "console": {"args": {**FOLDER_ARG, "--id": "sandbox ID",
                         "--steps": "the steps file, a JSON array of {note, expect, send, timeout}",
                         "--as": "user (the default) or system",
                         "--cores": "processors the program may keep busy (2; 0 for no limit)",
                         "--columns": "console width (240)", "--rows": "console height (60)",
                         "--timeout": "seconds for the whole run (3600)", "command": "the program's command line, after --"},
                "does": "run a console program in a pseudo console and answer its prompts; keeps what it printed"},
    "exec": {"args": {**FOLDER_ARG, "--id": "sandbox ID", "--as": "system or user", "--cwd": "folder in the sandbox",
                      "--cores": "processors the command may keep busy (2; 0 for no limit)",
                      "--timeout": "seconds (3600)", "--tail": "characters of output to print (4000)",
                      "command": "the command line, after --"},
             "does": "run a command; keeps stdout, stderr and the exit status in a run folder"},
    "result": {"args": {"run": "run name from exec", **FOLDER_ARG, "--id": "sandbox ID"},
               "does": "read a run's output again"},
    "share": {"args": {"host": "host folder", "sandbox": "folder in the sandbox", **FOLDER_ARG, "--id": "sandbox ID",
                       "--write": "let the sandbox write"}, "does": "share another host folder"},
    "status": {"args": {**FOLDER_ARG, "--id": "sandbox ID"},
               "does": "the recorded state and whether wsb lists it as running"},
    "stop": {"args": {**FOLDER_ARG, "--id": "sandbox ID"}, "does": "stop the sandbox"},
}


class Refused(Exception):
    """Input that cannot work; exit status 2."""


class Failed(Exception):
    """An operation that did not work; exit status 1."""


@dataclass
class Mapped:
    host: Path
    sandbox: str
    read_only: bool


@dataclass
class Config:
    text: str
    memory_mb: int
    gpu: str
    networking: str
    mapped: list[Mapped]
    logon_log: Path | None  # evidence\logon.log on the host, when the logon command writes it

    @property
    def writable(self) -> Mapped | None:
        return next((folder for folder in self.mapped if not folder.read_only), None)


def child(element: ET.Element, name: str) -> ET.Element | None:
    """The child element named exactly name, matched by case as Windows Sandbox matches it."""
    return next((item for item in element if item.tag == name), None)


def skipped(element: ET.Element, known: set[str]) -> list[str]:
    return [item.tag for item in element if isinstance(item.tag, str) and item.tag not in known]


def read_config(path: Path) -> Config:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise Refused(f"{path} is not a readable .wsb file: {exc}") from exc
    if root.tag != "Configuration":
        raise Refused(f"{path} must hold one <Configuration> element")
    folders = child(root, "MappedFolders")
    unknown = skipped(root, SETTINGS)
    for entry in (folders if folders is not None else []):
        unknown += [f"MappedFolder/{tag}" for tag in skipped(entry, FOLDER_SETTINGS)]
    if unknown:
        raise Refused(f"Windows Sandbox would skip these settings without a word, so the sandbox would not run as the "
                      f"file says: {', '.join(unknown)}. Names are case-sensitive (vGPU, MemoryInMB); there is no "
                      f"processor setting")
    memory = child(root, "MemoryInMB")
    try:
        memory_mb = int(memory.text.strip()) if memory is not None and memory.text else DEFAULT_MEMORY_MB
    except ValueError as exc:
        raise Refused(f"MemoryInMB must be a whole number of megabytes: {memory.text!r}") from exc
    gpu = child(root, "vGPU")
    networking = child(root, "Networking")
    mapped: list[Mapped] = []
    for entry in (folders if folders is not None else []):
        host_element, sandbox_element = child(entry, "HostFolder"), child(entry, "SandboxFolder")
        read_only = child(entry, "ReadOnly")
        if host_element is None or not (host_element.text or "").strip():
            raise Refused("each MappedFolder needs a HostFolder")
        host = Path(host_element.text.strip())
        if not host.is_dir():
            raise Refused(f"mapped host folder does not exist, so the sandbox would not start: {host}")
        sandbox = (sandbox_element.text or "").strip() if sandbox_element is not None else ""
        if not sandbox or " " in sandbox:
            raise Refused(f"give each mapped folder a SandboxFolder path without spaces: {host}")
        mapped.append(Mapped(host, sandbox, (read_only is not None and (read_only.text or "").strip().lower() == "true")))
    logon = child(root, "LogonCommand")
    command = child(logon, "Command") if logon is not None else None
    command_text = (command.text or "") if command is not None else ""
    writable = next((folder for folder in mapped if not folder.read_only), None)
    logon_log = None
    if writable is not None and LOGON_DONE in command_text \
            and f"{writable.sandbox.rstrip(chr(92))}\\{LOGON_LOG}".lower() in command_text.lower():
        logon_log = writable.host / LOGON_LOG
    return Config(ET.tostring(root, encoding="unicode"), memory_mb,
                  (gpu.text or "Default").strip() if gpu is not None else "Default",
                  (networking.text or "Default").strip() if networking is not None else "Default", mapped, logon_log)


def logon_command(evidence_inside: str, smart_app_control: str) -> str:
    """The sandbox's logon command. With "off" it turns Smart App Control off inside the sandbox: the policy value set to
    0, then CiTool -r to refresh the policy, which takes effect without a restart. Plain CiTool -r ends with "Press
    Enter to Continue" and waits on its hidden console forever, so it runs with -json, which skips the prompt, and gets
    60 seconds at most. Either way the command records the state in evidence\\logon.log and ends with LOGON_DONE, which
    connect waits for. Defender is left alone."""
    log = f"{evidence_inside}\\{LOGON_LOG}"
    append = "| Out-File -FilePath $log -Append -Encoding UTF8"
    parts = [f"$log = '{log}'", f"('logon ' + (Get-Date -Format s)) | Out-File -FilePath $log -Encoding UTF8"]
    if smart_app_control == "off":
        parts += [f"reg.exe add '{SAC_KEY}' /v VerifiedAndReputablePolicyState /t REG_DWORD /d 0 /f {append}",
                  "$p = Start-Process -FilePath (Join-Path $env:windir 'System32\\CiTool.exe') -ArgumentList '-r','-json' "
                  "-PassThru -WindowStyle Hidden",
                  "$null = $p.Handle",
                  f"if ($p.WaitForExit(60000)) {{ ('CiTool exit ' + $p.ExitCode) {append} }} "
                  f"else {{ $p.Kill(); 'CiTool did not finish within 60 seconds and was ended' {append} }}"]
    parts += ["('Smart App Control state ' + (Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\CI\\Policy')"
              f".VerifiedAndReputablePolicyState) {append}", f"'{LOGON_DONE}' {append}"]
    return 'powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "' + "; ".join(parts) + '"'


def new_sandbox(folder: Path, name: str | None, memory_mb: int, inside: str, networking: bool,
                smart_app_control: str) -> dict[str, Any]:
    """Write <folder>/<name>.wsb and make stage, evidence and state beside it."""
    folder = folder.resolve()
    name = name or folder.name
    if not NAME.fullmatch(name):
        raise Refused(f"the sandbox name takes letters, digits, '.', '_' and '-': {name!r}")
    inside = inside.rstrip("\\")
    if not INSIDE.fullmatch(inside):
        raise Refused(f"--inside must be a folder such as C:\\wsb, without spaces: {inside!r}")
    if memory_mb < 1024:
        raise Refused(f"--memory-mb is the sandbox's memory in megabytes, 1024 or more: {memory_mb}")
    config = folder / f"{name}.wsb"
    if config.exists():
        raise Refused(f"{config} already exists; edit it by hand, or give another --name")
    for part in ("stage", "evidence", "state"):
        (folder / part).mkdir(parents=True, exist_ok=True)
    root = ET.Element("Configuration")
    root.append(ET.Comment(
        f" Written by wsbctl.py new: a throwaway Windows Sandbox for tests. stage is read only inside it, at {inside}\\stage;"
        f" evidence, at {inside}\\evidence, is the one folder it can write; state beside them is wsbctl's own and is not"
        " mapped. No GPU, audio, video, printer or clipboard. The logon command "
        + ("turns Smart App Control off inside this sandbox only, as it blocks unsigned installer files, and records"
           if smart_app_control == "off" else "records")
        + " its state in evidence\\logon.log. Defender stays on. Element names are case-sensitive. "))
    logon = ET.SubElement(root, "LogonCommand")
    ET.SubElement(logon, "Command").text = logon_command(f"{inside}\\evidence", smart_app_control)
    for tag, value in (("MemoryInMB", str(memory_mb)), ("vGPU", "Disable"),
                       ("Networking", "Enable" if networking else "Disable"), ("AudioInput", "Disable"),
                       ("VideoInput", "Disable"), ("PrinterRedirection", "Disable"),
                       ("ClipboardRedirection", "Disable"), ("ProtectedClient", "Disable")):
        ET.SubElement(root, tag).text = value
    folders = ET.SubElement(root, "MappedFolders")
    for part, read_only in (("stage", True), ("evidence", False)):
        entry = ET.SubElement(folders, "MappedFolder")
        ET.SubElement(entry, "HostFolder").text = str(folder / part)
        ET.SubElement(entry, "SandboxFolder").text = f"{inside}\\{part}"
        ET.SubElement(entry, "ReadOnly").text = "true" if read_only else "false"
    ET.indent(root)
    config.write_text(ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8", newline="\n")
    return {"ok": True, "config": str(config), "stage": str(folder / "stage"), "evidence": str(folder / "evidence"),
            "inside": {"stage": f"{inside}\\stage", "evidence": f"{inside}\\evidence"}, "memory_mb": memory_mb,
            "networking": "Enable" if networking else "Disable", "smart_app_control": smart_app_control}


class Wsb:
    """Runs wsb.exe without a console window."""

    def __init__(self, windows: bool | None = None) -> None:
        self.windows = os.name == "nt" if windows is None else windows
        local = os.environ.get("LOCALAPPDATA", "")
        self.exe = shutil.which("wsb") or (str(Path(local) / "Microsoft" / "WindowsApps" / "wsb.exe") if local else "wsb")

    def check(self) -> None:
        if not self.windows:
            raise Refused("Windows Sandbox runs only on Windows: Windows 11 Pro, Enterprise or Education with the "
                          "feature turned on, 24H2 or newer for its wsb command")

    def run(self, args: list[str], timeout: float = 120) -> subprocess.CompletedProcess:
        self.check()
        try:
            return subprocess.run([self.exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=timeout, creationflags=CREATE_NO_WINDOW)
        except FileNotFoundError as exc:
            raise Failed(f"wsb.exe was not found ({self.exe}); Windows Sandbox's wsb command needs Windows 11 24H2 "
                         f"or newer and the Windows Sandbox feature") from exc

    def launch(self, args: list[str], log: Path, timeout: float) -> int:
        """Run wsb with its output in a file, not a pipe, and outside this process's job where Windows allows it: the
        window wsb connect opens inherits wsb's handles, so a pipe would stay open as long as the window, and the window
        must outlive the command that opened it."""
        self.check()
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("wb") as handle:
            for flags in (CREATE_NO_WINDOW | CREATE_BREAKAWAY_FROM_JOB, CREATE_NO_WINDOW):
                try:
                    process = subprocess.Popen([self.exe, *args], stdin=subprocess.DEVNULL, stdout=handle,
                                               stderr=subprocess.STDOUT, creationflags=flags)
                    break
                except FileNotFoundError as exc:
                    raise Failed(f"wsb.exe was not found ({self.exe})") from exc
                except OSError:
                    if not flags & CREATE_BREAKAWAY_FROM_JOB:
                        raise  # the job refuses breakaway only on the first try; any other error stands
            return process.wait(timeout=timeout)


def sandbox_windows() -> list[int]:
    """The visible top-level windows of WindowsSandboxRemoteSession.exe, the sandbox's desktop window, minimized ones
    included; no other process's windows are counted. Empty off Windows."""
    if os.name != "nt":
        return []
    import ctypes.wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wt.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.GetWindow.argtypes, user32.GetWindow.restype = [wt.HWND, wt.UINT], wt.HWND
    kernel32.OpenProcess.argtypes, kernel32.OpenProcess.restype = [wt.DWORD, wt.BOOL, wt.DWORD], wt.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    names: dict[int, str] = {}

    def process_name(pid: int) -> str:
        if pid not in names:
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            path = ctypes.create_unicode_buffer(1024)
            size = wt.DWORD(len(path))
            ok = handle and kernel32.QueryFullProcessImageNameW(wt.HANDLE(handle), 0, path, ctypes.byref(size))
            if handle:
                kernel32.CloseHandle(wt.HANDLE(handle))
            names[pid] = Path(path.value).name.lower() if ok else ""
        return names[pid]

    found: list[int] = []

    def visit(window: int, _: int) -> bool:
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
        if (user32.IsWindowVisible(window) and not user32.GetWindow(window, 4)  # GW_OWNER
                and process_name(pid.value) == "windowssandboxremotesession.exe"):
            found.append(window)
        return True

    user32.EnumWindows(callback_type(visit), 0)
    return found


def count_sandbox_windows() -> int:
    return len(sandbox_windows())


def minimize_sandbox_window(wait_seconds: float = 30) -> str:
    """Minimize the sandbox's desktop windows once there is one; no other process's windows are touched."""
    import ctypes.wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    deadline = time.monotonic() + wait_seconds
    while True:
        found = sandbox_windows()
        if found:
            for window in found:
                user32.ShowWindow(window, 6)  # SW_MINIMIZE
            return f"minimized {len(found)} Windows Sandbox window(s)"
        if time.monotonic() >= deadline:
            return f"no Windows Sandbox window appeared within {wait_seconds} seconds"
        time.sleep(1)


def free_memory_mb() -> int:
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("available", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong),
                    ("page_available", ctypes.c_ulonglong), ("virtual_total", ctypes.c_ulonglong),
                    ("virtual_available", ctypes.c_ulonglong), ("extended", ctypes.c_ulonglong)]
    status = Status()
    status.length = ctypes.sizeof(Status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return int(status.available // (1024 * 1024))


UNSEEN_RETRIES = 2  # runs again when a run left no files because the sandbox did not see its folder yet
FOLDER_CACHE_SECONDS = 11  # the sandbox's cache of mapped folder listings lasts about 10 seconds
# Written into a run folder as cap.ps1 when exec has --cores: it joins a new job object allowed only the last $Cores
# processors, then runs command.cmd, whose processes all join the job.
CAP_SCRIPT = r"""# wsbctl: run command.cmd in a job object held to the last -Cores of the sandbox's processors. Everything the
# command starts joins the job, so it can keep at most that many processors busy. job.txt records the mask.
param([Parameter(Mandatory)][int]$Cores, [Parameter(Mandatory)][string]$Batch)
$ErrorActionPreference = 'Stop'
$source = '
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class WsbctlJob {
    [StructLayout(LayoutKind.Sequential)]
    struct BasicLimit {
        public long PerProcessUserTimeLimit; public long PerJobUserTimeLimit; public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize; public UIntPtr MaximumWorkingSetSize; public uint ActiveProcessLimit;
        public UIntPtr Affinity; public uint PriorityClass; public uint SchedulingClass;
    }
    [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr CreateJobObjectW(IntPtr attributes, IntPtr name);
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool SetInformationJobObject(IntPtr job, int infoClass, ref BasicLimit info, int length);
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
    public static ulong Join(int cores, int processors) {
        ulong mask = (cores >= 64 ? ulong.MaxValue : ((1UL << cores) - 1)) << (processors - cores);
        IntPtr job = CreateJobObjectW(IntPtr.Zero, IntPtr.Zero);
        if (job == IntPtr.Zero) throw new Win32Exception();
        BasicLimit limit = new BasicLimit();
        limit.LimitFlags = 0x10;  // JOB_OBJECT_LIMIT_AFFINITY
        limit.Affinity = new UIntPtr(mask);
        if (!SetInformationJobObject(job, 2, ref limit, Marshal.SizeOf(typeof(BasicLimit)))) throw new Win32Exception();
        if (!AssignProcessToJobObject(job, GetCurrentProcess())) throw new Win32Exception();
        return mask;  // the job lives as long as any process in it
    }
}
'
Add-Type -TypeDefinition $source
$processors = [Math]::Min([Environment]::ProcessorCount, 64)
$take = [Math]::Min($Cores, $processors)
$mask = [WsbctlJob]::Join($take, $processors)
$note = '{0} of {1} processors, mask 0x{2:X}' -f $take, $processors, $mask
Set-Content -LiteralPath (Join-Path (Split-Path -Parent $Batch) 'job.txt') -Value $note -Encoding ASCII
& cmd.exe /d /c $Batch
exit $LASTEXITCODE
"""
# Written into a run folder as shot.ps1 by screenshot, and run in the user's session: it hides its own console, copies
# the whole desktop as Print Screen does, and prints the size and how many colours a 32 by 32 grid of samples found.
SHOT_SCRIPT = r"""# wsbctl: capture the sandbox desktop to a PNG, as Print Screen does, from the signed-in user's session.
param([Parameter(Mandatory)][string]$Out)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$native = '
[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
[DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr window, int show);
'
Add-Type -Name Native -Namespace WsbctlShot -MemberDefinition $native
[void][WsbctlShot.Native]::SetProcessDPIAware()
$console = [WsbctlShot.Native]::GetConsoleWindow()
if ($console -ne [IntPtr]::Zero) { [void][WsbctlShot.Native]::ShowWindow($console, 0); Start-Sleep -Milliseconds 300 }
$bounds = [System.Windows.Forms.SystemInformation]::VirtualScreen
$bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.CopyFromScreen($bounds.Left, $bounds.Top, 0, 0, $bitmap.Size)
$colours = @{}
$stepX = [Math]::Max(1, [int]($bitmap.Width / 32))
$stepY = [Math]::Max(1, [int]($bitmap.Height / 32))
for ($x = 0; $x -lt $bitmap.Width; $x += $stepX) {
    for ($y = 0; $y -lt $bitmap.Height; $y += $stepY) { $colours[$bitmap.GetPixel($x, $y).ToArgb()] = $true }
}
$bitmap.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
$graphics.Dispose()
$bitmap.Dispose()
[ordered]@{ width = $bounds.Width; height = $bounds.Height; colours = $colours.Count; blank = ($colours.Count -le 1) } | ConvertTo-Json -Compress
"""
# Written into a run folder as windows.ps1 by windows, and run in the user's session: one JSON array of the visible
# top-level windows, each with its title, class and owning process, leaving out the script's own console. The windows
# are listed in C#, because Windows PowerShell 5.1's ConvertTo-Json fails on objects made inside a script block that
# runs as a Windows callback.
WINDOWS_SCRIPT = r"""# wsbctl: list the visible top-level windows of the signed-in user's session as JSON.
$ErrorActionPreference = 'Stop'
$source = '
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class WsbctlWindows {
    delegate bool EnumProc(IntPtr window, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc callback, IntPtr data);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr window, StringBuilder text, int size);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr window, StringBuilder text, int size);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("kernel32.dll")] static extern IntPtr GetConsoleWindow();
    public static string[] Visible() {
        IntPtr own = GetConsoleWindow();
        List<string> found = new List<string>();
        EnumWindows(delegate (IntPtr window, IntPtr data) {
            if (window != own && IsWindowVisible(window)) {
                StringBuilder title = new StringBuilder(512);
                StringBuilder name = new StringBuilder(256);
                GetWindowText(window, title, 512);
                GetClassName(window, name, 256);
                uint process;
                GetWindowThreadProcessId(window, out process);
                found.Add(process + "\t" + name + "\t" + title);
            }
            return true;
        }, IntPtr.Zero);
        return found.ToArray();
    }
}
'
Add-Type -TypeDefinition $source
$found = foreach ($line in [WsbctlWindows]::Visible()) {
    $parts = $line.Split([char]9, 3)
    $process = Get-Process -Id ([int]$parts[0]) -ErrorAction SilentlyContinue
    $name = ''
    if ($process) { $name = $process.ProcessName }
    [pscustomobject]@{ title = $parts[2]; class = $parts[1]; process = $name; pid = [int]$parts[0] }
}
ConvertTo-Json -InputObject @($found) -Compress
"""

CONSOLE_SCRIPT = r"""# wsbctl: run a console program in a pseudo console (ConPTY), as a terminal would, and answer its prompts from the
# steps file. Writes <Out>.raw.txt as the program wrote it and <Out>.txt without terminal sequences; prints a summary.
param([string]$Steps, [string]$CommandFile, [string]$Out, [int]$Columns = 240, [int]$Rows = 60, [int]$ExitTimeout = 120)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32.SafeHandles;

namespace WsbctlConsole {
    public sealed class PseudoConsole : IDisposable {
        [StructLayout(LayoutKind.Sequential)]
        struct COORD { public short X; public short Y; }

        [StructLayout(LayoutKind.Sequential)]
        struct STARTUPINFO {
            public int cb; public IntPtr lpReserved; public IntPtr lpDesktop; public IntPtr lpTitle;
            public int dwX; public int dwY; public int dwXSize; public int dwYSize;
            public int dwXCountChars; public int dwYCountChars; public int dwFillAttribute; public int dwFlags;
            public short wShowWindow; public short cbReserved2; public IntPtr lpReserved2;
            public IntPtr hStdInput; public IntPtr hStdOutput; public IntPtr hStdError;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct STARTUPINFOEX { public STARTUPINFO StartupInfo; public IntPtr lpAttributeList; }

        [StructLayout(LayoutKind.Sequential)]
        struct PROCESS_INFORMATION { public IntPtr hProcess; public IntPtr hThread; public int dwProcessId; public int dwThreadId; }

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern int CreatePseudoConsole(COORD size, SafeFileHandle input, SafeFileHandle output, uint flags, out IntPtr console);
        [DllImport("kernel32.dll")]
        static extern void ClosePseudoConsole(IntPtr console);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool CreatePipe(out SafeFileHandle read, out SafeFileHandle write, IntPtr attributes, int size);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool InitializeProcThreadAttributeList(IntPtr list, int count, int flags, ref IntPtr size);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool UpdateProcThreadAttribute(IntPtr list, uint flags, IntPtr attribute, IntPtr value, IntPtr size,
            IntPtr previous, IntPtr returned);
        [DllImport("kernel32.dll")]
        static extern void DeleteProcThreadAttributeList(IntPtr list);
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern bool CreateProcessW(string application, StringBuilder commandLine, IntPtr processAttributes,
            IntPtr threadAttributes, bool inheritHandles, uint flags, IntPtr environment, string directory,
            ref STARTUPINFOEX startupInfo, out PROCESS_INFORMATION information);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool GetExitCodeProcess(IntPtr process, out uint code);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool CloseHandle(IntPtr handle);

        IntPtr console = IntPtr.Zero;
        IntPtr attributes = IntPtr.Zero;
        PROCESS_INFORMATION process;
        FileStream input;
        FileStream output;
        Thread reader;
        readonly StringBuilder text = new StringBuilder();
        readonly object gate = new object();

        public int ProcessId { get { return process.dwProcessId; } }

        public PseudoConsole(string commandLine, short columns, short rows, string directory) {
            SafeFileHandle inputRead, inputWrite, outputRead, outputWrite;
            if (!CreatePipe(out inputRead, out inputWrite, IntPtr.Zero, 0) || !CreatePipe(out outputRead, out outputWrite, IntPtr.Zero, 0))
                throw new InvalidOperationException("CreatePipe failed with " + Marshal.GetLastWin32Error());
            COORD size;
            size.X = columns;
            size.Y = rows;
            int made = CreatePseudoConsole(size, inputRead, outputWrite, 0, out console);
            if (made != 0) throw new InvalidOperationException("CreatePseudoConsole failed with 0x" + made.ToString("X8"));
            inputRead.Dispose();   // the pseudo console keeps its own copies of these two ends
            outputWrite.Dispose();
            IntPtr listSize = IntPtr.Zero;
            InitializeProcThreadAttributeList(IntPtr.Zero, 1, 0, ref listSize);
            attributes = Marshal.AllocHGlobal(listSize);
            if (!InitializeProcThreadAttributeList(attributes, 1, 0, ref listSize))
                throw new InvalidOperationException("InitializeProcThreadAttributeList failed with " + Marshal.GetLastWin32Error());
            if (!UpdateProcThreadAttribute(attributes, 0, (IntPtr)0x00020016, console, (IntPtr)IntPtr.Size, IntPtr.Zero, IntPtr.Zero))
                throw new InvalidOperationException("UpdateProcThreadAttribute failed with " + Marshal.GetLastWin32Error());
            STARTUPINFOEX info = new STARTUPINFOEX();
            info.StartupInfo.cb = Marshal.SizeOf(typeof(STARTUPINFOEX));
            info.StartupInfo.dwFlags = 0x00000100;  // STARTF_USESTDHANDLES with none: never this script's redirected output
            info.lpAttributeList = attributes;
            if (!CreateProcessW(null, new StringBuilder(commandLine), IntPtr.Zero, IntPtr.Zero, false, 0x00080000, IntPtr.Zero,
                    directory, ref info, out process))
                throw new InvalidOperationException("CreateProcess failed with " + Marshal.GetLastWin32Error());
            input = new FileStream(inputWrite, FileAccess.Write);
            output = new FileStream(outputRead, FileAccess.Read);
            reader = new Thread(Read);
            reader.IsBackground = true;
            reader.Start();
        }

        void Read() {
            Decoder decoder = Encoding.UTF8.GetDecoder();
            byte[] buffer = new byte[8192];
            char[] chars = new char[16384];
            try {
                int count;
                while ((count = output.Read(buffer, 0, buffer.Length)) > 0) {
                    int made = decoder.GetChars(buffer, 0, count, chars, 0);
                    lock (gate) { text.Append(chars, 0, made); }
                }
            } catch (IOException) {
            } catch (ObjectDisposedException) {
            }
        }

        public string Text() { lock (gate) { return text.ToString(); } }

        public void Send(string value) {
            byte[] bytes = Encoding.UTF8.GetBytes(value);
            input.Write(bytes, 0, bytes.Length);
            input.Flush();
        }

        public bool WaitForExit(int milliseconds) { return WaitForSingleObject(process.hProcess, (uint)milliseconds) == 0; }

        public int ExitCode() {
            uint code;
            GetExitCodeProcess(process.hProcess, out code);
            return unchecked((int)code);
        }

        public void Dispose() {
            if (console != IntPtr.Zero) { ClosePseudoConsole(console); console = IntPtr.Zero; }
            if (reader != null) reader.Join(5000);
            if (input != null) input.Dispose();
            if (output != null) output.Dispose();
            if (attributes != IntPtr.Zero) { DeleteProcThreadAttributeList(attributes); Marshal.FreeHGlobal(attributes); attributes = IntPtr.Zero; }
            if (process.hProcess != IntPtr.Zero) { CloseHandle(process.hProcess); CloseHandle(process.hThread); process.hProcess = IntPtr.Zero; }
        }

        // What a person would read: a cursor move forward becomes spaces, a cursor placement a new line, and the other
        // terminal sequences go.
        public static string Plain(string value) {
            value = Regex.Replace(value, "\x1b\\[(\\d*)C", delegate (Match m) {
                int count = m.Groups[1].Value.Length == 0 ? 1 : int.Parse(m.Groups[1].Value);
                return new string(' ', Math.Max(1, count));
            });
            value = Regex.Replace(value, "\x1b\\[\\d*(;\\d*)?[Hf]", "\n");
            value = Regex.Replace(value, "\x1b\\][^\x07\x1b]*(\x07|\x1b\\\\)", "");
            value = Regex.Replace(value, "\x1b\\[[0-?]*[ -/]*[@-~]", "");
            value = Regex.Replace(value, "\x1b[@-Z\\\\-_]", "");
            return value.Replace("\r\n", "\n").Replace("\r", "\n");
        }

        public static string Flat(string plain) { return Regex.Replace(plain, "\\s+", " "); }
    }
}
'@

function Write-Utf8([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding $false))
}

$started = Get-Date
# Windows PowerShell 5.1's ConvertFrom-Json writes a JSON array down the pipeline as one object; ForEach-Object takes it apart.
$plan = @(Get-Content -LiteralPath $Steps -Raw -Encoding UTF8 | ConvertFrom-Json | ForEach-Object { $_ })
$command = (Get-Content -LiteralPath $CommandFile -Raw -Encoding UTF8).Trim()
$log = New-Object System.Collections.Generic.List[object]
$failed = $null
$problem = $null
$session = $null
$ended = $false
$exit = $null
$raw = ''
$position = 0
try {
    $session = New-Object WsbctlConsole.PseudoConsole -ArgumentList $command, ([int16]$Columns), ([int16]$Rows), (Get-Location).Path
    for ($index = 0; $index -lt $plan.Count; $index++) {
        $step = $plan[$index]
        $timeout = 120
        if ($step.PSObject.Properties['timeout']) { $timeout = [double]$step.timeout }
        $note = ''
        if ($step.PSObject.Properties['note']) { $note = [string]$step.note }
        $pattern = New-Object System.Text.RegularExpressions.Regex -ArgumentList ([string]$step.expect)
        $deadline = (Get-Date).AddSeconds($timeout)
        $match = $null
        while ($true) {
            $flat = [WsbctlConsole.PseudoConsole]::Flat([WsbctlConsole.PseudoConsole]::Plain($session.Text()))
            $found = $pattern.Match($flat, [Math]::Min($position, $flat.Length))
            if ($found.Success) { $match = $found; break }
            if ($session.WaitForExit(0) -or (Get-Date) -ge $deadline) { break }
            Start-Sleep -Milliseconds 250
        }
        if (-not $match) {
            $why = 'it did not appear within ' + $timeout + ' seconds'
            if ($session.WaitForExit(0)) { $why = 'the program ended first' }
            $failed = [ordered]@{ step = $index + 1; note = $note; expect = [string]$step.expect; why = $why }
            break
        }
        $position = $match.Index + $match.Length
        Start-Sleep -Milliseconds 300   # lets the prompt finish before the reply is typed
        $session.Send([string]$step.send + "`r")
        $log.Add([ordered]@{ step = $index + 1; note = $note; seconds = [math]::Round(((Get-Date) - $started).TotalSeconds, 1) })
    }
    if (-not $failed) { $ended = $session.WaitForExit($ExitTimeout * 1000) }
} catch {
    $problem = $_.Exception.Message
} finally {
    if ($session) {
        if (-not $session.WaitForExit(0)) {
            Start-Process -FilePath (Join-Path $env:windir 'System32\taskkill.exe') -ArgumentList '/PID', $session.ProcessId, '/T', '/F' -WindowStyle Hidden -Wait
            [void]$session.WaitForExit(10000)
        }
        $exit = $session.ExitCode()
        $session.Dispose()
        $raw = $session.Text()
    }
}
Write-Utf8 ($Out + '.raw.txt') $raw
$plain = [WsbctlConsole.PseudoConsole]::Plain($raw)
Write-Utf8 ($Out + '.txt') $plain
$tail = $plain
if ($tail.Length -gt 1500) { $tail = $tail.Substring($tail.Length - 1500) }
$summary = [ordered]@{
    ok = ($null -eq $failed -and $null -eq $problem -and $ended); steps = $plan.Count; done = $log.Count; exit = $exit
    ended = $ended; seconds = [math]::Round(((Get-Date) - $started).TotalSeconds, 1); failed = $failed; problem = $problem
    log = $log.ToArray(); tail = $tail
}
Write-Output ($summary | ConvertTo-Json -Depth 5 -Compress)
"""

CONSOLE_STEP_KEYS = {"note", "expect", "send", "timeout"}


def load_console_steps(path: Path) -> list[dict[str, Any]]:
    """The steps console answers prompts from: a JSON array of objects with expect and send, and optionally note and
    timeout. expect is checked with Python's re, so it must use the syntax Python and .NET share."""
    try:
        steps = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Refused(f"cannot read the steps file {path}: {exc}") from exc
    if not isinstance(steps, list) or not steps:
        raise Refused("the steps file must hold a JSON array of steps")
    for number, step in enumerate(steps, 1):
        if not isinstance(step, dict) or not isinstance(step.get("expect"), str) or not isinstance(step.get("send"), str):
            raise Refused(f"step {number} needs expect and send, both text")
        unknown = sorted(set(step) - CONSOLE_STEP_KEYS)
        if unknown:
            raise Refused(f"step {number} has unknown keys: {', '.join(unknown)}")
        timeout = step.get("timeout", 120)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise Refused(f"step {number}: timeout is a number of seconds above 0")
        try:
            re.compile(step["expect"])
        except re.error as exc:
            raise Refused(f"step {number}: expect is not a regular expression: {exc}") from exc
    return steps


class Controller:
    def __init__(self, folder: Path, wsb: Wsb | None = None, free_memory: Callable[[], int] = free_memory_mb,
                 sleep: Callable[[float], None] = time.sleep, minimize: Callable[[], str] = minimize_sandbox_window,
                 clock: Callable[[], float] = time.monotonic,
                 open_windows: Callable[[], int] = count_sandbox_windows) -> None:
        self.folder = folder
        self.state_dir = folder / "state"
        self.wsb = wsb or Wsb()
        self.free_memory = free_memory
        self.sleep = sleep
        self.minimize = minimize
        self.clock = clock
        self.open_windows = open_windows

    # -------------------------------------------------------------- state
    def running_ids(self) -> list[str]:
        done = self.wsb.run(["list", "--raw"])
        if done.returncode != 0:
            raise Failed(f"wsb list failed: {(done.stderr or done.stdout).strip()[:400]}")
        return sorted(set(GUID.findall(done.stdout)))

    def state_path(self, sandbox_id: str) -> Path:
        return self.state_dir / f"{sandbox_id}.json"

    def load(self, sandbox_id: str | None) -> dict[str, Any]:
        if sandbox_id is None:
            running = [path for path in sorted(self.state_dir.glob("*.json"))
                       if json.loads(path.read_text(encoding="utf-8")).get("state") == "running"]
            if len(running) != 1:
                raise Refused(f"{len(running)} sandboxes are recorded as running in {self.state_dir}; start one from "
                              f"this folder, name the folder with --folder, or give --id")
            return json.loads(running[0].read_text(encoding="utf-8"))
        path = self.state_path(sandbox_id)
        if not path.is_file():
            raise Refused(f"no state file for sandbox {sandbox_id} in {self.state_dir}")
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self, state: dict[str, Any]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        path = self.state_path(state["id"])
        # A new name each time, so that nothing already there, such as a link that leads elsewhere, is written to.
        temporary = path.with_name(f"{path.name}.{os.urandom(4).hex()}.tmp")
        handle = open(temporary, "x", encoding="utf-8", newline="\n")   # before the try: a file that is there already is not this call's to delete
        try:
            with handle:
                handle.write(json.dumps(state, indent=1) + "\n")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    # -------------------------------------------------------------- operations
    def start(self, config_path: Path | None, min_free_gb: float) -> dict[str, Any]:
        if config_path is None:
            found = sorted(self.folder.glob("*.wsb"))
            if len(found) != 1:
                raise Refused(f"{len(found)} .wsb files are in {self.folder}; name the one to start")
            config_path = found[0]
        config = read_config(config_path)
        if self.running_ids():
            raise Refused("a Windows Sandbox is already running, and Windows Sandbox allows one at a time on this "
                          "edition; stop it first")
        free = self.free_memory()
        if free - config.memory_mb < min_free_gb * 1024:
            raise Refused(f"{free} MB of memory is free; after the sandbox's {config.memory_mb} MB, less than "
                          f"{min_free_gb} GB would stay free for the host")
        before = config.logon_log.stat().st_mtime_ns if config.logon_log and config.logon_log.is_file() else None
        done = self.wsb.run(["start", "--config", config.text, "--raw"], timeout=300)
        ids = GUID.findall(done.stdout or "")
        if done.returncode != 0 or not ids:
            raise Failed(f"wsb start failed with {done.returncode}: {((done.stderr or '') + (done.stdout or '')).strip()[:600]}")
        state = {"id": ids[0], "state": "running", "config": str(config_path.resolve()), "folder": str(self.folder),
                 "started": stamp(), "memory_mb": config.memory_mb, "gpu": config.gpu, "networking": config.networking,
                 "mapped": [{"host": str(item.host), "sandbox": item.sandbox, "read_only": item.read_only}
                            for item in config.mapped], "runs": 0, "free_memory_mb_before": free,
                 "logon_log": str(config.logon_log) if config.logon_log else None, "logon_log_before": before}
        self.save(state)
        return {"ok": True, **state}

    def wait(self, sandbox_id: str | None, timeout: float) -> dict[str, Any]:
        state = self.load(sandbox_id)
        deadline = self.clock() + timeout
        tries = 0
        while True:
            tries += 1
            done = self.wsb.run(["exec", "--id", state["id"], "-c", "cmd.exe /d /c exit 0", "-r", "System"], timeout=60)
            if done.returncode == 0:
                return {"ok": True, "id": state["id"], "ready": True, "tries": tries}
            if self.clock() >= deadline:
                raise Failed(f"sandbox {state['id']} did not run commands within {timeout} seconds")
            self.sleep(3)

    def logon_lines(self, state: dict[str, Any]) -> list[str] | None:
        """The lines of this sandbox's logon.log once its logon command has finished; None before that. A log left by
        an earlier sandbox from the same folder has the time start recorded, so it does not count."""
        log = Path(state["logon_log"])
        if not log.is_file() or log.stat().st_mtime_ns == state.get("logon_log_before"):
            return None
        lines = [line.strip() for line in log.read_bytes().decode("utf-8-sig", "replace").splitlines() if line.strip()]
        return lines if lines and lines[-1] == LOGON_DONE else None

    def connect(self, sandbox_id: str | None, timeout: float = 120, minimize: bool = False) -> dict[str, Any]:
        state = self.load(sandbox_id)
        log = self.state_dir / f"{state['id']}-connect.log"
        already = self.open_windows()
        if not already:  # a second wsb connect would open a second window for the same sandbox
            status = self.wsb.launch(["connect", "--id", state["id"]], log, timeout=60)
            if status != 0:
                said = log.read_bytes().decode("utf-8", "replace").strip() if log.is_file() else ""
                raise Failed(f"wsb connect failed with {status}: {said[:400]}")
        deadline = self.clock() + timeout
        tries = 0
        while True:  # the user's session runs commands once the desktop has signed in
            tries += 1
            done = self.wsb.run(["exec", "--id", state["id"], "-c", "cmd.exe /d /c exit 0", "-r", "ExistingLogin"],
                                timeout=60)
            if done.returncode == 0:
                break
            if self.clock() >= deadline:
                raise Failed(f"the sandbox window opened, but its session did not run commands within {timeout} seconds")
            self.sleep(3)
        result: dict[str, Any] = {"ok": True, "id": state["id"], "connected": True, "tries": tries,
                                  "new_window": not already}
        if minimize:  # before the logon wait, so a logon command that fails never leaves the window open
            result["window"] = self.minimize()
        if state.get("logon_log"):
            while (lines := self.logon_lines(state)) is None:
                if self.clock() >= deadline:
                    raise Failed(f"the session opened, but the logon command did not finish within {timeout} seconds; "
                                 f"read {state['logon_log']}" + ("; the window was minimized" if minimize else ""))
                self.sleep(2)
            result["logon"] = lines
        return result

    def screenshot(self, sandbox_id: str | None, out: Path | None, timeout: float) -> dict[str, Any]:
        """Capture the desktop in the user's session and bring the PNG back through the writable mapped folder."""
        ran = self.exec(sandbox_id, ['powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0shot.ps1" -Out '
                                     '"%~dp0screen.png"'], "user", None, timeout, 2000, files={"shot.ps1": SHOT_SCRIPT})
        png = Path(ran["folder"]) / "screen.png"
        if ran["exit"] != 0 or not png.is_file():
            said = (ran["stderr"] or ran["note"] or ran["stdout"]).strip()[:400]
            raise Failed(f"no screenshot came back (exit {ran['exit']}): {said}; the user's session must be open, "
                         f"so run connect first")
        try:
            facts = json.loads(ran["stdout"].strip().splitlines()[-1])
        except (ValueError, IndexError):
            facts = {}
        if out is not None:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(png, out)
        return {"ok": True, "id": ran["id"], "run": ran["run"], "png": str(out or png), "tries": ran["tries"], **facts}

    def windows(self, sandbox_id: str | None, timeout: float) -> dict[str, Any]:
        """List the visible top-level windows in the user's session; class #32770 marks a dialog box."""
        ran = self.exec(sandbox_id, ['powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows.ps1"'], "user",
                        None, timeout, 100000, files={"windows.ps1": WINDOWS_SCRIPT})
        if ran["exit"] != 0:
            said = (ran["stderr"] or ran["note"] or ran["stdout"]).strip()[:400]
            raise Failed(f"the window list did not come back (exit {ran['exit']}): {said}; the user's session must be "
                         f"open, so run connect first")
        printed = ran["stdout"].strip()
        try:
            listed = json.loads(printed.splitlines()[-1]) if printed else []
        except ValueError as exc:
            raise Failed(f"the window list was not JSON: {ran['stdout'][-400:]}") from exc
        if isinstance(listed, dict):  # ConvertTo-Json can print one window as an object rather than a list
            listed = [listed]
        dialogs = [window for window in listed if window.get("class") == "#32770"]
        return {"ok": True, "id": ran["id"], "run": ran["run"], "tries": ran["tries"], "windows": listed,
                "dialogs": dialogs}

    def console(self, sandbox_id: str | None, steps_file: Path, command: list[str], run_as: str, cores: int,
                columns: int, rows: int, timeout: float) -> dict[str, Any]:
        """Run a console program in a pseudo console in the sandbox and answer its prompts from the steps file."""
        if not command:
            raise Refused("give the command after --")
        if not (20 <= columns <= 1000 and 5 <= rows <= 1000):
            raise Refused("--columns is 20 to 1000 and --rows 5 to 1000")
        steps = load_console_steps(steps_file)
        line = subprocess.list2cmdline(command) if len(command) > 1 else command[0]
        # The command line goes in a file of its own, so batch quoting rules never touch it.
        ran = self.exec(sandbox_id, [f'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0console.ps1" -Steps '
                                     f'"%~dp0steps.json" -CommandFile "%~dp0console-command.txt" -Out "%~dp0console" '
                                     f'-Columns {columns} -Rows {rows}'], run_as, None, timeout, 4000, cores,
                        files={"console.ps1": CONSOLE_SCRIPT, "steps.json": json.dumps(steps, indent=1) + "\n",
                               "console-command.txt": line})
        folder = Path(ran["folder"])
        stdout = folder / "stdout.txt"
        printed = stdout.read_bytes().decode("utf-8", "replace").strip() if stdout.is_file() else ""
        try:
            summary = json.loads(printed.splitlines()[-1]) if printed else None
        except ValueError:
            summary = None
        if not isinstance(summary, dict):
            said = (ran["stderr"] or ran["note"] or printed).strip()[:600]
            raise Failed(f"the console run left no summary (exit {ran['exit']}): {said}; the user's session must be "
                         f"open, so run connect first")
        kept = ("steps", "done", "exit", "ended", "seconds", "failed", "problem", "log", "tail")
        return {"ok": bool(summary.get("ok")) and ran["exit"] == 0, "id": ran["id"], "run": ran["run"],
                "tries": ran["tries"], "transcript": str(folder / "console.txt"), "raw": str(folder / "console.raw.txt"),
                **{key: summary.get(key) for key in kept}}

    def exec(self, sandbox_id: str | None, command: list[str], run_as: str, cwd: str | None, timeout: float,
             tail: int, cores: int = 2, files: dict[str, str] | None = None) -> dict[str, Any]:
        if not command:
            raise Refused("give the command after --")
        if cores < 0:
            raise Refused("--cores is a number of processors, or 0 for no limit")
        state = self.load(sandbox_id)
        writable = next((item for item in state["mapped"] if not item["read_only"]), None)
        if writable is None:
            raise Refused("the sandbox has no writable mapped folder, so a command's output cannot come back")
        state["runs"] += 1
        run = f"run-{time.strftime('%Y%m%d-%H%M%S')}-{state['runs']:03d}"
        host_run = Path(writable["host"]) / "wsbctl" / run
        sandbox_run = writable["sandbox"].rstrip("\\") + "\\wsbctl\\" + run
        host_run.mkdir(parents=True)
        for name, text in (files or {}).items():  # scripts the command runs from its own folder, as %~dp0<name>
            (host_run / name).write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
        line = subprocess.list2cmdline(command) if len(command) > 1 else command[0]
        moved = [f'cd /d "{cwd}"'] if cwd else []
        if cores:
            # The command goes in command.cmd, which cap.ps1 runs inside a job held to `cores` processors.
            batch = ["@echo off", *moved, line, "exit /b %ERRORLEVEL%"]
            (host_run / "command.cmd").write_bytes(("\r\n".join(batch) + "\r\n").encode("utf-8"))
            (host_run / "cap.ps1").write_bytes(CAP_SCRIPT.replace("\n", "\r\n").encode("utf-8"))
            moved, line = [], (f'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0cap.ps1" -Cores {cores} '
                               f'-Batch "%~dp0command.cmd"')
        lines = ["@echo off", "chcp 65001 >nul", *moved,
                 f'{line} > "%~dp0stdout.txt" 2> "%~dp0stderr.txt"', 'set "WSBCTL_EXIT=%ERRORLEVEL%"',
                 '> "%~dp0exit.txt" echo %WSBCTL_EXIT%', "exit /b %WSBCTL_EXIT%"]
        (host_run / "run.cmd").write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
        (host_run / "command.json").write_text(json.dumps({"command": command, "as": run_as, "cwd": cwd, "cores": cores,
                                                           "started": stamp()}, indent=1) + "\n", encoding="utf-8")
        self.save(state)
        tries = 0
        while True:
            tries += 1
            try:
                done = self.wsb.run(["exec", "--id", state["id"], "-c", f"cmd.exe /d /c {sandbox_run}\\run.cmd",
                                     "-r", "System" if run_as == "system" else "ExistingLogin"], timeout=timeout)
                wsb_status: Any = done.returncode
                note = (done.stderr or "").strip()[:400]
            except subprocess.TimeoutExpired:
                wsb_status, note = "timeout", f"no exit within {timeout} seconds; read it later with: result {run}"
            # wsb waits for the command, so a run that left no files never started: the sandbox did not see its folder.
            unseen = wsb_status == 0 and not any((host_run / name).exists() for name in ("stdout.txt", "exit.txt"))
            if not unseen or tries > UNSEEN_RETRIES:
                break
            self.sleep(FOLDER_CACHE_SECONDS)
        if unseen:
            note = f"run.cmd never ran in {tries} tries; the sandbox did not see the run folder"
        return {**self.read_run(state, run, tail), "wsb_exit": wsb_status, "tries": tries, "note": note}

    def read_run(self, state: dict[str, Any], run: str, tail: int = 4000) -> dict[str, Any]:
        writable = next((item for item in state["mapped"] if not item["read_only"]), None)
        if writable is None:
            raise Refused("the sandbox has no writable mapped folder")
        folder = Path(writable["host"]) / "wsbctl" / run
        if not folder.is_dir():
            raise Refused(f"no run folder {folder}")

        def text(name: str) -> str:
            path = folder / name
            return path.read_bytes().decode("utf-8", "replace") if path.is_file() else ""

        exit_text = text("exit.txt").strip()
        exit_code = int(exit_text) if re.fullmatch(r"-?\d+", exit_text) else None
        stdout, stderr = text("stdout.txt"), text("stderr.txt")
        return {"ok": exit_code == 0, "id": state["id"], "run": run, "exit": exit_code, "finished": exit_code is not None,
                "stdout": stdout[-tail:], "stderr": stderr[-tail:], "stdout_chars": len(stdout),
                "stderr_chars": len(stderr), "job": text("job.txt").strip() or None, "folder": str(folder)}

    def result(self, sandbox_id: str | None, run: str, tail: int) -> dict[str, Any]:
        state = self.load(sandbox_id)
        return self.read_run(state, run, tail)

    def share(self, sandbox_id: str | None, host: Path, sandbox: str, write: bool) -> dict[str, Any]:
        if not host.is_dir():
            raise Refused(f"host folder does not exist: {host}")
        if " " in sandbox:
            raise Refused(f"the sandbox path may not hold spaces: {sandbox}")
        state = self.load(sandbox_id)
        args = ["share", "--id", state["id"], "-f", str(host), "-s", sandbox] + (["-w"] if write else [])
        done = self.wsb.run(args)
        if done.returncode != 0:
            raise Failed(f"wsb share failed: {(done.stderr or done.stdout).strip()[:400]}")
        state["mapped"].append({"host": str(host), "sandbox": sandbox, "read_only": not write})
        self.save(state)
        return {"ok": True, "id": state["id"], "shared": state["mapped"][-1]}

    def status(self, sandbox_id: str | None) -> dict[str, Any]:
        running = self.running_ids()
        if sandbox_id is None and not any(self.state_dir.glob("*.json")):
            return {"ok": True, "running": running, "recorded": []}
        state = self.load(sandbox_id)
        return {"ok": True, **state, "listed_running": state["id"] in running, "running": running}

    def stop(self, sandbox_id: str | None) -> dict[str, Any]:
        state = self.load(sandbox_id)
        done = self.wsb.run(["stop", "--id", state["id"]], timeout=120)
        still = state["id"] in self.running_ids()
        if done.returncode != 0 and still:
            raise Failed(f"wsb stop failed: {(done.stderr or done.stdout).strip()[:400]}")
        state["state"] = "running" if still else "stopped"
        state["stopped"] = stamp()
        self.save(state)
        return {"ok": not still, "id": state["id"], "state": state["state"]}


def stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def sandbox_folder(args: argparse.Namespace) -> Path:
    """--folder, else the folder of the .wsb file start was given, else the current folder."""
    if args.folder is not None:
        return args.folder.resolve()
    config = getattr(args, "config", None)
    return config.resolve().parent if config is not None else Path.cwd().resolve()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path)
    sub = parser.add_subparsers(dest="operation")
    sub.add_parser("operations")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--folder", type=Path)
    with_id = argparse.ArgumentParser(add_help=False, parents=[common])
    with_id.add_argument("--id")
    new = sub.add_parser("new", parents=[common])
    new.add_argument("--name")
    new.add_argument("--memory-mb", type=int, default=DEFAULT_MEMORY_MB)
    new.add_argument("--inside", default="C:\\wsb")
    new.add_argument("--no-network", action="store_true")
    new.add_argument("--smart-app-control", choices=("off", "on"), default="off")
    start = sub.add_parser("start", parents=[common])
    start.add_argument("config", nargs="?", type=Path)
    start.add_argument("--min-free-gb", type=float, default=8)
    for name in ("wait", "connect", "status", "stop"):
        item = sub.add_parser(name, parents=[with_id])
        if name == "wait":
            item.add_argument("--timeout", type=float, default=300)
        if name == "connect":
            item.add_argument("--timeout", type=float, default=120)
            item.add_argument("--minimize", action="store_true")
    shot = sub.add_parser("screenshot", parents=[with_id])
    shot.add_argument("--out", type=Path)
    shot.add_argument("--timeout", type=float, default=120)
    windows = sub.add_parser("windows", parents=[with_id])
    windows.add_argument("--timeout", type=float, default=120)
    console = sub.add_parser("console", parents=[with_id])
    console.add_argument("--steps", type=Path, required=True)
    console.add_argument("--as", dest="run_as", choices=("system", "user"), default="user")
    console.add_argument("--cores", type=int, default=2)
    console.add_argument("--columns", type=int, default=240)
    console.add_argument("--rows", type=int, default=60)
    console.add_argument("--timeout", type=float, default=3600)
    console.add_argument("command", nargs=argparse.REMAINDER)
    run = sub.add_parser("exec", parents=[with_id])
    run.add_argument("--as", dest="run_as", choices=("system", "user"), default="system")
    run.add_argument("--cwd")
    run.add_argument("--cores", type=int, default=2)
    run.add_argument("--timeout", type=float, default=3600)
    run.add_argument("--tail", type=int, default=4000)
    run.add_argument("command", nargs=argparse.REMAINDER)
    result = sub.add_parser("result", parents=[with_id])
    result.add_argument("run")
    result.add_argument("--tail", type=int, default=4000)
    share = sub.add_parser("share", parents=[with_id])
    share.add_argument("host", type=Path)
    share.add_argument("sandbox")
    share.add_argument("--write", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.self_test:
        if args.work is None:
            parser.error("--self-test needs --work")
        return self_test(args.work.resolve())
    if not args.operation:
        parser.error("name an operation; run: wsbctl.py operations")
    try:
        if args.operation == "operations":
            output = {"ok": True, "operations": OPERATIONS}
        elif args.operation == "new":
            output = new_sandbox(sandbox_folder(args), args.name, args.memory_mb, args.inside, not args.no_network,
                                 args.smart_app_control)
        else:
            controller = Controller(sandbox_folder(args))
            if args.operation == "start":
                output = controller.start(args.config, args.min_free_gb)
            elif args.operation == "wait":
                output = controller.wait(args.id, args.timeout)
            elif args.operation == "connect":
                output = controller.connect(args.id, args.timeout, args.minimize)
            elif args.operation == "screenshot":
                output = controller.screenshot(args.id, args.out, args.timeout)
            elif args.operation == "windows":
                output = controller.windows(args.id, args.timeout)
            elif args.operation == "console":
                command = args.command[1:] if args.command[:1] == ["--"] else args.command
                output = controller.console(args.id, args.steps, command, args.run_as, args.cores, args.columns,
                                            args.rows, args.timeout)
            elif args.operation == "exec":
                command = args.command[1:] if args.command[:1] == ["--"] else args.command
                output = controller.exec(args.id, command, args.run_as, args.cwd, args.timeout, args.tail, args.cores)
            elif args.operation == "result":
                output = controller.result(args.id, args.run, args.tail)
            elif args.operation == "share":
                output = controller.share(args.id, args.host, args.sandbox, args.write)
            elif args.operation == "status":
                output = controller.status(args.id)
            else:
                output = controller.stop(args.id)
        code = 0 if output.get("ok") else 1
    except Refused as exc:
        output, code = {"ok": False, "refused": str(exc)}, 2
    except (Failed, OSError, subprocess.SubprocessError) as exc:
        output, code = {"ok": False, "error": str(exc)}, 1
    print(json.dumps(output, indent=1, ensure_ascii=False))
    return code


# ------------------------------------------------------------------ self-test

class FakeWsb(Wsb):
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
            (self.mapped_host / LOGON_LOG).write_bytes(self.logon.encode("utf-8-sig"))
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
        except Refused as exc:
            return str(exc)
        return ""

    def failed_with(call: Callable[[], Any]) -> str:
        try:
            call()
        except Failed as exc:
            return str(exc)
        return ""

    # new writes a configuration that start reads back as written.
    box = work / "box"
    made = new_sandbox(box, None, 4096, "C:\\t", True, "off")
    config = Path(made["config"])
    parsed = read_config(config)
    text = config.read_text(encoding="utf-8")
    expect("new_writes_config", made["ok"] and config.name == "box.wsb" and (box / "state").is_dir()
           and parsed.memory_mb == 4096 and parsed.gpu == "Disable" and parsed.networking == "Enable"
           and [(item.host, item.sandbox, item.read_only) for item in parsed.mapped]
           == [(box / "stage", "C:\\t\\stage", True), (box / "evidence", "C:\\t\\evidence", False)]
           and parsed.logon_log == box / "evidence" / LOGON_LOG, json.dumps(made))
    expect("new_turns_smart_app_control_off", "VerifiedAndReputablePolicyState /t REG_DWORD /d 0 /f" in text
           and "CiTool.exe" in text and "-ArgumentList '-r','-json'" in text and "WaitForExit(60000)" in text
           and " -Wait " not in text and LOGON_DONE in text and "C:\\t\\evidence\\logon.log" in text
           and "Defender stays on" in text and "Set-MpPreference" not in text and text.isascii())
    kept = new_sandbox(work / "kept", "kept-on", 2048, "C:\\k\\", False, "on")
    kept_text = Path(kept["config"]).read_text(encoding="utf-8")
    expect("new_keeps_smart_app_control", "reg.exe" not in kept_text and "CiTool" not in kept_text
           and "Smart App Control state" in kept_text and "<Networking>Disable</Networking>" in kept_text
           and "C:\\k\\evidence\\logon.log" in kept_text and read_config(Path(kept["config"])).logon_log is not None)
    expect("new_refuses_existing", "already exists" in refused(lambda: new_sandbox(box, None, 4096, "C:\\t", True, "off")))
    expect("new_refuses_bad_input", "without spaces" in refused(
        lambda: new_sandbox(work / "x", None, 4096, "C:\\my box", True, "off"))
        and "letters" in refused(lambda: new_sandbox(work / "x", "my box", 4096, "C:\\t", True, "off"))
        and "1024" in refused(lambda: new_sandbox(work / "x", None, 512, "C:\\t", True, "off")))

    # The reader refuses what Windows Sandbox would skip or cannot start.
    missing = work / "missing.wsb"
    missing.write_text(text.replace(str(box / "stage"), str(work / "nowhere")), encoding="utf-8")
    expect("config_missing_host_refused", "does not exist" in refused(lambda: read_config(missing)))
    spaced = work / "spaced.wsb"
    spaced.write_text(text.replace("<SandboxFolder>C:\\t\\stage", "<SandboxFolder>C:\\t\\my stage"), encoding="utf-8")
    expect("config_spaces_refused", "without spaces" in refused(lambda: read_config(spaced)))
    variants = {"config_wrong_case_refused": ("<vGPU>Disable</vGPU>", "<VGPU>Disable</VGPU>", "VGPU"),
                "config_processor_refused": ("<Networking>", "<ProcessorCount>2</ProcessorCount><Networking>",
                                             "ProcessorCount"),
                "config_folder_setting_refused": ("<ReadOnly>true</ReadOnly>", "<Readonly>true</Readonly>",
                                                  "MappedFolder/Readonly")}
    for name, (old, new, tag) in variants.items():
        variant = work / f"{name}.wsb"
        variant.write_text(text.replace(old, new, 1), encoding="utf-8")
        reason = refused(lambda: read_config(variant))
        expect(name, "skip these settings" in reason and tag in reason, reason)
    expect("off_windows_refused", "only on Windows" in refused(lambda: Wsb(windows=False).run(["list"])))

    # A sandbox from the folder: start, wait, connect with the logon command, screenshots, windows and runs.
    evidence = box / "evidence"
    (evidence / LOGON_LOG).write_bytes(f"Smart App Control state 1\r\n{LOGON_DONE}\r\n".encode("utf-8-sig"))
    an_hour_ago = time.time() - 3600  # an earlier sandbox's log, so the next write has another time
    os.utime(evidence / LOGON_LOG, (an_hour_ago, an_hour_ago))
    fake = FakeWsb(evidence, ready_after=2)
    sleeps: list[float] = []
    now = [0.0]

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    controller = Controller(box, fake, free_memory=lambda: 30000, sleep=sleeper, clock=lambda: now[0],
                            open_windows=lambda: 0)
    expect("low_memory_refused", "would stay free" in refused(
        lambda: Controller(box, FakeWsb(evidence), free_memory=lambda: 10000).start(None, 8)))
    two = work / "two"
    two.mkdir()
    for name in ("a.wsb", "b.wsb"):
        (two / name).write_text(text, encoding="utf-8")
    expect("start_needs_one_config", "2 .wsb files" in refused(lambda: Controller(two, FakeWsb(evidence)).start(None, 8)))
    started = controller.start(None, 8)
    expect("start_records_state_in_folder", started["ok"] and started["gpu"] == "Disable"
           and (box / "state" / f"{started['id']}.json").is_file() and started["config"] == str(config.resolve())
           and started["logon_log"] == str(evidence / LOGON_LOG) and started["logon_log_before"] is not None
           and fake.calls[-1][:2] == ["start", "--config"] and "<vGPU>Disable</vGPU>" in fake.calls[-1][2])
    expect("second_start_refused", "one at a time" in refused(lambda: controller.start(None, 8)))
    expect("other_folder_has_no_sandbox", "start one from this folder" in refused(
        lambda: Controller(work / "kept", fake).exec(None, ["x"], "system", None, 1, 1)))
    waited = controller.wait(None, 60)
    expect("wait_polls", waited["ready"] and waited["tries"] == 3, json.dumps(waited))
    expect("screenshot_needs_session", "run connect first" in failed_with(lambda: controller.screenshot(None, None, 60)))
    fake.session_after, minimized = 1, []
    controller.minimize = lambda: (minimized.append(True), "minimized 1 Windows Sandbox window(s)")[1]
    sleeps.clear()
    stale = failed_with(lambda: controller.connect(None, 20, minimize=True))
    expect("connect_ignores_earlier_logon_log", "did not finish" in stale and sleeps.count(2) >= 5
           and minimized == [True] and "window was minimized" in stale, stale)
    fake.logon = f"logon 2026-01-01T00:00:00\r\nSmart App Control state 0\r\n{LOGON_DONE}\r\n"
    fake.session, fake.session_after, minimized[:] = False, 1, []
    connected = controller.connect(None, 60, minimize=True)
    expect("connect_waits_for_session_and_logon", connected["connected"] and connected["tries"] == 2
           and minimized == [True] and fake.launched[-1] == ["connect", "--id", started["id"]]
           and connected["logon"][-2:] == ["Smart App Control state 0", LOGON_DONE], json.dumps(connected))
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
    expect("console_script_text", CONSOLE_SCRIPT.isascii() and CONSOLE_SCRIPT.count("\n'@\n") == 1
           and "CreatePseudoConsole" in CONSOLE_SCRIPT and "ForEach-Object { $_ }" in CONSOLE_SCRIPT)
    for name, script, marker in (("shot", SHOT_SCRIPT, "$native = '"), ("windows", WINDOWS_SCRIPT, "$source = '"),
                                 ("cap", CAP_SCRIPT, "$source = '")):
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
    expect("exec_retries_unseen_run", retried["ok"] and retried["tries"] == 2 and sleeps == [FOLDER_CACHE_SECONDS],
           json.dumps(retried))
    fake.unseen, sleeps[:] = 3, []
    lost = controller.exec(None, ["cmd", "/c", "echo", "hello"], "system", None, 60, 4000)
    expect("exec_reports_never_ran", not lost["finished"] and lost["tries"] == 3 and "never ran" in lost["note"]
           and len(sleeps) == 2, json.dumps(lost))

    stopped = controller.stop(None)
    expect("stop", stopped["ok"] and stopped["state"] == "stopped" and not fake.running)
    expect("no_running_state_refused", "give --id" in refused(lambda: controller.exec(None, ["x"], "system", None, 1, 1)))
    parser = build_parser()
    expect("folder_defaults", sandbox_folder(parser.parse_args(["start", str(config)])) == box
           and sandbox_folder(parser.parse_args(["exec", "--folder", str(box), "--", "x"])) == box
           and sandbox_folder(parser.parse_args(["status"])) == Path.cwd().resolve())
    expect("operations_listed", set(OPERATIONS) == {"operations", "new", "start", "wait", "connect", "screenshot",
                                                    "windows", "console", "exec", "result", "share", "status", "stop"})
    # A file that waits under a temporary name can be a link; a hard link shows it without Windows rights.
    keeper = Controller(work / "links", FakeWsb(work))
    keeper.state_dir.mkdir(parents=True)
    mine, state_file = work / "mine.txt", keeper.state_path("abc")
    planted = state_file.with_suffix(".tmp")
    mine.write_bytes(b"mine")
    try:
        os.link(mine, planted)
    except OSError as error:   # a file system without hard links: a plain file waits there instead
        planted.write_bytes(b"mine")
        print(f"SKIPPED  that {planted.name} is a link: {error}")
    keeper.save({"id": "abc"})
    expect("state_never_through_a_link", mine.read_bytes() == b"mine" and keeper.load("abc") == {"id": "abc"}
           and sorted(keeper.state_dir.iterdir()) == sorted([state_file, planted]))
    theirs, draw = state_file.with_name(state_file.name + ".00000000.tmp"), os.urandom
    theirs.write_bytes(b"theirs")
    os.urandom = bytes
    taken = False
    try:
        keeper.save({"id": "abc", "new": 1})
    except FileExistsError:
        taken = True
    finally:
        os.urandom = draw
    expect("taken_name_kept", taken and theirs.read_bytes() == b"theirs" and keeper.load("abc") == {"id": "abc"})
    failed_names = [name for name, ok in results if not ok]
    print(f"SUMMARY passed={len(results) - len(failed_names)} failed={len(failed_names)} skipped=0 not-run=0")
    return 1 if failed_names else 0


if __name__ == "__main__":
    sys.exit(main())
