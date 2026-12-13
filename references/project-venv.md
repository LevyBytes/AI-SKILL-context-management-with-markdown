# Project venv

Open when choosing, making or switching a project's own Python venv in its setup manifest, or answering setup's two venv questions for the owner.

## The toolkit's venv and the project's

The venv that runs the context scripts is the toolkit's, such as `$DEVTOOLS/Python/venvs/cm` from [master setup](master-setup.md). It is never the project's own Python environment: packages the project installs there would land beside the scripts every project runs. `workspace.python_venv` names the project's venv, and [setup](initialization.md) derives both the workspace's `python.defaultInterpreterPath` (`Scripts/python.exe` on Windows, `bin/python` elsewhere) and the terminal's `PROJECT_PYTHON_VENV` from it, so they cannot point at different environments.

## Values

- `"ask"`, in both templates: the owner has not decided yet;
- `{"path": "<venv folder>", "create": false}`: an existing venv, the folder that holds `pyvenv.cfg`;
- `{"path": "<new folder>", "create": true}`: setup makes the venv with `python -m venv`, using the Python that runs setup, before it writes anything else. It changes no PATH, and a later run keeps the venv;
- `null`: the project uses no Python, and setup writes no interpreter.

A path written as `${workspaceFolder:Example}/.venv` stays relative to the workspace.

## The two questions

While the value is `"ask"`, setup asks before planning. Run from a terminal, it asks the owner on screen and saves the answer in the manifest with `--apply`. Run by an agent, it writes nothing and prints both questions as `QUESTION` lines, with the manifest value each answer gives; the agent asks the owner and records the answer:

1. Do you have an already existing venv you would like to use for this project?
2. If not: Would you like to create a new venv for this project at `$DEVROOT/Python/venvs/<project>`?

The suggested folder is `DEVROOT/Python/venvs/` with the project folder's name, without its name prefix, in lower case, such as `$DEVROOT/Python/venvs/planner` for a project folder `Kaizen_Planner` with the prefix `Kaizen_`. Without `DEVROOT` it is beside the toolkit's venv. No to both questions means `null`.

## Switching and refusals

To switch a project to another venv, change `workspace.python_venv`, then set the two values setup names as conflicts in the workspace file, `python.defaultInterpreterPath` and the terminal's `PROJECT_PYTHON_VENV`, to the ones the conflicts give. Never move or recycle the workspace file instead: setup writes nothing while a conflict is left, so the file would just be gone.

A venv with `create` false that does not exist is a conflict, and so is a folder to make one in that already holds other files. A manifest that still has `workspace.python_interpreter` or `workspace.terminal.python_venv`, the two fields `workspace.python_venv` replaces, is refused before planning with the value to write instead.

## Checks

The validator's `python_venv` fails while the value is undecided or names a folder with no `pyvenv.cfg`, `python_path_resolved` fails when the workspace's interpreter is not the venv's, and `python_venv_separate` warns when the venv is the one that runs the context scripts.

The setup script's self-test checks the two questions while the value is undecided, the answers given at a terminal, a new venv made with `python -m venv` and kept by a second run, switching to another venv through its two conflicts, and refusal of a missing venv, a full folder, a malformed value and the two replaced fields. The validator's self-test checks a missing venv, an interpreter outside it, an undecided value, a replaced field and the warning for the toolkit's venv.
