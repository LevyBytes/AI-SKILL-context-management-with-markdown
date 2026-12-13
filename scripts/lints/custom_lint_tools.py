#!/usr/bin/env python3
"""Lint a tool map: it must match the tools in its folder, and every tool with an entry point must declare TOOL_MAP.

In a skill (a root holding SKILL.md) the defaults are scripts/ and references/tools.yaml, and each usage reference must exist. In a project, pass each tool folder the map covers, its own tool folder first and then context/scripts, and context/TOOLS.yaml. It reads each tool's parser the way tool_map.py does, by running its entry point with parse_args intercepted, so no tool does any work.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# tool_map.py sits one folder up in the skill and beside this lint in a project's flat copy of the tools.
_spec = importlib.util.spec_from_file_location("tool_map", next(
    (folder / "tool_map.py" for folder in (HERE, HERE.parent) if (folder / "tool_map.py").is_file()), HERE / "tool_map.py"))
tool_map = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool_map)

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/tool-map.md",
    "skill": "context-management-with-markdown",
    "project": True,
}


def lint(root: Path, scripts: Path | list[Path], map_path: Path, out=print) -> int:
    problems = tool_map.check(root, scripts, map_path)
    for problem in problems:
        out(f"FAILED   tool_map: {problem}")
    files = [map_path, *sorted((map_path.parent / map_path.stem).glob("*.yaml"))]
    mapped = sum(path.read_text(encoding="utf-8", errors="replace").count("\n  - name: ") for path in files if path.is_file())
    out(f"SUMMARY  tools={mapped} problems={len(problems)}")
    return 1 if problems else 0


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="tool-lint-fixtures-", dir=work))
    results: list[tuple[str, bool, str]] = []
    quiet = lambda _line: None

    def expect(code: str, condition: bool, detail: str) -> None:
        results.append((code, condition, detail))

    root = base / "skill"
    scripts = tool_map.write_fixture(root, skill=True)
    map_path = root / "references" / "tools.yaml"
    expect("lint_missing_map", lint(root, scripts, map_path, quiet) == 1, "a missing map fails")
    text, _ = tool_map.build(tool_map.folder_items(root, scripts), True)
    map_path.write_bytes(text.encode("utf-8"))
    expect("lint_clean", lint(root, scripts, map_path, quiet) == 0, "a map written from the tools passes")
    (root / "references" / "fixture.md").unlink()
    lines: list[str] = []
    expect("lint_usage_missing", lint(root, scripts, map_path, lines.append) == 1 and any("usage reference is missing" in line for line in lines), "in a skill, a usage reference that does not exist fails")
    project = base / "project"
    project_scripts = tool_map.write_fixture(project, skill=False)
    project_map = project / "context" / "TOOLS.yaml"
    project_map.parent.mkdir(parents=True)
    project_text, _ = tool_map.build(tool_map.folder_items(project, project_scripts), False)
    project_map.write_bytes(project_text.encode("utf-8"))
    (project / "references" / "fixture.md").unlink()
    expect("lint_project_usage", lint(project, project_scripts, project_map, quiet) == 0, "in a project, a usage reference that names a skill's page is not checked, since the project does not hold it")
    copies = project / "context" / "scripts"
    copies.mkdir(parents=True)
    (copies / "copied_tool.py").write_bytes(tool_map.FIXTURE_TOOL.encode("utf-8"))
    missing_copies = lint(project, [project_scripts, copies], project_map, quiet)
    maps, _ = tool_map.build_folders(project, [project_scripts, copies], project_map, False)
    for path, text in maps.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    expect("lint_project_two_folders", missing_copies == 1 and lint(project, [project_scripts, copies], project_map, quiet) == 0,
           f"a project map that leaves out the copies' folder fails, and one written for both folders passes (first exit {missing_copies})")
    for code, condition, detail in results:
        print(f"{'PASSED' if condition else 'FAILED':8} {code}: {detail}")
    failed = sum(1 for _, condition, _ in results if not condition)
    print(f"SUMMARY passed={len(results) - failed} failed={failed} skipped=0 not-run=0")
    return 1 if failed else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample scripts")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    parser.add_argument("--root", type=Path, help="the skill or project root")
    parser.add_argument("--scripts", type=Path, action="append", help="the tool folder, relative to --root (default in a "
                        "skill: scripts); repeat it for each folder the map covers")
    parser.add_argument("--map", type=Path, help="the tool map, relative to --root (default in a skill: references/tools.yaml)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        if args.work is None:
            print("REFUSED  --self-test needs --work")
            return 2
        return run_self_test(args.work)
    if args.root is None or not args.root.is_dir():
        print("REFUSED  --root must name the skill or project root")
        return 2
    root = Path(os.path.abspath(args.root))
    in_skill = (root / "SKILL.md").is_file()
    if not in_skill and (args.scripts is None or args.map is None):
        print("REFUSED  outside a skill, pass --scripts and --map")
        return 2
    folders = [tool_map.resolve(root, value) for value in args.scripts or [Path("scripts")]]
    map_path = tool_map.resolve(root, args.map or Path("references/tools.yaml"))
    for scripts in folders:
        if not scripts.is_dir():
            print(f"REFUSED  {scripts} is not a folder")
            return 2
    return lint(root, folders, map_path)


if __name__ == "__main__":
    sys.exit(main())
