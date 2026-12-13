# Universal rules

## What the script keeps

Universal rules apply to all work in every project; without them, each project's routers would have to carry these rules themselves. [`universal.py`](../../scripts/context_management/universal.py) writes them to `UNIVERSAL.md` and its topic documents, one JSON call at a time, so their names, metadata, order and breakouts never depend on a model's judgment. It needs Python 3.12 or newer, only the standard library, and [`owner-decisions.py`](../owner-decisions.md), which it loads from the skill's `scripts` folder one level up. Setup creates `UNIVERSAL.md`, writes the skill's default universal rules into it from [`universal-defaults.md`](../../assets/universal-defaults.md), and routes it under each router's Context Documents, after `DEFINITIONS.md`, with the full command. The examples run from the project's folder, with the copies of the scripts that setup puts in `context/scripts/`.

- The main document is `UNIVERSAL.md` in the context folder of the project given as `--project-root`, `context` unless `--docs` names another.
- The documents name no project: no project name in a file name, no `project` or `path` in the frontmatter, no `path` in the entries, and no `## Projects` section. A call names no path either.
- File names use underscores only: `UNIVERSAL_<topic>.md`, `UNIVERSAL_<topic>_<subtopic>.md` and deeper. Each topic and subtopic is one lowercase word.

Its calls, replies, entries of one line, breakouts and hand edits work as [`features.py`](features.md)'s do; this manual gives what differs for universal rules. It lists nothing and checks nothing beyond the call it receives and the hand edits it records first.

## Calls

Send one JSON object on stdin, or in a file named by `--input`. `--schema` prints every call's fields. Every field is required, unknown fields are refused, and text fields are one line without an em dash. The reply and a refusal take the form [the features manual](features.md#calls) gives.

```sh
python context/scripts/universal.py --project-root . --input call.json
python context/scripts/universal.py --schema
```

- `create` takes no other field and writes `UNIVERSAL.md`, once.
- `add` records one rule from the owner or from a skill's defaults file, with the fields below.
- `update` takes `id` and `set`, which holds one or more of `strength`, `type`, `tags`, `subtopic`, `lint` and `text`, and `source` together with `date`. Read the document first to get the rule's id. The other fields stay as recorded, and a new `subtopic` moves the rule to the deepest document of its topics. When the owner changes a rule, give the new wording as `text` and the message that changed it as `source`, with that message's `date`. The id stays, so whatever cites the rule keeps finding it.
- `adopt` records a line added by hand under `## Entries`, as [the features manual](features.md#calls) describes: the line's `text` and every other field `add` takes except `date` and `source`.
- `frontmatter` sets a document's description, named by `topic` and `subtopic`, or `topic: null` for `UNIVERSAL.md`, and rewrites the route to it with the same sentence.

```json
{"action": "add", "strength": "SHOULD", "type": "duty", "tags": ["implementation"], "date": "2026-11-28",
 "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 812,
 "words": "keep each paragraph on one line"}, "topic": "writing", "subtopic": ["markdown"], "lint": "none",
 "text": "Keep each Markdown paragraph on one line, so a diff shows the paragraph that changed."}
```

## Entries

Each rule is one line under `## Entries`, in the form [the features manual](features.md#entries) gives. The call above writes this entry.

```markdown
- <!-- {"hash": null, "id": null, "strength": "SHOULD", "type": "duty", "tags": ["implementation"], "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 812, "words": "keep each paragraph on one line"}, "topic": "writing", "subtopic": ["markdown"], "lint": "none"} --> Keep each Markdown paragraph on one line, so a diff shows the paragraph that changed.
```

- `id`: the first 12 hexadecimal characters of a SHA-256 over the source and the first wording. It is set when the rule is added and never computed again, so it stays through updates and breakouts, as [rule metadata](../rule-metadata.md#id) explains. Adding the same rule twice is refused.
- `strength`: written only on a rule that is not MUST, as `"strength": "SHOULD"`; a rule without it is MUST. A call always gives `MUST` or `SHOULD`, with the meanings [rule metadata](../rule-metadata.md#strength) gives.
- `type`: `permission`, `prohibition` or `duty`, what the rule does to an action, as [rule metadata](../rule-metadata.md#type) defines. Every add gives one, and a rule that holds norms of more than one type is split into one rule per type. A rule recorded before types existed may lack one until `update` sets it; the lint reports it.
- `tags`: one or more of `design`, `implementation` and `runtime`, each once and in that order, the stages of the life cycle the rule governs, as [rule metadata](../rule-metadata.md#tags) describes.
- `date`: the local date of the source message, which the script checks against the log; for a skill default, the day it is written; for a manual edit, the day the script found it.
- `source`: where the rule came from, in one of three forms; a call gives one of the first two. When the rule changes, its source moves to whatever changed it.
  - The owner's message: `log`, `line` and `words`, which are the session log's absolute path, the line the message starts on, and its first six words exactly as typed, or all of a shorter first line. Find the line and words with [`owner-decisions.py find`](../owner-decisions.md).
  - A skill default: `path`, `line` and `words`, which are the defaults file's absolute path, the line the default is written on, and that line's first six words exactly as written, or all of a shorter line. The script checks them against the file. A recorded one still holds after an update of the skill moves its default, when its words open exactly one line of the file.
  - A manual edit: `{"manual edit": {"time stamp": "research to discover"}}`, which only the script writes, when the next call finds a rule edited by hand or an `adopt` call records a line added by hand, as [the features manual](features-hand-edits.md#by-hand) describes. When the edit happened is left to research: a session log that holds an agent's edit of that document shows the agent made it.
- `topic` and `subtopic`: the levels the rule breaks out by, each chosen by meaning. `topic` is one word, and every rule has one. `subtopic` is a list of words, one per level: `[]` while no other rule has the same topic; once two or more share a topic, each names a subtopic. An add that would leave one of them without a subtopic is refused with `subtopic_required`: give the earlier rule its subtopic with `update`, then send the add again.
- `lint`: the `custom_lint_<subject>` lint that checks the rule, or `none` when no program can check it, as [rule metadata](../rule-metadata.md#lint) describes.

Rules are added at the end in the order they arrive. The topic `safety` holds the rules that protect the host machine and its environment, and they outrank every other rule, as the first default rule says. Project setup writes them first, and [the hooks](hooks.md) send them first at session start and again with every prompt.

## Breakouts

No document reaches 100 lines or passes 48,000 characters: the script moves rules into topic and subtopic documents, and refuses with `document_full` or `path_limit`, as [the features manual](features.md#breakouts) describes. A new route says `Open before any <topic> <subtopic> work.`

## Lint

Hand edits follow [the features manual's rules](features-hand-edits.md#by-hand), without the `project` and `path` fields, and this lint checks them. Each document's count is `rules`, and a rule changed by hand keeps its id.

[`custom_lint_universal.py`](../../scripts/context_management/custom_lint_universal.py) checks every Markdown file in the docs folder whose frontmatter says `Document Type: "universal"`, whatever the file is called, and leaves files of other types to their own lints. It reads the documents with the script's own parser and checks.

- It reports `name` findings (a project name in a file name among them), `lines`, `path_limit`, `text`, `frontmatter` (a `path` field among them), `entry`, `placement`, `subtopic` for a shared topic without a subtopic, `type` for a rule without a type, `duplicate_id`, `route` (a `## Projects` section among them) and `route_trigger` findings.
- It also reports the `edited`, `count` and `unrecorded` findings that [the features manual](features-hand-edits.md#lint) describes.
- Each finding is one `FAILED` line, followed by a `SUMMARY`, and the lint exits with status 1 when it finds anything.

`--verify-sources` also checks every source against what it cites, the session log or the defaults file, and reports a `source` finding for each one that does not match. When a log was rewritten after a rule cited it, so the cited line no longer holds what the source says, a copy in the project's session log copies folder, `work/codex_sessions`, may hold it instead: the one of the same name, or one started after a Codex history format change, `<log name without .jsonl>.format-<n>.jsonl`. A numbered copy counts only when it opens the same Codex session as the copy of the log's own name or the live log, by session id and opening time, so another session's log given that name never stands in. A call that adds or updates a rule still checks only the live log.

```sh
python context/scripts/custom_lint_universal.py --project-root . --verify-sources
```

Each script has `--self-test --work <approved folder>`, which builds its samples in a temporary folder there.

## Related studies

These studies informed this feature's development:

- Shiyang Chen. 2026. Governance Decay: How Context Compaction Silently Erases Safety Constraints in Long-Horizon LLM Agents. *arXiv preprint* arXiv:2606.22528. [https://arxiv.org/abs/2606.22528](https://arxiv.org/abs/2606.22528). Rules sent again word for word after every compaction brought violations to 0% for all seven models, and soft organizational policies decayed 50 points without that against 6 for hard safety norms. Simulated tools. This is why the `runtime` tag marks the rules the hooks send at every session start and after every compaction.
- Daniel Jaroslawicz, Brendan Whiting, Parth Shah, and Karime Maamari. 2025. How Many Instructions Can LLMs Follow at Once? *arXiv preprint* arXiv:2507.11538. [https://arxiv.org/abs/2507.11538](https://arxiv.org/abs/2507.11538). The best of 20 models followed 68% of 500 simultaneous instructions, and later instructions were broken more often up to about 150 to 200. One task with one-keyword instructions. This is why only runtime rules are always sent, and the starting rules come in order of the harm a breach does.
- Reshabh K Sharma. 2026. ContextCov: Deriving and Enforcing Executable Constraints from Agent Instruction Files. *arXiv preprint* arXiv:2603.00822. [https://arxiv.org/abs/2603.00822](https://arxiv.org/abs/2603.00822). Rules compiled into checks gave 88.3% compliant patches, against 67.0% with the instruction file in context. One model, 300 Python tasks. This is why each rule names the lint that checks it.
