"""Review explicit forward code promises that have no code or rendered link in scope."""
import re
from bisect import bisect_right

CODE_PROMISE = re.compile(
    r"\b(?:next|following)\s+(?:code(?!\s+points?\b)(?:\s+block)?|block\s+of\s+code|snippet)\b|"
    r"\b(?:code(?:\s+block)?|snippet|source\s+code)\b(?:\s+(?:below|follows|that\s+follows)|"
    r",?\s+(?:as\s+)?(?:shown|given|presented|listed)\s+below)\b|"
    r"\b(?:finished|assembled|complete|full)\s+(?:program|application|script)\b"
    r"[^.!?\n]{0,70}(?::|\bbelow\b|\bfollows\b|\bis\s+this\b)|"
    r"\b(?:program|application|script)\s+(?:in\s+full(?!-)|looks\s+like\s+this|"
    r"reads\s+as\s+follows|is\s+this)\b", re.I)
FILE = re.compile(r"\b[\w.-]+\.(?:py|js|cjs|ts|cs|csproj|java|rs|json|xml|yaml|yml|toml)\b", re.I)
FILE_PROMISE = re.compile(r"\b(?:content\s+below|file\s+below|shown\s+below|looks\s+like\s+this)\b", re.I)
BLOCK_PROMISE = re.compile(r"\b(?:(?:next|following)\s+block|block\s+(?:that\s+)?follows)\b", re.I)


def linked(token):
    return token.type == "inline" and any(child.type == "link_open" and child.attrGet("href")
                                           for child in token.children or [])


def inspect(path, tokens, add):
    candidates, suppliers, quote, section = {}, [], 0, 1
    file_context = any(FILE.search(token.content) for token in tokens if token.type == "inline")
    for index, token in enumerate(tokens):
        if token.type == "blockquote_open":
            quote += 1
        elif token.type == "blockquote_close":
            quote -= 1
        elif token.type == "heading_open":
            section = int(token.tag[1:])
        if (token.type in {"fence", "code_block"} and token.content.strip()) or linked(token):
            suppliers.append(index)
        if quote or token.type != "inline" or not index or tokens[index - 1].type != "paragraph_open" \
                or token.map is None or linked(token):
            continue
        plain = "".join(child.content for child in token.children or []
                        if child.type in {"text", "softbreak", "hardbreak"})
        if CODE_PROMISE.search(plain) or (FILE.search(token.content) and FILE_PROMISE.search(plain)) \
                or (file_context and BLOCK_PROMISE.search(plain)):
            candidates[index] = (token, section, plain)
    headings, items, pending = [len(tokens)] * 7, {}, []
    for index in range(len(tokens) - 1, -1, -1):
        token = tokens[index]
        if token.type == "heading_open":
            title = tokens[index + 1].content.strip() if index + 1 < len(tokens) else ""
            first_level = 1 if re.fullmatch(r"see\s+also", title, re.I) else int(token.tag[1:])
            for level in range(first_level, 7):
                headings[level] = index
        elif token.type == "list_item_open":
            items[token.level] = index
        if index not in candidates:
            continue
        candidate, section, plain = candidates[index]
        boundary = min([headings[section]] + [position for level, position in items.items() if level < candidate.level])
        next_source = bisect_right(suppliers, index)
        if next_source == len(suppliers) or suppliers[next_source] >= boundary:
            pending.append({"line": candidate.map[0] + 1, "text": plain[:160],
                            "scope": "until_peer_heading_sibling_step_or_see_also"})
    for detail in reversed(pending):
        add("promised_code_missing", path, detail)
