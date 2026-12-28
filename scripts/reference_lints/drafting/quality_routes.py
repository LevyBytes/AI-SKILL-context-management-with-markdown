"""Collect every route once and find the ones that cost tokens without leading to useful content."""
import posixpath
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit
from .catalogs import resolve as resolve_catalog
from .markdown import PARSER
from .storage import loads
from .quality_pages import DEAD_ENDS

LINKED = re.compile(r"\[(?P<text>[^\]]+)\]\((?P<url>[^)\s]+)\)")
MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
TAG = re.compile(r"<[^>]+>")
WORDS = re.compile(r"[a-z0-9]+")
STOP = {"open", "when", "the", "a", "an", "of", "to", "for", "in", "on", "and", "or", "with", "by", "at", "from",
        "about", "looking", "up", "you", "your", "need", "needed", "working", "using", "reference", "references"}
IDENTIFIER = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b|\b[a-z]+[0-9]*(?:[A-Z][a-z0-9]+){2,}\b"
                        r"|\b[A-Z]{2,}[a-z]*(?:[A-Z][a-z0-9]+)+\b")
PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+[0-9]*|[0-9]+")
CODE_SHAPE = re.compile(r"[a-z][A-Z]|[0-9]|[A-Z]{2}")
CODE_TEXT = re.compile(r"```.*?```|`[^`\n]+`", re.S)
LOWER_NAME = re.compile(r"(?<![A-Za-z0-9_])[a-z][a-z0-9]{9,}(?![A-Za-z0-9_])")


def stem(word):
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def bag(text):
    return {stem(w) for w in WORDS.findall(text.lower())}


def route_line(line):
    """Trigger, link text and URL from a route line, with the link before or after its trigger, or a table row."""
    if line.startswith("|"):
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        link = next((LINKED.search(c) for c in reversed(cells) if LINKED.search(c)), None)
        trigger = next((c for c in cells if c.startswith("Open when")), "")
        return (trigger, link.group("text"), link.group("url")) if link else None
    line = TAG.sub("", line).strip()
    link = LINKED.search(line)
    if not link:
        return None
    rest = MARKER.sub("", line[:link.start()] + " " + line[link.end():]).strip(" .:-\u2013\u2014")
    return rest, link.group("text"), link.group("url")


def markdown_routes(source, text, paths):
    """Every rendered Markdown link, including multiple links per line and reference-style links."""
    lines, routes, listed = text.splitlines(), [], 0
    for token in PARSER.parse(text):
        if token.type in {"bullet_list_open", "ordered_list_open"}:
            listed += 1
        elif token.type in {"bullet_list_close", "ordered_list_close"}:
            listed -= 1
        elif token.type == "inline" and token.map is not None:
            number, active = token.map[0] + 1, None
            for child in token.children or []:
                if child.type in {"softbreak", "hardbreak"}:
                    number += 1
                elif child.type == "link_open":
                    active = {"url": child.attrGet("href"), "text": "", "line": number}
                elif child.type == "link_close" and active is not None:
                    url = urlsplit(active["url"])
                    line = lines[active["line"] - 1].strip()
                    found = route_line(line)
                    trigger = found[0] if found else MARKER.sub("", line)
                    if not url.scheme and not url.netloc and url.path:
                        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), unquote(url.path)))
                        if target in paths:
                            routes.append({"source": source, "line": active["line"], "trigger": trigger,
                                           "text": active["text"], "target": target,
                                           "item": bool(listed or line.startswith("|"))})
                    active = None
                elif active is not None and child.type in {"text", "code_inline"}:
                    active["text"] += child.content
    return routes


def collect(texts, paths, routers):
    """Markdown route lines, table rows and catalog topics, each resolved to an existing file."""
    routes = [route for source in routers for route in markdown_routes(source, texts[source], paths)]
    for source, text in texts.items():
        if not source.endswith(".json"):
            continue
        try:
            value = loads(text)
        except ValueError:
            continue
        if not isinstance(value, dict) or not isinstance(value.get("topics"), list):
            continue
        for number, item in enumerate(value["topics"], 1):
            try:
                target = resolve_catalog(source, item["file"], paths, value.get("owner"))
            except (ValueError, TypeError, KeyError):
                continue
            routes.append({"source": source, "topic_index": number, "trigger": str(item.get("summary", "")),
                           "text": str(item.get("topic", "")), "target": target})
    return routes


def identifier_index(texts, content):
    """Exact identifiers keyed by the spaced and squashed forms a slug-built title turns them into.

    Code-shaped identifiers (camel humps, digits, acronyms) also match when a slug kept some of their
    joins, as in two words for a four-part name; plain snake_case names and upper-case constants match
    squashed only, because their fully spaced form is ordinary English. A squashed form that code itself
    spells that way, such as a lower-case built-in name, is a real name and never matches."""
    spaced, shaped, plain, literal = {}, {}, {}, set()
    for path in content:
        for code_text in CODE_TEXT.findall(texts[path]):
            literal.update(LOWER_NAME.findall(code_text))
        for identifier in sorted(set(IDENTIFIER.findall(texts[path]))):
            parts = [p.lower() for p in PART.findall(identifier)]
            code = bool(CODE_SHAPE.search(identifier))
            if code and identifier != identifier.upper() and (len(parts) >= 3 or "_" in identifier):
                spaced.setdefault(" ".join(parts), identifier)
            if len("".join(parts)) >= 10:
                (shaped if code else plain).setdefault("".join(parts), (identifier, len(parts)))
    for name in literal:
        shaped.pop(name, None)
        plain.pop(name, None)
    return spaced, shaped, plain


def mangled(text, index):
    """The first identifier a slug flattened in this text. Code spans are exact, and a run of words counts
    only when every word is lower case or capitalized and only spaces join them, since slugs keep no
    acronyms, inner capitals or punctuation."""
    spaced, shaped, plain = index
    prose = re.sub(r"`[^`]*`", " ", text)
    found = list(re.finditer(r"[A-Za-z0-9]+", prose))
    words = [m.group().lower() if m.group() in (m.group().lower(), m.group().capitalize()) else None for m in found]
    for size in range(min(6, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            gram = words[start:start + size]
            if None in gram or any(not prose[found[i].end():found[i + 1].start()].isspace()
                                   for i in range(start, start + size - 1)):
                continue
            joined = "".join(gram)
            squashed = shaped.get(joined) or (plain.get(joined) if size == 1 else None)
            identifier = spaced.get(" ".join(gram)) or (squashed[0] if squashed and size < squashed[1] else None)
            if identifier and identifier not in text:
                return identifier, " ".join(gram)
    return None


def report_mangled(add, path, text, index, detail):
    found = mangled(text, index)
    if found:
        collapsed = len(WORDS.findall(found[1])) < len(PART.findall(found[0]))
        add("mangled_identifier", path, {**detail, "identifier": found[0], "text": found[1]},
            "likely" if CODE_SHAPE.search(found[0]) and collapsed else "review")


INDEX_NAMES = {"index.md", "reference-index.md", "readme.md"}
ROUTING_NAMES = INDEX_NAMES | {"skill.md"}


def inspect_routes(routes, junk, index, add, headings=None):
    """Route defects per source. A trigger restates its link when it adds no word beyond the link text, the
    source's own heading, and the words most of its sibling triggers share, such as a product name."""
    headings = headings or {}
    groups = defaultdict(list)
    for item in routes:
        groups[item["source"]].append(item)
    for source, items in groups.items():
        named = [r for r in items if r["trigger"].strip() and not r["target"].endswith(".json")]
        # A content page can be mostly links, such as a list of released APIs; its links are the documentation.
        # A catalog and a page with an "Open when" trigger always route.
        content = PurePosixPath(source).name.casefold() not in ROUTING_NAMES and not source.endswith(".json") \
            and not any("Open when" in r["trigger"] for r in items)
        navigable = [r for r in items if (r["trigger"].strip() or r.get("item"))
                     and not r["target"].endswith(".json")]
        repeats = Counter(r["target"] for r in items if not r["target"].endswith(".json"))
        for target, times in repeats.items():
            if times > 1:
                variants = {(r["trigger"], r["text"]) for r in items if r["target"] == target}
                add("duplicate_route", source, {"target": target, "routes": times},
                    "review" if content or len(variants) > 1 else None)
        targets = defaultdict(set)
        for r in named:
            targets[" ".join(WORDS.findall(r["trigger"].lower()))].add(r["target"])
        for trigger, where in targets.items():
            if len(where) > 1:
                add("duplicate_trigger", source, {"trigger": trigger, "targets": sorted(where)},
                    "review" if content else None)
        bags = [bag(r["trigger"]) for r in named]
        shared = Counter(w for words in bags for w in words)
        common = {w for w, c in shared.items() if len(named) >= 2 and c * 5 >= len(named) * 3}
        common |= bag(headings.get(source, ""))
        restating = [r for r, words in zip(named, bags) if not words - STOP - common - bag(r["text"])]
        if restating:
            add("trigger_restates_title", source, {"routes": len(named), "restating": len(restating),
                                                   "example": restating[0]["trigger"][:120]},
                "review" if content else None)
        titles = [r["text"].casefold() for r in named]
        if source.endswith(".md") and len(titles) >= 6 and titles == sorted(titles):
            add("alphabetical_routes", source, {"routes": len(titles)})
        if source.endswith(".md") and PurePosixPath(source).name != "SKILL.md" and 0 < len(navigable) <= 2:
            add("pass_through_router", source, {"routes": len(navigable), "targets": [r["target"] for r in navigable]},
                "likely" if len(navigable) == 1 else "review")
        for r in items:
            location = {"topic_index": r["topic_index"]} if "topic_index" in r else {"line": r["line"]}
            if junk.get(r["target"]) in DEAD_ENDS:
                reason = junk[r["target"]]
                add("route_to_junk", source, {**location, "target": r["target"], "reason": reason})
            report_mangled(add, source, r["text"] + " " + r["trigger"], index, location)


def depths(routes, start="SKILL.md"):
    graph = defaultdict(set)
    for r in routes:
        graph[r["source"]].add(r["target"])
    depth, frontier = {start: 0}, [start]
    while frontier:
        following = []
        for node in frontier:
            for target in graph[node]:
                if target not in depth:
                    depth[target] = depth[node] + 1
                    following.append(target)
        frontier = following
    return depth
