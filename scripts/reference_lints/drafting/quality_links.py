"""Find links that extraction lost or pointed at a general page; neither needs the source to see."""
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from itertools import accumulate
from markdown_it import MarkdownIt, rules_inline

NAME = r"[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*|\w+(?:::\w+)+"
# Cheap test on the page text before it is parsed.
CANDIDATE = re.compile(r"\[(?:`|(?:" + NAME + r")\])")
OPEN = re.compile(r"\[(?:\x00(\d+)\x00|(" + NAME + r"))\]")
# An escaped bracket is text the writer meant; this private character stands for it in the parsed text.
MARK = "\ue000"
# Beside these a bracket is a usage line, an optional argument, an array or an attribute.
USAGE = set("()[],=" + MARK)
# Text inside these HTML elements is a link or code already.
HTML_TAG = re.compile(r"<(/?)(a|code|kbd|pre|samp)\b", re.I)
EXTERNAL = re.compile(r"(?:https?:)?//[^#]+$", re.I)
CATCH_ALL = 5


def positioned(rule):
    """The parser rule, which also records where in the paragraph's source the token it adds ends."""
    def run(state, silent):
        count = len(state.tokens)
        done = rule(state, silent)
        if done and len(state.tokens) > count:
            state.tokens[-1].meta["end"] = state.pos
        return done
    return run


def escaped(state, silent):
    """The parser rule for a backslash, which also marks a bracket it escapes."""
    count = len(state.tokens)
    done = rules_inline.escape(state, silent)
    if done and len(state.tokens) > count and state.tokens[-1].content in ("[", "]"):
        state.tokens[-1].content = MARK
    return done


READER = MarkdownIt("commonmark", {"html": True}).enable("table")
for title, original in (("backticks", rules_inline.backtick), ("link", rules_inline.link),
                        ("image", rules_inline.image), ("html_inline", rules_inline.html_inline)):
    READER.inline.ruler.at(title, positioned(original))
READER.inline.ruler.at("escape", escaped)


def enclosed(children):
    """For each inline token, how many closed HTML link or code elements it is inside. An unclosed tag hides nothing."""
    change, opened = [0] * (len(children) + 1), defaultdict(list)
    for index, child in enumerate(children):
        tag = HTML_TAG.match(child.content) if child.type == "html_inline" else None
        if tag and not tag[1]:
            opened[tag[2].casefold()].append((index, tag[2].casefold() != "a" or re.search(r"\shref\s*=", child.content, re.I)))
        elif tag and opened[tag[2].casefold()]:
            start, counts = opened[tag[2].casefold()].pop()
            if counts:
                change[start] += 1
                change[index] -= 1
    return list(accumulate(change))


def scan(text):
    """Bracketed code names that render as plain text, as (line, name), without those in headings and code, and
    external links whose whole label is one code span, as (line, name, address). The parser has already turned a
    bracket with a target or a definition into a link."""
    lost, links = [], []
    tokens = READER.parse(text)
    for index, token in enumerate(tokens):
        if token.type != "inline" or token.map is None:
            continue
        children, first = token.children or [], token.map[0] + 1
        breaks = [at for at, letter in enumerate(token.content) if letter == "\n"]
        inside, number, linked = enclosed(children), first, 0
        # flat is the text a reader sees with each code span as a numbered mark; starts and lines say which line it is on.
        flat, length, spans, starts, lines = [], 0, [], [0], [first]
        for at, child in enumerate(children):
            piece = ""
            if child.type == "link_open":
                linked += 1
                address = child.attrGet("href") or ""
                if [c.type for c in children[at + 1:at + 3]] == ["code_inline", "link_close"] and EXTERNAL.match(address):
                    links.append((number, children[at + 1].content.strip(), address))
            elif child.type == "link_close":
                linked -= 1
                piece = "\x01"
            elif child.type in {"softbreak", "hardbreak"}:
                piece = "\n"
            elif not linked and not inside[at]:
                if child.type == "code_inline":
                    spans.append(child.content)
                    piece = f"\x00{len(spans) - 1}\x00"
                else:
                    piece = child.content if child.type == "text" else "\x01"
            flat.append(piece)
            length += len(piece)
            now = number + 1 if piece == "\n" else first + bisect_left(breaks, child.meta["end"]) if "end" in child.meta else number
            if now != number:
                number = now
                starts.append(length)
                lines.append(number)
        if index and tokens[index - 1].type == "heading_open":
            continue
        flat = "".join(flat)
        for match in OPEN.finditer(flat):
            before = flat[max(0, match.start() - 1):match.start()]
            around = before + flat[match.end():match.end() + 1]
            # Straight after a name or a code span the bracket is a subscript or a type argument.
            subscript = before == "\x00" or before == "_" or before.isalnum()
            if not set(around) & USAGE and not subscript:
                lost.append((lines[bisect_right(starts, match.start()) - 1], match[2] or f"`{spans[int(match[1])]}`"))
    return lost, links


def inspect(parsed, texts, add):
    """parsed names the Markdown pages; texts holds their texts."""
    targets = defaultdict(lambda: defaultdict(list))
    for path in sorted(parsed):
        if not CANDIDATE.search(texts[path]):
            continue
        lost, links = scan(texts[path])
        if lost:
            add("unresolved_bracket", path, {"count": len(lost), "lines": [n for n, _ in lost][:5],
                                             "names": sorted({name for _, name in lost})[:5]})
        for number, name, target in links:
            targets[target][name].append((path, number))
    for target, names in sorted(targets.items()):
        if len(names) >= CATCH_ALL:
            places = sorted(place for found in names.values() for place in found)
            pages = sorted({path for path, _ in places})
            add("catch_all_external_url", pages[0], {"target": target, "names": len(names), "links": len(places),
                                                     "line": places[0][1], "examples": sorted(names)[:5],
                                                     "pages": len(pages), "other_pages": pages[1:4]})
