# Routers and starting rules

Open when checking what setup writes into a new project's routers, its starting rules and its brief. [Initialization](initialization.md) runs setup and lists what else it writes.

## What the routers and rules hold

Setup writes routers when the manifest marks them `hand-maintained`. Generated routers belong to their generation workflow. In full mode `CLAUDE.md` and `AGENTS.md` repeat common sections, and `GEMINI.md` imports them from `AGENTS.md`. Each has its own objectives and Resume State with a link to its checkpoint. [Shared or separate contexts](#shared-or-separate-contexts) explains how to give each agent its own context instead. A `codex-cli` project uses `AGENTS.md` and the Codex checkpoint alone.

Every full router opens with When Documentation and Code Disagree, which holds two sentences, shared when both routers exist: "When a repository's documentation and its existing code disagree, follow the conventions used in the existing code, and in your final reply point out each inconsistency you found between the documentation and the code. The owner's rules and requests are not documentation: when one of them changes a convention the existing code uses, follow it in the code you write, change existing code only when a request asks for that, and in your final reply point out each place the code still uses the old convention." The first is word for word from the study below; the second keeps the owner's rules and requests above the code and keeps an agent from rewriting existing code to match them unasked. They are the one rule a router carries. When the project routes other repositories' agent files, the Repository Rules section follows it, kept by [`agents_files.py`](context_management/agents-files.md). Next comes Context Documents, which routes to the main documents in this order: `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md`, `DEBRIEF.md`, `VULNERABILITIES.md` and the decision record, followed by the task list and the hooks manual when setup wrote the task list. Each of these routes gives the command that runs the project's copy of its script in `context/scripts/`, with the interpreter that ran setup.

The commands are written for the shell that `context.command_shell` names, because a command one shell runs can fail in another:

- `powershell` starts each command with PowerShell's call operator, as in `& "<python>" -X utf8 -I -B "<script>"`. Without it, PowerShell reads a line that starts with a quoted path as a string and refuses the arguments after it.
- `posix` writes `"<python>" -X utf8 -I -B "<script>"` with forward slashes, for Bash, Zsh or Git for Windows' `sh`.
- Without the key, setup writes PowerShell's form on Windows and the POSIX form elsewhere. Any other value is refused before planning.

When `context.path_variables` lists environment variables, each command names the interpreter, the script and the project root through them: `$env:NAME` in PowerShell, `$NAME` in a POSIX shell, as [path variables](path-variables.md) describes.

After Context Documents come Project Brief, Current Objectives, Document Triggers with the tool map, and Resume State. Apart from that first section, a router holds routes, never rules.

`UNIVERSAL.md` starts with the owner's rules for every project, in the order of [`universal-defaults.md`](../assets/universal-defaults.md), so the rules whose breach does the most harm are read first. The safety rules come first and outrank every other rule: ask the owner before any new install, explain any risk to the host machine or its environment and wait for the owner's decision, and have every removal script echo each item just before deleting it and stop at any key. The next rules protect what cannot be undone: following the owner's current instructions, stating the scope, researching before a decision or a removal, keeping each project's context inside that project, leaving commits and publication to the owner, and getting the owner's approval before changing settings, hooks, permissions or PATH. Then come the rules for processes and for resuming after compaction, then the rules for how work is done, which manual each document type follows and how to ask questions, then keeping the routers current, and last the rules for editing files. One rule says to apply a requirement where the user acts, such as a skill's install advice in its main README, because users install the whole repository and never one subskill; applying it to every page under that point spends work where nobody acts, and an audit would report false gaps.

A project's own standing rules go in the decision record, and further rules for every project go in `UNIVERSAL.md`, each through its script. The brief lists the workspace roots and each provider's access and temp folders from the manifest, and takes the purpose, boundaries and publication rules from `context.brief`; setup refuses text with a placeholder, an em dash, an unknown key, or an objective of more than one line or for a router the manifest does not have. Each checkpoint starts as a first checkpoint that says setup only, with its harness's objective, the files to reopen and the work folder.

A manifest that still declares `features_index`, `feature_documents`, `documents.workspace_feature` or `issue_records`, or that has no `docs_folder`, is refused before planning. Move its feature documents into `FEATURES.md` with `features.py` and its vulnerability records into `VULNERABILITIES.md` with `vulnerabilities.py` first.

After editing a document that shapes the project, refresh and check its frontmatter as [Document frontmatter](document-frontmatter.md) describes.

## Shared or separate contexts

The agents can share one set of sections, or each can have a context of its own. The manifest's `context.router_imports` and `context.router_parity` choose.

### Which file each agent reads

| Agent | What it reads in the project's folder |
| --- | --- |
| Claude Code | `CLAUDE.md` |
| Codex | `AGENTS.override.md` when there is one, otherwise `AGENTS.md` ([Codex](https://learn.chatgpt.com/docs/agent-configuration/agents-md)) |
| Google Antigravity | `AGENTS.md` and `GEMINI.md`, both of them ([customization discovery](https://antigravity.google/docs/customization-discovery/)) |
| Gemini CLI | `GEMINI.md`, unless its `context.fileName` setting names other files ([context files](https://geminicli.com/docs/cli/gemini-md/)) |
| Meta's Muse Code | the first it finds of `AGENTS.md`, `CLAUDE.md`, `.agents/AGENTS.md` and `.claude/CLAUDE.md`, once the workspace is trusted ([configuration](https://dev.meta.ai/docs/muse-code/configuration)) |

Setup writes no file for Muse Code, which reads Codex's `AGENTS.md`.

### Shared, the default

`CLAUDE.md` and `AGENTS.md` repeat the shared sections, and `context.router_parity` keeps them the same. `context.router_imports` holds `{"GEMINI.md": "AGENTS.md"}`, so `GEMINI.md` has one import line, `@./AGENTS.md`, and Gemini's own Current Objectives and Resume State. Gemini CLI puts the text of `AGENTS.md` in place of that line. Antigravity loads `AGENTS.md` by itself and reads the line as a mention of the file. A full copy in `GEMINI.md` would reach Antigravity twice.

Agents that share can still differ in part:

- Add a section that only Gemini needs to `GEMINI.md`, under a heading `AGENTS.md` does not have.
- To let one section differ between all the routers, add its heading to `context.router_parity.harness_sections` and write that section in each router. Setup writes into `GEMINI.md` only the sections that list names, each as a full router has it; the others come from `AGENTS.md` by the import. A heading that no full router has, such as one of your own, setup cannot write, so validation fails until each router has it. Take Current Objectives out of the list when all agents have the same one. Resume State must stay in it, because it links each agent's own checkpoint, and setup refuses a manifest without it before writing anything.

Keep `@` paths out of comments in `GEMINI.md`: Gemini CLI imports those too, and only skips code.

### Separate

Leave `context.router_imports` empty and set `context.router_parity` to null. Setup then writes a full router for each agent, and each can change on its own. Validation still checks the links `context.router_targets` lists for each router, so take out of a router's list what that agent does not need. Between them the routers must still link every main document.

In [master setup](master-setup.md) the answer `separate` to `agent_context` does this, and in a project without a manifest `add_context.py --separate` does.

Antigravity still loads `AGENTS.md` beside `GEMINI.md`, and no file layout setup writes prevents that. The separate `GEMINI.md` therefore says that Antigravity also loads Codex's file and that `GEMINI.md` decides where the two differ.

### Changing an existing project

Setup never overwrites a router. To add Gemini to a project that has an `AGENTS.md`, run `add_context.py --harness gemini`, as [Single setup tasks](setup-tasks.md) describes. When the project keeps a manifest, add `GEMINI.md` to its `context.objectives`, `context.router_targets`, `context.router_imports` and `context.checkpoints`, and `context/CHECKPOINT_GEMINI.md` to `context.required_documents`, as in [the template](../assets/setup-manifest.template.json).

## Related studies

These studies informed this feature's development:

- Thibaud Gloaguen, Niels Mündler-Sasahara, Mark Niklas Müller, Veselin Raychev, and Martin Vechev. 2026. Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents? *arXiv preprint* arXiv:2602.11988. [https://arxiv.org/abs/2602.11988](https://arxiv.org/abs/2602.11988). Context files gave no gain in success and raised cost about 20%; their instructions were followed, but codebase overviews did not help. Python repositories, one run per task. This is why a router holds routes, never rules or overviews.
- Daniel Jaroslawicz, Brendan Whiting, Parth Shah, and Karime Maamari. 2025. How Many Instructions Can LLMs Follow at Once? *arXiv preprint* arXiv:2507.11538. [https://arxiv.org/abs/2507.11538](https://arxiv.org/abs/2507.11538). The best of 20 models followed 68% of 500 simultaneous instructions, favoring the earlier ones. One task with one-keyword instructions. This is why the starting rules come in order of the harm a breach does.
- Xiaonan Xu and Wenjing Wu. 2026. Stale Instruction Files Override the Code in Coding Agents: A One-Sentence Fix. *arXiv preprint* arXiv:2610.30571. [https://arxiv.org/abs/2610.30571](https://arxiv.org/abs/2610.30571). In 320 feature tasks in Claude Code and Codex CLI, with an instruction file asking for one convention and the code using another, 90.1% of choices followed the stale file; Claude Code named the conflict in 79 of 80 runs and still followed the file, and Codex CLI rewrote working code in 20 of 80, failing the project's tests in 17. The sentence above, in the user-level instruction file, raised the choices that follow the code from 4.2% to 91.4% and test passes from 89.4% to 100%. Forty synthetic Python projects, two agents. This is why the routers carry that sentence word for word, followed by one on the owner's rules and requests: it works because the harness delivers the router as an instruction, and a router loaded at every session start is that channel.
