#!/usr/bin/env python3
r"""Control a throwaway WSL distribution for tests: import it from a checked image, copy files in and out, run commands held to a few processors and stop it.

Usage:
  python wslctl.py operations                        each operation and its arguments, as JSON
  python wslctl.py create --name NAME --image FILE|URL (--sha256 HEX | --sums FILE|URL) [--folder DIR]
                          [--user tester] [--packages python3,ca-certificates]
  python wslctl.py adopt --name NAME [--user tester] [--folder DIR]
  python wslctl.py push <source> [--to PATH] [--replace] [--folder DIR]
  python wslctl.py run [--folder DIR] [--as user|root] [--cwd PATH] [--cores 2] [--timeout 3600] [--tail 4000]
                       -- <command...>
  python wslctl.py result <run> [--folder DIR] [--tail 4000]
  python wslctl.py pull <path> --to DIR [--exclude PATTERN]... [--folder DIR]
  python wslctl.py status [--folder DIR]
  python wslctl.py stop [--folder DIR]

A distribution folder holds wslctl.json, the record of the one distribution it controls; disk\, its virtual disk;
download\, the image it came from; and runs\, each command's output. --folder names it and defaults to the current
folder. Only create and adopt take a distribution's name; the other operations read it from wslctl.json, so the script
never touches a distribution it was not given. It never runs wsl --shutdown, which stops every distribution and WSL's
virtual machine, and never unregisters a distribution, which deletes its disk; that stays the owner's decision.

create downloads the image when given a web address, checks its SHA-256 against --sha256 or a SHA256SUMS list before
anything else, and imports it as a WSL 2 distribution. It writes /etc/wsl.conf with automount and Windows interop off,
so the distribution sees no host drive and runs no Windows program, restarts it to apply that, installs --packages
with apt-get and adds the user commands run as. adopt records an existing throwaway distribution instead.

push copies a host folder's contents, or one file, into a folder under the user's home as a tar stream: --to defaults
to the source's name for a folder and the home folder for a file, and a folder that exists is refused unless
--replace. pull copies a path back into a new or empty host folder, refusing links that lead outside it. run runs a
command line with sh, as the user or as root, with stdin empty, and keeps stdout, stderr and the exit status in
runs\<run>\. With --cores (2; 0 for no limit) taskset holds the command and everything it starts to the last
processors of WSL's virtual machine, so the host sees about that many cores busy.

Every operation prints one JSON object with "ok" and exits 0 when it worked, 1 when it failed and 2 when it refused its
input; on any system other than Windows the operations that need wsl.exe refuse. wsl.exe runs without a console window
and with its own messages in UTF-8.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/test-machines.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

CREATE_NO_WINDOW = 0x08000000
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]*")
HEX64 = re.compile(r"[0-9a-fA-F]{64}")
SUMS_LINE = re.compile(r"([0-9a-fA-F]{64})\s+\*?(\S.*)")
STATE = "wslctl.json"
WSL_CONF = """[automount]
enabled = false
mountFsTab = false

[interop]
enabled = false
appendWindowsPath = false

[network]
generateHosts = true
generateResolvConf = true
"""
# Each script runs as `sh -c <script> sh <arguments...>`, so the arguments arrive as $1, $2 and so on, unquoted by
# nothing in between.
WRITE_CONF = "cat > /etc/wsl.conf"
PACKAGES = ('command -v apt-get >/dev/null 2>&1 || { echo "wslctl: this image has no apt-get; install packages with '
            'run --as root" >&2; exit 3; }; export DEBIAN_FRONTEND=noninteractive; apt-get update -qq && '
            'apt-get install -y -qq --no-install-recommends "$@"')
ADD_USER = 'id -u "$1" >/dev/null 2>&1 || useradd -m -s /bin/bash "$1" || exit 1; id "$1"'
HAS_USER = 'id -u "$1"'
PUSH = ('dest=$1; mode=$2; if [ -e "$dest" ]; then if [ "$mode" = replace ]; then rm -rf -- "$dest" || exit 1; '
        'elif [ "$mode" = new ]; then echo "wslctl: $dest already exists; give --replace" >&2; exit 17; fi; fi; '
        'mkdir -p -- "$dest" && tar -x -C "$dest"')
PULL = 'parent=$1; base=$2; shift 2; exec tar -c -C "$parent" "$@" -- "$base"'
RUN = ('cwd=$1; cores=$2; line=$3; if [ -n "$cwd" ]; then cd -- "$cwd" || exit 125; fi; '
       'if [ "$cores" -gt 0 ]; then if command -v taskset >/dev/null 2>&1 && command -v nproc >/dev/null 2>&1; then '
       'n=$(nproc --all); take=$cores; if [ "$take" -gt "$n" ]; then take=$n; fi; first=$((n - take)); last=$((n - 1)); '
       'echo "wslctl: $take of $n processors ($first-$last)" >&2; exec taskset -c "$first-$last" sh -c "$line" </dev/null; '
       'fi; echo "wslctl: no processor limit; taskset or nproc is missing" >&2; fi; exec sh -c "$line" </dev/null')
FOLDER_ARG = {"--folder": "the distribution folder (the current folder)"}
OPERATIONS = {
    "operations": {"args": {}, "does": "list the operations and their arguments"},
    "create": {"args": {"--name": "the new distribution's name", "--image": "a root file system tar file or its web address",
                        "--sha256": "the image's SHA-256", "--sums": "a SHA256SUMS list, file or web address",
                        **FOLDER_ARG, "--user": "the user commands run as (tester)",
                        "--packages": "apt packages to install, separated by commas"},
               "does": "check the image, import it, turn off automount and interop, add packages and the user"},
    "adopt": {"args": {"--name": "an existing throwaway distribution", "--user": "its user (tester)", **FOLDER_ARG},
              "does": "record an existing throwaway distribution in the folder"},
    "push": {"args": {"source": "host file or folder", "--to": "folder under the user's home",
                      "--replace": "replace a folder that exists", **FOLDER_ARG},
             "does": "copy a host folder's contents or a file into the distribution"},
    "run": {"args": {**FOLDER_ARG, "--as": "user or root", "--cwd": "folder in the distribution (the home folder)",
                     "--cores": "processors the command may keep busy (2; 0 for no limit)",
                     "--timeout": "seconds (3600)", "--tail": "characters of output to print (4000)",
                     "command": "the command line, after --"},
            "does": "run a command; keeps stdout, stderr and the exit status in runs/<run>/"},
    "result": {"args": {"run": "run name from run", **FOLDER_ARG}, "does": "read a run's output again"},
    "pull": {"args": {"path": "path in the distribution, from the user's home", "--to": "new or empty host folder",
                      "--exclude": "tar pattern to leave out; repeat for more", **FOLDER_ARG},
             "does": "copy a path from the distribution to the host"},
    "status": {"args": {**FOLDER_ARG}, "does": "the record and the distribution's state in wsl --list"},
    "stop": {"args": {**FOLDER_ARG}, "does": "stop this distribution only"},
}


class Refused(Exception):
    """Input that cannot work; exit status 2."""


class Failed(Exception):
    """An operation that did not work; exit status 1."""


def text(data: bytes) -> str:
    """wsl.exe's own messages: UTF-16 from older versions even with WSL_UTF8 set, UTF-8 otherwise."""
    if data[:2] == b"\xff\xfe" or (b"\x00" in data[:200] and len(data) % 2 == 0):
        return data.decode("utf-16-le", "replace").lstrip("\ufeff")
    return data.decode("utf-8", "replace")


def said(done: subprocess.CompletedProcess) -> str:
    return (text(done.stderr or b"") + text(done.stdout or b"")).strip()[:600]


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path) -> None:
    """Fetch url into dest through a .part file, so a broken download never looks finished."""
    part = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(url, timeout=120) as response, part.open("wb") as out:
        shutil.copyfileobj(response, out, 1 << 20)
    part.replace(dest)


def tar_of(source: Path) -> bytes:
    """A tar of a folder's contents, or of one file, leaving out links and junctions, which could lead outside it."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as bundle:
        if source.is_file():
            bundle.add(source, arcname=source.name)
        else:
            for folder, folders, files in os.walk(source):
                here = Path(folder)
                folders[:] = sorted(name for name in folders
                                    if not (here / name).is_symlink() and not (here / name).is_junction())
                for name in folders:
                    bundle.add(here / name, arcname=(here / name).relative_to(source).as_posix(), recursive=False)
                for name in sorted(files):
                    if not (here / name).is_symlink():
                        bundle.add(here / name, arcname=(here / name).relative_to(source).as_posix())
    return buffer.getvalue()


def home_path(path: str, label: str, home_allowed: bool = False) -> str:
    """A path under the user's home folder, given relative to it, without '..' or '~'."""
    norm = posixpath.normpath(path.replace("\\", "/")) if path else "."
    if "\x00" in path or norm.startswith(("/", "~", "..")) or (norm == "." and not home_allowed):
        raise Refused(f"{label} is a path under the user's home folder, given relative to it, such as skill or "
                      f"runs/one: {path!r}")
    return norm


class Wsl:
    """Runs wsl.exe without a console window and with its own messages in UTF-8."""

    def __init__(self, windows: bool | None = None) -> None:
        self.windows = os.name == "nt" if windows is None else windows
        system = os.environ.get("SystemRoot", "C:\\Windows")
        self.exe = shutil.which("wsl") or str(Path(system) / "System32" / "wsl.exe")

    def run(self, args: list[str], stdin: bytes | None = None, timeout: float = 600) -> subprocess.CompletedProcess:
        if not self.windows:
            raise Refused("WSL runs only on Windows")
        try:
            return subprocess.run([self.exe, *args], input=stdin or b"", capture_output=True, timeout=timeout,
                                  env=dict(os.environ, WSL_UTF8="1"), creationflags=CREATE_NO_WINDOW)
        except FileNotFoundError as exc:
            raise Failed(f"wsl.exe was not found ({self.exe}); install WSL with: wsl --install --no-distribution") from exc

    def distributions(self) -> dict[str, dict[str, str]]:
        done = self.run(["--list", "--verbose"], timeout=60)
        out = text(done.stdout or b"")
        if done.returncode != 0:
            if not out.strip() or "no installed distributions" in out.lower():
                return {}
            raise Failed(f"wsl --list failed: {said(done)}")
        found: dict[str, dict[str, str]] = {}
        for line in out.splitlines()[1:]:  # the first line is the header, in the system's language
            parts = line.replace("*", " ", 1).split()
            if len(parts) >= 3:
                found[parts[0]] = {"state": parts[1], "version": parts[2]}
        return found


class Controller:
    def __init__(self, folder: Path, wsl: Wsl | None = None, fetch: Callable[[str, Path], None] = download) -> None:
        self.folder = folder
        self.wsl = wsl or Wsl()
        self.fetch = fetch

    # -------------------------------------------------------------- state
    def load(self) -> dict[str, Any]:
        path = self.folder / STATE
        if not path.is_file():
            raise Refused(f"{path} does not exist; create or adopt a distribution in this folder, or name the folder "
                          f"with --folder")
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self, state: dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / STATE
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8", newline="\n")
        temporary.replace(path)

    def shell(self, name: str, user: str, script: str, args: list[str], stdin: bytes | None = None,
              timeout: float = 600) -> subprocess.CompletedProcess:
        return self.wsl.run(["-d", name, "-u", user, "--cd", "~", "-e", "sh", "-c", script, "sh", *args],
                            stdin=stdin, timeout=timeout)

    def fresh(self, name: str, user: str) -> None:
        if not NAME.fullmatch(name):
            raise Refused(f"a distribution name takes letters, digits, '.', '_' and '-': {name!r}")
        if not USER.fullmatch(user):
            raise Refused(f"a user name takes lower-case letters, digits, '_' and '-': {user!r}")
        if (self.folder / STATE).exists():
            raise Refused(f"{self.folder / STATE} already records a distribution; use another folder")

    # -------------------------------------------------------------- operations
    def obtain(self, image: str) -> tuple[Path, bool]:
        """The image as a local file, downloading a web address into download/; True when this call downloaded it."""
        if not re.match(r"https?://", image):
            path = Path(image)
            if not path.is_file():
                raise Refused(f"the image file does not exist: {image}")
            return path.resolve(), False
        name = posixpath.basename(urllib.parse.urlparse(image).path)
        if not name or not NAME.fullmatch(name):
            raise Refused(f"the image's web address must end in a file name: {image}")
        dest = self.folder / "download" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.fetch(image, dest)
        return dest, True

    def expected(self, sha256: str | None, sums: str | None, name: str) -> str:
        if sha256:
            return sha256.lower()
        if re.match(r"https?://", sums or ""):
            listing = self.folder / "download" / "SHA256SUMS"
            listing.parent.mkdir(parents=True, exist_ok=True)
            self.fetch(sums, listing)
        else:
            listing = Path(sums or "")
            if not listing.is_file():
                raise Refused(f"the SHA256SUMS file does not exist: {sums}")
        for line in listing.read_text(encoding="utf-8", errors="replace").splitlines():
            match = SUMS_LINE.fullmatch(line.strip())
            if match and match.group(2).strip() == name:
                return match.group(1).lower()
        raise Refused(f"{sums} lists no SHA-256 for {name}")

    def create(self, name: str, image: str, sha256: str | None, sums: str | None, user: str,
               packages: list[str]) -> dict[str, Any]:
        self.fresh(name, user)
        if (sha256 is None) == (sums is None):
            raise Refused("give the image's SHA-256 with --sha256, or a SHA256SUMS list with --sums")
        if sha256 is not None and not HEX64.fullmatch(sha256):
            raise Refused(f"--sha256 takes 64 hexadecimal digits: {sha256!r}")
        bad = [package for package in packages if not PACKAGE.fullmatch(package)]
        if bad:
            raise Refused(f"not package names: {', '.join(bad)}")
        if name in self.wsl.distributions():
            raise Refused(f"a distribution named {name} already exists; adopt it if it is a throwaway one, or choose "
                          f"another name")
        disk = self.folder / "disk"
        if disk.exists() and any(disk.iterdir()):
            raise Refused(f"{disk} is not empty")
        path, downloaded = self.obtain(image)
        want, have = self.expected(sha256, sums, path.name), sha256_of(path)
        if have != want:
            if downloaded:
                path.unlink()
            raise Failed(f"the image's SHA-256 is {have}, not {want}; nothing was imported")
        disk.mkdir(parents=True, exist_ok=True)
        done = self.wsl.run(["--import", name, str(disk), str(path), "--version", "2"], timeout=1800)
        if done.returncode != 0:
            raise Failed(f"wsl --import failed with {done.returncode}: {said(done)}")
        state = {"name": name, "user": user, "created": stamp(), "image": str(path), "sha256": have, "runs": 0}
        self.save(state)  # recorded first, so this folder still controls the distribution if a later step fails
        steps = ["imported"]
        for title, call in (
                ("wsl.conf written: no automount, no Windows interop",
                 lambda: self.shell(name, "root", WRITE_CONF, [], stdin=WSL_CONF.encode("utf-8"))),
                ("restarted to apply wsl.conf", lambda: self.wsl.run(["--terminate", name], timeout=120)),
                (f"packages installed: {', '.join(packages)}",
                 lambda: self.shell(name, "root", PACKAGES, packages, timeout=1800) if packages else None),
                (f"user {user} added", lambda: self.shell(name, "root", ADD_USER, [user]) if user != "root" else None)):
            done = call()
            if done is None:
                continue
            if done.returncode != 0:
                raise Failed(f"the distribution {name} was imported and recorded in {self.folder / STATE}, but this "
                             f"step failed: {title}: {said(done)}")
            steps.append(title)
        return {"ok": True, **state, "steps": steps}

    def adopt(self, name: str, user: str) -> dict[str, Any]:
        self.fresh(name, user)
        if name not in self.wsl.distributions():
            raise Refused(f"no distribution named {name}")
        done = self.shell(name, "root", HAS_USER, [user])
        if done.returncode != 0:
            raise Refused(f"{name} has no user {user}; give --user, or run useradd in it as root")
        state = {"name": name, "user": user, "adopted": stamp(), "runs": 0}
        self.save(state)
        return {"ok": True, **state}

    def push(self, source: Path, to: str | None, replace: bool) -> dict[str, Any]:
        state = self.load()
        if not source.exists():
            raise Refused(f"the source does not exist: {source}")
        folder_source = source.is_dir()
        dest = home_path(to if to is not None else (source.name if folder_source else "."), "--to",
                         home_allowed=not folder_source)
        data = tar_of(source)
        mode = ("replace" if replace else "new") if folder_source else "into"
        done = self.shell(state["name"], state["user"], PUSH, [dest, mode], stdin=data, timeout=1800)
        if done.returncode != 0:
            raise Failed(f"push failed with {done.returncode}: {said(done)}")
        return {"ok": True, "name": state["name"], "to": f"~/{dest}" if dest != "." else "~", "bytes": len(data),
                "replaced": replace and folder_source}

    def pull(self, path: str, to: Path, excludes: list[str]) -> dict[str, Any]:
        state = self.load()
        if to.exists() and (not to.is_dir() or any(to.iterdir())):
            raise Refused(f"--to must be a new or empty folder: {to}")
        norm = home_path(path, "the path")
        parent, base = posixpath.split(norm)
        done = self.shell(state["name"], state["user"], PULL, [parent or ".", base, *[f"--exclude={item}" for item in excludes]],
                          timeout=1800)
        if done.returncode != 0:
            raise Failed(f"pull failed with {done.returncode}: {said(done)}")
        to.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(done.stdout)) as bundle:
            members = bundle.getmembers()
            bundle.extractall(to, filter="data")
        return {"ok": True, "name": state["name"], "pulled": f"~/{norm}", "to": str(to),
                "files": sum(member.isfile() for member in members), "bytes": len(done.stdout)}

    def run(self, command: list[str], run_as: str, cwd: str | None, cores: int, timeout: float,
            tail: int) -> dict[str, Any]:
        if not command:
            raise Refused("give the command after --")
        if cores < 0:
            raise Refused("--cores is a number of processors, or 0 for no limit")
        state = self.load()
        state["runs"] += 1
        run = f"run-{time.strftime('%Y%m%d-%H%M%S')}-{state['runs']:03d}"
        folder = self.folder / "runs" / run
        folder.mkdir(parents=True)
        line = shlex.join(command) if len(command) > 1 else command[0]
        user = "root" if run_as == "root" else state["user"]
        (folder / "command.json").write_text(json.dumps({"command": command, "line": line, "as": user, "cwd": cwd,
                                                         "cores": cores, "started": stamp()}, indent=1) + "\n",
                                             encoding="utf-8")
        self.save(state)
        note = ""
        try:
            done = self.shell(state["name"], user, RUN, [cwd or "", str(cores), line], timeout=timeout)
            status: Any = done.returncode
            out, err = done.stdout or b"", done.stderr or b""
        except subprocess.TimeoutExpired as exc:
            status, out, err = "timeout", exc.stdout or b"", exc.stderr or b""
            note = f"no exit within {timeout} seconds; the command may still run in the distribution, and stop ends it"
        stderr = text(err)
        job = None
        if stderr.startswith("wslctl: "):
            first, _, stderr = stderr.partition("\n")
            job = first.removeprefix("wslctl: ").strip()
        (folder / "stdout.txt").write_bytes(out)  # bytes as the command wrote them, line endings included
        (folder / "stderr.txt").write_bytes(stderr.encode("utf-8"))
        (folder / "exit.txt").write_bytes(f"{status}\n".encode("utf-8"))
        (folder / "job.txt").write_bytes(f"{job or ''}\n".encode("utf-8"))
        return {**self.read_run(state, run, tail), "note": note}

    def read_run(self, state: dict[str, Any], run: str, tail: int = 4000) -> dict[str, Any]:
        folder = self.folder / "runs" / run
        if not folder.is_dir():
            raise Refused(f"no run folder {folder}")

        def read(name: str) -> str:
            path = folder / name
            return path.read_bytes().decode("utf-8", "replace") if path.is_file() else ""

        exit_text = read("exit.txt").strip()
        exit_code = int(exit_text) if re.fullmatch(r"-?\d+", exit_text) else None
        stdout, stderr = read("stdout.txt"), read("stderr.txt")
        return {"ok": exit_code == 0, "name": state["name"], "run": run, "exit": exit_code,
                "finished": exit_code is not None, "stdout": stdout[-tail:], "stderr": stderr[-tail:],
                "stdout_chars": len(stdout), "stderr_chars": len(stderr), "job": read("job.txt").strip() or None,
                "folder": str(folder)}

    def result(self, run: str, tail: int) -> dict[str, Any]:
        return self.read_run(self.load(), run, tail)

    def status(self) -> dict[str, Any]:
        state = self.load()
        listed = self.wsl.distributions().get(state["name"])
        return {"ok": True, **state, "listed": listed is not None, "state": listed["state"] if listed else None}

    def stop(self) -> dict[str, Any]:
        state = self.load()
        done = self.wsl.run(["--terminate", state["name"]], timeout=120)
        if done.returncode != 0:
            raise Failed(f"wsl --terminate failed with {done.returncode}: {said(done)}")
        listed = self.wsl.distributions().get(state["name"])
        now = listed["state"] if listed else None
        return {"ok": now != "Running", "name": state["name"], "state": now}


def stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="operation")
    sub.add_parser("operations")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--folder", type=Path)
    create = sub.add_parser("create", parents=[common])
    create.add_argument("--name", required=True)
    create.add_argument("--image", required=True)
    create.add_argument("--sha256")
    create.add_argument("--sums")
    create.add_argument("--user", default="tester")
    create.add_argument("--packages", default="")
    adopt = sub.add_parser("adopt", parents=[common])
    adopt.add_argument("--name", required=True)
    adopt.add_argument("--user", default="tester")
    push = sub.add_parser("push", parents=[common])
    push.add_argument("source", type=Path)
    push.add_argument("--to")
    push.add_argument("--replace", action="store_true")
    run = sub.add_parser("run", parents=[common])
    run.add_argument("--as", dest="run_as", choices=("user", "root"), default="user")
    run.add_argument("--cwd")
    run.add_argument("--cores", type=int, default=2)
    run.add_argument("--timeout", type=float, default=3600)
    run.add_argument("--tail", type=int, default=4000)
    run.add_argument("command", nargs=argparse.REMAINDER)
    result = sub.add_parser("result", parents=[common])
    result.add_argument("run")
    result.add_argument("--tail", type=int, default=4000)
    pull = sub.add_parser("pull", parents=[common])
    pull.add_argument("path")
    pull.add_argument("--to", type=Path, required=True)
    pull.add_argument("--exclude", action="append", default=[])
    for name in ("status", "stop"):
        sub.add_parser(name, parents=[common])
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.operation:
        parser.error("name an operation; run: wslctl.py operations")
    try:
        if args.operation == "operations":
            output = {"ok": True, "operations": OPERATIONS}
        else:
            controller = Controller((args.folder or Path.cwd()).resolve())
            if args.operation == "create":
                packages = [item.strip() for item in args.packages.split(",") if item.strip()]
                output = controller.create(args.name, args.image, args.sha256, args.sums, args.user, packages)
            elif args.operation == "adopt":
                output = controller.adopt(args.name, args.user)
            elif args.operation == "push":
                output = controller.push(args.source.resolve(), args.to, args.replace)
            elif args.operation == "run":
                command = args.command[1:] if args.command[:1] == ["--"] else args.command
                output = controller.run(command, args.run_as, args.cwd, args.cores, args.timeout, args.tail)
            elif args.operation == "result":
                output = controller.result(args.run, args.tail)
            elif args.operation == "pull":
                output = controller.pull(args.path, args.to.resolve(), args.exclude)
            elif args.operation == "status":
                output = controller.status()
            else:
                output = controller.stop()
        code = 0 if output.get("ok") else 1
    except Refused as exc:
        output, code = {"ok": False, "refused": str(exc)}, 2
    except (Failed, OSError, subprocess.SubprocessError, tarfile.TarError) as exc:
        output, code = {"ok": False, "error": str(exc)}, 1
    print(json.dumps(output, indent=1, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
