# Git blocks

Open when agents must be kept from changing Git, or when a project's owner wants to let them.

## What setup does

Setup keeps agents from changing Git: they may read a repository, and the owner runs every command that stages, commits, pushes or changes a pull request. Two layers do it:

1. **The hook**, in Claude Code and Codex, refuses every Git and gh command that is not known to only read. [Refused tool calls](context_management/tool-call-refusals.md#git-and-gh-commands) lists what passes. It works once the project's hooks are installed and trusted.
2. **Deny entries** in `.claude/settings.json` refuse the usual changes, such as `git commit`, `git push` and `gh pr create`, even when no hook runs. They come from [the Claude settings template](../assets/claude-settings.template.json). Codex has no such second layer.

`git_blocks` in the manifest is `true` in both templates, and a manifest without the key counts as `true`. Setup's plan says whether the blocks are on, and names an agent that has no hook and so is not fully covered. The validator fails when an entry is missing from Claude's settings, or when a hook file does not match the manifest.

## A project that is already set up

[`set_git_blocks.py`](setup-tasks.md) adds the deny entries and says what its hooks still need.

Claude Code can refuse to let an agent edit its settings files, so an agent may be unable to add the entries itself. The owner then runs the script.

A project whose hooks are already installed gets the hook's block when `copy_tools.py` refreshes its scripts, with no change to its hook files and no new trust to give.

## Letting agents change Git

With the owner's approval:

1. Set `git_blocks` to `false` in the manifest.
2. Install the hooks with `check_hooks.py --install <harness> --allow-git-changes`, adding `--replace` when they are already installed.
3. Remove the deny entries from `.claude/settings.json` by hand, since setup never removes an entry.
4. Change the project's universal rule about Git with `universal.py`, since it still tells agents not to.
