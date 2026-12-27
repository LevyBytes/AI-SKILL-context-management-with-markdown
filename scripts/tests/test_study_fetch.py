#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/studies/study_fetch.py: sites that fail, sites that are never used, what a browser brings, and
what Audit Science lists about a study.

The script's own --self-test holds the checks of everything else.
"""

from __future__ import annotations

import contextlib
import io
import json
import queue
import sys
import threading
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
NOW = time.monotonic   # the real clock, also while a test has another one in its place
UNUSED = "https://www." + S.UNUSED_SITES[0] + "/publication/1_Reviews_That_Teach"


class Page(io.BytesIO):
    """An answer of a site that works."""

    headers = Message()

    def geturl(self) -> str:
        return "https://api.down.test/works/1"


class Sites:
    """Requests that get these answers one after the other, an HTTP code, an error or a page, on a clock that moves on by each wait.
    asked keeps when each came, the time that really passed included, and its address. said is what the status site says of a host,
    or None when nothing can ask it."""

    def __init__(self, store: Path, answers: list, said: str | None = None):
        self.store, self.answers, self.said = store, answers, said
        self.asked, self.looked, self.moved, self.out, self.began = [], [], 0.0, io.StringIO(), NOW()

    def opened(self, request, timeout=None):
        self.asked.append((self.moved + NOW() - self.began, request.full_url))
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

    def get(self, *urls: str, site: bool = False, by=None) -> list:
        """What each request brings in one run: its page, or the kind of error and its words. by is what sends one instead of _request."""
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
                        got.append(by(url) if by else S._request(url, "A platform", site=site)[0])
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


def headers_of(headers: dict) -> Message:
    """Headers as an answer of a site has them."""
    message = Message()
    for name, value in headers.items():
        message[name] = value
    return message


@check("failed_then_answered", "a site that fails is looked up by its exact host name, and with no problem reported it is asked once more, at least "
                               "15 seconds later; its answer then counts, and the owner is told nothing")
def _(folder):
    seen = []
    for number, first in enumerate((503, 500, 522, TimeoutError("timed out"), ConnectionResetError("reset"))):
        store = folder / str(number)
        store.mkdir()
        sites = Sites(store, [first, b"page"], "up")
        got = sites.get(ONE)
        seen.append(got == [b"page"] and sites.looked == ["api.down.test"] and len(sites.asked) == 2 and sites.asked[1][0] - sites.asked[0][0] > 14.9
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


@check("arxiv_fails_too", "arXiv's API that fails in the headless browser is asked once more like any other service, and after a second failure no more in "
                         "that run; a refusal and an HTTP 400 are not tried again, and an error of the browser itself says nothing about arXiv")
def _(folder):
    class Answer:
        def __init__(self, status: int):
            self.status, self.headers = status, {}

        def body(self) -> bytes:
            return b"<feed/>"
    slow, broken, lost = type("TimeoutError", (Exception,), {}), RuntimeError("Target crashed"), RuntimeError("net::ERR_CONNECTION_RESET at x")
    url, seen = "https://export.arxiv.org/api/query?id_list=", []
    for number, answers in enumerate(([500, 200], [slow("30000 ms exceeded"), 200], [lost, 200], [None, 200], [502, 500], [403], [broken], [400])):
        store = folder / str(number)
        store.mkdir()
        sites, waits, got = Sites(store, [], "up"), [], []
        left = list(answers)

        def goto(address, **_):
            waits.append(sites.moved)
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return None if answer is None else Answer(answer)
        real, began = time.time, time.monotonic
        S._stopped.clear()
        S._down.clear()
        S._last_arxiv[0] = 0.0
        S.use_store(store)
        try:
            with mock.patch.object(S, "_browser_page", lambda: mock.Mock(goto=goto)), mock.patch.object(time, "sleep", sites.sleep), \
                    mock.patch.object(time, "time", lambda: real() + sites.moved), mock.patch.object(time, "monotonic", lambda: began() + sites.moved), \
                    mock.patch.object(S, "site_status", [sites.look]), contextlib.redirect_stderr(sites.out):
                for name in "xy" if len(answers) == 2 and answers[1] == 500 or answers == [403] else "x":
                    try:
                        got.append(S.arxiv_get(url + name))
                    except S.StudyError as err:
                        got.append(type(err).__name__)
        finally:
            S.use_store(None)
            S._stopped.clear()
            S._down.clear()
            S._last_arxiv[0] = 0.0
        seen.append((got, len(waits), len(waits) < 2 or waits[1] - waits[0] >= 14, sites.looked, len(sites.told())))
    host = ["export.arxiv.org"]
    return seen == [([b"<feed/>"], 2, True, host, 0)] * 4 + [(["Unreached"] * 2, 2, True, host, 1), (["Refused", "Unreached"], 1, True, [], 0),
                                                            *[(["StudyError"], 1, True, [], 0)] * 2]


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


@check("longer_wait_counts", "when a limit names two waits the longer one is waited out, whichever header holds it, and the message names that one")
def _(folder):
    seen = []
    for number, (first, second) in enumerate((("0", "120"), ("60", "120"), ("120", "60"), ("120", ""), ("", "120"), ("soon", "120"))):
        store = folder / str(number)
        store.mkdir()
        limited = headers_of({name: value for name, value in (("Retry-After", first), ("X-RateLimit-Retry-After", second)) if value})
        sites = Sites(store, [urllib.error.HTTPError(ONE, 429, "", limited, io.BytesIO(b"")), b"page"])
        seen.append(sites.get(ONE, site=True) == [b"page"] and sites.asked[1][0] - sites.asked[0][0] >= 119)
    texts = []
    for headers in ({"Retry-After": "0", "X-RateLimit-Retry-After": "120"}, {"Retry-After": "120", "X-RateLimit-Retry-After": "0"}, {}):
        error = urllib.error.HTTPError(ONE, 429, "", headers_of(headers), io.BytesIO(b""))
        with mock.patch.object(S._opener, "open", side_effect=error), mock.patch.object(S, "rate_limited", return_value=False), \
                mock.patch.object(S, "stop_service"):
            try:
                S._request(ONE, "A platform")
            except S.Refused as err:
                texts.append((err.retry_after, "until 120;" in str(err), "until" in str(err)))
    return seen == [True] * 6 and texts == [(120.0, True, True)] * 2 + [(None, False, False)]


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


@check("redirect_back_held", "a page that a redirect sends to another site and back has its first site to itself again until the answer, without a "
                             "second wait; when another page took the site meanwhile, or was asked and answered there, it waits for its turn")
def _(folder):
    seen, one, two = [], "https://a.test/1", "https://b.test/1"

    def held() -> dict:
        return {name: entry["held"]["id"] for name, entry in S.read_services(store).items() if entry.get("held")}
    for number, taken in enumerate(("", "held", "answered")):
        store, sites, holds = folder / str(number), None, []
        store.mkdir()
        sites = Sites(store, [])

        def opened(request, timeout=None, taken=taken):
            follow = S.UnrequestedRedirects()
            follow.redirect_request(request, None, 302, "Found", {}, two)
            holds.append((sites.moved, held()))
            if taken:
                sites.moved += 5
                with S.services(store) as entries:
                    S.service_entry(entries, "a.test").update({"held": {"id": "another", "until": time.time() + 20}} if taken == "held" else {
                        "asked": time.time(), "next_at": time.time() + 30, "longest": 50.0})
            there = S.urllib.request.Request(two)
            there.trip = request.trip
            follow.redirect_request(there, None, 302, "Found", {}, one)
            holds.append((sites.moved, held()))
            return Page(b"page")
        sites.opened = opened
        got = sites.get(one, site=True)
        first, second = holds
        seen.append(got == [b"page"] and list(first[1]) == ["b.test"] and list(second[1]) == ["a.test"] and second[1]["a.test"] != "another"
                    and (second[0] - first[0] >= 20 if taken else second[0] - first[0] < 15) and held() == {})
    return seen == [True, True, True]


@check("wait_outlives_refusal", "a wait that a service named stays when another request meets a refusal there: once the owner allowed that one, the next "
                                "request still waits out the rest")
def _(folder):
    with S.services(folder) as entries:
        S.service_entry(entries, "down.test")["limited"] = {"when": "", "code": 429, "until": time.time() + 600, "seconds": 600.0}
    S.keep_refusal(folder, "down.test", "captcha", "a page in the browser")
    with S.services(folder) as entries:
        left = S.allowed_again(entries["down.test"], entries["down.test"]["refused"]["id"], {"words": "solved"})
    sites = Sites(folder, [b"page"])
    try:
        got = sites.get(ONE, site=True)
    finally:
        S._paused.clear()
    return left is None and got == [b"page"] and 590 < sites.asked[0][0] < 700


class Batch:
    """Saves of a links file whose works are not looked up: each only does what work says, and how many did so at once is counted."""

    def __init__(self, folder: Path, count: int, work=lambda value: None, limit: int = 5):
        self.work, self.lock, self.now, self.most = work, threading.Lock(), 0, 0
        with mock.patch.object(S, "save_study", self.save), mock.patch.object(S, "SAVERS", limit), mock.patch.object(S, "prefetch_arxiv", lambda ids: {}):
            self.results = S._save_linked({"10.5555/batch.{0}".format(n): [] for n in range(count)}, folder / "store", True)

    def save(self, value: str, *_, **__) -> str:
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
        try:
            time.sleep(0.01)
            return self.work(value) or value
        finally:
            with self.lock:
                self.now -= 1


@check("savers_bounded", "a long links file is saved with no more threads at once than SAVERS, while its requests to arXiv are answered by the thread that "
                         "started it; one that gets no more threads goes on with those it has, or with none")
def _(folder):
    here, start, given = threading.get_ident(), threading.Thread.start, []

    def few(thread) -> None:   # the system gives two threads in all, and then none until the end
        if len(given) == 2:
            raise RuntimeError("can't start new thread")
        given.append(thread)
        start(thread)

    def none(thread) -> None:
        raise RuntimeError("can't start new thread")
    whole = Batch(folder, 40, lambda value: S.in_browser_thread(threading.get_ident))
    with mock.patch.object(threading.Thread, "start", few):
        short = Batch(folder, 12)
    with mock.patch.object(threading.Thread, "start", none):
        alone = Batch(folder, 6)
    return (2 <= whole.most <= 5 and [saved for _, saved, why in whole.results if not why] == [here] * 40 and S.SAVERS == 100
            and [len(batch.results) for batch in (short, alone)] == [12, 6] and all(saved == value for value, saved, _ in short.results + alone.results)
            and alone.most == 1 and short.most <= 2)


@check("no_request_left_behind", "a request to arXiv that another thread makes just as a batch ends gets an answer that says so, and does not wait for ever")
def _(folder):
    told, outsiders = [], []

    class Late:
        """A queue whose last look, before the batch ends, comes just before the request."""

        def __init__(self):
            self.kept = queue.SimpleQueue()
            self.put, self.get_nowait = self.kept.put, self.kept.get_nowait

        def get(self, timeout: float):
            time.sleep(0.01)
            raise queue.Empty

        def empty(self) -> bool:
            return S._browser_jobs[0] is not None or self.kept.empty()
    made = []

    def outside() -> None:
        try:
            told.append(S.in_browser_thread(lambda: "asked"))
        except S.StudyError as err:
            told.append(err)

    def work(value: str) -> None:
        outsiders.append(threading.Thread(target=outside, daemon=True))
        outsiders[0].start()
        while made[0].kept.empty():
            time.sleep(0.01)
    with mock.patch.object(S, "queue", mock.Mock(SimpleQueue=lambda: made.append(Late()) or made[-1], Empty=queue.Empty)):
        Batch(folder, 1, work)
    outsiders[0].join(5)
    return not outsiders[0].is_alive() and len(told) == 1 and isinstance(told[0], S.StudyError) and "ask again" in str(told[0]) and S._browser_jobs[0] is None


@check("copy_checked_again", "a copy found while another save corrects the study's title must match the title of now: one that does is kept without a second "
                             "request, and another work's is not")
def _(folder):
    seen = []
    for number, title in enumerate(("Reviews that Teach", "Defects Nobody Reports")):
        place = folder / str(number)
        place.mkdir()
        site, asked = Audited(place), []
        site.records = [support.openalex(4000000001, "Reviews That Teach", ["Ada Stone", "Ben Ruiz"], "2020-05-01", "10.5555/reviews", ("https://a.test/1",))]
        site.run("10.5555/reviews", "--field", "computer_science/software", "--no-document")

        def fetched(label, url, want, declared=None, title=title, site=site, asked=asked):
            asked.append(url)
            if len(asked) == 1:
                S.save_study("10.5555/reviews", site.store, title=title, want_document=False)
            return ("pdf", GOOD), ""
        with mock.patch.object(S, "fetch_document", fetched):
            code, _, err = site.run("10.5555/reviews")
        record = json.loads(next(site.store.rglob("*.study.json")).read_text(encoding="utf-8"))
        seen.append((code, record["title"], bool(record["document"]), len(asked), "not the study" in json.dumps(record.get("document_search", ""))))
    return seen == [(0, "Reviews that Teach", True, 1, False), (0, "Defects Nobody Reports", False, 2, True)]


def audit_answer(*numbers: int) -> dict:
    """What Audit Science lists about a study, as study_audit.look_up reads it, with a critical finding for each number."""
    found = [{"id": n, "page": "https://audit.science/finding/{0}".format(n), "severity": "critical", "effect": "", "issue": "",
              "title": "Finding {0}".format(n), "summary": "", "published": "2026-12-18"} for n in numbers]
    return {"result": "findings", "page": "https://audit.science/paper/PMC7000001", "notices": [], "findings": found} if found else {
        "result": "none listed"}


class Audited:
    """A store of studies, 10.5555/reviews.1 and so on, and what Audit Science answers for each DOI: findings, or an error."""

    def __init__(self, folder: Path, count: int = 1):
        self.store, self.answers, self.asked = folder / "store", {}, []
        self.records = [support.openalex(4000000000 + n, "Reviews That Teach Number {0}".format(n), ["Ada Stone"], "2020-05-01",
                                         "10.5555/reviews.{0}".format(n)) for n in range(1, count + 1)]

    def look_up(self, ids: dict, ask) -> dict:
        self.asked.append(ids["doi"])
        answer = self.answers.get(ids["doi"], audit_answer())
        if isinstance(answer, Exception):
            raise answer
        return answer

    def run(self, *args, today: str = "2026-12-26") -> tuple[int, str, str]:
        """The exit code and the output of one command on the store."""
        out, err, self.asked = io.StringIO(), io.StringIO(), []
        S._stopped.clear()
        with mock.patch.object(S, "_request", support.platforms(self.records, [])), mock.patch.object(S.study_audit, "look_up", self.look_up), \
                mock.patch.object(S.time, "strftime", lambda *_: today), mock.patch.object(S, "_reserve", lambda *_, **__: None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = S.main([*map(str, args), "--out-dir", str(self.store)])
        return code, out.getvalue(), err.getvalue()

    def held(self, number: int = 1) -> tuple[dict, str, Path]:
        """A study's record, its summary's text and the summary's path."""
        file = next(self.store.rglob("10.5555_reviews.{0}.study.json".format(number)))
        summary = file.with_name("SUMMARY_10.5555_reviews.{0}.md".format(number))
        return json.loads(file.read_text(encoding="utf-8")), summary.read_text(encoding="utf-8"), summary


@check("doi_lookups_spaced", "the lookups of where DOIs lead start 0.4 seconds apart in one run and from one run to the next, each DOI is asked once in a run, "
                             "a limit that doi.org names is waited out and the new request takes its turn, and a refusal stops them until the owner allows it")
def _(folder):
    led = lambda *values: json.dumps({"values": [{"type": "URL", "data": {"format": "string", "value": value}} for value in values]}).encode()
    dois = ["https://doi.org/10.5555/" + name for name in "abcdef"]
    sites = Sites(folder, [led("https://a.example/1"), led("https://b.example/2"), led(), led("https://d.example/4"), 403])
    S._leads.clear()
    first = sites.get(*dois[:3], *dois[:3], by=S.leads_to)
    second = Sites(folder, sites.answers)
    second.moved, second.asked = sites.moved, sites.asked   # another command on the store, right after the first one
    later = second.get(*dois[3:], by=S.leads_to)
    times = [when for when, _ in sites.asked]
    entry = S.read_services(folder)["doi.org"]
    limited, began = folder / "limited", time.time()
    limited.mkdir()
    wait = Sites(limited, [urllib.error.HTTPError("", 429, "", headers_of({"Retry-After": "30"}), io.BytesIO(b"")), led("https://a.example/1")])
    S._leads.clear()
    waited = wait.get(dois[0], by=S.leads_to)
    S._leads.clear()
    return (first == ["https://a.example/1", "https://b.example/2", dois[2]] * 2 and later == ["https://d.example/4", *dois[4:]]
            and [address.rpartition("/")[2] for _, address in sites.asked] == [name + "?type=URL" for name in "abcde"]
            and all(after - before >= S.CROSSREF_INTERVAL - 0.02 for before, after in zip(times[:3], times[1:3])) and times[4] - times[3] >= S.CROSSREF_INTERVAL - 0.02
            and entry["refused"]["sign"] == "http-403" and len(entry["refusals"]) == 1
            and waited == ["https://a.example/1"] and wait.asked[1][0] - wait.asked[0][0] >= 29.9 and S.read_services(limited)["doi.org"]["asked"] - began >= 29.9)


@check("audit_saved", "a save keeps what Audit Science lists in the record and the summary's front matter, and prints it; a study without a "
                      "finding says only that none is listed")
def _(folder):
    site = Audited(folder, 2)
    site.answers["10.5555/reviews.1"] = audit_answer(9)
    code, _, err = site.run("10.5555/reviews.1", "--field", "computer_science/software")
    record, summary, _ = site.held()
    site.run("10.5555/reviews.2", "--field", "computer_science/software")
    line = 'audit: "findings: 1 critical; https://audit.science/paper/PMC7000001, checked 2026-12-26"'
    return (code == 0 and [f["id"] for f in record["audit"]["findings"]] == [9] and line in summary.split("---")[1].splitlines()
            and "Audit Science: findings: 1 critical" in err and "new critical finding: Finding 9" in err
            and 'audit: "no finding listed on audit.science, checked 2026-12-26"' in site.held(2)[1])


@check("audit_never_stops_a_save", "a study is saved when Audit Science refuses, fails or answers in another form, and the output says why "
                                   "nothing is known; a plan and an opinion do not ask it")
def _(folder):
    seen = []
    for number, error in enumerate((S.Refused("HTTP 403", 403), S.Failed("HTTP 503", "https://audit.science/"), S.study_audit.Unreadable("form"))):
        place = folder / str(number)
        place.mkdir()
        site = Audited(place)
        site.answers["10.5555/reviews.1"] = error
        code, _, err = site.run("10.5555/reviews.1", "--field", "computer_science/software")
        seen.append(code == 0 and site.held()[0]["audit"]["result"] == "no answer" and "no answer this time: " + str(error) in err
                    and 'audit: "not checked: no answer' in site.held()[1])
    site.run("10.5555/reviews.1", "--plan")
    planned = list(site.asked)
    site.run("10.5555/reviews.1", "--kind", "opinion")
    opinion = json.loads(next(site.store.rglob("*.opinion.json")).read_text(encoding="utf-8"))
    return seen == [True] * 3 and planned == [] and site.asked == [] and "audit" not in opinion


@check("audit_again", "--audit asks about every stored study that got no answer today, changes only the audit in the record and the summary, and "
                      "prints the findings and what changed")
def _(folder):
    site = Audited(folder, 3)
    for number in (1, 2, 3):
        site.run("10.5555/reviews.{0}".format(number), "--field", "computer_science/software", today="2026-12-0{0}".format(number))
    before, text, path = site.held(1)
    path.write_text(text + "\nIts method: a survey.\n", encoding="utf-8")
    site.answers["10.5555/reviews.1"] = audit_answer(9)
    code, out, err = site.run("--audit", today="2026-12-03")
    asked, after, summary = sorted(site.asked), *site.held(1)[:2]
    quiet = site.run("--audit", today="2026-12-03")
    asked_again = list(site.asked)
    one = site.run("10.5555/reviews.3", "--audit", today="2026-12-03")
    return (code == 0 and asked == ["10.5555/reviews.1", "10.5555/reviews.2"] and asked_again == [] and quiet[1] == ""
            and dict(after, audit=None) == dict(before, audit=None) and [f["id"] for f in after["audit"]["findings"]] == [9]
            and 'fetched: "2026-12-01"' in summary and summary.endswith("\nIts method: a survey.\n")
            and out.count("SUMMARY_") == 1 and "new critical finding: Finding 9" in out and "3; 2 asked about, 1 with a finding" in err
            and site.asked == ["10.5555/reviews.3"] and "no finding listed" in one[1])


@check("audit_stops_with_the_site", "--audit ends at the first study that the site does not answer for, keeps the earlier answers, and the next "
                                    "run goes on with the others and then with that study")
def _(folder):
    site = Audited(folder, 3)
    site.answers["10.5555/reviews.2"] = audit_answer(9)
    for number in (1, 2, 3):
        site.run("10.5555/reviews.{0}".format(number), "--field", "computer_science/software", today="2026-12-01")
    site.answers["10.5555/reviews.2"] = S.Failed("HTTP 503", "https://audit.science/")
    code, out, err = site.run("--audit")
    asked, record = list(site.asked), site.held(2)[0]
    site.answers["10.5555/reviews.2"] = audit_answer()
    later = site.run("--audit")
    went_on = list(site.asked)
    site.answers["10.5555/reviews.1"] = S.Failed("HTTP 503", "https://audit.science/")   # it had an answer of the same day
    site.run("10.5555/reviews.1", "--audit")
    del site.answers["10.5555/reviews.1"]
    site.run("--audit")
    return (code == 1 and asked == ["10.5555/reviews.1", "10.5555/reviews.2"] and "1 left" in err and "stopped answering: HTTP 503" in err
            and [f["id"] for f in record["audit"]["findings"]] == [9] and record["audit"]["unanswered"]["checked"] == "2026-12-26"
            and later[0] == 0 and went_on == ["10.5555/reviews.3", "10.5555/reviews.2"] and site.asked == ["10.5555/reviews.1"]
            and "no longer listed: Finding 9" in later[1]
            and "unanswered" not in site.held(2)[0]["audit"])


@check("audit_stops_unreadable", "--audit ends with exit code 1 at an answer that cannot be read, and the next run asks about every other study before the one "
                                 "that got it")
def _(folder):
    site = Audited(folder, 4)
    for number in (1, 2, 3, 4):
        site.run("10.5555/reviews.{0}".format(number), "--field", "computer_science/software", today="2026-12-01")
    site.answers["10.5555/reviews.2"] = S.study_audit.Unreadable("another form than before")
    first, asked = site.run("--audit"), list(site.asked)
    second, then = site.run("--audit"), list(site.asked)
    third = site.run("--audit")
    return (first[0] == second[0] == third[0] == 1 and asked == ["10.5555/reviews.1", "10.5555/reviews.2"] and "2 left" in first[2]
            and then == ["10.5555/reviews.3", "10.5555/reviews.4", "10.5555/reviews.2"] and site.asked == ["10.5555/reviews.2"]
            and "another form than before" in first[2] and site.held(2)[0]["audit"]["result"] == "none listed")


@check("audit_refusals", "--audit names a study that is not in the store, an address that is no ID and an option it does not take, and asks nothing")
def _(folder):
    site = Audited(folder)
    site.run("10.5555/reviews.1", "--field", "computer_science/software")
    absent, page, extra = (site.run("10.5555/other", "--audit"), site.run("https://example.test/a", "--audit"),
                           site.run("10.5555/reviews.1", "--audit", "--title", "T"))
    return ((absent[0], page[0], extra[0]) == (1, 1, 2) and "save it first" in absent[2] and "DOI" in page[2] and "--title" in extra[2]
            and site.asked == [])


@check("audit_paced", "requests to Audit Science start a second apart, half as often as its code allows, and a limit it names is waited out")
def _(folder):
    limited = Message()
    limited["Retry-After"] = "3"
    sites = Sites(folder, [b"one", urllib.error.HTTPError("https://audit.science/rpc/x", 429, "", limited, io.BytesIO(b"")), b"two"])
    real, began = time.time, time.monotonic
    S._last_audit[0] = 0.0
    S.use_store(folder)
    try:
        with mock.patch.object(S._opener, "open", side_effect=sites.opened), mock.patch.object(time, "sleep", sites.sleep), \
                mock.patch.object(time, "time", lambda: real() + sites.moved), mock.patch.object(time, "monotonic", lambda: began() + sites.moved), \
                contextlib.redirect_stderr(sites.out):
            got = [S.audit_get("https://audit.science/rpc/x"), S.audit_get("https://audit.science/rpc/x")]
    finally:
        S.use_store(None)
    starts = [when for when, _ in sites.asked]
    return (S.AUDIT_INTERVAL == 1.0 and got == [b"one", b"two"] and len(starts) == 3 and starts[1] - starts[0] > 0.9
            and starts[2] - starts[1] > 2.9)


if __name__ == "__main__":
    sys.exit(check.main())
