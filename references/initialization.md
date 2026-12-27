# Initialization

Open when creating a new project from a setup manifest, or adding the files a manifest declares to an existing project, with `scripts/initialize-project.py`.

## Before planning

For one part of a project's setup, such as its terminal, launcher or one more folder, use a [single setup task](setup-tasks.md) instead.

For a machine and project, start with [setup and recovery](setup-readiness.md) and run [master setup](master-setup.md) detection before preparing a manifest. Project initialization alone cannot verify the machine.

Master setup generates a Codex CLI project when `project_mode` is `codex-cli`. Its manifest sets `context.project_mode` to `codex-cli`, declares only the Codex provider and AGENTS.md router, and disables the launcher. The workspace section still supplies project roots and the Python environment. Setup leaves any existing Claude Code or VS Code files alone. The full workspace defaults below apply when the mode is omitted or `full`.

Collect the brief's purpose, boundaries and publication, plus one objective for each router, before applying. Use recorded decisions to draft missing wording and show it to the owner. Leave unconfirmed fields null. Setup fills each selected router’s initial objective from approved text. Preserve existing objectives on adoption. Each harness owns its later updates.

A request to initialize a project covers installing its hooks, so they are part of the plan and need no approval of their own. `context.hook_clients` names the clients that get them: `claude`, `codex-cli` and `codex-vscode`. Both templates list all three, and master setup writes the list from the owner's answer. With no list, every declared provider gets its hooks. A project goes without them only when the list leaves a client out or is empty. New routers and closing commands follow `context.command_shell` and the same client selection. With no selected clients, the router links the manual without a check command.

## Steps

1. If master setup supplied the manifest, reuse it. For a full workspace without a manifest, copy the [single-root](../assets/setup-manifest.template.json) or [split-root manifest](../assets/split-root.setup-manifest.template.json) into the project's evidence folder and fill it in with a tool that writes JSON, as [Validation](validation.md) describes. For a full workspace on Windows, keep the templates' `workspace.terminal` or change it as [VS Code workspace and access](vs-code-workspace-and-access.md#windows-terminal) describes, and name the launcher in `paths.launcher`, such as `open_<project>_vscode.cmd`. There and in `project.identity`, give the project's name without [the owner's prefix](folder-layout.md#project-folder-prefix). On other systems, set `workspace.terminal`, `workspace.automatic_python_activation` and `paths.launcher` to null and `launcher.enabled` to false. `workspace.python_venv` names the project's venv, which can be the tools venv; left `"ask"`, as in both templates, setup asks the owner for an existing venv or a new one, as [Project venv](project-venv.md) describes.
2. Run `scripts/initialize-project.py --manifest <manifest> --project-root <context root>` with Python 3.12 or newer. Without `--apply` it prints its plan and writes nothing.
3. Read the plan, obtain approval, then run the same command with `--apply`. The script writes the planned files and then runs the validator. Add `--report <new file>` in the task folder to keep the output as evidence, as [Validation](validation.md#what-validation-does-not-show) describes.
4. A missing brief or objective can leave a placeholder and cause exit 3 after apply. Resolve each with the owner and rerun the validator. Follow [client actions and completion](setup-readiness.md#client-actions) before reporting combined setup complete.

The script needs no other tool. It never opens VS Code, starts a terminal or changes PATH. The one program it starts is `python -m venv`, hidden, when the manifest asks for a new venv; its self-test also starts PowerShell and `sh`, hidden, to check the commands it writes.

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
- The VS Code workspace file in full mode: the manifest's folders in order, the window title, the terminal's starting folder, `files.eol` set to LF, the project venv's interpreter and the activation setting when the manifest gives them, the manifest's search exclusions, and one for each skill link, because search would follow the link into the skill. When `workspace.terminal` is declared, it also makes a Windows Developer PowerShell profile the default terminal and sets its variables. It adds no general patterns of its own: in a project that gathers tool installations, a pattern such as `**/bin` would hide files that are maintained there.
- Claude settings in full mode: the temp folder, the access roots, the block on writes outside them, the required denials, [the Git blocks](git-blocks.md) unless `git_blocks` is `false`, and the `providers.claude.settings` map.
- Codex configuration: whether the system temp folder, `$TMPDIR` and `/tmp`, stays out of Codex's writable folders, the writable roots, any network setting, `TEMP` and `TMP`, with `TMPDIR` outside Windows, and the `providers.codex.settings` map. A `shell_environment_policy.set.TMPDIR` in that map stays as it is, unless `exclude_slash_tmp` is `true` and it names another folder than `temp_dir`, which is a conflict.
- When enabled for a full Windows workspace, the launcher uses [the launcher template](../assets/open-project-vscode.cmd.template). It sets `CLAUDE_CODE_TMPDIR` to the project's Claude temp folder and starts VS Code with `--preserve-env`, so the window it opens gets that folder even when VS Code is already running, and its console window closes at once. [Windows launcher](windows-launcher.md) explains the rest.
- The context documents that are missing: a router and a checkpoint for each selected harness, the project brief, the decision record, and the [main documents](context-management.md#main-documents) `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md`, `DEBRIEF.md` and `VULNERABILITIES.md` in `context.docs_folder` (`context` in the templates), each written by its own script's `create` call. A required document that has no template in `context.documents` appears in the plan as a note for you to write.
- The skill's defaults: each entry of [`definitions-defaults.md`](../assets/definitions-defaults.md) and [`universal-defaults.md`](../assets/universal-defaults.md) goes into `DEFINITIONS.md` or `UNIVERSAL.md` through its script's `add` call, citing its line in the defaults file as its source, so no rule sits in a router. A default with `when` goes in only where the manifest says so: `"coderabbit_reviews": true` adds the limit of 100 changed files for a pull request that CodeRabbit reviews. A project that turns to CodeRabbit later gets that rule through `universal.py`, because setup never changes a `UNIVERSAL.md` that exists. One universal rule for each document type points to that type's manual and script, such as: For managing project features, see `context/manuals/features.md` and use `context/scripts/features.py` as that manual's examples show. Setup builds these documents in a temporary folder first, so a dry run writes nothing to the project.
- Copies of the skill's project tools in `context/scripts/` and their manuals in `context/manuals/`, made by [`copy_tools.py`](../scripts/copy_tools.py). A project tool is a script whose `TOOL_MAP` says `"project": True`, one that works on the project's own files: the seven main document scripts and their lints, `owner-decisions.py`, `tasks.py`, `checkpoint.py`, `context_hooks.py`, `git_guard.py`, `check_hooks.py`, and `recycle.py`, `session-log-copy.py`, `tool_map.py` and `frontmatter.py` with their lints, each byte for byte. The manual each tool's `TOOL_MAP` names comes with it, with its links rewritten to work from the copy; `owner-decisions.md` brings `rule-metadata.md`, which it links to, and `hooks.md` brings `codex-compaction-prompt.md` and `tool-call-refusals.md`. A later setup run, or the copy script with `--apply`, adds a missing copy, keeps a copy that matches the skill and replaces one that differs. The plan lists every copy before anything is written, and the copy script writes no other file. The copy script also runs by itself, for a project that has no setup manifest: `python scripts/copy_tools.py --project-root <folder> --apply`, where the folder holds the project's `CLAUDE.md` or `AGENTS.md`. It refuses a folder with neither, and makes `context/` when the project has none.
- [Document frontmatter](document-frontmatter.md) at the top of each new context document: `Document Type`, `description` and `last_modified`. Both manifest templates turn on `context.document_frontmatter`. In an existing project, give the approved files their headers with the frontmatter tool first, then turn the check on.
- An empty task list, `context/TASKS.json`, which only [`tasks.py`](context_management/tasks.md) writes. The initializer creates it when `context.docs_folder` is `context`, the folder the task and hook scripts read. With another folder the hooks cannot work, and setup refuses the manifest unless `context.hook_clients` is empty.
- The hook files of the clients in `context.hook_clients`, `.claude/settings.local.json` and `.codex/hooks.json`, as `check_hooks.py --install` writes them. The hooks run with the Python that runs setup. Other settings in an existing `.claude/settings.local.json` stay. The owner still trusts the project and its hooks in each client, as the plan's NEXT list says and the [hooks manual](context_management/hooks.md) explains.
- The decision record, from [the decision template](../assets/decisions.md.template): a short statement of the [owner decisions](owner-decisions.md) standard, with no rules yet. Each router routes to it, and a rule in `UNIVERSAL.md` names its manual and script.
- The project's tool map, `context.documents.tools` (`context/TOOLS.yaml` in the templates), built from the project's own tools in `context.tools_root`, as [Tool map](tool-map.md#a-projects-tools) explains.
- The skill links that `skill_links` lists and `skill_sources` gives, each directly in `.claude/skills` or `.agents/skills`: directory junctions on Windows and symbolic links elsewhere, as [Skill links](skill-links.md) explains.

Every file it writes is UTF-8 without a byte order mark, with LF line endings.

## When it merges and when it refuses

The script plans every change before it writes anything, and any conflict stops the whole run with nothing written.

- A missing key is added and an equal key is kept. A key with a different value is a conflict for you to resolve.
- An existing Python interpreter path written with `${workspaceFolder:Name}`, or one that names the venv's folder, which VS Code accepts too, counts as equal when it leads to the project venv's interpreter, resolved the way the validator resolves it. A venv's `python3` or `python3.12` counts as its `python`.
- Lists of roots, writable roots and denials gain their missing entries and keep every existing one. The validator then reports any entry the manifest does not allow.
- Keys that setup does not manage in existing JSON and TOML files are kept. A Codex file with comments that needs new keys is a conflict, because rewriting the TOML would lose the comments.
- Hooks that are already there are never replaced. A hook file that runs the project's `context_hooks.py` at every event, with the Git blocks that the manifest asks for, stays as it is, and `check_hooks.py` compares it. One that leaves out an event, such as `SessionStart`, names another folder, as after the project was moved, or blocks Git where `git_blocks` is `false`, or the reverse, is a conflict that names the command to replace it. So is one with other hooks. Claude Code also reads hooks from `.claude/settings.json`, so its own hooks can move there; otherwise leave that agent out of `context.hook_clients`.
- Codex's hook command has no quotes, so a space in the path of the project or of its Python is a conflict when the manifest asks for Codex's hooks.
- Context documents and an existing launcher are never overwritten, and an existing launcher that differs from the template is a conflict.
- A place where a folder must be and a file stands, or the reverse, is a conflict, also when the plan itself would make both, such as a `required_folders` entry named `CLAUDE.md`. So are two paths in the manifest that a link makes one file, since each write would undo the other.
- A manifest that gives Claude or Codex an access root outside the workspace folders is refused before planning. Workspace folders outside the project must already exist, because the script does not create them.

Resolve a conflict where it is: change the value in the named file to the manifest's, or change the manifest to match the file, then run setup again. Never move or recycle the file to get past a conflict: setup writes nothing while any conflict is left, so the file would just be gone. [Project venv](project-venv.md#switching-and-refusals) shows this for switching venvs.

A second run on an unchanged project plans no change and leaves every byte as it was. `--apply` checks this itself: after validating it plans once more and reports `setup_idempotence` as passed, or failed with what a second run would still change, where the validator run alone reports it as not run. Both count the same checks.

## What the routers and rules hold

[Routers and starting rules](routers-and-rules.md) gives the sections setup writes into each router, the shell form of the router commands, the order of the starting rules in `UNIVERSAL.md`, and what a project's brief and first checkpoints hold.

## Self-test

`scripts/initialize-project.py --self-test --work <approved temp folder>` builds sample projects in that folder and checks:

- the dry run, creation from a manifest, keeping existing files, and a second run that changes nothing;
- split-root projects and projects that span several repositories;
- the seven main documents and the order of their routes, the empty task list and its routes, and the defaults written into `DEFINITIONS.md` and `UNIVERSAL.md` with no rule left in a router;
- an entry added to each document through its script, the project tool map and document frontmatter;
- the project folder prefix;
- the project's venv, as [Project venv](project-venv.md#checks) lists;
- the router commands in both shell forms: PowerShell's parser and `sh -n` each accept all eight, and the task list's command runs with `--schema` through the path variables. A shell missing from the system is reported as skipped;
- refusal of unsafe, conflicting and retired manifests.
