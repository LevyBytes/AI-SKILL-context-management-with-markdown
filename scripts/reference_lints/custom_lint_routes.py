#!/usr/bin/env python3
"""custom_lint_routes checks routers and indexes: one sentence and one target per route, each route on its own rendered line, local links and anchors that lead somewhere, every page reachable from references/INDEX.md, or from SKILL.md in a skill, and the audit's routing findings.

Usage: custom_lint_routes.py --project-root <context root> [--references references] [--dispositions <file>] [--report <file>]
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
    raise SystemExit(main(["--lint", "routes", *sys.argv[1:]]))
