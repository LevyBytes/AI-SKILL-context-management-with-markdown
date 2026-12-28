#!/usr/bin/env python3
"""Lints for a project's references/ folder, built on skill-drafting's checkers, which drafting/ holds byte for byte.

Each custom_lint_<subject>.py script runs one subject: paths, units, routes, catalog, extraction or wording. This module
loads the folder, runs the structural checks and the reference quality audit once, and sorts every finding into the
lint for its subject. It reads files and writes only the --report file named outside the references folder, or the
self-test's sample files under --work.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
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
    quality.load = lambda _root, _proposal=None: (root, paths, folders, texts)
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


# Self-test over in-memory and on-disk fixtures.

PAGE = (
    "# {title}\n\n"
    "{subject} is documented here for the project's own version, so later sessions read this page instead of fetching it"
    " again. The page keeps the upstream wording for each option it lists. Each option names its type and its default."
    " An example follows the options, and the attribution closes the page.\n\n"
    "```python\nvalue = {name}(\"setting\")\nprint(value)\n```\n\n"
    "Source: https://example.org/{name}, version 1.2, retrieved 2026-11-25, license CC BY 4.0.\n"
)


def clean_tree() -> dict[str, bytes]:
    pages = {
        "references/INDEX.md": (
            "# Project references\n\n"
            "Outside technical documentation for the languages, libraries and formats this project uses, kept at the versions it pins.\n\n"
            "- Open when writing or reviewing the project's Python code, its type hints or its package build. [Python](python/INDEX.md)\n"
            "- Open when reading or changing the project's TOML configuration files and their value types. [TOML](toml.md)\n"
            "- Open when searching every kept page by topic name or keyword. [Topic catalog](topics.json)\n"
        ),
        "references/python/INDEX.md": (
            "# Python\n\n"
            "Python documentation for the interpreter version the project pins, grouped by the task it serves.\n\n"
            "- Open when annotating functions, classes and variables and checking those annotations. [Type hints](type-hints.md)\n"
            "- Open when building, versioning or publishing the package from its pyproject file. [Packaging](packaging.md)\n"
            "- Open when choosing how the project's scripts read files, paths and environment settings. [File access](file-access.md)\n"
        ),
        "references/python/type-hints.md": PAGE.format(title="Type hints", subject="Annotation syntax", name="annotate"),
        "references/python/packaging.md": PAGE.format(title="Packaging", subject="The package build", name="build"),
        "references/python/file-access.md": PAGE.format(title="File access", subject="Path handling", name="open_path"),
        "references/toml.md": PAGE.format(title="TOML", subject="The configuration format", name="parse_toml"),
    }
    catalog = {"schema_version": 1, "owner": ".", "topics": [
        {"topic": "Python", "file": "references/python/INDEX.md", "summary": "Open when writing or reviewing the project's Python code.", "keywords": ["python"]},
        {"topic": "Type hints", "file": "references/python/type-hints.md", "summary": "Open when annotating Python code with types.", "keywords": ["typing"]},
        {"topic": "Packaging", "file": "references/python/packaging.md", "summary": "Open when building the Python package.", "keywords": ["pyproject"]},
        {"topic": "File access", "file": "references/python/file-access.md", "summary": "Open when reading files and paths from Python.", "keywords": ["pathlib"]},
        {"topic": "TOML", "file": "references/toml.md", "summary": "Open when reading or writing TOML configuration.", "keywords": ["toml"]},
    ]}
    files = {path: text.encode("utf-8") for path, text in pages.items()}
    files["references/topics.json"] = (json.dumps(catalog, indent=2) + "\n").encode("utf-8")
    return files


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="reference-lints-", dir=work))
    root = temporary / "project"
    root.mkdir()
    results: list[tuple[str, bool, str]] = []

    def failing(files: dict[str, bytes], empty: set[str] | None = None, dispositions: list | None = None) -> set[tuple[str, str]]:
        result = evaluate(root, files, empty or set(), "references", dispositions)
        return {(item["lint"], item["code"]) for item in result["findings"] if item["kind"] in FAILING}

    def expect(name: str, change, wanted: tuple[str, str]) -> None:
        files = clean_tree()
        change(files)
        observed = failing(files)
        ok = wanted in observed
        results.append((name, ok, f"custom_lint_{wanted[0]} reports {wanted[1]}" if ok else f"expected {wanted}, observed {sorted(observed)}"))

    def edit(path: str, old: str, new: str):
        def change(files: dict[str, bytes]) -> None:
            text = files[path].decode("utf-8")
            assert old in text, (path, old)
            files[path] = text.replace(old, new, 1).encode("utf-8")
        return change

    try:
        observed = failing(clean_tree())
        results.append(("clean_tree", not observed, "a correct tree passes every lint" if not observed else f"observed {sorted(observed)}"))
        long_name = "references/python/" + "a" * 62 + ".md"
        expect("filename_limit", lambda f: f.update({long_name: f.pop("references/python/packaging.md")}), ("paths", "filename_limit"))
        expect("repeated_ancestor", lambda f: f.update({"references/python/pythons/typing.md": f["references/python/type-hints.md"]}), ("paths", "repeated_ancestor"))
        expect("case_collision", lambda f: f.update({"references/python/Type-hints.md": f["references/python/type-hints.md"]}), ("paths", "case_collision"))
        expect("suspect_name", lambda f: f.update({"references/python/packaging-2.md": f["references/python/packaging.md"]}), ("paths", "suspect_ordinal_or_hash_name"))
        coded = not suspect_name("references/python/http-error-404.md") and suspect_name("references/python/status-306.md")
        results.append(("approved_code_number", coded, "an HTTP status code may end a name; an unused code may not" if coded else "approved code numbers are not applied"))
        expect("line_limit", edit("references/toml.md", "# TOML\n", "# TOML\n" + "\nA line of upstream wording.\n" * 60), ("units", "reference_line_limit"))
        expect("crlf", edit("references/toml.md", "# TOML\n", "# TOML\r\n"), ("units", "lf_utf8_required"))
        expect("byte_order_mark", lambda f: f.update({"references/toml.md": b"\xef\xbb\xbf" + f["references/toml.md"]}), ("units", "lf_utf8_required"))
        expect("unclosed_fence", edit("references/toml.md", "print(value)\n```\n", "print(value)\n"), ("units", "unclosed_fence"))
        expect("heading_only", lambda f: f.update({"references/python/file-access.md": b"# File access\n\n## Paths\n"}), ("units", "heading_only_fragment"))
        expect("multiple_titles", edit("references/toml.md", "Source:", "# Another title\n\nSource:"), ("units", "multiple_titles"))
        expect("duplicate_trigger", edit("references/python/INDEX.md", "Open when choosing how the project's scripts read files, paths and environment settings.", "Open when building, versioning or publishing the package from its pyproject file."), ("routes", "duplicate_route_trigger"))
        expect("duplicate_target", edit("references/python/INDEX.md", "[File access](file-access.md)", "[File access](packaging.md)"), ("routes", "duplicate_route_target"))
        expect("route_rendering", edit("references/python/INDEX.md", "- Open when annotating", "<a id=\"types\"></a> - Open when annotating"), ("routes", "route_line_rendering"))
        expect("missing_target", edit("references/python/INDEX.md", "(file-access.md)", "(file-reading.md)"), ("routes", "local_link"))
        expect("missing_fragment", edit("references/python/INDEX.md", "(file-access.md)", "(file-access.md#nowhere)"), ("routes", "missing_fragment"))
        expect("unreachable", lambda f: f.update({"references/python/orphan.md": f["references/python/type-hints.md"]}), ("routes", "unreachable_reference"))
        expect("missing_index", lambda f: f.pop("references/INDEX.md"), ("routes", "missing_index"))
        expect("pass_through", lambda f: f.update({"references/python/INDEX.md": b"# Python\n\n- Open when annotating Python functions, classes and variables. [Type hints](type-hints.md)\n"}), ("routes", "pass_through_router"))
        expect("catalog_trigger", edit("references/topics.json", "\"Open when building the Python package.\"", "\"Building the Python package.\""), ("catalog", "catalog"))
        expect("catalog_duplicate", edit("references/topics.json", "\"Open when building the Python package.\"", "\"Open when annotating Python code with types.\""), ("catalog", "duplicate_route_trigger"))

        def selector(files: dict[str, bytes]) -> None:
            files["references/languages.md"] = b"# Reference language selection\n\nOpen when you need a language version of references other than English. No translations exist yet; every page is in English.\n"
        expect("catalog_selector", selector, ("catalog", "catalog"))
        expect("selector_anywhere", lambda f: f.update({"references/python/languages.md": b"# Reference language selection\n\nEvery page is in English.\n"}), ("routes", "language_selector"))
        mojibake = "".join(map(chr, (0xE2, 0x20AC, 0x2122)))
        expect("encoding_damage", edit("references/toml.md", "The page keeps", f"The page{mojibake}s keeps"), ("extraction", "encoding_damage"))
        expect("em_dash", edit("references/toml.md", "The page keeps", f"The page {chr(0x2014)} keeps"), ("wording", "em_dash"))

        def waived() -> str:
            files = clean_tree()
            files["references/python/packaging-2.md"] = files["references/python/packaging.md"]
            files["references/python/INDEX.md"] += b"- Open when comparing the second packaging page with the first. [Packaging, second page](packaging-2.md)\n"
            entry = {"path": "references/python/packaging-2.md", "code": "suspect_ordinal_or_hash_name",
                     "sha256": digest(files["references/python/packaging-2.md"]), "reason": "a reviewed second edition page"}
            assert ("paths", "suspect_ordinal_or_hash_name") not in failing(files, dispositions=[entry])
            try:
                failing(files, dispositions=[{**entry, "code": "reference_line_limit"}])
            except Refusal:
                return "a reviewed disposition waives a suspect name; a hard limit cannot be waived"
            raise AssertionError("a hard limit was waived")

        def external_link() -> str:
            (root / "docs").mkdir(exist_ok=True)
            (root / "docs" / "FEATURES.md").write_text("# Features\n", encoding="utf-8", newline="\n")
            files = clean_tree()
            files["references/toml.md"] += b"\nThe project's own use is in [the features index](../docs/FEATURES.md).\n"
            assert ("routes", "local_link") not in failing(files)
            files["references/toml.md"] += b"\nAnd [a missing page](../docs/MISSING.md).\n"
            assert ("routes", "local_link") in failing(files)
            return "a link to an existing project document outside references/ resolves; a missing one fails"

        def disk_and_cli() -> str:
            for path, data in clean_tree().items():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            loaded_root, files, empty = load_references(root, "references")
            assert set(files) == set(clean_tree()) and not empty
            script = HERE / "custom_lint_routes.py"
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            ok = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--project-root", str(root)],
                                capture_output=True, text=True, env=env, creationflags=flags)
            assert ok.returncode == 0 and "SUMMARY  custom_lint_routes failed=0" in ok.stdout, ok.stdout + ok.stderr
            (root / "references" / "python" / "orphan.md").write_bytes(clean_tree()["references/toml.md"])
            bad = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--project-root", str(root)],
                                 capture_output=True, text=True, env=env, creationflags=flags)
            assert bad.returncode == 1 and "unreachable_reference" in bad.stdout, bad.stdout + bad.stderr
            missing = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--project-root", str(temporary / "none")],
                                     capture_output=True, text=True, env=env, creationflags=flags)
            assert missing.returncode == 2, missing.stdout + missing.stderr
            return "loads a tree from disk; the routes lint exits 0 clean, 1 with a finding and 2 without a references folder"

        def link_refused() -> str:
            outside = temporary / "outside"
            outside.mkdir()
            link = root / "references" / "linked"
            try:
                if os.name == "nt":
                    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True,
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
                else:
                    link.symlink_to(outside, target_is_directory=True)
                    made = True
            except OSError:
                made = False
            if not made:
                return "SKIPPED: this platform could not create a junction or symlink without privilege"
            try:
                load_references(root, "references")
            except Refusal:
                return "a junction or symlink inside references/ is refused"
            finally:
                os.rmdir(link) if os.name == "nt" else link.unlink()
            raise AssertionError("a linked folder was loaded")

        def drift_check() -> str:
            copy_root = temporary / "drift"
            shutil.copytree(HERE, copy_root / "reference_lints", ignore=shutil.ignore_patterns("__pycache__"))
            upstream = temporary / "skill-drafting"
            sources = json.loads((HERE / "SOURCES.json").read_text(encoding="utf-8"))
            for item in sources["copied"]:
                target = upstream / item["from"]
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(HERE / item["file"], target)
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            command = [sys.executable, "-X", "utf8", "-I", "-B", str(copy_root / "reference_lints" / "references_core.py"), "--drift"]
            local = subprocess.run(command, capture_output=True, text=True, env=env, creationflags=flags)
            assert local.returncode == 0, local.stdout + local.stderr
            first = sources["copied"][0]
            (upstream / first["from"]).write_bytes((upstream / first["from"]).read_bytes() + b"\n")
            changed = subprocess.run(command + ["--skill-drafting", str(upstream)], capture_output=True, text=True, env=env, creationflags=flags)
            assert changed.returncode == 1 and "upstream_changed" in changed.stdout, changed.stdout
            (copy_root / "reference_lints" / first["file"]).write_bytes(b"# edited\n")
            edited = subprocess.run(command, capture_output=True, text=True, env=env, creationflags=flags)
            assert edited.returncode == 1 and "copy_changed" in edited.stdout, edited.stdout
            return "reports an edited copy and a changed skill-drafting source"

        def skill_router_check() -> str:
            files = clean_tree()
            files.pop("references/INDEX.md")
            assert ("routes", "missing_index") in failing(files), "a project folder without INDEX.md passed"
            (root / ROUTER).write_text(
                "---\nname: sample-skill\ndescription: Use when testing the route lint on a skill.\n---\n\n# Sample skill\n\n"
                "- Open when writing or reviewing the project's Python code. [Python](references/python/INDEX.md)\n"
                "- Open when reading or changing the TOML configuration files. [TOML](references/toml.md)\n"
                "- Open when searching every kept page by topic name or keyword. [Topic catalog](references/topics.json)\n",
                encoding="utf-8", newline="\n")
            try:
                observed = failing(files)
                assert not observed, f"a skill routed from SKILL.md failed: {sorted(observed)}"
                files["references/python/orphan.md"] = files["references/python/type-hints.md"]
                result = evaluate(root, files, set(), "references")
                assert any(item["code"] == "unreachable_reference" and "SKILL.md" in str(item.get("detail", ""))
                           for item in result["findings"]), "a page SKILL.md does not reach was not reported"
            finally:
                (root / ROUTER).unlink()
            return "a project folder without INDEX.md fails; a skill's folder routes from SKILL.md, and a page it does not reach is reported"

        for name, test in (("dispositions", waived), ("outside_link", external_link), ("skill_router", skill_router_check),
                           ("disk_and_cli", disk_and_cli), ("link_refused", link_refused), ("drift", drift_check)):
            try:
                detail = test()
                results.append((name, True, detail))
            except Exception as exc:  # each check reports on its own
                results.append((name, False, f"{type(exc).__name__}: {exc}"))
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    for name, passed, detail in results:
        label = "SKIPPED" if passed and detail.startswith("SKIPPED") else ("PASSED" if passed else "FAILED")
        print(f"{label:8} {name}: {detail}")
    failed = sum(not passed for _, passed, _ in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, help="the context root that holds references/")
    parser.add_argument("--references", default="references", help="the folder's path from the context root")
    parser.add_argument("--lint", action="append", choices=LINTS, help="a subject to run; repeat it, or leave it out for all")
    parser.add_argument("--dispositions", type=Path, help="a reviewed JSON list of findings that may be waived, kept outside references/")
    parser.add_argument("--report", type=Path, help="write every finding as JSON to this file, outside references/")
    parser.add_argument("--drift", action="store_true", help="compare the copies in drafting/ with SOURCES.json")
    parser.add_argument("--skill-drafting", type=Path, help="with --drift, the skill-drafting root to compare against")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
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
    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --self-test needs --work, an approved folder for its sample files")
            return 2
        return run_self_test(args.work)
    if args.project_root is None:
        print("FAILED   arguments: pass --project-root, --drift or --self-test --work <folder>")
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
