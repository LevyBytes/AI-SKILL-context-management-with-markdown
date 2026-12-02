#!/usr/bin/env python3
"""custom_lint_catalog checks references/topics.json and every area catalog: the schema, the Open when summaries, the keywords, targets that each lead to one file, no repeated summary or target, and no entry that picks a reference language.

Usage: custom_lint_catalog.py --project-root <context root> [--references references] [--dispositions <file>] [--report <file>]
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
    raise SystemExit(main(["--lint", "catalog", *sys.argv[1:]]))
