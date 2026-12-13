# Owner decisions

Open when searching, writing, converting or checking the owner's decision record, or citing the session log lines its rules come from.

## The record

The decision record, `context/OWNER_DECISIONS.md` by default and declared as `context.documents.decisions`, holds the owner's rules: the decisions and corrections whose point holds beyond the message they came in. It is not a transcript of the owner's messages. [The decision template](../assets/decisions.md.template) starts a new record with a short statement of this standard and no rules.

- Write each rule as a short, plain statement that a later session can follow without reading the conversation. State the point of the message, not its wording: no typos, no venting, no task detail. Labels, names and prose that the owner gave or approved stay word for word.
- Leave out questions and information, requests to check, review or report, one-time task instructions and one-time exceptions; the session logs keep them. A task's approvals go in that task's checkpoint.
- When the owner says a rule again, keep its one entry and its origin. When the owner changes a rule, rewrite the entry to the current rule and move its origin to that message.
- The wording of a rule is the agent's, so show every new or changed entry in the report of the turn that made it.
- Group the rules under subject headings.

For example, "pls stop putting em dashes in the docs, i keep removing them!!" is recorded as: Documents use no em dashes.

## Rule metadata

Under each rule sits its metadata block, which the script's `add` command writes with the rule, or its `metadata` command prints for a rule placed by hand: an ID that never changes, `strength: SHOULD` only for a rule that is not MUST, its type (permission, prohibition or duty), its tags, the date it last changed, the one message it came from and the lint that checks it. [Rule metadata](rule-metadata.md) explains each field and why it exists.

## Search recorded rules

Run `owner-decisions.py rules` on the decision record named in `context.documents.decisions`. The examples run from the project's folder, with the copy of the script that setup puts in `context/scripts/`.

```text
python context/scripts/owner-decisions.py rules --record context/OWNER_DECISIONS.md --query "line endings"
python context/scripts/owner-decisions.py rules --record context/OWNER_DECISIONS.md --tag design
```

`--query` matches a phrase in the rule's wording, ignoring letter case and extra spaces. `--tag` picks rules tagged `design`, `implementation` or `runtime`. Give either filter or both; with both, a rule must match both.

The command reads the named record and prints the matches in the record's order. Each result links to its rule in the record and, when it has one, to the owner's message it cites. A wording search also finds rules that still have old source lines. A tag search reports how many rules it skipped because they had no tags.

The exit status is 0 when something matches, 1 when nothing does and 2 when the input is invalid or cannot be read.

## Where the messages are

Claude Code keeps one log per session at `~/.claude/projects/<folder>/<session id>.jsonl`, or under `CLAUDE_CONFIG_DIR` when that is set. The folder's name is the path the session started in, with every character that is not a letter or digit replaced by `-`, so `D:\work\My_App` becomes `D--work-My-App`. Logs under a session's `subagents` folder hold no owner messages.

- Owner messages are the `"type":"user"` records that are not `isMeta`, not a tool result (`toolUseResult`) and not a summary (`isCompactSummary`), and whose `origin.kind`, when present, is `human`.
- A message sent while the agent works is an `attachment` record whose `attachment.type` is `queued_command`, and `queue-operation` records repeat it; cite the earliest of those lines.
- Task notifications, whose text starts with `<task-notification>`, interruption notices (`[Request interrupted by user`) and local command output are not owner messages. Parts the IDE adds, such as `<ide_opened_file>`, are not part of the typed text.

Codex keeps one log per session at `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`, or under `CODEX_HOME`. The `session_meta` record gives the session's working folder (`cwd`), and a `source` that names a subagent marks a session that holds no owner messages.

- Older logs record each owner message as an `event_msg` record whose `payload.type` is `user_message`.
- Newer logs have no such records. Each owner message is a `response_item` record whose payload is a `message` with role `user`, whose `internal_chat_message_metadata_passthrough.content_item_kinds` are all `user.*` kinds, and whose `metadata` does not mark it `inherited_user_message`. Items such as `agents_md.instructions` and `environments.environment_context` are not owner messages.
- When the IDE adds `# Files mentioned by the user:` or `# Context from my IDE setup:` in front, the typed text follows the `## My request:` or `## My request for Codex:` line. An answer in a question dialog is the `answer` inside `<send_user_message_question_reply>`.

Lines count from 1. Times in the logs are UTC; date each source in the machine's time zone, which also tells you when daylight saving time applied. The logs store `"` as `\"`, `\` as `\\` and a line break as `\n`, so search for a run of the key's words that leaves those characters out; every key ends before its first line break.

Claude Code deletes session logs 30 days after their last write, unless `cleanupPeriodDays` in `~/.claude/settings.json` is set higher. Check it and tell the owner when it is not set; changing it is the owner's decision. [Session log copies](session-log-copies.md) keep each session's lines from their first run on, whatever the setting does.

## The script

[`scripts/owner-decisions.py`](../scripts/owner-decisions.py) needs Python 3.12 or newer and only the standard library. It reads logs, records and settings, and writes only the `--out` file you name and the decision record that `add` names. It applies the rules above, and reduces a slash command, pasted text and a dialog answer to what the owner typed.

- `metadata --session <session id> --line <n> --rule <wording> --type <permission|prohibition|duty> --tags <tags> [--lint <name>] [--should] [--id <id>] [--edited YYYY-MM-DD] [--out <file>]` prints the metadata block to place under the rule. Every new rule has a type. It finds the session's log, refuses a line that holds no owner message, takes `words` from the message, dates `edited` today unless it is given, and computes the ID unless `--id` keeps an existing one, as when a changed rule's origin moves. The session ID is a Claude Code log's file name without `.jsonl`, or the end of a Codex rollout file name.
- `add --record <decision record> --subject <heading text>` with the same rule options as `metadata` writes the rule and its metadata block at the end of that subject's section, or under a new `## <subject>` at the end of the record when no heading matches. It refuses a rule the record already holds, an ID already used, a rule of more than one line or with an em dash, and a line with no owner message, and writes the record only when it still parses with no new problem. Change an existing rule with `metadata --id` and an edit instead.
- `index --out <file> [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--cwd <folder>]` lists every owner message in every Claude Code project folder and Codex session, with its log, line, local date and time, first words and a source line ready to use. `--cwd` keeps the messages sent in that folder and the Claude Code sessions started there, even after the working folder moved. Messages with no text, such as a lone image, are listed separately.
- `find <key>... [--keys-file <file>] [--contains] [--ignore-case]` lists the messages that start with each key, or contain it, and reports the keys it did not find.
- `check --record <file> [--record <file>]... [--not-carried-over <file>] [--index <file>] [--draft] [--copies <folder>]` checks that every rule has a valid metadata block with a type, reported as `rule_type` when the type is missing; that no two rules share an ID in one record or across the records named; that each origin's line holds an owner message starting with its words, dated no later than `edited`; that the record holds no quotations or old source lines; and that every indexed message is in exactly one place, either a rule's origin or the list of messages not carried over. An indexed message is matched by its log, line and text, so a rule whose message is read from a copy covers the index row saved before the log was rewritten, and not the other message now at that line. `--draft` allows review notes. `--copies` reads a log from the session log copies folder when the log is no longer on disk, or when it was rewritten after the rule cited it so that the cited line no longer holds the message but a copy does. It tries the copy of the same name, then the copies started after a Codex history format change, `<log name without .jsonl>.format-<n>.jsonl`, and accepts whichever holds the message. A numbered copy counts only when it opens the same Codex session as the copy of the log's own name or the live log, by session id and opening time, so another session's log given that name never stands in. It prints each problem and the counts.
- `retention` reports `cleanupPeriodDays` and the oldest Claude Code log still on disk.
- `--claude-root` and `--codex-root` replace the default log folders. `--self-test --work <folder>` checks sample logs and sample decision records.

Never point the script, or any search, at a folder that holds keys, passphrases or credentials; leave such a folder out in the search command itself.

The validator's `decision_record` check fails a declared record that holds quotations, review notes, old source lines, a repeated ID, or a rule without a valid metadata block. It does not read the logs; `check` does.

## Bringing an older record up to the standard

A record that still holds quoted messages, or source lines in place of metadata blocks, is converted as one task, and the owner reviews it before anything is replaced. Work step by step in the session, ask questions as numbered items in the chat, and get the owner's approval of the exact change before touching anything outside the project's own context files.

1. Find the record and whatever describes it. If there is no record, propose creating `context/OWNER_DECISIONS.md` and its router line, and wait.
2. Back up the current record into a new task folder, where it stays so older citations still resolve.
3. Index the sources with the script: every message the record quotes or refers to, found with `find --contains`, and every message after its newest entry, from `index --since`. Save the index in the task folder and list the quotes that were not found.
4. Draft two files in the task folder. `OWNER_DECISIONS.draft.md` is the record written to this standard, with `Review note:` items where a rule rests on the agent's reading. Each rule's metadata comes from `metadata`, with its origin at the newest message that set the rule's current wording. `not-carried-over.md` lists every other indexed message, each as a source line, a colon, a space and its reason: question, information, one-time task, one-time exception, repeats a rule, or replaced by a later rule, with that rule named. A source line gives the message's local date, a link to the log with its line number, and the message's first words in a code span, such as ``- 2026-11-24: [0f3c9a1e-5b7d.jsonl, line 812](file:///C:/Users/<user>/.claude/projects/<folder>/0f3c9a1e-5b7d.jsonl#L812), `pls stop putting em dashes`: repeats a rule: Documents use no em dashes.`` Every indexed message is in exactly one of the two files.
5. Run `check --draft` on both files with the index, and report the counts.
6. Stop for the owner's review, one subject at a time. Do not replace the record before the owner approves.
7. Replace the record with the approved draft, without its review notes. The old record stays in the task folder.
8. Show the old and new lines of everything that describes the record, and change them once the owner approves: the router line that [the router template](../assets/context-router.md.template) gives, and anything else, memory notes included, that calls the record the owner's exact wording or verbatim quotes.
9. Report what changed; the counts of rules, of messages not carried over and of quotes not found; each check and its result; and what is left to decide.

## Related studies

These studies informed this feature's development:

- Junyu Guo, Yuchen Fang, Shangding Gu, Costas Spanos, James Demmel, and Javad Lavaei. 2026. When Context Changes: Understanding Update Failures in LLMs. *arXiv preprint* arXiv:2609.38866. [https://arxiv.org/abs/2609.38866](https://arxiv.org/abs/2609.38866). With an old value mentioned again near the question, models returned it 75.5% to 94.5% of the time, while a snapshot of the resolved state was answered correctly 40 of 40 times. Constructed dialogues and logs. This is why a changed rule is rewritten in place with its newest origin, so one current rule is in view.
- Xiaonan Xu and Wenjing Wu. 2026. Stale Instruction Files Override the Code in Coding Agents: A One-Sentence Fix. *arXiv preprint* arXiv:2610.30571. [https://arxiv.org/abs/2610.30571](https://arxiv.org/abs/2610.30571). 90.1% of choices followed a stale instruction file over the code. Synthetic projects in Claude Code and Codex CLI. This is why a rule lives in one record and nowhere else.
- Arshan Dabirsiaghi. 2026. Compaction Laundering: Provenance Destruction in Context-Compacting Coding Agents. *arXiv preprint* arXiv:2610.29869. [https://arxiv.org/abs/2610.29869](https://arxiv.org/abs/2610.29869). Harnesses that flatten roles into text turned a forged "[User]: approved" in fetched text into the user's approval 87% to 100% of the time; a code check against the real user turns caught 77%, while a prompt rule left at least 60%. Small samples for execution, and Claude Code was not tested. This is why each rule's origin is checked against the owner's message in the log.
- Yujun Zhou, Kehan Guo, Haomin Zhuang, Xiangqi Wang, Yue Huang, Zhenwen Liang, Pin-Yu Chen, Tian Gao, Nuno Moniz, Nitesh V. Chawla, and Xiangliang Zhang. 2026. TellOnce: Correcting Coding Agents Once, Improving Their Future Actions. *arXiv preprint* arXiv:2606.13174. [https://arxiv.org/abs/2606.13174](https://arxiv.org/abs/2606.13174). Keeping only corrections meant to persist, grounded in the user's words and retired only when the user retracts them, gave the lowest violation rate in all six settings. Simulated users. This is why a rule states the point of the owner's message and holds until the owner changes it.
- Ting Yan. 2026. Do User-Authored Permission Policies Improve Protection Against AI Agent Overreach? *arXiv preprint* arXiv:2608.27443. [https://arxiv.org/abs/2608.27443](https://arxiv.org/abs/2608.27443). Standing rules that people wrote blocked 39.6% of overreach against 59.6% with approval of each action; they chose "ask" for 114 of 140 rules and then approved 133 of 148 overreaching actions. Preregistered, 113 people without software backgrounds, one simulated day. This is why a rule settles a decision in advance.
- Larissa Salerno, Haoyu Gao, Gregory Gay, Alexander Serebrenik, and Philipp Leitner. 2026. Let the Agent Do It? How Software Practitioners Understand and Make Permission Decisions in Agentic AI Assistants. *arXiv preprint* arXiv:2610.06047. [https://arxiv.org/abs/2610.06047](https://arxiv.org/abs/2610.06047). 33.6% of practitioners said they had become less careful with permission prompts over time, and 20.6% approved by default. Eighteen interviews and 107 survey responses. This is the same reason: a decision left to the moment of action is often waved through.
- Yusheng Zheng, Wenhui Zhang, and Yu Mao. 2026. LLM Agent Capabilities Should Follow Task Intent and Context Source. *arXiv preprint* arXiv:2609.14631. [https://arxiv.org/abs/2609.14631](https://arxiv.org/abs/2609.14631). Authority built only from its own source, where text the agent reads can never widen what the user granted, accepted none of 3,746 replayed unsafe events while allowing all 3,813 benign ones; merging the sources into one context falsely accepted 94%. A replayed, preliminary evaluation. This is why only the owner's own messages make rules.
- Yiwei Zha, Qingyu Meng, Herbert Bos, and Min Chen. 2026. Do Agents Still Follow the Rules? Benchmarking Rule Compliance under Agent Context Compaction. *arXiv preprint* arXiv:2611.03223. [https://arxiv.org/abs/2611.03223](https://arxiv.org/abs/2611.03223). A rule held in a document was broken 0% of the time where one given in chat was broken 25.0%, even with the full history. Seventeen cases, four models. This is why the record, not the conversation, is what the hooks send.
- Shiyang Chen. 2026. Governance Decay: How Context Compaction Silently Erases Safety Constraints in Long-Horizon LLM Agents. *arXiv preprint* arXiv:2606.22528. [https://arxiv.org/abs/2606.22528](https://arxiv.org/abs/2606.22528). Soft organizational policies decayed 50 points after compaction against 6 for hard safety norms, and rules sent again after every compaction brought violations to 0%. Simulated tools. This is why the owner's rules are sent again after every compaction.
