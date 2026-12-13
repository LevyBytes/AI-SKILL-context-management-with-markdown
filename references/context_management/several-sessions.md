# Several sessions

Open when Claude Code and Codex, or more than one session of either, work in one project at the same time: how the hooks keep them apart, and how the task list takes their calls and hands work between them. [Hooks](hooks.md) lists every event and [Tasks](tasks.md) every call.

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
   - When the owner hands a session's work to another session, the new session starts the task with `handover` naming that message, whatever the holder's status ([tasks](#the-task-list)).

For example:

1. Claude session A starts task T1, and Codex session B starts T2.
2. A edits `docs/a.md`. B's next patch to `docs/a.md` gets a warning naming A and T1.
3. A's Stop asks A to record a step, because A edited after its last record. B's Stop says nothing.
4. Codex compacts B's chat. The SessionStart that follows gives B the block with its own task, T2, and shows T1 as held by Claude session A, active.

## The task list

Calls from Claude Code and Codex can arrive at the same moment. Each change takes the lock file `context/.TASKS.json.lock` and puts the new list in place with an atomic replace.

- The operating system holds the lock and drops it when the call ends, so a call that stopped never leaves the list locked.
- A call that cannot get the lock within 10 seconds is refused as `busy`; send it again.

A session counts as active while its hook state shows an event in the last 2 hours and no session end. Another session can start a task held by an ended or stale session, and the takeover is recorded.

When the owner hands one session's work to another, the new session starts the task with `handover`: the owner's message as `log`, `line` and `words`, checked like an origin. This works whatever the holder's status, so a resumed or still open session never keeps work the owner moved. The step records the old holder and the owner's message, and the old session's next prompt line says the task is no longer its own and names the new holder.

```json
{"action": "start", "id": "5b0ab135d93b", "harness": "claude", "session": "sess_456", "next": "link it from README.md",
 "checkpoint": null, "switch": null, "handover": {"log": "/home/user/.claude/projects/example/session.jsonl",
 "line": 530, "words": "this session takes over the Codex session's work"}}
```
