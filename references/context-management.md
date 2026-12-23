# Context management

Open when setting up or repairing the project context that Claude Code, Codex and the people maintaining the project share.

## One place for each kind of fact

Keep each kind of fact in one document and route to it, instead of copying the detail into every provider's file.

A workable split keeps apart the project's stable purpose and boundaries, the current objectives, documents that each cover one subject, the owner's rules, one current checkpoint, and the detailed evidence of each task.

Names such as `PROJECT_BRIEF.md`, `OWNER_DECISIONS.md` and `CHECKPOINT_CLAUDE.md` are suggestions; declare the actual paths in the setup manifest. The names of the definition, universal rule, feature, blocker, gotcha, debrief and vulnerability documents are fixed, as [Main documents](#main-documents) gives them.

Keep plans, command output, test samples and recovery material in the evidence folder the project declares, not in the router that every session loads.

## Routers

Write each route as a line that says when to open the target and what it holds.

Keep the shared context free of anything specific to one provider, and add a short route for Claude or Codex only where the two really differ.

Give `AGENTS.md` and `CLAUDE.md` the same second level sections in the same order. Every section except the harness sections is shared and stays the same in both files. Each harness owns its Current Objectives and Resume State and updates only its own, so one agent's handoff never overwrites the other's. `GEMINI.md` imports the shared sections from `AGENTS.md` and holds only Gemini's own. When the owner wants each agent to have a different context, [separate the routers](routers-and-rules.md#shared-or-separate-contexts) instead. Declare that split in `context.router_parity`, and give each router its own checkpoint in `context.checkpoints`; two routers that share one checkpoint file fail validation.

Set `context.router_ownership` to `generated` or `hand-maintained`. A generated router needs `context.router_source`: edit that source and run the workflow that generates the router, and never edit the generated file itself. A router kept by hand keeps `context.router_source` null; edit it under the repository's own instructions, and keep its links and the statements of what each document holds current.

Start a router kept by hand from [the router template](../assets/context-router.md.template). A router holds routes, never rules, apart from the rule on documentation and code that [the routers' first section](routers-and-rules.md#what-the-routers-and-rules-hold) carries. Its Context Documents section is filled in by setup:

- `__TREE_ROUTES__` becomes the routes to `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md`, `DEBRIEF.md` and `VULNERABILITIES.md`, in that order, each with the command that runs its script.
- The decision record's route follows, from `__DECISIONS_LABEL__` and `__DECISIONS_PATH__`.
- `__TASK_ROUTES__` ends the section with the routes to the task list and the hooks manual, each with its command, when the context folder is `context`; otherwise it is dropped.

Under Document Triggers, `__TOOLS_LABEL__` and `__TOOLS_PATH__` become the declared `context.documents.tools`. The owner's rules for every project go in `UNIVERSAL.md` from [the universal rule defaults](../assets/universal-defaults.md), as [Initialization](initialization.md#what-the-routers-and-rules-hold) describes, and each document type's rule there names its manual in `context/manuals/` and its script in `context/scripts/`. Start the brief from [the project brief template](../assets/project-brief.md.template).

## Main documents

Each project keeps seven sets of documents in its context folder (`context.docs_folder` in the manifest, `context` in the templates), starting from `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md`, `DEBRIEF.md` and `VULNERABILITIES.md`, which setup creates and the routers route to.

- [`features.py`](context_management/features.md), [`blockers.py`](context_management/blockers.md), [`gotcha.py`](context_management/gotcha.md) and [`vulnerabilities.py`](context_management/vulnerabilities.md) write each entry from one JSON call, with its status, priority, source record and tests. They keep every document under 100 lines and within 48,000 characters by moving entries into topic and subtopic documents, and give each other repository its own document, such as `<Noun1>_<Noun2>_<Noun3>_FEATURES.md`, routed from the home document.
- [`debrief.py`](context_management/debrief.md) writes what a finished task learned about the code the same way, with its kind, its source record and the files it is about, and, when `context.docs_folder` is `context`, the one folder the hooks and `tasks.py` read, the hooks send each entry when a session reads or edits one of those files.
- [`universal.py`](context_management/universal.md) writes the universal rules, which apply to all work in every project, each with its strength, type, tags, lint and the owner's message it came from. [`definitions.py`](context_management/definitions.md) writes the definitions, each giving one term one meaning. Both break out by topic the same way, and their documents name no project.

Each manual gives the file names and fields, and each script's lint checks hand edits; the [setup validator](validation.md) runs all seven lints. Setup copies these scripts into `context/scripts/` and their manuals into `context/manuals/`, so a project's rules and routers name them by their place in the project, such as `context/scripts/features.py`, whether or not the machine sets [path variables](path-variables.md).

Do not create empty context documents in case they are needed later.

Once a subject has its own document, remove the copies of its detail from the objectives, checkpoints and provider routers, and keep the decision record as it is.

Record the tests that were actually run, and their evidence, in the task's checkpoint; an entry's `tests` lists the commands without running them.

## Decisions and checkpoints

Keep the owner's rules for all work in every project in `UNIVERSAL.md` with [`universal.py`](context_management/universal.md), and the project's other standing rules in one decision record, as short plain statements. Each rule there has a metadata block that cites the session log line and first words of the message it came from; the record is not a transcript of quoted messages. [Owner decisions](owner-decisions.md) gives the standard, where each harness keeps the owner's messages, the script that finds and checks them, and how to convert an older record of quotes.

Record a task's approvals, and instructions meant only for that task, in that task's checkpoint, and how a rule applies to one subject in that subject's document.

Keep one checkpoint per harness, written only with [checkpoint.py](context_management/checkpoint.md): single dated entries for the objective, the task's constraints and approvals, unresolved subgoals, the first safe command, running processes, recent observations, verified and tentative facts, dead ends, each check by its result and the paths to reopen. The script holds the file within a character budget, moves older entries word for word to an archive beside it, and refuses a file that was edited or appended to by hand, so a checkpoint cannot grow into a history.

[The checkpoint template](../assets/checkpoint.md.template) shows a hand-written form, for a project that does not use the script.

Keep the project's approved work in its task list, `context/TASKS.json`, which only [tasks.py](context_management/tasks.md) writes. Each task cites the owner's message that approved it, names what it changes and what the approval allows and leaves out, and is held by one session at a time. The checkpoint holds the task's progress and evidence.

## Compaction and resuming

Before a compaction or a handoff, update the checkpoint after the last finished step, instead of relying on a summary of the conversation.

Record key identifiers, current hashes or revisions, actions waiting on an outside system, decisions the project still needs, and workflow or rule identifiers only when the project uses them.

On resuming, work from what the hooks send: this session's task with its constraints, the owner's rules and the checkpoint. Then open the paths the checkpoint lists under Paths to reopen that the next action needs, not every file the work has touched. Where the hooks are not installed, read the router, the task with `tasks.py show`, the checkpoint and the decision record yourself before acting.

A summary only shows where to look; it proves nothing. Compare the current files, provider settings, running processes and outside state with the checkpoint before going on.

The project's [hooks](context_management/hooks.md) send the owner's rules in force, the task in progress and the runtime universal rules when a session starts and again after every compaction, copied from the records, so recovery does not rest on the summary. Leave Codex's compaction prompt settings unset: [with the OpenAI provider they have no effect](context_management/codex-compaction-prompt.md).

## Checking for stale context

Before reporting status, read the smallest set of current sources and evidence that can confirm it.

Current source, provider settings and outside state outrank old summaries and old test claims.

The hooks run [the freshness check](context_management/freshness.md) at every session start; when the routers or another instruction file name a path, function or command that no longer exists, correct or remove that statement before relying on it.

Report the checks that passed, failed, were skipped and were not run as separate groups. Local evidence about one change does not prove a deployment, a publication, remote CI or that the result is what the owner wanted.

Use [the topic catalog](topics.json) to pick a reference by keyword without loading unrelated guidance.

## Related studies

These studies informed this feature's development:

- Thibaud Gloaguen, Niels Mündler-Sasahara, Mark Niklas Müller, Veselin Raychev, and Martin Vechev. 2026. Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents? *arXiv preprint* arXiv:2602.11988. [https://arxiv.org/abs/2602.11988](https://arxiv.org/abs/2602.11988). Context files gave no gain in success and raised cost about 20%; their instructions were followed, a named tool being used 1.6 times per task against under 0.01 without it, but codebase overviews did not help. Python repositories, one run per task. This is why routers hold routes and instructions, not overviews.
- Yifeng He, Yinzhe Zhao, Jicheng Wang, and Hao Chen. 2026. Is Progressive Disclosure All You Need for Long-Context Agents? In *Proceedings of the Workshop for Research on Agent Language Models (REALM 2026)*. [https://doi.org/10.18653/2026.realm-1.14](https://doi.org/10.18653/2026.realm-1.14). One routing level helped once there was too much to read directly, while a second level never helped and broke accuracy under one harness, from 0.9126 to 0.6398 on one test. Books, not code, and small samples. This is why each main document is one hop from the router.
- Samuele Giampieri. 2026. Cortex: Measurement-Gated Evolution and Pruning of Coding-Agent Skills and Rules. *arXiv preprint* arXiv:2610.14216. [https://arxiv.org/abs/2610.14216](https://arxiv.org/abs/2610.14216). Skills always listed for the agent were opened in none of 90 held-out runs, while rules tied to the files a task touched reached it. One synthetic repository and one small model. This is why recovery after compaction comes from the hooks, not from routes the agent must choose.
- Xiaonan Xu and Wenjing Wu. 2026. Stale Instruction Files Override the Code in Coding Agents: A One-Sentence Fix. *arXiv preprint* arXiv:2610.30571. [https://arxiv.org/abs/2610.30571](https://arxiv.org/abs/2610.30571). 90.1% of choices followed a stale instruction file, and a one-sentence rule giving the code precedence turned 91.4% toward the code. Synthetic projects. This is why current source outranks old summaries and test claims.
- Hanxiang Chao, Yihan Bai, Rui Sheng, Tianle Li, and Yushi Sun. 2026. STALE: Can LLM Agents Know When Their Memories Are No Longer Valid? *arXiv preprint* arXiv:2605.06527. [https://arxiv.org/abs/2605.06527](https://arxiv.org/abs/2605.06527). A model recognized an outdated belief in 76.0% of cases but changed its behavior in only 39.0%. Synthetic scenarios and a model judge. This is why status is confirmed from current sources before it is reported.
- Chenyu Zhou, Huacan Chai, Wenteng Chen, Zihan Guo, Rong Shan, Yuanyi Song, Tianyi Xu, Yingxuan Yang, Aofan Yu, Weiming Zhang, Congming Zheng, Jiachen Zhu, Zeyu Zheng, Zhuosheng Zhang, Xingyu Lou, Changwang Zhang, Zhihui Fu, Jun Wang, Weiwen Liu, Jianghao Lin, and Weinan Zhang. 2026. Externalization in LLM Agents: A Unified Review of Memory, Skills, Protocols and Harness Engineering. *arXiv preprint* arXiv:2604.08224. [https://arxiv.org/abs/2604.08224](https://arxiv.org/abs/2604.08224). The review finds agent reliability coming from making selected burdens "persistent, inspectable, reusable, and governable outside the model". A review, with no experiments of its own. This is why each kind of fact lives in its own record outside the session.
- Mike Helwig. 2026. Memory as Infrastructure: Reliability Engineering for Persistent Agent Memory in Months-Long LLM-Assisted Development. *arXiv preprint* arXiv:2609.05510. [https://arxiv.org/abs/2609.05510](https://arxiv.org/abs/2609.05510). One Claude Code session line on a 633,000-line codebase for months found memory "load-bearing infrastructure" and kept stores of decisions and dead ends to stop repeats. One deployment reported by its author. This is the same reason, at the scale of a long project.

The studies behind recovering from the records instead of a summary are in [Hooks](context_management/hooks.md#related-studies) and [Checkpoint](context_management/checkpoint.md#related-studies).
