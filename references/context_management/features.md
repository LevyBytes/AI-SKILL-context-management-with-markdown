# Features

## What the script keeps

[`features.py`](../../scripts/context_management/features.py) writes a project's feature documents, one JSON call at a time, so their names, metadata, order and breakouts never depend on a model's judgment. It needs Python 3.12 or newer, only the standard library, and [`owner-decisions.py`](../owner-decisions.md), which it loads from the skill's `scripts` folder one level up. Setup creates the home project's `FEATURES.md` and routes it from the routers with the full command. The examples run from the home project's folder, with the copies of the scripts that setup puts in `context/scripts/`, and they use an invented second project in the folder `inventory-tracking-with-sqlite` beside the home project.

- The home project is the folder given as `--project-root`. Its main document is `FEATURES.md` in the context folder, `context` unless `--docs` names another.
- Another project is the root folder of its own repository, outside the home project or inside it. Its main document is `<Noun1>_<Noun2>_<Noun3>_FEATURES.md` beside `FEATURES.md`, which routes to it under `## Projects`. The nouns are the first one to three nouns of the folder's name, so `inventory-tracking-with-sqlite` gives `Inventory_Tracking_Sqlite_FEATURES.md`.
- Every call names its project by a path at or inside the project's folder. The script finds the deepest project that holds the path, so a subfolder or a junction reaches the right project.
- File names use underscores only. Each topic and subtopic is one lowercase word.

The script lists nothing and checks nothing beyond the call it receives and the hand edits it records first. Read the Markdown to see what is recorded, and run the lint after any hand edit.

## Calls

Send one JSON object on stdin, or in a file named by `--input`. `--schema` prints every call's fields. Every field is required, unknown fields are refused, and text fields are one line without an em dash.

```sh
python context/scripts/features.py --project-root . --input call.json
python context/scripts/features.py --schema
```

The reply is one JSON object. `{"ok": true, ...}` names the document and line written. A refusal, `{"ok": false, "error": ..., "field": ..., "message": ..., "fix": ...}`, exits with status 1 and changes nothing beyond the hand edits recorded first; follow `fix` and send the call again. Either reply carries `hand_edits` when the call found any, as [By hand](features-hand-edits.md#by-hand) describes. A call that changes several documents, such as a move, replaces them all or none: before the first it copies each original aside, writes the script's own journal, such as `.features.write-journal.json`, in the documents' folder and syncs them, and when a call stopped between two of them, or could not put them all back, the next call of the same script finds that journal, puts every document it names back as it was, and says so in its reply under `recovered`. A document changed after that call stopped, by hand or by another program, is never overwritten: the journal records each document's text before and after, and when a document holds neither, the call is refused as `write_journal`, with every file kept, until the document is put right by hand. A journal that cannot be read is kept and the call refused until it can be. A reply of `ok` comes only after the swaps and the journal's removal are on disk. Each script also recovers the older shared `.write-journal.json` when it names that script's documents. Each call holds its script's lock, such as `.features.lock`, for its whole run. The operating system holds that lock and drops it when the call ends, so a call that stopped never leaves the documents locked.

- `create` takes `path`: `.` for the home project's `FEATURES.md`, which must exist before any other project's document. A path below a repository's root is refused, with the root to send instead. When the folder's name gives no noun, or gives nouns another project already uses, the reply asks for `nouns`, one to three words that name the project.
- `add` records one entry, with the fields below.
- `update` takes `id` and `set`, which holds one or more of `status`, `priority`, `subtopic`, `tests` and `text`. Read the document first to get the entry's id. The other fields stay as recorded, and a new `subtopic` moves the entry to the deepest document of its topics.
- `frontmatter` sets a document's description, named by `topic` and `subtopic`, or `topic: null` for a project's main document, and rewrites the route to it with the same sentence.
- `adopt` records a line added by hand under `## Entries`: give the line's `text`, which is the prose after its leading dash and space, and every other field `add` takes except `date` and `source`. The entry cites the manual edit, is dated the day it is adopted, and goes to the deepest document of its topics.

```json
{"action": "add", "path": "../inventory-tracking-with-sqlite/src", "status": "planned", "priority": "high",
 "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 412,
 "words": "Keep one lock per context folder"}, "topic": "storage", "subtopic": ["locking"],
 "tests": ["pytest tests/test_lock.py"],
 "text": "Writes to the context folder hold one lock, so two harnesses never write at once."}
```

## Entries

Each entry is one line under `## Entries`: its metadata as JSON inside an HTML comment, then its prose. The script escapes `<`, `>` and the em dash inside the JSON, so the comment always ends at the first `-->` and the prose can hold any text. The call above writes the entry below; in a real project the script fills in `hash` and `id`, which this manual and the others show as `null`.

```markdown
- <!-- {"hash": null, "id": null, "path": "../inventory-tracking-with-sqlite", "status": "planned", "priority": "high", "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 412, "words": "Keep one lock per context folder"}, "topic": "storage", "subtopic": ["locking"], "tests": ["pytest tests/test_lock.py"]} --> Writes to the context folder hold one lock, so two harnesses never write at once.
```

- `hash`: always first; the CRC-32 of the rest of the line as eight hexadecimal characters, written with every script write. A hash that no longer matches shows that the line was edited by hand.
- `id`: the first 12 hexadecimal characters of a SHA-256 over the project path, the source and the prose. It is set when the entry is added and kept through updates, breakouts and hand edits. Adding the same entry twice is refused.
- `path`: the project's folder relative to the home project, `.` for the home project itself.
- `status`: `planned`, `active`, `done` or `deferred`. `priority`: `low`, `medium`, `high` or `critical`.
- `date`: the local date of the source message, which the script checks against the log; for a skill default, the day it is written; for a manual edit, the day the script found it.
- `source`: where the entry came from, in one of three forms. A call gives one of the first two.
  - The owner's message: `log`, `line` and `words`, which are the session log's absolute path, the line the message starts on, and its first six words exactly as typed, or all of a shorter first line. This is the same citation recorded rules use. Find the line and words with [`owner-decisions.py find`](../owner-decisions.md). A refusal gives the exact words to use, or the nearest lines that start an owner's message.
  - A skill default: `path`, `line` and `words`, which are the defaults file's absolute path, the line the default is written on, and that line's first six words exactly as written, or all of a shorter line. The script checks them against the file. A recorded one still holds after an update of the skill moves its default, when its words open exactly one line of the file.
  - A manual edit: `{"manual edit": {"time stamp": "research to discover"}}`, which only the script writes, when it records a hand edit or adopts a line. When the edit happened is left to research: a session log that holds an agent's edit of that document shows the agent made it.
- `topic` and `subtopic`: the levels the entry breaks out by, each chosen by meaning. `topic` is one word, and every entry has one. `subtopic` is a list of words, one per level: `[]` while no other entry of the project has the same topic; once two or more share a topic, each names a subtopic. An add that would leave one of them without a subtopic is refused with `subtopic_required`: give the earlier entry its subtopic with `update`, then send the add again.
- `tests`: commands of one line each that exercise the feature, `[]` when there are none.

Entries are added at the end in the order they arrive; the script never sorts them by priority.

## Breakouts

No document reaches 100 lines or passes 48,000 characters, frontmatter and routes included, because an agent can stop reading a long file partway, while a short one is read whole. Lines alone do not bound a document, since one entry can be a long line. When an add would bring a document to either limit, the script moves its entries into one child document per next topic level, `<name>_<topic>.md` or `<name>_<topic>_<subtopic>.md` and deeper, routes each child from the parent's `## Topics`, and repeats this for any child that is still too long. A new route says `Open when working on <project> <topic> <subtopic>.`

- After a breakout, improve a child's route sentence with the `frontmatter` call, which keeps the route and the description the same.
- `document_full` means the entries in that document can go no deeper. Give the new entry a deeper subtopic, or rethink the structure with the owner.
- `path_limit` means a breakout would pass the file system's path limit. Stop and rethink the structure with the owner, suggesting more main topics and first subtopics where possible.

## By hand and the lint

[Hand edits and the lint](features-hand-edits.md) gives the rules for editing a feature document directly, the hashes and counts that record a hand edit, the frontmatter fields, and `custom_lint_features.py`, which checks them.

Each script has `--self-test --work <approved folder>`, which builds its samples in a temporary folder there.

## Related studies

These studies informed this feature's development:

- Yifeng He, Yinzhe Zhao, Jicheng Wang, and Hao Chen. 2026. Is Progressive Disclosure All You Need for Long-Context Agents? In *Proceedings of the Workshop for Research on Agent Language Models (REALM 2026)*. [https://doi.org/10.18653/2026.realm-1.14](https://doi.org/10.18653/2026.realm-1.14). One routing level helped once there was too much to read directly, while a second level never helped and broke accuracy under one harness. Books, not code, and small samples. This is why each breakout is routed from its parent by one trigger sentence.
- Yudong Gao, Zongjie Li, Yuanyuan Yuan, Zimo Ji, Pingchuan Ma, and Shuai Wang. 2026. SkillReducer: Optimizing LLM Agent Skills for Token Efficiency. *arXiv preprint* arXiv:2603.29919. [https://arxiv.org/abs/2603.29919](https://arxiv.org/abs/2603.29919). Moving text that is not a rule behind references loaded on demand cut description tokens by 48% and body tokens by 39%, and quality on 600 skills rose 2.8%. Its quality check was also what it optimized. This is why a long document moves its entries into topic documents instead of growing.
- Daniel Jaroslawicz, Brendan Whiting, Parth Shah, and Karime Maamari. 2025. How Many Instructions Can LLMs Follow at Once? *arXiv preprint* arXiv:2507.11538. [https://arxiv.org/abs/2507.11538](https://arxiv.org/abs/2507.11538). The best of 20 models followed 68% of 500 simultaneous instructions. One task with one-keyword instructions. This is why a feature document stays small enough to read whole.
- Thibaud Gloaguen, Niels Mündler-Sasahara, Mark Niklas Müller, Veselin Raychev, and Martin Vechev. 2026. Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents? *arXiv preprint* arXiv:2602.11988. [https://arxiv.org/abs/2602.11988](https://arxiv.org/abs/2602.11988). Context files raised cost about 20% with no gain in success, and codebase overviews did not help. Python repositories, one run per task. This is why an entry records a decision with its source, not a description of the code.
