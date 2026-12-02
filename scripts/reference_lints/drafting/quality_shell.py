"""Review detached options and slash comments in bounded curl shell examples."""
import re

LANGUAGES = {"", "bash", "sh", "zsh", "shell", "curl"}
PROTECTED = re.compile(r"'[^']*'|\"(?:\\[\s\S]|[^\"\\])*\"|#[^\n]*")
CURL = re.compile(r"^(?:\$\s+)?curl(?:\s|$)")
OPTION = re.compile(r"^--[A-Za-z][A-Za-z0-9-]*(?:[=\s]|$)")
SLASH_COMMENT = re.compile(r"^//(?:\s|$)")


def inspect(path, tokens, add):
    for block in tokens:
        if block.type not in {"fence", "code_block"} or block.map is None:
            continue
        language = block.info.split()[0].lower() if block.info.strip() else ""
        if language not in LANGUAGES or any(mark in block.content for mark in ("<<", "$(", "`")):
            continue
        masked = PROTECTED.sub(lambda match: re.sub(r"[^\n]", " ", match.group()), block.content)
        if "'" in masked or '"' in masked:
            continue
        active, continued, curl_line = False, False, 0
        base = block.map[0] + (2 if block.type == "fence" else 1)
        has_curl = any(CURL.match(line.strip()) for line in masked.splitlines())
        for offset, line in enumerate(masked.splitlines()):
            value = line.strip()
            if has_curl and SLASH_COMMENT.match(value):
                add("shell_slash_comment", path, {"line": base + offset, "language": language or "unlabelled"})
            option = OPTION.match(value)
            if CURL.match(value):
                active, curl_line = True, base + offset
            elif option and active:
                if not continued:
                    add("detached_shell_option", path,
                        {"line": base + offset, "curl_line": curl_line,
                         "option": option.group().rstrip("= \t")})
            elif value and value != chr(92):
                active = False
            tail = line.rstrip()
            continued = (len(tail) - len(tail.rstrip(chr(92)))) % 2 == 1
