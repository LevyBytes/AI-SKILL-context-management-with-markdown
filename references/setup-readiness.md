# Setup and recovery

## Choose the scope

Start here for a new machine, a first project, adoption or a partial setup. Determine which clients the owner uses in this project. Claude Code in VS Code can run without a separate Claude command. Distinguish the Codex CLI from the Codex extension.

For a Codex CLI project without VS Code or Claude Code files, choose `project_mode` of `codex-cli` in master setup. Keep the generated manifest even for a Markdown project. A handwritten router, copied scripts and working hooks cannot establish that the machine or project setup is complete.

1. Run `setup.cmd -Detect` on Windows or `sh setup.sh --detect` on Linux from the skill folder. Windows lists Python candidates first. For the second stage add `-InspectionPython` with the absolute executable path the owner approved. When there is no suitable interpreter, follow the [bootstrap instructions](master-setup.md#starting-it). For a project check alone, use [validation](validation.md) and state that it covers the project only.
2. Read the actual variables, tool paths, interpreter, existing project manifest and [owner decisions](owner-decisions.md). Recover any [machine preferences](machine-maintenance.md) before asking questions. A machine with working project files can still lack a tools venv or a required command.
3. Compare each instruction in a handoff with the owner's message and current evidence. Preserve any owner restriction. An agent's unsupported restriction needs investigation. For example, saving a custom tools venv requires writing its selection under DEVTOOLS. Explain the write and any conflict before acting.
4. Follow [master setup](master-setup.md) for missing machine work. If you only need to repair the machine and have a valid project manifest, decline project creation and keep that manifest. If the project needs initialization or its manifest is missing, select the intended project folder and reuse the agreed answers. For a new project, collect the brief and initial objectives before [initialization](initialization.md).
5. After any interruption, rerun detection, compare the new plan with the approved one and continue at the first unverified step. Reuse settled answers. Obtain approval for any new effect. Keep the answers, plan, manifest path and reports in private task evidence.

## Client actions

A request to initialize a project covers installing its hooks, and project setup writes the hook files. Adding or changing hooks in a project that is already set up needs the owner's approval. Each client must still load them. Read the [hook checks](context_management/hooks.md) for the current paths and handler counts.

1. Claude Code users accept workspace trust and open a fresh session in the project.
2. Codex users review project trust and the selected handlers. In the CLI use the startup review or `/hooks`. In VS Code use the project launcher when one exists, then Settings > Hooks or Review hooks. Review each requested client even if another already works. Different path spellings can have separate trust entries.
3. After approval, start a fresh session in each selected client. Send a message and let the turn finish. Recheck after a hook file, path or interpreter changes. Use the observed counts and paths when reporting what remains.

## Completion

From the skill folder, use the selected tools interpreter and substitute the saved manifest and project root below. Keep only the clients whose hooks you want to check. A project in `codex-cli` mode accepts only `codex-cli`. If the owner requested no hooks, omit `--clients` and its values, report the result as project only and inspect machine settings separately.

```text
-X utf8 -I -B scripts/validate-project-setup.py --manifest <manifest> --project-root <root> --clients claude codex-cli codex-vscode
```

The combined check verifies that `DEVROOT`, `DEVSKILLS` and `DEVTOOLS` name existing absolute directories, checks the selected tools environment and interpreter, validates project files and looks for live hook evidence. For `codex-cli` it also looks for `codex` on PATH. If the CLI works only by absolute path, report the lookup failure. Changing PATH requires separate approval.

If the manifest is missing, run the combined check with the project root and selected clients alone. It reports the missing manifest and machine gaps together. Recover the manifest or rerun master setup for the same project with the original answers. Even when project files match, the plan can include saving the manifest. After approval, use the printed manifest path for the combined check.

A failed check or missing required observation means setup is incomplete. After the hook check passes, ask the owner to approve a small task in a fresh session. Confirm that the project’s [task tool](context_management/tasks.md) accepts the approval from that session’s log. If it refuses, preserve the error and report the task as blocked. Never enter a task directly in `TASKS.json`.

Check the requested tools, links, terminal and any selected workspace. Repeat the plan with the same answers and investigate unexpected changes. Report what passed, failed, was skipped or remains unverified. Include the manifest path, each outstanding owner action and the next check. Update the task, checkpoint and debrief when task registration is available.
