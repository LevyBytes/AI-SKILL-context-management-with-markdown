"""Review invalid Python keyword parentheses, including misleading code fences."""
import ast
import io
import re
import tokenize

LANGUAGE_HEADING = re.compile(
    r"^(python|javascript|node\.?js|js|typescript|java|c\+\+|c#|\.net|rust|bash|shell)(?=\s|$)", re.I)
IGNORED = {tokenize.ENCODING, tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT,
           tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}


def candidates(source):
    try:
        ast.parse(source)
        return []
    except (SyntaxError, ValueError):
        pass
    try:
        parts = [part for part in tokenize.generate_tokens(io.StringIO(source).readline)
                 if part.type not in IGNORED]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return []
    found = []
    for index, part in enumerate(parts[:-2]):
        if part.string != "(" or parts[index + 1].type != tokenize.NAME or parts[index + 2].string != "=":
            continue
        previous = parts[index - 1] if index else None
        if previous and (previous.type == tokenize.NAME or previous.string in {")", "]"}):
            continue
        found.append(parts[index + 1])
    return found


def inspect(path, tokens, add):
    headings = []
    for index, block in enumerate(tokens):
        if block.type == "heading_open":
            level = int(block.tag[1:])
            while headings and headings[-1][0] >= level:
                headings.pop()
            title = tokens[index + 1].content if index + 1 < len(tokens) else ""
            match = LANGUAGE_HEADING.match(title.strip())
            headings.append((level, match.group(1).lower() if match else None))
        if block.type not in {"fence", "code_block"} or block.map is None:
            continue
        language = block.info.split()[0].lower() if block.info.strip() else ""
        context = next((name for _, name in reversed(headings) if name), None)
        if language not in {"python", "py"} and not (context == "python" and language in {"", "javascript", "js"}):
            continue
        for argument in candidates(block.content):
            line = block.map[0] + (1 if block.type == "fence" else 0) + argument.start[0]
            add("python_keyword_parentheses", path, {"line": line, "argument": argument.string,
                "declared_language": language, "python_context": "fence" if language in {"python", "py"} else "heading"})
