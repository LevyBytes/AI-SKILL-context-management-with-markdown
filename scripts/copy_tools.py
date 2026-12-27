#!/usr/bin/env python3
"""Copy the skill's project tools and their manuals into a project, so its agents and rules use them by project paths.

Usage:
  copy_tools.py --project-root <folder with a router> [--docs context] [--apply]   plan, or write the copies
  copy_tools.py --self-test --work <folder>

A project tool is a script whose TOOL_MAP says "project": True, one that works on the project's own files; this script,
which runs from the skill, is the one exception. Each project tool is copied unchanged to <docs>/scripts/, and the
manual its TOOL_MAP names as its usage to <docs>/manuals/, each directly in that folder under its own name. Five more
manuals come with them: rule-metadata.md, which owner-decisions.md links to for each rule's metadata;
codex-compaction-prompt.md, tool-call-refusals.md and several-sessions.md, which hooks.md links to; and
features-hand-edits.md, which the record manuals link to. A manual's links are rewritten for the
copy: a link to a copied script or manual points to the copy, and a link to a skill file that is not copied keeps its
text without the link. Links inside code are left as written.

The project root is the folder that holds the project's CLAUDE.md, AGENTS.md or GEMINI.md; a folder with none is refused. A
missing context folder is made. A missing copy is created, a copy that matches the skill is kept, and a copy that
differs from the skill is updated to it. The script writes nothing but the copies, and only with --apply; without it,
it prints the plan. Project setup runs the same plan.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/initialization.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

SKILL = Path(__file__).resolve().parent.parent
SELF = Path(__file__).resolve().relative_to(SKILL / "scripts").as_posix()
ROUTERS = ("CLAUDE.md", "AGENTS.md", "GEMINI.md")
EXTRA_MANUALS = ("rule-metadata.md", "context_management/codex-compaction-prompt.md",
                 "context_management/tool-call-refusals.md", "context_management/several-sessions.md",
                 "context_management/features-hand-edits.md")
SKIPPED_FOLDERS = {"__pycache__", "drafting"}
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
CODE = re.compile(r"(`+)(?:.+?)\1")
LINK = re.compile(r"\[((?:[^\]`]|`[^`]*`)+)\]\(([^)\s]+)\)")


def tool_map(path: Path) -> dict | None:
    """A script's TOOL_MAP, read from its source without running it; None when it has none."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "TOOL_MAP" for t in node.targets):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                return None
            return value if isinstance(value, dict) else None
    return None


def project_tools(skill: Path = SKILL) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The project tools' paths under scripts/ and the manuals' paths under references/, each sorted."""
    base = skill / "scripts"
    scripts, manuals = [], set(EXTRA_MANUALS)
    for path in sorted(base.rglob("*.py")):
        relative = path.relative_to(base)
        if SKIPPED_FOLDERS.intersection(relative.parts) or relative.as_posix() == SELF:
            continue
        found = tool_map(path)
        if not found or found.get("project") is not True:
            continue
        usage = str(found.get("usage", ""))
        if not (usage.startswith("references/") and usage.endswith(".md") and (skill / usage).is_file()):
            raise RuntimeError(f"scripts/{relative.as_posix()}: its TOOL_MAP usage {usage!r} is not a manual in references/")
        scripts.append(relative.as_posix())
        manuals.add(usage.removeprefix("references/"))
    return tuple(scripts), tuple(sorted(manuals))


SCRIPTS, MANUALS = project_tools()


def targets() -> dict[str, str]:
    """Each copied skill file, by its path in the skill, and where its copy sits under the context folder."""
    copied = {f"scripts/{name}": f"scripts/{Path(name).name}" for name in SCRIPTS}
    copied.update({f"references/{name}": f"manuals/{Path(name).name}" for name in MANUALS})
    seen: dict[str, str] = {}
    for source, copy in copied.items():
        if copy in seen:
            raise RuntimeError(f"{seen[copy]} and {source} would both be copied to {copy}; rename one in the skill")
        seen[copy] = source
    return copied


def relink(source: str, text: str) -> str:
    """A manual's text with each relative link outside code pointing to the copy, or turned into plain text."""
    copied = targets()
    here = os.path.dirname(copied[source])

    def rewrite(match: re.Match[str]) -> str:
        label, target = match.group(1), match.group(2)
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
            return match.group(0)
        path, _, anchor = target.partition("#")
        resolved = os.path.normpath(os.path.join(os.path.dirname(source), path)).replace(os.sep, "/")
        if resolved in copied:
            new = os.path.relpath(copied[resolved], here or ".").replace(os.sep, "/")
            return f"[{label}]({new}{'#' + anchor if anchor else ''})"
        return label if (SKILL / resolved).exists() else match.group(0)

    lines, fenced = [], False
    for line in text.split("\n"):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            spans = [(code.start(), code.end()) for code in CODE.finditer(line)]
            line = LINK.sub(lambda m: m.group(0) if any(a <= m.start() < b for a, b in spans) else rewrite(m), line)
        lines.append(line)
    return "\n".join(lines)


def copies(skill: Path = SKILL) -> dict[str, bytes]:
    """Each copy's path under the context folder and its bytes."""
    out = {}
    for source, copy in targets().items():
        data = (skill / source).read_bytes()
        out[copy] = relink(source, data.decode("utf-8")).encode("utf-8") if source.endswith(".md") else data
    return out


def plan(root: Path, docs: str) -> tuple[dict[Path, bytes], list[tuple[str, str]]]:
    """The writes and actions that make the project's copies match the skill's."""
    folder = root / docs
    writes: dict[Path, bytes] = {}
    actions: list[tuple[str, str]] = []
    for name, data in copies().items():
        target = folder / name
        label = f"{docs}/{name}"
        if not target.is_file():
            writes[target] = data
            actions.append(("CREATE", f"{label}: copied from the skill"))
        elif target.read_bytes() == data:
            actions.append(("KEEP", f"{label}: matches the skill"))
        else:
            writes[target] = data
            actions.append(("UPDATE", f"{label}: differs from the skill and is copied again"))
    return writes, actions


def apply(writes: dict[Path, bytes]) -> None:
    for path, data in writes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        # A new name each time, so that nothing already there, such as a link that leads outside the project, is written to.
        staged = path.with_name(f"{path.name}.{os.urandom(4).hex()}.copying")
        handle = open(staged, "xb")   # before the try: a file that is there already is not this call's to delete
        try:
            with handle:
                handle.write(data)
            os.replace(staged, path)
        except OSError:
            staged.unlink(missing_ok=True)
            raise


def run(root: Path, docs: str, write: bool, out=print) -> int:
    root = Path(os.path.abspath(root))
    if not any((root / name).is_file() for name in ROUTERS):
        out(f"REFUSED  {root} holds no CLAUDE.md, AGENTS.md or GEMINI.md; pass the folder that holds the project's router")
        return 2
    folder = Path(os.path.abspath(root / docs))
    if not folder.is_relative_to(root) or folder == root:
        out(f"REFUSED  --docs {docs!r} must name a folder inside the project, such as context")
        return 2
    if folder.exists() and not folder.is_dir():
        out(f"REFUSED  {docs} in {root} is a file, not the context folder")
        return 2
    if not folder.is_dir():
        out(f"CREATE   {docs}/: the project's context folder")
    writes, actions = plan(root, docs)
    for kind, detail in actions:
        out(f"{kind:8} {detail}")
    if write:
        apply(writes)
        out(f"WROTE    {len(writes)} files")
    else:
        out(f"PLAN     nothing written; rerun with --apply to write {len(writes)} files")
    return 0


def self_test(work: Path) -> int:
    work.mkdir(parents=True, exist_ok=True)
    results: list[tuple[str, bool, str]] = []

    def expect(code: str, condition: bool, detail: str) -> None:
        results.append((code, condition, detail))

    temporary = Path(tempfile.mkdtemp(prefix="copy-tools-", dir=work))
    try:
        base = SKILL / "scripts"
        marked = sorted(path.relative_to(base).as_posix() for path in base.rglob("*.py")
                        if not SKIPPED_FOLDERS.intersection(path.relative_to(base).parts)
                        and (tool_map(path) or {}).get("project") is True)
        wanted = {"context_management/features.py", "owner-decisions.py", "recycle.py", "session-log-copy.py",
                  "tool_map.py", "document_metadata/frontmatter.py", "context_management/tasks.py"}
        expect("copy_project_tools", list(SCRIPTS) == [name for name in marked if name != SELF]
               and wanted <= set(SCRIPTS) and SELF not in SCRIPTS and "initialize-project.py" not in SCRIPTS,
               f"every script whose TOOL_MAP marks it a project tool is copied, except this one ({len(SCRIPTS)} scripts, "
               f"{len(MANUALS)} manuals)")
        usages = {str((tool_map(base / name) or {}).get("usage", "")).removeprefix("references/") for name in SCRIPTS}
        expect("copy_manuals", set(MANUALS) == usages | set(EXTRA_MANUALS),
               "each project tool's usage manual is copied, with rule-metadata.md, codex-compaction-prompt.md, "
               "tool-call-refusals.md, several-sessions.md and features-hand-edits.md")
        root = temporary / "Project"
        root.mkdir()
        (root / "CLAUDE.md").write_text("# Router\n", encoding="utf-8", newline="\n")
        quiet: list[str] = []
        status = run(root, "context", True, quiet.append)
        made = copies()
        same = all((root / "context" / name).read_bytes() == data for name, data in made.items())
        scripts = all((root / "context" / "scripts" / Path(name).name).read_bytes() == (base / name).read_bytes()
                      for name in SCRIPTS)
        expect("copy_create", status == 0 and same and scripts and len(made) == len(SCRIPTS) + len(MANUALS)
               and quiet[0].startswith("CREATE   context/"),
               f"the context folder is made, every script copied byte for byte and every manual copied (exit {status}, "
               f"{len(made)} files)")
        broken = []
        for name in MANUALS:
            copy = root / "context" / "manuals" / Path(name).name
            text = copy.read_text(encoding="utf-8")
            for match in LINK.finditer(text):
                target = match.group(2).partition("#")[0]
                if target and not re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) and not (copy.parent / target).exists():
                    broken.append(f"{copy.name}: {match.group(2)}")
        features = (root / "context" / "manuals" / "features.md").read_text(encoding="utf-8")
        expect("copy_links", not broken and "](../scripts/features.py)" in features and "../../scripts" not in features,
               f"every relative link in a copied manual reaches a copy (broken {broken[:3]})")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        silent = []
        for name in SCRIPTS:
            copy = root / "context" / "scripts" / Path(name).name
            answer = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(copy), "--help"], capture_output=True,
                                    text=True, env=env, creationflags=flags, cwd=root, timeout=120)
            if answer.returncode != 0:
                silent.append(f"{copy.name}: exit {answer.returncode}")
        expect("copy_runs", not silent, f"every copied script answers --help from the copy folder (failed {silent[:3]})")
        lines: list[str] = []
        status = run(root, "context", False, lines.append)
        expect("copy_keep", status == 0 and all(line.startswith(("KEEP", "PLAN")) for line in lines),
               "a second plan keeps every copy and writes nothing")
        script = root / "context" / "scripts" / "features.py"
        script.write_bytes(b"# a different copy\n")
        # What stands under a temporary name can be a link; a hard link shows it without Windows rights.
        mine, planted = temporary / "mine.txt", script.with_name(script.name + ".copying")
        mine.write_bytes(b"mine")
        try:
            os.link(mine, planted)
        except OSError as error:   # a file system without hard links: a plain file waits there instead
            planted.write_bytes(b"mine")
            print(f"SKIPPED  copy_never_through_a_link, as a link: {error}")
        lines = []
        status = run(root, "context", False, lines.append)
        planned = script.read_bytes() == b"# a different copy\n"
        status_apply = run(root, "context", True, lines.append)
        expect("copy_update", status == 0 and status_apply == 0 and planned and script.read_bytes() == made["scripts/features.py"]
               and any(line.startswith("UPDATE") and "scripts/features.py" in line for line in lines),
               "a copy that differs from the skill is planned as an update, left alone by the plan and copied again on --apply")
        expect("copy_never_through_a_link", mine.read_bytes() == b"mine" and planted.read_bytes() == b"mine",
               "a file that stands under a temporary name is never written to")
        planted.unlink()
        theirs, draw, kept = script.with_name(script.name + ".00000000.copying"), os.urandom, False
        theirs.write_bytes(b"theirs")
        os.urandom = bytes
        try:
            apply({script: b"new"})
        except FileExistsError:
            kept = theirs.read_bytes() == b"theirs" and script.read_bytes() == made["scripts/features.py"]
        finally:
            os.urandom = draw
        expect("copy_taken_name_kept", kept, "a file that already has the name drawn for a copy stays as it is")
        theirs.unlink()
        written = sorted(path.relative_to(root / "context").as_posix() for path in (root / "context").rglob("*") if path.is_file())
        expect("copy_only_copies", written == sorted(made), f"the script writes the copies and no other file ({len(written)} files)")
        bare = temporary / "NoRouter"
        bare.mkdir()
        lines = []
        refused = run(bare, "context", True, lines.append)
        accepted = []
        routers = ("CLAUDE.md", "AGENTS.md", "GEMINI.md")
        for name in routers:
            only = temporary / f"Only-{name[:-3]}"
            only.mkdir()
            (only / name).write_text("# Router\n", encoding="utf-8", newline="\n")
            accepted.append((run(only, "context", False, [].append), (only / "context").exists()))
        expect("copy_router_folder", refused == 2 and not (bare / "context").exists() and all(name in lines[0] for name in routers)
               and accepted == [(0, False)] * 3,
               f"a folder without a router is refused with nothing written; one with only CLAUDE.md, AGENTS.md or GEMINI.md is planned {accepted}")
        outside = run(root, "../elsewhere", True, [].append)
        expect("copy_docs_inside", outside == 2 and not (temporary / "elsewhere").exists(),
               "a context folder outside the project is refused")
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    for code, condition, detail in results:
        print(f"{'PASSED' if condition else 'FAILED':8} {code}: {detail}")
    failed = sum(1 for _, condition, _ in results if not condition)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", type=Path, help="the project's folder, the one that holds its CLAUDE.md, AGENTS.md or GEMINI.md")
    parser.add_argument("--docs", default="context", help="the project's context folder, relative to the project root")
    parser.add_argument("--apply", action="store_true", help="write the copies; without it, only print the plan")
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample projects")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --self-test needs --work, an approved folder for its sample files")
            return 2
        return self_test(args.work)
    if args.project_root is None:
        print("REFUSED  --project-root is required unless --self-test is used")
        return 2
    root = Path(os.path.abspath(args.project_root))
    if not root.is_dir():
        print(f"REFUSED  {root} is not a folder")
        return 2
    return run(root, args.docs, args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
