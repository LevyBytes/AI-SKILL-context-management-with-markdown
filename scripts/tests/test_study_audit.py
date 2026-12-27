#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/studies/study_audit.py: what an answer of Audit Science says about a study.

The answers here are made up in the form that the site's own pages read. How study_fetch.py asks, saves and asks again is tested
in test_study_fetch.py.
"""

from __future__ import annotations

import json
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("self_improvement/research/studies/study_audit.py")
check = support.Checks()

IDS = {"doi": "10.5555/reviews", "arxiv": None, "openalex": "W4000000001", "pmid": "30000001", "pmcid": "PMC7000001", "url": None}
OTHER = {"paper_id": "PMC7000002", "paper_doi": "10.5555/defects", "paper_title": "Defects Nobody Reports"}


def finding(number: int, severity: str = "critical", **more) -> dict:
    """A finding as a list of the site shows it, about the study of IDS unless more says otherwise."""
    return dict({"id": number, "paper_id": "PMC7000001", "paper_doi": "10.5555/Reviews", "paper_title": "Reviews That Teach",
                 "effective_severity": severity, "conclusion_impact": "undermines_key_figure", "issue_type": "impossible_statistics",
                 "title": "t{0}".format(number), "lay_title": "A mean that\n no sample gives", "summary": "s", "lay_summary": "Table 2.",
                 "created_at": "2026-12-18T16:31:46Z"}, **more)


class Site:
    """The site: its findings, the studies that each involves by the site's own ID and DOI, and the flags of its studies' pages."""

    def __init__(self, findings: list, involved: dict | None = None, **flags):
        self.findings, self.involved, self.flags, self.asked = findings, involved or {}, flags, []

    def studies(self, item: dict) -> list:
        return [{"pmcid": item["paper_id"], "doi": item["paper_doi"]}] + self.involved.get(item["id"], [])

    def __call__(self, url: str) -> bytes | None:
        self.asked.append(url)
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        if parts.path == "/rpc/findings.list":
            words = query["q"].lower()
            hits = [f for f in self.findings if any(words in "{0} {1}".format(s["pmcid"], s["doi"]).lower() for s in self.studies(f))]
            return json.dumps({"items": hits, "total": len(hits)}).encode()
        if parts.path == "/rpc/findings.get":
            return json.dumps({"linked_papers": next(self.studies(f) for f in self.findings if f["id"] == int(query["id"]))}).encode()
        shown = [f for f in self.findings if query["pmcid"] in [s["pmcid"] for s in self.studies(f)]]
        return json.dumps({"paper": dict({"pmcid": query["pmcid"]}, **self.flags), "headline_findings": shown,
                           "author_diagnostics": [], "inconsequential_findings": []}).encode() if shown else None


@check("finding_read", "a study with findings gets each one with its page, the worst first, the journal's notices and its PubPeer page")
def _(folder):
    site = Site([finding(7, "high"), finding(9)], is_retracted=True, has_correction=False, is_on_pubpeer=True,
                pubpeer_url="https://pubpeer.com/publications/1")
    answer = S.look_up(IDS, site)
    first = answer["findings"][0]
    return (answer["result"] == "findings" and [f["id"] for f in answer["findings"]] == [9, 7] and answer["notices"] == ["retraction"]
            and answer["page"] == "https://audit.science/paper/PMC7000001" and answer["pubpeer"] == "https://pubpeer.com/publications/1"
            and first == {"id": 9, "page": "https://audit.science/finding/9", "severity": "critical", "effect": "undermines key figure",
                          "issue": "impossible statistics", "title": "A mean that no sample gives", "summary": "Table 2.",
                          "published": "2026-12-18"} and len(site.asked) == 2)


@check("none_listed", "a study without a finding takes one request, also when the search shows a study whose DOI only begins the same")
def _(folder):
    empty, near = Site([]), Site([finding(3, paper_id="PMC7000009", paper_doi="10.5555/reviews.2")])
    return (S.look_up(IDS, empty) == {"result": "none listed"} and len(empty.asked) == 1
            and S.look_up(IDS, near) == {"result": "none listed"})


@check("linked_study", "a finding about another study that involves this one is found, and says whose finding it is")
def _(folder):
    site = Site([finding(5, **OTHER)], {5: [{"pmcid": "PMC7000001", "doi": "10.5555/reviews"}]})
    answer = S.look_up(IDS, site)
    line = S.statement(S.keep(None, answer, "2026-12-26"))
    return (answer["findings"][0]["about"] == {"title": "Defects Nobody Reports", "doi": "10.5555/defects"}
            and answer["page"].endswith("/PMC7000001") and line.startswith("findings on another study that involve this one: 1 critical"))


@check("searched_by", "the site is searched by DOI, else arXiv's DOI, else the PubMed Central or PubMed ID; without any, it is not asked")
def _(folder):
    names = [S.search_name(ids) for ids in (IDS, {"arxiv": "2609.26532", "pmid": "1"}, {"doi": None, "pmcid": "PMC7000001", "pmid": "1"},
                                            {"pmid": "30000001"}, {"openalex": "W4000000001"})]
    by_key = S.look_up({"pmcid": "PMC7000001"}, Site([finding(4)]))
    odd = Site([])
    S.look_up({"doi": "10.1002/(sici)1&q=<4:aid#1>"}, odd)
    return (names == ["10.5555/reviews", "10.48550/arXiv.2609.26532", "PMC7000001", "PMID30000001", ""] and by_key["result"] == "findings"
            and S.look_up({"openalex": "W4000000001"}, None) == {"result": "no ID"}
            and dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(odd.asked[0]).query))["q"] == "10.1002/(sici)1&q=<4:aid#1>")


@check("changed_form", "an answer that is not found or has another form is never read as a study without findings")
def _(folder):
    def refused(answers: list) -> bool:
        try:
            S.look_up(IDS, lambda url: answers.pop(0))
        except S.Unreadable:
            return True
        return False
    listed = json.dumps({"items": [finding(9)], "total": 1}).encode()
    page = {"paper": {}, "headline_findings": [], "author_diagnostics": [], "inconsequential_findings": []}
    return all(refused(answers) for answers in (
        [None], [b"<html>"], [b"\xff\xfe{}"], [b"[]"], [b"{}"], [b'{"items": null, "total": 0}'], [b'{"results": [], "total": 0}'],
        [b'{"items": ["x"], "total": 1}'],
        [listed, None], [listed, b"{}"], [listed, json.dumps(page).encode()],
        [json.dumps({"items": [finding(9, **OTHER)], "total": 1}).encode(), b'{"finding": {}}']))


@check("studies_named", "a hit or a linked study without its ID or its DOI field, as after a new name for either, is never read as a study without "
                       "findings, also not when the other field matches; a study that has no DOI is")
def _(folder):
    def answer(hit: dict, linked: dict) -> str:
        answers = [json.dumps({"items": [dict({"id": 9}, **hit)], "total": 1}).encode(), json.dumps({"linked_papers": [linked]}).encode()]
        try:
            return S.look_up(IDS, lambda url: answers.pop(0))["result"]
        except S.Unreadable as err:
            return "unreadable" if "without its ID" in str(err) else str(err)
    other, linked = {"paper_id": "PMC7000002", "paper_doi": "10.5555/defects"}, {"pmcid": "PMC7000002", "doi": "10.5555/defects"}
    hits = ({}, {"study": "PMC7000001", "paper_doi": "10.5555/defects"}, {"paper_id": "PMC7000002"}, {"paper_id": "", "paper_doi": None},
            {"paper_id": "PMC7000002", "paper_doi": 5})
    links = ({"doi": "10.5555/reviews"}, {"pmcid": "PMC7000002"}, {"pmcid": None, "doi": "10.5555/reviews"})
    return ([answer(hit, linked) for hit in hits] == ["unreadable"] * 5 and [answer(other, one) for one in links] == ["unreadable"] * 3
            and answer(other, linked) == answer({"paper_id": "PMC7000002", "paper_doi": None}, {"pmcid": "PMC7000003", "doi": None}) == "none listed")


@check("every_hit_asked", "of a full page of hits on other studies each is asked about, so that the last one is found too; when the site has more hits "
                          "than it shows, nothing is known")
def _(folder):
    hits = [finding(n, paper_id="PMC80000{0}".format(n), paper_doi="10.5555/other.{0}".format(n)) for n in range(10, 30)]
    mine = [{"pmcid": "PMC7000001", "doi": "10.5555/reviews"}]
    asked, outcomes = [], []
    for total, involved in ((20, {}), (20, {29: mine}), (31, {}), (31, {29: mine})):
        site = Site(hits, involved)

        def answered(url, site=site, total=total):
            if "/rpc/findings.list" in url:
                site.asked.append(url)
                return json.dumps({"items": hits, "total": total}).encode()
            return site(url)
        try:
            outcomes.append(S.look_up(IDS, answered)["result"])
        except S.Unreadable as err:
            outcomes.append("31 studies" in str(err) and "shows 20" in str(err))
        asked.append(len(site.asked))
    return outcomes == ["none listed", "findings", True, "findings"] and asked == [21, 22, 21, 22]


@check("outage_keeps_finding", "when the site gives no answer the earlier one stays, with that said beside it; the next answer replaces both")
def _(folder):
    had = S.keep(None, S.look_up(IDS, Site([finding(9)])), "2026-12-01")
    out = S.keep(had, {"result": "no answer", "why": "HTTP 503"}, "2026-12-26")
    never = S.keep(None, {"result": "no answer", "why": "HTTP 503"}, "2026-12-26")
    back = S.keep(out, {"result": "none listed"}, "2026-12-27")
    return (out["findings"] == had["findings"] and out["checked"] == "2026-12-01" and out["unanswered"] == {"checked": "2026-12-26", "why": "HTTP 503"}
            and S.statement(out) == S.statement(had) and never["result"] == "no answer" and "not checked" in S.statement(never)
            and back == {"source": "https://audit.science", "checked": "2026-12-27", "result": "none listed"} and S.changes(had, out) == [])


@check("statements", "the one line names the counts, the notice, the page and the date, and an empty list never reads as a sound study")
def _(folder):
    full = S.keep(None, S.look_up(IDS, Site([finding(7, "high"), finding(9), finding(8)], has_correction=True)), "2026-12-26")
    none = S.statement(S.keep(None, {"result": "none listed"}, "2026-12-26"))
    return (S.statement(full) == "findings: 2 critical, 1 high; journal notice: correction; https://audit.science/paper/PMC7000001, "
            "checked 2026-12-26" and none == "no finding listed on audit.science, checked 2026-12-26"
            and "no ID" in S.statement(S.keep(None, {"result": "no ID"}, "2026-12-26")))


@check("changes_told", "a later check names a new finding, one that the site took back, and a new notice")
def _(folder):
    old = S.keep(None, S.look_up(IDS, Site([finding(7, "high")])), "2026-12-01")
    new = S.keep(old, S.look_up(IDS, Site([finding(9)], is_retracted=True)), "2026-12-26")
    lines = S.changes(old, new)
    return (len(lines) == 3 and lines[0].startswith("new critical finding: A mean") and "finding/9" in lines[0]
            and lines[1].startswith("no longer listed: ") and "finding/7" in lines[1] and lines[2] == "new notice of the journal: retraction"
            and S.changes(new, new) == [])


if __name__ == "__main__":
    sys.exit(check.main())
