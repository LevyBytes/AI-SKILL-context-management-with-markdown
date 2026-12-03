# Initialization

Open when creating a new project from a setup manifest, or adding the files a manifest declares to an existing project, with `scripts/initialize-project.py`.

## Steps

1. Copy the [single-root](../assets/setup-manifest.template.json) or [split-root manifest](../assets/split-root.setup-manifest.template.json) into the project's evidence folder and fill it in with a tool that writes JSON, as [Validation](validation.md) describes. On Windows, fill in `workspace.terminal` as [VS Code workspace and access](vs-code-workspace-and-access.md#windows-terminal) describes, and name the launcher in `paths.launcher`, such as `open_<project>_vscode.cmd`. On other systems, set `paths.launcher` to null and `launcher.enabled` to false.
2. Run `scripts/initialize-project.py --manifest <manifest> --project-root <context root>` with Python 3.12 or newer. Without `--apply` it prints its plan and writes nothing.
3. Read the plan, then run the same command with `--apply`. The script writes the planned files and then runs the validator. Add `--report <new file>` in the task folder to keep the output as evidence, as [Validation](validation.md#what-validation-does-not-show) describes.
4. Give `context.brief` (`purpose`, `boundaries` and `publication`) and `context.objectives` (one line for each router) in the manifest, and setup leaves no placeholder and exits 0. Each one left null keeps its `__PLACEHOLDER__`, and `--apply` then exits 3: replace each one the validator lists with the project's own text, then run `scripts/validate-project-setup.py` until it reports no failures.

The script needs no other tool. It never opens VS Code, starts a terminal or changes PATH; only its self-test starts PowerShell and `sh`, hidden, to check the commands it writes.

## A prefix on the project folder

When the owner starts every project folder's name with the same text, pass that text as `--name-prefix`:

```text
python scripts/initialize-project.py --manifest <manifest> --project-root <projects folder>/Planner --name-prefix Kaizen_
```

The project folder becomes `<projects folder>/Kaizen_Planner`. Setup moves every manifest path inside the project folder to the new name and writes `Kaizen_` into `project.name_prefix`; with `--apply` it also saves the updated manifest, so the validator and later runs use the same folder. Folders outside the project, such as a separate source repository, keep their paths, and the workspace folder names, window title and launcher name stay as the manifest gives them. A folder whose name already starts with the prefix is used as it is.

Setup refuses the prefix, with nothing written, when:

- the folder without the prefix already exists, because setup never renames a folder: rename it yourself, or pass the prefixed folder as `--project-root`;
- the manifest already names a different prefix;
- the prefix starts with anything but a letter or digit, holds anything but letters, digits, `_`, `-` and `.`, or ends with `.`.

Without the flag, `project.name_prefix` stays as the manifest gives it, empty in both templates. The validator checks that a nonempty prefix starts the project folder's name.

## What it writes

- Folders: the project folder when it is missing, the `required_folders`, the folder of each file it writes, such as the workspace file's from `paths.workspace`, the work folder for task folders (`context.work_root`), the session log copies folder (`context.session_log_copies`), the project's tool folder (`context.tools_root`) and the provider temp folders inside the project. A temp folder outside the project appears in the plan as a note for you to create.
- The VS Code workspace file: the manifest's folders in order, the window title, the terminal's starting folder, `files.eol` set to LF, a Python interpreter and its activation setting when the manifest gives them, the manifest's search exclusions, and one for each skill link, because search would follow the link into the skill. When `workspace.terminal` is declared, it also makes a Windows Developer PowerShell profile the default terminal and sets its variables. It adds no general patterns of its own: in a project that gathers tool installations, a pattern such as `**/bin` would hide files that are maintained there.
- Claude settings: the temp folder, the access roots, the block on writes outside them, the required denials and the `providers.claude.settings` map.
- Codex configuration: whether the system temp folder stays out of Codex's writable folders, the writable roots, any network setting, `TEMP` and `TMP`, and the `providers.codex.settings` map.
- The launcher, which both manifest templates turn on, made from [the launcher template](../assets/open-project-vscode.cmd.template). It sets `CLAUDE_CODE_TMPDIR` to the project's Claude temp folder and starts VS Code with `--preserve-env`, so the window it opens gets that folder even when VS Code is already running, and its console window closes at once. [Windows launcher](windows-launcher.md) explains the rest.
- The context documents that are missing: a router and a checkpoint for each harness, the project brief, the decision record, and the [main documents](context-management.md#main-documents) `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md` and `VULNERABILITIES.md` in `context.docs_folder` (`context` in the templates), each written by its own script's `create` call. A required document that has no template in `context.documents` appears in the plan as a note for you to write.
- The skill's defaults: each entry of [`definitions-defaults.md`](../assets/definitions-defaults.md) and [`universal-defaults.md`](../assets/universal-defaults.md) goes into `DEFINITIONS.md` or `UNIVERSAL.md` through its script's `add` call, citing its line in the defaults file as its source, so no rule sits in a router. One universal rule for each document type points to that type's manual and script, such as: For managing project features, see `context/manuals/features.md` and use `context/scripts/features.py` as that manual's examples show. Setup builds these documents in a temporary folder first, so a dry run writes nothing to the project.
- Copies of the skill's project tools in `context/scripts/` and their manuals in `context/manuals/`, made by [`copy_tools.py`](../scripts/copy_tools.py). A project tool is a script whose `TOOL_MAP` says `"project": True`, one that works on the project's own files: the six main document scripts and their lints, `owner-decisions.py`, `tasks.py`, `context_hooks.py`, `check_hooks.py`, and `recycle.py`, `session-log-copy.py`, `tool_map.py` and `frontmatter.py` with their lints, each byte for byte. The manual each tool's `TOOL_MAP` names comes with it, with its links rewritten to work from the copy; `owner-decisions.md` brings `rule-metadata.md`, which it links to, and `hooks.md` brings `codex-compaction-prompt.md`. A later setup run, or the copy script with `--apply`, adds a missing copy, keeps a copy that matches the skill and replaces one that differs. The plan lists every copy before anything is written, and the copy script writes no other file. The copy script also runs by itself, for a project that has no setup manifest: `python scripts/copy_tools.py --project-root <folder> --apply`, where the folder holds the project's `CLAUDE.md` or `AGENTS.md`. It refuses a folder with neither, and makes `context/` when the project has none.
- [Document frontmatter](document-frontmatter.md) at the top of each new context document: `Document Type`, `description` and `last_modified`. Both manifest templates turn on `context.document_frontmatter`. In an existing project, give the approved files their headers with the frontmatter tool first, then turn the check on.
- An empty task list, `context/TASKS.json`, which only [`tasks.py`](context_management/tasks.md) writes. Setup writes it only when `context.docs_folder` is `context`, the one folder `tasks.py` and the hook scripts read. Setup installs no hooks: a hook file changes what every session runs, which needs the owner's exact approval, so the owner installs them with `check_hooks.py --install` as [the hooks manual](context_management/hooks.md) describes. The validator reports each missing hook file and an untrusted Codex project as not run, and `--apply` ends with a numbered NEXT list of what is still open and who does it: placeholders, the hook files, Codex project and hook trust, Claude Code workspace trust, reopening with the launcher and a hook check.
- The decision record, from [the decision template](../assets/decisions.md.template): a short statement of the [owner decisions](owner-decisions.md) standard, with no rules yet. Each router routes to it, and a rule in `UNIVERSAL.md` names its manual and script.
- The project's tool map, `context.documents.tools` (`context/TOOLS.yaml` in the templates), built from the project's own tools in `context.tools_root`, as [Tool map](tool-map.md#a-projects-tools) explains.
- The skill links that `skill_links` lists and `skill_sources` gives, each directly in `.claude/skills` or `.agents/skills`: directory junctions on Windows and symbolic links elsewhere, as [Skill links](skill-links.md) explains.

Every file it writes is UTF-8 without a byte order mark, with LF line endings.

## When it merges and when it refuses

The script plans every change before it writes anything, and any conflict stops the whole run with nothing written.

- A missing key is added and an equal key is kept. A key with a different value is a conflict for you to resolve.
- An existing Python interpreter path written with `${workspaceFolder:Name}` counts as equal when it leads to the manifest's interpreter, resolved the way the validator resolves it.
- Lists of roots, writable roots and denials gain their missing entries and keep every existing one. The validator then reports any entry the manifest does not allow.
- Keys that setup does not manage in existing JSON and TOML files are kept. A Codex file with comments that needs new keys is a conflict, because rewriting the TOML would lose the comments.
- Context documents and an existing launcher are never overwritten, and an existing launcher that differs from the template is a conflict.
- A manifest that gives Claude or Codex an access root outside the workspace folders is refused before planning. Workspace folders outside the project must already exist, because the script does not create them.

A second run on an unchanged project plans no change and leaves every byte as it was. `--apply` checks this itself: after validating it plans once more and reports `setup_idempotence` as passed, or failed with what a second run would still change, where the validator run alone reports it as not run. Both count the same checks.

## What the routers and rules hold

Setup writes the routers only when the manifest marks them `hand-maintained`; a generated router is rebuilt by the workflow that generates it. Both routers get the same shared sections plus their own harness sections, and each router's Resume State links its own checkpoint: `CLAUDE.md` is Claude Code's and `AGENTS.md` is Codex's.

Every router opens with Context Documents, which routes to the main documents in this order: `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md`, `VULNERABILITIES.md` and the decision record, followed by the task list and the hooks manual when setup wrote the task list. Each of these routes gives the command that runs the project's copy of its script in `context/scripts/`, with the interpreter that ran setup.

The commands are written for the shell that `context.command_shell` names, because a command one shell runs can fail in another:

- `powershell` starts each command with PowerShell's call operator, as in `& "<python>" -X utf8 -I -B "<script>"`. Without it, PowerShell reads a line that starts with a quoted path as a string and refuses the arguments after it.
- `posix` writes `"<python>" -X utf8 -I -B "<script>"` with forward slashes, for Bash, Zsh or Git for Windows' `sh`.
- Without the key, setup writes PowerShell's form on Windows and the POSIX form elsewhere. Any other value is refused before planning.

When `context.path_variables` lists environment variables, each command names the interpreter, the script and the project root through them: `$env:NAME` in PowerShell, `$NAME` in a POSIX shell, as [path variables](path-variables.md) describes.

After Context Documents come Project Brief, Current Objectives, Document Triggers with the tool map, and Resume State. A router holds routes, never rules.

`UNIVERSAL.md` starts with the owner's rules for every project, in the order of [`universal-defaults.md`](../assets/universal-defaults.md), so the rules whose breach does the most harm are read first. The first rules protect what cannot be undone: following the owner's current instructions, stating the scope, researching before a decision or a removal, keeping each project's context inside that project, leaving commits and publication to the owner, and getting the owner's approval before changing settings, hooks, permissions or PATH. Then come the rules for processes and for resuming after compaction, then the rules for how work is done, which manual each document type follows and how to ask questions, then keeping the routers current, and last the rules for editing files. One rule says to apply a requirement where the user acts, such as a skill's install advice in its main README, because users install the whole repository and never one subskill; applying it to every page under that point spends work where nobody acts, and an audit would report false gaps.

A project's own standing rules go in the decision record, and further rules for every project go in `UNIVERSAL.md`, each through its script. The brief lists the workspace roots and each provider's access and temp folders from the manifest, and takes the purpose, boundaries and publication rules from `context.brief`; setup refuses text with a placeholder, an em dash, an unknown key, or an objective of more than one line or for a router the manifest does not have. Each checkpoint starts as a first checkpoint that says setup only, with its harness's objective, the files to reopen and the work folder.

A manifest that still declares `features_index`, `feature_documents`, `documents.workspace_feature` or `issue_records`, or that has no `docs_folder`, is refused before planning. Move its feature documents into `FEATURES.md` with `features.py` and its vulnerability records into `VULNERABILITIES.md` with `vulnerabilities.py` first.

After editing a document that shapes the project, refresh and check its frontmatter as [Document frontmatter](document-frontmatter.md) describes.

## Self-test

`scripts/initialize-project.py --self-test --work <approved temp folder>` builds sample projects in that folder and checks:

- the dry run, creation from a manifest, keeping existing files, and a second run that changes nothing;
- split-root projects and projects that span several repositories;
- the six main documents and the order of their routes, the empty task list and its routes, and the defaults written into `DEFINITIONS.md` and `UNIVERSAL.md` with no rule left in a router;
- an entry added to each document through its script, the project tool map and document frontmatter;
- the project folder prefix;
- the router commands in both shell forms: PowerShell's parser and `sh -n` each accept all eight, and the task list's command runs with `--schema` through the path variables. A shell missing from the system is reported as skipped;
- refusal of unsafe, conflicting and retired manifests.
