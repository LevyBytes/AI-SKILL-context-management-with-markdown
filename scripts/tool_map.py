#!/usr/bin/env python3
"""Write and check a tool map: a YAML file listing every tool in a scripts folder with its commands, tags, lint and usage reference.

write: finds each script that declares TOOL_MAP, takes its purpose from the first line of its docstring and its commands from its own argparse parser, and writes the map.
check: rebuilds the map in memory and reports a map that differs, a script with an entry point but no TOOL_MAP, and a TOOL_MAP with wrong fields.
A script's parser is read by running its entry point with argparse's parse_args intercepted, so the script stops before doing any work.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import io
import json
import os
import re
import runpy
import sys
import tempfile
from pathlib import Path

TOOL_MAP = {
    "tags": ["implementation"],
    "lint": "custom_lint_tools",
    "usage": "references/tool-map.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

TAGS = ("design", "implementation", "runtime")
FIELDS = {"tags", "lint", "usage", "skill", "project"}
PROBE = "--tool-map-probe"
PLAIN = re.compile(r"^[A-Za-z0-9_./-]+$")
SKIPPED_FOLDERS = {"__pycache__", ".git", "tests"}   # test files are no tools
LINE_LIMIT = 99


class Captured(Exception):
    def __init__(self, parser: argparse.ArgumentParser, args: list[str]) -> None:
        super().__init__("parser captured")
        self.parser = parser
        self.args = args


def declaration(path: Path) -> tuple[dict | None, str, bool, list[str]]:
    """Return the script's TOOL_MAP, its docstring's first line, whether it has an entry point, and problems."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    doc = (ast.get_docstring(tree) or "").strip().splitlines()
    purpose = doc[0].strip() if doc else ""
    entry = any(
        isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "__name__"
        for node in tree.body
    )
    value = None
    problems: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "TOOL_MAP" for target in node.targets):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                problems.append("TOOL_MAP is not a literal")
    if value is None:
        return None, purpose, entry, problems
    if not isinstance(value, dict):
        return None, purpose, entry, ["TOOL_MAP is not a dict"]
    unknown = sorted(set(value) - FIELDS)
    if unknown:
        problems.append(f"TOOL_MAP has unknown fields {unknown}")
    tags = value.get("tags")
    if not isinstance(tags, list) or not tags or any(tag not in TAGS for tag in tags) or tags != sorted(set(tags), key=TAGS.index):
        problems.append(f"TOOL_MAP tags must be a nonempty list from {list(TAGS)} in that order")
    lint = value.get("lint")
    if not isinstance(lint, str) or not (lint == "none" or re.fullmatch(r"custom_lint_[a-z0-9_]+", lint)):
        problems.append("TOOL_MAP lint must be 'none' or a custom_lint_<subject> name")
    if not isinstance(value.get("usage"), str) or not value["usage"].strip():
        problems.append("TOOL_MAP usage must name the tool's reference")
    if not purpose:
        problems.append("the script has no docstring for its purpose")
    return value, purpose, entry, problems


def capture(path: Path) -> tuple[argparse.ArgumentParser, list[str]]:
    original_parse = argparse.ArgumentParser.parse_args
    original_known = argparse.ArgumentParser.parse_known_args

    def intercept(self, args=None, namespace=None):
        raise Captured(self, list(sys.argv[1:] if args is None else args))

    saved_argv, saved_path, saved_modules = sys.argv[:], sys.path[:], set(sys.modules)
    sys.argv = [str(path), PROBE]
    argparse.ArgumentParser.parse_args = intercept
    argparse.ArgumentParser.parse_known_args = intercept
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            runpy.run_path(str(path), run_name="__main__")
    except Captured as captured:
        return captured.parser, captured.args
    except SystemExit:
        pass
    finally:
        argparse.ArgumentParser.parse_args = original_parse
        argparse.ArgumentParser.parse_known_args = original_known
        sys.argv, sys.path = saved_argv, saved_path
        for name in set(sys.modules) - saved_modules:
            del sys.modules[name]
    raise ValueError("its entry point built no argparse parser before stopping")


def placeholder(action: argparse.Action) -> str:
    if action.choices and not isinstance(action, argparse._SubParsersAction):
        return "{" + "|".join(str(choice) for choice in action.choices) + "}"
    if isinstance(action.metavar, tuple):
        return " ".join("<" + str(name).lower().replace("_", "-") + ">" for name in action.metavar)
    name = action.metavar if isinstance(action.metavar, str) else action.dest
    single = "<" + name.lower().replace("_", "-") + ">"
    # An option that takes a fixed number of values shows one placeholder for each.
    return " ".join([single] * action.nargs) if isinstance(action.nargs, int) and action.nargs > 1 else single


def arguments(parser: argparse.ArgumentParser, hidden: set[str]) -> list[str]:
    parts: list[str] = []
    # --work belongs to the self-test where the parser has one; elsewhere it is an option like any other.
    testing = {"--self-test", "--work"} if any("--self-test" in a.option_strings for a in parser._actions) else set()
    for action in parser._actions:
        if isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):
            continue
        if action.option_strings:
            if set(action.option_strings) & (hidden | testing):
                continue
            option = max(action.option_strings, key=len)
            text = option if action.nargs == 0 else f"{option} {placeholder(action)}"
            if action.nargs == "+":
                text += "..."
            if isinstance(action, argparse._AppendAction):
                text = f"[{text}]..."
            elif not action.required:
                text = f"[{text}]"
            parts.append(text)
        else:
            value = placeholder(action)
            if action.nargs == "+":
                value += "..."
            elif action.nargs == "*":
                value = f"[{value}...]"
            elif action.nargs == "?":
                value = f"[{value}]"
            parts.append(value)
    return parts


def commands(parser: argparse.ArgumentParser, preset: list[str], rel: str) -> dict[str, str]:
    hidden = {token for token in preset if token.startswith("-")}
    prefix = f"python {rel}"
    top = arguments(parser, hidden)
    result: dict[str, str] = {}
    subparsers = [action for action in parser._actions if isinstance(action, argparse._SubParsersAction)]
    if subparsers:
        for name, sub in subparsers[0].choices.items():
            result[name] = " ".join([prefix, *top, name, *arguments(sub, hidden)])
    elif not any(action.required for action in parser._actions if "--self-test" in action.option_strings):
        result["run"] = " ".join([prefix, *top])   # a module that others import runs alone only for its self-test
    options = {option for action in parser._actions for option in action.option_strings}
    if "--self-test" in options:
        result["self_test"] = f"{prefix} --self-test" + (" --work <work>" if "--work" in options else "")
    return result


def tool_files(scripts: Path) -> list[Path]:
    found = []
    for current, directories, names in os.walk(scripts):
        directories[:] = sorted(name for name in directories if name not in SKIPPED_FOLDERS and not Path(current, name).is_symlink() and not Path(current, name).is_junction())
        found.extend(Path(current, name) for name in sorted(names) if name.endswith(".py"))
    return sorted(found)


def scalar(text: str) -> str:
    return text if PLAIN.match(text) else json.dumps(text, ensure_ascii=False)


def shell_word(text: str) -> str:
    """A path as one command-line word that bash, PowerShell and cmd read the same: as it is when plain, else in
    double quotes."""
    return text if PLAIN.match(text) else f'"{text}"'


def build(items: list[tuple[Path, str]], in_skill: bool) -> tuple[str, list[str]]:
    """Build the map from (script to read, path shown in the map) pairs; return the YAML text and the problems."""
    problems: list[str] = []
    lines = [
        "# Generated by tool_map.py from each script's TOOL_MAP, docstring and argparse parser.",
        "# After changing a tool, rerun: python <tool folder>/tool_map.py write --root <root> --scripts <tool folder> --out <this file>",
        "tools:",
    ]
    count = 0
    for source, rel in sorted(items, key=lambda item: item[1]):
        try:
            value, purpose, entry, found = declaration(source)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            problems.append(f"{rel}: {exc}")
            continue
        if value is None:
            problems.extend(f"{rel}: {item}" for item in found)
            if entry:
                problems.append(f"{rel}: has an entry point but no TOOL_MAP")
            continue
        problems.extend(f"{rel}: {item}" for item in found)
        try:
            parser, args = capture(source)
        except ValueError as exc:
            problems.append(f"{rel}: {exc}")
            continue
        preset = args[: args.index(PROBE)] if PROBE in args else []
        usage = value.get("usage", "")
        if not in_skill and isinstance(value.get("skill"), str):
            usage = f"{value['skill']}/{usage}"
        lines += [
            f"  - name: {scalar(Path(rel).stem)}",
            f"    path: {scalar(rel)}",
            f"    purpose: {scalar(purpose)}",
            "    commands:",
            *(f"      {scalar(name)}: {scalar(command)}" for name, command in commands(parser, preset, rel).items()),
            f"    tags: [{', '.join(value.get('tags') or [])}]",
            f"    lint: {scalar(str(value.get('lint')))}",
            f"    usage: {scalar(usage)}",
        ]
        count += 1
    if not count:
        lines[-1] = "tools: []"
    return "\n".join(lines) + "\n", problems


def folder_items(root: Path, scripts: Path) -> list[tuple[Path, str]]:
    return [(path, path.relative_to(root).as_posix()) for path in tool_files(scripts)]


def child_header(text: str) -> str:
    """A child map's text: rerunning tool_map.py writes the main map, which writes this file too."""
    return text.replace("--out <this file>", "--out <the main map, which lists this file under maps:>", 1)


def declared_lint(path: Path) -> str | None:
    """The lint a tool's TOOL_MAP names, or None when it names none or cannot be read; build() reports why."""
    try:
        lint = (declaration(path)[0] or {}).get("lint")
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None
    return lint if isinstance(lint, str) else None


def build_maps(root: Path, items: list[tuple[Path, str]], scripts_rel: str, map_path: Path, in_skill: bool) -> tuple[dict[Path, str], list[str]]:
    """Split the map by context: the tools directly in the tool folder go in the map itself, and each subfolder's tools in
    <map folder>/<map stem>/<subfolder>.yaml, which the map lists under maps:, so no file grows past a reference's line limit.
    A subfolder whose map would pass LINE_LIMIT lines keeps its custom_lint_ scripts in <subfolder>_lints.yaml beside it,
    and when the rest would still pass it, the tools whose TOOL_MAP names one of those lints, the tools that keep a
    record of their own, go in <subfolder>_records.yaml. In a skill the main map is a reference too, so it is reported when it passes LINE_LIMIT lines; a project's map,
    whose copied tools share one folder, is not held to it."""
    prefix = scripts_rel.rstrip("/") + "/"
    groups: dict[str, list[tuple[Path, str]]] = {}
    for source, rel in items:
        inner = rel[len(prefix):] if rel.startswith(prefix) else rel
        groups.setdefault(inner.split("/", 1)[0] if "/" in inner else "", []).append((source, rel))
    maps: dict[Path, str] = {}
    problems: list[str] = []
    children = []
    for name in sorted(group for group in groups if group):
        text, found = build(groups[name], in_skill)
        problems += found
        lints = [item for item in groups[name] if Path(item[1]).stem.startswith("custom_lint_")]
        parts = {name: groups[name]}
        if text.count("\n") > LINE_LIMIT and lints and len(lints) < len(groups[name]):
            rest = [item for item in groups[name] if item not in lints]
            parts = {name: rest, f"{name}_lints": lints}
            if build(rest, in_skill)[0].count("\n") > LINE_LIMIT:
                linted = {Path(rel).stem for _, rel in lints}
                records = [item for item in rest if declared_lint(item[0]) in linted]
                if records and len(records) < len(rest):
                    parts = {name: [item for item in rest if item not in records], f"{name}_records": records,
                             f"{name}_lints": lints}
        for part, members in parts.items():
            child = map_path.parent / map_path.stem / f"{part}.yaml"
            if child in maps:
                problems.append(f"{child.relative_to(root).as_posix()}: two tool folders map to the same file; rename one")
                continue
            maps[child] = child_header(text if len(parts) == 1 else build(members, in_skill)[0])
            if maps[child].count("\n") > LINE_LIMIT:
                problems.append(f"{child.relative_to(root).as_posix()}: passes {LINE_LIMIT} lines; split its tool folder")
            children.append(child.relative_to(root).as_posix())
    text, found = build(groups.get("", []), in_skill)
    problems += found
    if children:
        lines = text.split("\n")
        text = "\n".join(lines[:2] + ["maps:", *(f"  - {scalar(child)}" for child in children)] + lines[2:])
    if in_skill and text.count("\n") > LINE_LIMIT:
        problems.append(f"{map_path.relative_to(root).as_posix()}: passes {LINE_LIMIT} lines; move tools from the tool folder into a subfolder")
    maps[map_path] = text
    return maps, problems


def build_folders(root: Path, folders: list[Path], map_path: Path, in_skill: bool,
                  items: dict[Path, list[tuple[Path, str]]] | None = None) -> tuple[dict[Path, str], list[str]]:
    """The map of the first tool folder, split as build_maps splits it, and each further folder's tools in one map of
    their own, <map folder>/<map stem>/<folder path with _ for />.yaml, which the main map lists under maps: as well. A
    project keeps its own tools in the first folder and its copies of the skill's tools, context/scripts, in another.
    items gives a folder's (script to read, path shown) pairs in place of the files on disk, as setup does for copies
    it has planned but not written yet."""
    first, *others = folders

    def listed(folder: Path) -> list[tuple[Path, str]]:
        return (items or {}).get(folder) or folder_items(root, folder)

    maps, problems = build_maps(root, listed(first), first.relative_to(root).as_posix(), map_path, in_skill)
    added = []
    for folder in others:
        child = map_path.parent / map_path.stem / f"{folder.relative_to(root).as_posix().replace('/', '_')}.yaml"
        if child in maps:
            problems.append(f"{child.relative_to(root).as_posix()}: two tool folders map to the same file; rename one")
            continue
        text, found = build(listed(folder), in_skill)
        maps[child] = child_header(text)
        problems += found
        added.append(child.relative_to(root).as_posix())
    if added:
        lines = maps[map_path].split("\n")
        if lines[2] == "maps:":
            end = 3
            while lines[end].startswith("  - "):
                end += 1
            lines[end:end] = [f"  - {scalar(child)}" for child in added]
        else:
            lines[2:2] = ["maps:", *(f"  - {scalar(child)}" for child in added)]
        maps[map_path] = "\n".join(lines)
    if others:   # regenerating needs every folder the map was built from, or the others' maps are reported as leftovers
        more = ""
        for folder in others:
            rel = folder.relative_to(root).as_posix()
            if set(rel) & set('"$`%!'):
                # Double quotes keep these from bash, PowerShell or cmd only in some of the three.
                problems.append(f"{rel}: the tool folder's name holds one of \" $ ` % !, which no quoting passes the "
                                "same way in bash, PowerShell and cmd; rename the folder")
            more += f" --scripts {shell_word(rel)}"
        maps = {path: text.replace("--scripts <tool folder>", "--scripts <tool folder>" + more, 1)
                for path, text in maps.items()}
    return maps, problems


def check(root: Path, scripts: Path | list[Path], map_path: Path) -> list[str]:
    in_skill = (root / "SKILL.md").is_file()
    maps, problems = build_folders(root, scripts if isinstance(scripts, list) else [scripts], map_path, in_skill)
    if in_skill:
        for text in maps.values():
            for line in text.splitlines():
                if line.startswith("    usage: ") and not (root / line.split(": ", 1)[1].strip('"')).is_file():
                    problems.append(f"usage reference is missing: {line.split(': ', 1)[1]}")
    for path, text in maps.items():
        if not path.is_file():
            problems.append(f"{path.relative_to(root).as_posix()} is missing; run tool_map.py write")
            continue
        current = path.read_bytes().decode("utf-8", errors="replace")
        if current != text:
            old, new = current.splitlines(), text.splitlines()
            where = next((index for index, pair in enumerate(zip(old, new)) if pair[0] != pair[1]), min(len(old), len(new)))
            problems.append(f"{path.relative_to(root).as_posix()} differs from the scripts at line {where + 1}; run tool_map.py write")
    split = map_path.parent / map_path.stem
    if split.is_dir():
        for stray in sorted(split.glob("*.yaml")):
            if stray not in maps:
                problems.append(f"{stray.relative_to(root).as_posix()} maps no current tool folder; recycle it")
    return problems


FIXTURE_TOOL = '''#!/usr/bin/env python3
"""Fixture tool that moves things."""
import argparse
import sys

TOOL_MAP = {"tags": ["implementation"], "lint": "none", "usage": "references/fixture.md", "skill": "fixture-skill", "project": True}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work")
    commands = parser.add_subparsers(dest="command")
    move = commands.add_parser("move")
    move.add_argument("--root", required=True)
    move.add_argument("--apply", action="store_true")
    move.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)
    raise RuntimeError("the probe must stop before this line")


if __name__ == "__main__":
    sys.exit(main())
'''

FIXTURE_WRAPPER = '''"""Fixture lint wrapper."""
import argparse
import sys

TOOL_MAP = {"tags": ["implementation"], "lint": "none", "usage": "references/fixture.md"}


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--lint", action="append", choices=["units", "paths"])
    parser.add_argument("--root")
    parser.parse_args(argv)
    raise RuntimeError("the probe must stop before this line")


if __name__ == "__main__":
    raise SystemExit(main(["--lint", "units", *sys.argv[1:]]))
'''


def write_fixture(root: Path, skill: bool) -> Path:
    scripts = root / "scripts"
    (root / "references").mkdir(parents=True, exist_ok=True)
    scripts.mkdir(parents=True, exist_ok=True)
    (root / "references" / "fixture.md").write_bytes(b"# Fixture\n")
    if skill:
        (root / "SKILL.md").write_bytes(b"---\nname: fixture-skill\n---\n")
    (scripts / "mover.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    (scripts / "lint_wrapper.py").write_bytes(FIXTURE_WRAPPER.encode("utf-8"))
    (scripts / "helper.py").write_bytes(b'"""A library module with no entry point."""\nVALUE = 1\n')
    return scripts


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="tool-map-fixtures-", dir=work))
    results: list[tuple[str, bool, str]] = []

    def expect(code: str, condition: bool, detail: str) -> None:
        results.append((code, condition, detail))

    skill = base / "skill"
    scripts = write_fixture(skill, skill=True)
    map_path = skill / "references" / "tools.yaml"
    text, problems = build(folder_items(skill, scripts), True)
    map_path.write_bytes(text.encode("utf-8"))
    expect("map_built", not problems and "  - name: mover" in text and "  - name: lint_wrapper" in text and "helper" not in text, f"tools with TOOL_MAP are mapped and a library module is not ({problems})")
    expect("map_commands", '      move: "python scripts/mover.py move --root <root> [--apply] <paths>..."' in text and '      self_test: "python scripts/mover.py --self-test --work <work>"' in text, "commands come from the parser with placeholders, and the self-test command is its own entry")
    expect("map_preset_hidden", '      run: "python scripts/lint_wrapper.py [--root <root>]"' in text, "an option the entry point fixes, such as --lint, is left out of the command")
    probe = argparse.ArgumentParser()
    probe.add_argument("--pair", nargs=2, action="append", metavar=("NAME", "PATH"))
    probe.add_argument("--two", nargs=2)
    expect("map_fixed_nargs", arguments(probe, set()) == ["[--pair <name> <path>]...", "[--two <two> <two>]"], "an option taking a fixed number of values shows a placeholder for each")
    probe.add_argument("--clients", nargs="+", choices=["a", "b"])
    expect("map_many_choices", arguments(probe, set())[-1] == "[--clients {a|b}...]",
           "an option taking one or more choices shows repetition inside its brackets")
    queue = argparse.ArgumentParser()
    queue.add_argument("--self-test", action="store_true")
    queue.add_argument("--work", type=Path)
    queue.add_subparsers(dest="command").add_parser("next").add_argument("--work", type=int, required=True, dest="number")
    module = argparse.ArgumentParser()
    module.add_argument("--self-test", action="store_true", required=True)
    module.add_argument("--work", type=Path, required=True)
    expect("map_work_of_a_command", commands(queue, [], "q.py") == {"next": "python q.py next --work <number>",
           "self_test": "python q.py --self-test --work <work>"}, "a command's own --work is shown; the self-test's is left out")
    expect("map_module", commands(module, [], "m.py") == {"self_test": "python m.py --self-test --work <work>"},
           "a module that runs alone only for its self-test gets no other command")
    expect("map_fields", "    tags: [implementation]\n    lint: none\n    usage: references/fixture.md\n" in text, "tags, lint and usage come from TOOL_MAP")
    expect("map_check_clean", not check(skill, scripts, map_path), "a current map has no problems")
    (scripts / "mover.py").write_bytes(FIXTURE_TOOL.replace('move.add_argument("--apply", action="store_true")', 'move.add_argument("--apply", action="store_true")\n    move.add_argument("--task", required=True)').encode("utf-8"))
    expect("map_check_stale", any("differs from the scripts" in item for item in check(skill, scripts, map_path)), "a changed parser makes the map stale")
    (scripts / "tests").mkdir()
    (scripts / "tests" / "test_mover.py").write_bytes(b'"""Tests."""\nif __name__ == "__main__":\n    pass\n')
    expect("map_without_tests", not any("test_mover" in item for item in check(skill, scripts, map_path)), "a test file in a tests folder is no tool")
    (scripts / "orphan.py").write_bytes(b'"""Orphan."""\nif __name__ == "__main__":\n    pass\n')
    expect("map_missing_declaration", any("orphan.py: has an entry point but no TOOL_MAP" in item for item in check(skill, scripts, map_path)), "a script with an entry point and no TOOL_MAP is reported")
    (scripts / "orphan.py").write_bytes(b'"""Orphan."""\nTOOL_MAP = {"tags": ["runtime", "design"], "lint": "lint_x", "usage": ""}\nif __name__ == "__main__":\n    pass\n')
    found = check(skill, scripts, map_path)
    expect("map_bad_fields", all(any(part in item for item in found) for part in ("tags must be", "lint must be", "usage must name", "built no argparse parser")), "out-of-order tags, a bad lint name, an empty usage and a script without a parser are reported")
    (scripts / "orphan.py").unlink()
    (scripts / "mover.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    (scripts / "lints").mkdir()
    (scripts / "lint_wrapper.py").rename(scripts / "lints" / "lint_wrapper.py")
    maps, problems = build_maps(skill, folder_items(skill, scripts), "scripts", map_path, True)
    child = skill / "references" / "tools" / "lints.yaml"
    expect(
        "map_split",
        not problems and set(maps) == {map_path, child} and "maps:\n  - references/tools/lints.yaml\ntools:\n" in maps[map_path]
        and "lint_wrapper" in maps[child] and "lint_wrapper" not in maps[map_path],
        "a subfolder's tools go in their own map, which the main map lists under maps:",
    )
    for path, text in maps.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    clean = check(skill, scripts, map_path)
    (skill / "references" / "tools" / "old.yaml").write_bytes(b"tools: []\n")
    expect("map_split_check", not clean and any("old.yaml maps no current tool folder" in item for item in check(skill, scripts, map_path)), f"split maps check clean ({clean}), and a leftover split map is reported")
    project = base / "project"
    project_scripts = write_fixture(project, skill=False)
    project_text, _ = build(folder_items(project, project_scripts), False)
    expect("map_project_usage", "    usage: fixture-skill/references/fixture.md\n" in project_text and "    usage: references/fixture.md\n" in project_text, "in a project a copied skill tool's usage names its skill, and a project tool's usage stays as declared")
    big = base / "big"
    big_scripts = write_fixture(big, skill=True)
    (big_scripts / "many").mkdir()
    for index in range(7):
        for stem in (f"tool_{index}", f"custom_lint_{index}"):
            (big_scripts / "many" / f"{stem}.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    big_map = big / "references" / "tools.yaml"
    maps, problems = build_maps(big, folder_items(big, big_scripts), "scripts", big_map, True)
    tools_part, lints_part = big / "references" / "tools" / "many.yaml", big / "references" / "tools" / "many_lints.yaml"
    expect(
        "map_split_lints",
        not problems and set(maps) == {big_map, tools_part, lints_part}
        and all(text.count("\n") <= LINE_LIMIT for text in maps.values())
        and "custom_lint_" not in maps[tools_part] and "  - name: tool_" not in maps[lints_part]
        and "maps:\n  - references/tools/many.yaml\n  - references/tools/many_lints.yaml\n" in maps[big_map],
        f"a subfolder whose map would pass {LINE_LIMIT} lines keeps its lints in a map of their own, each under the limit",
    )
    # Still too long without its lints: the tools that name one of those lints, which keep records, get a map too.
    (big_scripts / "kept").mkdir()
    for index in range(8):
        (big_scripts / "kept" / f"rec_{index}.py").write_bytes(
            FIXTURE_TOOL.replace('"lint": "none"', f'"lint": "custom_lint_rec_{index}"').encode("utf-8"))
        (big_scripts / "kept" / f"custom_lint_rec_{index}.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    for index in range(4):
        (big_scripts / "kept" / f"run_{index}.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    maps, problems = build_maps(big, folder_items(big, big_scripts), "scripts", big_map, True)
    kept = {part: big / "references" / "tools" / f"{part}.yaml" for part in ("kept", "kept_records", "kept_lints")}
    expect(
        "map_split_records",
        not problems and set(kept.values()) <= set(maps)
        and all(text.count("\n") <= LINE_LIMIT for text in maps.values())
        and "  - name: rec_" not in maps[kept["kept"]] and "  - name: run_" in maps[kept["kept"]]
        and "  - name: run_" not in maps[kept["kept_records"]] and maps[kept["kept_records"]].count("  - name: rec_") == 8
        and "  - references/tools/kept.yaml\n  - references/tools/kept_records.yaml\n  - references/tools/kept_lints.yaml\n"
        in maps[big_map],
        f"a subfolder still past {LINE_LIMIT} lines without its lints keeps the tools that name those lints in a records map",
    )
    # A file that does not parse, and a lint given as a list, stay reported problems while the records map is chosen.
    (big_scripts / "kept" / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    (big_scripts / "kept" / "listed.py").write_bytes(FIXTURE_TOOL.replace('"lint": "none"', '"lint": []').encode("utf-8"))
    try:
        maps, problems = build_maps(big, folder_items(big, big_scripts), "scripts", big_map, True)
        stopped = None
    except Exception as error:   # noqa: BLE001  what the case checks is that nothing escapes
        maps, problems, stopped = {}, [], error
    (big_scripts / "kept" / "broken.py").unlink()
    (big_scripts / "kept" / "listed.py").unlink()
    expect(
        "map_split_records_keeps_problems",
        stopped is None and any("kept/broken.py" in problem for problem in problems)
        and any("kept/listed.py" in problem for problem in problems),
        f"a file that does not parse and a lint given as a list are reported, not raised ({stopped!r}, {problems})",
    )
    # Too many tools directly in the tool folder: a skill's main map is reported, and a project's is not held to the limit.
    outcomes = {}
    for name, skill_root in (("skill", True), ("project", False)):
        flat = base / f"flat-{name}"
        flat_scripts = write_fixture(flat, skill=skill_root)
        for index in range(12):
            (flat_scripts / f"tool_{index}.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
        flat_maps, flat_problems = build_maps(flat, folder_items(flat, flat_scripts), "scripts", flat / "references" / "tools.yaml", skill_root)
        outcomes[name] = (
            max(text.count("\n") for text in flat_maps.values()),
            [item for item in flat_problems if "passes" in item],
        )
    expect(
        "map_main_limit",
        outcomes["skill"][0] > LINE_LIMIT and outcomes["skill"][1] == [f"references/tools.yaml: passes {LINE_LIMIT} lines; move tools from the tool folder into a subfolder"]
        and outcomes["project"][0] > LINE_LIMIT and not outcomes["project"][1],
        f"a skill's main map past {LINE_LIMIT} lines is reported, and a project's is not ({outcomes})",
    )
    # A project's own tools and its copies of the skill's tools, each folder mapped, the copies in a map of their own.
    two = base / "two-folders"
    own = write_fixture(two, skill=False)
    copies = two / "context" / "scripts"
    copies.mkdir(parents=True)
    (copies / "copied_tool.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    two_map = two / "context" / "TOOLS.yaml"
    maps, problems = build_folders(two, [own, copies], two_map, False)
    copied_map = two / "context" / "TOOLS" / "context_scripts.yaml"
    for path, text in maps.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    clean = check(two, [own, copies], two_map)
    one_folder = check(two, own, two_map)
    expect(
        "map_two_folders",
        not problems and set(maps) == {two_map, copied_map} and "maps:\n  - context/TOOLS/context_scripts.yaml\ntools:\n" in maps[two_map]
        and "path: context/scripts/copied_tool.py" in maps[copied_map] and "copied_tool" not in maps[two_map]
        and not clean and any("context_scripts.yaml maps no current tool folder" in item for item in one_folder)
        and all("--scripts <tool folder> --scripts context/scripts --out" in text for text in maps.values()),
        f"a second tool folder gets a map of its own, listed in the main map; checking both folders is clean, and "
        f"checking the first alone reports the second's map ({problems}, {clean}, {one_folder})",
    )
    # A second tool folder whose name holds a space is one quoted word in the rerun command; a $ is reported.
    spaced = two / "context" / "my scripts"
    spaced.mkdir(parents=True)
    (spaced / "spaced_tool.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    spaced_maps, spaced_problems = build_folders(two, [own, spaced], two_map, False)
    dollar = two / "context" / "$scripts"
    dollar.mkdir(parents=True)
    (dollar / "dollar_tool.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    _, dollar_problems = build_folders(two, [own, dollar], two_map, False)
    expect(
        "map_folder_path_quoted",
        not spaced_problems and all('--scripts <tool folder> --scripts "context/my scripts" --out' in text
                                    for text in spaced_maps.values())
        and any("$scripts: the tool folder's name holds" in item for item in dollar_problems),
        f"a folder name with a space is quoted in the rerun command, one with $ is reported "
        f"({spaced_problems}, {dollar_problems})",
    )
    for code, condition, detail in results:
        print(f"{'PASSED' if condition else 'FAILED':8} {code}: {detail}")
    failed = sum(1 for _, condition, _ in results if not condition)
    print(f"SUMMARY passed={len(results) - failed} failed={failed} skipped=0 not-run=0")
    return 1 if failed else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample scripts")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    commands = parser.add_subparsers(dest="command")
    write = commands.add_parser("write", help="write the tool map")
    write.add_argument("--root", type=Path, required=True, help="the skill or project root that map paths are relative to")
    write.add_argument("--scripts", type=Path, required=True, action="append", help="the tool folder, relative to --root "
                       "unless absolute; repeat it for another folder, such as a project's context/scripts")
    write.add_argument("--out", type=Path, required=True, help="the map file, relative to --root unless absolute")
    return parser.parse_args(argv)


def resolve(root: Path, value: Path) -> Path:
    return Path(os.path.abspath(value if value.is_absolute() else root / value))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        if args.work is None:
            print("REFUSED  --self-test needs --work")
            return 2
        return run_self_test(args.work)
    if args.command != "write":
        print("REFUSED  name a command: write")
        return 2
    root = Path(os.path.abspath(args.root))
    folders, out = [resolve(root, value) for value in args.scripts], resolve(root, args.out)
    for scripts in folders:
        if not scripts.is_dir():
            print(f"REFUSED  {scripts} is not a folder")
            return 2
    maps, problems = build_folders(root, folders, out, (root / "SKILL.md").is_file())
    for problem in problems:
        print(f"FAILED   tool_map: {problem}")
    if problems:
        print("SUMMARY  nothing written; fix the problems first")
        return 1
    for path, text in maps.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        print(f"WROTE    {path} ({text.count('  - name: ')} tools)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
