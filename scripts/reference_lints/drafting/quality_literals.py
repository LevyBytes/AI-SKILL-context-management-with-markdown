"""Review suspicious separators and encoding spellings inside code examples."""
import re

LANGUAGES = {"", "python", "py", "javascript", "js", "typescript", "ts"}
QUOTED = r'''(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')'''
WORDS = r"(?P<name>[A-Za-z_]\w*)|(?P<operator>\+=|\S)"
PYTHON_IGNORED = r"#[^\n]*|" + "|".join(mark + r"[\s\S]*?" + mark for mark in (chr(34) * 3, chr(39) * 3))
SCRIPT_IGNORED = r"//[^\n]*|/\*[\s\S]*?\*/|`(?:\\.|[^`\\])*`|/(?:\\.|[^/\\\n])+/[a-z]*"


def inspect(path, tokens, add):
    for block in tokens:
        if block.type not in {"fence", "code_block"} or block.map is None:
            continue
        language = block.info.split()[0].lower() if block.info.strip() else ""
        if language not in LANGUAGES:
            continue
        ignored = PYTHON_IGNORED if language in {"", "python", "py"} else SCRIPT_IGNORED
        if not language:
            ignored += "|" + SCRIPT_IGNORED
        lexer = re.compile("(?P<ignored>" + ignored + ")|" + QUOTED + "|" + WORDS)
        parts = [match for match in lexer.finditer(block.content) if match.lastgroup != "ignored"]
        stack, emitted = [], set()
        for index, part in enumerate(parts):
            value = part.group()
            before = parts[index - 1] if index else None
            if value in {"(", "[", "{"}:
                name = before.group() if value == "(" and before and before.lastgroup == "name" else ""
                stack.append({"name": name, "argument": 0, "bracket": value})
            elif value in {")", "]", "}"} and stack:
                stack.pop()
            elif value == "," and stack:
                stack[-1]["argument"] += 1
            if part.lastgroup != "string":
                continue
            literal, kind = value[1:-1], ""
            after = parts[index + 1].group() if index + 1 < len(parts) else ""
            if literal in {"rn", "t"} and before and before.group() in {"+", "+="} and after == "+":
                kind = "separator_concatenation"
            if literal == "uft-8" and stack and stack[-1]["bracket"] == "(":
                call = stack[-1]
                stream = call["name"] in {"streamFromString", "stringFromStream"} and call["argument"] == 1
                codec = language in {"", "python", "py"} and call["name"] in {"encode", "decode"} and call["argument"] == 0
                keyword = index >= 2 and before.group() == "=" and parts[index - 2].group() in {"encoding", "charset", "cCharSet"}
                if stream or codec or keyword:
                    kind = "encoding_spelling"
            if kind:
                line = block.map[0] + (2 if block.type == "fence" else 1) + block.content.count("\n", 0, part.start())
                if (line, kind) not in emitted:
                    add("suspicious_code_literal", path, {"line": line, "kind": kind, "literal": literal})
                    emitted.add((line, kind))
