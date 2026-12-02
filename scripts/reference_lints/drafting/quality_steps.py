"""Expose gaps in explicit procedure numbering without asserting missing semantics."""
import re

CUE = re.compile(r"\b(?:steps?|procedure|algorithm|operations)\b", re.I)
MARKER = re.compile(r"^ {0,3}(\d+)[.)]\s+\S")


def inspect(path, tokens, add):
    if not any(t.type == "inline" and t.level == 1 and CUE.search(t.content) for t in tokens):
        return
    previous, automatic = None, False
    for index, token in enumerate(tokens):
        if token.type in {"heading_open", "hr"} and token.level == 0:
            previous, automatic = None, False
        if token.type == "ordered_list_open" and token.level == 0 and token.attrGet("start") in {None, 1}:
            previous, automatic = None, False
        markers = []
        if token.type == "list_item_open" and token.level == 1 and token.info.isdecimal() and token.map is not None:
            if index + 1 < len(tokens) and tokens[index + 1].type != "list_item_close":
                markers.append((int(token.info), token.map[0] + 1))
        elif previous and token.type == "inline" and token.level == 1 and token.map is not None \
                and index and tokens[index - 1].type == "paragraph_open":
            for offset, text in enumerate(token.content.splitlines()):
                match = MARKER.match(text)
                if match:
                    markers.append((int(match.group(1)), token.map[0] + offset + 1))
        for number, line in markers:
            if previous and number <= previous[0]:
                automatic = True
            if previous and not automatic and number > previous[0] + 1:
                add("numbered_step_gap", path, {"line": line, "previous_line": previous[1],
                    "previous_number": previous[0], "number": number, "expected_number": previous[0] + 1})
            previous = number, line
