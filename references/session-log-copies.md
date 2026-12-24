# Session log copies

Open when keeping copies of the active Claude Code or Codex session log that only grow, at the reconcile step before compaction, or reading a cited log line from a copy.

## Why

The decision record and the checkpoints cite session log lines, and Claude Code deletes a log 30 days after its last write unless `cleanupPeriodDays` is set higher, as [Owner decisions](owner-decisions.md#where-the-messages-are) describes. A copy that only grows keeps every cited line at its number even when the log is gone.

## The rule

- `context.session_log_copies`, `work/codex_sessions` in the manifest templates, names the copies folder inside the context root. Setup creates it. Keep the folder out of version control.
- Whenever the agent reconciles context so it survives compaction, it runs [the script](#the-script) with that folder as `--dest`. Only the active session is copied, from the first run on; older logs are not.
- Once 4 or more hours have passed since the copy was last updated, the script adds the log's new complete lines. Before that, it reports when the copy was last updated and changes nothing. A last line that is not complete yet waits for the next run.
- A copy is never deleted, shortened or rewritten. A log that is gone, or that got shorter or no longer starts with the copy's bytes for any reason other than a history format change, is reported as a problem, its copy is left as it is, and the agent tells the owner.
- Codex can rewrite a session's log in another history format, such as `legacy` to `paginated`. The script treats a changed log as that only when the log's first record and the copy's are the `session_meta` of the same session, with the same `id` and opening `timestamp` and a different `history_mode`. It then keeps the copy as it is, starts a new copy named `<log name without .jsonl>.format-2.jsonl` from the log's first line, and reports it as the active copy. Later runs append to the newest copy on the same 4-hour schedule. A new copy gets its name only once it is complete, so a run that was interrupted is simply run again. One run at a time works in a copies folder: a run holds `.session-log-copy.lock` there, a lock the operating system drops when the run ends, so a run that stopped never leaves it held. A second run waits up to 10 seconds, then changes nothing and says so. A new copy never takes the name of a file already there.
- After a format change, lines cited earlier keep their numbers in the earlier copy, and the new copy's lines are numbered as in the rewritten log.
- A Claude Code session's subagent logs are copied to `<session id>/subagents/` beside the session's copy.

## The script

[`scripts/session-log-copy.py`](../scripts/session-log-copy.py) needs Python 3.12 or newer and only the standard library. It starts no process, only reads the logs, and writes only inside the copies folder.

- `--project-root <context root> --dest <copies folder>` finds the active session. In Claude Code, `CLAUDE_CODE_SESSION_ID` names it; otherwise it is the newest Codex rollout whose working folder is in the project and that does not belong to a subagent. The copies folder must be inside the project root.
- `--log <log>` copies a named log instead, `--hours` changes the wait from 4 hours, and `--claude-root` and `--codex-root` replace the default log folders, which follow `CLAUDE_CONFIG_DIR` and `CODEX_HOME`.
- It exits with status 1 when it reports a problem. `scripts/tests/test_session_log_copy.py` runs its checks on sample logs.

`scripts/owner-decisions.py check --copies <copies folder>` reads a cited log from its copies when the log is no longer on disk or its cited line no longer holds the message. It tries the copy of the same name, then each copy started after a format change, and accepts whichever holds the message.

## Related studies

These studies informed this feature's development:

- Arshan Dabirsiaghi. 2026. Compaction Laundering: Provenance Destruction in Context-Compacting Coding Agents. *arXiv preprint* arXiv:2610.29869. [https://arxiv.org/abs/2610.29869](https://arxiv.org/abs/2610.29869). A code check of claims attributed to the user against the real user turns caught 77% of forged approvals, while a prompt rule left at least 60%. Small samples for execution. This is why a log line a record cites is kept in a copy, so its origin can still be checked after the live log changes.
