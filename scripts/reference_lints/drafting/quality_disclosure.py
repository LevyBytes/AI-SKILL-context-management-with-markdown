"""Review source-only guide destinations and redundant single-overview landings."""
from collections import defaultdict
from pathlib import PurePosixPath
import re
from .markdown import PARSER
from .quality_navigation import inspect as inspect_navigation

GUIDE = re.compile(r"\b(?:guide|manual|documentation)\b", re.I)
SOURCE = re.compile(r"\b(?:source|origins?|provenance|licens\w*|contribut\w*|repository|history)\b", re.I)
INSTRUCTION = re.compile(r"(?:[,;:]|\band)\s+(?:but\s+)?(?:then\s+)?(?:set|choose|select|run|call|configure|enable|disable|"
                         r"connect|open|save|write|read|use|install|start|stop|pass|send)\b", re.I)
META = re.compile(r"^(?:(?:Community )?(?:documentation|docs) for .+ (?:kept|hosted|maintained) .+"
                  r"|These community[- ]maintained (?:docs|documentation) (?:provide|host) .+"
                  r"|(?:Its|The) starting point was .+|(?:This|The) repository (?:contains|hosts) .+"
                  r"|(?:This|The) repo (?:contains|hosts) .+|(?:It|This guide) (?:was|is) based on "
                  r"[^;:]*(?:guide|manual|documentation|specification)[^;:]*)$", re.I)


def metadata_only(parsed, text):
    prose, blocks, headings, _ = parsed
    if not headings or not GUIDE.search(headings[0][1]) or SOURCE.search(headings[0][1]) or blocks:
        return False
    if any(child.type in {"link_open", "code_inline", "image"} for token in PARSER.parse(text)
           for child in token.children or []):
        return False
    body = [line for _, line in prose]
    if any(INSTRUCTION.search(line) for line in body):
        return False
    sentences = [s for line in body for s in re.split(r"(?<=[.!?])\s+", line)]
    return bool(sentences) and all(META.fullmatch(s) for s in sentences)


def inspect(parsed, texts, paths, routers, routes, add):
    groups, incoming, children, folders = defaultdict(list), defaultdict(list), defaultdict(set), set()
    for route in routes:
        groups[route["source"]].append(route)
        incoming[route["target"]].append(route)
    for path in paths:
        name = PurePosixPath(path)
        children[str(name.parent)].add(path)
        folders.update(str(parent) for parent in name.parents)
    parents = {str(PurePosixPath(folder).parent) for folder in folders if folder != "."}
    for path in sorted(parsed):
        inspect_navigation(path, parsed[path], texts[path], add)
        if not metadata_only(parsed[path], texts[path]):
            continue
        promises = [r for r in incoming[path] if GUIDE.search(r["text"] + " " + r["trigger"])
                    and not SOURCE.search(r["text"] + " " + r["trigger"])]
        if not promises:
            continue
        add("guide_metadata_only", path, {"incoming_guide_routes": len(promises),
                                          "lines": [n for n, _ in parsed[path][0]]})
        for route in promises:
            location = {k: route[k] for k in ("line", "topic_index") if k in route}
            add("route_to_guide_metadata", route["source"], {**location, "target": path})
    for source in sorted(routers):
        name = PurePosixPath(source)
        if name.name.casefold() not in {"index.md", "reference-index.md"}:
            continue
        items = [r for r in groups[source] if not r["target"].endswith(".json")]
        targets = {r["target"] for r in items}
        if len(targets) != 1:
            continue
        target = next(iter(targets))
        topic = PurePosixPath(target)
        overview = topic.name == "overview.md" or topic.name.startswith("overview-")
        if topic.parent != name.parent or not overview or target in routers:
            continue
        if not topic.name.endswith(".md") or target not in parsed:
            continue
        catalogs = {r["target"] for r in groups[source] if r["target"].endswith(".json")}
        allowed = {source, target} | catalogs
        if children[str(name.parent)] - allowed or str(name.parent) in parents:
            continue
        if any({r["target"] for r in groups[c]} != targets
               for c in catalogs):
            continue
        add("redundant_topic_landing", source, {"target": target, "catalogs": sorted(catalogs),
                                                "repair": "Put the complete topic at its landing; preserve callers."})
