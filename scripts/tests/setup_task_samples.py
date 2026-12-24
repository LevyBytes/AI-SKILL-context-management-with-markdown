"""Sample projects and checks that the tests of the setup tasks share."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("setup_tasks/setup_parts.py")


class Expect:
    """Collects a self-test's results; call it with a code, whether it held, and what was checked."""

    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def __call__(self, code: str, condition: bool, detail: str) -> None:
        self.results.append((code, bool(condition), detail))


def run_self_test(work: Path, body: Callable[[Path, Expect], None]) -> int:
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="setup-task-", dir=work))
    expect = Expect()
    try:
        body(temporary, expect)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    for code, condition, detail in expect.results:
        print(f"{'PASSED' if condition else 'FAILED':8} {code}: {detail}")
    failed = sum(not condition for _, condition, _ in expect.results)
    print(f"SUMMARY passed={len(expect.results) - failed} failed={failed}")
    return 1 if failed else 0


def sample_project(folder: Path, settings: dict[str, Any] | None = None) -> Path:
    """A project folder whose workspace file holds one unrelated setting that every task must keep."""
    root = folder / "Sample"
    path = root / S.DEFAULT_WORKSPACE
    path.parent.mkdir(parents=True)
    path.write_bytes(S.I.json_bytes({"folders": [{"name": "Sample", "path": ".."}],
                                   "settings": {"editor.rulers": [120], **(settings or {})}}))
    return root


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def files(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def attempt(build: Callable[[Path, argparse.Namespace], Any], root: Path, args: argparse.Namespace,
            apply: bool = True) -> tuple[int, list[str]]:
    lines: list[str] = []
    return S.run(lambda: build(root, args), apply, lines.append), lines


def check_task(expect: Expect, build: Callable[[Path, argparse.Namespace], Any], root: Path, args: argparse.Namespace,
               changed: set[str]) -> None:
    """What every task promises: a dry run writes nothing, --apply writes only the task's files, a second run nothing."""
    before = files(root)
    status, _ = attempt(build, root, args, apply=False)
    expect("dry_run", status == 0 and files(root) == before, f"a dry run writes nothing (exit {status})")
    status, lines = attempt(build, root, args)
    after = files(root)
    touched = {name for name in after if after[name] != before.get(name)}
    expect("apply", status == 0 and touched == changed and set(before) <= set(after),
           f"--apply writes only the task's files ({status}, {sorted(touched)}, {lines[-1:]})")
    status, lines = attempt(build, root, args)
    expect("second_run", status == 0 and files(root) == after, f"a second run changes nothing (exit {status})")
