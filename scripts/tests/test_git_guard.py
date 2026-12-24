#!/usr/bin/env python3
"""Tests for scripts/context_management/git_guard.py."""

from __future__ import annotations

import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("context_management/git_guard.py")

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
        "cmd /c g^it push", "g\"it\" push", "git grep -O x", "git grep -nOless x", "command -p git push",
        "git grep --open-files x", "git ls-remote --upload-pa=x .", "git ls-remote --exec=x .", "git log -p --ext-diff",
        "git show --textconv HEAD:a"],
    "sh": [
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
        "$o = '--stat','--output=a'; git diff @o", "$o = @('--output=a'); git diff $o", "git log ('--output=a')",
        "$o = @('a'); $o += '-X', 'POST'; gh api $o", "$o = [string[]]('-X','POST'); gh api $o a", "gh api \"a\"-X POST",
        "foreach ($m in 'GET','POST') { gh api -X $m a }", "foreach ($f in 'a','--output=b') { git log $f }",
        "$g = Get-Command git; & $g push", "$c = 'git ' + 'push'; iex $c", "$o = 'a -X POST'.Split(' '); gh api $o",
        "$o = Get-Content o.txt; gh api $o a", "Start-Process gh 'api','a -X POST'", "iex \"cd x`ngit push\"",
        "bash -c \"cd x`ngit push\"", "git diff a, '--output', 'b'", "$o = '--output=a'; git diff @\"\n$o\n\"@",
        # PowerShell hands on -X$m as it is written, and Windows PowerShell leaves an empty argument out.
        "$m = 'GET'; gh api -X$m a", "$e = ''; git -C \"$e\" status push"],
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
        "f=a/b.py; git log -- ${f%.py} ${f##*/} \"${f^^}\" ${#f}", "git log ${BASE@Q}", "o=x--output=a; git diff ${o%%-*}",
        "f=a; ${f('b')} c", "r=a; f=a/b; timeout 5 x ${f#\"$r\"}; git status", "git log ${r:-\"HEAD\"}", "q=; gh api a ${q:-\"-i\"} --method GET", "git log ${q:-\"%h --output=a\"}", "v=V1; git show ${v,,}", "x=1; echo ${x@Q}; git status", "a=(--output=a x); git diff ${a[@]:1}",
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
        "gh api repos/a/b --jq=$q", "gh api repos/a/b -q$q", "gh api $a/$b/pulls",
        # The words that the shell makes of a variable or a list.
        "o='-X GET'; gh api $o repos/a/b", "o='-X GET'; sudo gh api $o a", "o='-X GET'; bash -c \"gh api $o a\"",
        "o='-X GET'; eval gh api $o a", "o='log --oneline'; git $o", "o='--repo a/b'; gh pr $o view 4", "o=; git $o status",
        "m='fix: --output=a'; git log --grep \"$m\"", "q='.a -X .b'; gh api a --jq \"$q\"", "o=-i; p=$o; gh api $o$p a",
        "o=(); o+=(-X GET); gh api \"${o[@]}\" a", "o=(log --output=a); git \"$o\"", "c=(git push); echo \"${c[@]}\"",
        "c=(git log -1); \"${c[@]}\"", "a='log --output=b'; o=($a); git \"$o\"", "a=x; a+=(); git log \"${a[@]}\"",
        "a=(x log); b=(status \"${a[@]}\"); git \"${b[2]}\"",
        "a=1; sudo git log --grep a=--output=b $a", "command -v git gh",
        "git diff ${b:-main}", "gh pr view \"${n:-4}\"", "git diff a{,.old}", "\"C:\\Git\\git.exe\" status",
        "eval echo git push"],
    "ps": [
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
        "foreach ($n in 4, 5) { gh pr view $n --json title,body }"],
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
    expect("refused", [case for case in cases(REFUSED) if S.refusal(case[1], (case[0],)) is None])
    expect("passed", [(*case, reason) for case in cases(PASSED) if (reason := S.refusal(case[1], (case[0],)))])
    expect("either_shell", [text for text in ("`git push`", "& git push", "a=1; git push", "a=1; $g = 'git'; & $g push")
                            if not S.refusal(text, ("sh", "ps"))])
    expect("shell_that_sets", [text for text in ("o='-X GET'; gh api $o a", "$o = '-X','GET'; gh api $o a",
                                                 "for n in 4 5; do gh api $n; done",
                                                 "d=../x; git -C $d status -sb", "o=--no-pager; git $o log", "$r = 'a/b'; gh -R $r pr view 4") if S.refusal(text, ("sh", "ps"))])
    # A variable set the way one shell does it does not stop the line from being read as the other.
    expect("other_shell", [text for text in ("a=1; g`it push", "a=1; & 'git' push", "$a = 1; g\\it push", "$g = 'x'; g=git; $g push",
                                             "for a in 1; do :; done; g`it push", "$a = 1; $a git push", "a=1; git $a push") if not S.refusal(text, ("sh", "ps"))])
    # No text an agent can send may raise an error or never end.
    draw, broken = random.Random(7), []
    parts = ["git", "gh", "push", "status", " ", "\n", "'", '"', "`", "\\", "$", "(", ")", "{", "}", "<", ">", "&", "|",
             ";", "#", "@", "@'", "'@", "$(", "${", "2", "=", "bash -c ", "\r\n", "\0", "\u00e9", "$a", "a=", "for ",
             " in ", "sudo ", "env ", "find ", " -exec ", "^", ",", "$env:", "$a = ", "+=", "a=(", "@(", "[@]}", "[9]}", "{a,",
             "$'", "eval ", "foreach (", "@a", "`n", "\\n", "\2", "\4"]
    for _ in range(20000):
        text = "".join(draw.choice(parts) for _ in range(draw.randint(1, 14)))
        try:
            S.refusal(text, ("sh", "ps"))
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
                 "for f in " + "a.py " * 3000 + "; do git log -1 -- $f; done", "git log " + "{a,b}" * 3000,
                 "a=(" + "x " * 3000 + "); git log ${a[@]}", "a=();" + "a+=(x);" * 3000 + "git log \"${a[@]}\"",
                 chain + "; ".join(f"git log $a{n}" for n in range(1900, 2000)),
                 "".join(f"a{n}=1; a{n}=2; " for n in range(11)) + f"git log {''.join(f'$a{n}' for n in range(11))}; " * 400,
                 "".join(f"a{n}=${{a{n + 1}#x}};" for n in range(2000)) + "git log $a0 ${a1,,}", "git log " + "${" * 3000,
                 "a=x;" + "a=${a:-$a};" * 300 + "git log ${a//x/xx}", "a=" + "x" * 9000 + "; git log ${a##*y} ${a//*x*x*y/}",
                 "$a = " + "'a'," * 3000 + "'a'; git log $a"):
        S.refusal(text, ("sh", "ps"))
        slow.append(round(time.monotonic() - started, 1))
    expect("slow_lines", slow[::-1] if slow[-1] > 8 else [])   # each took under a second when this was written
    expect("nested_too_deep", [] if S.refusal("$(" * 5000 + "git push", ("sh",)) else ["passed"])
    failed = sum(not passed for _, passed in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(self_test))
