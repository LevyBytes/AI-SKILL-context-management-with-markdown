# Context management

Open when setting up or repairing the project context that Claude Code, Codex and the people maintaining the project share.

## One place for each kind of fact

Keep each kind of fact in one document and route to it, instead of copying the detail into every provider's file.

A workable split keeps apart the project's stable purpose and boundaries, the current objectives, documents that each cover one subject, the owner's rules, one current checkpoint, and the detailed evidence of each task.

Names such as `PROJECT_BRIEF.md`, `OWNER_DECISIONS.md` and `CHECKPOINT_CLAUDE.md` are suggestions; declare the actual paths in the setup manifest. The names of the definition, universal rule, feature, blocker, gotcha and vulnerability documents are fixed, as [Main documents](#main-documents) gives them.

Keep plans, command output, test samples and recovery material in the evidence folder the project declares, not in the router that every session loads.

## Routers

Write each route as a line that says when to open the target and what it holds.

Keep the shared context free of anything specific to one provider, and add a short route for Claude or Codex only where the two really differ.

Give `AGENTS.md` and `CLAUDE.md` the same second level sections in the same order. Every section except the harness sections is shared and stays the same in both files. Each harness owns its Current Objectives and Resume State and updates only its own, so one agent's handoff never overwrites the other's. Declare that split in `context.router_parity`, and give each router its own checkpoint in `context.checkpoints`; two routers that share one checkpoint file fail validation.

Set `context.router_ownership` to `generated` or `hand-maintained`. A generated router needs `context.router_source`: edit that source and run the workflow that generates the router, and never edit the generated file itself. A router kept by hand keeps `context.router_source` null; edit it under the repository's own instructions, and keep its links and the statements of what each document holds current.

Start a router kept by hand from [the router template](../assets/context-router.md.template). A router holds routes, never rules. Its first section, Context Documents, is filled in by setup:

- `__TREE_ROUTES__` becomes the routes to `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md` and `VULNERABILITIES.md`, in that order, each with the command that runs its script.
- The decision record's route follows, from `__DECISIONS_LABEL__` and `__DECISIONS_PATH__`.
- `__TASK_ROUTES__` ends the section with the routes to the task list and the hooks manual, each with its command, when the context folder is `context`; otherwise it is dropped.

Under Document Triggers, `__TOOLS_LABEL__` and `__TOOLS_PATH__` become the declared `context.documents.tools`. The owner's rules for every project go in `UNIVERSAL.md` from [the universal rule defaults](../assets/universal-defaults.md), as [Initialization](initialization.md#what-the-routers-and-rules-hold) describes, and each document type's rule there names its manual in `context/manuals/` and its script in `context/scripts/`. Start the brief from [the project brief template](../assets/project-brief.md.template).

## Main documents

Each project keeps six sets of documents in its context folder (`context.docs_folder` in the manifest, `context` in the templates), starting from `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md` and `VULNERABILITIES.md`, which setup creates and the routers route to.

- [`features.py`](context_management/features.md), [`blockers.py`](context_management/blockers.md), [`gotcha.py`](context_management/gotcha.md) and [`vulnerabilities.py`](context_management/vulnerabilities.md) write each entry from one JSON call, with its status, priority, source record and tests. They keep every document under 100 lines by moving entries into topic and subtopic documents, and give each other repository its own document, such as `<Noun1>_<Noun2>_<Noun3>_FEATURES.md`, routed from the home document.
- [`universal.py`](context_management/universal.md) writes the universal rules, which apply to all work in every project, each with its strength, type, tags, lint and the owner's message it came from. [`definitions.py`](context_management/definitions.md) writes the definitions, each giving one term one meaning. Both break out by topic the same way, and their documents name no project.

Each manual gives the file names and fields, and each script's lint checks hand edits; the [setup validator](validation.md) runs all six lints. Setup copies these scripts into `context/scripts/` and their manuals into `context/manuals/`, so a project's rules and routers name them by their place in the project, such as `context/scripts/features.py`, whether or not the machine sets [path variables](path-variables.md).

Do not create empty context documents in case they are needed later.

Once a subject has its own document, remove the copies of its detail from the objectives, checkpoints and provider routers, and keep the decision record as it is.

Record the tests that were actually run, and their evidence, in the task's checkpoint; an entry's `tests` lists the commands without running them.

## Decisions and checkpoints

Keep the owner's rules for all work in every project in `UNIVERSAL.md` with [`universal.py`](context_management/universal.md), and the project's other standing rules in one decision record, as short plain statements. Each rule there has a metadata block that cites the session log line and first words of the message it came from; the record is not a transcript of quoted messages. [Owner decisions](owner-decisions.md) gives the standard, where each harness keeps the owner's messages, the script that finds and checks them, and how to convert an older record of quotes.

Record a task's approvals, and instructions meant only for that task, in that task's checkpoint, and how a rule applies to one subject in that subject's document.

Keep one checkpoint per harness that says what to do next: the current objective, the latest direction and what it allows, the work done, the exact paths changed, each check by its result, the next approved action, the first safe command or that there is none, the processes running, real blockers, the paths to reopen and the task's work folder. Move older detail into the evidence.

Use [the checkpoint template](../assets/checkpoint.md.template) when its fields fit the workflow.

Keep the project's approved work in its task list, `context/TASKS.json`, which only [tasks.py](context_management/tasks.md) writes. Each task cites the owner's message that approved it, names what it changes and what the approval allows and leaves out, and is held by one session at a time. The checkpoint holds the task's progress and evidence.

## Compaction and resuming

Before a compaction or a handoff, update the checkpoint after the last finished step, instead of relying on a summary of the conversation.

Record key identifiers, current hashes or revisions, actions waiting on an outside system, decisions the project still needs, and workflow or rule identifiers only when the project uses them.

On resuming, read the current router, the newest checkpoint and the decision record, then reopen every source and evidence path the checkpoint lists before acting.

A summary only shows where to look; it proves nothing. Compare the current files, provider settings, running processes and outside state with the checkpoint before going on.

The project's [hooks](context_management/hooks.md) send the owner's rules in force, the task in progress and the runtime universal rules when a session starts and again after every compaction, copied from the records, so recovery does not rest on the summary. Leave Codex's compaction prompt settings unset: [with the OpenAI provider they have no effect](context_management/codex-compaction-prompt.md).

## Checking for stale context

Before reporting status, read the smallest set of current sources and evidence that can confirm it.

Current source, provider settings and outside state outrank old summaries and old test claims.

Report the checks that passed, failed, were skipped and were not run as separate groups. Local evidence about one change does not prove a deployment, a publication, remote CI or that the result is what the owner wanted.

Use [the topic catalog](topics.json) to pick a reference by keyword without loading unrelated guidance.
