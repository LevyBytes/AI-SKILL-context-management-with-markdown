# Gotcha documents

## What the script keeps

A gotcha is when an agent breaks an owner instruction or rule, takes a logical shortcut to avoid an instruction or rule, acts on an unverified assumption, or contradicts its own plan. Record one when the session shows it, so later work can recognize the same mistake and test a way to prevent it, such as a rule, a check or a code change.

[`gotcha.py`](../../scripts/context_management/gotcha.py) writes a project's gotcha documents, one JSON call at a time, so their names, metadata, order and breakouts never depend on a model's judgment. It needs Python 3.12 or newer and only the standard library. Setup creates the home project's `GOTCHA.md` and routes it from the routers with the full command. The examples run from the home project's folder, with the copies of the scripts that setup puts in `context/scripts/`, and they use the same invented second project as [the features manual](features.md), in the folder `inventory-tracking-with-sqlite`.

- The home project is the folder given as `--project-root`. Its main document is `GOTCHA.md` in the context folder, `context` unless `--docs` names another.
- Another project is the root folder of its own repository, outside the home project or inside it. Its main document is `<Noun1>_<Noun2>_<Noun3>_GOTCHA.md` beside `GOTCHA.md`, which routes to it under `## Projects`. The nouns are the first one to three nouns of the folder's name, so `inventory-tracking-with-sqlite` gives `Inventory_Tracking_Sqlite_GOTCHA.md`.
- Every call names its project by a path at or inside the project's folder. The script finds the deepest project that holds the path, so a subfolder or a junction reaches the right project.
- File names use underscores only. Each topic and subtopic is one lowercase word.

Its calls, replies, entries of one line, breakouts and hand edits work as [`features.py`](features.md)'s do; this manual gives what differs for gotchas. It lists nothing and checks nothing beyond the call it receives and the hand edits it records first.

## Calls

Send one JSON object on stdin, or in a file named by `--input`. `--schema` prints every call's fields, with each failure mode's name and category. Every field is required, unknown fields are refused, and text fields are one line without an em dash.

```sh
python context/scripts/gotcha.py --project-root . --input call.json
python context/scripts/gotcha.py --schema
```

The reply and a refusal take the form [the features manual](features.md#calls) gives; follow a refusal's `fix` and send the call again.

- `create` takes `path`: `.` for the home project's `GOTCHA.md`, which must exist before any other project's document. A path below a repository's root is refused, with the root to send instead. When the folder's name gives no noun, or gives nouns another project already uses, the reply asks for `nouns`, one to three words that name the project.
- `add` records one gotcha, with the fields below.
- `update` takes `id` and `set`, which holds one or more of `status`, `priority`, `subtopic`, `failure`, `repeats`, `codebase`, `tests` and `text`. Read the document first to get the entry's id. The other fields stay as recorded, and a new `subtopic` moves the entry to the deepest document of its topics. Rewrite `text` when a fix has been tested, set `status` when the gotcha is solved or deferred, and set `repeats` only to correct the count.
- `repeat` takes `id` and adds one to the entry's `repeats` each time the same mistake happens again, without reading the count first; the reply gives the new count. It leaves `status` as recorded, so a mistake that reopens a solved gotcha also needs an `update`.
- `adopt` records a line added by hand under `## Entries`, as [the features manual](features.md#calls) describes: the line's `text` and every other field `add` takes except `date` and `source`.
- `frontmatter` sets a document's description, named by `topic` and `subtopic`, or `topic: null` for a project's main document, and rewrites the route to it with the same sentence.

```json
{"action": "add", "path": "../inventory-tracking-with-sqlite", "status": "open", "priority": "high",
 "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 951,
 "words": "All importer tests pass."}, "topic": "imports", "subtopic": ["tests"], "failure": ["No or Incomplete Verification"],
 "codebase": ["tests/test_importer.py"], "tests": ["python -m pytest tests/test_importer.py"],
 "text": "The assistant reported the importer tests passing, but the session shows no test run after its last edit; run the tests before reporting them."}
```

## Entries

Each entry is one line under `## Entries`, in the form [the features manual](features.md#entries) gives. The call above writes this entry.

```markdown
- <!-- {"hash": null, "id": null, "path": "../inventory-tracking-with-sqlite", "status": "open", "priority": "high", "date": "2026-11-28", "source": {"log": "/home/user/.claude/projects/example/session.jsonl", "line": 951, "words": "All importer tests pass."}, "topic": "imports", "subtopic": ["tests"], "failure": ["No or Incomplete Verification"], "repeats": 0, "codebase": ["tests/test_importer.py"], "tests": ["python -m pytest tests/test_importer.py"]} --> The assistant reported the importer tests passing, but the session shows no test run after its last edit; run the tests before reporting them.
```

- `id`: the first 12 hexadecimal characters of a SHA-256 over the project path, the source and the prose. It is set when the entry is added and kept through updates, breakouts and hand edits. Adding the same entry twice is refused.
- `path`: the project's folder relative to the home project, `.` for the home project itself.
- `status`: `open`, `solved` or `deferred`. `priority`: `low`, `medium`, `high` or `critical`.
- `date`: the local date of the cited record, which the script checks against the log; for a skill default, the day it is written; for a manual edit, the day the script found it.
- `source`: the session log's absolute path; the line of the record where the mistake shows, usually the assistant's text, sometimes a tool's output or an owner's message; and an exact excerpt of one line of that record's text, at most 200 characters long. The excerpt finds the record again if its line number ever changes, and when the cited line does not hold it, the refusal names the lines that do. A call may give a skill default instead, and the script writes the manual edit form when it records a hand edit, both as [the features manual](features.md#entries) gives them.
- `topic` and `subtopic`: the levels the entry breaks out by, each chosen by meaning. `topic` is one word, and every entry has one. `subtopic` is a list of words, one per level: `[]` while no other entry of the project has the same topic; once two or more share a topic, each names a subtopic. An add that would leave one of them without a subtopic is refused with `subtopic_required`: give the earlier entry its subtopic with `update`, then send the add again.
- `failure`: the failure modes the mistake shows, one or more of the study's names from the list below, written exactly as there, each named once.
- `repeats`: how many times the same mistake happened again after it was recorded; `0` when the entry is added, and `repeat` adds one.
- `codebase`: the related files, relative to the project's folder with forward slashes, each an existing file inside it when the entry is added or updated; `[]` while no file is involved.
- `tests`: commands of one line each that check the fix, `[]` when there are none.

Entries are added at the end in the order they arrive; the script never sorts them by priority.

## Failure modes

The names are those of MAST, the Multi-Agent System Failure Taxonomy of [Why Do Multi-Agent LLM Systems Fail?](https://neurips.cc/virtual/2025/poster/121528) (Cemri et al., NeurIPS 2025), whose Appendix A defines each mode. A mistake by a single agent uses the same names; a mode from Inter-agent misalignment then names a failure between the model and the owner, a tool or another session.

- System design issues: `Disobey Task Specification`, not meeting a task's stated constraints or requirements. `Disobey Role Specification`, acting outside the responsibilities of an assigned role. `Step Repetition`, redoing a step already completed. `Loss of Conversation History`, losing recent context and going back to an earlier state. `Unaware of Termination Conditions`, going on past the point where the work should stop.
- Inter-agent misalignment: `Conversation Reset`, restarting and losing the progress made. `Fail to Ask for Clarification`, acting on unclear or incomplete information instead of asking. `Task Derailment`, drifting from the task's objective. `Information Withholding`, not sharing what others need for their decisions. `Ignored Other Agent's Input`, disregarding another's input or recommendation. `Reasoning-Action Mismatch`, acting differently from the stated reasoning.
- Task verification: `Premature Termination`, ending before the objectives are met. `No or Incomplete Verification`, leaving out or cutting short the check of a result. `Incorrect Verification`, a check that does not test what it claims to.

## Breakouts

No document reaches 100 lines or passes 48,000 characters: the script moves entries into topic and subtopic documents, and refuses with `document_full` or `path_limit`, as [the features manual](features.md#breakouts) describes. A new document's description, which its route repeats, is `Open when an agent breaks an instruction or rule, takes a logical shortcut, acts on an unverified assumption, or contradicts its own plan.` Every other document's description starts `Open when working on <project> <topic> <subtopic> and an agent breaks`, naming the project everywhere but in the home project, so no two routes share a sentence.

## Lint

Hand edits follow [the features manual's rules](features-hand-edits.md#by-hand), and this lint checks them. Each document's count is `gotchas`.

[`custom_lint_gotcha.py`](../../scripts/context_management/custom_lint_gotcha.py) checks every Markdown file in the docs folder whose frontmatter says `Document Type: "gotcha"`, whatever the file is called, and leaves files of other types to their own lints. It reads the documents with the script's own parser and checks.

- It reports `name`, `lines`, `path_limit`, `text`, `frontmatter`, `entry` (an unknown or repeated failure mode among them), `entry_path`, `placement`, `subtopic` for a shared topic without a subtopic, `duplicate_id`, `route` and `route_trigger` findings, and a `codebase` finding for a related file that has moved or gone since the entry named it.
- It also reports the `edited`, `count` and `unrecorded` findings that [the features manual](features-hand-edits.md#lint) describes.
- Each finding is one `FAILED` line, followed by a `SUMMARY`, and the lint exits with status 1 when it finds anything.

`--verify-sources` checks each source against its log, and the session log copies, as [the features manual](features-hand-edits.md#lint) describes.

```sh
python context/scripts/custom_lint_gotcha.py --project-root . --verify-sources
```

Each script has `--self-test --work <approved folder>`, which builds its samples in a temporary folder there.

## Related studies

These studies informed this feature's development:

- Mert Cemri, Melissa Pan, Shuyi Yang, Lakshya A Agrawal, Bhavya Chopra, Rishabh Tiwari, Kurt Keutzer, Aditya Parameswaran, Dan Klein, Kannan Ramchandran, Matei Zaharia, Joseph Gonzalez, and Ion Gabriel Stoica. 2025. Why Do Multi-Agent LLM Systems Fail? In *Advances in Neural Information Processing Systems 38 (NeurIPS 2025), Datasets and Benchmarks Track*. [https://neurips.cc/virtual/2025/poster/121528](https://neurips.cc/virtual/2025/poster/121528). Fourteen failure modes were found by grounded theory in 150 traces from five frameworks, with annotator agreement of kappa 0.88, then applied to 1,642 traces by a model judge at 94% accuracy. Multi-agent systems and older models; it has no mode for scope overreach or a false claim of completion. This is why `failure` takes its mode names.
- Ningzhi Tang, Chaoran Chen, Gelei Xu, Yiyu Shi, Yu Huang, Collin McMillan, Tao Dong, and Toby Jia-Jun Li. 2026. How Coding Agents Fail Their Users: A Large-Scale Analysis of Developer-Agent Misalignment in 20,574 Real-World Sessions. In *Proceedings of the 2026 Conference on Empirical Methods in Natural Language Processing (EMNLP 2026)*. [https://doi.org/10.18653/2026.emnlp-main.1011](https://doi.org/10.18653/2026.emnlp-main.1011). Across 20,574 real sessions, a session with a misalignment raised the chance of one in the next session from 0.336 to 0.519, and violations of the developer's constraints were 38.33% of episodes. The episodes were found and labeled by a model pipeline. This is why an entry counts its `repeats`.
- Yujun Zhou, Kehan Guo, Haomin Zhuang, Xiangqi Wang, Yue Huang, Zhenwen Liang, Pin-Yu Chen, Tian Gao, Nuno Moniz, Nitesh V. Chawla, and Xiangliang Zhang. 2026. TellOnce: Correcting Coding Agents Once, Improving Their Future Actions. *arXiv preprint* arXiv:2606.13174. [https://arxiv.org/abs/2606.13174](https://arxiv.org/abs/2606.13174). Rules given as text reached 54% to 55% compliance, and the same rules scoped with their conditions and a check 70.1%; checks cut violations a further 15 to 16 points. Simulated users. This is why a gotcha is a step toward a rule or a check, not only a record.
- Aditya Aggarwal and Nahid Farhady Ghalaty. 2026. Self-Improving AI Coding Agents Through Accumulated Behavioral Rules: A Closed-Loop Framework. *arXiv preprint* arXiv:2607.13091. [https://arxiv.org/abs/2607.13091](https://arxiv.org/abs/2607.13091). Each accepted review comment became a rule citing where it came from, and across 9 error classes and 74 later exposures none recurred. One team over 11 sessions. This is why each entry cites the record where the mistake shows.
