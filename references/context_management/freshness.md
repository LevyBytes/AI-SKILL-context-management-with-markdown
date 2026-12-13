# Freshness

## Purpose

An instruction file goes stale when the code moves on and the file does not: a script is renamed, a folder is removed, a function is deleted, and the file still tells agents to use it. Nobody remembers to check, so the check runs on its own at every session start.

The check follows two studies:

- Christoph Treude and Sebastian Baltes. 2026. Context Rot in AI-Assisted Software Development: Repurposing Documentation Consistency for AI Configuration Artifacts. *arXiv preprint* arXiv:2606.09090. [https://arxiv.org/abs/2606.09090](https://arxiv.org/abs/2606.09090). The authors ran a documentation consistency checker, unchanged, on 612 CLAUDE.md, AGENTS.md, copilot-instructions.md and .cursorrules files from 356 repositories. 23% of the repositories named a code element that had existed when the file was first committed and no longer did. Of the sampled findings, 64% were genuine and 24% false alarms. They recommend a deterministic check of the names these files hold. This is the check's scope: file paths, functions and commands in the instruction files.
- Xiaonan Xu and Wenjing Wu. 2026. Stale Instruction Files Override the Code in Coding Agents: A One-Sentence Fix. *arXiv preprint* arXiv:2610.30571. [https://arxiv.org/abs/2610.30571](https://arxiv.org/abs/2610.30571). In 320 feature tasks in Claude Code and Codex CLI, agents followed a stale project instruction over the code in 90.1% of conflicting choices. This is why a stale name is worth finding before an agent acts on it.

## What the script checks

[`freshness.py`](../../scripts/context_management/freshness.py) reads the instruction files at the project root: `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `GEMINI.md`, `.github/copilot-instructions.md`, `.cursorrules`, `.windsurfrules` and `.clinerules`. It needs Python 3.12 or newer and only the standard library. It reads only, starts no process, uses no network and runs no Git.

- **Paths**: Markdown link targets and inline code with a slash or backslash. A path that starts with an environment variable, `~` or a drive must exist as written. A path whose first folder is at the root, or beside the file, must exist there. Any other relative path is looked for from the root, the file's folder, each folder the root's VS Code workspace files list (in the root, `.vscode/` or `_workspace/`), and each folder directly inside those, where a split-root project keeps its repositories.
- **Commands**: inline code with a space in it, and the lines of shell code blocks. Each path in a command is checked as above.
- **Expanded repository agent files**: a file [`agents_files.py`](agents-files.md) expanded into a router is reported when its source changed or is gone since it was copied, from the SHA-256 its begin marker holds. The names inside an expanded copy belong to its repository and are not checked.
- **Functions**: inline code shaped like `name()` or `Module.name()`. The name must appear as a word in a source file under the root or a workspace folder, outside `.git`, dependency, cache, `secrets` and `work` folders and those the folder's `.gitignore` names, or the `.gitignore` of a repository inside it names for that repository. The search follows no link or junction, whether to a folder or a file, and gives up after 100,000 files listed, so a large workspace cannot stall a session start; a name not found by then counts as not checked.

What it skips, to keep false alarms low: URLs, options, placeholders such as `<name>` or `*.py`, a lone folder name such as `plan/`, and a relative path such as `owner/repo` when no base folder holds even its first folder and it does not end in a file name with an extension, since where it belongs cannot be told. A path with an unset variable is counted as not checked. A virtual environment's interpreter counts in either layout, `Scripts/python.exe` or `bin/python`.

What it can get wrong: a path that another workspace folder happens to hold counts as present, and a file in a repository that is not checked out, or a path shortened from its full form, is reported as stale. Writing the full path from the project or repository root avoids the second.

## Running it

```sh
python context/scripts/freshness.py --project-root .
python context/scripts/freshness.py --self-test --work <empty folder>
```

It prints one `STALE` line per name and per out-of-date expanded copy, with the file and line, then a `SUMMARY` line with the files read, the names checked, not checked and stale, and the expanded copies out of date. It exits with 0 when nothing is stale, 1 when a name or an expanded copy is stale and 2 when it refuses the input.

At session start, [the hooks](hooks.md) run the same check and add one line to the first state block when a name is stale or an expanded copy is out of date, giving the count, the first name, the expanded entries to refresh and the command that lists them; they add nothing when everything is current.

## Fixing a stale name

Read the line the check names and the code it refers to. Correct the name when the thing moved, or remove the statement when it no longer holds. A wrong instruction does more harm than a missing one, so leave nothing in place that cannot be confirmed. A router is edited by hand or by its generator, as the manifest says.
