#!/usr/bin/env python3
"""Add or refresh a project document's Document Type, description and last_modified frontmatter."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "custom_lint_frontmatter",
    "usage": "references/document-frontmatter.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

FIELDS = ("Document Type", "description", "last_modified")
FIELD = re.compile(r"""^(['"]?)(Document Type|description|last_modified)\1[ \t]*:""")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
SINGLE_QUOTED = re.compile(r"'((?:[^']|'')*)'(?=[ \t]|$)")


@dataclass
class Header:
    opening: str
    lines: list[str]
    closing: str
    body: str
    positions: dict[str, int]

    def value(self, key: str) -> str | None:
        if key not in self.positions:
            return None
        raw = self.lines[self.positions[key]].partition(":")[2].strip()
        return scalar(raw, key)


def scalar(raw: str, key: str) -> str:
    if raw.startswith('"'):
        value, end = json.JSONDecoder().raw_decode(raw)
        tail = raw[end:]
    elif raw.startswith("'"):
        match = SINGLE_QUOTED.match(raw)
        if match is None:
            raise ValueError(f"{key} has a value in single quotes that is never closed")
        value, tail = match[1].replace("''", "'"), raw[match.end():]
    else:
        value = re.split(r"[ \t]+#", raw, maxsplit=1)[0].strip()
        tail = ""
        if (
            not value or value[0] in "#[]{}!&*|>@`?%" or ": " in value or value.endswith(":")
            or value.lower() in {"null", "~", "yes", "no", "on", "off", "true", "false"}
            or re.fullmatch(r"[+-]?\d+(\.\d+)?", value)
        ):
            raise ValueError(f"{key} must be a YAML string on one line")
    if tail and not (tail[0] in " \t" and tail.lstrip().startswith("#")):
        raise ValueError(f"{key} has text after its string")
    return value


def parse(text: str) -> Header | None:
    if text.startswith("\ufeff") or "\r" in text:
        raise ValueError("use UTF-8 with LF line endings and no BOM")
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip(" \t\n") != "---":
        return None
    for end, line in enumerate(lines[1:], 1):
        if line.rstrip(" \t\n") in {"---", "..."}:
            break
    else:
        raise ValueError("the frontmatter opening --- has no closing delimiter")
    body_start = end + 1
    if lines[body_start:body_start + 1] == ["\n"]:
        body_start += 1
    fields = lines[1:end]
    positions: dict[str, int] = {}
    for index, line in enumerate(fields):
        match = FIELD.match(line)
        if match:
            key = match[2]
            if key in positions:
                raise ValueError(f"frontmatter repeats {key}")
            if index + 1 < len(fields):
                following = fields[index + 1]
                if following.startswith((" ", "\t")) and following.strip() and not following.lstrip().startswith("#"):
                    raise ValueError(f"{key} must fit on one line")
            positions[key] = index
    return Header(lines[0], fields, "".join(lines[end:body_start]), "".join(lines[body_start:]), positions)


def validate_values(kind: str | None, description: str | None, stamp: str | None) -> None:
    if not kind or not kind.strip() or kind.splitlines() != [kind]:
        raise ValueError("Document Type must be text on one line, not empty")
    if not description or not description.strip() or description.splitlines() != [description]:
        raise ValueError("description must be text on one line, not empty")
    if len(description) >= 1024:
        raise ValueError(f"description must be under 1024 characters, found {len(description)}")
    if stamp is None or TIMESTAMP.fullmatch(stamp) is None:
        raise ValueError("last_modified must be a UTC timestamp in YYYY-MM-DDTHH:MM:SSZ format")
    try:
        datetime.fromisoformat(stamp)
    except ValueError as exc:
        raise ValueError(f"last_modified is not a calendar timestamp: {stamp}") from exc


def check(text: str, expected_type: str | None = None) -> dict[str, str]:
    header = parse(text)
    if header is None:
        raise ValueError("document has no frontmatter")
    values = {key: header.value(key) for key in FIELDS}
    validate_values(values["Document Type"], values["description"], values["last_modified"])
    if expected_type is not None and values["Document Type"] != expected_type:
        raise ValueError(f"Document Type must be {expected_type!r}, found {values['Document Type']!r}")
    return {key: value for key, value in values.items() if value is not None}


def timestamp(epoch_seconds: int | float) -> str:
    return datetime.fromtimestamp(epoch_seconds, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def now() -> str:
    return timestamp(datetime.now(UTC).timestamp())


def render(text: str, stamp: str, kind: str | None = None, description: str | None = None) -> str:
    header = parse(text)
    if header is None:
        header = Header("---\n", [], "---\n\n", text, {})
    supplied = {"Document Type": kind, "description": description, "last_modified": stamp}
    old: dict[str, str | None] = {}
    for key in FIELDS:
        try:
            old[key] = header.value(key)
        except ValueError:
            if supplied[key] is None:
                raise
            old[key] = None
    new = {key: supplied[key] if supplied[key] is not None else old[key] for key in FIELDS}
    validate_values(new["Document Type"], new["description"], stamp)
    for key, value in new.items():
        line = f"{key}: {json.dumps(value, ensure_ascii=False)}\n"
        if key in header.positions:
            if old[key] != value:
                header.lines[header.positions[key]] = line
        else:
            header.lines.append(line)
    return header.opening + "".join(header.lines) + header.closing + header.body


def refresh_if_managed(text: str, stamp: str) -> str:
    header = parse(text)
    if header is None or not all(key in header.positions for key in FIELDS):
        return text
    return render(text, stamp)


def document_path(root: Path, relative: Path) -> Path:
    if relative.anchor or ".." in relative.parts or relative.suffix.lower() != ".md":
        raise ValueError(f"give a Markdown path relative to --project-root: {relative}")
    root = root.resolve(strict=True)
    path = root / relative
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError(f"use a regular project document without symlinks or junctions: {relative}")
    return path


def update(path: Path, kind: str | None, description: str | None, apply: bool) -> bool:
    before = path.stat()
    original = path.read_bytes()
    stamp = timestamp(before.st_mtime_ns // 1_000_000_000)
    revised = render(original.decode("utf-8"), stamp, kind, description).encode("utf-8")
    if revised == original:
        return False
    if apply:
        # Set the timestamp on the replacement before installing it, so a header-only refresh is idempotent.
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as staged:
            temporary = Path(staged.name)
            try:
                staged.write(revised)
                staged.close()
                temporary.chmod(stat.S_IMODE(before.st_mode))
                os.utime(temporary, ns=(before.st_atime_ns, before.st_mtime_ns))
                if path.stat().st_mtime_ns != before.st_mtime_ns or path.read_bytes() != original:
                    raise ValueError("document changed during the refresh; rerun on the saved file")
                os.replace(temporary, path)
            finally:
                staged.close()
                temporary.unlink(missing_ok=True)
    return True


SKIPPED_FOLDERS = {".git", "node_modules", "__pycache__"}


def managed_documents(root: Path) -> list[Path]:
    """Every Markdown file under root whose header already holds all three fields, relative to root. Links and
    junctions are never followed, so a linked skill folder's documents are left alone."""
    root = root.resolve(strict=True)
    found = []
    for current, directories, names in os.walk(root):
        directories[:] = sorted(name for name in directories if name not in SKIPPED_FOLDERS
                                and not Path(current, name).is_symlink() and not Path(current, name).is_junction())
        for name in sorted(names):
            path = Path(current, name)
            if not name.lower().endswith(".md") or path.is_symlink():
                continue
            try:
                header = parse(path.read_bytes().decode("utf-8"))
            except (OSError, UnicodeDecodeError, ValueError):
                continue
            if header is not None and all(key in header.positions for key in FIELDS):
                found.append(path.relative_to(root))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, help="the context root containing the document")
    parser.add_argument("--document", type=Path, action="append", help="Markdown path relative to the context root; "
                        "repeat it to refresh several documents")
    parser.add_argument("--all", action="store_true", help="refresh every Markdown document under --project-root whose "
                        "header holds all three fields, never following a link or junction")
    parser.add_argument("--document-type", help="the document's role; required when the document has none")
    parser.add_argument("--description", help="the document's domain or opening condition, under 1024 characters")
    parser.add_argument("--apply", action="store_true", help="write the header; by default only print what would change")
    args = parser.parse_args(argv)
    if args.project_root is None or (args.document is None) == (not args.all):
        parser.error("provide --project-root and either --document or --all")
    if (args.document_type or args.description) and (args.all or len(args.document) > 1):
        parser.error("--document-type and --description go with one --document")
    try:
        documents = managed_documents(args.project_root) if args.all else args.document
    except OSError as exc:
        print(f"REFUSED  {args.project_root}: {exc}")
        return 2
    refused = changed = 0
    for document in documents:
        try:
            path = document_path(args.project_root, document)
            done = update(path, args.document_type, args.description, args.apply)
        except (OSError, ValueError, OverflowError) as exc:
            print(f"REFUSED  {document.as_posix()}: {exc}")
            refused += 1
            continue
        changed += done
        print(f"{('UPDATED' if args.apply else 'PLAN') if done else 'KEEP':8} {document.as_posix()}")
    if len(documents) != 1:
        print(f"SUMMARY  documents={len(documents)} {'updated' if args.apply else 'planned'}={changed} refused={refused}")
    return 2 if refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
