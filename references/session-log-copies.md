# Session log copies

Open when keeping copies of the active Claude Code or Codex session log that only grow, at the reconcile step before compaction, or reading a cited log line from a copy.

## Why

The decision record and the checkpoints cite session log lines, and Claude Code deletes a log 30 days after its last write unless `cleanupPeriodDays` is set higher, as [Owner decisions](owner-decisions.md#where-the-messages-are) describes. A copy that only grows keeps every cited line at its number even when the log is gone.

## The rule

- `context.session_log_copies`, `work/codex_sessions` in the manifest templates, names the copies folder inside the context root. Setup creates it. Keep the folder out of version control.
- Whenever the agent reconciles context so it survives compaction, it runs [the script](#the-script) with that folder as `--dest`. Only the active session is copied, from the first run on; older logs are not.
- Once 4 or more hours have passed since the copy was last updated, the script adds the log's new complete lines. Before that, it reports when the copy was last updated and changes nothing. A last line that is not complete yet waits for the next run.
- A copy is never deleted, shortened or rewritten. A log that got shorter, no longer starts with the copy's bytes, or is gone is reported as a problem, its copy is left as it is, and the agent tells the owner.
- A Claude Code session's subagent logs are copied to `<session id>/subagents/` beside the session's copy.

## The script

[`scripts/session-log-copy.py`](../scripts/session-log-copy.py) needs Python 3.12 or newer and only the standard library. It starts no process, only reads the logs, and writes only inside the copies folder.

- `--project-root <context root> --dest <copies folder>` finds the active session. In Claude Code, `CLAUDE_CODE_SESSION_ID` names it; otherwise it is the newest Codex rollout whose working folder is in the project and that does not belong to a subagent. The copies folder must be inside the project root.
- `--log <log>` copies a named log instead, `--hours` changes the wait from 4 hours, and `--claude-root` and `--codex-root` replace the default log folders, which follow `CLAUDE_CONFIG_DIR` and `CODEX_HOME`.
- It exits with status 1 when it reports a problem. `--self-test --work <folder>` runs its checks on sample logs.

`scripts/owner-decisions.py check --copies <copies folder>` reads a cited log from its copy, found by file name, when the log is no longer on disk or its cited line no longer holds the message.
