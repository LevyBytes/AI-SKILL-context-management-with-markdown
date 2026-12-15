# Setup and recovery

## Choose the scope

Start here for a new machine, a first project, adoption or a partial setup. Determine which clients the owner uses in this project. Claude Code in VS Code can run without a separate Claude command. Distinguish the Codex CLI from the Codex extension.

For a Codex CLI project without VS Code or Claude Code files, choose `project_mode` of `codex-cli` in master setup. Keep the generated manifest even for a Markdown project. A handwritten router, copied scripts and working hooks cannot establish that the machine or project setup is complete.

1. Run `setup.cmd -Detect` on Windows or `sh setup.sh --detect` on Linux from the skill folder. Windows lists Python candidates first. For the second stage add `-InspectionPython` with the absolute executable path the owner approved. For a project check alone, use [validation](validation.md) and state that it covers the project only.
2. Read the actual variables, tool paths, interpreter, existing project manifest and [owner decisions](owner-decisions.md). Recover any [machine preferences](machine-maintenance.md) before asking questions. A machine with working project files can still lack a tools venv or a required command.
3. Compare each instruction in a handoff with the owner's message and current evidence. Preserve any owner restriction. An agent's unsupported restriction needs investigation. For example, saving a custom tools venv requires writing its selection under DEVTOOLS. Explain the write and any conflict before acting.
4. Follow [master setup](master-setup.md) for missing machine work. For an existing project, decline creating another project and keep its manifest. For a new one, collect the brief and initial objectives before applying [initialization](initialization.md).
5. After any interruption, rerun detection, compare the new plan with the approved one and continue at the first unverified step. Reuse settled answers. Obtain approval for any new effect. Keep the answers, plan, manifest path and reports in private task evidence.

## Client actions

Install only the requested hooks with approval. The installer writes files. Each client must still load them. Read the [hook checks](context_management/hooks.md) for the current paths and handler counts.

1. Claude Code users accept workspace trust and open a fresh session in the project.
2. Codex users trust the project. In the CLI open `/hooks` and review each handler. In VS Code open the project with its launcher, then use Settings > Hooks or Review hooks. Review each requested client even if another already works. Different path spellings can have separate trust entries.
3. After approval, start a fresh session in each selected client. Send a message and let the turn finish. Recheck after a hook file, path or interpreter changes. Use the observed counts and paths when reporting what remains.

## Completion

From the skill folder run the following script arguments with the selected tools interpreter. Include only the clients in scope.

```text
-X utf8 -I -B scripts/validate-project-setup.py --manifest <manifest> --project-root <root> --clients claude codex-cli codex-vscode
```

The combined check compares machine roots and the selected tools venv, validates project files and checks live hook evidence. It requires the Codex command when the CLI is selected. A missing selected client, failed check or required observation still pending means incomplete. An unrelated client can appear in the project report without being required.

If the manifest is missing, run the combined check with the project root and selected clients alone. It reports the missing manifest and machine gaps together and exits with incomplete status. Recover the manifest or rerun master setup for the same project with the original answers. If the project files already match, the plan can still include saving the manifest. Review and approve that step, then use the printed manifest path for the combined check. After the hook check passes, verify that a fresh session can record a real approved task from its own log. Report any refusal separately.

Before calling the requested setup complete, also verify the requested tools, links, workspace and terminal, a repeat plan with no unintended changes, and the recorded decisions. These are separate evidence. Show passed, failed, skipped and unobserved items separately. For an outstanding owner action give the client, exact action and next check. Update the task, checkpoint and debrief with the evidence.
