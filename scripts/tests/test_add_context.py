#!/usr/bin/env python3
"""Tests for scripts/setup_tasks/add_context.py."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_task_samples as T  # noqa: E402
import support  # noqa: E402

S = support.load("setup_tasks/add_context.py")


def self_test(folder: Path, expect: T.Expect) -> None:
    root = T.sample_project(folder / "both")
    (root / "PROJECT_BRIEF.md").write_text("# Mine\n", encoding="utf-8", newline="\n")
    before = T.files(root)
    args = S.parse_args([])
    status, _ = T.attempt(S.build, root, args, apply=False)
    expect("dry_run", status == 0 and T.files(root) == before, f"a dry run writes nothing (exit {status})")
    status, lines = T.attempt(S.build, root, args)
    after = T.files(root)
    expect("apply", status == 0 and all(after[name] == data for name, data in before.items())
           and {"CLAUDE.md", "AGENTS.md", "GEMINI.md", "context/CHECKPOINT_GEMINI.md", "context/TASKS.json", "context/TOOLS.yaml", "context/scripts/tasks.py"} <= set(after)
           and not (root / ".claude").exists() and not (root / ".codex").exists(),
           f"the missing documents and their scripts are added, existing ones and agent settings left alone ({lines[-1:]})")
    status, _ = T.attempt(S.build, root, args)
    expect("second_run", status == 0 and T.files(root) == after, "a second run changes nothing")

    for harness, other in (("claude", "codex"), ("codex", "claude")):
        root = T.sample_project(folder / harness)
        status, lines = T.attempt(S.build, root, S.parse_args(["--harness", harness]))
        router = (root / S.ROUTERS[harness]).read_text(encoding="utf-8") if status == 0 else ""
        brief = (root / "PROJECT_BRIEF.md").read_text(encoding="utf-8") if status == 0 else ""
        linked = S.P.V.markdown_link_targets(router, root / S.ROUTERS[harness], root)
        broken = [name for name in linked if not (root / name).exists()]
        expect(f"only_{harness}", status == 0 and not (root / S.ROUTERS[other]).exists() and linked and not broken
               and f"context/CHECKPOINT_{harness.upper()}.md" in router
               and not (root / f"context/CHECKPOINT_{other.upper()}.md").exists() and "`Sample`" in brief
               and not (root / "GEMINI.md").exists() and not (root / "context/CHECKPOINT_GEMINI.md").exists(),
               f"--harness {harness} writes that router and checkpoint alone ({lines[-1:]})")

    # GEMINI.md added to a project whose AGENTS.md exists: that file is imported and kept, and no other agent's files appear.
    root = T.sample_project(folder / "gemini")
    refused, _ = T.attempt(S.build, root, S.parse_args(["--harness", "gemini"]))
    nothing = not (root / "GEMINI.md").exists() and not (root / "context").exists()
    (root / "AGENTS.md").write_text("# Mine\n\n## Rules\n\n- Keep this.\n", encoding="utf-8", newline="\n")
    status, lines = T.attempt(S.build, root, S.parse_args(["--harness", "gemini"]))
    gemini = (root / "GEMINI.md").read_text(encoding="utf-8") if status == 0 else ""
    expect("only_gemini", refused != 0 and nothing and status == 0 and "\n@./AGENTS.md\n" in gemini
           and (root / "AGENTS.md").read_text(encoding="utf-8") == "# Mine\n\n## Rules\n\n- Keep this.\n"
           and (root / "context/CHECKPOINT_GEMINI.md").is_file() and not (root / "CLAUDE.md").exists()
           and not (root / "context/CHECKPOINT_CODEX.md").exists(),
           f"--harness gemini needs an AGENTS.md to import, then adds GEMINI.md and its checkpoint alone ({lines[-1:]})")

    root = T.sample_project(folder / "prefix")
    root = root.rename(root.with_name("Mine_Sample"))
    status, _ = T.attempt(S.build, root, S.parse_args(["--harness", "claude", "--name-prefix", "Mine_"]))
    headings = [(root / name).read_text(encoding="utf-8") for name in ("CLAUDE.md", "PROJECT_BRIEF.md")] if status == 0 else []
    expect("prefix_left_out", len(headings) == 2 and "\n# Sample instructions\n" in headings[0] and "\n# Sample\n" in headings[1],
           "the router's and the brief's headings leave the owner's prefix out")

    root = T.sample_project(folder / "separate")
    status, lines = T.attempt(S.build, root, S.parse_args(["--separate"]))
    texts = {name: (root / name).read_text(encoding="utf-8") if status == 0 else "" for name in S.ROUTERS.values()}
    expect("separate", status == 0 and all("## Context Documents" in text and "can differ from" in text for text in texts.values())
           and not S.P.V.imported_files(texts["GEMINI.md"], root / "GEMINI.md"),
           f"--separate writes a full router for each agent, with no import ({lines[-1:]})")


if __name__ == "__main__":
    raise SystemExit(support.main(lambda work: T.run_self_test(work, self_test)))
