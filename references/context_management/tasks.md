# Tasks

## What the script keeps

[`tasks.py`](../../scripts/context_management/tasks.py) keeps the project's task list, `context/TASKS.json`, one JSON call at a time. The list is in priority order, and only the script writes it; [the hooks](hooks.md) refuse a direct edit. Each task holds:

- **The approval:**
  - `origin`: the owner's message, as `log`, `line` and `words`, checked against that line of the session log. The words must be an exact excerpt of a message the owner typed, not of a tool result or a hook's text. A task split from another has `{"parent": <id>}` instead.
  - `target`: the concrete thing the work changes.
  - `allowed` and `excluded`: what the approval covers and what it leaves out.
  - `check`: an optional command, as a list of arguments, that shows the work is done; a command that runs Git is refused.
- **The work:** `state`, `claim` (harness, session and start time), `next`, `progress` (dated steps), `pending`, `questions`, `files`, `checkpoint`, `depends_on` and `links`.
- **The outcome:** `blocked` (kind and reason), `evidence` and `dropped`.
- **The record:** `history`, every change with its time and the session that made it.

The states are `queued`, `in progress`, `blocked`, `verified` and `dropped`. A session holds at most one task in progress.

## Calls

Send one JSON object on stdin, or in a file named by `--input`. `--schema` prints every call's fields. Every field is required unless marked optional, unknown fields are refused, and text fields are one line without an em dash. A reply is one JSON object. A refusal has `ok: false` with `error`, `message`, `field` and `fix`, exits with status 1 and changes nothing.

```sh
python context/scripts/tasks.py --project-root . --input call.json
python context/scripts/tasks.py --schema
```

Name the session the way the hook block states it, with `harness` (`claude` or `codex`) and `session`. Before the hooks are installed there is no hook block: leave `session` out of `start`, `step`, `block`, `unblock` and `verify`, and the script reads the id from `CLAUDE_CODE_SESSION_ID` in a Claude Code shell or `CODEX_THREAD_ID` in a Codex shell, refusing the call when that variable is not set.

An origin's `line` must be the line that holds the owner's message itself. A Codex log records each message twice on adjacent lines, and only one of them counts. `python context/scripts/owner-decisions.py find "<first words>"` prints the right log and line for a message's first words; see [Owner decisions](../owner-decisions.md).

| Call | Changes | Refused when |
| --- | --- | --- |
| `add` | A new task, queued. `position` is optional. | The origin's words are not in that log line; the same work is already open |
| `start` | Queued to in progress, claimed. `id: null` takes the first ready task. `handover` is optional. | A dependency is not verified. Another active session holds the task, unless `handover` names the owner's message handing it over. This session already holds a task, unless `switch` gives the reason for pausing that one, which returns it to queued with its fields. |
| `step` | Adds a step and sets `next`; `files`, `pending` and `questions` are replaced unless null | This session does not hold the task |
| `block`, `unblock` | Blocked, with kind `owner`, `blocker` (with a BLOCKERS.md id) or `dependency`, and back | Unblocking kind `owner` without the owner's answer as `origin` |
| `verify` | In progress to verified | The check exits with a nonzero status. Without a check: no evidence file, or one older than the start. |
| `drop` | Any state to dropped | No origin: only the owner withdraws a task |
| `move`, `relink` | The priority, or the links, with a reason | A position outside the list; a link that does not exist |
| `list`, `show`, `check` | Nothing | |
| `archive` | Verified and dropped tasks unchanged for `days` move to `TASKS_archive.json` | |
| `migrate` | The items of an old ready list, into an empty task list | The task list is not empty |

`verify` runs the check outside the lock, hidden and without a shell, with a limit of 10 minutes. It saves the output under `work/tasks/evidence/<id>/` and records the exit code and the output's digest. An agent saying the work is done never verifies a task; only the check, or an evidence file written after the start, does.

```json
{"action": "add", "text": "Add a changelog page", "origin": {"log": "/home/user/.claude/projects/example/session.jsonl",
 "line": 412, "words": "add a changelog page to the docs"}, "target": "docs/CHANGELOG.md and its link in README.md",
 "allowed": ["write the page and link it"], "excluded": ["Git"], "check": null, "depends_on": [], "links": []}
{"action": "start", "id": null, "harness": "codex", "session": "thr_123", "next": "write the page",
 "checkpoint": null, "switch": null}
{"action": "step", "id": "5b0ab135d93b", "harness": "codex", "session": "thr_123", "text": "wrote the changelog page",
 "next": "link it from README.md", "files": ["docs/CHANGELOG.md"], "pending": [], "questions": []}
```

## When to call

- **add**, before starting work that changes files. The origin is the owner's message, and `allowed` and `excluded` come from the owner's words. A request that the task in progress already covers is a step of that task, not a new task.
- **start**, when the work begins.
- **step**, at least once in every turn that changed files, which the Stop hook enforces, and whenever the next action, a pending item or an open question changes.
- **block**, when the work cannot go on without the owner, a blocker or another task. A question for the owner can instead stay in `questions` while the task stays in progress.
- **verify**, when the check passes or the evidence is saved.

## Several sessions

Calls from Claude Code and Codex can arrive at the same moment. Each change takes the lock file `context/.TASKS.json.lock` and puts the new list in place with an atomic replace.

- A lock older than 30 seconds is treated as abandoned.
- A call that cannot get the lock within 10 seconds is refused as `busy`; send it again.

A session counts as active while its hook state shows an event in the last 2 hours and no session end. Another session can start a task held by an ended or stale session, and the takeover is recorded.

When the owner hands one session's work to another, the new session starts the task with `handover`: the owner's message as `log`, `line` and `words`, checked like an origin. This works whatever the holder's status, so a resumed or still open session never keeps work the owner moved. The step records the old holder and the owner's message, and the old session's next prompt line says the task is no longer its own and names the new holder.

```json
{"action": "start", "id": "5b0ab135d93b", "harness": "claude", "session": "sess_456", "next": "link it from README.md",
 "checkpoint": null, "switch": null, "handover": {"log": "/home/user/.claude/projects/example/session.jsonl",
 "line": 530, "words": "this session takes over the Codex session's work"}}
```

`python context/scripts/tasks.py --self-test --work <empty folder>` runs every call, twenty-four adds at the same time and a migration. `check_hooks.py` checks the task list the same way the `check` call does.
