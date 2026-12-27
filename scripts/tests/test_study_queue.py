#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/studies/study_queue.py: the search goes on when one service does not.

The script's own --self-test holds the checks of everything else.
"""

from __future__ import annotations

import contextlib
import copy
import datetime
import io
import json
import os
import sys
import time
import urllib.error
from email.message import Message
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("self_improvement/research/studies/study_queue.py")
fetch = S.fetch
check = support.Checks()

FILLER = ["Developers read each change and say what they would do differently and why."] * 6
AUTHORS = ["Ada Stone", "Ben Ruiz"]
GOOD = S.study_identity.sample_pdf("Reviews That Teach", "Ada Stone and Ben Ruiz", "2020", *FILLER)
WRONG = S.study_identity.sample_pdf("Defects Nobody Reports", "Cleo Vance", "2008", *FILLER)
JOURNAL, LIBRARY, AUTHOR = "https://journal.example/reviews", "https://library.example/reviews", "https://author.example/reviews.pdf"
REVIEWS = support.openalex(4000000001, "Reviews That Teach", AUTHORS, "2020-05-01", "10.5555/reviews", (JOURNAL, LIBRARY), (AUTHOR,))
DEFECTS = support.openalex(4000000002, "Defects Nobody Reports", ["Cleo Vance"], "2008-03-01", "10.5555/defects",
                           ("https://journal.example/defects",), ("https://other.example/defects.pdf",))


class Desk:
    """A queue in a folder, its commands, faked platforms and a clock that moves on by each wait."""

    def __init__(self, folder: Path, *records: dict):
        self.folder, self.file, self.store = folder, folder / "queue.json", folder / "store"
        self.records, self.sent, self.moved, self.registry, self.leads = list(records), [], 0.0, False, {}
        fetch._s2_cache.clear()
        fetch._leads.clear()
        self("add", "--out-dir", self.store, *[part for r in records for part in ("--id", r["doi"].removeprefix("https://doi.org/"))])

    def __call__(self, command: str, *words) -> str:
        """What a command prints, its error included."""
        real, out = time.time, io.StringIO()

        def sleep(seconds: float) -> None:
            self.moved += seconds
        fetch._stopped.clear()   # as in a new process
        fetch._down.clear()
        with mock.patch.object(fetch, "_request", support.platforms(self.records, self.sent, self.registry, self.leads)), mock.patch.object(time, "sleep", sleep), \
                mock.patch.object(time, "time", lambda: real() + self.moved), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            said = support.owner_says(self.folder, str(words[words.index("--words") + 1]), support.question(words)) if command in (
                "allow", "interval") else contextlib.nullcontext()
            with said:
                S.main([command, "--queue", str(self.file), *map(str, words)], window=str(words[words.index("--at") + 1]) if "--at" in words else "")
        return out.getvalue()

    def work(self, number: int = 1) -> dict:
        return json.loads(self.file.read_text(encoding="utf-8"))["works"][number - 1]

    def ask(self, address: str, result: str, *words, work: int = 1, note: str = "what it showed", query: str = "") -> str:
        """One request and its outcome."""
        told = self("request", "--work", work, "--address", address, "--query", query)
        if "GO: open" not in told:
            return told
        return self("outcome", "--work", work, "--request", len(self.work(work)["requests"]), "--result", result, "--note", note, *words)

    def limit(self, name: str, seconds: float) -> None:
        """The store's record of a service that named this wait."""
        with fetch.services(self.store) as entries:
            fetch.service_entry(entries, name)["limited"] = {"when": "today", "code": 429, "until": time.time() + self.moved + seconds,
                                                             "seconds": seconds}

    def next(self) -> str:
        return self("next").rpartition("NEXT: ")[2].strip()


@check("others_go_on", "when a service refuses, the work stays open: it asks its other services, can be put to the owner and be decided, and is "
                       "saved from one of them")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk("start", "--work", 1)
    told = desk.ask(JOURNAL, "refused", "--sign", "http-403", "--at", JOURNAL)
    state, step = desk.work()["state"], desk.next()
    again = desk("request", "--work", 1, "--address", "https://www.journal.example/other")
    asked = desk("ask", "--work", 1, "--question", "Is a manuscript enough?", "--recommend", "yes")
    decided = desk("decide", "--work", 1, "--question", 1, "--words", "yes", "--then", "searching")
    (folder / "reviews.pdf").write_bytes(GOOD)
    desk.ask(LIBRARY, "downloaded")
    desk("choose", "--work", 1, "--address", LIBRARY, "--why", "the library's copy")
    desk("offer", "--work", 1, "--file", folder / "reviews.pdf", "--from", LIBRARY)
    return ("STOP: journal.example refused" in told and "go on with other services" in told and state == "searching"
            and step.startswith("request " + LIBRARY) and "until the owner allows it" in again and "error" not in asked + decided
            and desk.work()["state"] == "saved")


@check("failed_comes_last", "an address whose site failed or was down is named again after all the others, without a word of the owner, and refuses "
                            "nothing")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk("start", "--work", 1)
    told = desk.ask(JOURNAL, "outage", "--at", "chrome-error://chromewebdata/", note="journal.example is down (HTTP 503)")
    step = desk.next()
    desk.ask(LIBRARY, "failed", note="HTTP 500")
    desk.ask(AUTHOR, "nothing")
    desk.ask("https://scholar.google.com/scholar?q=reviews", "nothing", query="reviews")
    desk("start", "--work", 1, "--more")
    early = desk("close", "--work", 1, "--state", "no free copy", "--why", "nothing is free")
    later = desk.next()
    go = desk("request", "--work", 1, "--address", JOURNAL)
    entry = fetch.read_services(desk.store)["journal.example"]
    return ("DOWN: journal.example (journal.example is down (HTTP 503)). Tell the owner" in told and step.startswith("request " + LIBRARY)
            and "Not every known free address" in early and later.startswith("request " + JOURNAL) and "GO: open" in go
            and entry["refused"] is None and not any(e["by"] == "owner" for e in desk.work()["events"]) and JOURNAL in desk("report"))


@check("failed_search_comes_last", "a search whose site failed is named again after CORE and after the known addresses, not in place of them")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk("start", "--work", 1)
    for address in (JOURNAL, LIBRARY, AUTHOR):
        desk.ask(address, "nothing")
    search = desk.next()
    desk.ask("https://scholar.google.com/scholar?q=reviews", "failed", query="reviews", note="HTTP 503")
    then = desk.next()
    desk("start", "--work", 1, "--more")
    last = desk.next()
    return "Google Scholar" in search and "--more" in then and "Google Scholar" in last


@check("metadata_waits", "a work whose metadata a refused platform holds waits without being named again and again, while another one goes on")
def _(folder):
    desk = Desk(folder, REVIEWS, DEFECTS)
    desk("start", "--work", 1)
    fetch.keep_refusal(desk.store, "openalex.org", "http-403", "a request", "r1")
    desk("start", "--work", 2)
    first = desk.next()
    for address in (JOURNAL, LIBRARY, AUTHOR):
        desk.ask(address, "nothing")
    desk.ask("https://scholar.google.com/scholar?q=reviews", "nothing", query="reviews")
    desk("close", "--work", 1, "--state", "no free copy", "--why", "nothing is free")
    waiting = desk.next()
    desk("allow", "--service", "openalex.org", "--refusal", "r1", "--words", "go on")
    return first.startswith("request " + JOURNAL) and desk.work(2)["waits"] == "openalex.org" and "work 2 openalex.org refused" in waiting \
        and desk.next() == "start it"


@check("search_without_openalex", "while OpenAlex limits its requests, a work with a DOI is looked for with doi.org's record, and OpenAlex is asked "
                                  "again once its time is over and nothing else had a copy")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk.registry = True
    desk.limit("openalex.org", 40000)
    desk("start", "--work", 1)
    work, first = desk.work(), desk.next()
    asked = [url for url in desk.sent if "openalex" in url]
    desk.ask("https://scholar.google.com/scholar?q=reviews", "nothing", query="reviews")
    desk("start", "--work", 1, "--more")
    desk.ask("https://www.bing.com/search?q=reviews", "nothing", query="reviews")
    waiting = desk.next()
    desk.moved += 40001
    again = desk.next()
    desk("start", "--work", 1)
    return (work["title"] == "Reviews That Teach" and work["authors"] == AUTHORS and work["year"] == "2020" and work["unanswered"] == ["OpenAlex"]
            and "scholar.google.com" in first and not asked and "openalex.org limits its requests" in waiting
            and again.startswith("start it again") and desk.work()["unanswered"] == [] and desk.next().startswith("request " + JOURNAL))


@check("save_waits", "a downloaded file whose record needs OpenAlex waits with the file's name while OpenAlex is limited, and is saved afterwards")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk.registry = True
    desk.limit("openalex.org", 40000)
    desk("start", "--work", 1)
    file = folder / "copy.pdf"
    file.write_bytes(GOOD)
    offer = ("offer", "--work", 1, "--file", file, "--from", AUTHOR)
    desk(*offer)
    work, waiting = desk.work(), desk.next()
    desk.moved += 40001
    step = desk.next()
    desk(*offer)
    return (work["state"] == "found" and work["offers"][-1]["again"] and work["waits"] == "openalex.org" and "copy.pdf" in waiting and not waiting.startswith("offer ")
            and "openalex.org limits its requests" in waiting and step.startswith("offer ") and desk.work()["state"] == "saved"
            and "waits" not in desk.work())


@check("order", "the addresses come in the order of the method: PubMed Central's article page, which stands for its other addresses, then pages, "
                "then files, the search, CORE's copies and those that did not load")
def _(folder):
    record = support.openalex(4000000001, "Reviews That Teach", AUTHORS, "2020-05-01", "10.5555/reviews", (JOURNAL, LIBRARY), (
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC123/pdf/a.pdf", AUTHOR, "https://library.example/old/reviews.pdf"), pmcid="PMC123")
    desk, steps = Desk(folder, record), []
    desk("start", "--work", 1)
    results = {JOURNAL: ("failed", "--at", "chrome-error://chromewebdata/")}
    core = "https://repository.example/reviews"
    for _ in range(8):
        step = desk.next()
        if "asks CORE" in step:
            steps.append("CORE")
            with mock.patch.object(fetch, "core_sources", return_value=([("CORE", core)], [("CORE API", "https://api.core.ac.uk/v3/outputs/1/download")])), \
                    mock.patch.object(fetch, "openaire_sources", return_value=([], [])):
                desk("start", "--work", 1, "--more")
            continue
        address = step.split(" ")[1] if step.startswith("request ") else step.partition(": request ")[2].partition(" ")[0]
        steps.append(address)
        desk.ask(address, *results.pop(address, ("nothing",)))
    scholar = "https://scholar.google.com/scholar?q=%22Reviews+That+Teach%22"
    # The library's old file is left out: its page was read, and shows the file it has now.
    return (steps == ["https://pmc.ncbi.nlm.nih.gov/articles/PMC123/", JOURNAL, LIBRARY, AUTHOR, scholar, "CORE", core, JOURNAL]
            and "api.core.ac.uk" not in json.dumps(desk.work()) and "the web for its title" in desk.next())


@check("search_results", "the copies and the versions list that a search showed for the work come next, one on a site that is never used does not")
def _(folder):
    desk = Desk(folder, DEFECTS)
    desk("start", "--work", 1)
    desk.ask("https://journal.example/defects", "nothing")
    desk.ask("https://other.example/defects.pdf", "nothing")
    versions, copy = "https://scholar.google.com/scholar?cluster=7", "https://lab.example/papers/defects.pdf"
    desk.ask("https://scholar.google.com/scholar?q=defects", "answered", "--copy", copy, "--copy", "https://www.researchgate.net/x.pdf",
             "--versions", versions)
    first = desk.next()
    early = desk("close", "--work", 1, "--state", "no free copy", "--why", "nothing is free")
    desk.ask(copy, "nothing")
    second = desk.next()
    refused = desk("request", "--work", 1, "--address", "https://www.researchgate.net/x.pdf")
    return (first.startswith("request " + copy) and copy in early and versions in early and second.startswith("request " + versions)
            and "never requested" in refused and "researchgate" not in json.dumps([c["address"] for c in desk.work()["candidates"]]))


@check("services_alternate", "of several works the one whose service is free first comes first, so one service's wait is spent on another")
def _(folder):
    more, other = "https://www.journal.example/more", "https://other.example/defects.pdf"
    desk = Desk(folder, support.openalex(4000000001, "Reviews That Teach", AUTHORS, "2020-05-01", "10.5555/reviews", (JOURNAL, more)),
                support.openalex(4000000002, "Defects Nobody Reports", ["Cleo Vance"], "2008-03-01", "10.5555/defects", (), (other,)))
    for number in (1, 2):
        desk("start", "--work", number)
    first = desk.next()
    desk.ask(JOURNAL, "nothing")
    before, second = desk.moved, desk.next()   # work 1 still has a page at the service that was just asked
    desk.ask(other, "nothing", work=2)
    spent, third = desk.moved - before, desk.next()
    return (first.startswith("request " + JOURNAL) and second.startswith("request " + other) and spent == 0
            and "scholar.google.com" in third)


@check("limited_goes_last", "a service that named a wait, or that another page has just now, does not hold up a work whose service is free")
def _(folder):
    second = support.openalex(4000000002, "Defects Nobody Reports", ["Cleo Vance"], "2008-03-01", "10.5555/defects", (), ("https://other.example/d.pdf",))
    answers = []
    for name in ("limited", "held"):
        place = folder / name
        place.mkdir()
        desk = Desk(place, support.openalex(4000000001, "Reviews That Teach", AUTHORS, "2020-05-01", "10.5555/reviews", (JOURNAL,)), second)
        for number in (1, 2):
            desk("start", "--work", number)
        free = desk.next()
        if name == "limited":
            desk.limit("journal.example", 600)
        else:
            with fetch.services(desk.store) as entries:
                fetch.service_entry(entries, "journal.example")["held"] = {"id": "another", "until": time.time() + desk.moved + 200}
        answers.append((free.startswith("request " + JOURNAL), desk.next().startswith("request https://other.example/d.pdf")))
    now = time.time()
    back = [fetch.free_at(entry) <= now + 60 for entry in ({"next_at": now + 9000, "longest": 50.0}, {"held": {"id": "a", "until": now + 9000}},
                                                             {"limited": {"until": now + 9000, "seconds": 60.0}}, {"asked": now + 9000})]
    return answers == [(True, True)] * 2 and back == [True] * 4


@check("each_refusal_ended", "two refusals of one service that were on their way at once each need their own end: a passed check ends its own, the "
                             "owner's words the one they name, and the service stays stopped until none is left")
def _(folder):
    desk = Desk(folder, REVIEWS)
    entry = lambda: fetch.read_services(desk.store)["journal.example"]
    desk("start", "--work", 1)
    desk("request", "--work", 1, "--address", JOURNAL)
    fetch.keep_refusal(desk.store, "journal.example", "http-403", "from another queue", "older")
    desk("outcome", "--work", 1, "--request", 1, "--result", "refused", "--sign", "captcha", "--note", "a check", "--at", JOURNAL)
    told = desk("passed", "--work", 1, "--request", 1)
    made, between = desk.work()["requests"][0], entry()
    fetch.keep_refusal(desk.store, "journal.example", "http-429", "a third", "third")
    unknown = desk("allow", "--service", "journal.example", "--refusal", made["key"], "--words", "go on")
    one = desk("allow", "--service", "journal.example", "--refusal", "older", "--words", "the first")
    stopped = desk("request", "--work", 1, "--address", JOURNAL)
    last = desk("allow", "--service", "journal.example", "--refusal", "third", "--words", "the last")
    again = desk("request", "--work", 1, "--address", JOURNAL)
    return ("STILL STOPPED" in told and "refusal older" in told and made["outcome"] == "refused" and between["refused"]["id"] == "older"
            and [bool(stop.get("allowed")) for stop in between["refusals"]] == [False, True] and "refusal third" in unknown and "error" in unknown
            and "STILL STOPPED" in one and "refusal third" in one and "until the owner allows it" in stopped and "may go to journal.example again" in last
            and [stop["allowed"]["words"] for stop in entry()["refusals"]] == ["the first", "the check was passed in the browser window", "the last"]
            and "GO: open" in again)


@check("doi_led_first", "a DOI's address is replaced by the one that doi.org says it leads to, before anything is opened: a stop there, its pace and the sites "
                        "that are never asked then count; without an answer the address stays")
def _(folder):
    doi = "https://doi.org/10.5555/reviews"
    record = support.openalex(4000000001, "Reviews That Teach", AUTHORS, "2020-05-01", "10.5555/reviews", (doi, JOURNAL), (AUTHOR,))
    seen = []
    for number, leads in enumerate((JOURNAL, "https://linkinghub.elsevier.com/retrieve/pii/S1", "https://www.researchgate.net/publication/1", None)):
        place = folder / str(number)
        place.mkdir()
        desk = Desk(place, record)
        desk.leads = {"10.5555/reviews": leads} if leads else {}
        desk("start", "--work", 1)
        seen.append([(c["address"], bool(c["note"])) for c in desk.work()["candidates"]])
    desk = Desk(folder / "0" / "ask", record) if (folder / "0" / "ask").mkdir() is None else None
    desk.leads = {"10.5555/other": JOURNAL}
    desk("start", "--work", 1)
    fetch.keep_refusal(desk.store, "journal.example", "http-403", "another queue", "older")
    told = desk("request", "--work", 1, "--address", "https://dx.doi.org/10.5555/other")
    return (seen == [[(JOURNAL, False), (AUTHOR, False)], [("https://linkinghub.elsevier.com/retrieve/pii/S1", True), (JOURNAL, False), (AUTHOR, False)],
                     [(JOURNAL, False), (AUTHOR, False)], [(doi, False), (JOURNAL, False), (AUTHOR, False)]]
            and "refusal older" in told and "GO" not in told and not desk.work()["requests"])


@check("doi_org_stopped", "a lookup of where a DOI leads keeps to the record of the store: while doi.org is stopped none is sent, a refusal that one meets is kept, "
                          "and a limit that doi.org named is waited out; a lookup within another platform request leaves that one its record")
def _(folder):
    doi, answer = "https://doi.org/10.5555/other", json.dumps({"values": [{"data": {"value": JOURNAL}}]}).encode()
    seen = []
    for name in ("stopped", "refuses", "limited", "within"):
        place = folder / name
        place.mkdir()
        desk = Desk(place, REVIEWS)
        desk("start", "--work", 1)
        if name == "stopped":
            fetch.keep_refusal(desk.store, "doi.org", "http-429", "another queue", "older")
        elif name == "limited":
            desk.limit("doi.org", 90)
        real, asked = time.time, []

        def opened(request, timeout=None, name=name, asked=asked, desk=desk):
            asked.append(desk.moved)
            if name == "refuses":
                raise urllib.error.HTTPError(request.full_url, 403, "", Message(), io.BytesIO(b""))
            page = io.BytesIO(answer)
            page.headers, page.geturl = Message(), lambda: request.full_url
            return page
        fetch._leads.clear()
        fetch._stopped.clear()
        out, wait = io.StringIO(), lambda seconds, desk=desk: setattr(desk, "moved", desk.moved + seconds)
        with mock.patch.object(fetch._opener, "open", side_effect=opened), mock.patch.object(time, "sleep", wait), contextlib.redirect_stderr(out), \
                mock.patch.object(time, "time", lambda real=real, desk=desk: real() + desk.moved), contextlib.redirect_stdout(out), S.opened(desk.file) as queue:
            if name == "within":
                with S.platforms(queue):
                    led, kept = S.leads_to(queue, doi), bool(fetch._on_refusal[0]) and fetch.current_store() == queue.store
            else:
                led, kept = S.leads_to(queue, doi), True
            try:
                S.request(queue, queue.work(1), doi, "", "")
                told = "GO"
            except S.QueueError as err:
                told = str(err)
        entry = fetch.read_services(desk.store)["doi.org"]
        seen.append((led == JOURNAL, len(asked), "doi.org refused" in told, bool(entry["refused"]), bool(asked) and asked[0] >= 89, kept))
    fetch._stopped.clear()
    return seen == [(False, 0, True, True, False, True), (False, 1, True, True, False, True), (True, 1, False, False, True, True),
                    (True, 1, False, False, False, True)]


@check("words_about_it", "words that the owner said of something else end no stop and set no interval: the agent has shown the refusal with its ID, and the message, or "
                         "what the agent wrote right before it, names it or its service; an interval's service and numbers stand there too")
def _(folder):
    stop = "journal.example refused a request, refusal 1a2b3c4d. May it be asked again?"
    pace = ("--seconds", 60, 180)
    cases = [   # what the log holds, A for the agent and O for the owner; the command's words; whether they count
        ([("A", stop), ("O", "yes")], (), True),
        ([("A", stop), ("O", "not now"), ("A", "Shall I rename the file?"), ("O", "yes")], (), False),
        ([("A", stop), ("O", "which page?"), ("A", "The article at Journal.Example."), ("O", "yes")], (), True),
        ([("A", stop), ("O", "I look"), ("O", "yes")], (), True),
        ([("A", stop), ("O", "hm"), ("A", "Shall I rename the file?"), ("O", "yes, and the journal works again")], (), True),
        ([("A", stop.replace("1a2b3c4d", "9f9f9f9f")), ("O", "yes")], (), False),
        ([("A", stop.replace("1a2b3c4d", "01a2b3c4d")), ("O", "yes")], (), False),
        ([("A", "Shall I rename the file?"), ("O", "yes, journal.example works again")], (), False),
        ([("T", stop), ("O", "yes")], (), False),
        ([("O", "yes, refusal 1a2b3c4d")], (), True),
        ([("A", "May journal.example be asked every 60 to 180 seconds?"), ("O", "yes")], pace, True),
        ([("A", "May journal.example be asked every 1 to 3 minutes?"), ("O", "yes")], pace, True),
        ([("A", "May journal.example be asked every 1 to 3 hours?"), ("O", "yes")], pace, False),
        ([("A", "May journal.example be asked every 60 to 1800 seconds?"), ("O", "yes")], pace, False),
        ([("A", "May journal.example be asked every 2.60 to 180 seconds?"), ("O", "yes")], pace, False),
        ([("A", "May other.example be asked every 60 to 180 seconds?"), ("O", "yes")], pace, False),
        ([("A", "How often may journal.example be asked?"), ("O", "yes, 60-180s")], pace, True),
        ([("A", "journal.example answered.\n\nShall I wait 60 to 180 seconds for the build?"), ("O", "yes")], pace, False),
        ([("A", "May journal.example be asked every 60 to 180 seconds?"), ("O", "later"), ("A", "Shall I rename it?"), ("O", "yes")], pace, False),
    ]
    seen = []
    for number, (lines, pace_words, _) in enumerate(cases):
        for harness in ("claude", "codex"):
            place = folder / "{0}-{1}".format(number, harness)
            place.mkdir()
            desk = Desk(place, REVIEWS)
            fetch.keep_refusal(desk.store, "journal.example", "http-403", "a page", "1a2b3c4d")
            sent, rows = datetime.datetime.fromtimestamp(time.time() + 1, datetime.timezone.utc).isoformat(), []
            for who, text in lines:
                if harness == "claude":
                    part = {"type": "thinking", "thinking": text} if who == "T" else {"type": "text", "text": text}
                    rows.append({"type": "user" if who == "O" else "assistant", "timestamp": sent, "message": {
                        "role": "user" if who == "O" else "assistant", "content": [part]}})
                elif who != "T":
                    rows.append({"type": "response_item", "timestamp": sent, "payload": {
                        "type": "message", "role": "user" if who == "O" else "assistant", "content": [{"type": "input_text" if who == "O" else "output_text", "text": text}],
                        "internal_chat_message_metadata_passthrough": {"content_item_kinds": ["user.text"]}}})
            log = place / ("rollout-1.jsonl" if harness == "codex" else "session-1.jsonl")
            log.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            words, out = ["interval", *pace_words] if pace_words else ["allow", "--refusal", "1a2b3c4d"], io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = S.main([str(word) for word in (*words, "--queue", desk.file, "--service", "journal.example", "--words", "yes", "--log", log)])
            entry = fetch.read_services(desk.store)["journal.example"]
            done = entry["interval"] == [60, 180] if pace_words else not entry["refused"]
            seen.append(done if code == 0 else None if done or "nothing shows that it is about this" not in out.getvalue() else False)
    names = [S.names_service("Plan B at pmc.ncbi.nlm.nih.gov works", service) for service in ("nih.gov", "b.example", "plan.example", "works.example", "pla.example")]
    return seen == [counts for _, _, counts in cases for _ in range(2)] and names == [True, False, True, True, False]


@check("words_looked_up", "what ends a stop or sets an interval for every project stands in a message that the owner sent, for a stop after its refusal; the "
                          "record names the message, or that nothing could look it up")
def _(folder):
    desk = Desk(folder, REVIEWS)
    entry = lambda: fetch.read_services(desk.store)["journal.example"]
    question = "journal.example refused a request, refusal older.\n\nMay journal.example be asked every 5 to 9 seconds?"
    with support.owner_says(folder, "Yes, allow it now.", question) as log:
        pass
    earlier = log.read_text(encoding="utf-8")
    desk.moved = 60
    with mock.patch.object(time, "time", lambda real=time.time: real() + desk.moved):
        fetch.keep_refusal(desk.store, "journal.example", "http-403", "another queue", "older")

    def run(*words, session: str = "session-1", **more) -> str:
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(folder / "claude"), "CLAUDE_CODE_SESSION_ID": session, "CODEX_THREAD_ID": ""}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = S.main([words[0], "--queue", str(desk.file), "--service", "journal.example", *map(str, words[1:])])
        return "{0} {1}".format(code, out.getvalue())
    allow = ("allow", "--refusal", "older", "--words")
    old, unsaid = run(*allow, "allow it"), run(*allow, "go on")
    seconds = ("interval", "--seconds", 5, 9, "--words")
    part, lost = run(*seconds, "low it"), run(*seconds, "allow it", session="session-2")
    untouched = bool(entry()["refused"]) and entry()["interval"] is None
    paced = run(*seconds, "yes,  ALLOW it")
    log.write_text(earlier + earlier.replace("Yes, allow it now.", "go on").replace(json.loads(earlier.splitlines()[0])["timestamp"], datetime.datetime.fromtimestamp(
        time.time() + 90, datetime.timezone.utc).isoformat()), encoding="utf-8")
    done, said = run(*allow, "go on"), entry()["refusals"][0]["allowed"]["said"]
    alone, empty = run(*seconds, "nobody said this", session=""), run(*seconds, " ")
    return (all(told.startswith("1 error: No message of the owner") for told in (old, unsaid, part, empty)) and "since the refusal" in old and lost.startswith("1 error: The owner")
            and untouched and paced.startswith("0") and done.startswith("0 requests may go") and said == {"log": log.as_posix(), "line": 4}
            and alone.startswith("0 NOT LOOKED UP") and entry()["set"]["said"] is None)


@check("turn_made_longer", "the last look before a page is opened gives its request the site for a whole new hold, and a check that was passed keeps the site for "
                           "the page behind it, unless another page has it")
def _(folder):
    seen = []
    for other in (None, {"id": "other", "until": time.time() + 200}, {"id": "other", "until": time.time() - 1}):
        place = folder / str(len(seen))
        place.mkdir()
        desk = Desk(place, REVIEWS)
        desk("start", "--work", 1)
        desk("request", "--work", 1, "--address", JOURNAL)
        with fetch.services(desk.store) as entries:
            entries["journal.example"]["held"]["until"] = time.time() + 5
        with S.opened(desk.file) as queue:
            why = S.turn_kept(queue, queue.work(1)["requests"][0])
        longer = fetch.read_services(desk.store)["journal.example"]["held"]["until"] - time.time() > 200
        desk("outcome", "--work", 1, "--request", 1, "--result", "refused", "--sign", "captcha", "--note", "a check", "--at", JOURNAL)
        with fetch.services(desk.store) as entries:
            entries["journal.example"]["held"] = other
        desk("passed", "--work", 1, "--request", 1)
        held = fetch.read_services(desk.store)["journal.example"]["held"]
        seen.append((why, longer, held["id"] == desk.work()["requests"][0]["key"]))
    return seen == [("", True, True), ("", True, False), ("", True, True)]


@check("turn_where_the_page_is", "a page that a redirect led to another site takes a turn there before it asks for more, waits while another page has that site or had it "
                                 "just now, and gives it back with its outcome, also when it moves on; a refusal there stops it, and the request keeps the time it was made")
def _(folder):
    seen = []
    for other in ("free", "asked", "held", "refused"):
        place = folder / other
        place.mkdir()
        desk = Desk(place, REVIEWS)
        desk("start", "--work", 1)
        desk("request", "--work", 1, "--address", JOURNAL)
        began, real, out = desk.moved, time.time, io.StringIO()
        with mock.patch.object(time, "sleep", lambda seconds, desk=desk: setattr(desk, "moved", desk.moved + seconds)), contextlib.redirect_stderr(out), \
                mock.patch.object(time, "time", lambda real=real, desk=desk: real() + desk.moved):
            if other == "refused":
                fetch.keep_refusal(desk.store, "library.example", "http-403", "another queue", "older")
            elif other != "free":
                fetch.take_turn(desk.store, "library.example", 25, 50, hold="other" if other == "held" else None)
            with S.opened(desk.file) as queue:
                made = queue.work(1)["requests"][0]
                when = made["when"]
                why = S.turn_kept(queue, made, LIBRARY)
                waited, entry = desk.moved - began, fetch.read_services(desk.store)["library.example"]
                again = S.turn_kept(queue, made, LIBRARY) if not why else ""
                kept = (entry["held"] or {}).get("id") == made["key"]
                S.outcome(queue, queue.work(1), 1, "answered", None, "a page", AUTHOR)
                after = fetch.read_services(desk.store)
        seen.append(("refusal older" in why, 0 if not waited else 1 if waited < 60 else 2, desk.moved - began == waited and again == "", kept, when == made["when"],
                     [bool(after[name]["held"]) for name in ("journal.example", "library.example", "author.example")],
                     after["library.example"]["next_at"] > time.time() + desk.moved + 20))
    done = [False] * 3
    return seen == [(False, 0, True, True, True, done, True), (False, 1, True, True, True, done, True), (False, 2, True, True, True, done, True),
                    (True, 0, True, False, True, done, False)]


@check("check_after_a_redirect", "a human check that a redirect led to gives its own site to the page behind it, not the site that was asked, and the next outcome gives "
                                 "it back; a request that never opened gives back every site it has")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk("start", "--work", 1)
    held = lambda: {name: (entry["held"] or {}).get("id") for name, entry in fetch.read_services(desk.store).items() if name in ("journal.example", "library.example")}
    desk("request", "--work", 1, "--address", JOURNAL)
    desk("outcome", "--work", 1, "--request", 1, "--result", "refused", "--sign", "captcha", "--note", "a check", "--at", LIBRARY)
    stopped = held()
    desk("passed", "--work", 1, "--request", 1)
    behind, key = held(), desk.work()["requests"][0]["key"]
    copied = desk.file.read_text(encoding="utf-8")
    desk("outcome", "--work", 1, "--request", 1, "--result", "answered", "--note", "the article", "--at", LIBRARY)
    ended = held()
    desk.file.write_text(copied, encoding="utf-8")
    with fetch.services(desk.store) as entries:
        entries["library.example"]["held"] = {"id": key, "until": time.time() + desk.moved + 200}
    desk("outcome", "--work", 1, "--request", 1, "--result", "unopened", "--note", "never opened")
    none, last = {"journal.example": None, "library.example": None}, held()
    desk("request", "--work", 1, "--address", JOURNAL)   # and after a control had led to another site, the check of the asked one leaves that site alone
    with mock.patch.object(time, "sleep", lambda seconds: None), mock.patch.object(time, "time", lambda real=time.time: real() + desk.moved + 60), S.opened(desk.file) as queue:
        S.turn_kept(queue, queue.work(1)["requests"][1], AUTHOR)
    both = desk.work()["requests"][1]["sites"]
    desk("outcome", "--work", 1, "--request", 2, "--result", "refused", "--sign", "captcha", "--note", "a check", "--at", JOURNAL)
    desk("passed", "--work", 1, "--request", 2)
    return (stopped == ended == last == none and behind == dict(none, **{"library.example": key}) and both == ["author.example"]
            and "sites" not in desk.work()["requests"][1])


@check("address_from_the_window", "an outcome given by hand counts only for the service that was asked: another one's address is read from the window by the "
                                  "browser script, or is one that the request already has")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk("start", "--work", 1)
    desk("request", "--work", 1, "--address", JOURNAL)
    words = ["outcome", "--queue", str(desk.file), "--work", "1", "--request", "1", "--result", "answered", "--note", "a page", "--at"]
    codes, out = [], io.StringIO()
    with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
        codes.append(S.main([*words, LIBRARY]))
        codes.append(S.main([*words, LIBRARY], window=AUTHOR))
        untouched = "library.example" not in fetch.read_services(desk.store) and desk.work()["requests"][0]["outcome"] is None
        queue = json.loads(desk.file.read_text(encoding="utf-8"))
        queue["works"][0]["requests"][0]["at"] = LIBRARY   # a stop between the two saves of an outcome
        desk.file.write_text(json.dumps(queue), encoding="utf-8")
        codes.append(S.main([*words, LIBRARY]))
    return codes == [1, 1, 0] and untouched and "study_browser.py" in out.getvalue() and desk.work()["requests"][0]["outcome"] == "answered"


@check("one_locked_record", "what the queue reads of a stored work it reads under one hold of the store, so that no other save can change the record between two looks")
def _(folder):
    first = Desk(folder / "a", REVIEWS)
    file, loose = folder / "a.pdf", []
    file.write_bytes(GOOD)
    first("start", "--work", 1)
    real = {name: getattr(fetch, name) for name in ("complete", "record_files", "work_folders", "find_existing")}

    def held(name: str):
        def look(*args, **more):
            if getattr(fetch._holding, "store", None) is None and (first.store / fetch.STORE_LOCK).exists():
                loose.append(name)
            return real[name](*args, **more)
        return look
    with mock.patch.object(fetch, "save_study", side_effect=KeyboardInterrupt), contextlib.suppress(KeyboardInterrupt):
        first("offer", "--work", 1, "--file", file, "--from", AUTHOR)
    again = copy.copy(first)
    again.file = folder / "b.json"
    first("offer", "--work", 1, "--file", file, "--from", AUTHOR)
    queue = json.loads(first.file.read_text(encoding="utf-8"))
    queue["works"][0].update(state="found", file=None)
    queue["works"][0]["offers"][-1].update(outcome="saving", before=[])
    first.file.write_text(json.dumps(queue), encoding="utf-8")
    with contextlib.ExitStack() as stack:
        for name in real:
            stack.enter_context(mock.patch.object(fetch, name, held(name)))
        told = first("status")
        again("add", "--out-dir", first.store, "--id", "10.5555/reviews")
        with S.opened(first.file) as opened:
            before = S.records_of(opened, fetch.sha256_bytes(GOOD))
    return first.work()["state"] == again.work()["state"] == "saved" and len(before) == 1 and loose == [] and "saved" in told


@check("hold_released_first", "a stop while a request is recorded as unopened leaves no service held: the request is still open and can be recorded again")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk("start", "--work", 1)
    desk("request", "--work", 1, "--address", JOURNAL)
    words, seen = ("--work", 1, "--request", 1, "--result", "unopened", "--note", "the window was closed"), []
    entry = lambda: fetch.read_services(desk.store)["journal.example"].get("held")
    for name in ("save", "turn_ended"):
        real = S.Queue.save if name == "save" else fetch.turn_ended

        def stopped(*args, real=real, **more):
            real(*args, **more)
            raise KeyboardInterrupt
        held = bool(entry())
        with contextlib.suppress(KeyboardInterrupt), mock.patch.object(*((S.Queue, "save", stopped) if name == "save" else (fetch, "turn_ended", stopped))):
            desk("outcome", *words)
        seen.append((held, bool(entry()), desk.work()["requests"][-1]["outcome"]))
        if name == "turn_ended":
            told = desk("outcome", *words)
            seen.append(("error" in told, bool(entry()), desk.work()["requests"][-1]["outcome"]))
        desk("request", "--work", 1, "--address", JOURNAL)
        words = ("--work", 1, "--request", len(desk.work()["requests"]), "--result", "unopened", "--note", "the window was closed")
    return seen == [(True, False, "unopened"), (True, False, None), (False, False, "unopened")]


@check("file_with_outcome", "an outcome can name the file that a download brought, and a stop before its offer then costs no second request; only a file that is there, "
                            "and only with a download")
def _(folder):
    desk = Desk(folder, REVIEWS)
    file = folder / "reviews.pdf"
    file.write_bytes(GOOD)
    desk("start", "--work", 1)
    desk("request", "--work", 1, "--address", JOURNAL)
    words = ("--work", 1, "--request", 1, "--note", "a file", "--file")
    refused = [desk("outcome", *words, file, "--result", "answered"), desk("outcome", *words, folder / "gone.pdf", "--result", "downloaded")]
    still = desk.work()["requests"][0]["outcome"]
    desk("outcome", *words, file, "--result", "downloaded")
    named = desk.next()
    desk("choose", "--work", 1, "--address", JOURNAL, "--why", "it gave a PDF")
    return (all("--file is the file" in told for told in refused) and still is None
            and all(told.startswith("offer {0}, which came from {1}".format(file.as_posix(), JOURNAL)) for told in (named, desk.next())))


@check("not_loaded", "a page that did not load is recorded with the browser's own error address, for that result only, and is asked again")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk("start", "--work", 1)
    error = "chrome-error://chromewebdata/"
    wrong = desk.ask(JOURNAL, "nothing", "--at", error)
    desk("outcome", "--work", 1, "--request", 1, "--result", "failed", "--note", "nothing came", "--at", error)
    made = desk.work()["requests"][0]
    again = desk("request", "--work", 1, "--address", JOURNAL)
    return ("record --result failed" in wrong and (made["outcome"], made["at"]) == ("failed", error) and "GO: open" in again
            and set(fetch.read_services(desk.store)) & {"", "chromewebdata"} == set())


@check("check_passed", "a human check that was passed in the window opens its request again and its service for all, while another request is not "
                       "open, a later refusal stays, and only a check ends so")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk("start", "--work", 1)
    desk.ask(JOURNAL, "refused", "--sign", "captcha", "--at", JOURNAL)
    desk("request", "--work", 1, "--address", LIBRARY)
    busy = desk("passed", "--work", 1, "--request", 1)
    desk("outcome", "--work", 1, "--request", 2, "--result", "nothing", "--note", "no copy")
    told = desk("passed", "--work", 1, "--request", 1)
    entry, reopened = fetch.read_services(desk.store)["journal.example"], desk.work()["requests"][0]
    desk("outcome", "--work", 1, "--request", 1, "--result", "refused", "--sign", "http-403", "--note", "denied", "--at", JOURNAL)
    other = desk("passed", "--work", 1, "--request", 1)
    stops = fetch.read_services(desk.store)["journal.example"]
    desk("allow", "--service", "journal.example", "--refusal", stops["refused"]["id"], "--words", "go on")
    desk("request", "--work", 1, "--address", JOURNAL + "/2")
    desk("outcome", "--work", 1, "--request", 3, "--result", "refused", "--sign", "captcha", "--note", "a check", "--at", JOURNAL)
    fetch.keep_refusal(desk.store, "journal.example", "http-429", "from another queue")
    newer = desk("passed", "--work", 1, "--request", 3)
    return ("has no outcome yet" in busy and "record what the window shows" in told and entry["refused"] is None
            and entry["refusals"][0]["allowed"]["words"] == "the check was passed in the browser window" and reopened["outcome"] is None
            and "sign" not in reopened and "did not end at a human check" in other and len(stops["refusals"]) == 2
            and "refused another request" in newer and fetch.read_services(desk.store)["journal.example"]["refused"]["sign"] == "http-429")


@check("another_work_goes_on", "a chosen file that is another work is refused, and the search goes on with the next address")
def _(folder):
    desk = Desk(folder, REVIEWS)
    desk("start", "--work", 1)
    (folder / "wrong.pdf").write_bytes(WRONG)
    desk.ask(JOURNAL, "downloaded")
    desk("choose", "--work", 1, "--address", JOURNAL, "--why", "the journal's own file")
    told = desk("offer", "--work", 1, "--file", folder / "wrong.pdf", "--from", JOURNAL)
    return "is another work" in told and desk.work()["state"] == "searching" and desk.next().startswith("request " + LIBRARY)


@check("audit_shown", "a saved study's answer, the queue's list and its report show what Audit Science lists about it; one it gave no answer about "
                      "is saved too")
def _(folder):
    desk, found = Desk(folder, REVIEWS, DEFECTS), {"result": "findings", "page": "https://audit.science/paper/PMC7000001", "notices": [], "findings": [
        {"id": 9, "page": "https://audit.science/finding/9", "severity": "critical", "title": "Finding 9"}]}
    told = []
    for number, (data, address, answer) in enumerate(((GOOD, JOURNAL, found), (WRONG, "https://journal.example/defects", None)), 1):
        desk("start", "--work", number)
        file = folder / "copy-{0}.pdf".format(number)
        file.write_bytes(data)
        desk.ask(address, "downloaded", work=number)
        desk("choose", "--work", number, "--address", address, "--why", "the journal's own file")
        with mock.patch.object(fetch.study_audit, "look_up", lambda ids, ask: answer) if answer else contextlib.nullcontext():
            told.append(desk("offer", "--work", number, "--file", file, "--from", address, "--field", "computer_science/software"))
    report = desk("report").rpartition("## Audit Science")[2]
    return ([desk.work(n)["state"] for n in (1, 2)] == ["saved", "saved"] and '"audit": "findings: 1 critical; https://audit.science/paper/' in told[0]
            and '"audit": "not checked: no answer from audit.science' in told[1] and "- Work 1: findings: 1 critical" in report
            and "- Work 2: not checked" in report and "No saved study was looked up." in Desk(folder / "none", REVIEWS)("report"))


if __name__ == "__main__":
    sys.exit(check.main())
