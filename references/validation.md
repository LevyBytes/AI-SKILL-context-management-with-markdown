# Validation

Open when preparing a setup manifest, or when checking a project's setup against one.

With no `--clients`, this is a project check. For a machine and project, add `--clients` followed by the requested names from `claude`, `codex-cli` and `codex-vscode`. Run with the selected tools interpreter. Missing required live evidence gives exit 1. See [completion](setup-readiness.md#completion) for the separate observations still needed.

## Manifest first

Use the manifest saved by master setup when one exists. For Codex CLI alone, choose `project_mode` of `codex-cli` in [master setup](master-setup.md) to generate the single provider manifest. Selecting `--clients codex-cli` limits validation and leaves the project layout unchanged. If the manifest is missing, [recover it](setup-readiness.md#completion) before claiming a complete setup.

For a full workspace, start from the [single-root manifest](../assets/setup-manifest.template.json) or the [split-root manifest](../assets/split-root.setup-manifest.template.json), both of schema 4 and both with an empty `project.name_prefix`. Copy it into the task's evidence folder, replace its placeholders with a tool that writes JSON, and parse it strictly before you set up the project.

The manifest declares the roots, an optional name prefix for the project folder, the paths, a `providers` object with settings for each selected harness, optional Python settings, the required folders, optional skill links and skill sources, who maintains the routers, the role of each context document, the brief's purpose, boundaries and publication rules and each harness's first objective (each optional), the folder of the main documents, the router sections the harnesses share and each harness's own, a checkpoint for each selected harness, the launcher, the PATH policy and what setup must keep.

To create the files a manifest declares, run [the initializer](initialization.md), then validate.

Keep the absolute paths of a particular machine out of the skill.

## The validator

Run `scripts\validate-project-setup.py` with Python 3.12 or newer, giving it the context root and the manifest's path.

It refuses duplicate JSON keys, constants outside the JSON standard and TOML that does not parse, and it reads TOML with the standard library's `tomllib` in the interpreter that runs it.

In `codex-cli` mode the validator checks the declared project roots, any selected Python environment, Codex settings, shared records and Codex router. It skips loading a VS Code workspace and Claude settings. The launcher must be disabled. The workspace file, terminal profile and Claude settings checks below apply to full mode.

It resolves the workspace folders before comparing their order with the manifest's, and requires every declared root to exist. When `project.name_prefix` is not empty, the project folder's name must start with it. Python and harness settings are checked only where the manifest declares them. For the project's venv, `python_venv` fails while `workspace.python_venv` is undecided or names a folder with no `pyvenv.cfg`, and `python_path_resolved` fails when the workspace's interpreter is not the venv's. Each harness's access roots, Codex's `exclude_tmpdir_env_var` and `exclude_slash_tmp` and the temp folders are checked separately. A manifest without `exclude_slash_tmp` says nothing about `/tmp`; with it set to `true`, Codex's `TMPDIR` must name the project's temp folder too, except on Windows.

The workspace's `files.eol` setting and the manifest must both select LF as the line ending for text files.

When `workspace.terminal` is declared, the workspace's default Windows terminal profile, that profile and each declared terminal variable must equal what the declaration gives; without the declaration, a workspace on Windows whose settings do not hold `terminal.integrated.defaultProfile.windows` gets a warning, and any other is skipped, also one that sets it to `null`.

Every Claude and Codex access root in the settings must be a workspace folder or inside one (`claude_workspace_folders`, `codex_workspace_folders`). Each settings key the manifest declares for a harness is compared with that harness's settings file, and a declared key that overlaps a key the provider's own fields set, or that would replace PATH, is refused.

The required context documents must exist, and the routers must link them with real inline Markdown links, as the declared router ownership requires. Text in comments, code spans and fenced blocks, malformed links and bare paths do not count as links.

When `context.router_parity` is declared, the listed routers must have the same `##` headings in the same order, each harness section the manifest names, and the same text in every other section; text before the first section may differ. When `context.router_imports` is declared, each router it names must import the other router exactly once, with a line such as `@./AGENTS.md` outside code and comments, hold each harness section, and repeat none of the shared ones (`router_imports`). An import inside a comment counts too, because Gemini CLI also follows it: beside the required line it is a second one, and the check fails. [Shared or separate contexts](routers-and-rules.md#shared-or-separate-contexts) explains both keys. When `context.checkpoints` is declared, each router's checkpoint must exist, be linked from that router and belong to no other router.

A router, required document or checkpoint that still holds an uppercase `__PLACEHOLDER__` outside comments, code spans and fenced blocks fails.

When `context.documents.decisions` is declared, the record must exist and meet the [owner decisions](owner-decisions.md) standard: no quoted messages, no review notes, no old source lines, every rule under a subject heading with a correct metadata block, and no ID used twice. The check reads only the record; `scripts\owner-decisions.py check` checks each origin against the session logs.

When `context.work_root`, `context.session_log_copies` or `context.tools_root` is declared, it must be a relative folder inside the context root, and it must exist. Task folders and their [recycle](recycling.md) folders go in the work root, [session log copies](session-log-copies.md) in their own folder and the project's own tools in the tools root. A folder the manifest leaves out is not checked. When `context.documents.tools` is declared, the `tool_map` check requires the tool folder and a map that matches every tool in it, as [`custom_lint_tools.py`](tool-map.md) checks it.

When `context.document_frontmatter` is `true`, `Document Type`, `description` and `last_modified` are checked in each Markdown document the manifest declares. The description must be under 1024 characters. The check names each path that fails, and it is skipped when the manifest leaves the option out or sets it to `false`. [Document frontmatter](document-frontmatter.md) describes the script that writes the frontmatter and its lint.

When `skill_links` or `skill_sources` gives any links, each link must sit directly in `.claude/skills` or `.agents/skills` inside the context root and resolve to its absolute target, the target must hold `SKILL.md`, and a full workspace must name the link in `search.exclude`. The validator expands `skill_sources` on each run, as [Skill links](skill-links.md) explains.

`context.docs_folder` must be a relative folder inside the context root that exists and holds `DEFINITIONS.md`, `UNIVERSAL.md`, `FEATURES.md`, `BLOCKERS.md`, `GOTCHA.md`, `DEBRIEF.md` and `VULNERABILITIES.md`. A manifest that still declares the retired `features_index`, `feature_documents`, `documents.workspace_feature` or `issue_records` fails. The lints of [`definitions.py`](context_management/definitions.md), [`universal.py`](context_management/universal.md), [`features.py`](context_management/features.md), [`blockers.py`](context_management/blockers.md), [`gotcha.py`](context_management/gotcha.md), [`debrief.py`](context_management/debrief.md) and [`vulnerabilities.py`](context_management/vulnerabilities.md) run on that folder, each reported under `definitions_documents`, `universal_documents`, `features_documents`, `blockers_documents`, `gotcha_documents`, `debrief_documents` or `vulnerabilities_documents` with the lint's own findings, and every router must link the seven main documents, except one that imports another router. When several routers share no sections, because `context.router_parity` is null, each main document needs a link from at least one of them. The lints read no session log; each manual gives the lint's `--verify-sources`, which does.

When the Windows launcher is enabled, it must be a `.cmd` file directly in the context root, with LF line endings and no BOM. Its workspace file, Claude temp folder and `launcher.code_exe` must match the manifest, and its lines must match the template exactly: it finds `Code.exe` from `launcher.code_exe`, then beside the `code.cmd` on PATH, then in the user and system installations, starts it with `--preserve-env`, and stops with a message when none is found instead of opening the workspace without the project's environment. The validator never runs the launcher.

Project setup writes the hook files that `context.hook_clients` asks for, and the owner reviews project and hook trust in each selected client. `hooks_claude` and `hooks_codex` pass when `.claude/settings.local.json` or `.codex/hooks.json` runs `context_hooks.py`. They fail when the manifest asks for that agent's hooks and the file is missing, runs no such hook, leaves out an event such as `SessionStart` or names another folder's script or project, as after the project was moved, and when the harness cannot read the file, such as one with a byte order mark. A manifest without the list asks for the hooks of every agent it declares; a list that leaves the agent out skips its row, unless its hook file runs `context_hooks.py` all the same: then that row passes, and the agent's `git_blocks` row is checked as any other's. `hook_clients` fails when the list names an unknown client, or when hooks are asked for and `context.docs_folder` is not `context`, the only folder they read. `git_blocks_claude` and `git_blocks_codex` appear once a hook file runs `context_hooks.py`. They read the files and run no hook: they pass when its `PreToolUse` handlers run the project's own `context_hooks.py`, with the `--harness` and `--project-root` it needs, for every shell tool, without `async`, `asyncRewake` or `if`, and the project's copies of the scripts have the blocks. Whether a hook fires and refuses is for `check_hooks.py` and a real session to show. They fail when `git_blocks` in the manifest says otherwise, which with `git_blocks` set to `false` means a hook that is still set up to refuse, and when the project's copy of `context_hooks.py`, `git_guard.py` or `tasks.py` is missing, cannot be parsed, lacks the function its part of the blocks needs, or names another version of the blocks in `GIT_BLOCKS` than the skill's `check_hooks.py`. The rest of a copy's text is not checked, so one that was edited by hand can pass; `copy_tools.py` compares every byte. They are skipped when the blocks are off and the hook lets Git through. Without a hook file, the row appears only as a warning, when the blocks are on and `context.hook_clients` names no client of that agent. `claude_git_denials` fails when Claude's settings lack a Git block and is skipped when the blocks are off. `codex_project_trust` reads the user's Codex `config.toml`, under `CODEX_HOME` when it is set, and is not run until the project is trusted. Each not-run row names the step that completes it, and `check_hooks.py` checks every handler and whether the hooks fire.

Any persistent PATH change fails, as does a harness setting that replaces PATH and any change to a process's PATH, unless the manifest approves that file by the SHA-256 the owner reviewed.

The validator writes nothing but the `--report` file, and at the end it checks that every file it read is unchanged.

## Results

- `passed`: the named check succeeded.
- `failed`: the setup breaks the manifest, or a file cannot be parsed safely.
- `skipped`: the check does not apply to the selected profile.
- `not-run`: the evidence was not gathered, such as opening a window, starting a terminal, trust the owner has not given yet, or, when the validator runs alone, a second setup run; setup's `--apply` plans that second run itself.
- `warning`: something the owner should know that breaks nothing, such as a project sharing the context scripts' venv. It changes no exit status.

Each result includes a reason. A project check can exit successfully with pending observations. With `--clients`, missing machine settings or required live evidence give exit 1. The combined check leaves terminal startup and a repeat plan for separate verification. A passing hook check also leaves task approval untested. See [completion](setup-readiness.md#completion).

## Self-test

The self-test builds sample projects that must pass: one root, separate context and source roots, generated routers and routers kept by hand, a `GEMINI.md` that imports `AGENTS.md`, routers that differ, a Claude root and a Codex root inside a workspace folder, a declared Developer PowerShell profile whose `Join-Path` and `Test-Path` calls must not count as PATH changes, a decision record with metadata blocks, and the seven main documents written by their scripts.

It also builds samples that must fail: hooks that are missing, a terminal profile that drifted, a decision record with quotes, one with a rule that has no metadata or with old source lines, a missing `docs_folder`, a retired feature key, a missing `GOTCHA.md`, a hand edit that breaks `FEATURES.md`, a misnamed blocker document, a router without its `BLOCKERS.md` route, a hand edit that breaks `VULNERABILITIES.md`, a universal rule document with a project prefix, a retired `issue_records` key, an old schema, invalid JSON, wrong or missing roots, paths that resolve outside the context root, roots the manifest does not approve, a Claude or Codex root outside the workspace, broken router links, shared sections that differ, a missing harness section, an import that is missing, only in code, made twice or beside a copy of a shared section, a router both importing and repeating the shared sections, a main document that none of several separate routers links, a shared checkpoint, an unfilled template placeholder, harness settings that differ or overlap, missing or misdirected skill links, a skill link in `.codex/skills`, a skill link the workspace search does not exclude, a skill source that includes a skill it does not hold, a missing work root or one outside the context root, a missing session log copies folder, a workspace line ending that differs, a launcher with the wrong suffix or commands, a launcher that starts VS Code without `--preserve-env` or calls `code.cmd`, CRLF line endings, and PATH changes. Each sample made for one main document, router, settings file, skill link, terminal, work root, session log copies folder or decision record must fail with only its own code. The frontmatter sample uses generated Markdown routers and a JSON source file to show that the check applies only to Markdown.

The samples go under an approved evidence or temp folder, never into real project data, proprietary archives or other installations.

The self-test checks each expected failure code and a nonzero exit, and does not accept just any failure.

## What validation does not show

Record the interpreter version, the exact commands and the passed, failed, skipped, not-run and warning results, each counted separately, in the task's evidence. `--report <file>` on the validator, the setup script and `check_hooks.py` writes that record itself: a new file, UTF-8 with LF, holding the command line, the interpreter, the exit status and the full output. It refuses a file that already exists.

Passing validation does not show that the source builds, what Git holds, that the harness terminals or VS Code start, or anything about deployment, remote CI, publication or whether the project's content is right.
