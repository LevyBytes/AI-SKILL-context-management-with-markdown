"""Find unresolved enumeration promises without treating short facts as empty pages."""
import re
from html import unescape
from .markdown import PARSER
from .quality_steps import inspect as inspect_steps
from .quality_literals import inspect as inspect_literals
from .quality_shell import inspect as inspect_shell
from .quality_python import inspect as inspect_python
from .quality_promises import inspect as inspect_promises

PROMISE = re.compile(r"(?:\bfollowing\b|\bamong them\b|\b(?:listed|shown) (?:here|below)\b|"
                     r"\b(?:these|here|below) are\b|\b(?:include|includes|including)\b)[^:]*:\s*$", re.I)
TABLE_PROMISE = re.compile(r"\btable (?:below|that follows)\b|\bfollowing table\b|"
                           r"\bwhat follows is (?:a|the) table\b", re.I)
STRUCTURE = {"bullet_list_open", "ordered_list_open", "table_open", "fence", "code_block"}
CALLOUT = {"note", "tip", "warning", "caution", "important"}


def populated_subsection(tokens, start, level):
    for token in tokens[start:]:
        if token.type == "heading_open" and int(token.tag[1:]) <= level:
            break
        if token.type in STRUCTURE | {"paragraph_open"}:
            if token.type not in {"fence", "code_block"} or token.content.strip():
                return True
    return False


def inspect(path, text, add):
    tokens = PARSER.parse(text)
    inspect_steps(path, tokens, add)
    inspect_literals(path, tokens, add)
    inspect_shell(path, tokens, add)
    inspect_python(path, tokens, add)
    inspect_promises(path, tokens, add)
    level = 1
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            level = int(token.tag[1:])
        if token.type != "inline" or not index or tokens[index - 1].type != "paragraph_open" \
                or tokens[index - 1].level != 0 or token.map is None:
            continue
        plain = "".join(c.content for c in token.children or [] if c.type in {"text", "softbreak", "hardbreak"})
        if not (PROMISE.search(plain) or TABLE_PROMISE.search(plain)) \
                or any(c.type in {"link_open", "image"} for c in token.children or []):
            continue
        supplied = False
        in_callout = False
        for position, following in enumerate(tokens[index + 1:], index + 1):
            if following.type == "heading_open" and int(following.tag[1:]) <= level:
                break
            if following.type in STRUCTURE:
                if following.type not in {"fence", "code_block"} or following.content.strip():
                    supplied = True
                    break
            if following.type == "html_block" and re.search(r"<(?:table|ul|ol|dl)\b", following.content, re.I) \
                    and unescape(re.sub(r"<!--[\s\S]*?-->|<[^>]+>", "", following.content)).strip():
                supplied = True
                break
            if following.type == "inline" and any(c.type in {"link_open", "image"} for c in following.children or []):
                supplied = True
                break
            if following.type == "inline" and position and tokens[position - 1].type == "paragraph_open" \
                    and tokens[position - 1].level == 0:
                value = following.content.strip().rstrip(":").casefold()
                if value in CALLOUT:
                    in_callout = True
                elif value and not in_callout:
                    supplied = True
                    break
            if following.type == "heading_open" and int(following.tag[1:]) > level:
                supplied = populated_subsection(tokens, position + 1, int(following.tag[1:]))
                if supplied:
                    break
        if not supplied:
            add("promised_enumeration_missing", path,
                {"line": token.map[0] + 1, "text": plain[:120], "scope": "until_peer_heading"})
