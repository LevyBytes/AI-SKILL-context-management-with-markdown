#!/usr/bin/env python3
"""Tell whether a shell command runs a Git or gh command that could change something.

Usage:
  python git_guard.py --self-test --work <folder>

context_hooks.py calls refusal() before every shell command of an agent. A git command passes only when tasks.py's
read-only list holds its subcommand, and a gh command only when it does nothing but show something; everything else is
refused, so a command nobody thought of is refused too.

The command line is read as Bash or PowerShell reads it: chained commands, subshells, substitutions, script blocks,
variables set first, wrappers such as xargs and sudo, and text handed to another shell, such as bash -c "...". Text that
only mentions git, in quotes, a comment or another program's argument, is not a command and passes. What a script or
inline code does when it runs is not on the command line, so this cannot see it; the project's written rule covers it.

It reads text only: it starts no process, writes nothing and runs no Git.
"""
import argparse
import random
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
GUARDED = ("git", "gh")
# Words a command can stand behind in its own line.
PREFIXES = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "}", "time", "return", "."}
SHELLS = {"bash": "sh", "sh": "sh", "zsh": "sh", "dash": "sh", "ksh": "sh", "ssh": "sh", "wsl": "sh", "trap": "sh",
          "powershell": "ps", "pwsh": "ps", "iex": "ps", "invoke-expression": "ps", "cmd": "ps", "eval": None}
WRAPPERS = {"sudo", "doas", "env", "timeout", "nohup", "nice", "ionice", "stdbuf", "setsid", "command", "builtin",
            "exec", "xargs", "parallel", "watch", "winpty", "start", "start-process", "saps", "call", "find"}
# Programs that take git as text: behind one of these, a wrapper's git is an argument and not a command.
TEXT_PROGRAMS = {"grep", "egrep", "fgrep", "rg", "ls", "echo", "printf", "cat", "which", "where", "sed", "awk", "man",
                 "test"}
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=")
PS_ASSIGNMENT = re.compile(r"\$[\w:]+\+?=(?=.)")
# The gh commands that only show something: a word on its own, or an action after a group such as pr or issue.
GH_ALONE = {"status", "search", "version", "help"}
GH_ACTIONS = {"list", "view", "status", "diff", "checks", "watch", "check", "field-list", "item-list"}
MAX_DEPTH = 5


class Reader:
    """Splits a command line into simple commands, each a list of its words with quotes and escapes resolved."""

    def __init__(self, text, shell):
        self.text, self.ps, self.at, self.found = text, shell == "ps", 0, []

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
                self.read(")")
                part += "$()"
            elif c == "`":
                self.nested(self.until("`"))
                part += "``"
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
            elif c in "\n;|)" or (c == "&" and after != ">") or (self.ps and c in "{}" and not (word or "").endswith("@")):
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
                self.nested(self.until("`"))
                word = (word or "") + "``"
            elif c == "$" and after == "{" or c == "{" and self.ps:
                body = self.until("}")
                if "$(" in body or "`" in body:
                    self.nested(body)
                word = (word or "") + c + body + "}"
            elif c == "(" or (c in "$<>" and after == "(" and not (self.ps and c in "<>")):
                self.at += c != "("
                self.read(")")
                word = (word or "") + "()"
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
    method, fields = None, False
    for n, arg in enumerate(args):
        if arg.startswith("-") and not arg.startswith("--"):
            arg = "-" + arg[1:].lstrip("i")   # -i, which only prints headers, can lead a group of short options
        if arg in ("-X", "--method"):
            method = args[n + 1] if n + 1 < len(args) else ""
        elif arg.startswith(("-X", "--method=")):
            method = arg.removeprefix("-X").removeprefix("--method=").lstrip("=")
        elif arg.startswith(("-f", "-F", "--field", "--raw-field", "--input")):
            fields = True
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


def command_reason(words, shell, depth):
    words = list(words)
    while words:
        if words[0].lower() in PREFIXES or (shell == "sh" and ASSIGNMENT.match(words[0])):
            words.pop(0)
        elif shell == "sh" and "{" in words[1:3]:   # a function: f() { or function f {
            del words[:words.index("{") + 1]
        elif shell == "ps" and len(words) > 1 and words[1] in ("=", "+="):
            del words[:2]
        elif shell == "ps" and PS_ASSIGNMENT.match(words[0]):
            words[0] = PS_ASSIGNMENT.sub("", words[0], count=1)
        else:
            break
    if not words:
        return None
    name = program(words[0])
    if name in GUARDED:
        return git_reason(words) if name == "git" else gh_reason(words)
    if name in SHELLS:
        for word in words[1:]:
            if re.search(r"\s", word) and (reason := text_reason(word, SHELLS[name] or shell, depth + 1)):
                return reason
    elif name not in WRAPPERS:
        return None
    if name == "find":   # only what -exec and its kind run is a command; git elsewhere is a name to look for
        starts = [n for n, word in enumerate(words) if word in ("-exec", "-execdir", "-ok", "-okdir")]
        return next((reason for n in starts if (reason := command_reason(words[n + 1:], shell, depth))), None)
    for n, word in enumerate(words[1:], 1):
        if program(word) in TEXT_PROGRAMS:
            break
        if program(word) in GUARDED and n + 1 < len(words):
            return command_reason(words[n:], shell, depth)
    return None


def text_reason(text, shell, depth=0):
    if depth > MAX_DEPTH or not MENTIONS.search(text):
        return None
    reader = Reader(text.replace("\r\n", "\n"), shell)
    while reader.at < len(reader.text):   # a stray closing bracket ends one read, not the line
        reader.read()
    return next((reason for words in reader.found if (reason := command_reason(words, shell, depth))), None)


def refusal(command, shells):
    """Why a command line could change something through git or gh, read as each of the shells named, "sh" for Bash and
    "ps" for PowerShell; None when it only reads or runs neither."""
    return next((reason for shell in shells if (reason := text_reason(command, shell))), None)


# Self-test ----------------------------------------------------------------------------------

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
        "gh api repos/a/b --input body.json", "gh pr view 4; gh pr close 4"],
    "sh": [
        "GIT_DIR=a git push", "X=$(git rev-parse HEAD) git push", "git -C $(pwd) commit -m x",
        "if git diff --quiet; then git push; fi", "for f in a b; do git add $f; done", "! git push",
        "{ git push; }", "f() { git push; }; f", "ls | xargs git add", "ls | xargs -I {} git add {}",
        "find . -name a -exec git add {} \\;", "`git push`", "echo `git push`", "cat <(git push)", "\\git push",
        "/usr/bin/git push", "git \\\n  push", "env A=1 git push", "nohup git push &", "eval 'git push'",
        "case $x in a) git push;; esac", "echo ${x:-$(git push)}", "trap 'git push' EXIT"],
    "ps": [
        "& git push", "& \"C:\\Program Files\\Git\\cmd\\git.exe\" push", "& \"$env:DEVTOOLS\\Git\\cmd\\git.exe\" push",
        "$x = git push", "$x=git push", "$null = git add .", "[void](git add .)", "if ($a) { git push }",
        "a | % { git add $_ }", "git `\n  push", "Invoke-Expression \"git push\"", "iex 'git push'",
        "git status; if ($?) { git push }", "git commit -m @'\nwords\n'@", "\"$(git push)\"",
        "git log @'\na\n'@; git push", "<# note #> git push"],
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
        "gh api -X GET search/issues -f q=x", ""],
    "sh": [
        "X=1 git status", "for f in a b; do git log -1 -- $f; done", "if git diff --quiet; then echo same; fi",
        "ls | xargs git log -1 --", "ls | xargs grep git src", "find . -name git -type d", "git log --format='%h; git push'",
        "sudo ls /usr/bin/git", "git diff <(echo a) b", "printf 'git push\\n' > note.txt", "timeout 5 git status",
        "a='git push'; echo \"$a\"", "echo \"say \\\"git push\\\"\""],
    "ps": [
        "& git status", "& \"C:\\Program Files\\Git\\cmd\\git.exe\" status", "$x = git status --short",
        "if (git status --short) { 'dirty' }", "git show 'HEAD@{1}'", "git show stash@{0}", "(git status).Length",
        "$a = 'git push'", "Write-Output @'\ngit push\n'@", "git status 2>$null", "git log *> log.txt",
        "Get-Command git", "Get-ChildItem C:\\repo\\git -Filter push", "'it''s; git push'", "<# git push #> ls",
        "Select-String \"git `\"push\" a.md"],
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
             ";", "#", "@", "@'", "'@", "$(", "${", "2", "=", "bash -c ", "\r\n", "\0", "\u00e9"]
    for _ in range(20000):
        text = "".join(draw.choice(parts) for _ in range(draw.randint(1, 14)))
        try:
            refusal(text, ("sh", "ps"))
        except Exception as error:
            broken.append((text, f"{type(error).__name__}: {error}"))
    expect("no_text_raises", broken)
    failed = sum(not passed for _, passed in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test")
    args = parser.parse_args()
    if not args.self_test or args.work is None:
        parser.error("context_hooks.py calls this module; run it alone only with --self-test --work <folder>")
    return self_test(args.work)


if __name__ == "__main__":
    raise SystemExit(main())
