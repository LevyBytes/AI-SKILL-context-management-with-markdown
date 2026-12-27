"""Check that a copy, a PDF or an HTML page, is the study its record names, and tell which version of it the copy is.

The check reads the copy's front matter: a page's citation tags, title and headings with the start of its text, or a
PDF's own title with the text of its first pages. A title counts only where a work's own title stands, in a page's tags
and headings or at the top of a page, since a later paper by the same authors names the earlier one in its text, and only
where it stands whole, since a follow-up's title can hold the first one's: "Valuable Virality Revisited". The check
compares the title, the authors, the year, and the DOI or arXiv ID when the copy shows one, and gives one of three
verdicts:
  match     the title and the authors agree, and nothing the copy states about itself disagrees
  mismatch  the copy names another work: neither its title nor its authors agree, or it carries another arXiv ID
  unsure    anything between, such as a changed or longer title, a year that disagrees or a PDF whose text cannot be read; a
            person decides it
A year alone is no doubt when the title, the authors and the DOI or arXiv ID all agree: the record's date is then the one that
is off.
What the copy says is compared as text and never followed as an instruction. Reading a PDF needs pypdf; without it a PDF
is unsure.
"""

from __future__ import annotations

import html
import html.parser
import io
import re
import unicodedata
import urllib.parse
from typing import Optional

PDF_STARTS_WITHIN = 1024  # bytes that can come before a PDF's own start, as an old Mac file header does; PDF readers allow as many
FRONT_PAGES = 3  # a repository's cover page can come before the study's first page
FRONT_CHARACTERS = 6000  # of each page, or of an HTML page's readable text
# Letters and digits at the top of a page where a work's own title stands: the first page's, below a journal's or a
# repository's header, and a later page's, after a cover page.
HEAD, LATER_HEAD = 700, 400
VERSIONS = ("published", "accepted manuscript", "preprint", "unknown")
PREPRINT_YEARS = 3  # a preprint or manuscript can be this many years older than the published record
ARXIV_STAMP = re.compile(r"arXiv:\s*(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?(?:\s*\[[^\]]{2,20}\])?"
                         r"(?:\s*\d{1,2}\s*[A-Z][a-z]{2}\s*((?:19|20)\d{2}))?")
DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"'<>\]}|]+", re.IGNORECASE)
TEMPLATE_DOI = re.compile(r"10\.1145/(?:1122445|nnnnnnn|xxxxxxx)", re.IGNORECASE)  # ACM's, left in by some authors
GLYPH_CODES = re.compile(r"(?:/C\d{1,3}(?!\d)){2,}")  # letters that a font names by their codes, as /C65/C119/C101 for Awe
GLYPH_NAMES = re.compile(r"(?:/[A-Za-z]{1,8}\d{1,5}(?![A-Za-z0-9])){2,}")  # letters under any such name
YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
OWN_YEAR = re.compile(r"(?:©|\(c\)|copyright|published(?: online)?:?|accepted:?|received:?)[^\n]{0,40}?"
                      r"(?<!\d)((?:19|20)\d{2})(?!\d)", re.IGNORECASE)
ACCEPTED = re.compile(r"(?<!posting of the )\baccepted (?:author )?manuscript\b|post-?print\b|\bauthor manuscript\b(?! versions)|"
                      r"authors?['\u2019]?s? (?:own |accepted )?(?:version|copy) of|"
                      r"accepted for publication (?:in|at|by)\b|peer[- ]reviewed version", re.IGNORECASE)
PREPRINT = re.compile(r"\bpre-?print\b|not (?:been )?peer[- ]reviewed|under review|working paper", re.IGNORECASE)
PUBLISHED = re.compile(r"©|\(c\) ?(?:19|20)\d{2}|978-[\d-]{10,}|\bISSN\b|\bISBN\b|Digital Object Identifier|"
                       r"\bVol(?:\.|ume) ?\d|permission to make digital or hard copies|authorized licensed use",
                       re.IGNORECASE)


def plain(text: str) -> str:
    """Text without accents, ligatures or case, its words and spacing kept."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def squeeze(text: str) -> str:
    """Letters and digits alone, so a PDF's lost spaces and split words compare equal."""
    return re.sub(r"[\W_]+", "", plain(text))


def from_pdf_start(data: bytes) -> bytes:
    """A PDF's bytes from its own start, without what an old Mac file header or a server put before it. Anything else, such as a
    page that names %PDF- in its first lines, stays as it is."""
    start = data[:PDF_STARTS_WITHIN].find(b"%PDF-")
    return data[start:] if start > 0 and b"<" not in data[:start] else data


def is_pdf(data: bytes) -> bool:
    return from_pdf_start(data)[:5] == b"%PDF-"


def page_text(page) -> str:
    """The text of a PDF's page. Where its fonts name letters by their codes, the codes of plain ASCII become letters; what the
    others stand for depends on the font, so each becomes a space."""
    text = page.extract_text() or ""
    if GLYPH_CODES.search(text):
        text = re.sub(r"/C(\d{1,3})(?!\d)", lambda m: chr(int(m.group(1))) if 32 <= int(m.group(1)) < 127 else " ", text)
    return text


def unreadable(text: str) -> str:
    """Why the text of a PDF's pages says nothing about the work, or "": there is hardly any, or its fonts do not say which
    letters it shows."""
    signs = sum(c == "\ufffd" or unicodedata.category(c) in ("Co", "Cn") or unicodedata.category(c) == "Cc" and not c.isspace()
                for c in text)
    if signs > sum(c.isspace() for c in text) or len(squeeze(GLYPH_NAMES.sub(" ", text))) < 200 <= len(squeeze(text)):
        return "the PDF's fonts do not say which letters its text shows, so it could not be read"
    return "the PDF's first pages hold no readable text, as in a scan" if len(squeeze(text)) < 200 else ""


class _FrontParser(html.parser.HTMLParser):
    """Collects a page's meta tags, its title and headings, and its readable text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict = {}
        self.titles: list = []
        self.text: list = []
        self._skip, self._heading = 0, None

    def handle_starttag(self, tag, attrs):
        values = {k.lower(): v or "" for k, v in attrs}
        name = (values.get("name") or values.get("property") or "").lower()
        if tag == "meta" and name and values.get("content"):
            self.meta.setdefault(name, []).append(values["content"])
        elif tag in ("script", "style", "noscript", "svg"):
            self._skip += 1
        elif tag in ("title", "h1"):
            self._heading = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("title", "h1") and self._heading is not None:
            self.titles.append(" ".join(self._heading))
            self._heading = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._heading is not None:
            self._heading.append(data)
        if data.strip():
            self.text.append(data)


def _decode(data: bytes) -> str:
    declared = re.search(rb"charset=[\"']?([\w-]+)", data[:4096])
    for name in (declared.group(1).decode("ascii") if declared else "utf-8", "utf-8", "cp1252"):
        try:
            return data.decode(name)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", "replace")


def read_front(data: bytes) -> dict:
    """A copy's front matter: {format, titles, authors, dois, stated, arxiv, years, text, problem}. dois, arxiv and years hold
    only what the copy states about itself, and stated the DOIs in a PDF's own properties; text is the start of its readable text."""
    front = {"format": "", "titles": [], "authors": [], "dois": [], "stated": [], "arxiv": [], "years": [], "text": "", "heads": [],
             "tops": [], "problem": ""}   # heads: the letters and digits at the top of each page; tops: the pages as read
    data = from_pdf_start(data)
    if is_pdf(data):
        front["format"] = "pdf"
        try:
            import logging

            import pypdf
        except ImportError:
            front["problem"] = "pypdf is not installed, so the PDF was not read"
            return front
        logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # a damaged PDF is reported once, by the verdict
        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
            properties = reader.metadata or {}
            title = properties.get("/Title")
            front["titles"] = [str(title)] if title else []
            front["stated"] = [d.rstrip(".,;)?") for key in properties for d in DOI.findall(str(properties[key]))]
            shown = [page_text(reader.pages[n])[:FRONT_CHARACTERS] for n in range(min(FRONT_PAGES, len(reader.pages)))]
            front["text"] = "\n".join(shown)
            front["heads"], front["tops"] = [squeeze(p)[:LATER_HEAD if n else HEAD] for n, p in enumerate(shown)], shown
        except Exception as err:  # pypdf raises many kinds of error on a damaged or locked file
            front["problem"] = "the PDF could not be read ({0})".format(type(err).__name__)
            return front
        front["problem"] = unreadable(front["text"])
        # The first DOI on the first page is the copy's own; a later one can be a cited work's.
        front["dois"] = [d.rstrip(".,;)?") for d in DOI.findall(shown[0] if shown else "") if not TEMPLATE_DOI.match(d)][:1]
    else:
        front["format"] = "html"
        parser = _FrontParser()
        parser.feed(_decode(data))
        meta = parser.meta
        front["titles"] = [t for key in ("citation_title", "dc.title", "og:title") for t in meta.get(key, [])]
        front["titles"] += parser.titles
        front["authors"] = [a for key in ("citation_author", "citation_authors", "dc.creator") for a in meta.get(key, [])]
        front["dois"] = [d for key in ("citation_doi", "dc.identifier", "prism.doi") for value in meta.get(key, [])
                         for d in DOI.findall(value)]
        front["arxiv"] = [value for value in meta.get("citation_arxiv_id", [])]
        front["years"] = [int(y) for key in ("citation_publication_date", "citation_date", "citation_online_date",
                                             "article:published_time", "dc.date") for value in meta.get(key, [])
                          for y in YEAR.findall(value)]
        front["text"] = re.sub(r"[ \t\r\f\v]+", " ", "\n".join(parser.text))[:FRONT_CHARACTERS * FRONT_PAGES]
        front["heads"], front["tops"] = [squeeze(front["text"])[:HEAD]], [front["text"]]
        if len(squeeze(front["text"])) < 200:
            front["problem"] = "the page holds no readable text"
    for match in ARXIV_STAMP.finditer(front["text"][:FRONT_CHARACTERS]):
        # A stamp carries its subject or date; a bare arXiv number in the text can be a cited work's.
        if match.group(2) or "[" in match.group(0):
            front["arxiv"].append(match.group(1))
            if match.group(2):
                front["years"].append(int(match.group(2)))
    front["years"] += [int(y) for y in OWN_YEAR.findall(front["text"][:FRONT_CHARACTERS])]
    return front


def main_title(title: str) -> str:
    """The part of a title before its subtitle."""
    return re.split(r":\s|\s[-\u2013\u2014|]\s|\?\s", html.unescape(title), maxsplit=1)[0]


def stands_whole(wanted: str, text: str, count: int, names: set) -> bool:
    """Whether a title, given as squeeze gives it, stands in the first count letters and digits of a text with no more
    words of a title beside it: none before it on its line, and none after it there or after a colon, apart from an
    author's name. A site's name behind a dash, a bar or a bracket is no part of a title. A title that goes on in the next
    line cannot be told from one that ends there."""
    letters: list = []
    places: list = []
    for at, char in enumerate(text):
        if len(letters) >= count:
            break
        for letter in squeeze(char):
            letters.append(letter)
            places.append(at)
    joined = "".join(letters)[:count]
    found = joined.find(wanted)
    while found >= 0:
        before, after = text[:places[found]], text[places[found + len(wanted) - 1] + 1:]
        # A letter without a space goes on with the last word; one alone after a space can be a footnote's mark.
        more = re.match(r"([^\W\d_]+)|\s*:\s*([^\W_]+)|[^\S\n]+(?:by[^\S\n]+|[^\W\d_][^\S\n]+)?([^\W\d_]{2,})", after)
        word = squeeze(next(filter(None, more.groups()))) if more else ""
        if not re.search(r"[^\W\d_][^\S\n]*\Z", before) and (not word or word.startswith(tuple(names))):
            return True
        found = joined.find(wanted, found + 1)
    return False


def title_agreement(title: str, front: dict, authors: tuple = ()) -> str:
    """full, longer (the copy's title has more words around it), main (the part before a colon), close (nearly every
    word) or none."""
    wanted = squeeze(html.unescape(re.sub(r"<[^>]+>", " ", title or "")))
    named, heads = [squeeze(t) for t in front["titles"]], front["heads"]
    places = named + heads
    if not wanted:
        return "none"
    if wanted in named:
        return "full"
    if len(wanted) >= 12 and any(wanted in place for place in places):
        names = {squeeze(part) for author in authors or () for part in re.split(r"[\s,.]+", author) if len(squeeze(part)) > 1}
        return "full" if any(stands_whole(wanted, text, count, names) for text, count in [
            *((t, len(t)) for t in front["titles"]), *zip(front.get("tops", []), map(len, heads))]) else "longer"
    main = main_title(title)
    if len(squeeze(main)) >= 12 and squeeze(main) != wanted and any(squeeze(main) in place for place in places):
        return "main"
    words = [w for w in re.findall(r"\w+", plain(title)) if len(w) >= 4]
    top = " ".join(places)
    return "close" if len(words) >= 4 and sum(w in top for w in words) >= 0.85 * len(words) else "none"


def author_agreement(authors: list, front: dict) -> tuple:
    """(how many of the record's authors the copy names, how many the record has)."""
    own = front["text"] + "\n" + "\n".join(front["authors"])
    text, words, found = squeeze(own), set(re.findall(r"\w+", plain(own))), 0
    names = [a for a in authors or [] if squeeze(a)]
    for name in names:
        parts = [p for p in re.split(r"[\s,]+", name) if squeeze(p)]
        family = name.split(",")[0] if "," in name else parts[-1]
        short = len(squeeze(family)) < 4  # a short family name is a piece of many words, so it must stand alone
        found += squeeze(name) in text or (squeeze(family) in words if short else squeeze(family) in text)
    return found, len(names)


def version_of(front: dict, source: str = "") -> str:
    """published, accepted manuscript, preprint or unknown, from what the copy says and where it came from."""
    host = (urllib.parse.urlsplit(source).hostname or "").rstrip(".")
    text = front["text"][:FRONT_CHARACTERS]
    if ACCEPTED.search(text):
        return "accepted manuscript"
    if front["arxiv"] or any(("." + host).endswith("." + site) for site in ("arxiv.org", "ssrn.com")) or PREPRINT.search(text[:1500]):
        return "preprint"
    return "published" if PUBLISHED.search(text) else "unknown"


def check_copy(record: dict, data: bytes, source: str = "", version: Optional[str] = None) -> dict:
    """Compare a copy with a record's title, authors, published date and ids. Return {verdict, title, authors, year, id,
    version, why}: why lists each disagreement or doubt in words, empty for a match. version, when given, was read
    by a person or an agent and replaces the one found."""
    front, ids = read_front(data), record.get("ids") or {}
    result = {"verdict": "unsure", "title": "", "authors": "", "year": "", "id": "", "version": version or "unknown", "why": []}
    if front["problem"]:
        result["why"].append(front["problem"])
        return result
    result["version"] = version or version_of(front, source)
    title = title_agreement(record.get("title") or "", front, record.get("authors") or ())
    found, total = author_agreement(record.get("authors") or [], front)
    result["title"], result["authors"] = title, "{0} of {1}".format(found, total)
    authors_agree = total > 0 and found * 2 >= total
    own_doi, own_arxiv = (ids.get("doi") or "").lower(), (ids.get("arxiv") or "").lower()
    bare = re.compile(r"[\W_]+$")   # what follows a DOI on the page, such as a full stop or a bracket
    own_doi, dois = bare.sub("", own_doi), {bare.sub("", d.lower()) for d in front["dois"]}
    stated = {bare.sub("", d.lower()) for d in front["stated"]}   # it can only confirm: a page can start with the end of another article
    stamps = {re.sub(r"v\d+$", "", a.lower()) for a in front["arxiv"]}
    same_id = bool(own_doi and own_doi in dois | stated) or bool(own_arxiv and own_arxiv in stamps)
    other_arxiv = bool(own_arxiv and stamps and own_arxiv not in stamps)
    # Another DOI speaks against the copy, except arXiv's, which names the preprint of the same work, and in a PDF the start
    # of the record's own, cut off where a line ends. A web page states its DOI whole.
    others = sorted(d for d in dois if not d.startswith("10.48550/") and not (front["format"] == "pdf" and own_doi.startswith(d)))
    other_doi = bool(own_doi and others and not same_id)
    result["id"] = "same" if same_id else "another arXiv ID" if other_arxiv else "another DOI" if other_doi else "not shown"

    recorded = YEAR.search(record.get("published") or "")
    if recorded and own_arxiv and own_arxiv in stamps:  # the stamp dates one revision of the same arXiv work
        result["year"] = "same"
    elif recorded and front["years"]:
        year = int(recorded.group(1))
        near = min(front["years"], key=lambda y: abs(y - year))
        older = 0 < year - near <= PREPRINT_YEARS and result["version"] in ("preprint", "accepted manuscript")
        result["year"] = "same" if abs(year - near) <= 1 or older else "{0}, not {1}".format(near, year)
    else:
        result["year"] = "not shown"
    # A record can give the date of an earlier online version, or a wrong one: result["year"] keeps the difference all the same.
    year_agrees = result["year"] in ("same", "not shown") or same_id and title == "full" and authors_agree

    if title != "full":
        result["why"].append({"main": "only the main title agrees", "close": "the title is close but not the same",
                              "longer": "the copy's own title has more words than the record's",
                              "none": "the title does not appear in the copy"}[title])
    if not authors_agree:
        result["why"].append("the record names no authors" if not total else
                             "the copy names {0} of the record's {1} authors".format(found, total))
    if not year_agrees:
        result["why"].append("the copy gives the year {0}".format(result["year"]))
    if other_arxiv:
        result["why"].append("the copy carries arXiv ID {0}, not {1}".format(", ".join(sorted(stamps)), own_arxiv))
    if other_doi:
        result["why"].append("the copy shows DOI {0}, not {1}".format(", ".join(others[:3]), own_doi))
    if other_arxiv and title != "full" or title == "none" and not found and not same_id:
        result["verdict"] = "mismatch"
    elif not other_arxiv and not other_doi and year_agrees and (title == "full" and (authors_agree or not total and same_id)
                                              or same_id and authors_agree and title in ("main", "close", "longer")):
        result["verdict"], result["why"] = "match", []
    return result


def sample_pdf(*lines: str) -> bytes:
    """A small PDF whose one page shows the lines, for the tests that read a copy."""
    shown = " ".join("({0}) Tj T*".format(re.sub(r"([()\\\\])", r"\\\1", line)) for line in lines)
    stream = ("BT /F1 11 Tf 14 TL 40 760 Td " + shown + " ET").encode("latin-1", "replace")
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
               b"<</Length " + str(len(stream)).encode() + b">>stream\n" + stream + b"\nendstream",
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, places = b"%PDF-1.4\n", []
    for number, content in enumerate(objects, 1):
        places.append(len(out))
        out += str(number).encode() + b" 0 obj" + content + b"endobj\n"
    table = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join("{0:010d} 00000 n \n".format(p).encode() for p in places)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n" + str(table).encode() + b"\n%%EOF\n"
