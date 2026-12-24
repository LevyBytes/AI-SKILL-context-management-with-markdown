#!/usr/bin/env python3
"""Tests for scripts/validate-project-setup.py."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("validate-project-setup.py")


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


# A portable VS Code under a tools folder variable, as launcher.code_exe names one.
FIXTURE_CODE_EXE = "%FIXTURE_TOOLS%\\VSCode\\Code.exe"


def build_fixture(container: Path, mutation: str | None) -> tuple[Path, Path]:
    project = container / "project"
    # The project's skill links: the manifest declares them, setup makes them and the workspace excludes each from search.
    fixture_links = {
        "skill-sources": [".agents/skills/fixture-skill"],
        "skill-link-wrong-folder": [".codex/skills/fixture-skill"],
    }.get(str(mutation), [".claude/skills/fixture-skill"])
    source = project if mutation == "single-root" else container / "source"
    auxiliary = container / "auxiliary"
    rogue = container / "rogue"
    claude_temp = project / ".agent-temp" / "claude"
    codex_temp = project / ".agent-temp" / "codex"
    fixture_folders = [
        project / ".claude",
        project / ".codex",
        project / "context",
        project / "_workspace",
        project / "keep",
        claude_temp,
        codex_temp,
    ]
    if mutation != "work-root-missing":
        fixture_folders.append(project / "work")
        if mutation != "session-log-copies-missing":
            fixture_folders.append(project / "work" / "codex_sessions")
    if source != project and mutation != "missing-source-root":
        fixture_folders.append(source)
    if mutation != "missing-auxiliary-root":
        fixture_folders.append(auxiliary)
    for folder in fixture_folders:
        folder.mkdir(parents=True, exist_ok=True)
    # A stand-in for the project's venv: its pyvenv.cfg and interpreter file are all the validator reads.
    fixture_venv = container / "venv"
    fixture_python = Path(S.venv_interpreter(str(fixture_venv)))
    if mutation != "venv-missing":
        fixture_python.parent.mkdir(parents=True, exist_ok=True)
        fixture_python.write_bytes(b"")
        if mutation != "terminal-profile-no-activate":
            (fixture_python.parent / "Activate.ps1").write_bytes(b"")
        (fixture_venv / "pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8", newline="\n")

    folder_entries = [{"name": "Fixture", "path": ".."}]
    if source != project:
        folder_entries.append({"name": "source", "path": "../../source"})
    folder_entries.append({"name": "auxiliary", "path": "../../auxiliary"})
    if mutation == "wrong-root-order":
        folder_entries[0], folder_entries[1] = folder_entries[1], folder_entries[0]
    if mutation == "unauthorized-root":
        rogue.mkdir(parents=True, exist_ok=True)
        folder_entries.append({"name": "rogue", "path": "../../rogue"})
    if mutation == "duplicate-workspace-name":
        folder_entries[-1]["name"] = "fixture"
    workspace = {
        "folders": folder_entries,
        "settings": {
            "window.title": "fixture${separator}${appName}",
            "terminal.integrated.cwd": "${workspaceFolder:Fixture}",
            "files.eol": "\n",
            "python.defaultInterpreterPath": sys.executable if mutation == "venv-interpreter-mismatch" else str(fixture_python),
            "python.terminal.activateEnvironment": False,
            "search.exclude": {"**/scratch": True, **({} if mutation == "skill-link-unexcluded" else {link: True for link in fixture_links})},
        },
    }
    if mutation == "workspace-crlf-eol":
        workspace["settings"]["files.eol"] = "\r\n"
    if mutation == "workspace-path-append":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "powershell.exe", "args": ["-Command", "$env:Path += ';C:\\bad'"]}
        }
    if mutation == "workspace-terminal-path-key":
        workspace["settings"]["terminal.integrated.env.windows"] = {"PATH": "C:\\bad"}
    if mutation == "workspace-profile-path-key":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "powershell.exe", "env": {"PATH": "C:\\bad"}}
        }
    if mutation == "workspace-automation-path-key":
        workspace["settings"]["terminal.integrated.automationProfile.windows"] = {
            "path": "powershell.exe",
            "env": {"PATH": "C:\\bad"},
        }
    if mutation == "workspace-cmd-path-command":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "cmd.exe", "args": ["/k", "path C:\\bad"]}
        }
    if mutation == "workspace-braced-env-path":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "powershell.exe", "args": ["-Command", "${env:Path} = 'C:\\bad'"]}
        }
    if mutation == "workspace-set-item-env-path":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {"path": "powershell.exe", "args": ["-Command", "Set-Item Env:Path 'C:\\bad'"]}
        }
    if mutation == "typed-persistent-path":
        workspace["settings"]["terminal.integrated.profiles.windows"] = {
            "Bad": {
                "path": "powershell.exe",
                "args": [
                    "-Command",
                    "[Environment]::SetEnvironmentVariable('Path','C:\\bad',[EnvironmentVariableTarget]::User)",
                ],
            }
        }
    fixture_terminal = None
    if mutation in {"terminal-profile", "terminal-profile-drift", "terminal-profile-no-activate"}:
        fixture_terminal = {
            "profile_name": "Fixture Developer PowerShell",
            "developer_shell": True,
            "environment": {"FIXTURE_PROJECT_ROOT": "${workspaceFolder:Fixture}"},
        }
        workspace["settings"].update(json.loads(json.dumps(
            S.render_terminal(fixture_terminal, "${workspaceFolder:Fixture}", str(fixture_venv)))))
        if mutation == "terminal-profile-drift":
            workspace["settings"][S.WINDOWS_PROFILES]["Fixture Developer PowerShell"]["args"][-1] += "; Write-Host drift"
    workspace_relative = "_workspace/project.code-workspace"
    workspace_path = project / "_workspace" / "project.code-workspace"
    if mutation == "invalid-json":
        workspace_path.write_text('{"folders": [}\n', encoding="utf-8", newline="\n")
    else:
        write_json(workspace_path, workspace)

    claude_env = {"CLAUDE_CODE_TMPDIR": str(claude_temp)}
    if mutation == "provider-path-key":
        claude_env["PATH"] = "C:\\bad"
    provider_roots = list(dict.fromkeys((project, source, auxiliary)))
    configured_provider_roots = (
        [*provider_roots, provider_roots[0]] if mutation == "duplicate-provider-root" else provider_roots
    )
    claude_roots = list(configured_provider_roots)
    codex_roots = list(configured_provider_roots)
    outside_root = container / "outside-workspace"
    if mutation == "claude-root-not-workspace":
        outside_root.mkdir(parents=True, exist_ok=True)
        claude_roots.append(outside_root)
    if mutation == "valid-claude-subfolder-root":
        claude_roots.append(project / "keep")
    if mutation == "codex-root-not-workspace":
        outside_root.mkdir(parents=True, exist_ok=True)
        codex_roots.append(outside_root)
    if mutation == "valid-codex-subfolder-root":
        codex_roots.append(project / "keep")
    write_json(
        project / ".claude" / "settings.json",
        {
            "idleCompaction": mutation == "claude-setting-mismatch",
            "env": claude_env,
            "permissions": {
                "additionalDirectories": [str(path) for path in claude_roots],
                "blockWritesOutsideWorkingDirectories": True,
                "deny": {"single-root": [], "git-blocks-missing": [], "git-block-one-missing": S.git_denials()[1:]}.get(
                    str(mutation), ["Read(/secret/**)", *S.git_denials()]),
            },
        },
    )
    quoted_roots = ", ".join(json.dumps(str(item)) for item in codex_roots)
    exclude_tmpdir = "false" if mutation == "codex-tmpdir-inheritance" else "true"
    exclude_slash = "" if mutation == "codex-slash-tmp" else "exclude_slash_tmp = true\n"
    codex_text = (
        ("" if mutation == "codex-setting-missing" else 'personality = "pragmatic"\n\n')
        + "[sandbox_workspace_write]\n"
        f"exclude_tmpdir_env_var = {exclude_tmpdir}\n{exclude_slash}"
        "network_access = true\n"
        f"writable_roots = [{quoted_roots}]\n\n"
        "[shell_environment_policy.set]\n"
        f"TEMP = {json.dumps(str(codex_temp))}\n"
        f"TMP = {json.dumps(str(codex_temp))}\n"
        f"TMPDIR = {json.dumps(str(codex_temp))}\n"
    )
    (project / ".codex" / "config.toml").write_text(codex_text, encoding="utf-8", newline="\n")

    launcher_enabled = mutation != "launcher-disabled"
    launcher_filename = "open_fixture_vscode.txt" if mutation == "launcher-wrong-extension" else "open_fixture_vscode.cmd"
    if launcher_enabled:
        # The template's lines; each launcher mutation breaks one thing the validator must catch.
        finders = list(S.LAUNCHER_FINDERS)
        if mutation == "inert-launcher-behavior":
            finders[0] = "rem where code.cmd"
        if mutation == "launcher-resolver-injection":
            finders[0] += " & echo injected"
        start = 'start "" "%VSCODE_EXE%" --preserve-env "%WS%"'
        if mutation == "inert-launcher-behavior":
            start = 'start "" "C:\\Windows\\notepad.exe"'
        elif mutation == "launcher-without-preserve-env":
            # Without the flag, a running VS Code drops the launcher's variables for the window it opens.
            start = 'start "" "%VSCODE_EXE%" "%WS%"'
        opening = [
            "@echo off",
            "setlocal EnableExtensions DisableDelayedExpansion",
            'set "WS=%~dp0_workspace\\project.code-workspace"',
            'cd /d "%~dp0"',
            'set "CLAUDE_CODE_TMPDIR=%~dp0.agent-temp\\claude"',
            'if not exist "%CLAUDE_CODE_TMPDIR%\\" mkdir "%CLAUDE_CODE_TMPDIR%"',
        ]
        launcher_lines = [
            *opening,
            f'set "VSCODE_EXE={FIXTURE_CODE_EXE if mutation == "launcher-code-exe" else ""}"',
            'if not exist "%VSCODE_EXE%" set "VSCODE_EXE="',
            *finders,
            "if not defined VSCODE_EXE (",
            "  echo Code.exe was not found, so VS Code was not started.",
            "  pause",
            "  exit /b 1",
            ")",
        ]
        if mutation == "launcher-path-mutation":
            launcher_lines.append('set "PATH=C:\\unapproved"')
        if mutation == "launcher-cmd-path-mutation":
            launcher_lines.append("path C:\\unapproved")
        launcher_lines.append(start)
        if mutation == "launcher-double-start":
            launcher_lines.append('start "" "%WS%"')
        launcher_lines.append("endlocal")
        if mutation == "launcher-call-code-cmd":
            # Calling code.cmd from the launcher keeps the launcher's console window open.
            launcher_lines[-2] = 'call code.cmd "%WS%"'
        if mutation == "launcher-silent-fallback":
            # The earlier template: with no Code.exe on PATH it opened the workspace file, whose window lacks the
            # launcher's environment, without saying so.
            launcher_lines = [
                *opening,
                'set "VSCODE_EXE="',
                "for /f \"delims=\" %%I in ('where code.cmd 2^>nul') do if exist \"%%~dpI..\\Code.exe\" set \"VSCODE_EXE=%%~dpI..\\Code.exe\"",
                "if defined VSCODE_EXE (",
                'start "" "%VSCODE_EXE%" --preserve-env "%WS%"',
                ") else (",
                'start "" "%WS%"',
                ")",
                "endlocal",
            ]
        newline = "\r\n" if mutation == "launcher-crlf" else "\n"
        (project / launcher_filename).write_bytes((newline.join(launcher_lines) + newline).encode("utf-8"))

    tree_documents = [f"context/{S.main_name(lint)}" for lint in S.TREE_LINTS.values()]
    if mutation == "trees-missing-gotcha":
        tree_documents.remove("context/GOTCHA.md")
    routed_trees = [item for item in tree_documents if not (mutation == "trees-unrouted" and item == "context/BLOCKERS.md")]
    context_documents = (
        "PROJECT_BRIEF.md",
        *routed_trees,
        "context/OWNER_DECISIONS.md",
    )
    checkpoints = {"AGENTS.md": "context/CHECKPOINT_CODEX.md", "CLAUDE.md": "context/CHECKPOINT_CLAUDE.md"}
    if mutation == "shared-checkpoint":
        checkpoints["CLAUDE.md"] = checkpoints["AGENTS.md"]
    for relative in (*context_documents, *checkpoints.values()):
        if relative in tree_documents:
            continue
        path = project / Path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {Path(relative).stem}\n", encoding="utf-8", newline="\n")
    brief_body = "Inline code such as `__NOT_A_PLACEHOLDER__` is not template text.\n"
    if mutation == "unfilled-placeholder":
        brief_body += "\n__PURPOSE_AND_NON_GOALS__\n"
    (project / "PROJECT_BRIEF.md").write_text(f"# PROJECT_BRIEF\n\n{brief_body}", encoding="utf-8", newline="\n")
    for lint in S.TREE_LINTS.values():
        if f"context/{S.main_name(lint)}" in tree_documents:
            reply = lint.tool.run(S.create_call(lint), project, project / "context")
            if not reply["ok"]:
                raise RuntimeError(f"{lint.TOOL_FILE} could not create the fixture's main document: {reply}")
    if mutation == "trees-features-hand-edit":
        path = project / "context" / "FEATURES.md"
        text = path.read_text(encoding="utf-8")
        if text.count('description: "Open when') != 1:
            raise RuntimeError("the fixture's FEATURES.md description changed form")
        path.write_text(text.replace('description: "Open when', 'description: "Read when'), encoding="utf-8", newline="\n")
    if mutation == "trees-blockers-bad-name":
        (project / "context" / "Blockers_list.md").write_text('---\nDocument Type: "blockers"\n---\n\n# Blockers list\n',
                                                              encoding="utf-8", newline="\n")
    if mutation == "trees-vulnerabilities-hand-edit":
        path = project / "context" / "VULNERABILITIES.md"
        text = path.read_text(encoding="utf-8")
        if text.count('Document Type: "vulnerabilities"\n') != 1:
            raise RuntimeError("the fixture's VULNERABILITIES.md Document Type changed form")
        path.write_text(text.replace('Document Type: "vulnerabilities"\n', 'Document Type: "vulnerabilities"\nproject: "example"\n'),
                        encoding="utf-8", newline="\n")
    if mutation == "trees-universal-prefixed":
        (project / "context" / "Example_UNIVERSAL.md").write_text(
            '---\nDocument Type: "universal"\n---\n\n# Example universal rules\n', encoding="utf-8", newline="\n")
    router_source = "context/ROUTER_SOURCE.md"
    if mutation == "frontmatter-generated-router":
        router_source = "context/ROUTER_SOURCE.json"
        write_json(project / router_source, {"title": "Router source"})
    else:
        (project / router_source).write_text("# Router source\n", encoding="utf-8", newline="\n")
    router_text = "\n".join(f"- [{Path(item).stem}]({item})" for item in context_documents) + "\n"
    if mutation == "router-comment-only":
        router_text = f"<!-- [{Path(context_documents[0]).stem}]({context_documents[0]}) -->\n" + "\n".join(
            f"- [{Path(item).stem}]({item})" for item in context_documents[1:]
        ) + "\n"
    if mutation == "router-fenced-only":
        router_text = f"```markdown\n[{Path(context_documents[0]).stem}]({context_documents[0]})\n```\n" + "\n".join(
            f"- [{Path(item).stem}]({item})" for item in context_documents[1:]
        ) + "\n"
    if mutation == "router-inline-code-only":
        router_text = f"`[{Path(context_documents[0]).stem}]({context_documents[0]})`\n" + "\n".join(
            f"- [{Path(item).stem}]({item})" for item in context_documents[1:]
        ) + "\n"
    if mutation == "router-malformed-link":
        router_text = f"[{Path(context_documents[0]).stem}]({context_documents[0]}\n" + "\n".join(
            f"- [{Path(item).stem}]({item})" for item in context_documents[1:]
        ) + "\n"
    if mutation == "router-nested-fence-length":
        router_text = (
            f"````markdown\n```markdown\n[{Path(context_documents[0]).stem}]({context_documents[0]})\n```\n````\n"
            + "\n".join(f"- [{Path(item).stem}]({item})" for item in context_documents[1:])
            + "\n"
        )
    for router_name, harness in (("AGENTS.md", "Codex"), ("CLAUDE.md", "Claude Code")):
        shared_body = router_text
        if mutation == "router-shared-drift" and router_name == "CLAUDE.md":
            shared_body += "- An extra rule only one harness has.\n"
        objectives = "" if mutation == "router-missing-harness-section" else (
            f"## Current Objectives\n\n- {harness} owns this objective.\n\n"
        )
        checkpoint = checkpoints[router_name]
        (project / router_name).write_text(
            f"# Fixture {harness} instructions\n\n## Shared Routes\n\n{shared_body}\n{objectives}"
            f"## Resume State\n\n- [{harness} checkpoint]({checkpoint}): {harness} resume state.\n",
            encoding="utf-8",
            newline="\n",
        )
    skill_target = container / "skills" / "fixture-skill"
    skill_target.mkdir(parents=True, exist_ok=True)
    (skill_target / "SKILL.md").write_text("---\nname: fixture-skill\n---\n", encoding="utf-8", newline="\n")
    other_target = container / "skills" / "other-skill"
    other_target.mkdir(parents=True, exist_ok=True)
    (other_target / "SKILL.md").write_text("---\nname: other-skill\n---\n", encoding="utf-8", newline="\n")
    if mutation != "skill-link-missing":
        linked = other_target if mutation == "skill-link-wrong-target" else skill_target
        for link in fixture_links:
            S.create_directory_link(project / Path(link), linked)
    skill_sources = {
        # every skill in the folder but other-skill, for Codex only
        "skill-sources": [{"root": str(container / "skills"), "harnesses": ["codex"], "exclude": ["other-skill"]}],
        "skill-source-unknown-include": [{"root": str(container / "skills"), "include": ["missing-skill"]}],
    }.get(str(mutation), [])

    workspace_roots = [str(project)]
    workspace_names = ["Fixture"]
    if source != project:
        workspace_roots.append(str(source))
        workspace_names.append("source")
    workspace_roots.append(str(auxiliary))
    workspace_names.append("auxiliary")
    fixture_denials = [] if mutation in {"single-root", "git-blocks-missing", "git-block-one-missing"} else ["Read(/secret/**)"]
    required_context_documents = list(context_documents)
    router_targets = {
        router_name: [*required_context_documents, checkpoint] for router_name, checkpoint in checkpoints.items()
    }
    required_context_documents.extend(dict.fromkeys(checkpoints.values()))
    manifest = {
        "schema_version": 3 if mutation == "legacy-schema-3" else 4,
        **({"git_blocks": False} if mutation == "single-root" else {}),   # a manifest that says nothing has them on
        "project": {
            "identity": "fixture",
            "name_prefix": {"invalid-name-prefix": None, "name-prefix-not-on-folder": "Kaizen_"}.get(mutation, ""),
            "context_root": str(project),
            "source_root": str(source),
            "auxiliary_roots": [str(source)] if mutation == "duplicate-auxiliary-root" else [str(auxiliary)],
        },
        "paths": {
            "workspace": workspace_relative,
            "claude_settings": ".claude/settings.json",
            "codex_config": ".codex/config.toml",
            "launcher": None if mutation in {"launcher-disabled", "enabled-launcher-missing-path"} else launcher_filename,
        },
        "workspace": {
            "folder_order": workspace_roots,
            "folder_names": workspace_names,
            "window_title": "fixture${separator}${appName}",
            "terminal_cwd": "${workspaceFolder:Fixture}",
            "terminal_cwd_resolved": str(project),
            "file_eol": "\n",
            **({"python_interpreter": sys.executable} if mutation == "legacy-python-interpreter" else {
                "python_venv": None if mutation == "launcher-disabled" else S.VENV_ASK if mutation == "venv-undecided"
                else {"path": "${workspaceFolder:Fixture}/../venv" if mutation == "venv-tokenized"
                      else ".venv" if mutation == "venv-relative"
                      else ("\\venvs\\project" if os.name == "nt" else ".venv") if mutation == "venv-drive-relative"
                      else str(fixture_venv),
                      "create": False}}),
            "automatic_python_activation": None if mutation == "launcher-disabled" else False,
            "required_search_exclusions": ["**/scratch"],
        },
        "providers": {
            "claude": {
                "access_roots": [str(path) for path in dict.fromkeys(claude_roots)],
                "temp_dir": str(claude_temp),
                "block_writes_outside": True,
                "required_denials": fixture_denials,
                "settings": {"idleCompaction": False},
            },
            "codex": {
                "access_roots": [str(path) for path in dict.fromkeys(codex_roots)],
                "temp_dir": str(codex_temp),
                "exclude_tmpdir_env_var": True,
                "exclude_slash_tmp": True,
                "network_access": True,
                "settings": {"personality": "pragmatic"},
            },
        },
        "skill_links": [] if skill_sources else [{"link": fixture_links[0], "target": str(skill_target)}],
        "skill_sources": skill_sources,
        "required_folders": [".claude", ".codex", "context", "_workspace", ".agent-temp/claude", ".agent-temp/codex"],
        "context": {
            "router_ownership": "hand-maintained" if mutation == "hand-maintained-router" else "generated",
            "router_source": None if mutation == "hand-maintained-router" else router_source,
            "work_root": "../outside-work" if mutation == "work-root-outside" else "work",
            "session_log_copies": None if mutation == "work-root-missing" else "work/codex_sessions",
            "docs_folder": "context",
            "required_documents": required_context_documents,
            "router_targets": router_targets,
            "router_parity": {
                "routers": ["AGENTS.md", "CLAUDE.md"],
                "harness_sections": ["Current Objectives", "Resume State"],
            },
            "checkpoints": checkpoints,
        },
        "launcher": {
            "enabled": False if mutation == "launcher-disabled" else True,
            "workspace_relative": "_workspace\\project.code-workspace",
            "temp_relative": ".agent-temp\\claude",
            "require_bomless": True,
            "line_endings": "lf",
            "resolve_code_from_code_cmd": True,
            "code_exe": {
                "launcher-code-exe": FIXTURE_CODE_EXE,
                "launcher-code-exe-mismatch": FIXTURE_CODE_EXE,
                "launcher-code-exe-invalid": "C:\\Tools\\notepad.exe",
            }.get(mutation),
            "launch_during_validation": False,
        },
        "path_policy": {
            "allow_persistent_mutation": False,
            "approved_existing_process_mutations": [],
        },
        "preservation": {
            "setup_is_idempotent": True,
            "preserve_unlisted_content": True,
            "must_exist": ["keep"],
        },
    }
    if mutation == "enabled-launcher-missing-path":
        manifest["launcher"]["enabled"] = True
    if mutation == "launcher-workspace-mismatch":
        manifest["launcher"]["workspace_relative"] = "_workspace\\different.code-workspace"
    if mutation == "launcher-temp-traversal":
        manifest["launcher"]["temp_relative"] = "..\\outside-temp"
    if mutation == "router-missing-target":
        manifest["context"]["router_targets"]["AGENTS.md"].append("context/MISSING.md")
    if mutation in ROUTER_IMPORTS:
        before_import, after_import = ROUTER_IMPORTS[mutation]
        checkpoint = "context/CHECKPOINT_GEMINI.md"
        (project / checkpoint).write_text("# CHECKPOINT_GEMINI\n", encoding="utf-8", newline="\n")
        (project / "GEMINI.md").write_text(
            f"# Fixture Gemini instructions\n\n{before_import}\n\n{after_import}## Current Objectives\n\n- Gemini owns this "
            f"objective.\n\n## Resume State\n\n- [Gemini checkpoint]({checkpoint}): Gemini resume state.\n",
            encoding="utf-8", newline="\n")
        manifest["context"]["required_documents"].append(checkpoint)
        manifest["context"]["router_targets"]["GEMINI.md"] = [checkpoint]
        manifest["context"]["checkpoints"]["GEMINI.md"] = checkpoint
        manifest["context"]["router_imports"] = {"GEMINI.md": "AGENTS.md"}
        if mutation == "router-import-none-own":
            manifest["context"]["router_parity"]["harness_sections"] = []
        if mutation == "router-import-in-parity":
            manifest["context"]["router_parity"]["routers"].append("GEMINI.md")
        if mutation == "router-import-parity-text":
            manifest["context"]["router_parity"] = "AGENTS.md"
    if mutation in {"routers-differ", "routers-differ-unrouted"}:
        # Each agent has its own context: Claude Code's router leaves out a document that Codex's still routes.
        manifest["context"]["router_parity"] = None
        for router_name in ["CLAUDE.md"] + (["AGENTS.md"] if mutation == "routers-differ-unrouted" else []):
            manifest["context"]["router_targets"][router_name].remove("context/GOTCHA.md")
            router = project / router_name
            text = router.read_text(encoding="utf-8")
            if text.count("- [GOTCHA](context/GOTCHA.md)\n") != 1:
                raise RuntimeError(f"the fixture's {router_name} route to GOTCHA.md changed form")
            router.write_text(text.replace("- [GOTCHA](context/GOTCHA.md)\n", ""), encoding="utf-8", newline="\n")
    if mutation == "trees-missing-docs-folder":
        del manifest["context"]["docs_folder"]
    if mutation == "trees-retired-keys":
        manifest["context"]["features_index"] = "FEATURES.md"
    if mutation == "trees-retired-issue-records":
        manifest["context"]["issue_records"] = {"context/VULNERABILITIES.md": []}
    if mutation == "missing-provider-matrix":
        del manifest["providers"]["claude"]
    if mutation == "managed-setting-override":
        manifest["providers"]["claude"]["settings"]["permissions.deny"] = []
    if fixture_terminal is not None:
        manifest["workspace"]["terminal"] = fixture_terminal
    if mutation in DECISION_RECORDS:
        manifest["context"]["documents"] = {"decisions": "context/OWNER_DECISIONS.md"}
        (project / "context" / "OWNER_DECISIONS.md").write_text(DECISION_RECORDS[mutation], encoding="utf-8", newline="\n")
    if mutation == "frontmatter-generated-router":
        manifest["context"]["document_frontmatter"] = True
        document_types = {
            **dict.fromkeys((item for item in required_context_documents if item not in tree_documents), "context-document"),
            **dict.fromkeys(router_targets, "router"),
            **dict.fromkeys(checkpoints.values(), "checkpoint"),
        }
        stamp = S.FRONTMATTER.now()
        for relative, kind in document_types.items():
            path = project / relative
            text = S.FRONTMATTER.render(path.read_text(encoding="utf-8"), stamp, kind, f"Context for {path.stem}.")
            path.write_text(text, encoding="utf-8", newline="\n")
    if mutation in {"tool-map", "tool-map-stale"}:
        manifest["context"]["tools_root"] = "tools"
        manifest["context"].setdefault("documents", {})["tools"] = "context/TOOLS.yaml"
        (project / "tools").mkdir(parents=True, exist_ok=True)
        (project / "tools" / "fixture_tool.py").write_text(FIXTURE_TOOL, encoding="utf-8", newline="\n")
        text, _ = S.TOOL_MAP_MODULE.build(S.TOOL_MAP_MODULE.folder_items(project, project / "tools"), False)
        if mutation == "tool-map-stale":
            text = text.replace("[--apply]", "--apply")
        (project / "context" / "TOOLS.yaml").write_text(text, encoding="utf-8", newline="\n")
    manifest_path = container / "manifest.json"
    write_json(manifest_path, manifest)
    return manifest_path, project


# The fixture's GEMINI.md: the text around its import line, and what comes before its own sections.
ROUTER_IMPORTS = {
    "router-import": ("@./AGENTS.md", "## Gemini Notes\n\n- A section only this router has. `@./AGENTS.md` in code imports nothing.\n\n"),
    "router-import-missing": ("Read AGENTS.md first.", ""),
    "router-import-code-only": ("`@./AGENTS.md`", ""),
    "router-import-comment-too": ("<!-- This file has @./AGENTS.md in it. -->\n\n@./AGENTS.md", ""),
    "router-import-repeats-shared": ("@./AGENTS.md", "## Shared Routes\n\n- A copy of a section AGENTS.md already brings.\n\n"),
    "router-import-none-own": ("@./AGENTS.md", ""),
    "router-import-in-parity": ("@./AGENTS.md", ""),
    "router-import-parity-text": ("@./AGENTS.md", ""),
}
FIXTURE_TOOL = (
    '"""Fixture project tool."""\nimport argparse\n\n'
    'TOOL_MAP = {"tags": ["implementation"], "lint": "none", "usage": "references/fixture.md", "skill": "fixture-skill", "project": True}\n\n\n'
    "def main(argv=None):\n    parser = argparse.ArgumentParser()\n    parser.add_argument(\"--apply\", action=\"store_true\")\n"
    "    parser.parse_args(argv)\n\n\nif __name__ == \"__main__\":\n    main()\n"
)
DECISION_RECORD_HEAD = (
    "# Owner decisions\n\nThis record holds the owner's rules.\n\n## Build files\n\n- Makefiles indent with tabs.\n"
    "  ```yaml\n  id: 4dc67b6eea2a\n  type: duty\n  tags: [implementation]\n  edited: 2026-11-24\n"
    "  origin: {log: D:/logs/11111111-aaaa.jsonl, line: 3, words: \"Use tabs in Makefiles\"}\n  lint: none\n  ```\n"
    "- Shell scripts start with a shebang line.\n"
    "  ```yaml\n  id: 9b1e5c0d7a23\n  strength: SHOULD\n  type: duty\n  tags: [implementation, runtime]\n  edited: 2026-10-02\n"
    "  origin: {log: not on disk, words: \"shebang first\"}\n  lint: none\n  ```\n"
)
DECISION_RECORDS = {
    "decision-record": DECISION_RECORD_HEAD,
    "decision-record-quoted": DECISION_RECORD_HEAD + "\n> Use tabs in Makefiles please, i keep fixing this\n",
    "decision-record-unsourced": DECISION_RECORD_HEAD + "- Every script has a self-test.\n",
    "decision-record-old-sources": DECISION_RECORD_HEAD + "- Every script has a self-test.\n  - 2026-11-24: [11111111-aaaa.jsonl, line 5](file:///D:/logs/11111111-aaaa.jsonl#L5), `self-test please`\n",
}


def physical_containment_fixture(root: Path) -> bool:
    lexical_candidate = os.path.abspath(root / "linked-config" / "project.code-workspace")
    outside_candidate = os.path.abspath(root.parent / "outside-config" / "project.code-workspace")
    original_realpath = os.path.realpath

    def simulated_realpath(value: str | bytes | os.PathLike[str] | os.PathLike[bytes]) -> str:
        absolute = os.path.abspath(os.fspath(value))
        if os.path.normcase(absolute) == os.path.normcase(lexical_candidate):
            return outside_candidate
        return original_realpath(absolute)

    with mock.patch("os.path.realpath", side_effect=simulated_realpath):
        try:
            S.project_path(root, "linked-config/project.code-workspace")
        except ValueError as exc:
            return "leads outside the root" in str(exc)
    return False


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="project-setup-fixtures-", dir=work))
    if os.path.commonpath((S.canonical(work), S.canonical(temporary))) != S.canonical(work):
        raise RuntimeError("a sample folder is outside the --work folder")
    summary = S.Report()
    probe = S.Report()
    probe.pass_("context_placeholders", "filled")
    probe.not_run("hooks_codex", "not selected")
    independent = not S.incomplete(probe, ["claude"]) and S.incomplete(probe, ["codex-cli"])
    probe.not_run("live_claude_hooks_fired", "missing")
    (summary.pass_ if independent and S.incomplete(probe, ["claude"]) else summary.fail)(
        "combined_scope", "require missing live evidence only for selected clients")
    probe.fail("machine_setup", "missing DEVTOOLS")
    (summary.pass_ if S.incomplete(probe, ["codex-cli"]) else summary.fail)(
        "machine_missing", "project success cannot conceal missing machine state")
    (summary.pass_ if "--project-root ." in S.hook_command() and "-I -B" in S.hook_command() else summary.fail)(
        "resolved_command", S.hook_command())
    # A skill source's root may name its folder through an environment variable, which must hold an absolute folder.
    saved = os.environ.get("FIXTURE_SKILLS_ROOT")
    try:
        os.environ["FIXTURE_SKILLS_ROOT"] = str(temporary)
        named = S.expand_folder("$FIXTURE_SKILLS_ROOT/group", "root") == temporary / "group"
        refused = []
        for value in ("$FIXTURE_SKILLS_UNSET", "relative/skills"):
            try:
                S.expand_folder(value, "root")
            except ValueError:
                refused.append(value)
    finally:
        if saved is None:
            os.environ.pop("FIXTURE_SKILLS_ROOT", None)
        else:
            os.environ["FIXTURE_SKILLS_ROOT"] = saved
    (summary.pass_ if named and len(refused) == 2 else summary.fail)(
        "skill_source_root",
        f"a skill source root written as $NAME/<rest> expands, and an unset variable and a relative folder are refused (refused {refused})",
    )
    # A venv's interpreter that is a symbolic link to the base Python is not the base Python: the comparison follows
    # the folders' links, never the interpreter file's own.
    venv_python, base_python = temporary / "venv" / "bin" / "python", temporary / "base" / "python3"
    real_realpath = os.path.realpath
    os.path.realpath = lambda value, *args, **kwargs: (os.fspath(base_python) if os.path.abspath(os.fspath(value))
                                                       == os.fspath(venv_python) else real_realpath(value, *args, **kwargs))
    try:
        followed = S.canonical(venv_python) == S.canonical(base_python)
        kept = S.interpreter_path(venv_python) != S.interpreter_path(base_python)
        same = S.interpreter_path(venv_python) == S.interpreter_path(str(temporary / "venv" / "." / "bin" / "python"))
    finally:
        os.path.realpath = real_realpath
    (summary.pass_ if followed and kept and same else summary.fail)(
        "interpreter_symlink_kept",
        f"a venv python linking to the base Python is compared as itself (canonical follows: {followed}, kept apart: "
        f"{kept}, same path written two ways: {same})",
    )
    # An expanded repository copy's links are not router links, in a CRLF router too; a marker inside a fenced
    # example is not a marker, so the router links after it are still checked.
    router_file = temporary / "router" / "CLAUDE.md"
    router_file.parent.mkdir()
    copy = "<!-- agents-file begin {\"name\": \"r\"} -->\n[far](../../elsewhere/x.md)\n<!-- agents-file end {\"name\": \"r\"} -->\n"
    example = "```md\n<!-- agents-file begin {\"name\": \"e\"} -->\n```\n"
    try:
        crlf = S.markdown_link_targets(("# R\n\n" + copy + "\n- [a](a.md)\n").replace("\n", "\r\n"), router_file,
                                     router_file.parent)
        fenced = S.markdown_link_targets("# R\n\n" + example + "- [a](a.md)\n" + copy + "- [b](b.md)\n", router_file,
                                       router_file.parent)
        expanded_ok = len(crlf) == 1 and len(fenced) == 2
    except ValueError as error:
        expanded_ok, crlf, fenced = False, str(error), None
    (summary.pass_ if expanded_ok else summary.fail)(
        "expanded_copy_links", f"expanded copies are left out of router links in LF and CRLF routers, and a fenced "
        f"example marker hides nothing ({crlf}, {fenced})")
    # Hooks and Codex trust are the owner's steps after setup: not run until taken, passed once taken, and failed for
    # a hook file the harness cannot read.
    saved = os.environ.get("CODEX_HOME")
    hook_root, codex_folder = temporary / "hook-rows", temporary / "hook-rows-codex"
    options = b" --harness codex --project-root ."
    handler = (b'{"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "python context/scripts/context_hooks.py'
               + options + b'"}]}]}}')

    def hook_rows(**manifest: Any) -> dict[str, str]:
        report = S.Report()
        S.check_hook_setup(report, {"providers": {"claude": {}, "codex": {}}, **manifest}, hook_root)
        return {check.code: check.status for check in report.checks}

    try:
        for folder in (hook_root / ".claude", hook_root / ".codex", codex_folder):
            folder.mkdir(parents=True)
        os.environ["CODEX_HOME"] = str(codex_folder)
        before = hook_rows()
        (hook_root / ".claude" / "settings.local.json").write_bytes(b"\xef\xbb\xbf" + handler)
        (hook_root / ".codex" / "hooks.json").write_bytes(handler)
        (codex_folder / "config.toml").write_bytes(f"[projects.'{hook_root}']\ntrust_level = \"trusted\"\n".encode("utf-8"))
        unguarded = hook_rows()
        (hook_root / "context" / "scripts").mkdir(parents=True)
        project_scripts = hook_root / "context" / "scripts"
        for name in S.HOOK_CHECKER.GIT_PARTS:
            shutil.copyfile(Path(S.__file__).resolve().parent / "context_management" / name, project_scripts / name)
        after = hook_rows()
        rows = {"unguarded": unguarded, "off, still refusing": hook_rows(git_blocks=False)}
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(b"PreToolUse", b"Stop"))
        rows.update({"on, but only Stop": hook_rows(), "off, only Stop": hook_rows(git_blocks=False)})
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(b"python context", b"python 'x " + S.GIT_FLAG.encode() + b"/context"))
        rows["on, flag in a path"] = hook_rows()
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(options, b""))
        rows["on, without options"] = hook_rows()
        (hook_root / ".codex" / "hooks.json").write_bytes(handler.replace(b"context_hooks.py", b"context_hooks.py " + S.GIT_FLAG.encode()))
        rows.update({"on, but allowed": hook_rows(), "off": hook_rows(git_blocks=False)})
        (project_scripts / "git_guard.py").write_bytes(b"")
        rows["off, broken guard"] = hook_rows(git_blocks=False)
        shutil.copyfile(Path(S.__file__).resolve().parent / "context_management" / "git_guard.py", project_scripts / "git_guard.py")
        (hook_root / ".codex" / "hooks.json").unlink()
        rows["no hooks"] = hook_rows(context={"hook_clients": []})
        (hook_root / ".codex" / "hooks.json").write_bytes(handler)
        said = {name: value.get("git_blocks_codex") for name, value in rows.items()}
        (summary.pass_ if said == {"unguarded": "failed", "off, still refusing": "failed", "no hooks": "warning",
                                   "on, but only Stop": "failed", "off, only Stop": "skipped", "on, flag in a path": "passed",
                                   "on, without options": "failed",
                                   "on, but allowed": "failed", "off": "skipped", "off, broken guard": "failed"} else summary.fail)(
            "git_block_rows", f"the hook file and the manifest must agree on whether agents may change Git ({said})")
        from unittest.mock import patch
        original_read = Path.read_bytes
        attempts = []
        def deny_codex(path):
            if path.name == "hooks.json":
                attempts.append(path)
                raise PermissionError("fixture")
            return original_read(path)
        with patch.object(Path, "read_bytes", deny_codex):
            scoped = S.Report()
            S.check_hook_setup(scoped, {"providers": {"codex": {}}}, hook_root, ["claude"])
            skipped = not attempts and scoped.count("skipped") == 2
            S.check_hook_setup(scoped, {"providers": {"codex": {}}}, hook_root, ["codex-cli"])
        (summary.pass_ if skipped and "hooks_codex" in scoped.failed_codes else summary.fail)(
            "selected_hook_reads", "only a selected unreadable file fails")
        with patch.dict(os.environ, DEVTOOLS=str(temporary)):
            marker = temporary / "cm-setup" / "tools-venv.txt"
            marker.parent.mkdir()
            selected = temporary / "venv"
            (selected / "alias").mkdir(parents=True)
            (selected / "pyvenv.cfg").touch()
            marker.write_text(str(selected / "alias" / ".."), encoding="utf-8")
            with patch.object(sys, "prefix", str(selected)):
                matched = not any("selected tools venv" in problem for problem in S.machine_problems())
            with patch.object(sys, "prefix", str(temporary)):
                matched = matched and any("selected tools venv" in problem for problem in S.machine_problems())
        (summary.pass_ if matched else summary.fail)("venv_alias", "equivalent directory spellings match")
    finally:
        if saved is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = saved
    wanted_before = {"hooks_claude": "not-run", "hooks_codex": "not-run", "codex_project_trust": "not-run"}
    wanted_after = {"hooks_claude": "failed", "hooks_codex": "passed", "git_blocks_codex": "passed", "codex_project_trust": "passed"}
    (summary.pass_ if before == wanted_before and after == wanted_after else summary.fail)(
        "hook_setup_rows",
        "missing hook files and an untrusted project are not run; a hook file that runs context_hooks.py and a trusted "
        f"project pass, and a hook file with a byte order mark fails (before {before}, after {after})",
    )
    # --report saves the output with its command line, interpreter and exit status, and never overwrites a file.
    report_path = temporary / "evidence" / "report.txt"
    report_path.parent.mkdir()
    with contextlib.redirect_stdout(io.StringIO()):
        first = S.run_with_report(report_path, lambda: (print("PASSED   sample: one"), 1)[1])
        again = S.run_with_report(report_path, lambda: 0)
    saved_bytes = report_path.read_bytes()
    (summary.pass_ if first == 1 and again == 2 and saved_bytes.startswith(b"command: ") and b"\npython: " in saved_bytes
     and b"\nexit: 1\n\nPASSED   sample: one\n" in saved_bytes and b"\r" not in saved_bytes else summary.fail)(
        "report_file",
        f"--report saves the output after the command line, interpreter and exit status, with LF, and refuses an existing "
        f"file (exit {first}, then {again}; {saved_bytes[:60]!r})",
    )
    if physical_containment_fixture(temporary):
        summary.pass_(
            "fixture_configured_path_link_escape",
            "a path that resolves outside the context root was refused",
        )
    else:
        summary.fail(
            "fixture_configured_path_link_escape",
            "a junction or symbolic link that leads outside the context root was not refused",
        )
    cases = [
        ("valid", None, None),
        ("valid-frontmatter-generated-router", "frontmatter-generated-router", None),
        ("valid-single-root", "single-root", None),
        ("valid-launcher-disabled", "launcher-disabled", None),
        ("valid-launcher-code-exe", "launcher-code-exe", None),
        ("valid-hand-maintained-router", "hand-maintained-router", None),
        ("git-blocks-missing", "git-blocks-missing", "claude_git_denials"),
        ("git-block-one-missing", "git-block-one-missing", "claude_git_denials"),
        ("legacy-schema-3", "legacy-schema-3", "manifest_schema"),
        ("trees-missing-docs-folder", "trees-missing-docs-folder", "docs_folder"),
        ("trees-retired-keys", "trees-retired-keys", "docs_folder"),
        ("trees-missing-gotcha", "trees-missing-gotcha", "gotcha_documents"),
        ("trees-features-hand-edit", "trees-features-hand-edit", "features_documents"),
        ("trees-blockers-bad-name", "trees-blockers-bad-name", "blockers_documents"),
        ("trees-unrouted", "trees-unrouted", "main_document_routes"),
        ("trees-vulnerabilities-hand-edit", "trees-vulnerabilities-hand-edit", "vulnerabilities_documents"),
        ("trees-universal-prefixed", "trees-universal-prefixed", "universal_documents"),
        ("trees-retired-issue-records", "trees-retired-issue-records", "docs_folder"),
        ("invalid-json", "invalid-json", "workspace_json"),
        ("invalid-name-prefix", "invalid-name-prefix", "project_name_prefix"),
        ("name-prefix-not-on-folder", "name-prefix-not-on-folder", "project_name_prefix"),
        ("wrong-root-order", "wrong-root-order", "workspace_root_order"),
        ("unauthorized-root", "unauthorized-root", "workspace_authorized_roots"),
        ("missing-source-root", "missing-source-root", "topology_roots_exist"),
        ("missing-auxiliary-root", "missing-auxiliary-root", "topology_roots_exist"),
        ("duplicate-workspace-name", "duplicate-workspace-name", "workspace_folder_names"),
        ("duplicate-provider-root", "duplicate-provider-root", "claude_access_duplicates"),
        ("duplicate-auxiliary-root", "duplicate-auxiliary-root", "manifest_auxiliary_roots"),
        ("workspace-crlf-eol", "workspace-crlf-eol", "workspace_file_eol"),
        ("enabled-launcher-missing-path", "enabled-launcher-missing-path", "launcher_path"),
        ("launcher-wrong-extension", "launcher-wrong-extension", "launcher_extension"),
        ("launcher-crlf", "launcher-crlf", "launcher_lf"),
        ("launcher-workspace-mismatch", "launcher-workspace-mismatch", "launcher_workspace_target"),
        ("launcher-temp-traversal", "launcher-temp-traversal", "launcher_temp_target"),
        ("launcher-double-start", "launcher-double-start", "launcher_behavior"),
        ("launcher-without-preserve-env", "launcher-without-preserve-env", "launcher_behavior"),
        ("launcher-call-code-cmd", "launcher-call-code-cmd", "launcher_behavior"),
        ("launcher-resolver-injection", "launcher-resolver-injection", "launcher_behavior"),
        ("launcher-path-mutation", "launcher-path-mutation", "launcher_path_mutation"),
        ("launcher-cmd-path-mutation", "launcher-cmd-path-mutation", "launcher_path_mutation"),
        ("inert-launcher-behavior", "inert-launcher-behavior", "launcher_behavior"),
        ("launcher-silent-fallback", "launcher-silent-fallback", "launcher_behavior"),
        ("launcher-code-exe-mismatch", "launcher-code-exe-mismatch", "launcher_behavior"),
        ("launcher-code-exe-invalid", "launcher-code-exe-invalid", "launcher_behavior"),
        ("workspace-path-append", "workspace-path-append", "unapproved_process_path_mutation"),
        ("workspace-terminal-path-key", "workspace-terminal-path-key", "unapproved_process_path_mutation"),
        ("workspace-profile-path-key", "workspace-profile-path-key", "unapproved_process_path_mutation"),
        ("workspace-automation-path-key", "workspace-automation-path-key", "unapproved_process_path_mutation"),
        ("workspace-cmd-path-command", "workspace-cmd-path-command", "unapproved_process_path_mutation"),
        ("workspace-braced-env-path", "workspace-braced-env-path", "unapproved_process_path_mutation"),
        ("workspace-set-item-env-path", "workspace-set-item-env-path", "unapproved_process_path_mutation"),
        ("typed-persistent-path", "typed-persistent-path", "persistent_path_mutation"),
        ("provider-path-key", "provider-path-key", "unapproved_process_path_mutation"),
        ("router-missing-target", "router-missing-target", "router_targets"),
        ("router-comment-only", "router-comment-only", "router_targets"),
        ("router-fenced-only", "router-fenced-only", "router_targets"),
        ("router-inline-code-only", "router-inline-code-only", "router_targets"),
        ("router-malformed-link", "router-malformed-link", "router_targets"),
        ("router-nested-fence-length", "router-nested-fence-length", "router_targets"),
        ("codex-tmpdir-inheritance", "codex-tmpdir-inheritance", "codex_exclude_tmpdir_env"),
        ("codex-slash-tmp", "codex-slash-tmp", "codex_exclude_slash_tmp"),
        ("missing-provider-matrix", "missing-provider-matrix", "manifest_provider_contracts"),
        ("valid-claude-subfolder-root", "valid-claude-subfolder-root", None),
        ("valid-codex-subfolder-root", "valid-codex-subfolder-root", None),
        ("claude-root-not-workspace", "claude-root-not-workspace", "claude_workspace_folders"),
        ("codex-root-not-workspace", "codex-root-not-workspace", "codex_workspace_folders"),
        ("router-shared-drift", "router-shared-drift", "router_parity"),
        ("router-missing-harness-section", "router-missing-harness-section", "router_parity"),
        ("valid-router-import", "router-import", None),
        ("router-import-missing", "router-import-missing", "router_imports"),
        ("router-import-code-only", "router-import-code-only", "router_imports"),
        ("router-import-comment-too", "router-import-comment-too", "router_imports"),
        ("router-import-repeats-shared", "router-import-repeats-shared", "router_imports"),
        ("router-import-none-own", "router-import-none-own", "router_imports"),
        ("router-import-in-parity", "router-import-in-parity", "manifest_shape"),
        ("router-import-parity-text", "router-import-parity-text", "manifest_shape"),
        ("valid-routers-differ", "routers-differ", None),
        ("routers-differ-unrouted", "routers-differ-unrouted", "main_document_routes"),
        ("shared-checkpoint", "shared-checkpoint", "router_checkpoints"),
        ("unfilled-placeholder", "unfilled-placeholder", "context_placeholders"),
        ("claude-setting-mismatch", "claude-setting-mismatch", "claude_settings_values"),
        ("codex-setting-missing", "codex-setting-missing", "codex_settings_values"),
        ("managed-setting-override", "managed-setting-override", "claude_settings_values"),
        ("skill-link-missing", "skill-link-missing", "skill_links"),
        ("skill-link-wrong-target", "skill-link-wrong-target", "skill_links"),
        ("valid-skill-sources", "skill-sources", None),
        ("skill-link-wrong-folder", "skill-link-wrong-folder", "skill_links"),
        ("skill-link-unexcluded", "skill-link-unexcluded", "search_exclusions"),
        ("skill-source-unknown-include", "skill-source-unknown-include", "skill_links"),
        ("valid-terminal-profile", "terminal-profile", None),
        ("terminal-profile-drift", "terminal-profile-drift", "workspace_terminal"),
        ("terminal-profile-no-activate", "terminal-profile-no-activate", "python_venv" if os.name == "nt" else None),
        ("venv-missing", "venv-missing", "python_venv"),
        ("venv-interpreter-mismatch", "venv-interpreter-mismatch", "python_path_resolved"),
        ("venv-undecided", "venv-undecided", "python_venv"),
        ("venv-relative", "venv-relative", "python_venv"),
        ("venv-drive-relative", "venv-drive-relative", "python_venv"),
        ("legacy-python-interpreter", "legacy-python-interpreter", "python_venv"),
        ("valid-venv-shared", "venv-toolkit", None),
        ("valid-venv-tokenized", "venv-tokenized", None),
        ("valid-decision-record", "decision-record", None),
        ("decision-record-quoted", "decision-record-quoted", "decision_record"),
        ("decision-record-unsourced", "decision-record-unsourced", "decision_record"),
        ("decision-record-old-sources", "decision-record-old-sources", "decision_record"),
        ("work-root-missing", "work-root-missing", "work_root"),
        ("work-root-outside", "work-root-outside", "work_root"),
        ("session-log-copies-missing", "session-log-copies-missing", "session_log_copies"),
        ("valid-tool-map", "tool-map", None),
        ("tool-map-stale", "tool-map-stale", "tool_map"),
    ]
    exact_failure_codes = {
        "work-root-missing": {"work_root"},
        "work-root-outside": {"work_root"},
        "session-log-copies-missing": {"session_log_copies"},
        "tool-map-stale": {"tool_map"},
        "terminal-profile-drift": {"workspace_terminal"},
        "venv-missing": {"python_venv", "python_interpreter_exists"},
        "venv-interpreter-mismatch": {"python_path_resolved"},
        "venv-undecided": {"python_venv"},
        "legacy-python-interpreter": {"python_venv"},
        "decision-record-quoted": {"decision_record"},
        "decision-record-unsourced": {"decision_record"},
        "decision-record-old-sources": {"decision_record"},
        "claude-root-not-workspace": {"claude_workspace_folders"},
        "codex-root-not-workspace": {"codex_workspace_folders"},
        "router-shared-drift": {"router_parity"},
        "router-missing-harness-section": {"router_parity"},
        "router-import-missing": {"router_imports"},
        "router-import-code-only": {"router_imports"},
        "router-import-comment-too": {"router_imports"},
        "router-import-repeats-shared": {"router_imports"},
        "router-import-none-own": {"router_imports", "router_parity"},
        "router-import-in-parity": {"manifest_shape"},
        "router-import-parity-text": {"manifest_shape"},
        "routers-differ-unrouted": {"main_document_routes"},
        "shared-checkpoint": {"router_checkpoints"},
        "unfilled-placeholder": {"context_placeholders"},
        "claude-setting-mismatch": {"claude_settings_values"},
        "codex-setting-missing": {"codex_settings_values"},
        "managed-setting-override": {"claude_settings_values"},
        "skill-link-missing": {"skill_links"},
        "skill-link-wrong-target": {"skill_links"},
        "skill-link-wrong-folder": {"skill_links"},
        "skill-link-unexcluded": {"search_exclusions"},
        "skill-source-unknown-include": {"skill_links"},
        "git-blocks-missing": {"claude_git_denials"},
        "git-block-one-missing": {"claude_git_denials"},
        "legacy-schema-3": {"manifest_schema"},
        "trees-missing-docs-folder": {"docs_folder"},
        "trees-retired-keys": {"docs_folder"},
        "trees-missing-gotcha": {"gotcha_documents"},
        "trees-features-hand-edit": {"features_documents"},
        "trees-blockers-bad-name": {"blockers_documents"},
        "trees-unrouted": {"main_document_routes"},
        "trees-vulnerabilities-hand-edit": {"vulnerabilities_documents"},
        "trees-universal-prefixed": {"universal_documents"},
        "trees-retired-issue-records": {"docs_folder"},
    }
    tree_codes = {"docs_folder", "main_document_routes", *(f"{kind}_documents" for kind in S.TREE_LINTS)}
    # The samples read an empty Codex home of their own, never the user's.
    saved_home = os.environ.get("CODEX_HOME")
    os.environ["CODEX_HOME"] = str(temporary / "codex-home")
    try:
        for name, mutation, expected_failure in cases:
            case_root = temporary / name
            manifest, project = build_fixture(case_root, mutation)
            if mutation == "venv-toolkit":
                # The sample's venv stands in for the one running the context scripts: a shared venv validates clean.
                saved_toolkit = S.toolkit_venv
                S.toolkit_venv = lambda: case_root / "venv"
                try:
                    result = S.validate_setup(manifest, project)
                finally:
                    S.toolkit_venv = saved_toolkit
            else:
                result = S.validate_setup(manifest, project)
            failures = [check for check in result.checks if check.status == "failed"]
            if expected_failure is None:
                if failures:
                    summary.fail(f"fixture_{name}", f"the valid sample failed: {[check.code for check in failures]}")
                elif any(check.status == "warning" and "venv" in check.code for check in result.checks):
                    summary.fail(f"fixture_{name}", "a project sharing a venv, the tools' included, was warned")
                elif name == "valid" and not tree_codes <= {check.code for check in result.checks if check.status == "passed"}:
                    summary.fail(f"fixture_{name}", f"the document tree checks did not all pass: {sorted(tree_codes)}")
                elif os.name == "nt" and name in ("valid", "valid-terminal-profile") and not any(
                        check.code == "workspace_terminal" and check.status == ("warning" if name == "valid" else "passed")
                        for check in result.checks):
                    summary.fail(f"fixture_{name}", "a workspace without a terminal profile must be warned, and one "
                                 "with the declared profile must pass")
                else:
                    summary.pass_(f"fixture_{name}", "the valid sample passed")
            elif expected_failure in result.failed_codes:
                for check in failures:
                    print(f"EXPECTED FAILED {name}/{check.code}: {check.detail}")
                expected_codes = exact_failure_codes.get(name)
                observed_codes = set(result.failed_codes)
                # Some samples fail with a code another fault shares, so their reason is checked as well.
                reason = {"legacy-python-interpreter": "replaced by workspace.python_venv",
                          "venv-undecided": "undecided", "venv-relative": "bare relative path", "venv-drive-relative": "bare relative path"}.get(name)
                details = " ".join(check.detail for check in failures if check.code == expected_failure)
                if expected_codes is not None and observed_codes != expected_codes:
                    summary.fail(
                        f"fixture_{name}",
                        f"expected only the failures {sorted(expected_codes)}; got {sorted(observed_codes)}",
                    )
                elif reason is not None and reason not in details:
                    summary.fail(f"fixture_{name}", f"the failure does not say {reason!r}: {details}")
                else:
                    summary.pass_(f"fixture_{name}", f"the sample was refused with the expected code {expected_failure}")
            else:
                summary.fail(
                    f"fixture_{name}",
                    f"the expected failure {expected_failure} did not occur; got {sorted(result.failed_codes)}",
                )
    finally:
        if saved_home is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = saved_home
        if os.path.commonpath((S.canonical(work), S.canonical(temporary))) == S.canonical(work):
            shutil.rmtree(temporary, ignore_errors=True)
    S.emit(summary)
    return 1 if summary.count("failed") else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
