# Tool map

Open before running one of the skill's scripts or a project tool, adding or changing a tool, or regenerating or checking `references/tools.yaml` or a project's `context/TOOLS.yaml`.

## Why a map

A model choosing a tool needs its commands, the kind of work it serves, the lint that checks its result and where its use is explained. When that is spread across references, the model has to open several files; a map answers it in one read. The map is YAML, so a model and a script read it the same way, and it is generated from the tools themselves, so it cannot drift from them.

- The skill's map is [`tools.yaml`](tools.yaml), routed from SKILL.md. It is not in SKILL.md's front matter, which the Agent Skills specification limits to a few fields.
- A project's map is `context/TOOLS.yaml`, routed from the Document Triggers of CLAUDE.md and AGENTS.md.
- A map is split by subject so no file passes the line limit of a reference. The tools directly in the tool folder stay in the map, and each subfolder's tools go in `<map folder>/<map name>/<subfolder>.yaml`, which the map lists under `maps:`. The skill's reference lints, for example, are in [`tools/reference_lints.yaml`](tools/reference_lints.yaml). When a subfolder's map would pass 99 lines, its `custom_lint_` scripts go in `<subfolder>_lints.yaml` beside it, as [`tools/context_management_lints.yaml`](tools/context_management_lints.yaml) holds the document lints.

## Entries

Each entry has `name`, `path`, `purpose`, `commands`, `tags`, `lint` and `usage`.

- `purpose` is the first line of the script's docstring.
- `commands` comes from the script's own argparse parser: one command per subcommand, or `run` when it has none, and `self_test` when it has `--self-test`. Placeholders are the parser's names in angle brackets, one for each value an option takes; an optional part is in brackets, and `...` marks a part that can repeat. An option that the script's entry point sets itself, such as a lint wrapper's `--lint`, is left out.
- `tags`, `lint` and `usage` come from the script's `TOOL_MAP`. `tags` uses the rule metadata values `design`, `implementation` and `runtime`, in that order, as [rule metadata](rule-metadata.md) explains. `lint` names the `custom_lint_<subject>` lint that checks the tool's result, or `none`. `usage` links the reference that explains the tool, instead of putting prose in the map.

`TOOL_MAP` also holds `skill`, the skill the tool comes from, and `project`, whether the tool works on the project's own files, such as its decision record or feature documents. A project's own tools declare `TOOL_MAP` too, so a project's map is built the same way.

## The scripts

[`scripts/tool_map.py`](../scripts/tool_map.py) and [`scripts/custom_lint_tools.py`](../scripts/custom_lint_tools.py) need Python 3.12 or newer and only the standard library.

- `tool_map.py write --root <root> --scripts <tool folder> --out <map>` maps every script under the tool folder that declares `TOOL_MAP`. It reads a script's parser by running its entry point with argparse's `parse_args` caught, so the script stops before it does any work. It writes nothing when a script fails, such as one with an entry point and no `TOOL_MAP`.
- `custom_lint_tools.py --root <root> [--scripts <folder>] [--map <map>]` builds the map in memory again and fails when the file differs, when a script with an entry point has no `TOOL_MAP`, or when a field is wrong. In a skill it uses `scripts/` and `references/tools.yaml` by default, and also requires each `usage` reference to exist.
- Each has `--self-test --work <folder>`.

After changing a tool's arguments, docstring or `TOOL_MAP`, run `write` again; the lint fails until the map matches.

## A project's tools

A project's map lists the project's own tools, kept in its tool folder, `context.tools_root` in the manifest, in a subfolder when that helps. After adding or changing one, run `tool_map.py write` for that folder and then `custom_lint_tools.py`; a tool without `TOOL_MAP` is reported, so give it one.

Setup writes `context/TOOLS.yaml` from the tool folder, and gives the routers the commands that run the project's copies of the skill's main document scripts in `context/scripts/`, by absolute paths or under the [path variables](path-variables.md) the manifest lists: `definitions.py`, `universal.py`, `features.py`, `blockers.py`, `gotcha.py` and `vulnerabilities.py`. In a project's map, a tool's `usage` names its skill before the reference path, such as `context-management-with-markdown/references/recycling.md`, because the project does not hold the skill's references.
