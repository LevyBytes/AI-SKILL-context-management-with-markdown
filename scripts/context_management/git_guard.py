#!/usr/bin/env python3
"""Tell whether a shell command runs a Git or gh command that could change something.

context_hooks.py calls refusal() before every shell command of an agent. A git command passes only when tasks.py's
read-only list holds its subcommand, and a gh command only when it does nothing but show something; everything else is
refused, so a command nobody thought of is refused too.

The command line is read as Bash or PowerShell reads it: chained commands, subshells, substitutions, script blocks,
variables set first, wrappers such as xargs and sudo, and text handed to another shell, such as bash -c "...", also
behind a wrapper. A program or an option in a variable, such as $g, ${g}t or $options, is followed when the line sets the
variable, by an assignment or a loop, and becomes the arguments that the shell makes of it: Bash splits $o at its spaces
and keeps "$o" whole, and PowerShell hands on a string whole and a list item by item. Every value that the line gives a
variable is checked, after what Bash does to it, as in ${o,,} or ${o%/*}. A program that a substitution works out, such as $(command -v git), is refused. A variable that makes
Git or gh run another program, such as GIT_PAGER, is refused when Git or gh gets it. Text that only mentions git, in
quotes, a comment or another program's argument, is not a command and passes. What a script, an alias or inline code does
when it runs is not on the command line, so this cannot see it; the project's written rule covers it.

It reads text only: it starts no process, writes nothing and runs no Git.
"""
import itertools
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tasks as task_list  # noqa: E402  the read-only Git list, shared with a task's checks

TOOL_MAP = {
    "tags": ["runtime"],
    "lint": "none",
    "usage": "references/context_management/tool-call-refusals.md",
    "skill": "context-management-with-markdown",
    "project": True,
}
MENTIONS = re.compile(r"\b(?:git|gh)\b", re.I)
QUOTING = re.compile(r"[\\`]\r?\n|[\\`'\"^]")   # what a shell drops from a word, so g"it" is still git
LINE_BREAK = re.compile(r"[\\`][nrt]")   # in $'a\ngit push' or, in PowerShell, "a`ngit push"
GUARDED = {"git", "gh"}
# Words a command can stand behind in its own line.
PREFIXES = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "}", "coproc", "return"}
SHELLS = {"bash": "sh", "sh": "sh", "zsh": "sh", "dash": "sh", "ksh": "sh", "ssh": "sh", "wsl": "sh", "trap": "sh",
          "powershell": "ps", "pwsh": "ps", "iex": "ps", "invoke-expression": "ps", "cmd": "ps", "eval": None}   # None: the same
WRAPPERS = {"sudo", "doas", "env", "time", "timeout", "nohup", "nice", "ionice", "stdbuf", "setsid", "command", "builtin",
            "exec", "xargs", "parallel", "watch", "winpty", "start", "start-process", "saps", "call", "find"}
TEXT_WRAPPERS = {"watch", "parallel", "env"}   # these also take a whole command line as one argument
# These join their arguments and read the text again, as eval does, so that a space inside an argument separates words too.
REREADERS = {"ssh", "wsl", "powershell", "pwsh", "watch", "parallel", "start", "start-process", "saps"}
RUNNERS = GUARDED | WRAPPERS | SHELLS.keys()
# Programs that take git as text: behind one of these, a wrapper's git is an argument and not a command.
TEXT_PROGRAMS = {"grep", "egrep", "fgrep", "rg", "ls", "echo", "printf", "cat", "which", "where", "sed", "awk", "man",
                 "test"}
# What Reader puts into a word for the steps after it; refusal takes these characters out of a line first. JOIN goes between
# words, BARE and QUOTED before a variable outside and inside double quotes, and BREAK where one word becomes two arguments. A
# list is its items with BREAK before each, or BREAK alone.
JOIN, BARE, QUOTED, BREAK = "\1", "\2", "\3", "\4"
CHANGED = "\5"   # in a variable's index, before what Bash does to its value, as in ${o,,}, or before ? and the names in one not followed
MARKS = re.compile("[\1-\5]")
# A variable on the line, as $a, ${a}, Bash's ${a[0]} and ${a:-b} or PowerShell's @a, and the same in Reader's words, where it has a
# mark, its name in braces and a Bash list's index.
NAMED = {"sh": re.compile(r"\$(?:(?P<a>[A-Za-z_]\w*|\d)|\{(?P<b>\w+(?:\[[^\]$`(]*\])?)\}|"
                          r"\{(?P<c>\w+):?[-=+](?P<other>[^{}$`()'\"\\]*)\})"),
         "ps": re.compile(r"\$(?:(?P<a>(?:\w+:)?\w+)|\{(?P<b>(?:\w+:)?\w+)\})|@(?P<c>\w+)")}
# What Bash's ${name...} can do to a value here: change its case, cut a pattern from an end, replace one, or take a part of it.
PLAIN = r"[^\[\]$`'\"\\{}()?*%s]*"   # in a pattern, which is followed as plain text with one star at most
CHANGE = re.compile(r",,?|\^\^?|(?:##?|%%?)" + PLAIN % "" + r"\*?" + PLAIN % "" + r"|//?(?=[^/#%])" + PLAIN % "/" + r"\*?" + PLAIN % "/"
                    + r"(?:/" + PLAIN % "" + r")?|:\s*-?\d{1,9}(?::\d{1,9})?")
MAX_CHANGED = 2000   # the characters of a value that is changed
VARIABLE = re.compile(rf"([{BARE}{QUOTED}])[$@]\{{(?:\w+:)?(\w+)(\[[^\]]*\])?\}}")
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=")
DECLARES = {"export", "declare", "typeset", "local", "readonly", "set"}
CAST = r"(?:\[[\w.\[\]]+\]\s*)*"   # PowerShell's [string[]]
PS_ASSIGNMENT = re.compile(CAST + BARE + r"\$\{[\w:]+\}\+?=(?=.)")
# What a PowerShell command sets, $a = 'x', $a += 'x' or, in foreach, $a in 'x', 'y': its name, how, and the values' text.
PS_SETS = re.compile(rf"\s*{CAST}\$(?:\{{(?:\w+:)?(\w+)\}}|(?:\w+:)?(\w+)\b)\s*(\+?=(?!=)|in\b)\s*{CAST}(.*)", re.S | re.I)
PS_ITEM = r"""(?:'(?:[^']|'')*'|"(?:[^"`]|`.|"")*"|\$(?:\{[^}]*\}|(?:\w+:)?\w+)|\d+)"""
PS_ITEMS = re.compile(rf"[\s,]*(?:{PS_ITEM}(?=[\s,]|$)[\s,]*)*", re.S)
ANSI = re.compile(r"((?:[^'\\]|\\.)*)'?", re.S)   # the text of Bash's $'a\tb'
BRACES = re.compile(r"([^\s{}()'\"`$\\;|&<>]*,[^\s{}()'\"`$\\;|&<>]*)\}")   # Bash's {a,b}, after its first bracket
GLUED = re.compile(r"\w\$|\$\w+\$|\$\{[\w:]+\}[\w$]|\$\{[^}]*[^\w:}]")   # a variable that is a part of a word or changed, as in ${g}t
UNSET = re.compile(r"\$(?:\{[^}]*\}|(?:\w+:)?\w+|[@*])")   # a program that is a variable the line does not set
COMPUTED = re.compile(r"\$\(.*\)(?:\.\w+)*", re.S)   # how Reader keeps a substitution, its spaces turned into NUL
# A program word whose value the line does not show, but which names git: $(command -v git), unlike $(git rev-parse HEAD),
# whose output is a word and no program, and a variable such as $GIT.
COMPUTED_GIT = re.compile(r"\$\((?!(?:[^\0]*[/\\])?(?:git|gh)(?:\.exe)?\b).*(?<![a-z])(?:git|gh)(?![a-z]).*\)(?:\.\w+)*",
                          re.S | re.I)
GIT_NAME = re.compile(r"\$\{?(?:env:)?(?:git|gh)(?:_?(?:bin|cmd|exe|path))?\}?", re.I)
UNREADABLE = "the program it runs is worked out when the line runs, and it can be git or gh"
UNFOLLOWED = "its variables have too many values, or are changed in a way that cannot be followed"
# The variables that name a program for Git or gh to run, or settings and protocols that can.
RUNS_PROGRAM = re.compile(r"GIT_(?:PAGER|EDITOR|SEQUENCE_EDITOR|EXTERNAL_DIFF|SSH|SSH_COMMAND|ASKPASS|PROXY_COMMAND|EXEC_PATH|"
                          r"ALLOW_PROTOCOL|CONFIG\w*)|GH_(?:PAGER|EDITOR|BROWSER|PATH)|PAGER", re.I)
# The gh commands that only show something: a word on its own, or an action after a group such as pr or issue.
GH_ALONE = {"status", "search", "version", "help"}
GH_ACTIONS = {"list", "view", "status", "diff", "checks", "watch", "check", "field-list", "item-list"}
# The gh api options that take a value.
API_VALUES = {"-X", "--method", "-f", "--raw-field", "-F", "--field", "--input", "-H", "--header", "--hostname", "-q", "--jq",
              "-p", "--preview", "-t", "--template", "--cache"}
# An argument made only of variables or a substitution, so that it can be options: $o, ${a}$b, ${o[@]}, $(cat o), @o.
EXPANSION = re.compile(r"[$@](?:\w+(?::\w+)?|[@*]|\{[^}]*\}|\$?\(.*\)(?:\.\w+)*)|(?:\$\w+|\$\{[^}]*\})+", re.S)
MAX_DEPTH = 5
MAX_FORMS = 5000   # the steps that text with variables is followed for; long text takes more than one at a time
MAX_STEPS = 50000   # the same for all the text of one command line
_steps = [0]   # taken for the line that refusal is judging
_unread = [False]   # whether forms met a change that it does not follow


class Reader:
    """Splits a command line into simple commands. Each is a pair: its words, with quotes and escapes resolved and variables
    marked, and its own text when it is a PowerShell command that can set a variable."""

    def __init__(self, text, shell):
        self.text, self.ps, self.at, self.found = text, shell == "ps", 0, []

    def variable(self, mark):
        """The variable that starts at the character just read, marked and with its name in braces, so that what follows it
        stays apart; that character when none starts there or when PowerShell hands it on as it is written."""
        part = NAMED["ps" if self.ps else "sh"].match(self.text, self.at - 1)
        if not part and mark and not self.ps and self.text[self.at:self.at + 1] == "{":
            return self.changed(mark)
        if not part or not mark:
            return self.text[self.at - 1]
        self.at = part.end()
        name = part["a"] or part["b"] or part["c"]
        if part["c"] and not self.ps:   # ${a:-b} is b or what the line does not show, as if the line set both
            self.found += [([f"{name}={part['other']}"], ""), ([f"{name}=${{{name}}}"], "")]
        return f"{mark}{part[0][0]}{{{name}}}"

    def changed(self, mark):
        """Bash's ${...} that is more than a name, from its bracket on: ${o,,}, ${#a[@]} or ${a:-"$b"}."""
        start, depth, quote = self.at + 1, 0, ""
        while self.at < len(self.text):
            c = self.text[self.at]
            self.at += 2 if c == "\\" else 1
            if c in "'\"" and quote in ("", c):
                quote = "" if quote else c
            elif not quote:
                depth += (c == "{") - (c == "}")
                if not depth:
                    break
        body = self.text[start:self.at - 1]
        sign, name, index, rest = re.match(r"([!#]?)(\w*)(\[[^\]$`(]*\])?(.*)", body, re.S).groups()
        if sign == "#" and name and not rest:
            return "0"   # a length
        if name and not sign and (other := re.match(r":?([-=+])(.*)", rest, re.S)):   # a variable of its own, with either value
            whole = mark == BARE and re.fullmatch(r"\"[^\"]*\"|'[^']*'", other[2])   # a quoted value is not split, as an item of a list
            both, item = f"{name}_or_{self.at}", BREAK if whole or index in ("[@]", "[*]") else ""
            text = other[2] if re.search(r"['\"\\]", other[2]) else f'"{other[2]}"'
            reader = Reader(f"{both}={text}", "sh")
            reader.read()
            if reader.at == len(reader.text) and reader.found and len(reader.found[-1][0]) == 1 and (
                    whole or mark == QUOTED or text[:1] == "\"" == text[-1:] or not re.search(r"\s", text)):
                value = reader.found.pop()[0][0].partition("=")[2]
                self.found += [*reader.found, ([f"{both}={item}{mark}${{{name}{index or ''}}}"], ""), ([f"{both}={item}{value}"], "")]
                self.found += [([f"{name}={value}"], "")] * (other[1] == "=")
                mark, index = (QUOTED, "[@]") if whole else (mark, index if item else "")
                return f"{mark}${{{both}{index}}}"
        elif "$(" in body or "`" in body:
            self.nested(body)
        if name and not sign and CHANGE.fullmatch(rest):
            return f"{mark}${{{name}[{(index or '[]')[1:-1]}{CHANGED}{rest}]}}"
        found = " ".join(re.findall(r"[A-Za-z_]\w*", body)) or "0"
        return f"{mark}${{{found.split()[0]}[{CHANGED}?{found}]}}"

    def inside(self, start):
        """A substitution's text from start, as one word of the command around it: $(which git) without its spaces."""
        return "$(" + re.sub(r"\s", "\0", self.text[start:self.at - 1].strip()) + ")"

    def nested(self, text):
        inner = Reader(text, "ps" if self.ps else "sh")
        inner.read()
        self.found += inner.found

    def until(self, mark):
        """The text up to mark, moving past it; all of the rest when mark is missing."""
        end = self.text.find(mark, self.at)
        end = len(self.text) if end < 0 else end
        part, self.at = self.text[self.at:end], end + len(mark)
        return part

    def single(self):
        part = self.until("'")
        while self.ps and self.text[self.at:self.at + 1] == "'":   # '' is a quote inside PowerShell's quotes
            self.at += 1
            part += "'" + self.until("'")
        return part

    def double(self):
        """The text of a double-quoted string, after its opening quote; its substitutions are read as commands."""
        part, escape = "", "`" if self.ps else "\\"
        while self.at < len(self.text):
            c = self.text[self.at]
            self.at += 1
            if c == escape:
                after = self.text[self.at:self.at + 1]
                self.at += 1
                if self.ps:
                    part += {"n": "\n", "r": "\r", "t": "\t"}.get(after, after)
                elif after != "\n":
                    part += after if after in '$`"\\' else c + after   # "C:\Git" keeps its backslash in Bash
            elif c == '"':
                if not (self.ps and self.text[self.at:self.at + 1] == '"'):
                    return part
                part += c
                self.at += 1
            elif c == "$" and self.text[self.at:self.at + 1] == "(":
                self.at += 1
                start = self.at
                self.read(")")
                part += self.inside(start)
            elif c == "`":
                start = self.at
                self.nested(self.until("`"))
                part += self.inside(start)
            else:
                part += self.variable(QUOTED) if c == "$" else c
        return part

    def read(self, closer=None):
        """Read commands up to closer, or to the end, adding each to found; return those that are not inside another."""
        text, words, word, target = self.text, [], None, False   # target: the next word is a redirection's file
        begin, here, own = self.at, self.at, []

        def end_word():
            nonlocal word, target
            if word is not None:
                if not target:
                    words.append(word)
                word, target = None, False

        def end_command():
            nonlocal words, target, begin
            end_word()
            target = False
            if words:
                sets = self.ps and re.match(CAST + BARE + r"\$", words[0])
                own.append((words, text[begin:here] if sets else ""))
                self.found.append(own[-1])
            words, begin = [], self.at

        while self.at < len(text):
            c, after, here = text[self.at], text[self.at + 1:self.at + 2], self.at
            self.at += 1
            if c == closer:
                break
            if c in " \t":
                end_word()
            elif c == "&" and self.ps and after != "&" and not words and word is None:
                words = ["&"]   # PowerShell's call operator: what follows is run, not shown
            elif c in "\n;|)" or (c == "&" and after != ">") or (self.ps and c in "{}" and not (word or "").endswith("@")):
                self.at += c == after == "&"
                end_command()
            elif c == "#" and word is None:
                self.until("\n")
                end_command()
            elif c == ("`" if self.ps else "\\"):
                self.at += 1
                if after != "\n":
                    word = (word or "") + after
            elif self.ps and c == "@" and word is None and after and after in "'\"":   # a here-string
                self.at += 1
                body = self.until("\n" + after + "@").partition("\n")[2]   # it starts on the next line
                if after == '"' and "$(" in body:
                    self.nested('"' + body.replace('"', '""') + '"')
                if after == '"':
                    body = NAMED["ps"].sub(lambda part: part[0] if part["c"] else f"{QUOTED}${{{part['a'] or part['b']}}}", body)
                word = body
            elif c == "$" and not self.ps and after and after in "'\"":   # $'a\tb', and $"a", which is "a"
                if after == "'":
                    body = ANSI.match(text, self.at + 1)
                    word = (word or "") + re.sub(r"\\(.)", lambda part: {"n": "\n", "t": "\t"}.get(part[1], part[1]), body[1],
                                                 flags=re.S)
                    self.at = body.end()
            elif c in "'\"":
                first, word = word is None, (word or "") + (self.single() if c == "'" else self.double())
                if self.ps and first and text[self.at:self.at + 1] not in tuple(" \t\r\n,;|&)}"):
                    end_word()   # in PowerShell "a"b is two arguments
            elif c == "`":
                start = self.at
                self.nested(self.until("`"))
                word = (word or "") + self.inside(start)
            elif (c == "$" or c == "@" and self.ps and word is None) and (
                    NAMED["ps" if self.ps else "sh"].match(text, here) or after == "{" and not self.ps):
                # PowerShell hands on -X$o as it is written, unlike --x=$o.
                word = (word or "") + self.variable("" if self.ps and re.fullmatch(r"-[A-Za-z_?][^:]*", word or "") else BARE)
            elif c == "$" and after == "{" or c == "{" and self.ps:
                body = self.until("}")
                if "$(" in body or "`" in body:
                    self.nested(body)
                word = (word or "") + c + body + "}"
            elif c == "{" and not ASSIGNMENT.match(word or "") and BREAK not in (word or "") and (
                    listing := BRACES.match(text, self.at)):   # x{a,b} is xa and xb; a second one in a word stays as it is
                word = BREAK.join((word or "") + part for part in listing[1].split(","))
                self.at = listing.end()
            elif c == "(" or (c in "$<>" and after == "(" and not (self.ps and c in "<>")):
                self.at += c != "("
                start, before = self.at, len(self.found)
                inner = self.read(")")
                items = listed(text[start:self.at - 1]) if self.ps and c == "(" and word in (None, "@") else None
                if items is not None:   # ('a', 'b') and @('a', 'b') stand for their items
                    word = BREAK.join(items)
                elif c == "(" and not self.ps and ASSIGNMENT.fullmatch(word or ""):   # o=(a b) sets a list and runs nothing
                    ids = {id(command) for command in inner}
                    self.found[before:] = [command for command in self.found[before:] if id(command) not in ids]
                    word += "".join(BREAK + item for command, _ in inner for item in command) or BREAK
                else:
                    word = (word or "") + (self.inside(start) if c == "$" or self.ps else "()")
            elif self.ps and c == "<" and after == "#":
                self.until("#>")
            elif c in "<>&":
                if word is not None and (word.isdigit() or word == "*"):
                    word = None   # 2> and *> name a stream, not an argument
                end_word()
                while text[self.at:self.at + 1] in tuple("<>&|"):
                    self.at += 1
                target = True
            else:
                word = (word or "") + c
        else:
            here = self.at
        end_command()
        return own


def listed(text):
    """The items of a PowerShell list of strings, variables and numbers, such as 'a', "b$c", $d, as Reader's words; None for any
    other expression and for a command, whose values the line does not show."""
    text, items = text.replace("`\n", " "), []
    if not PS_ITEMS.fullmatch(text):
        return None
    for item in re.findall(PS_ITEM, text, re.S):
        reader = Reader(item, "ps")
        reader.read()
        items.append(reader.found[-1][0][0])
    return items


def program(word):
    """The program a word names, without its folder and Windows extension."""
    return re.sub(r"\.(?:exe|cmd|bat)$", "", re.split(r"[/\\]", word.strip())[-1].lower())


def git_reason(argv):
    if len(argv) == 1 or argv[1:] in (["--version"], ["-v"], ["--help"], ["-h"]):
        return None
    return task_list.git_change_reason(["git", *argv[1:]])


def api_reason(args):
    """Why a gh api call could change something: it sends another method than GET, or fields, which make it a POST."""
    method, fields, rest = None, False, iter(args)
    for arg in rest:
        if arg == "--":   # what follows is no option
            break
        name, given, value = arg.partition("=")
        if re.match(r"-[^-]", arg):
            short = arg[1:].lstrip("i")   # -i, which only prints headers, can lead a group of short options
            name, given, value = "-" + short[:1], short[1:], short[1:].removeprefix("=")
        if EXPANSION.fullmatch(arg) or arg.startswith("-") and "$" in name:
            return "gh api gets an argument that is worked out when the line runs, and it can be an option that sends something"
        if name in API_VALUES:
            value = value if given else next(rest, "")   # the next word is its value, whatever it looks like
            method = value if name in ("-X", "--method") else method
            fields = fields or name in ("-f", "-F", "--field", "--raw-field", "--input")
    if method is not None and method.upper() != "GET":
        return f"gh api with the method {method or 'left out'} can change something"
    return "gh api with fields and no --method GET sends a POST" if fields and method is None else None


def gh_reason(argv):
    """Why a gh command line could change something, or None when it only shows something."""
    words, rest = [], argv[1:]
    if not rest or rest[0] in ("--version", "--help", "-h"):
        return None
    while rest and len(words) < 2:
        if rest[0] in ("-R", "--repo"):
            rest = rest[2:]
        elif rest[0].startswith(("-R", "--repo=")):
            rest = rest[1:]
        elif rest[0].startswith("-"):
            break
        else:
            words.append(rest[0])
            rest = rest[1:]
            if words[0] == "api":
                return api_reason(rest)
            if words[0] in GH_ALONE:
                return None
    if len(words) == 2 and words[1] in GH_ACTIONS:
        return None
    return f"gh {' '.join(words)}".strip() + " is not a gh command that only shows something"


def assigned(words, raw, shell):
    """What one command sets, as in A=1 git, export A=1, env A=1 git, a=(1 2), $a = 1, 2 or $env:A = 1: a list of its names, values
    and whether += adds them; whether only the program it runs gets them, as in the first and third; and the name and list of a
    loop, as in for a in 1 2 or foreach ($a in 1, 2), or None."""
    words = list(itertools.dropwhile(lambda word: word == "&" or word.lower() in PREFIXES, words))
    if not words:
        return [], False, None
    if shell == "ps" and program(words[0]) not in DECLARES:
        part = PS_SETS.match(raw)
        if not part:
            return [], False, None
        name, how, text = part[1] or part[2], part[3], part[4].strip()
        inner = re.fullmatch(r"@?\((.*)\)", text, re.S)
        items = listed(inner[1] if inner else text)
        if items is None:   # worked out when the line runs, so kept as Reader keeps a substitution
            items = ["$(" + re.sub(r"\s", "\0", text) + ")"]
        if how.lower() == "in":
            return [], False, (name, items)
        value = ("".join(BREAK + item for item in items) or BREAK) if text.startswith("@") or len(items) != 1 else items[0]
        return [(name, value, how == "+=")], False, None
    if len(words) > 3 and words[0] == "for" and words[2] == "in":
        return [], False, (words[1], words[3:])
    first = next((n for n, word in enumerate(words) if not ASSIGNMENT.match(word)), len(words))
    own = first < len(words) and program(words[first]) not in DECLARES
    if program(words[0]) not in DECLARES | WRAPPERS:   # only the assignments before the program
        words = words[:first]
    words = itertools.takewhile(lambda word: ASSIGNMENT.match(word) or program(word) not in GUARDED, words)
    pairs = [word.split("=", 1) for word in words if ASSIGNMENT.match(word)]
    return [(re.split(r"\W", name, maxsplit=1)[0], value, name.endswith("+")) for name, value in pairs], own, None


def total(last, value, shell):
    """What += makes of the last value a variable had. A list gets more items, though Bash adds text to a list's first item."""
    if not last.startswith(BREAK):
        if not last or not value.startswith(BREAK):
            return last + value
        if shell == "ps":
            return last + value[1:].replace(BREAK, " ")
        last = BREAK + last.replace(BARE, QUOTED)   # text is not split when it is set
    elif shell == "sh" and not value.startswith(BREAK):
        first, *rest = last[1:].split(BREAK)
        return BREAK + BREAK.join([first + value.replace(BARE, QUOTED), *rest])
    return BREAK + BREAK.join(part for part in (last[1:], value.removeprefix(BREAK)) if part)


def variable_reason(name, value):
    """Why a variable set beside a git command could change what Git or gh runs, or None."""
    if not RUNS_PROGRAM.fullmatch(name) or name.upper().endswith("PAGER") and value.strip() in ("", "cat"):
        return None
    return f"the variable {name} can make Git or gh run another program"


def change(items, how, whole):
    """The items of a variable after Bash's ${name...} has changed each, or, with whole, has taken a part of the list."""
    kind = how[0]
    if kind in ",^":
        case = str.lower if kind == "," else str.upper
        return [case(item) if len(how) > 1 else case(item[:1]) + item[1:] for item in items]
    if kind == ":":
        first, _, count = how[1:].partition(":")

        def cut(value):
            begin = int(first) if int(first) >= 0 else len(value) + int(first)
            return value[begin:begin + int(count) if count else None] if begin >= 0 else value[:0]
        return cut(items) if whole else [cut(item) for item in items]
    twice = how[1:2] == kind
    pattern, _, new = how[1 + twice:].partition("/") if kind == "/" else (how[1 + twice:], "", "")
    head, star, tail = pattern.partition("*")

    def found(item, begin, last):
        """Where the pattern stands in the item from begin on: its start and end, the longest when last is true."""
        at = item.find(head, begin)
        if at < 0 or not star:
            return at, at + len(head)
        stop = (item.rfind if last else item.find)(tail, at + len(head))
        return (at, stop + len(tail)) if stop >= 0 else (-1, 0)

    def without(item):
        if kind == "%":   # the same from the end
            stop = len(item) - len(tail if star else head)
            if stop < 0 or not item.endswith(tail if star else head):
                return item
            at = stop if not star else item.find(head, 0, stop) if twice else item.rfind(head, 0, stop)
            return item[:at] if at >= 0 else item
        at, stop = found(item, 0, twice)
        return item[stop:] if at == 0 else item

    def replaced(item):
        made, begin = "", 0
        while True:
            at, stop = found(item, begin, True)
            if at < 0 or stop == at:
                return made + item[begin:]
            made, begin = made + item[begin:at] + new, stop
            if not twice or star and begin == len(item):
                return made + item[begin:]
    return [replaced(item) if kind == "/" else without(item) for item in items]


def forms(text, names, shell):
    """Text once for each choice among the values that the same line gives its variables, each variable once, and None after them
    when there are too many to follow. Where a value separates words, BREAK stands."""
    def put(part):   # value in the place of a variable: Bash splits it unless it is quoted, PowerShell hands on a list's items
        mark, _, index = part.groups()
        index, _, how = (index or "")[1:-1].partition(CHANGED)
        index = index and f"[{index}]"
        many, items = value.startswith(BREAK), value.removeprefix(BREAK).split(BREAK)
        if how:
            if not many or not index:
                items = items[:1]
            items = change(items, how, many and index in ("[@]", "[*]")) or [""]
        number = re.fullmatch(r"\[(-?\d{1,9})\]", index or "[0]")
        if shell == "sh" and number:   # $a is the first item of a Bash list
            at = int(number[1])
            text = items[at] if (-len(items) if many else 0) <= at < len(items) else ""
        elif mark == QUOTED and (shell == "ps" or index == "[*]"):
            text = " ".join(items)
        else:
            text = BREAK.join(items) or BREAK * many
        if mark == QUOTED:
            return text.replace(BARE, QUOTED)
        return re.sub(r"\s+", BREAK, text).replace(QUOTED, BARE) if shell == "sh" else text

    order = {name: n for n, name in enumerate(names) if names[name]} if BARE in text or QUOTED in text else {}
    waiting, start = [(text, frozenset())], _steps[0]
    while waiting:
        if _steps[0] >= min(start + MAX_FORMS, MAX_STEPS):
            yield None
            return
        text, done = waiting.pop()
        _steps[0] += 1 + len(text) // 500
        if CHANGED + "?" in text and any(name.lower() in names for part in VARIABLE.finditer(text)
                                         if CHANGED + "?" in (part[3] or "") for name in re.findall(r"\w+", part[3])):
            _unread[0] = True
            yield None
            return
        # The one set last goes first, since its value can hold the others.
        name = max((name for part in VARIABLE.finditer(text) if (name := part[2].lower()) in order and name not in done),
                   key=order.get, default=None)
        if name is None:
            yield text.replace(BARE, "").replace(QUOTED, "")
            continue
        values = names[name]
        if any(CHANGED in (part[3] or "") for part in VARIABLE.finditer(text) if part[2].lower() == name) and any(
                BARE in value or QUOTED in value or len(value) > MAX_CHANGED for value in values):   # only a whole value can be changed
            others = {other: values for other, values in names.items() if other != name}
            values = list(dict.fromkeys(form for value in values for form in forms(value.replace(BARE, QUOTED), others, shell)))
            if any(value is None or len(value) > MAX_CHANGED for value in values):
                _unread[0] = True
                yield None
                return
        for value in values:
            waiting.append((VARIABLE.sub(lambda part: put(part) if part[2].lower() == name else part[0], text), done | {name}))


def expanded(words, names, shell):
    """The arguments that the shell makes of a command's words, once for each choice among the values that the same line gives its
    variables, and None after them when there are too many to follow."""
    if shell == "ps":   # a comma with a space beside it only separates arguments
        words = [word.strip(",") for word in words if word.strip(",") or not word]
        words = [word if VARIABLE.fullmatch(word) else word.replace(BARE, QUOTED) for word in words]   # x$list is one argument
    different = list(dict.fromkeys(words))
    for form in forms(JOIN.join(different), names, shell):
        if form is None:
            yield None
            return
        made = {word: [part for part in text.split(BREAK) if part or BARE not in word and BREAK not in text]   # an empty $o is none
                for word, text in zip(different, form.split(JOIN))}
        argv = [part for word in words for part in made[word]]
        yield argv
        if shell == "ps" and "" in argv:   # Windows PowerShell does not hand on an empty argument
            yield [part for part in argv if part]


def argv_reason(words, shell, depth, names, ran):
    """Why the program that a command's arguments run could change something; ran gets its name when it is git or gh."""
    while words and (UNSET.fullmatch(words[0]) or COMPUTED.fullmatch(words[0])):
        if GIT_NAME.fullmatch(words[0]) or COMPUTED_GIT.fullmatch(words[0]):
            return UNREADABLE
        words = words[1:]   # it may be empty or a wrapper, so the next word may be the program
    if not words:
        return None
    name = program(words[0])
    if name in GUARDED:
        ran.append(name)
        return (git_reason if name == "git" else gh_reason)(words)
    if name not in RUNNERS or name == "command" and words[1:2] in (["-v"], ["-V"]):   # command -v git shows where git is
        return None
    if name == "eval":
        return text_reason(" ".join(words[1:]), shell, depth + 1, names, ran)
    if name in ("start", "start-process", "saps"):   # -ArgumentList 'a','b' is one word here
        words = [part for word in words for part in word.split(",") if part]
    elif name == "cmd":
        words = [word.replace("^", "") for word in words]   # cmd's escape character
    elif name == "env":   # -S takes a whole command line
        words = [re.sub(r"^(?:-\w*S|--split-string=)", "", word) for word in words]
    if name == "find":   # only what -exec and its kind run is a command; git elsewhere is a name to look for
        starts = [n for n, word in enumerate(words) if word in ("-exec", "-execdir", "-ok", "-okdir")] + [len(words)]
        return next((reason for n, end in zip(starts, starts[1:])
                     if (reason := argv_reason(words[n + 1:end], shell, depth, names, ran))), None)
    inner = SHELLS.get(name) or shell
    if name in SHELLS or name in TEXT_WRAPPERS:
        for word in words[1:]:
            if name in SHELLS and COMPUTED_GIT.fullmatch(word):
                return UNREADABLE
            if re.search(r"\s", word) and (reason := text_reason(word, inner, depth + 1, names, ran)):
                return reason
    for n, word in enumerate(words[1:-1], 1):
        if program(word) in TEXT_PROGRAMS:
            break
        if name in REREADERS and program((word.split() or [""])[0]) in GUARDED | SHELLS.keys():
            return text_reason(" ".join(words[n:]), inner, depth + 1, names, ran)
        if program(word) in GUARDED or name in WRAPPERS and program(word) in SHELLS:
            return argv_reason(words[n:], shell, depth, names, ran)
        if name in WRAPPERS and (GIT_NAME.fullmatch(word) or COMPUTED_GIT.fullmatch(word)):
            return UNREADABLE
    return None


def command_reason(words, shell, depth, names, ran):
    """Why one simple command could change something with any of the values this line gives its variables, which names holds. ran
    gets the name of each git or gh it runs, also through a wrapper or another shell."""
    words, called = list(words), shell == "sh"
    while words:
        if words[0].lower() in PREFIXES or (shell == "sh" and ASSIGNMENT.match(words[0])):
            words.pop(0)
        elif shell == "ps" and words[0] in ("&", "."):   # without one of these, PowerShell only shows a variable
            words.pop(0)
            called = True
        elif shell == "sh" and "{" in words[1:3]:   # a function: f() { or function f {
            del words[:words.index("{") + 1]
        elif shell == "ps" and len(words) > 1 and words[1] in ("=", "+="):
            del words[:2]
        elif shell == "ps" and PS_ASSIGNMENT.match(words[0]):
            words[0] = PS_ASSIGNMENT.sub("", words[0], count=1)
        else:
            break
    if not words or not called and re.match(rf"[{BARE}{QUOTED}]?[$@]|.*{BREAK}", words[0], re.S):   # a PowerShell expression
        return None
    if not re.search(f"[${BREAK}]", words[0]) and program(words[0]) not in RUNNERS:
        return None
    _unread[0] = False
    for argv in expanded(words, names, shell):
        if argv is None and _unread[0] and program(words[0]) not in GUARDED and not any(
                MENTIONS.search(text) for text in (*words, *(value for values in names.values() for value in values))):
            return None   # it is no git or gh, such as a line of JavaScript with ${...} that the command writes to a file
        if reason := UNFOLLOWED if argv is None else argv_reason(argv, shell, depth, names, ran):
            return reason
    return None


def commands_in(text, shell):
    reader = Reader(text.replace("\r\n", "\n"), shell)
    while reader.at < len(reader.text):   # a stray closing bracket ends one read, not the line
        reader.read()
    return reader.found


def text_reason(text, shell, depth=0, names=None, ran=None):
    bare = QUOTING.sub("", text)
    if not names and not any(map(MENTIONS.search, (text, bare, LINE_BREAK.sub(" ", text)))) and not GLUED.search(bare):
        return None
    if depth > MAX_DEPTH:
        return "the line hands text from shell to shell too many times to be read"
    _steps[0] += 1 + len(text) // 500 + len(names or ()) // 200   # the names are copied for each text
    if _steps[0] > MAX_STEPS:
        return UNFOLLOWED
    names = {name: list(values) for name, values in (names or {}).items()}
    lasting, commands, loops = None, [], []   # lasting: a variable that every program of the line gets, for example by export
    for words, raw in commands_in(text, shell):
        pairs, own, loop = assigned(words, raw, shell)
        for name, value, added in pairs:
            values = names.setdefault(name.lower(), [])
            if added and values:
                value = total(values[-1], value, shell)
            if value not in values:
                values.append(value)
        reason = next((reason for name, value, _ in pairs if (reason := variable_reason(name, value))), None)
        lasting = lasting or (None if own else reason)
        commands.append((words, reason if own else None))
        if loop:
            names.setdefault(loop[0].lower(), [])   # its values follow, once every other value is known
            loops.append(loop)
    for name, items in loops:
        made = [value for argv in expanded(items, names, shell) for value in (["$()"] if argv is None else argv or [""])]
        names[name.lower()] = list(dict.fromkeys(names[name.lower()] + made))
    for name, values in names.items():   # a Bash list gets the words of $a, and the items of "${a[@]}", as items of its own
        if shell == "sh" and any(BARE in value or QUOTED in value for value in values if value.startswith(BREAK)):
            names[name] = list(dict.fromkeys(value if argv is None else BREAK + BREAK.join(argv) for value in values for argv in (
                expanded(value[1:].split(BREAK), names, shell) if value.startswith(BREAK) else [None])))
    for words, risky in commands:
        runs = []
        if reason := command_reason(words, shell, depth, names, runs):
            return reason
        if runs and (risky or lasting):   # a pager for man is none of Git's
            return risky or lasting
        if ran is not None:
            ran += runs
    return None


def refusal(command, shells):
    """Why a command line could change something through git or gh, read as each of the shells named, "sh" for Bash and
    "ps" for PowerShell; None when it only reads or runs neither. A variable that the line sets the way only the other shell does is
    not set in this one: the line is refused when it could change something without it and also with a word in its place, since
    git -C $a status -sb only fails without it."""
    command, _steps[0] = MARKS.sub("", command), 0
    try:
        sets = {shell: {name.lower() for words, raw in commands_in(command, shell) for pairs, _, loop in [assigned(words, raw, shell)]
                        for name in [*(pair[0] for pair in pairs), *(loop or ())[:1]]} for shell in shells} if len(shells) > 1 else {}
        for shell in shells:
            other = set().union(*sets.values()) - sets.get(shell, set())
            reasons = [text_reason(command, shell, names=dict.fromkeys(other, [value])) for value in (("", "${unset}") if other else ("",))]
            if all(reasons):
                return reasons[0]
        return None
    except RecursionError:
        return "the line nests its brackets too deep to be read"
