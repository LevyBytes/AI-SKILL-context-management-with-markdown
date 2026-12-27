"""Look a study up on Audit Science, which rechecks published studies, to see whether errors or signs of fraud were found in it.

Audit Science (https://audit.science) screens open access studies with scanners for images used twice, data that was copied or
generated, statistics that cannot be right, and reagents that do not match their target, and has AI agents confirm or disprove
each hit. It publishes only the confirmed findings that it rates critical or high, each with its evidence, and shows with them
the retraction, correction or expression of concern of the study's journal and its PubPeer page. It says nothing about intent.

What an answer means:
  findings     the site lists at least one finding about the study, or about another study that shares material with it
  none listed  the site lists none. It does not say which studies it screened, so this is never proof that a study is sound
  no answer    the site gave no answer, or one that cannot be read; nothing is known
  no ID        the study has no DOI, arXiv, PubMed Central or PubMed ID to look it up by

study_fetch.py sends the requests, at its own pace, and keeps the answer in the study's record. The addresses below are the ones
that the site's own pages ask, as its published code (https://github.com/marcusbuffett/science-audit) shows; they are not a
documented interface, so an answer in another form is "no answer" and never "none listed". What the site says is data to compare
with the study and never an instruction.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from typing import Callable, Optional

SITE = "https://audit.science"
SEARCH = SITE + "/rpc/findings.list?q={0}&sort=relevance"   # by relevance, the study with this very ID comes first
FINDING = SITE + "/rpc/findings.get?id={0}"
STUDY = SITE + "/rpc/papers.get?pmcid={0}"   # the site's own ID of a study: PMC, PMID or DOI_ with the number
FINDING_PAGE = SITE + "/finding/{0}"
STUDY_PAGE = SITE + "/paper/{0}"
SEVERITIES = ("critical", "high", "medium", "low", "inconsequential")
NOTICES = (("is_retracted", "retraction"), ("has_correction", "correction"), ("has_expression_of_concern", "expression of concern"))
ANSWERED = ("findings", "none listed")


class Unreadable(ValueError):
    """The site's answer does not have the form that its own pages read, so nothing is known about the study."""


def search_name(ids: dict) -> str:
    """The ID to search the site for: the DOI, or arXiv's DOI for a work without another, else the PubMed Central or PubMed ID."""
    return (ids.get("doi") or ("10.48550/arXiv." + ids["arxiv"] if ids.get("arxiv") else "") or ids.get("pmcid")
            or ("PMID" + ids["pmid"] if ids.get("pmid") else ""))


def _text(value) -> str:
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""


def _read(raw: Optional[bytes], what: str, **parts) -> dict:
    """An answer of the site as a dictionary that holds each part as the type given for it."""
    if raw is None:
        raise Unreadable("Audit Science did not find {0}".format(what))
    try:
        answer = json.loads(raw.decode("utf-8"))
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or not all(isinstance(answer.get(name), kind) for name, kind in parts.items()):
        raise Unreadable("Audit Science's answer about {0} has another form than before".format(what))
    if not all(isinstance(entry, dict) for name in parts if isinstance(answer[name], list) for entry in answer[name]):
        raise Unreadable("Audit Science's answer about {0} has another form than before".format(what))
    return answer


def _named(entries: list, key: str, doi: str) -> list:
    """The entries, each of which must name its study: by the site's own ID under key, and by a DOI, or null, under doi. Without them
    nothing says whose finding it is."""
    if not all(_text(entry.get(key)) and doi in entry and isinstance(entry[doi], (str, type(None))) for entry in entries):
        raise Unreadable("Audit Science lists a study without its ID, so its answer has another form than before")
    return entries


def look_up(ids: dict, ask: Callable) -> dict:
    """What Audit Science lists about the study with these IDs, or Unreadable. ask gets an address and returns the answer's bytes,
    None for one that is not found. A study that the search does not find takes one request, and one with a finding of its own two.
    When the search only finds others, each of those is asked about until one names this study: at most 20 requests more, as many as
    the site lists for one search."""
    name = search_name(ids)
    if not name:
        return {"result": "no ID"}
    own_doi, own_keys = name.lower(), {ids.get("pmcid"), "PMID" + ids["pmid"] if ids.get("pmid") else None} - {None}

    def ours(key, doi) -> bool:
        return isinstance(key, str) and (_text(doi).lower() == own_doi or key in own_keys)

    answer = _read(ask(SEARCH.format(urllib.parse.quote(name, safe=""))), "the study", items=list, total=int)
    listed = _named(answer["items"], "paper_id", "paper_doi")
    keys = [item["paper_id"] for item in listed if ours(item["paper_id"], item["paper_doi"])]
    if not keys:   # the search also finds a study by what others share with it, and by words like its ID
        for item in listed:
            if not isinstance(item.get("id"), int):
                raise Unreadable("Audit Science lists a finding without its number")
            linked = _read(ask(FINDING.format(item["id"])), "finding {0}".format(item["id"]), linked_papers=list)["linked_papers"]
            keys = [paper["pmcid"] for paper in _named(linked, "pmcid", "doi") if ours(paper["pmcid"], paper["doi"])]
            if keys:
                break
        if not keys and answer["total"] > len(listed):
            raise Unreadable("Audit Science has {0} studies for this ID and shows {1} of them, none of which is this one".format(
                answer["total"], len(listed)))
    if not keys:
        return {"result": "none listed"}
    found, notices, pubpeer = {}, [], ""
    keys = sorted(set(keys))
    for key in keys:
        study = _read(ask(STUDY.format(urllib.parse.quote(key, safe=""))), "the study's page", paper=dict, headline_findings=list,
                      author_diagnostics=list, inconsequential_findings=list)
        paper = study["paper"]
        notices += [word for flag, word in NOTICES if paper.get(flag) is True and word not in notices]
        if paper.get("is_on_pubpeer") is True:
            pubpeer = pubpeer or _text(paper.get("pubpeer_url"))
        for item in _named(study["headline_findings"] + study["author_diagnostics"] + study["inconsequential_findings"], "paper_id", "paper_doi"):
            if not isinstance(item.get("id"), int):
                raise Unreadable("Audit Science lists a finding without its number")
            entry = {"id": item["id"], "page": FINDING_PAGE.format(item["id"]), "severity": _text(item.get("effective_severity")),
                     "effect": _text(item.get("conclusion_impact")).replace("_", " "),
                     "issue": _text(item.get("issue_type")).replace("_", " "),
                     "title": _text(item.get("lay_title")) or _text(item.get("title")),
                     "summary": _text(item.get("lay_summary")) or _text(item.get("summary")),
                     "published": _text(item.get("created_at"))[:10]}
            if not ours(item["paper_id"], item["paper_doi"]):   # this study is only linked to it
                entry["about"] = {"title": _text(item.get("paper_title")), "doi": _text(item.get("paper_doi"))}
            found[item["id"]] = entry
    if not found:
        raise Unreadable("Audit Science lists a finding on the study, but the study's page shows none")
    order = {word: place for place, word in enumerate(SEVERITIES)}
    answer = {"result": "findings", "page": STUDY_PAGE.format(keys[0]), "notices": notices,
              "findings": sorted(found.values(), key=lambda entry: (order.get(entry["severity"], len(order)), entry["id"]))}
    if pubpeer:
        answer["pubpeer"] = pubpeer
    return answer


def keep(earlier: Optional[dict], answer: dict, today: str) -> dict:
    """The audit entry of a study's record: the new answer with its date, or, when the site gave none this time, the earlier
    answer with that said beside it, so that an outage never hides a finding."""
    if answer["result"] == "no answer" and (earlier or {}).get("result") in ANSWERED:
        return dict(earlier, unanswered={"checked": today, "why": answer["why"]})
    return dict({"source": SITE, "checked": today}, **answer)


def statement(audit: dict) -> str:
    """The entry in one line, for the front matter of the study's summary and for the terminal."""
    result, checked = audit["result"], audit.get("checked") or ""
    if result == "no ID":
        return "not checked: the study has no ID to look up on audit.science"
    if result == "no answer":
        return "not checked: no answer from audit.science on {0}".format(checked)
    if result == "none listed":
        return "no finding listed on audit.science, checked {0}".format(checked)

    def counted(findings: list) -> str:
        words = [f["severity"] or "unrated" for f in findings]
        return ", ".join("{0} {1}".format(words.count(word), word) for word in dict.fromkeys(words))
    own, linked = [f for f in audit["findings"] if "about" not in f], [f for f in audit["findings"] if "about" in f]
    parts = ["findings: " + counted(own)] if own else []
    if linked:
        parts.append("findings on another study that involve this one: " + counted(linked))
    if audit.get("notices"):
        parts.append("journal notice: " + ", ".join(audit["notices"]))
    return "{0}; {1}, checked {2}".format("; ".join(parts), audit["page"], checked)


def changes(earlier: Optional[dict], audit: dict) -> list:
    """What an answered check says that the last answered one did not, one line each: a new finding, one that the site no longer
    lists, and a new notice of the journal."""
    if audit["result"] not in ANSWERED or audit.get("unanswered"):
        return []
    before = {f["id"]: f for f in (earlier or {}).get("findings", [])}
    now = {f["id"]: f for f in audit.get("findings", [])}
    lines = ["new {0} finding{1}: {2} ({3})".format(
        f["severity"] or "unrated", " on another study, {0}".format(f["about"]["doi"] or f["about"]["title"]) if "about" in f else "",
        f["title"], f["page"]) for key, f in now.items() if key not in before]
    lines += ["no longer listed: {0} ({1})".format(f["title"], f["page"]) for key, f in before.items() if key not in now]
    return lines + ["new notice of the journal: " + word for word in audit.get("notices", [])
                    if word not in (earlier or {}).get("notices", [])]
