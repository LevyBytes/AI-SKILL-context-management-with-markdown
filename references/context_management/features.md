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

The reply is one JSON object. `{"ok": true, ...}` names the document and line written. A refusal, `{"ok": false, "error": ..., "field": ..., "message": ..., "fix": ...}`, exits with status 1 and changes nothing beyond the hand edits recorded first; follow `fix` and send the call again. Either reply carries `hand_edits` when the call found any, as [By hand](#by-hand) describes.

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
  - A skill default: `path`, `line` and `words`, which are the defaults file's absolute path, the line the default is written on, and that line's first six words exactly as written, or all of a shorter line. The script checks them against the file.
  - A manual edit: `{"manual edit": {"time stamp": "research to discover"}}`, which only the script writes, when it records a hand edit or adopts a line. When the edit happened is left to research: a session log that holds an agent's edit of that document shows the agent made it.
- `topic` and `subtopic`: the levels the entry breaks out by, each chosen by meaning. `topic` is one word, and every entry has one. `subtopic` is a list of words, one per level: `[]` while no other entry of the project has the same topic; once two or more share a topic, each names a subtopic. An add that would leave one of them without a subtopic is refused with `subtopic_required`: give the earlier entry its subtopic with `update`, then send the add again.
- `tests`: commands of one line each that exercise the feature, `[]` when there are none.

Entries are added at the end in the order they arrive; the script never sorts them by priority.

## Breakouts

No document reaches 100 lines, frontmatter and routes included, because an agent can stop reading a long file partway, while a short one is read whole. When an add would bring a document to 100 lines, the script moves its entries into one child document per next topic level, `<name>_<topic>.md` or `<name>_<topic>_<subtopic>.md` and deeper, routes each child from the parent's `## Topics`, and repeats this for any child that is still too long. A new route says `Open when working on <project> <topic> <subtopic>.`

- After a breakout, improve a child's route sentence with the `frontmatter` call, which keeps the route and the description the same.
- `document_full` means the entries in that document can go no deeper. Give the new entry a deeper subtopic, or rethink the structure with the owner.
- `path_limit` means a breakout would pass the file system's path limit. Stop and rethink the structure with the owner, suggesting more main topics and first subtopics where possible.

## By hand

The owner or an agent may edit a document directly: change the prose or a value and save, and write no metadata for the edit. Keep each entry on one line, keep the metadata keys in their order, and keep each entry in the deepest document of its topics. The lint checks that a route's sentence matches its document's description. When a project's folder moves, change the `path` in its documents' frontmatter and entries together, then run the lint again.

Every document's frontmatter starts with `hash`, the CRC-32 of the document's whole text without that line, just as each entry's metadata starts with its own, and ends with `features`, the count of its entries. Both are written with every script write. Every call first checks each document of its kind. In a document whose hash no longer matches, each entry whose hash no longer matches takes the manual edit as its source and the day it was found as its date, and a line added by hand under `## Entries` waits for an `adopt` call; then both hashes and the count are written again.

The reply's `hand_edits` lists each such document with `count`, the count it recorded beside the count it holds, so a removed entry shows; `edited`, the ids of the entries recorded; `added`, the lines waiting for `adopt`; and `malformed`, the lines the lint must help repair. A document without a hash was last written before hashes existed, and its first call gives it hashes and a count without recording an edit.

Every document's frontmatter also says where the document sits, each level adding only the fields that apply to it: `Document Type`, the kind of document, and `path`, its project's folder, on every document; `project`, the project's name in lowercase words, on a project's documents; `topic` on a topic document; and `subtopic`, the words below the topic, on a subtopic document. The home project's documents name no project, and their `path` is `.`. Every document states its project by path, as every entry does, and the lint checks each entry's `path` against its document's.

- `FEATURES.md`: `Document Type: "features"` and `path: "."`.
- `Inventory_Tracking_Sqlite_FEATURES.md`: adds `project: "inventory tracking sqlite"`, and its `path` is the project's folder, such as `"../inventory-tracking-with-sqlite"`.
- `Inventory_Tracking_Sqlite_FEATURES_storage.md`: adds `topic: "storage"`.
- `Inventory_Tracking_Sqlite_FEATURES_storage_locking.md`: adds `subtopic: "locking"`.

## Lint

[`custom_lint_features.py`](../../scripts/context_management/custom_lint_features.py) checks every Markdown file in the docs folder whose frontmatter says `Document Type: "features"`, whatever the file is called, and leaves files of other types to their own lints. It reads the documents with the script's own parser and checks.

- It reports `name`, `lines`, `path_limit`, `text`, `frontmatter`, `entry`, `entry_path`, `placement`, `subtopic` for a shared topic without a subtopic, `duplicate_id`, `route` and `route_trigger` findings.
- It also reports what a hand edit left for the next call to record: `edited` for a document or entry whose hash no longer matches, `count` for a count that differs from the entries held, and `unrecorded` for a line added by hand.
- Each finding is one `FAILED` line, followed by a `SUMMARY`, and the lint exits with status 1 when it finds anything.

`--verify-sources` also checks every source against its log and reports a `source` finding for each one it cannot find. When a log was rewritten after an entry cited it, so the cited line no longer holds what the source says, the copy of the same name in the project's session log copies folder, `work/codex_sessions`, may hold it instead. A call that adds or updates an entry still checks only the live log.

```sh
python context/scripts/custom_lint_features.py --project-root . --verify-sources
```

Each script has `--self-test --work <approved folder>`, which builds its samples in a temporary folder there.
