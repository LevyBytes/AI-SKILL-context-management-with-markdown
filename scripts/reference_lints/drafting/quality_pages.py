"""Read reference pages once and find junk that lives inside a single page."""
import os
import re
from bisect import bisect_right
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from .ancestor_names import equivalent
from .markdown import PARSER
from .quality_tables import inspect as inspect_tables
from .quality_syntax import declaration_heading, grammar_lines, without_literals
from .storage import require, safe_root

# Website interface text that extraction carries into prose; matched as whole lines only.
CHROME = {"search", "download", "get file", "sign in", "share", "print", "copy", "copied", "feedback",
          "on this page", "in this article", "table of contents", "skip to main content", "back to top",
          "previous", "next", "edit this page", "view on github", "was this page helpful?", "was this helpful?",
          "thanks for your feedback", "ask the community", "contact us", "legal notices",
          "online privacy policy", "cookie preferences", "subscribe", "more like this", "related articles"}
RELATED = {"more like this", "related articles", "related topics", "related links", "recommended articles",
           "see also", "learn more", "more resources"}
STAMP = re.compile(r"\b(?:last updated|updated|published)(?: on)?:? +(?:[A-Z][a-z]{2,8}\.? \d{1,2},? \d{4}"
                   r"|\d{4}-\d{2}-\d{2}|\d{1,2} [A-Z][a-z]{2,8} \d{4})", re.I)
GLUED = re.compile(r"^(?:Get file|Sign in) +[A-Z]")
MOJIBAKE = re.compile("\ufffd|\u00e2\u20ac|\u00c3[\u0080-\u00bf]")
# A question mark where a lost character stood: quote pairs around a phrase, or an accented name before lower case.
LOST_CHARACTER = re.compile(r"(?:^|(?<=[\s(]))\?[A-Za-z][^?\n]{0,60}?[A-Za-z.,!]\?(?=[\s.,;:)]|$)"
                            r"|\b[A-Z][a-z]+\? [a-z]{2,}")
# A page about the replacement character shows it on purpose.
NAMED_REPLACEMENT = re.compile(r"U\+FFFD|replacement[ _]character", re.I)
CODE_SPAN = re.compile(r"`[^`\n]+`")
SEPARATOR = re.compile(r"^\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?$")
# Documentation-comment tags left in prose after their comment block was unwrapped.
DOC_TAG = re.compile(r"^(?:\*\s*)?@(?:param|returns?|throws|deprecated|see|example|type|since)\b")
INLINE_DOC_TAG = re.compile(r"(?<!\S)@(?:param|returns?|throws|deprecated|see|example|type|since)\b")
# List items that extraction joined into one line after their lead-in colon.
FLATTENED = re.compile(r":\s+-\s+\S.*\s-\s+\S.*\s-\s+\S")
BROKEN = re.compile(r"(?<![*\w])\*[A-Za-z]+ \*\w|\*{3}\w+\*(?!\*)")
TECH = re.compile(r"`[^`]+`|\b\w+\(|\b[A-Za-z]\w*_\w+\b|\b[a-z]+[A-Z]\w*\b")
BOLD_VALUE = re.compile(r"\*\*(?=\S)[^*\n]+\*\*")
COMMAND_STEP = re.compile(r"(?:^|[.!?]\s+)(?:select|choose|press|run|set|enter|click|drag|type|save|delete)\b", re.I)
NAVIGATION_ONLY = re.compile(r"^(?:<[^>]+>\s*)+$|^(?:\w+:\s*)?\[[^\]]*\]\([^)]+\)\.?$"
                             r"|^(?:\[[^\]]*\]\([^)]+\)[\s\W]{0,4}){2,}$")
SEQUENCE = re.compile(r"\[(?:previous|next|continue|back)\b[^\]]*\]\(<?((?:https?:)?//)?", re.I)
# Lines that end their own block or label, so a link below them does not finish their sentence.
NO_SENTENCE = re.compile(r"[-*+]\s|[|>]|\d+[.)]\s|\[[^\]]+\]:|[A-Z][\w ]*:")
LABEL = re.compile(r"(?:\w+ ){0,3}\w+:\s")
# The sign a documentation website puts beside a code example to open a tooltip.
TOOLTIP_SIGN = re.compile(r"(?:^|\s)\u24d8\s*$")
DOUBLED = re.compile(r"(.+?):\s*(.+)")
SECTION_NUMBER = re.compile(r"^(?!(?:19|20)\d\d\s)(?!\d+(?:\.\d+){2,}\s*(?:\(|[Rr]elease\b))\d+(?:\.\d+)*\.?\s+(?=\S)")
GLUED_SENTENCES = re.compile(r"[a-z]{2,}\.(?:The|A|An|This|These|It|In|To|For|When|If|You)\s")
SENTENCE_END = re.compile(r"[.!?](?:\s|$)")
LINK_TEXT = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
TAG = re.compile(r"<[^>]+>")
# Function words that title style keeps lowercase; capitalized mid-title they betray a title rebuilt from a slug.
SMALL = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "at", "by", "for", "as", "via", "vs"}
IMPERATIVE = {"click", "select", "press", "choose", "open", "use", "set", "go", "enter", "type", "drag", "see",
              "note", "tap", "add", "remove", "turn", "save", "run", "check", "make", "create", "find", "read"}
NAVIGATION = re.compile(r"\b(?:pdf|document) bookmarks\b|\b(?:in|on) this (?:page|article|pdf|web page)\b"
                        r"|\bthe (?:next|previous|following|preceding) (?:section|chapter|page|article)s?\b"
                        r"|\b(?:that|which) comes? next\b|\bleft[- ]hand navigation\b"
                        r"|\bthe (?:first|second|third|next|following) example(?: (?:below|above))?\b", re.I)
PROMISE = re.compile(r"\b(?:click here|follow this link|the link below|grab this|head over to|"
                     r"download (?:this|the) (?:file|project|sample)|visit the (?:community|forum|website))\b", re.I)
UI_DESTINATION = re.compile(r"head over to\s+(?:the\s+)?(?:menu|file|edit|view|tools|settings|preferences)\b", re.I)
LINK = re.compile(r"\[[^\]]*\]\([^)]+\)|<a\s|https?://", re.I)
LOCAL = re.compile(r"\]\((?![a-zA-Z][\w+.-]*:)(?!#)[^)\s]+\.(?:md|json)(?:#[^)\s]*)?\)")
ROUTE_LOCAL = re.compile(r"(?<!!)\[[^\]\n]+\]\(((?![a-zA-Z][\w+.-]*:)(?![/#])[^)\s]+)\)")
REDIRECT_LEAD = re.compile(r"^(?:For\b.*\b(?:see|consult)|(?:Open|See|Read|Refer to|Consult|Follow)\b)", re.I)
ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s")
HEADING = re.compile(r"^\s{0,3}#{1,6}(?:\s|$)")
COMMENT = re.compile(r"^\s*(?://|#(?!!|\s*(?:define|include|if|ifdef|ifndef|endif|else|elif|pragma|undef|error)\b)|--)"
                     r"\s*([A-Za-z]+ [a-z]+.*)$")
CODE_IN_COMMENT = re.compile(r"\bimport\s*[{*]|\bimport\s+\w+.*\bfrom\b|\b(?:const|let|var)\s+\w+\s*=|"
                             r"[a-z](?:const|import|return)\s+[\w{(]|\b\w+(?:\.\w+)+\s*=\s*[^=\s]|\w\([^)]*\)\s*;\s*$")
CONTRACTION = re.compile(r"[a-z]-(?:s|t|re|ll|ve|d|m)(?=-|$)")
WORD = re.compile(r"\w+")
CAPTION_CUE = re.compile(r"^(?:figure|screenshot|diagram|illustration)\b|\b(?:shown|pictured)\b"
                         r"|^(?:panel|dialog|view)\b.*\b(?:mode|view)\.$", re.I)
AMBIGUOUS_CHROME = {"feedback", "copy", "print", "download", "search", "previous", "next"}
DEAD_ENDS = frozenset({"chrome_only_page", "heading_only_page", "redirect_page"})


def load(root, proposal=None):
    """Read the skill's paths, folders and page texts; files in proposal replace or add to the skill's."""
    root = safe_root(root)
    require((root / "SKILL.md").is_file(), f"No SKILL.md in {root}. Expected: a skill or product folder. "
            "Try: pass the folder that holds SKILL.md.")
    paths, folders, texts = set(), set(), {}
    for top in (root,) if proposal is None else (root, safe_root(proposal)):
        for folder, directories, names in os.walk(top):
            directories[:] = sorted(d for d in directories if d != ".git")
            base = PurePosixPath(Path(folder).relative_to(top).as_posix())
            folders.update(str(base / d) for d in directories)
            for name in names:
                path = str(base / name)
                paths.add(path)
                if name == "SKILL.md" or (name.endswith((".md", ".json")) and "references" in PurePosixPath(path).parts):
                    texts[path] = (Path(folder) / name).read_text(encoding="utf-8", errors="replace")
    return root, paths, folders, texts


def split(text):
    """Prose lines and headings with CommonMark fenced and indented code boundaries."""
    prose, blocks, headings, levels = [], [], [], []
    code_lines = set()
    for token in PARSER.parse(text):
        if token.type in {"fence", "code_block"} and token.map is not None:
            start, end = token.map
            code_lines.update(range(start + 1, end + 1))
            blocks.append({"line": start + 1, "content_line": start + (2 if token.type == "fence" else 1),
                           "lines": token.content.splitlines()})
    for number, line in enumerate(text.splitlines(), 1):
        if number in code_lines:
            continue
        if HEADING.match(line):
            headings.append((number, line.strip().lstrip("#").strip()))
            levels.append(len(line.strip()) - len(line.strip().lstrip("#")))
        elif line.strip():
            prose.append((number, line.strip()))
    return prose, blocks, headings, levels


def route_links(line):
    """Use parsed links when labels contain nested or escaped brackets."""
    urls = ROUTE_LOCAL.findall(line)
    if urls or "](" not in line:
        return urls
    for token in PARSER.parse(line):
        for child in token.children or []:
            if child.type == "link_open":
                url = child.attrGet("href")
                parsed = urlsplit(url)
                if parsed.path and not (parsed.scheme or parsed.netloc or parsed.path.startswith("/")):
                    urls.append(url)
    return urls


def is_router(path, prose, blocks=()):
    """Entrypoints, contextual profile indexes, or pages with at least half local route items or linked table rows.
    Table header and separator rows, navigation lines and unlinked "Open when" lines do not count."""
    if PurePosixPath(path).name == "SKILL.md":
        return True
    if any(line.strip() for block in blocks for line in block["lines"]):
        return False
    rows = [line for _, line in prose]
    links = {line: route_links(line) for line in rows}
    lines = [line for i, line in enumerate(rows)
             if not SEPARATOR.match(line) and not (i + 1 < len(rows) and SEPARATOR.match(rows[i + 1]))
             and not NAVIGATION_ONLY.match(line) and not (line.startswith("Open when") and not links[line])]
    conditional = [url for line in lines if ITEM.match(line) and ITEM.sub("", line, count=1).startswith("Open when ")
                   for url in links[line]]
    names = {PurePosixPath(re.split(r"[?#]", url, maxsplit=1)[0]).name for url in conditional}
    if PurePosixPath(path).name.casefold() in {"index.md", "reference-index.md"} \
            and "topics.json" in names and names - {"topics.json"}:
        return True
    resource_only = bool(lines) and all((ITEM.match(line) and links[line])
                                        or (line.endswith(":") and len(WORD.findall(line)) <= 8) for line in lines)
    def local(line):
        return links[line] and (LOCAL.search(line) or resource_only
                or (ITEM.match(line) and ITEM.sub("", line, count=1).startswith("Open when ")))
    table = [line for line in lines if line.startswith("|")]
    if any(len(WORD.findall(line)) > 35 or sentences([line]) > 2 for line in lines if not local(line)):
        return False
    linked_table = len(table) >= 2 and all(local(line) for line in table)
    items = sum(1 for line in lines if local(line)
                and (ITEM.match(line) or "Open when" in line or (line.startswith("|") and linked_table)))
    return items > 0 and items * 2 >= len(lines)


def unchrome(line):
    """Split a line into website chrome and any real text glued after it."""
    rest = line
    glued = GLUED.match(rest)
    while glued:
        rest = rest[glued.end() - 1:]
        glued = GLUED.match(rest)
    plain = rest.strip().rstrip(".:").casefold()
    if plain in CHROME or (STAMP.search(rest) and len(WORD.findall(rest)) <= 12):
        rest = ""
    return rest != line, rest


def caption(line):
    """A standalone title-cased noun phrase left behind when extraction dropped its image."""
    words = [re.sub(r"^\W+", "", w) for w in line.rstrip(".").split()]
    if not CAPTION_CUE.search(line) or not line.endswith(".") or re.search(r"[\[\]<>:()|`]", line) or not 2 <= len(words) <= 12 \
            or not words[0] or words[0].casefold() in IMPERATIVE:
        return False
    major = [w for w in words if w and w.casefold() not in SMALL]
    return bool(major) and all(w[0].isupper() or w[0].isdigit() for w in major)


def sentences(lines):
    """List items and table rows count once; prose counts its sentence endings, at least one per line,
    except a short label with no ending, such as a type name above its description. Quote markers drop."""
    plain = [TAG.sub("", LINK_TEXT.sub(r"\1", re.sub(r"^(?:>\s*)+", "", line))).strip() for line in lines]
    return sum(1 if ITEM.match(line) or line.startswith("|") else
               max(0 if len(WORD.findall(line)) < 5 else 1, len(SENTENCE_END.findall(line)))
               for line in plain if line)


def glued_span(line):
    """A code span that starts straight after a letter, as when a heading and its code name were joined.
    A span opening on punctuation, such as a placeholder inside a file name, is deliberate."""
    if "`" not in line:
        return False
    previous = None
    for root in PARSER.parseInline(line):
        for child in root.children or []:
            if child.type == "code_inline" and previous is not None and previous.type == "text" \
                    and previous.content and previous.content[-1].isalpha() and child.content \
                    and (child.content[0].isalnum() or child.content[0] == "_"):
                return True
            previous = child
    return False


def slug_title(title):
    words = re.findall(r"[A-Za-z0-9]+", title)
    return len(words) > 2 and not re.search(r"[,/:()'`_.]", title) and any(
        w[0].isupper() and w.casefold() in SMALL for w in words[1:-1])


def small_table_rows(prose):
    groups, current, last = [], [], 0
    for number, line in prose:
        if line.startswith("|"):
            if current and number != last + 1:
                groups.append(current)
                current = []
            current.append(line)
            last = number
    if current:
        groups.append(current)
    if not groups or any(len(group) < 3 or not SEPARATOR.match(group[1]) for group in groups):
        return 0
    return sum(len(group) - 2 for group in groups)


def continued_lines(body):
    """Numbers of the prose lines that render in the same paragraph as the line directly above them."""
    lines = dict(body)
    text = "\n".join(lines.get(number, "") for number in range(1, max(lines, default=0) + 1))
    return {number for token in PARSER.parse(text) if token.type == "inline" and token.map
            for number in range(token.map[0] + 2, token.map[1] + 1)}


def inspect_page(path, parsed, folders, add, common=frozenset()):
    """Report one content page's junk; return its dead-end reason and the facts folder checks need.
    Lines in common repeat across many pages, so they never make a page substantial."""
    prose, blocks, headings, levels = parsed
    chrome, ambiguous, body = [], [], []
    for number, line in prose:
        hit, rest = unchrome(line)
        if hit and line.casefold() in AMBIGUOUS_CHROME and len(prose) > 1:
            ambiguous.append((number, line))
            rest = line
        elif hit:
            chrome.append((number, line))
        if rest:
            body.append((number, rest))
    numbers = {n for n, _ in prose}
    captions = [n for n, line in body if n - 1 not in numbers and n + 1 not in numbers and caption(line)]
    title = headings[0][1].casefold() if headings else "\0"
    triggers = [n for n, line in body if line.startswith("Open when") and title in line.casefold()]
    skip = set(captions) | set(triggers)
    kept = [line for n, line in body if n not in skip and not NAVIGATION_ONLY.match(line)]
    resources = [line for _, line in body if NAVIGATION_ONLY.match(line) and LINK.search(line)]
    text = [line for line in kept if line not in common]
    words = sum(len(WORD.findall(TAG.sub("", LINK_TEXT.sub(r"\1", line)))) for line in text)
    code_lines = sum(1 for block in blocks for line in block["lines"] if line.strip())
    code = code_lines > 0
    table = [line for line in text if line.startswith("|")]
    metadata_table = len(table) == 3 and SEPARATOR.match(table[1]) \
        and bool({cell.strip().casefold() for cell in table[0].strip("|").split("|")} & {"type", "access"})
    sentence_text = [line for line in text if not line.startswith("|")] if metadata_table else text
    name = PurePosixPath(path)
    sibling = str(name.with_suffix("")) in folders
    member = bool(headings) and re.fullmatch(r"[A-Za-z_$][\w.$]*(?:\(\))?", headings[0][1]) is not None \
        and re.search(r"^[a-z_$]|[a-z][A-Z]|[A-Z]{2}|[._$]", headings[0][1]) is not None
    technical = code or metadata_table or any(declaration_heading(title) for _, title in headings) \
        or any(TECH.search(line) or BOLD_VALUE.search(line) or COMMAND_STEP.search(line.lstrip("> "))
                            for line in kept) or (member and any(line.strip("> _*") for line in kept))
    if chrome:
        add("site_chrome", path, {"lines": [n for n, _ in chrome][:5], "text": chrome[0][1][:80]})
    if ambiguous:
        add("site_chrome", path, {"lines": [n for n, _ in ambiguous][:5], "text": ambiguous[0][1][:80]}, "review")
    if captions:
        add("caption_residue", path, {"lines": captions[:5]})
    if triggers:
        add("trigger_in_content", path, {"lines": triggers[:5]})
    reason = None
    if not text and not code:
        if resources and not chrome:
            reason = "redirect_page" if len(resources) == 1 and LOCAL.search(resources[0]) else "resource_only_page"
        else:
            reason = "micro_page" if technical else "chrome_only_page" if chrome else "heading_only_page"
    elif not code and len(text) <= 2 and words <= 20 \
            and all(LOCAL.search(line) and REDIRECT_LEAD.search(line) for line in text):
        reason = "redirect_page"
    elif code_lines <= 5 and (not table or metadata_table) and sentences(sentence_text) + bool(metadata_table) <= 2:
        reason = "micro_page" if technical else "stub_page"
    if reason:
        add(reason, path, {"words": words, "sibling_folder": sibling},
            "definite" if reason in DEAD_ENDS else None)
    elif sibling:
        add("page_folder_pair", path, {"folder": str(name.with_suffix(""))})
    rows = small_table_rows(body)
    if reason != "micro_page" and 0 < rows <= 2 and code_lines <= 5 \
            and sentences([line for line in text if not line.startswith("|")]) <= 2:
        add("small_table_page", path, {"data_rows": rows, "code_lines": code_lines})
    if headings:
        doubled = DOUBLED.fullmatch(headings[0][1])
        if doubled and doubled.group(1).strip().casefold() == doubled.group(2).strip().casefold():
            add("duplicated_title", path, {"title": headings[0][1][:120]})
        if slug_title(headings[0][1]):
            add("slug_title", path, {"title": headings[0][1][:120]})
    if levels.count(1) > 1:
        add("multiple_titles", path, {"titles": [t[:60] for (_, t), level in zip(headings, levels) if level == 1][:4]})
    # One link that finishes the sentence of the line above belongs to that paragraph.
    before = {number + 1: line for number, line in body}
    sequence = [(number, line) for number, line in body if NAVIGATION_ONLY.match(line) and SEQUENCE.search(line)]
    continued = continued_lines(body) if sequence else set()
    finishing = {number for number, line in sequence if number in continued and line.count("](") == 1
                 and re.search(r"[a-z,]$", before.get(number, "")) and not NO_SENTENCE.match(before[number])
                 and not LABEL.match(re.sub(r"[*_`]", "", before[number]))}
    footer = [line for number, line in sequence if number not in finishing]
    # A sequence link that leaves the skill can be a citation in a sentence, so it only asks for review.
    inside, outside = [], []
    for line in footer:
        (inside if any(not found.group(1) for found in SEQUENCE.finditer(line)) else outside).append(line)
    if inside:
        add("navigation_footer", path, {"tokens": sum(len(line) for line in inside) // 4})
    if outside:
        add("navigation_footer", path, {"tokens": sum(len(line) for line in outside) // 4, "external": True}, "review")
    last = body[-1][1] if body else ""
    attribution = re.match(r"^Sources?:\s*\[", last, re.I)
    links = tuple(LINK_TEXT.findall(last)) if NAVIGATION_ONLY.match(last) and not footer and not attribution \
        and body[-1][0] not in finishing else ()
    glued_code = [n for n, line in body + headings if glued_span(line)]
    if glued_code:
        add("glued_code", path, {"lines": sorted(glued_code)[:5]})
    numbered = [n for n, title in headings if SECTION_NUMBER.match(title)]
    if numbered:
        add("section_numbers", path, {"headings": len(numbered), "lines": numbered[:5]})
    filled = sorted(numbers | {b["line"] for b in blocks})

    def filled_between(first, last):
        offset = bisect_right(filled, first)
        return offset < len(filled) and filled[offset] < last
    ends = [n for n, _ in headings[1:]] + [10 ** 9]
    for (first, left), (second, right) in zip(headings, headings[1:]):
        same = SECTION_NUMBER.sub("", left).casefold() == SECTION_NUMBER.sub("", right).casefold()
        if same and not filled_between(first, second):
            add("duplicate_heading", path, {"lines": [first, second], "title": right[:120]})
    glued = [n for n, line in body if GLUED_SENTENCES.search(line)]
    if glued:
        add("glued_sentences", path, {"lines": glued[:5]})
    flattened = [n for n, line in body if not ITEM.match(line) and FLATTENED.search(CODE_SPAN.sub("X", line))]
    if flattened:
        add("flattened_list", path, {"lines": flattened[:5]})
    tags = [n for n, line in body if DOC_TAG.match(line)]
    if tags:
        add("doc_tag_residue", path, {"lines": tags[:5]})
    inline_tags = [n for n, line in body if n not in tags and INLINE_DOC_TAG.search(CODE_SPAN.sub(" ", line))]
    if inline_tags:
        add("doc_tag_residue", path, {"lines": inline_tags[:5], "placement": "inline"}, "review")
    # A heading with nothing under it before a sibling, a parent or the end; a parent of subheadings is fine.
    empty = [number for i, ((number, title), end) in enumerate(zip(headings, ends))
             if not declaration_heading(title) and not filled_between(number, end)
             and (i + 1 == len(headings) or levels[i + 1] <= levels[i])]
    if empty and (text or code):
        add("empty_section", path, {"lines": empty[:5]})
    grammar = grammar_lines(prose)
    outside_prose = [title for _, title in headings] + [line for block in blocks for line in block["lines"]]
    everything = [line for _, line in prose] + outside_prose
    shown = NAMED_REPLACEMENT.search("\n".join(everything))

    def garbled(line):
        return len([found for found in MOJIBAKE.findall(line) if not (shown and found == "\ufffd")])
    damage = sum(garbled(line) + (0 if number in grammar else
                 len(LOST_CHARACTER.findall(re.sub(r"\([^)\s]*\)", " ", without_literals(line)))))
                 for number, line in prose) + sum(garbled(line) for line in outside_prose)
    if damage:
        add("encoding_damage", path, {"count": damage})
    elif shown and any("\ufffd" in line for line in everything):
        add("encoding_damage", path, {"count": sum(line.count("\ufffd") for line in everything), "named": True}, "review")
    inspect_tables(prose, path, add)
    broken = [n for n, line in prose if BROKEN.search(without_literals(line))]
    if broken:
        add("broken_markup", path, {"lines": broken[:5]})
    for (number, title), end in zip(headings, ends):
        if title.casefold().rstrip(":") not in RELATED:
            continue
        items = [line for n, line in prose if number < n < end and ITEM.match(line)]
        if items and not any(LINK.search(line) for line in items):
            add("unlinked_related_list", path, {"line": number, "heading": title})
    for number, line in body:
        found = NAVIGATION.search(line)
        if found:
            add("source_navigation", path, {"line": number, "text": found.group(0)})
        found = PROMISE.search(line)
        if found and not LINK.search(line) and not UI_DESTINATION.match(line, found.start()):
            add("promised_link_missing", path, {"line": number, "text": found.group(0), "scope": "same_line"})
    dashes = sum(line.count("\u2014") for _, line in prose)
    if dashes:
        add("em_dash", path, {"count": dashes})
    signs = [block["content_line"] + offset for block in blocks for offset, line in enumerate(block["lines"])
             if TOOLTIP_SIGN.search(line)]
    if signs:
        add("site_chrome", path, {"lines": signs[:5], "text": "\u24d8", "place": "code"}, "likely")
    for block in blocks:
        if not any(line.strip() for line in block["lines"]):
            add("empty_code_block", path, {"line": block["line"]})
        for offset, line in enumerate(block["lines"], 1):
            comment = COMMENT.match(line)
            if comment and CODE_IN_COMMENT.search(comment.group(1)):
                number = block.get("content_line", block["line"] + 1) + offset - 1
                add("comment_contains_code", path, {"line": number, "text": line.strip()[:100]})
                break
    if CONTRACTION.search(name.stem):
        add("slug_contraction", path, {"name": name.name})
    parent, parts = name.parent.name, name.stem.split("-")
    head = "-".join(parts[:len(parent.split("-"))])
    if parent not in {"", "references"} and len(parts) > len(parent.split("-")) and equivalent(head, parent):
        add("name_repeats_folder", path, {"folder": parent})
    return (reason if reason in DEAD_ENDS else None), {
        "path": path, "words": words, "lines": len(prose) + sum(len(b["lines"]) for b in blocks),
        "paragraphs": paragraphs(body), "footer": links and (links, len(last) // 4)}


def visible(text):
    """The text a reader sees: a link's label without its address. A link shown as code or escaped keeps its address."""
    if "](" not in text:
        return text
    return "".join(" " if child.type in {"softbreak", "hardbreak"} else child.content
                   for token in PARSER.parseInline(text) for child in token.children or [])


def paragraphs(body):
    """Normalized prose paragraphs long enough that a repeat is real token waste."""
    runs, run, last = [], [], None
    for number, line in body:
        if last is not None and number != last + 1:
            runs.append(run)
            run = []
        run.append(line)
        last = number
    if run:
        runs.append(run)
    keys = [" ".join(WORD.findall(visible(" ".join(r)).lower())) for r in runs]
    return [key for key in keys if key.count(" ") >= 24]
