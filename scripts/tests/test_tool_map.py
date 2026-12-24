#!/usr/bin/env python3
"""Tests for scripts/tool_map.py."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("tool_map.py")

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
    text, problems = S.build(S.folder_items(skill, scripts), True)
    map_path.write_bytes(text.encode("utf-8"))
    expect("map_built", not problems and "  - name: mover" in text and "  - name: lint_wrapper" in text and "helper" not in text, f"tools with TOOL_MAP are mapped and a library module is not ({problems})")
    expect("map_commands", '      move: "python scripts/mover.py move --root <root> [--apply] <paths>..."' in text and '      self_test: "python scripts/mover.py --self-test --work <work>"' in text, "commands come from the parser with placeholders, and the self-test command is its own entry")
    expect("map_preset_hidden", '      run: "python scripts/lint_wrapper.py [--root <root>]"' in text, "an option the entry point fixes, such as --lint, is left out of the command")
    probe = argparse.ArgumentParser()
    probe.add_argument("--pair", nargs=2, action="append", metavar=("NAME", "PATH"))
    probe.add_argument("--two", nargs=2)
    expect("map_fixed_nargs", S.arguments(probe, set()) == ["[--pair <name> <path>]...", "[--two <two> <two>]"], "an option taking a fixed number of values shows a placeholder for each")
    probe.add_argument("--clients", nargs="+", choices=["a", "b"])
    expect("map_many_choices", S.arguments(probe, set())[-1] == "[--clients {a|b}...]",
           "an option taking one or more choices shows repetition inside its brackets")
    queue = argparse.ArgumentParser()
    queue.add_argument("--self-test", action="store_true")
    queue.add_argument("--work", type=Path)
    queue.add_subparsers(dest="command").add_parser("next").add_argument("--work", type=int, required=True, dest="number")
    expect("map_work_of_a_command", S.commands(queue, [], "q.py") == {"next": "python q.py next --work <number>",
           "self_test": "python q.py --self-test --work <work>"}, "a command's own --work is shown; the self-test's is left out")
    expect("map_fields", "    tags: [implementation]\n    lint: none\n    usage: references/fixture.md\n" in text, "tags, lint and usage come from TOOL_MAP")
    expect("map_check_clean", not S.check(skill, scripts, map_path), "a current map has no problems")
    (scripts / "tests").mkdir()
    (scripts / "tests" / "test_mover.py").write_bytes(b"if __name__ == \"__main__\":\n    raise SystemExit(0)\n")
    module = scripts / "imported.py"
    module.write_bytes(FIXTURE_TOOL[:FIXTURE_TOOL.index("if __name__")].encode("utf-8"))
    expect("map_no_tool", S.declaration(module)[0] is not None and not S.check(skill, scripts, map_path),
           "a test file and a module without an entry point are not in the map")
    module.unlink()
    (scripts / "mover.py").write_bytes(FIXTURE_TOOL.replace('move.add_argument("--apply", action="store_true")', 'move.add_argument("--apply", action="store_true")\n    move.add_argument("--task", required=True)').encode("utf-8"))
    expect("map_check_stale", any("differs from the scripts" in item for item in S.check(skill, scripts, map_path)), "a changed parser makes the map stale")
    (scripts / "orphan.py").write_bytes(b'"""Orphan."""\nif __name__ == "__main__":\n    pass\n')
    expect("map_missing_declaration", any("orphan.py: has an entry point but no TOOL_MAP" in item for item in S.check(skill, scripts, map_path)), "a script with an entry point and no TOOL_MAP is reported")
    (scripts / "orphan.py").write_bytes(b'"""Orphan."""\nTOOL_MAP = {"tags": ["runtime", "design"], "lint": "lint_x", "usage": ""}\nif __name__ == "__main__":\n    pass\n')
    found = S.check(skill, scripts, map_path)
    expect("map_bad_fields", all(any(part in item for item in found) for part in ("tags must be", "lint must be", "usage must name", "built no argparse parser")), "out-of-order tags, a bad lint name, an empty usage and a script without a parser are reported")
    (scripts / "orphan.py").unlink()
    (scripts / "mover.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    (scripts / "lints").mkdir()
    (scripts / "lint_wrapper.py").rename(scripts / "lints" / "lint_wrapper.py")
    maps, problems = S.build_maps(skill, S.folder_items(skill, scripts), "scripts", map_path, True)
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
    clean = S.check(skill, scripts, map_path)
    (skill / "references" / "tools" / "old.yaml").write_bytes(b"tools: []\n")
    expect("map_split_check", not clean and any("old.yaml maps no current tool folder" in item for item in S.check(skill, scripts, map_path)), f"split maps check clean ({clean}), and a leftover split map is reported")
    project = base / "project"
    project_scripts = write_fixture(project, skill=False)
    project_text, _ = S.build(S.folder_items(project, project_scripts), False)
    expect("map_project_usage", "    usage: fixture-skill/references/fixture.md\n" in project_text and "    usage: references/fixture.md\n" in project_text, "in a project a copied skill tool's usage names its skill, and a project tool's usage stays as declared")
    big = base / "big"
    big_scripts = write_fixture(big, skill=True)
    (big_scripts / "many").mkdir()
    for index in range(7):
        for stem in (f"tool_{index}", f"custom_lint_{index}"):
            (big_scripts / "many" / f"{stem}.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    big_map = big / "references" / "tools.yaml"
    maps, problems = S.build_maps(big, S.folder_items(big, big_scripts), "scripts", big_map, True)
    tools_part, lints_part = big / "references" / "tools" / "many.yaml", big / "references" / "tools" / "many_lints.yaml"
    expect(
        "map_split_lints",
        not problems and set(maps) == {big_map, tools_part, lints_part}
        and all(text.count("\n") <= S.LINE_LIMIT for text in maps.values())
        and "custom_lint_" not in maps[tools_part] and "  - name: tool_" not in maps[lints_part]
        and "maps:\n  - references/tools/many.yaml\n  - references/tools/many_lints.yaml\n" in maps[big_map],
        f"a subfolder whose map would pass {S.LINE_LIMIT} lines keeps its lints in a map of their own, each under the limit",
    )
    # Still too long without its lints: the tools that name one of those lints, which keep records, get a map too.
    (big_scripts / "kept").mkdir()
    for index in range(8):
        (big_scripts / "kept" / f"rec_{index}.py").write_bytes(
            FIXTURE_TOOL.replace('"lint": "none"', f'"lint": "custom_lint_rec_{index}"').encode("utf-8"))
        (big_scripts / "kept" / f"custom_lint_rec_{index}.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    for index in range(4):
        (big_scripts / "kept" / f"run_{index}.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    maps, problems = S.build_maps(big, S.folder_items(big, big_scripts), "scripts", big_map, True)
    kept = {part: big / "references" / "tools" / f"{part}.yaml" for part in ("kept", "kept_records", "kept_lints")}
    expect(
        "map_split_records",
        not problems and set(kept.values()) <= set(maps)
        and all(text.count("\n") <= S.LINE_LIMIT for text in maps.values())
        and "  - name: rec_" not in maps[kept["kept"]] and "  - name: run_" in maps[kept["kept"]]
        and "  - name: run_" not in maps[kept["kept_records"]] and maps[kept["kept_records"]].count("  - name: rec_") == 8
        and "  - references/tools/kept.yaml\n  - references/tools/kept_records.yaml\n  - references/tools/kept_lints.yaml\n"
        in maps[big_map],
        f"a subfolder still past {S.LINE_LIMIT} lines without its lints keeps the tools that name those lints in a records map",
    )
    # A file that does not parse, and a lint given as a list, stay reported problems while the records map is chosen.
    (big_scripts / "kept" / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    (big_scripts / "kept" / "listed.py").write_bytes(FIXTURE_TOOL.replace('"lint": "none"', '"lint": []').encode("utf-8"))
    try:
        maps, problems = S.build_maps(big, S.folder_items(big, big_scripts), "scripts", big_map, True)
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
        flat_maps, flat_problems = S.build_maps(flat, S.folder_items(flat, flat_scripts), "scripts", flat / "references" / "tools.yaml", skill_root)
        outcomes[name] = (
            max(text.count("\n") for text in flat_maps.values()),
            [item for item in flat_problems if "passes" in item],
        )
    expect(
        "map_main_limit",
        outcomes["skill"][0] > S.LINE_LIMIT and outcomes["skill"][1] == [f"references/tools.yaml: passes {S.LINE_LIMIT} lines; move tools from the tool folder into a subfolder"]
        and outcomes["project"][0] > S.LINE_LIMIT and not outcomes["project"][1],
        f"a skill's main map past {S.LINE_LIMIT} lines is reported, and a project's is not ({outcomes})",
    )
    # A project's own tools and its copies of the skill's tools, each folder mapped, the copies in a map of their own.
    two = base / "two-folders"
    own = write_fixture(two, skill=False)
    copies = two / "context" / "scripts"
    copies.mkdir(parents=True)
    (copies / "copied_tool.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    two_map = two / "context" / "TOOLS.yaml"
    maps, problems = S.build_folders(two, [own, copies], two_map, False)
    copied_map = two / "context" / "TOOLS" / "context_scripts.yaml"
    for path, text in maps.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    clean = S.check(two, [own, copies], two_map)
    one_folder = S.check(two, own, two_map)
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
    spaced_maps, spaced_problems = S.build_folders(two, [own, spaced], two_map, False)
    dollar = two / "context" / "$scripts"
    dollar.mkdir(parents=True)
    (dollar / "dollar_tool.py").write_bytes(FIXTURE_TOOL.encode("utf-8"))
    _, dollar_problems = S.build_folders(two, [own, dollar], two_map, False)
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


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
