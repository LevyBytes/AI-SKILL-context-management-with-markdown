#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/studies/study_identity.py: copies that a browser brings, as they really come.

The rules of the comparison itself are in study_queue.py's own --self-test, under identity_rules.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("self_improvement/research/studies/study_identity.py")
check = support.Checks()

FILLER = ["Developers read each change and say what they would do differently and why."] * 6
AUTHORS = ["Ada Stone", "Ben Ruiz"]
RECORD = {"title": "Reviews That Teach", "authors": AUTHORS, "published": "2020-05-01", "ids": {"doi": "10.5555/reviews"}}
GOOD = S.sample_pdf("Reviews That Teach", "Ada Stone and Ben Ruiz", "2020", *FILLER)


@check("letters_by_code", "a PDF whose font names each letter by its code, as /C65, is read and compared like any other")
def _(folder):
    copy = support.book(GOOD, codes=True)
    import io

    import pypdf
    raw = pypdf.PdfReader(io.BytesIO(copy)).pages[0].extract_text()
    other = S.sample_pdf("Defects Nobody Reports", "Cleo Vance", "2008", *FILLER)
    return ("/C82" in raw and S.check_copy(RECORD, copy)["verdict"] == "match"
            and S.check_copy(RECORD, support.book(other, codes=True))["verdict"] == "mismatch")


@check("one_code_is_text", "a single /C65 in a text that is readable otherwise stays as it is")
def _(folder):
    class Page:
        def extract_text(self):
            return "Drive /C65 holds the files."
    return S.page_text(Page()) == "Drive /C65 holds the files."


@check("unreadable_is_a_doubt", "text that no letters can be read from is a doubt for the owner, never another work")
def _(folder):
    signs = S.sample_pdf(*["\x01\x02\x03\x04\x05\x06\x07" * 10] * 8)
    verdict = S.check_copy(RECORD, signs)
    return (verdict["verdict"] == "unsure" and len(verdict["why"]) == 1 and "/G" not in S.unreadable("Plain words. " * 40)
            and "do not say which letters" in S.unreadable("/G12/G45/G7 " * 80) and S.unreadable("Plain words. " * 40) == ""
            and "as in a scan" in S.check_copy(RECORD, S.sample_pdf("7"))["why"][0])


@check("bytes_before_the_start", "a PDF starts at its own %PDF-, also after an old Mac file header, and not where a web page names one")
def _(folder):
    header = b"\x00\x0ereviews.pdf" + b"\x00" * 115
    page = b"<html><head><title>What a file starts with</title></head><body>%PDF-1.4 is how it starts.</body></html>"
    return (S.is_pdf(header + GOOD) and S.from_pdf_start(header + GOOD) == GOOD and S.check_copy(RECORD, header + GOOD)["verdict"] == "match"
            and not S.is_pdf(page) and S.from_pdf_start(page) == page and not S.is_pdf(b"\x00" * 1024 + GOOD) and S.from_pdf_start(GOOD) == GOOD)


@check("other_year_same_id", "a year that differs is no doubt when title, authors and DOI agree, and stays one without the DOI")
def _(folder):
    lines = ("Reviews That Teach", "Ada Stone and Ben Ruiz", "\xa9 2016 The Authors")
    same = S.check_copy(RECORD, S.sample_pdf(*lines, "https://doi.org/10.5555/reviews", *FILLER))
    without = S.check_copy(RECORD, S.sample_pdf(*lines, *FILLER))
    return (same["verdict"] == "match" and same["year"] == "2016, not 2020" and without["verdict"] == "unsure"
            and "2016, not 2020" in without["why"][0])


@check("neighbour_on_the_page", "another article's DOI on the first page is no doubt when the PDF's own properties name the record's DOI, and "
                                "stays one when they do not")
def _(folder):
    page = S.sample_pdf("https://doi.org/10.5555/neighbour", "Reviews That Teach", "Ada Stone and Ben Ruiz", "2020", *FILLER)
    named = S.check_copy(RECORD, support.book(page, properties={"/Subject": "Journal of Reviews, doi:10.5555/reviews"}))
    unnamed = S.check_copy(RECORD, page)
    own = S.check_copy(RECORD, support.book(page, properties={"/Subject": "doi:10.5555/neighbour"}))
    return (named["verdict"], named["id"]) == ("match", "same") and unnamed["verdict"] == own["verdict"] == "unsure"


@check("repository_hosts", "only arXiv's and SSRN's own hosts make a copy a preprint, not another name that ends with theirs")
def _(folder):
    front = {"text": "Journal of Reviews, Volume 3, Issue 2, pages 1-9. Published 2020. " * 3, "arxiv": [], "dois": []}
    versions = [S.version_of(front, address) for address in (
        "https://arxiv.org/pdf/2609.1", "https://export.arxiv.org/pdf/2609.1", "http://www.SSRN.com/a", "https://papers.ssrn.com:443/a",
        "https://notarxiv.org/a", "https://my-ssrn.com/a", "https://host.test/arxiv.org", "https://arxiv.org.test/a", "")]
    return versions[:4] == ["preprint"] * 4 and "preprint" not in versions[4:]


if __name__ == "__main__":
    sys.exit(check.main())
