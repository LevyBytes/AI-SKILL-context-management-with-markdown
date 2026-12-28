# Context Management with Markdown Agent Skill

![Context Management with Markdown agent skill: Context Routers, Checkpoints, Setup Validation](.github/readme-banner.svg)

Project context guidance and Python tooling for Claude Code and Codex in plain Markdown, structured as reference pages for AI coding agents. Scripts will be added as they are developed or contributed.

> [!WARNING]
> **Work in progress.** Use this skill to learn how to preserve project decisions across Claude Code and Codex sessions and other agent harnesses as support is added for them. Recording a decision in Markdown does not guarantee that an agent will find it when needed or apply it correctly.
>
> I’m developing [SAVMI](https://github.com/LevyBytes/agent-kaizen/blob/HEAD/docs/KAIZEN_SYSTEM.md) (Scope, Adapt, Verify, Manage, Improve). SAVMI is an engineering framework with human authority and continual improvement at its core. I am currently researching agent output performance improvements in this regard.

## Scope

This skill covers the project instructions, feature and blocker records, owner decisions, task list, checkpoints and session hooks that carry a project's context between Claude Code and Codex sessions. It also covers project setup and validation, VS Code workspaces, skill links, test machines and a research store that every project shares.

## Skill Contents

| Area | References | Covers |
| --- | --- | --- |
| Context and routers | [Context management](references/context-management.md), [Routers and starting rules](references/routers-and-rules.md), [Document frontmatter](references/document-frontmatter.md), [Freshness](references/context_management/freshness.md), [Repository agent files](references/context_management/agents-files.md) | Where each kind of fact lives, router lines that say when to open a document, the type and last change at the top of each document, a check that the paths, functions and commands in instruction files still exist, and routes to other repositories' `AGENTS.md` or `CLAUDE.md` |
| Project records | [Features](references/context_management/features.md), [Blockers](references/context_management/blockers.md), [Gotchas](references/context_management/gotcha.md), [Debrief](references/context_management/debrief.md), [Vulnerabilities](references/context_management/vulnerabilities.md) | Feature decisions, problems that block work, agent mistakes, what a finished task learned about the code and suspected weaknesses. A script adds and updates each entry with its source and splits a long document by topic, and a lint checks the result |
| Rules and definitions | [Owner decisions](references/owner-decisions.md), [Rule metadata](references/rule-metadata.md), [Universal rules](references/context_management/universal.md), [Definitions](references/context_management/definitions.md) | The owner's rules, each traced to the message it came from, with its ID, strength, type, tags and lint; the rules every project shares; one definition for each term |
| Tasks and sessions | [Tasks](references/context_management/tasks.md), [Checkpoints](references/context_management/checkpoint.md), [Hooks](references/context_management/hooks.md), [Session log copies](references/session-log-copies.md) | A task list in which each task cites the message that approved it, checkpoints for resuming work, hooks that send each session its rules and task at startup and after compaction, and copies of the session logs that records cite |
| Change control | [Git blocks](references/git-blocks.md), [Recycling](references/recycling.md) | Hooks and settings that leave commits, pushes and pull requests to the owner, which a project can turn off, and removed files kept with their SHA-256 in the task's folder |
| Workspace | [VS Code workspace and access](references/vs-code-workspace-and-access.md), [Folder layout](references/folder-layout.md), [Path variables](references/path-variables.md), [Skill links](references/skill-links.md), [Windows launcher](references/windows-launcher.md) | Single-root, split-root and hub workspaces, separate access and temp folders for Claude and Codex, environment variables for top folders, skills linked from one central folder, and a launcher that opens the workspace with the project's Claude temp folder |
| Setup | [Setup and recovery](references/setup-readiness.md), [Master setup](references/master-setup.md), [Machine preferences and maintenance](references/machine-maintenance.md), [Project venv](references/project-venv.md), [Initialization](references/initialization.md), [Single setup tasks](references/setup-tasks.md), [Validation](references/validation.md) | Detecting and installing tools, setting up a project from a manifest, the project's own Python environment, small scripts for one part of a setup, restoring a missing manifest, and checks of the project, the machine and the clients |
| Tools and tests | [Tool map standard](references/tool-map.md), [Self-tests](references/self-tests.md), [Test machines](references/test-machines.md), [Windows Sandbox .wsb files](references/windows-sandbox-wsb-files.md) | A generated [tool map](references/tools.yaml) of every script's commands, a runner for the scripts' self-tests, and trial setups in a throwaway Windows Sandbox or WSL distribution |
| Research | [Self-improvement research](references/self-improvement-research.md), [Research store](references/research-store.md), [Study queue](references/study-queue.md), [Study browser](references/study-browser.md), [Study audit](references/study-audit.md), [Research pacing](references/research-pacing.md), [Research API keys](references/research-api-keys.md), [Research folder names](references/research-folder-names.md), [Text from video](references/text-from-video.md) | Studies, articles, documentation and YouTube transcripts in one store that every project shares, a download queue, request pacing for each service, encrypted API keys, error checks on stored studies, and text read from video frames |
| Technical documentation | [Technical documentation](references/technical-documentation/INDEX.md) | Outside documentation in the version a project uses, split into complete pages with routes, catalogs, source maps and lints |
| Engineering framework | [SAVMI](references/savmi.md) | An optional guide to product design, guided iteration, verification, work management and continual improvement |

The assets folder holds templates for the [router](assets/context-router.md.template), project brief, decision record, checkpoint, setup manifests, single-root and split-root workspace files, Claude settings, Codex configuration and the launcher.

| Scripts | Requirements |
| --- | --- |
| Context records, project setup and validation | Python 3.12 or later with its standard library |
| [Reference lints](scripts/reference_lints/references_core.py) | Python 3.12 or later and markdown-it-py |
| [Study script](scripts/self_improvement/research/studies/study_fetch.py) and [study queue](scripts/self_improvement/research/studies/study_queue.py) | pypdf, Playwright for Python, and Microsoft Edge or Google Chrome. The study script runs on Python 3.9 or later, the queue on Python 3.12 or later |
| [Video text script](scripts/self_improvement/research/video_text/read_text_from_video.py) | Python 3.12 or later, numpy, ffmpeg, ffprobe and Tesseract |
| [Transcript script](scripts/self_improvement/research/YouTube_transcript/yt_transcript.py) and [key script](scripts/self_improvement/research/studies/api_keys.py) | Python 3.9 or later. The key script runs on Windows, and on Linux with systemd 256 or later |
| Master setup: `setup.cmd` and `setup.sh` | Windows PowerShell 5.1 or later, or `sh` on Linux |
| Test machines: [`wsbctl.py`](scripts/testing/wsbctl.py) and [`wslctl.py`](scripts/testing/wslctl.py) | Windows Sandbox on Windows 11 24H2 or later, and WSL 2 |

Setup prints its plan and makes the changes after approval. The [security policy](SECURITY.md) describes what the scripts change, the programs they start and what they download.

## Supporting Studies

Each design choice below follows the studies cited with it. The manuals linked under each heading give every study's full citation and its findings.

### Routers and Instruction Files

[Context management](references/context-management.md), [Routers and starting rules](references/routers-and-rules.md), [Repository agent files](references/context_management/agents-files.md) and [Freshness](references/context_management/freshness.md).

- A router holds routes alone, and a repository's own agent file stays a route until the owner asks for it: [Evaluating AGENTS.md](https://arxiv.org/abs/2602.11988) (Gloaguen et al., 2026).
- Each main document is one hop from the router, and each breakout one hop from its parent: [Is Progressive Disclosure All You Need for Long-Context Agents?](https://doi.org/10.18653/2026.realm-1.14) (He et al., 2026).
- Starting rules come in order of the harm a breach does, the Repository Rules section sits near the top, and expanding several agent files at once draws a warning: [How Many Instructions Can LLMs Follow at Once?](https://arxiv.org/abs/2507.11538) (Jaroslawicz et al., 2025).
- Every router opens with the sentence that current code outranks stale documentation, an expanded agent file records its source's hash, and a rule lives in one record: [Stale Instruction Files Override the Code in Coding Agents](https://arxiv.org/abs/2610.30571) (Xu and Wu, 2026).
- The freshness check finds outdated file paths, functions and commands in the instruction files: [Context Rot in AI-Assisted Software Development](https://arxiv.org/abs/2606.09090) (Treude and Baltes, 2026).
- Each kind of fact lives in its own record outside the session: [Externalization in LLM Agents](https://arxiv.org/abs/2604.08224) (Zhou et al., 2026) and [Memory as Infrastructure](https://arxiv.org/abs/2609.05510) (Helwig, 2026).
- Status is confirmed from current sources before it is reported, and a record's script settles an entry's status and the time of its last change when it writes it: [STALE](https://arxiv.org/abs/2605.06527) (Chao et al., 2026).

### Record Documents

[Features](references/context_management/features.md), [Blockers](references/context_management/blockers.md), [Vulnerabilities](references/context_management/vulnerabilities.md), [Definitions](references/context_management/definitions.md), [Universal rules](references/context_management/universal.md), [Gotchas](references/context_management/gotcha.md), [Debrief](references/context_management/debrief.md) and [Document frontmatter](references/document-frontmatter.md).

- Entries are added and updated one at a time, by ID, through a script, and a document's hash shows a change made outside its script: [Useful Memories Become Faulty When Continuously Updated by LLMs](https://arxiv.org/abs/2605.12978) (Zhang et al., 2026).
- An entry's status changes in place, and a term defined twice is refused: [When Context Changes](https://arxiv.org/abs/2609.38866) (Guo et al., 2026).
- An entry about code lists its files, and the lint reports one that has moved or gone: [Context Rot in AI-Assisted Software Development](https://arxiv.org/abs/2606.09090) (Treude and Baltes, 2026) and [MemTrace](https://arxiv.org/abs/2610.04838) (Xu et al., 2026).
- A long document moves its entries into topic documents instead of growing, and stays small enough to read whole: [SkillReducer](https://arxiv.org/abs/2603.29919) (Gao et al., 2026) and [How Many Instructions Can LLMs Follow at Once?](https://arxiv.org/abs/2507.11538) (Jaroslawicz et al., 2025).
- A feature entry records a decision with its source, and a definition is one short line: [Evaluating AGENTS.md](https://arxiv.org/abs/2602.11988) (Gloaguen et al., 2026).
- Runtime-tagged universal rules are the ones always sent, and each rule names the lint that checks it: [Governance Decay](https://arxiv.org/abs/2606.22528) (Chen, 2026), [How Many Instructions Can LLMs Follow at Once?](https://arxiv.org/abs/2507.11538) (Jaroslawicz et al., 2025) and [ContextCov](https://arxiv.org/abs/2603.00822) (Sharma, 2026).
- A gotcha names its failure modes, counts its repeats, cites the record where the mistake shows and is a step toward a rule or a check: [Why Do Multi-Agent LLM Systems Fail?](https://neurips.cc/virtual/2025/poster/121528) (Cemri et al., 2025), [How Coding Agents Fail Their Users](https://doi.org/10.18653/2026.emnlp-main.1011) (Tang et al., 2026), [Self-Improving AI Coding Agents Through Accumulated Behavioral Rules](https://arxiv.org/abs/2607.13091) (Aggarwal and Farhady Ghalaty, 2026) and [TellOnce](https://arxiv.org/abs/2606.13174) (Zhou et al., 2026).
- A debrief entry records what a task learned, such as a root cause or a failed approach, in one line that names its files: [Stratum](https://arxiv.org/abs/2610.36153) (Sehgal et al., 2026), [Improving Code Localization with Repository Memory](https://iclr.cc/virtual/2026/poster/10011159) (Wang et al., 2026) and [VibeMemBench](https://arxiv.org/abs/2609.23570) (Fan et al., 2026).
- The hooks send an entry when a session first reads or edits its file, and verifying a task takes its debrief: [Delivery, Not Storage](https://arxiv.org/abs/2607.20972) (Saha, 2026).

### Owner Decisions and Rule Metadata

[Owner decisions](references/owner-decisions.md) and [Rule metadata](references/rule-metadata.md).

- A changed rule is rewritten in place with its newest origin and the date it last changed: [When Context Changes](https://arxiv.org/abs/2609.38866) (Guo et al., 2026).
- Each rule cites the one owner message it came from, checked against the session log, and a cited log line is kept in a copy: [Compaction Laundering](https://arxiv.org/abs/2610.29869) (Dabirsiaghi, 2026).
- A rule states the point of the owner's message and holds until the owner changes it: [TellOnce](https://arxiv.org/abs/2606.13174) (Zhou et al., 2026).
- A rule settles a decision in advance instead of at the moment of action: [Do User-Authored Permission Policies Improve Protection Against AI Agent Overreach?](https://arxiv.org/abs/2608.27443) (Yan, 2026) and [Let the Agent Do It?](https://arxiv.org/abs/2610.06047) (Salerno et al., 2026).
- Rules come from the owner's own messages: [LLM Agent Capabilities Should Follow Task Intent and Context Source](https://arxiv.org/abs/2609.14631) (Zheng et al., 2026).
- A rule records the lint that checks it and tags for when it applies: [ContextCov](https://arxiv.org/abs/2603.00822) (Sharma, 2026) and [Rule Taxonomy and Evolution in AI IDEs](https://arxiv.org/abs/2606.12231) (Cai et al., 2026).

### Tasks and Checkpoints

[Tasks](references/context_management/tasks.md) and [Checkpoints](references/context_management/checkpoint.md).

- Each task keeps its own next action, steps, pending items and questions: [Switch-SWE](https://arxiv.org/abs/2611.02017) (Chang et al., 2026).
- The script is the one writer of the task list: [Push Your Agent](https://arxiv.org/abs/2605.23574) (Cai et al., 2026).
- Each task names what the owner's approval allows and leaves out, and the target it changes: [Overeager Coding Agents](https://arxiv.org/abs/2605.18583) (Qu et al., 2026) and [Coding Agents Are Guessing](https://arxiv.org/abs/2607.02294) (Ji et al., 2026).
- A check or an evidence file verifies a task, and a checkpoint marks how a fact was checked or that it is tentative: [Failure as a Process](https://arxiv.org/abs/2607.09510) (Zhao et al., 2026).
- A new request with a new target becomes a new task, and one task list, shared by both harnesses, carries work across sessions: [GitHarness](https://arxiv.org/abs/2609.36789) (Yang et al., 2026), [Handoff Debt](https://doi.org/10.18653/2026.emnlp-main.738) (KC and Budathoki, 2026) and [When Context Changes](https://arxiv.org/abs/2609.38866) (Guo et al., 2026).
- Items that leave a list are counted, and a checkpoint keeps constraints, observations and unresolved subgoals along with the plan: [Plans Fade Fast](https://arxiv.org/abs/2606.22953) (Mehta and Datta, 2026).
- Checkpoint entries are added and superseded one at a time by a script, with dead ends, verified facts and tentative facts as kinds of their own: [Agentic Context Engineering](https://iclr.cc/virtual/2026/poster/10008343) (Zhang et al., 2026) and [CompAct-Bench](https://arxiv.org/abs/2611.25673) (Chen et al., 2026).
- The checkpoint is kept during the work and sent whole after a compaction: [You Don't Need Long Context, You Need the Record](https://arxiv.org/abs/2611.39334) (Srivastava, 2026).

### Hooks and Compaction

[Hooks](references/context_management/hooks.md), with its pages on [refused tool calls](references/context_management/tool-call-refusals.md) and [Codex's compaction prompt](references/context_management/codex-compaction-prompt.md).

- The owner's rules and the runtime universal rules are sent again from the records after every compaction, and a task's constraints come from its record: [Governance Decay](https://arxiv.org/abs/2606.22528) (Chen, 2026), [Lost in Context Compaction](https://arxiv.org/abs/2608.11242) (Wang et al., 2026) and [Do Agents Still Follow the Rules?](https://arxiv.org/abs/2611.03223) (Zha et al., 2026).
- The state is kept in the records and sent by the hooks rather than left to a compaction prompt: [CompAct-Bench](https://arxiv.org/abs/2611.25673) (Chen et al., 2026).
- The blocks carry the rules and constraints themselves, kept whole, and what must hold after a compaction is sent rather than left behind a route: [Delivery, Not Storage](https://arxiv.org/abs/2607.20972) (Saha, 2026), [Cortex](https://arxiv.org/abs/2610.14216) (Giampieri, 2026) and [An Empirical Study of Harness Design for Coding Agents](https://arxiv.org/abs/2609.20804) (Fan et al., 2026).
- The task's constraints are sent again after 60 tool calls, with the call about to run: [Do LLMs Recognize Your Preferences?](https://proceedings.iclr.cc/paper_files/paper/2025/file/28a46044775d97a4efcbcf14e7f13209-Paper-Conference.pdf) (Zhao et al., 2025), [Instruction Adherence in Coding Agent Configuration Files](https://arxiv.org/abs/2605.10039) (McMillan, 2026) and [Remember When It Matters](https://arxiv.org/abs/2607.08716) (Wu et al., 2026).
- After a compaction, the first call other than a read is held once, at the tool call, until the hook has sent the task, its constraints and the checkpoint, and the refusal says that a summary is a pointer to evidence: [Preventing Premature Commitment in Coding Agents](https://arxiv.org/abs/2607.28815) (Xu et al., 2026), [Push Your Agent](https://arxiv.org/abs/2605.23574) (Cai et al., 2026), [Guardrails as Infrastructure](https://arxiv.org/abs/2603.18059) (Sigdel and Baral, 2026), [Declarative Skills for AI Agents](https://arxiv.org/abs/2606.06923) (Lim et al., 2026), [LLM Agent Authorization Across Context Compaction](https://arxiv.org/abs/2611.32194) (Fei et al., 2026) and [You Don't Need Long Context, You Need the Record](https://arxiv.org/abs/2611.39334) (Srivastava, 2026).

## Example Queries

- "Set up context management in this project for Claude Code and Codex, and show me the plan first."
- "Read the active task and checkpoint, then summarize the last verified result and the remaining work."
- "Review the current change against my recorded decisions and show me which requirements have tests."
- "Record this rule with the message it came from."
- "Check whether this project's context scripts and manuals match the shared skill."

The skill loads automatically when a request matches its scope. It can also be called by name: `/context-management-with-markdown` in Claude Code, `$context-management-with-markdown` in Codex.

## Installation

### Installation with npx

**Requirements:** [Node.js](https://nodejs.org/en/download) 22.20 or later, and [Git](https://git-scm.com/downloads).

```sh
npx skills add LevyBytes/AI-SKILL-context-management-with-markdown
```

The [skills CLI](https://github.com/vercel-labs/skills) prompts for the agents and for project or account installation. It sends anonymous usage data to [skills.sh](https://www.skills.sh/). Set `DISABLE_TELEMETRY=1` to disable this.

### Shared Installation

One copy of the skill is stored in a central folder and linked into each agent's skills folder, so all agents and projects use the same copy.

Links also enable and disable skills on demand, so context is optimized for each task. Agents load the name and description of every linked skill into context; linking the skills a task needs keeps that context focused.

- **Enable:** link the skill into an agent's skills folder. In Claude Code and Codex, a link in a project's `.claude/skills` or `.agents/skills` folder enables it for that project.
- **Disable:** remove the link. The skill stays in the central folder, ready to be linked again.

The examples use `D:\SKILLS` on Windows and `~/SKILLS` on Linux, stored in the environment variable `$env:SKILLS` (`$SKILLS` on Linux). Any folder and variable name can be used.

A scripted installation is available from my [skill-drafting](https://github.com/LevyBytes/AI-skill-drafting) skill, which holds agent skills to a higher standard than the [Agent Skills specification](https://agentskills.io/specification) and links one copy to all your agents to save storage space and share improvements. One command saves the variable, creates the folders, clones the skill and links it into `~/.claude/skills` and `~/.agents/skills`. A second command links it for Google Antigravity. `--skills-root` sets the folder and `--variable` sets the variable name.

<details>
<summary>Windows directions - expand for commands</summary>

#### Scripted Installation

**Requirements:** Python 3.12 or later, and Git.

1. Download [`install_skill.py`](https://github.com/LevyBytes/AI-skill-drafting/blob/HEAD/scripts/install_skill.py):

   ```powershell
   Invoke-WebRequest -UseBasicParsing -Uri "https://raw.githubusercontent.com/LevyBytes/AI-skill-drafting/HEAD/scripts/install_skill.py" -OutFile install_skill.py
   ```

2. Preview the plan:

   ```powershell
   python install_skill.py --repository https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown --skills-root "D:\SKILLS" --variable SKILLS
   ```

3. Install the skill:

   ```powershell
   python install_skill.py --repository https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown --skills-root "D:\SKILLS" --variable SKILLS --apply
   ```

4. Link the skill for Google Antigravity:

   ```powershell
   python install_skill.py --repository https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown --skills-root "D:\SKILLS" --variable SKILLS --into "$HOME\.gemini\config\skills" --apply
   ```

5. Open a new terminal to load `SKILLS`.

#### Manual Installation

**Requirements:** Git.

1. Save `SKILLS` for the Windows account:

   ```powershell
   setx SKILLS "D:\SKILLS"
   ```

2. Set `SKILLS` in the current terminal:

   ```powershell
   $env:SKILLS = "D:\SKILLS"
   ```

3. Create the `SKILLS` folder:

   ```powershell
   New-Item -ItemType Directory -Force -Path $env:SKILLS
   ```

4. Clone the skill:

   ```powershell
   git clone https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown "$env:SKILLS\context-management-with-markdown"
   ```

5. Create the Claude Code skills folder:

   ```powershell
   New-Item -ItemType Directory -Force -Path "$HOME\.claude\skills"
   ```

6. Link the skill for Claude Code:

   ```powershell
   New-Item -ItemType Junction -Path "$HOME\.claude\skills\context-management-with-markdown" -Target "$env:SKILLS\context-management-with-markdown"
   ```

7. Create the skills folder shared by the other agents:

   ```powershell
   New-Item -ItemType Directory -Force -Path "$HOME\.agents\skills"
   ```

8. Link the skill for the other agents:

   ```powershell
   New-Item -ItemType Junction -Path "$HOME\.agents\skills\context-management-with-markdown" -Target "$env:SKILLS\context-management-with-markdown"
   ```

9. Create the Google Antigravity skills folder:

   ```powershell
   New-Item -ItemType Directory -Force -Path "$HOME\.gemini\config\skills"
   ```

10. Link the skill for Google Antigravity:

    ```powershell
    New-Item -ItemType Junction -Path "$HOME\.gemini\config\skills\context-management-with-markdown" -Target "$env:SKILLS\context-management-with-markdown"
    ```

#### Enabling and Disabling the Skill

- Disable the skill in Claude Code:

  ```powershell
  (Get-Item "$HOME\.claude\skills\context-management-with-markdown").Delete()
  ```

- Disable the skill in the other agents:

  ```powershell
  (Get-Item "$HOME\.agents\skills\context-management-with-markdown").Delete()
  ```

- Disable the skill in Google Antigravity:

  ```powershell
  (Get-Item "$HOME\.gemini\config\skills\context-management-with-markdown").Delete()
  ```

- Enable the skill again with the link commands in steps 6, 8 and 10 of Manual Installation.

</details>

<details>
<summary>Linux directions - expand for commands</summary>

#### Scripted Installation

**Requirements:** Python 3.12 or later, and Git.

1. Download [`install_skill.py`](https://github.com/LevyBytes/AI-skill-drafting/blob/HEAD/scripts/install_skill.py):

   ```sh
   curl -fsSLO https://raw.githubusercontent.com/LevyBytes/AI-skill-drafting/HEAD/scripts/install_skill.py
   ```

2. Preview the plan:

   ```sh
   python3 install_skill.py --repository https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown --skills-root ~/SKILLS --variable SKILLS
   ```

3. Install the skill:

   ```sh
   python3 install_skill.py --repository https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown --skills-root ~/SKILLS --variable SKILLS --apply
   ```

4. Link the skill for Google Antigravity:

   ```sh
   python3 install_skill.py --repository https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown --skills-root ~/SKILLS --variable SKILLS --into ~/.gemini/config/skills --apply
   ```

5. Open a new terminal to load `SKILLS`.

#### Manual Installation

**Requirements:** Git.

1. Save `SKILLS` in `~/.bashrc`:

   ```sh
   echo 'export SKILLS="$HOME/SKILLS"' >> ~/.bashrc
   ```

2. Set `SKILLS` in the current terminal:

   ```sh
   export SKILLS="$HOME/SKILLS"
   ```

3. Create the `SKILLS` folder:

   ```sh
   mkdir -p "$SKILLS"
   ```

4. Clone the skill:

   ```sh
   git clone https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown "$SKILLS/context-management-with-markdown"
   ```

5. Create the Claude Code skills folder:

   ```sh
   mkdir -p ~/.claude/skills
   ```

6. Link the skill for Claude Code:

   ```sh
   ln -s "$SKILLS/context-management-with-markdown" ~/.claude/skills/context-management-with-markdown
   ```

7. Create the skills folder shared by the other agents:

   ```sh
   mkdir -p ~/.agents/skills
   ```

8. Link the skill for the other agents:

   ```sh
   ln -s "$SKILLS/context-management-with-markdown" ~/.agents/skills/context-management-with-markdown
   ```

9. Create the Google Antigravity skills folder:

   ```sh
   mkdir -p ~/.gemini/config/skills
   ```

10. Link the skill for Google Antigravity:

    ```sh
    ln -s "$SKILLS/context-management-with-markdown" ~/.gemini/config/skills/context-management-with-markdown
    ```

#### Enabling and Disabling the Skill

- Disable the skill in Claude Code:

  ```sh
  rm ~/.claude/skills/context-management-with-markdown
  ```

- Disable the skill in the other agents:

  ```sh
  rm ~/.agents/skills/context-management-with-markdown
  ```

- Disable the skill in Google Antigravity:

  ```sh
  rm ~/.gemini/config/skills/context-management-with-markdown
  ```

- Enable the skill again with the link commands in steps 6, 8 and 10 of Manual Installation.

</details>

### Project Setup

The installations above make the skill available to agents. Project setup adds the context documents, scripts and hooks to a project.

| Goal | Starting point |
| --- | --- |
| Set up a new machine and first project | [Master Setup](#master-setup) checks what is available and proposes the missing pieces. |
| Use an existing environment or adopt a project | [Setup and recovery](references/setup-readiness.md) helps you reuse installed tools, your Python environment and any existing project manifest. |
| Set up a project for Codex CLI alone | `codex-cli` is the `project_mode` to choose in [Master Setup](#master-setup). |

#### Setup by an Agent

An agent can run the setup from a request like this in a fresh session, adjusted to your clients and project folder:

> Use the Context Management with Markdown skill at <https://github.com/LevyBytes/AI-SKILL-context-management-with-markdown> to set up my development environment and the project in this folder for Codex CLI only. Follow the skill's setup and recovery guide. Check what I already have, ask about missing decisions and show me the plan before making changes. Wait for my approval. Keep the setup manifest and tell me what you verified, what failed and what I still need to do in the client.

#### Master Setup

[Master setup](references/master-setup.md) checks the folders in `DEVROOT`, `DEVSKILLS`, `DEVTOOLS` and `RESEARCH`, the Python environment and the installed tools. Tool installs, account links, extensions, PATH changes and hooks are separate choices. `DEVSKILLS` names the shared skills folder; the scripted installation saves that name with `--variable DEVSKILLS`.

1. Download the repository from GitHub with **Code → Download ZIP**. On Windows, check the source, then use **Properties → Unblock** if the ZIP is marked as downloaded.
2. Start `setup.cmd` on Windows or `sh setup.sh` on Linux. If Python is missing, the starter can ask separately about installing it.
3. Choose the project layout. `full`, the default, prepares a VS Code workspace for Claude Code and Codex. `codex-cli` prepares the project for Codex CLI.
4. Review the plan before approving each stage. For a project, keep the path to `work/<stamp>_context_setup/setup-manifest.json` that setup reports, then continue with the [Installation Checks](#installation-checks).

An agent starts with detection: `setup.cmd -Detect` on Windows, or `sh setup.sh --detect` on Linux with Python 3.12 or later. Windows lists the candidate interpreters. Once you approve one, the agent can repeat detection with `-InspectionPython` and its absolute path to see the Python questions.

#### Installation Checks

These three checks confirm a project that was set up with hooks:

1. **Machine and project.** Keep the manifest and run the [validation](references/validation.md) with the tools interpreter you selected. It checks the project, the machine and the clients separately or together.
2. **Client trust and activity.** Review the project and hook commands before granting trust. In Codex CLI, use `/hooks`. In Codex for VS Code, use **Settings → Hooks** or **Review hooks**. In Claude Code, review workspace trust. Start a fresh session in each selected client, send a message and let the turn finish.
3. **Usable task records.** Ask the agent to run the [combined check](references/setup-readiness.md#completion) with `--clients` and the relevant names from `claude`, `codex-cli` and `codex-vscode`. Then approve a small task and confirm that the agent records it against your request.

A project set up with the hooks left out can still be checked against its manifest.

#### Recovery

If project files exist and the manifest is missing, master setup can restore it from the same project folder and answers. If you have a valid manifest, keep it and check the [machine preferences](references/machine-maintenance.md) before repeating setup. [Setup and recovery](references/setup-readiness.md) covers missing tools, interrupted setup and client checks.

#### Project Tool Updates

`copy_tools.py` updates a project's copies of the scripts and manuals to the versions in the shared skill. It takes the folder that holds `CLAUDE.md` or `AGENTS.md`, writes to its `context` folder and runs on Python 3.12 or later. The same command with `--apply` left out previews the copies, which is useful for a project whose copies were edited.

- On Windows, in PowerShell:

  ```powershell
  python "$env:SKILLS\context-management-with-markdown\scripts\copy_tools.py" --project-root "D:\PROJECTS\Kaizen_Planner" --apply
  ```

- On Linux:

  ```sh
  python3 "$SKILLS/context-management-with-markdown/scripts/copy_tools.py" --project-root ~/PROJECTS/Kaizen_Planner --apply
  ```

Repeat the [Installation Checks](#installation-checks) after an update.

## Supported Agents

| Agent | Skills folder |
| --- | --- |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills` |
| [Codex](https://developers.openai.com/codex/skills) | `~/.agents/skills` |
| [Google Antigravity](https://antigravity.google/docs/skills) | `~/.gemini/config/skills` |
| [GitHub Copilot](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills) | `~/.agents/skills` |
| [Grok Build](https://docs.grok.com/build/agents-window/skills) (formerly Cursor) | `~/.agents/skills` |
| [Pi](https://pi.dev/docs/latest/skills) | `~/.agents/skills` |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness/blob/HEAD/packages/skill/skill-filesystem/README.md) | `~/.agents/skills` |

Project setup, hooks and task records are built for Claude Code and Codex. Setup can also write a `GEMINI.md` that brings the project's instructions to Google Antigravity and Gemini CLI. The other agents load the skill and its reference pages.

## Skill Conformance

This skill meets the [Agent Skills specification](https://agentskills.io/specification), the open standard originally developed by Anthropic, and exceeds its format requirements.

## Contributing

Pull requests are accepted from approved contributors. Open an issue that describes the proposed change; the maintainer reviews the issue and the GitHub account before approval. See [CONTRIBUTING](.github/CONTRIBUTING.md). This is to deal with the unsolicited advertisements and bot spam that now permeate the GitHub community.

## Sources and License

The reference pages are written for this skill and cite the studies and documentation they follow. Report errors by opening an issue.

The [SAVMI guide](references/savmi.md) by [LevyBytes](https://github.com/LevyBytes) is licensed under [AGPL-3.0-only](assets/licenses/AGPL-3.0-only.txt).

Context Management with Markdown Agent Skill is dual-licensed under [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE), at your option.
Copyright (c) 2026 David Levy (LevyBytes) and the Context Management with Markdown Agent Skill contributors. Required notices are in [NOTICE](NOTICE).

This skill is part of my [Agent Kaizen](https://github.com/LevyBytes/agent-kaizen) skill library, which supports my [SAVMI](https://github.com/LevyBytes/agent-kaizen/blob/HEAD/docs/KAIZEN_SYSTEM.md) framework.
