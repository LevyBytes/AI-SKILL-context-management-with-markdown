"""Each route in one routing file has its own trigger sentence and its own target file.

A route line is a Markdown line outside code fences that holds an "Open when" sentence and at least one
local link to a file in the package. Catalog routes are topics.json entries. Within one file, a trigger
sentence on more than one route, or a target file linked from more than one route, is a hard failure.
Each Markdown route line must also render on its own line, with no surrounding text joining it.
"""
import re
from collections import defaultdict
from urllib.parse import urlsplit

LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
ANCHOR_TAG = re.compile(r"</?a\b[^>]*>", re.I)
FENCE = re.compile(r"^\s*(```|~~~)")
OPEN = "Open when "
OPEN_ENDING = {"a", "an", "the", "to", "for", "of", "on", "in", "with", "and", "or", "about", "from", "by",
               "as", "at", "into"}


def fold(text):
    """Spacing folded and trailing punctuation dropped. Case and inner punctuation stay significant, so the
    options -b and -B, and the languages C and C++, remain distinct."""
    return " ".join(text.split()).rstrip(" .:;,-")


def trigger(line):
    """The route's "Open when" sentence. Text before the line's last link is the sentence when it is complete:
    it ends with a period or colon, or it names something after the verb and does not end on an article or
    preposition. Otherwise, as in "Open when checking [Database tokens](tokens.md).", the link text completes
    the sentence and stays in it."""
    plain, position, last = "", 0, None
    for match in LINK.finditer(line):
        plain += line[position:match.start()]
        last = len(plain)
        plain += match.group(1)
        position = match.end()
    plain += line[position:]
    start = plain.find(OPEN)
    if start < 0:
        return ""
    if last is not None and last > start:
        before = plain[start:last].strip()
        words = before.rstrip(" .:;,-").split()
        if before.endswith((".", ":")) or (len(words) >= 4 and words[-1].casefold() not in OPEN_ENDING):
            return fold(before)
    return fold(plain[start:])


def markdown_routes(source, text, resolve):
    """(line number, folded trigger, target files, {target file: linked fragments}) for each route line;
    resolve(source, url) returns a package path or None. A link without a fragment adds ""."""
    routes, fenced = [], False
    for number, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced or OPEN not in line:
            continue
        line = ANCHOR_TAG.sub("", line)
        sections = defaultdict(set)
        for match in LINK.finditer(line):
            url = match.group(2)
            if urlsplit(url).scheme or url.startswith("#"):
                continue
            target = resolve(source, url)
            if target:
                sections[target].add(urlsplit(url).fragment)
        if sections:
            routes.append((number, trigger(line), set(sections), dict(sections)))
    return routes


SECTION_ADVICE = ("; these lines link sections of one page: keep one route to the page and list each section link as a"
                  " nested item under it, keeping its anchor")


def repeats(routes, unit="line"):
    """duplicate_route_trigger and duplicate_route_target details for one routing file. Routes are
    (number, trigger, targets) or, from markdown_routes, (number, trigger, targets, fragments by target)."""
    by_trigger, by_target, fragments = defaultdict(list), defaultdict(list), defaultdict(set)
    for number, text, targets, *rest in routes:
        if text:
            by_trigger[text].append(number)
        for target in targets:
            by_target[target].append(number)
            fragments[target] |= rest[0].get(target, set()) if rest else set()
    found = []
    for text, where in by_trigger.items():
        if len(where) > 1:
            found.append(("duplicate_route_trigger", f"{unit}s {where}: {text}"))
    for target, where in by_target.items():
        if len(where) > 1:
            advice = SECTION_ADVICE if fragments[target] - {""} else ""
            found.append(("duplicate_route_target", f"{unit}s {where}: {target}{advice}"))
    return found


LIST_ITEM = re.compile(r"^([ \t]*)([-*+]|(\d{1,9})[.)])([ \t]+)\S")
ANCHORS_FIRST = re.compile(r"^[ \t]*(?:<a\b[^>]*>\s*</a>[ \t]*)+(?:[-*+]|\d{1,9}[.)])[ \t]", re.I)
ANCHOR_ONLY = re.compile(r"^[ \t]*(?:<a\b[^>]*>\s*</a>[ \t]*)+$", re.I)
HEADING = re.compile(r"^ {0,3}#{1,6}(\s|$)")
RULE = re.compile(r"^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}|=+[ \t]*)$")
TABLE_OR_QUOTE = re.compile(r"^[ \t]*[|>]")
HTML_BLOCK = re.compile(r"^ {0,3}(?:<!--|</?(?:address|article|aside|blockquote|details|dialog|div|dl|fieldset|"
                        r"figcaption|figure|footer|form|h[1-6]|header|hr|li|main|nav|ol|p|section|summary|table|"
                        r"tbody|td|tfoot|th|thead|tr|ul)\b)", re.I)
RENDERING = {
    "anchors": "anchor tags sit before the list marker, so the line is plain text, not a list item; put the marker"
               " first, as in - <a id=\"name\"></a> [Page](page.md)",
    "joins": "the line continues the previous line's paragraph or list item; write it as a list item or put a blank"
             " line before it",
    "continued": "the next line's text renders on the same line as this route; make that text a nested list item or"
                 " put a blank line after the route",
}


def _boundary(line):
    """A line that ends or starts a block, so a paragraph cannot run across it."""
    return (not line.strip() or FENCE.match(line) or HEADING.match(line) or RULE.match(line)
            or TABLE_OR_QUOTE.match(line) or HTML_BLOCK.match(line))


def run_together(text, routes):
    """route_line_rendering details for one Markdown file: each route line must render on its own line, as a
    list item, a table row or a blank-separated paragraph, and no following text may join it."""
    lines, found = text.splitlines(), defaultdict(list)
    for number, *_ in routes:
        index, line = number - 1, lines[number - 1]
        if TABLE_OR_QUOTE.match(line):
            continue
        item = LIST_ITEM.match(line)
        if ANCHORS_FIRST.match(line):
            found["anchors"].append(number)
        elif not item or (item.group(3) and item.group(3) != "1"):
            previous = index - 1
            while previous >= 0 and ANCHOR_ONLY.match(lines[previous]):
                previous -= 1
            # A later ordered item after another item continues its list; any other text before the route joins it.
            if previous >= 0 and not _boundary(lines[previous]) and not (item and LIST_ITEM.match(lines[previous])):
                found["joins"].append(number)
        following = index + 1
        while following < len(lines) and ANCHOR_ONLY.match(lines[following]):
            following += 1
        if following < len(lines) and not _boundary(lines[following]) and not LIST_ITEM.match(lines[following]):
            found["continued"].append(number)
    return [("route_line_rendering", f"lines {where}: {RENDERING[kind]}") for kind, where in found.items()]


def catalog_routes(value, destinations):
    """Catalog entries as routes: (topic number, folded summary, {resolved file})."""
    return [(number, fold(item["summary"]), {target})
            for number, (item, target) in enumerate(zip(value["topics"], destinations), 1)]
