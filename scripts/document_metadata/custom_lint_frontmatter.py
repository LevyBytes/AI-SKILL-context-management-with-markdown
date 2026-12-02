#!/usr/bin/env python3
"""Check the Document Type, description and last_modified fields of the project documents named on the command line."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontmatter import check, document_path, self_test


TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/document-frontmatter.md",
    "skill": "context-management-with-markdown",
    "project": True,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, help="the context root that holds the documents")
    parser.add_argument("document", type=Path, nargs="*", help="Markdown paths relative to the context root")
    parser.add_argument("--self-test", action="store_true", help="run the frontmatter and lint command tests")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    args = parser.parse_args(argv)
    if args.self_test:
        if args.work is None:
            parser.error("--self-test requires --work")
        return self_test(args.work)
    if args.project_root is None or not args.document:
        parser.error("give --project-root and at least one document path")
    failed = 0
    for relative in args.document:
        try:
            path = document_path(args.project_root, relative)
            check(path.read_bytes().decode("utf-8"))
        except (OSError, ValueError) as exc:
            print(f"FAILED   {relative}: {exc}")
            failed += 1
        else:
            print(f"PASSED   {relative}")
    print(f"SUMMARY  passed={len(args.document) - failed} failed={failed}")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
