#!/usr/bin/env python3
"""Tests for scripts/copy_tools.py."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("copy_tools.py")


def self_test(work: Path) -> int:
    work.mkdir(parents=True, exist_ok=True)
    results: list[tuple[str, bool, str]] = []

    def expect(code: str, condition: bool, detail: str) -> None:
        results.append((code, condition, detail))

    temporary = Path(tempfile.mkdtemp(prefix="copy-tools-", dir=work))
    try:
        base = S.SKILL / "scripts"
        marked = sorted(path.relative_to(base).as_posix() for path in base.rglob("*.py")
                        if not S.SKIPPED_FOLDERS.intersection(path.relative_to(base).parts)
                        and (S.tool_map(path) or {}).get("project") is True)
        wanted = {"context_management/features.py", "owner-decisions.py", "recycle.py", "session-log-copy.py",
                  "tool_map.py", "document_metadata/frontmatter.py", "context_management/tasks.py"}
        expect("copy_project_tools", list(S.SCRIPTS) == [name for name in marked if name != S.SELF]
               and wanted <= set(S.SCRIPTS) and S.SELF not in S.SCRIPTS and "initialize-project.py" not in S.SCRIPTS,
               f"every script whose TOOL_MAP marks it a project tool is copied, except this one ({len(S.SCRIPTS)} scripts, "
               f"{len(S.MANUALS)} manuals)")
        usages = {str((S.tool_map(base / name) or {}).get("usage", "")).removeprefix("references/") for name in S.SCRIPTS}
        expect("copy_manuals", set(S.MANUALS) == usages | set(S.EXTRA_MANUALS),
               "each project tool's usage manual is copied, with rule-metadata.md, codex-compaction-prompt.md, "
               "tool-call-refusals.md, several-sessions.md and features-hand-edits.md")
        root = temporary / "Project"
        root.mkdir()
        (root / "CLAUDE.md").write_text("# Router\n", encoding="utf-8", newline="\n")
        quiet: list[str] = []
        status = S.run(root, "context", True, quiet.append)
        made = S.copies()
        same = all((root / "context" / name).read_bytes() == data for name, data in made.items())
        scripts = all((root / "context" / "scripts" / Path(name).name).read_bytes() == (base / name).read_bytes()
                      for name in S.SCRIPTS)
        expect("copy_create", status == 0 and same and scripts and len(made) == len(S.SCRIPTS) + len(S.MANUALS)
               and quiet[0].startswith("CREATE   context/"),
               f"the context folder is made, every script copied byte for byte and every manual copied (exit {status}, "
               f"{len(made)} files)")
        broken = []
        for name in S.MANUALS:
            copy = root / "context" / "manuals" / Path(name).name
            text = copy.read_text(encoding="utf-8")
            for match in S.LINK.finditer(text):
                target = match.group(2).partition("#")[0]
                if target and not re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) and not (copy.parent / target).exists():
                    broken.append(f"{copy.name}: {match.group(2)}")
        features = (root / "context" / "manuals" / "features.md").read_text(encoding="utf-8")
        expect("copy_links", not broken and "](../scripts/features.py)" in features and "../../scripts" not in features,
               f"every relative link in a copied manual reaches a copy (broken {broken[:3]})")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        silent = []
        for name in S.SCRIPTS:
            copy = root / "context" / "scripts" / Path(name).name
            answer = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(copy), "--help"], capture_output=True,
                                    text=True, env=env, creationflags=flags, cwd=root, timeout=120)
            if answer.returncode != 0:
                silent.append(f"{copy.name}: exit {answer.returncode}")
        expect("copy_runs", not silent, f"every copied script answers --help from the copy folder (failed {silent[:3]})")
        lines: list[str] = []
        status = S.run(root, "context", False, lines.append)
        expect("copy_keep", status == 0 and all(line.startswith(("KEEP", "PLAN")) for line in lines),
               "a second plan keeps every copy and writes nothing")
        script = root / "context" / "scripts" / "features.py"
        script.write_bytes(b"# a different copy\n")
        lines = []
        status = S.run(root, "context", False, lines.append)
        planned = script.read_bytes() == b"# a different copy\n"
        status_apply = S.run(root, "context", True, lines.append)
        expect("copy_update", status == 0 and status_apply == 0 and planned and script.read_bytes() == made["scripts/features.py"]
               and any(line.startswith("UPDATE") and "scripts/features.py" in line for line in lines),
               "a copy that differs from the skill is planned as an update, left alone by the plan and copied again on --apply")
        written = sorted(path.relative_to(root / "context").as_posix() for path in (root / "context").rglob("*") if path.is_file())
        expect("copy_only_copies", written == sorted(made), f"the script writes the copies and no other file ({len(written)} files)")
        bare = temporary / "NoRouter"
        bare.mkdir()
        lines = []
        refused = S.run(bare, "context", True, lines.append)
        codex = temporary / "CodexOnly"
        codex.mkdir()
        (codex / "AGENTS.md").write_text("# Router\n", encoding="utf-8", newline="\n")
        accepted = S.run(codex, "context", False, [].append)
        expect("copy_router_folder", refused == 2 and not (bare / "context").exists() and accepted == 0
               and not (codex / "context").exists(),
               "a folder without CLAUDE.md or AGENTS.md is refused with nothing written; one with only AGENTS.md is planned")
        outside = S.run(root, "../elsewhere", True, [].append)
        expect("copy_docs_inside", outside == 2 and not (temporary / "elsewhere").exists(),
               "a context folder outside the project is refused")
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    for code, condition, detail in results:
        print(f"{'PASSED' if condition else 'FAILED':8} {code}: {detail}")
    failed = sum(1 for _, condition, _ in results if not condition)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
