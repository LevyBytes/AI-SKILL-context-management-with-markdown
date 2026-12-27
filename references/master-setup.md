# Master setup

Open when setting up a machine for context management in Claude Code and Codex from nothing, rerunning that setup, or answering its questions for an owner as an agent, with `setup.cmd`, `setup.sh` or `scripts/install/setup.py`.

Start with [setup and recovery](setup-readiness.md) for scope, prior decisions and completion. For inspection without setup use [machine maintenance](machine-maintenance.md).

## What it sets up

Master setup can prepare a new machine or complete an existing one. Choose the tools, account links, project layout and hooks separately. A project for Codex CLI alone does not require VS Code or Claude Code.

1. The path variables `DEVROOT` (projects and development files), `DEVSKILLS` (skills), `DEVTOOLS` (tools) and `RESEARCH` (the research store every project shares, `$DEVROOT/RESEARCH` by default), first, because everything after them lives in their folders. Setup cannot go on without them. An answers file from before `RESEARCH` was asked still works: the plan uses the default folder and says so. Every project setup makes lists `RESEARCH` as a workspace folder and a write root for both agents, so no project links or copies the store; see [Research store](research-store.md).
2. Python 3.12 or newer and the tools' venv, which runs the skill's scripts and every project command setup writes. While it has none, setup asks which venv to use: Enter makes `$DEVTOOLS/Python/venvs/cm`, and an existing venv's folder is used instead and saved in `$DEVTOOLS/cm-setup/tools-venv.txt`, so later runs use it without asking. A project shares this venv unless the owner asks for another ([Project venv](project-venv.md)).
3. Setup offers missing tools. You can decline VS Code, Git, Claude Code or Codex individually or identify an existing installation.
4. VS Code extensions. Set `vscode_extensions` to `claude` or `codex` for one client, `y` for both or `n` for neither. Select hooks separately.
5. Setup asks before adding tool folders to the user PATH.
6. On Windows, Git Bash named for Claude Code when Claude Code would not find it by itself.
   When Google Chrome is found, `research_browser` asks where to put a Chrome profile for finding and downloading studies, and suggests `$DEVROOT/tools/chrome-research-extension`. Setup makes it and opens Chrome on it, and the user adds the Playwright Extension there, which Chrome keeps inside the profile. `n` leaves it out. See [Study browser](study-browser.md).
7. Setup copies the skill into `$DEVSKILLS` when needed. The `skills` answer selects all, none or named skills for the account. When linking, `skill_harnesses` selects `claude`, `codex` or `both`. See [Skill links](skill-links.md).
8. A project, from a manifest that setup writes from the answers and passes to `scripts/initialize-project.py`, as [Initialization](initialization.md) describes; the manifest stays in the project's `work/<stamp>_context_setup/` folder with the setup report. Two questions choose the project's venv: `project_venv`, "Do you have an already existing venv you would like to use for this project?", answered with the venv's folder or n, and on n `project_venv_create`, "Would you like to create a new venv for this project at `$DEVROOT/Python/venvs/<project name>`?". Setup makes that venv with `python -m venv` and changes no PATH; n to both shares the tools venv. `coderabbit` asks whether CodeRabbit reviews the project's pull requests; on `y` the project gets the rule that such a pull request has 100 changed files or fewer.
   For Codex CLI alone, set `project_mode` to `codex-cli`. The project gets `AGENTS.md`, a Codex checkpoint and Codex configuration alongside shared records and tools. Setup omits Claude files, the VS Code workspace and the launcher. Omit `workspace_file`, `objective_claude`, `gemini`, `objective_gemini`, `agent_context` and `codex_clients` in this mode. Project skill links target Codex alone. Omit `project_mode` for the full workspace.
   In a full workspace, `gemini` (`y` by default) writes `GEMINI.md` and its checkpoint for Google's agents, Antigravity and Gemini CLI. Setup installs neither of them, and their settings, hooks and task claims are not supported yet. `agent_context` is `shared` by default; `separate` gives each agent a full router of its own, as [Shared or separate contexts](routers-and-rules.md#shared-or-separate-contexts) explains.

9. In CLI mode `hooks` accepts `y` or `codex` for Codex CLI hooks and `n` to omit them. In a full workspace, `hooks` accepts `y` for both harnesses, `n` for neither, `claude` or `codex`. For Codex in a full workspace, `codex_clients` selects `cli`, `vscode` or `both` (default) for verification. The initializer writes the hook files with the rest of the project. Setup then runs `check_hooks.py --install` for each selected agent, which changes nothing when they are in place. See the [hooks manual](context_management/hooks.md). Setup always turns on [the Git blocks](git-blocks.md), and its plan says so: agents can read Git, and the owner runs every command that changes it. Without hooks, only Claude Code's deny entries hold, and nothing blocks Codex.

Setup changes no folder permissions and runs no Git command, and the only PATH change it makes is the one its PATH question names.

## Starting it

- Windows: run `setup.cmd` from the skill's folder. A double-clicked `.ps1` opens in Notepad, so `setup.cmd` starts `setup.ps1`, which sets the variables, asks which venv runs the tools, finds Python or installs it when that venv is to be made, makes it and hands over to `setup.py`.
- Linux: run `sh setup.sh`. It finds Python 3.12 or newer, or offers the package manager's command to install it, and hands over to `setup.py`, which asks for the variables itself.

Windows can mark a downloaded ZIP and its extracted files as coming from the internet. If you trust the source and your machine permits it, you can select Unblock in the ZIP’s Properties or use `Unblock-File` before extraction.

## Questions and answers

In a console, setup asks each question there; Enter takes the suggested answer shown in brackets. Answering n to a path variable warns once and stops on the second n. A tool question also takes c, to install into another folder, or p, to give the path of an existing installation, which setup checks and asks for again until it is one; Enter at that prompt looks again, taking an installation made meanwhile or asking the question again. Review each plan before answering y. Python installation on Linux and the Windows bootstrap can require approval before the project plan is available.

An agent's shell takes no input, so an agent never waits on a prompt:

1. Run `setup.cmd -Detect` or `sh setup.sh --detect`. Windows first lists Python candidates. Linux requires Python 3.12 or newer for detection. The JSON report gives the questions available at that stage, their IDs, suggestions and conditions.
2. Reuse recorded answers. Ask the owner only unresolved questions in chat. Review each condition after earlier answers, skipping all project questions when `project` is `n`. Write one JSON object keyed by id. Use the answer forms shown for each tool. Claude Code's native installer has a fixed destination. Decline it or identify an existing executable if portability is required.
3. Run with `-Answers <file>` or `--answers <file>` to see the plan, and show the owner the whole plan and exact apply command, including the answers path. Explain each install, write, variable scope and PATH change. A separate harness approval can still be required. Stop on denial. With an answers file, setup does not ask "Apply this plan?", so the owner's yes in chat takes its place: run again with `-Apply` or `--apply` only after it. A question that applies and has no answer stops setup before anything is written, and names the ids it needs.

On Windows, plain `-Detect` lists candidate paths without running Python. Inspect the executable and its source with the owner before use. A folder name, `pyvenv.cfg` and a version check cannot establish who controls an executable. To get the Python questions, repeat detection with `-InspectionPython` and the absolute path to the approved interpreter. The choice applies only to this inspection. A discovered path or saved marker alone authorizes no execution. Review the tools location, saved environment and executable sources before planning with answers, which can run interpreters.

When an inspection interpreter is supplied, read both `questions` and any `next_stage.questions` in the same report. Suggestions can change after choosing different roots. A machine without Python answers in two rounds: the first file holds `setup.ps1`'s questions (`DEVROOT`, `DEVSKILLS`, `DEVTOOLS`, `RESEARCH`, `variable_scope`, `tools_venv`, `python`; `python` is not needed when `tools_venv` names an existing venv), and once the venv exists, detection with its approved interpreter prints `setup.py`'s. One file can hold both rounds' answers.

Detection lists a saved tools venv as unverified. When the default interpreter is absent, include a fallback answer for `tools_venv` in case planning finds the saved selection unusable. An explicit venv folder overrides a saved choice after validation. Omitting the answer or using the default fallback keeps a valid saved choice. Detection never runs a saved interpreter to answer this question.

## Checks before anything changes

After the plan, and before anything is written, setup checks that the plan can be carried out. When it cannot, it prints "CHECKS FAILED, so nothing was changed" with one line per problem and exits with status 2:

- Free space, added up per drive: each download, each tool's folder, the venv and the skill copy, with 500 MB to spare. `setup.ps1` checks the venv's drive and, when it installs Python, the Python folder's.
- Each download host the plan needs answers at all: `update.code.visualstudio.com` for VS Code, `api.github.com` and `github.com` for Codex and Windows Git, `downloads.claude.ai` for Claude Code, and `api.nuget.org` for Python. A proxy or firewall that blocks one shows here instead of halfway through.
- The Python, venv, and on Windows the VS Code and Git folders are new, empty or already setup's own.
- On Linux, Git comes from the package manager through sudo, so setup checks that the package manager and sudo exist and that sudo accepts this account. A password prompt is fine in a terminal; an agent's shell cannot type one, so there the answer is to install Git first or answer git with n.

`setup.ps1` needs Windows PowerShell 5.1 or newer. Its `-Detect` report adds the PowerShell version, whether this account is elevated, can approve a UAC prompt or is a standard account, each fixed drive's free and total space, Smart App Control's state and any existing venv candidates during bootstrap. Download host checks wait for the plan. An account on a machine with multiple detected user profiles or a standard account is offered user scope for the variables, since system scope needs an administrator, and in a console a declined UAC prompt offers user scope as well. `setup.py --detect` adds the free space of DEVROOT, DEVSKILLS, DEVTOOLS and the home folder.

## How each tool is installed

| Tool | Windows | Linux |
| --- | --- | --- |
| Python | python.org's package on nuget.org for the newest 3.14 release, unpacked into `$DEVTOOLS\Python\Python314`; `python.exe` must carry the Python Software Foundation's signature. No installer runs, so PATH, the registry and the Start menu stay as they are, and Smart App Control finds no unsigned installer file to block | the package manager, offered by `setup.sh` |
| VS Code | the User setup into `$DEVTOOLS\VSCode`, without its PATH entry or the `copilot` command | the archive into `$DEVTOOLS/VSCode`, which does not update itself and needs the libraries a Linux desktop has |
| Git | PortableGit into `$DEVTOOLS\Git` | the package manager, through sudo |
| Claude Code | its native installer, which always uses `~/.local/bin` | the same |
| Codex | the release package into `$DEVTOOLS/Codex/<version>` | the same |

Every download is checked before it runs or is unpacked, Python's against the SHA-512 nuget.org records and the others against the SHA-256 their publishers give, and a download that does not match is deleted. On a new Windows, Python trusts only the root certificates already in Windows' store, while Windows fetches a missing one the first time it needs it; when a download's certificate cannot be verified, setup lets Windows reach that address once, hidden, and tries again. In WSL, setup suggests no Linux VS Code, because VS Code on Windows opens the distro's folders through its WSL extension; answered y anyway, setup installs it and its extensions past the prompt in which Linux VS Code asks to continue inside WSL.

## Running it again

A second run checks installed tools and reads VS Code’s `extensions.json` to identify missing extensions. Skill and project questions still apply. Review proposed updates to managed files. Setup keeps a different skill copy in `$DEVSKILLS` unless the owner chooses replacement, which moves the old folder to `$DEVTOOLS/cm-setup/replaced/`.

For manifest recovery, select the same project folder, layout and answers. When the initializer plans no file changes, master setup reuses a matching `work/*_context_setup/setup-manifest.json` or proposes saving one separately. This preserves previous setup records. After applying, use the reported path for [validation](validation.md).

Project setup stops if the retained initializer lacks support for `workspace.python_venv`, `context.hook_clients`, `context.router_imports`, `git_blocks` or the requested `codex-cli` layout. Even an empty client selection matters because older versions can print instructions for both harnesses. Ask the owner before replacing a retained copy.

## Self-test

`scripts/install/setup.py --self-test --work <new folder>` checks the answers and their refusals, detection by file, the VS Code extensions a second run still installs, the profile and PATH changes, a whole Linux run from an answers file with fake downloads through the real `initialize-project.py`, `link_skills.py` and `check_hooks.py`, which a Windows host skips and counts as skipped, a refused download, the checks before anything changes (an unreachable host, too little room, a folder with other files, sudo's answers) and that a failed check stops an apply, the second try after Windows fetches a missing root certificate, the Claude settings merge and the Windows manifest. `setup.ps1 -SelfTest -Work <new or empty folder>` checks the bootstrap's decisions, among them the elevation reading, the scope it suggests, room per drive, the target folders, the Python release it picks from nuget.org's list, the package's SHA-512 and that only its `tools` folder is unpacked. Neither downloads anything or changes the machine outside the work folder. To try setup itself without changing your own machine, run it in a throwaway Windows Sandbox or WSL distribution, as [Test machines](test-machines.md) shows.
