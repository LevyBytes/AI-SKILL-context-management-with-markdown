# Checkpoint

## What the script keeps

[`checkpoint.py`](../../scripts/context_management/checkpoint.py) keeps a task's checkpoint, a file its `create` call makes, as single dated entries, one JSON call at a time. The file is never rewritten as prose, and nothing is appended to it by hand. It stays within 6,000 characters, so [the hooks](hooks.md) can send all of it in one block after a compaction, and recovery does not wait for the agent to open a file.

The checkpoint setup writes for each router, which the router's Resume State links, is hand-written: edit it by hand. checkpoint.py does not keep it, and refuses a call on it, or on any checkpoint its `create` did not make, with `hand_written` and the file left as it is.

The task's own record already holds its approval, its next action, its pending items, its open questions and its files ([tasks](tasks.md)). The checkpoint holds what the task record lacks:

| Kind | Section | Holds | Entries |
| --- | --- | --- | --- |
| `objective` | Objective | What the work is for, in one line | One; a new one takes its place |
| `constraint` | Constraints and approvals | A limit or approval for this task, with the owner's message it came from | Many |
| `subgoal` | Unresolved subgoals | Work still open that the next action does not name | Many |
| `command` | First safe command | The exact command to run first on resuming, or that there is none | One |
| `process` | Running processes | A process this session started that is still running | Many |
| `observation` | Recent observations | What a command, test or file showed | Many |
| `verified` | Verified facts | A fact checked against the current files or state, with how | Many |
| `tentative` | Tentative facts | A belief not yet checked | Many |
| `dead_end` | Dead ends | An approach that failed, and why, so it is not tried again | Many |
| `check` | Checks by result | A check and whether it passed, failed, was skipped or was not run | Many |
| `reopen` | Paths to reopen | A source or evidence path the next action needs | Many |

The first five kinds steer the work. The other six record what was seen.

## Calls

Send one JSON object on stdin, or in a file named by `--input`. `--schema` prints every call's fields. Text is one line of at most 400 characters, without an em dash. A refusal has `ok: false` with `error`, `message`, `field` and `fix`, exits with status 1 and changes nothing.

```sh
python context/scripts/checkpoint.py --project-root . --input call.json
python context/scripts/checkpoint.py --schema
```

| Call | Changes | Refused when |
| --- | --- | --- |
| `create` | A new, empty checkpoint at `file` | The file exists, or the path is outside the project, does not end `.md` or ends `_archive.md`, the name of a checkpoint's archive |
| `add` | One entry of `kind`. For `objective` and `command` it takes the place of the entry there. | The file would pass its budget with only steering entries in it |
| `supersede` | The entry `id` gets new text, a new id and a new time | No entry has that id |
| `resolve` | The entry `id` leaves the checkpoint, with a `reason` | No entry has that id |
| `show`, `check` | Nothing. `check` fails on a hand edit, a file over its budget, or two entries where one is allowed. | |

`add`, `supersede` and `resolve` name the caller with `harness` and `session`, as `tasks.py` calls do; `session` may be null in the harness's own shell. When a task in progress names the file as its checkpoint, only the session holding that task may change it, and any other session's call is refused with `not_claimed`. Any session may send `show` and `check`. A name that reaches the same file, through a link or a second hard link, counts as the same checkpoint each time a task starts or unblocks, a call writes, or the hooks send it; a write through such a name is refused with the task's own path to use, since it would replace only that name; the hooks send a checkpoint that two sessions' tasks reach to neither, and say which task shares it.

```json
{"action": "create", "file": "work/202601010900_changelog/checkpoint.md"}
{"action": "add", "file": "work/202601010900_changelog/checkpoint.md", "harness": "claude", "session": null,
 "kind": "dead_end", "text": "Generating the page from the commit log lost the breaking-change notes; write it by hand"}
{"action": "resolve", "file": "work/202601010900_changelog/checkpoint.md", "harness": "claude", "session": null,
 "id": "5b0ab135", "reason": "linked from README.md"}
```

## The budget and the archive

Nothing is deleted. An entry that leaves the checkpoint goes, word for word, to `<name>_archive.md` beside it, with its kind, the time it left and why: superseded by another entry, resolved with a reason, or moved to make room. The archive is written whole beside itself and then swapped in, so a failed write never leaves part of a row; it keeps every entry that left. A move whose checkpoint write failed leaves a row for an entry still in the checkpoint: the next write of that checkpoint removes it, whatever that write changes, and a retried move replaces it, so the archive names only moves that took effect. Its last line is never dropped, even without a final newline. The hooks never send it.

When an add would take the file past its budget, the oldest entries that record what was seen move to the archive until it fits, and the reply lists their ids in `archived_for_room`. Steering entries are never moved to make room. When they alone fill the file the add is refused: supersede one with shorter text, or resolve one that no longer applies.

A file that holds a line the script did not write, such as a dated section added by hand, fails `check`, and every write is refused until the line is removed. Keep the line's text, delete the line, then send the text with `add` as an entry, so nothing written by hand is lost. This is what keeps a checkpoint from growing by appended sections.

## When to call

- **create**, when a task starts, and name the file in the task's `checkpoint` field with `tasks.py start`.
- **add**, when something is learned that the next session would need: a constraint the owner gave for this task, a dead end, a fact and whether it was checked, a check's result, a process started.
- **supersede**, when an entry is no longer exactly true. Do not add a second entry beside a stale one.
- **resolve**, when a subgoal is done, a process has ended or a constraint is lifted.

`python context/scripts/checkpoint.py --self-test --work <empty folder>` runs every call, the budget, the archive and the hand-edit check.

## Related studies

These studies informed this feature's development:

- Dylan Zhang, Yanshan Lin, Zhengkun Wu, Yihang Sun, Bingxuan Li, Dianqi Li, and Hao Peng. 2026. Useful Memories Become Faulty When Continuously Updated by LLMs. *arXiv preprint* arXiv:2605.12978. [https://arxiv.org/abs/2605.12978](https://arxiv.org/abs/2605.12978). Accuracy was 43.2% when memory was rewritten in place, 50.0% when it was only appended to, and 64.0% when entries were added and deleted but never rewritten. Benchmarks of consolidated agent memory, not checkpoints. This is why entries are added and superseded one at a time and the file is never rewritten as prose.
- Qizheng Zhang, Changran Hu, Shubhangi Upasani, Boyuan Ma, Fenglu Hong, Vamsidhar Kamanuru, Jay Rainton, Chen Wu, Mengmeng Ji, Hanchen Li, Urmish Thakker, James Zou, and Kunle Olukotun. 2026. Agentic Context Engineering: Evolving Contexts for Self-Improving Language Models. In *The Fourteenth International Conference on Learning Representations (ICLR 2026)*. [https://iclr.cc/virtual/2026/poster/10008343](https://iclr.cc/virtual/2026/poster/10008343). One full rewrite shrank a context from 18,282 tokens to 122 and its accuracy from 66.7 to 57.1, below no adaptation at all, while small itemized entries merged by code gained 10.6% on AppWorld. Without reliable feedback the method degraded. This is why a script writes the entries, not the agent's prose.
- Aman Mehta and Anupam Datta. 2026. Plans Fade Fast: Why Context Management Is Load-Bearing for LLM Agents. *arXiv preprint* arXiv:2606.22953. [https://arxiv.org/abs/2606.22953](https://arxiv.org/abs/2606.22953). Runs succeeded 56.7% of the time with the full history, 22.0% with plain eviction and 20.7% with only the plan kept. One model family, in a descriptive test. This is why the checkpoint keeps constraints, observations and unresolved subgoals, not only a plan.
- Jiayi Chen, Lizhe Chen, Yujia Chen, Shihan Dou, Ming Zhang, Chendi Ge, Shiguang Ni, Tao Gui, Qi Zhang, Xuanjing Huang, and Maxm Pan. 2026. CompAct-Bench: A Benchmark for Working-Context Compaction in Long-Horizon Agent Tasks. *arXiv preprint* arXiv:2611.25673. [https://arxiv.org/abs/2611.25673](https://arxiv.org/abs/2611.25673). Tasks that had always succeeded averaged 56.7% after compaction; dropped progress led the agent to redo finished work, 18.2 more points of it after a critical omission, and a tentative finding recorded as settled led it to act on that finding. Summaries were cut to 10% of the history, one per case. This is why dead ends, verified facts and tentative facts are kinds of their own.
- Xiangxin Zhao, Han Li, Shuaiting Li, Tianyi Zhao, Earl T. Barr, Federica Sarro, and He Ye. 2026. Failure as a Process: An Anatomy of CLI Coding Agent Trajectories. *arXiv preprint* arXiv:2607.09510. [https://arxiv.org/abs/2607.09510](https://arxiv.org/abs/2607.09510). 57.9% of the decisive errors in 1,184 failed runs were mistaken beliefs, and 30.7% were acting on an unverified assumption. One benchmark, observational. This is why a verified fact says how it was checked and a tentative one is marked as such.
- Adarsh Srivastava. 2026. You Don't Need Long Context, You Need the Record. *arXiv preprint* arXiv:2611.39334. [https://arxiv.org/abs/2611.39334](https://arxiv.org/abs/2611.39334). A running note kept during the session gave first-action scores of 97% to 100% after a compaction, against 95% for the harness's own compaction. Four engineers' sessions. This is why the checkpoint is kept during the work and sent whole after a compaction.
