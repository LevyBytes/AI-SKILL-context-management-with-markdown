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
- **Network.** Only the research scripts under `scripts/self_improvement/research/` reach the network: `study_fetch.py` fetches the studies and pages you ask for, from Semantic Scholar, Crossref, OpenAlex, arXiv and the addresses you give, and `yt_transcript.py` fetches a YouTube video's transcripts. `api_keys.py` keeps the keys they send encrypted for your account: DPAPI on Windows, systemd-creds on Linux.
- **Recycling, not deleting.** `scripts/recycle.py` moves files into a task folder with their hashes instead of deleting them.
