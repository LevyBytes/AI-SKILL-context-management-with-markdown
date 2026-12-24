#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/studies/study_fetch.py."""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("self_improvement/research/studies/study_fetch.py")


def run_self_test(work: Path) -> int:
    """Run the self-test offline, with cases that must pass and cases that must be refused, in an approved folder."""
    import types
    from unittest import mock

    real_browser_page = S._browser_page  # the browser checks drive the real function against a fake Playwright
    real_pause, real_mark = S.pause_before_work, S.mark_work_done  # the pause check drives them with a fake clock
    real_identity = S.check_identity  # most fixtures hold no study's text, so only the identity checks drive the real one
    module = sys.modules[S.__name__]
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="study-fetch-fixtures-", dir=work))
    checks = []

    def check(code: str, detail: str):
        def register(func):
            checks.append((code, detail, func))
            return func
        return register

    def raises(func: Callable, pattern: str) -> bool:
        try:
            func()
        except S.StudyError as err:
            return re.search(pattern, str(err)) is not None
        return False

    atom = ('<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom"><entry>'
            '<id>http://arxiv.org/abs/2609.26532v2</id><title>REFLEX with Jev:\n Selective Control</title>'
            '<published>2026-09-20T00:00:00Z</published><author><name>A. Author</name></author>'
            '<arxiv:primary_category term="cs.AI"/></entry></feed>').encode("utf-8")
    work_arxiv = {"id": "https://openalex.org/W7214081128", "doi": "https://doi.org/10.48550/arxiv.2609.26532",
                  "display_name": "REFLEX with Jev: Selective Control", "type": "preprint",
                  "primary_topic": {"display_name": "AI-based Problem Solving", "score": 0.81,
                                    "subfield": {"display_name": "Artificial Intelligence"},
                                    "field": {"display_name": "Computer Science"},
                                    "domain": {"display_name": "Physical Sciences"}}}
    work_doi = {"id": "https://openalex.org/W4236726206", "doi": "https://doi.org/10.1509/jmr.13.0350",
                "display_name": "Valuable Virality", "type": "article",
                "primary_topic": {"display_name": "Digital Marketing", "score": 0.99,
                                  "subfield": {"display_name": "Marketing"},
                                  "field": {"display_name": "Business, Management and Accounting"},
                                  "domain": {"display_name": "Social Sciences"}}}
    work_editorial = {"id": "https://openalex.org/W2741234567", "doi": "https://doi.org/10.3389/fpsyg.2017.01197",
                      "display_name": "Commentary: Aesthetic Pleasure versus Interest", "type": "editorial",
                      "primary_topic": {"field": {"display_name": "Neuroscience"},
                                        "subfield": {"display_name": "Cognitive Neuroscience"}}}
    editorial_name = "commentary-aesthetic-pleasure-versus-interest"

    body_text = "<p>" + "Researchers revived a moss buried in Antarctic ice for 1,500 years. " * 8 + "</p>"

    def page(head: str) -> bytes:
        return ("<html><head>" + head + "</head><body>" + body_text + "</body></html>").encode("utf-8")

    article_head = '<meta property="og:type" content="article"><meta property="og:title" content="A Story">'
    dated = '<meta property="article:published_time" content="2025-01-02T08:00:00Z">'
    news_page = page('<meta charset="utf-8"><title>Moss revived | BAS</title>'
                     '<meta property="og:type" content="article">'
                     '<meta property="og:title" content="Antarctic moss revived after centuries">'
                     '<meta property="og:site_name" content="British Antarctic Survey">'
                     '<meta property="article:published_time" content="2014-03-17T10:00:00+00:00">'
                     '<meta property="article:tag" content="Moss"><meta name="author" content="Press Office">'
                     '<link rel="canonical" href="https://www.bas.ac.uk/news/moss/">'
                     '<script type="application/ld+json">{"@context": "https://schema.org", "@graph": '
                     '[{"@type": "NewsArticle", "headline": "Moss", "datePublished": "2014-03-17"}]}</script>')

    def web_network(pages: dict):
        def fake(url: str, **_):
            if url in pages:
                return pages[url], url, "utf-8"
            raise S.StudyError("example.test has no page at that address (HTTP 404).")
        return mock.patch.object(module, "fetch_page", side_effect=fake)

    fixture_pdf = b"%PDF-1.7 fixture\n%%EOF\n"

    def network(openalex_works: dict, calls: Optional[list] = None, csl: Optional[dict] = None,
                served: Optional[dict] = None):
        def fake(url: str, label: str, accept: Optional[str] = None, **_):
            if calls is not None:
                calls.append(label)
            if served and url in served:
                return served[url]
            if "export.arxiv.org" in url:
                return atom
            if "arxiv.org/" in url:
                raise AssertionError("an arXiv full text was requested")
            if url.startswith("https://doi.org/"):
                return json.dumps(csl).encode("utf-8") if csl and accept == S.CSL_ACCEPT else None
            for key, work_record in openalex_works.items():
                if urllib.parse.unquote(url).endswith(key):
                    return json.dumps(work_record).encode("utf-8")
            return None
        return mock.patch.object(module, "http_get", side_effect=fake)

    def run(patch, func):
        S._last_arxiv[0] = S._last_core[0] = S._last_s2[0] = S._last_crossref[0] = S._last_openalex[0] = S._last_openaire[0] = 0.0
        S._last_pubmed[0] = 0.0
        S._stopped.clear()
        S._arxiv_cache.clear()
        S._core_cache.clear()
        S._s2_cache.clear()
        S._openaire_cache.clear()
        S.use_keys(None)
        offline = mock.patch.object(module, "_request", side_effect=S.StudyError("offline self-test: no network"))
        # arXiv's browser requests reach the same faked http_get as every other request
        browser = mock.patch.object(module, "browser_get", side_effect=lambda url, label="arXiv", **_:
                                    module.http_get(url, label))
        same = mock.patch.object(module, "check_identity", side_effect=lambda record, data, source="", version=None: {
            "verdict": "match", "version": version or "unknown", "why": []})
        clock, waited = time, []   # the real module, whose name the fake one takes; a faked wait moves its clock on
        with offline, browser, same, patch, mock.patch.object(module, "time") as fake_time:
            fake_time.time.side_effect, fake_time.localtime.side_effect = lambda: clock.time() + sum(waited), clock.localtime
            fake_time.sleep.side_effect = waited.append
            fake_time.monotonic.return_value = 100.0
            fake_time.strftime.return_value = "2026-11-26"
            return func()

    @check("id_forms", "arXiv, DOI and OpenAlex IDs are read bare, prefixed and from URLs")
    def _():
        arxiv = ["2609.26532", "2609.26532v2", "arXiv:2609.26532", "https://arxiv.org/abs/2609.26532v2",
                 "https://arxiv.org/pdf/2609.26532v1.pdf", "https://arxiv.org/html/2609.26532v1",
                 "10.48550/arXiv.2609.26532", "https://doi.org/10.48550/arXiv.2609.26532"]
        dois = ["10.1509/JMR.13.0350", "doi:10.1509/jmr.13.0350", "https://doi.org/10.1509/jmr.13.0350",
                "https://dx.doi.org/10.1509%2Fjmr.13.0350"]
        alex = ["W4236726206", "https://openalex.org/W4236726206", "https://api.openalex.org/works/w4236726206"]
        return (all(S.parse_identifier(v)["value"] == "2609.26532" for v in arxiv)
                and S.parse_identifier("2609.26532v2")["version"] == 2
                and S.parse_identifier("hep-th/9901001")["value"] == "hep-th/9901001"
                and all(S.parse_identifier(v) == {"type": "doi", "value": "10.1509/jmr.13.0350", "version": None}
                        for v in dois)
                and all(S.parse_identifier(v)["value"] == "W4236726206" for v in alex)
                and all(S.parse_identifier(v) == {"type": "pmcid", "value": "PMC8861750", "version": None} for v in
                        ["PMC8861750", "pmcid:pmc8861750", "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8861750/",
                         "https://pmc.ncbi.nlm.nih.gov/articles/PMC8861750/"])
                and all(S.parse_identifier(v) == {"type": "pmid", "value": "35308941", "version": None} for v in
                        ["pmid:35308941", "https://pubmed.ncbi.nlm.nih.gov/35308941/"]))

    @check("id_rejected", "unreadable text and other schemes are refused; another site's address is a web article")
    def _():
        return (S.parse_identifier("https://example.test/paper/1") == {"type": "web", "value": "https://example.test/paper/1",
                                                                     "version": None}
                and raises(lambda: S.parse_identifier("ftp://example.test/paper"), "Could not read")
                and raises(lambda: S.parse_identifier("https://example.test:99999/x"), "Not a web address")
                and raises(lambda: S.parse_identifier("not an id"), "Could not read"))

    @check("scholarly_host_pages", "a scholarly host's page that names no work is a web page; a work's address "
                                   "without a readable ID is refused")
    def _():
        pages = ["https://www.ncbi.nlm.nih.gov/books/NBK25497/", "https://arxiv.org/help/api/user-manual",
                 "https://pubmed.ncbi.nlm.nih.gov/help/", "https://europepmc.org/RestfulWebService"]
        works = ["https://arxiv.org/abs/not-an-id", "https://www.ncbi.nlm.nih.gov/pmc/articles/12345/",
                 "https://pmc.ncbi.nlm.nih.gov/articles/", "https://openalex.org/works/X1",
                 "https://europepmc.org/article/MED/35308941", "https://doi.org/not-a-doi",
                 "https://pubmed.ncbi.nlm.nih.gov/3530894l/", "https://www.ncbi.nlm.nih.gov/pubmed/35308941"]
        return (all(S.parse_identifier(v) == {"type": "web", "value": v, "version": None} for v in pages)
                and all(raises(lambda v=v: S.parse_identifier(v), "Could not read") for v in works)
                and S.parse_identifier("https://pmc.ncbi.nlm.nih.gov/articles/PMC8861750/")["type"] == "pmcid")

    @check("folder_id", "DOI first, then arXiv, then OpenAlex; old-style arXiv and long DOIs stay stable")
    def _():
        long_doi = "10.1002/(sici)1097-4571(199806)49:8<693::aid-asi4>3.0.co;2-o-with-a-very-long-tail"
        slug = S.doi_slug(long_doi)
        return (S.primary_id({"doi": "10.1509/jmr.13.0350", "arxiv": "2609.26532"}) == ("doi", "10.1509_jmr.13.0350")
                and S.primary_id({"arxiv": "hep-th/9901001", "openalex": "W1"}) == ("arxiv", "hep-th_9901001")
                and S.primary_id({"openalex": "W4236726206"}) == ("openalex", "W4236726206")
                and len(slug) == 64 and slug == S.doi_slug(long_doi.upper()) and re.match(r"^[a-z0-9._-]+$", slug))

    @check("custom_field", "--field is <main subject>/<sub topic>, each one or two words joined by _ within 32 "
                           "characters; a table folder or an OpenAlex subfield's slug takes the table's names")
    def _():
        ok = (S.resolve_field("business/viral_marketing", None) == ("business/viral_marketing", "business",
                                                                  "viral_marketing", "custom")
              and S.resolve_field("planetary_sciences/space", None) == (
                  "planetary_sciences/space", "Earth and Planetary Sciences", "Space and Planetary Science", "custom")
              and S.resolve_field("space-and-planetary-science", None)[0] == "planetary_sciences/space"
              and S.resolve_field("biology/biotechnology", None)[2] == "Biotechnology"
              and S.resolve_field("marketing", None)[0] == "business/marketing")
        bad = ["game_design", "computer_science", "earth-and-planetary-sciences", "a/b/c", "Business/x", "/x", "x/",
               "a/three_word_topic", "a/" + "b" * 33, "two__under/x", ""]
        return ok and all(raises(lambda v=v: S.resolve_field(v, None), "--field must") for v in bad)

    @check("openalex_field", "OpenAlex's subfield gives <main subject>/<sub topic> by ID or name; every table name "
                             "has at most two words; an unknown or missing subfield is refused")
    def _():
        def topic(name, number=None):
            subfield = dict({"display_name": name}, **({"id": "https://openalex.org/subfields/{0}".format(number)}
                                                        if number else {}))
            return {"primary_topic": {"field": {"display_name": "x"}, "subfield": subfield}}
        names = list(S.FIELD_SUBJECTS.values()) + [t for _, t in S.SUBFIELD_TOPICS.values()]
        folders = [S.subfield_folder(k) for k in S.SUBFIELD_TOPICS]
        return (S.resolve_field(None, work_doi) == ("business/marketing", "Business, Management and Accounting",
                                                  "Marketing", "openalex")
                and S.resolve_field(None, topic("Space and Planetary Science"))[0] == "planetary_sciences/space"
                and S.resolve_field(None, topic("A renamed subfield", 2406))[0] == "biology/virology"
                and S.resolve_field(None, topic("Immunology", 2403))[0] == "biology/immunology"
                and set(S.FIELD_SUBJECTS) == set(S.OPENALEX_FIELDS) and len(S.SUBFIELD_TOPICS) == 252
                and all(k // 100 in S.FIELD_SUBJECTS for k in S.SUBFIELD_TOPICS)
                and all(len(n) <= S.CUSTOM_FIELD_MAX and S.CUSTOM_FIELD_RE.match(n) for n in names)
                and sorted({f for f in folders if folders.count(f) > 1}) == ["biology/biotechnology"]
                and raises(lambda: S.resolve_field(None, topic("Space Law")), "no folder")
                and raises(lambda: S.resolve_field(None, {"primary_topic": None}), "no field"))

    @check("layout_arxiv", "an arXiv preprint lands in <field>/<the name its main title gives>/ with its one record and "
                           "no saved lookups; its full text is never requested but listed for the browser, and the "
                           "PDF added from there is the study itself")
    def _():
        root = temporary / "arxiv"
        net = lambda: network({"doi:10.48550/arxiv.2609.26532": work_arxiv})
        result = run(net(), lambda: S.save_study("https://arxiv.org/abs/2609.26532", root))
        folder = root / "studies" / "computer_science" / "artificial_intelligence" / "reflex-jev"
        first, tried = sorted(p.name for p in folder.iterdir()), result["record"]["document_search"]["tried"]
        saved = temporary / "arxiv-download"
        saved.mkdir()
        (saved / "2609.26532v2.pdf").write_bytes(fixture_pdf)
        run(net(), lambda: S.save_study("2609.26532", root, add_files=(str(saved / "2609.26532v2.pdf"),),
                                      downloaded_from="https://arxiv.org/pdf/2609.26532v2", version="preprint"))
        names = sorted(p.name for p in folder.iterdir())
        record = json.loads((folder / "2609.26532.study.json").read_text(encoding="utf-8"))
        return (result["directory"] == folder and first == ["2609.26532.study.json", "SUMMARY_2609.26532.md"]
                and tried == [{"source": "arXiv", "url": "https://arxiv.org/pdf/2609.26532v2", "result": S.ARXIV_NOTE}]
                and names == ["2609.26532.pdf"] + first
                and (record["folder_name"], record["name_basis"]) == ("reflex-jev", "title")
                and record["document"] == "2609.26532.pdf" and "document_search" not in record
                and record["document_check"] == {"verdict": "match", "version": "preprint", "why": [],
                                                 "checked": "2026-11-26"}
                and record["arxiv_primary_category"] == "cs.AI" and record["ids"]["openalex"] == "W7214081128"
                and (record["kind"], record["kind_basis"]) == ("study", "arXiv paper")
                and all(b"\r" not in (folder / n).read_bytes() for n in names if not n.endswith(".pdf")))

    @check("layout_doi", "a journal article lands in studies/<field>/<the name its title gives>/")
    def _():
        root = temporary / "doi"
        result = run(network({"doi:10.1509/jmr.13.0350": work_doi}),
                     lambda: S.save_study("10.1509/jmr.13.0350", root))
        return (result["directory"] == root / "studies" / "business" / "marketing" / "valuable-virality"
                and result["record"]["kind_basis"] == "OpenAlex type article")

    @check("subfolder_move", "a work in a field subfolder is found again and moves to another tree with its subfolder")
    def _():
        root = temporary / "subfolder"
        net = lambda: network({"doi:10.48550/arxiv.2609.26532": work_arxiv})
        first = run(net(), lambda: S.save_study("https://arxiv.org/abs/2609.26532", root, want_document=False))
        again = run(net(), lambda: S.save_study("2609.26532", root, want_document=False))
        moved = run(net(), lambda: S.save_study("2609.26532", root, want_document=False, kind="opinion"))
        name = "reflex-jev"
        return (first["directory"] == root / "studies" / "computer_science" / "artificial_intelligence" / name
                and first["record"]["field"] == "computer_science/artificial_intelligence" and again["existing"]
                and again["directory"] == first["directory"] and moved["moved_from"] == first["directory"]
                and moved["directory"] == root / "opinions" / "computer_science" / "artificial_intelligence" / name
                and not (root / "studies" / "computer_science").exists() and (root / "studies").is_dir()
                and 'field: "computer_science/artificial_intelligence"' in (moved["directory"] / "SUMMARY_2609.26532.md").read_text(
                    encoding="utf-8"))

    @check("kind_rule", "the kind comes from an arXiv ID, a notice or comment title prefix, or the recorded type")
    def _():
        def kind(title, ids=None, alex=None, csl=None):
            return S.resolve_kind(title, ids or {}, alex, csl)
        return (kind("Comment: X", {"arxiv": "2609.26532"}, {"type": "editorial"}) == ("study", "arXiv paper")
                and kind("Commentary: Aesthetic", alex={"type": "article"}) == ("opinion", "title prefix Commentary")
                and kind("Response: Commentary: X", alex={"type": "article"})[0] == "opinion"
                and kind("Correction: When", alex={"type": "erratum"})[0] == "opinion"
                and kind("Valuable Virality", alex={"type": "article"}) == ("study", "OpenAlex type article")
                and kind("A note", alex={"type": "editorial"}) == ("opinion", "OpenAlex type editorial")
                and kind("Paper", csl={"type": "article-journal"}) == ("study", "doi.org type article-journal")
                and kind("Story", csl={"type": "article-newspaper"}) == ("opinion", "doi.org type article-newspaper")
                and kind("Responsive design", alex={"type": "article"})[0] == "study"
                and kind("Glossary", alex={"type": "reference-entry"}) == ("documentation", "OpenAlex type reference-entry")
                and kind("ISO 8601", csl={"type": "standard"}) == ("documentation", "doi.org type standard")
                and raises(lambda: kind("Annual report", alex={"type": "report"}), r"\(report\).*pass --kind")
                and raises(lambda: kind("Untyped"), r"\(none\)"))

    @check("layout_opinion", "an editorial lands in opinions/<field>/<its notice prefix and main title>/ with an "
                             ".opinion.json")
    def _():
        root = temporary / "opinion"
        result = run(network({"doi:10.3389/fpsyg.2017.01197": work_editorial}),
                     lambda: S.save_study("10.3389/fpsyg.2017.01197", root))
        folder = root / "opinions" / "neuroscience" / "cognitive" / editorial_name
        names = sorted(p.name for p in folder.iterdir())
        text = (folder / "SUMMARY_10.3389_fpsyg.2017.01197.md").read_text(encoding="utf-8")
        return (result["directory"] == folder and result["kind"] == "opinion" and not (root / "studies").exists()
                and names == ["10.3389_fpsyg.2017.01197.opinion.json", "SUMMARY_10.3389_fpsyg.2017.01197.md"]
                and 'kind: "opinion"' in text and result["record"]["kind_basis"] == "title prefix Commentary")

    @check("kind_needed", "a type that does not decide the kind writes nothing until --kind names it")
    def _():
        root = temporary / "report"
        net = lambda: network({"doi:10.1509/jmr.13.0350": dict(work_doi, type="report")})
        refused = raises(lambda: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root)), "pass --kind")
        result = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, kind="opinion"))
        return (refused and result["directory"].parent.parent.parent == root / "opinions"
                and result["record"]["kind_basis"] == "custom"
                and raises(lambda: S.save_study("10.1509/jmr.13.0350", root, kind="news"), "--kind must"))

    @check("kind_move", "a stored kind stays; --kind moves the folder to the other tree; an unclassified record is classified")
    def _():
        root = temporary / "move"
        net = lambda: network({"doi:10.3389/fpsyg.2017.01197": work_editorial, "W2741234567": work_editorial})
        first = run(net(), lambda: S.save_study("10.3389/fpsyg.2017.01197", root, kind="study"))
        summary = first["directory"] / "SUMMARY_10.3389_fpsyg.2017.01197.md"
        summary.write_bytes((summary.read_text(encoding="utf-8") + "Body.\n").encode("utf-8"))
        sticky = run(net(), lambda: S.save_study("10.3389/fpsyg.2017.01197", root))
        planned = run(net(), lambda: S.save_study("W2741234567", root, kind="opinion", plan=True))
        plan_kept = first["directory"].exists() and not (root / "opinions").exists()
        moved = run(net(), lambda: S.save_study("W2741234567", root, kind="opinion"))
        target = root / "opinions" / "neuroscience" / "cognitive" / editorial_name
        names = sorted(p.name for p in target.iterdir())
        legacy = temporary / "legacy"
        made = run(net(), lambda: S.save_study("10.3389/fpsyg.2017.01197", legacy, kind="study"))
        path = made["directory"] / "10.3389_fpsyg.2017.01197.study.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("kind")
        data.pop("kind_basis")
        path.write_text(json.dumps(data), encoding="utf-8")
        again = run(net(), lambda: S.save_study("10.3389/fpsyg.2017.01197", legacy))
        wrong = json.loads((again["directory"] / "10.3389_fpsyg.2017.01197.opinion.json").read_text(encoding="utf-8"))
        wrong["kind"] = "study"
        (again["directory"] / "10.3389_fpsyg.2017.01197.opinion.json").write_text(json.dumps(wrong), encoding="utf-8")
        mismatch = raises(lambda: run(net(), lambda: S.save_study("10.3389/fpsyg.2017.01197", legacy)), "sits in opinions")
        return (sticky["directory"] == first["directory"] and sticky["kind"] == "study"
                and planned["moved_from"] == first["directory"] and plan_kept
                and moved["moved_from"] == first["directory"] and moved["directory"] == target
                and names == ["10.3389_fpsyg.2017.01197.opinion.json", "SUMMARY_10.3389_fpsyg.2017.01197.md"]
                and not (root / "studies" / "neuroscience").exists()
                and (target / "SUMMARY_10.3389_fpsyg.2017.01197.md").read_text(encoding="utf-8").endswith("Body.\n")
                and again["directory"] == legacy / "opinions" / "neuroscience" / "cognitive" / editorial_name
                and again["record"]["kind_basis"] == "title prefix Commentary" and mismatch)

    @check("web_article", "a dated web article lands in opinions/<field>/<its title's name>/ with its page as the "
                          "document and its host and address hash as its ID, found again by URL")
    def _():
        root = temporary / "web"
        url = "http://bas.ac.uk/news/moss/?utm_source=feed#top"
        refused = (raises(lambda: run(web_network({url: news_page}), lambda: S.save_study(url, root)), "no field")
                   and not root.exists())
        result = run(web_network({url: news_page}), lambda: S.save_study(url, root, field="biology/plants"))
        folder_id = S.web_id("https://www.bas.ac.uk/news/moss/")
        folder = root / "opinions" / "biology" / "plants" / "antarctic-moss-revived-after-centuries"
        names = sorted(p.name for p in folder.iterdir())
        record = result["record"]
        again = "https://www.bas.ac.uk/news/moss"
        second = run(web_network({again: news_page}), lambda: S.save_study(again, root))
        return (refused and result["directory"] == folder
                and re.match(r"^bas-ac-uk-[0-9a-f]{12}$", folder_id) and folder_id == S.web_id("https://bas.ac.uk/news/moss")
                and names == sorted([folder_id + ".opinion.json", folder_id + ".page.html", "SUMMARY_" + folder_id + ".md"])
                and record["document"] == folder_id + ".page.html"
                and record["kind_basis"] == "web article" and record["published"] == "2014-03-17"
                and record["venue"] == "British Antarctic Survey" and record["authors"] == ["Press Office"]
                and record["type"] == "NewsArticle" and record["url"] == "https://www.bas.ac.uk/news/moss/"
                and record["keywords"] == ["Moss"] and record["source"] == "web"
                and (folder / (folder_id + ".page.html")).read_bytes() == news_page
                and second["existing"] and second["directory"] == folder)

    @check("web_gate", "undated pages, scholarly pages and PDFs are refused, documentation is typed; a page's DOI wins")
    def _():
        undated = S.read_page(page(article_head))
        docs = S.read_page(page('<script type="application/ld+json">{"@type": "TechArticle", "datePublished": '
                              '"2025-01-02"}</script>' + article_head + dated))
        doi = S.read_page(page(article_head + dated + '<meta name="citation_doi" content="10.1509/JMR.13.0350">'))
        cited = S.read_page(page(article_head + dated + '<meta name="citation_title" content="A Paper">'))
        root = temporary / "web-gate"
        saved = run(web_network({"https://example.test/a": page(article_head)}),
                    lambda: S.save_study("https://example.test/a", root, field="misc/general", kind="opinion"))
        graph_dated = S.read_page(page(article_head + '<script type="application/ld+json">{"@graph": [{"@type": '
                                     '"WebPage", "datePublished": "2014-03-17T00:00:02+00:00"}]}</script>'))
        return (S.web_kind(S.read_page(page(article_head + dated)), None) == ("opinion", "web article")
                and S.web_kind(graph_dated, None) == ("opinion", "web article") and graph_dated["published"] == "2014-03-17"
                and raises(lambda: S.web_kind(undated, None), "dated article")
                and S.web_kind(docs, None) == ("documentation", "page type TechArticle")
                and raises(lambda: S.web_kind(undated, None), "--kind opinion or --kind documentation")
                and raises(lambda: S.web_kind(doi, "opinion"), "DOI 10.1509/jmr.13.0350")
                and raises(lambda: S.web_kind(cited, None), "citation tags")
                and saved["record"]["kind_basis"] == "custom"
                and raises(lambda: run(web_network({"https://example.test/r.pdf": b"%PDF-1.7 report"}),
                                       lambda: S.save_study("https://example.test/r.pdf", root, field="misc/general")), "serves a PDF"))

    @check("layout_documentation", "a documentation page, typed or named by --kind, lands in documentation/<field>/")
    def _():
        root = temporary / "docs"
        typed = page('<meta property="og:title" content="Limits"><script type="application/ld+json">{"@type": '
                     '"TechArticle", "headline": "Limits"}</script><link rel="canonical" href="https://docs.example.test/limits/">')
        plain = page('<title>Giant panda | Zoo</title><link rel="canonical" href="https://zoo.example.test/animals/panda">')
        net = lambda: web_network({"https://docs.example.test/limits": typed, "https://zoo.example.test/animals/panda": plain})
        first = run(net(), lambda: S.save_study("https://docs.example.test/limits", root, field="computer_science/software"))
        refused = raises(lambda: run(net(), lambda: S.save_study("https://zoo.example.test/animals/panda", root,
                                                               field="veterinary/small_animals")), "--kind opinion or --kind")
        second = run(net(), lambda: S.save_study("https://zoo.example.test/animals/panda", root, field="veterinary/small_animals",
                                               kind="documentation"))
        folder_id = S.web_id("https://docs.example.test/limits/")
        return (first["directory"] == root / "documentation" / "computer_science" / "software" / "limits"
                and (first["directory"] / (folder_id + ".documentation.json")).is_file()
                and first["record"]["kind_basis"] == "page type TechArticle" and refused
                and second["directory"].parent == root / "documentation" / "veterinary" / "small_animals"
                and second["record"]["kind_basis"] == "custom" and second["record"]["title"] == "Giant panda | Zoo")

    @check("web_page_file", "--page reads a saved page without a request; it is refused for a scholarly ID")
    def _():
        root, saved = temporary / "web-page", temporary / "saved"
        saved.mkdir()
        (saved / "page.html").write_bytes(news_page)
        result = run(mock.patch.object(module, "fetch_page", side_effect=AssertionError("network reached")),
                     lambda: S.save_study("https://www.bas.ac.uk/news/moss/", root, field="biology/plants",
                                        page=str(saved / "page.html")))
        entry = [f for f in result["record"]["files"] if f["name"].endswith(".page.html")][0]
        return (entry["source"].startswith("downloaded from https://www.bas.ac.uk/news/moss/, copied from ")
                and entry["source"].endswith("/saved/page.html")
                and raises(lambda: S.save_study("10.1509/jmr.13.0350", root, page=str(saved / "page.html")), "only for a web"))

    def site_pages(declared: str, *paths: str) -> dict:
        """Pages of one site, by address, that all declare the same og:url."""
        return {"https://design.example.test" + path: page(
            '<title>{0}</title><meta property="og:url" content="{1}">'.format(path.strip("/").title(), declared))
            for path in paths}

    def save_page(root: Path, pages: dict, path: str, **options) -> dict:
        return run(web_network(pages), lambda: S.save_study("https://design.example.test" + path, root,
                                                          field="computer_science/design", kind="documentation", **options))

    @check("declared_address", "a declared address is used only on the served page's host, and the site's front page only "
                               "for itself; --page-address settles it")
    def _():
        color = "https://www.design.example.test/color/"
        front = "https://design.example.test/"
        used = ["https://design.example.test/color", "http://design.example.test/colour"]
        refused = {"https://REPLACE_ME/": "another host", "https://internal.design.example.test/color": "another host",
                   front: "front page", "https://design.example.test:99999/x": "not a web address"}
        return (all(S.page_url(declared, color) == (declared, "") for declared in used)
                and all(S.page_url(declared, color)[0] == color and why in S.page_url(declared, color)[1]
                        for declared, why in refused.items())
                and all(S.page_url(declared, color) == (color, "") for declared in ("", "mailto:press@example.test"))
                and S.page_url(front, front + "?utm_source=x") == (front, "")
                and S.page_url("https://REPLACE_ME/", color, "declared") == ("https://REPLACE_ME/", "")
                and S.page_url("https://design.example.test/colour", color, "served")[0] == color
                and S.source_address("downloaded from https://a.example/x, copied from D:/p.html") == "https://a.example/x"
                and S.source_address("https://a.example/x") == "https://a.example/x"
                and S.source_address("copied from D:/p.html") == "")

    @check("shared_placeholder", "two pages of one site that declare the same placeholder og:url are two works, and "
                                 "neither replaces the other")
    def _():
        root = temporary / "placeholder"
        pages = site_pages("https://REPLACE_ME/", "/color", "/onboarding")
        first = save_page(root, pages, "/color")
        second = save_page(root, pages, "/onboarding", name="fluent-onboarding")
        stored = first["directory"] / (first["id"] + ".page.html")
        return (first["id"] == S.web_id("https://design.example.test/color") and not second["existing"]
                and second["directory"].name == "fluent-onboarding" and second["moved_from"] is None
                and stored.read_bytes() == pages["https://design.example.test/color"]
                and "REPLACE_ME" in first["address_note"] and "another host" in first["address_note"])

    @check("stored_page_kept", "a page from another address that shares a stored page's address stops, with --plan too; "
                               "--page-address declared replaces the stored page and served saves both")
    def _():
        root = temporary / "shared-address"
        pages = site_pages("https://design.example.test/start", "/color", "/icons", "/start")
        first = save_page(root, pages, "/color")
        stored = first["directory"] / (first["id"] + ".page.html")
        stops = all(raises(lambda p=p, o=o: save_page(root, pages, p, name="other-page", **o), "nothing was saved")
                    for p in ("/icons", "/start") for o in ({}, {"plan": True}))
        untouched = (stored.read_bytes() == pages["https://design.example.test/color"]
                     and sorted(d.name for d in first["directory"].parent.iterdir()) == ["color"])
        again = save_page(root, pages, "/color")
        icons = save_page(root, pages, "/icons", page_address="served")
        replaced = save_page(root, pages, "/start", page_address="declared")
        return (stops and untouched and again["existing"] and not icons["existing"]
                and icons["id"] == S.web_id("https://design.example.test/icons")
                and replaced["directory"] == first["directory"]
                and stored.read_bytes() == pages["https://design.example.test/start"]
                and raises(lambda: S.save_study("10.1509/jmr.13.0350", root, page_address="served"), "only for a web"))

    @check("stored_file_page_kept", "a page given with --page records its address, so a page from another address stops "
                                    "too; one stored from a file without an address goes by its record's address")
    def _():
        root, saved = temporary / "file-address", temporary / "file-pages"
        saved.mkdir()
        pages = site_pages("https://design.example.test/start", "/color", "/start")
        (saved / "color.html").write_bytes(pages["https://design.example.test/color"])
        first = save_page(root, {}, "/color", page=str(saved / "color.html"))
        stops = raises(lambda: save_page(root, pages, "/start"), "holds the page from https://design.example.test/color")
        record_path = S.record_files(first["directory"])[0]
        record = json.loads(record_path.read_text(encoding="utf-8"))
        for entry in record["files"]:
            entry["source"] = "copied from D:/pages/color.html"  # as the script recorded such a page before
        record_path.write_bytes((S.json_text(record)).encode("utf-8"))
        return (stops and raises(lambda: save_page(root, pages, "/color"), "nothing was saved")
                and save_page(root, pages, "/start")["existing"])

    @check("wrong_address_moved", "a page stored under a declared address refused now is found again and keeps it, with a "
                                  "note; --page-address served moves its ID, files and summary body to its own address")
    def _():
        root = temporary / "wrong-address"
        pages = site_pages("https://internal.example.test/color", "/color", "/icons")
        first = save_page(root, pages, "/color", page_address="declared")   # as every earlier version stored it
        old = S.web_id("https://internal.example.test/color")
        summary = first["directory"] / "SUMMARY_{0}.md".format(old)
        summary.write_bytes((summary.read_text(encoding="utf-8") + "Read in full.\n").encode("utf-8"))
        kept = save_page(root, pages, "/color")
        other = save_page(root, pages, "/icons")
        planned = save_page(root, pages, "/color", page_address="served", plan=True)
        unmoved = summary.is_file()
        new, real_write, real_replace = S.web_id("https://design.example.test/color"), S._write, os.replace

        def stopped(path, data):   # a stop just before the record, when the new names are written already
            if path.name.endswith(".documentation.json"):
                raise KeyboardInterrupt
            real_write(path, data)

        def unnamed(old_name, new_name):   # a stop between the new record and its name
            if str(new_name).endswith(new + ".documentation.json"):
                raise KeyboardInterrupt
            real_replace(old_name, new_name)
        between = []
        for target, name, broken in ((module, "_write", stopped), (os, "replace", unnamed)):
            try:
                with mock.patch.object(target, name, side_effect=broken):
                    save_page(root, pages, "/color", page_address="served")
            except KeyboardInterrupt:
                between.append((len(S.record_files(first["directory"])), summary.is_file()))
        moved = save_page(root, pages, "/color", page_address="served")
        for name in (old + ".page.html", "SUMMARY_{0}.md".format(old)):   # left by the second stop, and named by no record
            (first["directory"] / name).unlink(missing_ok=True)
        record = moved["record"]
        return (between == [(1, True), (1, True)]
                and first["id"] == kept["id"] == old and "keeps it" in kept["address_note"] and not other["existing"]
                and planned["id"] == new and unmoved and moved["id"] == new and moved["directory"] == first["directory"]
                and sorted(p.name for p in moved["directory"].iterdir()) == sorted(
                    [new + ".documentation.json", new + ".page.html", "SUMMARY_{0}.md".format(new)])
                and (moved["directory"] / "SUMMARY_{0}.md".format(new)).read_text(encoding="utf-8").endswith(
                    "---\nRead in full.\n")
                and record["id"] == new and record["document"] == new + ".page.html"
                and record["url"] == record["ids"]["url"] == "https://design.example.test/color"
                and [f["name"] for f in record["files"]] == [new + ".page.html"]
                and save_page(root, pages, "/color")["address_note"].startswith("the page declares"))

    @check("not_work_refused", "bot checks and empty pages, without readable text, are refused, fetched, given or "
                               "added; noscript text counts")
    def _():
        root, saved = temporary / "not-work", temporary / "not-work-pages"
        saved.mkdir()
        shells = {
            "bot.html": b"<html><head><title>Just a moment...</title></head><body>" + body_text.encode() + b"</body></html>",
            "recaptcha.html": b"<html><head><title>Checking your browser - reCAPTCHA</title></head><body>x</body></html>",
            "empty.html": b"<html><head><title>Docs</title><script>" + b"var app = 1;" * 100 + b"</script></head>"
                          b"<body> </body></html>",
        }
        for name, data in shells.items():
            (saved / name).write_bytes(data)
        forum = ("<html><head><title>GPU passthrough - Forums</title></head><body><div id=splash>Loading</div>"
                 "<noscript>" + body_text + "</noscript></body></html>").encode("utf-8")
        given = all(raises(lambda n=n: S.save_study("https://example.test/a", root, field="biology/plants",
                                                  kind="documentation", page=str(saved / n)), "not the work")
                    for n in shells)
        fetched = raises(lambda: run(web_network({"https://example.test/b": shells["bot.html"]}),
                                     lambda: S.save_study("https://example.test/b", root, field="biology/plants",
                                                        kind="documentation")), "bot check")
        added = raises(lambda: run(network({"doi:10.1509/jmr.13.0350": work_doi}),
                                   lambda: S.save_study("10.1509/jmr.13.0350", root,
                                                      add_files=(str(saved / "recaptcha.html"),))), "not the work")
        shell = (b"<html><head><title>Docs</title></head><body><noscript>This website requires JavaScript."
                 b"</noscript></body></html>")
        return (given and fetched and added and not root.exists() and S.not_work_page(forum) == ""
                and S.not_work_page(shell) == "" and S.not_work_page(b"<title>Page not found</title><p>Gone</p>") == ""
                and S.not_work_page(news_page) == "" and S.not_work_page("Error handling in Python".join(
                    ["<html><head><title>", "</title></head><body>" + body_text + "</body></html>"]).encode()) == "")

    @check("web_id_stable", "scheme, www., port, fragment, tracking, query order and a trailing / do not change the ID")
    def _():
        same = ["https://www.bas.ac.uk/news/moss/", "http://bas.ac.uk/news/moss", "https://BAS.ac.uk/news/moss/#top",
                "https://bas.ac.uk/news/moss/?utm_source=x&utm_medium=y&fbclid=z", "https://bas.ac.uk:443/news/moss"]
        return (len({S.web_id(u) for u in same}) == 1
                and S.web_id("https://example.test/a?b=2&a=1") == S.web_id("https://example.test/a?a=1&b=2")
                and S.web_id("https://bas.ac.uk/news/moss?page=2") != S.web_id(same[0])
                and raises(lambda: S.normalize_url("ftp://example.test/x"), "Not a web address"))

    @check("page_charset", "a page is decoded by its declared charset, and JSON-LD gives authors and the date")
    def _():
        data = ('<html><head><meta charset="windows-1252"><title>Caf\xe9 news</title>'
                '<script type="application/ld+json">[{"@type": "BlogPosting", "datePublished": "2024/05/06", '
                '"author": [{"@type": "Person", "name": "A. Writer"}]}]</script></head></html>').encode("cp1252")
        found = S.read_page(data)
        return (found["title"] == "Caf\xe9 news" and found["published"] == "2024-05-06"
                and found["authors"] == ["A. Writer"] and found["article"])

    @check("no_field_refused", "a study without an OpenAlex field or --field writes nothing")
    def _():
        root = temporary / "nofield"
        unclassified = dict(work_doi, primary_topic=None)
        refused = raises(lambda: run(network({"doi:10.1509/jmr.13.0350": unclassified}),
                                     lambda: S.save_study("10.1509/jmr.13.0350", root)), "no field")
        return refused and not root.exists()

    @check("custom_field_saved", "--field places the study and is recorded as custom")
    def _():
        root = temporary / "custom"
        result = run(network({"doi:10.1509/jmr.13.0350": dict(work_doi, primary_topic=None)}),
                     lambda: S.save_study("10.1509/jmr.13.0350", root, field="business/viral_marketing"))
        return (result["directory"].parent == root / "studies" / "business" / "viral_marketing"
                and result["record"]["field_source"] == "custom" and result["record"]["subfield_name"] == "viral_marketing")

    @check("doi_agency_fallback", "a DOI OpenAlex lacks is read from doi.org and needs --field, and a title "
                                  "without ASCII words needs --name")
    def _():
        root = temporary / "csl"
        record = {"DOI": "10.19011/sor.59.4_161", "title": "ポジティブ", "type": "article-journal",
                  "author": [{"given": "Yuki", "family": "Fukuda"}], "issued": {"date-parts": [[2017, 4]]},
                  "container-title": "Reading Science"}
        net = lambda: network({}, csl=record)
        refused = raises(lambda: run(net(), lambda: S.save_study("10.19011/sor.59.4_161", root)), "no field")
        unnamed = raises(lambda: run(net(), lambda: S.save_study("10.19011/sor.59.4_161", root,
                                                                field="psychology/reading")), "no folder name")
        result = run(net(), lambda: S.save_study("10.19011/sor.59.4_161", root, field="psychology/reading",
                                               name="positive-reading-mood"))
        saved = result["record"]
        return (refused and unnamed
                and result["directory"] == root / "studies" / "psychology" / "reading" / "positive-reading-mood"
                and result["record"]["name_basis"] == "given"
                and saved["kind_basis"] == "doi.org type article-journal"
                and not (result["directory"] / "10.19011_sor.59.4_161.doi-csl.json").exists()
                and saved["source"] == "doi.org" and saved["published"] == "2017-04"
                and saved["authors"] == ["Yuki Fukuda"] and saved["venue"] == "Reading Science"
                and raises(lambda: run(network({}), lambda: S.save_study("10.1234/missing", root, field="x")),
                           "neither OpenAlex nor doi.org"))

    @check("pmcid_lookup", "a PMC ID resolves through OpenAlex, and its PubMed ID finds the same folder")
    def _():
        root = temporary / "pmc"
        work_pmc = {"id": "https://openalex.org/W4287538082", "doi": None, "display_name": "Readability of App Descriptions",
                    "type": "article", "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/35308941",
                            "pmcid": "https://www.ncbi.nlm.nih.gov/pmc/articles/8861750"},
                    "primary_topic": {"field": {"display_name": "Health Professions"},
                                      "subfield": {"id": "https://openalex.org/subfields/3605",
                                                   "display_name": "Health Information Management"}}}
        first = run(network({"pmcid:PMC8861750": work_pmc}), lambda: S.save_study("PMC8861750", root))
        second = run(network({"pmid:35308941": work_pmc}), lambda: S.save_study("pmid:35308941", root))
        ids = first["record"]["ids"]
        return (first["directory"] == root / "studies" / "health_professions" / "information_management"
                / "readability-app-descriptions"
                and ids["pmcid"] == "PMC8861750" and ids["pmid"] == "35308941" and second["existing"]
                and second["directory"] == first["directory"])

    @check("repository_venue", "a repository is the venue only for a preprint or with nothing better: the journal among "
                               "the work's other locations, else PubMed's abbreviation, replaces it; a refusal keeps it")
    def _():
        root = temporary / "venue"
        topic = work_doi["primary_topic"]
        central = {"display_name": "Central Archive", "type": "repository"}
        pubmed_url = S.PUBMED_SUMMARY.format(pmid="31000001")
        answer = json.dumps({"result": {"uids": ["31000001"],
                                        "31000001": {"source": "Proc Annu Symp Test"}}}).encode("utf-8")

        def work(number: int, title: str, kind: str, primary: dict, others: tuple = (), pmid: bool = True) -> dict:
            ids = {"pmid": "https://pubmed.ncbi.nlm.nih.gov/3100000{0}".format(number)} if pmid else {}
            return {"id": "https://openalex.org/W90000000{0}".format(number), "doi": None, "display_name": title,
                    "type": kind, "ids": ids, "primary_topic": topic, "primary_location": {"source": primary},
                    "locations": [{"source": primary}] + [{"source": s} for s in others]}

        def venue(number: int, item: dict, served: Optional[dict] = None) -> tuple:
            calls = []
            result = run(network({"W90000000{0}".format(number): item}, calls=calls, served=served),
                         lambda: S.save_study("W90000000{0}".format(number), root, want_document=False))
            return result["record"]["venue"], "PubMed" in calls

        from_pubmed = venue(1, work(1, "Readable Symposium Paper", "article", central), {pubmed_url: answer})
        from_location = venue(2, work(2, "Located Proceedings Paper", "article", central,
                                      ({"display_name": None, "type": None},
                                       {"display_name": "Proceedings of Testing", "type": "conference"})))
        preprint = venue(3, work(3, "Early Preprint Draft", "preprint", {"display_name": "arXiv", "type": "repository"}))
        journal = venue(4, work(4, "Plain Journal Article", "article", {"display_name": "Journal of Tests",
                                                                        "type": "journal"}))
        alone = venue(5, work(5, "Lone Thesis Copy", "dissertation", central, pmid=False))
        refusing_work = work(6, "Refused Lookup Paper", "article", central)

        def refusing(url: str, label: str, accept: Optional[str] = None, **_):
            if label == "PubMed":
                raise S.Refused("PubMed request failed (HTTP 503).", 503)
            return json.dumps(refusing_work).encode("utf-8") if url.endswith("W900000006") else None
        kept = run(mock.patch.object(module, "http_get", side_effect=refusing),
                   lambda: S.save_study("W900000006", root, want_document=False))["record"]["venue"]
        return (from_pubmed == ("Proc Annu Symp Test", True)
                and from_location == ("Proceedings of Testing", False)
                and preprint == ("arXiv", False) and journal == ("Journal of Tests", False)
                and alone == ("Central Archive", False) and kept == "Central Archive")

    @check("title_compared", "a stored title stays; a source's different title is reported, the same words spelled "
                             "otherwise are not, and --title records the title as published")
    def _():
        root = temporary / "titles"
        key, doi = "doi:10.1509/jmr.13.0350", "10.1509/jmr.13.0350"

        def save(display_name: str, title: Optional[str] = None) -> dict:
            return run(network({key: dict(work_doi, display_name=display_name)}),
                       lambda: S.save_study(doi, root, want_document=False, title=title))

        first = save("Valuable Virality")
        same = save("<i>valuable</i> VIRALITY.")
        changed = save("Valuable Virality1")
        given = save("Valuable Virality1", title="Valuable Virality: What Makes Content Shared")
        after = save("Valuable Virality1")
        summary = (given["directory"] / "SUMMARY_10.1509_jmr.13.0350.md").read_text(encoding="utf-8")
        fresh_work = dict(work_doi, id="https://openalex.org/W5000000005", doi="https://doi.org/10.1000/fresh.1",
                          display_name="Fresh Findings1")
        fresh = run(network({"doi:10.1000/fresh.1": fresh_work}),
                    lambda: S.save_study("10.1000/fresh.1", root, want_document=False, title="Fresh Findings"))
        return (first["title_current"] == "" and same["title_current"] == ""
                and changed["title_current"] == "Valuable Virality1" and changed["record"]["title"] == "Valuable Virality"
                and given["record"]["title"] == "Valuable Virality: What Makes Content Shared"
                and given["record"]["title_basis"] == "given" and given["title_current"] == ""
                and after["title_current"] == "" and after["record"]["title"] == given["record"]["title"]
                and 'title: "Valuable Virality: What Makes Content Shared"' in summary
                and fresh["record"]["title"] == "Fresh Findings" and fresh["directory"].name == "fresh-findings"
                and raises(lambda: save("Valuable Virality", title=" -- "), "--title must hold"))

    @check("lookup_reuse", "a stored study is found by another of its IDs and never moves")
    def _():
        root = temporary / "lookup"
        first = run(network({"doi:10.1509/jmr.13.0350": work_doi}), lambda: S.save_study("10.1509/jmr.13.0350", root))
        moved = dict(work_doi, display_name="A New Title", primary_topic=work_arxiv["primary_topic"])
        second = run(network({"W4236726206": moved}), lambda: S.save_study("W4236726206", root))
        return (second["existing"] and second["directory"] == first["directory"]
                and S.work_folders(root / "studies") == [first["directory"]])

    @check("lookup_duplicate_refused", "IDs that point to two folders, across both trees, stop the script")
    def _():
        root = temporary / "dup"
        for tree, name, suffix in (("studies", "a_10.1509_jmr.13.0350", ".study.json"),
                                   ("opinions", "b_W4236726206", ".opinion.json")):
            folder = root / tree / "business" / "marketing" / name
            folder.mkdir(parents=True)
            ids = {"doi": "10.1509/jmr.13.0350"} if name.startswith("a") else {"openalex": "W4236726206"}
            (folder / (name.split("_", 1)[1] + suffix)).write_text(json.dumps({"ids": ids}), encoding="utf-8")
        return raises(lambda: run(network({"doi:10.1509/jmr.13.0350": work_doi}),
                                  lambda: S.save_study("10.1509/jmr.13.0350", root)), "point to 2 folders")

    @check("add_file", "--add-file copies with its source and hash; same bytes skip; different bytes stop")
    def _():
        root, local = temporary / "add", temporary / "local"
        local.mkdir()
        (local / "paper.pdf").write_bytes(b"%PDF local")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        first = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "paper.pdf"),)))
        entry = [f for f in first["record"]["files"] if f["name"] == "paper.pdf"][0]
        again = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "paper.pdf"),)))
        (local / "paper.pdf").write_bytes(b"%PDF changed")
        refused = raises(lambda: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root,
                                                               add_files=(str(local / "paper.pdf"),))), "different")
        return (entry["source"].startswith("copied from ") and entry["sha256"] == S.sha256_bytes(b"%PDF local")
                and again["skipped"] == ["paper.pdf"] and refused)

    @check("downloaded_from_final_name", "--downloaded-from for a file already held goes to the name it ends with")
    def _():
        root, local = temporary / "add-renamed", temporary / "local-renamed"
        local.mkdir()
        (local / "paper.pdf").write_bytes(b"%PDF-1.4 held\n%%EOF")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "paper.pdf"),),
                                      want_document=False))
        page = "https://www.researchgate.net/publication/1"
        again = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "paper.pdf"),),
                                              downloaded_from=page))
        names = {f["name"]: f["source"] for f in again["record"]["files"]}
        final = again["record"].get("document")
        return (again["skipped"] == ["paper.pdf"] and final and final != "paper.pdf" and "paper.pdf" not in names
                and names[final].startswith("downloaded from " + page))

    @check("redirect_listed_for_browser", "a candidate that redirects to ResearchGate is listed under the ResearchGate "
           "page with its browser note, never requested")
    def _():
        target = "https://www.researchgate.net/publication/2_x"

        def redirects(url, *args, **kwargs):
            raise S.UnrequestedRedirect(url, target, S.unrequested(target))
        with mock.patch.object(module, "http_get", side_effect=redirects), \
                mock.patch.object(module, "fetch_page", side_effect=redirects):
            found, why = S.fetch_document("Bing link", "https://example.org/paper.pdf", "pdf")
        entry = S.tried_entry("Bing link", "https://example.org/paper.pdf", why)
        return (found is None and entry["url"] == target and entry["result"] == S.BROWSER_NOTE
                and entry["redirected_from"] == "https://example.org/paper.pdf")

    @check("add_file_as", "--add-file-as copies under the given name; a path or hidden name is refused")
    def _():
        root, local = temporary / "add-as", temporary / "local-as"
        local.mkdir()
        (local / "paper.pdf").write_bytes(b"%PDF named")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        result = run(net(), lambda: S.main(["10.1509/jmr.13.0350", "--out-dir", str(root), "--add-file-as",
                                          "akpinar-2017.paper.pdf", str(local / "paper.pdf")]))
        folder = root / "studies" / "business" / "marketing" / "valuable-virality"
        record = json.loads((folder / "10.1509_jmr.13.0350.study.json").read_text(encoding="utf-8"))
        entry = [f for f in record["files"] if f["name"] == "akpinar-2017.paper.pdf"]
        bad = ["../escape.pdf", "sub/dir.pdf", ".hidden", "a" * 121]
        refused = all(raises(lambda n=n: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(
            (n, str(local / "paper.pdf")),))), "File name must") for n in bad)
        return (result == 0 and (folder / "akpinar-2017.paper.pdf").read_bytes() == b"%PDF named"
                and entry and entry[0]["source"].endswith("/local-as/paper.pdf") and refused)

    def full_text(title: str, extra: str = "") -> bytes:
        sections = "".join("<h2>{0}</h2><p>{1}</p>".format(h, ("Findings on " + title + " in controlled samples. ") * 75)
                           for h in ("Introduction", "Methods", "Results", "Discussion"))
        return ("<html><head><title>" + title + "</title></head><body><h1>" + title + "</h1>" + sections + extra
                + "<h2>References</h2><p>Smith, J. (2020). An earlier study.</p></body></html>").encode("utf-8")

    def together(*patches):
        import contextlib
        stack = contextlib.ExitStack()

        class Combined:
            def __enter__(self):
                for item in patches:
                    stack.enter_context(item)

            def __exit__(self, *exc):
                return stack.__exit__(*exc)
        return Combined()

    def no_core(found: Optional[dict] = None):
        return together(mock.patch.object(module, "core_get", side_effect=lambda url, **_: json.dumps(found).encode(
            "utf-8") if found else None), mock.patch.object(module, "s2_get", return_value=None))

    landing = "https://publisher.example/article/valuable-virality"
    located = dict(work_doi, best_oa_location={"is_oa": True, "landing_page_url": landing,
                                               "pdf_url": "https://publisher.example/article/valuable-virality.pdf"},
                   locations=[{"is_oa": False, "landing_page_url": "https://paywall.example/valuable-virality"}])

    @check("study_html_first", "the study itself is saved as HTML when an open location serves its full text as a page, "
                               "and its PDF is not asked for")
    def _():
        root = temporary / "study-html"
        result = run(together(network({"doi:10.1509/jmr.13.0350": located}),
                              web_network({landing: full_text("Valuable Virality")})),
                     lambda: S.save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.html" and "10.1509_jmr.13.0350.pdf" not in result["files"]
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [landing])

    text_pdf = S.study_identity.sample_pdf
    filler = ["This article studies how readers share what they see and why some of it spreads."] * 6
    virality = dict(work_doi, publication_date="2017-04-01", authorships=[
        {"author": {"display_name": "Ezgi Akpinar"}}, {"author": {"display_name": "Jonah Berger"}}])
    own_pdf = text_pdf("Valuable Virality", "Ezgi Akpinar and Jonah Berger", "Journal of Marketing Research, Vol. 54, 2017",
                       *filler)
    other_pdf = text_pdf("Moss Revived From Antarctic Ice", "Peter Convey", "Current Biology 2014", *filler)
    retitled_pdf = text_pdf("What Makes Advertising Spread", "Ezgi Akpinar and Jonah Berger", "Working paper, 2016", *filler)

    def pdf_reader() -> bool:
        try:
            import pypdf  # noqa: F401
        except ImportError:
            return False
        return True

    @check("copy_identity", "an added file that would become the study is compared with the record: the study is saved "
                            "with its version, another work is refused even when confirmed and nothing is written, and "
                            "a doubtful one is saved only with who confirmed it and why")
    def _():
        if not pdf_reader():
            return None
        root, local = temporary / "identity", temporary / "identity-files"
        local.mkdir()
        for name, data in (("own.pdf", own_pdf), ("other.pdf", other_pdf), ("retitled.pdf", retitled_pdf)):
            (local / name).write_bytes(data)

        def save(name: str, store: Path, **options):
            patches = together(network({"doi:10.1509/jmr.13.0350": virality}), no_core(), web_network({}),
                               mock.patch.object(module, "check_identity", new=real_identity))
            return run(patches, lambda: S.save_study("10.1509/jmr.13.0350", store, add_files=(str(local / name),), **options))
        wrong = raises(lambda: save("other.pdf", root), "is another work, not 'Valuable Virality'")
        forced = raises(lambda: save("other.pdf", root, confirmed="the owner: it is the one"), "is another work")
        doubtful = raises(lambda: save("retitled.pdf", root), "may not be 'Valuable Virality'.*--confirmed")
        untouched = not root.exists()
        own = save("own.pdf", root)["record"]
        confirmed = save("retitled.pdf", temporary / "identity-confirmed", confirmed="the owner: the 2016 working paper",
                         version="preprint")["record"]
        return (wrong and forced and doubtful and untouched and own["document"] == "10.1509_jmr.13.0350.pdf"
                and (own["document_check"]["verdict"], own["document_check"]["version"]) == ("match", "published")
                and own["document_check"]["authors"] == "2 of 2" and "confirmed" not in own["document_check"]
                and confirmed["document_check"]["confirmed"] == "the owner: the 2016 working paper"
                and confirmed["document_check"]["version"] == "preprint"
                and raises(lambda: S.save_study("10.1509/jmr.13.0350", root, confirmed="the owner"), "give both")
                and raises(lambda: save("own.pdf", root, version="final"), "--copy-version is published"))

    @check("found_copy_identity", "a copy the script finds is saved only when it is the study: another work or a "
                                  "doubtful one is listed with why, and the search goes on to the next address")
    def _():
        if not pdf_reader():
            return None
        root = temporary / "identity-found"
        addresses = ["https://one.example/a.pdf", "https://two.example/b.pdf", "https://three.example/c.pdf"]
        patches = together(network({"doi:10.1509/jmr.13.0350": virality},
                                   served=dict(zip(addresses, (other_pdf, retitled_pdf, own_pdf)))), no_core(),
                           mock.patch.object(module, "check_identity", new=real_identity))
        result = run(patches, lambda: S.save_study("10.1509/jmr.13.0350", root,
                                                 links=tuple(("link", address) for address in addresses)))
        why = {entry["url"]: entry["result"] for entry in result["tried"]}
        source = [f["source"] for f in result["record"]["files"] if f["name"] == result["record"]["document"]]
        return (source == [addresses[2]] and why[addresses[0]].startswith("another work: ")
                and why[addresses[1]].startswith("perhaps not the study, so a person decides: "))

    @check("held_file_identity", "a file already in the folder that never was the study's document is not taken as the "
                                 "study when it is another work; one named as the document before stays")
    def _():
        if not pdf_reader():
            return None
        root, local = temporary / "identity-held", temporary / "identity-held-files"
        local.mkdir()
        (local / "notes.pdf").write_bytes(other_pdf)
        real = lambda: together(network({"doi:10.1509/jmr.13.0350": virality}), no_core(), web_network({}),
                                mock.patch.object(module, "check_identity", new=real_identity))
        run(real(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "notes.pdf"),),
                                       want_document=False))
        later = run(real(), lambda: S.save_study("10.1509/jmr.13.0350", root))["record"]
        kept_root = temporary / "identity-kept"
        run(together(network({"doi:10.1509/jmr.13.0350": virality}), no_core()),
            lambda: S.save_study("10.1509/jmr.13.0350", kept_root, add_files=(str(local / "notes.pdf"),)))
        kept = run(real(), lambda: S.save_study("10.1509/jmr.13.0350", kept_root))["record"]
        return (later["document"] == "" and [f["name"] for f in later["files"]] == ["notes.pdf"]
                and later["document_search"]["tried"][0]["result"].startswith("notes.pdf is not taken as the study")
                and kept["document"] == "10.1509_jmr.13.0350.pdf")

    @check("unfinished_download", "a browser's unfinished download and a PDF cut off before its end are refused, added "
                                  "or found")
    def _():
        root, local = temporary / "unfinished", temporary / "unfinished-files"
        local.mkdir()
        (local / "paper.pdf.crdownload").write_bytes(fixture_pdf)
        (local / "cut.pdf").write_bytes(b"%PDF-1.7 " + b"x" * 5000)
        net = lambda: together(network({"doi:10.1509/jmr.13.0350": work_doi},
                                       served={"https://one.example/a.pdf": b"%PDF-1.7 cut"}), no_core())
        found = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, links=(("link", "https://one.example/a.pdf"),)))
        return (raises(lambda: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(
                    ("paper.pdf", str(local / "paper.pdf.crdownload")),))), "has not finished")
                and raises(lambda: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(
                    str(local / "cut.pdf"),))), "was cut off")
                and found["record"]["document"] == "" and "cut off" in found["tried"][-1]["result"])

    @check("service_stops", "after a service refuses with HTTP 403, 429 or 503 no later request goes to it, at another "
                            "host or address of the same service or through a redirect either, and nothing is retried; "
                            "another service and an ordinary error are not affected")
    def _():
        sent, told = [], []

        def fake_open(request, timeout=0):
            sent.append(request.full_url)
            code = 429 if "semanticscholar" in request.full_url else 403 if "one.ac.uk" in request.full_url else 500
            raise urllib.error.HTTPError(request.full_url, code, "Refused", {}, None)

        def asked(url: str) -> str:
            try:
                S._request(url, "the site")
            except S.StudyError as err:
                return str(err)
            return ""
        S._stopped.clear()
        S._last_s2[0] = 0.0
        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_open), \
                mock.patch.object(module, "platform_key", return_value=""):
            S._on_refusal[0] = lambda service, code: told.append((service, code))
            try:
                first = raises(lambda: S.s2_get("https://api.semanticscholar.org/graph/v1/paper/DOI:x",
                                              sleep=lambda seconds: None), "HTTP 429")
                again = asked("https://pdfs.semanticscholar.org/x.pdf")
                asked("https://www.one.ac.uk/a")
                other_host, other_site = asked("https://eprints.one.ac.uk/b"), asked("https://two.ac.uk/b")
                asked("https://two.ac.uk/c")
            finally:
                S._on_refusal[0] = None
            handler, blocked = S.UnrequestedRedirects(), None
            request = urllib.request.Request("https://doi.org/10.1/x")
            blocked = raises(lambda: handler.redirect_request(request, None, 302, "Found", {}, "https://one.ac.uk/c"),
                             "refused an earlier request")
        S._stopped.clear()
        names = {"https://scholar.google.com/x": "google", "https://www.google.co.uk/x": "google",
                 "https://doi.org/10.48550/arXiv.1": "arxiv.org", "https://export.arxiv.org/api": "arxiv.org",
                 "https://pmc.ncbi.nlm.nih.gov/x": "nih.gov", "https://zenodo.org/x": "zenodo.org",
                 "http://127.0.0.1:8000/x": "127.0.0.1"}
        return (first and sent == ["https://api.semanticscholar.org/graph/v1/paper/DOI:x", "https://www.one.ac.uk/a",
                                   "https://two.ac.uk/b", "https://two.ac.uk/c"]
                and "refused an earlier request" in again and "refused an earlier request" in other_host
                and "HTTP 500" in other_site and blocked and told == [("semanticscholar.org", 429), ("one.ac.uk", 403)]
                and all(S.service_of(url) == name for url, name in names.items()))

    @check("study_pdf_fallback", "every open OpenAlex location's page is tried before the PDFs and a closed one never; "
                                 "a bot check is refused and a location's PDF is saved instead, without asking CORE; "
                                 "JATS XML is not HTML")
    def _():
        root, visited = temporary / "study-pdf", []
        pages = {landing: page("<title>Just a moment...</title>")}

        def fake_page(url, **_):
            visited.append(url)
            if url in pages:
                return pages[url], url, "utf-8"
            raise S.StudyError("no page")
        pdf_net = network({"doi:10.1509/jmr.13.0350": located}, served={located["best_oa_location"]["pdf_url"]: fixture_pdf})
        result = run(together(pdf_net, mock.patch.object(module, "fetch_page", side_effect=fake_page),
                              mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached"))),
                     lambda: S.save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        jats = b'<!DOCTYPE article PUBLIC "-//NLM//DTD JATS"><article><body>' + full_text("Valuable Virality") + \
            b"</body></article>"
        return (record["document"] == "10.1509_jmr.13.0350.pdf"
                and visited == [landing]
                and S.fulltext_reason(full_text("Valuable Virality")) == ""
                and S.fulltext_reason(full_text("Another Paper Entirely")) == ""
                and S.fulltext_reason(jats.replace(b"<html>", b"").replace(b"</html>", b"")) == "not an HTML page (JATS XML)")

    @check("landing_pdf_followed", "a refused repository landing page's citation_pdf_url, relative or absolute, is "
                                   "tried with the PDFs and saved, without asking CORE; a page without one adds none")
    def _():
        root = temporary / "study-landing"
        handle = "https://repository.example/handle/1/2"
        pdf_address = "https://repository.example/bitstream/1/2/paper.pdf"
        landing_page = (b'<html><head><title>Valuable Virality</title><meta name="citation_pdf_url" '
                        b'content="/bitstream/1/2/paper.pdf"></head><body></body></html>')
        work = dict(work_doi, best_oa_location={"is_oa": True, "landing_page_url": handle})
        result = run(together(network({"doi:10.1509/jmr.13.0350": work}, served={pdf_address: fixture_pdf}),
                              web_network({handle: landing_page}),
                              mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached"))),
                     lambda: S.save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        bare = []
        with mock.patch.object(module, "fetch_page", return_value=(b"<html><title>Valuable Virality</title></html>",
                                                                   handle, "utf-8")):
            S.fetch_document("OpenAlex", handle, "html", bare)
        return (record["document"] == "10.1509_jmr.13.0350.pdf"
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [pdf_address]
                and not bare and S.landing_pdfs(landing_page, "utf-8", handle) == [pdf_address])

    @check("landing_page_refused", "a page too short to be a study's full text, such as a landing page with a "
                                   "description, is refused and the PDF it names is saved; a folder's short HTML file "
                                   "gives way to its PDF, a full text does not")
    def _():
        root = temporary / "study-short-landing"
        record_page = "https://records.example/records/24837581"
        pdf_address = "https://records.example/records/24837581/files/paper.pdf"
        landing = page('<title>Valuable Virality</title><meta name="citation_pdf_url" content="' + pdf_address + '">')
        work = dict(work_doi, best_oa_location={"is_oa": True, "landing_page_url": record_page})
        result = run(together(network({"doi:10.1509/jmr.13.0350": work}, served={pdf_address: fixture_pdf}),
                              web_network({record_page: landing}),
                              mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached"))),
                     lambda: S.save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.pdf"
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [pdf_address]
                and not any(f["name"].endswith(".html") for f in record["files"])
                and S.fulltext_reason(landing).startswith("a page of ")
                and S.held_document({"a.html": lambda: landing, "a.pdf": lambda: fixture_pdf}) == "a.pdf"
                and S.held_document({"a.html": lambda: full_text("Valuable Virality"),
                                   "a.pdf": lambda: fixture_pdf}) == "a.html")

    @check("arxiv_through_browser", "every arXiv API request goes through the headless browser and never through the "
                                    "Python client")
    def _():
        fresh_arxiv()
        sent = []
        with mock.patch.object(module, "browser_get", side_effect=lambda url, label="arXiv", **_: sent.append(url)
                               or b"x"), \
                mock.patch.object(module, "http_get", side_effect=AssertionError("the Python client reached arXiv")):
            answers = [S.arxiv_get(url, sleep=lambda seconds: None, clock=lambda: 500.0)
                       for url in ("https://export.arxiv.org/api/query?id_list=x", "https://export.arxiv.org/api/query?id_list=y")]
        fresh_arxiv()
        return answers == [b"x", b"x"] and len(sent) == 2

    @check("browser_main_frame_only", "the headless browser starts Edge, or Chrome where Edge is missing, lets only "
                                      "its main-frame navigation through, answers 404 with None and 429 with a "
                                      "refusal, closes, and names Playwright when it is missing")
    def _():
        events = []

        class Response:
            def __init__(self, status: int, body: bytes = b"", headers: Optional[dict] = None):
                self.status, self._body, self.headers = status, body, headers or {}

            def body(self) -> bytes:
                return self._body
        answers = {"https://export.arxiv.org/api/query?id_list=2609.26532": Response(200, b"<feed/>"),
                   "https://export.arxiv.org/api/none": Response(404),
                   "https://export.arxiv.org/api/query?id_list=x": Response(429, headers={"retry-after": "5"})}

        class Request:
            def __init__(self, navigation: bool, frame):
                self._navigation, self.frame = navigation, frame

            def is_navigation_request(self) -> bool:
                return self._navigation

        class Route:
            def __init__(self, request):
                self.request = request

            def continue_(self):
                events.append("continue")

            def abort(self):
                events.append("abort")

        class Page:
            main_frame = object()

            def __init__(self, context):
                self.context, self.handler = context, None

            def route(self, pattern: str, handler):
                self.handler = handler

            def goto(self, url: str, **_):
                events.append("goto " + url)
                return answers[url]

        class Context:
            def new_page(self):
                return Page(self)

        class Browser:
            def new_context(self, **_):
                return Context()

            def close(self):
                events.append("browser closed")

        class Chromium:
            def launch(self, channel: str, headless: bool):
                events.append("launch {0} {1}".format(channel, headless))
                if channel == "msedge":
                    raise RuntimeError("Chromium distribution 'msedge' is not found")
                return Browser()

        class Driver:
            chromium = Chromium()

            def start(self):
                return self

            def stop(self):
                events.append("driver stopped")
        sync_api = types.ModuleType("playwright.sync_api")
        sync_api.sync_playwright = Driver
        package = types.ModuleType("playwright")
        package.sync_api = sync_api
        S.close_browser()
        real = mock.patch.object(module, "_browser_page", new=real_browser_page)
        with mock.patch.dict(sys.modules, {"playwright": package, "playwright.sync_api": sync_api}), real, \
                mock.patch.object(atexit, "register"):
            got = S.browser_get("https://export.arxiv.org/api/query?id_list=2609.26532")
            page_ = S._browser["page"]
            page_.handler(Route(Request(True, page_.main_frame)))
            page_.handler(Route(Request(False, page_.main_frame)))
            page_.handler(Route(Request(True, object())))
            missing = S.browser_get("https://export.arxiv.org/api/none")
            try:
                S.browser_get("https://export.arxiv.org/api/query?id_list=x")
                refused = None
            except S.Refused as err:
                refused = (err.code, err.retry_after)
            S.close_browser()
        closed = events[-2:] == ["browser closed", "driver stopped"] and not S._browser
        with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}), \
                mock.patch.object(module, "_browser_page", new=real_browser_page):
            no_playwright = raises(lambda: S.browser_get("https://export.arxiv.org/api/query?id_list=2609.26532"),
                                   "Playwright for Python is not installed")
        return (got == b"<feed/>" and missing is None and refused == (429, 5.0)
                and events[:2] == ["launch msedge True", "launch chrome True"]
                and events.count("continue") == 1 and events.count("abort") == 2 and closed and no_playwright)

    @check("work_pause", "a save starts a random 25 to 50 seconds times the pace factor after the previous save in the "
                         "store ended, kept across runs in the store's pause file; a refusal doubles the factor and "
                         "sets a wall held at 1.25 times until its re-test, which doubles after a failed re-test; a "
                         "Retry-After is a minimum; a save records its end even when it fails; --plan neither waits "
                         "nor records")
    def _():
        def store_at(name: str) -> Path:
            folder = temporary / name
            folder.mkdir()
            return folder

        def pace(folder: Path) -> tuple:
            state = S._pause_state(folder)
            return state["factor"], state["wall"], state["retest_after"], state["retest_at"], state["not_before"]
        store = store_at("pause-store")
        sleeps, picks = [], []

        def pick(low: float, high: float) -> float:
            picks.append((low, high))
            return high
        first = real_pause(store, sleep=sleeps.append, clock=lambda: 1000.0, pick=pick)
        real_mark(store, clock=lambda: 1000.0)
        fresh = pace(store) == (1.0, None, 300.0, None, 0.0)
        waited = real_pause(store, sleep=sleeps.append, clock=lambda: 1010.0, pick=pick)
        passed = real_pause(store, sleep=sleeps.append, clock=lambda: 1060.0, pick=pick)
        set_back = real_pause(store, sleep=sleeps.append, clock=lambda: 10.0, pick=pick)
        real_mark(store, refused=True, retry_after=120.0, clock=lambda: 2000.0)
        braked = pace(store) == (2.0, 1.0, 300.0, 2300.0, 2120.0)
        retry_after = real_pause(store, sleep=sleeps.append, clock=lambda: 2010.0, pick=lambda low, high: low)
        factors = []
        for moment in (2200.0, 2250.0, 2280.0, 2400.0, 2450.0):
            real_mark(store, clock=lambda moment=moment: moment)
            factors.append(pace(store)[0])
        held = pace(store)[1] == 1.0
        passed_store, failed_store = store_at("pause-retest-passed"), store_at("pause-retest-failed")
        for folder in (passed_store, failed_store):
            (folder / S.PAUSE_FILE).write_bytes((store / S.PAUSE_FILE).read_bytes())
        real_mark(passed_store, clock=lambda: 2500.0)
        real_mark(failed_store, refused=True, clock=lambda: 2500.0)
        slowed = real_pause(failed_store, sleep=sleeps.append, clock=lambda: 2510.0, pick=pick)  # both ends doubled
        slowed_range = picks[-1]
        (store_at("pause-bad") / S.PAUSE_FILE).write_text('{"ended": 1, "factor": 99}', encoding="utf-8")
        tree = temporary / "pause-tree" / "studies"
        tree.mkdir(parents=True)
        real_mark(tree, clock=lambda: 1.0)
        order, marks = [], []

        def fake_save(*args, **kwargs):
            order.append("save")
            S.Refused("arXiv is limiting this IP address (HTTP 429).", 429, 30.0)  # a refusal met during the save
            return {}
        with mock.patch.object(module, "pause_before_work", side_effect=lambda root: order.append("pause") or 0.0), \
                mock.patch.object(module, "mark_work_done", side_effect=lambda root, refused=False, retry_after=0.0:
                                  marks.append((refused, retry_after)) or order.append("mark")), \
                mock.patch.object(module, "_save_one", side_effect=fake_save):
            S.save_study("10.1509/jmr.13.0350", store)
            S.save_study("10.1509/jmr.13.0350", store, plan=True)
            # A links file's own requests wait first, and a refusal of one of them counts, with its Retry-After.
            links = temporary / "pause-links.json"
            links.write_text('{"10.1509/jmr.13.0350": []}', encoding="utf-8")
            batch, order[:] = list(order), []
            seen, marks[:] = list(marks), []
            with mock.patch.object(module, "prefetch", side_effect=lambda dois: order.append("prefetch") or S.Refused(
                    "CORE is limiting this IP address (HTTP 429).", 429, 60.0)), \
                    mock.patch.object(module, "prefetch_arxiv"):
                S.save_linked(links, store)
            batch_order, batch_marks = list(order), list(marks)
            order[:], marks[:] = [], []
            with mock.patch.object(module, "prefetch", side_effect=lambda dois: order.append("prefetch")), \
                    mock.patch.object(module, "prefetch_arxiv"):
                S.save_linked(links, store)
            quiet_order = list(order)
            order[:], marks[:] = batch, seen
        failing = []
        with mock.patch.object(module, "pause_before_work", return_value=0.0), \
                mock.patch.object(module, "mark_work_done", side_effect=lambda root, refused=False, retry_after=0.0:
                                  failing.append(refused)), \
                mock.patch.object(module, "_save_one", side_effect=S.StudyError("no such work")):
            raises(lambda: S.save_study("10.1509/jmr.13.0350", store), "no such work")
        return (S.WORK_PAUSE == (25.0, 50.0) and first == 0.0 and fresh and waited == 40.0 and passed == 0.0
                and set_back == 50.0 and braked and retry_after == 110.0 and picks[2] == (25.0, 50.0)
                and slowed == 90.0 and slowed_range == (50.0, 100.0)
                and factors == [1.6667, 1.3889, 1.25, 1.0417, 1.0] and held
                and pace(passed_store)[1:4] == (None, 300.0, None)
                and pace(failed_store) == (2.0, 1.0, 600.0, 3100.0, 2120.0)
                and S._pause_state(temporary / "pause-bad") == {} and not (tree / S.PAUSE_FILE).exists()
                and order == ["pause", "save", "mark", "save"] and marks == [(True, 30.0)] and failing == [False]
                and batch_order == ["pause", "prefetch", "mark", "pause", "save", "mark"]
                and batch_marks == [(True, 60.0), (True, 30.0)]
                and quiet_order == ["pause", "prefetch", "pause", "save", "mark"])

    @check("one_save_at_a_time", "a second save in the store waits for the first to end, and a store that is a link is "
                                 "refused with nothing written through it")
    def _():
        import io
        store, order = temporary / "turns", []
        store.mkdir()

        def slow(value, *args, **kwargs):
            order.append("begin")
            time.sleep(0.2)
            order.append("end")
            return {}
        with mock.patch.object(module, "_save_one", side_effect=slow), \
                mock.patch.object(sys, "stderr", new=io.StringIO()) as said:
            savers = [threading.Thread(target=S.save_study, args=("10.1509/jmr.13.0350", store)) for _ in range(3)]
            for saver in savers:
                saver.start()
            for saver in savers:
                saver.join(20)
            waited = said.getvalue()
        target, linked = temporary / "turns-target", temporary / "turns-link"
        target.mkdir()
        try:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(target), str(linked))
            else:
                os.symlink(str(target), str(linked), target_is_directory=True)
        except (AttributeError, ImportError, NotImplementedError, OSError):
            return None
        with mock.patch.object(module, "mark_work_done", new=real_mark):
            refused = raises(lambda: S.save_study("10.1509/jmr.13.0350", linked), "symlink or junction")
        os.rmdir(linked) if os.name == "nt" else os.unlink(linked)
        return (order == ["begin", "end"] * 3 and "another save in" in waited and refused and not list(target.iterdir()))

    @check("stopped_save", "a stop while a new work is written leaves no folder, and one while a stored work is written "
                           "leaves it incomplete until it is saved again, without keeping the same file twice")
    def _():
        root, local = temporary / "stopped", temporary / "stopped-files"
        local.mkdir()
        (local / "paper.pdf").write_bytes(b"%PDF-1.4 the study\n%%EOF")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        save = lambda **more: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, **more))
        given = {"add_files": (str(local / "paper.pdf"),)}

        def stop(*args):
            raise KeyboardInterrupt
        stops, whole = [], []
        folder = root / "studies" / "business" / "marketing" / "valuable-virality"
        for name, options in (("_rename", given), (None, dict(want_document=False)), ("_write", given)):
            real_write, count = S._write, []

            def last(path, data):  # the record is the last file a save writes
                return stop() if path.name.endswith(".study.json") else real_write(path, data)
            try:
                if name is None:
                    save(**options)
                else:
                    with mock.patch.object(module, name, side_effect=stop if name == "_rename" else last):
                        save(**options)
            except KeyboardInterrupt:
                stops.append(name)
            stops.append(len(S.index_store(root)))
            whole.append(folder.is_dir() and S.complete(folder))
        half = any(whole) or not (folder / "10.1509_jmr.13.0350.pdf").is_file()
        save(**given)
        left = folder.parent / (S.STAGE + "0")   # a killed process leaves its half-written folder, which is no work
        shutil.copytree(folder, left)
        digest = S.sha256_bytes(b"%PDF-1.4 the study\n%%EOF")
        return (stops[0] == "_rename" and stops[1] == 0 and stops[2] > 0 and stops[3] == "_write" and not half
                and S.complete(folder, digest) and not S.complete(folder, S.sha256_bytes(b"other"))
                and sorted(p.name for p in folder.glob("*.pdf")) == ["10.1509_jmr.13.0350.pdf"]
                and S.find_existing(root, {"doi": "10.1509/jmr.13.0350"}) == folder)

    @check("given_again", "a version or a confirmation given with the study's own file again goes into its record; "
                          "another work's file is still refused")
    def _():
        if not pdf_reader():
            return None
        local = temporary / "again-files"
        local.mkdir()
        for name, data in (("own.pdf", own_pdf), ("retitled.pdf", retitled_pdf), ("other.pdf", other_pdf)):
            (local / name).write_bytes(data)

        def save(store: str, name: str, **options):
            patches = together(network({"doi:10.1509/jmr.13.0350": virality}), no_core(), web_network({}),
                               mock.patch.object(module, "check_identity", new=real_identity))
            return run(patches, lambda: S.save_study("10.1509/jmr.13.0350", temporary / store,
                                                   add_files=(str(local / name),), **options))["record"]
        save("again-version", "own.pdf")
        versioned = save("again-version", "own.pdf", version="accepted manuscript")
        save("again-confirmed", "retitled.pdf", want_document=False)
        doubted = raises(lambda: save("again-confirmed", "retitled.pdf"), "may not be 'Valuable Virality'")
        confirmed = save("again-confirmed", "retitled.pdf", confirmed="the owner: the working paper")
        kept = save("again-confirmed", "retitled.pdf", version="preprint")
        save("again-other", "other.pdf", want_document=False)
        return (versioned["document_check"]["version"] == "accepted manuscript" and doubted
                and confirmed["document_check"]["confirmed"] == "the owner: the working paper"
                and kept["document_check"]["version"] == "preprint" and kept["document_check"]["confirmed"]
                and len(kept["files"]) == 1
                and raises(lambda: save("again-other", "other.pdf", confirmed="the owner"), "is another work"))

    @check("approved_bytes", "a file or page that changed after it was checked is not saved, and a page keeps the address "
                             "that answered, so it cannot replace a page from another one unasked")
    def _():
        root, local = temporary / "approved", temporary / "approved.pdf"
        local.write_bytes(b"%PDF-1.4 approved\n%%EOF")
        digest = S.sha256_bytes(local.read_bytes())
        local.write_bytes(b"%PDF-1.4 changed\n%%EOF")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        changed = raises(lambda: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(
            ("downloaded.pdf", str(local), digest),))), "changed after it was checked")
        pages = site_pages("https://design.example.test/all", "/color", "/icons")   # both pages declare one address
        save_page(root, pages, "/color")
        saved = temporary / "approved.html"
        saved.write_bytes(pages["https://design.example.test/icons"])
        came = {"served": "https://design.example.test/icons", "charset": "utf-8", "sha256": S.sha256_bytes(saved.read_bytes())}
        give = lambda **more: run(web_network({}), lambda: S.save_study(
            "https://design.example.test/color", root, page=str(saved), kind="documentation", field="computer_science/software",
            page_from=came, **more))
        other_page = raises(lambda: give(), "this one comes from https://design.example.test/icons")
        came["sha256"] = "0" * 64
        return changed and other_page and raises(lambda: give(), "changed after it was checked")

    @check("shared_services", "requests from two commands on a store start an API's interval apart, a refusal one queue "
                              "recorded stops the other's requests, a plan writes nothing, and a damaged record stops all")
    def _():
        store, waits, real, during = temporary / "services", [], time.time, []
        store.mkdir()

        def wait(seconds: float) -> None:
            waits.append(seconds)
            if during:   # what another command does during this wait, ending as the wait does
                during.pop()()
        clock = lambda: real() + sum(waits)
        with mock.patch.object(time, "sleep", side_effect=wait), mock.patch.object(time, "time", side_effect=clock):
            for _ in range(2):
                S.use_store(store)
                S._last_openaire[0] = 0.0   # as in a new process
                S._reserve(S._last_openaire, S.OPENAIRE_INTERVAL, None, None)
            paced, waits[:] = list(waits), []
            # Two commands wait for one time: the other goes first, so this one waits a whole interval more.
            during.append(lambda: S.take_turn(store, "api.openaire.eu", S.OPENAIRE_INTERVAL))
            S.take_turn(store, "api.openaire.eu", S.OPENAIRE_INTERVAL)
            together, waits[:] = list(waits), []
            with S.services(store) as entries:
                S.service_entry(entries, "export.arxiv.org")["next_at"] = time.time() + 9e6
            S.take_turn(store, "export.arxiv.org", S.ARXIV_INTERVAL)
            set_back, waits[:] = sum(waits), []
            # A refusal that another command meets during the wait stops the request that waited.
            def refused() -> None:
                with S.services(store) as entries:
                    S.service_entry(entries, "arxiv.org")["refused"] = {"when": "2026-12-23T07:00:00", "sign": "http-429"}
            during.append(refused)
            S._stopped.clear()
            S._last_arxiv[0] = 0.0
            with mock.patch.object(module, "browser_get", side_effect=AssertionError("arXiv was asked")):
                held_back = raises(lambda: S.arxiv_get("https://export.arxiv.org/api/query?id_list=x"),
                                   "until the owner allows it\\.$") and len(waits) == 1
            # One recorded before the request asks for its turn stops it without a wait, and takes no turn.
            with S.services(store) as entries:
                turn = S.service_entry(entries, "api.openaire.eu")["next_at"] = time.time() + 60
                S.service_entry(entries, S.service_of("https://api.openaire.eu/"))["refused"] = {
                    "when": "2026-12-23T07:00:00", "sign": "http-429"}
            S._stopped.clear()
            waits[:] = []
            unwaited = raises(lambda: S._reserve(S._last_openaire, S.OPENAIRE_INTERVAL, None, None), "until the owner allows it\\.$")
            S._stopped.clear()
            unwaited = (raises(lambda: S.take_turn(store, "api.openaire.eu", S.OPENAIRE_INTERVAL), "until the owner allows it\\.$")
                        and unwaited and not waits and S.read_services(store)["api.openaire.eu"]["next_at"] == turn)
            with S.services(store) as entries:
                entries[S.service_of("https://api.openaire.eu/")]["refused"] = None
            S.use_store(None)
            S._stopped.clear()
        with S.services(store) as entries:
            S.service_entry(entries, "example.test")["refused"] = {"when": "2026-12-23T07:00:00", "sign": "captcha", "note": ""}
        before = (store / S.SERVICES_FILE).read_bytes()
        S.use_store(store, paced=False)
        S._stopped.clear()
        S._reserve(S._last_openaire, S.OPENAIRE_INTERVAL, None, lambda: 100.0)
        stopped = raises(lambda: S.check_service("https://www.example.test/a"), "until the owner allows it\\.$")
        S.check_service("https://other.test/a")
        unwritten = (store / S.SERVICES_FILE).read_bytes() == before
        (store / S.SERVICES_FILE).write_text("[", encoding="utf-8")
        S._stopped.clear()
        damaged = raises(lambda: S.check_service("https://www.example.test/a"), "is not the record of services")
        S.use_store(None)
        S._stopped.clear()
        return (len(paced) == 1 and S.OPENAIRE_INTERVAL - 5 < paced[0] <= S.OPENAIRE_INTERVAL and set_back <= S.ARXIV_INTERVAL + 1
                and len(together) == 2 and together[1] > S.OPENAIRE_INTERVAL - 5 and held_back and unwaited and stopped
                and unwritten and damaged)

    @check("arxiv_one_command", "a request to arXiv's API keeps every other command on the store waiting from its turn to "
                                "its answer, and the interval counts from the answer, also in a store that is made for it")
    def _():
        store, moved, real, seen = temporary / "arxiv-turns", [0.0], time.time, []

        def another() -> None:   # another command, which does not wait
            with S.locked(store / S.ARXIV_LOCK, "arXiv is being asked", 0.0):
                seen.append("free")

        def slow(url: str, label: str) -> bytes:
            seen.append(raises(another, "being asked"))
            moved[0] += 40   # longer than the interval
            return b"answer"
        with mock.patch.object(time, "sleep", side_effect=lambda seconds: moved.__setitem__(0, moved[0] + seconds)), \
                mock.patch.object(time, "time", side_effect=lambda: real() + moved[0]), \
                mock.patch.object(module, "browser_get", side_effect=slow):
            S.use_store(store)
            S._stopped.clear()
            S._last_arxiv[0] = 0.0
            try:
                answer = S.arxiv_get("https://export.arxiv.org/api/query?id_list=x")
                left = S.read_services(store)["export.arxiv.org"]["next_at"] - time.time()
            finally:
                S.use_store(None)
                S._last_arxiv[0] = 0.0
        another()
        return answer == b"answer" and seen == [True, "free"] and S.ARXIV_INTERVAL - 1 < left <= S.ARXIV_INTERVAL

    @check("new_store_raced", "the first save in a new store that finds another command's work there writes nothing over it "
                              "and asks to be run again")
    def _():
        root, local, real = temporary / "raced", temporary / "raced.pdf", S.render_summary
        local.write_bytes(b"%PDF-1.4 the study\n%%EOF")
        save = lambda **more: S.save_study("10.1509/jmr.13.0350", root, **more)
        saved = []

        def overtaken(*args):   # another command saves the same work after this save was planned
            if not saved:
                saved.append(None)
                save(want_document=False)
                saved[:] = [{p: p.read_bytes() for p in root.rglob("*.*") if p.is_file()}]
            return real(*args)

        def first():
            with mock.patch.object(module, "render_summary", side_effect=overtaken):
                return save(add_files=(str(local),))
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        stopped = raises(lambda: run(net(), first), "meanwhile; run this save again")
        kept = len(saved[0]) >= 2 and all(p.read_bytes() == data for p, data in saved[0].items())
        again = run(net(), lambda: save(add_files=(str(local),)))["record"]["document"]
        # Another command makes the store just as this save's turn begins: the turn takes the lock, and the save not again.
        early, real_turn, real_lock, held_now = temporary / "raced-early", S.store_turn, S.locked, set()

        @contextlib.contextmanager
        def made_meanwhile(path, *args, **more):
            path.mkdir()
            with real_turn(path, *args, **more) as held:
                yield held

        @contextlib.contextmanager
        def lock_once(path, *args):   # fails where the real lock would wait for itself without end
            if path in held_now:
                raise AssertionError("{0} is taken twice".format(path.name))
            held_now.add(path)
            try:
                with real_lock(path, *args):
                    yield
            finally:
                held_now.discard(path)
        with mock.patch.object(module, "store_turn", new=made_meanwhile), mock.patch.object(module, "locked", new=lock_once):
            result = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", early, add_files=(str(local),)))
        return stopped and kept and again and result["record"]["document"]

    @check("s2_supplement", "Semantic Scholar's open access PDF is tried after OpenAlex's copies and before CORE")
    def _():
        root = temporary / "study-s2"
        pdf_address = "https://repository.example/s2/valuable-virality.pdf"
        asked = []

        def fake_s2(url, data=None, **_):
            asked.append(url)
            return json.dumps({"openAccessPdf": {"url": pdf_address, "status": "GREEN"}}).encode("utf-8")
        result = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}, served={pdf_address: fixture_pdf}),
                              mock.patch.object(module, "s2_get", side_effect=fake_s2),
                              mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached"))),
                     lambda: S.save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.pdf" and asked == [S.S2_PAPER.format(doi="10.1509/jmr.13.0350")]
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [pdf_address])

    @check("prefetch_batches", "prefetch asks CORE about CORE_BATCH DOIs a search, Semantic Scholar about BATCH_MAX a "
                               "request and OpenAIRE about OPENAIRE_BATCH a request, and later lookups use the "
                               "answers without a request")
    def _():
        dois = ["10.1000/study.{0}".format(n) for n in range(45)] + ['10.1000/bad"quote']
        core_queries, s2_bodies = [], []

        def fake_core(url, sleep=None, clock=None, accept=S.JSON_ACCEPT):
            query = urllib.parse.unquote(urllib.parse.urlsplit(url).query.split("q=", 1)[1].split("&", 1)[0])
            core_queries.append((url.startswith(S.CORE_BATCH_SEARCH.split("?")[0])
                                 and "limit={0}".format(S.CORE_PAGE) in url,
                                 query.count("doi:")))
            asked = re.findall(r'doi:"([^"]+)"', query)
            return json.dumps({"results": [{"id": n, "doi": d, "downloadUrl": "https://core.example/{0}.pdf".format(n)}
                                           for n, d in enumerate(asked) if not d.endswith(".7")]}).encode("utf-8")

        def fake_s2(url, data=None, **_):
            ids = json.loads(data.decode("utf-8"))["ids"]
            s2_bodies.append(len(ids))
            return json.dumps([{"openAccessPdf": {"url": "https://s2.example/" + i[4:] + ".pdf"}}
                               if i.endswith(".3") else None for i in ids]).encode("utf-8")
        openaire_asked = []

        def fake_openaire(url, **_):
            asked = urllib.parse.unquote(urllib.parse.urlsplit(url).query.split("pid=", 1)[1].split("&", 1)[0])
            openaire_asked.append(len(asked.split(",")))
            product = {"mainTitle": "Study five", "pids": [{"scheme": "doi", "value": "10.1000/study.5"}],
                       "instances": [{"accessRight": {"label": "OPEN"}, "urls": ["https://repo.example/5.pdf"]}]}
            return json.dumps({"results": [product]}).encode("utf-8")
        with mock.patch.object(module, "core_get", side_effect=fake_core), \
                mock.patch.object(module, "s2_get", side_effect=fake_s2), \
                mock.patch.object(module, "openaire_get", side_effect=fake_openaire):
            report = S.prefetch(dois)
        with mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached")), \
                mock.patch.object(module, "s2_get", side_effect=AssertionError("S2 reached")), \
                mock.patch.object(module, "openaire_get", side_effect=AssertionError("OpenAIRE reached")):
            cached = S.core_sources("10.1000/STUDY.4")
            empty = S.core_sources("10.1000/study.7")
            s2_hit, s2_miss = S.s2_sources("10.1000/study.3"), S.s2_sources("10.1000/study.4")
            openaire_hit, openaire_miss = S.openaire_sources("10.1000/study.5"), S.openaire_sources("10.1000/study.6")
        S._core_cache.clear()
        S._s2_cache.clear()
        S._openaire_cache.clear()
        def sizes(total: int, size: int) -> list:
            return [min(size, total - i) for i in range(0, total, size)]
        return (core_queries == [(True, n) for n in sizes(45, S.CORE_BATCH)] and s2_bodies == sizes(45, S.S2_BATCH_SIZE)
                and openaire_asked == sizes(45, S.OPENAIRE_BATCH)
                and report == {"dois": 45, "core_searches": len(sizes(45, S.CORE_BATCH)), "core_failed": 0,
                               "s2_requests": len(sizes(45, S.S2_BATCH_SIZE)), "s2_failed": 0,
                               "openaire_requests": len(sizes(45, S.OPENAIRE_BATCH)), "openaire_failed": 0}
                and cached[1][0][1].startswith("https://core.example/") and empty == ([], [])
                and s2_hit == [("Semantic Scholar", "https://s2.example/10.1000/study.3.pdf")] and s2_miss == []
                and openaire_hit == ([], [("OpenAIRE", "https://repo.example/5.pdf")]) and openaire_miss == ([], []))

    @check("openaire_supplement", "OpenAIRE's copies are tried after Semantic Scholar and before CORE, each instance "
                                  "in order whatever its access right")
    def _():
        root = temporary / "study-openaire"
        repository = "https://repository.example/handle/42/valuable-virality.pdf"
        products = {"results": [
            {"mainTitle": "Valuable Virality", "pids": [{"scheme": "doi", "value": "10.1509/jmr.13.0350"}],
             "instances": [{"accessRight": {"label": "CLOSED"}, "urls": ["https://closed.example/v.pdf"]},
                           {"accessRight": {"label": "OPEN"}, "urls": [repository]}]},
            {"mainTitle": "Analisis de las narraciones publicitarias colombianas",
             "instances": [{"accessRight": {"label": "OPEN"}, "urls": ["https://other.example/t.pdf"],
                            "alternateIdentifiers": [{"scheme": "doi", "value": "10.1509/JMR.13.0350"}]}]}]}
        order = []

        def fake_s2(url, data=None, **_):
            order.append("Semantic Scholar")
            return None

        def fake_openaire(url, **_):
            order.append("OpenAIRE")
            return json.dumps(products).encode("utf-8")
        result = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}, served={repository: fixture_pdf}),
                              mock.patch.object(module, "s2_get", side_effect=fake_s2),
                              mock.patch.object(module, "openaire_get", side_effect=fake_openaire),
                              mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached"))),
                     lambda: S.save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.pdf" and order == ["Semantic Scholar", "OpenAIRE"]
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [repository]
                and [t["url"] for t in result["tried"]] == ["https://closed.example/v.pdf"])

    @check("pacing_threads", "requests from several threads start CORE_INTERVAL seconds apart; arXiv takes one at a time")
    def _():
        sleeps, last = [], [0.0]
        for _ in range(3):
            S._reserve(last, S.CORE_INTERVAL, sleeps.append, lambda: 100.0)
        return sleeps == [S.CORE_INTERVAL, 2 * S.CORE_INTERVAL] and last[0] == 100.0 + 2 * S.CORE_INTERVAL \
            and isinstance(S._arxiv_lock, type(threading.Lock()))

    @check("study_core", "CORE's full-text link for the DOI is used when arXiv and OpenAlex have no copy")
    def _():
        root = temporary / "study-core"
        core_url = "https://repository.example/handle/123/valuable-virality"
        found = {"results": [{"doi": "10.1509/JMR.13.0350", "urls": [{"type": "fulltext", "url": core_url}],
                              "downloadUrl": "", "title": "Valuable Virality"},
                             {"doi": "10.9999/other", "urls": [{"type": "fulltext", "url": "https://wrong.example"}]}]}
        result = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(found),
                              web_network({core_url: full_text("Valuable Virality")})),
                     lambda: S.save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.html"
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [core_url])

    @check("study_missing", "with no open copy anywhere the work is still saved, and its record says what was tried")
    def _():
        root = temporary / "study-missing"
        result = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(), web_network({})),
                     lambda: S.save_study("10.1509/jmr.13.0350", root))
        record = json.loads((result["directory"] / "10.1509_jmr.13.0350.study.json").read_text(encoding="utf-8"))
        return (record["document"] == "" and record["document_search"]["checked"] == "2026-11-26"
                and record["document_search"]["tried"] == [{"source": "CORE", "url": "",
                                                            "result": "no record of the DOI with a copy"}]
                and result["files"] == ["SUMMARY_10.1509_jmr.13.0350.md", "10.1509_jmr.13.0350.study.json"]
                and record["references_search"]["result"] == "no reference list was found")

    @check("search_incomplete", "a platform or site that refuses for now is named apart from one without a copy, in the "
                                "record and in what a run prints; a site's HTTP 403 and a complete search are not")
    def _():
        import io
        root, doi = temporary / "study-unanswered", "10.1509/jmr.13.0350"
        busy, closed = "https://busy.example/paper", "https://closed.example/paper"
        limited = S.Refused("Semantic Scholar is limiting this IP address (HTTP 429); wait before the next request.", 429)
        pages = {busy: S.Refused("busy.example request failed (HTTP 503).", 503),
                 closed: S.Refused("closed.example request failed (HTTP 403).", 403)}

        def search(s2, links: list) -> tuple:
            links_file = temporary / "unanswered-links.json"
            links_file.write_text(json.dumps({doi: links}), encoding="utf-8")
            errors = io.StringIO()
            patches = together(network({"doi:" + doi: work_doi}), no_core(),
                               mock.patch.object(module, "s2_get", side_effect=s2),
                               mock.patch.object(module, "fetch_page", side_effect=lambda url, **_: (_ for _ in ()).throw(
                                   pages[url])))
            with mock.patch.object(sys, "stderr", errors):
                run(patches, lambda: S.main(["--links", str(links_file), "--out-dir", str(root)]))
                run(patches, lambda: S.main([doi, "--out-dir", str(root)]))
            path = root / "studies" / "business" / "marketing" / "valuable-virality" / "10.1509_jmr.13.0350.study.json"
            return json.loads(path.read_text(encoding="utf-8"))["document_search"], errors.getvalue()
        _, linked = search(limited, [busy, closed])
        refused, printed = search(limited, [closed])
        complete, plain = search(lambda url, data=None, **_: b"{}", [closed])
        return ("no answer this time from Semantic Scholar, busy.example, so a later run" in linked
                and refused["unanswered"] == ["Semantic Scholar"]
                and "incomplete: no answer this time from Semantic Scholar" in printed
                and "no open copy of the study was found" not in printed
                and "unanswered" not in complete and "no open copy of the study was found; tried:" in plain
                and "later run" not in plain)

    @check("links_after_platforms", "given links are tried only after every platform finds no copy, and the first "
                                    "that is a PDF or an HTML page neither a bot check nor empty is saved")
    def _():
        root = temporary / "study-links"
        checking, own = "https://checking.example/paper", "https://author.example/valuable-virality"
        result = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(),
                              web_network({checking: page("<title>Just a moment...</title>"),
                                           own: full_text("Valuable Virality")})),
                     lambda: S.save_study("10.1509/jmr.13.0350", root,
                                        links=(("Bing link", checking), ("session log link", own))))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.html"
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [own]
                and [t["source"] for t in result["tried"]] == ["CORE", "Bing link"]
                and result["tried"][1]["result"].startswith("a bot check"))

    @check("ascii_address", "an address outside ASCII is sent percent-encoded, with an IDNA host; an ASCII one unchanged")
    def _():
        return (S.ascii_address("https://doi.org/10.1/x\u2020y?q=\u00e9") == "https://doi.org/10.1/x%E2%80%A0y?q=%C3%A9"
                and S.ascii_address("https://b\u00fccher.example/a b") == "https://xn--bcher-kva.example/a%20b"
                and S.ascii_address("https://a.example/p?q=1#f") == "https://a.example/p?q=1#f")

    @check("links_file", "--links reads each work's ID and its addresses, labels them by found_by, drops repeats, "
                         "refuses a web address as an ID, a link that is not http(s) and other flags, and saves each "
                         "work")
    def _():
        import io
        folder = temporary / "links-file"
        folder.mkdir(parents=True, exist_ok=True)
        good = folder / "links.json"
        own = "https://author.example/valuable-virality"
        good.write_text(json.dumps({"10.1509/jmr.13.0350": [own, own, {"url": own, "found_by": "Bing"},
                                                            {"url": "https://b.example/x"}]}), encoding="utf-8")
        bad_id, bad_link = folder / "bad-id.json", folder / "bad-link.json"
        bad_id.write_text(json.dumps({"https://site.example/page": [own]}), encoding="utf-8")
        bad_link.write_text(json.dumps({"10.1509/jmr.13.0350": ["ftp://x.example/a.pdf"]}), encoding="utf-8")
        root = temporary / "study-links-file"
        results = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(),
                               web_network({own: full_text("Valuable Virality")})),
                      lambda: S.save_linked(good, root))
        errors = io.StringIO()
        with mock.patch.object(sys, "stderr", errors):
            mixed = S.main(["10.1509/jmr.13.0350", "--links", str(good), "--out-dir", str(root)])
            no_store = S.main(["--links", str(good)])
        return (S.read_links(good)["10.1509/jmr.13.0350"] == [("link", own), ("Bing link", own),
                                                             ("link", "https://b.example/x")]
                and raises(lambda: S.read_links(bad_id), "scholarly ID") and raises(lambda: S.read_links(bad_link), "http")
                and len(results) == 1 and results[0][2] == ""
                and results[0][1]["record"]["document"] == "10.1509_jmr.13.0350.html"
                and mixed == 2 and no_store == 2 and "remove a work's ID" in errors.getvalue())

    science = "https://www.sciencedirect.com/science/article/pii/S0000000000000001"
    linking = "https://linkinghub.elsevier.com/retrieve/pii/S0000000000000001"
    gate = "https://www.researchgate.net/publication/1_Valuable_Virality"
    gate_pdf = "https://www.researchgate.net/profile/A-Author/publication/1_Valuable_Virality/links/1/paper.pdf"

    @check("unrequested_sites", "a closed OpenAlex location, a ScienceDirect address and a ResearchGate page are "
                                "never requested; each address from elsewhere is recorded once with why, and --plan "
                                "lists it with why")
    def _():
        root, visited, calls = temporary / "study-unrequested", [], []
        closed = dict(work_doi, locations=[{"is_oa": False, "landing_page_url": "https://doi.org/10.1509/jmr.13.0350"}])
        links = (("Bing link", science), ("Bing link", gate), ("link", linking), ("link", gate_pdf),
                 ("Bing link", gate))

        def fake_page(url, **_):
            visited.append(url)
            raise S.StudyError("no page")
        patches = lambda: together(network({"doi:10.1509/jmr.13.0350": closed}, calls=calls), no_core(),
                                   mock.patch.object(module, "fetch_page", side_effect=fake_page))
        result = run(patches(), lambda: S.save_study("10.1509/jmr.13.0350", root, links=links))
        planned = run(patches(), lambda: S.save_study("10.1509/jmr.13.0350", temporary / "study-unrequested-plan",
                                                    plan=True, links=links))
        searched = result["record"]["document_search"]["tried"]
        noted = [e for e in searched if e["result"].startswith("not requested")]
        return (result["record"]["document"] == "" and not visited
                and not any(label in ("www.researchgate.net", "www.sciencedirect.com", "doi.org") for label in calls)
                and noted == [{"source": "Bing link", "url": science, "result": S.PAYWALLED_NOTE},
                              {"source": "Bing link", "url": gate, "result": S.BROWSER_NOTE},
                              {"source": "link", "url": linking, "result": S.PAYWALLED_NOTE},
                              {"source": "link", "url": gate_pdf, "result": S.BROWSER_NOTE}]
                and {e["result"] for e in planned["tried"] if e["url"] == gate} == {S.BROWSER_NOTE}
                and not any("doi.org" in e["url"] for e in planned["tried"] + searched)
                and S.unrequested("https://researchgate.net/publication/2") == S.BROWSER_NOTE
                and S.unrequested("https://sciencedirect.com/x") == S.PAYWALLED_NOTE
                and S.unrequested("https://notresearchgate.net/x") == S.unrequested("https://www.elsevier.com/x") == ""
                and S.unrequested("http://www.researchgate.net./publication/1") == S.BROWSER_NOTE
                and S.unrequested("https://www.sciencedirect.com./x") == S.PAYWALLED_NOTE
                and S.unrequested("https://notresearchgate.net./x") == ""
                and S.unrequested("https://doi.org/10.1016/j.example.2020.1") == S.unrequested("") == "")

    @check("links_browser_list", "a --links run ends by listing each ResearchGate page of a work left without a copy")
    def _():
        import io
        folder = temporary / "links-browser"
        folder.mkdir(parents=True, exist_ok=True)
        links_file = folder / "links.json"
        links_file.write_text(json.dumps({"10.1509/jmr.13.0350": [{"url": gate, "found_by": "Bing"}, science]}),
                              encoding="utf-8")
        errors = io.StringIO()
        with mock.patch.object(sys, "stderr", errors):
            code = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(), web_network({})),
                       lambda: S.main(["--links", str(links_file), "--out-dir", str(temporary / "study-links-browser")]))
        text = errors.getvalue()
        return (code == 0 and "1 page to download from in a browser" in text
                and "  10.1509/jmr.13.0350: " + gate + "\n" in text and science not in text.split("browser")[-1])

    @check("downloaded_from", "--downloaded-from adds the address an added file was downloaded from to its source; it "
                              "needs --add-file and an http(s) address, and --links refuses it")
    def _():
        import io
        root, local = temporary / "study-downloaded", temporary / "downloaded-files"
        local.mkdir()
        (local / "paper.pdf").write_bytes(fixture_pdf)
        links_file = local / "links.json"
        links_file.write_text(json.dumps({"10.1509/jmr.13.0350": [gate]}), encoding="utf-8")
        patches = lambda: together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(), web_network({}))
        added = (str(local / "paper.pdf"),)
        result = run(patches(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=added, downloaded_from=gate))
        bare = raises(lambda: run(patches(), lambda: S.save_study("10.1509/jmr.13.0350", root, downloaded_from=gate)),
                      "give --add-file")
        wrong = raises(lambda: run(patches(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=added,
                                                                 downloaded_from="www.researchgate.net/x")), "http")
        with mock.patch.object(sys, "stderr", io.StringIO()) as errors:
            refused = S.main(["--links", str(links_file), "--out-dir", str(root), "--downloaded-from", gate])
        # The same bytes imported again from another address record it too, once, keeping the first.
        other = "https://example.org/copies/paper.pdf"
        same_name = (("10.1509_jmr.13.0350.pdf", str(local / "paper.pdf")),)   # the name the study already holds
        for address in (other, other, gate):
            again = run(patches(), lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=same_name,
                                                      downloaded_from=address))
        return ([f["source"] for f in result["record"]["files"] if f["name"] == "10.1509_jmr.13.0350.pdf"]
                == ["downloaded from {0}, copied from {1}".format(gate, (local / "paper.pdf").as_posix())]
                and [f["source"] for f in again["record"]["files"] if f["name"] == "10.1509_jmr.13.0350.pdf"]
                == ["downloaded from {0}, downloaded from {1}, copied from {2}".format(
                    other, gate, (local / "paper.pdf").as_posix())]
                and bare and wrong and refused == 2 and "remove --downloaded-from" in errors.getvalue())

    @check("study_held", "a study whose folder already holds its paper keeps it under the study's own name and "
                         "fetches nothing more")
    def _():
        root, local = temporary / "study-held", temporary / "held-files"
        local.mkdir()
        (local / "paper.pdf").write_bytes(fixture_pdf)
        first = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(), web_network({})),
                    lambda: S.save_study("10.1509/jmr.13.0350", root, add_files=(("smith.paper.pdf", str(local / "paper.pdf")),)))
        again = run(together(network({"doi:10.1509/jmr.13.0350": located}),
                             mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached")),
                             mock.patch.object(module, "fetch_page", side_effect=AssertionError("page fetched"))),
                    lambda: S.save_study("10.1509/jmr.13.0350", root))
        return (first["record"]["document"] == "10.1509_jmr.13.0350.pdf"
                and again["record"]["document"] == "10.1509_jmr.13.0350.pdf"
                and not (first["directory"] / "smith.paper.pdf").exists()
                and [f["source"] for f in first["record"]["files"] if f["name"] == "10.1509_jmr.13.0350.pdf"]
                == ["copied from " + (local / "paper.pdf").as_posix()]
                and "document_search" not in again["record"])

    @check("folder_name_rules", "a folder name is the main title's words without filler or the site's own segments, "
                                "a notice prefix kept; past 5 words, wordless or taken, --name is required and kept")
    def _():
        names = (S.title_name("REFLEX with Jev: Selective Control") == "reflex-jev"
                 and S.title_name("Giant panda | Zoo", S.site_words("Zoo", "https://zoo.example.test/x")) == "giant-panda"
                 and S.title_name("GitHub - libkrun/libkrun: A dynamic library", S.site_words("", "https://github.com/x"))
                 == "libkrun"
                 and S.title_name("Correction: Art Gets Liked: Evidence") == "correction-art-gets-liked"
                 and S.title_name("The Effect of Data on the Mind") == "effect-data-mind"
                 and S.title_name("Harness-of-Harness: Multi-Day Development") == "harness-harness")
        refusals = (raises(lambda: S.work_folder_name("Six Long Words Make One Name Fail", None, set()), "more than 5")
                    and raises(lambda: S.work_folder_name("ポジティブ", None, set()), "no folder name")
                    and raises(lambda: S.work_folder_name("Valuable Virality", None, {"valuable-virality"}),
                               "already named")
                    and raises(lambda: S.work_folder_name("", None, set(), "Bad_Name"), "--name must")
                    and raises(lambda: S.work_folder_name("", None, {"a-b"}, "a-b"), "already named")
                    and S.work_folder_name("", None, set(), "viral-content-value") == ("viral-content-value", "given"))
        root = temporary / "names"
        long_title = dict(work_doi, display_name="Valuable Virality of Shared Online Brand Content")
        net = lambda: network({"doi:10.1509/jmr.13.0350": long_title})
        refused = raises(lambda: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, want_document=False)),
                         "--name with at most 5 words")
        named = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, want_document=False,
                                              name="valuable-virality"))
        again = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, want_document=False))
        clash = dict(work_doi, id="https://openalex.org/W999", doi="https://doi.org/10.1000/other")
        taken = raises(lambda: run(network({"doi:10.1000/other": clash}),
                                   lambda: S.save_study("10.1000/other", root, want_document=False)), "already named")
        renamed = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root, want_document=False,
                                                name="virality-value"))
        return (names and refusals and refused and named["directory"].name == "valuable-virality"
                and named["record"]["name_basis"] == "given" and again["directory"] == named["directory"]
                and taken and renamed["moved_from"] == named["directory"]
                and renamed["directory"] == named["directory"].parent / "virality-value"
                and renamed["record"]["folder_name"] == "virality-value" and not named["directory"].exists())

    @check("references_crossref", "REFERENCES.json holds the publisher's Crossref list with OpenAlex's titles for the "
                                  "cited DOIs, is listed in the record, and a later save keeps it without a request")
    def _():
        root = temporary / "references"
        crossref = {"message": {"reference": [
            {"key": "r1", "DOI": "10.1000/Cited.1", "unstructured": "Smith J. Cited one. 2001."},
            {"key": "r2", "author": "Jones", "year": "1999", "volume-title": "A Book Without a DOI"}]}}
        cited = {"results": [{"id": "https://openalex.org/W11", "doi": "https://doi.org/10.1000/cited.1",
                              "display_name": "Cited One", "publication_year": 2001}]}
        served = {S.CROSSREF_WORK.format(doi="10.1509/jmr.13.0350"): json.dumps(crossref).encode("utf-8"),
                  S.OPENALEX_LIST.format(filter=urllib.parse.quote("doi:10.1000/cited.1", safe=":|/")):
                      json.dumps(cited).encode("utf-8")}
        calls = []
        first = run(network({"doi:10.1509/jmr.13.0350": work_doi}, served=served, calls=calls),
                    lambda: S.save_study("10.1509/jmr.13.0350", root, want_document=False))
        saved = json.loads((first["directory"] / S.REFERENCES_FILE).read_text(encoding="utf-8"))
        first_calls = list(calls)
        calls.clear()
        again = run(network({"doi:10.1509/jmr.13.0350": work_doi}, served=served, calls=calls),
                    lambda: S.save_study("10.1509/jmr.13.0350", root, want_document=False))
        names = sorted(p.name for p in first["directory"].iterdir())
        return (saved["source"] == S.CROSSREF_WORK.format(doi="10.1509/jmr.13.0350") and saved["count"] == 2
                and saved["references"][0] == {"doi": "10.1000/cited.1", "text": "Smith J. Cited one. 2001.",
                                               "title": "Cited One", "year": 2001, "openalex": "W11"}
                and saved["references"][1] == {"text": "Jones, 1999, A Book Without a DOI",
                                               "title": "A Book Without a DOI", "year": "1999"}
                and first_calls.count("Crossref") == 1 and "Crossref" not in calls
                and names == ["10.1509_jmr.13.0350.study.json", S.REFERENCES_FILE, "SUMMARY_10.1509_jmr.13.0350.md"]
                and [f["name"] for f in again["record"]["files"]] == [S.REFERENCES_FILE]
                and "references_search" not in again["record"])

    @check("references_fallbacks", "without a Crossref list, OpenAlex's cited works fill REFERENCES.json, and "
                                   "without those, the list under the study page's references heading does")
    def _():
        root = temporary / "references-openalex"
        cites = dict(work_doi, referenced_works=["https://openalex.org/W21", "https://openalex.org/W22"])
        listed = {"results": [{"id": "https://openalex.org/W21", "doi": "https://doi.org/10.1000/a",
                               "display_name": "Work A", "publication_year": 2010}]}
        served = {S.OPENALEX_LIST.format(filter=urllib.parse.quote("openalex:W21|W22", safe=":|/")):
                  json.dumps(listed).encode("utf-8")}
        result = run(network({"doi:10.1509/jmr.13.0350": cites}, served=served),
                     lambda: S.save_study("10.1509/jmr.13.0350", root, want_document=False))
        saved = json.loads((result["directory"] / S.REFERENCES_FILE).read_text(encoding="utf-8"))
        page_html = (b"<html><body><h2>Methods</h2><p>We read a long methods paragraph here.</p><h2>References</h2>"
                     b"<ol><li>Smith, J. (2020). An earlier study. https://doi.org/10.1000/ABC.</li>"
                     b"<li>Jones, K. (2019). Another earlier study.</li></ol><h2>Appendix</h2><p>Extra.</p>"
                     b"</body></html>")
        from_page = S.document_references(page_html)
        return (saved["source"].endswith(" referenced_works") and saved["references"] == [
                    {"openalex": "W21", "doi": "10.1000/a", "title": "Work A", "year": 2010}, {"openalex": "W22"}]
                and from_page == [{"doi": "10.1000/abc", "text": "Smith, J. (2020). An earlier study. "
                                                                 "https://doi.org/10.1000/ABC."},
                                  {"text": "Jones, K. (2019). Another earlier study."}])

    @check("core_key_hidden", "CORE_API_KEY is sent as a bearer token in a header, never in the address or an error")
    def _():
        seen = []

        def fake(url, label, accept=None, limit=None, extra=None, timeout=60):
            seen.append((url, extra, timeout))
            raise S.StudyError("CORE request failed (HTTP 500).")
        with mock.patch.dict(os.environ, {"CORE_API_KEY": "core-secret"}), \
                mock.patch.object(module, "_request", side_effect=fake):
            try:
                S.core_get(S.CORE_SEARCH.format(query="doi"))
                message = ""
            except S.StudyError as err:
                message = str(err)
        return (seen and seen[0][1] == {"Authorization": "Bearer core-secret"} and "core-secret" not in seen[0][0]
                and "core-secret" not in message and seen[0][2] == S.CORE_TIMEOUT)

    @check("keys_record_used", "with --keys a platform's record supplies its key, read once; a platform without a "
                               "record falls back to its environment variable; an unreadable record stops the fetch")
    def _():
        reads, sent = [], []

        def fake_read(folder, name):
            reads.append((Path(folder).name, name))
            return "record-core-key" if name == "core" else None

        def fake(url, label, accept=None, limit=None, extra=None, timeout=60):
            sent.append((url, extra))
            return b"{}", url, None
        try:
            with mock.patch.dict(os.environ, {"CORE_API_KEY": "env-core-key", "OPENALEX_API_KEY": "env-alex-key"}), \
                    mock.patch.object(S.api_keys, "read_key", side_effect=fake_read), \
                    mock.patch.object(module, "_request", side_effect=fake), \
                    mock.patch.object(module, "time", **{"monotonic.return_value": 100.0}):
                S.use_keys(temporary / "keys")
                S.core_get(S.CORE_SEARCH.format(query="a"))
                S.core_get(S.CORE_SEARCH.format(query="b"))
                S.openalex_get("doi:10.1509/jmr.13.0350")
            with mock.patch.object(S.api_keys, "read_key", side_effect=S.api_keys.KeysError("core.dpapi.json could "
                                                                                       "not decrypt")):
                S.use_keys(temporary / "keys")
                refused = raises(lambda: S.core_get(S.CORE_SEARCH.format(query="c")), "core key record could not be read")
        finally:
            S.use_keys(None)
        return (sent[0][1] == sent[1][1] == {"Authorization": "Bearer record-core-key"}
                and sent[2][0].endswith("api_key=env-alex-key") and reads == [("keys", "core"), ("keys", "openalex")]
                and refused and S._keys["folder"] is None)

    @check("keys_project_folder", "the keys folder is the project's secrets folder whatever the current folder is; "
                                  "outside any project no --keys reads only environment variables and a relative "
                                  "--keys stops")
    def _():
        project = temporary / "keys-project"
        (project / "support_scripts").mkdir(parents=True)
        (project / "ROUTER-FIXTURE.md").write_bytes(("# fixture router\n").encode("utf-8"))
        outside = temporary / "keys-outside" / "skill"
        outside.mkdir(parents=True)
        inside = {"ROUTER_NAMES": ("ROUTER-FIXTURE.md",), "__file__": str(project / "support_scripts" / "api_keys.py")}
        with mock.patch.dict(S.api_keys.__dict__, inside), mock.patch.object(Path, "cwd", return_value=outside):
            found = [S.project_keys(None), S.project_keys(Path("secrets")), S.project_keys(temporary / "given")]
        alone = dict(inside, __file__=str(outside / "api_keys.py"))
        with mock.patch.dict(S.api_keys.__dict__, alone), mock.patch.object(Path, "cwd", return_value=outside):
            missing = S.project_keys(None)
            refused = raises(lambda: S.project_keys(Path("secrets")), "inside a project")
        return (found == [project / "secrets", project / "secrets", temporary / "given"] and missing is None
                and refused)

    @check("key_not_redirected", "a key header is sent to the address asked for and dropped by any redirect")
    def _():
        captured = []

        def fake_open(request, timeout=0):
            captured.append(request)
            raise urllib.error.HTTPError(request.full_url, 500, "x", {}, None)
        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_open):
            try:
                S._request("https://api.core.ac.uk/v3/outputs/1/download", "CORE", extra={"Authorization": "Bearer k"})
            except S.StudyError:
                pass
        request = captured[0]
        moved = urllib.request.HTTPRedirectHandler().redirect_request(
            request, None, 302, "Found", {}, "https://files.example/1.pdf")
        return (request.get_header("Authorization") == "Bearer k" and "Authorization" not in request.headers
                and moved is not None and not moved.has_header("Authorization"))

    @check("core_api_download", "with a CORE key, CORE's own API download follows the downloadUrl of a matching "
                                "record that has one and is fetched through the paced CORE client; without a key, or "
                                "for a record without a downloadUrl, it is not offered")
    def _():
        search = {"results": [{"id": 42, "doi": "10.1509/jmr.13.0350", "downloadUrl": "https://core.example/42.pdf"},
                              {"id": 44, "doi": "10.1509/jmr.13.0350", "downloadUrl": ""},
                              {"id": 43, "doi": "10.9999/other"}]}
        accepts = []

        def fake_core(url, sleep=None, clock=None, accept=S.JSON_ACCEPT):
            accepts.append((url, accept))
            return json.dumps(search).encode("utf-8") if "search" in url else fixture_pdf
        with mock.patch.object(module, "core_get", side_effect=fake_core):
            with mock.patch.dict(os.environ, {"CORE_API_KEY": "k"}):
                keyed = S.core_sources("10.1509/jmr.13.0350")
                fetched = S.fetch_document("CORE API", S.CORE_DOWNLOAD.format(output=42), "pdf")
            with mock.patch.dict(os.environ, {"CORE_API_KEY": ""}):
                keyless = S.core_sources("10.1509/jmr.13.0350")
        return (keyed[1] == [("CORE", "https://core.example/42.pdf"),
                             ("CORE API", "https://api.core.ac.uk/v3/outputs/42/download")]
                and keyless[1] == [("CORE", "https://core.example/42.pdf")]
                and fetched == (("pdf", fixture_pdf), "") and accepts[-2] == (S.CORE_DOWNLOAD.format(output=42),
                                                                              S.PDF_ACCEPT))

    @check("check_keys", "--check-keys sends one request per platform with a key, reports PASS, FAIL with the reason "
                         "or no key, exits 1 on a failure, and never prints a key")
    def _():
        import contextlib
        import io
        env = {"OPENALEX_API_KEY": "alex-secret", "CORE_API_KEY": "core-secret", "S2_API_KEY": ""}
        sent = []

        def fake_request(url, label, accept=None, limit=None, extra=None, timeout=60, data=None):
            sent.append((label, url, extra))
            if label == "CORE":
                raise S.StudyError("CORE request failed (HTTP 401).")
            return b'{"id": "W1"}', url, None
        out = io.StringIO()
        # Outside any project: the run reads only the environment, never the key records of the project it runs in.
        with mock.patch.dict(os.environ, env), mock.patch.object(module, "_request", side_effect=fake_request), \
                mock.patch.object(module, "project_keys", return_value=None), \
                mock.patch.object(module, "time") as fake_time, contextlib.redirect_stdout(out):
            fake_time.monotonic.return_value = 100.0
            S.use_keys(None)
            code = S.main(["--check-keys"])
        S.use_keys(None)
        text = out.getvalue()
        return (code == 1 and "OpenAlex: PASS" in text and "CORE: FAIL: CORE request failed (HTTP 401)." in text
                and "Semantic Scholar: no key" in text and "secret" not in text and len(sent) == 2
                and sent[1][2] == {"Authorization": "Bearer core-secret"})

    @check("core_bare_links", "a CORE link recorded without its scheme is tried over https, and a link that is not a "
                              "web address is dropped")
    def _():
        search = {"results": [{"id": 53, "doi": "10.1509/jmr.13.0350", "title": "Valuable virality",
                               "downloadUrl": "//repo.example/v.pdf",
                               "sourceFulltextUrls": ["www.repo.example/bitstream/v.html", "ftp://repo.example/v",
                                                      "not a link"]}]}
        with mock.patch.object(module, "core_get", return_value=json.dumps(search).encode("utf-8")), \
                mock.patch.dict(os.environ, {"CORE_API_KEY": ""}):
            html_links, pdf_links = S.core_sources("10.1509/jmr.13.0350")
        return (html_links == [("CORE", "https://www.repo.example/bitstream/v.html")]
                and pdf_links == [("CORE", "https://repo.example/v.pdf")])

    @check("rate_limit_until", "an HTTP 429 names the time the platform gives to retry, and says so without one")
    def _():
        def limited(headers):
            S._stopped.clear()

            def fake_open(request, timeout=0):
                raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", headers, None)
            with mock.patch.object(urllib.request, "urlopen", side_effect=fake_open):
                try:
                    S._request("https://api.core.ac.uk/v3/search/outputs/", "CORE")
                except S.StudyError as err:
                    return str(err)
            return ""
        return ("until 2026-11-27T18:04:37+0000;" in limited({"x-ratelimit-retry-after": "2026-11-27T18:04:37+0000"})
                and "until 120;" in limited({"Retry-After": "120"})
                and limited({}) == "CORE is limiting this IP address (HTTP 429); wait before the next request.")

    @check("summary_body_kept", "a rerun rewrites the summary's front matter and keeps the agent's body")
    def _():
        root = temporary / "summary"
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        first = run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root))
        path = first["directory"] / "SUMMARY_10.1509_jmr.13.0350.md"
        path.write_bytes((path.read_text(encoding="utf-8") + "The study finds X.\n").encode("utf-8"))
        run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root))
        text = path.read_text(encoding="utf-8")
        return (text.startswith("---\nsource: \"OpenAlex\"\nid: \"10.1509_jmr.13.0350\"")
                and text.endswith("---\nThe study finds X.\n") and 'field: "business/marketing"' in text)

    @check("without_body_listed", "--without-body lists each work whose summary has no body, or no summary, by path and "
                                  "title, sends no request and refuses a work or a missing store")
    def _():
        import contextlib
        import io
        root = temporary / "without-body"
        pages = site_pages("", "/color", "/icons", "/start")
        saved = {path: save_page(root, pages, path) for path in ("/color", "/icons", "/start")}
        read = saved["/icons"]["directory"] / "SUMMARY_{0}.md".format(saved["/icons"]["id"])
        read.write_bytes((read.read_text(encoding="utf-8") + "What it says.\n").encode("utf-8"))
        (saved["/start"]["directory"] / "SUMMARY_{0}.md".format(saved["/start"]["id"])).unlink()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), mock.patch.object(
                module, "_request", side_effect=AssertionError("network reached")):
            code = S.main(["--without-body", "--out-dir", str(root)])
            refused = [S.main(["--without-body"]), S.main(["--without-body", "--out-dir", str(root / "none")]),
                       S.main(["--without-body", "10.1509/jmr.13.0350", "--out-dir", str(root)])]
        folder = "documentation/computer_science/design/"
        return (code == 0 and refused == [2, 2, 2] and out.getvalue().splitlines() == [
            "{0}{1}/SUMMARY_{2}.md\t{3}".format(folder, p.strip("/"), saved[p]["id"], p.strip("/").title())
            for p in ("/color", "/start")])

    @check("plan_writes_nothing","--plan reports the folder and files without writing")
    def _():
        root = temporary / "plan"
        result = run(network({"doi:10.1509/jmr.13.0350": work_doi}),
                     lambda: S.save_study("10.1509/jmr.13.0350", root, plan=True))
        return not root.exists() and "SUMMARY_10.1509_jmr.13.0350.md" in result["files"]

    def fresh_arxiv(last: float = 0.0):
        S._last_arxiv[0] = last
        S._stopped.clear()
        S._arxiv_cache.clear()

    @check("arxiv_interval", "the script waits ARXIV_INTERVAL (six) seconds between its own arXiv requests")
    def _():
        fresh_arxiv(100.0)
        sleeps = []
        with mock.patch.object(module, "browser_get", return_value=b"x"):
            S.arxiv_get("https://export.arxiv.org/x", sleep=sleeps.append, clock=lambda: 101.0)
        fresh_arxiv()
        return sleeps == [S.ARXIV_INTERVAL - 1.0]

    @check("arxiv_refusal_stops", "after arXiv refuses with HTTP 429, 403 or 503 no further arXiv request is sent in "
                                  "the run, whatever Retry-After it gives")
    def _():
        def attempt(answers: list, calls: int = 2) -> tuple:
            fresh_arxiv()
            sent, sleeps, outcomes = [], [], []

            def fake(url: str, label: str, accept: Optional[str] = None, **_):
                sent.append(url)
                answer = answers.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                return answer
            with mock.patch.object(module, "browser_get", side_effect=fake):
                for _ in range(calls):
                    try:
                        outcomes.append(S.arxiv_get("https://export.arxiv.org/api/query?id_list=x",
                                                  sleep=sleeps.append, clock=lambda: 200.0))
                    except S.StudyError as err:
                        outcomes.append(str(err))
            return sent, sleeps, outcomes

        def limited(after: Optional[float] = None) -> S.Refused:
            return S.Refused("arXiv is limiting this IP address (HTTP 429); wait before the next request.", 429, after)

        def answered(code: int, headers: dict):
            S._stopped.clear()

            def fake_open(request, timeout=0):
                raise urllib.error.HTTPError(request.full_url, code, "Refused", headers, None)
            with mock.patch.object(urllib.request, "urlopen", side_effect=fake_open):
                try:
                    S._request("https://export.arxiv.org/api/query?id_list=x", "arXiv")
                except S.Refused as err:
                    return err.code, err.retry_after
                except S.StudyError:
                    return "plain"
            return None
        sent, _, outcomes = attempt([limited(), b"never sent"])
        stopped = (len(sent) == 1 and "limiting this IP address" in outcomes[0]
                   and "refused an earlier request in this run (HTTP 429)" in outcomes[1])
        sent, sleeps, outcomes = attempt([limited(5.0), b"never sent"])
        not_retried = len(sent) == 1 and 5.0 not in sleeps and "refused an earlier request" in outcomes[1]
        sent, _, outcomes = attempt([S.Refused("arXiv request failed (HTTP 403).", 403), b"never sent"])
        denied = len(sent) == 1 and "(HTTP 403)" in outcomes[1]
        fresh_arxiv()
        typed = (answered(503, {"Retry-After": "30"}) == (503, 30.0) and answered(429, {}) == (429, None)
                 and answered(500, {}) == "plain")
        return stopped and not_retried and denied and typed

    @check("arxiv_copies_left_to_browser", "an arXiv full text is never requested whichever source lists it, on "
                                           "arxiv.org, a subdomain or an arXiv DOI on doi.org; another site or DOI is")
    def _():
        texts = ["https://arxiv.org/abs/2609.26532", "https://arxiv.org/pdf/2609.26532v2", "https://www.arxiv.org/html/x",
                 "https://doi.org/10.48550/arXiv.2609.26532", "https://export.arxiv.org/pdf/2609.26532"]
        others = ["https://doi.org/10.1509/jmr.13.0350", "https://notarxiv.org/abs/1"]
        with mock.patch.object(module, "http_get", side_effect=AssertionError("requested")), \
                mock.patch.object(module, "fetch_page", side_effect=AssertionError("requested")):
            found, tried = S.find_document({}, {}, {}, tuple(("link", url) for url in texts))
        return (found is None and [t["url"] for t in tried] == texts and {t["result"] for t in tried} == {S.ARXIV_NOTE}
                and all(S.is_arxiv_address(url) for url in texts) and not any(S.is_arxiv_address(url) for url in others)
                and not any(S.unrequested(url) for url in others))

    @check("arxiv_batch_prefetch", "a links file's arXiv records come in one API request through id_list, and each "
                                   "work reads its record from it without another request")
    def _():
        two = atom.replace(b"</feed>", b"<entry><id>http://arxiv.org/abs/2610.00001v1</id><title>Second</title>"
                                       b"<published>2026-10-01T00:00:00Z</published><author><name>B. Author</name>"
                                       b"</author></entry></feed>")
        sent = []

        def fake(url: str, label: str, accept: Optional[str] = None, **_):
            sent.append(url)
            return two if "export.arxiv.org" in url else None
        report, title = run(mock.patch.object(module, "http_get", side_effect=fake),
                            lambda: (S.prefetch_arxiv(["2610.00001", "2609.26532", "2609.26532"]),
                                     S.gather({"type": "arxiv", "value": "2610.00001"})["arxiv"]["title"]))
        api = [u for u in sent if "export.arxiv.org" in u]
        return (report == {"arxiv_ids": 2, "arxiv_requests": 1, "arxiv_failed": 0} and title == "Second"
                and api == ["https://export.arxiv.org/api/query?id_list=2609.26532,2610.00001&max_results=2"])

    @check("links_stop_after_refusal", "once arXiv refuses, --links sends no further arXiv request and every work "
                                       "still to come names the refusal")
    def _():
        folder = temporary / "links-refused"
        folder.mkdir(parents=True, exist_ok=True)
        links = folder / "links.json"
        links.write_text(json.dumps({"2609.26532": [], "2610.00001": [], "2610.00002": []}), encoding="utf-8")
        sent = []

        def fake(url: str, label: str, accept: Optional[str] = None, **_):
            sent.append(url)
            if "arxiv.org" in url:
                raise S.Refused("arXiv is limiting this IP address (HTTP 429); wait before the next request.", 429)
            return None
        results = run(mock.patch.object(module, "http_get", side_effect=fake),
                      lambda: S.save_linked(links, temporary / "store-refused"))
        fresh_arxiv()
        return ([u for u in sent if "arxiv.org" in u]
                == ["https://export.arxiv.org/api/query?id_list=2609.26532,2610.00001,2610.00002&max_results=3"]
                and len(results) == 3 and all("refused an earlier request" in why for _, _, why in results))

    @check("requests_small", "no request asks for more than BATCH_MAX (50) items: arXiv IDs and OpenAlex references "
                             "go in requests of at most BATCH_MAX, and every page of results holds at most BATCH_MAX")
    def _():
        sent = []

        def fake(url: str, label: str, accept: Optional[str] = None, **_):
            sent.append(url)
            return None
        ids = ["2610.{0:05d}".format(n) for n in range(1, 2 * S.BATCH_MAX + 6)]
        values = ["W{0}".format(n) for n in range(1, 2 * S.BATCH_MAX + 4)]
        run(mock.patch.object(module, "http_get", side_effect=fake),
            lambda: (S.prefetch_arxiv(ids), S.openalex_works("openalex", values)))
        fresh_arxiv()
        api = [urllib.parse.parse_qs(urllib.parse.urlsplit(u).query) for u in sent if "export.arxiv.org" in u]
        lists = [urllib.parse.parse_qs(urllib.parse.urlsplit(u).query) for u in sent if "api.openalex.org" in u]
        page = str(S.BATCH_MAX)
        return (S.BATCH_MAX == 50 and [len(q["id_list"][0].split(",")) for q in api] == [S.BATCH_MAX, S.BATCH_MAX, 5]
                and max(S.ARXIV_BATCH, S.OPENALEX_BATCH, S.S2_BATCH_SIZE, S.CORE_BATCH, S.CORE_PAGE, S.OPENAIRE_PAGE) <= S.BATCH_MAX
                and S.OPENAIRE_BATCH <= 10
                and all(int(q["max_results"][0]) <= S.BATCH_MAX for q in api)
                and [len(q["filter"][0].split(":", 1)[1].split("|")) for q in lists] == [S.BATCH_MAX, S.BATCH_MAX, 3]
                and all(q["per-page"] == [page] for q in lists)
                and "limit=" + page in S.CORE_BATCH_SEARCH and "pageSize=" + page in S.OPENAIRE_PRODUCTS)

    @check("plan_fetches_no_copy", "--plan reads the records but fetches no copy of the study, and lists the "
                                   "addresses a run tries first")
    def _():
        root = temporary / "plan-arxiv"
        sent = []

        def fake(url: str, label: str, accept: Optional[str] = None, **_):
            sent.append(url)
            if "export.arxiv.org" in url:
                return atom
            if urllib.parse.unquote(url).endswith("doi:10.48550/arxiv.2609.26532"):
                return json.dumps(work_arxiv).encode("utf-8")
            return None
        result = run(mock.patch.object(module, "http_get", side_effect=fake),
                     lambda: S.save_study("2609.26532", root, plan=True))
        return (not root.exists() and not any("arxiv.org/html" in u or "arxiv.org/pdf" in u for u in sent)
                and result["record"]["document"] == ""
                and [(t["url"], t["result"]) for t in result["tried"]][:1]
                == [("https://arxiv.org/pdf/2609.26532v2", S.ARXIV_NOTE)])

    @check("api_key_hidden", "OPENALEX_API_KEY is sent but never appears in an error")
    def _():
        seen = []

        def fake_open(request, timeout=0):
            seen.append(request.full_url)
            raise urllib.error.HTTPError(request.full_url, 500, "x", {}, None)

        with mock.patch.dict(os.environ, {"OPENALEX_API_KEY": "secret-key"}), \
                mock.patch.object(urllib.request, "urlopen", side_effect=fake_open):
            try:
                S.openalex_get("doi:10.1509/jmr.13.0350")
                return False
            except S.StudyError as err:
                return "secret-key" in seen[0] and "secret-key" not in str(err)

    @check("links_refused", "a junction or symlink as the tree, field or field subfolder is refused")
    def _():
        root, tree_root, sub_root = temporary / "links", temporary / "links-tree", temporary / "links-sub"
        (root / "studies").mkdir(parents=True)
        (sub_root / "studies" / "computer_science").mkdir(parents=True)
        tree_root.mkdir()
        target = temporary / "outside"
        target.mkdir()

        def link(source: Path, at: Path):
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(source), str(at))
            else:
                os.symlink(str(source), str(at), target_is_directory=True)
        try:
            link(target, root / "studies" / "business")
            link(target, tree_root / "opinions")
            link(target, sub_root / "studies" / "computer_science" / "artificial_intelligence")
        except (AttributeError, ImportError, NotImplementedError, OSError):
            return None
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        return (raises(lambda: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", root)), "symlink or junction")
                and raises(lambda: run(net(), lambda: S.save_study("10.1509/jmr.13.0350", tree_root)),
                           "symlink or junction")
                and raises(lambda: run(network({"doi:10.48550/arxiv.2609.26532": work_arxiv}),
                                       lambda: S.save_study("2609.26532", sub_root, want_document=False)),
                           "symlink or junction"))

    @check("out_dir_required", "a fetch without --out-dir is refused before any request")
    def _():
        with mock.patch.object(module, "http_get", side_effect=AssertionError("network reached")):
            return S.main(["10.1509/jmr.13.0350"]) == 2

    @check("out_dir_store_root", "--out-dir naming a kind's tree is refused before any request")
    def _():
        with mock.patch.object(module, "http_get", side_effect=AssertionError("network reached")):
            return (S.main(["10.1509/jmr.13.0350", "--out-dir", str(temporary / "research" / "studies")]) == 2
                    and S.main(["10.1509/jmr.13.0350", "--out-dir", str(temporary / "research" / "Opinions")]) == 2
                    and S.main(["10.1509/jmr.13.0350", "--out-dir", str(temporary / "research" / "documentation")]) == 2
                    and raises(lambda: S.save_study("10.1509/jmr.13.0350", temporary / "studies"), "research store"))

    results = []
    no_browser = mock.patch.object(module, "_browser_page", side_effect=AssertionError("the self-test started a browser"))
    no_pause = mock.patch.object(module, "pause_before_work", return_value=0.0)  # no check waits between its saves
    no_mark = mock.patch.object(module, "mark_work_done")
    try:
        no_browser.start()
        no_pause.start()
        no_mark.start()
        for code, detail, func in checks:
            try:
                outcome = func()
            except Exception as exc:  # an exception fails only its own check
                outcome, detail = False, "{0} ({1}: {2})".format(detail, type(exc).__name__, exc)
            S.use_keys(None)  # no check leaves a keys folder behind for the next
            results.append(("skipped" if outcome is None else "passed" if outcome else "failed", code, detail))
    finally:
        no_browser.stop()
        no_pause.stop()
        no_mark.stop()
        if os.path.commonpath((os.path.realpath(work), os.path.realpath(temporary))) == os.path.realpath(work):
            shutil.rmtree(temporary, ignore_errors=True)
    for status, code, detail in results:
        print("{0:8} {1}: {2}".format(status.upper(), code, detail))
    counts = {name: sum(1 for r in results if r[0] == name) for name in ("passed", "failed", "skipped")}
    print("passed {passed}, failed {failed}, skipped {skipped}".format(**counts))
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
