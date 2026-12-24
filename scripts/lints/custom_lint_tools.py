#!/usr/bin/env python3
"""Lint a tool map: it must match the tools in its folder, and every tool with an entry point must declare TOOL_MAP.

In a skill (a root holding SKILL.md) the defaults are scripts/ and references/tools.yaml, and each usage reference must exist. In a project, pass each tool folder the map covers, its own tool folder first and then context/scripts, and context/TOOLS.yaml. It reads each tool's parser the way tool_map.py does, by running its entry point with parse_args intercepted, so no tool does any work.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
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


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, help="the skill or project root")
    parser.add_argument("--scripts", type=Path, action="append", help="the tool folder, relative to --root (default in a "
                        "skill: scripts); repeat it for each folder the map covers")
    parser.add_argument("--map", type=Path, help="the tool map, relative to --root (default in a skill: references/tools.yaml)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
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
