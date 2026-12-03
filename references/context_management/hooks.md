# Hooks

## What runs

[`context_hooks.py`](../../scripts/context_management/context_hooks.py) answers every hook event in Claude Code and Codex from the project's records. Two files in the project run it, each naming its harness:

| Harness | File | Command form |
| --- | --- | --- |
| Claude Code | `.claude/settings.local.json` | Exec form: `command` is the interpreter, and `args` holds the script, `--harness claude` and `--project-root`. No shell starts. |
| Codex | `.codex/hooks.json` | One command line with no spaces or quotes, in both `command` and `commandWindows`, ending `--harness codex --project-root <root>` |

Both files are written by [`check_hooks.py`](../../scripts/context_management/check_hooks.py) `--install`, never by hand, from the same expected hooks that `--print-expected` prints and the check compares with, so the installed hooks and the check come from one source.

The script reads `context/OWNER_DECISIONS.md`, `context/UNIVERSAL.md`, the topic documents `UNIVERSAL.md` routes to under `## Topics`, and `context/TASKS.json`. It follows the topic routes depth first, in route order, so the rules keep their order in the documents; a topic document that no route reaches is not read. It writes only under `work/hooks/`, starts no other process, uses no network and runs no Git. The text it sends is copied from the records' fields and starts with `[context hooks]`. No model writes it.

## Running both harnesses at once

Claude Code and Codex can work on different tasks in the same project at the same time. These rules keep them apart:

1. **No shared process.** Each event starts its own process, which reads the files, answers and exits. Nothing stays in memory between events, so there is no server and nothing to collide in.
2. **Identity.** A run knows its harness from `--harness` in its hook file, and its session from `session_id` in the event's input. Everything about a session is kept in `work/hooks/state/<harness>_<session id>.json`.
3. **One writer per file.**
   - Only a session's own hook runs write its state file, under the lock `<file>.lock`.
   - Several hooks of one session can run at once: Codex starts all of an event's handlers together, and Claude Code runs PostToolUse for edits made in parallel. The lock keeps every write.
4. **Records are only read.**
   - Hooks never write a record.
   - Only [`tasks.py`](tasks.md) writes `TASKS.json`, under `context/.TASKS.json.lock`, by atomic replace. A reader sees the old list or the new one, never half of one. On Windows, a replace waits while a reader has the file open.
5. **One task per session.**
   - `tasks.py start` gives a task to one session and refuses a task that another active session holds.
   - Each session's block and prompt line show its own task. Other sessions' tasks appear as held by that harness and session.
6. **Stop is per session.** It compares this session's last edit, from its own state file, with this session's last TASKS record, found in the tasks' histories. Another session's edits never block this one.
7. **Same file.** PreToolUse warns before an edit to a file that another active session changed, or that it lists in its task. The warning names that session and its task. It does not block the edit.
8. **Records that change during a session.** The next prompt line announces:
   - owner and universal rules that were added, changed or withdrawn since this session last received them;
   - a task that is no longer this session's, and who holds it now.
9. **Active, ended or stale.**
   - A session is active while its state shows an event in the last 2 hours and no SessionEnd.
   - Another session can start a task held by an ended or stale session; the takeover is recorded as a step.
   - A chat in the Codex VS Code extension stays in its chat list after you leave it, so its session may never send SessionEnd. It turns stale 2 hours after its last event.
   - When the owner hands a session's work to another session, the new session starts the task with `handover` naming that message, whatever the holder's status ([tasks](tasks.md#several-sessions)).

For example:

1. Claude session A starts task T1, and Codex session B starts T2.
2. A edits `docs/a.md`. B's next patch to `docs/a.md` gets a warning naming A and T1.
3. A's Stop asks A to record a step, because A edited after its last record. B's Stop says nothing.
4. Codex compacts B's chat. The SessionStart that follows gives B the block with its own task, T2, and shows T1 as held by Claude session A, active.

## Events

| Event | The script records | It sends |
| --- | --- | --- |
| SessionStart, `--part state` | The session's start and source; a compaction when the source is `compact` | The owner's rules in force. This session's task: origin, target, allowed, excluded, check, last five steps, next, pending, questions, files, checkpoint. Other sessions' tasks, the next ready task, counts by state, and this session's harness and session id for `tasks.py` calls. |
| SessionStart, `--part rules` | The universal rules this session received | The universal rules tagged runtime, in document order, as many as fit in one block |
| SessionStart, `--part rules2` | The same, so a session that got both blocks is not told about rules it already has | Nothing while every rule fits in the first block; otherwise the rest, as many as fit, then a line counting any rules left out and naming the documents that hold them |
| UserPromptSubmit | The start of the turn, unless the prompt starts with `[context hooks]`, which is a Codex Stop continuation | One line: this session's task, its next action, allowed and excluded, or the first ready task. Then any notices from rule 8 above. |
| PreToolUse: Edit, Write, MultiEdit and NotebookEdit; Codex apply_patch | Nothing | A refusal for an edit of `TASKS.json` or `TASKS_archive.json`, or the warning from rule 7 |
| PreToolUse: Bash and PowerShell; Codex Bash, which covers its shell and `exec_command` | Nothing | A refusal for a command that holds a heredoc: `<<` or `<<-` before its delimiter word, quoted or not. A `<<<` here-string and a shift such as `1<<2` are not heredocs. |
| PostToolUse: Edit, Write, MultiEdit and NotebookEdit; Codex apply_patch | The paths edited, except under `work/` and `research/`, and the time | Nothing |
| Stop | A block or a miss | Once, a block whose reason names the task and the `tasks.py` call. It blocks when this session edited files after its last TASKS record. When `stop_hook_active` is true, it lets the turn end and records the miss. |
| PreCompact, PostCompact | The compaction. Claude Code's summary is saved to `work/hooks/compactions/` for review. | Nothing |
| SessionEnd | The session's end, so another session can take over its tasks | Nothing |

Heredocs are refused because the shell can change the text they carry: Git Bash, for one, can turn a double backslash into a single one even inside a quoted heredoc, and the script still runs, wrong. The refusal tells the agent to write the script or text to a file with its edit tool, the Write tool in Claude Code and apply_patch in Codex, and run it by its path.

PreToolUse reads a shell command only to refuse a heredoc. PostToolUse does not record the paths a shell command changes, because they cannot be read reliably. Edits made through a shell reach Stop only through a later write with an edit tool, and a task's check covers the result.

## Sizes and failures

- **Sizes.** Each block stays under 9,000 characters, about 2,250 tokens; Codex's hook file allows 3,000 tokens per handler. Owner rules are never cut. Task steps are cut, oldest first, when a block would pass the limit. Universal rules that do not fit in one block go on in the second rules block, which keeps 200 characters for its count of any rules that fit in neither. The prompt line is at most 600 characters, plus notices.
- **Failures.** A failure never stops the session.
  - A SessionStart that cannot read the records says so and names the files to open.
  - A PreToolUse error exits with status 1, which blocks the edit or command in Claude Code (`onFailure: block`). Codex lets it run, as its documentation states.
  - Every run is logged to `work/hooks/runs.log` with its result and how long it took.

## Install and check

```sh
python context/scripts/check_hooks.py --project-root . --install claude
python context/scripts/check_hooks.py --project-root . --install codex
python context/scripts/check_hooks.py --project-root . --report work/<task folder>/hooks-check.txt
```

Run these with the project's Python: the expected files name the interpreter that runs the check, so the hooks run with it too. A hook file changes what every session runs, so installing one needs the owner's approval. `--install` prints its plan, and `--apply` writes the file itself, UTF-8 without a byte order mark and with LF; saving `--print-expected` output through a shell can break it, since Windows PowerShell 5.1's `>` writes UTF-16, which the check cannot read. In `.claude/settings.local.json` it replaces only the `hooks` object and keeps the other settings. It refuses hooks that differ from the expected ones unless `--replace` is given, and rewrites a file that holds the expected hooks with a byte order mark, UTF-16 or carriage returns. `--report` saves the check's output to a new file, after the command line, the interpreter and the exit status, as evidence that needs no shell redirection. Then:

- **Claude Code:** accept the folder's workspace trust.
- **Codex:** trust each hook in every Codex client you use, and again after any change to the file, because Codex records trust against each hook's hash. In the VS Code extension, open Settings > Hooks, or Review hooks beside the composer, and allow the project's hooks. In the CLI, open `/hooks`. Codex keys the trust by the hook file's path as the client spells it. On Windows the VS Code extension spells the drive letter in lower case (`c:\`) and a terminal usually in upper case (`C:\`), so trust given in one client does not carry over to the other.

The check compares both files with the expected ones, field by field. It also finds hooks that would run twice or be switched off, confirms that Codex trusts the project, counts the trusted handlers under each client's spelling of the path, reports a compaction prompt setting ([why](codex-compaction-prompt.md)), and checks `TASKS.json`.

Its live part reads `runs.log` for each harness, from the time its hook file last changed:

- It **fails** when no event has fired at all, which usually means the trust is missing.
- It **warns** while SessionStart, UserPromptSubmit or Stop has not fired yet.
- It **names each Codex session's client** and its hook runs, such as `codex_vscode` for the VS Code extension or `codex-tui` for the terminal, read from the first line of the session's rollout file in the Codex sessions folder. It warns when a client's newest session in the project made no run, because that client loaded no hook. An older session from before the hooks were trusted in that client stays listed without a warning. A run in one client is never proof for another.

Claude Code's workspace trust cannot be read from a file, and a Codex trust entry may hold a hook's old hash, so these runs are what confirm that each harness loads the hooks.

`python context/scripts/context_hooks.py --self-test --work <empty folder>` runs two sessions side by side and thirty runs of one session at the same time. `python context/scripts/check_hooks.py --self-test --work <empty folder>` installs both hook files in a sample project, with the refusals and the repairs.
