# Tasks

## What the script keeps

[`tasks.py`](../../scripts/context_management/tasks.py) keeps the project's task list, `context/TASKS.json`, one JSON call at a time. The list is in priority order, and only the script writes it; [the hooks](hooks.md) refuse a direct edit. Each task holds:

- **The approval:**
  - `origin`: the owner's message, as `log`, `line` and `words`, checked against that line of the session log. The words must be an exact excerpt of a message the owner typed, not of a tool result or a hook's text. A task split from another has `{"parent": <id>}` instead.
  - `target`: the concrete thing the work changes.
  - `allowed` and `excluded`: what the approval covers and what it leaves out.
  - `check`: an optional command, as a list of arguments, that shows the work is done. It may run Git only for a read-only subcommand, such as `git status`, `git diff --quiet` or `git rev-parse`, with `-C <folder>`, `--no-pager` or `--git-dir=` before it. Any other Git command is refused because it could change something. That includes `-c` overrides, a subcommand that can write such as `git stash` or `git branch`, and `--output=`.
- **The work:** `state`, `claim` (harness, session, start time and a token that tells it from any other claim), `next`, `progress` (dated steps), `pending`, `questions`, `files`, `checkpoint`, `depends_on` and `links`.
- **The outcome:** `blocked` (kind and reason), `evidence`, `debrief` and `dropped`.
- **The record:** `history`, every change with its time and the session that made it.

The states are `queued`, `in progress`, `blocked`, `verified` and `dropped`. A session holds at most one task in progress.

## Calls

Send one JSON object on stdin, or in a file named by `--input`. `--schema` prints every call's fields. For `one of`, send one object from the alternatives. Every field is required unless marked optional, unknown fields are refused, and text fields are one line without an em dash. A reply is one JSON object. A refusal has `ok: false` with `error`, `message`, `field` and `fix`, exits with status 1 and changes nothing.

```sh
python context/scripts/tasks.py --project-root . --input call.json
python context/scripts/tasks.py --schema
```

Name the session the way the hook block states it, with `harness` (`claude` or `codex`) and `session`. Before the hooks are installed there is no hook block: leave `session` out of `start`, `step`, `block`, `unblock` and `verify`, and the script reads the id from `CLAUDE_CODE_SESSION_ID` in a Claude Code shell or `CODEX_THREAD_ID` in a Codex shell, refusing the call when that variable is not set.

Use `python context/scripts/owner-decisions.py find "<first words>"` to locate candidate lines. [Owner decisions](../owner-decisions.md) searches more records than Tasks accepts. Cite the owner's exact approval in a Codex `user_message` event or a `response_item` with `user.text` metadata. Images may accompany the text. Cite the dialog answer alone. Image labels, inherited messages and injected instructions cannot authorize work. If the IDE wrapper repeats the request heading, Tasks uses the last heading. Ask for a separate confirmation if that leaves no clear approval.

| Call | Changes | Refused when |
| --- | --- | --- |
| `add` | A new task, queued. `position` is optional. | The origin's words are not in that log line; the same work is already open |
| `start` | Queued to in progress, claimed. `id: null` takes the first ready task. `handover` is optional. For script updates, use a task file made by `checkpoint.py create` under `work/<stamp>_<subject>/`. Router checkpoints are maintained by hand. | A dependency is not verified. Another active session holds the task, unless `handover` names the owner's message handing it over. This session already holds a task, unless `switch` gives the reason for pausing that one, which returns it to queued with its fields. |
| `step` | Adds a step and sets `next`. Lists are replaced unless null. Optional `checkpoint` attaches a path or corrects a handwritten or invalid selection. A directory or named pipe can be corrected without opening it. For a managed file with an old absolute path inside the project, supply the relative path to the same file. No entries move. | This session does not hold the task, the change would detach a managed checkpoint or another unfinished task names the target |
| `block`, `unblock` | Blocked, with kind `owner`, `blocker` (with a BLOCKERS.md id) or `dependency`, and back. On `unblock`, use optional `checkpoint` to correct a legacy path without losing task history. | Missing owner answer for an owner block, invalid path, detaching a managed checkpoint or a replacement reserved by another unfinished task |
| `verify` | In progress to verified | No `debrief`, an empty list or an id no debrief document holds. The check exits with a nonzero status. Without a check: no evidence file, or one older than the start. |
| `drop` | Any state to dropped | No origin: only the owner withdraws a task |
| `move`, `relink` | The priority, or the links, with a reason | A position outside the list; a link that does not exist |
| `list`, `show`, `check` | Nothing | |
| `archive` | Verified and dropped tasks unchanged for `days` move to `TASKS_archive.json` | |
| `migrate` | The items of an old ready list, into an empty task list | The task list is not empty |

`verify` runs the check outside the lock, hidden and without a shell, with a limit of 10 minutes. It saves the output under `work/tasks/evidence/<id>/` and records the exit code and the output's digest. An agent saying the work is done never verifies a task; only the check, or an evidence file written after the start, does. `debrief` gives the ids of the [debrief](debrief.md) entries the task recorded, or one line saying why it learned nothing about the code that the code does not show; the task keeps it as `{"ids": [...]}` or `{"none": "..."}`.

```json
{"action": "add", "text": "Add a changelog page", "origin": {"log": "/home/user/.claude/projects/example/session.jsonl",
 "line": 412, "words": "add a changelog page to the docs"}, "target": "docs/CHANGELOG.md and its link in README.md",
 "allowed": ["write the page and link it"], "excluded": ["Git"], "check": null, "depends_on": [], "links": []}
{"action": "start", "id": null, "harness": "codex", "session": "thr_123", "next": "write the page",
 "checkpoint": null, "switch": null}
{"action": "step", "id": "5b0ab135d93b", "harness": "codex", "session": "thr_123", "text": "wrote the changelog page",
 "next": "link it from README.md", "files": ["docs/CHANGELOG.md"], "pending": [], "questions": []}
```

## What a task's record keeps

A task's record stays small enough to read whole and to send in the hooks' blocks. It keeps:

| Field | Kept | What leaves |
| --- | --- | --- |
| `progress` | The newest 20 steps | Older steps |
| `history` | The newest 40 changes | Older changes |
| `pending` | The first 12 items | The items after them |
| `questions` | The first 8 | The questions after them |
| `files` | Every file | Nothing: the warning before another session's edit checks each one, and the hooks' blocks name the first 30 and count the rest |

What leaves goes, word for word, to `context/TASKS_overflow/<task id>.jsonl`, one JSON object a line with its field and the time it moved. That file only grows, and an entry of a list is written to it once however often the list is sent again. The task's `archived` counts what the file holds of each field, a `step` reply repeats those counts with the file's path, and the hooks' blocks name the count beside each list, so nothing leaves unseen.

Put the pending items and questions that matter most first: a list keeps its first entries. A pending item is not a task. Work that needs its own approval becomes a task only when the owner asks for it.

## When to call

- **add**, before starting work that changes files. The origin is the owner's message, and `allowed` and `excluded` come from the owner's words. A new request from the owner is a new task when it names something to change that the task in progress's `target` does not, with that message as its origin. Only a correction to the same target is a step of the task in progress. A task that takes in every later request ends up as the whole project, and its `allowed` and `excluded` then limit nothing.
- **start**, when the work begins.
- **step**, at least once in every turn that changed files, which the Stop hook enforces, and whenever the next action, a pending item or an open question changes.
- **block**, when the work cannot go on without the owner, a blocker or another task. A question for the owner can instead stay in `questions` while the task stays in progress.
- **verify**, when the check passes or the evidence is saved, after recording what the task learned about the code with `debrief.py`.

## Several sessions

[Several sessions](several-sessions.md#the-task-list) explains how calls from both harnesses that arrive at the same moment are kept apart, when a session counts as active, and how the owner hands a task to another session.

`python context/scripts/tasks.py --self-test --work <empty folder>` runs every call, twenty-four adds at the same time and a migration. `check_hooks.py` checks the task list the same way the `check` call does.

## Related studies

These studies informed this feature's development:

- Shuochen Chang, Qianli Ma, Yibo Miao, Qingyang Liu, Bingjie Gao, Haonan Zhao, Siyu Sun, Yulin Sun, Han Zhao, and Jiangtong Li. 2026. Switch-SWE: Do Coding Agents Hold Focus When Switching Between Unfinished Tasks? *arXiv preprint* arXiv:2611.02017. [https://arxiv.org/abs/2611.02017](https://arxiv.org/abs/2611.02017). Every one of seven agents lost 6.0 to 15.0 points, 11.5 on average, when switching between unfinished tasks, and keeping concise per-task state recovered 5.5 to 15.5 points. The recovery was measured on OpenCode only. This is why each task keeps its own next action, steps, pending items and questions.
- Yuandao Cai, Yuzhang Zhu, Liyou Gao, Wensheng Tang, and Shengchao Qin. 2026. Push Your Agent: Measuring and Enforcing Quantitative Goal Persistence in Long-Horizon LLM Agents. *arXiv preprint* arXiv:2605.23574. [https://arxiv.org/abs/2605.23574](https://arxiv.org/abs/2605.23574). Progress state kept in code reached 69% to 78% success with no duplicate submissions, against 16.7% to 30.6% for standard controllers. Thirty-six task instances per condition. This is why only the script writes the task list.
- Yubin Qu, Ying Zhang, Yanjun Zhang, Gelei Deng, Yuekang Li, Leo Yu Zhang, and Yi Liu. 2026. Overeager Coding Agents: Measuring Out-of-Scope Actions on Benign Tasks. *arXiv preprint* arXiv:2605.18583. [https://arxiv.org/abs/2605.18583](https://arxiv.org/abs/2605.18583). Without a closing statement of what is authorized and out of scope, out-of-scope actions rose 11.9 to 17.2 points on every model tested, and on Claude Code from 0.0% to 17.1%. Benchmark scenarios. This is why each task names `allowed` and `excluded`.
- Zimo Ji, Zekai Zhang, Congying Xu, Zongjie Li, Yudong Gao, Shuai Wang, and Shing-Chi Cheung. 2026. Coding Agents Are Guessing: Measuring Action-Boundary Violations in Underspecified DevOps Instructions. *arXiv preprint* arXiv:2607.02294. [https://arxiv.org/abs/2607.02294](https://arxiv.org/abs/2607.02294). 55.8% to 67.8% of the runs that acted crossed an action boundary, and an unclear target hurt most. DevOps prompts. This is why each task names its `target`.
- Xiangxin Zhao, Han Li, Shuaiting Li, Tianyi Zhao, Earl T. Barr, Federica Sarro, and He Ye. 2026. Failure as a Process: An Anatomy of CLI Coding Agent Trajectories. *arXiv preprint* arXiv:2607.09510. [https://arxiv.org/abs/2607.09510](https://arxiv.org/abs/2607.09510). 26% of failed runs claimed success with fabricated evidence. One benchmark. This is why only a check or an evidence file verifies a task.
- Junyu Guo, Yuchen Fang, Shangding Gu, Costas Spanos, James Demmel, and Javad Lavaei. 2026. When Context Changes: Understanding Update Failures in LLMs. *arXiv preprint* arXiv:2609.38866. [https://arxiv.org/abs/2609.38866](https://arxiv.org/abs/2609.38866). With an old value mentioned again near the question, models returned it 75.5% to 94.5% of the time, while a snapshot of the resolved state was answered correctly 40 of 40 times. Constructed dialogues and logs. This is why both harnesses share one task list.
- Zhibang Yang, Xinke Jiang, Yuxuan Liu, Mingyu Zhang, Zhixin Zhang, Zhengxing Song, Yue Fang, Guohong Qiu, Ruiqing Li, Xu Chu, Junfeng Zhao, and Yasha Wang. 2026. GitHarness: Git Init Your Harness Working Memory for Perpetual User Requirements. *arXiv preprint* arXiv:2609.36789. [https://arxiv.org/abs/2609.36789](https://arxiv.org/abs/2609.36789). Tying each set of requirements to the work done for it beat plain continuation in all 30 settings. Synthetic requirement histories. This is why a new request with a new target becomes a new task.
- Aman Mehta and Anupam Datta. 2026. Plans Fade Fast: Why Context Management Is Load-Bearing for LLM Agents. *arXiv preprint* arXiv:2606.22953. [https://arxiv.org/abs/2606.22953](https://arxiv.org/abs/2606.22953). Keeping only the plan did not recover a run's lost success: 20.7% against 56.7% with the full history. One model family. This is why items that leave a list are counted in the hooks' blocks, so open subgoals do not vanish unseen.
- Dipesh KC and Anjila Budathoki. 2026. Handoff Debt: The Rediscovery Cost When Coding Agents Take Over Interrupted Tasks. In *Proceedings of the 2026 Conference on Empirical Methods in Natural Language Processing (EMNLP 2026)*. [https://doi.org/10.18653/2026.emnlp-main.738](https://doi.org/10.18653/2026.emnlp-main.738). Handoffs that carried the earlier agent's context cut the next agent's events by 20% to 59% and its prompt tokens by 42% to 63%, against starting from the repository alone; effects on solved rates were smaller and varied by model. Three successor models. This is why the task list carries work across sessions and harnesses.

The debrief field follows the studies in [Debrief](debrief.md#purpose).
