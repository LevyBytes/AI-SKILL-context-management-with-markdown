# Blockers

## What the script keeps

Blockers can be defined as deterministic related issues: obstacles in a project's codebase. A model usually works around one without writing it down. Record it once attempts keep failing without a solution, so the evidence can point to a different approach, a focused investigation, or a deferral with its reason.

[`blockers.py`](../../scripts/context_management/blockers.py) writes a project's blocker documents, one JSON call at a time, so their names, metadata, order and breakouts never depend on a model's judgment. It needs Python 3.12 or newer and only the standard library. Setup creates the home project's `BLOCKERS.md` and routes it from the routers with the full command. The examples run from the home project's folder, with the copies of the scripts that setup puts in `context/scripts/`, and they use the same invented second project as [the features manual](features.md), in the folder `inventory-tracking-with-sqlite`.

- The home project is the folder given as `--project-root`. Its main document is `BLOCKERS.md` in the context folder, `context` unless `--docs` names another.
- Another project is the root folder of its own repository, outside the home project or inside it. Its main document is `<Noun1>_<Noun2>_<Noun3>_BLOCKERS.md` beside `BLOCKERS.md`, which routes to it under `## Projects`. The nouns are the first one to three nouns of the folder's name, so `inventory-tracking-with-sqlite` gives `Inventory_Tracking_Sqlite_BLOCKERS.md`.
- Every call names its project by a path at or inside the project's folder. The script finds the deepest project that holds the path, so a subfolder or a junction reaches the right project.
- File names use underscores only. Each topic and subtopic is one lowercase word.

Its calls, replies, entries of one line, breakouts and hand edits work as [`features.py`](features.md)'s do; this manual gives what differs for blockers. It lists nothing and checks nothing beyond the call it receives and the hand edits it records first.

## Calls

Send one JSON object on stdin, or in a file named by `--input`. `--schema` prints every call's fields. Every field is required, unknown fields are refused, and text fields are one line without an em dash.

```sh
python context/scripts/blockers.py --project-root . --input call.json
python context/scripts/blockers.py --schema
```

The reply and a refusal take the form [the features manual](features.md#calls) gives; follow a refusal's `fix` and send the call again.

- `create` takes `path`: `.` for the home project's `BLOCKERS.md`, which must exist before any other project's document. A path below a repository's root is refused, with the root to send instead. When the folder's name gives no noun, or gives nouns another project already uses, the reply asks for `nouns`, one to three words that name the project.
- `add` records one blocker, with the fields below.
- `update` takes `id` and `set`, which holds one or more of `status`, `priority`, `subtopic`, `codebase`, `tests` and `text`. Read the document first to get the entry's id. The other fields stay as recorded, and a new `subtopic` moves the entry to the deepest document of its topics. Rewrite `text` as attempts and their results come in, and set `status` when the blocker is solved or deferred.
- `adopt` records a line added by hand under `## Entries`, as [the features manual](features.md#calls) describes: the line's `text` and every other field `add` takes except `date` and `source`.
- `frontmatter` sets a document's description, named by `topic` and `subtopic`, or `topic: null` for a project's main document, and rewrites the route to it with the same sentence.

```json
{"action": "add", "path": "../inventory-tracking-with-sqlite", "status": "open", "priority": "high",
 "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 388,
 "words": "KeyError: 'sku'"}, "topic": "imports", "subtopic": ["schema"],
 "codebase": ["src/importer.py", "tests/test_importer.py"], "tests": ["python -m pytest tests/test_importer.py"],
 "text": "Imports fail with KeyError sku after the schema change; the retry and a cache reset both failed, and no workaround is known."}
```

## Entries

Each entry is one line under `## Entries`, in the form [the features manual](features.md#entries) gives. The call above writes this entry.

```markdown
- <!-- {"hash": null, "id": null, "path": "../inventory-tracking-with-sqlite", "status": "open", "priority": "high", "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 388, "words": "KeyError: 'sku'"}, "topic": "imports", "subtopic": ["schema"], "codebase": ["src/importer.py", "tests/test_importer.py"], "tests": ["python -m pytest tests/test_importer.py"]} --> Imports fail with KeyError sku after the schema change; the retry and a cache reset both failed, and no workaround is known.
```

- `id`: the first 12 hexadecimal characters of a SHA-256 over the project path, the source and the prose. It is set when the entry is added and kept through updates, breakouts and hand edits. Adding the same entry twice is refused.
- `path`: the project's folder relative to the home project, `.` for the home project itself.
- `status`: `open`, `solved` or `deferred`. `priority`: `low`, `medium`, `high` or `critical`.
- `date`: the local date of the cited record, which the script checks against the log; for a skill default, the day it is written; for a manual edit, the day the script found it.
- `source`: the session log's absolute path; the line of the record that shows the blocker, such as a tool's output, the assistant's text or an owner's message; and an exact excerpt of one line of that record's text, at most 200 characters long. The excerpt finds the record again if its line number ever changes, and when the cited line does not hold it, the refusal names the lines that do. A call may give a skill default instead, and the script writes the manual edit form when it records a hand edit, both as [the features manual](features.md#entries) gives them.
- `topic` and `subtopic`: the levels the entry breaks out by, each chosen by meaning. `topic` is one word, and every entry has one. `subtopic` is a list of words, one per level: `[]` while no other entry of the project has the same topic; once two or more share a topic, each names a subtopic. An add that would leave one of them without a subtopic is refused with `subtopic_required`: give the earlier entry its subtopic with `update`, then send the add again.
- `codebase`: the related files, relative to the project's folder with forward slashes, each an existing file inside it when the entry is added or updated; `[]` while no file is involved.
- `tests`: commands of one line each that reproduce or check the blocker, `[]` when there are none.

Entries are added at the end in the order they arrive; the script never sorts them by priority.

## Breakouts

No document reaches 100 lines or passes 48,000 characters: the script moves entries into topic and subtopic documents, and refuses with `document_full` or `path_limit`, as [the features manual](features.md#breakouts) describes. A new document's description, which its route repeats, is `Open when an agent finds any structural, environmental, or dependency issue with the codebase that blocks progress, even where a workaround lets work continue, or prevents safely reading, changing, or testing code.` Every other document's description starts `Open when working on <project> <topic> <subtopic> and an agent finds`, naming the project everywhere but in the home project, so no two routes share a sentence.

## Lint

Hand edits follow [the features manual's rules](features-hand-edits.md#by-hand), and this lint checks them. Each document's count is `blockers`.

[`custom_lint_blockers.py`](../../scripts/context_management/custom_lint_blockers.py) checks every Markdown file in the docs folder whose frontmatter says `Document Type: "blockers"`, whatever the file is called, and leaves files of other types to their own lints. It reads the documents with the script's own parser and checks.

- It reports `name`, `lines`, `path_limit`, `text`, `frontmatter`, `entry`, `entry_path`, `placement`, `subtopic` for a shared topic without a subtopic, `duplicate_id`, `route` and `route_trigger` findings, and a `codebase` finding for a related file that has moved or gone since the entry named it.
- It also reports the `edited`, `count` and `unrecorded` findings that [the features manual](features-hand-edits.md#lint) describes.
- Each finding is one `FAILED` line, followed by a `SUMMARY`, and the lint exits with status 1 when it finds anything.

`--verify-sources` checks each source against its log, and the session log copies, as [the features manual](features-hand-edits.md#lint) describes.

```sh
python context/scripts/custom_lint_blockers.py --project-root . --verify-sources
```

Each script has `--self-test --work <approved folder>`, which builds its samples in a temporary folder there.

## Related studies

These studies informed this feature's development:

- Christoph Treude and Sebastian Baltes. 2026. Context Rot in AI-Assisted Software Development: Repurposing Documentation Consistency for AI Configuration Artifacts. *arXiv preprint* arXiv:2606.09090. [https://arxiv.org/abs/2606.09090](https://arxiv.org/abs/2606.09090). A documentation checker run unchanged on AI configuration files found stale code references in 23.0% of 356 repositories. One check, and 24% of a sample of its hits were false. This is why an entry lists its files in `codebase`, and the lint reports one that has moved or gone.
- Hongming Xu, Le Zhou, ZhongHe Jin, Xiang Zhang, Bo Tang, Zhiyu Li, Xuanhe Zhou, and Juncheng Zhang. 2026. MemTrace: State-Consistent Memory for Long-Horizon Coding Agents. *arXiv preprint* arXiv:2610.04838. [https://arxiv.org/abs/2610.04838](https://arxiv.org/abs/2610.04838). Records bound to the files they reference and checked against the current repository raised DeepSWE pass@1 to 56.6% against 35.4%, and 57.0% of file-bound records later saw a bound file change. One model, benchmark tasks. This is the same reason: an entry about code is anchored to its files.
- Dylan Zhang, Yanshan Lin, Zhengkun Wu, Yihang Sun, Bingxuan Li, Dianqi Li, and Hao Peng. 2026. Useful Memories Become Faulty When Continuously Updated by LLMs. *arXiv preprint* arXiv:2605.12978. [https://arxiv.org/abs/2605.12978](https://arxiv.org/abs/2605.12978). Accuracy was 43.2% when memory was rewritten in place and 64.0% when entries were added and deleted but never rewritten. Benchmarks of agent memory. This is why entries are added and updated by id through the script.
- Junyu Guo, Yuchen Fang, Shangding Gu, Costas Spanos, James Demmel, and Javad Lavaei. 2026. When Context Changes: Understanding Update Failures in LLMs. *arXiv preprint* arXiv:2609.38866. [https://arxiv.org/abs/2609.38866](https://arxiv.org/abs/2609.38866). With an old value mentioned again near the question, models returned it 75.5% to 94.5% of the time. Constructed dialogues and logs. This is why an entry's status is changed in place, not restated in a new entry.
- Hanxiang Chao, Yihan Bai, Rui Sheng, Tianle Li, and Yushi Sun. 2026. STALE: Can LLM Agents Know When Their Memories Are No Longer Valid? *arXiv preprint* arXiv:2605.06527. [https://arxiv.org/abs/2605.06527](https://arxiv.org/abs/2605.06527). Deciding at write time whether an older memory stays current raised one system from 8.7% to 68.0%. Synthetic scenarios and a model judge. This is why the script settles an entry's status when it writes it.
