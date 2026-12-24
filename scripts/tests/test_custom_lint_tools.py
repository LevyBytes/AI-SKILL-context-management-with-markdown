#!/usr/bin/env python3
"""Tests for scripts/lints/custom_lint_tools.py."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
import test_tool_map as tool_map_tests  # noqa: E402

S = support.load("lints/custom_lint_tools.py")


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="tool-lint-fixtures-", dir=work))
    results: list[tuple[str, bool, str]] = []
    quiet = lambda _line: None

    def expect(code: str, condition: bool, detail: str) -> None:
        results.append((code, condition, detail))

    root = base / "skill"
    scripts = tool_map_tests.write_fixture(root, skill=True)
    map_path = root / "references" / "tools.yaml"
    expect("lint_missing_map", S.lint(root, scripts, map_path, quiet) == 1, "a missing map fails")
    text, _ = S.tool_map.build(S.tool_map.folder_items(root, scripts), True)
    map_path.write_bytes(text.encode("utf-8"))
    expect("lint_clean", S.lint(root, scripts, map_path, quiet) == 0, "a map written from the tools passes")
    (root / "references" / "fixture.md").unlink()
    lines: list[str] = []
    expect("lint_usage_missing", S.lint(root, scripts, map_path, lines.append) == 1 and any("usage reference is missing" in line for line in lines), "in a skill, a usage reference that does not exist fails")
    project = base / "project"
    project_scripts = tool_map_tests.write_fixture(project, skill=False)
    project_map = project / "context" / "TOOLS.yaml"
    project_map.parent.mkdir(parents=True)
    project_text, _ = S.tool_map.build(S.tool_map.folder_items(project, project_scripts), False)
    project_map.write_bytes(project_text.encode("utf-8"))
    (project / "references" / "fixture.md").unlink()
    expect("lint_project_usage", S.lint(project, project_scripts, project_map, quiet) == 0, "in a project, a usage reference that names a skill's page is not checked, since the project does not hold it")
    copies = project / "context" / "scripts"
    copies.mkdir(parents=True)
    (copies / "copied_tool.py").write_bytes(tool_map_tests.FIXTURE_TOOL.encode("utf-8"))
    missing_copies = S.lint(project, [project_scripts, copies], project_map, quiet)
    maps, _ = S.tool_map.build_folders(project, [project_scripts, copies], project_map, False)
    for path, text in maps.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    expect("lint_project_two_folders", missing_copies == 1 and S.lint(project, [project_scripts, copies], project_map, quiet) == 0,
           f"a project map that leaves out the copies' folder fails, and one written for both folders passes (first exit {missing_copies})")
    for code, condition, detail in results:
        print(f"{'PASSED' if condition else 'FAILED':8} {code}: {detail}")
    failed = sum(1 for _, condition, _ in results if not condition)
    print(f"SUMMARY passed={len(results) - failed} failed={failed} skipped=0 not-run=0")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
