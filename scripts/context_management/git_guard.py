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
variable, and a program that a substitution works out, such as $(command -v git), is refused. A variable that makes Git
or gh run another program, such as GIT_PAGER, is refused when Git or gh gets it. Text that only mentions git, in quotes,
a comment or another program's argument, is not a command and passes. What a script, an alias or inline code does when it
runs is not on the command line, so this cannot see it; the project's written rule covers it.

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
GUARDED = ("git", "gh")
# Words a command can stand behind in its own line.
PREFIXES = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "}", "time", "return"}
SHELLS = {"bash": "sh", "sh": "sh", "zsh": "sh", "dash": "sh", "ksh": "sh", "ssh": "sh", "wsl": "sh", "trap": "sh",
          "powershell": "ps", "pwsh": "ps", "iex": "ps", "invoke-expression": "ps", "cmd": "ps", "eval": None}
WRAPPERS = {"sudo", "doas", "env", "timeout", "nohup", "nice", "ionice", "stdbuf", "setsid", "command", "builtin",
            "exec", "xargs", "parallel", "watch", "winpty", "start", "start-process", "saps", "call", "find"}
TEXT_WRAPPERS = {"watch", "parallel", "env"}   # these also take a whole command line as one argument
# Programs that take git as text: behind one of these, a wrapper's git is an argument and not a command.
TEXT_PROGRAMS = {"grep", "egrep", "fgrep", "rg", "ls", "echo", "printf", "cat", "which", "where", "sed", "awk", "man",
                 "test"}
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=")
PS_ASSIGNMENT = re.compile(r"\$[\w:]+\+?=(?=.)")
DECLARES = {"export", "declare", "typeset", "local", "readonly", "set"}
VARIABLE = re.compile(r"\$(?:\{(?:\w+:)?(\w+)\}|(?:\w+:)?(\w+))")
GLUED = re.compile(r"\w\$|\$\w+\$|\$\{[\w:]+\}[\w$]")   # a variable that is a part of a word, as in ${g}t
COMPUTED = re.compile(r"\$\(.*\)(?:\.\w+)*", re.S)   # how Reader keeps a substitution, its spaces turned into NUL
# A program word whose value the line does not show, but which names git: $(command -v git), unlike $(git rev-parse HEAD),
# whose output is a word and no program, and a variable such as $GIT.
COMPUTED_GIT = re.compile(r"\$\((?!(?:[^\0]*[/\\])?(?:git|gh)(?:\.exe)?\b).*(?<![a-z])(?:git|gh)(?![a-z]).*\)(?:\.\w+)*",
                          re.S | re.I)
GIT_NAME = re.compile(r"\$\{?(?:env:)?(?:git|gh)(?:_?(?:bin|cmd|exe|path))?\}?", re.I)
UNREADABLE = "the program it runs is worked out when the line runs, and it can be git or gh"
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
UNFOLLOWED = "${GIT"   # stands for what was not followed: it can be git, as GIT_NAME reads it, and no line can write it
_steps = [0]   # taken for the line that refusal is judging


class Reader:
    """Splits a command line into simple commands, each a list of its words with quotes and escapes resolved."""

    def __init__(self, text, shell):
        self.text, self.ps, self.at, self.found = text, shell == "ps", 0, []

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
                part += self.text[self.at:self.at + 1]
                self.at += 1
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
                part += c
        return part

    def read(self, closer=None):
        """Read commands up to closer, or to the end, adding each to found."""
        text, words, word, target = self.text, [], None, False   # target: the next word is a redirection's file

        def end_word():
            nonlocal word, target
            if word is not None:
                if not target:
                    words.append(word)
                word, target = None, False

        def end_command():
            nonlocal words, target
            end_word()
            target = False
            if words:
                self.found.append(words)
            words = []

        while self.at < len(text):
            c, after = text[self.at], text[self.at + 1:self.at + 2]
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
                body = self.until("\n" + after + "@")
                if after == '"' and "$(" in body:
                    self.nested('"' + body.replace('"', '""') + '"')
                word = body
            elif c == "'":
                word = (word or "") + self.single()
            elif c == '"':
                word = (word or "") + self.double()
            elif c == "`":
                start = self.at
                self.nested(self.until("`"))
                word = (word or "") + self.inside(start)
            elif c == "$" and after == "{" or c == "{" and self.ps:
                body = self.until("}")
                if "$(" in body or "`" in body:
                    self.nested(body)
                word = (word or "") + c + body + "}"
            elif c == "(" or (c in "$<>" and after == "(" and not (self.ps and c in "<>")):
                self.at += c != "("
                start = self.at
                self.read(")")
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
        end_command()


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


def assigned(words, shell):
    """The (name, value) pairs one command sets, A=1 git, export A=1, env A=1 git, $a = 1, $env:A = 1 or for a in 1 2, and
    whether only the program it runs gets them, as in the first and third."""
    words = list(itertools.dropwhile(lambda word: word == "&" or word.lower() in PREFIXES, words))
    if not words:
        return [], False
    if shell == "ps" and program(words[0]) not in DECLARES:
        name = VARIABLE.match(words[0])
        text = " ".join([words[0][name.end():], *words[1:]]).lstrip(" +") if name else ""
        return [(name[1] or name[2], text[1:].strip())] if text.startswith("=") else [], False
    if len(words) > 3 and words[0] == "for" and words[2] == "in":
        return [(words[1], value) for value in words[3:]], False
    first = next((n for n, word in enumerate(words) if not ASSIGNMENT.match(word)), len(words))
    own = first < len(words) and program(words[first]) not in DECLARES
    if program(words[0]) not in DECLARES | WRAPPERS:   # only the assignments before the program
        words = words[:first]
    return [(re.split(r"\W", word, maxsplit=1)[0], word.split("=", 1)[1]) for word in words if ASSIGNMENT.match(word)], own


def variable_reason(name, value):
    """Why a variable set beside a git command could change what Git or gh runs, or None."""
    if not RUNS_PROGRAM.fullmatch(name) or name.upper().endswith("PAGER") and value.strip() in ("", "cat"):
        return None
    return f"the variable {name} can make Git or gh run another program"


def forms(word, names):
    """What a word can be once the values that the same line gives its variables are put in, each variable once. One with
    too many forms to follow can also be UNFOLLOWED."""
    waiting, found, start = [(word, frozenset())], [], _steps[0]
    while waiting:
        if _steps[0] >= min(start + MAX_FORMS, MAX_STEPS):
            return [*found, UNFOLLOWED]
        text, done = waiting.pop()
        _steps[0] += 1 + len(text) // 500
        name = next((name for part in VARIABLE.finditer(text) if (name := (part[1] or part[2]).lower()) in names
                     and name not in done), None)
        if name is None:
            found.append(text)
            continue
        waiting += [(VARIABLE.sub(lambda part: value if (part[1] or part[2]).lower() == name else part[0], text), done | {name})
                    for value in names[name]]
    return found


def stand_in(word, names):
    """The words that a word with variables stands for when the same line sets them, such as $g or ${g}t: those that run
    git or can, if any do, else those that run a shell or a wrapper. Any other word stands for itself."""
    if "$" not in word:
        return [word]
    values = [words for form in forms(word, names) if form != word for words in ([form], form.split())]
    return next((value for group in (GUARDED, SHELLS, WRAPPERS) for value in values if value and (
        program(value[0]) in group or group is GUARDED and (GIT_NAME.fullmatch(value[0]) or COMPUTED_GIT.fullmatch(value[0])))),
        [word])


def guarded_reason(words, shell, names):
    """Why a git or gh command could change something, with the values that the line gives its variables put in. A value
    that holds options, as in o='-X POST'; gh api $o a, becomes the words that the shell makes of it."""
    check = git_reason if program(words[0]) == "git" else gh_reason
    if shell == "ps":   # @o hands a program the items of $o
        words = [re.sub(r"^@(?=\w+$)", "$", word) for word in words]
    different = list(dict.fromkeys(words))
    for form in [UNFOLLOWED] if UNFOLLOWED in words else forms("\1".join(different), names):
        if form == UNFOLLOWED:
            return "its variables have too many values to be followed"
        value = dict(zip(different, form.split("\1")))
        parts = [[part for part in re.split(r"[\s,]+" if shell == "ps" else r"\s+", value[word]) if part]
                 if value[word] != word else [word] for word in words]
        options = any(len(split) > 1 and any(part.startswith("-") for part in split) for split in parts)
        for argv in [[value[word] for word in words]] + ([list(itertools.chain(*parts))] if options else []):
            if reason := check(argv):
                return reason
    return None


def command_reason(words, shell, depth, names, ran):
    """Why one simple command could change something; names holds the values this line gives its variables, and ran gets
    the name of each git or gh it runs, also through a wrapper or another shell."""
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
    stands = {word: stand_in(word, names) for word in set(words)}
    words = [part for n, word in enumerate(words) for part in (stands[word] if n or called else [word])]
    while called and words and (words[0] == UNFOLLOWED or VARIABLE.fullmatch(words[0]) or COMPUTED.fullmatch(words[0])):
        if GIT_NAME.fullmatch(words[0]) or COMPUTED_GIT.fullmatch(words[0]):
            return UNREADABLE
        words.pop(0)   # it may be empty or a wrapper, so the next word may be the program
    if not words:
        return None
    name = program(words[0])
    if name in GUARDED:
        ran.append(name)
        return guarded_reason(words, shell, names)
    if name not in SHELLS and name not in WRAPPERS:
        return None
    if name in ("start", "start-process", "saps"):   # -ArgumentList 'a','b' is one word here
        words = [part for word in words for part in word.split(",") if part]
    elif name == "cmd":
        words = [word.replace("^", "") for word in words]   # cmd's escape character
    elif name == "env":   # -S takes a whole command line
        words = [re.sub(r"^(?:-\w*S|--split-string=)", "", word) for word in words]
    if name == "find":   # only what -exec and its kind run is a command; git elsewhere is a name to look for
        starts = [n for n, word in enumerate(words) if word in ("-exec", "-execdir", "-ok", "-okdir")] + [len(words)]
        return next((reason for n, end in zip(starts, starts[1:])
                     if (reason := command_reason(words[n + 1:end], shell, depth, names, ran))), None)
    if name in SHELLS or name in TEXT_WRAPPERS:
        for word in words[1:]:
            if re.search(r"\s", word) and (reason := text_reason(word, SHELLS.get(name) or shell, depth + 1, names, ran)):
                return reason
    for n, word in enumerate(words[1:-1], 1):
        if program(word) in TEXT_PROGRAMS:
            break
        if program(word) in GUARDED or name in WRAPPERS and program(word) in SHELLS:
            return command_reason(words[n:], shell, depth, names, ran)
        if name in WRAPPERS and (GIT_NAME.fullmatch(word) or COMPUTED_GIT.fullmatch(word)):
            return UNREADABLE
    return None


def text_reason(text, shell, depth=0, names=None, ran=None):
    bare = QUOTING.sub("", text)
    if not names and not MENTIONS.search(text) and not MENTIONS.search(bare) and not GLUED.search(bare):
        return None
    if depth > MAX_DEPTH:
        return "the line hands text from shell to shell too many times to be read"
    reader = Reader(text.replace("\r\n", "\n"), shell)
    while reader.at < len(reader.text):   # a stray closing bracket ends one read, not the line
        reader.read()
    names = {name: list(values) for name, values in (names or {}).items()}
    lasting, commands = None, []   # lasting: a variable that every program of the line gets, for example by export
    for words in reader.found:
        pairs, own = assigned(words, shell)
        for name, value in pairs:
            names.setdefault(name.lower(), []).append(value)
        reason = next((reason for pair in pairs if (reason := variable_reason(*pair))), None)
        lasting = lasting or (None if own else reason)
        commands.append((words, reason if own else None))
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
    "ps" for PowerShell; None when it only reads or runs neither."""
    command, _steps[0] = command.replace("\1", ""), 0   # guarded_reason puts that character between words
    try:
        return next((reason for shell in shells if (reason := text_reason(command, shell))), None)
    except RecursionError:
        return "the line nests its brackets too deep to be read"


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
        "bash -c \"cd a && git push\"", "sh -lc 'git push'", "powershell -NoProfile -Command git push",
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
        "cmd /c g^it push", "g\"it\" push", "'gi't push", "git grep -O x", "git grep -nOless x",
        "git grep --open-files x", "git ls-remote --upload-pa=x .", "git ls-remote --exec=x .", "git log -p --ext-diff",
        "git show --textconv HEAD:a"],
    "sh": [
        "GIT_DIR=a git push", "X=$(git rev-parse HEAD) git push", "git -C $(pwd) commit -m x",
        "if git diff --quiet; then git push; fi", "for f in a b; do git add $f; done", "! git push",
        "{ git push; }", "f() { git push; }; f", "ls | xargs git add", "ls | xargs -I {} git add {}",
        "find . -name a -exec git add {} \\;", "`git push`", "echo `git push`", "cat <(git push)", "\\git push",
        "/usr/bin/git push", "git \\\n  push", "env A=1 git push", "nohup git push &", "eval 'git push'",
        "case $x in a) git push;; esac", "echo ${x:-$(git push)}", "trap 'git push' EXIT",
        # A shell behind a wrapper, and text a wrapper hands on.
        "env A=1 sh -c 'cd x && git push'", "ls | xargs -I {} sh -c 'git add {}'", "find . -exec sh -c 'git add {}' \\;",
        "sudo -u me env A=1 nice bash -lc 'git push'", "env -S 'git push'", "env --split-string='git push'",
        "watch 'git pull'", "parallel 'git add {}' ::: a b", "timeout $t bash -c 'git push'",
        "eval \"eval \\\"eval \\\\\\\"eval 'eval git\\ push'\\\\\\\"\\\"\"",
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
        # Variables that name a program for Git or gh to run.
        "GIT_PAGER='git push' git log", "PAGER='sh x' git log", "export GIT_SSH_COMMAND='sh x'; git ls-remote o",
        "env GIT_EXTERNAL_DIFF=x git diff", "PAGER=less git log", "PAGER='sh x' bash -c 'git log'", "export PAGER=x; ls; git log",
        "PAGER=x sudo git log", "GIT_CONFIG_COUNT=1 git status", "GH_PAGER='sh x' gh pr view 4"],
    "ps": [
        "& git push", "& \"C:\\Program Files\\Git\\cmd\\git.exe\" push", "& \"$env:DEVTOOLS\\Git\\cmd\\git.exe\" push",
        "$x = git push", "$x=git push", "$null = git add .", "[void](git add .)", "if ($a) { git push }",
        "a | % { git add $_ }", "git `\n  push", "Invoke-Expression \"git push\"", "iex 'git push'",
        "git status; if ($?) { git push }", "git commit -m @'\nwords\n'@", "\"$(git push)\"",
        "git log @'\na\n'@; git push", "<# note #> git push", "g`it push", "$g = 'git'; & $g push", "$g='git'; & $g push",
        "& (Get-Command git) push", "$g = (Get-Command git).Source; & $g push", "& $env:GIT push # git", "a && & 'git' push",
        "$g = 'C:\\Program Files\\Git\\cmd\\git.exe'; & $g push", "$env:GIT_PAGER = 'git push'; git log",
        "$env:GIT_SSH='x'; git ls-remote o", "$g='gi'; & \"${g}t\" push", "$d='C:\\Git'; & \"$d\\git.exe\" push",
        "cmd /c \"set GIT_PAGER=x&& git log\"", "$o = '-X','POST'; gh api $o repos/a/b", "$m='POST'; gh api -X $m repos/a/b",
        "$o = '-X','POST'; gh api @o repos/a/b", "$o = @('-X','POST'); gh api @o repos/a/b", "gh api $env:OPTIONS repos/a/b",
        "$o = '--stat','--output=a'; git diff @o"],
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
        "git log --text -p", "git grep -e Only x", "git grep -n x", "git diff --exit-code", "git diff --no-ext-diff"],
    "sh": [
        "X=1 git status", "for f in a b; do git log -1 -- $f; done", "if git diff --quiet; then echo same; fi",
        "ls | xargs git log -1 --", "ls | xargs grep git src", "find . -name git -type d", "git log --format='%h; git push'",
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
        "gh api repos/a/b --jq=$q", "gh api repos/a/b -q$q", "gh api $a/$b/pulls"],
    "ps": [
        "& git status", "& \"C:\\Program Files\\Git\\cmd\\git.exe\" status", "$x = git status --short",
        "if (git status --short) { 'dirty' }", "git show 'HEAD@{1}'", "git show stash@{0}", "(git status).Length",
        "$a = 'git push'", "Write-Output @'\ngit push\n'@", "git status 2>$null", "git log *> log.txt",
        "Get-Command git", "Get-ChildItem C:\\repo\\git -Filter push", "'it''s; git push'", "<# git push #> ls",
        "Select-String \"git `\"push\" a.md", "$g = 'git'; & $g status", "$g = 'git push'; $g.Length",
        "(git log).Count -gt 5", "$py = 'C:\\git\\python.exe'; & $py x.py push", "& $py x.py push; git status",
        "$env:GIT_PAGER = 'cat'; git log", "$n = (git status).Length; $n -eq 0", "git status && git log -1",
        "$r = 'repos/a/b'; gh api \"$r/pulls\"", "$p = 'D:\\My Files\\x'; git -C $p status", "$o = '--stat','-p'; git diff @o"],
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
    expect("either_shell", [text for text in ("`git push`", "& git push") if not refusal(text, ("sh", "ps"))])
    # No text an agent can send may raise an error or never end.
    draw, broken = random.Random(7), []
    parts = ["git", "gh", "push", "status", " ", "\n", "'", '"', "`", "\\", "$", "(", ")", "{", "}", "<", ">", "&", "|",
             ";", "#", "@", "@'", "'@", "$(", "${", "2", "=", "bash -c ", "\r\n", "\0", "\u00e9", "$a", "a=", "for ",
             " in ", "sudo ", "env ", "find ", " -exec ", "^", ",", "$env:"]
    for _ in range(20000):
        text = "".join(draw.choice(parts) for _ in range(draw.randint(1, 14)))
        try:
            refusal(text, ("sh", "ps"))
        except Exception as error:
            broken.append((text, f"{type(error).__name__}: {error}"))
    expect("no_text_raises", broken)
    # Long lines made to be slow are still judged soon, and one nested past what can be read is refused.
    started, slow = time.monotonic(), []
    chain = "".join(f"a{n}=$a{n + 1};" for n in range(2000))
    for text in ("find git -exec " * 3000 + "x", "sudo bash " * 3000 + "git", "a=sudo;" + " $a" * 3000 + " git x",
                 chain + " $a0 git x", chain + " $a0" * 3000 + " git x", "a=b;a=$a$a;a=c;" * 60 + "$a$a git x",
                 "if " * 5000 + "git", f"{MANY} {ALL_OF_THEM} git x", chain + " git log" + " $a0" * 3000,
                 chain + " git log " + " ".join(f"$a0{n}x$a{n}" for n in range(2000)),
                 "for f in " + "a.py " * 3000 + "; do git log -1 -- $f; done"):
        refusal(text, ("sh", "ps"))
        slow.append(round(time.monotonic() - started, 1))
    expect("slow_lines", slow[::-1] if slow[-1] > 8 else [])   # each took under a second when this was written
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
