# Project venv

Open when choosing, making or switching a project's own Python venv in its setup manifest, or answering setup's two venv questions for the owner.

## The tools' venv and the project's

The venv that runs the context scripts is the tools' venv, such as `$DEVTOOLS/Python/venvs/cm` from [master setup](master-setup.md). A project shares it unless the owner or agent names another venv or asks for a new one. `workspace.python_venv` names the project's venv, and [setup](initialization.md) derives both the workspace's `python.defaultInterpreterPath` (`Scripts/python.exe` on Windows, `bin/python` elsewhere) and the terminal's `PROJECT_PYTHON_VENV` from it, so they cannot point at different environments.

## Values

- `"ask"`, in both templates: the owner has not decided yet;
- `{"path": "<venv folder>", "create": false}`: an existing venv, the folder that holds `pyvenv.cfg`;
- `{"path": "<new folder>", "create": true}`: setup makes the venv with `python -m venv`, using the Python that runs setup, before it writes anything else. It changes no PATH, writes the project's folder into `.context-management-project` in the venv, and a later run keeps the venv that names this project;
- `null`: the project uses no Python, and setup writes no interpreter. When the workspace still has `python.defaultInterpreterPath` or the terminal's `PROJECT_PYTHON_VENV` from an earlier venv, setup names each as a `WARNING` and leaves it for the owner to remove.

A path written as `${workspaceFolder:Example}/.venv` stays relative to the workspace. So does `${workspaceFolder}/.venv` in a workspace with one folder; with more, it is refused, since nothing says which folder it means, and so is a name that two folders have. Any other path is absolute, with its drive on Windows: a bare relative path, such as `.venv` or `\venvs\project`, is refused, since setup would read it against whatever folder or drive it runs from.

## The two questions

While the value is `"ask"`, setup asks before planning. Run from a terminal, it asks the owner on screen. A dry run shows the plan that answer makes and saves nothing, so `--apply` asks again; `--apply` then shows its own plan and writes it, the answer saved in the manifest, only after the owner answers yes to `Apply the plan above?`. Run by an agent, it writes nothing and prints both questions as `QUESTION` lines, with the manifest value each answer gives; the agent asks the owner and records the answer:

1. Do you have an already existing venv you would like to use for this project?
2. If not: Would you like to create a new venv for this project at `$DEVROOT/Python/venvs/<project>`?

The suggested folder is `DEVROOT/Python/venvs/` with the project folder's name, without its name prefix, in lower case, such as `$DEVROOT/Python/venvs/planner` for a project folder `Kaizen_Planner` with the prefix `Kaizen_`. Without `DEVROOT` it is beside the tools' venv. No to both questions, the default, means the project shares the tools' venv: `{"path": "<the tools' venv>", "create": false}`. When the tools run from no venv, it means `null`.

## Switching and refusals

To switch a project to another venv, change `workspace.python_venv`, then set the two values setup names as conflicts in the workspace file, `python.defaultInterpreterPath` and the terminal's `PROJECT_PYTHON_VENV`, to the ones the conflicts give. Never move or recycle the workspace file instead: setup writes nothing while a conflict is left, so the file would just be gone.

A venv with `create` false that does not exist is a conflict, and so is a folder to make one in that already holds other files. With `workspace.terminal` on Windows, a venv without `Scripts/Activate.ps1`, which the terminal profile runs, is a conflict too; without a terminal profile the interpreter is enough. When it applies, setup takes the new venv's folder by creating its marker file, `.context-management-project`, which only one run can create: a folder that gained files since the plan, or that another setup run has just taken, stops setup before it writes anything. Without `ensurepip`, setup makes the venv again with `--without-pip`, never `--clear`, so nothing put in the folder meanwhile is deleted. With `create` true, a folder that already holds a venv setup did not make for this project, such as another project's or the tools', is a conflict too: to use that venv on purpose, set `create` to false. A manifest that still has `workspace.python_interpreter` or `workspace.terminal.python_venv`, the two fields `workspace.python_venv` replaces, is refused before planning with the value to write instead.

## Checks

The validator's `python_venv` fails while the value is undecided or names a folder with no `pyvenv.cfg`, and `python_path_resolved` fails when the workspace's interpreter is not the venv's. A workspace value that names the venv's folder counts as its interpreter.

The setup script's self-test checks the two questions while the value is undecided, the answers given at a terminal, a terminal answer's plan shown before the yes and nothing written on no, the tools' venv shared on no to both, a new venv made with `python -m venv` and kept by a second run, switching to another venv through its two conflicts, the warnings for values left after a switch to `null`, and refusal of a missing venv, a full folder, a malformed value and the two replaced fields. The validator's self-test checks a missing venv, an interpreter outside it, an undecided value, a replaced field and a project sharing the tools' venv without a warning.
