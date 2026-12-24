#!/usr/bin/env python3
"""Save one study, opinion or documentation page into the research store, with its records and summary.

The script resolves an arXiv ID, a DOI, an OpenAlex work ID, a PubMed Central ID, a PubMed ID or a web page's
address, reads the work's records, decides whether it is a study, an opinion or documentation, and keeps it in one
folder beneath its field, two folders <main subject>/<sub topic>, in the store's studies/, opinions/ or documentation/
tree:
  <tree>/<field>/<name>/<id>.study.json      the one record of a study: IDs, title, field, kind, source, every file
  <tree>/<field>/<name>/<id>.opinion.json    the same record for an opinion
  <tree>/<field>/<name>/<id>.documentation.json   the same record for a documentation page
  <tree>/<field>/<name>/<id>.html or <id>.pdf   the study itself, found online when its folder lacks it
  <tree>/<field>/<name>/<id>.page.html       a web page, as fetched or as given with --page: the work itself
  <tree>/<field>/<name>/REFERENCES.json      a study's references
  <tree>/<field>/<name>/SUMMARY_<id>.md      front matter the script keeps current; the agent writes the body
What the record needs from OpenAlex, arXiv, doi.org or the page is read into it; those lookups are not kept as files.

Usage (run the script by its path, with the interpreter named):
  python study_fetch.py <arXiv-ID|DOI|OpenAlex-ID|PMC-ID|pmid:N|URL> --out-dir <research-store>
                        [--field <subject>/<topic>] [--kind study|opinion|documentation] [--name <folder-name>]
                        [--title <title>] [--page <saved-page>] [--page-address declared|served]
                        [--add-file <path> ...] [--downloaded-from <address>] [--confirmed <who and why>]
                        [--copy-version <version>] [--no-document]
                        [--keys <keys-folder>] [--plan]
  python study_fetch.py --links <links-file> --out-dir <research-store> [--keys <keys-folder>] [--plan]
  python study_fetch.py --without-body --out-dir <research-store>
  python study_fetch.py --check-keys [--keys <keys-folder>]

`--out-dir` is required. Point it at `$RESEARCH`, the research store every project shares, outside every repository;
it holds studies/, opinions/ and documentation/, and papers and pages are third-party copyrighted content.

Notes for agents driving this script
  - Kind: a study when the work has an arXiv ID, or when OpenAlex types it article, review, preprint, conference-paper,
    book-chapter, book or dissertation (for a DOI read from doi.org: article, article-journal, paper-conference,
    chapter, book, thesis or posted-content). An opinion when its title starts with a notice or comment prefix
    (Book Review, Comment, Commentary, Correction, Corrigendum, Editorial, Erratum, Expression of Concern, Letter,
    Opinion, Reply, Response or Retraction, then ":"), when OpenAlex types it editorial, erratum, letter, peer-review
    or retraction (doi.org: article-magazine, article-newspaper, interview, post, post-weblog, review, review-book or
    speech), or when it is a dated web article. Documentation when OpenAlex types it reference-entry or standard
    (doi.org: entry, entry-dictionary, entry-encyclopedia or standard), or when a web page declares itself
    documentation. Any other type stops the script until --kind names the kind. A stored work keeps its kind; --kind
    with another kind moves its folder to that kind's tree, keeping its field and name.
  - A web address that is not arXiv, doi.org, OpenAlex or PubMed is a web page, and so is a page of arXiv, OpenAlex,
    PubMed, PubMed Central or Europe PMC that names no work, such as NCBI's Bookshelf or arXiv's help; an address
    shaped like a work's whose ID cannot be read stops the script. A page that declares itself a dated article
    (og:type article, or a JSON-LD Article, NewsArticle, BlogPosting, Report or other news article type, with a
    publication date) is an opinion, and one that declares itself documentation (JSON-LD TechArticle or APIReference)
    is documentation; any other page needs --kind opinion or --kind documentation after reading it, as does a dated
    article that is a reference page, such as a fact sheet. A page with a DOI in its own metadata stops the script so
    the DOI is saved instead. --page <file> reads a page saved earlier instead of fetching it; the address is still
    the work's address.
  - No bot check or empty page is saved. A page, fetched, given with --page or added as an HTML file, stops the script
    when its title is a bot check (a CAPTCHA, "Just a moment", "Checking your browser" and the like) or an error or
    redirect page (an HTTP status, "Page not found", "Redirect notice"), or when it holds under 400 characters of
    readable text outside scripts and styles, as a page that needs JavaScript to show anything does.
  - The ID, which names the record and the work's files, is the work's most reliable identifier: its DOI when it
    has one other than arXiv's own, written in lowercase with "/" as "_"; otherwise its arXiv ID without the version,
    with "/" as "_" for an old-style ID; otherwise its OpenAlex work ID. A DOI slug longer than 64 characters keeps its first 55 and adds the first 8 hex
    characters of the DOI's SHA-256. A web article's ID is its host, without "www." and with "." as "-", then "-" and
    the first 12 hex characters of the SHA-256 of its address, with the scheme as https, no fragment, no tracking
    parameters (utm_*, fbclid, gclid, mc_cid, mc_eid), sorted query parameters and no trailing "/". That address is
    the one the page declares, in its canonical link or else its og:url, when it is on the host the page was served
    from and is not the site's front page declared by another page; otherwise it is the address the page was served
    from, or the one given with --page, and a note says so, since a site can declare a placeholder.
  - A stored web page is replaced only by a page from the address the stored one came from. One from another address
    that goes by the same address stops the script, because a site can declare one address on several pages; so does
    --plan. After comparing the two, --page-address declared replaces the stored page and --page-address served saves
    this one under its own address. A page stored earlier under a declared address that is refused now keeps that
    address, with a note; saving it again with --page-address served moves its record, files and summary to its own.
  - <field> is two folders, <main subject>/<sub topic>, from the subfield of OpenAlex's primary topic for the work:
    FIELD_SUBJECTS names the discipline that covers each of OpenAlex's 26 fields, and SUBFIELD_TOPICS each of its 252
    subfields, so Space and Planetary Science is planetary_sciences/space and Virology is biology/virology. Each name
    is reduced by meaning, never cut, to at most two words joined by "_". When the source has no clear, appropriate
    field, as for every web page, pass --field <main subject>/<sub topic>, each one or two words of lowercase ASCII
    letters and digits joined by "_", at most 32 characters; prefer a main subject and sub topic from the tables. An
    OpenAlex subfield's slug, such as space-and-planetary-science, uses that subfield's folder. Without either, the
    script stops before writing anything.
  - <name>, the work's folder, carries no ID. It comes from the title (arXiv's when the ID is the arXiv ID, the
    page's og:title, headline or title for a web page, OpenAlex's otherwise): the main title, without a subtitle after
    ": " but keeping a notice prefix such as "Correction:" with what it introduces, and for a web page without the
    segments, split at " | " or a spaced dash, that only name its site (its venue or host); its ASCII words, lowercase,
    without filler words (articles, conjunctions, prepositions, possessives, forms of be and do, demonstratives) or a
    word repeating the word just before it in the title, joined by "-". A name of more than 5 words, one without words, or one another
    work's folder in any tree already has stops the script until --name gives one of at most 5 words that names the
    work by meaning, true to it. The record keeps the name and its basis (title or given); --name on a stored work
    renames its folder.
  - A PubMed Central or PubMed ID is resolved through OpenAlex to the work's DOI or OpenAlex ID. A DOI OpenAlex has not
    indexed is read from doi.org's content negotiation, which asks the DOI's own registration agency; that record has
    no field, so --field is required.
  - Before choosing a folder, every ID the work has (DOI, arXiv, OpenAlex, PMID, PMCID, web address) is looked up in
    every tree. A work already stored is updated in its folder, which keeps its field and name even when OpenAlex's
    field or the title changes later. IDs that point to two folders, or a stored ID that differs from the fetched
    one, stop the script.
  - Title: the record keeps the title of its first save. On a later save of a scholarly work, the source's current
    title is compared with it, ignoring case, punctuation, markup and accents, and a difference is printed as a note,
    never taken on its own: a source's new title can be the right one or carry a publisher's stray footnote mark. Read
    the work and give --title with its title as published; the record marks it as given and the note stops.
  - Venue: OpenAlex's primary source, unless that source is a repository and OpenAlex does not type the work as a
    preprint. Then the journal, conference or book series among the work's other OpenAlex locations is the venue,
    else, for a work with a PubMed ID, PubMed's abbreviation of its journal (one request to NCBI's E-utilities); a
    repository with neither stays, as arXiv does for a preprint.
  - Every record is fetched and every file read before anything is written; each file is written beside its final name
    and then replaced. The root, tree, field and work folders must be plain directories, not symlinks or junctions.
  - --add-file copies a local file into the work's folder under its own name, and --add-file-as <name> <path> under a
    name you give, such as <key>.paper.pdf for a generic paper.pdf; both record the source path and SHA-256. The same
    bytes under that name are skipped; different bytes stop the script. --downloaded-from <address> adds the web
    address the files were downloaded from in a browser, such as a ResearchGate page, to each one's source. A browser's
    unfinished download and a PDF without its end marker are refused. Keep any later material built from a work in its
    folder.
  - Identity: a file that becomes the study itself, whether --add-file brings it, the search finds it or the folder holds
    it already, is first compared with the record by study_identity.py: its title, authors, year, and the DOI or arXiv
    ID it shows. An added file that is another work stops the script and nothing is saved. One it doubts, such as a scan or
    a retitled preprint, stops too, until --confirmed says who decided that it is the study and why. A copy found online
    that is not a match is listed with why and the search goes on. The record's "document_check" keeps what was compared
    and the version: published, accepted manuscript, preprint or unknown; --copy-version names it after reading the
    file. A document the record named before is not checked again. Reading a PDF needs pypdf; without it every PDF is
    doubtful.
  - The study itself: a study's record names in "document" the file that is the study, HTML by preference, else PDF.
    A file the folder already has or that --add-file brings comes first: an HTML file that is not refused as below,
    else the folder's PDF when it holds exactly one, and a copy held under another name takes the study's own,
    <id>.html or <id>.pdf. Otherwise the script searches online: the HTML of OpenAlex's locations (best_oa_location,
    every location not marked closed, open_access.oa_url); then the locations' PDFs; then Semantic Scholar's open access
    PDF for the DOI; then the copies of the DOI that OpenAIRE
    lists, HTML before PDF;
    and only then CORE's records of the DOI (full-text links and repository files, HTML before PDF, then, with a CORE
    key, CORE's own API download for a record with a downloadUrl, as CORE's download policy asks), since CORE allows
    few requests and answers slowly. A refused page's citation_pdf_url, where Google Scholar asks an abstract page to
    name its full-text PDF, is tried after that source's own PDFs; an address is never fetched twice the same way, and
    each candidate gets 30 seconds. A PDF is a file that starts with %PDF-. An HTML page is refused when it is not an
    HTML page (JATS XML is not), when its title is a bot check's, when it is empty, without readable text, or when it
    has fewer than STUDY_MIN_WORDS words of readable text, too few to be a study's full text, such as a repository's
    or publisher's landing page, whose own PDF is then tried as above; the same holds for an HTML file the folder
    already has. The first candidate that is neither refused nor another work is saved as <id>.html or <id>.pdf
    with its address. A paywalled publisher's page is never requested: a location OpenAlex marks closed, often a doi.org
    redirect, is left out, and an address on ScienceDirect (sciencedirect.com or linkinghub.elsevier.com, where
    doi.org sends Elsevier's DOIs) is recorded as not requested. So is a ResearchGate page, which shows scripts a
    security check, and every arXiv full text: their PDFs are downloaded in a browser and added with --add-file and
    --downloaded-from; study_queue.py keeps the queue of such downloads. With no copy
    the work is still saved, "document" is "", and "document_search" records the date and every candidate with what
    each turned out to be, so a later run can try again. When a platform's lookup failed, or a candidate's site refused
    for now (HTTP 429 or 503, or any refusal by arXiv), the search is incomplete: "document_search" names those
    sources in "unanswered" and the run says a later one is worth trying. A record last saved before the script wrote
    "unanswered" shows such a refusal only in its results. Web pages and --no-document skip this.
  - Links: --links <file> saves every work a JSON object names, from each work's scholarly ID to the addresses found
    for it elsewhere, such as by a search engine or in a session's earlier fetches, each an address or {"url": ...,
    "found_by": ...}; a found_by of Bing gives the label "Bing link". The links supplement the platforms and never
    replace them: they are tried, in their order and then the PDFs their refused pages declare, only after every
    platform above finds no copy, and the same way. One prefetch covers every DOI; works are saved one at a time,
    those already stored first. The run ends by listing, for each work left without a copy, its arXiv and ResearchGate
    addresses to download from in a browser.
  - References: a study's REFERENCES.json, written once, lists its references: the list its publisher filed with
    Crossref, in order, each with its DOI and text, and OpenAlex's ID, title and year for each cited DOI OpenAlex has;
    without a Crossref list, the works OpenAlex records as cited; without those, the list items under the references
    heading of the study's own HTML. With none, or when a platform fails, "references_search" records the date and
    why, and a later save tries again.
  - Saving many studies: a caller importing this script calls prefetch(dois) first, which asks CORE about 25 DOIs a
    search, Semantic Scholar about 50 a request and OpenAIRE about 10 a request, one request at a time, and keeps the
    answers, then saves the studies one at a time. --links does the same for its works, and asks arXiv for their
    records in one API request per 50 arXiv IDs.
  - --plan prints the folder and every file the run would write or copy, and writes nothing. It reads the work's
    records but fetches no copy of the study: it lists the addresses a run would try first, OpenAlex's, and arXiv's for the browser.
  - --without-body prints, for each stored work whose summary holds front matter only, the summary's path in the store,
    a tab and the work's title, and sends no request. A search of the summaries finds such a work only by its title,
    keywords and other front matter.
  - API keys: the key records that the sibling api_keys.py stores in the project's secrets folder, encrypted for the
    current user with DPAPI on Windows or systemd-creds on Linux: the openalex record's key goes to OpenAlex, the core
    record's to CORE and the semanticscholar record's to Semantic Scholar. The folder is found as api_keys.py finds it,
    whatever folder the terminal is in: <context root>/secrets without --keys, a relative --keys read against the
    context root, an absolute --keys as given. Outside any project and without --keys, or for a platform with no
    record, OPENALEX_API_KEY, CORE_API_KEY and S2_API_KEY are read when the owner sets them.
    A key is never printed; CORE's goes in an Authorization header and Semantic Scholar's in x-api-key, neither of
    which a redirect carries. --check-keys sends one small request to each platform whose key is stored or set, with
    that key, and prints PASS, FAIL with the platform's answer, or no key, exiting 1 when one fails.
  Failure triage (each error prints one `error: ...` line to stderr and exits 1; bad arguments exit 2)
  - "not found on OpenAlex": the work is not indexed yet or the ID is wrong; for an arXiv ID or a DOI, pass --field to
    save it from arXiv's or the DOI agency's record, or retry later.
  - "does not tell a study from an opinion or documentation": read the work and pass --kind with its kind.
  - HTTP 401 or 403 from a web page's site: the site refuses scripted requests; save the page from a browser and
    pass it with --page.
  - "Socket blocked (WinError 10013 / EACCES)": the OS refused this interpreter's connection; a sandboxed shell or a
    per-executable firewall rule.
  - HTTP 429: the platform is limiting this IP address; wait until the time the message names, when it names one,
    before the next request.
  - "headless browser": arXiv's API is read only through headless Microsoft Edge, or Google Chrome where Edge is
    missing, driven by Playwright for Python in this interpreter; install Playwright there, with the owner's yes, or
    save the arXiv work from a browser and add it with --add-file.
  - "refused an earlier request": a service answered HTTP 429, 403 or 503, so the script sent no further request to it in
    that run, at any of its hosts or through a redirect, and retried nothing. Wait hours, not minutes, before one new
    request, and never fetch the same works from another address of the service to get around the refusal. An arXiv
    refusal that lasts goes to arXiv through its contact page (https://info.arxiv.org/help/contact.html), the owner's decision.
  - "key record could not be read": the record was stored by another user or on another computer, or was changed,
    or this system has neither DPAPI nor systemd-creds 256; the owner stores the key again with api_keys.py store
    --replace, or sets the platform's environment variable.
  Etiquette: a save starts a random 25 to 50 seconds (WORK_PAUSE) after the previous save in the same store ended,
  whether it comes from another invocation, the next work of --links or a script that imports this one: the time the
  last save ended is kept in the store's .study_fetch_last_save file, and the script waits out the rest. The pause
  varies the way a person's does while finding one study after another from a list, and keeps a run of saves well
  under each service's limits, since one save can send a platform two or three requests. The pause also slows down
  and speeds up with the answers, kept in the same file across runs: a save in which a service refuses a request
  (HTTP 403, 429 or 503) doubles the whole pause, both ends, up to eight times, and remembers that pace; each save
  without a refusal makes it 1.2 times shorter, but not shorter than 1.25 times the refused pace until a re-test 5
  minutes after the refusal, 10 and then 20 after refusals at a re-test; and a Retry-After the service gave is the
  least time before the next save. Once a service refuses a request with HTTP 403, 429 or 503, the script sends it
  nothing more in that run and never retries. Whatever a service allows, no request asks it for more than 50 items (BATCH_MAX), and requests go one
  at a time. arXiv's API terms (https://info.arxiv.org/help/api/tou.html) allow one API request every three seconds
  over a single connection, across all the machines one controls, and forbid getting around the limit. arXiv limited the
  script's own Python client after about five answers even within that limit, while a headless browser was answered, so
  the script sends every request to arXiv's API through one headless Edge page that loads only its main document, every
  image, style, script and frame aborted before it is sent. Its full texts are left to the visible browser, whichever
  source lists them. Every service's requests start at least twice as far apart as its published free limit allows:
  arXiv's go one at a time, six seconds after the previous one ends. OpenAlex allows 10 requests a second without a key, from one daily
  budget per network, and a new free key spends its first $1 of daily budget at most $0.10 every 5 minutes, about 3.3
  list requests a second; the script starts its OpenAlex requests 0.6 seconds apart. CORE allows 10 requests a
  minute without a key and 25 with a registered personal key, states its limit in its X-RateLimit-Limit header and,
  once it is spent, the time to retry in X-RateLimit-Retry-After; the script starts its CORE requests 12 seconds apart
  and gives each up to 150 seconds, since CORE's search is slow. CORE's own download
  and reader pages sit behind a browser check, so only the copies its records link to elsewhere, and its API
  download with a key, can be fetched. Semantic Scholar shares one limit among keyless callers and allows a key one
  request a second across all endpoints; the script starts one every 2 seconds. Crossref's public pool allows five requests a second for one record each, one at a time;
  the script sends its Crossref requests one at a time, 0.4 seconds apart, and no contact details. OpenAIRE's
  Graph API allows 60 requests an hour without a token and 7,200 with one (https://api.openaire.eu/graph/llms.txt,
  checked on 2026-12-21); the script sends no token and starts its requests 120 seconds apart. NCBI's E-utilities
  allow three requests a second per IP address without a key (https://www.ncbi.nlm.nih.gov/books/NBK25497/) and state
  it in X-RateLimit-Limit when checked on 2026-12-03; the script asks PubMed only for a venue, at most once a work,
  0.7 seconds apart, and sends no contact details.

This is an original implementation written from arXiv's, OpenAlex's, CORE's, Semantic Scholar's, OpenAIRE's,
Crossref's and NCBI's public API documentation.
"""
from __future__ import annotations

import argparse
import atexit
import codecs
import contextlib
import email.utils
import hashlib
import html.parser
import json
import os
import random
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Optional
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import api_keys  # noqa: E402  the sibling key store, which reads DPAPI records
import study_identity  # noqa: E402  the sibling check that a copy is the study its record names

TOOL_MAP = {
    "tags": ["design"],
    "lint": "none",
    "usage": "references/research-store.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

ARXIV_API = "https://export.arxiv.org/api/query?id_list={arxiv_id}"
ARXIV_BATCH_API = "https://export.arxiv.org/api/query?id_list={ids}&max_results={count}"
ARXIV_PDF = "https://arxiv.org/pdf/{arxiv_id}v{version}"
ARXIV_HTML = "https://arxiv.org/html/{arxiv_id}v{version}"
ARXIV_ABS = "https://arxiv.org/abs/{arxiv_id}"
CORE_SEARCH = "https://api.core.ac.uk/v3/search/outputs/?q={query}&limit=10"
CORE_DOWNLOAD = "https://api.core.ac.uk/v3/outputs/{output}/download"
CORE_BATCH_SEARCH = "https://api.core.ac.uk/v3/search/outputs/?q={query}&limit=50"
S2_PAPER = "https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}?fields=openAccessPdf"
S2_BATCH = "https://api.semanticscholar.org/graph/v1/paper/batch?fields=openAccessPdf"
OPENAIRE_PRODUCTS = "https://api.openaire.eu/graph/v2/researchProducts?pid={pids}&pageSize=50"
CROSSREF_WORK = "https://api.crossref.org/works/{doi}"
PUBMED_SUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&retmode=json&id={pmid}"
VENUE_SOURCE_TYPES = ("journal", "conference", "book series")  # OpenAlex source types that name where a work appeared
PDF_ACCEPT = "application/pdf,*/*;q=0.5"
JSON_ACCEPT = "application/json"
OPENALEX_WORK = "https://api.openalex.org/works/{key}"
OPENALEX_LIST = "https://api.openalex.org/works?filter={filter}&select=id,doi,display_name,publication_year&per-page=50"
REFERENCES_FILE = "REFERENCES.json"
DOI_CSL = "https://doi.org/{doi}"
CSL_ACCEPT = "application/vnd.citationstyles.csl+json"
PAGE_ACCEPT = "text/html,application/xhtml+xml"
ID_KINDS = ("doi", "arxiv", "openalex", "pmid", "pmcid", "url")
TREES = {"study": "studies", "opinion": "opinions", "documentation": "documentation"}
RECORD_SUFFIXES = {"study": ".study.json", "opinion": ".opinion.json", "documentation": ".documentation.json"}
CHROME_USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/158.0.0.0 Safari/537.36")  # a trusted browser's; API servers limit unfamiliar agents
HEADERS = {"User-Agent": CHROME_USER_AGENT, "Accept-Language": "en-US"}
# Every service's interval is at least twice the shortest its published free limit allows (owner's rule, 2026-12-21).
ARXIV_INTERVAL = 6.0  # arXiv's API terms allow one request every three seconds over a single connection
BATCH_MAX = 50  # the most items one request asks any service for, whatever the service allows (owner's limit)
ARXIV_BATCH = BATCH_MAX  # arXiv IDs per API request when a links file's records are fetched together
CORE_INTERVAL = 12.0  # CORE allows 10 requests a minute without a key (25 with a registered personal key)
CORE_TIMEOUT = 150  # CORE's search often takes 20 to 70 seconds to answer
CORE_BATCH = 25  # DOIs per CORE search in prefetch, so that a page of BATCH_MAX results seldom cuts one off
CORE_PAGE = BATCH_MAX  # results per CORE batch search, the limit in CORE_BATCH_SEARCH
S2_BATCH_SIZE = BATCH_MAX  # DOIs per Semantic Scholar batch request in prefetch
S2_INTERVAL = 2.0  # Semantic Scholar allows a key one request a second across all endpoints; keyless callers share one
DOC_TIMEOUT = 30  # seconds a candidate copy of the study gets, so a site that hangs does not hold a study up
# The fewest words of readable text a study's own HTML has: the shortest of 313 study copies in one store held 3,081
# on 2026-12-21, and a Zenodo record's landing page 639, so a page below this is a landing page, not the study.
STUDY_MIN_WORDS = 1500
BROWSER_CHANNELS = ("msedge", "chrome")  # the installed browsers Playwright drives for arXiv, Edge first
BROWSER_TIMEOUT = 90  # seconds an arXiv API request through the browser gets
# Seconds between the end of one save and the start of the next in the same store, chosen at random each time like a
# person finding studies one after another; on 2026-12-21 arXiv refused the fifth of a run of saves 18 to 25 s apart.
WORK_PAUSE = (25.0, 50.0)
# The pace between saves, on the model of a client that backs off on refusals: the pause is WORK_PAUSE times a factor
# of at least 1. A save that meets a refusal (HTTP 403, 429 or 503) doubles the factor, up to PAUSE_FACTOR_MAX, and
# remembers the refused factor as the wall; each clean save divides it by PAUSE_SPEED_UP, but not below the wall times
# PAUSE_WALL_MARGIN until the wall's re-test time, PAUSE_RETEST_FIRST seconds after the refusal, doubling after each
# refusal at a re-test, up to PAUSE_RETEST_MAX. A Retry-After is a minimum before the next save, up to PAUSE_WAIT_MAX.
PAUSE_SLOW_DOWN, PAUSE_SPEED_UP, PAUSE_FACTOR_MAX, PAUSE_WALL_MARGIN = 2.0, 1.2, 8.0, 1.25
PAUSE_RETEST_FIRST, PAUSE_RETEST_MAX, PAUSE_WAIT_MAX = 300.0, 1200.0, 3600.0
PAUSE_FILE = ".study_fetch_last_save"  # in the store: when its last save ended and the pace now in force
STORE_LOCK = ".study_fetch.lock"  # in the store: held by a save from its wait to its last file, one save at a time
# In the store: each service's next free time, the owner's interval for it and its refusals, which every queue and every
# run on the store shares, so that two of them never ask a service sooner than one would, or after it refused the other.
SERVICES_FILE = ".study_services.json"
ARXIV_LOCK = ".study_arxiv.lock"  # in the store: held by a request to arXiv's API from its turn to its answer
STAGE = ".study-stage-"  # starts the name of a file or folder a save is still writing
_refusals = [0, 0.0]  # refusals answered in this process, and the longest Retry-After among them, in seconds
# Sites whose pages are never requested as a study's copy. ScienceDirect, where doi.org sends Elsevier's DOIs through
# linkinghub.elsevier.com, sells access to most studies it holds and refuses scripted requests. ResearchGate holds many
# authors' own free copies but shows scripts a security check, so its PDF is downloaded in a browser and added.
PAYWALLED_SITES = ("sciencedirect.com", "linkinghub.elsevier.com")
BROWSER_SITES = ("researchgate.net",)
PAYWALLED_NOTE = "not requested: a paywalled publisher's page; look for the authors' free copy, such as on ResearchGate"
BROWSER_NOTE = ("not requested: ResearchGate shows scripts a security check; download its PDF in a browser and add it "
                "with --add-file and --downloaded-from")
ARXIV_NOTE = ("not requested: arXiv's full texts are downloaded in the visible browser; add the PDF with --add-file and "
              "--downloaded-from")
# Suffixes under which a domain name is registered one label deeper, so that two universities are two services.
SECOND_LEVEL = frozenset("ac co com edu gov net org".split())
UNFINISHED_SUFFIXES = (".crdownload", ".part", ".partial", ".download", ".tmp")  # a browser's unfinished download
CROSSREF_INTERVAL = 0.4  # Crossref's public pool allows 5 single-record requests a second, one at a time
OPENALEX_BATCH = BATCH_MAX  # IDs or DOIs per OpenAlex list request when filling in references
# OpenAlex allows 10 requests a second without a key, and a new free key spends its first $1 at most $0.10 every 5
# minutes: list requests ($0.0001 each) about 3.3 a second.
OPENALEX_INTERVAL = 0.6
OPENAIRE_BATCH = 10  # DOIs per OpenAIRE request in prefetch, comma-separated in one pid; 11 answer HTTP 400
OPENAIRE_PAGE = BATCH_MAX  # products per OpenAIRE request, the pageSize in OPENAIRE_PRODUCTS
OPENAIRE_INTERVAL = 120.0  # OpenAIRE's Graph API allows 60 requests an hour without a token (llms.txt, 2026-12-21)
PUBMED_INTERVAL = 0.7  # NCBI's E-utilities allow three requests a second per IP address without a key
DOI_QUERY_RE = re.compile(r'^10\.[^\s"\\]+$')
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_NS = "{http://arxiv.org/schemas/atom}"

# OpenAlex's fields (https://api.openalex.org/fields); a custom value that names one of them uses its folder.
OPENALEX_FIELDS = {
    11: "Agricultural and Biological Sciences", 12: "Arts and Humanities",
    13: "Biochemistry, Genetics and Molecular Biology", 14: "Business, Management and Accounting",
    15: "Chemical Engineering", 16: "Chemistry", 17: "Computer Science", 18: "Decision Sciences",
    19: "Earth and Planetary Sciences", 20: "Economics, Econometrics and Finance", 21: "Energy", 22: "Engineering",
    23: "Environmental Science", 24: "Immunology and Microbiology", 25: "Materials Science", 26: "Mathematics",
    27: "Medicine", 28: "Neuroscience", 29: "Nursing", 30: "Pharmacology, Toxicology and Pharmaceutics",
    31: "Physics and Astronomy", 32: "Psychology", 33: "Social Sciences", 34: "Veterinary", 35: "Dentistry",
    36: "Health Professions",
}
# A work's folder sits at <main subject>/<sub topic>/. The main subject is the discipline that covers its OpenAlex
# field, and fields of one discipline share it. The sub topic is its OpenAlex subfield (https://api.openalex.org/
# subfields, keyed by ID; a subfield's field is its ID // 100). Each name is reduced by meaning, never cut, to at most
# two words joined by "_": words the main subject already says are dropped, a list keeps the term that covers the
# others, two terms that fit and neither covers the other both stay, and a General subfield is general.
FIELD_SUBJECTS = {
    11: "biology", 12: "humanities", 13: "biology", 14: "business", 15: "engineering", 16: "chemistry",
    17: "computer_science", 18: "decision_sciences", 19: "planetary_sciences", 20: "economics", 21: "energy",
    22: "engineering", 23: "environmental_science", 24: "biology", 25: "materials_science", 26: "mathematics",
    27: "medicine", 28: "neuroscience", 29: "nursing", 30: "pharmaceutical_sciences", 31: "physics", 32: "psychology",
    33: "social_sciences", 34: "veterinary", 35: "dentistry", 36: "health_professions",
}
SUBFIELD_TOPICS = {
    1100: ("General Agricultural and Biological Sciences", "general"), 1102: ("Agronomy and Crop Science", "agronomy"),
    1103: ("Animal Science and Zoology", "animals"), 1104: ("Aquatic Science", "aquatic"),
    1105: ("Ecology, Evolution, Behavior and Systematics", "ecology_evolution"), 1106: ("Food Science", "food"),
    1107: ("Forestry", "forestry"), 1108: ("Horticulture", "horticulture"), 1109: ("Insect Science", "insects"),
    1110: ("Plant Science", "plants"), 1111: ("Soil Science", "soil"),
    1200: ("General Arts and Humanities", "general"), 1202: ("History", "history"),
    1203: ("Language and Linguistics", "linguistics"), 1204: ("Archeology (arts and humanities)", "archeology"),
    1205: ("Classics", "classics"), 1206: ("Conservation", "conservation"),
    1207: ("History and Philosophy of Science", "science_studies"),
    1208: ("Literature and Literary Theory", "literature"), 1209: ("Museology", "museology"), 1210: ("Music", "music"),
    1211: ("Philosophy", "philosophy"), 1212: ("Religious studies", "religion"),
    1213: ("Visual Arts and Performing Arts", "arts"),
    1302: ("Aging", "aging"), 1303: ("Biochemistry", "biochemistry"), 1304: ("Biophysics", "biophysics"),
    1305: ("Biotechnology", "biotechnology"), 1306: ("Cancer Research", "cancer"), 1307: ("Cell Biology", "cell"),
    1308: ("Clinical Biochemistry", "clinical_biochemistry"), 1309: ("Developmental Biology", "developmental"),
    1310: ("Endocrinology", "endocrinology"), 1311: ("Genetics", "genetics"), 1312: ("Molecular Biology", "molecular"),
    1313: ("Molecular Medicine", "molecular_medicine"), 1314: ("Physiology", "physiology"),
    1315: ("Structural Biology", "structural"),
    1402: ("Accounting", "accounting"), 1403: ("Business and International Management", "international"),
    1404: ("Management Information Systems", "information_systems"),
    1405: ("Management of Technology and Innovation", "innovation"), 1406: ("Marketing", "marketing"),
    1407: ("Organizational Behavior and Human Resource Management", "organizations"),
    1408: ("Strategy and Management", "strategy"), 1409: ("Tourism, Leisure and Hospitality Management", "tourism"),
    1410: ("Industrial relations", "industrial_relations"),
    1502: ("Bioengineering", "bioengineering"), 1503: ("Catalysis", "catalysis"),
    1504: ("Chemical Health and Safety", "chemical_safety"), 1506: ("Filtration and Separation", "separation"),
    1507: ("Fluid Flow and Transfer Processes", "transport_phenomena"),
    1508: ("Process Chemistry and Technology", "process"),
    1602: ("Analytical Chemistry", "analytical"), 1603: ("Electrochemistry", "electrochemistry"),
    1604: ("Inorganic Chemistry", "inorganic"), 1605: ("Organic Chemistry", "organic"),
    1606: ("Physical and Theoretical Chemistry", "physical"), 1607: ("Spectroscopy", "spectroscopy"),
    1702: ("Artificial Intelligence", "artificial_intelligence"), 1703: ("Computational Theory and Mathematics", "theory"),
    1704: ("Computer Graphics and Computer-Aided Design", "graphics"),
    1705: ("Computer Networks and Communications", "networks"), 1706: ("Computer Science Applications", "applications"),
    1707: ("Computer Vision and Pattern Recognition", "pattern_recognition"),
    1708: ("Hardware and Architecture", "hardware"), 1709: ("Human-Computer Interaction", "human_interaction"),
    1710: ("Information Systems", "information_systems"), 1711: ("Signal Processing", "signal_processing"),
    1712: ("Software", "software"),
    1800: ("General Decision Sciences", "general"), 1802: ("Information Systems and Management", "information_systems"),
    1803: ("Management Science and Operations Research", "operations_research"),
    1804: ("Statistics, Probability and Uncertainty", "statistics"),
    1902: ("Atmospheric Science", "atmospheric"), 1904: ("Earth-Surface Processes", "surface_processes"),
    1906: ("Geochemistry and Petrology", "geochemistry_petrology"), 1907: ("Geology", "geology"),
    1908: ("Geophysics", "geophysics"), 1910: ("Oceanography", "oceanography"), 1911: ("Paleontology", "paleontology"),
    1912: ("Space and Planetary Science", "space"),
    2000: ("General Economics, Econometrics and Finance", "general"),
    2002: ("Economics and Econometrics", "econometrics"), 2003: ("Finance", "finance"),
    2100: ("General Energy", "general"), 2102: ("Energy Engineering and Power Technology", "power"),
    2103: ("Fuel Technology", "fuels"), 2104: ("Nuclear Energy and Engineering", "nuclear"),
    2105: ("Renewable Energy, Sustainability and the Environment", "renewables"),
    2200: ("General Engineering", "general"), 2202: ("Aerospace Engineering", "aerospace"),
    2203: ("Automotive Engineering", "automotive"), 2204: ("Biomedical Engineering", "biomedical"),
    2205: ("Civil and Structural Engineering", "civil"), 2206: ("Computational Mechanics", "computational_mechanics"),
    2207: ("Control and Systems Engineering", "control_systems"),
    2208: ("Electrical and Electronic Engineering", "electrical"),
    2209: ("Industrial and Manufacturing Engineering", "industrial"), 2210: ("Mechanical Engineering", "mechanical"),
    2211: ("Mechanics of Materials", "materials_mechanics"), 2212: ("Ocean Engineering", "ocean"),
    2213: ("Safety, Risk, Reliability and Quality", "safety_reliability"), 2214: ("Media Technology", "media"),
    2215: ("Building and Construction", "construction"), 2216: ("Architecture", "architecture"),
    2302: ("Ecological Modeling", "ecological_modeling"), 2303: ("Ecology", "ecology"),
    2304: ("Environmental Chemistry", "chemistry"), 2305: ("Environmental Engineering", "engineering"),
    2306: ("Global and Planetary Change", "global_change"), 2307: ("Health, Toxicology and Mutagenesis", "health"),
    2308: ("Management, Monitoring, Policy and Law", "governance"),
    2309: ("Nature and Landscape Conservation", "conservation"), 2310: ("Pollution", "pollution"),
    2311: ("Waste Management and Disposal", "waste"), 2312: ("Water Science and Technology", "water"),
    2402: ("Applied Microbiology and Biotechnology", "biotechnology"), 2403: ("Immunology", "immunology"),
    2404: ("Microbiology", "microbiology"), 2405: ("Parasitology", "parasitology"), 2406: ("Virology", "virology"),
    2500: ("General Materials Science", "general"), 2502: ("Biomaterials", "biomaterials"),
    2503: ("Ceramics and Composites", "ceramics_composites"),
    2504: ("Electronic, Optical and Magnetic Materials", "functional"), 2505: ("Materials Chemistry", "chemistry"),
    2506: ("Metals and Alloys", "metals"), 2507: ("Polymers and Plastics", "polymers"),
    2508: ("Surfaces, Coatings and Films", "surfaces"),
    2602: ("Algebra and Number Theory", "algebra"), 2604: ("Applied Mathematics", "applied"),
    2605: ("Computational Mathematics", "computational"),
    2607: ("Discrete Mathematics and Combinatorics", "discrete"), 2608: ("Geometry and Topology", "geometry_topology"),
    2610: ("Mathematical Physics", "physics"), 2611: ("Modeling and Simulation", "modeling"),
    2612: ("Numerical Analysis", "numerical_analysis"), 2613: ("Statistics and Probability", "statistics"),
    2614: ("Theoretical Computer Science", "computation"),
    2702: ("Anatomy", "anatomy"), 2703: ("Anesthesiology and Pain Medicine", "anesthesiology"),
    2704: ("Biochemistry (medical)", "biochemistry"), 2705: ("Cardiology and Cardiovascular Medicine", "cardiology"),
    2706: ("Critical Care and Intensive Care Medicine", "critical_care"),
    2707: ("Complementary and alternative medicine", "complementary_alternative"), 2708: ("Dermatology", "dermatology"),
    2711: ("Emergency Medicine", "emergency"), 2712: ("Endocrinology, Diabetes and Metabolism", "endocrinology"),
    2713: ("Epidemiology", "epidemiology"), 2714: ("Family Practice", "family_practice"),
    2715: ("Gastroenterology", "gastroenterology"), 2716: ("Genetics (clinical)", "genetics"),
    2717: ("Geriatrics and Gerontology", "gerontology"), 2718: ("Health Informatics", "informatics"),
    2720: ("Hematology", "hematology"), 2721: ("Hepatology", "hepatology"), 2723: ("Immunology and Allergy", "immunology"),
    2724: ("Internal Medicine", "internal"), 2725: ("Infectious Diseases", "infectious_diseases"),
    2726: ("Microbiology (medical)", "microbiology"), 2727: ("Nephrology", "nephrology"),
    2728: ("Clinical Neurology", "neurology"), 2729: ("Obstetrics and Gynecology", "obstetrics_gynecology"),
    2730: ("Oncology", "oncology"), 2731: ("Ophthalmology", "ophthalmology"),
    2732: ("Orthopedics and Sports Medicine", "orthopedics"), 2733: ("Otorhinolaryngology", "otorhinolaryngology"),
    2734: ("Pathology and Forensic Medicine", "pathology"),
    2735: ("Pediatrics, Perinatology and Child Health", "pediatrics"), 2736: ("Pharmacology (medical)", "pharmacology"),
    2737: ("Physiology (medical)", "physiology"), 2738: ("Psychiatry and Mental health", "mental_health"),
    2739: ("Public Health, Environmental and Occupational Health", "public_health"),
    2740: ("Pulmonary and Respiratory Medicine", "respiratory"),
    2741: ("Radiology, Nuclear Medicine and Imaging", "radiology"), 2742: ("Rehabilitation", "rehabilitation"),
    2743: ("Reproductive Medicine", "reproductive"), 2745: ("Rheumatology", "rheumatology"), 2746: ("Surgery", "surgery"),
    2747: ("Transplantation", "transplantation"), 2748: ("Urology", "urology"),
    2802: ("Behavioral Neuroscience", "behavioral"), 2803: ("Biological Psychiatry", "psychiatry"),
    2804: ("Cellular and Molecular Neuroscience", "cellular_molecular"), 2805: ("Cognitive Neuroscience", "cognitive"),
    2806: ("Developmental Neuroscience", "developmental"), 2807: ("Endocrine and Autonomic Systems", "endocrine_autonomic"),
    2808: ("Neurology", "neurology"), 2809: ("Sensory Systems", "sensory"),
    2910: ("Issues, ethics and legal aspects", "ethics_law"), 2911: ("Leadership and Management", "management"),
    2916: ("Nutrition and Dietetics", "nutrition"), 2922: ("Research and Theory", "research"),
    3002: ("Drug Discovery", "drug_discovery"), 3003: ("Pharmaceutical Science", "general"),
    3004: ("Pharmacology", "pharmacology"), 3005: ("Toxicology", "toxicology"),
    3102: ("Acoustics and Ultrasonics", "acoustics"), 3103: ("Astronomy and Astrophysics", "astronomy"),
    3104: ("Condensed Matter Physics", "condensed_matter"), 3105: ("Instrumentation", "instrumentation"),
    3106: ("Nuclear and High Energy Physics", "nuclear_particle"),
    3107: ("Atomic and Molecular Physics, and Optics", "atomic_optics"), 3108: ("Radiation", "radiation"),
    3109: ("Statistical and Nonlinear Physics", "statistical_nonlinear"),
    3200: ("General Psychology", "general"), 3202: ("Applied Psychology", "applied"),
    3203: ("Clinical Psychology", "clinical"),
    3204: ("Developmental and Educational Psychology", "developmental_educational"),
    3205: ("Experimental and Cognitive Psychology", "experimental_cognitive"),
    3206: ("Neuropsychology and Physiological Psychology", "physiological"), 3207: ("Social Psychology", "social"),
    3300: ("General Social Sciences", "general"), 3302: ("Archeology", "archeology"), 3303: ("Development", "development"),
    3304: ("Education", "education"), 3305: ("Geography, Planning and Development", "geography"),
    3306: ("Health", "health"), 3307: ("Human Factors and Ergonomics", "ergonomics"), 3308: ("Law", "law"),
    3309: ("Library and Information Sciences", "information"), 3310: ("Linguistics and Language", "linguistics"),
    3311: ("Safety Research", "safety"), 3312: ("Sociology and Political Science", "sociology_politics"),
    3313: ("Transportation", "transportation"), 3314: ("Anthropology", "anthropology"),
    3315: ("Communication", "communication"), 3316: ("Cultural Studies", "culture"), 3317: ("Demography", "demography"),
    3318: ("Gender Studies", "gender"), 3319: ("Life-span and Life-course Studies", "life_course"),
    3320: ("Political Science and International Relations", "politics"),
    3321: ("Public Administration", "public_administration"), 3322: ("Urban Studies", "urban"),
    3402: ("Equine", "equine"), 3404: ("Small Animals", "small_animals"),
    3500: ("General Dentistry", "general"), 3504: ("Oral Surgery", "oral_surgery"), 3505: ("Orthodontics", "orthodontics"),
    3506: ("Periodontics", "periodontics"),
    3600: ("General Health Professions", "general"), 3603: ("Complementary and Manual Therapy", "complementary_manual"),
    3604: ("Emergency Medical Services", "emergency_services"),
    3605: ("Health Information Management", "information_management"),
    3607: ("Medical Laboratory Technology", "laboratory"), 3608: ("Medical Terminology", "terminology"),
    3609: ("Occupational Therapy", "occupational_therapy"), 3611: ("Pharmacy", "pharmacy"),
    3612: ("Physical Therapy, Sports Therapy and Rehabilitation", "physical_therapy"),
    3614: ("Radiological and Ultrasound Technology", "imaging"), 3616: ("Speech and Hearing", "speech_hearing"),
}
CUSTOM_FIELD_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)?$")
CUSTOM_FIELD_MAX = 32

# Kinds by the work's own type: OpenAlex's work types and the CSL types doi.org returns.
STUDY_TYPES = {"article", "review", "preprint", "conference-paper", "book-chapter", "book", "dissertation"}
OPINION_TYPES = {"editorial", "erratum", "letter", "peer-review", "retraction"}
DOCUMENTATION_TYPES = {"reference-entry", "standard"}
CSL_STUDY_TYPES = {"article", "article-journal", "paper-conference", "chapter", "book", "thesis", "posted-content"}
CSL_OPINION_TYPES = {"article-magazine", "article-newspaper", "interview", "post", "post-weblog", "review",
                     "review-book", "speech"}
CSL_DOCUMENTATION_TYPES = {"entry", "entry-dictionary", "entry-encyclopedia", "standard"}
OPINION_TITLE_RE = re.compile(r"^(book review|comment|commentary|correction|corrigendum|editorial|erratum|"
                              r"expression of concern|letter|opinion|reply|response|retraction)\s*:", re.I)
# schema.org types a web page uses to declare itself an article, or documentation.
ARTICLE_LD_TYPES = {"Article", "NewsArticle", "BlogPosting", "Report", "AnalysisNewsArticle", "BackgroundNewsArticle",
                    "OpinionNewsArticle", "ReportageNewsArticle", "ReviewNewsArticle", "LiveBlogPosting"}
DOC_LD_TYPES = {"TechArticle", "APIReference"}
DATE_META = ("article:published_time", "datepublished", "citation_publication_date", "date", "pubdate", "publishdate",
             "publish-date", "dc.date", "dc.date.issued", "dcterms.issued", "dcterms.date", "parsely-pub-date",
             "sailthru.date")
DOI_META = ("citation_doi", "prism.doi", "bepress_citation_doi", "dc.identifier", "dc.identifier.doi")
TRACKING_PARAM_RE = re.compile(r"^(?:utm_.*|fbclid|gclid|mc_cid|mc_eid)$", re.I)
PAGE_MAX = 25 * 1024 * 1024
# Titles of bot checks served instead of the work.
NOT_WORK_TITLE_RE = re.compile(
    r"captcha|^(?:just a moment|checking your browser|attention required|access denied|access to this page has been "
    r"denied|making sure you're not a bot|client challenge|verifying you are human|verify you are human|are you a "
    r"robot|one more step|pardon our interruption|request rejected|bot verification|human verification|ddos-guard)\b",
    re.I)
DOI_IN_TEXT_RE = re.compile(r"(10\.\d{4,9}/[^\s\"'<>]+)")
ARXIV_NEW_RE = re.compile(r"^(\d{4}\.\d{4,5})(?:v(\d+))?$")
ARXIV_OLD_RE = re.compile(r"^([a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v(\d+))?$")
ARXIV_DOI_RE = re.compile(r"^10\.48550/arxiv\.(.+)$", re.I)
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
OPENALEX_ID_RE = re.compile(r"^[Ww](\d{4,})$")
PMCID_RE = re.compile(r"^(?:pmcid:\s*)?PMC(\d+)$", re.I)
PMID_RE = re.compile(r"^pmid:\s*(\d+)$", re.I)
FILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)


class StudyError(Exception):
    """A user-facing failure: bad input, a missing record or field, a block, or an unsafe output path. temporary is
    True when the same request is worth sending again later."""

    temporary = False


class Refused(StudyError):
    """A server's refusal, HTTP 403, 429 or 503, with the seconds its Retry-After header gives, when it gives them.
    HTTP 429 and 503 ask for a later request; a site's HTTP 403 mostly stands."""

    def __init__(self, message: str, code: int, retry_after: Optional[float] = None):
        super().__init__(message)
        self.code, self.retry_after, self.temporary = code, retry_after, code in (429, 503)
        _refusals[0] += 1  # the pause between saves widens after a save that met one
        _refusals[1] = max(_refusals[1], retry_after or 0.0)


def json_text(value) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- identifiers


def _arxiv(text: str) -> Optional[dict]:
    for regex in (ARXIV_NEW_RE, ARXIV_OLD_RE):
        match = regex.match(text)
        if match:
            return {"type": "arxiv", "value": match.group(1),
                    "version": int(match.group(2)) if match.group(2) else None}
    return None


# The paths by which arXiv, OpenAlex, PubMed, PubMed Central and Europe PMC address a work; a scholarly host's other
# pages are web pages.
WORK_PATH_RE = re.compile(r"^/(?:(?:abs|pdf|html|works|pmc|pubmed|articles?|abstract)(?:/|$)|[Ww]\d|\d)", re.I)


def parse_identifier(value: str) -> dict:
    """Read a scholarly ID, bare, prefixed or as a URL, or a web article's address, into {type, value, version}."""
    text = value.strip()
    if text.lower().startswith("arxiv:"):
        found = _arxiv(text[6:].strip())
        if found:
            return found
        raise StudyError("Not an arXiv ID: {0!r}".format(value))
    if text.lower().startswith("doi:"):
        text = text[4:].strip()
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme in ("http", "https"):
        host = (parsed.hostname or "").lower()
        host = host[4:] if host.startswith("www.") else host
        path = urllib.parse.unquote(parsed.path)
        if host in ("arxiv.org", "export.arxiv.org"):
            match = re.match(r"^/(?:abs|pdf|html)/(.+?)(?:\.pdf)?/?$", path)
            found = _arxiv(match.group(1)) if match else None
            if found:
                return found
        elif host in ("doi.org", "dx.doi.org"):
            text = path.lstrip("/")
        elif host in ("openalex.org", "api.openalex.org"):
            match = re.match(r"^/(?:works/)?([Ww]\d{4,})/?$", path)
            if match:
                return {"type": "openalex", "value": match.group(1).upper(), "version": None}
        elif host in ("ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov", "europepmc.org"):
            match = re.search(r"/(?:pmc/)?articles/(?:pmc/)?(PMC\d+)/?$", path, re.I)
            if match:
                return {"type": "pmcid", "value": match.group(1).upper(), "version": None}
        elif host == "pubmed.ncbi.nlm.nih.gov":
            match = re.match(r"^/(\d+)/?$", path)
            if match:
                return {"type": "pmid", "value": match.group(1), "version": None}
        else:
            normalize_url(text)
            return {"type": "web", "value": text, "version": None}
        if host not in ("doi.org", "dx.doi.org") and not WORK_PATH_RE.match(path):
            # A page of a scholarly host that names no work, such as NCBI's Bookshelf or arXiv's help, is a web
            # page; an address shaped like a work's whose ID cannot be read is refused below, as a typo would be.
            normalize_url(text)
            return {"type": "web", "value": text, "version": None}
    match = ARXIV_DOI_RE.match(text)
    if match and _arxiv(match.group(1)):
        return _arxiv(match.group(1))
    found = _arxiv(text)
    if found:
        return found
    if DOI_RE.match(text):
        return {"type": "doi", "value": text.lower(), "version": None}
    match = OPENALEX_ID_RE.match(text)
    if match:
        return {"type": "openalex", "value": "W" + match.group(1), "version": None}
    match = PMCID_RE.match(text)
    if match:
        return {"type": "pmcid", "value": "PMC" + match.group(1), "version": None}
    match = PMID_RE.match(text)
    if match:
        return {"type": "pmid", "value": match.group(1), "version": None}
    raise StudyError("Could not read an arXiv ID, DOI, OpenAlex, PMC or PubMed ID from: {0!r}".format(value))


def doi_slug(doi: str) -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", doi.lower().replace("/", "_")).strip("-")
    if len(slug) > 64:
        slug = slug[:55].rstrip("-._") + "-" + sha256_bytes(doi.lower().encode("utf-8"))[:8]
    return slug


def normalize_url(url: str) -> str:
    """Return a web address in the one form its ID is taken from: https, host without www., no fragment or tracking."""
    parsed = urllib.parse.urlsplit(url.strip())
    try:
        port = parsed.port
    except ValueError:
        port = -1
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname or port == -1:
        raise StudyError("Not a web address: {0!r}".format(url))
    host = parsed.hostname.lower()
    host = host[4:] if host.startswith("www.") else host
    netloc = host if port in (None, 80, 443) else "{0}:{1}".format(host, port)
    path = parsed.path or "/"
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    query = urllib.parse.urlencode(sorted((k, v) for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
                                          if not TRACKING_PARAM_RE.match(k)))
    return urllib.parse.urlunsplit(("https", netloc, path, query, ""))


def web_id(url: str) -> str:
    normalized = normalize_url(url)
    host = urllib.parse.urlsplit(normalized).hostname or ""
    host_slug = re.sub(r"[^a-z0-9]+", "-", host).strip("-")[:40].strip("-")
    return "{0}-{1}".format(host_slug, sha256_bytes(normalized.encode("utf-8"))[:12])


def page_url(declared: str, served: str, choice: Optional[str] = None) -> tuple:
    """Return (the address that names a web page, why the one the page declares is not used or ""). A page declares its
    address in its canonical link or og:url, which a site can fill in wrongly, with a placeholder or the same address on
    every page, so a declared address is used only on the host the page was served from, ignoring www., and never when it
    is the site's front page and the served page is not. choice, from --page-address, settles it instead: "declared" or
    "served"."""
    if urllib.parse.urlsplit(declared).scheme not in ("http", "https"):
        return served, ""
    try:
        named, own = (urllib.parse.urlsplit(normalize_url(url)) for url in (declared, served))
    except StudyError:
        return served, "it is not a web address"
    if named == own or choice == "declared":
        return declared, ""
    if choice == "served":
        return served, "--page-address served was given"
    if named.netloc != own.netloc:
        return served, "it is on another host"
    if named.path == "/" and not named.query and own.path != "/":
        return served, "it is the site's front page"
    return declared, ""


def downloaded_addresses(source: str) -> list:
    """The web addresses a file's source says it was downloaded from."""
    return [part[len("downloaded from "):] for part in source.split(", ") if part.startswith("downloaded from ")]


def source_address(source: str) -> str:
    """The web address a stored page's source names, or "" for a page copied from a file without one."""
    address = source.split(", copied from ", 1)[0]
    address = address[len("downloaded from "):] if address.startswith("downloaded from ") else address
    return address if urllib.parse.urlsplit(address).scheme in ("http", "https") else ""


def primary_id(ids: dict) -> tuple:
    """Return (kind, folder ID): a DOI that is not arXiv's first, then the arXiv ID, the OpenAlex work ID, the web address."""
    if ids.get("doi"):
        return "doi", doi_slug(ids["doi"])
    if ids.get("arxiv"):
        return "arxiv", ids["arxiv"].replace("/", "_")
    if ids.get("openalex"):
        return "openalex", ids["openalex"]
    if ids.get("url"):
        return "web", web_id(ids["url"])
    raise StudyError("The work has no DOI, arXiv ID, OpenAlex ID or web address.")


def id_keys(ids: dict) -> set:
    return {"{0}:{1}".format(kind, ids[kind].lower()) for kind in ID_KINDS if ids.get(kind)}


# --------------------------------------------------------------------------- names


def sanitize_title(title: str, max_len: int = 60) -> str:
    """Slugify like yt_transcript.py: NFKD, ASCII only, no apostrophes, lowercase, hyphen runs, word-boundary cap."""
    ascii_text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii").replace("'", "")
    slug = _SLUG_RE.sub("-", ascii_text.lower()).strip("-")
    if len(slug) > max_len:
        cut = slug[:max_len]
        slug = cut.rsplit("-", 1)[0] if "-" in cut else cut
    return slug


def subfield_folder(key: int) -> str:
    """Return <main subject>/<sub topic> for an OpenAlex subfield ID."""
    return "{0}/{1}".format(FIELD_SUBJECTS[key // 100], SUBFIELD_TOPICS[key][1])


SUBFIELD_BY_NAME = {name: key for key, (name, _) in SUBFIELD_TOPICS.items()}
SUBFIELD_BY_SLUG = {sanitize_title(name, max_len=200): key for key, (name, _) in SUBFIELD_TOPICS.items()}
FOLDER_SUBFIELDS = {}
for _key in sorted(SUBFIELD_TOPICS):
    FOLDER_SUBFIELDS.setdefault(subfield_folder(_key), _key)


def resolve_field(custom: Optional[str], openalex: Optional[dict], web: bool = False) -> tuple:
    """Return (folder, field name, subfield name, source) from --field or OpenAlex's primary topic's subfield."""
    if custom is not None:
        key = SUBFIELD_BY_SLUG.get(custom, FOLDER_SUBFIELDS.get(custom))
        if key is not None:
            return subfield_folder(key), OPENALEX_FIELDS[key // 100], SUBFIELD_TOPICS[key][0], "custom"
        parts = custom.split("/")
        if len(parts) != 2 or any(len(p) > CUSTOM_FIELD_MAX or not CUSTOM_FIELD_RE.match(p) for p in parts):
            raise StudyError("--field must be <main subject>/<sub topic>, each one or two lowercase ASCII words of "
                             "letters and digits joined by '_' and at most {0} characters, or an OpenAlex subfield's "
                             "slug: {1!r}".format(CUSTOM_FIELD_MAX, custom))
        return custom, parts[0], parts[1], "custom"
    subfield = (((openalex or {}).get("primary_topic") or {}).get("subfield") or {})
    name = (subfield.get("display_name") or "").strip()
    number = str(subfield.get("id") or "").rstrip("/").rsplit("/", 1)[-1]
    key = int(number) if number.isdigit() and int(number) in SUBFIELD_TOPICS else SUBFIELD_BY_NAME.get(name)
    if key is None and not name:
        raise StudyError("{0} no field; pass --field <main subject>/<sub topic>.".format(
            "A web article carries" if web else "OpenAlex gives this study"))
    if key is None:
        raise StudyError("OpenAlex's subfield {0!r} has no folder; add its reduction to SUBFIELD_TOPICS, or pass "
                         "--field.".format(name))
    return subfield_folder(key), OPENALEX_FIELDS[key // 100], SUBFIELD_TOPICS[key][0], "openalex"


def resolve_kind(title: str, ids: dict, openalex: Optional[dict], csl: Optional[dict]) -> tuple:
    """Return (kind, basis) for a scholarly work from its arXiv ID, its title's prefix or its recorded type."""
    if ids.get("arxiv"):
        return "study", "arXiv paper"
    match = OPINION_TITLE_RE.match(title or "")
    if match:
        return "opinion", "title prefix {0}".format(title[:match.end(1)])
    work_type = ((openalex or {}).get("type") or "").strip()
    csl_type = ((csl or {}).get("type") or "").strip() if not openalex else ""
    for value, kinds, label in ((work_type, (STUDY_TYPES, OPINION_TYPES, DOCUMENTATION_TYPES), "OpenAlex"),
                                (csl_type, (CSL_STUDY_TYPES, CSL_OPINION_TYPES, CSL_DOCUMENTATION_TYPES), "doi.org")):
        for kind, types in zip(("study", "opinion", "documentation"), kinds):
            if value in types:
                return kind, "{0} type {1}".format(label, value)
    raise StudyError("The work's type ({0}) does not tell a study from an opinion or documentation; pass --kind "
                     "study, opinion or documentation.".format(work_type or csl_type or "none"))


def csl_text(value) -> str:
    """Read a CSL text value, which may be a string or a list of strings."""
    if isinstance(value, list):
        value = value[0] if value else ""
    return re.sub(r"\s+", " ", str(value or "")).strip()


def csl_date(record: dict) -> str:
    parts = (((record.get("issued") or {}).get("date-parts") or [[]]) or [[]])[0] or []
    parts = [p for p in parts if isinstance(p, int)]
    return "-".join([str(parts[0])] + ["{0:02d}".format(p) for p in parts[1:3]]) if parts else ""


def csl_authors(record: dict) -> list:
    return [" ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("literal", "")
            for a in record.get("author") or []]


NAME_MAX_WORDS = 5
NAME_FILLER = frozenset("a an the of for and or in on at to from by with via into onto as about toward towards through "
                        "within its their our your my his her is are was were be been being do does did this that "
                        "these those".split())
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+){0,%d}$" % (NAME_MAX_WORDS - 1))
TITLE_SEGMENT_RE = re.compile(r"\s+[|\u2013\u2014-]\s+|\s+::\s+")
HOST_PARTS = frozenset("www com org net io dev edu gov co uk ac app ai".split())


def ascii_words(text: str) -> list:
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").replace("'", "")
    return re.findall(r"[a-z0-9]+", ascii_text.lower())


def site_words(venue: str, url: str) -> set:
    """The words that name a web page's site: its venue's and its host's, without www or the domain endings."""
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    return set(ascii_words(venue)) | {w for w in re.split(r"[.-]", host) if w and w not in HOST_PARTS}


def main_title(title: str, site: Optional[set] = None) -> str:
    """A title without its subtitle after ': ', keeping a notice prefix such as Correction: with the title it
    introduces; a web page's title also loses the segments, split at ' | ' or a spaced dash, that only name its site."""
    title = re.sub(r"\s+", " ", title or "").strip()
    if site:
        parts = [p.strip() for p in TITLE_SEGMENT_RE.split(title) if p.strip()]
        kept = [p for p in parts if not set(ascii_words(p)) <= site]
        title = (kept or parts or [title])[0]
    notice = OPINION_TITLE_RE.match(title)
    if notice:
        return title[:notice.end(1)] + " " + main_title(title[notice.end():])
    return re.split(r":\s", title, maxsplit=1)[0]


def title_name(title: str, site: Optional[set] = None) -> str:
    """The folder name a title gives: its main title's ASCII words, lowercase, without filler words or a word that
    repeats the word just before it in the title, as in libkrun/libkrun, joined by -."""
    words, previous = [], None
    for word in ascii_words(main_title(title, site)):
        if word != previous and word not in NAME_FILLER:
            words.append(word)
        previous = word
    return "-".join(words)


def store_names(root: Path) -> set:
    """Every work folder name in the store, in every tree."""
    return {folder.name for tree in TREES.values() for folder in work_folders(root / tree)}


def work_folder_name(title: str, site: Optional[set], taken: set, given: Optional[str] = None) -> tuple:
    """Return (folder name, basis): the name --name gives, else the one the title gives. A name past NAME_MAX_WORDS
    words, one without words, or one another work's folder has is refused, asking for --name."""
    if given is not None:
        if not NAME_RE.match(given):
            raise StudyError("--name must be 1 to {0} words of lowercase ASCII letters and digits joined by -: {1!r}"
                             .format(NAME_MAX_WORDS, given))
        if given in taken:
            raise StudyError("Another work's folder is already named {0}; choose another --name.".format(given))
        return given, "given"
    name = title_name(title, site)
    hint = ("give --name with at most {0} words that name the work by meaning, true to it and unlike any other "
            "work's folder".format(NAME_MAX_WORDS))
    if not name:
        raise StudyError("The title {0!r} gives no folder name in ASCII words; {1}.".format(title, hint))
    if len(name.split("-")) > NAME_MAX_WORDS:
        raise StudyError("The title gives the folder name {0}, {1} words, more than {2}; {3}.".format(
            name, len(name.split("-")), NAME_MAX_WORDS, hint))
    if name in taken:
        raise StudyError("Another work's folder is already named {0}; {1}.".format(name, hint))
    return name, "title"


# --------------------------------------------------------------------------- network


_last_arxiv = [0.0]  # when the last request to any arXiv address ended
_stopped = {}  # each service that refused a request, and why no later request goes to it in this process
_on_refusal = [None]  # called with (service, HTTP code) at a refusal, so a caller such as the queue can keep it
_arxiv_cache = {}  # prefetched API answers by arXiv ID, for this process
_store = [None, True]  # the store whose SERVICES_FILE this process keeps to, and whether its requests are paced by it
_last_core = [0.0, "api.core.ac.uk"]  # when an API was last asked, and its name in SERVICES_FILE
_last_s2 = [0.0, "api.semanticscholar.org"]
_last_crossref = [0.0, "api.crossref.org"]
_last_openalex = [0.0, "api.openalex.org"]
_last_openaire = [0.0, "api.openaire.eu"]
_last_pubmed = [0.0, "eutils.ncbi.nlm.nih.gov"]
_keys = {"folder": None, "read": {}}
_pace_lock, _arxiv_lock, _crossref_lock = threading.Lock(), threading.Lock(), threading.Lock()
_core_cache, _s2_cache, _openaire_cache = {}, {}, {}  # prefetched answers by lowercase DOI, for this process


def _blocked(err: OSError) -> bool:
    return getattr(err, "winerror", None) == 10013 or getattr(err, "errno", None) == 13


def http_get(url: str, label: str, accept: Optional[str] = None, timeout: float = 60) -> Optional[bytes]:
    """GET a URL and return its bytes, None on HTTP 404, or raise StudyError without echoing the URL."""
    answer = _request(url, label, accept, timeout=timeout)
    return None if answer is None else answer[0]


def fetch_page(url: str, timeout: float = 60) -> tuple:
    """GET a web article and return (bytes, the address it was served from, the charset its headers declare)."""
    label = urllib.parse.urlsplit(url).hostname or "the site"
    answer = _request(url, label, PAGE_ACCEPT, PAGE_MAX, timeout=timeout)
    if answer is None:
        raise StudyError("{0} has no page at that address (HTTP 404).".format(label))
    if len(answer[0]) > PAGE_MAX:
        raise StudyError("The page from {0} is larger than {1} MB.".format(label, PAGE_MAX // (1024 * 1024)))
    return answer


def ascii_address(url: str) -> str:
    """The address an HTTP request line can carry: a host outside ASCII as IDNA and any other character outside ASCII
    percent-encoded as UTF-8, as for an address copied from a page or a search result."""
    if url.isascii():
        return url
    parts = urllib.parse.urlsplit(url)
    try:
        host = (parts.hostname or "").encode("idna").decode("ascii")
        port = parts.port
    except (UnicodeError, ValueError):
        raise StudyError("The address's host or port cannot be read: {0!r}".format(parts.netloc))
    def quote(value: str) -> str:
        return urllib.parse.quote(value, safe="/%:@!$&'()*+,;=-._~?#[]")
    return urllib.parse.urlunsplit((parts.scheme, host + (":{0}".format(port) if port else ""), quote(parts.path),
                                    quote(parts.query), quote(parts.fragment)))


def service_of(url: str) -> str:
    """The service an address belongs to, so that another host of the same one is never a way around its refusal: arXiv
    whichever host or DOI names it, Google whichever country or product, else the registered domain name."""
    if is_arxiv_address(url):
        return "arxiv.org"
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower().rstrip(".")
    labels = host.split(".")
    if len(labels) < 3 or re.fullmatch(r"[\d.]+", host) or ":" in host:
        name = host
    else:
        name = ".".join(labels[-3:] if len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL else labels[-2:])
    return "google" if name.startswith("google.") or name == "googleusercontent.com" else name


def stop_service(url: str, code: int) -> None:
    """Keep that the service behind url refused a request, so check_service lets no later one through."""
    service = service_of(url)
    if service not in _stopped:
        _stopped[service] = "{0} refused an earlier request in this run (HTTP {1}), so no further request was sent to {0}".format(
            "arXiv" if service == "arxiv.org" else service, code)
        if _on_refusal[0]:
            _on_refusal[0](service, code)


def check_service(url: str, known: bool = False) -> None:
    """Raise before a request to a service that refused an earlier one, in this process or, by the store's record, in a
    queue on the same store. With known, what this process knows is enough."""
    service = service_of(url)
    if not known and service not in _stopped and _store[0] is not None:
        why = refusal_of(_store[0], service)
        if why:
            _stopped[service] = why
    why = _stopped.get(service)
    if why:
        refusal = StudyError(why + ("." if why.endswith("allows it") else "; wait hours before one new request."))
        refusal.temporary = True
        raise refusal


@contextlib.contextmanager
def locked(path: Path, busy: str, wait: Optional[float] = None):
    """Hold the operating system's lock on a file for a whole step. It ends with the process, so a stopped one never
    leaves it held. Without wait, say busy once and wait for the holder to end; with it, raise busy after so many
    seconds."""
    if _is_link(path):
        raise StudyError("The lock file must not be a link: {0}".format(path))
    handle, told = os.open(os.fspath(path), os.O_RDWR | os.O_CREAT, 0o666), False
    deadline = None if wait is None else time.monotonic() + wait
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if deadline is not None and time.monotonic() > deadline:
                    raise StudyError(busy)
                if deadline is None and not told:
                    print(busy, file=sys.stderr, flush=True)
                    told = True
                time.sleep(0.05)
        yield
    finally:
        os.close(handle)  # closing the handle drops the lock


def opened_store(root: Path) -> Path:
    """The store's folder, made when there is none yet, for a command that keeps a lock or a record in it."""
    root = Path(root)
    check_store(root)
    root.mkdir(parents=True, exist_ok=True)
    return root


@contextlib.contextmanager
def services(root: Path):
    """The store's SERVICES_FILE as {service: entry}, read and written back under a lock; see service_entry."""
    root = opened_store(root)
    path = root / SERVICES_FILE
    with locked(root / (SERVICES_FILE + ".lock"), "{0} is held by another command.".format(path), 30.0):
        try:
            entries = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            known = isinstance(entries, dict) and all(isinstance(entry, dict) for entry in entries.values())
        except ValueError:
            known = False
        if not known:  # a refusal could be lost in it, so no request goes on without it
            raise StudyError("{0} is not the record of services this script wrote; restore it, or remove it once no "
                             "service it could name is stopped.".format(path))
        before = json_text(entries)
        yield entries
        if json_text(entries) != before:
            _write(path, json_text(entries).encode("utf-8"))


def service_entry(entries: dict, name: str) -> dict:
    """A service's entry: the owner's interval or None, the time its next request may start, and its refusals."""
    return entries.setdefault(name, {"interval": None, "last": None, "next_at": 0.0, "refused": None, "refusals": []})


def read_services(root: Path) -> dict:
    """The store's services as they stand, without making anything."""
    if not (Path(root) / SERVICES_FILE).is_file():
        return {}
    with services(root) as entries:
        return entries


def refusal_of(root: Path, name: str) -> str:
    """Why no request goes to a service now, as the store records it, or ""."""
    stop = (read_services(root).get(name) or {}).get("refused")
    return stopped_why(name, stop) if stop else ""


def stopped_why(name: str, stop: dict) -> str:
    return "{0} refused a request at {1} ({2}), so no request goes to it until the owner allows it".format(
        name, stop["when"], stop["sign"])


def take_turn(root: Path, name: str, shortest: float, longest: Optional[float] = None,
              told: Optional[Callable] = None) -> None:
    """Wait for a service's next free time in the store's record and take it; the turn after it starts at random from
    shortest to longest seconds later. A turn is taken only as it starts: of several commands that waited for one time,
    one goes and the others wait again. A service that refused a request, before or during a wait, gives no turn: that
    raises as check_service does. told is given the seconds before each wait. A clock set back never makes a wait longer
    than longest."""
    longest, address = shortest if longest is None else longest, "https://{0}/".format(name)
    while True:
        with services(root) as entries:
            stop = (entries.get(service_of(address)) or {}).get("refused")
            if stop:
                _stopped[service_of(address)] = stopped_why(service_of(address), stop)
            check_service(address, known=True)
            entry, now = service_entry(entries, name), time.time()
            entry["next_at"] = min(entry["next_at"], now + longest)
            wait = entry["next_at"] - now
            if wait <= 0:
                entry["last"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now))
                entry["next_at"] = now + random.uniform(shortest, longest)
                return
        if told:
            told(wait)
        time.sleep(wait)


def turn_ended(root: Path, name: str, shortest: float, longest: Optional[float] = None) -> None:
    """Count a service's interval from its answer, so that a slow one never shortens it."""
    with services(root) as entries:
        entry = service_entry(entries, name)
        entry["next_at"] = max(entry["next_at"], time.time() + random.uniform(shortest, longest or shortest))


def use_store(root: Optional[Path], paced: bool = True) -> None:
    """Keep this process's requests to a store's record of its services, or, with None, to this process alone. A plan,
    which writes nothing, is not paced by it but still sends nothing to a service that refused."""
    _store[:] = [root, paced]


def _request(url: str, label: str, accept: Optional[str] = None, limit: Optional[int] = None,
             extra: Optional[dict] = None, timeout: float = 60, data: Optional[bytes] = None) -> Optional[tuple]:
    url = ascii_address(url)
    check_service(url)
    request = urllib.request.Request(url, data=data, headers=dict(
        HEADERS, **({"Accept": accept} if accept else {}), **({"Content-Type": "application/json"} if data else {})))
    for name, value in (extra or {}).items():
        request.add_unredirected_header(name, value)  # an Authorization header never follows a redirect elsewhere
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read() if limit is None else response.read(limit + 1)
            return data, response.geturl(), response.headers.get_content_charset()
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        headers = err.headers or {}
        if err.code in (403, 429, 503):
            stop_service(err.geturl() or url, err.code)  # the address that answered, after any redirect
        if err.code == 429:
            until = headers.get("x-ratelimit-retry-after") or headers.get("Retry-After") or ""
            raise Refused("{0} is limiting this IP address (HTTP 429){1}; wait before the next request.".format(
                label, " until " + until.strip() if until.strip() else ""), 429, retry_seconds(headers))
        if err.code in (403, 503):
            raise Refused("{0} request failed (HTTP {1}).".format(label, err.code), err.code, retry_seconds(headers))
        raise StudyError("{0} request failed (HTTP {1}).".format(label, err.code))
    except urllib.error.URLError as err:
        if isinstance(err.reason, OSError) and _blocked(err.reason):
            raise StudyError("Socket blocked (WinError 10013 / EACCES) for {0}.".format(sys.executable))
        raise StudyError("Network error reaching {0}: {1}".format(label, err.reason))
    except OSError as err:
        if _blocked(err):
            raise StudyError("Socket blocked (WinError 10013 / EACCES) for {0}.".format(sys.executable))
        raise StudyError("Network error reaching {0}: {1}".format(label, err))


def retry_seconds(headers) -> Optional[float]:
    """The seconds a Retry-After header asks for, given as a number or an HTTP date, or None when it gives neither."""
    value = (headers.get("Retry-After") or "").strip() if headers else ""
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return float(value)
    try:
        return max(0.0, float(email.utils.parsedate_to_datetime(value).timestamp() - time.time()))
    except (TypeError, ValueError, OverflowError):
        return None


def _reserve(last: list, interval: float, sleep: Optional[Callable], clock: Optional[Callable]) -> None:
    """Wait for this caller's turn: turns start at least interval seconds apart, however many threads ask, and however
    many commands on the store that use_store names. A service that refused a request is not waited for."""
    if len(last) > 1:
        check_service("https://{0}/".format(last[1]))
    if _store[0] is not None and _store[1] and len(last) > 1 and sleep is None and clock is None:
        take_turn(_store[0], last[1], interval)
        return
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    with _pace_lock:
        now = clock()
        start = max(now, last[0] + interval) if last[0] else now
        last[0] = start
    if start > now:
        sleep(start - now)


def is_arxiv_address(url: str) -> bool:
    """An address on arXiv's servers: arxiv.org or one of its subdomains, such as export.arxiv.org, or an arXiv DOI,
    which doi.org sends on to arxiv.org."""
    parts = urllib.parse.urlsplit(url or "")
    host = (parts.hostname or "").lower()
    if host == "arxiv.org" or host.endswith(".arxiv.org"):
        return True
    return host in ("doi.org", "dx.doi.org") and urllib.parse.unquote(parts.path).lower().startswith("/10.48550/")


_browser = {}  # the running Playwright driver, browser and page, started at the first arXiv request of the process


def close_browser() -> None:
    """Close the headless browser and stop Playwright's driver, when this process started them."""
    for part, close in (("browser", "close"), ("driver", "stop")):
        if part in _browser:
            try:
                getattr(_browser.pop(part), close)()
            except Exception:  # a browser that already ended needs no closing
                pass
    _browser.clear()


def _browser_page():
    """The headless browser page that sends arXiv requests, started once per process: Microsoft Edge, or Google Chrome
    where Edge is missing, driven by Playwright for Python. The page lets only its own main-frame navigation through;
    every image, style, script and frame request is aborted before it is sent."""
    if "page" in _browser:
        return _browser["page"]
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise StudyError("arXiv is fetched only through a headless browser, and Playwright for Python is not installed "
                         "in {0}; install it there, with the owner's yes, or save the arXiv work from a browser and "
                         "add it with --add-file.".format(sys.executable))
    driver = sync_playwright().start()
    _browser["driver"] = driver
    atexit.register(close_browser)
    failures = []
    for channel in BROWSER_CHANNELS:
        try:
            _browser["browser"] = driver.chromium.launch(channel=channel, headless=True)
            break
        except Exception as err:  # Playwright raises its own Error when a channel is not installed
            failures.append("{0}: {1}".format(channel, str(err).strip().splitlines()[0] if str(err).strip() else err))
    else:
        close_browser()
        raise StudyError("No installed Microsoft Edge or Google Chrome could start headless for arXiv ({0}).".format(
            "; ".join(failures)))
    page = _browser["browser"].new_context(locale="en-US").new_page()

    def main_document_only(route) -> None:
        request = route.request
        if request.is_navigation_request() and request.frame == page.main_frame:
            route.continue_()
        else:
            route.abort()
    page.route("**/*", main_document_only)
    _browser["page"] = page
    return page


def browser_get(url: str, label: str = "arXiv", accept: Optional[str] = None, **_) -> Optional[bytes]:
    """GET an arXiv API address through the headless browser and return its bytes, None on HTTP 404, or raise Refused on
    HTTP 403, 429 or 503 and StudyError otherwise, as http_get does. accept is not sent: the browser's own headers go
    with every request."""
    page = _browser_page()
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=BROWSER_TIMEOUT * 1000)
        if response is None:
            raise StudyError("{0} sent no answer through the headless browser.".format(label))
        status, headers = response.status, {"Retry-After": response.headers.get("retry-after", "")}
        if status == 404:
            return None
        if status == 429:
            raise Refused("{0} is limiting this IP address (HTTP 429); wait before the next request.".format(label),
                          429, retry_seconds(headers))
        if status in (403, 503):
            raise Refused("{0} request failed (HTTP {1}).".format(label, status), status, retry_seconds(headers))
        if status >= 400:
            raise StudyError("{0} request failed (HTTP {1}).".format(label, status))
        return response.body()
    except StudyError:
        raise
    except Exception as err:  # Playwright's own errors and time-outs
        raise StudyError("Network error reaching {0} through the headless browser: {1}".format(
            label, str(err).strip().splitlines()[0] if str(err).strip() else type(err).__name__))


def arxiv_get(url: str, sleep: Optional[Callable] = None, clock: Optional[Callable] = None):
    """Send one request to arXiv's API and return browser_get's bytes. Requests go one at a time from any thread, and from
    any command on the store, ARXIV_INTERVAL seconds after the previous one ends, as arXiv's API terms ask. A refusal, HTTP
    403, 429 or 503, is never retried: no later arXiv request is sent in this process, and each raises the reason
    instead."""
    store = _store[0] if _store[1] and sleep is None and clock is None else None
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    one = contextlib.nullcontext() if store is None else locked(
        opened_store(store) / ARXIV_LOCK, "another command is asking arXiv; waiting for its answer")
    with _arxiv_lock, one:
        check_service(url)
        if store is not None:
            take_turn(store, "export.arxiv.org", ARXIV_INTERVAL)
        now = clock()
        start = _last_arxiv[0] + ARXIV_INTERVAL if _last_arxiv[0] else now
        if start > now:
            sleep(start - now)
        check_service(url)  # another command may have met a refusal during the wait
        try:
            return browser_get(url, "arXiv")
        except Refused as err:
            stop_service(url, err.code)
            err.temporary = True  # arXiv's HTTP 403 is a pace refusal too, which ends after hours
            raise
        finally:
            _last_arxiv[0] = clock()
            if store is not None:
                turn_ended(store, "export.arxiv.org", ARXIV_INTERVAL)


def use_keys(folder: Optional[Path]) -> None:
    """Read API keys from the DPAPI records in folder (openalex.dpapi.json, core.dpapi.json) instead of only from
    OPENALEX_API_KEY and CORE_API_KEY; None goes back to the environment variables."""
    _keys["folder"], _keys["read"] = folder, {}


def project_keys(given: Optional[Path]) -> Optional[Path]:
    """The keys folder the study script reads: api_keys.keys_folder(given), the project's secrets folder whatever
    folder the terminal is in. Without --keys and outside any project it is None, so only the environment variables
    are read; a relative --keys outside any project stops the run."""
    try:
        return api_keys.keys_folder(given)
    except api_keys.KeysError as err:
        if given is None:
            return None
        raise StudyError(str(err))


def platform_key(name: str, variable: str) -> str:
    """A platform's key: its record in the keys folder when one is set and holds it, else its environment variable."""
    if _keys["folder"] is not None:
        if name not in _keys["read"]:
            try:
                _keys["read"][name] = api_keys.read_key(_keys["folder"], name) or ""
            except api_keys.KeysError as err:
                raise StudyError("The {0} key record could not be read: {1}".format(name, err))
        if _keys["read"][name]:
            return _keys["read"][name]
    return os.environ.get(variable, "").strip()


def openalex_get(key: str) -> Optional[bytes]:
    url = OPENALEX_WORK.format(key=urllib.parse.quote(key, safe="/:"))
    api_key = platform_key("openalex", "OPENALEX_API_KEY")
    if api_key:
        url += "?api_key=" + urllib.parse.quote(api_key, safe="")
    return http_get(url, "OpenAlex")


def pubmed_journal(pmid: str, sleep: Optional[Callable] = None, clock: Optional[Callable] = None) -> str:
    """PubMed's abbreviation of the journal that published pmid, its esummary "source" (such as "AMIA Annu Symp
    Proc"), or "" when PubMed has none; requests start PUBMED_INTERVAL seconds apart and carry no contact details."""
    _reserve(_last_pubmed, PUBMED_INTERVAL, sleep, clock)
    raw = http_get(PUBMED_SUMMARY.format(pmid=urllib.parse.quote(str(pmid), safe="")), "PubMed")
    try:
        found = ((json.loads(raw.decode("utf-8")).get("result") or {}).get(str(pmid)) or {}) if raw else {}
    except ValueError:
        found = {}
    return re.sub(r"\s+", " ", found.get("source") or "").strip() if isinstance(found, dict) else ""


def core_get(url: str, sleep: Optional[Callable] = None, clock: Optional[Callable] = None,
             accept: str = JSON_ACCEPT) -> Optional[bytes]:
    """GET CORE's API, its requests starting at least CORE_INTERVAL seconds apart from any thread, so slow answers
    may overlap; its key, from the core record or CORE_API_KEY, is a bearer token no redirect carries, never printed."""
    api_key = platform_key("core", "CORE_API_KEY")
    headers = {"Authorization": "Bearer " + api_key} if api_key else None
    _reserve(_last_core, CORE_INTERVAL, sleep, clock)
    answer = _request(url, "CORE", accept, None, headers, CORE_TIMEOUT)
    return None if answer is None else answer[0]


def s2_get(url: str, data: Optional[bytes] = None, sleep: Optional[Callable] = None,
           clock: Optional[Callable] = None) -> Optional[bytes]:
    """GET, or POST data to, Semantic Scholar's Graph API, one request every S2_INTERVAL seconds; its key, from the
    semanticscholar record or S2_API_KEY, goes in the x-api-key header and is never printed."""
    api_key = platform_key("semanticscholar", "S2_API_KEY")
    headers = {"x-api-key": api_key} if api_key else None
    _reserve(_last_s2, S2_INTERVAL, sleep, clock)
    answer = _request(url, "Semantic Scholar", JSON_ACCEPT, None, headers, 60, data)
    return None if answer is None else answer[0]


def openaire_get(url: str, sleep: Optional[Callable] = None, clock: Optional[Callable] = None) -> Optional[bytes]:
    """GET OpenAIRE's Graph API, a search engine over the repositories and publishers OpenAIRE harvests, its requests
    starting OPENAIRE_INTERVAL seconds apart from any thread."""
    _reserve(_last_openaire, OPENAIRE_INTERVAL, sleep, clock)
    return http_get(url, "OpenAIRE", JSON_ACCEPT)


def parse_arxiv_entry(xml: bytes, arxiv_id: str) -> dict:
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as err:
        raise StudyError("Could not parse arXiv's API response: {0}".format(err))
    for entry in root.findall(ATOM + "entry"):
        entry_id = (entry.findtext(ATOM + "id") or "").strip()
        match = re.search(r"arxiv\.org/abs/(.+?)v(\d+)$", entry_id)
        if not match or match.group(1) != arxiv_id:
            continue
        category = entry.find(ARXIV_NS + "primary_category")
        return {
            "version": int(match.group(2)),
            "title": re.sub(r"\s+", " ", entry.findtext(ATOM + "title") or "").strip(),
            "authors": [re.sub(r"\s+", " ", a.findtext(ATOM + "name") or "").strip()
                        for a in entry.findall(ATOM + "author")],
            "published": (entry.findtext(ATOM + "published") or "")[:10],
            "primary_category": category.get("term") if category is not None else "",
            "doi": (entry.findtext(ARXIV_NS + "doi") or "").strip().lower(),
        }
    raise StudyError("arXiv has no paper {0}.".format(arxiv_id))


def openalex_ids(record: dict) -> dict:
    """Read the DOI, arXiv, OpenAlex, PubMed and PubMed Central IDs from an OpenAlex work record."""
    ids = {"openalex": (record.get("id") or "").rsplit("/", 1)[-1] or None, "doi": None, "arxiv": None,
           "pmid": None, "pmcid": None}
    other = record.get("ids") or {}
    pmid = re.search(r"(\d+)/?$", other.get("pmid") or "")
    pmcid = re.search(r"(?:PMC)?(\d+)/?$", other.get("pmcid") or "", re.I)
    ids["pmid"] = pmid.group(1) if pmid else None
    ids["pmcid"] = "PMC" + pmcid.group(1) if pmcid else None
    doi = (record.get("doi") or "").lower().replace("https://doi.org/", "")
    match = ARXIV_DOI_RE.match(doi)
    if match and _arxiv(match.group(1)):
        ids["arxiv"] = _arxiv(match.group(1))["value"]
    elif doi:
        ids["doi"] = doi
    for location in record.get("locations") or []:
        landing = (location or {}).get("landing_page_url") or ""
        found = re.match(r"^https?://arxiv\.org/abs/(.+?)(?:v\d+)?$", landing)
        if found and _arxiv(found.group(1)) and not ids["arxiv"]:
            ids["arxiv"] = _arxiv(found.group(1))["value"]
    return ids


# --------------------------------------------------------------------------- web pages


class _PageParser(html.parser.HTMLParser):
    """Collect a page's meta tags, links, first title, time elements with itemprop and JSON-LD blocks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.meta_all, self.links, self.itemprops = {}, {}, {}, {}
        self.title_parts, self.ld_blocks = [], []
        self._in_title, self._title_done, self._ld_parts = False, False, None

    def handle_starttag(self, tag, attrs):
        attrs = {k.lower(): (v or "").strip() for k, v in attrs}
        if tag == "meta":
            key = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").lower()
            if key and attrs.get("content"):
                self.meta.setdefault(key, attrs["content"])
                self.meta_all.setdefault(key, []).append(attrs["content"])
        elif tag == "link" and attrs.get("href"):
            for rel in attrs.get("rel", "").lower().split():
                self.links.setdefault(rel, attrs["href"])
        elif tag == "title" and not self._title_done:
            self._in_title = True
        elif tag == "script" and attrs.get("type", "").lower() == "application/ld+json":
            self._ld_parts = []
        elif tag == "time" and attrs.get("itemprop") and attrs.get("datetime"):
            self.itemprops.setdefault(attrs["itemprop"].lower(), attrs["datetime"])

    def handle_endtag(self, tag):
        if tag == "title" and self._in_title:
            self._in_title, self._title_done = False, True
        elif tag == "script" and self._ld_parts is not None:
            self.ld_blocks.append("".join(self._ld_parts))
            self._ld_parts = None

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        if self._ld_parts is not None:
            self._ld_parts.append(data)


def decode_page(data: bytes, charset: Optional[str] = None) -> str:
    """Decode a page by its declared charset, from its headers or its own meta tag, falling back to UTF-8."""
    declared = re.search(rb"<meta[^>]+charset=[\"']?([A-Za-z0-9_.:-]+)", data[:8192], re.I)
    for name in (charset, declared.group(1).decode("ascii") if declared else None, "utf-8"):
        try:
            if name and codecs.lookup(name):
                return data.decode(name, errors="replace")
        except LookupError:
            continue
    return data.decode("utf-8", errors="replace")


class _TextParser(html.parser.HTMLParser):
    """Collect a page's first title and the text a reader sees: everything outside script, style, template, svg
    and title, with noscript content counted, since forums serve their posts there."""
    SKIP = {"script", "style", "template", "svg", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skipping, self.in_title, self.title, self.parts = [], False, "", []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skipping.append(tag)
            self.in_title = self.in_title or (tag == "title" and not self.title)

    def handle_endtag(self, tag):
        if tag in self.skipping:
            while self.skipping and self.skipping.pop() != tag:
                pass
            self.in_title = self.in_title and tag != "title"

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skipping:
            self.parts.append(data)


def _page_text(data: bytes, charset: Optional[str] = None) -> tuple:
    """A page's title and its readable text, each with runs of white space made single spaces."""
    parser = _TextParser()
    parser.feed(decode_page(data, charset))
    parser.close()
    return re.sub(r"\s+", " ", parser.title).strip(), re.sub(r"\s+", " ", "".join(parser.parts)).strip()


def not_work_page(data: bytes, charset: Optional[str] = None) -> str:
    """Return why a page is not the work, or "": a bot check, or an empty page, one without readable text."""
    title, text = _page_text(data, charset)
    if title and NOT_WORK_TITLE_RE.search(title):
        return "a bot check ({0!r})".format(title[:80])
    if not text:
        return "an empty page, without readable text"
    return ""


def _is_html(name: str, data: bytes) -> bool:
    head = data[:1024].lstrip().lower()
    return name.lower().endswith((".html", ".htm", ".xhtml")) or head.startswith((b"<!doctype html", b"<html"))


def fulltext_reason(data: bytes, charset: Optional[str] = None) -> str:
    """Return why a page cannot be the study, or "": it is not an HTML page, it is a bot check or an empty page, or
    its readable text is shorter than STUDY_MIN_WORDS words, too short to be a study's full text, such as a landing
    page."""
    if not re.search(rb"<html[\s>]", data[:65536], re.I):
        return "not an HTML page" + (" (JATS XML)" if re.search(rb"<!doctype article|<article[\s>]", data[:4096], re.I)
                                     else "")
    reason = not_work_page(data, charset)
    if reason:
        return reason
    words = len(re.findall(r"\w+", _page_text(data, charset)[1]))
    if words < STUDY_MIN_WORDS:
        return "a page of {0} words, too short to be the study's full text, such as a landing page".format(words)
    return ""


BARE_HOST_RE = re.compile(r"^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?:[/:?#]|$)")


def web_address(value) -> str:
    """A platform's link as an absolute http(s) address. A repository sometimes records a link without its scheme,
    as www.duo.uio.no/...; such a link is tried over https. Anything else that is not http(s) gives ""."""
    if not isinstance(value, str) or not value.strip():
        return ""
    value = value.strip()
    if value.startswith("//"):
        value = "https:" + value
    elif "://" not in value and BARE_HOST_RE.match(value):
        value = "https://" + value
    return value if urllib.parse.urlsplit(value).scheme in ("http", "https") else ""


def _unique(items: list) -> list:
    """Keep each (label, link) pair's first occurrence, its link made absolute by web_address; a pair whose link is
    not a web address is dropped."""
    seen, kept = set(), []
    for label, value in items:
        address = web_address(value)
        if address and address not in seen:
            seen.add(address)
            kept.append((label, address))
    return kept


def unrequested(url: str) -> str:
    """Why the script never requests an address as a copy, or "": a paywalled publisher's page, such as ScienceDirect's,
    or one whose copy is downloaded in a browser, ResearchGate's or arXiv's."""
    if is_arxiv_address(url):
        return ARXIV_NOTE
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower().rstrip(".")   # www.example.org. is the same host
    for sites, note in ((PAYWALLED_SITES, PAYWALLED_NOTE), (BROWSER_SITES, BROWSER_NOTE)):
        if any(host == site or host.endswith("." + site) for site in sites):
            return note
    return ""


class UnrequestedRedirect(StudyError):
    """A redirect to a page the script never requests, with that page's address and why it is not requested."""

    def __init__(self, source: str, target: str, why: str):
        super().__init__("{0} redirects to {1}, which is not requested: {2}".format(source, target, why))
        self.target, self.why = target, why


class Redirected(str):
    """Why a candidate gave no copy, when it redirected to a page the script never requests: the note for that page,
    as a candidate listed there would get, with the page's address."""

    def __new__(cls, why: str, target: str):
        value = super().__new__(cls, why)
        value.target = target
        return value


class Unanswered(str):
    """Why a source gave no answer this time, so nothing is known about its copy and a later run is worth trying: a
    platform's lookup that failed, or a candidate whose site refused the request for now."""


def unanswered_sources(tried: list) -> list:
    """The platforms and sites that gave no answer in a search for a copy, each once: a platform whose lookup failed by
    its name, a candidate by its host."""
    names = []
    for item in tried:
        if isinstance(item["result"], Unanswered):
            name = (urllib.parse.urlsplit(item["url"]).hostname if item["url"] else "") or item["source"]
            if name not in names:
                names.append(name)
    return names


def tried_entry(label: str, url: str, why: str) -> dict:
    """One tried candidate; a blocked redirect is listed under the page it leads to, with where it came from."""
    if isinstance(why, Redirected):
        return {"source": label, "url": why.target, "result": str(why), "redirected_from": url}
    return {"source": label, "url": url, "result": why}


class UnrequestedRedirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to an address the script requests: one to ScienceDirect, ResearchGate or arXiv, or to a
    service that refused an earlier request, is not followed, and the request ends with why."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        why = unrequested(newurl)
        if why:
            raise UnrequestedRedirect(req.full_url, newurl, why)
        check_service(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def document_sources(ids: dict, arxiv_meta: dict, openalex: dict) -> tuple:
    """Return (HTML candidates, PDF candidates) from arXiv and OpenAlex's locations, as (label, URL) pairs. A location
    OpenAlex marks closed (is_oa false) is a publisher's paywalled page, often a doi.org redirect, and is left out."""
    html_urls, pdf_urls = [], []
    arxiv_id = ids.get("arxiv")
    if arxiv_id:
        version = arxiv_meta.get("version")
        suffix = "v{0}".format(version) if version else ""
        pdf_urls.append(("arXiv", "https://arxiv.org/pdf/{0}{1}".format(arxiv_id, suffix)))
    for location in [openalex.get("best_oa_location")] + list(openalex.get("locations") or []):
        if isinstance(location, dict) and location.get("is_oa") is not False:
            html_urls.append(("OpenAlex", location.get("landing_page_url")))
            pdf_urls.append(("OpenAlex", location.get("pdf_url")))
    html_urls.append(("OpenAlex", (openalex.get("open_access") or {}).get("oa_url")))
    return _unique(html_urls), _unique(pdf_urls)


def _core_search(query: str, address: str = CORE_SEARCH) -> list:
    raw = core_get(address.format(query=urllib.parse.quote(query, safe="")))
    try:
        results = json.loads(raw.decode("utf-8")).get("results") or [] if raw else []
    except ValueError:
        results = []
    return [r for r in results if isinstance(r, dict)]


def _s2_pdf(paper) -> str:
    pdf = paper.get("openAccessPdf") if isinstance(paper, dict) else None
    url = pdf.get("url") if isinstance(pdf, dict) else ""
    return url if isinstance(url, str) and url.startswith(("http://", "https://")) else ""


def prefetch(dois) -> dict:
    """Ask CORE about several DOIs at once, CORE_BATCH to a search, Semantic Scholar's batch endpoint S2_BATCH_SIZE to
    a request and OpenAIRE OPENAIRE_BATCH to a request, one request at a time, keeping the answers for this process
    so that saving many studies waits on a few searches instead of one per study. A DOI a full page of CORE or
    OpenAIRE results may have cut off is left to its own search. Returns counts of the searches made and failed."""
    wanted = sorted({d.lower() for d in dois if d and DOI_QUERY_RE.match(d)})
    report = {"dois": len(wanted), "core_searches": 0, "core_failed": 0, "s2_requests": 0, "s2_failed": 0,
              "openaire_requests": 0, "openaire_failed": 0}
    for i in range(0, len(wanted), OPENAIRE_BATCH):
        try:
            _openaire_cache.update(openaire_products(wanted[i:i + OPENAIRE_BATCH]))
            report["openaire_requests"] += 1
        except StudyError:
            report["openaire_failed"] += 1

    def core_chunk(chunk: list) -> dict:
        results = _core_search(" OR ".join('doi:"{0}"'.format(d) for d in chunk), CORE_BATCH_SEARCH)
        found = {d: [] for d in chunk}
        for result in results:
            doi = (result.get("doi") or "").lower()
            if doi in found:
                found[doi].append(result)
        return found if len(results) < CORE_PAGE else {d: rows for d, rows in found.items() if rows}

    for i in range(0, len(wanted), CORE_BATCH):
        try:
            _core_cache.update(core_chunk(wanted[i:i + CORE_BATCH]))
            report["core_searches"] += 1
        except StudyError:
            report["core_failed"] += 1
    for i in range(0, len(wanted), S2_BATCH_SIZE):
        part = wanted[i:i + S2_BATCH_SIZE]
        try:
            raw = s2_get(S2_BATCH, json.dumps({"ids": ["DOI:" + d for d in part]}).encode("utf-8"))
            papers = json.loads(raw.decode("utf-8")) if raw else []
            if isinstance(papers, list) and len(papers) == len(part):
                _s2_cache.update({d: _s2_pdf(paper) for d, paper in zip(part, papers)})
                report["s2_requests"] += 1
            else:
                report["s2_failed"] += 1
        except (StudyError, ValueError):
            report["s2_failed"] += 1
    return report


def prefetch_arxiv(arxiv_ids) -> dict:
    """Ask arXiv's API for many records at once, ARXIV_BATCH IDs to a request through id_list, and keep each answer
    for this process, so that saving many arXiv works sends a few API requests instead of one per work. An ID the
    answer lacks is left to its own request. A refusal ends the prefetch, and the works then name it without a
    request. Returns counts of the requests made and failed."""
    wanted = sorted({i for i in arxiv_ids if i})
    report = {"arxiv_ids": len(wanted), "arxiv_requests": 0, "arxiv_failed": 0}
    for i in range(0, len(wanted), ARXIV_BATCH):
        part = wanted[i:i + ARXIV_BATCH]
        try:
            xml = arxiv_get(ARXIV_BATCH_API.format(ids=",".join(urllib.parse.quote(a, safe="/.") for a in part),
                                                   count=len(part)))
        except StudyError:
            xml = None
        if xml is None:
            report["arxiv_failed"] += 1
            if "arxiv.org" in _stopped:
                break
            continue
        report["arxiv_requests"] += 1
        for arxiv_id in part:
            try:
                parse_arxiv_entry(xml, arxiv_id)
            except StudyError:
                continue
            _arxiv_cache[arxiv_id] = xml
    return report


def s2_sources(doi: str) -> list:
    """PDF candidates from Semantic Scholar's open access PDF for a DOI, from prefetch or one lookup."""
    key = doi.lower()
    if key not in _s2_cache:
        raw = s2_get(S2_PAPER.format(doi=urllib.parse.quote(doi, safe="/")))
        try:
            paper = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            paper = {}
        _s2_cache[key] = _s2_pdf(paper)
    return [("Semantic Scholar", _s2_cache[key])] if _s2_cache[key] else []


def _product_dois(product: dict) -> set:
    """The lowercase DOIs an OpenAIRE research product carries, on itself or on any of its instances."""
    found = set()
    places = [product.get("pids")] + [i.get("pids") for i in product.get("instances") or [] if isinstance(i, dict)]
    places += [i.get("alternateIdentifiers") for i in product.get("instances") or [] if isinstance(i, dict)]
    for pids in places:
        for pid in pids or []:
            if isinstance(pid, dict) and pid.get("scheme") == "doi" and pid.get("value"):
                found.add(str(pid["value"]).lower())
    return found


def openaire_products(dois: list) -> dict:
    """Ask OpenAIRE about DOIs in one request; return {lowercase DOI: [research products carrying it]}. When a full
    page of answers may have cut some off, only the DOIs found are returned, so the rest are asked again alone."""
    raw = openaire_get(OPENAIRE_PRODUCTS.format(pids=urllib.parse.quote(",".join(dois), safe="/,")))
    try:
        answer = json.loads(raw.decode("utf-8")) if raw else {}
    except ValueError:
        answer = {}
    products = [p for p in (answer.get("results") or []) if isinstance(p, dict)] if isinstance(answer, dict) else []
    found = {d.lower(): [] for d in dois}
    for product in products:
        for doi in _product_dois(product) & set(found):
            found[doi].append(product)
    return found if len(products) < OPENAIRE_PAGE else {d: rows for d, rows in found.items() if rows}


def openaire_sources(doi: str) -> tuple:
    """Return (HTML candidates, PDF candidates) from OpenAIRE's copies of a DOI: repository records, PubMed and
    publisher pages, from prefetch or one request."""
    key = doi.lower()
    if key not in _openaire_cache:
        _openaire_cache.update(openaire_products([doi]))
    html_urls, pdf_urls = [], []
    for product in _openaire_cache.get(key) or []:
        for instance in product.get("instances") or []:
            if not isinstance(instance, dict):
                continue
            for url in instance.get("urls") or []:
                address = web_address(url)
                is_pdf = urllib.parse.urlsplit(address).path.lower().endswith(".pdf")
                (pdf_urls if is_pdf else html_urls).append(("OpenAIRE", address))
    return _unique(html_urls), _unique(pdf_urls)


def core_sources(doi: str) -> tuple:
    """Return (HTML candidates, PDF candidates) from CORE's records of a DOI: full-text links and repository files,
    from prefetch or one search."""
    results = _core_cache.get(doi.lower())
    if results is None:
        results = _core_search('doi:"{0}"'.format(doi))
    results = [r for r in results if isinstance(r, dict) and (r.get("doi") or "").lower() == doi.lower()]
    html_urls, pdf_urls = [], []
    for result in results:
        for link in result.get("urls") or []:
            if isinstance(link, dict) and link.get("type") == "fulltext":
                html_urls.append(("CORE", link.get("url")))
        html_urls.extend(("CORE", u) for u in result.get("sourceFulltextUrls") or [] if isinstance(u, str))
        pdf_urls.append(("CORE", result.get("downloadUrl")))
    # CORE's download policy: its downloadUrl first, then, when that is blocked, the API's own download, which costs
    # tokens and serves full texts only to a registered key.
    if platform_key("core", "CORE_API_KEY"):
        for result in results:
            if str(result.get("id") or "").isdigit() and result.get("downloadUrl"):
                pdf_urls.append(("CORE API", CORE_DOWNLOAD.format(output=result["id"])))
    return _unique(html_urls), _unique(pdf_urls)


def landing_pdfs(data: bytes, charset: Optional[str], address: str) -> list:
    """The full-text PDFs a landing page declares in citation_pdf_url, as absolute http(s) addresses."""
    parser = _PageParser()
    try:
        parser.feed(decode_page(data, charset))
        parser.close()
    except Exception:  # a page the parser cannot read declares nothing
        return []
    found = []
    for value in meta_values(parser, "citation_pdf_url"):
        absolute = urllib.parse.urljoin(address, value.strip())
        if urllib.parse.urlsplit(absolute).scheme in ("http", "https") and absolute not in found:
            found.append(absolute)
    return found


def fetch_document(label: str, url: str, want: str, declared: Optional[list] = None) -> tuple:
    """Fetch one candidate; return ((extension, bytes), "") when it is a PDF or an HTML page that fulltext_reason
    does not refuse, or (None, why not). A refused HTML page's citation_pdf_url addresses are added to declared, when
    given, as (label + " page", address)."""
    served = url
    try:
        if label == "CORE API":
            data, charset = core_get(url, accept=PDF_ACCEPT), None
        elif want == "html":
            data, served, charset = fetch_page(url, timeout=DOC_TIMEOUT)
        else:
            data, charset = http_get(url, urllib.parse.urlsplit(url).hostname or "the site", PDF_ACCEPT,
                                     timeout=DOC_TIMEOUT), None
    except UnrequestedRedirect as err:
        return None, Redirected(err.why, err.target)
    except StudyError as err:
        return None, Unanswered(err) if err.temporary else str(err)
    if data is None:
        return None, "not found"
    if data.lstrip()[:5] == b"%PDF-":
        return ("pdf", data), ""
    reason = fulltext_reason(data, charset)
    if reason and declared is not None and not reason.startswith("not an HTML page"):
        declared.extend((label + " page", address) for address in landing_pdfs(data, charset, served))
    return (None, reason) if reason else (("html", data), "")


def unfinished(name: str, data: bytes) -> str:
    """Why a downloaded file is not complete, or "": a browser's unfinished download, or a PDF cut off before its end."""
    if name.lower().endswith(UNFINISHED_SUFFIXES):
        return "a download the browser has not finished"
    if data.lstrip()[:5] == b"%PDF-" and b"%%EOF" not in data[-2048:]:
        return "a PDF that ends before its end marker, so its download was cut off"
    return ""


def check_identity(record: dict, data: bytes, source: str = "", version: Optional[str] = None) -> dict:
    """study_identity's verdict on whether a copy is the study record names."""
    return study_identity.check_copy(record, data, source, version)


def find_document(ids: dict, arxiv_meta: dict, openalex: dict, links: tuple = (), record: Optional[dict] = None,
                  checks: Optional[dict] = None) -> tuple:
    """Find the study itself, HTML before PDF from arXiv and OpenAlex's locations, then Semantic Scholar's open
    access PDF, then the copies OpenAIRE lists, HTML before PDF, then CORE's records, which CORE's tight request limit
    keeps for last, and only then the given links, (label, address) pairs found elsewhere, such as by a search engine
    or in a session's fetches, in their order, followed by the PDFs their refused pages declare. A paywalled
    publisher's page, a ResearchGate page or an arXiv full text is never requested and is listed once with why. A copy
    check_identity does not match with record is listed with why and never returned; the returned copy's verdict goes
    into checks under "found". Return ((extension, bytes, source URL) or None, [tried candidates with what each turned
    out to be])."""
    tried, noted = [], set()

    def accepted(label: str, url: str, found: tuple) -> bool:
        cut_off = unfinished("", found[1])
        verdict = {"verdict": "match"} if record is None or cut_off else check_identity(record, found[1], url)
        if cut_off or verdict["verdict"] != "match":
            tried.append({"source": label, "url": url, "result": cut_off or "{0}: {1}".format(
                "another work" if verdict["verdict"] == "mismatch" else "perhaps not the study, so a person decides",
                "; ".join(verdict["why"]))})
            return False
        if checks is not None:
            checks["found"] = verdict
        return True

    def skipped(label: str, url: str) -> bool:
        why = unrequested(url)
        if why and url not in noted:
            noted.add(url)
            tried.append({"source": label, "url": url, "result": why})
        return bool(why)
    html_urls, pdf_urls = document_sources(ids, arxiv_meta, openalex)
    stages = [(html_urls, "html"), (pdf_urls, "pdf"), ("Semantic Scholar", "pdf"), ("OpenAIRE", "html"),
              ("OpenAIRE", "pdf"), (None, "html"), (None, "pdf")]
    core, openaire, declared, attempted = None, None, [], set()
    for urls, want in stages:
        if urls == "Semantic Scholar":
            urls = []
            if ids.get("doi"):
                try:
                    urls = s2_sources(ids["doi"])
                except StudyError as err:
                    tried.append({"source": "Semantic Scholar", "url": "", "result": Unanswered(err)})
        elif urls == "OpenAIRE":
            if openaire is None:
                openaire = ([], [])
                if ids.get("doi"):
                    try:
                        openaire = openaire_sources(ids["doi"])
                    except StudyError as err:
                        tried.append({"source": "OpenAIRE", "url": "", "result": Unanswered(err)})
            urls = openaire[0] if want == "html" else openaire[1]
        elif urls is None:
            if not ids.get("doi"):
                continue
            if core is None:
                try:
                    core = core_sources(ids["doi"])
                    if not core[0] and not core[1]:
                        tried.append({"source": "CORE", "url": "", "result": "no record of the DOI with a copy"})
                except StudyError as err:
                    tried.append({"source": "CORE", "url": "", "result": Unanswered(err)})
                    core = ([], [])
            urls = core[0] if want == "html" else core[1]
        if want == "pdf":  # the PDFs refused landing pages declared follow the source's own PDFs
            urls, declared = list(urls) + declared, []
        for label, url in urls:
            if (want, url) in attempted:
                continue
            attempted.add((want, url))
            if skipped(label, url):
                continue
            found, why = fetch_document(label, url, want, declared if want == "html" else None)
            if found and accepted(label, url, found):
                return (found[0], found[1], url), tried
            if not found:
                tried.append(tried_entry(label, url, why))
    # The given links supplement the platforms: tried last, each a page or a PDF by its address.
    declared = []
    for stage in (list(links), declared):
        for label, url in list(stage):
            want = "pdf" if stage is declared or urllib.parse.urlsplit(url).path.lower().endswith(".pdf") else "html"
            if (want, url) in attempted:
                continue
            attempted.add((want, url))
            if skipped(label, url):
                continue
            found, why = fetch_document(label, url, want, declared if stage is not declared else None)
            if found and accepted(label, url, found):
                return (found[0], found[1], url), tried
            if not found:
                tried.append(tried_entry(label, url, why))
    return None, tried


def held_document(available: dict) -> Optional[str]:
    """Name a file the work already has, {name: a function returning its bytes}, as its document: an HTML page that
    fulltext_reason does not refuse, else the folder's PDF when it holds exactly one."""
    names = sorted(available)
    for name in names:
        if name.lower().endswith((".html", ".htm")) and not fulltext_reason(available[name]()):
            return name
    pdfs = [n for n in names if n.lower().endswith(".pdf") and available[n]()[:5] == b"%PDF-"]
    return pdfs[0] if len(pdfs) == 1 else None


def _ld_nodes(blocks: list) -> list:
    nodes = []

    def walk(value):
        if isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            if "@type" in value:
                nodes.append(value)
            if "@graph" in value:
                walk(value["@graph"])

    for block in blocks:
        text = re.sub(r"^\s*(?:<!--|<!\[CDATA\[)|(?:-->|\]\]>)\s*$", "", block.strip())
        try:
            walk(json.loads(text))
        except ValueError:
            continue
    return nodes


def _ld_types(node: dict) -> set:
    value = node.get("@type")
    return {v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)}


def _ld_text(value) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    if isinstance(value, dict):
        value = value.get("name") or value.get("@value") or ""
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _date(value: str) -> str:
    value = (value or "").strip()
    match = re.match(r"^(\d{4})[-/](\d{2})[-/](\d{2})", value)
    return "-".join(match.groups()) if match else value[:40]


def read_page(data: bytes, charset: Optional[str] = None) -> dict:
    """Read a page's own metadata: title, authors, date, site, kind markers and any DOI it declares for itself."""
    parser = _PageParser()
    parser.feed(decode_page(data, charset))
    parser.close()
    meta, nodes = parser.meta, _ld_nodes(parser.ld_blocks)
    types = set().union(*(_ld_types(n) for n in nodes)) if nodes else set()
    main = next((n for n in nodes if _ld_types(n) & (ARTICLE_LD_TYPES | DOC_LD_TYPES | {"ScholarlyArticle"})), {})
    title = next((t for t in (meta.get("og:title"), _ld_text(main.get("headline")), meta.get("twitter:title"),
                              meta.get("citation_title"), meta.get("dc.title"), "".join(parser.title_parts)) if t and
                  re.sub(r"\s+", " ", t).strip()), "")
    any_node_date = next((_ld_text(n.get("datePublished")) for n in nodes if n.get("datePublished")), "")
    published = next((v for v in [meta.get("article:published_time"), _ld_text(main.get("datePublished"))]
                      + [meta.get(k) for k in DATE_META[1:]] + [parser.itemprops.get("datepublished"), any_node_date]
                      if v), "")
    authors = main.get("author")
    authors = [_ld_text(a) for a in (authors if isinstance(authors, list) else [authors] if authors else [])]
    authors = [a for a in authors if a] or [a for a in [meta.get("author")] + meta_values(parser, "article:author")
                                            if a and not re.match(r"^https?://", a)]
    keywords = []
    ld_keywords = main.get("keywords")
    for value in meta_values(parser, "article:tag") + (meta.get("keywords") or "").split(",") + (
            ld_keywords if isinstance(ld_keywords, list) else str(ld_keywords or "").split(",")):
        value = _ld_text(value)
        if value and value not in keywords:
            keywords.append(value)
    doi = ""
    for value in [meta.get(k) for k in DOI_META] + [_ld_text(main.get("identifier")), _ld_text(main.get("sameAs"))]:
        found = DOI_IN_TEXT_RE.search(value or "")
        if found:
            doi = found.group(1).rstrip(".,;").lower()
            break
    og_type = (meta.get("og:type") or "").lower()
    return {
        "title": re.sub(r"\s+", " ", title).strip(), "authors": authors[:50], "published": _date(published),
        "site": meta.get("og:site_name") or _ld_text(main.get("publisher")),
        "description": meta.get("og:description") or meta.get("description") or _ld_text(main.get("description")),
        "section": meta.get("article:section") or _ld_text(main.get("articleSection")), "keywords": keywords[:20],
        "canonical": parser.links.get("canonical") or meta.get("og:url") or "", "og_type": og_type,
        "ld_types": sorted(types), "doi": doi,
        "article": og_type.startswith("article") or bool(types & ARTICLE_LD_TYPES),
        "documentation": bool(types & DOC_LD_TYPES),
        "scholarly": bool(meta.get("citation_title") or "ScholarlyArticle" in types),
    }


def meta_values(parser: _PageParser, key: str) -> list:
    return list(parser.meta_all.get(key, []))


def web_kind(page: dict, custom: Optional[str]) -> tuple:
    """Return (kind, basis) for a web page: documentation by its type, an opinion when it is a dated article."""
    if page["doi"]:
        raise StudyError("This page declares the DOI {0}; save the work by its DOI instead.".format(page["doi"]))
    if custom:
        return custom, "custom"
    if page["scholarly"]:
        raise StudyError("This page carries scholarly citation tags without a DOI; pass --kind study, opinion or "
                         "documentation.")
    if page["documentation"]:
        return "documentation", "page type " + next(t for t in page["ld_types"] if t in DOC_LD_TYPES)
    if not page["article"] or not page["published"]:
        raise StudyError("This page does not declare itself a dated article (og:type article or a JSON-LD article "
                         "type, with a publication date) or documentation (TechArticle, APIReference); read it and "
                         "pass --kind opinion or --kind documentation.")
    return "opinion", "web article"


# --------------------------------------------------------------------------- store


def _is_link(path: Path) -> bool:
    try:
        info = os.lstat(os.fspath(path))
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(REPARSE and getattr(info, "st_file_attributes", 0) & REPARSE)


def _plain_dirs(folder: Path) -> list:
    """The folders in a folder, without links and without one a save is still writing or left when it was stopped."""
    return sorted(p for p in folder.iterdir() if p.is_dir() and not _is_link(p) and not p.name.startswith(STAGE)
                  ) if folder.is_dir() else []


def record_files(folder: Path) -> list:
    return sorted(p for suffix in RECORD_SUFFIXES.values() for p in folder.glob("*" + suffix))


def work_folders(tree_dir: Path) -> list:
    """Return every work folder in a tree: a folder holding a record, at <main subject>/<sub topic>/<work>."""
    return [work for subject in _plain_dirs(tree_dir) for topic in _plain_dirs(subject)
            for work in _plain_dirs(topic) if record_files(work)]


def tree_of(root: Path, folder: Path) -> str:
    """Return the kind whose tree holds a work folder."""
    return next(kind for kind, name in TREES.items() if root / name in folder.parents)


def index_store(root: Path) -> dict:
    """Map every stored ID key to the set of work folders, in every tree, whose record holds it."""
    index = {}
    for tree in TREES.values():
        tree_dir = root / tree
        if _is_link(tree_dir):
            raise StudyError("The {0} tree must not be a symlink or junction: {1}".format(tree, tree_dir))
        for study_dir in work_folders(tree_dir):
            for record_path in record_files(study_dir):
                record = json.loads(record_path.read_text(encoding="utf-8"))
                for key in id_keys(record.get("ids") or {}):
                    index.setdefault(key, set()).add(study_dir)
    return index


def find_existing(root: Path, ids: dict) -> Optional[Path]:
    index = index_store(root)
    folders = set()
    for key in id_keys(ids):
        folders |= index.get(key, set())
    if len(folders) > 1:
        raise StudyError("The work's IDs point to {0} folders; merge them first: {1}".format(
            len(folders), ", ".join(str(f) for f in sorted(folders))))
    return next(iter(folders)) if folders else None


def _require_plain(path: Path, label: str, root: Path) -> None:
    if _is_link(path):
        raise StudyError("{0} must not be a symlink or junction: {1}".format(label, path))
    if path.exists() and not path.is_dir():
        raise StudyError("{0} is not a directory: {1}".format(label, path))
    if path.exists() and path.resolve() != root.resolve() and root.resolve() not in path.resolve().parents:
        raise StudyError("{0} escapes the research store root: {1}".format(label, path))


def check_store(root: Path) -> None:
    """Stop before anything waits, asks or writes when a path cannot be the research store."""
    if root.name.lower() in TREES.values():
        raise StudyError("--out-dir is the research store, which holds studies/, opinions/ and documentation/, "
                         "not {0}".format(root))
    _require_plain(root, "research store root", root)


def complete(folder: Path, digest: Optional[str] = None) -> bool:
    """Whether a work's folder holds a whole save: one record, the document it names with the digest it lists, and the
    summary. The record is written last, so one that names a document means that its save ended. digest, when given, must
    be the document's."""
    records = record_files(folder)
    record = json.loads(records[0].read_text(encoding="utf-8")) if len(records) == 1 else {}
    name = record.get("document") or ""
    if not name or not (folder / name).is_file() or not (folder / "SUMMARY_{0}.md".format(record["id"])).is_file():
        return False
    held = sha256_bytes((folder / name).read_bytes())
    listed = next((f.get("sha256") for f in record.get("files", []) if f["name"] == name), None)
    return listed in (None, held) and digest in (None, held)


def split_summary(text: str) -> str:
    """Return the body of an existing summary, after its front matter."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[end + 5:]
    return text


def summaries_without_body(root: Path) -> list:
    """Every stored study, opinion and documentation page whose summary holds front matter only, or is missing, as
    (the summary's path beneath the store, the work's title), in path order: the works still to read."""
    found = []
    for tree in TREES.values():
        for folder in work_folders(root / tree):
            for record_path in record_files(folder):
                record = json.loads(record_path.read_text(encoding="utf-8"))
                summary = folder / "SUMMARY_{0}.md".format(record["id"])
                if not summary.is_file() or not split_summary(summary.read_text(encoding="utf-8")).strip():
                    found.append((summary.relative_to(root).as_posix(), record.get("title") or ""))
    return sorted(found)


# --------------------------------------------------------------------------- key check


KEY_CHECKS = (("openalex", "OPENALEX_API_KEY", "OpenAlex"), ("core", "CORE_API_KEY", "CORE"),
              ("semanticscholar", "S2_API_KEY", "Semantic Scholar"))
CHECK_OPENALEX_WORK = "W4236726206"
CHECK_CORE = "https://api.core.ac.uk/v3/data-providers/4786"
CHECK_S2_DOI = "10.1509/jmr.13.0350"


def check_keys() -> list:
    """Send one small request to each platform whose key is available, with that key, through the same client the
    study search uses; return [(platform, "PASS", "FAIL: why" or "no key")]. Nothing returned holds the key."""
    results = []
    for record, variable, label in KEY_CHECKS:
        if not platform_key(record, variable):
            results.append((label, "no key"))
            continue
        try:
            if record == "openalex":
                answer = openalex_get(CHECK_OPENALEX_WORK)
            elif record == "core":
                answer = core_get(CHECK_CORE)
            else:
                answer = s2_get(S2_PAPER.format(doi=CHECK_S2_DOI))
            results.append((label, "PASS" if answer else "FAIL: the test record was not found (HTTP 404)"))
        except StudyError as err:
            results.append((label, "FAIL: " + str(err)))
    return results


# --------------------------------------------------------------------------- references


def crossref_get(doi: str) -> Optional[dict]:
    """Crossref's record of a DOI, its requests sent one at a time and CROSSREF_INTERVAL seconds apart, as its public
    pool allows; no contact details are sent."""
    with _crossref_lock:
        _reserve(_last_crossref, CROSSREF_INTERVAL, None, None)
        raw = http_get(CROSSREF_WORK.format(doi=urllib.parse.quote(doi, safe="/")), "Crossref", JSON_ACCEPT)
    try:
        return (json.loads(raw.decode("utf-8")).get("message") or {}) if raw else None
    except ValueError:
        return None


def openalex_works(kind: str, values: list) -> dict:
    """Look up works by OpenAlex ID (kind "openalex") or DOI (kind "doi"), OPENALEX_BATCH to a request, the requests
    starting OPENALEX_INTERVAL seconds apart from any thread; return
    {lowercase value: {"openalex", "doi", "title", "year"}} for the works OpenAlex has."""
    found = {}
    values = [v for v in dict.fromkeys(values) if v and not re.search(r"[|,\s]", v)]
    api_key = platform_key("openalex", "OPENALEX_API_KEY")
    for i in range(0, len(values), OPENALEX_BATCH):
        part = values[i:i + OPENALEX_BATCH]
        url = OPENALEX_LIST.format(filter=urllib.parse.quote("{0}:{1}".format(kind, "|".join(part)), safe=":|/"))
        if api_key:
            url += "&api_key=" + urllib.parse.quote(api_key, safe="")
        _reserve(_last_openalex, OPENALEX_INTERVAL, None, None)
        raw = http_get(url, "OpenAlex")
        try:
            results = json.loads(raw.decode("utf-8")).get("results") or [] if raw else []
        except ValueError:
            results = []
        for work in results:
            entry = {"openalex": (work.get("id") or "").rsplit("/", 1)[-1],
                     "doi": re.sub(r"^https?://doi\.org/", "", work.get("doi") or "", flags=re.I).lower(),
                     "title": re.sub(r"\s+", " ", work.get("display_name") or "").strip(),
                     "year": work.get("publication_year")}
            key = entry["openalex"].lower() if kind == "openalex" else entry["doi"]
            if key:
                found[key] = entry
    return found


def _clean(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if v not in (None, "", [])}


def crossref_references(message: dict) -> list:
    """The reference list a publisher filed with Crossref, in its order, each with its DOI and text."""
    entries = []
    for ref in message.get("reference") or []:
        if not isinstance(ref, dict):
            continue
        parts = [str(ref[k]) for k in ("author", "year", "article-title", "volume-title", "series-title",
                                        "journal-title", "volume", "first-page") if ref.get(k)]
        entries.append(_clean({"doi": (ref.get("DOI") or "").strip().lower(),
                               "text": re.sub(r"\s+", " ", ref.get("unstructured") or ", ".join(parts)).strip(),
                               "title": ref.get("article-title") or ref.get("volume-title") or "",
                               "year": ref.get("year")}))
    return entries


class _ReferenceParser(html.parser.HTMLParser):
    """Collect the list items, or failing those the paragraphs, under a study page's references heading."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heading, self.inside, self.items, self.paragraphs, self.current, self.tag = None, False, [], [], None, None

    def handle_starttag(self, tag, attrs):
        if re.match(r"^h[1-6]$", tag):
            if self.inside and (self.items or self.paragraphs):
                self.inside = False
            self.heading = []
        elif self.inside and tag in ("li", "p") and self.current is None:
            self.current, self.tag = [], tag

    def handle_endtag(self, tag):
        if re.match(r"^h[1-6]$", tag) and self.heading is not None:
            text = " ".join("".join(self.heading).split())
            self.heading = None
            if re.match(r"^(?:\d+\.?\s*)?(?:references|bibliography|literature cited|works cited|reference list)$",
                        text, re.I):
                self.inside = True
        elif self.current is not None and tag == self.tag:
            text = " ".join("".join(self.current).split())
            (self.items if tag == "li" else self.paragraphs).append(text)
            self.current = None

    def handle_data(self, data):
        if self.heading is not None:
            self.heading.append(data)
        elif self.current is not None:
            self.current.append(data)


def document_references(data: bytes, charset: Optional[str] = None) -> list:
    """The references listed under a study page's references heading, each with any DOI its text names."""
    parser = _ReferenceParser()
    try:
        parser.feed(decode_page(data, charset))
        parser.close()
    except Exception:  # a malformed page simply yields no references
        return []
    texts = [t for t in (parser.items or parser.paragraphs) if len(t) >= 20]
    entries = []
    for text in texts:
        doi = DOI_IN_TEXT_RE.search(text)
        entries.append(_clean({"doi": doi.group(1).rstrip(".,;)]").lower() if doi else "", "text": text}))
    return entries


def build_references(record: dict, openalex: Optional[dict], document: Optional[tuple], today: str) -> Optional[dict]:
    """The study's references for REFERENCES.json: the list its publisher filed with Crossref, with OpenAlex's IDs,
    titles and years for the cited DOIs; otherwise the works OpenAlex lists as cited; otherwise the list under the
    references heading of the study's own HTML. document is (file name, bytes) or None. None when no list is found."""
    doi = (record.get("ids") or {}).get("doi")
    source, entries = "", []
    if doi:
        message = crossref_get(doi)
        entries = crossref_references(message or {})
        source = CROSSREF_WORK.format(doi=doi) if entries else ""
        if entries:
            works = openalex_works("doi", [e["doi"] for e in entries if e.get("doi")])
            for entry in entries:
                work = works.get(entry.get("doi", ""))
                if work:
                    entry.update({"openalex": work["openalex"], "title": entry.get("title") or work["title"],
                                  "year": entry.get("year") or work["year"]})
            entries = [_clean(e) for e in entries]
    cited = [str(w).rsplit("/", 1)[-1] for w in (openalex or {}).get("referenced_works") or []]
    if not entries and cited:
        works = openalex_works("openalex", cited)
        entries = [_clean(works.get(w.lower()) or {"openalex": w}) for w in cited]
        source = OPENALEX_WORK.format(key=record["ids"].get("openalex") or "") + " referenced_works"
    if not entries and document and document[0].lower().endswith((".html", ".htm")):
        entries = document_references(document[1])
        source = document[0] if entries else ""
    if not entries:
        return None
    return {"study": record["id"], "title": record.get("title") or "", "source": source, "checked": today,
            "count": len(entries), "references": entries}


def render_summary(record: dict, fetched: str, body: str) -> str:
    ids = record["ids"]
    labels = (("arxiv", "arXiv"), ("openalex", "OpenAlex"), ("pmid", "PMID"), ("pmcid", "PMCID"))
    other = ["{0}:{1}".format(label, ids[key]) for key, label in labels
             if ids.get(key) and record["id"] != (ids[key].replace("/", "_"))]
    values = [
        ("source", record["source"]), ("id", record["id"]), ("doi", ids.get("doi") or "none"), ("other_ids", other),
        ("title", record["title"]), ("authors", record.get("authors") or []), ("published", record.get("published") or ""),
        ("venue", record.get("venue") or ""), ("url", record.get("url") or ""), ("fetched", fetched),
        ("license", record.get("license") or "unknown"), ("field", record["field"]), ("kind", record["kind"]),
        ("files", [f["name"] for f in record["files"]]), ("keywords", record.get("keywords") or []),
    ]
    lines = ["---"] + ["{0}: {1}".format(k, json.dumps(v, ensure_ascii=False)) for k, v in values] + ["---"]
    return "\n".join(lines) + "\n" + body


def _write(path: Path, data: bytes) -> None:
    fd, temp = tempfile.mkstemp(prefix=STAGE, suffix=".tmp", dir=os.fspath(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(temp, os.fspath(path))
    except Exception:
        if os.path.lexists(temp):
            os.unlink(temp)
        raise


def _rename(old: Path, new: Path) -> None:
    """Rename a folder just written; on Windows a scanner that still reads a file in it delays the rename."""
    for attempt in range(50):
        try:
            os.rename(os.fspath(old), os.fspath(new))
            return
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(0.1)


# --------------------------------------------------------------------------- command


def gather(identifier: dict) -> dict:
    """Fetch every record the study needs; nothing is written here."""
    fetched = {"arxiv_xml": None, "arxiv": None, "openalex_raw": None, "openalex": None, "csl": None}
    arxiv_id = identifier["value"] if identifier["type"] == "arxiv" else None
    if arxiv_id:
        xml = (_arxiv_cache.get(arxiv_id)
               or arxiv_get(ARXIV_API.format(arxiv_id=urllib.parse.quote(arxiv_id, safe="/."))))
        if xml is None:
            raise StudyError("arXiv's API did not answer for {0}.".format(arxiv_id))
        fetched["arxiv_xml"], fetched["arxiv"] = xml, parse_arxiv_entry(xml, arxiv_id)
        key = "doi:10.48550/arxiv." + arxiv_id
    elif identifier["type"] in ("doi", "pmid", "pmcid"):
        key = "{0}:{1}".format(identifier["type"], identifier["value"])
    else:
        key = identifier["value"]
    raw = openalex_get(key)
    if raw is not None:
        fetched["openalex_raw"], fetched["openalex"] = raw, json.loads(raw.decode("utf-8"))
    elif identifier["type"] == "doi":
        csl = http_get(DOI_CSL.format(doi=urllib.parse.quote(identifier["value"], safe="/")), "doi.org", CSL_ACCEPT)
        if csl is None:
            raise StudyError("{0} was found on neither OpenAlex nor doi.org.".format(identifier["value"]))
        try:
            fetched["csl"] = json.loads(csl.decode("utf-8"))
        except ValueError:
            raise StudyError("doi.org returned no citation record for {0}.".format(identifier["value"]))
    elif not arxiv_id:
        raise StudyError("{0} was not found on OpenAlex.".format(identifier["value"]))
    return fetched


def read_checked(source: Path, digest: Optional[str]) -> bytes:
    """A file's bytes, which must still be the ones a caller compared and approved when it gives their SHA-256."""
    data = source.read_bytes()
    if digest is not None and sha256_bytes(data) != digest:
        raise StudyError("{0} changed after it was checked; nothing was saved.".format(source))
    return data


def gather_web(identifier: dict, page_path: Optional[str], choice: Optional[str] = None,
               page_from: Optional[dict] = None) -> dict:
    """Read a web article from its address or from a page saved earlier; nothing is written here. choice is
    --page-address, as page_url takes it. page_from says what is known about a saved page: "served", the address that
    answered, "charset", which its headers declared, and "sha256", its digest when it was checked."""
    fetched = {"arxiv_xml": None, "arxiv": None, "openalex_raw": None, "openalex": None, "csl": None}
    if page_path is not None:
        source = Path(page_path)
        if not source.is_file() or _is_link(source):
            raise StudyError("--page is not a plain file: {0}".format(page_path))
        known = page_from or {}
        data, served, charset = (read_checked(source, known.get("sha256")), known.get("served") or identifier["value"],
                                 known.get("charset"))
        origin = "downloaded from {0}, copied from {1}".format(served, Path(os.path.abspath(source)).as_posix())
    else:
        data, served, charset = fetch_page(identifier["value"])
        origin = served
    if data.lstrip()[:5] == b"%PDF-":
        raise StudyError("The address serves a PDF; save the report's landing page and add the PDF with --add-file.")
    reason = not_work_page(data, charset)
    if reason:
        raise StudyError("The page for {0} is {1}, not the work; nothing was saved. Save the page from a browser once "
                         "it shows the work, and pass it with --page.".format(identifier["value"], reason))
    page = read_page(data, charset)
    try:
        declared = urllib.parse.urljoin(served, page["canonical"]) if page["canonical"] else ""
        address, unused = page_url(declared, served, choice)
    except ValueError:  # an address urllib cannot split, such as one with an unclosed [
        declared, address, unused = "", served, "it is not a web address"
    fetched.update({"web": page, "page_raw": data, "page_origin": origin, "address": address, "served": served,
                    "declared": declared, "declared_unused": unused})
    return fetched


def stored_page_source(folder: Path) -> str:
    """The address a stored web page came from: the one its source names, or, for a page copied from a file without
    one, the address its record gives the work."""
    record = json.loads(record_files(folder)[0].read_text(encoding="utf-8"))
    name = "{0}.page.html".format(record["id"])
    source = next((f.get("source") or "" for f in record.get("files", []) if f["name"] == name), "")
    return source_address(source) or (record.get("ids") or {}).get("url") or ""


def find_page(root: Path, fetched: dict, ids: dict, choice: Optional[str]) -> tuple:
    """Return (the stored folder of a fetched web page or None, whether --page-address served moves it to the page's own
    address). A page stored under the address it declares, before that address was refused, is found by it when both
    copies came from the same address, and keeps it, in ids and fetched, unless choice is "served". A stored page that
    came from another address stops the script, since a site can declare one address on several pages, unless choice
    is "declared"."""
    served = normalize_url(fetched["served"])
    existing, moves = find_existing(root, ids), False
    if existing is None and fetched["declared_unused"] and fetched["declared"]:
        try:
            declared = normalize_url(fetched["declared"])
        except StudyError:
            return None, False
        stored = find_existing(root, {"url": declared})
        if stored is None or normalize_url(stored_page_source(stored)) != served:
            return None, False
        existing, moves = stored, choice == "served"
        if not moves:
            ids["url"], fetched["address"] = declared, fetched["declared"]
            fetched["kept_address"] = True
    if existing is not None and choice != "declared":
        source = stored_page_source(existing)
        if normalize_url(source) != served:
            raise StudyError(
                "{0} holds the page from {1}, and this one comes from {2}, though both go by the address {3}; nothing "
                "was saved. Compare the two. When this one should replace the stored one, pass --page-address declared. "
                "When they are two pages, pass --page-address served, and when that stops here too, save the stored "
                "one again with it first.".format(existing, source, fetched["served"], ids["url"]))
    return existing, moves


def address_note(fetched: dict, old_id: Optional[str]) -> str:
    """What to tell about a web page's address when the one the page declares was refused, or "". old_id is the ID the
    stored page had when --page-address served moved it to its own address."""
    if not fetched["declared_unused"]:
        return ""
    if fetched.get("kept_address"):
        return ("the page declares the address {0}, which would not be used now because {1}; the record was saved under "
                "it earlier and keeps it. If it is wrong, --page-address served moves the record to {2}.".format(
                    fetched["declared"], fetched["declared_unused"], fetched["served"]))
    return "the page declares the address {0}, not used because {1}; {2} {3}.".format(
        fetched["declared"] or fetched["web"]["canonical"], fetched["declared_unused"],
        "the record moved from {0} to".format(old_id) if old_id else "the page is saved under", fetched["served"])


def build_ids(identifier: dict, fetched: dict) -> dict:
    ids = {kind: None for kind in ID_KINDS}
    if fetched.get("web"):
        ids["url"] = normalize_url(fetched["address"])
        return ids
    if fetched["openalex"]:
        ids.update({k: v for k, v in openalex_ids(fetched["openalex"]).items() if v})
    ids[identifier["type"]] = identifier["value"]
    if fetched["arxiv"] and fetched["arxiv"]["doi"] and not ARXIV_DOI_RE.match(fetched["arxiv"]["doi"]):
        ids["doi"] = ids["doi"] or fetched["arxiv"]["doi"]
    return ids


def work_title(id_kind: str, fetched: dict) -> str:
    if fetched.get("web"):
        return fetched["web"]["title"]
    if id_kind == "arxiv" and fetched["arxiv"]:
        return fetched["arxiv"]["title"]
    title = ((fetched["openalex"] or {}).get("display_name") or (fetched["openalex"] or {}).get("title") or "")
    return (re.sub(r"\s+", " ", title).strip() or csl_text((fetched["csl"] or {}).get("title"))
            or (fetched["arxiv"] or {}).get("title", ""))


def comparable_title(title: str) -> str:
    """A title's words alone: markup, entities, accents, case and punctuation removed, so two spellings of one title
    compare equal and a changed word or a trailing footnote mark does not."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", title or ""))
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", text.casefold()))


def work_venue(work: dict, pmid: Optional[str]) -> str:
    """Where the work appeared: OpenAlex's primary source, unless that source is a repository and OpenAlex does not type
    the work as a preprint. Then the journal, conference or book series among its other locations, else, for a work
    with a PubMed ID, PubMed's abbreviation of its journal; a repository with neither stays."""
    primary = (work.get("primary_location") or {}).get("source") or {}
    name = re.sub(r"\s+", " ", primary.get("display_name") or "").strip()
    if not name or primary.get("type") != "repository" or work.get("type") == "preprint":
        return name
    for location in work.get("locations") or []:
        source = (location or {}).get("source") or {}
        published = re.sub(r"\s+", " ", source.get("display_name") or "").strip()
        if source.get("type") in VENUE_SOURCE_TYPES and published:
            return published
    if pmid:
        try:
            journal = pubmed_journal(pmid)
        except StudyError as err:
            print("note: PubMed gave no journal for PMID {0} ({1}); the venue stays {2}.".format(pmid, err, name),
                  file=sys.stderr)
            journal = ""
        if journal:
            return journal
    return name


def work_authors(fetched: dict) -> list:
    """A scholarly work's authors from its fetched records: arXiv's, else OpenAlex's, else the DOI agency's."""
    return ((fetched.get("arxiv") or {}).get("authors")
            or [((a.get("author") or {}).get("display_name") or "")
                for a in (fetched.get("openalex") or {}).get("authorships") or []]
            or csl_authors(fetched.get("csl") or {}))


def work_published(fetched: dict) -> str:
    """A scholarly work's date from its fetched records, in work_authors' order."""
    return ((fetched.get("arxiv") or {}).get("published") or (fetched.get("openalex") or {}).get("publication_date")
            or csl_date(fetched.get("csl") or {}) or "")


def _pause_state(root: Path) -> dict:
    """The store root's PAUSE_FILE, checked: when its last save ended, the pace factor, the wall and its re-test, and
    the time no save may start before; {} when it is missing or not a pace this script wrote."""
    try:
        state = json.loads((Path(root) / PAUSE_FILE).read_text(encoding="utf-8"))
        checked = {"ended": float(state["ended"]), "factor": float(state["factor"]),
                   "wall": None if state["wall"] is None else float(state["wall"]),
                   "retest_after": float(state["retest_after"]),
                   "retest_at": None if state["retest_at"] is None else float(state["retest_at"]),
                   "not_before": float(state["not_before"])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    factors_ok = 1.0 <= checked["factor"] <= PAUSE_FACTOR_MAX and (
        checked["wall"] is None or 1.0 <= checked["wall"] <= PAUSE_FACTOR_MAX)
    retest_ok = PAUSE_RETEST_FIRST <= checked["retest_after"] <= PAUSE_RETEST_MAX
    return checked if factors_ok and retest_ok and all(
        v is None or v == v and abs(v) != float("inf") for v in checked.values()) else {}


def pause_before_work(root: Path, sleep: Optional[Callable] = None, clock: Optional[Callable] = None,
                      pick: Optional[Callable] = None) -> float:
    """Wait until a random WORK_PAUSE times the pace factor after the previous save in the store root ended, and no
    sooner than a Retry-After asked, as its PAUSE_FILE records; return the seconds waited: none for a store without
    one or when that time has passed. A clock set back never makes a wait longer than the pause or PAUSE_WAIT_MAX."""
    sleep, clock, pick = sleep or time.sleep, clock or time.time, pick or random.uniform
    state = _pause_state(root)
    if not state:
        return 0.0
    low, high = WORK_PAUSE[0] * state["factor"], WORK_PAUSE[1] * state["factor"]
    now = clock()
    wait = max(state["ended"] + pick(low, high) - now, state["not_before"] - now)
    wait = min(wait, max(high, min(state["not_before"] - state["ended"], PAUSE_WAIT_MAX)))
    if wait <= 0:
        return 0.0
    print("waiting {0:.0f} s after the previous save (pauses now {1:.0f} to {2:.0f} s), as a person finding one study "
          "after another would".format(wait, low, high), file=sys.stderr)
    sleep(wait)
    return wait


def mark_work_done(root: Path, refused: bool = False, retry_after: float = 0.0,
                   clock: Optional[Callable] = None) -> None:
    """Record in the store root's PAUSE_FILE that a save has just ended, when the store exists, with the pace for the
    next saves. After a refusal the factor doubles, up to PAUSE_FACTOR_MAX, the refused factor becomes the wall, the
    re-test time is set, doubled first when the refusal came below a remembered wall, and a Retry-After becomes the
    earliest next start. After a clean save the factor is divided by PAUSE_SPEED_UP, held at the wall times
    PAUSE_WALL_MARGIN until the re-test time, and once it is below the wall after that time the wall is forgotten. A
    tree folder given as the store, which the save refuses, gets nothing."""
    root = Path(root)
    if not root.is_dir() or root.name.lower() in TREES.values():
        return
    now = (clock or time.time)()
    state = _pause_state(root) or {"factor": 1.0, "wall": None, "retest_after": PAUSE_RETEST_FIRST, "retest_at": None,
                                   "not_before": 0.0}
    factor, wall, retest_after, retest_at = state["factor"], state["wall"], state["retest_after"], state["retest_at"]
    not_before = state["not_before"]
    retesting = wall is not None and factor <= wall  # this save ran at or below the remembered refused pace
    if refused:
        if retesting:  # the re-test failed, so the next one waits twice as long
            retest_after = min(PAUSE_RETEST_MAX, retest_after * 2)
        wall, factor = factor, min(PAUSE_FACTOR_MAX, factor * PAUSE_SLOW_DOWN)
        retest_at = now + retest_after
        if retry_after > 0:  # the service named the least time before it wants to be asked again
            not_before = max(not_before, now + min(retry_after, PAUSE_WAIT_MAX))
    elif retesting:  # the re-test passed: the refused pace is forgotten
        wall, retest_after, retest_at = None, PAUSE_RETEST_FIRST, None
        factor = max(1.0, factor / PAUSE_SPEED_UP)
    else:
        holding = wall is not None and retest_at is not None and now < retest_at
        floor = min(PAUSE_FACTOR_MAX, wall * PAUSE_WALL_MARGIN) if holding else 1.0
        factor = max(1.0, floor, factor / PAUSE_SPEED_UP)
    factor = 1.0 if factor < 1.02 else factor
    record = {"ended": round(now, 3), "factor": round(factor, 4), "wall": wall, "retest_after": retest_after,
              "retest_at": None if retest_at is None else round(retest_at, 3), "not_before": round(not_before, 3)}
    _write(root / PAUSE_FILE, (json.dumps(record) + "\n").encode("utf-8"))


@contextlib.contextmanager
def store_turn(root: Path, record: bool = True):
    """One turn in a store: wait for a save another command has running there, then as pause_before_work says, and
    record at the end when it ended and whether a service refused a request during it; record False keeps only a refusal.
    A store that does not exist yet has no turns: the save makes it, and takes the lock before it writes there. Yields
    whether the turn holds the lock."""
    root = Path(root)
    check_store(root)
    busy = "another save in {0} is running; waiting for it to end".format(root)
    held = root.is_dir()
    with locked(root / STORE_LOCK, busy) if held else contextlib.nullcontext():
        pause_before_work(root)
        refusals, _refusals[1] = _refusals[0], 0.0
        try:
            yield held
        finally:
            refused = _refusals[0] > refusals
            if refused or record:
                mark_work_done(root, refused=refused, retry_after=_refusals[1])


def save_study(value: str, out_dir: Path, field: Optional[str] = None, add_files: tuple = (), want_document: bool = True,
               plan: bool = False, today: Optional[str] = None, kind: Optional[str] = None,
               page: Optional[str] = None, name: Optional[str] = None, links: tuple = (),
               title: Optional[str] = None, downloaded_from: Optional[str] = None,
               page_address: Optional[str] = None, confirmed: Optional[str] = None,
               version: Optional[str] = None, page_from: Optional[dict] = None) -> dict:
    """Save one work as _save_one does, in a turn of its own in the store (see store_turn), starting a random pause after
    the previous save there ended and recording when this one ends and whether a service refused a request during it,
    whether it succeeds or fails; --plan neither waits nor records."""
    options = dict(field=field, add_files=add_files, want_document=want_document, plan=plan, today=today, kind=kind,
                   page=page, name=name, links=links, title=title, downloaded_from=downloaded_from,
                   page_address=page_address, confirmed=confirmed, version=version, page_from=page_from)
    if plan:
        return _save_one(value, out_dir, **options)
    with store_turn(Path(out_dir)) as held:
        return _save_one(value, out_dir, new_store=not held, **options)


def _save_one(value: str, out_dir: Path, field: Optional[str] = None, add_files: tuple = (), want_document: bool = True,
              plan: bool = False, today: Optional[str] = None, kind: Optional[str] = None,
              page: Optional[str] = None, name: Optional[str] = None, links: tuple = (),
              title: Optional[str] = None, downloaded_from: Optional[str] = None,
              page_address: Optional[str] = None, confirmed: Optional[str] = None,
              version: Optional[str] = None, page_from: Optional[dict] = None, new_store: bool = False) -> dict:
    """Fetch one study, opinion or documentation page and save or update its folder; return what was written. links,
    (label, address) pairs, are tried for the study itself after the platforms find no copy. title, the work's title
    as published, replaces the source's and is recorded as given. downloaded_from, the web address the added files
    were downloaded from, such as a ResearchGate page, is recorded in each added file's source. page_address,
    "declared" or "served", settles which address names a web page (see page_url and find_page). An added file that
    becomes the study itself must match the record (see check_identity): another work's is refused, and a doubtful one
    is saved only with confirmed, who decided that it is the study and why. version names the version of that file, one
    of study_identity.VERSIONS, when a person or an agent read it there. An added file is a path, (name, path) or (name,
    path, its SHA-256 when it was checked); page_from says as much about page, as gather_web takes it."""
    given_name = name
    given_title = None if title is None else re.sub(r"\s+", " ", title).strip()
    if given_title is not None and not comparable_title(given_title):
        raise StudyError("--title must hold the work's title: {0!r}".format(title))
    today = today or time.strftime("%Y-%m-%d")
    root = Path(out_dir)
    if root.name.lower() in TREES.values():
        raise StudyError("--out-dir is the research store, which holds studies/, opinions/ and documentation/, "
                         "not {0}".format(root))
    if kind is not None and kind not in TREES:
        raise StudyError("--kind must be study, opinion or documentation: {0!r}".format(kind))
    identifier = parse_identifier(value)
    if page is not None and identifier["type"] != "web":
        raise StudyError("--page is only for a web article's address.")
    if page_address is not None and (identifier["type"] != "web" or page_address not in ("declared", "served")):
        raise StudyError("--page-address is declared or served, and only for a web article's address.")
    if downloaded_from is not None:
        parts = urllib.parse.urlsplit(downloaded_from)
        if not add_files:
            raise StudyError("--downloaded-from names where the files --add-file brings came from; give --add-file.")
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise StudyError("--downloaded-from must be the http(s) address the file was downloaded from: {0!r}".format(
                downloaded_from))
    if version is not None and version not in study_identity.VERSIONS:
        raise StudyError("--copy-version is {0}: {1!r}".format(", ".join(study_identity.VERSIONS), version))
    for value_given, flag in ((confirmed, "--confirmed"), (version, "--copy-version")):
        if value_given is not None and not (value_given.strip() and add_files):
            raise StudyError("{0} says something about the file --add-file brings; give both.".format(flag))
    locals_read = []
    for item in add_files:
        name, path, digest = (item + (None,))[:3] if isinstance(item, tuple) else (None, item, None)
        source = Path(path)
        if not source.is_file() or _is_link(source):
            raise StudyError("--add-file is not a plain file: {0}".format(path))
        name = name or source.name
        if not FILE_NAME_RE.match(name):
            raise StudyError("File name must be letters, digits, '.', '_' or '-', start with a letter or digit and be at "
                             "most 120 characters: {0!r}".format(name))
        data = read_checked(source, digest)
        reason = unfinished(source.name, data) or (not_work_page(data) if _is_html(name, data) else "")
        if reason:
            raise StudyError("--add-file {0} is {1}, not the work; nothing was saved.".format(path, reason))
        locals_read.append((name, data, Path(os.path.abspath(source)).as_posix()))
    fetched = (gather_web(identifier, page, page_address, page_from) if identifier["type"] == "web"
               else gather(identifier))
    web = fetched.get("web")
    ids = build_ids(identifier, fetched)
    existing, moves = find_page(root, fetched, ids, page_address) if web else (find_existing(root, ids), False)
    id_kind, folder_id = primary_id(ids)

    def classify(custom: Optional[str], title: str) -> tuple:
        if web:
            return web_kind(web, custom)
        return (custom, "custom") if custom else resolve_kind(title, ids, fetched["openalex"], fetched["csl"])

    record, record_path, moved_from, old_id = None, None, None, None
    if existing is not None:
        records = record_files(existing)
        if len(records) != 1:
            raise StudyError("{0} must hold exactly one .study.json, .opinion.json or .documentation.json record.".format(
                existing))
        record_path = records[0]
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if moves:  # --page-address served: the page goes from the address it declares to its own, and so does its ID
            old_id, record["id"] = record["id"], folder_id
            record["ids"]["url"] = ids["url"]
        for key, stored in (record.get("ids") or {}).items():
            if stored and ids.get(key) and stored.lower() != ids[key].lower():
                raise StudyError("Stored {0} {1} differs from fetched {2} in {3}".format(key, stored, ids[key], existing))
        record["ids"] = {k: (record["ids"].get(k) or ids.get(k)) for k in ID_KINDS}
        folder_id = record["id"]
        tree_kind = tree_of(root, existing)
        stored_kind = record.get("kind")
        if stored_kind and stored_kind != tree_kind:
            raise StudyError("{0} records the kind {1} but sits in {2}/; move it or fix its record.".format(
                existing, stored_kind, TREES[tree_kind]))
        if kind and kind != stored_kind:
            new_kind, basis = classify(kind, record.get("title", ""))
        elif stored_kind:
            if web:
                web_kind(web, stored_kind)
            new_kind, basis = stored_kind, record.get("kind_basis") or ""
        else:
            new_kind, basis = classify(None, record.get("title", ""))
        folder_name, name_basis = existing.name, record.get("name_basis") or "title"
        if given_name is not None and given_name != existing.name:  # --name renames a stored work's folder
            folder_name, name_basis = work_folder_name("", None, store_names(root), given_name)
        study_dir = root / TREES[new_kind] / existing.parent.relative_to(root / TREES[tree_kind]) / folder_name
        if study_dir != existing:
            moved_from = existing
            if os.path.lexists(study_dir):
                raise StudyError("{0} already exists, so {1} cannot move there.".format(study_dir, existing))
    else:
        title = given_title or work_title(id_kind, fetched)
        new_kind, basis = classify(kind, title)
        folder, field_name, subfield_name, field_source = resolve_field(field, fetched["openalex"], web=bool(web))
        site = site_words(web.get("site") or "", fetched["address"]) if web else None
        folder_name, name_basis = work_folder_name(title, site, store_names(root), given_name)
        study_dir = root / TREES[new_kind] / folder / folder_name
        record = {"id": folder_id, "title": title, "field": folder, "field_name": field_name,
                  "subfield_name": subfield_name, "field_source": field_source, "ids": ids, "files": []}
    record["folder_name"], record["name_basis"] = folder_name, name_basis
    # The record keeps its first title; a scholarly source's different current title is reported, never taken, and
    # --title records the title as published.
    title_current = ""
    if given_title is not None:
        record["title"], record["title_basis"] = given_title, "given"
    elif existing is not None and not web and record.get("title_basis") != "given":
        source_title = work_title(id_kind, fetched)
        if source_title and comparable_title(source_title) != comparable_title(record.get("title", "")):
            title_current = source_title
    current_dir = existing if existing is not None else study_dir
    record["kind"], record["kind_basis"] = new_kind, basis
    openalex = fetched["openalex"] or {}
    topic = openalex.get("primary_topic") or {}
    arxiv_meta = fetched["arxiv"] or {}
    csl = fetched["csl"] or {}
    page_meta = web or {}
    page_type = next((t for t in page_meta.get("ld_types", []) if t in ARTICLE_LD_TYPES | DOC_LD_TYPES
                      | {"ScholarlyArticle"}), "") or ("og:" + page_meta["og_type"] if page_meta.get("og_type")
                                                       else "webpage" if web else "")
    record.update({
        "source": ("web" if web else "arXiv" if record["id"] == (record["ids"].get("arxiv") or "").replace("/", "_")
                   else "OpenAlex" if fetched["openalex"] or record.get("source") == "OpenAlex" else "doi.org"),
        "arxiv_primary_category": arxiv_meta.get("primary_category") or record.get("arxiv_primary_category") or "",
        "openalex_primary_topic": {k: ((topic.get(k) or {}).get("display_name") if k != "topic" else topic.get("display_name"))
                                   for k in ("topic", "subfield", "field", "domain")} if topic else record.get("openalex_primary_topic"),
        "openalex_topic_score": topic.get("score", record.get("openalex_topic_score")),
        "authors": page_meta.get("authors") or work_authors(fetched) or record.get("authors", []),
        "published": page_meta.get("published") or work_published(fetched) or record.get("published", ""),
        "venue": (page_meta.get("site") or work_venue(openalex, record["ids"].get("pmid"))
                  or csl_text(csl.get("container-title")) or record.get("venue", "")),
        "type": page_type or openalex.get("type") or csl.get("type") or record.get("type", ""),
        "license": ((openalex.get("primary_location") or {}).get("license")
                    or ((csl.get("license") or [{}])[0] or {}).get("URL") or record.get("license", "")),
        "keywords": page_meta.get("keywords") or [k.get("display_name") for k in openalex.get("keywords") or []
                                                  if k.get("display_name")] or record.get("keywords", []),
        "open_access": ({"is_oa": bool((openalex.get("open_access") or {}).get("is_oa")),
                         "oa_status": (openalex.get("open_access") or {}).get("oa_status") or ""}
                        if openalex.get("open_access") else record.get("open_access")),
    })
    if record["open_access"] is None:
        record.pop("open_access")
    record["url"] = (fetched["address"] if web
                     else ARXIV_ABS.format(arxiv_id=record["ids"]["arxiv"]) if record["source"] == "arXiv"
                     else "https://doi.org/" + record["ids"]["doi"] if record["ids"].get("doi")
                     else "https://openalex.org/" + (record["ids"].get("openalex") or ""))

    # A folder holds the work's one record, the work itself, a study's REFERENCES.json and the summary: what the
    # record needs from OpenAlex, arXiv, doi.org or the page is read into it, and those lookups are not kept.
    writes = []
    if web:
        writes.append(("{0}.page.html".format(folder_id), fetched["page_raw"], fetched["page_origin"]))
        record["document"] = "{0}.page.html".format(folder_id)
    record_name = folder_id + RECORD_SUFFIXES[new_kind]
    reserved = ({name for name, _, _ in writes} | {folder_id + suffix for suffix in RECORD_SUFFIXES.values()}
                | {"SUMMARY_{0}.md".format(folder_id), REFERENCES_FILE})
    copies, skipped, given = [], [], {}  # given: the source of each file --add-file names, copied now or held already
    for name, data, source in locals_read:
        if name in reserved:
            raise StudyError("--add-file {0} would replace a record the script writes.".format(source))
        target = current_dir / name
        if target.exists() and target.read_bytes() != data:
            raise StudyError("{0} already holds a different {1}; rename the file to add it.".format(study_dir, name))
        # The study itself is held under the work's ID: the same bytes under another name are not kept twice.
        twins = [name, folder_id + ".pdf", folder_id + ".html"]
        twin = next((n for n in twins if (current_dir / n).is_file() and (current_dir / n).read_bytes() == data), None)
        if twin:
            given[twin] = source
            if twin not in skipped:
                skipped.append(twin)
            continue
        if any(c[0] == name for c in copies):
            raise StudyError("Two --add-file paths share the name {0}.".format(name))
        given[name] = source
        copies.append((name, data, ("downloaded from {0}, ".format(downloaded_from) if downloaded_from else "")
                       + "copied from " + source))

    # The study itself: a file the work already has or gains in this run, otherwise an open copy found online. A copy
    # held under another name takes the study's own, <id>.html or <id>.pdf.
    tried, renames = [], []
    if old_id:  # the record file itself is written under the new ID and the old one removed, as when a kind changes
        renames = [(old, new) for old, new in (("{0}.page.html".format(old_id), "{0}.page.html".format(folder_id)),
                                               ("SUMMARY_{0}.md".format(old_id), "SUMMARY_{0}.md".format(folder_id)))
                   if (current_dir / old).is_file()]
    if new_kind == "study" and want_document and not web:
        available = {}
        if existing is not None:
            for entry in record.get("files", []):
                if (existing / entry["name"]).is_file():
                    available[entry["name"]] = lambda path=existing / entry["name"]: path.read_bytes()
        for name in skipped:
            available[name] = lambda path=current_dir / name: path.read_bytes()
        for name, data, _ in copies:
            available[name] = lambda data=data: data
        stored, found_check = record.get("document"), {}
        held = stored if stored in available else held_document(available)
        # A file that becomes the study itself in this run must be the study, and so must the study when its file is
        # given again with a version or a confirmation, which then replace the ones in its record.
        if held and (held != stored or held in given and (version or confirmed)):
            added, earlier = given.get(held), record.get("document_check") or {}
            entry = next((f for f in record.get("files", []) if f["name"] == held), {})
            confirmed = confirmed or (earlier.get("confirmed") if held == stored else None)
            origin = downloaded_from if added and downloaded_from else source_address(entry.get("source") or "")
            verdict = check_identity(record, available[held](), origin or "", version if added else None)
            doubt = "; ".join(verdict["why"])
            if verdict["verdict"] == "mismatch" or verdict["verdict"] == "unsure" and not (added and confirmed):
                if added:
                    raise StudyError("--add-file {0} {1}: {2}; nothing was saved.{3}".format(
                        added, "is another work, not {0!r}".format(record.get("title", ""))
                        if verdict["verdict"] == "mismatch" else "may not be {0!r}".format(record.get("title", "")), doubt,
                        "" if verdict["verdict"] == "mismatch" else " Compare the two, and when the owner decides that "
                        "it is the study, give --confirmed with who decided and why."))
                tried.append({"source": "the work's folder", "url": "", "result": "{0} is not taken as the study: {1}".format(
                    held, doubt)})
                held = None
            else:
                found_check["found"] = dict(verdict, **({"confirmed": confirmed.strip()} if verdict["verdict"] == "unsure"
                                                        else {}))
        if held:
            canonical = "{0}.{1}".format(folder_id, "html" if held.lower().endswith((".html", ".htm")) else "pdf")
            free = not os.path.lexists(current_dir / canonical) or (   # a stopped save can have left its copy there
                (current_dir / canonical).is_file() and (current_dir / canonical).read_bytes() == available[held]())
            if held != canonical and canonical not in available and free:
                added = next((i for i, c in enumerate(copies) if c[0] == held), None)
                if added is not None:
                    copies[added] = (canonical,) + copies[added][1:]
                else:
                    renames.append((held, canonical))
                held = canonical
            record["document"] = held
        elif plan:  # a plan reads the records but fetches no copy: it lists the addresses a run tries first
            html_urls, pdf_urls = document_sources(record["ids"], arxiv_meta, openalex)
            tried += [{"source": label, "url": url, "result": unrequested(url) or "not fetched in a plan"}
                      for label, url in html_urls + pdf_urls + list(links)]
            record["document"] = ""
        else:
            found, searched = find_document(record["ids"], arxiv_meta, openalex, links, record, found_check)
            tried += searched
            name = found and "{0}.{1}".format(folder_id, found[0])
            if name and (name in available or name in reserved or os.path.lexists(current_dir / name)):
                name = "{0}.study-copy.{1}".format(folder_id, found[0])
            record["document"] = name or ""
            if found:
                writes.append((name, found[1], found[2]))
        if found_check.get("found"):  # what the copy was compared with, and which version it is
            record["document_check"] = dict(found_check["found"], checked=today)
        if record["document"]:
            record.pop("document_search", None)
        else:
            record["document_search"] = {"checked": today, "tried": tried}
            if unanswered_sources(tried):  # the search is incomplete: "no copy" is not known yet
                record["document_search"]["unanswered"] = unanswered_sources(tried)

    # A study's references, once: the list its publisher filed with Crossref, OpenAlex's cited works, or its own HTML.
    if new_kind == "study" and (current_dir / REFERENCES_FILE).is_file():
        record.pop("references_search", None)
    elif new_kind == "study":
        document, doc_name = None, record.get("document") or ""
        if doc_name:
            data = next((d for n, d, _ in writes + copies if n == doc_name), None)
            source_name = next((old for old, new in renames if new == doc_name), doc_name)
            if data is None and (current_dir / source_name).is_file():
                data = (current_dir / source_name).read_bytes()
            document = (doc_name, data) if data is not None else None
        try:
            references, why = build_references(record, openalex, document, today), "no reference list was found"
        except StudyError as err:
            references, why = None, str(err)
        if references:
            writes.append((REFERENCES_FILE, json_text(references).encode("utf-8"), references["source"]))
            record.pop("references_search", None)
        else:
            record["references_search"] = {"checked": today, "result": why}

    files = {f["name"]: f for f in record.get("files", [])}
    for old, new in renames:
        if old in files:
            files[new] = dict(files.pop(old), name=new)
    for name, data, source in writes + copies:
        files[name] = {"name": name, "sha256": sha256_bytes(data), "source": source, "saved": today}
    for name in skipped if downloaded_from else [n for n in skipped if dict(renames).get(n, n) not in files]:
        # The same bytes, not copied again: the address is still recorded, and so is a file a stopped save left unlisted.
        final = dict(renames).get(name, name)   # under the name the file ends with; its bytes are read where it is now
        held = files.get(final) or {"name": final, "sha256": sha256_bytes((current_dir / name).read_bytes()),
                                    "source": "", "saved": today}
        recorded = downloaded_addresses(held["source"])
        if not downloaded_from:
            files[final] = dict(held, source=held["source"] or "copied from " + given[name])
        elif downloaded_from not in recorded:   # each address once; the earlier ones stay
            files[final] = dict(held, source="downloaded from {0}".format(downloaded_from)
                               + (", " + held["source"] if held["source"] else ""))
    kept = {n for n, _, _ in writes + copies} | {new for _, new in renames}
    record["files"] = sorted((f for n, f in files.items() if n in kept or (current_dir / n).is_file()),
                             key=lambda f: f["name"])
    summary_path = current_dir / "SUMMARY_{0}.md".format(folder_id)
    held_summary = current_dir / "SUMMARY_{0}.md".format(old_id or folder_id)
    body = split_summary(held_summary.read_text(encoding="utf-8")) if held_summary.exists() else ""
    outputs = writes + copies + [(summary_path.name, render_summary(record, today, body).encode("utf-8"), ""),
                                 (record_name, json_text(record).encode("utf-8"), "")]   # the record last: see _publish
    result = {"directory": study_dir, "existing": existing is not None, "moved_from": moved_from, "id": folder_id,
              "field": record["field"], "kind": new_kind, "files": [name for name, _, _ in outputs],
              "skipped": skipped, "record": record, "tried": tried, "renamed": renames, "title_current": title_current,
              "address_note": address_note(fetched, old_id) if web else ""}
    if plan:
        return result

    first = contextlib.nullcontext()
    if new_store:   # planned without the lock, since there was no store to hold it in
        root.mkdir(parents=True, exist_ok=True)
        first = locked(root / STORE_LOCK, "another save in {0} is running; waiting for it to end".format(root))
    _require_plain(root, "research store root", root)
    with first:
        if new_store and any((root / tree).exists() for tree in TREES.values()):
            raise StudyError("Another command saved a work in the new store {0} meanwhile; run this save again.".format(root))
        _publish(root, root / TREES[new_kind], study_dir, moved_from, renames, outputs, record_path)
    return result


def _publish(root: Path, tree_dir: Path, study_dir: Path, moved_from: Optional[Path], renames: list, outputs: list,
             record_path: Optional[Path]) -> None:
    """Write a planned save. outputs, (name, bytes, source), end with the record. A new work's folder appears whole. In a
    stored work's folder the record is written last and in place of the old one, so until then the old record and all it
    names are still there, and a save that was stopped is made again from them. Only after it do the old names go."""
    levels = [(tree_dir, "tree folder")]
    for part in study_dir.parent.relative_to(tree_dir).parts:
        levels.append((levels[-1][0] / part, "field folder"))
    for folder_path, label in levels:
        _require_plain(folder_path, label, root)
        if not folder_path.exists():
            folder_path.mkdir()
    if moved_from is not None:
        old_tree = root / TREES[tree_of(root, moved_from)]
        os.rename(os.fspath(moved_from), os.fspath(study_dir))
        parent = moved_from.parent
        while parent != old_tree:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    _require_plain(study_dir, "work folder", root)
    if not study_dir.exists():  # a new work's folder appears whole, so a stop never leaves a part of one
        stage = study_dir.with_name(STAGE + os.urandom(4).hex())
        stage.mkdir()
        try:
            for name, data, _ in outputs:
                (stage / name).write_bytes(data)
            _rename(stage, study_dir)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        return
    record_name, record_data, _ = outputs[-1]
    files = {name: data for name, data, _ in outputs[:-1]}
    for old, new in renames:
        if _is_link(study_dir / old):
            raise StudyError("Cannot rename {0} to {1} in {2}.".format(old, new, study_dir))
        if new not in files:
            files[new] = (study_dir / old).read_bytes()
            if (study_dir / new).is_file() and (study_dir / new).read_bytes() != files[new]:
                raise StudyError("Cannot rename {0} to {1} in {2}.".format(old, new, study_dir))
    for name in [*files, record_name]:
        target = study_dir / name
        if _is_link(target) or (target.exists() and not target.is_file()):
            raise StudyError("Not a plain file: {0}".format(target))
    for name, data in files.items():
        _write(study_dir / name, data)
    current = study_dir / (record_path.name if record_path is not None else record_name)
    _write(current, record_data)
    if current.name != record_name:   # one step, so the folder never holds two records
        os.replace(os.fspath(current), os.fspath(study_dir / record_name))
    for old, _ in renames:
        if old not in files:
            (study_dir / old).unlink()


def read_links(path: Path) -> dict:
    """Read a links file: a JSON object from each work's scholarly ID (DOI, arXiv, OpenAlex, PMC or PubMed ID) to the
    addresses to try for the study itself, each an address or {"url": address, "found_by": where it was found}.
    Return {ID: [(label, address)]}, the label being "<found_by> link" or "link"."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise StudyError("Cannot read the links file {0}: {1}".format(path, err))
    if not isinstance(data, dict) or not data:
        raise StudyError("The links file must hold a JSON object from each work's ID to its addresses.")
    found = {}
    for value, items in data.items():
        if parse_identifier(value)["type"] == "web":
            raise StudyError("A links file names each work by a scholarly ID, not a web address: {0!r}".format(value))
        if not isinstance(items, list):
            raise StudyError("The links for {0} are not a list.".format(value))
        pairs = []
        for item in items:
            url, found_by = (item, "") if isinstance(item, str) else (None, "")
            if isinstance(item, dict):
                url, found_by = item.get("url"), str(item.get("found_by") or "").strip()
            if not isinstance(url, str) or urllib.parse.urlsplit(url.strip()).scheme not in ("http", "https"):
                raise StudyError("A link for {0} is not an http(s) address: {1!r}".format(value, url))
            pair = (found_by + " link" if found_by else "link", url.strip())
            if pair not in pairs:
                pairs.append(pair)
        found[value] = pairs
    return found


def save_linked(path: Path, out_dir: Path, plan: bool = False) -> list:
    """Save every work a links file names with its links (see save_study), one at a time, works already stored first,
    after one prefetch of their DOIs and of their arXiv records. Return [(ID, result or None, why it failed or "")],
    one failure never stopping the rest; once arXiv refuses, the works still to come name the refusal without asking
    arXiv again."""
    entries = read_links(path)
    idents = {value: parse_identifier(value) for value in entries}
    root = Path(out_dir)
    # The batch's own requests wait their turn too, and a refusal of one slows the saves that follow.
    with contextlib.nullcontext() if plan else store_turn(root, record=False):
        prefetch([ident["value"] for ident in idents.values() if ident["type"] == "doi"])
        prefetch_arxiv([ident["value"] for ident in idents.values() if ident["type"] == "arxiv"])
    index = index_store(root) if root.is_dir() else {}
    stored = [v for v in entries if any(index.get(key) for key in id_keys({idents[v]["type"]: idents[v]["value"]}))]
    results = []
    for value in stored + [v for v in entries if v not in stored]:
        try:
            results.append((value, save_study(value, root, plan=plan, links=tuple(entries[value])), ""))
        except StudyError as err:
            results.append((value, None, str(err)))
        except Exception as err:  # one work's failure is reported and the batch goes on
            results.append((value, None, "{0}: {1}".format(type(err).__name__, err)))
    return results


def main(argv=None) -> int:
    try:
        return run_command(argv)
    finally:
        use_store(None)


def run_command(argv: Optional[list]) -> int:
    urllib.request.install_opener(urllib.request.build_opener(UnrequestedRedirects))
    parser = argparse.ArgumentParser(description="Save one study, opinion or documentation page into the research store.")
    parser.add_argument("study", nargs="?",
                        help="arXiv ID, DOI, OpenAlex, PMC or PubMed ID, bare or as a URL, or a web article's address")
    parser.add_argument("--out-dir", type=Path, help="the research store, $RESEARCH, which holds a tree for each kind")
    parser.add_argument("--field", help="custom field when the source has none that fits: <main subject>/<sub topic>, "
                                        "or an OpenAlex subfield's slug")
    parser.add_argument("--kind", choices=sorted(TREES), help="the work's kind, when its own type does not decide it")
    parser.add_argument("--name", help="the work's folder name, 1 to {0} words joined by -, when its title gives none "
                                       "that fits or that is free; on a stored work, renames its folder".format(
                                           NAME_MAX_WORDS))
    parser.add_argument("--title", help="the work's title as published, after reading the work, when the source's "
                                        "title is wrong; recorded as given, and on a stored work it replaces the title")
    parser.add_argument("--page", help="a web article's page saved earlier, read instead of fetching the address")
    parser.add_argument("--page-address", choices=("declared", "served"),
                        help="the address that names a web page, after comparing the pages: declared, the one the page "
                             "gives, which also replaces a stored page that came from another address, or served, the "
                             "one it came from, which also moves a stored page there")
    parser.add_argument("--add-file", action="append", default=[], help="local file to copy into the work's folder")
    parser.add_argument("--add-file-as", nargs=2, action="append", default=[], metavar=("NAME", "PATH"),
                        help="local file to copy into the work's folder under NAME")
    parser.add_argument("--downloaded-from", metavar="ADDRESS",
                        help="the web address the added files were downloaded from in a browser, such as a "
                             "ResearchGate page; recorded in each added file's source")
    parser.add_argument("--confirmed", metavar="WHO-AND-WHY",
                        help="who decided that an added file the identity check doubts is the study, and why; recorded "
                             "with the file, and never enough for a file that is another work")
    parser.add_argument("--copy-version", choices=study_identity.VERSIONS,
                        help="the version of the added file, read in the file, when the check cannot tell it")
    parser.add_argument("--no-document", action="store_true", help="skip fetching the study itself")
    parser.add_argument("--links", type=Path,
                        help="a JSON file from each work's ID to addresses found elsewhere, such as by a search engine "
                             "or in a session's fetches, tried for the study itself after the platforms; saves every "
                             "work it names")
    parser.add_argument("--keys", type=Path,
                        help="the project's folder of API key records that api_keys.py stores: by default "
                             "<context root>/secrets, found as api_keys.py finds it; a relative folder is read "
                             "against the context root")
    parser.add_argument("--check-keys", action="store_true",
                        help="send one request to each platform whose key is stored or set, with that key, and print "
                             "whether the platform accepts it")
    parser.add_argument("--without-body", action="store_true",
                        help="list the stored works whose summary has no body yet, each summary's path and title, and "
                             "save nothing")
    parser.add_argument("--plan", action="store_true", help="print the folder and files without writing")
    args = parser.parse_args(argv)
    if args.check_keys:
        try:
            use_keys(project_keys(args.keys))
        except StudyError as err:
            print("error: {0}".format(err), file=sys.stderr)
            return 1
        results = check_keys()
        for label, result in results:
            print("{0}: {1}".format(label, result))
        return 1 if any(r.startswith("FAIL") for _, r in results) else 0
    if args.without_body:
        if args.study or args.links is not None or args.out_dir is None or not args.out_dir.is_dir():
            print("error: --without-body lists the store --out-dir names, which must exist, and saves no work",
                  file=sys.stderr)
            return 2
        found = summaries_without_body(args.out_dir)
        for path, title in found:
            print("{0}\t{1}".format(path, title))
        print("{0} summaries without a body".format(len(found)), file=sys.stderr)
        return 0
    if args.links is not None:
        others = [flag for flag, used in (("a work's ID", args.study), ("--field", args.field), ("--kind", args.kind),
                                          ("--name", args.name), ("--title", args.title), ("--page", args.page),
                                          ("--add-file", args.add_file or args.add_file_as),
                                          ("--downloaded-from", args.downloaded_from),
                                          ("--page-address", args.page_address), ("--confirmed", args.confirmed),
                                          ("--copy-version", args.copy_version),
                                          ("--no-document", args.no_document)) if used]
        if others or args.out_dir is None:
            print("error: --links names its own works and takes only --out-dir, --keys and --plan{0}".format(
                "; remove " + ", ".join(others) if others else ""), file=sys.stderr)
            return 2
        if args.out_dir.name.lower() in TREES.values():
            print("error: --out-dir is the research store, which holds studies/, opinions/ and documentation/, not "
                  "{0}".format(args.out_dir), file=sys.stderr)
            return 2
        try:
            use_keys(project_keys(args.keys))
            use_store(args.out_dir if args.out_dir.is_dir() and not _is_link(args.out_dir) else None, not args.plan)
            results = save_linked(args.links, args.out_dir, args.plan)
        except StudyError as err:
            print("error: {0}".format(err), file=sys.stderr)
            return 1
        for value, result, why in results:
            if not why and result.get("title_current"):
                print("{0}: note: the source's title is now {1!r}; the record keeps {2!r}. Read the work and give "
                      "--title with its title as published.".format(value, result["title_current"],
                                                                     result["record"].get("title", "")), file=sys.stderr)
            if why:
                print("{0}: error: {1}".format(value, why), file=sys.stderr)
            elif result["record"].get("document"):
                print("{0}: the study itself: {1}".format(value, result["record"]["document"]), file=sys.stderr)
            elif args.plan:
                print("{0}: the study itself is not fetched in a plan; a run tries {1} addresses first".format(
                    value, len(result["tried"])), file=sys.stderr)
            else:
                waiting = unanswered_sources(result["tried"])
                print("{0}: no copy accepted; {1} candidates tried{2}".format(
                    value, len(result["tried"]), "; no answer this time from {0}, so a later run is worth trying".format(
                        ", ".join(waiting)) if waiting else ""), file=sys.stderr)
        browser = [(value, entry["url"]) for value, result, why in results
                   if not why and not result["record"].get("document")
                   for entry in result["tried"] if entry.get("result") in (BROWSER_NOTE, ARXIV_NOTE)]
        found = sum(1 for _, result, why in results if not why and result["record"].get("document"))
        failed = sum(1 for _, _, why in results if why)
        print("{0} works: {1} hold the study, {2} {3}, {4} failed".format(
            len(results), found, len(results) - found - failed, "to fetch" if args.plan else "without a copy",
            failed), file=sys.stderr)
        if browser:
            print("{0} page{1} to download from in a browser, each PDF added with --add-file and "
                  "--downloaded-from:".format(len(browser), "" if len(browser) == 1 else "s"), file=sys.stderr)
            for value, url in browser:
                print("  {0}: {1}".format(value, url), file=sys.stderr)
        return 1 if failed else 0
    if not args.study or args.out_dir is None:
        print("error: a work's ID or address and --out-dir are required; name the research store, $RESEARCH",
              file=sys.stderr)
        return 2
    if args.out_dir.name.lower() in TREES.values():
        print("error: --out-dir is the research store, which holds studies/, opinions/ and documentation/, not "
              "{0}".format(args.out_dir), file=sys.stderr)
        return 2
    try:
        use_keys(project_keys(args.keys))
        use_store(args.out_dir if args.out_dir.is_dir() and not _is_link(args.out_dir) else None, not args.plan)
        added = tuple(args.add_file) + tuple((name, path) for name, path in args.add_file_as)
        result = save_study(args.study, args.out_dir, args.field, added, not args.no_document, args.plan,
                            kind=args.kind, page=args.page, name=args.name, title=args.title,
                            downloaded_from=args.downloaded_from, page_address=args.page_address,
                            confirmed=args.confirmed, version=args.copy_version)
    except StudyError as err:
        print("error: {0}".format(err), file=sys.stderr)
        return 1
    verb = "Would save" if args.plan else ("Updated" if result["existing"] else "Saved")
    print("{0} {1} ({2}, {3}) in:".format(verb, result["id"], result["kind"], result["field"]), file=sys.stderr)
    print("  {0}".format(result["directory"]), file=sys.stderr)
    if result["moved_from"] is not None:
        print("  {0} from {1}".format("would move" if args.plan else "moved", result["moved_from"]), file=sys.stderr)
    for name in result["files"]:
        print("  - {0}".format(name), file=sys.stderr)
    for name in result["skipped"]:
        print("  = {0} (same bytes already there)".format(name), file=sys.stderr)
    if result["title_current"]:
        print("  note: the source's title is now {0!r}; the record keeps {1!r}. Read the work and give --title with its "
              "title as published.".format(result["title_current"], result["record"].get("title", "")), file=sys.stderr)
    if result["address_note"]:
        print("  note: {0}".format(result["address_note"]), file=sys.stderr)
    if result["record"].get("document"):
        copy = result["record"].get("document_check") or {}
        print("  the study itself: {0}{1}".format(result["record"]["document"], " ({0}, checked against the record{1})".format(
            "version unknown" if copy.get("version") == "unknown" else copy.get("version"),
            ", and confirmed: " + copy["confirmed"] if copy.get("confirmed") else "") if copy else ""), file=sys.stderr)
    elif "document" in result["record"]:
        waiting = unanswered_sources(result["tried"])
        print("  the study itself is not fetched in a plan; a run tries first:" if args.plan
              else "  the search for an open copy is incomplete: no answer this time from {0}, so a later run is worth "
                   "trying; tried:".format(", ".join(waiting)) if waiting
              else "  no open copy of the study was found; tried:", file=sys.stderr)
        for item in result["tried"]:
            print("    {0}: {1}".format(" ".join(filter(None, (item["source"], item["url"]))), item["result"]),
                  file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
