#!/usr/bin/env python3
"""Tests for scripts/lints/custom_lint_recycle.py."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("lints/custom_lint_recycle.py")


def run_self_test(work: Path) -> int:
    work = S.recycle.absolute(work)
    work.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="recycle-lint-fixtures-", dir=work))
    results: list[tuple[str, bool, str]] = []
    quiet = lambda _line: None

    def expect(code: str, condition: bool, detail: str) -> None:
        results.append((code, condition, detail))

    def run(root: Path) -> tuple[int, list[str]]:
        lines: list[str] = []
        status = S.lint({S.key(root.name): root}, root / "work", {S.key(item) for item in S.CREDENTIAL_FOLDERS}, lines.append)
        return status, lines

    root = base / "Project"
    (root / "docs").mkdir(parents=True)
    (root / "cert").mkdir()
    (root / "work" / "202611250000_cleanup").mkdir(parents=True)
    (root / "old.md").write_bytes(b"# Old\n")
    (root / "tools").mkdir()
    (root / "tools" / "gen.py").write_bytes(b"print('x')\n")
    (root / "README.md").write_bytes(b"# Project\n\nSee [old](old.md) and run tools/gen.py.\n")
    (root / "docs" / "guide.md").write_bytes(b"# Guide\n\nThe [old page](../old.md#top) is linked from here.\n")
    (root / "cert" / "notes.md").write_bytes(b"old.md\n")
    (root / "work" / "202611250000_cleanup" / "checkpoint.md").write_bytes(b"Recycled old.md and tools/gen.py.\n")
    (root / "docs" / "folder.md").write_bytes(b"An unrelated docs/old.md mention and old.mdx file.\n")
    task = root / "work" / "202611250000_cleanup"
    status, _ = run(root)
    expect("lint_nothing_recycled", status == 0, "a project with no recycle folder has no problems")
    moved = S.recycle.run_move(root, task, [root / "old.md", root / "tools" / "gen.py"], apply=True, out=quiet)
    status, lines = run(root)
    routes = [line for line in lines if "recycle_route" in line]
    expect("lint_moved", moved == 0, "the fixture files were recycled")
    expect("lint_text_path", any("README.md:3" in line and "old.md" in line for line in routes) and any("README.md:3" in line and "tools/gen.py" in line for line in routes), "a path left in the text is reported")
    expect("lint_markdown_link", any("guide.md:3" in line for line in routes), "a Markdown link that resolves to a recycled file is reported")
    expect("lint_no_credentials", not any("cert" in line for line in routes), "a folder of credentials is never read")
    expect("lint_no_work_root", not any("checkpoint.md" in line for line in routes), "the work root, where checkpoints name recycled files, is not scanned")
    expect("lint_token_bounds", not any("folder.md" in line for line in routes), "another path or a longer name that contains the recycled path is not reported")
    expect("lint_routes_fail", status == 1 and len(routes) == 3, f"three stale mentions fail the lint ({len(routes)} reported)")
    (root / "README.md").write_bytes(b"# Project\n")
    (root / "docs" / "guide.md").write_bytes(b"# Guide\n")
    status, lines = run(root)
    expect("lint_clean", status == 0 and lines[-1].endswith("problems=0"), "updated routes leave no problems")
    (root / "README.md").write_bytes(b"# Project\n\nSee old.md.\n")
    (root / "old.md").write_bytes(b"# New old\n")
    status, _ = run(root)
    expect("lint_restored", status == 0, "a path that exists again at its original place is not reported")
    (root / "old.md").unlink()
    (root / "README.md").write_bytes(b"# Project\n")
    (task / "recycle" / "Project" / "old.md").write_bytes(b"changed\n")
    status, lines = run(root)
    expect("lint_hash", status == 1 and any("recycle_hash" in line and "changed since it was recycled" in line for line in lines), "a recycled file that changed is reported through recycle.py's check")
    for code, condition, detail in results:
        print(f"{'PASSED' if condition else 'FAILED':8} {code}: {detail}")
    failed = sum(1 for _, condition, _ in results if not condition)
    print(f"SUMMARY passed={len(results) - failed} failed={failed} skipped=0 not-run=0")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
