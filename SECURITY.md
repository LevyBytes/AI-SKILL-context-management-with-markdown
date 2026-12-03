# Security policy

The Context Management with Markdown Agent Skill gives Claude Code, Codex and other coding agents a way to keep a project's rules, tasks and decisions in Markdown and JSON records, with the scripts and manuals that maintain them. Its scripts run on your computer only when you or your agent start one; installing or loading the skill runs none of them. It has no analytics, telemetry or tracking.

## Supported versions

The latest commit on the default branch is supported.

## Reporting a vulnerability

Report a vulnerability privately through this repository's [Security tab](https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown/security/advisories/new) ("Report a vulnerability"). This keeps the report private until a fix is ready.

Include what you observed and why it is a security problem, the page or script and the prompt or command that reproduce it, the commit you installed (`git rev-parse --short HEAD` in the skill's folder), your agent and its version, and your operating system.

Keep working exploits, and files made to trigger a problem, out of public issues; send them only in the private report. A bug with no security risk is welcome as a normal [issue](https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown/issues/new).

## Software design

- **Pages are read as text.** Installing or loading the skill runs nothing: an agent reads `SKILL.md` and the reference pages as text when a task calls for them. A page that tells an agent to send your data somewhere, to turn off its permission prompts, or to run a command without showing it to you is in scope for a report.
- **Commands in pages are examples.** Your agent runs a command or code from a page only through its own tools, as its permission settings allow.
- **Copied into your project.** `scripts/copy_tools.py` copies the skill's tools and manuals into a project you name. The copies then run in that project when you or your agents start them, and `scripts/context_management/context_hooks.py` runs on Claude Code and Codex events once the project's hook settings name it.
- **Task checks run commands.** A task's check command, as recorded in `context/TASKS.json`, runs when `tasks.py` checks that task, so treat a `TASKS.json` from someone else as code.
- **The master setup changes your machine once you agree.** `setup.cmd`, `setup.sh` and `scripts/install/setup.py` print a plan and change nothing until you answer y to it, or an agent runs them with `-Apply` or `--apply`. Then they set `DEVROOT`, `DEVSKILLS` and `DEVTOOLS` for your account, or for the system after a UAC prompt; install the tools and VS Code extensions you said yes to; add the tools' folders to your user PATH when you agree; on Windows, name Git Bash in `~/.claude/settings.json` when Claude Code would not find it; copy this skill and link skills into `~/.claude/skills` and `~/.agents/skills`; and set up a project with its hook files. On Linux, Python and Git come from the package manager through `sudo`. Setup changes no folder permissions and runs no Git command.
- **Test machines.** `scripts/testing/wsbctl.py` starts a Windows Sandbox and `scripts/testing/wslctl.py` a WSL distribution, for trying a setup away from your own machine. The sandbox that `wsbctl.py new` writes turns Smart App Control off inside that sandbox only, and your machine's setting stays as it is. The distribution that `wslctl.py create` makes sees no host drive and runs no Windows program, and `wslctl.py` never shuts WSL down or unregisters a distribution.
- **Network.** The master setup downloads what it installs: Python from nuget.org, and VS Code, Git for Windows, Claude Code and Codex from their publishers. Every download is checked before it runs or is unpacked, Python's against the SHA-512 nuget.org records and the others against the SHA-256 their publishers give, and one that does not match is deleted. When a download's certificate cannot be verified on a new Windows, setup lets Windows fetch its missing root certificate once and tries again. `wslctl.py create` downloads a distribution image when given a web address and checks its SHA-256 before using it. The research scripts under `scripts/self_improvement/research/` fetch what you ask for: `study_fetch.py` gets studies and pages from arXiv, OpenAlex, CORE, Semantic Scholar, OpenAIRE, Crossref, doi.org and PubMed, from the addresses you give and from the copies a work's records link to, and `yt_transcript.py` gets a YouTube video's transcripts. `api_keys.py` keeps the keys they send encrypted for your account: DPAPI on Windows, systemd-creds on Linux. No other script reaches the network.
- **Recycling, not deleting.** `scripts/recycle.py` moves files into a task folder with their hashes instead of deleting them.
