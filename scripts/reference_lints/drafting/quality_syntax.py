"""Keep explicit declarations, grammar productions and inline literals out of prose heuristics."""
import re

CODE = re.compile(r"`+")
LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
PRODUCTION = re.compile(r"^[A-Za-z_]\w*\s*(?:\u2192|::=)")
CONTINUATION = re.compile(r"^(?:[A-Z_]\w*|[|(]).*")
DECLARATION = re.compile(r"^(?:unsafe\s+)?impl(?:\s|<)[\s\S]+\sfor\s+\S")


def without_literals(line):
    markers, output, index = list(CODE.finditer(line)), list(line), 0
    while index < len(markers):
        first = markers[index]
        slashes = len(line[:first.start()]) - len(line[:first.start()].rstrip("\\"))
        closing = next((i for i in range(index + 1, len(markers))
                        if len(markers[i].group()) == len(first.group())), None)
        if slashes % 2 or closing is None:
            index += 1
            continue
        end = markers[closing].end()
        output[first.start():end] = " " * (end - first.start())
        index = closing + 1
    return "".join(output)


def declaration_heading(title):
    return bool(DECLARATION.search(LINK.sub(r"\1", title).replace("`", "")))


def grammar_lines(prose):
    """Recognize local production groups; an unrelated paragraph ends the group."""
    found, previous, active = set(), 0, False
    for number, line in prose:
        start = PRODUCTION.match(line)
        continuation = active and number == previous + 1 and CONTINUATION.match(line) \
            and not re.search(r"[.!](?:\s|$)", line)
        if start or continuation:
            found.add(number)
        active = not line[start.end():].strip() if start else bool(continuation)
        previous = number
    return found
