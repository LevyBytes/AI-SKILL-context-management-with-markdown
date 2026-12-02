# Windows launcher

Open when setting up or checking a project's Windows CMD launcher for its VS Code workspace. Both manifest templates turn the launcher on, so setup creates it unless the manifest turns it off.

## The file

Write both the [launcher template](../assets/open-project-vscode.cmd.template) and the finished `.cmd` file as UTF-8 without a byte order mark, with LF line endings.

Do not convert a project's launcher to CRLF; LF keeps the file the same in every editor, shell and system.

Begin with `setlocal EnableExtensions DisableDelayedExpansion`, so the variables the launcher sets stay inside its own process.

Resolve the workspace path the manifest declares relative to `%~dp0`, the launcher's folder, then use `cd /d "%~dp0"` to change to that folder.

Set `CLAUDE_CODE_TMPDIR` from the relative path the manifest declares, and create that folder when it is missing.

Find `Code.exe` from the folder that `where code.cmd` reports, open the workspace with `start "" "%VSCODE_EXE%" --preserve-env "%WS%"`, keep a fallback that opens the workspace file directly, and end with `endlocal`.

VS Code runs one main process. When it is already running, a new launch hands its request to that process, and a `Code.exe` started directly counts as a desktop launch, whose variables are dropped unless it passes `--preserve-env`. With the flag, the window it opens gets the launcher's environment, including `CLAUDE_CODE_TMPDIR`; without it, every window keeps the environment of whichever launch started VS Code. `start ""` returns at once, so the launcher's console closes; calling `code.cmd` from the launcher instead leaves that console open. The fallback that opens the workspace file is a desktop launch without the flag, so its window gets the running VS Code's environment.

A window that is already open keeps the environment it opened with, because the launcher only brings it to the front, so close a project's window before launching it again. Windows opened from VS Code's own menus, such as Open Recent, take the environment of the launch that started VS Code.

## PATH

Do not use `set PATH=`, `setx`, registry edits or environment APIs that create, reorder, replace or rebuild the Process, User or Machine PATH.

Reading the existing PATH through `where code.cmd` does not change it.

An existing PATH change limited to one process may stay only when the project and the manifest name the exact reviewed file; never copy it into this launcher.

## Checking it

Check the bytes and the command lines without running the launcher.

Do not open VS Code, guess how the terminal behaves at run time, or claim that the configured shell profile was tried.

When there is no evidence of `code.cmd` or `Code.exe` at run time, report that check as not run; it never allows rewriting PATH.
