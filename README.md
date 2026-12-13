# Context Management with Markdown Agent Skill for Claude Code and Codex

![Context Management with Markdown agent skill: Context Routers, Checkpoints, Setup Validation](.github/readme-banner.png)

> [!WARNING]
> **Work in progress skill.** A custom harness and plugins that use leading context-management approaches, will serve project development better than Markdown-based context management alone. Use this skill to learn the patterns and standards for better context management within current frontier model harnesses.

Gives Claude Code, Codex and other coding agents the references, templates and scripts to keep a project's context in plain Markdown files in VS Code, without plugins. A project gets short `CLAUDE.md` and `AGENTS.md` routers, where each line says when to open which document; feature documents and checkpoints; a task list of the work the owner approved; session hooks that give each session the owner's rules and its task when it starts and after compaction, and the debrief, gotcha and blocker entries for each file it reads or edits; and a record of the owner's rules, each traced to the session log line it came from. The skill also covers VS Code workspaces with separate Claude and Codex access and temp folders, project skill links, a Windows launcher that gives each project's VS Code window its own Claude temp folder, a local research store, and how to organize and check a project's reference documentation. A setup script creates or completes a project from a setup manifest, and a validator checks the result against the same manifest.

**Status: work in progress.** The references, templates and scripts are in place, and each script has its own self-test except two kinds: the starters, `setup.cmd`, which starts `setup.ps1`, and `setup.sh`, which finds Python and starts `scripts/install/setup.py`; and the reference lints with their checkers, which come from the skill-drafting skill. Activation cases cover the routes; task evaluations are not written yet.

## Install

### Master setup

On a machine that has none of the tools yet, the master setup installs everything in one run and asks before each part. It sets `DEVROOT`, `DEVSKILLS` and `DEVTOOLS`, installs Python, VS Code, Git, Claude Code and Codex where they are missing, copies this skill into `DEVSKILLS`, links skills for every project, and sets up a first project with its hooks. [Master setup](references/master-setup.md) explains each question and what it changes.

1. Download this repository as a ZIP from its GitHub page: Code, then Download ZIP. On Windows, open the ZIP's Properties and select Unblock before unpacking it; Smart App Control blocks setup scripts that still carry the downloaded-file mark.
2. Unpack it and run the starter in its folder: `setup.cmd` on Windows, `sh setup.sh` on Linux.
3. Answer the questions; Enter takes the suggested answer. Nothing changes until you answer y to the plan, and before that setup checks free space, the download sites, sudo on Linux and the install folders, and stops if one would fail.

An agent runs `setup.cmd -Detect` or `sh setup.sh --detect`, asks you the questions in chat, shows you the plan your answers make, and applies it only after your yes, as the reference describes.

### This skill only

These commands make a skills folder, copy this skill into it, and link it into the folders Claude Code and Codex load skills from. Linking saves storage space: every agent and project uses the one copy in the skills folder instead of keeping a duplicate of its own, and an update to that copy reaches all of them. The example keeps the skills folder at `D:\dev\SKILLS` on Windows and `~/dev/SKILLS` on Linux, and names it with an environment variable, `DEVSKILLS`; any folder works. Copying the repository needs [Git](https://git-scm.com/downloads).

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

## Use

The copy script puts the skill's project tools and their manuals into your project's `context/` folder, so your agent runs them from inside the project. Give it the folder that holds your project's `CLAUDE.md` or `AGENTS.md`; the examples use `D:\dev\PROJECTS\Kaizen_Planner` and `~/dev/PROJECTS/Kaizen_Planner`. It needs Python 3.12 or newer, makes `context/` when the project has none, and without `--apply` only lists what it would copy.

On Windows, in PowerShell, this copies the tools into `D:\dev\PROJECTS\Kaizen_Planner\context\`:

```powershell
python "$env:DEVSKILLS\context-management-with-markdown\scripts\copy_tools.py" --project-root "D:\dev\PROJECTS\Kaizen_Planner" --apply
```

On Linux, in bash, this copies the tools into `~/dev/PROJECTS/Kaizen_Planner/context/`:

```sh
python3 "$DEVSKILLS/context-management-with-markdown/scripts/copy_tools.py" --project-root ~/dev/PROJECTS/Kaizen_Planner --apply
```

Then tell your agent, in that project:

> Use the context management methods from the context-management-with-markdown skill in this project.

## What's inside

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
| [Hooks](references/context_management/hooks.md) | `context_hooks.py`, which answers Claude Code and Codex hook events from the records: it sends the owner's rules, the task in progress, its checkpoint and the runtime universal rules when a session starts and after compaction, holds the first call after a compaction once with the task and its constraints as the reason, sends the constraints again after 60 tool calls, sends the debrief, gotcha and blocker entries that name a file a call reads or edits, warns before an edit of a file another active session changed, refuses a shell command that holds a heredoc and a direct edit of the task list, and asks for a task record before a turn ends. `check_hooks.py` prints the hook files to install and checks that both harnesses run them. Also why Codex's compaction prompt settings stay unset; the manual cites the studies behind it |
| [VS Code workspace and access](references/vs-code-workspace-and-access.md) | Single-root, split-root and hub layouts; the VS Code workspace file and the terminal's starting folder; LF line endings; a Windows Developer PowerShell terminal that activates the project's Python environment; separate access lists and temp folders for Claude and Codex, and why every folder either agent writes to must be a workspace folder and in both agents' settings; provider settings; `settings.local.json` |
| [Skill links](references/skill-links.md) | Keeping each skill once in a central folder such as `DEVSKILLS` and linking it into the folders Claude Code and Codex read, `.claude/skills` and `.agents/skills`, for the user or one project; `link_skills.py`, which plans, makes and checks the links and never replaces anything; a manifest's `skill_links` and `skill_sources`, which setup links and excludes from search; and why a skill in `.codex/skills` loads nowhere |
| [Path variables](references/path-variables.md) | Naming top folders with environment variables such as `DEVROOT` and `DEVSKILLS` instead of one machine's absolute paths: the `$NAME` form for paths outside the project, while rules name the project's own copies in `context/` by project paths; the PowerShell and POSIX forms in commands; setting the variables for the user on Windows, macOS or Linux once the owner agrees; and the manifest's `context.path_variables`, which setup uses to write the router commands |
| [Folder layout](references/folder-layout.md) | Declaring the context, evidence, deliverable and temp folders in the manifest instead of a fixed tree, and the prefix on the project folder |
| [Recycling](references/recycling.md) | Moving a removed file into the current task folder instead of deleting it: the `recycle/<root folder name>/<relative path>` layout, the `recycle.sha256` list, updating every route that named the file, the script that moves and verifies files and refuses links and conflicts, and `custom_lint_recycle.py`, which reports any route, link or note that still names a recycled file |
| [Session log copies](references/session-log-copies.md) | Keeping a copy of the active Claude Code or Codex session log that only grows, updated at each reconcile before compaction once 4 or more hours have passed, so cited lines survive when the log is deleted; the script and `check --copies`; the manual cites the studies behind it |
| [Windows launcher](references/windows-launcher.md) | The project's CMD launcher, made at setup with LF line endings and no BOM: it opens the workspace with the project's Claude temp folder, leaves no console open, and finds VS Code without changing the saved PATH |
| [Master setup](references/master-setup.md) | Setting up a machine from nothing with `setup.cmd` or `setup.sh`: the path variables, Python and its venv, VS Code, Git, Claude Code and Codex where they are missing, skill links, a first project and its hooks, each after its own question, and the questions an agent asks the owner instead |
| [Project venv](references/project-venv.md) | The project's own Python venv in `workspace.python_venv`, kept apart from the venv that runs the context scripts: an existing venv, a new one setup makes with `python -m venv` without changing PATH, or none; the two questions setup asks the owner, or prints for an agent to ask; switching venvs by resolving the conflicts in place; and the validator's checks |
| [Initialization](references/initialization.md) | Running the setup script: the plan from its dry run, what it writes, the prefix on the project folder, the universal rules and definitions it starts with, the main documents it creates in `context/` and routes, the copies of the skill's context scripts and manuals it keeps in `context/scripts/` and `context/manuals/`, how it merges existing settings, how to resolve a conflict in place, when it refuses, and the placeholders it leaves to fill; the manual cites the studies behind it |
| [Routers and starting rules](references/routers-and-rules.md) | What setup writes into a new project's routers, its starting universal rules and its brief: the documentation-and-code precedence section every router opens with, the routes to the main documents with the commands that run each script, the shell those commands are written for, and the safety rules that open `UNIVERSAL.md` |
| [Tool map standard](references/tool-map.md) | The generated [tool map](references/tools.yaml) of every script's commands, tags, lint and usage reference; each script's `TOOL_MAP`; the generator and its lint; and a project's `context/TOOLS.yaml` of its own tools, with the router commands that run the skill's scripts |
| [Self-tests](references/self-tests.md) | `self_tests.py`, which runs the `--self-test` of every script in a codebase, or with `--changed` only those the new and modified files Git reports can affect, through a Python import or a file name in the code; `--files` names the files instead |
| [Test machines](references/test-machines.md) | Trying a setup in a throwaway Windows Sandbox or WSL distribution instead of the owner's machine. `wsbctl.py` writes the sandbox's `.wsb` with a read-only stage and a writable evidence folder, turns Smart App Control off inside it, runs commands as System or as the user with their output kept and held to 2 processors, answers a console program's prompts in a pseudo console, and takes screenshots and lists dialogs with its window minimized. `wslctl.py` imports a distribution from an image whose SHA-256 it checks, without host drives or Windows interop, copies files in and out, runs commands held to 2 processors and stops only that distribution |
| [Windows Sandbox .wsb files](references/windows-sandbox-wsb-files.md) | Writing or fixing a test sandbox's `.wsb` file by hand: the settings Windows Sandbox reads or skips without a word, mapped folders, XML escapes in the logon command, turning Smart App Control off with `CiTool.exe -r -json` instead of a `-r` that waits for a key on a hidden console, the logon command `wsbctl.py new` writes and when `connect` waits for it, and a parser check before starting |
| [Validation](references/validation.md) | Preparing a setup manifest, running the validator, its result types, and the sample projects its `--self-test` builds |
| [Self-improvement research](references/self-improvement-research.md) | Researching talks and articles before changing context, saving YouTube transcripts with the transcript script into `research/YouTube/`, the channel and video folders, and presenting numbered findings for approval |
| [Research store](references/research-store.md) | The `research/` store, ignored by version control: studies in `research/studies/<main subject>/<sub topic>/<name>/`, published reports and articles that fall short of a study in `research/opinions/`, loose documentation in `research/documentation/` with the same layout, and transcripts in `research/YouTube/`; one `SUMMARY_<id>.md` per folder, searched before fetching anything; how a work is classed from its arXiv ID, title prefix, recorded type or page markers; folder names taken from each work's own records; saving studies and web pages with the study script; finding related studies on OpenAlex, arXiv and CORE within their limits and terms; and the summary's front matter |
| [Research API keys](references/research-api-keys.md) | Free research API keys, such as CORE's and OpenAlex's: the owner types each one into the key script's hidden prompt, and it is kept encrypted for the current user, with DPAPI on Windows or `systemd-creds` on Linux, in a keys folder ignored by version control. Also the record formats, including the one PowerShell's `ConvertFrom-SecureString` shares, the study script's `--keys`, what the protection covers, replacing a key, and CORE's limits with and without a key |
| [Research folder names](references/research-folder-names.md) | How each research folder is named: the work's name from its main title or chosen by meaning, with no ID; its main subject and sub topic folders from OpenAlex's field and subfield, each shortened by meaning to at most two words; custom fields; and the ID, from its DOI, arXiv ID, OpenAlex ID or web address, that names its files |
| [Text from video](references/text-from-video.md) | Reading the text shown in a video, such as a recorded console, terminal or log window, burned-in captions or an on-screen counter, into a log with the time each line first appeared: the check for numpy, ffmpeg, ffprobe and Tesseract with a fix for each missing one, how Tesseract reads every frame whose picture changed and how lines are followed from frame to frame, choosing the area and the frame step, where the results go, the log's notes, sharing results, the self-test on videos made with known text and the limits |
| [Technical documentation](references/technical-documentation/INDEX.md) | Outside documentation a project keeps in `references/<language or content name>/` or in a related skill's references: fetching the version in use, organizing and naming it without collisions, splitting it into complete units under the line limit, routers, indexes and the catalog, source maps and code repairs, and the path, unit, route, catalog, extraction and wording lints built on skill-drafting's checkers |

The assets folder holds templates for the [router](assets/context-router.md.template), project brief, decision record, checkpoint, setup manifests, single-root and split-root workspace files, Claude settings, Codex configuration and the launcher.

The scripts need Python 3.12 or newer and only the standard library, with three exceptions: the [reference lints](scripts/reference_lints/references_core.py) also need markdown-it-py, as their `requirements.txt` says; the [video text script](scripts/self_improvement/research/video_text/read_text_from_video.py) needs numpy, as its `requirements.txt` says, and ffmpeg, ffprobe and Tesseract, which it finds and checks but does not install; and the [transcript script](scripts/self_improvement/research/YouTube_transcript/yt_transcript.py), [study script](scripts/self_improvement/research/studies/study_fetch.py) and [key script](scripts/self_improvement/research/studies/api_keys.py) run on Python 3.9 or newer. The master setup's starters need no Python: `setup.cmd` runs `setup.ps1` in Windows PowerShell 5.1 or newer, which installs Python when it is missing, and `setup.sh` runs in `sh` and offers the package manager's command for it; `scripts/install/setup.py` changes nothing until its plan is answered y or it runs with `--apply`. The validator only reads files when it validates, and the project setup script writes nothing until `--apply`. The [owner decisions script](scripts/owner-decisions.py) reads session logs and writes only the `--out` file you name and the decision record its `add` command names. The transcript and study scripts write only under the `--out-dir` you name, the video text script only in the `--output` folder you name and a temporary folder it removes, and the key script, which needs Windows or Linux with systemd 256 or newer, writes only in the `--keys` folder you name. The launcher is for Windows CMD. The test machine scripts run on the Windows host: [`wsbctl.py`](scripts/testing/wsbctl.py) needs Windows Sandbox's `wsb` command, from Windows 11 24H2, and [`wslctl.py`](scripts/testing/wslctl.py) needs WSL 2; each writes only in the folders and files you name and in the sandbox or distribution it drives. The rest of the guidance works on any operating system.

## When agents load this skill

Use when setting up a machine or a project's context for Claude Code and Codex in plain Markdown, without plugins, or restructuring or checking it and its VS Code workspace: a master setup that sets DEVROOT, DEVSKILLS and DEVTOOLS and installs Python, VS Code, Git, Claude Code or Codex where missing; short AGENTS.md and CLAUDE.md routers; feature, blocker, gotcha, debrief, vulnerability, universal rule and definition documents; checkpoints; an approved task list with session hooks; owner rules citing session log lines; single-root, split-root or hub workspaces; project setup from a manifest; skill links; recycling removed files with their SHA-256; session log copies; per-provider access and temp folders; folder layout; keeping context current; YouTube transcripts and text read from video frames as research evidence; and a Windows launcher giving each VS Code window its own Claude temp folder. Not for ordinary documentation edits, just opening a workspace, writing source code, deploying a skill or publishing.

## The work behind the references

The skill keeps the rules that hold everywhere apart from the choices each project makes: where context lives, the order of the workspace folders, provider access, temp folders, who maintains the routers, LF line endings and the launcher all come from the project's manifest. By default a project is one repository with no folder prefix, and `--name-prefix` adds one, such as `Kaizen_`. Each main document is created and kept by its own script, so its names, metadata and breakouts never depend on a model's judgment, and a lint finds what a hand edit broke. Every script but the two starters and the reference lints has a self-test that builds sample projects, logs or stand-ins in a work folder and checks valid cases and broken ones, such as a router that lost a route, a launcher that would keep its console open, a Claude or Codex access root outside the workspace, two agents sharing one checkpoint, a quoted decision record, or a rule whose origin names the wrong log line. The task list and the hooks were tried end to end in a working project with both Claude Code and Codex, including Codex in its VS Code extension. The master setup was tried from nothing in throwaway Windows Sandboxes, once from an agent's answers and once through its console questions, and in a WSL distribution.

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
