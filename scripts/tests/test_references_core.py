#!/usr/bin/env python3
"""Tests for scripts/reference_lints/references_core.py."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("reference_lints/references_core.py")

PAGE = (
    "# {title}\n\n"
    "{subject} is documented here for the project's own version, so later sessions read this page instead of fetching it"
    " again. The page keeps the upstream wording for each option it lists. Each option names its type and its default."
    " An example follows the options, and the attribution closes the page.\n\n"
    "```python\nvalue = {name}(\"setting\")\nprint(value)\n```\n\n"
    "Source: https://example.org/{name}, version 1.2, retrieved 2026-11-25, license CC BY 4.0.\n"
)


def clean_tree() -> dict[str, bytes]:
    pages = {
        "references/INDEX.md": (
            "# Project references\n\n"
            "Outside technical documentation for the languages, libraries and formats this project uses, kept at the versions it pins.\n\n"
            "- Open when writing or reviewing the project's Python code, its type hints or its package build. [Python](python/INDEX.md)\n"
            "- Open when reading or changing the project's TOML configuration files and their value types. [TOML](toml.md)\n"
            "- Open when searching every kept page by topic name or keyword. [Topic catalog](topics.json)\n"
        ),
        "references/python/INDEX.md": (
            "# Python\n\n"
            "Python documentation for the interpreter version the project pins, grouped by the task it serves.\n\n"
            "- Open when annotating functions, classes and variables and checking those annotations. [Type hints](type-hints.md)\n"
            "- Open when building, versioning or publishing the package from its pyproject file. [Packaging](packaging.md)\n"
            "- Open when choosing how the project's scripts read files, paths and environment settings. [File access](file-access.md)\n"
        ),
        "references/python/type-hints.md": PAGE.format(title="Type hints", subject="Annotation syntax", name="annotate"),
        "references/python/packaging.md": PAGE.format(title="Packaging", subject="The package build", name="build"),
        "references/python/file-access.md": PAGE.format(title="File access", subject="Path handling", name="open_path"),
        "references/toml.md": PAGE.format(title="TOML", subject="The configuration format", name="parse_toml"),
    }
    catalog = {"schema_version": 1, "owner": ".", "topics": [
        {"topic": "Python", "file": "references/python/INDEX.md", "summary": "Open when writing or reviewing the project's Python code.", "keywords": ["python"]},
        {"topic": "Type hints", "file": "references/python/type-hints.md", "summary": "Open when annotating Python code with types.", "keywords": ["typing"]},
        {"topic": "Packaging", "file": "references/python/packaging.md", "summary": "Open when building the Python package.", "keywords": ["pyproject"]},
        {"topic": "File access", "file": "references/python/file-access.md", "summary": "Open when reading files and paths from Python.", "keywords": ["pathlib"]},
        {"topic": "TOML", "file": "references/toml.md", "summary": "Open when reading or writing TOML configuration.", "keywords": ["toml"]},
    ]}
    files = {path: text.encode("utf-8") for path, text in pages.items()}
    files["references/topics.json"] = (json.dumps(catalog, indent=2) + "\n").encode("utf-8")
    return files


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="reference-lints-", dir=work))
    root = temporary / "project"
    root.mkdir()
    results: list[tuple[str, bool, str]] = []

    def failing(files: dict[str, bytes], empty: set[str] | None = None, dispositions: list | None = None) -> set[tuple[str, str]]:
        result = S.evaluate(root, files, empty or set(), "references", dispositions)
        return {(item["lint"], item["code"]) for item in result["findings"] if item["kind"] in S.FAILING}

    def expect(name: str, change, wanted: tuple[str, str]) -> None:
        files = clean_tree()
        change(files)
        observed = failing(files)
        ok = wanted in observed
        results.append((name, ok, f"custom_lint_{wanted[0]} reports {wanted[1]}" if ok else f"expected {wanted}, observed {sorted(observed)}"))

    def edit(path: str, old: str, new: str):
        def change(files: dict[str, bytes]) -> None:
            text = files[path].decode("utf-8")
            assert old in text, (path, old)
            files[path] = text.replace(old, new, 1).encode("utf-8")
        return change

    try:
        observed = failing(clean_tree())
        results.append(("clean_tree", not observed, "a correct tree passes every lint" if not observed else f"observed {sorted(observed)}"))
        long_name = "references/python/" + "a" * 62 + ".md"
        expect("filename_limit", lambda f: f.update({long_name: f.pop("references/python/packaging.md")}), ("paths", "filename_limit"))
        expect("repeated_ancestor", lambda f: f.update({"references/python/pythons/typing.md": f["references/python/type-hints.md"]}), ("paths", "repeated_ancestor"))
        expect("case_collision", lambda f: f.update({"references/python/Type-hints.md": f["references/python/type-hints.md"]}), ("paths", "case_collision"))
        expect("suspect_name", lambda f: f.update({"references/python/packaging-2.md": f["references/python/packaging.md"]}), ("paths", "suspect_ordinal_or_hash_name"))
        coded = not S.suspect_name("references/python/http-error-404.md") and S.suspect_name("references/python/status-306.md")
        results.append(("approved_code_number", coded, "an HTTP status code may end a name; an unused code may not" if coded else "approved code numbers are not applied"))
        expect("line_limit", edit("references/toml.md", "# TOML\n", "# TOML\n" + "\nA line of upstream wording.\n" * 60), ("units", "reference_line_limit"))
        expect("crlf", edit("references/toml.md", "# TOML\n", "# TOML\r\n"), ("units", "lf_utf8_required"))
        expect("byte_order_mark", lambda f: f.update({"references/toml.md": b"\xef\xbb\xbf" + f["references/toml.md"]}), ("units", "lf_utf8_required"))
        expect("unclosed_fence", edit("references/toml.md", "print(value)\n```\n", "print(value)\n"), ("units", "unclosed_fence"))
        expect("heading_only", lambda f: f.update({"references/python/file-access.md": b"# File access\n\n## Paths\n"}), ("units", "heading_only_fragment"))
        expect("multiple_titles", edit("references/toml.md", "Source:", "# Another title\n\nSource:"), ("units", "multiple_titles"))
        expect("duplicate_trigger", edit("references/python/INDEX.md", "Open when choosing how the project's scripts read files, paths and environment settings.", "Open when building, versioning or publishing the package from its pyproject file."), ("routes", "duplicate_route_trigger"))
        expect("duplicate_target", edit("references/python/INDEX.md", "[File access](file-access.md)", "[File access](packaging.md)"), ("routes", "duplicate_route_target"))
        expect("route_rendering", edit("references/python/INDEX.md", "- Open when annotating", "<a id=\"types\"></a> - Open when annotating"), ("routes", "route_line_rendering"))
        expect("missing_target", edit("references/python/INDEX.md", "(file-access.md)", "(file-reading.md)"), ("routes", "local_link"))
        expect("missing_fragment", edit("references/python/INDEX.md", "(file-access.md)", "(file-access.md#nowhere)"), ("routes", "missing_fragment"))
        expect("unreachable", lambda f: f.update({"references/python/orphan.md": f["references/python/type-hints.md"]}), ("routes", "unreachable_reference"))
        expect("missing_index", lambda f: f.pop("references/INDEX.md"), ("routes", "missing_index"))
        expect("pass_through", lambda f: f.update({"references/python/INDEX.md": b"# Python\n\n- Open when annotating Python functions, classes and variables. [Type hints](type-hints.md)\n"}), ("routes", "pass_through_router"))
        expect("catalog_trigger", edit("references/topics.json", "\"Open when building the Python package.\"", "\"Building the Python package.\""), ("catalog", "catalog"))
        expect("catalog_duplicate", edit("references/topics.json", "\"Open when building the Python package.\"", "\"Open when annotating Python code with types.\""), ("catalog", "duplicate_route_trigger"))

        def selector(files: dict[str, bytes]) -> None:
            files["references/languages.md"] = b"# Reference language selection\n\nOpen when you need a language version of references other than English. No translations exist yet; every page is in English.\n"
        expect("catalog_selector", selector, ("catalog", "catalog"))
        expect("selector_anywhere", lambda f: f.update({"references/python/languages.md": b"# Reference language selection\n\nEvery page is in English.\n"}), ("routes", "language_selector"))
        mojibake = "".join(map(chr, (0xE2, 0x20AC, 0x2122)))
        expect("encoding_damage", edit("references/toml.md", "The page keeps", f"The page{mojibake}s keeps"), ("extraction", "encoding_damage"))
        expect("em_dash", edit("references/toml.md", "The page keeps", f"The page {chr(0x2014)} keeps"), ("wording", "em_dash"))

        def waived() -> str:
            files = clean_tree()
            files["references/python/packaging-2.md"] = files["references/python/packaging.md"]
            files["references/python/INDEX.md"] += b"- Open when comparing the second packaging page with the first. [Packaging, second page](packaging-2.md)\n"
            entry = {"path": "references/python/packaging-2.md", "code": "suspect_ordinal_or_hash_name",
                     "sha256": S.digest(files["references/python/packaging-2.md"]), "reason": "a reviewed second edition page"}
            assert ("paths", "suspect_ordinal_or_hash_name") not in failing(files, dispositions=[entry])
            try:
                failing(files, dispositions=[{**entry, "code": "reference_line_limit"}])
            except S.Refusal:
                return "a reviewed disposition waives a suspect name; a hard limit cannot be waived"
            raise AssertionError("a hard limit was waived")

        def external_link() -> str:
            (root / "docs").mkdir(exist_ok=True)
            (root / "docs" / "FEATURES.md").write_text("# Features\n", encoding="utf-8", newline="\n")
            files = clean_tree()
            files["references/toml.md"] += b"\nThe project's own use is in [the features index](../docs/FEATURES.md).\n"
            assert ("routes", "local_link") not in failing(files)
            files["references/toml.md"] += b"\nAnd [a missing page](../docs/MISSING.md).\n"
            assert ("routes", "local_link") in failing(files)
            return "a link to an existing project document outside references/ resolves; a missing one fails"

        def disk_and_cli() -> str:
            for path, data in clean_tree().items():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            loaded_root, files, empty = S.load_references(root, "references")
            assert set(files) == set(clean_tree()) and not empty
            script = S.HERE / "custom_lint_routes.py"
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            ok = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--project-root", str(root)],
                                capture_output=True, text=True, env=env, creationflags=flags)
            assert ok.returncode == 0 and "SUMMARY  custom_lint_routes failed=0" in ok.stdout, ok.stdout + ok.stderr
            (root / "references" / "python" / "orphan.md").write_bytes(clean_tree()["references/toml.md"])
            bad = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--project-root", str(root)],
                                 capture_output=True, text=True, env=env, creationflags=flags)
            assert bad.returncode == 1 and "unreachable_reference" in bad.stdout, bad.stdout + bad.stderr
            missing = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", str(script), "--project-root", str(temporary / "none")],
                                     capture_output=True, text=True, env=env, creationflags=flags)
            assert missing.returncode == 2, missing.stdout + missing.stderr
            return "loads a tree from disk; the routes lint exits 0 clean, 1 with a finding and 2 without a references folder"

        def link_refused() -> str:
            outside = temporary / "outside"
            outside.mkdir()
            link = root / "references" / "linked"
            try:
                if os.name == "nt":
                    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True,
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
                else:
                    link.symlink_to(outside, target_is_directory=True)
                    made = True
            except OSError:
                made = False
            if not made:
                return "SKIPPED: this platform could not create a junction or symlink without privilege"
            try:
                S.load_references(root, "references")
            except S.Refusal:
                return "a junction or symlink inside references/ is refused"
            finally:
                os.rmdir(link) if os.name == "nt" else link.unlink()
            raise AssertionError("a linked folder was loaded")

        def drift_check() -> str:
            copy_root = temporary / "drift"
            shutil.copytree(S.HERE, copy_root / "reference_lints", ignore=shutil.ignore_patterns("__pycache__"))
            upstream = temporary / "skill-drafting"
            sources = json.loads((S.HERE / "SOURCES.json").read_text(encoding="utf-8"))
            for item in sources["copied"]:
                target = upstream / item["from"]
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(S.HERE / item["file"], target)
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            command = [sys.executable, "-X", "utf8", "-I", "-B", str(copy_root / "reference_lints" / "references_core.py"), "--drift"]
            local = subprocess.run(command, capture_output=True, text=True, env=env, creationflags=flags)
            assert local.returncode == 0, local.stdout + local.stderr
            first = sources["copied"][0]
            (upstream / first["from"]).write_bytes((upstream / first["from"]).read_bytes() + b"\n")
            changed = subprocess.run(command + ["--skill-drafting", str(upstream)], capture_output=True, text=True, env=env, creationflags=flags)
            assert changed.returncode == 1 and "upstream_changed" in changed.stdout, changed.stdout
            (copy_root / "reference_lints" / first["file"]).write_bytes(b"# edited\n")
            edited = subprocess.run(command, capture_output=True, text=True, env=env, creationflags=flags)
            assert edited.returncode == 1 and "copy_changed" in edited.stdout, edited.stdout
            return "reports an edited copy and a changed skill-drafting source"

        def skill_router_check() -> str:
            files = clean_tree()
            files.pop("references/INDEX.md")
            assert ("routes", "missing_index") in failing(files), "a project folder without INDEX.md passed"
            (root / S.ROUTER).write_text(
                "---\nname: sample-skill\ndescription: Use when testing the route lint on a skill.\n---\n\n# Sample skill\n\n"
                "- Open when writing or reviewing the project's Python code. [Python](references/python/INDEX.md)\n"
                "- Open when reading or changing the TOML configuration files. [TOML](references/toml.md)\n"
                "- Open when searching every kept page by topic name or keyword. [Topic catalog](references/topics.json)\n",
                encoding="utf-8", newline="\n")
            try:
                observed = failing(files)
                assert not observed, f"a skill routed from SKILL.md failed: {sorted(observed)}"
                files["references/python/orphan.md"] = files["references/python/type-hints.md"]
                result = S.evaluate(root, files, set(), "references")
                assert any(item["code"] == "unreachable_reference" and "SKILL.md" in str(item.get("detail", ""))
                           for item in result["findings"]), "a page SKILL.md does not reach was not reported"
            finally:
                (root / S.ROUTER).unlink()
            return "a project folder without INDEX.md fails; a skill's folder routes from SKILL.md, and a page it does not reach is reported"

        for name, test in (("dispositions", waived), ("outside_link", external_link), ("skill_router", skill_router_check),
                           ("disk_and_cli", disk_and_cli), ("link_refused", link_refused), ("drift", drift_check)):
            try:
                detail = test()
                results.append((name, True, detail))
            except Exception as exc:  # each check reports on its own
                results.append((name, False, f"{type(exc).__name__}: {exc}"))
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    for name, passed, detail in results:
        label = "SKIPPED" if passed and detail.startswith("SKIPPED") else ("PASSED" if passed else "FAILED")
        print(f"{label:8} {name}: {detail}")
    failed = sum(not passed for _, passed, _ in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
