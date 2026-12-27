"""Load a script to test, give its test a folder of its own, and run its checks.

A test file runs on its own, python scripts/tests/test_<script>.py, or with the others through scripts/testing/self_tests.py. It
writes only in the folder that the temp variable of the environment names, never in the skill, and does not run without one.
"""

from __future__ import annotations

import contextlib
import datetime
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from types import ModuleType
from unittest import mock

sys.dont_write_bytecode = True   # keep the skill folder free of __pycache__
SCRIPTS = Path(__file__).resolve().parent.parent
TEMP_VARIABLES = ("TMPDIR", "TEMP", "TMP")   # in the order Python's tempfile reads them


def load(relative: str) -> ModuleType:
    """The script as a module, loaded once: its path is relative to scripts/, and its folder is searched for what it imports."""
    path = SCRIPTS / relative
    name = path.stem.replace("-", "_")
    loaded = sys.modules.get(name)
    if loaded is not None and Path(getattr(loaded, "__file__", None) or "").resolve() == path:
        return loaded
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} is missing")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def temp_folder() -> tuple[Path | None, str]:
    """The folder that the environment names for temporary files, or None and why no test can run."""
    given = next((name for name in TEMP_VARIABLES if os.environ.get(name)), None)
    if given is None:
        return None, "set TMPDIR, TEMP or TMP to the folder for temporary files, which the tests write in"
    folder = Path(os.path.realpath(os.environ[given]))
    if not folder.is_dir():
        return None, f"{given} names {folder}, which is not a folder"
    if any((place / "SKILL.md").is_file() for place in (folder, *folder.parents)):
        return None, f"{given} names {folder}, inside a skill; tests write nothing there"
    return folder, ""


class Checks:
    """The checks of one test file. A check returns True, or None when this computer cannot run it."""

    def __init__(self) -> None:
        self.checks: list = []

    def __call__(self, code: str, detail: str):
        def register(func):
            self.checks.append((code, detail, func))
            return func
        return register

    def main(self) -> int:
        """Run every check in a folder of its own, removed afterwards; the exit code is 2 when nothing ran."""
        for stream in (sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(encoding="utf-8")
        temp, why = temp_folder()
        if temp is None:
            print(f"WARNING  no test ran: {why}")
            return 2
        counts = {"PASSED": 0, "FAILED": 0, "SKIPPED": 0}
        # Another program can hold a sample file open for a moment, which says nothing about the script.
        with tempfile.TemporaryDirectory(prefix="test-", dir=temp, ignore_cleanup_errors=True) as folder:
            for code, detail, func in self.checks:
                place, note = Path(os.path.realpath(folder)) / code, ""
                place.mkdir()
                try:
                    done = func(place)
                except Exception:
                    done, note = False, "\n" + traceback.format_exc()
                result = "SKIPPED" if done is None else "PASSED" if done is True else "FAILED"
                counts[result] += 1
                print(f"{result:8} {code}: {detail}{note}")
        print("SUMMARY  " + " ".join(f"{name.lower()}={count}" for name, count in counts.items()))
        return 1 if counts["FAILED"] else 0 if counts["PASSED"] else 2


def question(words: tuple) -> str:
    """What the agent asks the owner before it gives study_queue.py's allow or interval these words."""
    after = lambda name, place=1: words[words.index(name) + place]
    if "--refusal" in words:
        return f"{after('--service')} refused a request, refusal {after('--refusal')}. May it be asked again?"
    return f"May {after('--service')} be asked every {after('--seconds')} to {after('--seconds', 2)} seconds?"


@contextlib.contextmanager
def owner_says(folder: Path, words: str, shown: str = ""):
    """A session of Claude Code in which the owner has just sent these words, right after what the agent has shown, when that is given, and
    after all that the same folder was given before."""
    log = folder / "claude" / "projects" / "D--work" / "session-1.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    sent = datetime.datetime.fromtimestamp(time.time() + 1, datetime.timezone.utc).isoformat()
    with open(log, "a", encoding="utf-8") as out:
        if shown:
            out.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": shown}]}, "timestamp": sent}) + "\n")
        out.write(json.dumps({"type": "user", "message": {"role": "user", "content": words}, "timestamp": sent, "cwd": "D:/work"}) + "\n")
    with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(folder / "claude"), "CLAUDE_CODE_SESSION_ID": "session-1"}):
        yield log


def book(*pages: bytes, properties: dict | None = None, codes: bool = False) -> bytes:
    """One PDF of the pages of others, with its own properties; with codes, its font names each letter by its code, as /C65."""
    import pypdf
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject

    writer = pypdf.PdfWriter()
    for page in pages:
        writer.append(io.BytesIO(page))
    if properties:
        writer.add_metadata(properties)
    if codes:
        names = ArrayObject([NumberObject(32), *(NameObject(f"/C{code}") for code in range(32, 127))])
        for page in writer.pages:
            page["/Resources"]["/Font"]["/F1"].get_object()[NameObject("/Encoding")] = DictionaryObject(
                {NameObject("/Type"): NameObject("/Encoding"), NameObject("/Differences"): names})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def openalex(number: int, title: str, authors: list[str], date: str, doi: str, pages: tuple = (), files: tuple = (), pmcid: str = "") -> dict:
    """A record as OpenAlex gives it: pages and files are the addresses it lists as open copies."""
    places = [{"is_oa": True, "landing_page_url": address} for address in pages]
    places += [{"is_oa": True, "pdf_url": address} for address in files]
    return {"id": f"https://openalex.org/W{number}", "display_name": title, "type": "article", "publication_date": date,
            "doi": f"https://doi.org/{doi}", "authorships": [{"author": {"display_name": name}} for name in authors],
            "ids": {"pmcid": f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmcid}"} if pmcid else {},
            "locations": places, "best_oa_location": places[0] if places else None,
            "primary_topic": {"display_name": "T", "subfield": {"display_name": "Software"},
                              "field": {"display_name": "Computer Science"}}}


def platforms(records: list[dict], sent: list, registry: bool = False, leads: dict | None = None):
    """A stand-in for study_fetch._request that answers for OpenAlex from the records, with registry for doi.org too, and with
    leads, by DOI, for where doi.org says that one leads. It has nothing else."""
    def request(url: str, label: str, *args, **kwargs):
        sent.append(url)
        handle = url.removeprefix("https://doi.org/api/handles/").removesuffix("?type=URL")
        if handle in (leads or {}):
            return json.dumps({"responseCode": 1, "values": [{"index": 1, "type": "URL", "data": {"format": "string", "value": leads[handle]}}]}).encode(), url, "utf-8"
        for record in records:
            doi = record["doi"].removeprefix("https://doi.org/")
            if "api.openalex.org" in url and url.endswith(doi):
                return json.dumps(record).encode("utf-8"), url, "utf-8"
            if registry and url.startswith("https://doi.org/") and url.endswith(doi):
                names = [name["author"]["display_name"].partition(" ") for name in record["authorships"]]
                return json.dumps({"type": "article-journal", "title": record["display_name"], "DOI": doi,
                                   "author": [{"given": given, "family": family} for given, _, family in names],
                                   "issued": {"date-parts": [[int(part) for part in record["publication_date"].split("-")]]}}).encode("utf-8"), url, "utf-8"
        return None
    return request
