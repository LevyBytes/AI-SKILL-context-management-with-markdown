#!/usr/bin/env python3
"""custom_lint_paths checks file and folder names and paths: length limits, portable characters, a folder name repeated further down the path, names that differ only in letter case or clash as a file and a folder, names that end in a counter or a hash, and the audit's naming findings.

Usage: custom_lint_paths.py --project-root <context root> [--references references] [--dispositions <file>] [--report <file>]
It exits with 0 when nothing fails, 1 when a finding fails and 2 when it refuses the input. references_core.py documents every option.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from references_core import main  # noqa: E402

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/technical-documentation/structural-lints.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

if __name__ == "__main__":
    raise SystemExit(main(["--lint", "paths", *sys.argv[1:]]))
