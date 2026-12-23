# Refused tool calls

Open when a `[context hooks]` refusal of a tool call needs explaining: the call held once after a compaction, or a shell command refused for a heredoc or for a Git or gh command that changes something. [Hooks](hooks.md) lists every event the hook script answers.

## The held call

A compaction usually falls in the middle of a turn, and the harness tells the model to resume directly from its summary. The blocks sent at that moment can go unread. So in Claude Code the first call after a compaction that is not a read is refused once:

- **What is held.** Any tool except the ones that only read or look up: Read, Grep, Glob, LS, NotebookRead and ToolSearch. Edits, shell commands and MCP tools are held. A session with no task in progress is not held.
- **What the refusal says.** That the call is held, not forbidden, and passes when sent again; that no model wrote the text; that a summary only locates evidence. Then this session's task with its constraints, the owner's rules and the checkpoint, in that order, within 14,400 characters, a size measured to reach the model whole. When they do not all fit, the text is cut at a line and says so, so the checkpoint is cut before a constraint. The constraints and the checkpoint come from one read of the task list; when the session's task changes while the text is built, that call is not held and the next one is.
- **Other calls while the hold is open.** The calls of one message reach the hooks seconds apart, so no time window can tell a parallel call from a later one. While a hold is open, each other call that is not a read is refused once, with one line that points to the held call's refusal for the task and its constraints. A copy of a refused call is told apart by the transcript: one in the same assistant message as the refused call is refused again, since the model has not seen the refusal yet.
- **Once.** The hold ends when any refused call is sent again in a later message, which then passes; after 14 such refusals; or with the owner's next prompt. When the session's task changed since the hold, the call that comes back is held again with the new task's state instead. Nothing more is held until the next compaction.
- **The record.** The session's state keeps each held call under `gate_firings`: the tool, the size sent, the other calls refused while the hold was open with the seconds since it began, the next call, the refused call that came back, and what ended the hold. This shows what the session did with the state.
- **Failure.** An error in the held call or the reminder lets the call through and is written to `runs.log` beside the run's result.
- **Codex.** The held call is off for Codex until its hooks are shown to fire in the project and a refusal's reason is shown to reach its model.

## Git and gh commands

Agents may run only the Git and gh commands that read. The owner runs the rest, so the refusal tells the agent to give the owner the exact command. [`git_guard.py`](../../scripts/context_management/git_guard.py) decides, in Claude Code's Bash, PowerShell and Monitor tools and in Codex's shell:

- **Git** passes when its subcommand is on the read-only list a task's `check` uses, such as `status`, `diff`, `log`, `show`, `rev-parse`, `ls-files` and `for-each-ref`. Every other subcommand is refused, so one that nobody thought of is refused too.
- **Refused though it may only list.** `git branch`, `git remote`, `git tag`, `git config`, `git stash` and `git fetch` are refused in every form, because the same subcommands also change things. Use `git status -sb` for the branch and `git for-each-ref` for branches and tags.
- **gh** passes for `list`, `view`, `status`, `diff`, `checks` and `watch` on a group such as `pr` or `issue`, for `gh search` and `gh status`, and for `gh api` when it sends a GET. Creating, editing, merging, closing, commenting and checking out are refused.
- **How a command is read.** Chained commands, subshells, substitutions, loops, wrappers such as `xargs`, and text given to another shell, such as `bash -c "..."`, are all read. When one command in a call is refused, nothing in that call runs. Text that only mentions Git, in quotes or a comment, passes.
- **What it cannot see.** A script or inline code can run Git after it starts, and the command line does not show it. The universal rule against changing Git, directly or through a script, covers that.

The blocks are on unless the project turns them off, as [Git blocks](../git-blocks.md) explains.

## Heredocs

Heredocs are refused because the shell can change the text they carry: Git Bash, for one, can turn a double backslash into a single one even inside a quoted heredoc, and the script still runs, wrong. The refusal tells the agent to write the script or text to a file with its edit tool, the Write tool in Claude Code and apply_patch in Codex, and run it by its path.

PreToolUse reads a shell command only to refuse a heredoc or a Git or gh command that changes something. PostToolUse does not record the paths a shell command changes, because they cannot be read reliably. Edits made through a shell reach Stop only through a later write with an edit tool, and a task's check covers the result.

## Related studies

These studies informed this feature's development:

- Yisen Xu, Chenglin Li, Zehao Wang, Jinqiu Yang, and Tse-Hsun Chen. 2026. Preventing Premature Commitment in Coding Agents with an Evidence-Conditioned Execution Layer. *arXiv preprint* arXiv:2607.28815. [https://arxiv.org/abs/2607.28815](https://arxiv.org/abs/2607.28815). A layer that postpones an edit until the agent's own trajectory shows the evidence it needs raised Pass@1 by 4.8 to 11.8 points on all 500 SWE-bench Verified tasks, inside Codex CLI too, with 1.4% to 12.1% fewer tokens, and its structured conditions beat the same content written as a summary. Two models and two scaffolds. This is why the first call that is not a read waits until the state has been sent, judged by the hook and not by the agent's word.
- Yuandao Cai, Yuzhang Zhu, Liyou Gao, Wensheng Tang, and Shengchao Qin. 2026. Push Your Agent: Measuring and Enforcing Quantitative Goal Persistence in Long-Horizon LLM Agents. *arXiv preprint* arXiv:2605.23574. [https://arxiv.org/abs/2605.23574](https://arxiv.org/abs/2605.23574). Standard and completion-gated controllers completed no task in the work-unit setting, where a controller that tracked and returned the remaining work reached 25% to 50%. Thirty-six task instances per condition, with an external verifier. This is why the refusal carries the task, its constraints and the checkpoint instead of only refusing.
- Akshey Sigdel and Rista Baral. 2026. Guardrails as Infrastructure: Policy-First Control for Tool-Orchestrated Workflows. *arXiv preprint* arXiv:2603.18059. [https://arxiv.org/abs/2603.18059](https://arxiv.org/abs/2603.18059). Stricter policy packs raised violation prevention from 0.000 to 0.681 while task success fell from 0.356 to 0.067. 225 replayed runs. This is why one call is held once after a compaction, not every call.
- M. Danish Lim, I. Danial Bin Sharudin, Wen Han Chen, Cedric Lim, and Laura Wynter. 2026. Declarative Skills for AI Agents in Knowledge-Grounded Tool-Use Workflows. *arXiv preprint* arXiv:2606.06923. [https://arxiv.org/abs/2606.06923](https://arxiv.org/abs/2606.06923). Binding a precondition to the write tools themselves gave 0 unauthorized writes in 467 with task success kept, while the same gate in a routing layer could be bypassed. One benchmark domain. This is why the hold sits at the tool call, in PreToolUse.
- Zeming Fei, Hongming Fei, Yi Xu, Xiaoyang Wang, and Ying Zhang. 2026. LLM Agent Authorization Across Context Compaction. *arXiv preprint* arXiv:2611.32194. [https://arxiv.org/abs/2611.32194](https://arxiv.org/abs/2611.32194). At all 1,108 automatic compactions recorded in Claude Code and Codex, the summary was inserted as a user message. The study is about authorization, tested on replayed sessions. This is why the state comes from the hook and the refusal says a summary only locates evidence.
- Adarsh Srivastava. 2026. You Don't Need Long Context, You Need the Record. *arXiv preprint* arXiv:2611.39334. [https://arxiv.org/abs/2611.39334](https://arxiv.org/abs/2611.39334). Without a standing rule to search, agents holding a summary made no search for 48% to 89% of questions about earlier work, and Claude Code's compactions kept commands, errors and numbers in 0% to 4% of cases. Four engineers' sessions. This is why the hold puts the state in front of the agent instead of waiting for it to look.
