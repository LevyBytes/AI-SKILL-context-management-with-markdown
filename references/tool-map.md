# Tool map

Open before running one of the skill's scripts or a project tool, adding or changing a tool, or regenerating or checking `references/tools.yaml` or a project's `context/TOOLS.yaml`.

## Why a map

A model choosing a tool needs its commands, the kind of work it serves, the lint that checks its result and where its use is explained. When that is spread across references, the model has to open several files; a map answers it in one read. The map is YAML, so a model and a script read it the same way, and it is generated from the tools themselves, so it cannot drift from them.

- The skill's map is [`tools.yaml`](tools.yaml), routed from SKILL.md. It is not in SKILL.md's front matter, which the Agent Skills specification limits to a few fields.
- A project's map is `context/TOOLS.yaml`, routed from the Document Triggers of CLAUDE.md and AGENTS.md.
- A map is split by subject so no file passes the line limit of a reference. The tools directly in the tool folder stay in the map, and each subfolder's tools go in `<map folder>/<map name>/<subfolder>.yaml`, which the map lists under `maps:`. The skill's reference lints, for example, are in [`tools/reference_lints.yaml`](tools/reference_lints.yaml). When a subfolder's map would pass 99 lines, its `custom_lint_` scripts go in `<subfolder>_lints.yaml` beside it, as [`tools/context_management_lints.yaml`](tools/context_management_lints.yaml) holds the document lints. When the rest would still pass 99 lines, the tools whose `TOOL_MAP` names one of those lints, the tools that keep a record of their own, go in `<subfolder>_records.yaml`, as [`tools/context_management_records.yaml`](tools/context_management_records.yaml) holds the document scripts. In a skill the main map is a reference as well, so the generator and its lint report it past 99 lines; a new tool then goes in a subfolder, as `scripts/install/` holds the link script. A project's map, whose copied tools share one folder, is not held to that limit.

## Entries

Each entry has `name`, `path`, `purpose`, `commands`, `tags`, `lint` and `usage`.

- `purpose` is the first line of the script's docstring.
- `commands` comes from the script's own argparse parser: one command per subcommand, or `run` when it has none, and `self_test` when it has `--self-test`. Placeholders are the parser's names in angle brackets, one for each value an option takes; an optional part is in brackets, and `...` marks a part that can repeat. An option that the script's entry point sets itself, such as a lint wrapper's `--lint`, is left out.
- `tags`, `lint` and `usage` come from the script's `TOOL_MAP`. `tags` uses the rule metadata values `design`, `implementation` and `runtime`, in that order, as [rule metadata](rule-metadata.md) explains. `lint` names the `custom_lint_<subject>` lint that checks the tool's result, or `none`. `usage` links the reference that explains the tool, instead of putting prose in the map.

`TOOL_MAP` also holds `skill`, the skill the tool comes from, and `project`, whether the tool works on the project's own files, such as its decision record or feature documents. A project's own tools declare `TOOL_MAP` too, so a project's map is built the same way.

## The scripts

[`scripts/tool_map.py`](../scripts/tool_map.py) and [`scripts/lints/custom_lint_tools.py`](../scripts/lints/custom_lint_tools.py) need Python 3.12 or newer and only the standard library.

- `tool_map.py write --root <root> --scripts <tool folder> [--scripts <tool folder>]... --out <map>` maps every script under each tool folder that declares `TOOL_MAP`. The first folder's tools are split as above; each further folder's tools go in one map of their own, `<map folder>/<map name>/<folder path with _ for />.yaml`, which the main map lists under `maps:`. It reads a script's parser by running its entry point with argparse's `parse_args` caught, so the script stops before it does any work. It writes nothing when a script fails, such as one with an entry point and no `TOOL_MAP`.
- `custom_lint_tools.py --root <root> [--scripts <folder>]... [--map <map>]` builds the map in memory again from the same folders and fails when the file differs, when a script with an entry point has no `TOOL_MAP`, or when a field is wrong. In a skill it uses `scripts/` and `references/tools.yaml` by default, and also requires each `usage` reference to exist.
- Neither lists a `tests` folder, whose files are no tools, or a script that declares `TOOL_MAP` but has no entry point, such as `git_guard.py`, which other tools import.
- Their tests are `scripts/tests/test_tool_map.py` and `test_custom_lint_tools.py`.

After changing a tool's arguments, docstring or `TOOL_MAP`, run `write` again; the lint fails until the map matches.

## A project's tools

A project's map lists the project's own tools, kept in its tool folder, `context.tools_root` in the manifest, in a subfolder when that helps, and its copies of the skill's tools in `context/scripts/`, which go in `context/TOOLS/context_scripts.yaml`. After adding or changing a tool, run `tool_map.py write --root . --scripts <tool folder> --scripts context/scripts --out context/TOOLS.yaml`, then `custom_lint_tools.py` with the same folders and `--map context/TOOLS.yaml`; a tool without `TOOL_MAP` is reported, so give it one. The validator's `tool_map` row checks both folders.

Setup writes `context/TOOLS.yaml` from both folders, reading each copy it is about to make from the skill, and gives the routers the commands that run the project's copies in `context/scripts/` of the seven main document scripts, `definitions.py`, `universal.py`, `features.py`, `blockers.py`, `gotcha.py`, `debrief.py` and `vulnerabilities.py`, and, when the context folder is `context/`, of `tasks.py` and `check_hooks.py`. Each names its folders by absolute paths or under the [path variables](path-variables.md) the manifest lists, in the form of the shell the manifest names, as [Initialization](initialization.md#what-the-routers-and-rules-hold) describes. In a project's map, a tool's `usage` names its skill before the reference path, such as `context-management-with-markdown/references/recycling.md`, because the project does not hold the skill's references.
