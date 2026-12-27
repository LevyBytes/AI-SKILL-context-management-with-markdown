#!/usr/bin/env python3
"""Tell whether a shell command runs a Git or gh command that could change something.

Usage:
  python git_guard.py --self-test --work <folder>

context_hooks.py calls refusal() before every shell command of an agent. A git command passes only when tasks.py's
read-only list holds its subcommand, and a gh command only when it does nothing but show something; everything else is
refused, so a command nobody thought of is refused too.

The command line is read as Bash or PowerShell reads it: chained commands, subshells, substitutions, script blocks,
variables set first, wrappers such as xargs and sudo, and text handed to another shell, such as bash -c "...", also
behind a wrapper. A program or an option in a variable, such as $g, ${g}t or $options, is followed when the line sets the
variable, by an assignment or a loop, and becomes the arguments that the shell makes of it: Bash splits $o at its spaces
and keeps "$o" whole, or splits it where the line's IFS says, and PowerShell hands on a string whole and a list item by
item. Every value that the line gives a variable is checked, after what Bash does to it, as in ${o,,} or ${o%/*}. A value is
worked out where it is set, so g=${g}t adds to what g held before, and in Bash g and G are two variables. A
program that a substitution works out, such as $(command -v git), is refused. A variable that makes Git or gh run
another program, such as GIT_PAGER, is refused when Git or gh gets it. Text that only mentions git, in quotes, a comment
or another program's argument, is not a command and passes.

A line can also run what it does not show as a command: "$@" in a function, a variable that read fills, an alias, or text
that echo or <<< hands to a shell. When it does, each git or gh that the line names, also in quotes or in the value of a
variable, is judged as a command, so such a line can be refused for a git push that it only names. A line that this
script fails to read is refused.

It cannot see what is not on the command line: what a script, inline code, an encoded PowerShell command or an alias or
link made earlier runs, an option in a variable whose value the line does not show, and a program that Git's own settings
name for a command that reads, such as a textconv driver, an external diff or fsmonitor. The project's written rule
covers those.

It reads text only: it starts no process, writes nothing and runs no Git.
"""
import argparse
import itertools
import random
import re
import sys
import time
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
COMMAND_SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
SHELL_OPTION = re.compile(r"-(?P<letters>[A-Za-z]*)|\+[A-Za-z]+|--[a-z-]*")
VALUED = re.compile(r"[-+][A-Za-z]*[oO][A-Za-z]*|--(?:rcfile|init-file)")   # such an option of a shell takes the next word
# In the text of bash -c, what stands for all the words that follow it, and what gives $1 and so on other values or uses them in a way
# that is not followed: shift, set -- a, a function, a for without in, or ${@/a/b}. The last one finds $1 or $@, which
# in that text can be the ones of the shell around bash -c.
GIVEN = re.compile(r"\$(?:([@*])|\{([@*])(:[^{}]*)?\})")
MOVES = re.compile(r"\bshift\b|\bset\s+(?!(?:[-+]\w*o\s+\w+|[-+][a-np-z]+)\s*(?:[;&|\n]|$))|\(\s*\)|\bfunction\s|"
                   r"\bfor\s+\w+\s*(?:;|\n|do\b)|\$\{[@*][^:}]")
OUTER = re.compile(r"\$(?:\{\d|\{?[@*])")
WRAPPERS = {"sudo", "doas", "env", "time", "timeout", "nohup", "nice", "ionice", "stdbuf", "setsid", "command", "builtin",
            "exec", "xargs", "parallel", "watch", "winpty", "start", "start-process", "saps", "call", "find", "su", "runuser",
            "script", "flock", "strace", "ltrace", "setarch", "taskset", "chrt", "unbuffer", "chronic", "busybox", "chroot",
            "unshare", "nsenter", "setpriv", "prlimit", "systemd-run", "gsudo", "runas", "wt"}
# These also take a whole command line as one argument.
TEXT_WRAPPERS = {"watch", "parallel", "env", "su", "runuser", "script", "flock", "runas"}
# These join their arguments and read the text again, as eval does, so that a space inside an argument separates words too.
REREADERS = {"ssh", "wsl", "powershell", "pwsh", "watch", "parallel", "start", "start-process", "saps"}
RUNNERS = GUARDED | WRAPPERS | SHELLS.keys()
STARTS = {"start", "start-process", "saps"}
# The options of a wrapper or shell that stand alone, as letters and as long names. Any other can take the next word as its value,
# as in env -u echo git push, where echo is no program.
SHELL_LETTERS = "abcefhiklmnprstuvxBCEHPT"
ALONE = {"sudo": "ABbEeHiKklNnPSsVv", "doas": "Lns", "env": "0iv", "time": "apqvV", "timeout": "fpv", "nice": "0123456789", "ionice": "t",
         "xargs": "0eiloprtx", "watch": "bcCdegprtwx", "command": "pvV", "exec": "cl", "setsid": "cfw", "parallel": "0kmqtuvxX",
         "ssh": "46AaCfGgKkMNnqsTtVvXxYy", "wsl": "e", **dict.fromkeys(("bash", "sh", "zsh", "dash", "ksh"), SHELL_LETTERS)}
LONG_ALONE = frozenset(
    "-- --askpass --background --bell --login --non-interactive --no-update --preserve-env --preserve-groups --remove-timestamp "
    "--reset-timestamp --set-home --shell --stdin --validate --debug --ignore-environment --null --portability --append --quiet --verbose "
    "--foreground --preserve-status --eof --exit --interactive --max-lines --no-run-if-empty --open-tty --replace --show-limits --beep "
    "--chgexit --color --differences --errexit --exec --no-color --no-rerun --no-title --no-wrap --precise --ctty --fork --wait --bar --bg "
    "--dry-run --eta --fg --keep-order --line-buffer --lb --link --pipe --progress --quote --shuf --tty --ungroup --will-cite "
    "--xargs --system".split())
PS_ALONE = re.compile(r"-(?:c|com\w*|no\w*|sta|mta|i|int\w*|l|login|f|file)", re.I)   # PowerShell's own
# Programs that take git as text: behind one of these, a wrapper's git is an argument and not a command.
TEXT_PROGRAMS = {"grep", "egrep", "fgrep", "rg", "ls", "echo", "printf", "cat", "which", "where", "sed", "awk", "man",
                 "test"}
DASHED = re.compile(r"git-[a-z][a-z-]*")   # git-push, which is git push
PS_SHOWS = re.compile(r"(?:get|test|select|write|out|format|measure)-|.*\s")   # cmdlets that only show their arguments, and a string
ALIASES = {"alias", "set-alias", "new-alias", "sal", "nal"}
FEEDS = {"xargs", "parallel"}   # what another program gives them follows the command that they start
TAKES_INPUT = {"read", "mapfile", "readarray"}   # what another program or <<< gives them becomes a variable
# What Reader puts into a word for the steps after it; refusal takes these characters out of a line first. JOIN goes between
# words, BARE and QUOTED before a variable outside and inside double quotes, and BREAK where one word becomes two arguments. A
# list is its items with BREAK before each, or BREAK alone.
JOIN, BARE, QUOTED, BREAK = "\1", "\2", "\3", "\4"
CUT = "\6"   # an argument that stands for those that are left out when brackets make too many
VOID = "\7"   # an empty argument that a value splits into, and before a value that any index of its variable can give
CHANGED = "\5"   # in a variable's index, before what Bash does to its value, as in ${o,,}, or before ? and the names in one not followed
MARKS = re.compile("[\1-\7]")
HIDING = re.compile("[\0-\7]")   # these marks in the line itself, and the NUL, which Bash leaves out
# A variable on the line, as $a, ${a}, Bash's ${a[0]} and ${a:-b} or PowerShell's @a, and the same in Reader's words, where it has a
# mark, its name in braces and a Bash list's index.
NAMED = {"sh": re.compile(r"\$(?:(?P<a>[A-Za-z_]\w*|\d)|\{(?P<b>\w+(?:\[[^\]$`(]*\])?)\}|"
                          r"\{(?P<c>\w+):?[-=+](?P<other>[^{}$`()'\"\\]*)\})"),
         "ps": re.compile(r"\$(?:(?P<a>(?:\w+:)?\w+)|\{(?P<b>(?:\w+:)?\w+)\})|@(?P<c>\w+)")}
# What Bash's ${name...} can do to a value here: change its case, cut a pattern from an end, replace one, or take a part of it.
PLAIN = r"[^\[\]$`'\"\\{}()?*%s]*"   # in a pattern, which is followed as plain text with one star at most
CHANGE = re.compile(r",,?|\^\^?|(?:##?|%%?)" + PLAIN % "" + r"\*?" + PLAIN % "" + r"|//?(?=[^/#%])" + PLAIN % "/" + r"\*?" + PLAIN % "/"
                    + r"(?:/" + PLAIN % "" + r")?|:\s*(?:-?\d{1,9}\s*)?(?::\s*(?:-?\d{1,9}\s*)?)?")
MAX_CHANGED = 2000   # the characters of a value that is changed
LITERAL = re.compile(rf"(?<![{BARE}{QUOTED}])\$(?:(\w+)|\{{(\w+)\}})")   # $a or ${a} that quotes kept as text
VARIABLE = re.compile(rf"([{BARE}{QUOTED}])[$@]\{{(?:\w+:)?(\w+)(\[[^\]]*\])?\}}")
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=")
DECLARES = {"export", "declare", "typeset", "local", "readonly", "set"}
# PowerShell's [string[]], several in a row or none. Each group ends at a space or where no other one starts, so that a line can
# be read in one way only and a long row of them takes no time.
CAST = r"(?:\[[\w.\[\]]+\](?:\s+|(?!\[)))*"
ATTRIBUTES = r"(?:\[(?:[\w.\[\]]|\([^()]*\))+\](?:\s+|(?!\[)))*"   # the same with [ValidateSet('a')], which can stand before a variable
PS_ASSIGNMENT = re.compile(CAST + BARE + r"\$\{[\w:]+\}\+?=(?=.)")
# What a PowerShell command sets, $a = 'x', $a += 'x' or, in foreach, $a in 'x', 'y': its name, how, and the values' text.
PS_SETS = re.compile(rf"\s*{ATTRIBUTES}\$(?:\{{(?:\w+:)?(\w+)\}}|(?:\w+:)?(\w+)\b)\s*(\+?=(?!=)|in\b)\s*{CAST}(.*)", re.S | re.I)
PS_ITEM = r"""(?:'(?:[^']|'')*'|"(?:[^"`]|`.|"")*"|\$(?:\{[^}]*\}|(?:\w+:)?\w+)|\d+)"""
PS_ITEMS = re.compile(rf"[\s,]*(?:{PS_ITEM}(?=[\s,]|$)[\s,]*)*", re.S)
ANSI = re.compile(r"((?:[^'\\]|\\.)*)'?", re.S)   # the text of Bash's $'a\tb'
ANSI_CODE = re.compile(r"\\(?:([0-7]{1,3})|x\{([0-9a-fA-F]*)\}?|x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|c(.)|(.))",
                       re.S)
ANSI_LETTERS = dict(zip("abeEfnrtv\\'\"?", "\a\b\x1b\x1b\f\n\r\t\v\\'\"?"))
PS_CODE = re.compile(r"`u\{([0-9a-fA-F]{1,6})\}")   # PowerShell 7's `u{67}, which is g
# The parts of a Bash word in which its {a,b} is looked for: something quoted, escaped or worked out is one part.
PART = re.compile(r"\\.|\$?'(?:(?<=\$')(?:[^'\\]|\\.)*|[^']*)'|\"(?:[^\"\\]|\\.)*\"|`[^`]*`|\$\{[^}]*\}|"
                  r"\$\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)|[^\s;|&<>()]", re.S)
BETWEEN = re.compile(r"(?:([a-zA-Z])\.\.([a-zA-Z])|(-?\d+)\.\.(-?\d+))(?:\.\.(-?\d+))?")   # Bash's {a..c} and {1..9..2}, without the brackets
# A variable that is a part of a word or changed, as in ${g}t, or one that says how values split or join.
GLUED = re.compile(r"\w\$|\$\w+\$|\$\{[\w:]+\}[\w$]|\$\{[^}]*[^\w:}]|\$\{\w+:\d|\w\s*\+=|\bIFS=|\$(?:\w+:)?OFS\b", re.I)
ADJACENT = re.compile(r"\$(?:\w+|\{[^}]*\})[\\`'\"]+[\w$]")   # the same with a quote between the two, as in $g"t"
# What can run a command again, or later than where it stands: a loop, a function, a script block for each item.
LOOPS = {"for", "while", "until", "select", "do", "function"}
BRANCHES = re.compile(r"\b(?:if|elif|else|case|switch|try|catch)\b|&&|\|\|", re.I)
REPEATS = re.compile(r"\b(?:for|foreach|while|until|do|function|filter|select|foreach-object)\b|\(\s*\)|%\s*\{", re.I)
UNSET = re.compile(r"[$@]\{[^}]*\}|\$(?:(?:\w+:)?\w+|[@*])")   # a program that is a variable the line does not set
COMPUTED = re.compile(r"\$\(.*\)(?:\.\w+)*", re.S)   # how Reader keeps a substitution, its spaces turned into NUL
# A program word whose value the line does not show, but which names git: $(command -v git), unlike $(git rev-parse HEAD),
# whose output is a word and no program, and a variable such as $GIT.
COMPUTED_GIT = re.compile(r"\$\((?!(?:[^\0]*[/\\])?(?:git|gh)(?:\.exe)?\b).*(?<![a-z])(?:git|gh)(?![a-z]).*\)(?:\.\w+)*",
                          re.S | re.I)
GIT_NAME = re.compile(r"\$\{?(?:env:)?(?:git|gh)(?:_?(?:bin|cmd|exe|path))?\}?", re.I)
UNREADABLE = "the program it runs is worked out when the line runs, and it can be git or gh"
UNKNOWN = "${?}"   # the value of a variable that is set but not followed
AGAIN = "~"   # after the name of a variable whose value grows from itself in a loop or a function
KEYED = re.compile(r"\[[^\]]*\]=")   # the index of an item in a=([1]=x [b]=y)
UNFOLLOWED = "its variables or brackets give too many words, or its variables are changed in a way that cannot be followed"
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
GIT_BLOCKS = 5   # the version of the Git blocks: raise it here and in check_hooks.py, context_hooks.py and tasks.py together, see check_hooks.py
MAX_DEPTH = 5
MAX_HELD = 8   # the latest values of a variable that a value set from it is worked out with
MAX_FORMS = 5000   # the steps that text with variables is followed for; long text takes more than one at a time
MAX_STEPS = 50000   # the same for all the text of one command line, and the characters that its brackets make
_steps = [0]   # taken for the line that refusal is judging
_made = [0]   # the characters that brackets made in this reading of it
_unread = [False]   # whether forms met a change that it does not follow
_loose = [False]   # whether the line runs a program, or reads commands, that it does not show, such as "$@" in a function
HIDDEN = 1000   # the first number of a $1 that stands for a value the line does not show
_own = [False]   # whether such a program gets words that would make git or gh change something, as in f() { $1 push; }; f git status


class Reader:
    """Splits a command line into simple commands. Each is a pair: its words, with quotes and escapes resolved and variables
    marked, and its own text when it is a PowerShell command that can set a variable. The text is None for a value that a variable can
    have beside its own, as in ${a:-b}."""

    def __init__(self, text, shell):
        self.text, self.ps, self.at, self.found = text, shell == "ps", 0, []
        self.plain = 0   # up to here no bracket makes words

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
            self.found += [([f"{name}={part['other']}"], None), ([f"{name}=${{{name}}}"], None)]
        return f"{mark}{part[0][0]}{{{name}}}"

    def changed(self, mark):
        """Bash's ${...} that is more than a name, from its bracket on: ${o,,}, ${#a[@]} or ${a:-"$b"}."""
        if self.text[self.at + 1:self.at + 2] in tuple(" \t\n|"):   # Bash 5.3 runs ${ command; } as it runs $(command)
            self.at += 2
            start = self.at
            self.read("}")
            return self.inside(start)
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
                self.found += [*reader.found, ([f"{both}={item}{mark}${{{name}{index or ''}}}"], None), ([f"{both}={item}{value}"], None)]
                self.found += [([f"{name}={value}"], None)] * (other[1] == "=")
                mark, index = (QUOTED, "[@]") if whole else (mark, index if item else "")
                return f"{mark}${{{both}{index}}}"
        elif "$(" in body or "`" in body:
            self.nested(body)
        if name and not sign and CHANGE.fullmatch(rest):
            return f"{mark}${{{name}[{(index or '[]')[1:-1]}{CHANGED}{rest}]}}"
        if rest and rest[0] not in ":#%/^,@~-=+?[" + "*" * (sign == "!") if name else re.match(r"[)\].,;&<>/%'\\\[]|\"(?!\$)", body):
            return "${}"   # Bash runs nothing with it, such as JavaScript's ${ids.map(...)} in a text
        found = " ".join(re.findall(r"[A-Za-z_]\w*", body)) or "0"
        return f"{mark}${{{found.split()[0]}[{CHANGED}?{found}]}}"

    def inside(self, start):
        """A substitution's text from start, as one word of the command around it: $(which git) without its spaces."""
        return "$(" + re.sub(r"\s", "\0", self.text[start:self.at - 1].strip()) + ")"

    def spread(self, began):
        """Put the words that Bash makes of a word with {a,b} or {a..c} in its place, as Bash does before anything else, and read
        them from there; False when the bracket just read makes none. The word starts at began."""
        here = end = self.at - 1
        if here < self.plain:
            return False
        parts = [self.text[began:here]] * (began < here)
        while part := PART.match(self.text, end):
            parts.append(part[0])
            end = part.end()
        self.plain = end
        words = spread(parts, MAX_STEPS - _made[0]) or [spread(parts, None)[0], CUT]
        if words == [literal(parts)]:
            return False
        made = " ".join("\\" * word.startswith("#") + word for word in words) + " "   # such a # starts no comment
        _made[0] += len(made)
        self.text, self.at, self.plain = self.text[:began] + made + self.text[end:], began, 0
        return True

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
        cases = groups = 0   # the case commands and { groups that are open here: the ) of a pattern ends no substitution
        begin, here, own, began = self.at, self.at, [], self.at   # began: where the word starts

        def end_word():
            nonlocal word, target
            if word is not None:
                if not target:
                    words.append(word)
                word, target = None, False

        def end_command():
            nonlocal words, target, begin, cases
            end_word()
            target = False
            if words:
                first = "" if self.ps else next((one for one in words if one not in PREFIXES), "")
                cases = cases + 1 if first == "case" and "in" in words else max(cases - (first == "esac"), 0)
                sets = self.ps and PS_SETS.match(text, begin, here)
                own.append((words, text[begin:here] if sets else ""))
                self.found.append(own[-1])
            words, begin = [], self.at

        while self.at < len(self.text):
            text = self.text   # with the words that brackets made, also inside a substitution
            c, after, here = text[self.at], text[self.at + 1:self.at + 2], self.at
            began = here if word is None else began
            self.at += 1
            if c == closer != "}":
                end_command()
                if not cases:
                    break
            elif closer == "}" and c in "{}" and word is None and (
                    all(one in PREFIXES for one in words) if c == "}" else after in tuple(" \t\n") and (
                        all(one in PREFIXES for one in words) or words[-1].endswith("()") or words[0] == "function")):
                if c == "}" and not groups:   # a bracket of ${ command; } counts only where a command can start
                    end_command()
                    break
                groups, word = groups + (1 if c == "{" else -1), c
            elif c in " \t":
                end_word()
            elif c == "&" and self.ps and after != "&" and not words and word is None:
                words = ["&"]   # PowerShell's call operator: what follows is run, not shown
            elif c in "\n;|)" or (c == "&" and after != ">") or (self.ps and c in "{}" and not (word or "").endswith("@")):
                self.at += c == after == "&"
                end_command()
            elif c == "#" and word is None:
                self.until("\n")
                end_command()
            elif c == "(" and not self.ps and word is None and (cases and not words or words[-1:] == ["in"] and "case" in words):
                end_command()   # the pattern of a case can stand in brackets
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
                    word = (word or "") + ansi(body[1])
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
            elif c == "{" and not self.ps and (word or "").endswith("()") and after in tuple(" \t\n"):   # f(){ is f() {
                end_word()
                word = c
            elif c == "{" and not (ASSIGNMENT.match(word or "") and all(ASSIGNMENT.match(one) or one in PREFIXES for one in words)) and (
                    self.spread(began)):   # x{a,b} is xa and xb, but not in o={a,b} before a command
                word = None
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
                if word is not None and (word.isdigit() or word == "*" or not self.ps and re.fullmatch(r"\{\w+\}", word)):
                    word = None   # 2>, *> and {name}> name a stream, not an argument
                end_word()
                while text[self.at:self.at + 1] in tuple("<>&|"):
                    self.at += 1
                if text[here:self.at] == "<<<":   # its text is no argument, but a shell or read can take it as input
                    self.nested("\\<\\<\\< " + text[self.at:].lstrip(" \t").partition("\n")[0])
                target = True
            else:
                word = (word or "") + c
        else:
            here = self.at
        end_command()
        return own


def literal(parts):
    return "".join("\\{" if part == "{" else part for part in parts)   # it stays a bracket when the words are read


def spread(parts, room):
    """The words that Bash makes of a word, given as its parts, with its {a,b} and {a..c}, or None when they have more characters
    than room; without room, only the first one."""
    count, open_, pairs = len(parts), [], {}
    for n, part in enumerate(parts):
        if part == "{":
            open_.append(n)
        elif part == "}" and open_:
            pairs[open_.pop()] = n
    # Where a bracket that is read from here on ends, before and after a comma or .. of its own: until then a } is text, so {a},b} is a} and b.
    before, after = [None] * (count + 1), [None] * (count + 1)
    for n in reversed(range(count)):
        behind = pairs.get(n, count - 1) + 1 if parts[n] == "{" else n + 1
        splits = parts[n] == "," or parts[n:n + 2] == [".", "."] and parts[n + 2:n + 3] != ["}"]
        before[n], after[n] = after[behind] if splits else before[behind], n if parts[n] == "}" else after[behind]
    made, at, start = [""], 0, 0
    while at < count:
        while start < count and (parts[start] != "{" or before[start + 1] is None or start == at and parts[start + 1] == "}"):
            start += 1
        end, commas, n = before[start + 1] if start < count else count, [start], start + 1
        while n < end:
            commas += [n] * (parts[n] == ",")
            n = pairs[n] + 1 if parts[n] == "{" else n + 1
        items = [parts[a + 1:b] for a, b in zip(commas, [*commas[1:], end])] if commas[1:] else between("".join(parts[start + 1:end]))
        plain = literal(parts[at:start if items else end + 1])   # {a..x{b,c}} stays as it is, though Bash can still read its inner one
        choices = [word for item in (items if room is not None else items[:1]) for word in spread(item, room) or [None]] or [""]
        if None in choices or room is not None and len(made) * len(choices) > 1 and (
                sum(len(word) + len(plain) + 1 for word in made) * len(choices) + sum(map(len, choices)) * len(made) > room):
            return None
        made, at = [word + plain + choice for word in made for choice in choices], end + 1
        start = at
    return made


def between(text):
    """The letters or numbers that a..c or 1..9..2 stands for, or [] when it is neither. Of many numbers only the first and the last, since
    no number changes what a program does."""
    part = BETWEEN.fullmatch(text)
    if not part:
        return []
    if part[3]:
        return list(dict.fromkeys((part[3], part[4])))
    first, last, step = ord(part[1]), ord(part[2]), abs(int((part[5] or "1")[:9])) or 1   # no longer step finds a second letter
    letters = map(chr, range(first, last + 1, step) if first <= last else range(first, last - 1, -step))
    return [letter if letter.isalnum() else "\\" + letter for letter in letters]


def ansi(text):
    """The text of Bash's $'...' as Bash hands it on: \\x67, \\147 and \\u0067 are g, and a NUL ends it."""
    def one(part):
        octal, braced, *digits, control, letter = part.groups()
        if octal or braced is not None:
            return chr((int(octal, 8) if octal else int(braced or "0", 16)) & 255)
        if any(digits):
            return chr(min(int("".join(filter(None, digits)), 16), 0x10FFFF))
        return chr(ord(control) & 31) if control else ANSI_LETTERS.get(letter, part[0])
    return MARKS.sub("\6", ANSI_CODE.sub(one, text).partition("\0")[0])   # what it writes is never one of Reader's marks


def ps_codes(text):
    """PowerShell text with each `u{...} written out; one that is no letter, digit or part of an option or path is _."""
    return PS_CODE.sub(lambda part: made if re.match(r"[\w=./-]", made := chr(min(int(part[1], 16), 0x10FFFF))) else "_", text)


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


def takes_next(name, word):
    """Whether a word before another one is an option of a wrapper or shell that can take that one as its value."""
    if word.startswith("--"):
        return "=" not in word and word not in LONG_ALONE
    if name in ("powershell", "pwsh"):
        return word.startswith("-") and not PS_ALONE.fullmatch(word)
    # Of a group such as -0n, the first letter that takes a value has the rest of the word, or the next word, as its value.
    return word.startswith("-") and len(word[1:].lstrip(ALONE.get(name, ""))) == 1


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
    if shell == "sh" and "{" in words[1:3]:   # f() { a=1
        del words[:words.index("{") + 1]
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
    run = words[first:]
    own = bool(run) and program(run[0]) not in DECLARES
    if program(words[0]) not in DECLARES | WRAPPERS:   # only the assignments before the program
        words = words[:first]
    words = itertools.takewhile(lambda word: ASSIGNMENT.match(word) or program(word) not in GUARDED, words)
    pairs, made = [word.split("=", 1) for word in words if ASSIGNMENT.match(word)], []
    if own and program(run[0]) in TAKES_INPUT:
        pairs = []   # IFS= read a: only read gets it
    for name, value in pairs:
        added, items = name.endswith("+"), value.removeprefix(BREAK).split(BREAK)
        name, index, _ = re.match(r"(\w+)(\[.*\])?(.*)", name, re.S).groups()
        if shell == "sh" and (index or any(map(KEYED.match, items))):   # any index can then give any item, or one not followed
            made += [(name, one, False) for one in (*(VOID + KEYED.sub("", item, count=1) for item in items), UNKNOWN, "")]
        elif shell == "sh" and program(run[0] if run else "") in DECLARES and any(re.match(r"-\w*n", word) for word in run):
            made.append((name, f"{BARE}${{{value}}}", False))   # declare -n a=b makes a another name of b
        else:
            made.append((name, value, added))
    return made, own, None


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
        first, counted, count = how[1:].partition(":")
        first, count = (int(text.strip() or 0) for text in (first, count))   # a blank one is 0

        def cut(value):
            begin = first + (len(value) if first < 0 else 0)
            end = count + (len(value) if not counted or count < 0 else begin)
            return value[begin:max(begin, end)] if begin >= 0 else value[:0]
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


def known_as(name, shell):
    """The name under which a variable's values are kept: Bash tells g from G, and PowerShell does not."""
    return name if shell == "sh" else name.lower()


def handed_on(names, text, shell, inner):
    """The variables of a line as another shell that gets text from it can have them. What PowerShell sets in one case the text can name
    in any."""
    if inner == shell:
        return names
    if inner != "sh":
        merged = {}
        for name, values in names.items():
            merged[name.lower()] = list(dict.fromkeys(merged.get(name.lower(), []) + values))
        return merged
    texts = [text, *(value for values in names.values() for value in values)]
    return {**names, **{name: names[name.lower()] for one in texts for name in re.findall(r"\w+", one) if name.lower() in names}}


def separators(names, shell):
    """What Bash can split a value at, IFS, or PowerShell can put between a list's items, $OFS: None for its usual one, and each
    text that the line sets."""
    name = "IFS" if shell == "sh" else "ofs"
    if name not in names:
        return [None]
    others = {other: values for other, values in names.items() if other != name}
    found = [None, *(form for value in names[name] for form in forms(value.replace(BARE, QUOTED), others, shell))]
    return list(dict.fromkeys(one for one in found if one is None or "$" not in one))   # IFS=$OLD puts the usual one back


def split(text, ifs):
    """An unquoted value with BREAK where Bash splits it at the characters of IFS, and VOID where two of them make an empty argument."""
    if ifs is None:
        return re.sub(r"\s+", BREAK, text)
    blank, other = ("".join(map(re.escape, (c for c in ifs if c.isspace() == is_blank))) for is_blank in (True, False))
    blank = f"[{blank}]" if blank else "(?!)"
    if other:
        text = re.sub(f"({VARIABLE.pattern})|{blank}*[{other}]{blank}*", lambda part: part[1] or VOID + BREAK, text)
    return re.sub(f"({VARIABLE.pattern})|{blank}+", lambda part: part[1] or BREAK, text)


def forms(text, names, shell, gap=None, marked=False):
    """Text once for each choice among the values that the same line gives its variables, each variable once, and None after them
    when there are too many to follow. Where a value separates words, BREAK stands. gap is one of separators(). With marked, a variable
    that has no value stays one that can get it later."""
    def put(part):   # value in the place of a variable: Bash splits it unless it is quoted, PowerShell hands on a list's items
        mark, _, index = part.groups()
        index, _, how = (index or "")[1:-1].partition(CHANGED)
        index = index and f"[{index}]"
        many, items = value.startswith(BREAK), value.removeprefix(BREAK).split(BREAK)
        if shell == "ps" and part[0][1] == "@" and not many:
            items = list(value)   # a string splatted with @a is one argument for each character
        if how:
            if not many or not index:
                items = items[:1]
            items = change(items, how, many and index in ("[@]", "[*]")) or [""]
        number = re.fullmatch(r"\[(-?\d{1,9})\]", index or "[0]")
        if shell == "sh" and number and not value.startswith((VOID, UNKNOWN)):   # $a is the first item of a Bash list
            at = int(number[1])
            text = items[at] if (-len(items) if many else 0) <= at < len(items) else ""
        elif mark == QUOTED and (shell == "ps" or index == "[*]"):
            text = (" " if gap is None else gap[:1] if shell == "sh" else gap).join(items)
        else:
            text = BREAK.join(items) or BREAK * many
        if mark == QUOTED:
            return text.replace(BARE, QUOTED)
        return split(text, gap).replace(QUOTED, BARE) if shell == "sh" else text

    order = {name: n for n, name in enumerate(names) if names[name]} if BARE in text or QUOTED in text else {}
    waiting, start = [(text, frozenset())], _steps[0]
    while waiting:
        if _steps[0] >= min(start + MAX_FORMS, MAX_STEPS):
            yield None
            return
        text, done = waiting.pop()
        _steps[0] += 1 + len(text) // 500
        if CHANGED + "?" in text and any(known_as(name, shell) in names for part in VARIABLE.finditer(text)
                                         if CHANGED + "?" in (part[3] or "") for name in re.findall(r"\w+", part[3])):
            _unread[0] = True
            yield None
            return
        # The one set last goes first, since its value can hold the others.
        name = max((name for part in VARIABLE.finditer(text) if (name := known_as(part[2], shell)) in order and name not in done),
                   key=order.get, default=None)
        if name is None:
            if not marked:   # a variable that is left although the line sets it is a part of its own value
                text = VARIABLE.sub(lambda part: part[0].replace("}", AGAIN + "}") if known_as(part[2], shell) in order else part[0], text)
            yield text if marked else text.replace(BARE, "").replace(QUOTED, "")
            continue
        values = names[name]
        if any(CHANGED in (part[3] or "") for part in VARIABLE.finditer(text) if known_as(part[2], shell) == name) and any(
                BARE in value or QUOTED in value or len(value) > MAX_CHANGED for value in values):   # only a whole value can be changed
            others = {other: values for other, values in names.items() if other != name}
            values = list(dict.fromkeys(form for value in values for form in forms(value.replace(BARE, QUOTED), others, shell, gap)))
            if any(value is None or len(value) > MAX_CHANGED for value in values):
                _unread[0] = True
                yield None
                return
        for value in values:
            waiting.append((VARIABLE.sub(lambda part: put(part) if known_as(part[2], shell) == name else part[0], text), done | {name}))


def repeated(read, text, shell):
    """The first and the last of a text's commands that can run more than once, or later than where they stand: those of a loop or a
    function. Only their values can also be worked out after a later one was set."""
    if shell == "ps":   # its script blocks leave no word to find them by
        return (0, len(read)) if REPEATS.search(text) else (len(read), 0)
    first = next((n for n, (words, *_) in enumerate(read) if any(word in LOOPS or word.endswith("()") for word in words)), len(read))
    last = next((n for n in reversed(range(len(read))) if read[n][0][:1] in (["done"], ["}"])), len(read))
    bodies = [words for words, *_ in read if any(word.endswith("()") for word in words)]
    return first, last if all("{" in words for words in bodies) else len(read)   # f() ( ... ) has no end that shows


def held(value, latest, shell):
    """An assigned value with what its variables hold at that point, once for each choice, the one of their latest values last. A shell works a
    value out when it sets it, so g=${g}t takes what g held before, and a later value of h changes nothing in g=$h."""
    text, made = value if value.startswith(BREAK) else value.replace(BARE, QUOTED), []   # text is not split when it is set
    for form in itertools.chain.from_iterable(forms(text, latest, shell, gap, True) for gap in separators(latest, shell)):
        if form is None or len(form) > MAX_CHANGED:
            name = VARIABLE.search(value)[2]
            return [f"{QUOTED}${{{name}[{CHANGED}?{name}]}}"]   # as a change that is not followed
        made.append(form)
    return list(dict.fromkeys(made))[::-1]


def expanded(words, names, shell):
    """The arguments that the shell makes of a command's words, once for each choice among the values that the same line gives its
    variables, and None after them when there are too many to follow."""
    if shell == "ps":   # a comma with a space beside it only separates arguments
        words = [word.strip(",") for word in words if word.strip(",") or not word]
        words = [word if VARIABLE.fullmatch(word) else word.replace(BARE, QUOTED) for word in words]   # x$list is one argument
    different = list(dict.fromkeys(words))
    for form in itertools.chain.from_iterable(forms(JOIN.join(different), names, shell, gap) for gap in separators(names, shell)):
        if form is None:
            yield None
            return
        made = {word: [part.replace(VOID, "") for part in text.split(BREAK) if part or BARE not in word and BREAK not in text]
                for word, text in zip(different, form.split(JOIN))}   # an empty $o is none
        argv = [part for word in words for part in made[word]]
        yield argv
        if shell == "ps" and "" in argv:   # Windows PowerShell does not hand on an empty argument
            yield [part for part in argv if part]


def may_be_git(word, names, shell):
    """Whether a program that is changed in a way not followed can still be git or gh: their letters stand in this order in it and in the
    values of the variables it names, since a change takes letters out or puts in what the line shows."""
    if re.search(r"[/\\]", word[word.rfind("}") + 1:]):   # its name comes after its folder, and no variable is in it
        return False
    texts, seen = [word], set()
    for text in texts:   # it grows, since a value can name other variables
        for name in (known_as(name, shell) for name in re.findall(r"\w+", text)):
            if name in names and name not in seen:
                seen.add(name)
                texts += [form for value in names[name] for form in ((value, ansi(value)) if "\\" in value else (value,))]
    text = "\n".join(texts).lower()
    after = text[text.find("g"):] if "g" in text else ""
    return "h" in after or "i" in after and "t" in after[after.find("i"):]


def works_out_git(word, names, shell):
    """Whether a word is a substitution that names git or gh itself or in a variable that the line sets: g=git; $(echo $g) push."""
    if not COMPUTED.fullmatch(word) or COMPUTED_GIT.fullmatch(word):
        return bool(COMPUTED_GIT.fullmatch(word))
    known = {name: names[known_as(name, shell)] for name in re.findall(r"\$\{?(\w+)", word) if known_as(name, shell) in names}
    return any(COMPUTED_GIT.fullmatch(re.sub(rf"\$(?:{name}\b|\{{{name}\b[^}}]*\}})", lambda _: value, word))
               for name, values in known.items() for value in values)


def own_words(words):
    """Whether a program that the line hands over, $1 or $@, gets words that could make git or gh change something, and not only the
    values after its own, as in $1 push or $1 $3, unlike "$1" "$2" and "$@"."""
    digits = [re.fullmatch(r"\$\{(\d+)\}", word) for word in words]
    first = int(digits[0][1]) if digits[0] else None
    if first is None and not re.match(r"\$\{?[@*]", words[0]) or all(UNSET.fullmatch(word) and (first is None or not digit or int(digit[1]) == first + n)
           for n, (word, digit) in enumerate(zip(words, digits))):
        return False
    return bool(git_reason(["git", *words[1:]]) or gh_reason(["gh", *words[1:]]))


def feeds(words):
    """Whether a command is an xargs that starts a shell or a wrapper, which can then run what xargs reads: echo git push | xargs env."""
    names = iter(map(program, words))
    return any(name in FEEDS for name in names) and any(name in RUNNERS - GUARDED for name in names)   # those after it


def text_at(words):
    """Where the text that bash -c runs stands in its arguments: first after all the options. 0 when it runs none."""
    runs, n = False, 1
    while n < len(words) and (option := SHELL_OPTION.fullmatch(words[n])):
        runs = runs or "c" in (option["letters"] or "")
        n += 2 if VALUED.fullmatch(words[n]) else 1
    return n if runs and n < len(words) else 0


def given_reason(text, values, depth, names, ran):
    """Why the text of bash -c could change something. The words after it are no command: they are the values of $0, $1 and so on in it."""
    moves, readings = MOVES.search(text), []
    _own[0] = _own[0] or bool(moves) and "shift" in text and "$0" in text   # $0 stays where it is, and the others move
    if values:
        if (moves or CUT in values) and mentioned(values, {}):
            return UNREADABLE
        given = {str(n): [value] for n, value in enumerate(values)}
        given |= {"__all": [BREAK + BREAK.join(values)], "__rest": [BREAK + BREAK.join(values[1:])]}
        readings.append((GIVEN.sub(lambda part: f"${{__all[{part[2]}]{part[3]}}}" if part[3] else f"${{__rest[{part[1] or part[2]}]}}", text),
                         {**names, **given}))
    if not values or moves or OUTER.search(text) or any("{}" in value for value in values):   # with values not shown, as of xargs
        readings.append((text, names))
    return next((reason for one, known in readings if (reason := text_reason(one, "sh", depth + 1, known, ran))), None)


def argv_reason(words, shell, depth, names, ran):
    """Why the program that a command's arguments run could change something; ran gets its name when it is git or gh."""
    while words and (UNSET.fullmatch(words[0]) or COMPUTED.fullmatch(words[0])):
        if GIT_NAME.fullmatch(words[0]) or works_out_git(words[0], names, shell):
            return UNREADABLE
        _own[0] = _own[0] or own_words(words)
        _loose[0], words = True, words[1:]   # it may be empty or a wrapper, so the next word may be the program
    if not words:
        return None
    name = program(words[0])
    if DASHED.fullmatch(name):
        words, name = ["git", name[4:], *words[1:]], "git"
    if "$" in name or name in SHELLS and all(word == "()" or word[:1] == "-" for word in words[1:]):   # a shell that reads its commands
        _loose[0] = True
    if name in GUARDED:
        ran.append(name)
        return UNFOLLOWED if CUT in words else (git_reason if name == "git" else gh_reason)(words)
    if name not in RUNNERS or name == "command" and words[1:2] in (["-v"], ["-V"]):   # command -v git shows where git is
        return None
    if name == "eval":
        return text_reason(" ".join(words[1:]), shell, depth + 1, names, ran)
    if name in STARTS:   # -ArgumentList 'a','b' is one word here
        words = [part for word in words for part in word.split(",") if part]
    elif name == "cmd":
        words = [word.replace("^", "") for word in words]   # cmd's escape character
    elif name == "env":   # -S takes a whole command line
        words = [re.sub(r"^(?:-\w*S|--split-string=)", "", word) for word in words]
    if name == "find":   # only what -exec and its kind run is a command; git elsewhere is a name to look for
        starts = [n for n, word in enumerate(words) if word in ("-exec", "-execdir", "-ok", "-okdir")] + [len(words)]
        return next((reason for n, end in zip(starts, starts[1:])
                     if (reason := argv_reason(words[n + 1:end], shell, depth, names, ran))), None)
    _loose[0] = _loose[0] or feeds(words)
    at = text_at(words) if name in COMMAND_SHELLS else 0
    if at:
        return given_reason(words[at], words[at + 1:], depth, handed_on(names, words[at], shell, "sh"), ran)
    inner = SHELLS.get(name) or shell
    if name in SHELLS or name in TEXT_WRAPPERS:
        for word in words[1:]:
            if name in SHELLS and works_out_git(word, names, shell):
                return UNREADABLE
            if re.search(r"[\s$]", word) and (reason := text_reason(word, inner, depth + 1, handed_on(names, word, shell, inner), ran)):
                return reason
    host = name == "ssh"
    for n, word in enumerate(words[1:], 1):
        if n == len(words) - 1 and not DASHED.fullmatch(program(word)):   # git alone only shows its help, but xargs can add to it
            return UNREADABLE if name in ("xargs", "parallel") and program(word) in GUARDED else None
        value = name in STARTS or takes_next(name, words[n - 1])   # start "echo" git push names a window
        if host and not value and not word.startswith("-"):   # ssh's first word that is no option names a machine, also one named test
            host = False
            continue
        if name in ("env", "sudo") and ASSIGNMENT.match(word):   # env A=/bin/echo git push
            continue
        if program(word) in TEXT_PROGRAMS and not value:
            break
        if name in WRAPPERS and (GIT_NAME.fullmatch(word) or works_out_git(word, names, shell)):
            return UNREADABLE
        again = name in REREADERS and program((word.split() or [""])[0]) in RUNNERS
        if again or program(word) in RUNNERS or DASHED.fullmatch(program(word)):
            _steps[0] += 1 + len(words) // 4 if value else 0   # what follows a value is read twice
            if _steps[0] > MAX_STEPS:
                return UNFOLLOWED
            text = " ".join(words[n:])
            reason = (text_reason(text, inner, depth + 1, handed_on(names, text, shell, inner), ran) if again
                      else argv_reason(words[n:], shell, depth, names, ran))
            if reason or not value:   # when it is a value after all, the program comes later
                return reason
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
        elif shell == "ps" and len(words) > 1 and re.fullmatch(r"\[.*\]", words[0], re.S):   # a type, before a space and what it converts
            words.pop(0)
        elif shell == "ps" and len(words) > 1 and words[1] in ("=", "+="):
            del words[:2]
        elif shell == "ps" and PS_ASSIGNMENT.match(words[0]):
            words[0] = PS_ASSIGNMENT.sub("", words[0], count=1)
        else:
            break
    if not words or not called and re.match(rf"[{BARE}{QUOTED}]?[$@]|.*[\s{BREAK}]", words[0], re.S):   # a PowerShell expression
        return None
    if program(words[0]) in ALIASES or words[0] in (".", "source") and words[1:2] in (["()"], ["/dev/stdin"]) or (
            shell == "ps" and re.match(VARIABLE.pattern + r"\[", words[0])):   # $a[1] is one item, which is not worked out here
        _loose[0] = True
    if not re.search(f"[$@{BREAK}]", words[0]) and program(words[0]) not in RUNNERS and not DASHED.fullmatch(program(words[0])):
        return None
    _unread[0] = False
    for argv in expanded(words, names, shell):
        if argv is None and _unread[0] and program(words[0]) not in GUARDED and not mentioned(words, names) and not any(
                may_be_git(word, names, shell) for word in ([word for word in words if re.search(f"[{BARE}{QUOTED}]", word) and word[0] != "-"]
                                                     if program(words[0]) in RUNNERS else words[:1])):
            return None   # it is no git or gh, such as a line of JavaScript with ${...} that the command writes to a file
        if argv and not _loose[0] and program(argv[0]) in RUNNERS - GUARDED and any(map(EXPANSION.fullmatch, argv)):
            _loose[0] = True   # what it runs can be in the variable
        if argv and called and AGAIN + "}" in argv[0] and may_be_git(argv[0], names, shell):
            return UNFOLLOWED   # a loop or a function adds to it each time it runs, as in for x in g i t; do c=$c$x; done; $c push
        if reason := UNFOLLOWED if argv is None else argv_reason(argv, shell, depth, names, ran):
            return reason
    return None


def mentioned(words, names):
    """Whether a command's words or any value that the line gives a variable name git or gh."""
    return any(MENTIONS.search(text) for text in (*words, *(value for values in names.values() for value in values)))


def named_reason(commands, shell, depth, names, ran):
    """Why a git or gh that these commands only name, also in the value of a variable, could change something when the line runs what
    it does not show, as in run() { "$@"; }; run git push, read g <<< git; $g push or echo "$g push" | sh: each is then judged as a
    command."""
    first = [program(next((word for word in words if word not in PREFIXES), "")) for words, *_ in commands]
    fed = any(name in TAKES_INPUT | SHELLS.keys() or name in (".", "source") or feeds(words)
              for (words, *_), name in zip(commands, first))
    gaps = [gap for gap in separators(names, shell) if gap] if shell == "sh" else []
    for (words, _, raw), name in zip(commands, first):
        shows = name in TEXT_PROGRAMS and [name, *words[1:2]] != ["printf", "-v"] or shell == "ps" and PS_SHOWS.match(name)
        if raw:   # $a = and what follows it, or in foreach $a in
            words = words[2:] if words[1:2] and words[1].lower() in ("=", "+=", "in") else [PS_ASSIGNMENT.sub("", words[0], count=1), *words[1:]]
        elif shell == "sh":   # without a=1, whose value is followed
            words = [word for word in words if not ASSIGNMENT.match(word) or name in ALIASES or re.match(r"\w+\[", word) or KEYED.search(word)]
        if name in GUARDED or shows and not fed or raw and len(words) == 1 and not re.search(f"[,{BREAK}]|^@", words[0]):
            continue   # judged already, only shown, or a value that is followed
        words = [LITERAL.sub(lambda part: f"{BARE}${{{part[1] or part[2]}}}", word) for word in words]   # echo '$g push' | sh reads the text again
        for argv in expanded(words, names, shell):
            if argv is None:
                if mentioned(words, names):
                    return UNFOLLOWED
                break
            if reason := parts_reason(argv, name, fed and not feeds(words), gaps, shell, depth, names, ran):
                return reason
    return None


def parts_reason(words, name, fed, gaps, shell, depth, names, ran):
    """named_reason for one command, name, with one choice among the values of its variables."""
    parts = []
    for word in words:
        if word.startswith("@{"):   # @{a = 'git'}
            parts += [one.strip("'\"") for one in re.findall(r"'[^']*'|\"[^\"]*\"|[^\s=;,@{}]+", word)]
        elif shell == "ps":
            parts += filter(None, re.split(f"[,{{}}{BREAK}]", word))
        else:   # g=git after alias, a[1]=git and, in a list, [1]=git name git too
            parts.append(re.sub(r"^\w*\[[^\]]*\]\+?=|^\w+\+?=", "", word))
    for n, part in enumerate(parts):
        runs = program(part)
        if _own[0] and (runs in GUARDED or re.search(r"\s", part) and MENTIONS.search(part)):
            return UNREADABLE   # the line's other words can be this one's
        if runs in GUARDED:
            reason = UNREADABLE if parts[n + 1:] == [] else (git_reason if runs == "git" else gh_reason)(parts[n:])
        elif runs in TEXT_PROGRAMS and not fed and n:
            break
        else:   # the text of a command, as Bash can split it
            texts = [part, *(split(part, gap).replace(VOID, "").replace(BREAK, " ") for gap in gaps)] if depth < MAX_DEPTH else []
            reason = next((reason for text in texts if re.search(r"\s", text) and MENTIONS.search(text)
                           and (reason := text_reason(text, shell, depth + 1, names, ran))), None)
        if reason:
            return reason
        if runs in GUARDED:
            break
    return None


def commands_in(text, shell):
    reader = Reader(text.replace("\r\n", "\n"), shell)
    while reader.at < len(reader.text):   # a stray closing bracket ends one read, not the line
        reader.read()
    return reader.found


def text_reason(text, shell, depth=0, names=None, ran=None):
    text = ps_codes(text) if shell == "ps" else text
    bare = QUOTING.sub("", re.sub(r"\$'" + ANSI.pattern, lambda part: ansi(part[1]), text, flags=re.S))
    brackets = shell == "sh" and "{" in bare and ("," in bare or ".." in bare)   # g{i,i}t is git too
    if not names and not brackets and not any(map(MENTIONS.search, (text, bare, LINE_BREAK.sub(" ", text)))) and not GLUED.search(bare) and (
            not ADJACENT.search(text)) and not (depth and "$" in text):   # as in bash -c '$0 push' git
        return None
    if depth > MAX_DEPTH:
        return "the line hands text from shell to shell too many times to be read"
    _steps[0] += 1 + len(text) // 500 + len(names or ()) // 200   # the names are copied for each text
    if _steps[0] > MAX_STEPS:
        return UNFOLLOWED
    names = {name: list(values) for name, values in (names or {}).items()}
    lasting, commands, loops = None, [], []   # lasting: a variable that every program of the line gets, for example by export
    read = [(words, raw, *assigned(words, raw, shell)) for words, raw in commands_in(text, shell)]
    once, often = set(), set(names)   # often: the variables that get more than one value, so that it matters when one is read
    for name in (known_as(name, shell) for _, _, pairs, _, loop in read for name in (*(pair[0] for pair in pairs), *(loop or ())[:1])):
        (often if name in once else once).add(name)
    begins, ends = repeated(read, text, shell)
    straight = begins >= len(read) and not BRANCHES.search(text)   # then a variable holds only what it was given last
    latest = {name: values[-MAX_HELD:] for name, values in names.items()}
    # The variables with more values than latest keeps. What is set from one also keeps the text itself, which is worked out with
    # every value once all are known. A list that is added to has no such text, so it counts as changed in a way not followed.
    spilled = {name for name, values in names.items() if len(values) > MAX_HELD}

    def looped(items):
        """The values that a loop gives its variable, with what the variables of its list hold now."""
        return [f"${{{HIDDEN}}}" if value in ("$@", "$*") else value   # any one of them, so that $1 $a is not $1 and the word after it
                for argv in expanded(items, names, shell) for value in (["$()"] if argv is None else argv or [""])]
    for place, (words, raw, pairs, own, loop) in enumerate(read):
        if shell == "sh" and "read" in words:   # read a b fills them as a call fills $1 and $2, with numbers that no value here has
            filled = filter(str.isidentifier, words[words.index("read") + 1:])
            pairs = pairs + [(name, f"{BARE}${{{HIDDEN + n}}}", False) for n, name in enumerate(filled)]
        for name, value, added in pairs:
            name = known_as(name, shell)
            values, asked = names.setdefault(name, []), {known_as(part[2], shell) for part in VARIABLE.finditer(value)}
            made = held(value, latest, shell) if any(names.get(one) for one in asked & often) else [value]
            if added and values:
                made = [total(last, one, shell) for last in latest[name] for one in made]
                value = value if value.startswith(BREAK) else f"{QUOTED}${{{name}}}{value}"
            listed, over = added and value.startswith(BREAK), bool(spilled & (asked | ({name} if added else set())))
            if (over or begins <= place <= ends) and made != [value] and not listed:
                made.insert(0, value)
            elif over and listed:
                made.insert(0, f"{BREAK}{QUOTED}${{{name}[{CHANGED}?{name}]}}")
            made = list(dict.fromkeys(made))
            values += [one for one in made if one not in values]
            kept = [] if straight and not own and raw is not None else [one for one in latest.get(name, []) if one not in made]
            latest[name] = [*kept, *made]
            if len(latest[name]) > MAX_HELD:
                spilled.add(name)
            latest[name] = latest[name][-MAX_HELD:]
        reason = next((reason for name, value, _ in pairs if (reason := variable_reason(name, value))), None)
        lasting = lasting or (None if own else reason)
        commands.append((words, reason if own else None, raw))
        if loop:
            loops.append(loop)
            name = known_as(loop[0], shell)
            names[name] = list(dict.fromkeys(names.get(name, []) + looped(loop[1])))
            latest[name] = names[name][-MAX_HELD:]
            if len(names[name]) > MAX_HELD:
                spilled.add(name)
    for name, items in loops:   # again, now that every other value is known
        names[known_as(name, shell)] = list(dict.fromkeys(names[known_as(name, shell)] + looped(items)))
    _own[0] = _own[0] or shell == "sh" and any(any(value.startswith(VOID) for value in values) and any(map(OUTER.search, values))
                                               for values in names.values())   # a=("$@"); a[1]=push
    for name, values in names.items():   # a Bash list gets the words of $a, and the items of "${a[@]}", as items of its own
        if shell == "sh" and any(BARE in value or QUOTED in value for value in values if value.startswith(BREAK)):
            names[name] = list(dict.fromkeys(value if argv is None else BREAK + BREAK.join(argv) for value in values for argv in (
                expanded(value[1:].split(BREAK), names, shell) if value.startswith(BREAK) else [None])))
    for words, risky, _ in commands:
        runs = []
        if reason := command_reason(words, shell, depth, names, runs):
            return reason
        if runs and (risky or lasting):   # a pager for man is none of Git's
            return risky or lasting
        if ran is not None:
            ran += runs
    if not _loose[0]:
        return None
    _loose[0] = False   # a text that is only named has to run something not shown itself
    reason = named_reason(commands, shell, depth, names, ran)
    _loose[0] = True
    return reason


def refusal(command, shells):
    """Why a command line could change something through git or gh, read as each of the shells named, "sh" for Bash and
    "ps" for PowerShell; None when it only reads or runs neither. A variable that the line sets the way only the other shell does is
    not set in this one: the line is refused when it could change something without it and also with a word in its place, since
    git -C $a status -sb only fails without it."""
    try:
        return judged(command, shells)
    except RecursionError:
        return "the line nests its brackets too deep to be read"
    except Exception as error:   # an agent that lets a call through when its hook fails would run the line
        return f"the line cannot be read ({type(error).__name__})"


def judged(command, shells):
    if HIDING.search(command):
        return "it holds a control character, which can hide what the line runs"
    _steps[0], _made[0] = 0, 0
    if command:
        sets = {shell: {name for words, raw in commands_in(command, shell) for pairs, _, loop in [assigned(words, raw, shell)]
                        for name in [*(pair[0] for pair in pairs), *(loop or ())[:1]]} for shell in shells} if len(shells) > 1 else {}
        for shell in shells:
            other = {name.lower() for one, found in sets.items() if one != shell for name in found}
            if shell == "sh":   # as Bash would have to name it, in each case that the line does
                other = {name for name in re.findall(r"\w+", command) if name.lower() in other}
            other -= {known_as(name, shell) for name in sets.get(shell, ())}
            reasons = []
            for value in ("", "${unset}") if other else ("",):
                _made[0], _loose[0], _own[0] = 0, False, False
                reasons.append(text_reason(command, shell, names=dict.fromkeys(other, [value])))
            if all(reasons):
                return reasons[0]
    return None


# Self-test ----------------------------------------------------------------------------------

MANY = "".join(f"a{n}=1; a{n}=2; " for n in range(60))   # more values than can be followed, and a word of them all
ALL_OF_THEM = "".join(f"$a{n}" for n in range(60))
REFUSED = {
    "both": [
        "git commit -m x", "git push", "git add -A", "git reset --hard", "git switch -c new", "git checkout main",
        "git merge x", "git rebase main", "git stash", "git tag v1", "git clone https://example.com/a.git",
        "git fetch", "git pull", "git apply a.patch", "git branch", "git remote -v", "git config user.name x",
        "git -C ../other commit -m x", "git -c alias.x=!sh x", "git --exec-path=. status", "git diff --output=a.txt",
        "git status && git push", "git status; git push", "git status || git push", "git log | git apply",
        "git status\ngit push", "cd a && git commit -m \"git status\"", "GIT push", "git.exe push", "(git push)",
        "echo \"$(git push)\"", "git log 2>&1; git push", "git 2>err.txt push", "sudo git push",
        "bash -c \"cd a && git push\"", "g=x\1git; ${g:2} push", "g\0it push", "a=\7; git status", "sh -lc 'git push'", "powershell -NoProfile -Command git push",
        "pwsh -c \"git add .\"", "cmd /c git push", "cmd /c \"git push\"", "wsl git push", "git $verb",
        "git \"$verb\" now", "timeout 5 git push", "Start-Process git -ArgumentList push",
        "gh pr create --draft", "gh pr edit 4 --body x", "gh pr merge 4", "gh pr checkout 4", "gh pr comment 4 -b x",
        "gh issue create", "gh repo clone a/b", "gh repo delete a/b", "gh release create v1", "gh run rerun 1",
        "gh workflow run a.yml", "gh auth login", "gh auth token", "gh secret set A", "gh co 4", "gh browse",
        "gh pr -R a/b merge 4", "gh api -X POST repos/a/b/pulls", "gh api repos/a/b/pulls -f title=x",
        "gh api --method=DELETE repos/a/b", "gh api -iXPATCH repos/a/b", "gh api graphql -F query=x",
        "gh api repos/a/b --input body.json", "gh pr view 4; gh pr close 4", "gh api repos/a/b -f --method=GET",
        "gh api repos/a/b -F -XGET", "gh api -H --method=GET repos/a/b -if a=b", "gh api a -f x=y -- --method GET",
        "sudo bash -c \"git push\"", "timeout 5 pwsh -c \"git add .\"", "Start-Process pwsh -ArgumentList '-c','git push'",
        "cmd /c g^it push", "g\"it\" push", "git grep -O x", "git grep -nOless x", "command -p git push",
        "git grep --open-files x", "git ls-remote --upload-pa=x .", "git ls-remote --exec=x .", "git log -p --ext-diff",
        "git show --textconv HEAD:a", "git cat-file --filters --path=a HEAD:a", "git cat-file --filt --path=a HEAD:a",
        "git-push", "git-push.exe origin", "/usr/lib/git-core/git-commit -m x", "sudo git-push", "sudo gsudo git push", "a | xargs git", "su me -c \"git push\"", "flock a git push",
        "git log --grep x --textconv", "git log --grep=x --ext-diff", "git show --grep --textconv", "git log --since --textconv",
        "git cat-file --filter HEAD:a", "git cat-file --text --path=a HEAD:a", "git grep -e x --textconv", "git grep -f -e --textconv", "git grep -nOe --textconv"],
    "sh": [
        # A value is worked out from what its variables hold where it is set, and a loop or a function can build a program up.
        "g=gi; g=${g}t; $g push", "g=gi; g=$g\"t\"; $g push", "g=gi; g+=t; $g push", "g=gi; G=t; $g$G push", "a=g; $a\"it\" push",
        "a=gi; b=${a}t; a=$b; $a push", "a=g; b=$a; a=it; $b$a push", "if true; then g=gi; else g=x; fi; g+=t; $g push",
        "if x; then g=x; else g=gi; fi; g+=t; $g push",
        # More values than the guard works a new one out with: none of them is dropped unseen.
        *(f"g=gi; if false; then {'; '.join(f'g={n}' for n in range(many))}; fi; {rest}" for many in (7, 8, 9, 30) for rest in (
            "h=${g}t; $h push", "g+=t; $g push", "h=$g; k=${h}t; $k push", "h=$g; h=${h}t; k=$h; $k push")),
        "o=(-X); if false; then " + "; ".join(f"o=(-{n})" for n in range(9)) + "; fi; o+=(POST); gh api repos \"${o[@]}\"",
        "for g in gi " + " ".join(map(str, range(9))) + "; do h=${g}t; done; $h push",
        "for g in gi " + " ".join(map(str, range(9))) + "; do break; done; h=${g}t; $h push; g=x",
        "g=(git); if false; then " + "; ".join(f"g=({n})" for n in range(9)) + "; fi; g+=(push); \"${g[@]}\"",
        "export g=gi; if false; then " + "; ".join(f"g={n}" for n in range(9)) + "; fi; bash -c 'h=${g}t; $h push'",
        "h=g; k=${h}it; h=${k:-x}; $h push", "g=gitxx; g=${g%xx}; $g push", "g=(gi); g=(\"${g[0]}t\"); $g push",
        "c=; for x in g i t; do c=$c$x; done; $c push", "c=; for x in g i t; do c+=$x; done; $c push", "export G=git; pwsh -c '& $env:g push'",
        "f(){ git push; }; f", "f(){ g=git; }; f; $g push", "f(){ h=$k; }; k=git; f; g=$h; $g push", "f(){ \"$@\"; }; f git push",
        # What a line hands to a shell or a function can name git in the value of a variable.
        "x=git; echo \"$x push\" | sh", "x=git; bash <<< \"$x push\"", "x='git push'; echo $x | sh", "x=git; y=\"$x push\"; echo \"a; $y\" | sh",
        "x=(git push); echo \"${x[@]}\" | sh", "x=git; printf '%s push' $x | sh", "x=git; f() { \"$@\"; }; f $x push", "x=git; read a <<< $x; $a push",
        "z=--output=a; f() { eval \"$@\"; }; f git log '$z'", "g=git; f() { eval \"$@\"; }; f -v '$g' push", "g=git; echo '${g} push' | sh",
        "x=git; alias g=$x; g push", "g=git; f() { \"$@\"; }; f ${g@L} push", "for x in 'git push'; do echo $x | sh; done", "x=git; a=([1]=$x); f() { \"$@\"; }; f ${a[@]} push",
        # What $'...' writes in codes is decoded, as in Bash, also when nothing else on the line names git.
        "g=$'\\x67it'; $g push # git", "g=$'\\x67it'; $g push", "$'\\147\\x69\\u0074' push", "g$'\\x69't push", "$'\\x{67}it' push",
        "$'git\\0x' push", "bash -c $'\\x67it push'", "git $'\\x70ush'", "git diff $'--outpu\\164=a'", "$'\\U00000067it' push",
        "o=$'--output\\x3da'; git diff $o", "eval $'ls\\x0agit push'",
        # A code can write one of the marks this guard reads with, which would end the folder's name here.
        "git -C $'a\\x04log' push", "git -C $'a\\1log' push",
        # Bash changes the value it hands on.
        "o=--output=a; git diff ${o,,}", "o=--OUTPUT=a; git diff ${o,,}", "g=GIT; ${g,,} push", "g=xgit; ${g#x} push",
        "g=gxt; ${g/x/i} push", "o=(a --output=a); git diff ${o[@]:1}", "o=x--output=a; git diff \"${o:1}\"",
        "p=--output=a; git diff ${q:-\"$p\"}", "gh api a ${q:-\"--method=GET -F\"} GET", "git log ${q:-%h --output=a}", "git diff ${q:-\"--output=a\"}", "o=--output=a; git diff ${o@E}",
        "a=--output=a; b=\"x $a\"; git diff ${b#x }", "a=x--output=a; git diff ${a[@]:1}", "git diff ${a[1]:-'--output=a'}",
        "g=git; ${g@L} push", "g=git; p=g; ${!p} push", "g=git; timeout 5 ${g@L} push", "g=gitx; ${g%x} push", "o=1b2b--output=a; git diff ${o##*b}", "a=x; b=\"$a--output=a\"; git diff ${b#x}",
        "o=--output=a; p=o; git diff ${!p}", "a=(x y); git diff ${a: -3}--output", "o=--output=ab; git diff ${o%b}", "git log ${q:-$(git push)}",
        "GIT_DIR=a git push", "X=$(git rev-parse HEAD) git push", "git -C $(pwd) commit -m x",
        "if git diff --quiet; then git push; fi", "for f in a b; do git add $f; done", "! git push",
        "{ git push; }", "f() { git push; }; f", "ls | xargs git add", "ls | xargs -I {} git add {}",
        "find . -name a -exec git add {} \\;", "`git push`", "echo `git push`", "cat <(git push)", "\\git push",
        "/usr/bin/git push", "git \\\n  push", "env A=1 git push", "nohup git push &", "eval 'git push'", "'gi't push",
        "\"C:\\Program Files\\Git\\cmd\\git.exe\" push", "time git push", "time -p git push", "coproc git push",
        "case $x in a) git push;; esac", "echo ${x:-$(git push)}", "trap 'git push' EXIT",
        # A shell behind a wrapper, and text a wrapper hands on.
        "env A=1 sh -c 'cd x && git push'", "ls | xargs -I {} sh -c 'git add {}'", "find . -exec sh -c 'git add {}' \\;",
        "sudo -u me env A=1 nice bash -lc 'git push'", "env -S 'git push'", "env --split-string='git push'",
        "watch 'git pull'", "parallel 'git add {}' ::: a b", "timeout $t bash -c 'git push'",
        "eval \"eval \\\"eval \\\\\\\"eval 'eval git\\ push'\\\\\\\"\\\"\"",
        # The word after an option can be its value and not the program, also behind a second wrapper.
        "env -u echo git push", "env -iu echo git push", "env --unset echo git push", "env -C ls git push", "env X=/bin/echo git push",
        "sudo -u test git push", "sudo -nu test git push", "sudo --user test git push", "sudo --group test git push", "sudo -n env -u echo git push", "timeout -s echo 5 git push",
        "xargs -I echo git push", "xargs -0n echo git push", "exec -a echo git push", "nice -n echo git push", "stdbuf -o echo git push",
        "command env -u echo git push", "find . -exec env -u echo git push \\;", "sudo -u bash git push", "sudo -u ssh git push",
        "sudo --newer bash -c 'git push'", "wsl -d echo git push", "wsl env -u echo git push", "ssh test git push",
        "ssh -l echo host git push", "ssh host env -u echo git push", "cmd /c start \"echo\" git push", "cmd /c start \"find\" git push", "env -u find git push",
        # A name in pieces, in a variable or worked out by a substitution.
        "g\\it push", "g\\\nit push", "g=git; $g push", "g=git; \"${g}\" push", "g='git push'; $g origin",
        "a=git; b=$a; $b push", "g=/usr/bin/git && sudo $g push", "for g in ls git; do $g push; done",
        "g=gi; ${g}t push", "g=gi; h=t; $g$h push", "a=g; b=${a}i; \"${b}\"t push", "t=t; gi$t push", "g=gi; sudo ${g}t push",
        "for g in x gi; do ${g}t push; done", "p=/usr/bin; $p/git push", "g=gi; bash -c \"${g}t push\"",
        "export g=git; $g push", "g=$(which git); $g push", "b=bash; $b -c 'git push'", "g=git; bash -c \"$g push\"",
        "$(command -v git) push", "\"$(which git)\" commit", "`which git` push", "sudo $(which git) push", "$(which git) status",
        "$GIT push # git", "$RUN git push", "\"$dir\"/git push", "$(git --exec-path)/git push", "g=$GIT; $g push",
        f"{MANY} {ALL_OF_THEM} push", f"{MANY} sudo {ALL_OF_THEM} push",
        # Options in a variable.
        "o='-X POST'; gh api $o repos/a/b/issues", "o=-X; m=POST; gh api $o $m repos/a/b", "o='-f a=b'; gh api repos/a/b $o",
        "for m in GET POST; do gh api -X $m repos/a/b; done", "gh api $OPTIONS repos/a/b", "gh api -$o POST a",
        "gh api --$o POST a", "gh api -i${o} POST a", "gh api ${a}$b repos/a/b", "o=(-X POST); gh api \"${o[@]}\" a",
        "o=$(cat options); gh api $o repos/a/b", "gh api $(cat options) repos/a/b", "o=--output=a; git diff $o",
        "o='-p --output=a'; git diff $o", "o=-O; git grep $o x", "s=push; git $s", "o='-X POST'; sudo gh api $o repos/a/b",
        "o='-X POST'; bash -c \"gh api $o repos/a/b\"", "a=merge; gh pr $a 4", f"{MANY} git log {ALL_OF_THEM}",
        # The words that the shell makes of a variable, a list or a loop.
        "o='log --output=a'; git $o", "o=--output=a; git show $o:b", "o=-XPOST; bash -c \"gh api a \\\"$o\\\"\"",
        "o=(--output=a); git diff \"${o[@]}\"", "o=(-XPOST b); gh api \"$o\" a", "o=(-q -f); gh api a \"${o[1]}\" x=y",
        "c=(git); c+=(push); \"${c[@]}\"", "o=(-i a); o+=f; gh api \"${o[@]}\" b=c",
        "o=(a -X); o+=(POST); gh api ${o[@]}", "o=--out; o+=put=a; git log $o",
        "a='x y'; b=$a; b+=(--output=a); git log \"${b[1]}\"", "for f in git --output=a; do git log $f; done",
        "l='a --output=b'; for f in $l; do git log \"$f\"; done",
        "${GIT:-git} push", "git log ${o:---output=a}", "gh api ${o:-a}", "git \"${c-push}\"", "gh api {-X,POST} a",
        "gh api $'-X' POST a", "gh api $\"-X\" POST a", "bash -c $'cd x\\ngit push'",
        # Words that are put together and read again.
        "eval gh api 'a -X POST'", "eval 'cd x && git' push", "ssh h gh api 'a -X POST'", "watch -n 5 gh api 'a -X POST'",
        "o='a -X POST'; eval gh api \"$o\"", "c=\"bash -c 'git push'\"; eval $c", "bash -c \"$(echo git push)\"",
        # Brackets that make the name or an argument, also ones too many to follow.
        "g{i..i}t push", "{gi,rese}t --hard", "{gi,\"rese\"}t --hard", "{g{i..i}t,push}", "g{i..i}{t..t} push", "{g..i..2}it push", "env {A=1},git} push",
        "env {A=1..},git} push", "a=gi; ${a}{t,x} push", "export o={-p,--output=a}; git diff $o", "o=({git,push}); \"${o[@]}\"", "\"$(g{i,i}t push)\"",
        "{#,x}; g{i..i}t push", "git log " + "{a,b}" * 40, "git" + "{,}" * 40, "g{h..h} pr merge 4", "{,g{i..i}t} push",
        # A name that a variable's change can still give, followed or not.
        "g=xgitY; ${g:1:-1} push", "g=gitxx; ${g::-2} push", "g=xgitY; ${g: -4: -1} push", "g=xgitY; ${g//[xY]/} push", "g=xgitY; env ${g//[xY]/} push",
        "g=xgxixt; ${g//[x]/} push", "a='\\x67it'; ${a@E} push", "a=xgitY; b=$a; ${b//[xY]/} push",
        # The ) of a pattern ends no substitution.
        "echo \"$(case x in a) git push;; esac)\"", "echo $(case x in a|b) ls;; (c) git push;; esac)", "case x in (a) git push;; esac", "case x in\n(a) git push\nesac",
        # Bash 5.3 runs what stands in ${ command; }.
        "echo ${ git push; }", "x=\"a ${| git status; git push; } b\"", "${\n{ git push; }\n}", "echo \"${ echo \"}\"; git push; }\"", "echo \"${ echo \"x $(echo \"it's\") y\"\n}\"; git push", "echo ${ { ls; }; git push; }",
        "echo \"${ f() { ls; }; git push; }\"", "echo \"${ echo a}b }; git push; }\"", "${ command -v git; } push",
        # Bash splits a value at the characters of IFS, and "${a[*]}" puts the first one between the items.
        "IFS=_; g=git_push; $g; git status", "IFS=_ eval '$g'; g=git_push", "s=_; IFS=$s; g=git_push; $g", "a=(gi t); IFS=; \"${a[*]}\" push",
        "IFS=_; o=-H__-fa=b; gh api a $o", "IFS=' _'; g='git _ push'; $g", "IFS=_; l=a_--output=b; for f in $l; do git log $f; done", "IFS=_; a_b=git_push; c=$a_b; $c",
        # A blank or left out number, and a step past what Python reads.
        "g=xgit; ${g: 1: 3} push", "x=yz; g=git; ${g}${x:1:} push", "x=yz; g=git; ${g}${x:1: } push", "{a..b.." + "9" * 4301 + "}; git push", "{a..b..-" + "9" * 4301 + "}; git push",
        # A program that the line does not show: a git or gh that it only names is taken for a command.
        "run() { \"$@\"; }; run git push", "run() { echo \"+ $*\"; \"$@\"; }; run git commit -m x", "f() { $1; }; f 'git push'", "function f { \"${@:2}\"; }; f 3 git push",
        "retry() { until timeout 5 \"$@\"; do :; done; }; retry gh pr merge 4", "f() { \"$1\" push; }; f git", "set -- git push; \"$@\"", "set git push; $*",
        "read g <<< git; $g push", "read -r g x <<< 'git push'; $g $x", "echo git push | while read -r c; do $c; done", "mapfile -t g <<< git; ${g[0]} push",
        "printf -v g git; $g push", "select g in git; do $g push; done", "declare -n r=g; g=git; $r push", "declare -A m=([a]=git); ${m[a]} push",
        "a=x; git log ${a[1]}--output", "a=(x); git log ${a[1]}--output", "a[1]=x; git log ${a[2]}--output", "a=([1]=git); ${a[1]} push", "a[1]=git; ${a[1]} push", "a[0]=git; a[1]=push; \"${a[@]}\"", "alias g=git; g push", "alias g='git push'; g",
        "echo git push | sh", "bash <<< 'git push'", ". <(echo git push)", "source /dev/stdin <<< 'git push'", "bash -c '$0 push' git", "bash -lc 'git push' x", "bash -c git-push x", "sudo bash -xc 'ls; git push' a b",
        "f() { $1 push; }; f git status", "run() { \"$1\" push \"$2\"; }; run git log", "f() { $1 $3; }; f git status push", "read g h <<< 'git status'; $g push",
        "f() { a=(\"$@\"); a[1]=push; \"${a[@]}\"; }; f git status", "bash -c 'read -r c <<< \"$0 $1\"; $c' git push", "f() { for a in \"$@\"; do $1 $a; done; }; f git log push", "f() { g=$1; $g push; }; f git status", "f() { g=git; $g push; }; f", "function f { local g=git; $g push; }; f", "echo git status | xargs -n1 -I{} bash -c '$0 push' {}",
        "echo git log push | xargs bash -c 'shift; $0 $1'", "echo git status | xargs bash -c '$0 push'", "echo 'git log -1' | xargs bash -ec '$0 $2'",
        "echo git push | xargs bash -c '\"$0\" \"$@\"'", "echo 'git push' | xargs -I{} sh -c '{}'", "echo git push | xargs env", "z=push; echo git $z | sudo xargs -n2 nice",
        "bash -c '$0 push' git status", "bash -c -e 'true; $0 push' git log -1", "bash -eo pipefail -c '$0 push' git status",
        "bash -c -- '$1 push' _ git status", "bash +e -O extglob -c '$0$1 push' g it", "z=git; t='$0 push'; bash -c \"$t\" $z status",
        "bash -c 'x=$0; $x $1' 'git log' --output=a", "sh -c 'a=($0 $@); ${a[0]} ${a[1]}' gh pr view 4", "bash -c 'eval \"$*\"' _ git push",
        "bash -c '\"$1\" \"${@:2}\"' _ git push", "bash -c 'g$1 push' _ h status", "bash -c \"git $1 push\" status",
        "bash -c \"git $@ push\" _ status", "bash -c 'f() { $1 $2; }; f git push' _ a", "bash -c 'f() { $1 push; }; f $1' _ git status", "bash -c 'set -- $2; $1 push' _ a git status",
        "bash -c 'shift; $1 push' _ a git status", "bash -c 'for a; do $a push; done' _ git status",
        "bash -c '${@/status/push}' _ git status", "z=git; $(echo $z) push", "z=git; g=`echo ${z}`; $g push", "bash -c '`echo $0` push' git status", "bash -c 'g=$(echo $1); $g push' _ git status",
        "z=git; sudo $(echo $z) push", "bash -c '$(echo \"$@\")' _ git push", "bash -c '${!1} push' _ 2 git status", "bash -c 'bash -c \"\\$0 push\" $1' _ git status", "bash -c '$0 push' $(which git) status", "bash -c 'set -e; $1 push' _ git",
        "bash -c '$0 $2' git log push", "bash -c '$0 ${@:2}' git log push", "bash -c 'shift; \"$@\"' a log git push",
        "bash -c 'echo $1; $0 push' git a", "bash -c '`echo $0` push' git", "bash --rcfile -c 'a b' git push", "bash -o -c a git push", "bash a -c 'echo b' git push", "export g='git push'; bash -c '$g'",
        "eval \"$c\"; f 'git push'", "IFS=_; f() { $1; }; f git_push", "g=xgit; ${g:1} push", "g='xgit push'; ${g:1:8}", "{fd}>x git push",
        # Variables that name a program for Git or gh to run.
        "GIT_PAGER='git push' git log", "PAGER='sh x' git log", "export GIT_SSH_COMMAND='sh x'; git ls-remote o",
        "env GIT_EXTERNAL_DIFF=x git diff", "PAGER=less git log", "PAGER='sh x' bash -c 'git log'", "export PAGER=x; ls; git log",
        "PAGER=x sudo git log", "GIT_CONFIG_COUNT=1 git status", "GH_PAGER='sh x' gh pr view 4"],
    "ps": [
        "$g = 'gi'; $g = \"${g}t\"; & $G push", "$g = 'gi'; $g += 't'; & $g push", "$env:G = 'git'; bash -c '$G push'",
        "$x = 'git'; \"$x push\" | iex", "$x = 'git'; '$x push' | iex", "$x='git push'; $x | iex", "$x='git'; $y=\"$x push\"; $y | iex", "$x = 'git'; \"$x push\" | powershell -Command -",
        "& git push", "& \"C:\\Program Files\\Git\\cmd\\git.exe\" push", "& \"$env:DEVTOOLS\\Git\\cmd\\git.exe\" push",
        "$x = git push", "$x=git push", "$null = git add .", "[void](git add .)", "if ($a) { git push }",
        "a | % { git add $_ }", "git `\n  push", "Invoke-Expression \"git push\"", "iex 'git push'",
        "git status; if ($?) { git push }", "git commit -m @'\nwords\n'@", "\"$(git push)\"",
        "git log @'\na\n'@; git push", "<# note #> git push", "g`it push", "$g = 'git'; & $g push", "$g='git'; & $g push",
        "& (Get-Command git) push", "$a = '-t'; gh api @a -XPOST","$g = (Get-Command git).Source; & $g push", "& $env:GIT push # git", "a && & 'git' push",
        "$g = 'C:\\Program Files\\Git\\cmd\\git.exe'; & $g push", "$env:GIT_PAGER = 'git push'; git log",
        "$env:GIT_SSH='x'; git ls-remote o", "$g='gi'; & \"${g}t\" push", "$d='C:\\Git'; & \"$d\\git.exe\" push",
        "cmd /c \"set GIT_PAGER=x&& git log\"", "$o = '-X','POST'; gh api $o repos/a/b", "$m='POST'; gh api -X $m repos/a/b",
        "$o = '-X','POST'; gh api @o repos/a/b", "$o = @('-X','POST'); gh api @o repos/a/b", "gh api $env:OPTIONS repos/a/b",
        "$o = '--stat','--output=a'; git diff @o", "$o = @('--output=a'); git diff $o", "git log ('--output=a')",
        "$o = @('a'); $o += '-X', 'POST'; gh api $o", "$o = [string[]]('-X','POST'); gh api $o a", "gh api \"a\"-X POST",
        "foreach ($m in 'GET','POST') { gh api -X $m a }", "foreach ($f in 'a','--output=b') { git log $f }",
        "$g = Get-Command git; & $g push", "$c = 'git ' + 'push'; iex $c", "$o = 'a -X POST'.Split(' '); gh api $o",
        "$o = Get-Content o.txt; gh api $o a", "Start-Process gh 'api','a -X POST'", "iex \"cd x`ngit push\"",
        "bash -c \"cd x`ngit push\"", "git diff a, '--output', 'b'", "$o = '--output=a'; git diff @\"\n$o\n\"@",
        # PowerShell hands on -X$m as it is written, and Windows PowerShell leaves an empty argument out.
        "$m = 'GET'; gh api -X$m a", "$e = ''; git -C \"$e\" status push",
        # PowerShell 7 writes a letter as a code too.
        "$g = \"`u{67}it\"; & $g push", "g`u{69}t push", "git \"pus`u{0068}\"",
        "[string[]]$g = 'git'; & $g push", "[string] [object]$g = 'git'; & $g push", "[a[b[c[d]]]]$g = [string][object]'git'; & $g push",
        "[ValidateSet('git')][string]$g = 'git'; & $g push", "[string] [object]$x = git push", "[ValidateNotNull()] [string]$x = git push",
        "powershell -ConfigurationName echo git push", "Start-Process -WorkingDirectory echo git push",
        "$OFS = ''; $a = 'gi','t'; & \"$a\" push", "$a = 'git','push'; $OFS = ' '; iex \"$a\"",
        # A program that the line does not show.
        "function run { & $args[0] $args[1] }; run git push", "function run { & @args }; run git push", "function run($c) { iex $c }; run 'git push'",
        "Set-Alias g git; g push", "Set-Variable g git; & $g push", "$g, $s = 'git', 'push'; & $g $s", "$a = 'x','git'; & $a[1] push",
        "$h = @{a = 'git'}; & $h['a'] push", "'git push' | iex", "Write-Output 'git push' | iex"],
}
PASSED = {
    "both": [
        "git", "git --version", "git status", "git status --short", "git log --oneline -5", "git diff HEAD~1 -- a.py",
        "git -C ../other status", "git -C \"../a b\" log -1", "git --no-pager log", "git show HEAD:a.py",
        "git rev-parse --show-toplevel", "git ls-files | wc -l", "git status 2>&1", "git log > log.txt",
        "git log --grep \"git push\"", "git grep commit", "cd \"$(git rev-parse --show-toplevel)\" && ls",
        "git status && git log -1; git diff", "echo \"git push\"", "echo 'run git commit -m x'", "grep -rn \"git add\" .",
        "rg git src", "ls .git", "cd git", "cat git/commit.txt", "which git", "# git push", "ls # then git push",
        "python git_push.py", "python tools/git.py push", "mkdir gh", "digit push", "bash check.sh git",
        "gh", "gh --version", "gh pr list", "gh pr view 4 --json title", "gh pr diff 4", "gh pr checks 4",
        "gh pr status", "gh -R a/b pr view 4", "gh pr -R a/b view 4", "gh issue list", "gh run view 1 --log",
        "gh run watch 1", "gh repo view a/b", "gh search prs x", "gh auth status", "gh release list",
        "gh api repos/a/b/pulls/4", "gh api repos/a/b/pulls --paginate --jq .[].title",
        "gh api -X GET search/issues -f q=x", "gh api -f q=x --method GET search/issues", "gh api a -q .[] -i -H X:y", "",
        "sudo bash -c \"git status\"", "git ls-remote --heads origin",
        "git log --grep --textconv --format=%s", "git log --author --ext-diff --committer --output x",
        "git log --text -p", "git grep -e Only x", "git grep -n x", "git diff --exit-code", "git diff --no-ext-diff",
        "git grep -e --ext-diff", "git grep -ne --textconv -- src", "git grep -f --tex", "git cat-file -p HEAD:a",
        "git cat-file --batch-all-objects --batch-check --filter=blob:none", "git rev-list --filter=blob:none HEAD"],
    "sh": [
        "g=gi; if x; then " + "; ".join(f"g={n}" for n in range(9)) + "; fi; h=${g}t; $h status; git log -1",
        "n=0; if x; then " + "; ".join(f"n={n}" for n in range(1, 12)) + "; fi; m=${n}0; git log -$m; echo $m",
        "g=gi; g=${g}t; $g status", "g=gi; g+=t; $g status", "g=gi; G=t; $g$G status", "g=push; G=status; git $G", "a=gi; b=${a}t; a=$b; $a status",
        "f(){ git status; }; f", "f(){ \"$@\"; }; f git status", "a=(); for f in x y; do a+=(--stat \"$f\"); done; git diff \"${a[@]}\"",
        "n=; for f in a b; do n=$n$f; done; git log -1 -- $n", "p=py; p=${p}thon; $p a.py; git status",
        "f() { \"$1\" \"$2\" \"$3\"; }; f git log -1",        "read a b c < x; read a b c < x; read a b c < x; read a b c < x; git log $a $b $c", "f() { $1 status; }; f git log -1", "read -r a b <<< 'git status'; $a $b", "bash -c -e 'ls a' git push",
        "f() { for a in \"$@\"; do git log -1 -- \"$a\"; done; }; f a b", "f() { for a in \"$@\"; do $a; done; }; f 'git status' 'git log'",
        "f() { \"$1\" build; }; f /src/git/x; git status",
        "ls | xargs env echo git push", "echo git push | xargs ls", "echo git status | xargs env", "ls | xargs -n1 sudo rm; git status", "bash -c '\"$0\" \"$@\"' git log -1", "bash -c 'cd \"$1\" && git status' _ /src", "ls | xargs -I {} bash -c 'git log -1 -- \"$1\"' _ {}",
        "z=a; $(echo $z) push", "z=git; cd \"$(dirname $z)\" && ls", "bash -c '$(git rev-parse --show-toplevel)/x.sh $1' _ git", "z=HEAD; $(git rev-parse $z) push",
        "bash -c 'shift; git status \"$@\"' _ a b", "bash -c 'git log -1 -- \"$1\"' _ git", "bash -c 'cd \"$1\" && \"$2\" status' _ /src git", "bash -c '$1 status' _ git push", "bash -c 'git $1' _ status",
        "bash -euo pipefail -c 'set -euo pipefail; \"$1\" log -1' _ git", "bash -c '$0 -1 $1' 'git log' push", "bash -c 'for a in $1 $2; do git $a; done' _ status log",
        "bash -c 'echo ready' git push", "sudo bash --norc -xec 'ls a' git push", "sh -c 'git status' git push", "bash -c ls git push",
        "x=git; echo \"$x status\" | sh", "x=git; f() { \"$@\"; }; f $x log -1", "x='git push'; f() { \"$@\"; }; f echo $x",
        "sha=$(git rev-parse HEAD); f() { \"$@\"; }; f ls $sha", "f() { \"$@\"; }; f ls \"${x@Q}\"",
        "{a..b.." + "9" * 4301 + "}; git status",   # a step past what Python reads
        "f=a/b.py; git log -- ${f%.py} ${f##*/} \"${f^^}\" ${#f}", "git log ${BASE@Q}", "o=x--output=a; git diff ${o%%-*}",
        "f=a; ${f('b')} c", "r=a; f=a/b; timeout 5 x ${f#\"$r\"}; git status", "git log ${r:-\"HEAD\"}", "q=; gh api a ${q:-\"-i\"} --method GET", "git log ${q:-\"%h --output=a\"}", "v=V1; git show ${v,,}", "x=1; echo ${x@Q}; git status", "a=(--output=a x); git diff ${a[@]:1}",
        "X=1 git status", "for f in a b; do git log -1 -- $f; done", "if git diff --quiet; then echo same; fi",
        "ls | xargs git log -1 --", "ls | xargs -0 grep git src", "ls | xargs -0r grep git src", "ls | xargs -n 1 grep git src",
        "ls | xargs -I {} echo git push {}", "env -i echo git push", "env -u X echo git push", "env X=/usr/bin/git ls a b",
        "sudo -u me ls /usr/bin/git x", "sudo -- echo git push", "sudo find . -name git -type d", "nice -5 grep git file",
        "timeout --foreground 5 grep git file", "stdbuf -oL grep git file", "ssh test ls git x", "ssh -p 22 git ls x", "wsl ls git x",
        "cmd /c echo git push", "ls | xargs grep git src", "find . -name git -type d", "git log --format='%h; git push'",
        "sudo ls /usr/bin/git", "git diff <(echo a) b", "printf 'git push\\n' > note.txt", "timeout 5 git status",
        "a='git push'; echo \"$a\"", "echo \"say \\\"git push\\\"\"", "g=git; $g status",
        "PY=/d/git/python; $PY x.py push; git status", "\"$PY\" x.py push; git status", "GIT_PAGER=cat git log",
        "PAGER= git log", "GIT_ROOT=$(git rev-parse --show-toplevel); ls \"$GIT_ROOT\"", "GIT_DIR=a git status",
        "timeout 60 python lint.py $(git ls-files) --fix", "sha=$(git rev-parse HEAD); git show $sha", ". ./git/activate x",
        "PAGER=less man git", "PAGER=less man git; git log", "export PAGER=less; man git", "PAGER=x echo $(git log)",
        "g=gi; ${g}t status", "g=di; ${g}git push", "f=a; ls ${f}.txt; git status", "(git status)",
        "$(git rev-parse --show-toplevel)/bin/check push", "env A='git push' ls -l", f"{MANY} ls {ALL_OF_THEM}; git status",
        "m=GET; gh api -X $m search/issues -f q=x", "R=repos/a/b; gh api \"$R/pulls\" --jq '.[0]'", "u=repos/a/b; gh api $u",
        "gh api \"$R/pulls\"", "q='.[] | -1'; gh api a --jq \"$q\"", "for n in 4 5; do gh pr view $n --json title; done",
        "s=status; git $s", "p='D:/My Files/x'; git -C \"$p\" status", "f='a b.py'; git diff -- \"$f\"", "git show $sha",
        "o='--stat -p'; git diff $o", "for f in a -b c; do git log -1 -- $f; done",
        "gh api repos/a/b --jq=$q", "gh api repos/a/b -q$q", "gh api $a/$b/pulls",
        # The words that the shell makes of a variable or a list.
        "o='-X GET'; gh api $o repos/a/b", "o='-X GET'; sudo gh api $o a", "o='-X GET'; bash -c \"gh api $o a\"",
        "o='-X GET'; eval gh api $o a", "o='log --oneline'; git $o", "o='--repo a/b'; gh pr $o view 4", "o=; git $o status",
        "git log --format=$'%h\\x09%s'", "printf $'\\x67o\\n'", "echo $'\\x01'; git status", "git log --grep $'\\q\\cA\\xZ'",
        "m='fix: --output=a'; git log --grep \"$m\"", "q='.a -X .b'; gh api a --jq \"$q\"", "o=-i; p=$o; gh api $o$p a",
        "o=(); o+=(-X GET); gh api \"${o[@]}\" a", "o=(log --output=a); git \"$o\"", "c=(git push); echo \"${c[@]}\"",
        "c=(git log -1); \"${c[@]}\"", "a='log --output=b'; o=($a); git \"$o\"", "a=x; a+=(); git log \"${a[@]}\"",
        "a=(x log); b=(status \"${a[@]}\"); git \"${b[2]}\"",
        "a=1; sudo git log --grep a=--output=b $a", "command -v git gh",
        "git {,--version}", "o={-p,--output=a}; git log $o", "git log -{1..3}", "git log --format={%h,x}", "cp a{,.bak}; git status", "git log -- {a,b}{c,d}",
        "for i in {1..100000}; do echo $i; done; git status", "echo " + "{a,b}" * 40 + "; git status", "{ls,-l}; git status", "git show HEAD@{1}", "find . -exec git log {} +",
        "[" + ",".join(["{\"a\":1,\"b\":2}"] * 40) + "]\ngit status", "p=/a/light; \"${p//[^a-z]/_}/run.sh\"; git status",
        "n='a b'; timeout 5 python x.py --out \"${n//[^a-z]/_}.png\"; git status", "v=V1.0; git show ${v::-2} ${v:1:-1}",
        "echo $(case x in a) ls;; (b) git log;; esac) git push",
        "echo ${ git status; } git push", "echo \"${ echo \"it's\"; } git push\"", "a=(x y); git log -${a[-1]}", "ids=1; ${ids.right} x; ${\"ids\".right} x", "ids=1; node -e \"const a = \\`g${ids.map(i => i.right)} ${has(ids, 'right')} ${ids ? 'git' : 'gh'} ${\"ids\" + 'right'}\\`\"",
        "v=main; git diff \"${v: :4}\"", "v=main; git show ${v: 0 : 2 }", "IFS=_; git status", "IFS=_; o=--stat_-p; git diff $o", "OLD=$IFS; IFS=$OLD; git log $x",
        "while IFS= read -r f; do git log -1 -- \"$f\"; done", "IFS=, read -ra x <<< 'a,b'; git status", "IFS=; o=log; git $o", "a[1]=x; git log ${a[1]}",
        "run() { echo \"+ $*\"; \"$@\"; }; run git status", "f() { grep \"$1\" x; }; f git", "set -- git log; \"$@\"", "\"$PY\" x.py; echo then git push", "\"$PY\" x.py; grep -v git x",
        "\"$PY\" x.py; g=/usr/bin/git; $g status", "\"$PY\" x.py 'the owner runs git push'", "echo git status | sh", "alias gs='git status'; gs", "bash -c 'echo $g git push'",
        "ls git-notes", "cat .git/git-push", "git diff ${b:-main}", "gh pr view \"${n:-4}\"", "git diff a{,.old}", "\"C:\\Git\\git.exe\" status",
        "eval echo git push"],
    "ps": [
        "$g = 'gi'; $g = \"${G}t\"; & $g status", "$n = 0; foreach ($i in 'gi', 'th') { $n += $i }; \"$n in all\"; git status",
        "$x='git'; $c=\"$x status\"; $c | iex", "$x = 'git'; \"$x status\" | iex",
        "[ValidateSet('git')][string]$g = 'git'; & $g status",
        "\"home: $HOME\"; findstr 'git push' a.md",   # a string that PowerShell only shows
        "& git status", "& \"C:\\Program Files\\Git\\cmd\\git.exe\" status", "$x = git status --short",
        "if (git status --short) { 'dirty' }", "git show 'HEAD@{1}'", "git show stash@{0}", "(git status).Length",
        "$a = 'git push'", "Write-Output @'\ngit push\n'@", "git status 2>$null", "git log *> log.txt",
        "Get-Command git", "Get-ChildItem C:\\repo\\git -Filter push", "'it''s; git push'", "<# git push #> ls",
        "Select-String \"git `\"push\" a.md", "$g = 'git'; & $g status", "$g = 'git push'; $g.Length",
        "(git log).Count -gt 5", "$py = 'C:\\git\\python.exe'; & $py x.py push", "& $py x.py push; git status",
        "$env:GIT_PAGER = 'cat'; git log", "$n = (git status).Length; $n -eq 0", "git status && git log -1",
        "$r = 'repos/a/b'; gh api \"$r/pulls\"", "$p = 'D:\\My Files\\x'; git -C $p status", "$o = '--stat','-p'; git diff @o",
        "$o = '-X','GET'; gh api $o a", "$o = \"-X\", \"GET\"; gh api @o a", "$a = @('log', '--oneline'); git @a",
        "$a = @(\n  'api'\n  'a'\n  '-XGET'\n); gh @a", "$o = [string[]]('-X','GET'); gh api $o a",
        "$q = '.a -X .b'; gh api a --jq $q", "$q = '.a','-X','.b'; gh api a --jq=$q",
        "$q = '.a','-X','.b'; gh api a --jq \"$q\"", "$p = Join-Path a b; git -C $p status", "$admin -eq 1; git status",
        "$o = '-q'; $o += '.a','-X'; gh api $o POST", "gh api '-X', 'GET' a", "$f = @(git ls-files); git log -- $f",
        "foreach ($n in 4, 5) { gh pr view $n --json title,body }", "[int] $n = 5; git status", "[string]$o = '--stat'; git diff $o",
        "powershell -NoProfile -Command echo git push", "function run { & @args }; run git status", "& $x; \"git exit code: $LASTEXITCODE\"",
        "& $x; Get-Command git -ErrorAction SilentlyContinue", "& $x; Test-Path a\\git", "& $x; $g = 'C:\\git\\git.exe'; & $g status", "Get-Content x | iex; git status"],
}


def self_test(work: Path) -> int:
    work.mkdir(parents=True, exist_ok=True)
    results = []

    def expect(name, wrong):
        results.append((name, not wrong))
        print(f"{'PASSED' if not wrong else 'FAILED'}   {name}" + (f": {wrong[:8]}" if wrong else ""))

    def cases(table):
        return [(shell, text) for group, texts in table.items() for text in texts
                for shell in (("sh", "ps") if group == "both" else (group,))]
    expect("refused", [case for case in cases(REFUSED) if refusal(case[1], (case[0],)) is None])
    expect("passed", [(*case, reason) for case in cases(PASSED) if (reason := refusal(case[1], (case[0],)))])
    expect("either_shell", [text for text in ("`git push`", "& git push", "a=1; git push", "a=1; $g = 'git'; & $g push")
                            if not refusal(text, ("sh", "ps"))])
    expect("shell_that_sets", [text for text in ("o='-X GET'; gh api $o a", "$o = '-X','GET'; gh api $o a",
                                                 "for n in 4 5; do gh api $n; done",
                                                 "d=../x; git -C $d status -sb", "o=--no-pager; git $o log", "$r = 'a/b'; gh -R $r pr view 4") if refusal(text, ("sh", "ps"))])
    # A variable set the way one shell does it does not stop the line from being read as the other.
    expect("other_shell", [text for text in ("a=1; g`it push", "a=1; & 'git' push", "$a = 1; g\\it push", "$g = 'x'; g=git; $g push",
                                             "for a in 1; do :; done; g`it push", "$a = 1; $a git push", "a=1; git $a push") if not refusal(text, ("sh", "ps"))])
    # No text an agent can send may raise an error or never end.
    draw, broken = random.Random(7), []
    parts = ["git", "gh", "push", "status", " ", "\n", "'", '"', "`", "\\", "$", "(", ")", "{", "}", "<", ">", "&", "|",
             ";", "#", "@", "@'", "'@", "$(", "${", "2", "=", "bash -c ", "\r\n", "\0", "\u00e9", "$a", "a=", "for ",
             " in ", "sudo ", "env ", "find ", " -exec ", "^", ",", "$env:", "$a = ", "+=", "a=(", "@(", "[@]}", "[9]}", "{a,",
             "$'", "eval ", "foreach (", "@a", "`n", "\\n", "\2", "\4", "\\x67", "\\c", "\\U0fffffff", "\\x{", "\\1", "`u{ffffff}"]
    for _ in range(20000):
        text = "".join(draw.choice(parts) for _ in range(draw.randint(1, 14)))
        try:
            judged(text, ("sh", "ps"))
        except Exception as error:
            broken.append((text, f"{type(error).__name__}: {error}"))
    expect("no_text_raises", broken)
    # Long lines made to be slow are still judged soon, and one nested past what can be read is refused.
    slow = []   # the seconds of processor time that each takes, whatever else the machine does
    chain = "".join(f"a{n}=$a{n + 1};" for n in range(2000))
    for text in ("find git -exec " * 3000 + "x", "sudo bash " * 3000 + "git", "a=sudo;" + " $a" * 3000 + " git x",
                 chain + " $a0 git x", chain + " $a0" * 3000 + " git x", "a=b;a=$a$a;a=c;" * 60 + "$a$a git x",
                 "if " * 5000 + "git", f"{MANY} {ALL_OF_THEM} git x", chain + " git log" + " $a0" * 3000,
                 chain + " git log " + " ".join(f"$a0{n}x$a{n}" for n in range(2000)),
                 "for f in " + "a.py " * 3000 + "; do git log -1 -- $f; done", "git log " + "{a,b}" * 3000,
                 "a=(" + "x " * 3000 + "); git log ${a[@]}", "a=();" + "a+=(x);" * 3000 + "git log \"${a[@]}\"",
                 chain + "; ".join(f"git log $a{n}" for n in range(1900, 2000)),
                 "".join(f"a{n}=1; a{n}=2; " for n in range(11)) + f"git log {''.join(f'$a{n}' for n in range(11))}; " * 400,
                 "".join(f"a{n}=${{a{n + 1}#x}};" for n in range(2000)) + "git log $a0 ${a1,,}", "git log " + "${" * 3000,
                 "a=x;" + "a=${a:-$a};" * 300 + "git log ${a//x/xx}", "a=" + "x" * 9000 + "; git log ${a##*y} ${a//*x*x*y/}",
                 "$a = " + "'a'," * 3000 + "'a'; git log $a", "[a]" * 3000 + "x; git log", "$a = " + "[a]" * 3000 + "'x'; git log",
                 "[a] " * 3000 + "$a = 1; git log", "[a(" * 3000 + "; git log", "[a(b)]" * 3000 + "x; git log", "[a" * 3000 + "]" * 3000 + "; git log",
                 "sudo " + "-u sudo " * 24 + "git x", "sudo " + "-u ssh " * 24 + "x x", "sudo -u " * 400 + "git x",
                 "sudo " + "-u sudo " * 24 + "ls git", "git log " + "{" * 9000 + "a,b", "git log " + "{a}," * 9000, "git log [" + "{\"a\":1}," * 9000,
                 "{a,b}{a,b}{a,b}{a,b}{a,b}{a,b}{a,b}{a,b} " * 2000 + "git x", "`{a,b}{a,b}{a,b}{a,b}{a,b}{a,b}`" * 500 + "git x", "git log " + "{a,b,c}" * 9000,
                 "a=b;" + "a=$a$b;" * 3000 + "$a git x", "g=a;" + "g+=b;" * 3000 + "$g git x", "if x; then a=1;" + "a=$a$b;b=$a$b;" * 1000 + "$a $b git x",
                 "for x in a b; do " + "c=$c$x;d=$d$c;" * 1000 + "done; $c $d git x", "a=b;" + "".join(f"a{n}=$a;a=$a{n};" for n in range(1000)) + "$a git x",
                 "$(case x in a) " * 60 + "git x", "case x in (a) " * 3000 + "git x", "${ " * 3000 + "git x", "${ a; " * 60 + "}" * 60 + "git x"):
        started = time.process_time()
        refusal(text, ("sh", "ps"))
        slow.append(round(time.process_time() - started, 1))
    expect("slow_lines", sorted(slow, reverse=True) if max(slow) > 8 else [])   # each took under a second when this was written
    from unittest.mock import patch
    with patch.dict(refusal.__globals__, judged=lambda *_: 1 // 0):   # a hook that fails lets a Codex call run
        expect("error_refuses", [] if "ZeroDivisionError" in str(refusal("ls", ("sh",))) else ["passed"])
    expect("nested_too_deep", [] if refusal("$(" * 5000 + "git push", ("sh",)) else ["passed"])
    failed = sum(not passed for _, passed in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog="context_hooks.py calls this module; "
                                     "alone it runs only its self-test.")
    parser.add_argument("--self-test", action="store_true", required=True)
    parser.add_argument("--work", type=Path, required=True, help="an approved folder for the self-test")
    return self_test(parser.parse_args().work)


if __name__ == "__main__":
    raise SystemExit(main())
