#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/studies/study_fetch.py: sites that fail, sites that are never used, and what a browser brings.

The script's own --self-test holds the checks of everything else.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import time
import urllib.error
from email.message import Message
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("self_improvement/research/studies/study_fetch.py")
check = support.Checks()

FILLER = ["Developers read each change and say what they would do differently and why."] * 6
GOOD = S.study_identity.sample_pdf("Reviews That Teach", "Ada Stone and Ben Ruiz", "2020", *FILLER)
UNUSED = "https://www." + S.UNUSED_SITES[0] + "/publication/1_Reviews_That_Teach"


class Page(io.BytesIO):
    """An answer of a site that works."""

    headers = Message()

    def geturl(self) -> str:
        return "https://api.down.test/works/1"


class Sites:
    """Requests that get these answers one after the other, an HTTP code, an error or a page, on a clock that moves on by each wait.
    said is what the status site says of a host, or None when nothing can ask it."""

    def __init__(self, store: Path, answers: list, said: str | None = None):
        self.store, self.answers, self.said = store, answers, said
        self.asked, self.looked, self.moved, self.out = [], [], 0.0, io.StringIO()

    def opened(self, request, timeout=None):
        self.asked.append((self.moved, request.full_url))
        answer = self.answers.pop(0)
        if isinstance(answer, int):
            raise urllib.error.HTTPError(request.full_url, answer, "", Message(), io.BytesIO(b"<h1>503 Backend is unhealthy</h1>"))
        if isinstance(answer, Exception):
            raise answer
        return Page(answer)

    def look(self, host: str) -> str:
        self.looked.append(host)
        return self.said

    def sleep(self, seconds: float) -> None:
        self.moved += seconds

    def get(self, *urls: str, site: bool = False) -> list:
        """What each request brings in one run: its page, or the kind of error and its words."""
        real, began, got = time.time, time.monotonic, []
        S._stopped.clear()
        S._down.clear()
        S.use_store(self.store)
        try:
            with mock.patch.object(S._opener, "open", side_effect=self.opened), mock.patch.object(time, "sleep", self.sleep), \
                    mock.patch.object(time, "time", lambda: real() + self.moved), mock.patch.object(time, "monotonic", lambda: began() + self.moved), \
                    mock.patch.object(S, "site_status", [self.look if self.said is not None else None]), contextlib.redirect_stderr(self.out):
                for url in urls:
                    try:
                        got.append(S._request(url, "A platform", site=site)[0])
                    except S.StudyError as err:
                        got.append((type(err).__name__, str(err)))
        finally:
            S.use_store(None)
            S._stopped.clear()
            S._down.clear()
        return got

    def told(self) -> list[str]:
        return [line for line in self.out.getvalue().splitlines() if line.startswith("TELL THE OWNER: ")]


ONE, TWO = "https://api.down.test/works/1", "https://api.down.test/works/2"


@check("failed_then_answered", "a site that fails is looked up by its exact host name, and with no problem reported it is asked once more, at least "
                               "15 seconds later; its answer then counts, and the owner is told nothing")
def _(folder):
    seen = []
    for number, first in enumerate((503, 500, 522, TimeoutError("timed out"), ConnectionResetError("reset"))):
        store = folder / str(number)
        store.mkdir()
        sites = Sites(store, [first, b"page"], "up")
        got = sites.get(ONE)
        seen.append(got == [b"page"] and sites.looked == ["api.down.test"] and len(sites.asked) == 2 and sites.asked[1][0] - sites.asked[0][0] >= 15
                    and not sites.told() and (S.read_services(store).get("down.test") or {}).get("refused") is None)
    return S.TRY_AGAIN == 15 and seen == [True] * 5


@check("down_for_everyone", "a site that the status site calls down gets no second try and no other request in this run; the owner is told once, "
                            "nothing is refused, and a later run asks it again")
def _(folder):
    sites = Sites(folder, [503, b"page"], "down")
    first, second = sites.get(ONE, TWO)
    told, asked, entry = sites.told(), len(sites.asked), S.read_services(folder).get("down.test") or {}
    later = sites.get(ONE)
    return (first[0] == second[0] == "Unreached" and "downforeveryoneorjustme.com says so too" in first[1] and "no other request in this run" in second[1]
            and asked == 1 and len(told) == 1 and "api.down.test is down" in told[0] and not entry.get("refused") and not entry.get("refusals")
            and later == [b"page"])


@check("failed_twice", "a second failure goes to the owner, with what the status site says or where to look; a platform's API then gets no other "
                       "request in this run, while another page of a site does")
def _(folder):
    api, page, alone = Sites(folder, [503, 502], "up"), Sites(folder, [500, 500, b"page"], "up"), Sites(folder, [503, 503])
    first, second = api.get(ONE, TWO)
    pages = page.get(ONE, TWO, site=True)
    unknown = alone.get(ONE)[0]
    return (len(api.asked) == 2 and "failed twice" in first[1] and "reports no problem with it" in first[1] and "no other request" in second[1]
            and len(api.told()) == len(page.told()) == len(alone.told()) == 1 and pages[0][0] == "Unreached" and pages[1] == b"page"
            and "https://downforeveryoneorjustme.com/api.down.test" in unknown[1])


@check("limits_still_refuse", "HTTP 429 without a wait and HTTP 403 stay refusals that only the owner ends: nothing is looked up or tried again")
def _(folder):
    seen = []
    for code in (429, 403):
        store = folder / str(code)
        store.mkdir()
        sites = Sites(store, [code], "up")
        first, second = sites.get(ONE, TWO)
        seen.append(first[0] == "Refused" and second[0] == "Unreached" and len(sites.asked) == 1 and not sites.looked
                    and S.read_services(store)["down.test"]["refused"]["sign"] == "http-{0}".format(code))
    return seen == [True, True]


@check("unused_sites", "an address on a site that is never used is in no list of copies, in no links file and in no note that sends a reader on")
def _(folder):
    listed = S._unique([("a", UNUSED), ("b", "https://author.example/reviews.pdf")])
    record = support.openalex(4000000001, "Reviews That Teach", ["Ada Stone"], "2020-05-01", "10.5555/reviews", pages=(UNUSED,))
    links = folder / "links.json"
    links.write_text(json.dumps({"10.5555/reviews": [UNUSED, "https://author.example/reviews.pdf"]}), encoding="utf-8")
    kept = S.read_links(links)
    name = S.UNUSED_SITES[0].partition(".")[0]
    return (listed == [("b", "https://author.example/reviews.pdf")] and S.document_sources({"doi": "10.5555/reviews"}, {}, record) == ([], [])
            and [address for addresses in kept.values() for _, address in addresses] == ["https://author.example/reviews.pdf"]
            and S.unused(UNUSED) and not S.unused("https://author.example/") and name not in S.PAYWALLED_NOTE.lower() + S.UNUSED_NOTE.lower()
            and "Google Scholar" in S.PAYWALLED_NOTE)


def saved(folder: Path, data: bytes) -> tuple[dict, bytes]:
    """The record and the document that save_study keeps for a downloaded file."""
    file, sent = folder / "download.pdf", []
    file.write_bytes(data)
    record = support.openalex(4000000001, "Reviews That Teach", ["Ada Stone", "Ben Ruiz"], "2020-05-01", "10.5555/reviews")
    with mock.patch.object(S, "_request", support.platforms([record], sent)):
        done = S.save_study("10.5555/reviews", folder / "store", add_files=(("copy.pdf", str(file), S.sha256_bytes(
            S.study_identity.from_pdf_start(data))),), downloaded_from="https://author.example/reviews.pdf")
    return done["record"], (Path(done["directory"]) / done["record"]["document"]).read_bytes()


@check("saved_from_its_start", "a PDF behind an old Mac file header is kept from its own start, with the digest of what is kept")
def _(folder):
    record, kept = saved(folder, b"\x00\x0ereviews.pdf" + b"\x00" * 115 + GOOD)
    digests = [file.get("sha256") for file in record["files"]]
    return kept == GOOD and S.sha256_bytes(GOOD) in digests


if __name__ == "__main__":
    sys.exit(check.main())
