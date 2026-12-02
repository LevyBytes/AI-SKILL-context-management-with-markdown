#!/usr/bin/env python3
"""custom_lint_extraction finds damage left from fetching and converting documentation: text from the website's interface, broken characters and markup, text or code run together or flattened, damaged tables and URLs, and promised content that is missing.

Usage: custom_lint_extraction.py --project-root <context root> [--references references] [--dispositions <file>] [--report <file>]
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
    "usage": "references/technical-documentation/audit-lints.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

if __name__ == "__main__":
    raise SystemExit(main(["--lint", "extraction", *sys.argv[1:]]))
