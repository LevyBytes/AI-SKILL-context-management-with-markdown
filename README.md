# Context Management with Markdown Agent Skill for Claude Code and Codex

![Context Management with Markdown agent skill: Context Routers, Checkpoints, Setup Validation](.github/readme-banner.svg)

> [!WARNING]
> **Work in progress.** Use this skill to learn how to preserve project decisions across Claude Code and Codex sessions and other agent harnesses as support is added for them. Recording a decision in Markdown does not guarantee that an agent will find it when needed or apply it correctly.
>
> I’m developing [SAVMI](https://github.com/LevyBytes/agent-kaizen) (Scope, Adapt, Verify, Manage, Improve). SAVMI is an engineering framework with human authority and continual improvement at its core. I am currently researching agent output performance improvements in this regard.

## What this skill provides

Claude Code and Codex can share a project brief, the decisions behind it and a list of approved tasks. Each agent has its own checkpoint for resuming work. For example, Claude Code can record a change and the tests still needed, then Codex can compare that change with your original requirements.

- **Project instructions.** Short Markdown files point agents to the relevant decisions, specifications and evidence. The full workspace includes `CLAUDE.md`, `AGENTS.md` and `GEMINI.md`, which imports `AGENTS.md` for Google's Antigravity and Gemini CLI. The agents share their instructions by default, or [each can have its own](references/routers-and-rules.md#shared-or-separate-contexts). A project for Codex CLI alone uses `AGENTS.md`. Hooks and task claims support Claude Code and Codex only.
- **Project records.** Python scripts maintain the task list in `context/TASKS.json` and the Markdown records in `context/`. A task cites the original approval in the session log.
- **Hooks.** Project setup installs them unless its manifest leaves them out. Once trusted, hooks can supply the active task, checkpoint and applicable rules at startup and after compaction. They can also surface prior findings about files an agent reads or edits.
- **Git stays with you.** Agents can read a repository, but [commands that change it are refused](references/git-blocks.md), including commits, pushes and pull requests. A project can turn this off.
- **Setup and validation.** A manifest records the intended project layout. You can check the project against it and verify the machine and selected clients separately or together.

The [Table of Context](#table-of-context) also covers VS Code workspaces, the Windows launcher, shared skills, local research and reference documentation.

**Testing status.** The repository includes activation cases and script tests. Windows and Linux regression checks cover setup, task records and hooks. A fresh installation by an agent followed by a successful task in a new session still needs verification on the current revision.

## Install

### Choose your installation method

| Goal | Where to start |
| --- | --- |
| Set up a new machine and first project | [Master setup](#master-setup) checks what is available and proposes the missing pieces. |
| Use an existing environment or adopt a project | [Setup and recovery](references/setup-readiness.md) helps you reuse installed tools, your Python environment and any existing project manifest. |
| Use Codex CLI without VS Code or Claude Code files | Choose `codex-cli` for `project_mode` in [master setup](#master-setup). |
| Let agents discover the skill without configuring a project | [Quick install](#quick-install) takes one command. [This skill only](#this-skill-only) links a shared copy into your account. |

### Ask an agent to set up your project

You can paste this request into a fresh session. Adjust the client and project location to suit your setup.

> Use the Context Management with Markdown skill at <https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown> to set up my development environment and the project in this folder for Codex CLI only. Follow the skill’s setup and recovery guide. Check what I already have, ask about missing decisions and show me the plan before making changes. Wait for my approval. Keep the setup manifest and tell me what you verified, what failed and what I still need to do in the client.

### Master setup

[Master setup](references/master-setup.md) checks `DEVROOT`, `DEVSKILLS`, `DEVTOOLS` and `RESEARCH`, the Python environment and available tools. You can reuse an existing Python 3.12 or newer virtual environment for the context tools. Setup can offer missing tools, account links, project files and hooks. Review each choice, especially installations and changes to PATH.

1. You can download the repository from GitHub with **Code → Download ZIP**. On Windows, check the source before using **Properties → Unblock** if the ZIP is marked as downloaded.
2. After unpacking, the starter is `setup.cmd` on Windows or `sh setup.sh` on Linux. If Python is missing, the starter can ask separately about installing it.
3. Choose the project layout. The default `full` mode prepares a VS Code workspace for both harnesses. The `codex-cli` mode omits the workspace, launcher and Claude Code files. Tool installs, account links, extensions and hooks are separate choices.
4. Review the proposed changes before approving each stage. For a project, keep the path to `work/<stamp>_context_setup/setup-manifest.json` that setup reports. Then [verify the installation](#verify-your-installation).

For an agent, detection starts with `setup.cmd -Detect` on Windows or `sh setup.sh --detect` on Linux. Windows lists candidate interpreters without running them. Once you approve an executable, the agent can repeat detection with `-InspectionPython` and its absolute path to see the Python questions. Linux detection needs Python 3.12 or newer. [Setup and recovery](references/setup-readiness.md) explains what to do if a prerequisite is missing.

### Quick install

This needs [Node.js](https://nodejs.org/en/download) 22.20 or newer and [Git](https://git-scm.com/downloads), and uses the open source [skills CLI](https://github.com/vercel-labs/skills):

```sh
npx skills add LevyBytes/AI-SKILL-context-management-with-markdown
```

It asks which of your agents should get the skill, and whether to install it for the current project or your whole account. The CLI sends anonymous usage data to [skills.sh](https://www.skills.sh/), such as the repository, the skill and the agents you chose, and asks it for the skill's security audit results. Setting `DISABLE_TELEMETRY=1` turns off both.

This adds the skill only. For a configured project, use [master setup](#master-setup).

### This skill only

These directions make the skill available to Claude Code and Codex. They leave project initialization, hook installation and trust for later. A shared copy saves space and lets both agents see updates to the skill. Projects keep their own copies of scripts and manuals, which you can [refresh separately](#refresh-project-tools).

The examples use `DEVSKILLS` for the shared folder, `D:\dev\SKILLS` on Windows or `~/dev/SKILLS` on Linux. You can choose another folder. Cloning the repository requires [Git](https://git-scm.com/downloads).

<details>
<summary>Windows directions - expand for commands</summary>

These commands run in PowerShell.

[`install_skill.py`](https://github.com/LevyBytes/AI-skill-drafting/blob/HEAD/scripts/install_skill.py), from the skill-drafting skill, does every step in this section in one run. It needs Python 3.12 or newer and Git. It prints each step as it goes; without `--apply` it prints the plan and changes nothing.

This downloads `install_skill.py` into the current folder:

```powershell
Invoke-WebRequest -UseBasicParsing -Uri "https://raw.githubusercontent.com/LevyBytes/AI-skill-drafting/HEAD/scripts/install_skill.py" -OutFile install_skill.py
```

This installs the skill: it saves `DEVSKILLS` as `D:\dev\SKILLS` for your Windows account when it is not saved yet, makes the folders, copies the repository into `SKILLS\context-management-with-markdown` and links it into `~/.claude/skills` and `~/.agents/skills`. Open a new terminal afterwards so it has `DEVSKILLS`:

```powershell
python install_skill.py --repository https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown --skills-root "D:\dev\SKILLS" --apply
```

To run each step yourself instead:

This saves `DEVSKILLS` for your Windows account, so every terminal opened from now on has it:

```powershell
setx DEVSKILLS "D:\dev\SKILLS"
```

This sets `DEVSKILLS` in the current terminal too, since `setx` reaches only terminals opened afterwards:

```powershell
$env:DEVSKILLS = "D:\dev\SKILLS"
```

This makes the `dev` folder on drive D:, and changes nothing if it already exists:

```powershell
New-Item -ItemType Directory -Force -Path "D:\dev"
```

This makes the `SKILLS` folder inside `dev`, at the path `DEVSKILLS` holds:

```powershell
New-Item -ItemType Directory -Force -Path $env:DEVSKILLS
```

This copies the skill's repository into a folder of the skill's own name, `context-management-with-markdown`, without the repository's `AI-SKILL-` prefix:

```powershell
git clone https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown "$env:DEVSKILLS\context-management-with-markdown"
```

Linking takes four commands, which make the agents' skills folders and link the skill into them. This skill's own [`link_skills.py`](scripts/install/link_skills.py) does all four in one run, and this command uses it instead.

This links the skill into `~/.claude/skills` and `~/.agents/skills`, making either folder when it is missing. The script reads the skills folder from `DEVSKILLS`, needs Python 3.12 or newer, and links every skill in `SKILLS` when `--skill` is left out:

```powershell
python "$env:DEVSKILLS\context-management-with-markdown\scripts\install\link_skills.py" --skill context-management-with-markdown --apply
```

Without the script, these four commands do the same by hand:

This makes Claude Code's personal skills folder, `~/.claude/skills`, and changes nothing if it already exists:

```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.claude\skills"
```

This links the skill into it as a directory junction, a Windows folder link that needs no administrator rights, so Claude Code loads the copy in `SKILLS`:

```powershell
New-Item -ItemType Junction -Path "$HOME\.claude\skills\context-management-with-markdown" -Target "$env:DEVSKILLS\context-management-with-markdown"
```

This makes Codex's personal skills folder, `~/.agents/skills`, and changes nothing if it already exists:

```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.agents\skills"
```

This links the skill into it the same way, so Codex loads the same copy:

```powershell
New-Item -ItemType Junction -Path "$HOME\.agents\skills\context-management-with-markdown" -Target "$env:DEVSKILLS\context-management-with-markdown"
```

</details>

<details>
<summary>Linux directions - expand for commands</summary>

These commands run in bash.

[`install_skill.py`](https://github.com/LevyBytes/AI-skill-drafting/blob/HEAD/scripts/install_skill.py), from the skill-drafting skill, does every step in this section in one run. It needs Python 3.12 or newer and Git. It prints each step as it goes; without `--apply` it prints the plan and changes nothing.

This downloads `install_skill.py` into the current folder:

```sh
curl -fsSLO https://raw.githubusercontent.com/LevyBytes/AI-skill-drafting/HEAD/scripts/install_skill.py
```

This installs the skill: it saves `DEVSKILLS` as `~/dev/SKILLS` in your shell's startup file when it is not saved yet, makes the folders, copies the repository into `SKILLS/context-management-with-markdown` and links it into `~/.claude/skills` and `~/.agents/skills`. Open a new terminal afterwards so it has `DEVSKILLS`:

```sh
python3 install_skill.py --repository https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown --skills-root ~/dev/SKILLS --apply
```

To run each step yourself instead:

This saves `DEVSKILLS` in `~/.bashrc`, so every terminal opened from now on has it:

```sh
echo 'export DEVSKILLS="$HOME/dev/SKILLS"' >> ~/.bashrc
```

This sets `DEVSKILLS` in the current terminal too, since bash reads `~/.bashrc` only when a terminal starts:

```sh
export DEVSKILLS="$HOME/dev/SKILLS"
```

This makes the `dev` folder in your home folder, and changes nothing if it already exists:

```sh
mkdir -p ~/dev
```

This makes the `SKILLS` folder inside `dev`, at the path `DEVSKILLS` holds:

```sh
mkdir -p "$DEVSKILLS"
```

This copies the skill's repository into a folder of the skill's own name, `context-management-with-markdown`, without the repository's `AI-SKILL-` prefix:

```sh
git clone https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown "$DEVSKILLS/context-management-with-markdown"
```

Linking takes four commands, which make the agents' skills folders and link the skill into them. This skill's own [`link_skills.py`](scripts/install/link_skills.py) does all four in one run, and this command uses it instead.

This links the skill into `~/.claude/skills` and `~/.agents/skills`, making either folder when it is missing. The script reads the skills folder from `DEVSKILLS`, needs Python 3.12 or newer, and links every skill in `SKILLS` when `--skill` is left out:

```sh
python3 "$DEVSKILLS/context-management-with-markdown/scripts/install/link_skills.py" --skill context-management-with-markdown --apply
```

Without the script, these four commands do the same by hand:

This makes Claude Code's personal skills folder, `~/.claude/skills`, and changes nothing if it already exists:

```sh
mkdir -p ~/.claude/skills
```

This links the skill into it as a symbolic link, so Claude Code loads the copy in `SKILLS`:

```sh
ln -s "$DEVSKILLS/context-management-with-markdown" ~/.claude/skills/context-management-with-markdown
```

This makes Codex's personal skills folder, `~/.agents/skills`, and changes nothing if it already exists:

```sh
mkdir -p ~/.agents/skills
```

This links the skill into it the same way, so Codex loads the same copy:

```sh
ln -s "$DEVSKILLS/context-management-with-markdown" ~/.agents/skills/context-management-with-markdown
```

</details>

## Supported agents

This is a standard [Agent Skills](https://agentskills.io/) folder. The shared copy from [This skill only](#this-skill-only) is linked into both folders in this table, so every agent listed can find it.

| Agent | Loads the skill from | Name for `npx skills add --agent` |
| --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills` | `claude-code` |
| [Codex](https://developers.openai.com/codex/skills) | `~/.agents/skills` | `codex` |
| [Google Antigravity](https://antigravity.google/docs/skills) app and CLI | `~/.agents/skills` | `antigravity-cli` |
| [GitHub Copilot](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills) | `~/.agents/skills` | `github-copilot` |
| [Cursor](https://cursor.com/docs/skills) | `~/.agents/skills` | `cursor` |
| [Pi](https://pi.dev/docs/latest/skills) | `~/.agents/skills` | `pi` |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness/blob/HEAD/packages/skill/skill-filesystem/README.md) | `~/.agents/skills` | none of its own; installing for `codex` fills the folder it reads |

The standalone Antigravity IDE is not in the table, because the shared copy does not reach it: it loads skills for your whole account from `~/.gemini/config/skills`. To install it there, add `--agent antigravity --global` to the quick install command.

The skill is used with Claude Code and Codex. For the other agents, the folder comes from each agent's own documentation, and the skill has not been tried in them yet. Project setup, hooks and task records are built for Claude Code and Codex; the other agents load the skill and its reference pages only.

## Verify your installation

For a project set up with hooks, check these three things before relying on the next session.

1. **Machine and project.** Keep the manifest and use the selected tools interpreter for [validation](references/validation.md). A project check alone can pass while machine settings are missing.
2. **Client trust and activity.** Review the project and hook commands before granting trust. In Codex CLI, use `/hooks`. In Codex for VS Code, use **Settings → Hooks** or **Review hooks**. In Claude Code, review workspace trust. Start a fresh session in each selected client, send a message and let the turn finish.
3. **Usable task records.** Ask the agent to run the [combined check](references/setup-readiness.md#completion) with `--clients` and the relevant names from `claude`, `codex-cli` and `codex-vscode`. Then approve a small task and confirm the agent can record it against your request. Hook activity alone cannot demonstrate that task approval works.

If you omitted hooks, you can still check the project against its manifest. Report hook activity as unverified. If you installed only the skill, check that your agent can find it before requesting project setup.

## Use

For a configured project, try a request like this.

> Review the current change against the original specification and my recorded decisions. Show me which requirements have tests, what remains unverified and what needs a decision. Leave the files unchanged.

To resume work in another session, you can ask for a readback before authorizing changes.

> Read the active task and checkpoint. Summarize the last verified result, the remaining work and the first action you recommend. Wait for my approval.

### Recover an incomplete installation

If project files exist but the manifest is missing, master setup can restore it using the same project folder and answers. Review the plan even if the only proposed change is saving the manifest. If you already have a valid manifest, keep it and check the [machine preferences](references/machine-maintenance.md) before repeating setup. The [recovery guide](references/setup-readiness.md) covers missing tools, interrupted setup and client checks.

### Refresh project tools

Use `copy_tools.py` when you only need the project's scripts and manuals. It does not set machine variables, create the full set of project records, install hooks or grant trust. For a new project, start with [master setup](#master-setup).

The copy script updates differing copies to the versions in the shared skill. Preview the plan before applying it if you have edited project copies. The script takes the folder containing `CLAUDE.md` or `AGENTS.md` and writes to `context/`, creating that folder if needed. It requires Python 3.12 or newer. Without `--apply` it previews the copies. The examples assume the Python command in your terminal runs the selected tools interpreter.

On Windows, in PowerShell, this copies the tools into `D:\dev\PROJECTS\Kaizen_Planner\context\`:

```powershell
python "$env:DEVSKILLS\context-management-with-markdown\scripts\copy_tools.py" --project-root "D:\dev\PROJECTS\Kaizen_Planner" --apply
```

On Linux, in bash, this copies the tools into `~/dev/PROJECTS/Kaizen_Planner/context/`:

```sh
python3 "$DEVSKILLS/context-management-with-markdown/scripts/copy_tools.py" --project-root ~/dev/PROJECTS/Kaizen_Planner --apply
```

You can ask for a preview before refreshing. After applying the updates, repeat the [client checks](#verify-your-installation).

> Check whether this project’s context scripts and manuals match the shared skill. Report any differences and show me the proposed updates before changing files.

## Table of Context

| Reference | Covers |
| --- | --- |
| [Context management](references/context-management.md) | Where each kind of fact lives; router lines that say when to open a document and what it holds; the router sections both agents share and each agent's own objectives and resume point; routers that are generated or kept by hand; the main documents `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md`, `DEBRIEF.md` and `VULNERABILITIES.md`, how they break out by topic, and the document of its own each other repository gets, except for definitions and universal rules; where the owner's rules and a task's approvals go; the checkpoint; compaction and resuming; spotting stale context; the manual cites the studies behind it |
| [Document frontmatter](references/document-frontmatter.md) | The type, description and time of the last change at the top of each context document, and the scripts that refresh and check them; the manual cites the studies behind it |
| [SAVMI](references/savmi.md) | LevyBytes’s optional guide to product design, guided iteration, verification, work management, and continual improvement |
| [Owner decisions](references/owner-decisions.md) | Searching recorded rules by wording or tag, writing and checking each rule's metadata, finding the owner's original messages in the session logs, how long the logs are kept, and bringing an older decision record up to the standard; the manual cites the studies behind it |
| [Rule metadata](references/rule-metadata.md) | The block under each rule: an ID of 12 characters from a SHA-256 hash that never changes, the SHOULD strength from RFC 2119, a type of permission, prohibition or duty from W3C ODRL, design, implementation and runtime tags, the date it last changed, the one message it came from and the lint that checks it, with the reason and source for each; the manual cites the studies behind it |
| [Features](references/context_management/features.md) | `features.py`, which takes one JSON call at a time to create a project's feature documents, named from up to three nouns of the project's folder name; add entries that cite the owner's message, each on one line with its metadata; update them by ID; and split a document by topic before it reaches 100 lines. `custom_lint_features.py` checks hand edits; the manual cites the studies behind it |
| [Blockers](references/context_management/blockers.md) | `blockers.py`, the same kind of calls for problems in the codebase that block work, each citing the session record that shows it by line and exact excerpt and listing its related files in `codebase`; `custom_lint_blockers.py` also reports a related file that has moved or gone; the manual cites the studies behind it |
| [Gotchas](references/context_management/gotcha.md) | `gotcha.py`, the same calls for gotchas (an agent breaks an owner instruction or rule, takes a logical shortcut to avoid an instruction or rule, acts on an unverified assumption, or contradicts its own plan), each naming its MAST failure modes, citing the session record where the mistake shows and listing its related files; `custom_lint_gotcha.py` also reports an unknown failure mode; the manual cites the studies behind it |
| [Debrief](references/context_management/debrief.md) | `debrief.py`, the same calls for what a finished task learned about the code that the code does not show (a root cause, an approach that failed, files that change together or a constraint), each naming its files with a hash of each; the hooks send an entry when a session reads or edits one of its files, `tasks.py verify` takes the task's debrief, and the manual cites the studies behind it |
| [Vulnerabilities](references/context_management/vulnerabilities.md) | `vulnerabilities.py`, the same calls for suspected weaknesses in a project's code, each citing the session record that raised the concern and listing the files involved; `custom_lint_vulnerabilities.py` also reports a listed file that has moved or gone; the manual cites the studies behind it |
| [Definitions](references/context_management/definitions.md) | `definitions.py`, the same calls for the one definition of each term that every project shares: the term in bold, then its definition, no term defined twice, in `DEFINITIONS.md` and its topic documents with no project name; and `custom_lint_definitions.py`; the manual cites the studies behind it |
| [Universal rules](references/context_management/universal.md) | `universal.py`, the same calls for the owner's rules for all work in every project, each with its strength when it is SHOULD, its type, tags, lint and the owner's message, in `UNIVERSAL.md` and its topic documents with no project name; and `custom_lint_universal.py`; the manual cites the studies behind it |
| [Tasks](references/context_management/tasks.md) | `tasks.py`, which keeps the project's task list, `context/TASKS.json`, one JSON call at a time. Each task cites the owner's message that approved it, names what it changes, what the approval allows and leaves out and how it is checked, and is held by one session at a time, with states, steps, handovers and an archive; the manual cites the studies behind it |
| [Checkpoints](references/context_management/checkpoint.md) | `checkpoint.py`, which keeps a task's checkpoint as single dated entries, one JSON call at a time, inside a size limit, so the hooks can send it whole after a compaction. An entry that leaves goes word for word to an archive beside the file, and only the session holding the task can change its checkpoint; the manual cites the studies behind it |
| [Freshness](references/context_management/freshness.md) | `freshness.py`, which checks that the file paths, functions and commands named in `CLAUDE.md`, `AGENTS.md` and similar instruction files still exist, and the line the hooks add at session start when one does not; the manual cites the studies behind it |
| [Repository agent files](references/context_management/agents-files.md) | `agents_files.py`, which routes other repositories' `AGENTS.md` or `CLAUDE.md` from a project's routers, expands one into its full text with its headings moved down two levels when the owner asks, and collapses it back; the manual cites the studies behind it |
| [Hooks](references/context_management/hooks.md) | `context_hooks.py`, which answers Claude Code and Codex hook events from the records: it sends the owner's rules, the task in progress, its checkpoint and the runtime universal rules when a session starts and after compaction, holds the first call after a compaction once with the task and its constraints as the reason, sends the constraints again after 60 tool calls, sends the debrief, gotcha and blocker entries that name a file a call reads or edits, warns before an edit of a file another active session changed, refuses a shell command that holds a heredoc and a direct edit of the task list, and asks for a task record before a turn ends. `check_hooks.py` prints the hook files to install and checks activity for the selected clients. Also why Codex's compaction prompt settings stay unset; the manual cites the studies behind it |
| [VS Code workspace and access](references/vs-code-workspace-and-access.md) | Single-root, split-root and hub layouts; the VS Code workspace file and the terminal's starting folder; LF line endings; a Windows Developer PowerShell terminal that activates the project's Python environment; separate access lists and temp folders for Claude and Codex, and why every folder either agent writes to must be a workspace folder and in both agents' settings; provider settings; `settings.local.json` |
| [Skill links](references/skill-links.md) | Keeping each skill once in a central folder such as `DEVSKILLS` and linking it into the folders Claude Code and Codex read, `.claude/skills` and `.agents/skills`, for the user or one project; `link_skills.py`, which plans, makes and checks the links and never replaces anything; a manifest's `skill_links` and `skill_sources`, which setup links and excludes from search; and why a skill in `.codex/skills` loads nowhere |
| [Path variables](references/path-variables.md) | Naming top folders with environment variables such as `DEVROOT` and `DEVSKILLS` instead of one machine's absolute paths: the `$NAME` form for paths outside the project, while rules name the project's own copies in `context/` by project paths; the PowerShell and POSIX forms in commands; setting the variables for the user on Windows, macOS or Linux once the owner agrees; and the manifest's `context.path_variables`, which setup uses to write the router commands |
| [Folder layout](references/folder-layout.md) | Declaring the context, evidence, deliverable and temp folders in the manifest instead of a fixed tree, and the prefix on the project folder |
| [Recycling](references/recycling.md) | Moving a removed file into the current task folder instead of deleting it: the `recycle/<root folder name>/<relative path>` layout, the `recycle.sha256` list, updating every route that named the file, the script that moves and verifies files and refuses links and conflicts, and `custom_lint_recycle.py`, which reports any route, link or note that still names a recycled file |
| [Session log copies](references/session-log-copies.md) | Keeping a copy of the active Claude Code or Codex session log that only grows, updated at each reconcile before compaction once 4 or more hours have passed, so cited lines survive when the log is deleted; the script and `check --copies`; the manual cites the studies behind it |
| [Windows launcher](references/windows-launcher.md) | The project's CMD launcher, made at setup with LF line endings and no BOM: it opens the workspace with the project's Claude temp folder, leaves no console open, and finds VS Code without changing the saved PATH |
| [Setup and recovery](references/setup-readiness.md) | Choosing clients, adopting a project, restoring a missing manifest and checking what remains incomplete |
| [Master setup](references/master-setup.md) | Detecting tools, selecting a Python environment, choosing a full workspace or Codex CLI alone, and reviewing the changes before each stage |
| [Machine preferences and maintenance](references/machine-maintenance.md) | Recovering prior choices, inspecting installed tools and planning maintenance |
| [Project venv](references/project-venv.md) | The project's own Python venv in `workspace.python_venv`, kept apart from the venv that runs the context scripts: an existing venv, a new one setup makes with `python -m venv` without changing PATH, or none; the two questions setup asks the owner, or prints for an agent to ask; switching venvs by resolving the conflicts in place; and the validator's checks |
| [Initialization](references/initialization.md) | Running the setup script: the plan from its dry run, what it writes, the prefix on the project folder, the universal rules and definitions it starts with, the main documents it creates in `context/` and routes, the copies of the skill's context scripts and manuals it keeps in `context/scripts/` and `context/manuals/`, the hooks it installs, how it merges existing settings, how to resolve a conflict in place, when it refuses, and the placeholders it leaves to fill; the manual cites the studies behind it |
| [Single setup tasks](references/setup-tasks.md) | One small optional script for each part of a project's setup, for a project that does not need the full setup or a manifest: the workspace file, the Windows terminal, the Python venv, one more folder, agent temp folders, the launcher and the context documents; each prints its plan first and overwrites nothing that differs |
| [Git blocks](references/git-blocks.md) | What keeps agents from committing, pushing and changing pull requests: `git_guard.py`, which the hooks run on every shell command in Claude Code and Codex and which refuses each Git and gh command not known to only read, and the deny entries in Claude Code's settings. Setup turns both on, the validator fails when they are missing, and `set_git_blocks.py` adds them to a project that is already set up |
| [Routers and starting rules](references/routers-and-rules.md) | What setup writes into a new project's routers, its starting universal rules and its brief: the documentation-and-code precedence section every router opens with, the routes to the main documents with the commands that run each script, the shell those commands are written for, and the safety rules that open `UNIVERSAL.md` |
| [Tool map standard](references/tool-map.md) | The generated [tool map](references/tools.yaml) of every script's commands, tags, lint and usage reference; each script's `TOOL_MAP`; the generator and its lint; and a project's `context/TOOLS.yaml` of its own tools, with the router commands that run the skill's scripts |
| [Self-tests](references/self-tests.md) | `self_tests.py`, which runs the `--self-test` of every script in a codebase and every test file in its `tests` folders, or with `--changed` only those the new and modified files Git reports can affect, through a Python import or a file name in the code; `--files` names the files instead |
| [Test machines](references/test-machines.md) | Trying a setup in a throwaway Windows Sandbox or WSL distribution instead of the owner's machine. `wsbctl.py` writes the sandbox's `.wsb` with a read-only stage and a writable evidence folder, turns Smart App Control off inside it, runs commands as System or as the user with their output kept and held to 2 processors, answers a console program's prompts in a pseudo console, and takes screenshots and lists dialogs with its window minimized. `wslctl.py` imports a distribution from an image whose SHA-256 it checks, without host drives or Windows interop, copies files in and out, runs commands held to 2 processors and stops only that distribution |
| [Windows Sandbox .wsb files](references/windows-sandbox-wsb-files.md) | Writing or fixing a test sandbox's `.wsb` file by hand: the settings Windows Sandbox reads or skips without a word, mapped folders, XML escapes in the logon command, turning Smart App Control off with `CiTool.exe -r -json` instead of a `-r` that waits for a key on a hidden console, the logon command `wsbctl.py new` writes and when `connect` waits for it, and a parser check before starting |
| [Validation](references/validation.md) | Checking a project against its manifest, adding machine and client checks, and interpreting failures and missing evidence |
| [Self-improvement research](references/self-improvement-research.md) | Researching talks and articles before changing context, saving YouTube transcripts with the transcript script into `$RESEARCH/YouTube/`, the channel and video folders, and presenting numbered findings for approval |
| [Research store](references/research-store.md) | The research store every project shares, the folder `RESEARCH` names outside every repository, listed in each project's VS Code workspace and both agents' write roots instead of linked: studies in `$RESEARCH/studies/<main subject>/<sub topic>/<name>/`, published reports and articles that fall short of a study in `$RESEARCH/opinions/`, loose documentation in `$RESEARCH/documentation/` with the same layout, and transcripts in `$RESEARCH/YouTube/`; one `SUMMARY_<id>.md` per folder, searched before fetching anything; how a work is classed from its arXiv ID, title prefix, recorded type or page markers; folder names taken from each work's own records; saving studies and web pages with the study script; finding related studies on OpenAlex, arXiv and CORE within their limits and terms; and the summary's front matter |
| [Study queue](references/study-queue.md) | Finding and downloading studies with a queue: `study_queue.py` keeps each work's state, exact queries, addresses, outcomes, times and who decided; one recorded request at a time; a refusal stops only the service that refused, and a site that fails is looked up and tried once more before the owner is told; each file is compared with its record before it is saved, a doubtful one goes to the owner; and a stop loses and repeats nothing |
| [Study browser](references/study-browser.md) | Driving the owner's own Chrome, which does not say that it is automated, through Playwright MCP in extension mode: `study_browser.py` goes through the queue's works, from PubMed Central and the listed copies to Google Scholar's list of all versions, takes each PDF that a page shows, links or downloads, and puts a human check to the owner in one line while it goes on with other sites |
| [Study audit](references/study-audit.md) | Whether errors or signs of fraud were found in a study: each saved study is looked up on [Audit Science](https://audit.science), a site that rechecks published studies, and its record and summary show the findings, their severity and a retraction or correction; `study_fetch.py --audit` asks again about the stored studies; the user decides what to do about a finding, and no finding listed is never read as proof that a study is sound |
| [Research pacing](references/research-pacing.md) | How the study script spaces its requests to each service while saves run at the same time: a platform's own interval, or a random 25 to 50 seconds between two pages or files from one site; how a rate limit that names its wait pauses that service alone, and how any other refusal stops it until the owner allows it |
| [Research API keys](references/research-api-keys.md) | Free research API keys, such as CORE's and OpenAlex's: the owner types each one into the key script's hidden prompt, and it is kept encrypted for the current user, with DPAPI on Windows or `systemd-creds` on Linux, in a keys folder ignored by version control. Also the record formats, including the one PowerShell's `ConvertFrom-SecureString` shares, the study script's `--keys`, what the protection covers, replacing a key, and CORE's limits with and without a key |
| [Research folder names](references/research-folder-names.md) | How each research folder is named: the work's name from its main title or chosen by meaning, with no ID; its main subject and sub topic folders from OpenAlex's field and subfield, each shortened by meaning to at most two words; custom fields; the ID, from its DOI, arXiv ID, OpenAlex ID or web address, that names its files; and which address names a web page, when a stored page is replaced and how `--page-address` settles it |
| [Text from video](references/text-from-video.md) | Reading the text shown in a video, such as a recorded console, terminal or log window, burned-in captions or an on-screen counter, into a log with the time each line first appeared: the check for numpy, ffmpeg, ffprobe and Tesseract with a fix for each missing one, how Tesseract reads every frame whose picture changed and how lines are followed from frame to frame, choosing the area and the frame step, where the results go, the log's notes, sharing results, the self-test on videos made with known text and the limits |
| [Technical documentation](references/technical-documentation/INDEX.md) | Outside documentation a project keeps in `references/<language or content name>/` or in a related skill's references: fetching the version in use, organizing and naming it without collisions, splitting it into complete units under the line limit, routers, indexes and the catalog, source maps and code repairs, and the path, unit, route, catalog, extraction and wording lints built on skill-drafting's checkers |

The assets folder holds templates for the [router](assets/context-router.md.template), project brief, decision record, checkpoint, setup manifests, single-root and split-root workspace files, Claude settings, Codex configuration and the launcher.

The scripts need Python 3.12 or newer and only the standard library, with four exceptions: the [reference lints](scripts/reference_lints/references_core.py) also need markdown-it-py, as their `requirements.txt` says; the [study script](scripts/self_improvement/research/studies/study_fetch.py) and its [queue](scripts/self_improvement/research/studies/study_queue.py) need pypdf and Playwright for Python, as their `requirements.txt` says, and an installed Microsoft Edge or Google Chrome, which it drives headless for arXiv's API; the [video text script](scripts/self_improvement/research/video_text/read_text_from_video.py) needs numpy, as its `requirements.txt` says, and ffmpeg, ffprobe and Tesseract, which it finds and checks but does not install; and the [transcript script](scripts/self_improvement/research/YouTube_transcript/yt_transcript.py), [study script](scripts/self_improvement/research/studies/study_fetch.py) and [key script](scripts/self_improvement/research/studies/api_keys.py) run on Python 3.9 or newer. The master setup's starters need no Python: `setup.cmd` runs `setup.ps1` in Windows PowerShell 5.1 or newer, which installs Python when it is missing, and `setup.sh` runs in `sh` and offers the package manager's command for it; `scripts/install/setup.py` changes nothing until its plan is answered y or it runs with `--apply`. The validator only reads files when it validates, and the project setup script writes nothing until `--apply`. The [owner decisions script](scripts/owner-decisions.py) reads session logs and writes only the `--out` file you name and the decision record its `add` command names. The transcript and study scripts write only under the `--out-dir` you name, apart from the temporary browser profile Playwright makes and removes for the study script's arXiv requests and the folder of the queue file you name, which also gets the queue's `.lock` file and the pages the queue fetched, the video text script only in the `--output` folder you name and a temporary folder it removes, and the key script, which needs Windows or Linux with systemd 256 or newer, writes only in the `--keys` folder you name. The launcher is for Windows CMD. The test machine scripts run on the Windows host: [`wsbctl.py`](scripts/testing/wsbctl.py) needs Windows Sandbox's `wsb` command, from Windows 11 24H2, and [`wslctl.py`](scripts/testing/wslctl.py) needs WSL 2; each writes only in the folders and files you name and in the sandbox or distribution it drives. The rest of the guidance works on any operating system.

## Studies behind the design

Each design choice below follows the studies cited with it. The manuals linked under each heading give every study's full citation and its findings.

### Routers and instruction files

[Context management](references/context-management.md), [Routers and starting rules](references/routers-and-rules.md), [Repository agent files](references/context_management/agents-files.md) and [Freshness](references/context_management/freshness.md).

- A router holds routes, never overviews or rules, and a repository's own agent file stays a route until the owner asks for it: [Evaluating AGENTS.md](https://arxiv.org/abs/2602.11988) (Gloaguen et al., 2026).
- Each main document is one hop from the router, and each breakout one hop from its parent: [Is Progressive Disclosure All You Need for Long-Context Agents?](https://doi.org/10.18653/2026.realm-1.14) (He et al., 2026).
- Starting rules come in order of the harm a breach does, the Repository Rules section sits near the top, and expanding several agent files at once draws a warning: [How Many Instructions Can LLMs Follow at Once?](https://arxiv.org/abs/2507.11538) (Jaroslawicz et al., 2025).
- Every router opens with the sentence that current code outranks stale documentation, an expanded agent file records its source's hash, and a rule lives in one record only: [Stale Instruction Files Override the Code in Coding Agents](https://arxiv.org/abs/2610.30571) (Xu and Wu, 2026).
- The freshness check looks for file paths, functions and commands that no longer exist in the instruction files: [Context Rot in AI-Assisted Software Development](https://arxiv.org/abs/2606.09090) (Treude and Baltes, 2026).
- Each kind of fact lives in its own record outside the session: [Externalization in LLM Agents](https://arxiv.org/abs/2604.08224) (Zhou et al., 2026) and [Memory as Infrastructure](https://arxiv.org/abs/2609.05510) (Helwig, 2026).
- Status is confirmed from current sources before it is reported, and a record's script settles an entry's status and the time of its last change when it writes it: [STALE](https://arxiv.org/abs/2605.06527) (Chao et al., 2026).

### Record documents

[Features](references/context_management/features.md), [Blockers](references/context_management/blockers.md), [Vulnerabilities](references/context_management/vulnerabilities.md), [Definitions](references/context_management/definitions.md), [Universal rules](references/context_management/universal.md), [Gotchas](references/context_management/gotcha.md), [Debrief](references/context_management/debrief.md) and [Document frontmatter](references/document-frontmatter.md).

- Entries are added and updated by id through a script, never rewritten as prose, and a document's hash shows a change made outside its script: [Useful Memories Become Faulty When Continuously Updated by LLMs](https://arxiv.org/abs/2605.12978) (Zhang et al., 2026).
- An entry's status changes in place, and a term defined twice is refused: [When Context Changes](https://arxiv.org/abs/2609.38866) (Guo et al., 2026).
- An entry about code lists its files, and the lint reports one that has moved or gone: [Context Rot in AI-Assisted Software Development](https://arxiv.org/abs/2606.09090) (Treude and Baltes, 2026) and [MemTrace](https://arxiv.org/abs/2610.04838) (Xu et al., 2026).
- A long document moves its entries into topic documents instead of growing, and stays small enough to read whole: [SkillReducer](https://arxiv.org/abs/2603.29919) (Gao et al., 2026) and [How Many Instructions Can LLMs Follow at Once?](https://arxiv.org/abs/2507.11538) (Jaroslawicz et al., 2025).
- A feature entry records a decision with its source, and a definition is one short line: [Evaluating AGENTS.md](https://arxiv.org/abs/2602.11988) (Gloaguen et al., 2026).
- Only runtime-tagged universal rules are always sent, and each rule names the lint that checks it: [Governance Decay](https://arxiv.org/abs/2606.22528) (Chen, 2026), [How Many Instructions Can LLMs Follow at Once?](https://arxiv.org/abs/2507.11538) (Jaroslawicz et al., 2025) and [ContextCov](https://arxiv.org/abs/2603.00822) (Sharma, 2026).
- A gotcha names its failure modes, counts its repeats, cites the record where the mistake shows and is a step toward a rule or a check: [Why Do Multi-Agent LLM Systems Fail?](https://neurips.cc/virtual/2025/poster/121528) (Cemri et al., 2025), [How Coding Agents Fail Their Users](https://doi.org/10.18653/2026.emnlp-main.1011) (Tang et al., 2026), [Self-Improving AI Coding Agents Through Accumulated Behavioral Rules](https://arxiv.org/abs/2607.13091) (Aggarwal and Farhady Ghalaty, 2026) and [TellOnce](https://arxiv.org/abs/2606.13174) (Zhou et al., 2026).
- A debrief entry records what a task learned, such as a root cause or a failed approach, in one line that names its files: [Stratum](https://arxiv.org/abs/2610.36153) (Sehgal et al., 2026), [Improving Code Localization with Repository Memory](https://iclr.cc/virtual/2026/poster/10011159) (Wang et al., 2026) and [VibeMemBench](https://arxiv.org/abs/2609.23570) (Fan et al., 2026).
- The hooks send an entry when a session first reads or edits its file, instead of waiting for an agent to look it up, and a task is not verified without its debrief: [Delivery, Not Storage](https://arxiv.org/abs/2607.20972) (Saha, 2026).

### Owner decisions and rule metadata

[Owner decisions](references/owner-decisions.md) and [Rule metadata](references/rule-metadata.md).

- A changed rule is rewritten in place with its newest origin and the date it last changed, not a history: [When Context Changes](https://arxiv.org/abs/2609.38866) (Guo et al., 2026).
- Each rule cites the one owner message it came from, checked against the session log, and a cited log line is kept in a copy: [Compaction Laundering](https://arxiv.org/abs/2610.29869) (Dabirsiaghi, 2026).
- A rule states the point of the owner's message and holds until the owner changes it: [TellOnce](https://arxiv.org/abs/2606.13174) (Zhou et al., 2026).
- A rule settles a decision in advance instead of at the moment of action: [Do User-Authored Permission Policies Improve Protection Against AI Agent Overreach?](https://arxiv.org/abs/2608.27443) (Yan, 2026) and [Let the Agent Do It?](https://arxiv.org/abs/2610.06047) (Salerno et al., 2026).
- Only the owner's own messages make rules: [LLM Agent Capabilities Should Follow Task Intent and Context Source](https://arxiv.org/abs/2609.14631) (Zheng et al., 2026).
- A rule records the lint that checks it and tags for when it applies: [ContextCov](https://arxiv.org/abs/2603.00822) (Sharma, 2026) and [Rule Taxonomy and Evolution in AI IDEs](https://arxiv.org/abs/2606.12231) (Cai et al., 2026).

### Tasks and checkpoints

[Tasks](references/context_management/tasks.md) and [Checkpoints](references/context_management/checkpoint.md).

- Each task keeps its own next action, steps, pending items and questions: [Switch-SWE](https://arxiv.org/abs/2611.02017) (Chang et al., 2026).
- Only the script writes the task list: [Push Your Agent](https://arxiv.org/abs/2605.23574) (Cai et al., 2026).
- Each task names what the owner's approval allows and leaves out, and the target it changes: [Overeager Coding Agents](https://arxiv.org/abs/2605.18583) (Qu et al., 2026) and [Coding Agents Are Guessing](https://arxiv.org/abs/2607.02294) (Ji et al., 2026).
- Only a check or an evidence file verifies a task, and a checkpoint marks how a fact was checked or that it is tentative: [Failure as a Process](https://arxiv.org/abs/2607.09510) (Zhao et al., 2026).
- A new request with a new target becomes a new task, and one task list, shared by both harnesses, carries work across sessions: [GitHarness](https://arxiv.org/abs/2609.36789) (Yang et al., 2026), [Handoff Debt](https://doi.org/10.18653/2026.emnlp-main.738) (KC and Budathoki, 2026) and [When Context Changes](https://arxiv.org/abs/2609.38866) (Guo et al., 2026).
- Items that leave a list are counted, and a checkpoint keeps constraints, observations and unresolved subgoals, not only a plan: [Plans Fade Fast](https://arxiv.org/abs/2606.22953) (Mehta and Datta, 2026).
- Checkpoint entries are added and superseded one at a time by a script, with dead ends, verified facts and tentative facts as kinds of their own: [Agentic Context Engineering](https://iclr.cc/virtual/2026/poster/10008343) (Zhang et al., 2026) and [CompAct-Bench](https://arxiv.org/abs/2611.25673) (Chen et al., 2026).
- The checkpoint is kept during the work and sent whole after a compaction: [You Don't Need Long Context, You Need the Record](https://arxiv.org/abs/2611.39334) (Srivastava, 2026).

### Hooks and compaction

[Hooks](references/context_management/hooks.md), with its pages on [refused tool calls](references/context_management/tool-call-refusals.md) and [Codex's compaction prompt](references/context_management/codex-compaction-prompt.md).

- The owner's rules and the runtime universal rules are sent again from the records after every compaction, and a task's constraints come from its record, never from the summary: [Governance Decay](https://arxiv.org/abs/2606.22528) (Chen, 2026), [Lost in Context Compaction](https://arxiv.org/abs/2608.11242) (Wang et al., 2026) and [Do Agents Still Follow the Rules?](https://arxiv.org/abs/2611.03223) (Zha et al., 2026).
- The state is kept in the records and sent by the hooks rather than left to a compaction prompt: [CompAct-Bench](https://arxiv.org/abs/2611.25673) (Chen et al., 2026).
- The blocks carry the rules and constraints themselves, kept whole, and what must hold after a compaction is sent rather than left behind a route: [Delivery, Not Storage](https://arxiv.org/abs/2607.20972) (Saha, 2026), [Cortex](https://arxiv.org/abs/2610.14216) (Giampieri, 2026) and [An Empirical Study of Harness Design for Coding Agents](https://arxiv.org/abs/2609.20804) (Fan et al., 2026).
- The task's constraints are sent again after 60 tool calls with the call about to run, not with every call: [Do LLMs Recognize Your Preferences?](https://proceedings.iclr.cc/paper_files/paper/2025/file/28a46044775d97a4efcbcf14e7f13209-Paper-Conference.pdf) (Zhao et al., 2025), [Instruction Adherence in Coding Agent Configuration Files](https://arxiv.org/abs/2605.10039) (McMillan, 2026) and [Remember When It Matters](https://arxiv.org/abs/2607.08716) (Wu et al., 2026).
- After a compaction, the first call that is not a read is held once, at the tool call, until the hook has sent the task, its constraints and the checkpoint, and the refusal says a summary only locates evidence: [Preventing Premature Commitment in Coding Agents](https://arxiv.org/abs/2607.28815) (Xu et al., 2026), [Push Your Agent](https://arxiv.org/abs/2605.23574) (Cai et al., 2026), [Guardrails as Infrastructure](https://arxiv.org/abs/2603.18059) (Sigdel and Baral, 2026), [Declarative Skills for AI Agents](https://arxiv.org/abs/2606.06923) (Lim et al., 2026), [LLM Agent Authorization Across Context Compaction](https://arxiv.org/abs/2611.32194) (Fei et al., 2026) and [You Don't Need Long Context, You Need the Record](https://arxiv.org/abs/2611.39334) (Srivastava, 2026).

## Contributing

Pull requests are accepted from approved contributors only. To propose a fix or a feature, first open an issue that describes the change your pull request would make, such as a manifest field the validator rejects wrongly or a Claude Code or Codex setting that changed, and the documentation or tested behavior it should match. The maintainer reviews the issue and your GitHub account, then approves or declines. New maintainers are approved the same way. See [CONTRIBUTING](.github/CONTRIBUTING.md).

## Sources and license

Skill reference documentation is interpreted content for use in open source projects. Check against [official documentation sources](https://agentskills.io/specification) when dealing with defects or issues that may come up from interpreting this skill's references.

[Apache-2.0](LICENSE) is the default license for this skill. The separately licensed [SAVMI guide](references/savmi.md) by [LevyBytes](https://github.com/LevyBytes) uses [AGPL-3.0-only](assets/licenses/AGPL-3.0-only.txt).

This skill is part of the [Agent Kaizen](https://github.com/LevyBytes/agent-kaizen) skill library.
