# Debrief

## Purpose

A debrief entry records what a finished task learned about the code that the code itself does not show: why a bug happened, an approach that failed and why, files that must change together, or a constraint the code depends on. A later session gets the entry when it reads or edits one of the entry's files, so it does not spend its budget finding the same thing again or retrying the same dead end.

The record follows four studies:

- Yuvraj Sehgal, Mahsa Panahandeh, and Naser Ezzati-Jivan. 2026. Stratum: Repository Memory for Coding Agents Beyond the Context Window. *arXiv preprint* arXiv:2610.36153. [https://arxiv.org/abs/2610.36153](https://arxiv.org/abs/2610.36153). After a context reset, a different model that inherited an earlier session's notes on root causes and failed attempts found the root-cause file in 21 of 24 trials, against 6 of 24 with search alone, at 4.5 times fewer input tokens. Placing the whole repository in context matched that success, but one such call cost 3.8 times the tokens of a whole session with the notes, and nothing carried over. Eight real bugs in two repositories; the authors call the evidence preliminary.
- Boshi Wang, Weijian Xu, Yunsheng Li, Mei Gao, Yujia Xie, Huan Sun, and Dongdong Chen. 2026. Improving Code Localization with Repository Memory. In *The Fourteenth International Conference on Learning Representations (ICLR 2026)*. [https://iclr.cc/virtual/2026/poster/10011159](https://iclr.cc/virtual/2026/poster/10011159). With GPT-4o, records of past fixes raised SWE-bench Verified resolution from 37.0% to 38.8%, three times the gain of summaries of what files do (37.6%); together they reached 40.4%. This is why an entry records what was learned, not a description of the file.
- Liyang Fan, Yingcheng Shi, Yongbin Li, Chenghao Sun, Xin Chen, Xander Xu, Hu Wei, Shiwen Ni, Min Yang, and Jieping Ye. 2026. VibeMemBench: Evaluating Memory Systems for Coding Agents on Real Repository Coding Tasks. *arXiv preprint* arXiv:2609.23570. [https://arxiv.org/abs/2609.23570](https://arxiv.org/abs/2609.23570). Verified past experience raised resolution on four of five solvers and cut steps on all five. The transcript form of a record did most of the harm, through its volume, and a record naming a directory or identifier helped in 55.2% of the cases where the solver had failed without it. This is why an entry is one line that names its files.
- Swapnanil Saha. 2026. Delivery, Not Storage: Cue-Anchored Working Memory as a Harness Property for Coding Agents. *arXiv preprint* arXiv:2607.20972. [https://arxiv.org/abs/2607.20972](https://arxiv.org/abs/2607.20972). An agent with relevant notes in a memory store made no memory call in 114 turns, while a note the hook sent on the first touch of its file arrived each time, with no false alarm in 75 checks; the design also warns when the file has changed since the note was written. One task and small samples. This is why the hook sends entries instead of waiting for an agent to look them up, and why a task cannot be verified without its debrief.

A debrief is not a gotcha, which records an agent breaking a rule or acting on an unverified assumption, and not a blocker, which records an obstacle to the work. It is knowledge about the code.

## What the script keeps

[`debrief.py`](../../scripts/context_management/debrief.py) writes a project's debrief documents, one JSON call at a time. It needs Python 3.12 or newer and only the standard library. Setup creates the home project's `DEBRIEF.md` and routes it from the routers with the full command. Projects, document names, breakouts, hand edits and replies work as [`blockers.py`](blockers.md)'s do, with `DEBRIEF` in place of `BLOCKERS`, so `inventory-tracking-with-sqlite` gives `Inventory_Tracking_Sqlite_DEBRIEF.md`.

## Calls

A call is one JSON object, sent and answered as [the blockers manual](blockers.md#calls) describes; `--schema` lists each call's fields.

```sh
python context/scripts/debrief.py --project-root . --input call.json
python context/scripts/debrief.py --schema
```

- `create` takes `path`, as for blockers.
- `add` records one entry, with the fields below. It always starts `current`.
- `update` takes `id` and `set`, which holds one or more of `kind`, `status`, `subtopic`, `codebase` and `text`. A new `text` or `codebase` stamps the files' hashes again, so update an entry only after checking it against the current code. Set `status` to `superseded` when the entry no longer holds, and say in its text what replaced it.
- `adopt` and `frontmatter` work as for blockers.

```json
{"action": "add", "path": "../inventory-tracking-with-sqlite", "kind": "root-cause", "date": "2026-12-12",
 "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 412,
 "words": "the import writes before the lock is taken"}, "task": "a1b2c3d4e5f6", "topic": "imports",
 "subtopic": [], "codebase": ["src/importer.py", "src/store.py"],
 "text": "Imports lost rows because importer.py wrote to the store before store.lock() was held; take the lock first."}
```

## Entries

Each entry is one line under `## Entries`, its metadata in an HTML comment and its prose after it. The call above writes this entry.

```markdown
- <!-- {"hash": null, "id": null, "path": "../inventory-tracking-with-sqlite", "kind": "root-cause", "status": "current", "date": "2026-12-12", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 412, "words": "the import writes before the lock is taken"}, "task": "a1b2c3d4e5f6", "topic": "imports", "subtopic": [], "codebase": ["src/importer.py", "src/store.py"], "hashes": ["<16 hex>", "<16 hex>"]} --> Imports lost rows because importer.py wrote to the store before store.lock() was held; take the lock first.
```

- `kind`: `root-cause`, why a problem happened; `dead-end`, an approach that failed, why, and what would make it worth trying again; `co-change`, files that must change together though neither imports the other; or `constraint`, a rule the code depends on that it does not state.
- `status`: `current` or `superseded`. Only current entries are sent.
- `source`: the session-log record that shows what was learned, such as the test output that confirmed the cause, cited as for blockers.
- `task`: the id of the task that learned it, from `tasks.py`, or `null`.
- `codebase`: the files the entry is about, relative to the project's folder, each an existing file: at least one, and two or more for `co-change`. The entry is sent when a session touches any of them, so name the files where the knowledge matters.
- `hashes`: the first 16 hexadecimal characters of each file's SHA-256, in the same order, written by the script when the entry is added and when its text or files are updated. Never give or edit them.
- `id`, `path`, `date`, `topic` and `subtopic` work as for blockers.

Write the prose so the line holds the fact itself, not a pointer to it: a later session may get only this line. Name the function, setting or command involved.

## Writing and delivery

Record entries before verifying a task. [`tasks.py`](tasks.md) `verify` takes `debrief`: the ids of the entries the task recorded, each one that a debrief document holds, or one line saying why the task learned nothing about the code that the code does not show. A verify without it is refused.

The [hooks](hooks.md) send the entries, and `verify` finds them, from the debrief documents in `context/`, the folder setup gives the task list and the hooks; with another `context.docs_folder`, setup writes no task list and the hooks find no entries to send. When a session reads or edits a file, in Claude Code with Read, Edit, Write, MultiEdit or NotebookEdit and in Codex with apply_patch, the hook sends the current debrief entries, and the gotcha and blocker entries, whose `codebase` names that file. Each entry is sent once per session and again after a compaction, within 3,000 characters per call; what does not fit goes with the file's next read or edit. A debrief entry whose file has changed since its hash was stamped says so, and the receiving session checks it against the code before relying on it. Codex reads files through its shell, which names no file the hook can rely on, so in Codex entries arrive only with apply_patch.

## Lint

[`custom_lint_debrief.py`](../../scripts/context_management/custom_lint_debrief.py) checks every document whose frontmatter says `Document Type: "debrief"`, with the findings [the blockers lint](blockers.md#lint) reports, and an `entry` finding when `hashes` does not hold one hash for each file or `codebase` names too few files for its kind. Each document's count is `debriefs`. A file changed since its hash was stamped is not a finding; the delivery says it.

```sh
python context/scripts/custom_lint_debrief.py --project-root . --verify-sources
```

Each script has `--self-test --work <approved folder>`, which builds its samples in a temporary folder there.
