#!/usr/bin/env python3
"""Set up context management for Claude Code and Codex: path variables, tools, this skill, skill links and a project.

Usage:
  python setup.py                               ask each question in the console, show the plan, apply it after one Y
  python setup.py --detect                      print what was found and each question with its suggested answer as
                                                JSON; change nothing
  python setup.py --answers <file> [--apply]    take the answers from a JSON object keyed by question id; without
                                                --apply, print the plan and change nothing
  python setup.py --self-test --work <folder>

setup.cmd on Windows and setup.sh on Linux start this script with Python 3.12 or newer. On Windows, setup.cmd has
already set DEVROOT, DEVSKILLS, DEVTOOLS and RESEARCH and chosen or made the tools' venv; on Linux this script asks
for the four variables, writes them to ~/.profile and asks which venv runs the tools: an existing one, saved in
$DEVTOOLS/cm-setup/tools-venv.txt, or a new one it makes in $DEVTOOLS/Python/venvs/cm.

In a console the script asks each question there, and Enter takes the suggested answer. An agent's shell takes no
input, so an agent runs --detect, asks the owner the questions in chat, writes the answers to a JSON file and runs
--answers <file> --apply. A question that applies and has no answer stops the run before anything is written.

Each part runs only after its own question: VS Code, Git, Claude Code and Codex are installed when they are not found,
into a folder under DEVTOOLS where the tool allows one, each download checked against its published SHA-256; the Claude
Code and Codex extensions; the tools' folders added to the user PATH; Git Bash named for Claude Code on Windows; this
skill copied into DEVSKILLS; skills linked for every project; a project set up from a generated manifest through
initialize-project.py; the project's hook files through check_hooks.py. Nothing else changes PATH, and setup runs no Git
command. Exit status 0 means every step finished, 1 a step failed, 2 refused input or a stop at the person's answer.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/master-setup.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

SKILL_ROOT = Path(__file__).resolve().parents[2]


def setup_task(name: str) -> Any:
    """One of the scripts in scripts/setup_tasks, as a module, so that the full setup and the task alone do the same."""
    spec = importlib.util.spec_from_file_location(name, SKILL_ROOT / "scripts" / "setup_tasks" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise RuntimeError(f"{name}.py is missing from the skill's scripts/setup_tasks folder")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BROWSER = setup_task("set_research_browser")
VARIABLES = ("DEVROOT", "DEVSKILLS", "DEVTOOLS", "RESEARCH")
RESEARCH_FOLDER_NAME = "RESEARCH"   # the shared research store's workspace folder in every project
RESEARCH_OTHER_NAME = "RESEARCH store"   # its name where the project's own folder is called RESEARCH
DEFAULT_WORKSPACE = "_workspace/project.code-workspace"   # as in the manifest templates
VENV = ("Python", "venvs", "cm")
TOOLS_VENV_FILE = ("cm-setup", "tools-venv.txt")   # under DEVTOOLS: an existing venv the owner chose for the tools
PYTHON_PROBE = "import sys; print(*sys.version_info[:2])"   # prints an interpreter's major and minor version
VSCODE_API = "https://update.code.visualstudio.com/api/update"
CLAUDE_BASE = "https://downloads.claude.ai/claude-code-releases"
GITHUB_LATEST = "https://api.github.com/repos/{}/releases/latest"
EXTENSIONS = ("anthropic.claude-code", "openai.chatgpt")
EXTENSION_TITLES = {"anthropic.claude-code": "Claude Code", "openai.chatgpt": "Codex"}
USER_AGENT = "context-management-setup"
PROFILE_MARK = "context management setup"
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
CREATE_NO_WINDOW = 0x08000000
TOOL_TITLES = {"vscode": "VS Code", "git": "Git", "claude": "Claude Code", "codex": "Codex"}
BOOTSTRAP_IDS = {"variable_scope", "python"}  # setup.ps1's own questions; one answers file serves both
PACKAGE_MANAGERS = ("apt-get", "dnf", "zypper", "apk", "pacman")
# About how much room, in MB, each install takes: its download, then what it unpacks or installs.
TOOL_ROOM = {"vscode": (200, 800), "git": (100, 700), "claude": (250, 500), "codex": (150, 400)}
ROOM_MARGIN_MB = 500
TOOL_HOSTS = {"vscode": ("https://update.code.visualstudio.com/",),
              "git": ("https://api.github.com/", "https://github.com/"),
              "claude": ("https://downloads.claude.ai/",),
              "codex": ("https://api.github.com/", "https://github.com/")}


class SetupStop(Exception):
    """Refused input, or the person stopped setup; exit status 2."""


class StepFailed(Exception):
    """One step could not finish; the run goes on and exits 1."""


@dataclass
class Machine:
    system: str
    home: Path
    env: dict[str, str]
    wsl: bool = False
    arch: str = "x64"
    musl: bool = False
    interactive: bool = False
    root_user: bool = False

    @classmethod
    def current(cls) -> "Machine":
        system = "windows" if os.name == "nt" else "linux"
        machine = platform.machine().lower()
        arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
        wsl = False
        musl = False
        if system == "linux":
            try:
                wsl = "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="replace").lower()
            except OSError:
                wsl = False
            try:
                musl = not os.confstr("CS_GNU_LIBC_VERSION")
            except (ValueError, OSError):
                musl = True
        return cls(system, Path.home(), dict(os.environ), wsl, arch, musl, sys.stdin.isatty() and sys.stdout.isatty(),
                   hasattr(os, "geteuid") and os.geteuid() == 0)

    @property
    def windows(self) -> bool:
        return self.system == "windows"

    def exe(self, name: str) -> str:
        return f"{name}.exe" if self.windows else name

    def which(self, name: str) -> Path | None:
        found = shutil.which(name, path=self.env.get("PATH", ""))
        return Path(found) if found else None

    def on_path(self, folder: Path) -> bool:
        wanted = os.path.normcase(os.path.normpath(str(folder)))
        return any(os.path.normcase(os.path.normpath(part)) == wanted
                   for part in self.env.get("PATH", "").split(os.pathsep) if part)


def windows_fetch_roots(url: str) -> None:
    """Have Windows' own HTTPS client visit url once, following redirects, in a hidden PowerShell. A fresh Windows holds
    few root certificates and fetches the others only when its own client meets them; Python reads only those present."""
    script = ("[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor "
              "[Net.SecurityProtocolType]::Tls12; try { Invoke-WebRequest -Uri '" + url.replace("'", "''") +
              "' -Method Head -UseBasicParsing -TimeoutSec 30 | Out-Null } catch { }")
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                       timeout=90, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        pass


class Net:
    """Downloads over HTTPS with a plain user agent. On Windows, a certificate Python cannot verify is fetched through
    Windows' own client once, and the request is tried again."""

    def __init__(self, windows: bool | None = None, fetch_roots: Callable[[str], None] = windows_fetch_roots,
                 opener: Callable[..., Any] | None = None) -> None:
        self.windows = os.name == "nt" if windows is None else windows
        self.fetch_roots = fetch_roots
        self.opener = opener or urllib.request.urlopen

    def open(self, request: urllib.request.Request, timeout: float) -> Any:
        # Each try gets a new context, which reads Windows' store again: urlopen's own default context is made once per
        # process, so it would never see a root certificate Windows fetched after the first request.
        try:
            return self.opener(request, timeout=timeout, context=ssl.create_default_context())
        except urllib.error.HTTPError:
            raise
        except urllib.error.URLError as exc:
            if not (self.windows and isinstance(exc.reason, ssl.SSLCertVerificationError)):
                raise
        self.fetch_roots(request.full_url)
        return self.opener(request, timeout=timeout, context=ssl.create_default_context())

    def fetch(self, url: str) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with self.open(request, 60) as response:
            return response.read()

    def json(self, url: str) -> Any:
        return json.loads(self.fetch(url).decode("utf-8"))

    def reachable(self, url: str) -> str | None:
        """None when the host answers over HTTPS, with any status, else why it does not."""
        request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        try:
            with self.open(request, 15):
                return None
        except urllib.error.HTTPError:
            return None
        except (urllib.error.URLError, OSError) as exc:
            return str(getattr(exc, "reason", exc))

    def download(self, url: str, target: Path) -> None:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        target.parent.mkdir(parents=True, exist_ok=True)
        # A new name each time, so that nothing already there, such as a link that leads elsewhere, is written to.
        partial = target.with_name(f"{target.name}.{os.urandom(4).hex()}.part")
        out = partial.open("xb")   # before the try: a file that is there already is not this call's to delete
        try:
            with out, self.open(request, 120) as response:
                total = 0
                while chunk := response.read(1 << 20):
                    out.write(chunk)
                    total += len(chunk)
                    if total % (32 << 20) < len(chunk):
                        print(f"    {total >> 20} MB", flush=True)
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)


class Runner:
    """Starts child processes hidden on Windows; a console prompt such as sudo's still reaches the console."""

    def run(self, command: list[str], env: dict[str, str] | None = None, console: bool = False,
            cwd: Path | None = None) -> subprocess.CompletedProcess:
        flags = CREATE_NO_WINDOW if os.name == "nt" and not console else 0
        if console:
            return subprocess.run(command, env=env, cwd=cwd, creationflags=flags)
        return subprocess.run(command, env=env, cwd=cwd, creationflags=flags, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")


@dataclass
class Question:
    id: str
    text: Callable[["Session"], str]
    kind: str
    suggest: Callable[["Session"], Any]
    applies: Callable[["Session"], bool]
    when: str = ""
    options: tuple[str, ...] = ()
    required: bool = True
    assumed: bool = False   # an answers file written before the question existed gets the suggestion, and the plan says so


@dataclass
class Step:
    title: str
    act: Callable[[], str]
    critical: bool = False


class Session:
    def __init__(self, machine: Machine, answers: dict[str, Any] | None = None, net: Net | None = None,
                 runner: Runner | None = None, skill_root: Path = SKILL_ROOT, stamp: str | None = None) -> None:
        self.m = machine
        self.answers: dict[str, Any] = dict(answers or {})
        self.assumed: list[str] = []   # the answers a file left out that setup filled in with their suggestions
        self.net = net or Net()
        self.runner = runner or Runner()
        self.skill_root = skill_root
        self.stamp = stamp or time.strftime("%Y%m%d%H%M")
        self.paths: dict[str, Path] = {}
        self.frozen: dict[str, dict[str, Any]] = {}
        self.project_dry_run = ""
        self.hooks_installed = False
        self.free: Callable[[Path], tuple[int, int] | None] = free_mb
        self.inspection = False
        self.probed: dict[Path, str | None] = {}   # tools_python_problem's answer for each venv it ran

    # The answer given, else the suggested one, so --detect and the plan can describe later questions.
    def value(self, qid: str) -> Any:
        if qid in self.answers:
            return self.answers[qid]
        question = QUESTIONS_BY_ID[qid]
        return question.suggest(self)

    def var(self, name: str) -> Path | None:
        given = self.m.env.get(name)
        if given:
            return Path(given)
        value = self.value(name)
        return Path(value) if value else None

    def tools_dir(self) -> Path:
        return self.var("DEVTOOLS") or self.m.home / "tools"

    def interpreter(self, venv: Path) -> Path:
        return venv / ("Scripts/python.exe" if self.m.windows else "bin/python")

    def recorded_venv(self) -> Path | None:
        """Read a saved choice without running it."""
        try:
            folder = Path(self.tools_dir().joinpath(*TOOLS_VENV_FILE).read_text(encoding="utf-8").strip())
        except OSError:
            return None
        return folder if folder.is_absolute() else None

    def saved_venv(self) -> Path:
        """Planning verifies the saved choice before falling back to the default."""
        folder = self.recorded_venv()
        if folder and (self.inspection or not self.tools_python_problem(folder)):
            return folder
        return self.tools_dir().joinpath(*VENV)

    def tools_python_problem(self, venv: Path) -> str | None:
        """Why a venv cannot run the context tools, or None when its interpreter runs Python 3.12 or newer. Each
        venv's interpreter is run once a session."""
        if venv not in self.probed:
            python = self.interpreter(venv)
            if not python.is_file():
                self.probed[venv] = f"{venv} has no {python.relative_to(venv)}"
            else:
                try:
                    done = self.runner.run([str(python), "-c", PYTHON_PROBE])
                    parts = (done.stdout or "").split() if done.returncode == 0 else []
                except OSError as error:
                    parts, done = [], subprocess.CompletedProcess([], 1, "", str(error))
                if len(parts) != 2 or not all(part.isascii() and part.isdigit() for part in parts):
                    self.probed[venv] = (f"{python} does not run: "
                                         f"{((done.stderr or done.stdout) or '').strip()[-200:] or 'no version printed'}")
                elif (int(parts[0]), int(parts[1])) < (3, 12):
                    self.probed[venv] = f"{python} is Python {parts[0]}.{parts[1]}; the context tools need 3.12 or newer"
                else:
                    self.probed[venv] = None
        return self.probed[venv]

    def tools_venv(self) -> Path:
        chosen = self.answers.get("tools_venv")
        return Path(chosen) if chosen and chosen != "n" else self.saved_venv()

    def venv_python(self) -> Path:
        return self.interpreter(self.tools_venv())

    def default_folder(self, tool: str) -> Path | None:
        return {"vscode": self.tools_dir() / "VSCode", "git": self.tools_dir() / "Git" if self.m.windows else None,
                "codex": self.tools_dir() / "Codex", "claude": None}[tool]

    def found(self, tool: str) -> Path | None:
        return find_tool(self.m, tool, self.tools_dir())

    def tool_choice(self, tool: str) -> dict[str, Any]:
        if tool in self.frozen:
            return self.frozen[tool]
        found = self.found(tool)
        if found:
            return {"action": "found", "path": str(found)}
        return normalize_tool(self.value(tool), self.default_folder(tool))

    def freeze(self) -> None:
        """Fix each tool's choice when the plan is made, so a tool this run installs still counts as installed by it."""
        self.frozen = {}
        self.frozen = {tool: self.tool_choice(tool) for tool in TOOL_TITLES}

    def will_have(self, tool: str) -> bool:
        return self.tool_choice(tool)["action"] != "skip"

    def skill_name(self) -> str:
        return skill_name(self.skill_root)

    def skill_target(self) -> Path | None:
        skills = self.var("DEVSKILLS")
        return skills / self.skill_name() if skills else None

    def available_skills(self) -> list[str]:
        names = set()
        skills = self.var("DEVSKILLS")
        if skills and skills.is_dir():
            names.update(child.name for child in skills.iterdir() if (child / "SKILL.md").is_file())
        names.add(self.skill_name())
        return sorted(names)

    def project_root(self) -> Path | None:
        folder = self.value("project_folder")
        if not folder:
            return None
        root = Path(folder)
        prefix = self.value("name_prefix") or ""
        if prefix and not root.name.startswith(prefix):
            root = root.with_name(prefix + root.name)
        return root

    def path_folders(self) -> list[Path]:
        folders: list[Path] = []
        for tool in ("vscode", "git", "claude", "codex"):
            choice = self.tool_choice(tool)
            if choice["action"] in ("found", "skip"):
                continue
            folder = self.paths.get(f"{tool}_bin") or planned_bin(self, tool, choice)
            if folder and not self.m.on_path(folder) and folder not in folders:
                folders.append(folder)
        return folders


# ---------------------------------------------------------------- finding things

def skill_name(root: Path) -> str:
    try:
        for line in (root / "SKILL.md").read_text(encoding="utf-8").splitlines()[1:20]:
            if line.startswith("name:"):
                return line.split(":", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return root.name


def newest(paths: list[Path]) -> Path | None:
    existing = [path for path in paths if path.is_file()]
    return max(existing, key=lambda path: path.stat().st_mtime) if existing else None


def find_tool(m: Machine, tool: str, tools: Path) -> Path | None:
    """The tool's executable from PATH or a known install folder, or None; nothing is run to find it."""
    local = Path(m.env.get("LOCALAPPDATA", m.home / "AppData" / "Local"))
    program_files = Path(m.env.get("ProgramFiles", "C:/Program Files"))
    if tool == "vscode":
        if m.windows:
            candidates = [tools / "VSCode" / "Code.exe", local / "Programs" / "Microsoft VS Code" / "Code.exe",
                          program_files / "Microsoft VS Code" / "Code.exe"]
            on_path = m.which("code")
            if on_path:
                candidates.insert(0, on_path.parent.parent / "Code.exe")
            return next((path for path in candidates if path.is_file()), None)
        return m.which("code") or newest(list((tools / "VSCode").glob("*/bin/code")))
    if tool == "git":
        if m.windows:
            candidates = [program_files / "Git" / "cmd" / "git.exe", tools / "Git" / "cmd" / "git.exe",
                          local / "Programs" / "Git" / "cmd" / "git.exe"]
            return m.which("git") or next((path for path in candidates if path.is_file()), None)
        return m.which("git")
    if tool == "claude":
        installed = m.home / ".local" / "bin" / m.exe("claude")
        return m.which("claude") or (installed if installed.is_file() else None)
    if tool == "codex":
        known = list((tools / "Codex").glob(f"*/bin/{m.exe('codex')}"))
        if m.windows:
            known.append(local / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe")
        return m.which("codex") or newest(known)
    raise ValueError(tool)


def vscode_exe(s: "Session") -> Path | None:
    """The VS Code this run uses: the one found or named, else the one this run installed; None before that."""
    choice = s.tool_choice("vscode")
    if choice["action"] in ("found", "existing"):
        return Path(choice["path"])
    return s.paths.get("vscode")


def extensions_folder(s: "Session", code: Path) -> Path:
    """Where this VS Code keeps extensions: VSCODE_EXTENSIONS when set, a portable install's data folder, else
    ~/.vscode/extensions."""
    given = s.m.env.get("VSCODE_EXTENSIONS")
    if given:
        return Path(given)
    root = code.parent.parent if code.parent.name.lower() == "bin" else code.parent
    return root / "data" / "extensions" if (root / "data").is_dir() else s.m.home / ".vscode" / "extensions"


def missing_extensions(s: "Session") -> list[str]:
    """The extensions setup installs that VS Code's own extensions.json does not list; all of them before VS Code is
    installed or when the file cannot be read. Nothing is run to find out."""
    code = vscode_exe(s)
    if code is None:
        return list(EXTENSIONS)
    try:
        entries = json.loads((extensions_folder(s, code) / "extensions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return list(EXTENSIONS)
    if not isinstance(entries, list):
        return list(EXTENSIONS)
    listed = {str(entry["identifier"].get("id", "")).lower() for entry in entries
              if isinstance(entry, dict) and isinstance(entry.get("identifier"), dict)}
    return [extension for extension in EXTENSIONS if extension.lower() not in listed]


def selected_extensions(s: Session) -> list[str]:
    choice = s.value("vscode_extensions")
    selected = {"claude": "anthropic.claude-code", "codex": "openai.chatgpt"}
    return [name for name in missing_extensions(s) if choice == "y" or selected.get(choice) == name]


def extensions_text(s: Session) -> str:
    wanted = missing_extensions(s) or list(EXTENSIONS)
    names = " and ".join(EXTENSION_TITLES[extension] for extension in wanted)
    return f"Install the {names} extension{'s' if len(wanted) > 1 else ''} in VS Code ({', '.join(wanted)})?"


def existing_tool(m: Machine, tool: str, given: str) -> Path | None:
    """The executable of an installation the person named by its file or folder, or None when it is not one."""
    path = Path(given).expanduser()
    names = {"vscode": ["Code.exe", "bin/code"] if m.windows else ["bin/code", "code"],
             "git": ["cmd/git.exe", "bin/git.exe", "git.exe"] if m.windows else ["bin/git", "git"],
             "claude": [m.exe("claude")], "codex": [f"bin/{m.exe('codex')}", m.exe("codex")]}[tool]
    if path.is_file() and path.name.lower() in {Path(name).name.lower() for name in names}:
        return path
    if path.is_dir():
        return next((path / name for name in names if (path / name).is_file()), None)
    return None


def planned_bin(s: Session, tool: str, choice: dict[str, Any]) -> Path | None:
    """The folder that holds the command a tool adds, as far as it is known before installing."""
    if choice["action"] == "existing":
        exe = Path(choice["path"])
        if tool == "vscode" and s.m.windows:
            return exe.parent / "bin"
        return exe.parent
    if tool == "claude":
        return s.m.home / ".local" / "bin"
    if tool == "vscode":
        folder = Path(choice["folder"])
        return folder / "bin" if s.m.windows else folder / f"VSCode-linux-{s.m.arch}" / "bin"
    if tool == "git":
        return Path(choice["folder"]) / "cmd" if s.m.windows else None
    return Path(choice["folder"]) / "<version>" / "bin"


def tree_state(source: Path, target: Path | None) -> str:
    if target is None:
        return "unknown"
    if not target.exists():
        return "missing"
    if os.path.normcase(str(source.resolve())) == os.path.normcase(str(target.resolve())):
        return "same"
    return "equal" if tree_files(source) == tree_files(target) else "different"


def tree_files(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for folder, directories, names in os.walk(root):
        directories[:] = [name for name in directories if name not in ("__pycache__", ".git")]
        for name in names:
            path = Path(folder) / name
            result[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


# ---------------------------------------------------------------- answers

YES = {"y", "yes"}
NO = {"n", "no"}


def normalize_tool(raw: Any, default_folder: Path | None) -> dict[str, Any]:
    if isinstance(raw, dict):
        if set(raw) == {"folder"} and default_folder is not None:
            return {"action": "install", "folder": str(absolute(raw["folder"], "folder"))}
        if set(raw) == {"existing"}:
            return {"action": "existing", "path": str(raw["existing"])}
        raise SetupStop(f"a tool answer object holds only 'folder' or 'existing', not {sorted(raw)}")
    text = str(raw).strip().lower()
    if text in YES:
        return {"action": "install", "folder": str(default_folder) if default_folder else None}
    if text in NO:
        return {"action": "skip"}
    raise SetupStop(f"a tool answer is y, n, {{\"folder\": ...}} or {{\"existing\": ...}}, not {raw!r}")


def absolute(value: Any, label: str) -> Path:
    path = Path(str(value)).expanduser()
    if not path.is_absolute():
        raise SetupStop(f"{label} must be an absolute path: {value}")
    if '"' in str(value):
        raise SetupStop(f"{label} must not hold a quote: {value}")
    return path


def check_answer(s: Session, q: Question, raw: Any) -> Any:
    """The answer in the form the plan uses, or SetupStop with what is wrong."""
    if q.kind == "folder":
        text = str(raw).strip()
        if text.lower() in YES:
            return str(q.suggest(s))
        if text.lower() in NO:
            raise SetupStop(f"{q.id} declined: setup cannot go on without {', '.join(VARIABLES)}")
        return str(absolute(text, q.id))
    if q.kind == "profile":
        text = "" if raw is None else str(raw).strip()
        if text.lower() in NO or not text:
            return "n"
        profile = Path(q.suggest(s)) if text.lower() in YES else absolute(text, q.id)
        wrong = BROWSER.problem(profile)
        if wrong:
            raise SetupStop(f"{q.id}: {wrong}")
        return str(profile)
    if q.kind == "tool":
        if isinstance(raw, dict) and "folder" in raw and s.default_folder(q.id) is None:
            raise SetupStop(f"{q.id} does not support a custom install folder. Use n or an existing installation")
        choice = normalize_tool(raw, s.default_folder(q.id))
        if choice["action"] == "existing":
            exe = existing_tool(s.m, q.id, choice["path"])
            if exe is None:
                raise SetupStop(f"{q.id}: no {TOOL_TITLES[q.id]} installation at {choice['path']}")
            return {"existing": str(exe)}
        if choice["action"] == "install" and isinstance(raw, dict):
            return {"folder": choice["folder"]}
        return "y" if choice["action"] == "install" else "n"
    if q.kind == "yn":
        text = str(raw).strip().lower()
        if text in YES | NO:
            return "y" if text in YES else "n"
        raise SetupStop(f"{q.id} takes y or n, not {raw!r}")
    if q.kind == "choice":
        text = str(raw).strip().lower()
        if q.id == "hooks" and s.value("project_mode") == "codex-cli" and text == "claude":
            raise SetupStop("codex-cli project mode cannot install Claude hooks")
        if q.id in ("hooks", "vscode_extensions") and text in YES | NO:
            return "y" if text in YES else "n"
        if text not in q.options:
            raise SetupStop(f"{q.id} takes one of {', '.join(q.options)}, not {raw!r}")
        return text
    if q.kind == "skills":
        text = str(raw).strip()
        if text.lower() in ("all", "none"):
            return text.lower()
        names = [name.strip() for name in text.split(",") if name.strip()]
        unknown = [name for name in names if name not in s.available_skills()]
        if not names or unknown:
            raise SetupStop(f"{q.id} takes all, none or skill names from {s.available_skills()}; unknown: {unknown}")
        return ",".join(names)
    if q.kind == "path":
        if raw in (None, "") and not q.required:
            return ""
        path = absolute(raw, q.id)
        if q.id == "source_root" and not path.is_dir():
            raise SetupStop(f"source_root must be an existing folder: {path}")
        return str(path)
    if q.kind == "name":
        text = str(raw or "").strip()
        if not text and not q.required:
            return ""
        if not NAME_PATTERN.match(text) or text.endswith("."):
            raise SetupStop(f"{q.id} takes letters, digits, _, - and ., starting with a letter or digit: {raw!r}")
        return text
    if q.kind == "line":
        text = "" if raw is None else str(raw).strip()
        if "\n" in text or "\r" in text:
            raise SetupStop(f"{q.id} must be one line")
        return text
    if q.kind == "venv":
        text = "" if raw is None else str(raw).strip().strip('"')
        if text.lower() in NO or not text or (q.id == "tools_venv" and s.m.windows and text.lower() in YES):
            return "n"
        path = absolute(text, q.id)
        if not (path / "pyvenv.cfg").is_file():
            raise SetupStop(f"{q.id}: {path} holds no pyvenv.cfg, so it is no venv; give a venv's folder, or n")
        problem = s.tools_python_problem(path) if q.id == "tools_venv" else None
        if problem:
            raise SetupStop(f"{q.id}: {problem}; give another venv's folder, or n")
        return str(path)
    raise ValueError(q.kind)


# ---------------------------------------------------------------- questions

def ask_variable(name: str, purpose: str, suggest: Callable[[Session], Path], assumed: bool = False) -> Question:
    return Question(name, lambda s: f"{name}, {purpose}", "folder", lambda s: str(suggest(s)),
                    lambda s: not s.m.windows and not s.m.env.get(name), when=f"on Linux, while {name} is not set",
                    assumed=assumed)


def tool_text(tool: str) -> Callable[[Session], str]:
    def text(s: Session) -> str:
        folder = s.default_folder(tool)
        if tool == "claude":
            where = f"its own folder, {s.m.home / '.local' / 'bin'}"
            extra = " The native installer has no portable destination option. The VS Code extension carries its own copy, so the command is needed only in a terminal."
        elif tool == "git" and not s.m.windows:
            where, extra = "the system, through the package manager and sudo", ""
        else:
            where, extra = str(folder), ""
        if tool == "vscode" and s.m.wsl:
            extra = " In WSL, VS Code on Windows usually opens the distro's folders through its WSL extension."
        return f"{TOOL_TITLES[tool]} was not found. Install it into {where}?{extra}"
    return text


def path_text(s: Session) -> str:
    shown = ", ".join(str(folder) for folder in s.path_folders())
    return f"Add these folders to your user PATH, so new terminals find the commands: {shown}"


QUESTIONS: list[Question] = [
    ask_variable("DEVROOT", "the folder for projects and development files", lambda s: s.m.home / "dev"),
    ask_variable("DEVSKILLS", "the folder that keeps your skills", lambda s: (s.var("DEVROOT") or s.m.home / "dev") / "SKILLS"),
    ask_variable("DEVTOOLS", "the folder for tools such as Python, VS Code and Codex", lambda s: s.m.home / "tools"),
    ask_variable("RESEARCH", "the research store every project shares",
                 lambda s: (s.var("DEVROOT") or s.m.home / "dev") / "RESEARCH", assumed=True),
    # On Windows setup.ps1 asks this one first; setup.py reads the same answer while the choice is not saved yet.
    Question("tools_venv", lambda s: "Which venv should run the context tools? Give an existing venv's folder, the "
             f"one holding pyvenv.cfg, or n to make {s.tools_dir().joinpath(*VENV)}", "venv", lambda s: "n",
             lambda s: not s.interpreter(s.saved_venv()).is_file(),
             when="while the tools' venv does not exist"),
    Question("vscode", tool_text("vscode"), "tool", lambda s: "n" if s.m.wsl else "y", lambda s: not s.found("vscode"),
             when="VS Code is not found"),
    Question("vscode_extensions", extensions_text, "choice", lambda s: "y",
             lambda s: s.will_have("vscode") and bool(missing_extensions(s)),
             options=("y", "n", "claude", "codex"),
             when="VS Code is found or installed, and its list of extensions lacks one of them"),
    Question("git", tool_text("git"), "tool", lambda s: "y", lambda s: not s.found("git"), when="Git is not found"),
    Question("claude", tool_text("claude"), "tool", lambda s: "y", lambda s: not s.found("claude"),
             when="Claude Code is not found"),
    Question("codex", tool_text("codex"), "tool", lambda s: "y", lambda s: not s.found("codex"),
             when="Codex is not found"),
    Question("path", path_text, "yn", lambda s: "y", lambda s: bool(s.path_folders()),
             when="setup installs a tool whose folder is not on PATH"),
    Question("claude_git_bash", lambda s: "Claude Code finds Git Bash only under Program Files or beside the git on "
             f"PATH. Set CLAUDE_CODE_GIT_BASH_PATH to {git_bash(s)} in ~/.claude/settings.json?", "yn", lambda s: "y",
             lambda s: s.m.windows and s.will_have("claude") and git_bash(s) is not None and not git_bash_found(s),
             when="on Windows, when Claude Code will run and Git is outside Program Files"),
    Question("research_browser", lambda s: "Set up a Chrome profile for finding and downloading studies? Setup opens your "
             "Chrome on it, at the page of the Playwright Extension, and you add the extension there. Chrome keeps the "
             "extension inside the profile, so this folder holds both", "profile",
             lambda s: str(BROWSER.suggested(s.var("DEVROOT") or s.m.home / "dev")),
             lambda s: BROWSER.find_chrome(s.m.windows, s.m.env) is not None
             and not BROWSER.installed(BROWSER.suggested(s.var("DEVROOT") or s.m.home / "dev")),
             when="Google Chrome is found, and the suggested profile does not have the extension yet", required=False),
    Question("skill_copy", lambda s: f"{s.skill_target()} differs from this copy of the skill. Keep it, or replace it "
             "(the old folder moves to DEVTOOLS/cm-setup/replaced)?", "choice", lambda s: "keep",
             lambda s: tree_state(s.skill_root, s.skill_target()) == "different", options=("keep", "replace"),
             when="DEVSKILLS already holds a different copy of this skill"),
    Question("skills", lambda s: "Which skills should Claude Code and Codex load in every project: all, none, or names "
             f"separated by commas ({', '.join(s.available_skills())})?", "skills", lambda s: "all", lambda s: True),
    Question("skill_harnesses", lambda s: "Link them for both harnesses, or only claude or codex?", "choice",
             lambda s: "both", lambda s: s.value("skills") != "none", options=("both", "claude", "codex"),
             when="skills is not none"),
    Question("project", lambda s: "Set up a project for context management now?", "yn", lambda s: "y", lambda s: True),
    Question("project_name", lambda s: "Project name (letters, digits, _, - and .)", "name", lambda s: None,
             lambda s: s.value("project") == "y", when="project is y"),
    Question("project_folder", lambda s: "Project folder", "path",
             lambda s: str((s.var("DEVROOT") or s.m.home / "dev") / "PROJECTS" / (s.value("project_name") or "example")),
             lambda s: s.value("project") == "y", when="project is y"),
    Question("name_prefix", lambda s: "Text to start the project folder's name with, such as Kaizen_ (Enter for none)",
             "name", lambda s: "", lambda s: s.value("project") == "y", when="project is y", required=False),
    Question("layout", lambda s: "Does the project keep its context with its code (single), or its code in another "
             "folder (split)?", "choice", lambda s: "single", lambda s: s.value("project") == "y",
             options=("single", "split"), when="project is y"),
    Question("source_root", lambda s: "The existing folder that holds the project's code", "path", lambda s: None,
             lambda s: s.value("project") == "y" and s.value("layout") == "split", when="layout is split"),
    Question("project_mode", lambda s: "Project files for Codex CLI alone (codex-cli) or the full workspace (full)?",
             "choice", lambda s: "full", lambda s: s.value("project") == "y", options=("full", "codex-cli"),
             when="project is y", required=False),
    Question("workspace_file", lambda s: "The VS Code workspace file, relative to the project folder", "line",
             lambda s: DEFAULT_WORKSPACE,
             lambda s: s.value("project") == "y" and s.value("project_mode") == "full", when="full workspace"),
    Question("project_venv", lambda s: "Do you have an already existing venv you would like to use for this project? "
             "Give its folder, the one holding pyvenv.cfg, or n", "venv", lambda s: "n",
             lambda s: s.value("project") == "y", when="project is y"),
    Question("project_venv_create", lambda s: f"Would you like to create a new venv for this project at "
             f"{project_venv_default(s)}? Setup makes it with python -m venv and changes no PATH; n shares "
             f"{s.venv_python().parent.parent}, the venv that runs the context tools", "yn", lambda s: "n",
             lambda s: s.value("project") == "y" and s.value("project_venv") == "n", when="project_venv is n"),
    Question("purpose", lambda s: "The project's purpose, for its brief (Enter leaves a placeholder)", "line",
             lambda s: "", lambda s: s.value("project") == "y", when="project is y", required=False),
    Question("boundaries", lambda s: "What the project must not touch (Enter leaves a placeholder)", "line",
             lambda s: "", lambda s: s.value("project") == "y", when="project is y", required=False),
    Question("publication", lambda s: "Where its work is published, if anywhere (Enter leaves a placeholder)", "line",
             lambda s: "", lambda s: s.value("project") == "y", when="project is y", required=False),
    Question("coderabbit", lambda s: "Does CodeRabbit review this project's pull requests? Then the project gets the rule "
             "that a pull request has 100 changed files or fewer", "yn", lambda s: "n",
             lambda s: s.value("project") == "y", when="project is y", required=False),
    Question("objective_claude", lambda s: "Claude Code's first objective, one line (Enter leaves a placeholder)",
             "line", lambda s: "", lambda s: s.value("project") == "y" and s.value("project_mode") == "full",
             when="full workspace", required=False),
    Question("objective_codex", lambda s: "Codex's first objective, one line (Enter leaves a placeholder)", "line",
             lambda s: "", lambda s: s.value("project") == "y", when="project is y", required=False),
    Question("gemini", lambda s: "Write GEMINI.md and a checkpoint for Google's agents, Antigravity and Gemini CLI?", "yn",
             lambda s: "y", lambda s: s.value("project") == "y" and s.value("project_mode") == "full",
             when="full workspace", required=False),
    Question("objective_gemini", lambda s: "Gemini's first objective, one line (Enter leaves a placeholder)", "line",
             lambda s: "", lambda s: s.value("project") == "y" and s.value("project_mode") == "full"
             and s.value("gemini") == "y", when="full workspace and gemini is y", required=False),
    Question("agent_context", lambda s: "Should the agents share one set of instructions (shared), or should each have "
             "its own, free to differ (separate)?", "choice", lambda s: "shared",
             lambda s: s.value("project") == "y" and s.value("project_mode") == "full", options=("shared", "separate"),
             when="full workspace", required=False),
    Question("project_skills", lambda s: "Skills to link inside the project as well: all, none, or names separated by "
             "commas", "skills", lambda s: "none", lambda s: s.value("project") == "y", when="project is y"),
    Question("hooks", lambda s: ("Install Codex CLI hooks (y or n)?" if s.value("project_mode") == "codex-cli"
                                 else "Install project hooks for both (y), neither (n), claude or codex?"),
             "choice", lambda s: "y", lambda s: s.value("project") == "y",
             options=("y", "n", "claude", "codex"), when="project is y"),
    Question("codex_clients", lambda s: "Which Codex clients should verify the project hooks?", "choice",
             lambda s: "cli" if s.value("project_mode") == "codex-cli" else "both",
             lambda s: s.value("project") == "y" and s.value("project_mode") == "full"
             and s.value("hooks") in ("y", "codex"),
             options=("both", "cli", "vscode"), when="full workspace and hooks include codex", required=False),
]
QUESTIONS_BY_ID = {question.id: question for question in QUESTIONS}


def git_bash(s: Session) -> Path | None:
    """The bash.exe Claude Code would use on Windows; None elsewhere, or when there is no Git."""
    choice = s.tool_choice("git")
    if not s.m.windows or choice["action"] == "skip":
        return None
    if choice["action"] in ("found", "existing"):
        exe = Path(choice["path"])
        root = exe.parent.parent if exe.parent.name.lower() in ("cmd", "bin") else exe.parent
        return root / "bin" / "bash.exe"
    return Path(choice["folder"]) / "bin" / "bash.exe"


def git_bash_found(s: Session) -> bool:
    """Whether Claude Code finds this Git Bash itself: under Program Files, or beside a git that is or will be on PATH."""
    bash = git_bash(s)
    if bash is None:
        return True
    program_files = str(Path(s.m.env.get("ProgramFiles", "C:/Program Files"))).lower()
    git_cmd = bash.parent.parent / "cmd"
    return (str(bash).lower().startswith(program_files) or s.m.on_path(git_cmd)
            or (s.value("path") == "y" and git_cmd in s.path_folders()))


# ---------------------------------------------------------------- detect and ask

def preferences(m: Machine) -> dict:
    """Owner curated hints. No stored value is a setup answer or permission to act."""
    tools = m.env.get("DEVTOOLS")
    if not tools or not Path(tools).is_absolute():
        return {"status": "unavailable", "reason": "select DEVTOOLS first"}
    account = hashlib.sha256(os.fsencode(os.path.normcase(str(m.home)))).hexdigest()[:24]
    path = Path(tools) / "cm-setup" / f"preferences-{account}.json"
    result = {"path": str(path)}
    try:
        raw = path.read_bytes()
        result["sha256"] = hashlib.sha256(raw).hexdigest()
        record = json.loads(raw)
        if not isinstance(record, dict) or record.get("schema") != 1 or record.get("account") != str(m.home):
            raise ValueError("schema or account mismatch")
        choices = record.get("choices")
        if not isinstance(choices, dict) or not choices:
            raise ValueError("expected choices")
        allowed = {*VARIABLES, "tools_venv", "variable_scope", "portable", "programs"}
        for key, item in choices.items():
            if key not in allowed or not isinstance(item, dict) or set(item) != {"value", "source"}:
                raise ValueError("unexpected preference")
            if not all(isinstance(v, str) and v.strip() and v.isprintable() for v in item.values()):
                raise ValueError("expected a value and owner source on one line")
        result.update(status="review", choices=choices,
                      conflicts=[key for key in VARIABLES if key in choices and m.env.get(key)
                                 and Path(m.env[key]) != Path(choices[key]["value"])])
    except FileNotFoundError:
        result["status"] = "absent"
    except (ValueError, OSError, RecursionError):
        result["status"] = "unreadable or invalid, preserve and review"
    return result


def cache_size(folder: Path):
    """Count regular files only. Never traverse links or Windows junctions."""
    pending = [folder]
    total = 0
    try:
        while pending:
            directory = pending.pop()
            if directory.is_symlink() or directory.is_junction():
                return None
            for child in directory.iterdir():
                if child.is_symlink() or child.is_junction():
                    continue
                if child.is_dir():
                    pending.append(child)
                elif child.is_file():
                    total += child.stat().st_size
    except OSError:
        return None
    return total


def maintenance(m: Machine, optional=False) -> dict:
    """Read local metadata only. A path is not evidence that a command runs or is current."""
    import configparser
    from importlib import metadata
    names = (*VARIABLES, "PIP_CACHE_DIR", "PIPX_HOME", "PIPX_BIN_DIR", "OLLAMA_MODELS", "COMFYUI_VENV",
             "CARGO_HOME", "RUSTUP_HOME", "DOTNET_ROOT")
    tools = Path(m.env.get("DEVTOOLS") or m.home / "tools")
    root = Path(m.env.get("DEVROOT") or m.home / "dev")
    programs = {name: {"path": str(path) if (path := find_tool(m, name, tools)) else None,
                       "version": None} for name in TOOL_TITLES}
    pips = {}
    for folder in (root / "Python", tools / "Python"):
        for packages in ("*/Lib/site-packages", "venvs/*/Lib/site-packages", "venvs/*/lib/python*/site-packages"):
            for location in folder.glob(packages):
                try:
                    pips[str(location)] = next((dist.version for dist in metadata.distributions(
                        path=[str(location)], name="pip")), None)
                except (OSError, ValueError):
                    pips[str(location)] = None
    config = tools / "Git" / "etc" / "gitconfig"
    helper = None
    try:
        parser = configparser.RawConfigParser(strict=False)
        parser.read_string(config.read_text(encoding="utf-8"))
        value = parser.get("credential", "helper", fallback="")
        helper = value if value in ("helper-selector", "manager", "manager-core") else "other or unset"
    except (OSError, ValueError, configparser.Error):
        pass
    result = {"mode": "inventory only", "preferences": preferences(m),
              "variables": {name: m.env.get(name) for name in names},
              "tools": programs, "pip_by_location": pips, "updates": "not checked",
              "git_config": str(config), "credential_helper": helper,
              "programs_folder": str(root / "programs"), "programs_exists": (root / "programs").is_dir(),
              "next": ["Review unset variables and conflicting paths with the owner.",
                       "Verify versions against primary sources before proposing upgrades.",
                       "Request approval separately for each change. No cleanup or updates run here."]}
    if optional:
        names = ("ollama", "llama-cli", "comfy", "openvmm", "deno", "java", "javac", "adb", "sdkmanager")
        result["optional_on_path"] = {name: str(path) if (path := m.which(name)) else None for name in names}
        result["optional_folders"] = {name: str(root / "programs" / name)
                                      for name in ("ComfyUI", "llama.cpp", "OpenVMM")
                                      if (root / "programs" / name).is_dir()}
    if m.windows:
        local = Path(m.env.get("LOCALAPPDATA") or m.home / "AppData" / "Local")
        alias = local / "Microsoft" / "WindowsApps" / "python.exe"
        launcher = local / "Programs" / "Python" / "Launcher"
        result.update(python_alias_first=m.which("python") == alias, launcher=str(launcher) if launcher.exists() else None,
                      cache_bytes={str(path): cache_size(path) for path in (local / "pip" / "cache", local / "npm-cache")})
    return result


def detect(s: Session) -> dict[str, Any]:
    # Inspect configured paths without running the interpreter named by a marker or changing the planning session.
    from copy import copy
    s = copy(s)
    s.inspection = True
    recorded = s.recorded_venv()
    tools = {tool: (str(s.found(tool)) if s.found(tool) else None) for tool in TOOL_TITLES}
    questions = []
    for q in QUESTIONS:
        entry = {"id": q.id, "text": q.text(s), "suggested": q.suggest(s), "applies_now": q.applies(s)}
        if q.when:
            entry["when"] = q.when
        if q.id == "tools_venv" and recorded:
            entry.update(applies_now=not s.interpreter(s.tools_dir().joinpath(*VENV)).is_file(),
                         saved=str(recorded), status="unverified",
                         when="planning cannot use the saved venv and the default interpreter is absent")
        if q.options:
            entry["options"] = list(q.options)
        if q.kind == "tool":
            entry["answers"] = "y, n, {\"folder\": <folder>} or {\"existing\": <executable or folder>}"
            if s.default_folder(q.id) is None:
                entry["answers"] = 'y, n or {"existing": <executable or folder>}'
        if q.id == "project_mode":
            entry["optional"] = "omit for a full workspace"
        elif q.id == "codex_clients":
            entry["optional"] = "omit for both Codex clients in a full workspace"
        elif q.id == "gemini":
            entry["optional"] = "omit to write GEMINI.md"
        elif q.id == "agent_context":
            entry["optional"] = "omit to share"
        elif q.id in ("research_browser", "coderabbit"):
            entry["optional"] = "omit for n"
        elif not q.required:
            entry["optional"] = "an empty string leaves a placeholder or nothing"
        questions.append(entry)
    return {
        "ok": True,
        "system": s.m.system,
        "preferences": preferences(s.m),
        "wsl": s.m.wsl,
        "python": sys.version.split()[0],
        "variables": {name: s.m.env.get(name) for name in VARIABLES},
        "venv": str(s.venv_python()) if s.venv_python().is_file() else None,
        "free_space_mb": {name: {"folder": str(folder), "free": (s.free(folder) or (None, None))[1]}
                          for name, folder in [*((name, s.var(name)) for name in VARIABLES), ("home", s.m.home)]
                          if folder is not None},
        "tools": tools,
        "skill": {"name": s.skill_name(), "source": str(s.skill_root),
                  "target": str(s.skill_target()) if s.skill_target() else None,
                  "state": tree_state(s.skill_root, s.skill_target())},
        "questions": questions,
        "next": "Ask the owner each question whose applies_now is true, or whose 'when' holds after the earlier "
                "answers; write the answers as one JSON object keyed by id; run setup with --answers <file> to see "
                "the plan; show the owner the whole plan, and run again with --apply only after the owner's yes.",
    }


def collect(s: Session, raw: dict[str, Any]) -> None:
    """Check the answers file: every question that applies needs an answer, and nothing else may be given."""
    unknown = sorted(set(raw) - set(QUESTIONS_BY_ID) - BOOTSTRAP_IDS)
    if unknown:
        raise SetupStop(f"unknown answer ids: {unknown}")
    missing = []
    for q in QUESTIONS:
        # An explicit folder replaces a saved choice. The default answer is only a fallback.
        if q.id == "tools_venv" and q.id in raw:
            answer = check_answer(s, q, raw[q.id])
            if answer != "n" or q.applies(s):
                s.answers[q.id] = answer
            continue
        if not q.applies(s):
            continue
        if q.id not in raw:
            if q.assumed:
                s.answers[q.id] = check_answer(s, q, q.suggest(s))
                s.assumed.append(q.id)
            elif q.required:
                missing.append(q.id)
            continue
        s.answers[q.id] = check_answer(s, q, raw[q.id])
    if missing:
        raise SetupStop("no answer for: " + ", ".join(missing) + "; run --detect for the questions")


def console_ask(s: Session, read: Callable[[str], str] = input) -> None:
    for q in QUESTIONS:
        if not q.applies(s):
            continue
        suggested = q.suggest(s)
        declined = False
        while True:
            print()
            print(q.text(s))
            if q.kind == "tool":
                hint = "[Y/n, c = another folder, p = an existing installation]"
                if s.default_folder(q.id) is None:
                    hint = "[Y/n, p = an existing installation]"
                if str(suggested).lower() == "n":
                    hint = hint.replace("[Y/n", "[y/N")
            elif q.kind in ("yn", "folder", "profile"):
                hint = "[Y/n]" if str(suggested).lower() != "n" else "[y/N]"
                if q.kind != "yn":
                    hint = f"[Y = {suggested}, n, or another folder]"
            elif q.kind == "venv":
                hint = "[N, or the venv's folder]"
            elif q.options:
                options = ("y", "n") if q.id == "hooks" and s.value("project_mode") == "codex-cli" else q.options
                hint = f"[{' / '.join(options)}; Enter = {suggested}]"
            else:
                hint = f"[Enter = {suggested}]" if suggested not in (None, "") else ""
            reply = read(f"{hint} > ").strip()
            if reply == "" and suggested is not None:
                reply = suggested
            try:
                if q.kind == "tool" and reply.lower() in ("c", "p"):
                    reply = tool_detail(s, q, reply.lower(), read)
                    if reply is None:
                        continue
                s.answers[q.id] = check_answer(s, q, reply)
                break
            except SetupStop as exc:
                if q.kind == "folder" and str(reply).lower() in NO and not declined:
                    declined = True
                    print(f"Setup cannot go on without {', '.join(VARIABLES)}. Answer n again to stop.")
                    continue
                if q.kind == "folder" and declined and str(reply).lower() in NO:
                    raise
                print(f"  {exc}")


def tool_detail(s: Session, q: Question, letter: str, read: Callable[[str], str]) -> Any:
    if letter == "c":
        if s.default_folder(q.id) is None:
            print("  This tool installs into its own folder.")
            return None
        folder = read("Folder to install into > ").strip()
        return {"folder": folder} if folder else None
    while True:
        given = read(f"Path to {TOOL_TITLES[q.id]} or its folder (Enter = look again, q = stop) > ").strip()
        if given.lower() == "q":
            raise SetupStop("stopped at the person's answer")
        if not given:  # looks again: an installation made meanwhile is taken, else the question is asked again
            found = s.found(q.id)
            if found:
                return {"existing": str(found)}
            print("  Still not found.")
            return None
        if existing_tool(s.m, q.id, given):
            return {"existing": given}
        print(f"  No {TOOL_TITLES[q.id]} installation there.")


# ---------------------------------------------------------------- the plan

def hook_targets(s: Session):
    choice = s.value("hooks")
    if s.value("project_mode") == "codex-cli":
        return ["codex"] if choice in ("y", "codex") else []
    return [name for name in ("claude", "codex") if choice in ("y", name)]


def hook_clients(s: Session) -> list[str]:
    targets = hook_targets(s)
    clients = ["claude"] if "claude" in targets else []
    if "codex" in targets:
        clients.extend("codex-" + name for name in ("cli", "vscode") if s.value("codex_clients") in ("both", name))
    return clients


def hook_change_needed(s: Session, root: Path, harness: str) -> bool:
    """Ask the skill installer to compare existing settings using the selected interpreter, without applying."""
    relative = ".claude/settings.local.json" if harness == "claude" else ".codex/hooks.json"
    if not (root / relative).is_file():
        return True
    relative_checker = "scripts/context_management/check_hooks.py"
    planned = s.venv_python()
    if planned.is_file():
        args = python_command(s, skill_script(s, relative_checker), "--project-root", str(root), "--install", harness)
    else:
        # The kept copy may predate --planned-python. Only preview with this setup's bundled checker.
        args = [sys.executable, "-X", "utf8", "-I", "-B", str(s.skill_root / relative_checker),
                "--project-root", str(root), "--install", harness, "--planned-python", str(planned)]
    result = s.runner.run(args, env=child_env(s))
    if result.returncode:
        raise SetupStop((result.stdout or result.stderr or "Hook comparison failed").strip())
    return not result.stdout.startswith("KEEP ")


def build_plan(s: Session) -> list[Step]:
    s.freeze()
    steps: list[Step] = []
    if not s.m.windows and any(not s.m.env.get(name) for name in VARIABLES):
        values = {name: str(s.var(name)) for name in VARIABLES}
        assumed = f" ({', '.join(s.assumed)}: not in the answers file, so its usual folder)" if s.assumed else ""
        steps.append(Step(f"Write {', '.join(f'{k}={v}' for k, v in values.items())} to ~/.profile and make the "
                          f"folders{assumed}", lambda: write_variables(s, values), critical=True))
    chosen = s.answers.get("tools_venv")
    if chosen and chosen != "n" and Path(chosen) != s.recorded_venv():
        steps.append(Step(f"Run the context tools with the venv {chosen}, saved in "
                          f"{s.tools_dir().joinpath(*TOOLS_VENV_FILE)}", lambda: save_tools_venv(s, Path(chosen)),
                          critical=True))
    elif not s.venv_python().is_file():
        steps.append(Step(f"Make the venv {s.venv_python().parent.parent}", lambda: make_venv(s), critical=True))
    for tool in ("vscode", "git", "claude", "codex"):
        choice = s.tool_choice(tool)
        if choice["action"] == "found":
            s.paths[tool] = Path(choice["path"])
        elif choice["action"] == "existing":
            s.paths[tool] = Path(choice["path"])
            steps.append(Step(f"Use {TOOL_TITLES[tool]} at {choice['path']}", lambda: "recorded"))
        elif choice["action"] == "install":
            where = choice["folder"] or ("the package manager" if tool == "git" else s.m.home / ".local" / "bin")
            steps.append(Step(f"Install {TOOL_TITLES[tool]} into {where}",
                              lambda tool=tool, choice=choice: INSTALLERS[tool](s, choice)))
    missing = selected_extensions(s) if s.will_have("vscode") else []
    if missing:
        steps.append(Step(f"Install the VS Code extensions {', '.join(missing)}", lambda: install_extensions(s)))
    if s.path_folders() and s.value("path") == "y":
        steps.append(Step(f"Add to the user PATH: {', '.join(map(str, s.path_folders()))}", lambda: add_path(s)))
    if QUESTIONS_BY_ID["claude_git_bash"].applies(s) and s.value("claude_git_bash") == "y":
        steps.append(Step(f"Set CLAUDE_CODE_GIT_BASH_PATH={git_bash(s)} in ~/.claude/settings.json",
                          lambda: claude_git_bash(s)))
    profile = s.answers.get("research_browser", "n")   # only an answer opens a browser, never the suggestion
    if profile != "n" and not BROWSER.installed(Path(profile)):
        steps.append(Step(f"Make the Chrome profile {profile} and open Chrome on it, where you add the Playwright Extension",
                          lambda: research_browser(s, Path(profile))))
    state = tree_state(s.skill_root, s.skill_target())
    if state == "missing" or (state == "different" and s.value("skill_copy") == "replace") or state == "unknown":
        steps.append(Step(f"Copy this skill into {s.skill_target() or '$DEVSKILLS'}", lambda: copy_skill(s)))
    if s.value("skills") != "none" and links_needed(s, state):
        steps.append(Step(f"Link skills ({s.value('skills')}) for {s.value('skill_harnesses')} in your home folder",
                          lambda: link_user_skills(s)))
    if s.value("project") == "y":
        s.project_dry_run = plan_project(s)
        project_step = project_change(s, s.project_dry_run)
        if project_step:
            steps.append(project_step)
        root = s.project_root()
        targets = [name for name in hook_targets(s) if root and hook_change_needed(s, root, name)]
        if targets:
            steps.append(Step("Install project hooks for " + ", ".join(targets), lambda: install_hooks(s, targets)))
    return steps


def links_needed(s: Session, skill_state: str) -> bool:
    """Whether any chosen skill is not yet linked from the user's skills folders to its folder in DEVSKILLS. A copy that
    is kept or replaced keeps its folder's path, so links that already reach that path stay right."""
    skills = s.var("DEVSKILLS")
    if skills is None or not skills.is_dir() or skill_state in ("missing", "unknown"):
        return True
    names = s.available_skills() if s.value("skills") == "all" else str(s.value("skills")).split(",")
    harness = str(s.value("skill_harnesses"))
    folders = [s.m.home / ".claude" / "skills"] if harness in ("both", "claude") else []
    folders += [s.m.home / ".agents" / "skills"] if harness in ("both", "codex") else []
    return any(os.path.realpath(folder / name) != os.path.realpath(skills / name) or not (folder / name).exists()
               for folder in folders for name in names)


# ---------------------------------------------------------------- checks before anything is written

def existing_ancestor(path: Path) -> Path:
    return next((candidate for candidate in (path, *path.parents) if candidate.exists()), Path(path.anchor or "."))


def free_mb(path: Path) -> tuple[int, int] | None:
    """The device and free MB of the filesystem that holds path or its nearest existing parent; None if unreadable."""
    anchor = existing_ancestor(path)
    try:
        return anchor.stat().st_dev, shutil.disk_usage(anchor).free // (1 << 20)
    except OSError:
        return None


def folder_problem(folder: Path, what: str, ours: Callable[[Path], bool] = lambda path: False) -> str | None:
    """Why setup cannot install into a folder: it is a file, or it already holds files setup did not put there."""
    if not folder.exists():
        return None
    if not folder.is_dir():
        return f"{what} {folder} is a file, not a folder"
    if ours(folder) or not any(folder.iterdir()):
        return None
    return f"{what} {folder} already holds other files; empty it or choose another folder"


def sudo_problems(s: Session) -> list[str]:
    """Git on Linux comes from the package manager, which needs root; check now that this run can get it."""
    manager = next((name for name in PACKAGE_MANAGERS if s.m.which(name)), None)
    if manager is None:
        return [f"Git: none of {', '.join(PACKAGE_MANAGERS)} was found; install Git with the system's own tool, "
                "or answer git with n"]
    if s.m.root_user:
        return []
    if s.m.which("sudo") is None:
        return ["Git: installing it needs root, and sudo is missing; run setup as root, install Git first, or answer "
                "git with n"]
    done = s.runner.run(["sudo", "-n", "true"])
    if done.returncode == 0:
        return []
    message = ((done.stderr or "") + (done.stdout or "")).strip()
    if "password" in message.lower():
        if s.m.interactive:
            return []  # sudo asks for the password in this console when the step runs
        return ["Git: sudo needs a password, and this shell cannot type one; run setup in a terminal, install Git "
                "first, or answer git with n"]
    return [f"Git: sudo refuses this account ({message[:160] or f'exit status {done.returncode}'}); install Git as an "
            "administrator, or answer git with n"]


def preflight(s: Session) -> list[str]:
    """What would stop the planned steps, found before anything is written: room, network, sudo and target folders."""
    problems: list[str] = []
    room: dict[int, dict[str, Any]] = {}

    def need(folder: Path | None, mb: int, what: str) -> None:
        if folder is None:
            return
        found = s.free(folder)
        if found is None:
            problems.append(f"the free space for {folder} could not be read")
            return
        entry = room.setdefault(found[0], {"free": found[1], "needed": 0, "what": [], "folder": existing_ancestor(folder)})
        entry["needed"] += mb
        entry["what"].append(what)

    venv = s.venv_python().parent.parent
    if not s.venv_python().is_file():
        need(venv, 150, "the venv")
        problems.append(folder_problem(venv, "The venv folder", lambda path: (path / "pyvenv.cfg").is_file()) or "")
    hosts: list[str] = []
    for tool in TOOL_TITLES:
        choice = s.tool_choice(tool)
        if choice["action"] != "install":
            continue
        if tool == "git" and not s.m.windows:
            problems += sudo_problems(s)
            continue
        download, install = TOOL_ROOM[tool]
        need(downloads(s), download, f"the {TOOL_TITLES[tool]} download")
        need(Path(choice["folder"]) if choice["folder"] else s.m.home / ".local", install, TOOL_TITLES[tool])
        if s.m.windows and tool in ("vscode", "git"):
            problems.append(folder_problem(Path(choice["folder"]), f"The {TOOL_TITLES[tool]} folder") or "")
        hosts += [host for host in TOOL_HOSTS[tool] if host not in hosts]
    state = tree_state(s.skill_root, s.skill_target())
    if state in ("missing", "unknown") or (state == "different" and s.value("skill_copy") == "replace"):
        need(s.skill_target(), 50, "the skill copy")
    for entry in room.values():
        if entry["free"] < entry["needed"] + ROOM_MARGIN_MB:
            problems.append(f"the drive of {entry['folder']} has {entry['free']} MB free; {', '.join(entry['what'])} "
                            f"need about {entry['needed']} MB, and setup keeps {ROOM_MARGIN_MB} MB to spare")
    for host in hosts:
        reason = s.net.reachable(host)
        if reason:
            problems.append(f"{host} cannot be reached ({reason}); check the network or proxy, then run setup again")
    return [problem for problem in problems if problem]


# ---------------------------------------------------------------- doing it

def child_env(s: Session) -> dict[str, str]:
    env = dict(s.m.env)
    for name in VARIABLES:
        value = s.var(name)
        if value:
            env[name] = str(value)
    return env


def write_text(path: Path, text: str) -> None:
    """Put a file in its place in one step, through a new file with a new name, so that no link waiting there is written to."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.urandom(4).hex()}.setup-tmp")
    handle = temporary.open("xb")   # before the try: a file that is there already is not this call's to delete
    try:
        with handle:
            handle.write(text.encode("utf-8"))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def profile_block(text: str, name: str, lines: list[str]) -> str:
    """The profile text with the named block replaced, or added at the end, holding these lines."""
    start, end = f"# >>> {PROFILE_MARK}: {name} >>>", f"# <<< {PROFILE_MARK}: {name} <<<"
    block = "\n".join([start, *lines, end])
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if pattern.search(text):
        return pattern.sub(lambda match: block, text, count=1)
    return text + ("" if text.endswith("\n") or not text else "\n") + block + "\n"


def sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def write_variables(s: Session, values: dict[str, str]) -> str:
    for value in values.values():
        Path(value).mkdir(parents=True, exist_ok=True)
    profile = s.m.home / ".profile"
    text = profile.read_text(encoding="utf-8") if profile.is_file() else ""
    write_text(profile, profile_block(text, "variables", [f"export {k}={sh_quote(v)}" for k, v in values.items()]))
    s.m.env.update(values)
    return f"written to {profile}; new terminals have them"


def save_tools_venv(s: Session, venv: Path) -> str:
    problem = s.tools_python_problem(venv)
    if problem:
        raise StepFailed(f"{problem}, so it cannot run the tools; nothing was saved")
    saved = s.tools_dir().joinpath(*TOOLS_VENV_FILE)
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(f"{venv}\n", encoding="utf-8", newline="\n")
    return f"the tools run with {venv}"


def make_venv(s: Session) -> str:
    venv = s.venv_python().parent.parent
    venv.parent.mkdir(parents=True, exist_ok=True)
    done = s.runner.run([sys.executable, "-m", "venv", str(venv)])
    if done.returncode != 0 and "ensurepip" in (done.stdout or "") + (done.stderr or ""):
        shutil.rmtree(venv, ignore_errors=True)
        done = s.runner.run([sys.executable, "-m", "venv", "--without-pip", str(venv)])
        note = " without pip, because this Python has no ensurepip (Ubuntu: python3-venv); the skill's scripts need none"
    else:
        note = ""
    if done.returncode != 0 or not s.venv_python().is_file():
        raise StepFailed(f"python -m venv failed: {(done.stderr or done.stdout or '').strip()[-400:]}")
    return f"made {venv}{note}"


def check_digest(path: Path, expected: str) -> None:
    expected = expected.lower().removeprefix("sha256:")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        path.unlink(missing_ok=True)
        raise StepFailed(f"{path.name} does not match its published SHA-256 and was deleted")


def downloads(s: Session) -> Path:
    return s.tools_dir() / "cm-setup" / "downloads"


def github_asset(s: Session, repository: str, pattern: str) -> tuple[dict[str, Any], dict[str, Any]]:
    release = s.net.json(GITHUB_LATEST.format(repository))
    matches = [asset for asset in release.get("assets", []) if re.fullmatch(pattern, asset.get("name", ""))]
    if not matches or not str(matches[0].get("digest", "")).startswith("sha256:"):
        raise StepFailed(f"{repository} {release.get('tag_name')}: no asset matching {pattern} with a SHA-256 digest")
    return release, matches[0]


def run_checked(s: Session, command: list[str], what: str, console: bool = False,
                extra: dict[str, str] | None = None) -> str:
    done = s.runner.run(command, env={**child_env(s), **(extra or {})}, console=console)
    if done.returncode != 0:
        output = ((done.stdout or "") + (done.stderr or "")).strip()[-600:] if not console else ""
        raise StepFailed(f"{what} failed with exit status {done.returncode}: {output}")
    return ((done.stdout or "") if not console else "").strip()


def extract(archive: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as bundle:
        bundle.extractall(target, filter="data")


def install_vscode(s: Session, choice: dict[str, Any]) -> str:
    folder = Path(choice["folder"])
    if s.m.windows:
        info = s.net.json(f"{VSCODE_API}/win32-{s.m.arch}-user/stable/latest")
        installer = downloads(s) / Path(urllib.parse.urlparse(info["url"]).path).name
        s.net.download(info["url"], installer)
        check_digest(installer, info["sha256hash"])
        run_checked(s, [str(installer), "/VERYSILENT", "/NORESTART", f"/DIR={folder}",
                        "/MERGETASKS=!runcode,!addtopath", "/copilotcli=none"], "the VS Code installer")
        installer.unlink(missing_ok=True)
        code = folder / "Code.exe"
        s.paths["vscode_bin"] = folder / "bin"
    else:
        info = s.net.json(f"{VSCODE_API}/linux-{s.m.arch}/stable/latest")
        archive = downloads(s) / Path(urllib.parse.urlparse(info["url"]).path).name
        s.net.download(info["url"], archive)
        check_digest(archive, info["sha256hash"])
        extract(archive, folder)
        archive.unlink(missing_ok=True)
        code = newest(list(folder.glob("*/bin/code")) + list(folder.glob("bin/code"))) or folder / "bin" / "code"
        s.paths["vscode_bin"] = code.parent
    if not code.is_file():
        raise StepFailed(f"VS Code {info.get('name')} was installed, but {code} is missing")
    s.paths["vscode"] = code
    return f"VS Code {info.get('name')} at {code}"


def install_git(s: Session, choice: dict[str, Any]) -> str:
    if not s.m.windows:
        manager = next((name for name in PACKAGE_MANAGERS if s.m.which(name)), None)
        if manager is None:
            raise StepFailed("no known package manager; install Git with your system's own tool")
        command = {"apt-get": ["apt-get", "install", "-y", "git"], "dnf": ["dnf", "install", "-y", "git"],
                   "zypper": ["zypper", "--non-interactive", "install", "git"], "apk": ["apk", "add", "git"],
                   "pacman": ["pacman", "-S", "--noconfirm", "git"]}[manager]
        if not s.m.root_user:
            command = ["sudo", *command] if s.m.interactive else ["sudo", "-n", *command]
        run_checked(s, command, " ".join(command), console=s.m.interactive)
        found = s.m.which("git") or Path("/usr/bin/git")
        s.paths["git"] = found
        return f"Git at {found}"
    folder = Path(choice["folder"])
    pattern = r"PortableGit-[0-9.]+-64-bit\.7z\.exe" if s.m.arch == "x64" else r"PortableGit-[0-9.]+-arm64\.7z\.exe"
    release, asset = github_asset(s, "git-for-windows/git", pattern)
    archive = downloads(s) / asset["name"]
    s.net.download(asset["browser_download_url"], archive)
    check_digest(archive, asset["digest"])
    run_checked(s, [str(archive), f"-o{folder}", "-y"], "the PortableGit archive")
    archive.unlink(missing_ok=True)
    git = folder / "cmd" / "git.exe"
    if not git.is_file():
        raise StepFailed(f"PortableGit {release.get('tag_name')} was unpacked, but {git} is missing")
    s.paths["git"] = git
    s.paths["git_bin"] = git.parent
    return f"Git {release.get('tag_name')} at {folder}"


def claude_platform(m: Machine) -> str:
    if m.windows:
        return f"win32-{m.arch}"
    return f"linux-{m.arch}" + ("-musl" if m.musl else "")


def install_claude(s: Session, choice: dict[str, Any]) -> str:
    version = s.net.fetch(f"{CLAUDE_BASE}/latest").decode("utf-8", "replace").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+\S*", version):
        raise StepFailed(f"the Claude Code download service gave no version: {version[:80]!r}")
    manifest = s.net.json(f"{CLAUDE_BASE}/{version}/manifest.json")
    target = claude_platform(s.m)
    checksum = manifest.get("platforms", {}).get(target, {}).get("checksum")
    if not checksum:
        raise StepFailed(f"Claude Code {version} has no build for {target}")
    binary = downloads(s) / f"claude-{version}-{target}{'.exe' if s.m.windows else ''}"
    s.net.download(f"{CLAUDE_BASE}/{version}/{target}/{s.m.exe('claude')}", binary)
    check_digest(binary, checksum)
    if not s.m.windows:
        binary.chmod(0o755)
    try:
        run_checked(s, [str(binary), "install", "latest"], "claude install")
    finally:
        binary.unlink(missing_ok=True)
    installed = s.m.home / ".local" / "bin" / s.m.exe("claude")
    if not installed.is_file():
        raise StepFailed(f"claude install finished, but {installed} is missing")
    s.paths["claude"] = installed
    s.paths["claude_bin"] = installed.parent
    return f"Claude Code {version} at {installed}"


def codex_target(m: Machine) -> str:
    cpu = "aarch64" if m.arch == "arm64" else "x86_64"
    return f"{cpu}-pc-windows-msvc" if m.windows else f"{cpu}-unknown-linux-musl"


def install_codex(s: Session, choice: dict[str, Any]) -> str:
    folder = Path(choice["folder"])
    name = f"codex-package-{codex_target(s.m)}.tar.gz"
    release, asset = github_asset(s, "openai/codex", re.escape(name))
    version = str(release.get("tag_name", "")).removeprefix("rust-v") or "latest"
    archive = downloads(s) / name
    s.net.download(asset["browser_download_url"], archive)
    check_digest(archive, asset["digest"])
    target = folder / version
    extract(archive, target)
    archive.unlink(missing_ok=True)
    codex = newest(list(target.glob(f"bin/{s.m.exe('codex')}")) + list(target.glob(f"*/bin/{s.m.exe('codex')}")))
    if codex is None:
        raise StepFailed(f"Codex {version} was unpacked into {target}, but bin/{s.m.exe('codex')} is missing")
    if not s.m.windows:
        codex.chmod(0o755)
    s.paths["codex"] = codex
    s.paths["codex_bin"] = codex.parent
    return f"Codex {version} at {codex}"


INSTALLERS: dict[str, Callable[[Session, dict[str, Any]], str]] = {
    "vscode": install_vscode, "git": install_git, "claude": install_claude, "codex": install_codex}


def install_extensions(s: Session) -> str:
    code = s.paths.get("vscode") or s.found("vscode")
    if code is None:
        raise StepFailed("VS Code is not installed")
    if s.m.windows and code.name.lower() == "code.exe":
        command = [str(code.parent / "bin" / "code.cmd")]
    else:
        command = [str(code)]
    # In WSL, Linux VS Code's code script asks before it runs, which a step without input answers no; the person chose
    # Linux VS Code at its question, and the script's own message names this variable for skipping that prompt.
    extra = {"DONT_PROMPT_WSL_INSTALL": "1"} if s.m.wsl else None
    wanted = selected_extensions(s)
    if not wanted:
        if not missing_extensions(s):
            return "already installed: " + ", ".join(EXTENSIONS)
        return "no selected extension is missing"
    done = []
    for extension in wanted:
        try:
            run_checked(s, [*command, "--install-extension", extension], f"installing {extension}", extra=extra)
        except StepFailed as exc:
            if "error while loading shared libraries" in str(exc):
                raise StepFailed(f"{exc} VS Code needs the libraries a Linux desktop has; on a minimal system, install "
                                 "VS Code from Microsoft's .deb or .rpm package instead, which brings them.") from exc
            raise
        done.append(extension)
    return "installed " + ", ".join(done)


def joined_path(existing: str, folders: list[Path], separator: str) -> str:
    parts = [part for part in existing.split(separator) if part]
    known = {os.path.normcase(os.path.normpath(part)) for part in parts}
    added = [str(folder) for folder in folders if os.path.normcase(os.path.normpath(str(folder))) not in known]
    return separator.join(parts + added)


def add_path(s: Session) -> str:
    folders = [folder for folder in s.path_folders() if folder.is_dir()]
    if not folders:
        raise StepFailed("none of the tools' folders exists, so PATH was left alone")
    if s.m.windows:
        import ctypes
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            try:
                current, kind = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                current, kind = "", winreg.REG_EXPAND_SZ
            winreg.SetValueEx(key, "Path", 0, kind if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ)
                              else winreg.REG_EXPAND_SZ, joined_path(current, folders, ";"))
        result = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(result))
    else:
        profile = s.m.home / ".profile"
        text = profile.read_text(encoding="utf-8") if profile.is_file() else ""
        line = "export PATH=\"$PATH:" + ":".join(str(folder).replace('"', "") for folder in folders) + "\""
        write_text(profile, profile_block(text, "path", [line]))
    s.m.env["PATH"] = joined_path(s.m.env.get("PATH", ""), folders, os.pathsep)
    return "new terminals find " + ", ".join(map(str, folders))


def claude_git_bash(s: Session) -> str:
    settings = s.m.home / ".claude" / "settings.json"
    data: dict[str, Any] = {}
    if settings.is_file():
        try:
            data = json.loads(settings.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise StepFailed(f"{settings} is not valid JSON, so it was left alone: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("env", {}), dict):
        raise StepFailed(f"{settings} has no settings object with an env object, so it was left alone")
    data.setdefault("env", {})["CLAUDE_CODE_GIT_BASH_PATH"] = str(git_bash(s))
    write_text(settings, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return f"set in {settings}"


def research_browser(s: Session, profile: Path) -> str:
    chrome = BROWSER.find_chrome(s.m.windows, s.m.env)
    if chrome is None:
        raise StepFailed("Google Chrome was not found")
    return BROWSER.make(profile, chrome)


def copy_skill(s: Session) -> str:
    target = s.skill_target()
    if target is None:
        raise StepFailed("DEVSKILLS is not set")
    if target.exists():
        old = s.tools_dir() / "cm-setup" / "replaced" / f"{target.name}-{s.stamp}"
        old.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target), str(old))
    shutil.copytree(s.skill_root, target, ignore=shutil.ignore_patterns("__pycache__", ".git"))
    return f"copied to {target}"


def skill_script(s: Session, relative: str) -> Path:
    """The script in the skill's DEVSKILLS copy when there is one, so projects take their tools from that copy. When
    the owner chose to replace that copy, this copy's script is what will be there, so the plan uses it even before
    the copy is made."""
    target = s.skill_target()
    replacing = s.answers.get("skill_copy") == "replace"
    if target and not replacing and (target / relative).is_file():
        return target / relative
    return s.skill_root / relative


def check_initializer(script: Path, cli_only: bool = False, reviews: bool = False) -> None:
    """A retained initializer must read both setup choices before it can plan a project."""
    validator = script.with_name("validate-project-setup.py")
    try:
        source = script.read_text(encoding="utf-8")
        validation = validator.read_text(encoding="utf-8")
    except OSError as exc:
        raise StepFailed(f"Cannot check {script} and its validator: {exc}") from exc
    if "V.python_venv(" not in source or "\ndef python_venv(" not in validation:
        missing = "workspace.python_venv"
    elif 'manifest["context"].get("hook_clients")' not in source:
        missing = "context.hook_clients"
    elif cli_only and ("V.cli_only(" not in source or "def cli_only(" not in validation):
        missing = "context.project_mode"
    elif not cli_only and ("V.router_imports(" not in source or "\ndef router_imports(" not in validation):
        missing = "context.router_imports"
    elif "V.git_blocks(" not in source or "\ndef git_blocks(" not in validation:
        missing = "git_blocks"   # without it, a kept copy would set up a project whose agents can commit and push
    elif reviews and ("V.coderabbit_reviews(" not in source or "\ndef coderabbit_reviews(" not in validation):
        missing = "coderabbit_reviews"   # without it, a kept copy would leave the rule out and say nothing
    else:
        return
    raise StepFailed(f"{script} lacks support for {missing}. Update the skill's DEVSKILLS copy instead of "
                     "keeping it, then run setup again")


def python_command(s: Session, script: Path, *args: str) -> list[str]:
    python = s.venv_python() if s.venv_python().is_file() else Path(sys.executable)
    return [str(python), "-X", "utf8", "-I", "-B", str(script), *args]


def link_user_skills(s: Session) -> str:
    args = ["--skills-root", str(s.var("DEVSKILLS"))]
    if s.value("skills") != "all":
        for name in str(s.value("skills")).split(","):
            args += ["--skill", name]
    if s.value("skill_harnesses") != "both":
        args += ["--harness", str(s.value("skill_harnesses"))]
    output = run_checked(s, python_command(s, skill_script(s, "scripts/install/link_skills.py"), *args, "--apply"),
                         "link_skills.py")
    return output.splitlines()[-1] if output else "linked"


def project_venv_default(s: Session) -> Path:
    """Where a new venv for the project goes: DEVROOT/Python/venvs/<project name in lower case>."""
    name = str(s.value("project_name") or "project").lower()
    return (s.var("DEVROOT") or s.m.home / "dev") / "Python" / "venvs" / name


def shown_name(s: Session, root: Path) -> str:
    """The project's name in its window title, launcher and documents: the folder's name without the owner's prefix."""
    return root.name.removeprefix(str(s.value("name_prefix") or "")) or root.name


def without_router(context: dict[str, Any], router: str) -> None:
    """Take a router and its checkpoint out of the manifest's context."""
    context["required_documents"].remove(context["checkpoints"][router])
    context["router_imports"].pop(router, None)
    for field in ("objectives", "router_targets", "checkpoints"):
        del context[field][router]


def project_manifest(s: Session) -> dict[str, Any]:
    """The setup manifest for the answers, from the skill's own template; it still runs through initialize-project.py."""
    root = s.project_root()
    assert root is not None
    split = s.value("layout") == "split"
    template = "split-root.setup-manifest.template.json" if split else "setup-manifest.template.json"
    text = (s.skill_root / "assets" / template).read_text(encoding="utf-8")
    name = root.name
    workspace = str(s.value("workspace_file")).replace("\\", "/")
    values = {
        "__PROJECT_IDENTITY__": shown_name(s, root), "__PROJECT_ROOT__": str(root), "__CONTEXT_ROOT__": str(root),
        "__SOURCE_ROOT__": str(s.value("source_root") or root), "__PROJECT_NAME__": name, "__CONTEXT_NAME__": name,
        "__SOURCE_NAME__": Path(str(s.value("source_root") or root)).name, "__LAUNCHER_FILE__": f"open_{shown_name(s, root)}_vscode.cmd",
    }
    manifest = fill(json.loads(text), values)
    leftover = re.findall(r"__[A-Z][A-Z0-9_]*__", json.dumps(manifest))
    if leftover:
        raise StepFailed(f"the manifest template kept placeholders: {sorted(set(leftover))}")
    manifest["project"]["name_prefix"] = s.value("name_prefix") or ""
    manifest["paths"]["workspace"] = workspace
    manifest["launcher"]["workspace_relative"] = workspace.replace("/", "\\")
    manifest["context"]["path_variables"] = list(VARIABLES)
    manifest["context"]["hook_clients"] = hook_clients(s)
    # The shared research store is a folder of every project's workspace and a write root for both agents, not a link.
    research = s.var("RESEARCH")
    same = lambda path: os.path.normcase(os.path.realpath(str(path)))   # through links, as validation compares them
    if research and same(research) not in {same(root), same(s.value("source_root") or root)}:
        manifest["project"]["auxiliary_roots"].append(str(research))
        manifest["workspace"]["folder_order"].append(str(research))
        taken = {str(folder).casefold() for folder in manifest["workspace"]["folder_names"]}
        manifest["workspace"]["folder_names"].append(
            RESEARCH_OTHER_NAME if RESEARCH_FOLDER_NAME.casefold() in taken else RESEARCH_FOLDER_NAME)
        for provider in ("claude", "codex"):
            manifest["providers"][provider]["access_roots"].append(str(research))
    brief = manifest["context"]["brief"]
    for key in ("purpose", "boundaries", "publication"):
        brief[key] = s.value(key) or None
    if s.value("coderabbit") == "y":   # left out otherwise, so the manifests of earlier setups still match
        manifest["coderabbit_reviews"] = True
    objectives = manifest["context"]["objectives"]
    objectives["CLAUDE.md"] = s.value("objective_claude") or None
    objectives["AGENTS.md"] = s.value("objective_codex") or None
    objectives["GEMINI.md"] = s.value("objective_gemini") or None
    if s.value("project_mode") == "codex-cli" or s.value("gemini") != "y":
        without_router(manifest["context"], "GEMINI.md")
    if s.value("agent_context") == "separate":   # a full router for each agent, which validation lets differ
        manifest["context"]["router_imports"], manifest["context"]["router_parity"] = {}, None
    existing = str(s.value("project_venv") or "n")
    if existing != "n":
        manifest["workspace"]["python_venv"] = {"path": existing, "create": False}
    elif s.value("project_venv_create") == "y":
        manifest["workspace"]["python_venv"] = {"path": str(project_venv_default(s)), "create": True}
    else:   # no to both: the project shares the venv that runs the context tools
        manifest["workspace"]["python_venv"] = {"path": str(s.venv_python().parent.parent), "create": False}
    chosen = str(s.value("project_skills"))
    if chosen != "none":
        source: dict[str, Any] = {"root": str(s.var("DEVSKILLS"))}
        if chosen != "all":
            source["include"] = chosen.split(",")
        manifest["skill_sources"] = [source]
    if s.value("project_mode") == "codex-cli":
        context = manifest["context"]
        context["project_mode"] = "codex-cli"
        context["router_parity"] = None
        without_router(context, "CLAUDE.md")
        manifest["required_folders"] = [name for name in manifest["required_folders"]
                                        if name not in (".claude", "work/temp")]
        del manifest["providers"]["claude"]
        del manifest["paths"]["claude_settings"], manifest["paths"]["workspace"]
        manifest["workspace"]["terminal"] = None
        manifest["paths"]["launcher"] = None
        manifest["launcher"]["enabled"] = False
        for source in manifest["skill_sources"]:
            source["harnesses"] = ["codex"]
    elif s.m.windows:
        # The template's terminal loads the Visual Studio developer shell, which is left out where none is installed.
        manifest["workspace"]["terminal"]["developer_shell"] = visual_studio(s.m)
        code = s.paths.get("vscode") or s.found("vscode")
        manifest["launcher"]["code_exe"] = str(code) if code and code.name.lower() == "code.exe" else None
    else:
        manifest["paths"]["launcher"] = None
        manifest["launcher"]["enabled"] = False
        manifest["workspace"]["terminal"] = None
        manifest["workspace"]["automatic_python_activation"] = None
    return manifest


def visual_studio(machine: Machine) -> bool:
    """Whether the Visual Studio Installer, whose vswhere the terminal profile runs, is on this machine."""
    env = {name.upper(): value for name, value in machine.env.items()}
    folder = env.get("PROGRAMFILES(X86)")
    return bool(folder) and (Path(folder) / "Microsoft Visual Studio/Installer/vswhere.exe").is_file()


def fill(value: Any, values: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {fill(key, values): fill(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [fill(item, values) for item in value]
    if isinstance(value, str):
        for token, replacement in values.items():
            value = value.replace(token, replacement)
    return value


def initialize_command(s: Session, manifest: Path, apply: bool, report: Path | None = None) -> list[str]:
    root = s.project_root()
    args = ["--manifest", str(manifest), "--project-root", str(root)]
    # project_root() and the generated manifest already include the chosen prefix.
    if apply:
        args.append("--apply")
    if report:
        args += ["--report", str(report)]
    script = skill_script(s, "scripts/initialize-project.py")
    check_initializer(script, s.value("project_mode") == "codex-cli", s.value("coderabbit") == "y")
    return python_command(s, script, *args)


def project_change(s: Session, plan: str) -> Step | None:
    root = s.project_root()
    if not re.search(r"^PLAN create=0 update=0 mkdir=0 link=0 conflicts=0$", plan, re.M):
        return Step(f"Set up the project {root}", lambda: setup_project(s))
    s.paths["project"] = root
    expected = project_manifest(s)
    matching = matching_manifest(root, expected)
    if matching:
        s.paths["manifest"] = matching
        return None
    return Step(f"Save the missing setup manifest for {root}", lambda: f"saved {save_manifest(s, expected)}")


def matching_manifest(root: Path, expected: dict[str, Any]) -> Path | None:
    """Only a saved plan for these answers makes a repeat run complete."""
    for path in sorted((root / "work").glob("*_context_setup/setup-manifest.json"), reverse=True):
        try:
            if path.is_file() and json.loads(path.read_text(encoding="utf-8-sig")) == expected:
                return path
        except (OSError, ValueError):
            continue  # Preserve unreadable or malformed history.
    return None


def save_manifest(s: Session, data: dict[str, Any]) -> Path:
    root = s.project_root()
    assert root is not None
    folder = root / "work" / f"{s.stamp}_context_setup"
    try:
        folder.mkdir(parents=True)
    except FileExistsError:
        # A second apply in the same minute must not overwrite the first run's evidence.
        folder = Path(tempfile.mkdtemp(prefix=f"{s.stamp}_", suffix="_context_setup", dir=folder.parent))
    manifest = folder / "setup-manifest.json"
    write_text(manifest, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    s.paths["manifest"] = manifest
    return manifest


def setup_project(s: Session) -> str:
    root = s.project_root()
    assert root is not None
    manifest = save_manifest(s, project_manifest(s))
    done = s.runner.run(initialize_command(s, manifest, True, manifest.parent / "initialize-report.txt"), env=child_env(s))
    print(done.stdout or "", end="")
    if done.returncode not in (0, 3):
        raise StepFailed(f"initialize-project.py exited {done.returncode}: {(done.stderr or '').strip()[-600:]}")
    s.paths["project"] = root
    note = "; the brief or objectives still hold placeholders (see NEXT above)" if done.returncode == 3 else ""
    return f"set up {root}, manifest {manifest}{note}"


def plan_project(s: Session) -> str:
    """The dry run of initialize-project.py for the manifest, written to a temporary folder; nothing else is written."""
    missing = [name for name in VARIABLES if not (s.var(name) and s.var(name).is_dir())]
    if missing:
        return f"(initialize-project.py plans the project once {', '.join(missing)} exist)"
    with tempfile.TemporaryDirectory() as temporary:
        manifest = Path(temporary) / "setup-manifest.json"
        manifest.write_text(json.dumps(project_manifest(s), indent=2) + "\n", encoding="utf-8")
        done = s.runner.run(initialize_command(s, manifest, False), env=child_env(s))
        return (done.stdout or "") + (done.stderr or "")


def install_hooks(s: Session, targets: list[str]) -> str:
    root = s.paths.get("project") or s.project_root()
    script = Path(root) / "context" / "scripts" / "check_hooks.py"
    if not script.is_file():
        raise StepFailed(f"{script} is missing, so the hooks were not installed")
    for harness in targets:
        run_checked(s, python_command(s, script, "--project-root", str(root), "--install", harness, "--apply"),
                    f"check_hooks.py --install {harness}")
    s.hooks_installed = True
    return "installed hooks for " + ", ".join(targets)


def apply_plan(s: Session, steps: list[Step]) -> int:
    failed = 0
    for number, step in enumerate(steps, 1):
        print(f"\n[{number}/{len(steps)}] {step.title}", flush=True)
        try:
            print(f"  done: {step.act()}")
        except (StepFailed, OSError, subprocess.SubprocessError, ValueError, urllib.error.URLError) as exc:
            failed += 1
            print(f"  FAILED: {exc}")
            if step.critical:
                print("  Setup stops here, because the later steps need this one.")
                return 1
    print()
    print(closing(s, failed))
    return 1 if failed else 0


def closing(s: Session, failed: int) -> str:
    lines = [f"SUMMARY steps failed={failed}", "NEXT:"]
    lines.append("1. Open a new terminal, so it has the path variables and PATH changes.")
    lines.append("2. Sign in to each selected client once.")
    if s.paths.get("manifest"):
        lines.append(f"Project manifest: {s.paths['manifest']}")
    if s.paths.get("project"):
        root = s.paths["project"]
        if s.value("project_mode") == "codex-cli":
            opener = f"Open Codex CLI in {root}"
        elif s.m.windows:
            opener = f"Open the project with {root / f'open_{shown_name(s, root)}_vscode.cmd'}"
        else:
            opener = f"Open the project with: code {root / str(s.value('workspace_file'))}"
        done = " The selected hook files are installed, so skip any step there that installs them." if s.hooks_installed else ""
        lines.append(f"3. {opener}, then follow the NEXT list that initialize-project.py printed.{done}")
    lines.append("Record lasting decisions with their source. Readiness remains unverified until machine, "
                 "manifest and selected client checks pass.")
    clients = hook_clients(s) if s.value("project") == "y" else None
    if clients is None or "claude" in clients:
        lines.append("Claude Code: accept workspace trust if selected.")
    if clients is None or "codex-cli" in clients:
        lines.append("Codex CLI: trust the project and review handlers with /hooks if selected.")
    if clients is None or "codex-vscode" in clients:
        lines.append("Codex VS Code: trust the project and use Settings > Hooks or Review hooks if selected.")
    if clients is None or clients:
        selection = " ".join(clients) if clients else "<selected clients>"
        lines.append("Start a new session, send a message and let it finish in each selected client. Verify with "
                     f"validate-project-setup.py --manifest <file> --project-root <folder> --clients {selection}")
    return "\n".join(lines)


# ---------------------------------------------------------------- command line

def run(args: argparse.Namespace, machine: Machine | None = None, read: Callable[[str], str] = input,
        net: Net | None = None, runner: Runner | None = None) -> int:
    m = machine or Machine.current()
    s = Session(m, net=net, runner=runner)
    if sys.version_info < (3, 12):
        raise SetupStop("setup needs Python 3.12 or newer")
    if getattr(args, "maintain", False):
        print(json.dumps(maintenance(m, args.optional), indent=1, ensure_ascii=False))
        return 0
    if m.windows and not args.detect and any(not m.env.get(name) for name in VARIABLES):
        raise SetupStop("DEVROOT, DEVSKILLS, DEVTOOLS and RESEARCH are not all set: start setup with setup.cmd, "
                        "which sets them")
    if args.detect:
        print(json.dumps(detect(s), indent=1, ensure_ascii=False))
        return 0
    if args.answers:
        raw = json.loads(args.answers.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise SetupStop("the answers file must hold one JSON object")
        collect(s, raw)
    elif m.interactive:
        console_ask(s, read)
    else:
        raise SetupStop("this console takes no input: run --detect, then --answers <file>")
    steps = build_plan(s)
    print("\nPLAN:" if steps else "\nPLAN: nothing to change")
    for number, step in enumerate(steps, 1):
        print(f"{number}. {step.title}")
    if s.value("project") == "y":
        print("\nThe project plan from initialize-project.py:")
        print(s.project_dry_run)
    if not steps:
        print("Nothing to do.")
        print(closing(s, 0))
        return 0
    problems = preflight(s)
    if problems:
        print("\nCHECKS FAILED, so nothing was changed:")
        for problem in problems:
            print(f"- {problem}")
        return 2
    print("\nCHECKS passed: free space, the download hosts, sudo where Git needs it, and the target folders.")
    if args.answers and not args.apply:
        if not m.windows:
            print(f"After approval from the skill folder: sh setup.sh --answers {sh_quote(str(args.answers))} --apply")
        print("Nothing was changed. Show the owner this whole plan, and run again with --apply only after the "
              "owner's yes.")
        return 0
    if not args.answers and read("\nApply this plan? [y/N] > ").strip().lower() not in YES:
        print("Nothing was changed.")
        return 2
    return apply_plan(s, steps)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--optional", action="store_true", help="include optional tools in maintenance")
    parser.add_argument("--maintain", action="store_true", help="inventory local paths and issues without changing them")
    parser.add_argument("--detect", action="store_true", help="print findings and questions as JSON; change nothing")
    parser.add_argument("--answers", type=Path, help="a JSON object of answers keyed by question id")
    parser.add_argument("--apply", action="store_true", help="with --answers, carry out the plan")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's files")
    args = parser.parse_args(argv)
    if args.optional and not args.maintain:
        parser.error("--optional requires --maintain")
    if args.self_test:
        if args.work is None:
            parser.error("--self-test needs --work")
        return self_test(args.work.resolve())
    if (args.maintain or args.detect) and (args.apply or args.answers or (args.maintain and args.detect)):
        parser.error("use --detect or --maintain alone")
    if args.apply and not args.answers:
        parser.error("--apply needs --answers; in a console, setup asks before it applies")
    try:
        return run(args)
    except SetupStop as exc:
        print(f"SETUP STOPPED: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nSETUP STOPPED by the person.", file=sys.stderr)
        return 2


# ---------------------------------------------------------------- self-test

class FakeNet(Net):
    def __init__(self, files: dict[str, bytes], down: tuple[str, ...] = ()) -> None:
        self.files = files
        self.down = down
        self.asked: list[str] = []

    def reachable(self, url: str) -> str | None:
        return "no route to host" if url in self.down else None

    def fetch(self, url: str) -> bytes:
        self.asked.append(url)
        if url not in self.files:
            raise StepFailed(f"no fake for {url}")
        return self.files[url]

    def download(self, url: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.fetch(url))


class FakeRunner(Runner):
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
        if command[1:] == ["-c", PYTHON_PROBE] and Path(command[0]).is_file():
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

    def machine(name: str, **extra: Any) -> Machine:
        home = work / name / "home"
        home.mkdir(parents=True, exist_ok=True)
        # ProgramFiles is set so a made-up Windows machine never finds the tools installed on the machine running this.
        env = {"PATH": str(work / name / "empty-bin"), "HOME": str(home),
               "ProgramFiles": str(work / name / "Program Files")}
        env.update(extra.pop("env", {}))
        return Machine(extra.pop("system", "linux"), home, env, **extra)

    def stop_message(call: Callable[[], Any]) -> str:
        try:
            call()
        except SetupStop as exc:
            return str(exc)
        return ""

    # Answers: forms, refusals and missing answers.
    sample = machine("maintenance", system="windows",
                     env={"DEVTOOLS": str(work / "inventory"), "DEVROOT": str(work / "dev")})
    cache = sample.home / "AppData" / "Local" / "pip" / "cache"
    cache.mkdir(parents=True)
    (cache / "item").write_bytes(b"test")
    report = maintenance(sample)
    expect("optional_inventory", "optional_on_path" not in report and "adb" in maintenance(sample, True)["optional_on_path"])
    expect("single_extension", selected_extensions(Session(sample, {"vscode_extensions": "claude"}))
           == ["anthropic.claude-code"] and not selected_extensions(Session(sample, {"vscode_extensions": "n"})))
    solo = Session(sample, {"project": "y", "hooks": "codex", "codex_clients": "cli"})
    expect("selected_clients", hook_clients(solo) == ["codex-cli"] and closing(solo, 0).endswith("--clients codex-cli")
           and "Claude Code:" not in closing(solo, 0) and "VS Code:" not in closing(solo, 0))
    cli_root = work / "cli" / "Startup"
    cli_research = work / "cli" / "research-store"   # setup makes RESEARCH before the project, which needs it to exist
    cli_research.mkdir(parents=True, exist_ok=True)
    cli = Session(machine("cli", system="windows" if os.name == "nt" else "linux", env={"RESEARCH": str(cli_research)}), {
        "project": "y", "project_mode": "codex-cli", "project_folder": str(cli_root), "name_prefix": "Start", "hooks": "y",
        "project_skills": "none", "purpose": "Record the environment.", "boundaries": "This folder.",
        "publication": "Local only.", "objective_codex": "Check the interpreter.", "project_venv": str(sys.prefix)})
    cli.paths["project"] = cli_root
    expect("cli_questions", all(not QUESTIONS_BY_ID[key].applies(cli)
                                for key in ("workspace_file", "objective_claude", "gemini", "objective_gemini",
                                            "agent_context", "codex_clients")))
    expect("cli_opener", "Open Codex CLI" in closing(cli, 0) and "vscode" not in closing(cli, 0).lower())
    check_initializer(SKILL_ROOT / "scripts/initialize-project.py", True)
    cli_data = project_manifest(cli)
    expect("cli_hooks", cli_data["context"]["hook_clients"] == ["codex-cli"])
    cli.answers["hooks"] = "n"
    expect("cli_no_hooks", project_manifest(cli)["context"]["hook_clients"] == [])
    if sys.prefix == sys.base_prefix:
        cli_data["workspace"]["python_venv"] = None
    cli_manifest = work / "cli" / "setup-manifest.json"
    cli_manifest.write_text(json.dumps(cli_data), encoding="utf-8")
    cli_env = {**os.environ, "CODEX_HOME": str(cli.m.home / ".codex")}
    for name in VARIABLES:
        directory = work / "cli" / name
        directory.mkdir()
        cli_env[name] = str(directory)
    missing = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B",
                              str(SKILL_ROOT / "scripts/validate-project-setup.py"), "--project-root",
                              str(cli_root), "--clients", "codex-cli"], env={**cli_env, "DEVTOOLS": ""},
                             capture_output=True, text=True, encoding="utf-8")
    expect("cli_incomplete", missing.returncode == 1 and "INCOMPLETE" in missing.stdout
           and "missing --manifest" in missing.stdout and "DEVTOOLS is missing" in missing.stdout, missing.stdout)
    args = initialize_command(cli, cli_manifest, False)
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
    recovery = project_change(cli, repeated.stdout)
    expect("cli_manifest_plan", recovery is not None and not list(cli_root.glob("work/*_context_setup/setup-manifest.json")))
    if recovery and repeated.returncode == 0:
        recovery.act()
        saved = cli.paths["manifest"]
        expect("cli_manifest_restored", json.loads(saved.read_text(encoding="utf-8")) == project_manifest(cli)
               and str(saved) in closing(cli, 0) and project_change(cli, repeated.stdout) is None)
        saved.write_text("{}", encoding="utf-8")
        replacement = project_change(cli, repeated.stdout)
        if replacement:
            replacement.act()
        expect("cli_preserve_history", saved.read_text(encoding="utf-8") == "{}"
               and cli.paths["manifest"] != saved and project_change(cli, repeated.stdout) is None)
    sample_root = work / "existing-settings"
    settings = sample_root / ".claude" / "settings.local.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"permissions": {}}', encoding="utf-8")
    inspect = Session(sample)
    from unittest.mock import patch
    expect("permissions_only", hook_change_needed(inspect, sample_root, "claude")
           and settings.read_text(encoding="utf-8") == '{"permissions": {}}')
    checker = skill_script(inspect, "scripts/context_management/check_hooks.py")
    run_checked(inspect, python_command(inspect, checker, "--project-root", str(sample_root),
                "--install", "claude", "--apply"), "install fixture hooks")
    with patch.object(inspect, "venv_python", return_value=Path(sys.executable)):
        expect("keep_installed", not hook_change_needed(inspect, sample_root, "claude")
               and json.loads(settings.read_bytes())["permissions"] == {})
    kept = Session(machine("kept-checker", env={"DEVSKILLS": str(work / "retained"),
                   "DEVTOOLS": str(work / "inventory")}, system="windows"), {"skill_copy": "keep"})
    relative_checker = "scripts/context_management/check_hooks.py"
    legacy = kept.skill_target() / relative_checker
    legacy.parent.mkdir(parents=True)
    legacy.write_text("raise SystemExit('unsupported --planned-python')", encoding="utf-8")
    settings.write_text('{"permissions": {}}', encoding="utf-8")
    expect("legacy_permissions_only", skill_script(kept, relative_checker) == legacy
           and hook_change_needed(kept, sample_root, "claude"))
    for harness, relative in (("claude", ".claude/settings.local.json"), ("codex", ".codex/hooks.json")):
        path = sample_root / relative
        path.parent.mkdir(exist_ok=True)
        preview = python_command(inspect, checker, "--project-root", str(sample_root), "--print-expected", harness,
                                 "--planned-python", str(inspect.venv_python()))
        path.write_text(run_checked(inspect, preview, "preview fixture hooks") + "\n", encoding="utf-8", newline="\n")
        expect("kept_preview_" + harness, not hook_change_needed(kept, sample_root, harness))
        expect("recreate_venv_" + harness, not inspect.venv_python().exists()
               and not hook_change_needed(inspect, sample_root, harness))
        path.write_text('{"hooks": {}}', encoding="utf-8")
        expect("kept_conflict_" + harness, "REFUSED" in stop_message(
            lambda: hook_change_needed(kept, sample_root, harness)))
        expect("planned_conflict_" + harness, "REFUSED" in stop_message(
            lambda: hook_change_needed(inspect, sample_root, harness)))
    denied = inspect.runner.run(python_command(inspect, checker, "--project-root", str(sample_root),
                                "--install", "codex", "--planned-python", str(inspect.venv_python()), "--apply"),
                                env=child_env(inspect))
    expect("planned_preview_only", denied.returncode == 2 and "--planned-python" in denied.stderr
           and path.read_text(encoding="utf-8") == '{"hooks": {}}')
    expect("selected_hooks", hook_targets(Session(sample, {"hooks": "claude"})) == ["claude"]
           and hook_targets(Session(sample, {"hooks": "n"})) == []
           and hook_targets(Session(sample, {"hooks": "y"})) == ["claude", "codex"])
    expect("inventory_read_only", report["cache_bytes"][str(cache)] == 4 and not (work / "inventory").exists()
           and report["updates"] == "not checked" and (cache / "item").read_bytes() == b"test")
    record = Path(report["preferences"]["path"])
    record.parent.mkdir(parents=True)
    record.write_text("{", encoding="utf-8")
    expect("invalid_preferences", "invalid" in preferences(sample)["status"])
    record.write_text(json.dumps({"schema": 1, "account": str(sample.home),
                                 "choices": {"DEVROOT": {"value": str(work / "old"), "source": "owner message"}}}),
                      encoding="utf-8")
    expect("preference_conflict", preferences(sample)["conflicts"] == ["DEVROOT"] and not Session(sample).answers)
    other = machine("other", env={"DEVTOOLS": sample.env["DEVTOOLS"]})
    expect("separate_preferences", preferences(other)["status"] == "absent")
    expect("no_claude_folder", "custom install" in stop_message(lambda: check_answer(
        Session(sample), QUESTIONS_BY_ID["claude"], {"folder": str(work / "other")})))
    m = machine("answers")
    s = Session(m)
    default_folder, own_folder = work / "answers" / "tools" / "VSCode", work / "answers" / "Code"
    expect("tool_answers", normalize_tool("Y", default_folder) == {"action": "install", "folder": str(default_folder)}
           and normalize_tool({"folder": str(own_folder)}, default_folder)["folder"] == str(own_folder)
           and normalize_tool("n", None) == {"action": "skip"})
    expect("tool_answer_refused", "tool answer" in stop_message(lambda: normalize_tool("maybe", None))
           and "absolute" in stop_message(lambda: normalize_tool({"folder": "relative"}, default_folder)))
    expect("existing_path_refused", "no Codex installation" in stop_message(
        lambda: check_answer(s, QUESTIONS_BY_ID["codex"], {"existing": str(work)})))
    message = stop_message(lambda: collect(Session(m), {"DEVROOT": "y"}))
    expect("missing_answers_stop", message.startswith("no answer for:") and "DEVSKILLS" in message and "project" in message,
           message)
    expect("unknown_answer_stops", "unknown answer ids" in stop_message(lambda: collect(Session(m), {"colour": "y"})))
    expect("variable_declined_stops", "declined" in stop_message(
        lambda: check_answer(s, QUESTIONS_BY_ID["DEVROOT"], "n")))
    expect("name_refused", "letters" in stop_message(lambda: check_answer(s, QUESTIONS_BY_ID["project_name"], "my project")))
    expect("objective_one_line", "one line" in stop_message(
        lambda: check_answer(s, QUESTIONS_BY_ID["objective_claude"], "a\nb")))

    # Detection finds tools by file, never by running them.
    m = machine("detect")
    tools = work / "detect" / "tools"
    (m.home / ".local" / "bin").mkdir(parents=True)
    (m.home / ".local" / "bin" / "claude").write_text("x", encoding="utf-8")
    (tools / "Codex" / "0.1.0" / "bin").mkdir(parents=True)
    (tools / "Codex" / "0.1.0" / "bin" / "codex").write_text("x", encoding="utf-8")
    expect("detect_known_folders", find_tool(m, "claude", tools) == m.home / ".local" / "bin" / "claude"
           and find_tool(m, "codex", tools) == tools / "Codex" / "0.1.0" / "bin" / "codex"
           and find_tool(m, "vscode", tools) is None)
    m.env["DEVTOOLS"] = str(tools)
    report = detect(Session(m))
    recorded = work / "recorded"
    exe = Session(m).interpreter(recorded)
    exe.parent.mkdir(parents=True)
    exe.touch()
    marker = tools.joinpath(*TOOLS_VENV_FILE)
    marker.parent.mkdir(exist_ok=True)
    marker.write_text(str(recorded), encoding="utf-8")
    inspector = Session(m, runner=FakeRunner(m.home))
    expect("detect_no_marker_execution", detect(inspector)["venv"] == str(exe) and not inspector.runner.commands)
    by_id = {q["id"]: q for q in report["questions"]}
    expect("detect_questions", not by_id["claude"]["applies_now"] and by_id["vscode"]["applies_now"]
           and by_id["DEVROOT"]["applies_now"] and not by_id["DEVTOOLS"]["applies_now"]
           and by_id["project_name"]["suggested"] is None and report["tools"]["codex"], json.dumps(by_id["claude"]))
    windows = machine("windows", system="windows", env={"DEVROOT": "D:/dev", "DEVSKILLS": "D:/dev/SKILLS",
                                                        "DEVTOOLS": "D:/tools"})
    ws = Session(windows, {"git": "y", "claude": "y", "path": "n"})
    on_path = Session(windows, {"git": "y", "claude": "y", "path": "y"})
    expect("windows_git_bash", git_bash(ws) == Path("D:/tools/Git/bin/bash.exe")
           and QUESTIONS_BY_ID["claude_git_bash"].applies(ws)
           and not QUESTIONS_BY_ID["claude_git_bash"].applies(on_path)
           and Path("D:/tools/Git/cmd") in ws.path_folders())
    expect("codex_and_claude_targets", codex_target(windows) == "x86_64-pc-windows-msvc"
           and codex_target(Machine("linux", m.home, {}, arch="arm64")) == "aarch64-unknown-linux-musl"
           and claude_platform(Machine("linux", m.home, {}, musl=True)) == "linux-x64-musl")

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
    one = Session(m, quiet, runner=runner)
    titles = [step.title for step in build_plan(one)]
    installed = install_extensions(one)
    expect("extensions_missing_one", missing_extensions(one) == ["openai.chatgpt"]
           and QUESTIONS_BY_ID["vscode_extensions"].applies(one) and "the Codex extension in" in extensions_text(one)
           and "Install the VS Code extensions openai.chatgpt" in titles and installed == "installed openai.chatgpt"
           and [command[-1] for command in runner.commands if "--install-extension" in command] == ["openai.chatgpt"],
           json.dumps(titles))
    listing(listed, "anthropic.claude-code", "openai.chatgpt", "openai.codex-audio")
    runner = FakeRunner(m.home)
    both = Session(m, quiet, runner=runner)
    expect("extensions_all_listed", missing_extensions(both) == []
           and not QUESTIONS_BY_ID["vscode_extensions"].applies(both)
           and not any(step.title.startswith("Install the VS Code extensions") for step in build_plan(both))
           and install_extensions(both).startswith("already installed") and not runner.commands)
    before = Session(machine("vscode_none"), {"vscode": "y"})
    expect("extensions_before_vscode", missing_extensions(before) == list(EXTENSIONS)
           and QUESTIONS_BY_ID["vscode_extensions"].applies(before)
           and "the Claude Code and Codex extensions in" in extensions_text(before))
    listing(code_root / "data" / "extensions", "anthropic.claude-code", "openai.chatgpt")
    listing(listed, "anthropic.claude-code")
    portable_missing = missing_extensions(Session(m, quiet))
    m.env["VSCODE_EXTENSIONS"] = str(ext_root / "elsewhere")
    listing(ext_root / "elsewhere", "openai.chatgpt")
    moved_missing = missing_extensions(Session(m, quiet))
    del m.env["VSCODE_EXTENSIONS"]
    (code_root / "data" / "extensions" / "extensions.json").write_text("not json", encoding="utf-8")
    broken_missing = missing_extensions(Session(m, quiet))
    expect("extensions_folder_and_bad_list", portable_missing == [] and moved_missing == ["anthropic.claude-code"]
           and broken_missing == list(EXTENSIONS), json.dumps([portable_missing, moved_missing, broken_missing]))

    # A different copy that is kept keeps its path, so links that already reach it need no new step.
    m = machine("links_kept")
    m.env["DEVSKILLS"] = str(work / "links_kept" / "SKILLS")
    copy = work / "links_kept" / "SKILLS" / skill_name(SKILL_ROOT)
    copy.mkdir(parents=True)
    (copy / "SKILL.md").write_text(f"---\nname: {copy.name}\n---\n", encoding="utf-8")
    kept = Session(m, {"skills": "all", "skill_harnesses": "both", "skill_copy": "keep"})
    state = tree_state(SKILL_ROOT, copy)
    needed: list[bool] = []
    for harness in (".claude", ".agents"):
        folder = m.home / harness / "skills"
        folder.mkdir(parents=True)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(copy), str(folder / copy.name))
        else:
            os.symlink(copy, folder / copy.name, target_is_directory=True)
        needed.append(links_needed(kept, state))
    expect("links_kept_for_different_copy", state == "different" and needed == [True, False], f"{state} {needed}")

    # Plan replacements with this copy. Older retained copies can lack either manifest setting.
    old = copy / "scripts" / "initialize-project.py"
    old.parent.mkdir(parents=True)
    old.write_text("# reads workspace.python_interpreter; python_venv is a later setting\n", encoding="utf-8")
    (old.parent / "validate-project-setup.py").write_text("def python_interpreter(c):\n    pass\n", encoding="utf-8")
    replacing = Session(m, {"skills": "all", "skill_harnesses": "both", "skill_copy": "replace"})
    planned = skill_script(replacing, "scripts/initialize-project.py")
    kept_script = skill_script(kept, "scripts/initialize-project.py")
    check_initializer(planned)
    expect("replace_plans_with_incoming_initializer", planned == SKILL_ROOT / "scripts" / "initialize-project.py"
           and kept_script == old, f"{planned} {kept_script}")
    def expect_missing(setting, apply):
        try:
            initialize_command(kept, work / "manifest.json", apply)
        except StepFailed as exc:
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
    text = profile_block("export A=1\n", "variables", ["export DEVROOT='/x'"])
    again = profile_block(text, "variables", ["export DEVROOT='/y'"])
    expect("profile_block", text.startswith("export A=1\n") and again.count(PROFILE_MARK) == 2
           and "'/y'" in again and "'/x'" not in again)
    a, b, c = (str(work / "path" / name) for name in ("a", "b", "c"))
    expect("joined_path", joined_path(os.pathsep.join([a, b]), [Path(b), Path(c)], os.pathsep)
           == os.pathsep.join([a, b, c]))
    expect("sh_quote", sh_quote("it's") == "'it'\"'\"'s'")

    # A whole Linux run from answers: variables, venv, Claude Code and Codex from fake downloads, the skill copy,
    # user links, a project through the real initialize-project.py, and its hooks.
    m = machine("linux_run", interactive=False)
    devroot, skills, devtools = work / "linux_run" / "dev", work / "linux_run" / "dev" / "SKILLS", work / "linux_run" / "tools"
    claude_binary = b"#!/bin/sh\necho claude\n"
    codex_package = tar_bytes({"bin/codex": b"#!/bin/sh\necho codex\n", "codex-package.json": b"{}"})
    net = FakeNet({
        f"{CLAUDE_BASE}/latest": b"9.9.9\n",
        f"{CLAUDE_BASE}/9.9.9/manifest.json": json.dumps({"platforms": {"linux-x64": {
            "checksum": hashlib.sha256(claude_binary).hexdigest()}}}).encode(),
        f"{CLAUDE_BASE}/9.9.9/linux-x64/claude": claude_binary,
        GITHUB_LATEST.format("openai/codex"): json.dumps({"tag_name": "rust-v9.9.0", "assets": [{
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
    status = run(plan_only, m, net=net, runner=runner)
    expect("plan_writes_nothing", status == 0 and not devroot.exists() and not (m.home / ".profile").exists(),
           f"status {status}")
    if os.name == "nt":
        # The run makes a real venv, real links and runs the skill's scripts with it, so it needs a Linux host.
        skip(("linux_run_status", "linux_run_variables", "linux_run_venv", "linux_run_tools", "linux_run_skill_copy",
              "linux_run_user_links", "linux_run_project", "linux_run_manifest", "linux_run_router_commands",
              "linux_run_hooks", "linux_second_plan_empty"), "a whole Linux run needs a Linux host; run it there")
    else:
        status = run(argparse.Namespace(detect=False, answers=answers_file, apply=True), m, net=net, runner=runner)
        project = devroot / "PROJECTS" / "Sample"
        profile = (m.home / ".profile").read_text(encoding="utf-8") if (m.home / ".profile").is_file() else ""
        expect("linux_run_status", status == 0, f"status {status}")
        expect("linux_run_variables", f"export DEVTOOLS='{devtools}'" in profile and "export PATH=" in profile
               and str(devtools / "Codex" / "9.9.0" / "bin") in profile, profile)
        venv = Session(m).venv_python()
        expect("linux_run_venv", venv.is_file(), str(venv))
        expect("linux_run_tools", (m.home / ".local" / "bin" / "claude").is_file()
               and (devtools / "Codex" / "9.9.0" / "bin" / "codex").is_file()
               and not any(downloads(Session(m)).glob("*")))
        expect("linux_run_skill_copy", tree_state(SKILL_ROOT, skills / skill_name(SKILL_ROOT)) == "equal")
        linked = m.home / ".claude" / "skills" / skill_name(SKILL_ROOT)
        expect("linux_run_user_links", linked.is_symlink()
               and (m.home / ".agents" / "skills" / skill_name(SKILL_ROOT)).is_symlink())
        manifests = list(project.glob("work/*_context_setup/setup-manifest.json"))
        expect("linux_run_project", (project / "CLAUDE.md").is_file() and (project / "AGENTS.md").is_file()
               and len(manifests) == 1 and (project / "context" / "scripts" / "tasks.py").is_file())
        if manifests:
            manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
            expect("linux_run_manifest", manifest["launcher"]["enabled"] is False and manifest["paths"]["launcher"] is None
                   and manifest["context"]["brief"]["purpose"] == "Try the setup."
                   and manifest["context"]["path_variables"] == list(VARIABLES)
                   and manifest["project"]["auxiliary_roots"] == [str(devroot / "RESEARCH")])
        router = (project / "CLAUDE.md").read_text(encoding="utf-8") if (project / "CLAUDE.md").is_file() else ""
        expect("linux_run_router_commands", "$DEVTOOLS/Python/venvs/cm/bin/python" in router, router[:600])
        expect("linux_run_hooks", (project / ".claude" / "settings.local.json").is_file()
               and (project / ".codex" / "hooks.json").is_file())
        again = Session(m, net=net, runner=runner)
        collect(again, json.loads(answers_file.read_text(encoding="utf-8")))
        second_steps = build_plan(again)
        expect("linux_second_plan_empty", not second_steps and "create=0 update=0" in again.project_dry_run,
               str([step.title for step in second_steps]))

    # An answers file from before RESEARCH was asked still works: the plan names the usual folder and says so.
    old = Session(machine("old_answers", interactive=False))
    before = {"DEVROOT": str(work / "old" / "dev"), "DEVSKILLS": str(work / "old" / "skills"), "DEVTOOLS": str(work / "old" / "tools")}
    left = stop_message(lambda: collect(old, before))
    old.answers |= {q.id: "n" for q in QUESTIONS if q.id not in old.answers and q.kind in ("tool", "yn", "venv")}
    title = build_plan(old)[0].title if "RESEARCH" not in left else left
    expect("answers_before_research", old.answers.get("RESEARCH") == str(Path(before["DEVROOT"]) / "RESEARCH")
           and "DEVROOT" not in left and f"RESEARCH={Path(before['DEVROOT']) / 'RESEARCH'}" in title
           and "RESEARCH: not in the answers file" in title, title)
    without_root = stop_message(lambda: collect(Session(machine("old_answers_2", interactive=False)), {}))
    expect("other_answers_still_needed", "DEVROOT, DEVSKILLS, DEVTOOLS" in without_root and "RESEARCH" not in without_root,
           without_root)

    # The console: a path variable declined twice stops; Enter, y, a folder and c for another folder are taken.
    m = machine("console", interactive=True)
    replies = iter(["n", "n"])
    message = stop_message(lambda: console_ask(Session(m), lambda prompt: next(replies)))
    expect("console_declined_twice", "declined" in message, message)
    codex_folder = str(work / "console" / "codex")
    replies = iter(["", "y", str(work / "console" / "tools"), "", "", "n", "n", "n", "c", codex_folder, "n", "none",
                    "n"])
    s = Session(m)
    console_ask(s, lambda prompt: next(replies))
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
                raise SetupStop("the replies ran out") from None
        return read

    m = machine("console_p", interactive=True)
    replies = ["", "", "", "", "", "p", "", "n", "n", "n", "n", "none", "n"]
    prompts: list[str] = []
    back = Session(m)
    stopped = stop_message(lambda: console_ask(back, feed(replies, prompts)))
    expect("console_p_goes_back", not stopped and back.answers.get("vscode") == "n"
           and sum(prompt.startswith("Path to VS Code") for prompt in prompts) == 1, stopped or json.dumps(prompts))
    code = m.home / "tools" / "VSCode" / "VSCode-linux-x64" / "bin" / "code"

    def install_meanwhile(prompt: str) -> None:
        if prompt.startswith("Path to VS Code"):
            code.parent.mkdir(parents=True, exist_ok=True)
            code.write_text("x", encoding="utf-8")

    taken = Session(m)
    stopped = stop_message(lambda: console_ask(taken, feed(replies, [], install_meanwhile)))
    expect("console_p_takes_found", not stopped and taken.answers.get("vscode") == {"existing": str(code)},
           stopped or json.dumps(taken.answers))

    # A download whose digest differs is deleted and the step fails; the run goes on and exits 1.
    m = machine("bad_digest", env={"DEVROOT": str(devroot), "DEVSKILLS": str(skills), "DEVTOOLS": str(work / "bad_digest" / "tools")})
    bad = FakeNet(dict(net.files))
    bad.files[f"{CLAUDE_BASE}/9.9.9/linux-x64/claude"] = b"tampered"
    s = Session(m, {"claude": "y"}, net=bad, runner=FakeRunner(m.home))
    try:
        install_claude(s, {"action": "install", "folder": None})
        message = ""
    except StepFailed as exc:
        message = str(exc)
    expect("digest_mismatch_refused", "does not match" in message and not any(downloads(s).glob("claude-*")), message)

    # A file that waits under a temporary name can be a link; a hard link shows it without Windows rights.
    class Broken(io.BytesIO):
        def read(self, size: int = -1) -> bytes:
            if self.tell():
                raise OSError("the connection broke")
            return super().read(4)

    links = work / "links"
    links.mkdir()
    mine, planted = links / "mine.txt", [links / "got.zip.part", links / "profile.setup-tmp"]
    mine.write_bytes(b"mine")
    for name in planted:
        try:
            os.link(mine, name)
        except OSError as error:   # a file system without hard links: a plain file waits there instead
            name.write_bytes(b"mine")
            skip((f"never_through_a_link, {name.name} as a hard link",), str(error))
    Net(opener=lambda *_, **__: io.BytesIO(b"archive")).download("https://x/got.zip", links / "got.zip")
    write_text(links / "profile", "export X=1\n")
    try:
        Net(opener=lambda *_, **__: Broken(b"archive")).download("https://x/half.zip", links / "half.zip")
        broken = "no error"
    except OSError as error:
        broken = str(error)
    left = sorted(path.name for path in links.iterdir())
    expect("never_through_a_link", mine.read_bytes() == b"mine" and (links / "got.zip").read_bytes() == b"archive"
           and (links / "profile").read_bytes() == b"export X=1\n" and "connection broke" in broken
           and left == ["got.zip", "got.zip.part", "mine.txt", "profile", "profile.setup-tmp"], f"{broken} {left}")
    theirs, refused, draw = [links / "new.zip.00000000.part", links / "new.00000000.setup-tmp"], 0, os.urandom
    for name in theirs:
        name.write_bytes(b"theirs")
    os.urandom = bytes
    try:
        for write in (lambda: Net(opener=lambda *_, **__: io.BytesIO(b"archive")).download("https://x/new.zip", links / "new.zip"),
                      lambda: write_text(links / "new", "x")):
            try:
                write()
            except FileExistsError:
                refused += 1
    finally:
        os.urandom = draw
    expect("taken_name_kept", refused == 2 and all(name.read_bytes() == b"theirs" for name in theirs)
           and not (links / "new").exists() and not (links / "new.zip").exists(), str(refused))

    # Checks before anything is written: room, network, sudo and target folders.
    @dataclass
    class Commands(Machine):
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
    s = Session(base, {"vscode": "n", "git": "n", "claude": "y", "codex": "y"}, net=FakeNet({}, down=(TOOL_HOSTS["claude"][0],)))
    s.free = roomy
    found = preflight(s)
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

    retrying = Net(windows=True, fetch_roots=fetched_roots.append, opener=unverified_once)
    got = retrying.fetch("https://tools.example/latest")
    # The second try must read Windows' store again, so it gets a context of its own.
    fresh = (len(contexts) == 2 and all(isinstance(item, ssl.SSLContext) for item in contexts)
             and contexts[0] is not contexts[1])
    elsewhere = Net(windows=False, fetch_roots=fetched_roots.append, opener=unverified_once)
    opened.clear()
    try:
        elsewhere.fetch("https://tools.example/latest")
        stood = False
    except urllib.error.URLError:
        stood = True
    expect("certificate_fetched_on_windows", got == b"body" and fetched_roots == ["https://tools.example/latest"]
           and fresh and stood and len(opened) == 1, json.dumps(fetched_roots))
    s = Session(base, {"vscode": "n", "git": "n", "claude": "y", "codex": "n"}, net=FakeNet({}))
    s.free = lambda path: (1, 600)
    found = preflight(s)
    expect("preflight_room", any("MB free" in item and "Claude Code" in item for item in found), json.dumps(found))
    (base.home / "venv-junk").mkdir()
    (base.home / "venv-junk" / "notes.txt").write_text("x", encoding="utf-8")
    expect("preflight_folder", "already holds other files" in (folder_problem(base.home / "venv-junk", "The venv folder") or "")
           and folder_problem(base.home / "nothing-yet", "The venv folder") is None
           and folder_problem(base.home / "venv-junk", "The venv folder", lambda path: True) is None)
    common = dict(env=base.env, root_user=False)
    no_sudo = Commands("linux", base.home, interactive=False, commands=("apt-get",), **common)
    with_sudo = Commands("linux", base.home, interactive=False, commands=("apt-get", "sudo"), **common)
    console = Commands("linux", base.home, interactive=True, commands=("apt-get", "sudo"), **common)
    none = Commands("linux", base.home, interactive=True, commands=(), **common)
    expect("preflight_sudo", "sudo is missing" in " ".join(sudo_problems(Session(no_sudo, runner=FakeRunner(base.home))))
           and "cannot type one" in " ".join(sudo_problems(Session(with_sudo, runner=SudoRunner(base.home))))
           and not sudo_problems(Session(console, runner=SudoRunner(base.home)))
           and not sudo_problems(Session(with_sudo, runner=FakeRunner(base.home)))
           and "none of" in " ".join(sudo_problems(Session(none, runner=FakeRunner(base.home)))))
    report = detect(Session(base))
    expect("detect_free_space", set(report["free_space_mb"]) == {*VARIABLES, "home"}
           and isinstance(report["free_space_mb"]["home"]["free"], int), json.dumps(report["free_space_mb"]))
    down_net = FakeNet(dict(net.files), down=(TOOL_HOSTS["codex"][0],))
    blocked_answers = dict(answers, DEVTOOLS=str(work / "blocked" / "tools"), DEVROOT=str(work / "blocked" / "dev"),
                           DEVSKILLS=str(work / "blocked" / "dev" / "SKILLS"),
                           RESEARCH=str(work / "blocked" / "dev" / "RESEARCH"), project="n")
    for key in ("project_name", "project_folder", "name_prefix", "layout", "workspace_file", "purpose", "boundaries",
                "publication", "objective_claude", "objective_codex", "objective_gemini", "project_skills", "hooks"):
        blocked_answers.pop(key)
    blocked_file = work / "blocked.json"
    blocked_file.write_text(json.dumps(blocked_answers), encoding="utf-8")
    blocked = machine("blocked", interactive=False)
    status = run(argparse.Namespace(detect=False, answers=blocked_file, apply=True), blocked, net=down_net,
                 runner=FakeRunner(blocked.home))
    expect("preflight_stops_apply", status == 2 and not (work / "blocked" / "tools").exists()
           and not (blocked.home / ".profile").exists(), f"status {status}")

    # Claude settings keep their other keys.
    m = machine("settings", system="windows", env={"DEVROOT": "D:/dev", "DEVSKILLS": "D:/dev/SKILLS", "DEVTOOLS": "D:/tools"})
    (m.home / ".claude").mkdir(parents=True)
    (m.home / ".claude" / "settings.json").write_text('{"model": "x", "env": {"A": "1"}}', encoding="utf-8")
    claude_git_bash(Session(m, {"git": "y"}))
    data = json.loads((m.home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    expect("claude_settings_merged", data["model"] == "x" and data["env"]["A"] == "1"
           and data["env"]["CLAUDE_CODE_GIT_BASH_PATH"].replace("\\", "/") == "D:/tools/Git/bin/bash.exe", json.dumps(data))

    # The Windows manifest: launcher on, its paths in CMD form, Code.exe named.
    m = machine("windows_manifest", system="windows", env={"DEVROOT": "D:/dev", "DEVSKILLS": "D:/dev/SKILLS",
                                                         "DEVTOOLS": "D:/tools", "RESEARCH": "D:/dev/RESEARCH"})
    s = Session(m, {"project": "y", "project_name": "Win", "project_folder": "D:/dev/PROJECTS/Win", "name_prefix": "K_",
                    "layout": "single", "project_skills": "all"})
    s.paths["vscode"] = Path("D:/tools/VSCode/Code.exe")
    manifest = project_manifest(s)
    shipped = json.loads((SKILL_ROOT / "assets/setup-manifest.template.json").read_text(encoding="utf-8"))
    opened = Session(m, dict(s.answers))
    opened.paths["project"] = Path("D:/dev/PROJECTS/K_Win")
    expect("windows_manifest", manifest["project"]["name_prefix"] == "K_"
           and manifest["launcher"]["enabled"] is True
           and manifest["paths"]["workspace"] == DEFAULT_WORKSPACE == shipped["paths"]["workspace"]
           and manifest["launcher"]["workspace_relative"] == "_workspace\\project.code-workspace"
           and manifest["launcher"]["temp_relative"] == "work/temp"
           and manifest["paths"]["launcher"] == "open_Win_vscode.cmd" and manifest["project"]["identity"] == "Win"
           and manifest["workspace"]["window_title"].startswith("Win${separator}")
           and manifest["workspace"]["folder_names"][0] == "K_Win"
           and "open_Win_vscode.cmd" in closing(opened, 0)
           and manifest["launcher"]["code_exe"] == str(Path("D:/tools/VSCode/Code.exe"))
           and manifest["skill_sources"] == [{"root": str(Path("D:/dev/SKILLS"))}]
           and manifest["context"]["brief"]["purpose"] is None, json.dumps(manifest["launcher"]))
    shared = manifest["context"]
    s.answers["gemini"] = "n"
    without = project_manifest(s)["context"]
    s.answers.update({"gemini": "y", "objective_gemini": "Read the brief.", "agent_context": "separate"})
    separate = project_manifest(s)["context"]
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
    with_studio = project_manifest(s)["workspace"]["terminal"]
    del m.env["ProgramFiles(x86)"]
    expect("windows_terminal", manifest["workspace"]["terminal"]["profile_name"] == "Developer PowerShell"
           and manifest["workspace"]["terminal"]["developer_shell"] is False and with_studio["developer_shell"] is True
           and manifest["workspace"]["automatic_python_activation"] is False,
           "a Windows project gets a terminal, with the developer shell only where Visual Studio is installed")
    # The shared research store: an auxiliary root, a workspace folder named RESEARCH and a write root for both agents.
    research = str(Path("D:/dev/RESEARCH"))
    expect("research_root", manifest["project"]["auxiliary_roots"] == [research]
           and manifest["workspace"]["folder_order"][-1] == research
           and manifest["workspace"]["folder_names"][-1] == RESEARCH_FOLDER_NAME
           and all(manifest["providers"][p]["access_roots"][-1] == research for p in ("claude", "codex")),
           json.dumps(manifest["project"]))
    named = [project_manifest(Session(m, {**s.answers, "project_name": "Research", "name_prefix": "",
                                          "project_folder": "D:/dev/PROJECTS/Research", **more}))["workspace"]["folder_names"]
             for more in ({}, {"layout": "split", "project_folder": "D:/dev/PROJECTS/Hub", "source_root": "D:/src/RESEARCH"})]
    expect("research_name_free", all(len({name.casefold() for name in names}) == len(names) and names[-1] == RESEARCH_OTHER_NAME
                                     for names in named), f"a project or source folder named RESEARCH keeps its name ({named})")
    # RESEARCH can lead to the project's or the source's own folder through a link, which adds no folder.
    linked = work / "research-link"
    (linked / "Source").mkdir(parents=True)
    (linked / "Hub").mkdir()
    alias = linked / "alias"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(linked / "Source"), str(alias))
    else:
        alias.symlink_to(linked / "Source", target_is_directory=True)
    given = m.env["RESEARCH"]
    roots = []
    for store in (alias, linked / "Source", linked):
        m.env["RESEARCH"] = str(store)
        for more in ({"project_folder": str(linked / "Source")}, {"layout": "split", "project_folder": str(linked / "Hub"),
                                                                 "source_root": str(linked / "Source")}):
            roots.append(project_manifest(Session(m, {**s.answers, "project_name": "x", "name_prefix": "", **more}))["project"]["auxiliary_roots"])
    m.env["RESEARCH"] = given
    expect("research_through_a_link", roots == [[]] * 4 + [[str(linked)]] * 2, f"{roots}")
    # The project's venv: the tools' venv shared by default, an existing one when named, or a new one under DEVROOT.
    tools_venv = str(Session(m).venv_python().parent.parent)
    expect("venv_default_shared", manifest["workspace"]["python_venv"] == {"path": tools_venv, "create": False},
           json.dumps(manifest["workspace"]["python_venv"]))
    existing = work / "venv_answer" / "existing"
    existing.mkdir(parents=True, exist_ok=True)
    (existing / "pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8")
    venv_answers = {"project": "y", "project_name": "Win", "project_folder": "D:/dev/PROJECTS/Win", "layout": "single",
                    "workspace_file": "_workspace/Win.code-workspace", "project_skills": "none"}
    chosen = project_manifest(Session(m, {**venv_answers, "project_venv": str(existing)}))["workspace"]["python_venv"]
    declined = project_manifest(Session(m, {**venv_answers, "project_venv": "n", "project_venv_create": "n"}))
    created = project_manifest(Session(m, {**venv_answers, "project_venv": "n", "project_venv_create": "y"}))
    s = Session(m, venv_answers)
    refused = stop_message(lambda: check_answer(s, QUESTIONS_BY_ID["project_venv"], str(work)))
    expect("venv_answers", chosen == {"path": str(existing), "create": False}
           and declined["workspace"]["python_venv"] == {"path": tools_venv, "create": False}
           and created["workspace"]["python_venv"] == {"path": str(Path("D:/dev/Python/venvs/win")), "create": True}
           and "pyvenv.cfg" in refused
           and check_answer(s, QUESTIONS_BY_ID["project_venv"], "") == "n"
           and not QUESTIONS_BY_ID["project_venv_create"].applies(Session(m, {**venv_answers, "project_venv": str(existing)})),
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
    question = QUESTIONS_BY_ID["tools_venv"]
    asked = question.applies(Session(lm, runner=tv))
    chosen_s = Session(lm, {"tools_venv": check_answer(Session(lm, runner=tv), question, str(own))}, runner=tv)
    titles = [step.title for step in build_plan(chosen_s)]
    default_titles = [step.title for step in build_plan(Session(lm, {"tools_venv": "n"}, runner=tv))]
    saved = save_tools_venv(chosen_s, own)
    later = Session(lm, runner=tv)
    expect("tools_venv_asked_and_saved",
           asked and chosen_s.venv_python() == own / "bin" / "python"
           and any(title.startswith(f"Run the context tools with the venv {own}") for title in titles)
           and not any(title.startswith("Make the venv") for title in titles)
           and any(title.startswith("Make the venv") and title.endswith(str(Path("Python/venvs/cm")))
                   for title in default_titles)
           and "the tools run with" in saved and later.venv_python() == own / "bin" / "python"
           and not question.applies(later)
           and project_manifest(Session(lm, {**venv_answers, "project_folder": str(work / "tv" / "dev" / "P"),
                                             "project_venv": "n", "project_venv_create": "n"}, runner=tv))["workspace"]
           ["python_venv"] == {"path": str(own), "create": False},
           f"{asked}, {titles}, {default_titles}, {later.venv_python()}")

    alternative = fixture_venv("alternate-venv", "3 12")
    quiet_answers = {"vscode": "n", "git": "n", "codex": "n", "claude": "n", "project": "n", "skills": "none"}
    explicit = Session(lm, runner=tv)
    collect(explicit, {**quiet_answers, "tools_venv": str(alternative)})
    expect("explicit_venv_beats_saved", explicit.tools_venv() == alternative and
           any(step.title.startswith(f"Run the context tools with the venv {alternative}") for step in build_plan(explicit))
           and explicit.recorded_venv() == own)
    reuse = Session(lm, runner=tv)
    collect(reuse, {**quiet_answers, "tools_venv": str(own)})
    expect("same_venv_no_resave", not any(step.title.startswith("Run the context tools") for step in build_plan(reuse)))
    expect("reject_invalid_override", "pyvenv.cfg" in stop_message(lambda: collect(
        Session(lm, runner=tv), {**quiet_answers, "tools_venv": str(work / "missing")})))

    # A venv of Python older than 3.12 is refused as an answer and is never saved; a saved one that became older, or
    # stopped running, is no longer used, so the question comes back.
    old = fixture_venv("old-venv", "3 11")
    try:
        check_answer(Session(lm, runner=tv), question, str(old))
        answer_refused = ""
    except SetupStop as stop:
        answer_refused = str(stop)
    try:
        save_tools_venv(Session(lm, {"tools_venv": str(old)}, runner=tv), old)
        save_refused = ""
    except StepFailed as failed:
        save_refused = str(failed)
    kept_choice = Session(lm, runner=tv).tools_dir().joinpath(*TOOLS_VENV_FILE).read_text(encoding="utf-8")
    (own / "bin" / "python").write_text("fixture python 3 11\n", encoding="utf-8")
    aged = Session(lm, runner=tv)
    before = len(tv.commands)
    detection = next(q for q in detect(aged)["questions"] if q["id"] == "tools_venv")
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
    sys.exit(main())
