"""Extraction artifacts in rendered prose; literal code remains outside this check."""
import re
from urllib.parse import unquote, urlsplit
from .quality_syntax import grammar_lines

SPAN = re.compile(r"(`+).*?\1")
HEADING = re.compile(r"(?:^|\s)#{2,6}\s+\S")
SEPARATOR_PREFIX = re.compile(r"^\|(?:\s*:?-{3,}:?\s*\|)+\s*(\S.*)$")
SEPARATOR = re.compile(r"^\|(?:\s*:?-{3,}:?\s*\|)+\s*$")
SINGLE_SEPARATOR = re.compile(r"^\|\s*:?-{3,}:?\s*\|?$")
URL = re.compile(r"\]\((https?://[^\s)]+)\)")


def inspect(prose, path, add):
    damaged, orphan, urls = [], [], []
    grammar = grammar_lines(prose)
    for index, (number, line) in enumerate(prose):
        plain = SPAN.sub("CODE", line)
        if plain.startswith("|"):
            mixed = SEPARATOR_PREFIX.match(plain)
            if HEADING.search(plain) or (mixed and not SEPARATOR.fullmatch(plain)):
                damaged.append(number)
            if number not in grammar and "|" not in plain[1:] and plain[1:].strip():
                first = last = index
                while first and prose[first - 1][0] + 1 == prose[first][0] and prose[first - 1][1].startswith("|"):
                    first -= 1
                while last + 1 < len(prose) and prose[last][0] + 1 == prose[last + 1][0] and prose[last + 1][1].startswith("|"):
                    last += 1
                if not any(SINGLE_SEPARATOR.fullmatch(row) for _, row in prose[first:last + 1]):
                    orphan.append(number)
        for match in URL.finditer(line):
            url = match.group(1)
            if "`" in unquote(urlsplit(url).path):
                urls.append({"line": number, "url": url})
    if damaged:
        add("table_structure_damage", path, {"lines": damaged})
    if orphan:
        add("orphan_table_fragment", path, {"lines": orphan})
    if urls:
        add("malformed_external_url", path, {"links": urls})
