#!/usr/bin/env python3
"""Tests for scripts/testing/wslctl.py."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("testing/wslctl.py")


class FakeWsl(S.Wsl):
    """Stands in for wsl.exe: each distribution's files are a host folder, and the scripts' effects are done there."""

    def __init__(self, root: Path) -> None:
        self.windows = True
        self.exe = "wsl"
        self.root = root
        self.states = {"Ubuntu": "Running"}  # the owner's own distribution, which nothing may touch
        self.users: dict[str, set[str]] = {}
        self.calls: list[list[str]] = []
        self.inputs: list[bytes] = []

    def home(self, name: str, user: str) -> Path:
        return self.root / name / ("root" if user == "root" else f"home/{user}")

    def run(self, args: list[str], stdin: bytes | None = None, timeout: float = 600) -> subprocess.CompletedProcess:
        self.calls.append(args)
        self.inputs.append(stdin or b"")
        done = lambda code=0, out=b"", err=b"": subprocess.CompletedProcess(args, code, out, err)  # noqa: E731
        if args == ["--list", "--verbose"]:
            rows = ["  NAME            STATE           VERSION"]
            rows += [f"{'*' if name == 'Ubuntu' else ' '} {name:<15} {state:<15} 2" for name, state in self.states.items()]
            return done(out=("\r\n".join(rows) + "\r\n").encode("utf-16-le"))  # wsl.exe's own output, UTF-16
        if args[0] == "--import":
            name, disk = args[1], Path(args[2])
            (disk / "ext4.vhdx").write_bytes(b"disk")
            self.states[name] = "Stopped"
            self.users[name] = {"root"}
            return done()
        if args[0] == "--terminate":
            self.states[args[1]] = "Stopped"
            return done()
        name, user, script, params = args[1], args[3], args[9], args[11:]
        self.states[name] = "Running"
        home = self.home(name, user)
        home.mkdir(parents=True, exist_ok=True)
        if script == S.WRITE_CONF:
            (self.root / name / "etc").mkdir(parents=True, exist_ok=True)
            (self.root / name / "etc" / "wsl.conf").write_bytes(stdin or b"")
            return done()
        if script == S.PACKAGES:
            return done()
        if script == S.ADD_USER:
            self.users[name].add(params[0])
            return done(out=f"uid=1000({params[0]})\n".encode())
        if script == S.HAS_USER:
            return done(0 if params[0] in self.users.get(name, set()) else 1)
        if script == S.PUSH:
            target = home / params[0]
            if target.exists() and params[1] == "new":
                return done(17, err=f"wslctl: {params[0]} already exists; give --replace\n".encode())
            if target.exists() and params[1] == "replace":
                shutil.rmtree(target)
            target.mkdir(parents=True, exist_ok=True)
            with tarfile.open(fileobj=io.BytesIO(stdin or b"")) as bundle:
                bundle.extractall(target, filter="data")
            return done()
        if script == S.PULL:
            parent, base, excludes = home / params[0], params[1], [item.split("=", 1)[1] for item in params[2:]]
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w") as bundle:
                bundle.add(parent / base, arcname=base,
                           filter=lambda info: None if any(Path(info.name).match(item) for item in excludes) else info)
            return done(out=buffer.getvalue())
        if script == S.RUN:
            cwd, cores, line = params
            if "sleep" in line:
                raise subprocess.TimeoutExpired(args, timeout, output=b"partial\n", stderr=b"")
            note = f"wslctl: {cores} of 8 processors ({8 - int(cores)}-7)\n".encode() if int(cores) else b""
            return done(3 if "fail" in line else 0, f"hello from {user} in {cwd or '~'}\n".encode(),
                        note + b"warning: a line on stderr\n")
        return done(127, err=b"unknown script")


def self_test(work: Path) -> int:
    if work.exists() and any(work.iterdir()):
        print(f"--work must be a new or empty folder: {work}", file=sys.stderr)
        return 2
    work.mkdir(parents=True, exist_ok=True)
    results: list[tuple[str, bool]] = []

    def expect(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, bool(ok)))
        print(f"{'PASS' if ok else 'FAILED'}   {name}" + (f": {detail}" if detail and not ok else ""))

    def stopped_by(kind: type[Exception], call: Callable[[], Any]) -> str:
        try:
            call()
        except kind as exc:
            return str(exc)
        return ""

    fake = FakeWsl(work / "machine")
    image = work / "images" / "base-amd64.tar.gz"
    image.parent.mkdir()
    image.write_bytes(b"root file system")
    digest = hashlib.sha256(b"root file system").hexdigest()
    sums = work / "images" / "SHA256SUMS"
    sums.write_text(f"{'0' * 64} *other.tar.gz\n{digest} *base-amd64.tar.gz\n", encoding="utf-8")
    fetched: list[str] = []

    def fetch(url: str, dest: Path) -> None:
        fetched.append(url)
        dest.write_bytes(sums.read_bytes() if url.endswith("SHA256SUMS") else image.read_bytes())

    # create checks the image before anything else, then imports, configures and records the distribution.
    bad = S.Controller(work / "bad", fake, fetch)
    message = stopped_by(S.Failed, lambda: bad.create("t1", "https://images.example/base-amd64.tar.gz", "1" * 64, None,
                                                     "tester", []))
    expect("create_checks_digest_first", "nothing was imported" in message and not any(
        call[0] == "--import" for call in fake.calls) and not (work / "bad" / S.STATE).exists()
        and not (work / "bad" / "download" / "base-amd64.tar.gz").exists(), message)
    folder = work / "t1"
    controller = S.Controller(folder, fake, fetch)
    made = controller.create("t1", "https://images.example/base-amd64.tar.gz", None,
                             "https://images.example/SHA256SUMS", "tester", ["python3", "ca-certificates"])
    imports = [call for call in fake.calls if call[0] == "--import"]
    order = [call[0] if call[0].startswith("--") else call[9] for call in fake.calls if "t1" in call[:3]]
    expect("create_imports_and_configures", made["ok"] and made["sha256"] == digest
           and imports == [["--import", "t1", str(folder / "disk"), str(folder / "download" / "base-amd64.tar.gz"),
                            "--version", "2"]]
           and order == ["--import", S.WRITE_CONF, "--terminate", S.PACKAGES, S.ADD_USER]
           and (fake.root / "t1" / "etc" / "wsl.conf").read_text(encoding="utf-8") == S.WSL_CONF
           and fetched[-2:] == ["https://images.example/base-amd64.tar.gz", "https://images.example/SHA256SUMS"]
           and json.loads((folder / S.STATE).read_text(encoding="utf-8"))["user"] == "tester", json.dumps(made))
    expect("wsl_conf_isolates", "[automount]\nenabled = false" in S.WSL_CONF and "[interop]\nenabled = false" in S.WSL_CONF
           and "appendWindowsPath = false" in S.WSL_CONF)
    expect("create_refuses_second", "already records" in stopped_by(
        S.Refused, lambda: controller.create("t2", str(image), digest, None, "tester", [])))
    other = S.Controller(work / "other", fake, fetch)
    expect("create_refuses_existing_name", "already exists" in stopped_by(
        S.Refused, lambda: other.create("Ubuntu", str(image), digest, None, "tester", [])))
    expect("create_refuses_bad_input", "--sha256" in stopped_by(
        S.Refused, lambda: other.create("t3", str(image), None, None, "tester", []))
        and "letters" in stopped_by(S.Refused, lambda: other.create("my distro", str(image), digest, None, "tester", []))
        and "package" in stopped_by(S.Refused, lambda: other.create("t3", str(image), digest, None, "tester", ["a;b"]))
        and "lists no SHA-256" in stopped_by(S.Refused, lambda: other.create("t3", str(work / "images" / "SHA256SUMS"),
                                                                           None, str(sums), "tester", [])))
    expect("needs_a_record", "create or adopt" in stopped_by(S.Refused, lambda: other.run(["true"], "user", None, 2, 60, 100)))
    fake.states["old-test"], fake.users["old-test"] = "Stopped", {"root", "tester"}
    adopted = S.Controller(work / "adopted", fake, fetch).adopt("old-test", "tester")
    expect("adopt_records", adopted["ok"] and (work / "adopted" / S.STATE).is_file()
           and "no distribution" in stopped_by(S.Refused, lambda: S.Controller(work / "a2", fake).adopt("gone", "tester"))
           and "no user" in stopped_by(S.Refused, lambda: S.Controller(work / "a3", fake).adopt("old-test", "nobody")))

    # push and pull carry files through tar streams; links are left out going in and refused coming back.
    source = work / "skill"
    (source / "scripts").mkdir(parents=True)
    (source / "scripts" / "setup.py").write_text("print('hi')\n", encoding="utf-8")
    (source / "README.md").write_text("# skill\n", encoding="utf-8")
    pushed = controller.push(source, None, False)
    home = fake.home("t1", "tester")
    expect("push_folder", pushed["ok"] and pushed["to"] == "~/skill"
           and (home / "skill" / "scripts" / "setup.py").read_text(encoding="utf-8") == "print('hi')\n")
    expect("push_refuses_existing", "already exists" in stopped_by(S.Failed, lambda: controller.push(source, None, False)))
    (home / "skill" / "stale.txt").write_text("old", encoding="utf-8")
    controller.push(source, None, True)
    expect("push_replace", not (home / "skill" / "stale.txt").exists() and (home / "skill" / "README.md").is_file())
    controller.push(source / "README.md", None, False)
    expect("push_file_into_home", (home / "README.md").is_file())
    expect("push_refuses_outside_home", all("under the user's home" in stopped_by(S.Refused, lambda to=to: controller.push(
        source, to, True)) for to in ("..", "/", "~/x", ".", "../x", "")))
    (home / "out" / "logs").mkdir(parents=True)
    (home / "out" / "result.json").write_text("{}", encoding="utf-8")
    (home / "out" / "logs" / "big.log").write_text("x", encoding="utf-8")
    pulled = controller.pull("out", work / "pulled", ["*.log"])
    expect("pull_with_exclude", pulled["ok"] and (work / "pulled" / "out" / "result.json").is_file()
           and not (work / "pulled" / "out" / "logs" / "big.log").exists() and pulled["files"] == 1, json.dumps(pulled))
    expect("pull_needs_empty_folder", "new or empty" in stopped_by(
        S.Refused, lambda: controller.pull("out", work / "pulled", [])))
    evil = io.BytesIO()
    with tarfile.open(fileobj=evil, mode="w") as bundle:
        info = tarfile.TarInfo("out/escape")
        info.type, info.linkname = tarfile.SYMTYPE, "../../outside"
        bundle.addfile(info)
    expect("pull_refuses_links_outside", "outside" in stopped_by(tarfile.TarError, lambda: tarfile.open(
        fileobj=io.BytesIO(evil.getvalue())).extractall(work / "evil", filter="data")))

    # run keeps each command's output, held to --cores processors with the note taken off stderr.
    ran = controller.run(["python3", "-c", "print('it is')"], "user", None, 2, 60, 4000)
    call = fake.calls[-1]
    expect("run_held_to_cores", ran["ok"] and ran["job"] == "2 of 8 processors (6-7)"
           and ran["stderr"] == "warning: a line on stderr\n" and ran["stdout"].startswith("hello from tester")
           and call[:9] == ["-d", "t1", "-u", "tester", "--cd", "~", "-e", "sh", "-c"] and call[9] == S.RUN
           and call[11:] == ["", "2", "python3 -c 'print('\"'\"'it is'\"'\"')'"]
           and (Path(ran["folder"]) / "exit.txt").read_text(encoding="utf-8") == "0\n", json.dumps(ran))
    as_root = controller.run(["id"], "root", "/tmp", 0, 60, 4000)
    expect("run_as_root_unlimited", as_root["ok"] and as_root["job"] is None and fake.calls[-1][3] == "root"
           and fake.calls[-1][11:] == ["/tmp", "0", "id"])
    failed = controller.run(["sh", "-c", "fail"], "user", None, 2, 60, 4000)
    expect("run_failure", not failed["ok"] and failed["exit"] == 3)
    slow = controller.run(["sleep 99"], "user", None, 2, 1, 4000)
    expect("run_timeout", not slow["finished"] and "stop ends it" in slow["note"] and slow["stdout"] == "partial\n")
    again = controller.result(ran["run"], 5)
    expect("result_tail", again["exit"] == 0 and len(again["stdout"]) == 5)
    expect("run_refuses_bad_input", "after --" in stopped_by(S.Refused, lambda: controller.run([], "user", None, 2, 1, 1))
           and "--cores" in stopped_by(S.Refused, lambda: controller.run(["x"], "user", None, -1, 1, 1)))

    # status and stop name only the recorded distribution; nothing ever shuts WSL down or unregisters one.
    status = controller.status()
    stopped = controller.stop()
    expect("status_and_stop", status["listed"] and status["state"] == "Running" and stopped["ok"]
           and stopped["state"] == "Stopped" and fake.states["Ubuntu"] == "Running")
    expect("only_its_own_distribution", all(call[1] in ("t1", "old-test") for call in fake.calls
                                            if call[0] in ("-d", "--terminate", "--import"))
           and not any(item in ("--shutdown", "--unregister") for call in fake.calls for item in call))
    expect("utf16_listing", S.Wsl.distributions(fake) == {"Ubuntu": {"state": "Running", "version": "2"},
                                                        "t1": {"state": "Stopped", "version": "2"},
                                                        "old-test": {"state": "Running", "version": "2"}})
    expect("off_windows_refused", "only on Windows" in stopped_by(S.Refused, lambda: S.Wsl(windows=False).run(["--list"])))
    expect("operations_listed", set(S.OPERATIONS) == {"operations", "create", "adopt", "push", "run", "result", "pull",
                                                    "status", "stop"})
    failed_names = [name for name, ok in results if not ok]
    print(f"SUMMARY passed={len(results) - len(failed_names)} failed={len(failed_names)} skipped=0 not-run=0")
    return 1 if failed_names else 0


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
