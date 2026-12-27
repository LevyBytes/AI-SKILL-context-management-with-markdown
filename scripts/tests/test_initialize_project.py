#!/usr/bin/env python3
"""Tests for scripts/initialize-project.py: the default rules that only some projects get.

The script's own --self-test holds the checks of everything else.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

P = support.load("initialize-project.py")
check = support.Checks()

LIMIT = "A pull request for CodeRabbit review has 100 changed files or fewer; split work that exceeds that into several pull requests."


def rules(folder: Path, manifest: dict) -> str:
    """The UNIVERSAL.md that setup writes for a manifest, without its time stamp and the hash over it, which change by the second."""
    root = folder / "Sample"
    documents = P.seeded_documents("universal", root, root / "context", manifest)
    return "\n".join(line for text in documents.values() for line in text.splitlines() if not line.startswith(("last_modified: ", "hash: ")))


@check("coderabbit_rule", "the limit of 100 files goes into a project whose manifest says that CodeRabbit reviews it, and into no other")
def _(folder):
    given = [rules(folder, manifest) for manifest in ({"coderabbit_reviews": True}, {"coderabbit_reviews": False}, {})]
    return [LIMIT in text for text in given] == [True, False, False] and '"when"' not in given[0] and given[1] == given[2]


@check("rest_unchanged", "the condition adds one rule and changes none of the others")
def _(folder):
    with_it, without = (P.default_calls("universal", {"coderabbit_reviews": value}) for value in (True, False))
    return [call for call in with_it if call["text"] != LIMIT] == without and len(with_it) == len(without) + 1


@check("wrong_value", "a manifest whose answer is neither true nor false is refused")
def _(folder):
    try:
        P.default_calls("universal", {"coderabbit_reviews": "no"})
    except ValueError as error:
        return "coderabbit_reviews" in str(error)
    return False


if __name__ == "__main__":
    raise SystemExit(check.main())
