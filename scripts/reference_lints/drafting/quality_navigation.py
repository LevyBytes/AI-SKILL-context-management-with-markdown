"""Bounded review of guide-section pointers and change lists with no delivered entries."""
import re
from html import unescape
from .markdown import PARSER

GUIDE = re.compile(r"\bnavigating (?:the |this )?(?:guide|manual|documentation)\b", re.I)
CHANGES = re.compile(r"^(?:changelog|change log|version history|release history)$", re.I)
SECTION = re.compile(r"\b(?:Overview|What is Scripting|Changelog)\b", re.I)
START = re.compile(r"\b(?:begin|start|starting|read|see|use|look|review)\b", re.I)
DESCRIPTION = re.compile(r"(?:recent|latest) (?:additions|changes|updates)"
                         r"(?: (?:and|or) (?:additions|changes|updates))* (?:to|in) "
                         r"(?:the )?(?:API|scripting|interface|guide|SDK|software|application|runtime)\.?", re.I)
QUESTION = re.compile(r"(?:which|what) [^?]*(?:new|changed|changes|additions|updates)[^?]*\?", re.I)


def paragraphs(text):
    quote, listed, paragraph = 0, 0, False
    for token in PARSER.parse(text):
        if token.type == "blockquote_open":
            quote += 1
        elif token.type == "blockquote_close":
            quote -= 1
        elif token.type in {"bullet_list_open", "ordered_list_open"}:
            listed += 1
        elif token.type in {"bullet_list_close", "ordered_list_close"}:
            listed -= 1
        elif token.type == "paragraph_open":
            paragraph = True
        elif token.type == "paragraph_close":
            paragraph = False
        elif token.type == "inline" and paragraph and not quote and not listed:
            yield token.map[0] + 1, unescape(token.content), token.children or []


def inspect(path, parsed, text, add):
    prose, blocks, headings, _ = parsed
    if len(headings) != 1 or not prose:
        return
    title, body = headings[0][1], " ".join(line for _, line in prose)
    guide, changes = bool(GUIDE.search(title)), bool(CHANGES.fullmatch(title))
    if not (guide or changes) or len(body.split()) > 80:
        return
    for number, paragraph, children in paragraphs(text):
        if re.search(r"https?://|<a\b[^>]*\bhref\s*=|\b\w+\s*(?:>|→)\s*\w+\b", paragraph, re.I):
            continue
        if re.search(r"\b(?:example|sample|quoted?)\b", paragraph, re.I) and any(c in paragraph for c in "\"'“”"):
            continue
        if any(child.type in {"link_open", "code_inline", "image"} for child in children):
            continue
        sections = list(dict.fromkeys(match.group() for match in SECTION.finditer(paragraph)))
        if guide and len({s.casefold() for s in sections}) >= 2 and START.search(paragraph):
            add("unlinked_guide_sections", path, {"line": number, "sections": sections})
        if changes and not blocks and paragraph == body and (QUESTION.fullmatch(body)
                or (not re.search(r"\d", body) and DESCRIPTION.fullmatch(body))):
            add("empty_change_listing", path, {"line": number, "text": body})
