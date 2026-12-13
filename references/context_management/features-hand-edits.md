# Feature documents: hand edits and the lint

Open when editing a feature document by hand, reading a reply's `hand_edits`, or running `custom_lint_features.py` and reading its findings. [Features](features.md) gives `features.py`'s calls, entries and breakouts.

## By hand

The owner or an agent may edit a document directly: change the prose or a value and save, and write no metadata for the edit. Keep each entry on one line, keep the metadata keys in their order, and keep each entry in the deepest document of its topics. The lint checks that a route's sentence matches its document's description. When a project's folder moves, change the `path` in its documents' frontmatter and entries together, then run the lint again.

Every document's frontmatter starts with `hash`, the CRC-32 of the document's whole text without that line, just as each entry's metadata starts with its own, and ends with `features`, the count of its entries. Both are written with every script write. Every call first checks each document of its kind. In a document whose hash no longer matches, each entry whose hash no longer matches takes the manual edit as its source and the day it was found as its date, and a line added by hand under `## Entries` waits for an `adopt` call; then both hashes and the count are written again.

The reply's `hand_edits` lists each such document with `count`, the count it recorded beside the count it holds, so a removed entry shows; `edited`, the ids of the entries recorded; `added`, the lines waiting for `adopt`; `malformed`, the lines the lint must help repair; and `not_recorded`, present when recording the edits would take the document past its line or size limit, so it is left as found until entries move out of it. A call that would write that document records the edits first, when its own change makes room for them, and is refused as `document_full`, with nothing written, when they still do not fit; a call that writes only other documents goes on. No call writes a document past its limit. A document without a hash was last written before hashes existed, and its first call gives it hashes and a count without recording an edit.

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

`--verify-sources` also checks every source against its log and reports a `source` finding for each one it cannot find. When a log was rewritten after an entry cited it, so the cited line no longer holds what the source says, a copy in the project's session log copies folder, `work/codex_sessions`, may hold it instead: the one of the same name, or one started after a Codex history format change, `<log name without .jsonl>.format-<n>.jsonl`. A numbered copy counts only when it opens the same Codex session as the copy of the log's own name or the live log, by session id and opening time, so another session's log given that name never stands in. A call that adds or updates an entry still checks only the live log.

```sh
python context/scripts/custom_lint_features.py --project-root . --verify-sources
```
