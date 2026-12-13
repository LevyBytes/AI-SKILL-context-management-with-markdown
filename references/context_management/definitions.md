# Definitions

## What the script keeps

A definition gives one term one meaning, so every model that reads it reaches the same understanding of the term. [`definitions.py`](../../scripts/context_management/definitions.py) writes the definitions to `DEFINITIONS.md` and its topic documents, one JSON call at a time, so their names, metadata, order and breakouts never depend on a model's judgment. It needs Python 3.12 or newer, only the standard library, and [`owner-decisions.py`](../owner-decisions.md), which it loads from the skill's `scripts` folder one level up. Setup creates `DEFINITIONS.md`, writes the skill's default definitions into it from [`definitions-defaults.md`](../../assets/definitions-defaults.md), and routes it first under each router's Context Documents with the full command. The examples run from the project's folder, with the copies of the scripts that setup puts in `context/scripts/`.

- The main document is `DEFINITIONS.md` in the context folder of the project given as `--project-root`, `context` unless `--docs` names another.
- The documents name no project: no project name in a file name, no `project` or `path` in the frontmatter, no `path` in the entries, and no `## Projects` section. A call names no path either.
- File names use underscores only: `DEFINITIONS_<topic>.md`, `DEFINITIONS_<topic>_<subtopic>.md` and deeper. Each topic and subtopic is one lowercase word.

Its calls, replies, entries of one line, breakouts and hand edits work as [`features.py`](features.md)'s do; this manual gives what differs for definitions. It lists nothing and checks nothing beyond the call it receives and the hand edits it records first.

## A definition

- A term is a word or phrase with a specific meaning: letters, digits and hyphens, starting with a letter, one space between words, and at most 60 characters. It holds no operators, connecting words or conjunctions.
- A definition says only what the term means. Force, thresholds, permissions, prohibitions, ownership and what counts as done belong in a rule, in `UNIVERSAL.md` or the owner's decisions, not in a definition.
- A definition is general: it applies to any project, describes no product and names no tool.
- No definition conflicts with another, or with the common meaning a published English dictionary gives the term.
- Each term is defined once, whatever its letter case; the script refuses a second definition of it.

## Calls

A call, its reply and a refusal work as [the features manual](features.md#calls) describes, and `--schema` lists each call's fields.

```sh
python context/scripts/definitions.py --project-root . --input call.json
python context/scripts/definitions.py --schema
```

- `create` takes no other field and writes `DEFINITIONS.md`, once.
- `add` records one definition from the owner or from a skill's defaults file: `term`, the definition alone as `text`, `date`, `source`, `topic` and `subtopic`. A term that another entry already defines is refused with `duplicate_term`.
- `update` takes `id` and `set`, which holds one or more of `term`, `subtopic` and `text`, and `source` together with `date`. Read the document first to get the definition's id. The other fields stay as recorded, and a new `subtopic` moves the definition to the deepest document of its topics. When the owner changes a definition, give the new wording as `text` and the message that changed it as `source`, with that message's `date`. The id stays, so whatever cites the definition keeps finding it.
- `adopt` records a line added by hand, as [the features manual](features-hand-edits.md#by-hand) describes. Its `text` is the line after its leading dash and space: the term in bold, a colon and the definition, so the call gives no `term`.
- `frontmatter` sets a document's description, named by `topic` and `subtopic`, or `topic: null` for `DEFINITIONS.md`, and rewrites the route to it with the same sentence.

```json
{"action": "add", "term": "Working context", "date": "2026-11-28",
 "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 812,
 "words": "a working context is what"}, "topic": "context", "subtopic": ["working"],
 "text": "The information a model holds while executing one task."}
```

## Entries

Each definition is one line under `## Entries`, in the form [the features manual](features.md#entries) gives, with the term in bold, a colon and the definition as its prose. The call above writes this entry.

```markdown
- <!-- {"hash": null, "id": null, "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 812, "words": "a working context is what"}, "topic": "context", "subtopic": ["working"]} --> **Working context**: The information a model holds while executing one task.
```

- `id`: the first 12 hexadecimal characters of a SHA-256 over the source and the first wording. It is set when the definition is added and never computed again, so it stays through updates and breakouts. Adding the same definition twice is refused.
- `date`: the local date of the source message, which the script checks against the log; for a skill default, the day it is written; for a manual edit, the day the script found it.
- `source`: where the definition came from, in one of the three forms [the universal rules manual](universal.md#entries) gives: the owner's message, a skill default, or a manual edit, which only the script writes. When the definition changes, its source moves to whatever changed it.
- `topic` and `subtopic`: the levels the definition breaks out by, each chosen by meaning. `topic` is one word, and every definition has one. `subtopic` is a list of words, one per level: `[]` while no other definition has the same topic; once two or more share a topic, each names a subtopic. An add that would leave one of them without a subtopic is refused with `subtopic_required`: give the earlier definition its subtopic with `update`, then send the add again.

Definitions are added at the end in the order they arrive. Prose the owner keeps above `## Entries` in `DEFINITIONS.md`, such as the standard the definitions follow, stays as written.

## Breakouts

No document reaches 100 lines or passes 48,000 characters: the script moves definitions into topic and subtopic documents, and refuses with `document_full` or `path_limit`, as [the features manual](features.md#breakouts) describes. A new route says `Open when the meaning of any <topic> <subtopic> term matters.`

## Lint

Hand edits follow [the features manual's rules](features-hand-edits.md#by-hand), without the `project` and `path` fields, and this lint checks them. Each document's count is `definitions`, and a definition changed by hand keeps its id.

[`custom_lint_definitions.py`](../../scripts/context_management/custom_lint_definitions.py) checks every Markdown file in the docs folder whose frontmatter says `Document Type: "definitions"`, whatever the file is called, and leaves files of other types to their own lints. It reads the documents with the script's own parser and checks.

- It reports `name` findings (a project name in a file name among them), `lines`, `path_limit`, `text`, `frontmatter` (a `path` field among them), `entry` (prose that does not read `**<term>**: <definition>` among them), `placement`, `subtopic` for a shared topic without a subtopic, `duplicate_id`, `duplicate_term` for a term defined twice in any letter case, `route` (a `## Projects` section among them) and `route_trigger` findings.
- It also reports the `edited`, `count` and `unrecorded` findings that [the features manual](features-hand-edits.md#lint) describes.
- Each finding is one `FAILED` line, followed by a `SUMMARY`, and the lint exits with status 1 when it finds anything.

`--verify-sources` also checks every source against what it cites, the session log or the defaults file, and reports a `source` finding for each one that does not match. When a log was rewritten after a definition cited it, so the cited line no longer holds what the source says, a copy in the project's session log copies folder, `work/codex_sessions`, may hold it instead: the one of the same name, or one started after a Codex history format change, `<log name without .jsonl>.format-<n>.jsonl`. A numbered copy counts only when it opens the same Codex session as the copy of the log's own name or the live log, by session id and opening time, so another session's log given that name never stands in. A call that adds or updates a definition still checks only the live log.

```sh
python context/scripts/custom_lint_definitions.py --project-root . --verify-sources
```

Each script has `--self-test --work <approved folder>`, which builds its samples in a temporary folder there.

## Related studies

These studies informed this feature's development:

- Junyu Guo, Yuchen Fang, Shangding Gu, Costas Spanos, James Demmel, and Javad Lavaei. 2026. When Context Changes: Understanding Update Failures in LLMs. *arXiv preprint* arXiv:2609.38866. [https://arxiv.org/abs/2609.38866](https://arxiv.org/abs/2609.38866). With an old value mentioned again near the question, models returned it 75.5% to 94.5% of the time, while a snapshot of the resolved state was answered correctly 40 of 40 times. Constructed dialogues and logs. This is why a term defined twice is refused, so one current definition is in view.
- Thibaud Gloaguen, Niels Mündler-Sasahara, Mark Niklas Müller, Veselin Raychev, and Martin Vechev. 2026. Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents? *arXiv preprint* arXiv:2602.11988. [https://arxiv.org/abs/2602.11988](https://arxiv.org/abs/2602.11988). Context files raised cost about 20% with no gain in success, and codebase overviews did not help. Python repositories, one run per task. This is why each definition is one short line that states the term's meaning.

No study tests a glossary directly; these bear on keeping one current definition and keeping records specific.
