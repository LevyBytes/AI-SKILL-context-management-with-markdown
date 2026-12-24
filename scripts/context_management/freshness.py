#!/usr/bin/env python3
"""Check that the file paths, functions and commands named in a project's agent instruction files still exist.

Usage:
  python freshness.py --project-root <root>              list each name that no longer exists
  python freshness.py --self-test --work <empty folder>

The instruction files are the ones agents load at the project root: CLAUDE.md, CLAUDE.local.md, AGENTS.md, GEMINI.md,
.github/copilot-instructions.md, .cursorrules, .windsurfrules and .clinerules. In each, the check reads Markdown link
targets, inline code and the lines of shell code blocks:
- a path is inline code or a link target with a slash or backslash in it. One that starts with an environment variable, ~ or a
  drive must exist as written; one with an unset variable is counted as not checked. A path whose first folder is
  at the root, or beside the file, is looked for there. Any other path is looked for from the root, the file's own
  folder, each folder the root's VS Code workspace files list and each folder directly inside those, where a
  split-root project keeps its repositories. It is stale when none of them holds it. When none holds even its first
  folder, it is still checked if it ends in a file name with an extension; otherwise, as with owner/repo, where it
  belongs cannot be told and it is skipped, as is a lone folder name such as plan/. A virtual environment's
  interpreter counts in either layout, Scripts/python.exe or bin/python.
- a command is inline code with a space in it, or a line of a shell code block; each path in it is checked as above.
- a function is inline code shaped like name() or Module.name(); it is found when the name appears as a word in a
  source file under the root or a workspace folder, outside .git, dependency, cache, secrets and work folders and
  those the folder's .gitignore names.
Placeholders such as <name> or *.py, URLs and options are skipped. It reads only, starts no process, uses no network
and runs no Git. Exit status: 0 when nothing is stale, 1 when a name is stale, 2 when it refuses the input.
"""
import argparse
import hashlib
import json
import errno
import os
import re
import shlex
import stat
import sys
from urllib.parse import unquote
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents_files  # noqa: E402  the sibling script whose expanded-copy markers this check reads

TOOL_MAP = {
    "tags": ["implementation", "runtime"],
    "lint": "none",
    "usage": "references/context_management/freshness.md",
    "skill": "context-management-with-markdown",
    "project": True,
}
INSTRUCTION_FILES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md", ".github/copilot-instructions.md",
                     ".cursorrules", ".windsurfrules", ".clinerules")
SHELL_FENCES = {"", "bash", "sh", "shell", "zsh", "console", "terminal", "powershell", "pwsh", "ps1", "ps", "cmd", "bat"}
SOURCE_SUFFIXES = {".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".cs",
                   ".c", ".h", ".cc", ".cpp", ".hpp", ".m", ".swift", ".rb", ".php", ".lua", ".ps1", ".psm1", ".sh",
                   ".bash", ".scala", ".dart", ".ex", ".exs", ".vue", ".svelte"}
SKIPPED_FOLDERS = {".git", "node_modules", "__pycache__", ".venv", "venv", "secrets", "work", "dist", "build",
                   "target", ".mypy_cache", ".pytest_cache"}
LARGEST_SOURCE = 2_000_000   # bytes; a larger file is not searched for function names
LISTED_BUDGET = 100_000      # files listed before the function search gives up; names left are counted not checked
FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w+-]*)")
INLINE = re.compile(r"(`+)(.+?)\1")
LINK = re.compile(r"\[[^\]]*\]\(\s*(?:<([^<>\n]+)>|([^)\s<>]+))(?:\s+\"[^\"]*\")?\s*\)")
FUNCTION = re.compile(r"^([A-Za-z_][\w]*(?:(?:\.|::)[A-Za-z_]\w*)*)\([^()]*\)$")
VARIABLE = re.compile(r"\$env:(\w+)|\$\{(\w+)\}|\$(\w+)|%(\w+)%")
PLACEHOLDER = set("<>*?{}[]|")
EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,8}$")
WORKSPACE_PATH = re.compile(r'"path"\s*:\s*"((?:[^"\\]|\\.)*)"')


def expand(token: str):
    """The token with its environment variables and a leading ~ filled in, or None when a variable is unset."""
    missing = []

    def value(match):
        name = next(group for group in match.groups() if group)
        found = os.environ.get(name)
        if found is None:
            missing.append(name)
            return ""
        return found

    token = VARIABLE.sub(value, token)
    if token.startswith("~"):
        token = str(Path.home()) + token[1:]
    return None if missing else token


def workspace_folders(root: Path) -> list:
    """The folders the root's VS Code workspace files list, and the folders directly inside each: in a split-root
    project the code sits there, often as one repository among several."""
    found = []
    for place in (root, root / ".vscode", root / "_workspace"):
        for workspace in sorted(place.glob("*.code-workspace")):
            try:
                text = workspace.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for value in WORKSPACE_PATH.findall(text):
                folder = (workspace.parent / value.replace("\\\\", "/")).resolve()
                if folder.is_dir() and folder != root:
                    found.append(folder)
    inner = []
    for folder in found:
        try:
            inner += sorted(p for p in folder.iterdir() if p.is_dir() and p.name not in SKIPPED_FOLDERS)
        except OSError:
            continue
    return list(dict.fromkeys(found + inner))


def present(path: Path) -> bool:
    """Whether the path exists; a virtual environment's interpreter counts in either layout, Scripts/python.exe on
    Windows or bin/python elsewhere, since instruction files often name both."""
    if path.exists():
        return True
    parts = path.parts
    for index, part in enumerate(parts[:-1]):
        if part in ("bin", "Scripts") and parts[index + 1].startswith("python"):
            twin = "Scripts" if part == "bin" else "bin"
            name = parts[index + 1]
            name = name + ".exe" if twin == "Scripts" and not name.endswith(".exe") else name.removesuffix(".exe")
            return Path(*parts[:index], twin, name, *parts[index + 2:]).exists()
    return False


def path_target(token: str, own: list, bases: list):
    try:
        return classify_path(token, own, bases)
    except OSError as exc:
        if exc.errno != errno.ENAMETOOLONG:
            raise
        return "checked", False


def classify_path(token: str, own: list, bases: list):
    """("skip", None), ("unchecked", None), or ("checked", exists) for one token that may name a path. own holds the
    root and the file's folder; bases adds the workspace folders. A relative path whose first folder is in an own
    folder is looked for there; any other in each base folder, and when it is in none of them, no base holds its
    first folder and it names no file with an extension, where it belongs cannot be told, and it is skipped."""
    token = token.strip().strip("\"'").rstrip(".,;:)")
    if token.startswith("-") and "=" in token:
        token = token.split("=", 1)[1].strip("\"'")
    if not token or token.startswith(("-", "@", "#", "mailto:")) or "://" in token:
        return "skip", None
    has_variable = bool(VARIABLE.search(token)) or token.startswith("~")
    expanded = expand(token)
    if expanded is None:
        return "unchecked", None
    if PLACEHOLDER & set(expanded) or not re.search(r"[/\\]", expanded):
        return "skip", None
    expanded = re.sub(r"#.*$", "", expanded)
    expanded = re.sub(r":\d+(:\d+)?$", "", expanded).replace("\\", "/")
    candidate = Path(expanded)
    if has_variable or candidate.drive or (candidate.is_absolute() and present(candidate)):
        # A path from a variable, ~ or a drive is absolute; a bare /path that is not there may mean the project's
        # root, so it is looked for in the base folders next.
        return ("checked", present(candidate)) if candidate.is_absolute() else ("skip", None)
    parts = [part for part in expanded.split("/") if part not in ("", ".")]
    if not parts or (len(parts) == 1 and expanded.endswith("/")):
        return "skip", None
    relative = Path(*parts)
    if len(parts) > 1 and parts[0] != ".." and any((base / parts[0]).is_dir() for base in own):
        bases = own   # its first folder is the root's or the file's own: the path belongs there
    if any(present(base / relative) for base in bases):
        return "checked", True
    if (len(parts) > 1 and parts[0] != ".." and not EXTENSION.search(parts[-1])
            and not any((base / parts[0]).exists() for base in bases)):
        return "skip", None
    return "checked", False


def names_in(text: str):
    """Each (line, kind, text) a file's text names: links, inline paths, commands and functions, and shell block
    lines."""
    fence = shell = expanded = None
    for number, line in enumerate(text.splitlines(), 1):
        # An expanded repository agent file names paths from its own repository; its copy is checked by its hash.
        if expanded:
            expanded = not agents_files.END.match(line)
            continue
        if fence is None and agents_files.BEGIN.match(line):
            expanded = True
            continue
        opened = FENCE.match(line)
        if fence is not None:
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence) and not opened.group(2):
                fence = None
            elif shell:
                command = re.sub(r"^\s*(\$|>|PS [^>]*>)\s+", "", line).strip()
                if command and not command.startswith("#"):
                    yield number, "command", command
            continue
        if opened:
            fence, shell = opened.group(1), opened.group(2).lower() in SHELL_FENCES
            continue
        for match in INLINE.finditer(line):
            text = match.group(2).strip()
            function = FUNCTION.match(text)
            if function:
                yield number, "function", re.split(r"\.|::", function.group(1))[-1]
            elif re.search(r"\s", text):
                yield number, "command", text
            else:
                yield number, "path", text
        for match in LINK.finditer(INLINE.sub("", line)):
            yield number, "link", unquote(match.group(1) or match.group(2))


def command_tokens(text: str) -> list:
    """The command's words, a quoted path such as "src/my tool.py" kept as one word with its quotes, which
    path_target strips; text with an unclosed quote splits at whitespace."""
    lexer = shlex.shlex(text, posix=False)
    lexer.whitespace_split = True
    lexer.commenters = ""   # a # inside an argument, such as a fragment or a format string, is not a comment
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = text.split()
    # As in a shell, an unquoted word that starts with # opens a comment, which runs to the end of the command.
    for index, token in enumerate(tokens):
        if token.startswith("#"):
            return tokens[:index]
    return tokens


def ignored_folders(root: Path) -> set:
    """The fixed skipped folder names and the plain folder lines of the root's .gitignore."""
    names = set(SKIPPED_FOLDERS)
    try:
        lines = (root / ".gitignore").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return names
    for line in lines:
        line = line.strip().strip("/")
        if line and not line.startswith(("#", "!")) and not PLACEHOLDER & set(line) and "/" not in line:
            names.add(line)
    return names


def found_functions(roots: list, wanted: set):
    """(found, complete): the wanted names that appear as a word in a source file under the roots, and whether the
    search finished. It stops once all are found, and gives up after LISTED_BUDGET files listed, so a large workspace
    cannot stall a session start; links and junctions are not followed."""
    patterns = {name: re.compile(rf"(?<![\w$]){re.escape(name)}(?![\w$])") for name in wanted}
    left, listed = set(wanted), 0
    for root in roots:
        skips = {str(root): ignored_folders(root)}
        for folder, folders, files in os.walk(root):
            skip = skips.pop(folder, None) or ignored_folders(root)
            if folder != str(root) and os.path.exists(Path(folder) / ".git"):   # a repository's own exclusions hold
                skip = skip | ignored_folders(Path(folder))
            folders[:] = [name for name in folders if name not in skip and not os.path.islink(Path(folder) / name)
                          and not os.path.isjunction(Path(folder) / name)]
            for name in folders:
                skips[os.path.join(folder, name)] = skip
            listed += len(files)
            if listed > LISTED_BUDGET:
                return set(wanted) - left, False
            for name in files:
                path = Path(folder) / name
                if path.suffix.lower() not in SOURCE_SUFFIXES or os.path.islink(path):   # links are not followed
                    continue
                try:
                    info = path.stat()
                    if not stat.S_ISREG(info.st_mode) or info.st_size > LARGEST_SOURCE:
                        continue
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                left = {n for n in left if not patterns[n].search(text)}
                if not left:
                    return set(wanted), True
    return set(wanted) - left, True


def check(root: Path) -> dict:
    """{files, checked, unchecked, stale}: stale lists {file, line, kind, name} for each name that no longer exists."""
    root = root.resolve()
    report = {"files": [], "checked": 0, "unchecked": 0, "stale": []}
    functions, workspace = [], workspace_folders(root)
    for relative in INSTRUCTION_FILES:
        path = root / relative
        if not path.is_file():
            continue
        report["files"].append(relative)
        own = list(dict.fromkeys([root, path.parent.resolve()]))
        bases = list(dict.fromkeys([*own, *workspace]))
        try:
            body = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            report["unchecked"] += 1
            continue
        for number, kind, text in names_in(body):
            if kind == "function":
                functions.append((relative, number, text))
                continue
            tokens = command_tokens(text) if kind == "command" else [text]
            for token in tokens:
                state, exists = path_target(token, own, bases)
                if state == "unchecked":
                    report["unchecked"] += 1
                elif state == "checked":
                    report["checked"] += 1
                    if not exists:
                        name = token.strip().strip("\"'").rstrip(".,;:)")
                        report["stale"].append({"file": relative, "line": number, "kind": kind, "name": name})
    if functions:
        tops = [folder for folder in workspace if folder.parent not in workspace]
        found, complete = found_functions([root, *tops], {name for _, _, name in functions})
        for relative, number, name in functions:
            if name not in found and not complete:
                report["unchecked"] += 1
                continue
            report["checked"] += 1
            if name not in found:
                report["stale"].append({"file": relative, "line": number, "kind": "function", "name": name + "()"})
    report["stale"].sort(key=lambda item: (INSTRUCTION_FILES.index(item["file"]), item["line"]))
    report["expansions"] = expansions(root)
    return report


def expansions(root: Path) -> list:
    """Each repository agent file expanded into a router whose source changed or is gone since it was copied, from
    the SHA-256 the copy's begin marker holds: {file, line, name, why}."""
    found = []
    for relative in agents_files.ROUTERS:
        try:
            lines = (root / relative).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, 1):
            begin = agents_files.BEGIN.match(line)
            if not begin:
                continue
            try:
                meta = json.loads(begin.group(1))
                source = (root / meta["source"]).resolve()
            except (ValueError, KeyError, TypeError):
                found.append({"file": relative, "line": number, "name": "?", "why": "its marker cannot be read"})
                continue
            try:
                if source.exists() and not stat.S_ISREG(source.stat().st_mode):   # a FIFO's read would block
                    found.append({"file": relative, "line": number, "name": meta.get("name", "?"),
                                  "why": f"its source {meta['source']} is not a regular file"})
                    continue
                current = hashlib.sha256(source.read_bytes()).hexdigest()
            except OSError:
                found.append({"file": relative, "line": number, "name": meta.get("name", "?"),
                              "why": f"its source {meta['source']} is gone"})
                continue
            if current != meta.get("sha256"):
                found.append({"file": relative, "line": number, "name": meta.get("name", "?"),
                              "why": f"its source {meta['source']} changed since it was expanded"})
    return found


def run(root: Path) -> int:
    if not root.is_dir():
        print(f"REFUSED  {root} is not a folder")
        return 2
    report = check(root)
    if not report["files"]:
        print(f"NONE     no instruction file at {root}: " + ", ".join(INSTRUCTION_FILES))
        return 0
    for item in report["stale"]:
        print(f"STALE    {item['file']}:{item['line']}: {item['kind']} {item['name']} no longer exists")
    for item in report["expansions"]:
        print(f"STALE    {item['file']}:{item['line']}: expanded {item['name']} rules: {item['why']}; refresh it with "
              "agents_files.py")
    print(f"SUMMARY  files={len(report['files'])} checked={report['checked']} unchecked={report['unchecked']} "
          f"stale={len(report['stale'])} expansions_stale={len(report['expansions'])}")
    return 1 if report["stale"] or report["expansions"] else 0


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
    report = check(root)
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
    results.append(("no_instruction_file", check(empty)["files"] == [] and run(empty) == 0, None))
    results.append(("exit_one_when_stale", run(root) == 1, None))
    global LISTED_BUDGET
    kept, LISTED_BUDGET = LISTED_BUDGET, 1
    try:
        cut = check(root)
    finally:
        LISTED_BUDGET = kept
    cut_functions = {item["name"] for item in cut["stale"] if item["kind"] == "function"}
    results.append(("search_budget_counts_not_checked", not cut_functions and cut["unchecked"] > report["unchecked"],
                    (sorted(cut_functions), cut["unchecked"])))
    (root / "src" / "gone.py").write_text("def vanished():\n    pass\n", encoding="utf-8")
    after = {(item["kind"], item["name"]) for item in check(root)["stale"]}
    results.append(("fixed_names_drop_out", ("path", "src/gone.py") not in after and ("function", "vanished()")
                    not in after, sorted(after)))
    rules = work / "code" / "repo" / "AGENTS.md"
    rules.write_text("# Repo rules\n\nSee `crates/only_in_repo.rs`.\n", encoding="utf-8", newline="\n")
    added = agents_files.answer(root, {"action": "add", "name": "repo", "source": str(rules),
                                       "trigger": "Open before changing the repository."})
    expanded = agents_files.answer(root, {"action": "expand", "name": "repo"})
    inside = check(root)
    results.append(("expanded_text_not_checked", added["ok"] and expanded["ok"] and not inside["expansions"] and not any(
        "only_in_repo" in item["name"] for item in inside["stale"]), (added, expanded, inside["expansions"])))
    rules.write_text("# Repo rules\n\nChanged.\n", encoding="utf-8", newline="\n")
    changed = check(root)["expansions"]
    results.append(("expanded_copy_stale_when_source_changes", len(changed) == 2 and all(
        item["name"] == "repo" and "changed since it was expanded" in item["why"] for item in changed), changed))
    results.append(("exit_one_when_copy_stale", run(root) == 1, None))
    rules.unlink()
    rules.mkdir()   # not a regular file; a FIFO, where one can be made, would block a read
    folder_source = check(root)["expansions"]
    results.append(("expanded_source_not_regular_reported", len(folder_source) == 2 and all(
        "is not a regular file" in item["why"] for item in folder_source), folder_source))
    if hasattr(os, "mkfifo"):
        rules.rmdir()
        os.mkfifo(rules)
        fifo_source = check(root)["expansions"]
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
        nested_found, nested_complete = found_functions([programs], {"gen_only", "real_fn", "link_only"})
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    if args.self_test:
        if not args.work:
            parser.error("--self-test needs --work")
        return self_test(args.work.resolve())
    if not args.project_root:
        parser.error("--project-root is required")
    return run(args.project_root)


if __name__ == "__main__":
    sys.exit(main())
