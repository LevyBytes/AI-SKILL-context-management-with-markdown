"""Cross-router waste and names damaged by generated routing."""
from collections import defaultdict
from pathlib import PurePosixPath
import re
from .quality_pages import glued_span
from .quality_routes import CODE_SHAPE, mangled


def useful(items):
    return [r for r in items if (r["trigger"].strip() or r.get("item"))
            and not r["target"].endswith(".json")]


def inspect_topology(routes, routers, parsed, index, add):
    groups = defaultdict(list)
    for route in routes:
        groups[route["source"]].append(route)
    router_set = set(routers)
    single = {}
    for source in routers:
        items = useful(groups[source])
        if PurePosixPath(source).name != "SKILL.md" and len(items) == 1:
            single[source] = items[0]["target"]
        stem = PurePosixPath(source).stem
        parts = stem.removeprefix("context-").split("-")
        middle = len(parts) // 2
        if len(parts) >= 2 and len(parts) % 2 == 0 and parts[:middle] == parts[middle:]:
            add("doubled_router_name", source, {"name": stem})
        prose, _, headings, _ = parsed[source]
        glued = sorted(n for n, line in prose + headings if glued_span(line))
        if glued:
            add("glued_code", source, {"lines": glued[:5]})
        targets = {r["target"] for r in items}
        for catalog in sorted({r["target"] for r in groups[source] if r["target"].endswith(".json")}):
            catalog_targets = {r["target"] for r in useful(groups[catalog])}
            if targets and targets == catalog_targets:
                add("catalog_repeats_router", catalog,
                    {"router": source, "targets": len(targets)})
    for source in sorted(single):
        target = single[source]
        if target in single:
            # One bounded finding per redundant edge, including cycles; no recursive graph walks.
            add("pass_through_chain", source,
                {"target": target, "next": single[target], "cycle": single[target] == source})
    for path in sorted(parsed):
        if PurePosixPath(path).name == ".md":
            add("empty_reference_name", path)
        if path in router_set:
            continue
        found = mangled(PurePosixPath(path).stem, index)
        if found:
            prose, blocks, headings, _ = parsed[path]
            local = "\n".join([line for _, line in prose + headings]
                              + [line for block in blocks for line in block["lines"]])
            if re.search(r"(?<!\w)" + re.escape(found[0]) + r"(?!\w)", local):
                add("squashed_identifier_filename", path, {"identifier": found[0], "text": found[1]},
                    "likely" if CODE_SHAPE.search(found[0]) else "review")
