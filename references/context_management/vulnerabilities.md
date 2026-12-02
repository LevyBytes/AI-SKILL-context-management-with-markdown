# Vulnerabilities

## What the script keeps

A vulnerability entry records a suspected weakness in a project's code for later review: what raised the concern, which files are involved and what is left to check. The entry can stay open while the concern is unconfirmed. Keep sensitive evidence, such as a working exploit or a secret, in the project's private context, not in the entry.

[`vulnerabilities.py`](../../scripts/context_management/vulnerabilities.py) writes a project's vulnerability documents, one JSON call at a time, so their names, metadata, order and breakouts never depend on a model's judgment. It needs Python 3.12 or newer and only the standard library. Setup creates the home project's `VULNERABILITIES.md` and routes it from the routers with the full command. The examples run from the home project's folder, with the copies of the scripts that setup puts in `context/scripts/`, and they use the same invented second project as [the features manual](features.md), in the folder `inventory-tracking-with-sqlite`.

- The home project is the folder given as `--project-root`. Its main document is `VULNERABILITIES.md` in the context folder, `context` unless `--docs` names another.
- Another project is the root folder of its own repository, outside the home project or inside it. Its main document is `<Noun1>_<Noun2>_<Noun3>_VULNERABILITIES.md` beside `VULNERABILITIES.md`, which routes to it under `## Projects`. The nouns are the first one to three nouns of the folder's name, so `inventory-tracking-with-sqlite` gives `Inventory_Tracking_Sqlite_VULNERABILITIES.md`.
- Every call names its project by a path at or inside the project's folder. The script finds the deepest project that holds the path, so a subfolder or a junction reaches the right project.
- File names use underscores only. Each topic and subtopic is one lowercase word.

Its calls, replies, entries of one line, breakouts and hand edits work as [`features.py`](features.md)'s do; this manual gives what differs for vulnerabilities. It lists nothing and checks nothing beyond the call it receives and the hand edits it records first.

## Calls

Send one JSON object on stdin, or in a file named by `--input`. `--schema` prints every call's fields. Every field is required, unknown fields are refused, and text fields are one line without an em dash. The reply and a refusal take the form [the features manual](features.md#calls) gives.

```sh
python context/scripts/vulnerabilities.py --project-root . --input call.json
python context/scripts/vulnerabilities.py --schema
```

- `create` takes `path`: `.` for the home project's `VULNERABILITIES.md`, which must exist before any other project's document. A path below a repository's root is refused, with the root to send instead. When the folder's name gives no noun, or gives nouns another project already uses, the reply asks for `nouns`, one to three words that name the project.
- `add` records one suspected weakness, with the fields below.
- `update` takes `id` and `set`, which holds one or more of `status`, `priority`, `subtopic`, `codebase`, `tests` and `text`. Read the document first to get the entry's id. The other fields stay as recorded, and a new `subtopic` moves the entry to the deepest document of its topics. When the concern is settled, set `status` to `solved` and rewrite `text` with the evidence that settled it; when it is deferred, give the reason and when it would be worth another look.
- `adopt` records a line added by hand under `## Entries`, as [the features manual](features.md#calls) describes: the line's `text` and every other field `add` takes except `date` and `source`.
- `frontmatter` sets a document's description, named by `topic` and `subtopic`, or `topic: null` for a project's main document, and rewrites the route to it with the same sentence.

```json
{"action": "add", "path": "../inventory-tracking-with-sqlite", "status": "open", "priority": "high",
 "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 42,
 "words": "The handler builds the query from request text."}, "topic": "queries", "subtopic": ["sql"],
 "codebase": ["src/query.py", "tests/test_query.py"], "tests": ["python -m pytest tests/test_query.py"],
 "text": "The handler joins request text into the SQL query; a parameterized query and a test with hostile input remain to be checked."}
```

## Entries

Each entry is one line under `## Entries`, in the form [the features manual](features.md#entries) gives. The call above writes this entry.

```markdown
- <!-- {"hash": null, "id": null, "path": "../inventory-tracking-with-sqlite", "status": "open", "priority": "high", "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 42, "words": "The handler builds the query from request text."}, "topic": "queries", "subtopic": ["sql"], "codebase": ["src/query.py", "tests/test_query.py"], "tests": ["python -m pytest tests/test_query.py"]} --> The handler joins request text into the SQL query; a parameterized query and a test with hostile input remain to be checked.
```

- `id`: the first 12 hexadecimal characters of a SHA-256 over the project path, the source and the prose. It is set when the entry is added and kept through updates, breakouts and hand edits. Adding the same entry twice is refused.
- `path`: the project's folder relative to the home project, `.` for the home project itself.
- `status`: `open`, `solved` or `deferred`. `priority`: `low`, `medium`, `high` or `critical`, the order in which to look at them.
- `date`: the local date of the cited record, which the script checks against the log; for a skill default, the day it is written; for a manual edit, the day the script found it.
- `source`: the session log's absolute path; the line of the record that raised the concern, such as a tool's output, the assistant's text or an owner's message; and an exact excerpt of one line of that record's text, at most 200 characters long. The excerpt finds the record again if its line number ever changes, and when the cited line does not hold it, the refusal names the lines that do. A call may give a skill default instead, and the script writes the manual edit form when it records a hand edit, both as [the features manual](features.md#entries) gives them.
- `topic` and `subtopic`: the levels the entry breaks out by, each chosen by meaning. `topic` is one word, and every entry has one. `subtopic` is a list of words, one per level: `[]` while no other entry of the project has the same topic; once two or more share a topic, each names a subtopic. An add that would leave one of them without a subtopic is refused with `subtopic_required`: give the earlier entry its subtopic with `update`, then send the add again.
- `codebase`: the files involved, relative to the project's folder with forward slashes, each an existing file inside it when the entry is added or updated; `[]` while no file is involved.
- `tests`: commands of one line each that reproduce or check the weakness, `[]` when there are none.

Entries are added at the end in the order they arrive; the script never sorts them by priority.

## Breakouts

No document reaches 100 lines: the script moves entries into topic and subtopic documents, and refuses with `document_full` or `path_limit`, as [the features manual](features.md#breakouts) describes. A new route says `Open when working on <project> <topic> <subtopic> vulnerabilities.`

## Lint

Hand edits follow [the features manual's rules](features.md#by-hand), and this lint checks them. Each document's count is `vulnerabilities`.

[`custom_lint_vulnerabilities.py`](../../scripts/context_management/custom_lint_vulnerabilities.py) checks every Markdown file in the docs folder whose frontmatter says `Document Type: "vulnerabilities"`, whatever the file is called, and leaves files of other types to their own lints. It reads the documents with the script's own parser and checks.

- It reports `name`, `lines`, `path_limit`, `text`, `frontmatter`, `entry`, `entry_path`, `placement`, `subtopic` for a shared topic without a subtopic, `duplicate_id`, `route` and `route_trigger` findings, and a `codebase` finding for a listed file that has moved or gone since the entry named it.
- It also reports the `edited`, `count` and `unrecorded` findings that [the features manual](features.md#lint) describes.
- Each finding is one `FAILED` line, followed by a `SUMMARY`, and the lint exits with status 1 when it finds anything.

`--verify-sources` checks each source against its log, and the session log copies, as [the features manual](features.md#lint) describes.

```sh
python context/scripts/custom_lint_vulnerabilities.py --project-root . --verify-sources
```

Each script has `--self-test --work <approved folder>`, which builds its samples in a temporary folder there.
