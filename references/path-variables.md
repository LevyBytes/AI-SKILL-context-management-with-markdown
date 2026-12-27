# Path variables

Open when adopting this skill's tools into a project, or when writing a path into a router, rule, command or document, so the path works on every machine instead of one.

## Name folders with environment variables

A path written out in full on one machine, from its drive letter down, ties a project's routers, rules and commands to that machine and its folder layout. Name each top folder with an environment variable instead, and write every other path under it, such as `$env:DEVROOT\SKILLS\context-management-with-markdown`. These variables cover most setups:

- `DEVROOT`: the folder that holds the owner's projects, interpreters and tools, such as a `dev` folder at the top of a drive on Windows, or `/home/<user>/dev` on Linux.
- `DEVSKILLS`: the folder that holds the skills, `$env:DEVROOT\SKILLS\` in PowerShell or `$DEVROOT/SKILLS/` on macOS and Linux.
- `RESEARCH`: the research store every project shares, `$env:DEVROOT\RESEARCH\` in PowerShell or `$DEVROOT/RESEARCH/` on macOS and Linux, as [Research store](research-store.md) describes.

No variable is set by default, so nothing in a project depends on one the owner has not agreed to. A path inside the project needs none: rules and routers name the copies that setup keeps in `context/manuals/` and `context/scripts/` by their place in the project, such as `context/scripts/features.py`. A path outside the project, such as the skill's setup script or a shared interpreter, is written under a variable as `$NAME` with forward slashes, such as `$DEVSKILLS/context-management-with-markdown/scripts/initialize-project.py`. A command writes the variable the way its shell expects:

- PowerShell: `$env:DEVSKILLS`, as in `& python -X utf8 -I -B "$env:DEVSKILLS\context-management-with-markdown\scripts\initialize-project.py" --manifest "$env:DEVROOT\PROJECTS\example\setup-manifest.json" --project-root "$env:DEVROOT\PROJECTS\example"`. PowerShell on macOS and Linux reads the same variables as `$env:NAME`, with forward slashes.
- A POSIX shell such as Bash or Zsh on macOS or Linux: `$DEVSKILLS`, as in `python3 -X utf8 -I -B "$DEVSKILLS/context-management-with-markdown/scripts/initialize-project.py" --manifest "$DEVROOT/PROJECTS/example/setup-manifest.json" --project-root "$DEVROOT/PROJECTS/example"`.

## Set them up with the tools

Setting a variable changes the owner's environment, so set none until the owner agrees. When adopting this skill's tools into a project:

1. Propose the variables and the folders they would hold, and ask the owner whether to use them.
2. Once the owner agrees, set each one for the user:
   - Windows: `[Environment]::SetEnvironmentVariable("DEVROOT", "<dev folder>", "User")` in PowerShell, then restart the editor, the terminals and the harnesses, which read their environment only when they start.
   - macOS: an `export DEVROOT="$HOME/dev"` line in `~/.zshrc` for Zsh, the default shell, or in `~/.bash_profile` for Bash, then start a new shell.
   - Linux: an `export DEVROOT="$HOME/dev"` line in `~/.profile`, which login shells and many desktop sessions read, or in `~/.bashrc` for interactive Bash, then start a new shell. On a systemd desktop such as GNOME, an app started from the desktop instead of a shell, such as an editor opened from its menu, reads `~/.config/environment.d/*.conf` instead: add a `DEVROOT=/home/<user>/dev` line to a file there, such as `~/.config/environment.d/dev.conf`, then log out and back in.
3. List the names in the setup manifest's `context.path_variables`, such as `["DEVSKILLS", "DEVROOT"]`. [Setup](initialization.md) then writes each router command with the interpreter, the script and the project root under the variable whose folder holds them most closely, in the form of the shell `context.command_shell` names: `"$env:DEVROOT\PROJECTS\example\context\scripts\features.py"` for PowerShell, the default on Windows, or `"$DEVROOT/PROJECTS/example/context/scripts/features.py"` for a POSIX shell. Before writing anything, it refuses a listed name that is not set to an existing absolute folder.
4. Write every later path outside the project, in its routers, rules, commands and documents, under the same variables.
