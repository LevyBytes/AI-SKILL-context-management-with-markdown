# Single setup tasks

Open when a project needs one part of its setup made or repaired, such as its terminal, without a manifest or the full setup.

## Choosing a script

Each script does one task. `set_research_browser.py` serves every project and needs only the folder that the user chose; the others need only the project's folder:

| Task | Script | Writes |
| --- | --- | --- |
| Make the VS Code workspace file, or add its missing title, terminal folder and LF setting | `set_workspace.py` | the workspace file |
| Give the workspace a Windows terminal that activates the project's venv | `set_terminal.py` | the workspace file |
| Point the workspace at a Python venv, or make the venv first | `set_venv.py` | the workspace file, and the venv with `--create` |
| Add a folder to the workspace and to what each agent may write to | `add_folder.py` | the workspace file, `.claude/settings.json`, `.codex/config.toml` |
| Give each agent a temp folder in the project | `set_temp_folders.py` | the temp folders, `.claude/settings.json`, `.codex/config.toml` |
| Keep agents from committing, pushing and changing pull requests | `set_git_blocks.py` | `.claude/settings.json` |
| Make a Chrome profile for finding studies, where the user adds the Playwright Extension | `set_research_browser.py` | the profile's folder, which the user chooses |
| Write the Windows launcher | `make_launcher.py` | `open_<project>_vscode.cmd` |
| Add missing routers, brief, checkpoints and records | `add_context.py` | the missing documents, the tool map, and the copies in `context/scripts/` and `context/manuals/` |

These tasks have scripts of their own elsewhere:

- `copy_tools.py` refreshes the project's copies of the context scripts and manuals, as [Initialization](initialization.md) describes.
- `check_hooks.py --install` installs one agent's hooks, as [Hooks](context_management/hooks.md) describes.
- `link_skills.py` links skills, as [Skill links](skill-links.md) describes.

Use [the full setup](initialization.md) for a new project that needs most of these, or one whose setup a manifest should record and the validator should check.

## Running one

```text
python scripts/setup_tasks/set_terminal.py --project-root <project folder> --venv <venv folder>
```

1. Run the script without `--apply`. It prints its plan and writes nothing.
2. Show the owner the plan. Settings, access and hook changes need the owner's approval. A request to initialize a project covers installing its hooks; a request for one of these tasks does not.
3. Run the same command with `--apply`. The script writes its files, then plans again and fails if a second run would still change anything.

No two folders of a workspace get one name. A folder without a `name` of its own has its folder's name, as in VS Code, so `set_workspace.py` and `add_folder.py` stop when another folder already has the name they would give; give that folder another `name` in the workspace file first.

Give `set_workspace.py`, `make_launcher.py` and `add_context.py` the text the owner puts in front of every project folder's name, such as `--name-prefix Kaizen_`. They leave it out of the window title, the launcher's name and the headings of the brief and the routers.

`set_terminal.py --no-venv` writes a profile that activates no Python environment. VS Code's Python extension can still activate the workspace's interpreter in it, since the script leaves the extension's settings as they are.

The scripts find the project's workspace file when it is the only one in the project folder or one level down. Name it with `--workspace` when there are several. One that lies outside the project, also through a link, is refused before it is read. `add_folder.py`, `set_temp_folders.py` and `set_git_blocks.py` change the settings of each agent whose settings file the project already has; name others with `--harness`.

`set_git_blocks.py` writes only Claude Code's deny entries. The hook that refuses every other Git command that changes something, and the only block Codex has, comes with the project's hooks. When a project lacks that hook, its hook file does not run it for every shell tool or still names the folder that the project was moved from, or its copies are damaged or older than the blocks, the script prints an `OPEN` line with the command that fixes it. For a project with neither `CLAUDE.md` nor `AGENTS.md`, that is `add_context.py` first, which writes the router and the copies, then the hooks. A `KEEP` line speaks for the files alone: the agent runs the hook only once the project and its hooks are trusted. [Git blocks](git-blocks.md) explains both layers.

`add_context.py` writes the routers and checkpoints of Claude Code, Codex and Gemini, or only of the agents that `--harness` names. `--harness gemini` adds `GEMINI.md` to a project that has an `AGENTS.md`, which it imports and leaves as it is. `--separate` writes a full router for each agent instead, as [Shared or separate contexts](routers-and-rules.md#shared-or-separate-contexts) explains.

`set_research_browser.py --profile <folder>` makes the profile that [the study browser](study-browser.md) uses. Ask the user where it goes and suggest `$DEVROOT/tools/chrome-research-extension`. Chrome keeps the extension inside the profile, so the one folder holds both. With `--apply` the script opens the user's Chrome on the profile, at the extension's page in the Chrome Web Store, and the user presses "Add to Chrome"; no script can do that for them. The same command then says whether the extension is there.

The exit status is 0 when the work is planned or done, 1 when it failed and 2 when the script refused.

## What stays as it is

A script adds what is missing and keeps everything else in the file. A value that differs from the one it would write, a file where a folder must be, also above the venv that `set_venv.py --create` makes, or a folder where a file must be, is a `CONFLICT`, and then it writes nothing. A workspace that names the venv by its folder instead of its interpreter, which VS Code accepts too, already has the right value and keeps it. Change that value in the file by hand, or give the script the value the file has. `make_launcher.py` refuses a temp folder when a file stands at its place or above it. A context document that exists is never overwritten; the copies of the skill's scripts and manuals are updated to match the skill.

A workspace file with comments is refused, because writing it again would drop them.

## Projects with a manifest

The scripts neither read nor change a setup manifest. When the project keeps one, put the same value in it, such as `workspace.terminal` or `workspace.python_venv`, so the validator checks what the project now has. The scripts share the full setup's planning code, so both write the same values.

## Self-test

`set_research_browser.py` is tested by `scripts/tests/test_set_research_browser.py`. Each other script has `--self-test --work <folder>`. It checks that a dry run writes nothing, that `--apply` writes only that task's files, that a second run changes nothing, and that conflicts are refused with nothing written.
