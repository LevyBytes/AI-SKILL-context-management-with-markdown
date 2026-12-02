"""Find plain topic outlines whose local reference destinations lost their links."""
from collections import defaultdict
from pathlib import PurePosixPath
import re
from .markdown import PARSER

PLAIN = {"heading_open", "heading_close", "paragraph_open", "paragraph_close", "inline"}
TEXT = {"text", "softbreak", "hardbreak"}


def key(text):
    return re.sub(r"\s+", " ", text.strip()).casefold()


def inspect(parsed, texts, content, add):
    titles = defaultdict(lambda: defaultdict(list))
    for path, (_, _, headings, levels) in parsed.items():
        title = next((title for (_, title), level in zip(headings, levels) if level == 1), "")
        if title:
            titles[PurePosixPath(path).parent][key(title)].append(path)
    for path in content:
        _, blocks, headings, levels = parsed[path]
        if blocks or len(headings) != 1 or levels != [1]:
            continue
        tokens = PARSER.parse(texts[path])
        if any(token.type not in PLAIN for token in tokens):
            continue
        paragraphs = [token for index, token in enumerate(tokens)
                      if token.type == "inline" and index and tokens[index - 1].type == "paragraph_open"]
        if len(paragraphs) < 2 or any(any(child.type not in TEXT for child in token.children or [])
                                     for token in paragraphs):
            continue
        parent = PurePosixPath(path).parent
        entries = []
        for token in paragraphs:
            matches = {target for folder in {parent, parent.parent}
                       for target in titles[folder].get(key(token.content), []) if target != path}
            if not matches or len(token.content.split()) > 12 or token.map is None:
                break
            entries.append({"line": token.map[0] + 1, "text": token.content,
                            "targets": sorted(matches)})
        if len(entries) == len(paragraphs):
            add("unlinked_topic_list", path,
                {"line": entries[0]["line"], "entries": entries, "scope": "same_or_parent_folder"})
