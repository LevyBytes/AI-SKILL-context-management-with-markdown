# VS Code workspace and access

Open when creating or checking a project's VS Code workspace folders and what Claude Code and Codex may read and write.

## Workspace folders

Choose one layout:

- Single-root: the context and the source are one repository.
- Split-root: the context, or the documentation, has its own folder beside one source repository.

Add other folders, called auxiliary roots, only when the owner has put them in the project's scope. The master setup adds one to every project: the shared research store that `RESEARCH` names, as a workspace folder named `RESEARCH`, or `RESEARCH store` where the project's own folder has that name, and an access root for both agents, so each project reads and writes the one store without a link, as [Research store](research-store.md) describes.

A hub project is a single-root manifest whose `source_root` is the context root and whose `auxiliary_roots` list the outside repositories or tool installations it works on. Use one hub instead of a workspace for each outside folder. Keep the hub's evidence, temp files and context in its own folder, and read each auxiliary root's own instructions before changing it.

By default a project is single-root with an empty `project.name_prefix`. A prefix such as `Kaizen_` goes in front of the project folder's name when setup gets `--name-prefix`, as [Initialization](initialization.md#a-prefix-on-the-project-folder) describes. Anything else a project does differently, such as its folder names or a split root, is written in its manifest; the skill assumes nothing for any one library of projects.

List the workspace folders in this order: the context root, then the source root when it is a different folder, then the approved auxiliary roots. Resolve each relative path against the workspace file before comparing it with the manifest.

Start from [the single-root template](../assets/single-root.code-workspace.template.json) or [split-root template](../assets/split-root.code-workspace.template.json), fill in its placeholders with a tool that writes JSON, and remove the settings that do not apply.

## Workspace settings

Give the window title the project's name without the owner's prefix, followed by the open file, as the templates do, and start the terminal in the declared working folder.

Set `files.eol` to `\n` so project text files use LF, while keeping the reviewed bytes of existing files and any stricter rule a repository sets for the files it generates.

Give the project its own venv in `workspace.python_venv`, never the venv that runs the context scripts, and set `null` when the project uses no Python. Setup asks the owner for an existing venv or a new one, can make the new one, and points both the interpreter and the terminal at it, as [Project venv](project-venv.md) describes. A venv written as `${workspaceFolder:Example}/.venv` stays relative to the workspace.

Add search exclusions for caches and project files only when they hide generated clutter and no maintained source.

Keep workspace folder paths relative where you can, then check the order and the folders they resolve to.

## Windows terminal

On Windows, `workspace.terminal` makes the VS Code terminal open as a Developer PowerShell with the project's Python environment, and `automatic_python_activation` set to false keeps the Python extension from activating the environment a second time. Both manifest templates declare this, and master setup turns `developer_shell` off where the Visual Studio Installer is missing. For a project that only needs its terminal set up, run [`set_terminal.py`](setup-tasks.md) instead of a full setup:

```json
"terminal": {
  "profile_name": "Developer PowerShell",
  "developer_shell": true,
  "architecture": "amd64",
  "environment": {}
}
```

Setup makes that profile the default under `terminal.integrated.profiles.windows` and keeps the standard `PowerShell` profile beside it. In `terminal.integrated.env.windows` it sets `PROJECT_TERMINAL_ROOT` to `terminal_cwd`, `PROJECT_PYTHON_VENV` to the folder `workspace.python_venv` names, and each `environment` entry.

When `developer_shell` is true, the profile finds the newest Visual Studio or Build Tools installation with `vswhere -products '*'` and runs its `Launch-VsDevShell.ps1` with `-Arch` and `-HostArch` set to `architecture` (`amd64` or `x86`) and `-SkipAutomaticLocation`, unless `VSCMD_VER` shows that a developer shell is already loaded. It then runs the venv's `Scripts/Activate.ps1` when the project has one, and changes to `PROJECT_TERMINAL_ROOT`. When the installation or the environment is missing, it prints a warning and the terminal stays open.

`environment` cannot set PATH or the two names setup uses. The Developer Shell adds Visual Studio's tool folders to that terminal's PATH only, and nothing is saved. The validator compares the default profile, the profile and each variable with the declaration.

## What each agent may reach

The manifest lists Claude's access and Codex's access separately, and the skill requires both lists. Every folder either agent writes to must also be a workspace folder or inside one; setup refuses a manifest that breaks this, and the validator checks both agents' settings against the workspace.

A folder that Claude Code or Codex must write to goes in two places: the VS Code workspace's `folders`, and each agent's project settings, `permissions.additionalDirectories` in `.claude/settings.json` for Claude Code and `sandbox_workspace_write.writable_roots` in `.codex/config.toml` for Codex. Setup writes both settings from the manifest's access roots and the workspace folders from its context, source and auxiliary roots, so a folder outside the project that needs writing is both an auxiliary root and an access root.

The settings alone are not enough. With `blockWritesOutsideWorkingDirectories` on, Claude Code's Edit and Write tools in the VS Code extension refuse a folder that is only in `additionalDirectories`, even though the session lists it as a working directory, and `/add-dir` is not available there. After adding a folder, close the project's VS Code window and open it again so both agents pick it up.

Start from [the Claude settings template](../assets/claude-settings.template.json) and [Codex config template](../assets/codex-config.template.toml), then read the JSON and TOML they produce with a strict parser.

Before setting `TEMP` and `TMP` inside the project for Codex, state in the manifest whether Codex keeps the inherited system temp folder out of its writable folders, and check that it does; the template turns this on with `exclude_tmpdir_env_var` for `$TMPDIR` and `exclude_slash_tmp` for `/tmp`. Outside Windows setup sets `TMPDIR` to the same folder, since most tools there read only that and would otherwise be refused `/tmp`.

A temp folder inside the project is recommended, and the templates use `work/temp` for Claude Code and `work/tmp` for Codex; each is a choice in the manifest. The templates write the temp folders with `/`, which works on every system, and setup writes them into the Claude and Codex settings in the system's own form.

Codex reads a project's `.codex/config.toml` and `.codex/hooks.json` only once the owner trusts the project in Codex; until then its writable roots, `TEMP` and `TMP` are not in effect, even though the files are right. The validator reads the trust entry in the user's Codex `config.toml` and reports `codex_project_trust` as not run until it is there. Each hook then needs its own approval in every Codex client, as [the hooks manual](context_management/hooks.md) describes.

The Claude template blocks writes outside the workspace, and a project may change that. [Git blocks](git-blocks.md) keep agents from committing, pushing and changing pull requests. Network access, compaction, model choice, personality and extra tool folders are also the project's decisions.

Record those decisions in `providers.claude.settings` and `providers.codex.settings` as dotted keys with exact values, such as `"idleCompaction": false` or `"model_auto_compact_token_limit": 420000`. Setup writes them and the validator compares them. These maps cannot name a key that the access lists already set (access roots, temp folders, the block on outside writes, denials, temp inheritance and network access) or a PATH variable.

Shared, reviewed project settings belong in `.claude/settings.json`. `.claude/settings.local.json` holds one person's settings for their own machine, is not committed, and wins over the shared file for the same setting. Keep nothing there that the manifest declares, because the validator reads only the shared file.

## Project skill links

A project uses a maintained skill without copying it by linking it into `.claude/skills` for Claude Code and `.agents/skills` for Codex, declared in the manifest's `skill_links` or `skill_sources`. [Skill links](skill-links.md) covers both keys, the link script and the search exclusion each link needs.

## PATH

Never save, create, reorder, replace or rebuild the Process, User or Machine PATH unless the project has approved that exact change.

PATH keys under `terminal.integrated.env.*`, and PATH keys in the `env` map of a named terminal profile or the automation profile, replace the process PATH; treat them as that change, not as ordinary workspace settings.

Treat a CMD `path` assignment and every PowerShell way of assigning it, written directly, in braces, through the `Env:` drive or with the process target, as the same protected change. A hyphenated PowerShell name such as `Join-Path` or `Test-Path` is not the CMD command.

An existing PATH change limited to one process may stay only when the manifest names it and ties it to the SHA-256 of the exact reviewed file; keeping it does not allow copying or changing it.

## Existing files

Read the existing workspace and provider files before setup, keep the keys and content that setup does not manage, and make sure a second run changes nothing.

Do not adopt, move or delete old context, provider, workspace, installation or tool files just because they exist.

Name in the manifest the paths the workflow owns that must stay. Setup's `--apply` plans a second run itself; report it as not run only when it was not tried.
