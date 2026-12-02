# Workspace and access

Open when creating or checking a project's VS Code workspace folders and what Claude Code and Codex may read and write.

## Workspace folders

Choose one layout:

- Single-root: the context and the source are one repository.
- Split-root: the context, or the documentation, has its own folder beside one source repository.

Add other folders, called auxiliary roots, only when the owner has put them in the project's scope.

A hub project is a single-root manifest whose `source_root` is the context root and whose `auxiliary_roots` list the outside repositories or tool installations it works on. Use one hub instead of a workspace for each outside folder. Keep the hub's evidence, temp files and context in its own folder, and read each auxiliary root's own instructions before changing it.

By default a project is single-root with an empty `project.name_prefix`. A prefix such as `Kaizen_` goes in front of the project folder's name when setup gets `--name-prefix`, as [Initialization](initialization.md#a-prefix-on-the-project-folder) describes. Anything else a project does differently, such as its folder names or a split root, is written in its manifest; the skill assumes nothing for any one library of projects.

List the workspace folders in this order: the context root, then the source root when it is a different folder, then the approved auxiliary roots. Resolve each relative path against the workspace file before comparing it with the manifest.

Start from [the single-root template](../assets/single-root.code-workspace.template.json) or [split-root template](../assets/split-root.code-workspace.template.json), fill in its placeholders with a tool that writes JSON, and remove the settings that do not apply.

## Workspace settings

Give the window title the project's name, and start the terminal in the declared working folder.

Set `files.eol` to `\n` so project text files use LF, while keeping the reviewed bytes of existing files and any stricter rule a repository sets for the files it generates.

Set a Python interpreter and its activation only when the project uses Python; do not require one interpreter for every project.

Add search exclusions for caches and project files only when they hide generated clutter and no maintained source.

Keep workspace folder paths relative where you can, then check the order and the folders they resolve to.

## Windows terminal

On Windows, declare `workspace.terminal` so the VS Code terminal opens as a Developer PowerShell with the project's Python environment, and set `automatic_python_activation` to false so the Python extension does not activate the environment a second time:

```json
"terminal": {
  "profile_name": "Developer PowerShell",
  "developer_shell": true,
  "architecture": "amd64",
  "python_venv": "${workspaceFolder:Example}/.venv",
  "environment": {}
}
```

Setup makes that profile the default under `terminal.integrated.profiles.windows` and keeps the standard `PowerShell` profile beside it. In `terminal.integrated.env.windows` it sets `PROJECT_TERMINAL_ROOT` to `terminal_cwd`, `PROJECT_PYTHON_VENV` to `python_venv`, and each `environment` entry.

When `developer_shell` is true, the profile finds the newest Visual Studio or Build Tools installation with `vswhere -products '*'` and runs its `Launch-VsDevShell.ps1` with `-Arch` and `-HostArch` set to `architecture` (`amd64` or `x86`) and `-SkipAutomaticLocation`, unless `VSCMD_VER` shows that a developer shell is already loaded. It then runs the environment's `Scripts/Activate.ps1` when `python_venv` is set, and changes to `PROJECT_TERMINAL_ROOT`. When the installation or the environment is missing, it prints a warning and the terminal stays open.

`environment` cannot set PATH or the two names setup uses. The Developer Shell adds Visual Studio's tool folders to that terminal's PATH only, and nothing is saved. The validator compares the default profile, the profile and each variable with the declaration.

## What each agent may reach

The manifest lists Claude's access and Codex's access separately, and the skill requires both lists. Claude's list must stay inside the workspace.

Claude Code's Edit and Write tools reach only the VS Code workspace folders and what is inside them when `blockWritesOutsideWorkingDirectories` is on. Listing a folder in `permissions.additionalDirectories` does not widen that, and `/add-dir` is not available in the VS Code extension. So make every Claude access root a workspace folder or a folder inside one. Codex's writable roots may differ from the workspace.

Start from [the Claude settings template](../assets/claude-settings.template.json) and [Codex config template](../assets/codex-config.template.toml), then read the JSON and TOML they produce with a strict parser.

Before setting `TEMP` and `TMP` inside the project for Codex, state in the manifest whether Codex keeps the inherited system temp folder out of its writable folders, and check that it does; the template turns this on.

A temp folder inside the project is recommended, but each temp folder is a choice in the manifest, not a fixed `work` path.

The Claude template blocks writes outside the workspace and starts with no Git denials. A project may change either. Network access, compaction, model choice, personality and extra tool folders are also the project's decisions.

Record those decisions in `providers.claude.settings` and `providers.codex.settings` as dotted keys with exact values, such as `"idleCompaction": false` or `"model_auto_compact_token_limit": 420000`. Setup writes them and the validator compares them. These maps cannot name a key that the access lists already set (access roots, temp folders, the block on outside writes, denials, temp inheritance and network access) or a PATH variable.

Shared, reviewed project settings belong in `.claude/settings.json`. `.claude/settings.local.json` holds one person's settings for their own machine, is not committed, and wins over the shared file for the same setting. Keep nothing there that the manifest declares, because the validator reads only the shared file.

## Project skill links

Claude Code loads project skills from `.claude/skills` and Codex from `.agents/skills`. To use a maintained skill without copying it, list each link in `skill_links` with its `link` path inside the project and the absolute `target` folder that holds `SKILL.md`. Setup creates directory junctions on Windows and symbolic links elsewhere, and the validator checks that each link leads to its target.

## PATH

Never save, create, reorder, replace or rebuild the Process, User or Machine PATH unless the project has approved that exact change.

PATH keys under `terminal.integrated.env.*`, and PATH keys in the `env` map of a named terminal profile or the automation profile, replace the process PATH; treat them as that change, not as ordinary workspace settings.

Treat a CMD `path` assignment and every PowerShell way of assigning it, written directly, in braces, through the `Env:` drive or with the process target, as the same protected change. A hyphenated PowerShell name such as `Join-Path` or `Test-Path` is not the CMD command.

An existing PATH change limited to one process may stay only when the manifest names it and ties it to the SHA-256 of the exact reviewed file; keeping it does not allow copying or changing it.

## Existing files

Read the existing workspace and provider files before setup, keep the keys and content that setup does not manage, and make sure a second run changes nothing.

Do not adopt, move or delete old context, provider, workspace, installation or tool files just because they exist.

Name in the manifest the paths the workflow owns that must stay, and report a second run as not run when it was not tried.
