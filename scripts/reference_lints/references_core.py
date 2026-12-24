#!/usr/bin/env python3
"""Lints for a project's references/ folder, built on skill-drafting's checkers, which drafting/ holds byte for byte.

Each custom_lint_<subject>.py script runs one subject: paths, units, routes, catalog, extraction or wording. This module
loads the folder, runs the structural checks and the reference quality audit once, and sorts every finding into the
lint for its subject. It reads files and writes only the --report file named outside the references folder.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import sys
from collections import Counter
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "none",
    "usage": "references/technical-documentation/structural-lints.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
try:
    from drafting import markdown, quality
    from drafting.catalogs import LANGUAGE, is_language_selector, resolve as resolve_catalog
    from drafting.path_limits import check_paths
    from drafting.route_uniqueness import catalog_routes, markdown_routes, repeats, run_together
    from drafting.storage import Refusal, digest, loads, relative, safe_root
except ModuleNotFoundError as exc:  # markdown-it-py is the one dependency outside the standard library
    MISSING: str | None = exc.name
else:
    MISSING = None

LINTS = ("paths", "units", "routes", "catalog", "extraction", "wording")
STRUCTURAL = {
    "filename_limit": "paths", "directory_name_limit": "paths", "relative_path_limit": "paths",
    "directory_depth_limit": "paths", "repeated_ancestor": "paths", "case_collision": "paths",
    "directory_case_collision": "paths", "file_directory_collision": "paths",
    "suspect_ordinal_or_hash_name": "paths", "nonportable_path": "paths",
    "reference_line_limit": "units", "lf_utf8_required": "units", "invalid_utf8": "units",
    "unclosed_fence": "units", "invalid_source_position": "units", "heading_only_fragment": "units",
    "unrendered_component_or_literal": "units",
    "duplicate_route_trigger": "routes", "duplicate_route_target": "routes", "route_line_rendering": "routes",
    "local_link": "routes", "missing_fragment": "routes", "unreachable_reference": "routes",
    "language_selector": "routes", "missing_index": "routes",
    "catalog": "catalog",
}
STEP_LINT = {"extraction": "extraction", "splitting": "units", "rewording": "wording", "naming": "paths", "routing": "routes"}
WAIVABLE = {"suspect_ordinal_or_hash_name", "unrendered_component_or_literal"}
FAILING = {"error", "definite", "likely"}
SUSPECT_NAME = re.compile(r"-(?:[a-f0-9]{8,}|part-?\d+|(\d+))\.md$")
# The code numbers a file name may end with, as skill-drafting's validation.py lists them: the HTTP status codes
# assigned in IANA's registry, without the unused 306 and 418 and the expired temporary 104.
APPROVED_CODE_NUMBERS = frozenset(str(code) for code in (
    100, 101, 102, 103, 200, 201, 202, 203, 204, 205, 206, 207, 208, 226, 300, 301, 302, 303, 304, 305, 307, 308,
    400, 401, 402, 403, 404, 405, 406, 407, 408, 409, 410, 411, 412, 413, 414, 415, 416, 417, 421, 422, 423, 424,
    425, 426, 428, 429, 431, 451, 500, 501, 502, 503, 504, 505, 506, 507, 508, 510, 511))


def suspect_name(path: str) -> bool:
    """Whether a path ends in a hash, a part number or a number that is not an approved code number."""
    match = SUSPECT_NAME.search(path)
    return bool(match) and match.group(1) not in APPROVED_CODE_NUMBERS
ROUTER = "SKILL.md"
ROUTER_TEXT = (
    "# Project router\n\n"
    "- Open when the work needs the project's outside technical documentation for its languages, libraries, tools"
    " and formats. [Project references]({index})\n"
)


def skill_router(root: Path, files: dict[str, bytes], folder: str) -> str | None:
    """SKILL.md's text when the root is a skill whose folder has no INDEX.md, since a skill routes its references from
    SKILL.md; None for a project's folder, which routes from its own INDEX.md."""
    path = root / ROUTER
    if f"{folder}/INDEX.md" in files or not path.is_file():
        return None
    return path.read_bytes().decode("utf-8", errors="replace")


def finding(lint: str, kind: str, code: str, path: str, detail: object = None) -> dict:
    item = {"lint": lint, "kind": kind, "code": code, "path": path}
    if detail not in (None, ""):
        item["detail"] = detail
    return item


def load_references(project_root: Path, folder: str) -> tuple[Path, dict[str, bytes], set[str]]:
    """Every file under <project root>/<folder>, keyed by its path from the project root; links are refused."""
    root = safe_root(project_root)
    base = root / folder
    if not base.is_dir():
        raise Refusal(f"No references folder at {base}. Expected: <context root>/{folder}/ with an INDEX.md.")
    safe_root(base)
    files: dict[str, bytes] = {}
    empty: set[str] = set()
    for current, directories, names in os.walk(base):
        directories[:] = sorted(name for name in directories if name != ".git")
        for name in directories + names:
            safe_root(Path(current) / name)
        if not directories and not names:
            empty.add(Path(current).relative_to(root).as_posix())
        for name in sorted(names):
            path = Path(current) / name
            if not path.is_file():
                raise Refusal(f"Not a regular file: {path}")
            files[path.relative_to(root).as_posix()] = path.read_bytes()
    return root, files, empty


def resolve_link(source: str, url: str, files: dict[str, bytes], root: Path, folder: str) -> tuple[str | None, str | None, bool]:
    """(target, fragment, inside) for a local link; external URLs give (None, None, False)."""
    parsed = urlsplit(url)
    if parsed.scheme or parsed.netloc:
        return None, None, False
    raw = unquote(parsed.path)
    if "\\" in raw or raw.startswith("/"):
        raise Refusal("Absolute or backslash local link")
    path = posixpath.normpath(posixpath.join(posixpath.dirname(source), raw)) if raw else source
    if path.startswith("../") or path == "..":
        raise Refusal("Link escapes the context root: " + url)
    if path in files:
        return path, unquote(parsed.fragment), True
    if not path.startswith(folder + "/") and (root / path).is_file():
        return path, unquote(parsed.fragment), False
    raise Refusal("Missing local target: " + path)


def catalog_check(path: str, value: object, files: dict[str, bytes], folder: str) -> list[str]:
    """skill-drafting's catalog contract; a references folder carries no reference language selector."""
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise Refusal("Catalog schema_version must be 1")
    topics = value.get("topics")
    if not isinstance(topics, list) or not topics:
        raise Refusal("Catalog topics must be a nonempty array")
    destinations = []
    for item in topics:
        if not isinstance(item, dict):
            raise Refusal("Catalog topic must be an object")
        if not all(isinstance(item.get(key), str) and item[key].strip() for key in ("topic", "summary", "file")):
            raise Refusal("Catalog topic, summary and file must be strings")
        if not item["summary"].startswith("Open when "):
            raise Refusal(f"Catalog summary must be a trigger: {item['topic']}")
        if not isinstance(item.get("keywords"), list) or not all(isinstance(k, str) and k.strip() for k in item["keywords"]):
            raise Refusal(f"Catalog keywords must be strings: {item['topic']}")
        destinations.append(resolve_catalog(path, item["file"], files, value.get("owner")))
    selector = f"{folder}/languages.md"
    if (any(item["topic"] == LANGUAGE for item in topics)
            or any(is_language_selector(target, files) for target in destinations)
            or (selector in files and is_language_selector(selector, files))):
        raise Refusal("A references folder carries no reference language selector (languages.md); "
                      "remove it and its catalog entry")
    return destinations


def structural(root: Path, files: dict[str, bytes], empty: set[str], folder: str) -> list[dict]:
    found: list[dict] = []

    def add(code: str, path: str, detail: object = None, kind: str = "error") -> None:
        lint = "catalog" if code.startswith("duplicate_route") and path.endswith(".json") else STRUCTURAL[code]
        found.append(finding(lint, kind, code, path, detail))

    for path in files:
        try:
            relative(path)
        except Refusal as exc:
            add("nonportable_path", path, str(exc))
    bounds = check_paths(list(files), directories=sorted(empty))
    for item in bounds["errors"]:
        add(item["code"], item["path"], {k: v for k, v in item.items() if k not in ("code", "path")})
    for item in bounds["warnings"]:
        add(item["code"], item["path"], {k: v for k, v in item.items() if k not in ("code", "path")}, "warning")
    folded: dict[str, str] = {}
    spellings: dict[str, str] = {}
    names = {path.casefold() for path in files}
    parsed: dict[str, dict] = {}
    texts: dict[str, str] = {}
    for path, data in files.items():
        parts = PurePosixPath(path).parts
        if path.casefold() in folded:
            add("case_collision", path, folded[path.casefold()])
        folded[path.casefold()] = path
        for depth in range(1, len(parts)):
            directory = "/".join(parts[:depth])
            if directory.casefold() in spellings and spellings[directory.casefold()] != directory:
                add("directory_case_collision", path, spellings[directory.casefold()])
            spellings[directory.casefold()] = directory
            if directory.casefold() in names:
                add("file_directory_collision", path, directory)
        if suspect_name(path):
            add("suspect_ordinal_or_hash_name", path)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            if path.endswith((".md", ".json")):
                add("invalid_utf8", path)
            continue
        if "\r" in text or text.startswith(chr(0xFEFF)):
            add("lf_utf8_required", path)
        count = len(text.splitlines())
        if count > 100:
            add("reference_line_limit", path, str(count))
        if path.endswith(".md"):
            texts[path] = text
            parsed[path] = markdown.inspect(text)
            for issue in parsed[path]["issues"]:
                add(issue["code"], path, {k: v for k, v in issue.items() if k != "code"})
            if not any(line.strip() and not line.startswith("#") for line in text.splitlines()):
                add("heading_only_fragment", path)

    def route_target(source: str, url: str) -> str | None:
        try:
            target, _, inside = resolve_link(source, url, files, root, folder)
            return target if inside else None
        except (ValueError, TypeError):
            return None

    graph: dict[str, list[str]] = {}
    for path, document in parsed.items():
        routes = markdown_routes(path, texts[path], route_target)
        for code, detail in repeats(routes) + run_together(texts[path], routes):
            add(code, path, detail)
        graph[path] = []
        for url in document["links"]:
            try:
                target, fragment, inside = resolve_link(path, url, files, root, folder)
            except (ValueError, TypeError) as exc:
                add("local_link", path, str(exc))
                continue
            if target and inside:
                graph[path].append(target)
                if fragment and target in parsed and fragment not in parsed[target]["anchors"]:
                    add("missing_fragment", path, url)
        if is_language_selector(path, files):
            add("language_selector", path)
    for path, data in files.items():
        if not path.endswith(".json"):
            continue
        try:
            value = loads(data.decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            add("catalog", path, str(exc))
            continue
        if not (isinstance(value, dict) and "topics" in value):
            if PurePosixPath(path).name == "topics.json":
                add("catalog", path, "Named topics catalog has no topics")
            continue
        try:
            destinations = catalog_check(path, value, files, folder)
        except (ValueError, UnicodeError, KeyError, TypeError, IndexError) as exc:
            add("catalog", path, str(exc))
            continue
        graph[path] = destinations
        for code, detail in repeats(catalog_routes(value, destinations), "topic"):
            add(code, path, detail)
    start = f"{folder}/INDEX.md"
    router = skill_router(root, files, folder)
    if start in files:
        pending = [start]
    elif router is not None:
        # A skill routes its references from SKILL.md, which sits beside the folder, so the walk starts at its links.
        start, pending = ROUTER, []
        for url in markdown.inspect(router)["links"]:
            try:
                target, fragment, inside = resolve_link(ROUTER, url, files, root, folder)
            except (ValueError, TypeError) as exc:
                add("local_link", ROUTER, str(exc))
                continue
            if target and inside:
                pending.append(target)
                if fragment and target in parsed and fragment not in parsed[target]["anchors"]:
                    add("missing_fragment", ROUTER, url)
    else:
        add("missing_index", start, "the folder's router; the project's router routes to it once")
        return found
    reached = set()
    while pending:
        path = pending.pop()
        if path not in reached:
            reached.add(path)
            pending.extend(graph.get(path, []))
    for path in parsed:
        if path not in reached:
            add("unreachable_reference", path, f"no route leads here from {start}")
    return found


def audit(root: Path, files: dict[str, bytes], empty: set[str], folder: str) -> tuple[dict, list[dict]]:
    """skill-drafting's quality audit over the folder. Its loader expects a skill, so this supplies the loaded files and
    a router page: a skill's own SKILL.md when it routes the folder, else an in-memory page that stands for the
    project's router. It captures the findings the audit would save."""
    texts = {path: data.decode("utf-8", errors="replace") for path, data in files.items() if path.endswith((".md", ".json"))}
    texts[ROUTER] = skill_router(root, files, folder) or ROUTER_TEXT.format(index=f"{folder}/INDEX.md")
    paths = set(files) | {ROUTER}
    folders = set(empty)
    for path in files:
        parent = PurePosixPath(path).parent
        while str(parent) != ".":
            folders.add(str(parent))
            parent = parent.parent
    captured: dict = {}
    load, save = quality.load, quality.save
    quality.load = lambda _root: (root, paths, folders, texts)
    quality.save = lambda _path, value: captured.update(value)
    try:
        report = quality.audit(root, out=root.parent / f".{root.name}-reference-audit-unused.json")
    finally:
        quality.load, quality.save = load, save
    found = []
    for item in captured.get("all_findings", []):
        path = "(project router)" if item["path"] == ROUTER else item["path"]
        found.append(finding(STEP_LINT[item["step"]], item["confidence"], item["code"], path, item.get("detail")))
    return report, found


def apply_dispositions(found: list[dict], files: dict[str, bytes], entries: list) -> tuple[list[dict], list[dict]]:
    accepted = []
    for item in entries:
        if not (isinstance(item, dict) and all(isinstance(item.get(key), str) for key in ("path", "code", "sha256", "reason"))):
            raise Refusal("Each disposition has path, code, sha256 and reason strings")
        if item["code"] not in WAIVABLE:
            raise Refusal(f"{item['code']} cannot be waived; only {', '.join(sorted(WAIVABLE))} can")
        if item["path"] not in files or digest(files[item["path"]]) != item["sha256"] or not item["reason"].strip():
            raise Refusal(f"Stale or unsupported disposition for {item['path']}")
        matches = [entry for entry in found if entry["path"] == item["path"] and entry["code"] == item["code"]]
        if not matches:
            raise Refusal(f"Disposition matches no current finding: {item['path']} {item['code']}")
        found = [entry for entry in found if entry not in matches]
        accepted.append(item)
    return found, accepted


def evaluate(root: Path, files: dict[str, bytes], empty: set[str], folder: str = "references", dispositions: list | None = None) -> dict:
    found = structural(root, files, empty, folder)
    report, audited = audit(root, files, empty, folder)
    found, accepted = apply_dispositions(found + audited, files, dispositions or [])
    return {"findings": found, "dispositions": accepted, "route_depth": report.get("route_depth", {}),
            "tokens_estimated": report.get("tokens_estimated", {}), "files": len(files),
            "not_proven": ["meaning that drifted during rewording", "facts that disagree with the source",
                           "examples that no longer work", "whether a page sits in the right group"]}


def emit(result: dict, lints: list[str]) -> int:
    failed = 0
    for lint in lints:
        mine = [item for item in result["findings"] if item["lint"] == lint]
        for item in sorted(mine, key=lambda entry: (entry["kind"] not in FAILING, entry["path"], entry["code"])):
            label = "FAILED" if item["kind"] in FAILING else item["kind"].upper()
            detail = item.get("detail")
            shown = json.dumps(detail, ensure_ascii=False) if isinstance(detail, (dict, list)) else (detail or "")
            print(f"{label:8} custom_lint_{lint}/{item['code']} [{item['kind']}]: {item['path']}" + (f": {shown}" if shown else ""))
        counts = Counter(item["kind"] for item in mine)
        lint_failed = sum(counts[kind] for kind in FAILING)
        failed += lint_failed
        print(f"SUMMARY  custom_lint_{lint} failed={lint_failed} review={counts['review']} warnings={counts['warning']}")
    if result["dispositions"]:
        print(f"WAIVED   {len(result['dispositions'])} finding(s) by reviewed disposition")
    return 1 if failed else 0


# Drift between the copies in drafting/ and skill-drafting.

def drift(skill_drafting: Path | None) -> int:
    sources = json.loads((HERE / "SOURCES.json").read_text(encoding="utf-8"))
    problems, checked = [], 0
    for item in sources["copied"]:
        local = HERE / item["file"]
        checked += 1
        if not local.is_file() or hashlib.sha256(local.read_bytes()).hexdigest() != item["sha256"]:
            problems.append(f"copy_changed: {item['file']} no longer matches the SHA-256 recorded when it was copied")
        if skill_drafting is not None:
            upstream = skill_drafting / item["from"]
            if not upstream.is_file():
                problems.append(f"upstream_missing: {item['from']}")
            elif hashlib.sha256(upstream.read_bytes()).hexdigest() != item["sha256"]:
                problems.append(f"upstream_changed: {item['from']}; copy it again and record its SHA-256")
    for item in sources["adapted"]:
        checked += 1
        if skill_drafting is not None:
            upstream = skill_drafting / item["from"]
            if not upstream.is_file():
                problems.append(f"upstream_missing: {item['from']}")
            elif hashlib.sha256(upstream.read_bytes()).hexdigest() != item["sha256"]:
                problems.append(f"upstream_changed: {item['from']}; review {item['file']} against it, then record its SHA-256")
    for problem in problems:
        print(f"FAILED   {problem}")
    scope = "copies and skill-drafting" if skill_drafting is not None else "copies only; pass --skill-drafting to compare upstream"
    print(f"SUMMARY  drift checked={checked} problems={len(problems)} ({scope})")
    return 1 if problems else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, help="the context root that holds references/")
    parser.add_argument("--references", default="references", help="the folder's path from the context root")
    parser.add_argument("--lint", action="append", choices=LINTS, help="a subject to run; repeat it, or leave it out for all")
    parser.add_argument("--dispositions", type=Path, help="a reviewed JSON list of findings that may be waived, kept outside references/")
    parser.add_argument("--report", type=Path, help="write every finding as JSON to this file, outside references/")
    parser.add_argument("--drift", action="store_true", help="compare the copies in drafting/ with SOURCES.json")
    parser.add_argument("--skill-drafting", type=Path, help="with --drift, the skill-drafting root to compare against")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print(f"FAILED   python_version: Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    if MISSING:
        print(f"FAILED   dependency: {MISSING} is not installed; install markdown-it-py from requirements.txt beside this script")
        return 2
    args = parse_args(argv)
    if args.drift:
        return drift(args.skill_drafting)
    if args.project_root is None:
        print("FAILED   arguments: pass --project-root or --drift")
        return 2
    try:
        root, files, empty = load_references(args.project_root, args.references.strip("/\\"))
        dispositions = []
        for path in (args.dispositions, args.report):
            if path is not None and Path(os.path.abspath(path)).is_relative_to(root / args.references):
                raise Refusal(f"{path} is inside the references folder; keep it in a work folder")
        if args.dispositions is not None:
            dispositions = loads(args.dispositions.read_text(encoding="utf-8"))
            if not isinstance(dispositions, list):
                raise Refusal("Dispositions must be a JSON list")
        result = evaluate(root, files, empty, args.references.strip("/\\"), dispositions)
    except (Refusal, OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"FAILED   refused: {exc}")
        return 2
    lints = args.lint or list(LINTS)
    if args.report is not None:
        args.report.write_bytes((json.dumps({**result, "lints": lints}, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    code = emit(result, lints)
    depth = result["route_depth"]
    if depth:
        print(f"ROUTES   depth max={depth.get('max')} deeper_than_4={depth.get('deeper_than_4')} not_routed={depth.get('content_not_routed')}")
    return code


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
