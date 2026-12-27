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
  python study_fetch.py --audit [<ID of a stored study>] --out-dir <research-store>
  python study_fetch.py --check-keys [--keys <keys-folder>]
  python study_fetch.py --self-test --work <empty folder>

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
    address the files were downloaded from in a browser, such as an author's page, to each one's source. A browser's
    unfinished download and a PDF without its end marker are refused. What stands before a PDF's own start, such as an old
    Mac file header, is left out. Keep any later material built from a work in its folder.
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
    each candidate gets 30 seconds. A PDF is a file with %PDF- in its first 1,024 bytes. An HTML page is refused when it is not an
    HTML page (JATS XML is not), when its title is a bot check's, when it is empty, without readable text, or when it
    has fewer than STUDY_MIN_WORDS words of readable text, too few to be a full text, such as a repository's
    or publisher's landing page, whose own PDF is then tried as above; the same holds for an HTML file the folder
    already has. The first candidate that is neither refused nor another work is saved as <id>.html or <id>.pdf
    with its address. A paywalled publisher's page is never requested: a location OpenAlex marks closed, often a doi.org
    redirect, is left out, and an address on ScienceDirect (sciencedirect.com or linkinghub.elsevier.com, where
    doi.org sends Elsevier's DOIs) is recorded as not requested. So is every arXiv full text: its PDF is downloaded in a
    browser and added with --add-file and --downloaded-from; study_queue.py keeps the queue of such downloads. An address
    on one of UNUSED_SITES is left out wherever it comes up, here and in the queue. With no copy
    the work is still saved, "document" is "", and "document_search" records the date and every candidate with what
    each turned out to be, so a later run can try again. When a platform's lookup failed, or a candidate's site refused
    for now (HTTP 429 or 503, or any refusal by arXiv) or did not answer (a timeout, a broken connection, HTTP 500 and
    above), the search is incomplete: "document_search" names those sources in "unanswered" and the run says a later one is worth trying. A record last saved before the script wrote
    "unanswered" shows such a refusal only in its results. Web pages and --no-document skip this. For an opinion or
    documentation with a scholarly ID, no copy is searched for: a file that --add-file brings becomes its "document" in
    the same way and after the same check.
  - Links: --links <file> saves every work a JSON object names, from each work's scholarly ID to the addresses found
    for it elsewhere, such as by a search engine or in a session's earlier fetches, each an address or {"url": ...,
    "found_by": ...}; a found_by of Bing gives the label "Bing link". The links supplement the platforms and never
    replace them: they are tried, in their order and then the PDFs their refused pages declare, only after every
    platform above finds no copy, and the same way. The works are saved at the same time, each waiting only for the services
    it needs, and a platform is asked about several of their DOIs in one request. The run ends by listing, for each work
    left without a copy, its arXiv addresses to download from in a browser.
  - References: a study's REFERENCES.json, written once, lists its references: the list its publisher filed with
    Crossref, in order, each with its DOI and text, and OpenAlex's ID, title and year for each cited DOI OpenAlex has;
    without a Crossref list, the works OpenAlex records as cited; without those, the list items under the references
    heading of the study's own HTML. With none, or when a platform fails, "references_search" records the date and
    why, and a later save tries again.
  - Audit Science: each save of a study asks https://audit.science, which rechecks published studies, whether it lists errors or
    signs of fraud in it, by DOI, else by arXiv, PubMed Central or PubMed ID. The answer goes into the record's "audit" and in
    one line into the summary's front matter, and is printed; study_audit.py says what each answer means. "No finding listed" is
    never proof that a study is sound, since the site does not say which studies it screened. A save goes on when the site gives
    no answer, and an earlier answer stays, with "unanswered" beside it. --audit asks again about the stored study that an ID
    names or, without one, about every stored study that got no answer today, since the site adds findings daily; it
    prints each study with a finding and what changed, touches nothing but "audit" and that line, and ends when the site stops
    answering. A run that was stopped goes on where it was. --plan does not ask.
  - Saving many studies: a caller importing this script calls prefetch(dois, store) first, which asks CORE about 25 DOIs a
    search, Semantic Scholar about 50 a request and OpenAIRE about 10 a request, one request at a time, and keeps the
    answers, then saves the studies. --links asks for as many of its works in one request, once one of them needs the
    platform, and asks arXiv for their records in one API request per 50 arXiv IDs.
  - --plan prints the folder and every file the run would write or copy, and writes none of them. It reads the work's
    records but fetches no copy of the study: it lists the addresses a run would try first, OpenAlex's, and arXiv's for the browser.
    Its lookups are requests like any other, so a store that is there records their turns and a service's refusal.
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
  - "limits its requests and asks for none before": the platform named a wait longer than an hour, the longest that a run waits;
    run the same command again after the time the message gives.
  - "headless browser": arXiv's API is read only through headless Microsoft Edge, or Google Chrome where Edge is
    missing, driven by Playwright for Python in this interpreter; install Playwright there, with the owner's yes, or
    save the arXiv work from a browser and add it with --add-file.
  - "refused an earlier request" or "until the owner allows it": a service answered HTTP 403, 429 without naming a wait, or a
    second limit right after one, so the script sends it nothing more, at any of its hosts or through a redirect. The store, which is made for this
    when there is none yet, keeps the refusal in .study_services.json, so later runs and every queue on the store keep to
    it as well; --plan keeps it there too, and only prints it when there is no store. Tell the owner, wait hours, not
    minutes, before one new request, and never fetch the same works from another address of the service to get around the
    refusal. Once the owner says that requests may go on, study_queue.py allow records the owner's words for the refusal
    whose ID the message gives. An arXiv refusal that lasts goes to arXiv through its contact page
    (https://info.arxiv.org/help/contact.html), the owner's decision.
  - "TELL THE OWNER": a site failed: HTTP 500 and above, a timeout or a broken connection. That is no refusal. Inside
    study_browser.py the site is looked up on STATUS_SITE first. When that reports no problem, or nothing here can ask it, the
    request is sent once more, at least TRY_AGAIN seconds later. Tell the owner about a site that is down for everyone and about
    one that failed twice; without the browser, look at the STATUS_SITE address that the message gives. A later run asks again.
  - "key record could not be read": the record was stored by another user or on another computer, or was changed,
    or this system has neither DPAPI nor systemd-creds 256; the owner stores the key again with api_keys.py store
    --replace, or sets the platform's environment variable.
  Etiquette: every service has a pace of its own, and none slows down another: saves in one store run at the same time, from
  separate commands, the works of --links and scripts that import this one, and a request waits only for the service it goes
  to. Pages and PDFs from one site come one at a time, a random 25 to 50 seconds (SITE_PAUSE) apart, or the owner's interval
  for the site, counted from the answer, the way a person opens one study after another there; a command that was stopped
  before the answer holds its site for SITE_HOLD seconds at most. A platform's API keeps the interval below. When a service limits its requests (HTTP 429 or 503) and names the wait, in Retry-After or X-RateLimit-Retry-After,
  nothing on the store asks it sooner, and then the same request is sent again; a search for a copy first tries its other
  sources. When an HTTP 429 names no wait, when it limits the first request after a wait too, or refuses with HTTP 403, the script
  sends it nothing more, in that run or a later one on the same store, until the owner allows it. The store's .study_services.json
  keeps all of this across runs. Whatever a service allows, no request asks it for more than 50 items (BATCH_MAX), and its
  requests start one after another. arXiv's API terms (https://info.arxiv.org/help/api/tou.html) allow one API request every three seconds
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
  0.7 seconds apart, and sends no contact details. Audit Science states no limit on its pages; its published code
  (https://github.com/marcusbuffett/science-audit, checked on 2026-12-27) allows two searches a second per IP address and
  names the wait in Retry-After; the script starts its requests there 1 second apart.

This is an original implementation written from arXiv's, OpenAlex's, CORE's, Semantic Scholar's, OpenAIRE's,
Crossref's and NCBI's public API documentation.
"""
from __future__ import annotations

import argparse
import atexit
import codecs
import concurrent.futures
import contextlib
import datetime
import email.utils
import hashlib
import html.parser
import http.client
import json
import os
import queue
import random
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import types
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Optional
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import api_keys  # noqa: E402  the sibling key store, which reads DPAPI records
import study_audit  # noqa: E402  the sibling that reads what Audit Science lists about a study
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
DOI_LEADS = "https://doi.org/api/handles/{0}?type=URL"  # doi.org's own answer to where a DOI leads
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
# Seconds between two downloads of a page or a PDF from the same site, chosen at random each time like a person who opens one
# study after another there; on 2026-12-21 arXiv refused the fifth of a run of saves 18 to 25 s apart. Other sites wait for nothing.
SITE_PAUSE = (25.0, 50.0)
SAVERS = 100  # the most works of a links file that are saved at the same time, each in a thread of its own that mostly waits
SITE_HOLD = 300.0  # the most seconds that a page or a file keeps its site to itself before its answer, as when its command was stopped
TRY_AGAIN = 15.0  # the least seconds between a request that a site failed and its second try
# Says whether a site is down for everyone. It needs the site's exact host name, www. included, and answers only in a browser.
STATUS_SITE = "https://downforeveryoneorjustme.com/{0}"
PAUSE_WAIT_MAX = 3600.0  # the longest wait for a service that limits its requests: a longer one ends the request at once, saying when
STORE_LOCK = ".study_fetch.lock"  # in the store: held while a save reads which works there are and while it writes its files
# In the store: each service's next free time, the owner's interval for it and its refusals, which every queue and every
# run on the store shares, so that two of them never ask a service sooner than one would, or after it refused the other.
SERVICES_FILE = ".study_services.json"
ARXIV_LOCK = ".study_arxiv.lock"  # in the store: held by a request to arXiv's API from its turn to its answer
STAGE = ".study-stage-"  # starts the name of a file or folder a save is still writing
# Sites whose pages are never requested as a study's copy. ScienceDirect, where doi.org sends Elsevier's DOIs through
# linkinghub.elsevier.com, sells access to most studies it holds and refuses scripted requests.
PAYWALLED_SITES = ("sciencedirect.com", "linkinghub.elsevier.com")
UNUSED_SITES = ("researchgate.net",)  # never opened or searched, by a script or in the browser, whatever lists their addresses
FREE_COPY = "look for the authors' free copy on their own or their university's page, in a repository, or in the list of versions that Google Scholar has"
PAYWALLED_NOTE = "not requested: a paywalled publisher's page; " + FREE_COPY
UNUSED_NOTE = "not used: no study is taken from this site; " + FREE_COPY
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
AUDIT_INTERVAL = 1.0  # Audit Science's published code allows two searches a second per IP address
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


class Unreached(StudyError):
    """A request that got no answer, as after a timeout, or a server's own failure, or one not sent to a service, named in service
    when it was down, that is stopped."""

    temporary = True

    def __init__(self, message: str, service: str = ""):
        super().__init__(message)
        self.service = service


class Failed(Unreached):
    """A site's own failure at the address in at: HTTP 500 and above, or no answer. after_failure says what follows."""

    def __init__(self, message: str, at: str):
        super().__init__(message)
        self.at = at


class Refused(StudyError):
    """A server's refusal, HTTP 403, 429 or 503, with the seconds to wait that its headers name, when they name them.
    HTTP 429 and 503 ask for a later request; a site's HTTP 403 mostly stands."""

    def __init__(self, message: str, code: int, retry_after: Optional[float] = None, at: str = ""):
        super().__init__(message)
        self.code, self.retry_after, self.temporary = code, retry_after, code in (429, 503)
        self.at = at  # the address that answered, after any redirect



class Paused(StudyError):
    """A service, named in service, limits its requests for longer than the one who asks waits."""

    temporary = True

    def __init__(self, message: str, service: str = ""):
        super().__init__(message)
        self.service = service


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
    is the site's front page and the served page is not, such as /?p=123. choice, from --page-address, settles it instead: "declared" or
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
    if named.path == "/" and not named.query:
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
    with store_held(root):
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
_down = {}  # each service that was down for everyone, or whose API failed twice, and why this process asks it nothing more
site_status = [None]  # asks STATUS_SITE about a host: "down", "up", or "" without an answer; study_browser.py sets it
_arxiv_cache = {}  # prefetched API answers by arXiv ID, for this process
# The store whose SERVICES_FILE this process keeps to, whether this run may make a store, and a store that is not there yet when
# this run begins.
_store = [None, True, None]
_unkept = []  # each (service, HTTP code) refused before that store was there to keep it
_keepers, _keeper_lock = [0, None], threading.Lock()   # the calls that keep to one store at the same time, and its folder
_store_lock = threading.Lock()
_store_turn, _holding = threading.Lock(), threading.local()   # the thread of this process that holds a store, see store_held
_last_core = [0.0, "api.core.ac.uk"]  # an API's name in SERVICES_FILE, and when a clock given to _reserve last had it asked
_last_s2 = [0.0, "api.semanticscholar.org"]
_last_crossref = [0.0, "api.crossref.org"]
_last_openalex = [0.0, "api.openalex.org"]
_last_openaire = [0.0, "api.openaire.eu"]
_last_pubmed = [0.0, "eutils.ncbi.nlm.nih.gov"]
_last_audit = [0.0, "audit.science"]
_own_services, _own_lock = {}, threading.Lock()  # what SERVICES_FILE would hold, while this process keeps to no store
_paused = {}  # each service that limits its requests: when the wait it named ends, in this process's seconds
_turn_locks = {}  # by service: one thread of this process waits for its turn, the others behind it
_waiting = threading.local()   # longest: how long this thread waits for a service that limits its requests, see longest_wait
_keys = {"folder": None, "read": {}}
_pace_lock, _arxiv_lock, _crossref_lock = threading.Lock(), threading.Lock(), threading.Lock()
_core_cache, _s2_cache, _openaire_cache = {}, {}, {}  # the platforms' answers by lowercase DOI, for this process
_batch = []  # the lowercase DOIs of a links file whose works are still being saved
_batch_locks = {}  # by platform: one work asks for several, the others wait for its answer
_browser_jobs = [None]  # while works are saved at the same time: (requests to arXiv, the thread that sends them)
_jobs_lock = threading.Lock()  # so that no request is put there once nobody sends them any more


def _blocked(err: OSError) -> bool:
    return getattr(err, "winerror", None) == 10013 or getattr(err, "errno", None) == 13


def http_get(url: str, label: str, accept: Optional[str] = None, timeout: float = 60, turn: Optional[Callable] = None,
             site: bool = False) -> Optional[bytes]:
    """GET a URL and return its bytes, None on HTTP 404, or raise StudyError without echoing the URL. turn and site are as for
    _request."""
    answer = _request(url, label, accept, timeout=timeout, turn=turn, site=site)
    return None if answer is None else answer[0]


def fetch_page(url: str, timeout: float = 60, hold: Optional[str] = None) -> tuple:
    """GET a web article and return (bytes, the address it was served from, the charset its headers declare). hold is as for
    _request."""
    label = urllib.parse.urlsplit(url).hostname or "the site"
    answer = _request(url, label, PAGE_ACCEPT, PAGE_MAX, timeout=timeout, site=True, hold=hold)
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
        elif current_store() is not None:  # also in a plan: every project keeps to it
            keep_refusal(_store[0], service, "http-{0}".format(code), "a request of study_fetch.py")
        elif _store[2] is not None:
            _unkept.append((service, code))


def check_service(url: str, known: bool = False) -> None:
    """Raise before a request to a service that refused an earlier one, in this process or, by the store's record, in a
    queue on the same store. With known, what this process knows is enough."""
    service = service_of(url)
    if not known and service not in _stopped and current_store() is not None:
        why = refusal_of(_store[0], service)
        if why:
            _stopped[service] = why
    why = _stopped.get(service)
    if why:
        raise Unreached(why + ("." if why.endswith("allows it") else "; wait hours before one new request."))
    if service in _down:
        raise Unreached(_down[service] + ".", service)


def failed_why(host: str, what: str, said: str, times: int = 2) -> str:
    """What to tell the owner about a site that failed times times: what it answered, and what STATUS_SITE says of it."""
    asked = urllib.parse.urlsplit(STATUS_SITE).hostname
    if said == "down":
        return "{0} is down ({1}), and {2} says so too".format(host, what, asked)
    return "{0} failed{1} ({2}){3}".format(
        host, " twice, at least {0:.0f} seconds apart".format(TRY_AGAIN) if times > 1 else "", what,
        ", while {0} reports no problem with it".format(asked) if said == "up" else
        "; whether it is down for everyone is not known: see " + STATUS_SITE.format(host))


def mark_down(host: str, why: str) -> None:
    """Ask a host's service nothing more in this process. A later run asks it again, without the owner."""
    _down[service_of("https://{0}/".format(host))] = why + ", so it gets no other request in this run"


def down_of(name: str) -> str:
    """Why this process asks a service nothing more after it failed, or ""."""
    return _down.get(name, "")


def after_failure(err: Failed, said: Optional[str], site: bool) -> str:
    """What STATUS_SITE says of a site that failed for the first time, for one more try of the request, at least TRY_AGAIN seconds
    later. A site that is down for everyone gets no second try. That, and a second failure, when said is what it said the first
    time, are told to the owner and end the request. A platform's API, site false, then gets no other request in this run; a
    site's other pages can still work."""
    host, first = urllib.parse.urlsplit(err.at).hostname or service_of(err.at), said is None
    if first:
        said = site_status[0](host) if site_status[0] else ""
        if said != "down":
            return said
    why = failed_why(host, str(err).rstrip("."), said)
    if first or not site:
        mark_down(host, why)
    print("TELL THE OWNER: {0}.".format(why), file=sys.stderr, flush=True)
    raise Unreached(why + ".", service_of(err.at))


@contextlib.contextmanager
def locked(path: Path, busy: str, wait: Optional[float] = None):
    """Hold the operating system's lock on a file for a whole step. It ends with the process, so a stopped one never
    leaves it held. Without wait, say busy once, after a second, and wait for the holder to end; with it, raise busy after so
    many seconds."""
    if _is_link(path):
        raise StudyError("The lock file must not be a link: {0}".format(path))
    handle, told, begun = os.open(os.fspath(path), os.O_RDWR | os.O_CREAT, 0o666), False, time.monotonic()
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
                if deadline is None and not told and time.monotonic() - begun >= 1:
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


def recorded_services(path: Path) -> dict:
    """What a SERVICES_FILE holds, {} when there is none."""
    try:
        entries = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        known = isinstance(entries, dict) and all(isinstance(entry, dict) for entry in entries.values())
    except ValueError:
        known = False
    if not known:  # a refusal could be lost in it, so no request goes on without it
        raise StudyError("{0} is not the record of services this script wrote; restore it, or remove it once no "
                         "service it could name is stopped.".format(path))
    return entries


@contextlib.contextmanager
def services(root: Optional[Path]):
    """The store's SERVICES_FILE as {service: entry}, read and written back under a lock; see service_entry. Without a store, the
    same for this process alone, which current_store puts into the store once there is one."""
    if root is None:
        with _own_lock:
            yield _own_services
        return
    root = opened_store(root)
    path = root / SERVICES_FILE
    with locked(root / (SERVICES_FILE + ".lock"), "{0} is held by another command.".format(path), 30.0):
        entries = recorded_services(path)
        before = json_text(entries)
        yield entries
        if json_text(entries) != before:
            _write(path, json_text(entries).encode("utf-8"))


def service_entry(entries: dict, name: str) -> dict:
    """A service's entry: the owner's interval or None, when it was last asked or answered, as text and in seconds, the time its
    next request may start, the longest wait that the command that set this time allows, the page or file that is being asked for
    (see take_turn), the limit it named (see rate_limited) and its refusals."""
    return entries.setdefault(name, {"interval": None, "last": None, "asked": 0.0, "next_at": 0.0, "longest": 0.0,
                                     "held": None, "limited": None, "refused": None, "refusals": []})


def read_services(root: Path) -> dict:
    """The store's services as they stand, without making anything: in a store that was copied without the lock file, no
    command has written since, and the record is replaced as a whole, so it is read without a lock."""
    path = Path(root) / SERVICES_FILE
    if not path.is_file():
        return {}
    if not os.path.lexists(os.fspath(path) + ".lock"):
        return recorded_services(path)
    with services(root) as entries:
        return entries


def keep_refusal(root: Path, name: str, sign: str, note: str, key: Optional[str] = None) -> None:
    """Record in the store that a service refused a request, so that nothing asks it until the owner allows it. The refusal has
    an ID of its own, since two can come in one second and the owner's words count for the one the owner was shown. key is
    that ID when the request has one: its refusal is kept once, however often a stopped command reports it again, and never
    comes back after the owner allowed it."""
    stop = {"id": key or os.urandom(4).hex(), "when": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time())),
            "sign": sign, "note": note}
    with services(root) as entries:
        entry = service_entry(entries, name)
        if any(refusal_id(past) == key for past in entry["refusals"]):
            return
        entry["refused"] = stop   # the latest one, which the owner is shown first; see allowed_again
        entry["refusals"].append(stop)


def allowed_again(entry: dict, key: str, by: dict) -> Optional[dict]:
    """End the refusal with this ID in a service's entry, by whom and how as by says it, and return the latest of the others that nobody
    ended yet, which then stops the service, or None. Two requests that were on their way at once can each meet a refusal, and
    the words about one say nothing of the other."""
    for stop in entry["refusals"]:
        if refusal_id(stop) == key:
            stop.setdefault("allowed", by)
    entry["refused"] = next((stop for stop in reversed(entry["refusals"]) if not stop.get("allowed")), None)
    return entry["refused"]


def refusal_id(stop: dict) -> str:
    """What names a refusal: its ID, or its time when an earlier version wrote it without one."""
    return stop.get("id") or stop["when"]


def refusal_of(root: Path, name: str) -> str:
    """Why no request goes to a service now, as the store records it, or ""."""
    stop = (read_services(root).get(name) or {}).get("refused")
    return stopped_why(name, stop) if stop else ""


def stopped_why(name: str, stop: dict) -> str:
    return "{0} refused a request at {1} ({2}, refusal {3}), so no request goes to it until the owner allows it".format(
        name, stop["when"], stop["sign"], refusal_id(stop))


def rate_limited(url: str, code: int, seconds: Optional[float], sent: float) -> bool:
    """Whether the service behind url may be asked again by itself after an HTTP 429 or 503: when it named the seconds to wait. They
    are kept, so that nothing on the store asks it sooner, while every other service goes on. A limit that names no wait, or
    that the first request after such a wait meets, is a refusal like any other, which only the owner ends. sent is when the
    request started, in time.monotonic's seconds: one that was on its way when the wait began says nothing new."""
    if code not in (429, 503) or seconds is None:
        return False
    name, now = service_of(url), time.time()
    with services(current_store()) as entries:
        entry = service_entry(entries, name)
        limit = entry.get("limited")
        if limit and sent + now - time.monotonic() >= limit["until"]:
            entry["limited"] = None   # it ended in a refusal, which the caller keeps
            _paused.pop(name, None)
            return False
        entry["limited"] = {"when": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)), "code": code,
                            "until": max(now + seconds, limit["until"] if limit else 0.0),
                            "seconds": max(seconds, limit["seconds"] if limit else 0.0)}
    _paused[name] = max(_paused.get(name, 0.0), time.monotonic() + seconds)
    return True


def limit_over(url: str, sent: float) -> None:
    """The service behind url answered a request sent after the wait it had named, so its limit has ended."""
    name = service_of(url)
    if sent < _paused.get(name, float("inf")):
        return
    _paused.pop(name, None)
    with services(current_store()) as entries:
        if service_entry(entries, name).get("limited") and entries[name]["limited"]["until"] <= time.time():
            entries[name]["limited"] = None


def longest_wait() -> float:
    """The most seconds that this thread waits for a service that limits its requests: none while a search has other sources left."""
    return getattr(_waiting, "longest", PAUSE_WAIT_MAX)


def limit_why(name: str, left: float) -> str:
    return "{0} limits its requests and asks for none before {1}, so none was sent; run this again after that.".format(
        name, time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + left)))


def limit_of(root: Path, name: str) -> str:
    """Why nothing asks a service now that limits its requests for longer than a run waits, as the store records it, or ""."""
    limit = (read_services(root).get(name) or {}).get("limited")
    left = limit["until"] - time.time() if limit else 0.0
    return limit_why(name, left) if left > PAUSE_WAIT_MAX else ""


def limit_left(name: str, left: Optional[float] = None) -> float:
    """The seconds until a service that limits its requests may be asked again: left, or as far as this process knows. Raises Paused
    when this thread does not wait that long."""
    left = max(0.0, _paused.get(name, 0.0) - time.monotonic() if left is None else left)
    if left > longest_wait():
        raise Paused(limit_why(name, left), name)
    return left


def interval_of(root: Optional[Path], name: str) -> tuple:
    """The shortest and longest seconds between two pages or files from a site: the owner's for it, or SITE_PAUSE."""
    return tuple((root is not None and read_services(root).get(name) or {}).get("interval") or SITE_PAUSE)


def free_at(entry: dict) -> float:
    """When a page may be asked of a service next, as far as its entry tells: after the interval, the wait that the service named and the
    page that it is busy with. take_turn decides; this only says which of several services is free first. A time further away than
    its kind of wait can be is from before the clock was set back, which take_turn corrects, so it counts as now."""
    now, limit, held = time.time(), entry.get("limited") or {}, entry.get("held") or {}
    shortest, longest = entry.get("interval") or SITE_PAUSE
    times = ((entry.get("next_at") or 0.0, max(longest, entry.get("longest") or 0.0)), ((entry.get("asked") or 0.0) + shortest, shortest),
             (limit.get("until", 0.0), limit.get("seconds", 0.0)), (held.get("until", 0.0), SITE_HOLD))
    return max(when if when <= now + most else now for when, most in times)


def take_turn(root: Optional[Path], name: str, shortest: float, longest: Optional[float] = None,
              told: Optional[Callable] = None, hold: Optional[str] = None) -> None:
    """Wait for the next free time of the service that name, a host or a service, belongs to and take it in the store's
    record, or, with None, in this process's own until there is a store; the turn after it starts at random from shortest to
    longest seconds later. The browser and an API can ask one service at intervals of their own, so a turn also starts no sooner
    than shortest seconds after the service was last asked. A turn is taken only as it starts: of several commands that waited
    for one time, one goes and the others wait again. A service that refused a request, before or during a wait, gives no turn:
    that raises as check_service does. One that limits its requests gives none before the time it named, and raises when that is
    further away than this thread waits. One that failed in this run raises too. A page or a file gives hold, an ID of its own: from
    its turn on no other page or file gets one at the service, until turn_ended is told its answer with that ID, or SITE_HOLD seconds have passed. told is given
    the seconds before each wait. A clock set back never makes a wait longer than this command, or the one that set the time,
    allows."""
    longest, address = shortest if longest is None else longest, "https://{0}/".format(name)
    name = service_of(address)
    while True:
        root = current_store() if root is None else root   # another save can have made it during the wait
        with _turn_locks.setdefault(name, threading.RLock()):
            with services(root) as entries:
                stop = (entries.get(name) or {}).get("refused")
                if stop:
                    _stopped[name] = stopped_why(name, stop)
                check_service(address, known=True)
                entry, now = service_entry(entries, name), time.time()
                entry["next_at"] = min(entry["next_at"], now + max(longest, entry.get("longest") or 0.0))
                entry["asked"] = min(entry.get("asked") or 0.0, now)
                wait, limit = max(entry["next_at"], entry["asked"] + shortest) - now, entry.get("limited")
                held = entry.get("held") if hold else None
                if held and held["id"] != hold:
                    held["until"] = min(held["until"], now + SITE_HOLD)
                    # Its answer can come at any moment, and this one is due no sooner than the shortest interval after that.
                    wait = max(wait, min(held["until"] - now, max(shortest, 1.0)))
                if limit:
                    limit["until"] = min(limit["until"], now + limit["seconds"])
                    # Kept for this process also when another one met the limit: the answer after it says whether it has ended.
                    _paused[name] = time.monotonic() + max(0.0, limit["until"] - now)
                    wait = max(wait, limit_left(name, limit["until"] - now))
                if wait <= 0:
                    entry["last"], entry["asked"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)), now
                    entry["next_at"], entry["longest"] = now + random.uniform(shortest, longest), longest
                    if hold:
                        entry["held"] = {"id": hold, "until": now + SITE_HOLD}
                    return
            if told:
                told(wait)
            if not limit:
                time.sleep(wait)
        if limit:
            time.sleep(wait)   # without the lock, so that a search with other sources is told at once


def turn_ended(root: Optional[Path], name: str, shortest: float, longest: Optional[float] = None, ended: Optional[float] = None,
               free: Optional[float] = None, hold: Optional[str] = None) -> None:
    """Count a service's interval from its answer, so that a slow one never shortens it, and end the hold that take_turn was given.
    ended is when the answer came and free when the next request may start, for a caller that keeps both, so that telling it again
    after a stop changes nothing; both are 0 for a page that was never asked for."""
    ended = time.time() if ended is None else ended
    free = ended + random.uniform(shortest, longest or shortest) if free is None else free
    with services(root) as entries:
        entry = service_entry(entries, service_of("https://{0}/".format(name)))
        if (entry.get("held") or {}).get("id") == hold:
            entry["held"] = None
        entry["asked"] = max(entry.get("asked") or 0.0, ended)
        if free > entry["next_at"]:
            entry["next_at"], entry["longest"] = free, longest or shortest


def use_store(root: Optional[Path], make: bool = True, later: Optional[Path] = None) -> None:
    """Keep this process's requests to a store's record of its services, or, with None, to this process alone. later names a
    store that is not there yet: current_store turns to it once it is, and end_store keeps the refusals of a run in it, also
    when no save has made it, unless make is false, as for a plan."""
    _store[:] = [root, make, later]


def current_store() -> Optional[Path]:
    """The store whose record of services this process keeps to now, or None: the one that use_store named, also when that was
    not there yet and this run's first save or another project has made it since. The refusals met until then go into it, and so do
    the turns that this process took."""
    with _store_lock:
        if _store[0] is None and _store[2] is not None and _store[2].is_dir() and not _is_link(_store[2]):
            while _unkept:
                keep_refusal(_store[2], _unkept[0][0], "http-{0}".format(_unkept[0][1]), "a request of study_fetch.py")
                del _unkept[0]
            _store[0], _store[2] = _store[2], None
        if _store[0] is not None and _own_services:
            with services(_store[0]) as entries, _own_lock:
                for name, own in _own_services.items():
                    entry = service_entry(entries, name)
                    if own["asked"] > (entry.get("asked") or 0.0):
                        entry["last"] = own["last"]
                    for key in ("asked", "next_at", "longest"):
                        entry[key] = max(entry.get(key) or 0.0, own[key])
                    for key in ("held", "limited"):   # the one that ends last
                        entry[key] = max(entry.get(key), own[key], key=lambda one: one["until"] if one else 0.0)
                _own_services.clear()
        return _store[0]


def use_named_store(root: Path, plan: bool) -> None:
    """use_store for the store that --out-dir names."""
    there = root.is_dir() and not _is_link(root)
    use_store(root if there else None, not plan, None if there or _is_link(root) else root)


def end_store(before: tuple = (None, True, None)) -> None:
    """End a run that use_named_store began: keep the refusals it met before its store was there, and go back to before."""
    try:
        while _unkept and _store[2] is not None and current_store() is None:
            if not _store[1]:
                raise StudyError("a plan makes no store")
            keep_refusal(_store[2], _unkept[0][0], "http-{0}".format(_unkept[0][1]), "a request of study_fetch.py")
            del _unkept[0]
    except (StudyError, OSError) as err:
        for service, code in _unkept:
            print("error: {0} refused a request (HTTP {1}), and {2} could not keep that: {3}. Ask it nothing until the owner "
                  "allows it.".format(service, code, _store[2], err), file=sys.stderr)
    _unkept.clear()
    _store[:] = before


@contextlib.contextmanager
def keeping_to(root: Path, plan: bool = False):
    """Keep the requests of one call to a store's record of its services, for a program that imports this module. main and
    study_queue.py name their store once for all their calls, which stays. Of several calls at the same time, from threads of
    the program, the last one to end lets the store go; they must all name the same one."""
    root = Path(root)
    with _keeper_lock:
        if not _keepers[0] and root in (_store[0], _store[2]):
            _keepers[1] = None   # named for longer than this call
        elif not _keepers[0]:
            _keepers[1:] = [root, tuple(_store), list(_unkept)]
            _unkept.clear()
            use_named_store(root, plan)
        elif root != _keepers[1]:
            raise StudyError("This program is saving to {0}; save to {1} once that has ended.".format(_keepers[1], root))
        counted = _keepers[1] is not None
        _keepers[0] += counted
        _store[1] = _store[1] or not plan
    try:
        yield
    finally:
        with _keeper_lock:
            _keepers[0] -= counted
            if counted and not _keepers[0]:
                end_store(_keepers[2])
                _unkept.extend(_keepers[3])   # refusals that wait for the store named before


def _request(url: str, label: str, accept: Optional[str] = None, limit: Optional[int] = None,
             extra: Optional[dict] = None, timeout: float = 60, data: Optional[bytes] = None,
             turn: Optional[Callable] = None, site: bool = False, hold: Optional[str] = None) -> Optional[tuple]:
    """Send one request and return (bytes, the address that answered, its charset), or None on HTTP 404. A service that limits its
    requests and names the wait is asked again after it, once (see rate_limited): turn waits for a platform's next turn, after
    the caller took the first. site is true for a page or a file, which takes its site's turn here and keeps the site to itself
    until the answer; hold is the ID of the turn when the caller took it (see take_turn) and counts the answer itself. A site that
    fails is asked once more when after_failure says so."""
    url, counted, said = ascii_address(url), site and hold is None, None
    if counted:
        hold = os.urandom(4).hex()
        site_turn(url, hold)
    while True:
        trip, again, failed = types.SimpleNamespace(sites=[service_of(url)] if site else None, hold=hold, sent=0.0, left={}), False, False
        try:
            return _send(url, label, accept, limit, extra, timeout, data, trip)
        except Limited as err:
            if turn is None and not site:
                raise err.refusal
            again = True
        except Failed as err:
            said = after_failure(err, said, site)
            again = failed = True
        finally:
            if site and (counted or again or len(trip.sites) > 1):   # the caller knows only the site it asked
                site_ended(trip.sites[-1], hold)
        if failed:
            time.sleep(TRY_AGAIN)
        if turn is not None or site:
            turn() if turn is not None else site_turn(url, hold)


class Limited(Exception):
    """A service limits its requests and named the wait, so the request can be sent again after it."""

    def __init__(self, refusal: Refused):
        super().__init__(str(refusal))
        self.refusal = refusal


def _send(url: str, label: str, accept: Optional[str], limit: Optional[int], extra: Optional[dict], timeout: float,
          data: Optional[bytes], trip: types.SimpleNamespace) -> Optional[tuple]:
    """One attempt of _request. trip goes along over each redirect: sites are the services asked for a page so far, None for a
    platform's request, hold is as for take_turn, sent is when the last one was asked, in time.monotonic's seconds, and left says by
    service when a redirect led away from it."""
    check_service(url)
    request = urllib.request.Request(url, data=data, headers=dict(
        HEADERS, **({"Accept": accept} if accept else {}), **({"Content-Type": "application/json"} if data else {})))
    request.trip = trip
    for name, value in (extra or {}).items():
        request.add_unredirected_header(name, value)  # an Authorization header never follows a redirect elsewhere
    trip.sent = time.monotonic()
    try:
        with _opener.open(request, timeout=timeout) as response:
            data = response.read() if limit is None else response.read(limit + 1)
            limit_over(response.geturl(), trip.sent)
            return data, response.geturl(), response.headers.get_content_charset()
    except urllib.error.HTTPError as err:
        if err.code not in (403, 429, 503):
            limit_over(err.geturl() or url, trip.sent)
        if err.code == 404:
            return None
        headers, at = err.headers or {}, err.geturl() or url  # the address that answered, after any redirect
        if err.code in (403, 429, 503):
            wait, until = named_wait(headers)
            refusal = Refused("{0} is limiting this IP address (HTTP 429){1}; wait before the next request.".format(
                label, " until " + until if until else "") if err.code == 429 else "{0} request failed (HTTP {1}).".format(
                    label, err.code), err.code, wait, at)
            if rate_limited(at, err.code, refusal.retry_after, trip.sent):
                raise Limited(refusal)
            if err.code == 503 and refusal.retry_after is None:   # the site itself fails: it turns nobody away
                raise Failed(str(refusal), at)
            stop_service(at, err.code)
            raise refusal
        failure = "{0} request failed (HTTP {1}).".format(label, err.code)
        raise Failed(failure, at) if err.code >= 500 or err.code == 408 else StudyError(failure)
    except (OSError, http.client.HTTPException) as err:   # also an answer that breaks off
        why = err.reason if isinstance(err, urllib.error.URLError) else err
        if isinstance(why, OSError) and _blocked(why):
            raise Unreached("Socket blocked (WinError 10013 / EACCES) for {0}.".format(sys.executable))
        moved = trip.sites and trip.sites[-1] != service_of(url)   # a redirect led to the site that failed
        raise Failed("Network error reaching {0}: {1}".format(label, why), "https://{0}/".format(trip.sites[-1]) if moved else url)


def named_wait(headers) -> tuple:
    """(the seconds that a Retry-After header, or the X-RateLimit-Retry-After that CORE sends, asks for, given as a number, an HTTP
    date or an ISO time, the header's own words), or (None, "") when neither names a wait. When both do, the longer wait counts."""
    found = []
    for name in ("Retry-After", "X-RateLimit-Retry-After"):
        value = (headers.get(name) or "").strip() if headers else ""
        if re.fullmatch(r"\d+(?:\.\d+)?", value):
            found.append((float(value), value))
            continue
        for read in (email.utils.parsedate_to_datetime, _iso_time):
            try:
                found.append((max(0.0, float(read(value).timestamp() - time.time())), value))
                break
            except (TypeError, ValueError, OverflowError):
                pass
    return max(found, key=lambda one: one[0], default=(None, ""))


def retry_seconds(headers) -> Optional[float]:
    """The seconds of named_wait, or None when the headers name no wait."""
    return named_wait(headers)[0]


def _iso_time(value: str) -> datetime.datetime:
    """An ISO time that names its zone, as Python 3.9 reads it too: Z and +0000 as +00:00."""
    read = datetime.datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", re.sub(r"[Zz]$", "+00:00", value)))
    if read.tzinfo is None:
        raise ValueError("a time without its zone")
    return read


def _reserve(last: list, interval: float, sleep: Optional[Callable], clock: Optional[Callable],
             longest: Optional[float] = None, hold: Optional[str] = None) -> None:
    """Wait for this caller's turn: turns start at least interval seconds apart, or a random time from interval to longest, however
    many threads ask, and however many commands on the store that use_store names. A service that refused a request is not
    waited for, and one that limits its requests is not asked before the time it named. hold is as for take_turn."""
    name = service_of("https://{0}/".format(last[1])) if len(last) > 1 else ""
    if name:
        check_service("https://{0}/".format(last[1]))
    if name and sleep is None and clock is None:
        take_turn(current_store(), last[1], interval, longest, told=lambda wait: wait <= interval and not longest or print(
            "waiting {0:.0f} s before the next request to {1}".format(wait, last[1]), file=sys.stderr, flush=True), hold=hold)
        return
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    with _pace_lock:
        now = clock()
        start = max(now + limit_left(name), last[0] + interval if last[0] else now)
        last[0] = start
    if start > now:
        sleep(start - now)


def site_turn(url: str, hold: Optional[str] = None) -> None:
    """Wait until the site that url belongs to may send the next page or file: interval_of's seconds after the last one was
    answered, whatever other sites do meanwhile. doi.org holds no page and only sends a request on, to a site that has its own
    turn (see UnrequestedRedirects), so its requests are spaced as Crossref's are. hold is as for take_turn."""
    name = service_of(url)
    if name == "doi.org":
        _reserve([0.0, name], CROSSREF_INTERVAL, None, None)
    else:
        shortest, longest = interval_of(current_store(), name)
        _reserve([0.0, name], shortest, None, None, longest, hold)


def hold_again(url: str, hold: Optional[str], left: float) -> None:
    """Keep a site to a page that a redirect brings back to it, until its answer and without a second wait. When another page has the
    site by now, or had it since left, when the redirect led away from it, this one waits for its turn like any other."""
    name = service_of(url)
    if hold is None or name == "doi.org":
        return
    with services(current_store()) as entries:
        entry, now = service_entry(entries, name), time.time()
        held = entry.get("held")
        taken = bool(held) and held["id"] != hold and held["until"] > now or (entry.get("asked") or 0.0) > left
        if not taken:
            entry["held"], entry["asked"] = {"id": hold, "until": now + SITE_HOLD}, max(entry.get("asked") or 0.0, now)
    if taken:
        site_turn(url, hold)


_leads = {}  # by DOI: where doi.org said in this process that it leads, "" when it names no address


def leads_to(address: str) -> str:
    """Where a DOI's address leads, as doi.org itself says it, so that the site behind it is known, with its stops and its pace,
    before anything is asked of it. Any other address, an arXiv DOI's, and a DOI that doi.org says nothing about stay as they are. Its
    requests are spaced like every other one to doi.org, and a refusal there is one like any other."""
    parts = urllib.parse.urlsplit(address)
    doi = urllib.parse.unquote(parts.path).strip("/")
    if service_of(address) != "doi.org" or not doi.startswith("10."):
        return address
    if doi.lower() not in _leads:
        asked = DOI_LEADS.format(urllib.parse.quote(doi, safe="/"))
        turn = lambda: site_turn(asked)
        try:
            with _crossref_lock:
                turn()
                told = json.loads(http_get(asked, "doi.org", turn=turn) or b"{}")
            found = [web_address(value["data"]["value"]) for value in told.get("values", [])]
        except (StudyError, ValueError, KeyError, TypeError, AttributeError):
            return address
        _leads[doi.lower()] = next(filter(None, found), "")
    return _leads[doi.lower()] or address


def site_ended(name: str, hold: Optional[str] = None) -> None:
    """Count a site's seconds from its answer, so that a slow one never shortens them, and let the next page have the site."""
    if name != "doi.org":
        store = current_store()
        turn_ended(store, name, *interval_of(store, name), hold=hold)


def is_arxiv_address(url: str) -> bool:
    """An address on arXiv's servers: arxiv.org or one of its subdomains, such as export.arxiv.org, or an arXiv DOI,
    which doi.org sends on to arxiv.org."""
    parts = urllib.parse.urlsplit(url or "")
    host = (parts.hostname or "").lower().rstrip(".")  # arxiv.org. is the same host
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
    every image, style, script and frame request is aborted before it is sent. Playwright's driver answers only the thread that
    started it."""
    if _browser.get("thread", threading.get_ident()) != threading.get_ident():
        raise StudyError("arXiv's requests must all come from one thread of a program: another one started the headless browser "
                         "that sends them, and it answers only that thread.")
    if "page" in _browser:
        return _browser["page"]
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise StudyError("arXiv is fetched only through a headless browser, and Playwright for Python is not installed "
                         "in {0}; install it there, with the owner's yes, or save the arXiv work from a browser and "
                         "add it with --add-file.".format(sys.executable))
    driver = sync_playwright().start()
    _browser["driver"], _browser["thread"] = driver, threading.get_ident()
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
    HTTP 403, 429 or 503, Failed on HTTP 500 and above and when no answer comes, and StudyError otherwise, as http_get does. accept
    is not sent: the browser's own headers go with every request."""
    page = _browser_page()
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=BROWSER_TIMEOUT * 1000)
        if response is None:
            raise Failed("{0} sent no answer through the headless browser.".format(label), url)
        status, headers = response.status, {"Retry-After": response.headers.get("retry-after", "")}
        if status == 404:
            return None
        if status == 429:
            raise Refused("{0} is limiting this IP address (HTTP 429); wait before the next request.".format(label),
                          429, retry_seconds(headers), url)
        if status in (403, 503):
            raise Refused("{0} request failed (HTTP {1}).".format(label, status), status, retry_seconds(headers), url)
        if status >= 400:
            why = "{0} request failed (HTTP {1}).".format(label, status)
            raise Failed(why, url) if status >= 500 else StudyError(why)
        return response.body()
    except StudyError:
        raise
    except Exception as err:  # Playwright's own errors and time-outs; only those of the network say something about the site
        why = "Network error reaching {0} through the headless browser: {1}".format(
            label, str(err).strip().splitlines()[0] if str(err).strip() else type(err).__name__)
        raise Failed(why, url) if type(err).__name__ == "TimeoutError" or "net::ERR_" in str(err) else StudyError(why)


def in_browser_thread(ask: Callable):
    """What ask returns or raises, run in the one thread that may use the headless browser: while works are saved at the same
    time, the one that started them (see _save_linked), else this one."""
    with _jobs_lock:
        jobs, thread = _browser_jobs[0] or (None, None)
        elsewhere = jobs is not None and thread != threading.get_ident()
        if elsewhere:
            answer = concurrent.futures.Future()
            jobs.put((ask, answer))
    return answer.result() if elsewhere else ask()


def arxiv_get(url: str, sleep: Optional[Callable] = None, clock: Optional[Callable] = None):
    """Send one request to arXiv's API and return browser_get's bytes. Requests go one at a time, all from the thread that sent
    the first one, ARXIV_INTERVAL seconds after the previous one ends, also when another command on the store sent it, as
    arXiv's API terms ask. A limit that names its wait is waited out, once (see rate_limited). After any other refusal, HTTP
    403, 429 or 503, no later arXiv request is sent in this process, and each raises the reason instead. A request that fails is
    sent once more when after_failure says so."""
    store = current_store() if sleep is None and clock is None else None
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    one = contextlib.nullcontext() if store is None else locked(
        opened_store(store) / ARXIV_LOCK, "another command is asking arXiv; waiting for its answer")
    said = None
    with _arxiv_lock, one:
        while True:
            failed = False
            check_service(url)
            if store is not None:
                take_turn(store, "export.arxiv.org", ARXIV_INTERVAL)
            now = clock()
            start = max(_last_arxiv[0] + ARXIV_INTERVAL if _last_arxiv[0] else now, now + limit_left("arxiv.org"))
            if start > now:
                sleep(start - now)
            check_service(url)  # another command may have met a refusal during the wait
            sent = clock()
            try:
                answer = browser_get(url, "arXiv")
                limit_over(url, sent)
                return answer
            except Refused as err:
                if not rate_limited(url, err.code, err.retry_after, sent):
                    stop_service(url, err.code)
                    err.temporary = True  # arXiv's HTTP 403 is a pace refusal too, which ends after hours
                    raise
            except Failed as err:
                said, failed = after_failure(err, said, False), True
            finally:
                _last_arxiv[0] = clock()
                if store is not None:
                    turn_ended(store, "export.arxiv.org", ARXIV_INTERVAL)
            if failed:
                sleep(TRY_AGAIN)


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
    turn = lambda: _reserve(_last_openalex, OPENALEX_INTERVAL, None, None)
    turn()
    return http_get(url, "OpenAlex", turn=turn)


def pubmed_journal(pmid: str, sleep: Optional[Callable] = None, clock: Optional[Callable] = None) -> str:
    """PubMed's abbreviation of the journal that published pmid, its esummary "source" (such as "AMIA Annu Symp
    Proc"), or "" when PubMed has none; requests start PUBMED_INTERVAL seconds apart and carry no contact details."""
    turn = lambda: _reserve(_last_pubmed, PUBMED_INTERVAL, sleep, clock)
    turn()
    raw = http_get(PUBMED_SUMMARY.format(pmid=urllib.parse.quote(str(pmid), safe="")), "PubMed", turn=turn)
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
    turn = lambda: _reserve(_last_core, CORE_INTERVAL, sleep, clock)
    turn()
    answer = _request(url, "CORE", accept, None, headers, CORE_TIMEOUT, turn=turn)
    return None if answer is None else answer[0]


def s2_get(url: str, data: Optional[bytes] = None, sleep: Optional[Callable] = None,
           clock: Optional[Callable] = None) -> Optional[bytes]:
    """GET, or POST data to, Semantic Scholar's Graph API, one request every S2_INTERVAL seconds; its key, from the
    semanticscholar record or S2_API_KEY, goes in the x-api-key header and is never printed."""
    api_key = platform_key("semanticscholar", "S2_API_KEY")
    headers = {"x-api-key": api_key} if api_key else None
    turn = lambda: _reserve(_last_s2, S2_INTERVAL, sleep, clock)
    turn()
    answer = _request(url, "Semantic Scholar", JSON_ACCEPT, None, headers, 60, data, turn=turn)
    return None if answer is None else answer[0]


def openaire_get(url: str, sleep: Optional[Callable] = None, clock: Optional[Callable] = None) -> Optional[bytes]:
    """GET OpenAIRE's Graph API, a search engine over the repositories and publishers OpenAIRE harvests, its requests
    starting OPENAIRE_INTERVAL seconds apart from any thread."""
    turn = lambda: _reserve(_last_openaire, OPENAIRE_INTERVAL, sleep, clock)
    turn()
    return http_get(url, "OpenAIRE", JSON_ACCEPT, turn=turn)


def audit_get(url: str) -> Optional[bytes]:
    """GET an answer of Audit Science, its requests starting AUDIT_INTERVAL seconds apart from any thread."""
    turn = lambda: _reserve(_last_audit, AUDIT_INTERVAL, None, None)
    turn()
    return http_get(url, "Audit Science", JSON_ACCEPT, turn=turn)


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
    not a web address, or on a site that is never used, is dropped."""
    seen, kept = set(), []
    for label, value in items:
        address = web_address(value)
        if address and address not in seen and not unused(address):
            seen.add(address)
            kept.append((label, address))
    return kept


def unrequested(url: str) -> str:
    """Why the script never requests an address as a copy, or "": a paywalled publisher's page, such as ScienceDirect's,
    one on a site that is never used, or an arXiv full text, which is downloaded in a browser."""
    if is_arxiv_address(url):
        return ARXIV_NOTE
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower().rstrip(".")   # www.example.org. is the same host
    for sites, note in ((PAYWALLED_SITES, PAYWALLED_NOTE), (UNUSED_SITES, UNUSED_NOTE)):
        if any(host == site or host.endswith("." + site) for site in sites):
            return note
    return ""


def unused(url: str) -> bool:
    """Whether an address is on a site that is never used, so that no list and no record offers it."""
    return unrequested(url) == UNUSED_NOTE


def is_arxiv_help(url: str) -> bool:
    """A page about arXiv itself, which is read as any web page is: its help, now on info.arxiv.org."""
    parts = urllib.parse.urlsplit(url or "")
    host = (parts.hostname or "").lower().rstrip(".")
    return host == "info.arxiv.org" or host in ("arxiv.org", "www.arxiv.org") and re.match(r"/help(?:/|$)", parts.path) is not None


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
    """Follow a redirect only to an address the script requests: one to a site that unrequested names, or to a
    service that refused an earlier request, is not followed, and the request ends with why. One to another service first waits
    for that service's turn, a page's as site_turn has it and a DOI's record as Crossref's requests do. The one that sent the
    request on has answered, so its own interval counts from then; when it is asked again within the same page, it is held
    again but has no second turn."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        trip = getattr(req, "trip", None) or types.SimpleNamespace(sites=None, hold=None, sent=time.monotonic(), left={})
        limit_over(req.full_url, trip.sent)
        why = "" if is_arxiv_help(newurl) else unrequested(newurl)
        if why:
            raise UnrequestedRedirect(req.full_url, newurl, why)
        check_service(newurl)
        name, before = service_of(newurl), service_of(req.full_url)
        moved = super().redirect_request(req, fp, code, msg, headers, newurl)
        if name != before:
            if fp is not None:
                fp.close()   # the wait can take long
            if trip.sites is None:
                _reserve([0.0, name], CROSSREF_INTERVAL, None, None)
            else:
                site_ended(before, trip.hold)
                trip.left[before] = time.time()
                if name in trip.sites:
                    hold_again(newurl, trip.hold, trip.left[name])
                else:
                    site_turn(newurl, trip.hold)
                trip.sites.append(name)
        if moved is not None:
            moved.trip, trip.sent = trip, time.monotonic()
        return moved


_opener = urllib.request.build_opener(UnrequestedRedirects)  # sends every request, also for a program that imports this module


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


def prefetch(dois, store: Optional[Path] = None) -> dict:
    """Ask CORE about several DOIs at once, CORE_BATCH to a search, Semantic Scholar's batch endpoint S2_BATCH_SIZE to
    a request and OpenAIRE OPENAIRE_BATCH to a request, one request at a time, keeping the answers for this process
    so that saving many studies waits on a few searches instead of one per study. store is the one the studies are saved to,
    whose record of its services the requests keep to. --links asks as its works need it instead (see batched). Returns counts of
    the searches made and failed."""
    if store is not None:
        with keeping_to(store):
            return prefetch(dois)
    wanted = sorted({d.lower() for d in dois if d and DOI_QUERY_RE.match(d)})
    report = {"dois": len(wanted), "core_searches": 0, "core_failed": 0, "s2_requests": 0, "s2_failed": 0,
              "openaire_requests": 0, "openaire_failed": 0}
    for i in range(0, len(wanted), OPENAIRE_BATCH):
        try:
            _openaire_cache.update(openaire_products(wanted[i:i + OPENAIRE_BATCH]))
            report["openaire_requests"] += 1
        except StudyError:
            report["openaire_failed"] += 1

    for i in range(0, len(wanted), CORE_BATCH):
        try:
            _core_cache.update(core_results(wanted[i:i + CORE_BATCH]))
            report["core_searches"] += 1
        except StudyError:
            report["core_failed"] += 1
    for i in range(0, len(wanted), S2_BATCH_SIZE):
        try:
            answers = s2_papers(wanted[i:i + S2_BATCH_SIZE])
        except StudyError:
            answers = {}
        _s2_cache.update(answers)
        report["s2_requests" if answers else "s2_failed"] += 1
    return report


def core_results(dois: list) -> dict:
    """Ask CORE about DOIs in one search; return {lowercase DOI: [its records]}. When a full page of results may have cut some
    off, only the DOIs found are returned, so the rest are asked again alone."""
    results = _core_search(" OR ".join('doi:"{0}"'.format(d) for d in dois), CORE_BATCH_SEARCH)
    found = {d: [] for d in dois}
    for result in results:
        doi = (result.get("doi") or "").lower()
        if doi in found:
            found[doi].append(result)
    return found if len(results) < CORE_PAGE else {d: rows for d, rows in found.items() if rows}


def s2_papers(dois: list) -> dict:
    """Ask Semantic Scholar about DOIs in one request; return {lowercase DOI: its open access PDF or ""}, or {} when the answer
    does not fit the question."""
    raw = s2_get(S2_BATCH, json.dumps({"ids": ["DOI:" + d for d in dois]}).encode("utf-8"))
    try:
        papers = json.loads(raw.decode("utf-8")) if raw else []
    except ValueError:
        papers = []
    return {d: _s2_pdf(paper) for d, paper in zip(dois, papers)} if isinstance(papers, list) and len(papers) == len(dois) else {}


def batched(last: list, cache: dict, doi: str, size: int, ask: Callable, ask_one: Callable):
    """A platform's answer about a DOI: from cache, or asked together with up to size - 1 DOIs of the links file whose works have
    not ended and that have no answer yet, so that one request serves them all, or alone. Works that need the same platform
    meanwhile wait for this answer; those that do not need it wait for nothing. last is the platform's, as _reserve takes it."""
    key = doi.lower()
    if key not in cache:
        limit_left(service_of("https://{0}/".format(last[1])))   # before the lock, which a work that waits for the platform can hold
    with _batch_locks.setdefault(id(cache), threading.Lock()):
        others = [d for d in list(_batch) if d != key and d not in cache][:size - 1] if key not in cache else []
        if others and DOI_QUERY_RE.match(key):
            cache.update(ask([key] + others))
        if key not in cache:
            cache[key] = ask_one(key)
        return cache[key]


def prefetch_arxiv(arxiv_ids, store: Optional[Path] = None) -> dict:
    """Ask arXiv's API for many records at once, ARXIV_BATCH IDs to a request through id_list, and keep each answer
    for this process, so that saving many arXiv works sends a few API requests instead of one per work. An ID the
    answer lacks is left to its own request. A refusal ends the prefetch, and the works then name it without a
    request. store is as for prefetch. Returns counts of the requests made and failed."""
    if store is not None:
        with keeping_to(store):
            return prefetch_arxiv(arxiv_ids)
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
    def one(_: str) -> str:
        raw = s2_get(S2_PAPER.format(doi=urllib.parse.quote(doi, safe="/")))
        try:
            return _s2_pdf(json.loads(raw.decode("utf-8")) if raw else {})
        except ValueError:
            return ""
    found = batched(_last_s2, _s2_cache, doi, S2_BATCH_SIZE, s2_papers, one)
    return [("Semantic Scholar", found)] if found and not unused(found) else []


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
    found = batched(_last_openaire, _openaire_cache, doi, OPENAIRE_BATCH, openaire_products,
                    lambda key: openaire_products([doi]).get(key))
    html_urls, pdf_urls = [], []
    for product in found or []:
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
    results = batched(_last_core, _core_cache, doi, CORE_BATCH, core_results, lambda _: _core_search('doi:"{0}"'.format(doi)))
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
                                     timeout=DOC_TIMEOUT, site=True), None
    except UnrequestedRedirect as err:
        return None, err.why if unused(err.target) else Redirected(err.why, err.target)
    except Paused:
        raise   # find_document tries it again
    except StudyError as err:
        return None, Unanswered(err) if err.temporary else str(err)
    if data is None:
        return None, "not found"
    if study_identity.is_pdf(data):
        return ("pdf", study_identity.from_pdf_start(data)), ""
    reason = fulltext_reason(data, charset)
    if reason and declared is not None and not reason.startswith("not an HTML page"):
        declared.extend((label + " page", address) for address in landing_pdfs(data, charset, served))
    return (None, reason) if reason else (("html", data), "")


def unfinished(name: str, data: bytes) -> str:
    """Why a downloaded file is not complete, or "": a browser's unfinished download, or a PDF cut off before its end."""
    if name.lower().endswith(UNFINISHED_SUFFIXES):
        return "a download the browser has not finished"
    if study_identity.is_pdf(data) and b"%%EOF" not in data[-2048:]:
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
    publisher's page or an arXiv full text is never requested and is listed once with why; one on a site that is never used
    is not even listed. A copy
    check_identity does not match with record is listed with why and never returned; the returned copy's verdict goes
    into checks under "found". A service that limits its requests is left for the end, and its wait is waited out only when no
    other source has a copy. Return ((extension, bytes, source URL) or None, [tried candidates with what each turned out to be])."""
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
        if why and url not in noted and not unused(url):
            noted.add(url)
            tried.append({"source": label, "url": url, "result": why})
        return bool(why)
    html_urls, pdf_urls = document_sources(ids, arxiv_meta, openalex)
    stages = [(html_urls, "html"), (pdf_urls, "pdf"), ("Semantic Scholar", "pdf"), ("OpenAIRE", "html"),
              ("OpenAIRE", "pdf"), ("CORE", "html"), ("CORE", "pdf")]
    platforms = {"Semantic Scholar": lambda doi: ([], s2_sources(doi)), "OpenAIRE": openaire_sources, "CORE": core_sources}
    listed, attempted, later = {}, set(), []

    def put_off(stage: tuple) -> bool:
        """Leave a stage whose service limits its requests for the end, unless this is the end."""
        if longest_wait():
            return False
        later.append(stage)
        return True

    def addresses(source, want: str) -> list:
        """One stage's addresses, for a platform those that it lists for the DOI."""
        if not isinstance(source, str):
            return source
        if source not in listed and ids.get("doi"):
            try:
                listed[source] = platforms[source](ids["doi"])
                if source == "CORE" and not any(listed[source]):
                    tried.append({"source": "CORE", "url": "", "result": "no record of the DOI with a copy"})
            except StudyError as err:
                if isinstance(err, Paused) and put_off((source, want)):
                    return []
                tried.append({"source": source, "url": "", "result": Unanswered(err)})
                listed[source] = ([], [])
        return listed.get(source, ([], []))[want == "pdf"]

    def fetched(label: str, url: str, want: str, declared: Optional[list]) -> Optional[tuple]:
        if (want, url) in attempted:
            return None
        attempted.add((want, url))
        if skipped(label, url):
            return None
        try:
            found, why = fetch_document(label, url, want, declared)
        except Paused as err:
            if put_off(([(label, url)], want)):
                attempted.discard((want, url))
                return None
            found, why = None, Unanswered(err)
        if found and accepted(label, url, found):
            return found[0], found[1], url
        if not found:
            tried.append(tried_entry(label, url, why))
        return None

    def search(stages: list, links: tuple) -> Optional[tuple]:
        declared = []
        for source, want in [*stages, ([], "pdf")]:   # the last one takes the PDFs that a page put off until now declares
            urls = addresses(source, want)
            if want == "pdf":  # the PDFs refused landing pages declared follow the source's own PDFs
                urls, declared = list(urls) + declared, []
            for label, url in urls:
                found = fetched(label, url, want, declared if want == "html" else None)
                if found:
                    return found
        # The given links supplement the platforms: tried last, each a page or a PDF by its address.
        declared = []
        for stage in (list(links), declared):
            for label, url in list(stage):
                want = "pdf" if stage is declared or urllib.parse.urlsplit(url).path.lower().endswith(".pdf") else "html"
                found = fetched(label, url, want, declared if stage is not declared else None)
                if found:
                    return found
        return None
    _waiting.longest = 0.0
    try:
        found = search(stages, links)
    finally:
        del _waiting.longest
    return found or search(list(later), ()), tried


def held_document(available: dict) -> Optional[str]:
    """Name a file the work already has, {name: a function returning its bytes}, as its document: an HTML page that
    fulltext_reason does not refuse, else the folder's PDF when it holds exactly one."""
    names = sorted(available)
    for name in names:
        if name.lower().endswith((".html", ".htm")) and not fulltext_reason(available[name]()):
            return name
    pdfs = [n for n in names if n.lower().endswith(".pdf") and study_identity.is_pdf(available[n]())]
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
    with store_held(root):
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


def folder_state(folder: Optional[Path]) -> Optional[dict]:
    """The files of a work's folder with their sizes and times, which show whether another save wrote there since."""
    if folder is None:
        return None
    found = {path.name: path.stat() for path in folder.iterdir() if not path.name.startswith(STAGE)}
    return {name: (stat_of.st_size, stat_of.st_mtime_ns) for name, stat_of in found.items()}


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
    with store_held(root):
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
    turn = lambda: _reserve(_last_crossref, CROSSREF_INTERVAL, None, None)
    with _crossref_lock:
        turn()
        raw = http_get(CROSSREF_WORK.format(doi=urllib.parse.quote(doi, safe="/")), "Crossref", JSON_ACCEPT, turn=turn)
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
        turn = lambda: _reserve(_last_openalex, OPENALEX_INTERVAL, None, None)
        turn()
        raw = http_get(url, "OpenAlex", turn=turn)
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


def audit_study(ids: dict) -> dict:
    """What Audit Science lists about a study, as study_audit.look_up gives it. That the site gives no answer, or one that cannot be
    read, is an answer too, so it never stops a save."""
    try:
        return study_audit.look_up(ids, audit_get)
    except (study_audit.Unreadable, StudyError) as err:
        return {"result": "no answer", "why": str(err)}


def audit_open(folder: Path) -> bool:
    """Whether the last check of a stored study got no answer."""
    files = record_files(folder)
    audit = (json.loads(files[0].read_text(encoding="utf-8")).get("audit") or {}) if len(files) == 1 else {}
    return audit.get("result") == "no answer" or "unanswered" in audit


def audit_store(root: Path, value: Optional[str] = None, today: Optional[str] = None, tell: Optional[Callable] = None) -> dict:
    """Ask Audit Science again about the stored study that value names or, without it, about every stored study without an answer of
    today, and write each answer into its record and its summary's front matter; nothing else of a study changes. The first study that
    gets no answer, or one that cannot be read, ends the run. Those whose last check ended so come last, so that one that never gets
    an answer keeps no other from being asked about. tell gets (the summary's path in the store, the title, the audit entry, what
    changed) after each. Return how many were stored, asked and left, and why the run ended early, if it did."""
    root, today = Path(root), today or time.strftime("%Y-%m-%d")
    check_store(root)
    tree = root / TREES["study"]
    with keeping_to(root):
        if value is None:
            with store_held(root):
                folders = sorted(work_folders(tree), key=audit_open)
        else:
            identifier = parse_identifier(value)
            if identifier["type"] == "web":
                raise StudyError("--audit takes a study's DOI, arXiv, OpenAlex, PMC or PubMed ID: {0!r}".format(value))
            folder = find_existing(root, {identifier["type"]: identifier["value"]})
            if folder is None or tree_of(root, folder) != "study":
                raise StudyError("{0} is not a study in {1}; save it first.".format(value, root))
            folders = [folder]
        done = {"stored": len(folders), "asked": 0, "left": 0, "why": ""}
        for place, folder in enumerate(folders):
            with store_held(root):
                files = record_files(folder) if folder.is_dir() else []
                record = json.loads(files[0].read_text(encoding="utf-8")) if len(files) == 1 else None
            if record is None:   # another command moved it meanwhile, or the folder needs a person
                done["left"] += 1
                print("not checked: {0} does not hold one record".format(folder), file=sys.stderr)
                continue
            earlier = record.get("audit") or {}
            if value is None and earlier.get("checked") == today and earlier["result"] != "no answer" and "unanswered" not in earlier:
                continue
            answer = audit_study(record.get("ids") or {})
            with store_held(root, write=True):
                files = record_files(folder) if folder.is_dir() else []
                now = json.loads(files[0].read_text(encoding="utf-8")) if len(files) == 1 else {}
                if now.get("id") != record["id"]:
                    done["left"] += 1
                    print("not checked: another command moved {0} meanwhile".format(folder), file=sys.stderr)
                    continue
                earlier = now.get("audit")
                now["audit"] = audit = study_audit.keep(earlier, answer, today)   # into the record as it is now: another save can have written it while the site was asked
                summary = folder / "SUMMARY_{0}.md".format(now["id"])
                held = summary.read_text(encoding="utf-8") if summary.is_file() else ""
                fetched = re.search(r'(?m)^fetched: "([^"\n]*)"$', held[:len(held) - len(split_summary(held))])
                shown = render_summary(now, fetched.group(1) if fetched else today, split_summary(held))
                _publish(root, tree, folder, None, [], [(summary.name, shown.encode("utf-8"), ""),
                                                        (files[0].name, json_text(now).encode("utf-8"), "")], files[0], [])
            done["asked"] += 1
            if tell is not None:
                tell(summary.relative_to(root).as_posix(), now.get("title") or "", audit, study_audit.changes(earlier, audit))
            if answer["result"] == "no answer":
                done["left"] += len(folders) - place - 1
                done["why"] = (audit.get("unanswered") or audit)["why"]
                break
    return done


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
        *([("audit", study_audit.statement(record["audit"]))] if record.get("audit") else []),
        ("files", [f["name"] for f in record["files"]]), ("keywords", record.get("keywords") or []),
    ]
    lines = ["---"] + ["{0}: {1}".format(k, json.dumps(v, ensure_ascii=False)) for k, v in values] + ["---"]
    return "\n".join(lines) + "\n" + body


def _write(path: Path, data: bytes) -> None:
    fd, temp = tempfile.mkstemp(prefix=STAGE, suffix=".tmp", dir=os.fspath(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        _patiently(os.replace, temp, os.fspath(path))
    except Exception:
        if os.path.lexists(temp):
            os.unlink(temp)
        raise


def _rename(old: Path, new: Path) -> None:
    """Rename a folder just written; on Windows a scanner that still reads a file in it delays the rename."""
    _patiently(os.rename, os.fspath(old), os.fspath(new))


def _patiently(step: Callable, *names) -> None:
    """Do one step on a file or folder, which Windows refuses for as long as another program or save reads it."""
    for attempt in range(50):
        try:
            step(*names)
            return
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(0.1)


# --------------------------------------------------------------------------- command


def gather(identifier: dict, others: bool = False) -> dict:
    """Fetch every record the study needs; nothing is written here. others goes on without OpenAlex when it gives no answer now and
    arXiv or doi.org has a record of the work: enough to look for a copy, while the store's own record waits for OpenAlex. missed is
    then why it gave none."""
    fetched = {"arxiv_xml": None, "arxiv": None, "openalex_raw": None, "openalex": None, "csl": None, "missed": None}
    arxiv_id = identifier["value"] if identifier["type"] == "arxiv" else None
    if arxiv_id:
        xml = in_browser_thread(lambda: _arxiv_cache.get(arxiv_id)
                                or arxiv_get(ARXIV_API.format(arxiv_id=urllib.parse.quote(arxiv_id, safe="/."))))
        if xml is None:
            raise StudyError("arXiv's API did not answer for {0}.".format(arxiv_id))
        fetched["arxiv_xml"], fetched["arxiv"] = xml, parse_arxiv_entry(xml, arxiv_id)
        key = "doi:10.48550/arxiv." + arxiv_id
    elif identifier["type"] in ("doi", "pmid", "pmcid"):
        key = "{0}:{1}".format(identifier["type"], identifier["value"])
    else:
        key = identifier["value"]
    try:
        raw = openalex_get(key)
    except StudyError as err:
        if not others or identifier["type"] not in ("arxiv", "doi"):
            raise
        raw, fetched["missed"] = None, err
    if raw is not None:
        fetched["openalex_raw"], fetched["openalex"] = raw, json.loads(raw.decode("utf-8"))
    elif identifier["type"] == "doi":
        address = DOI_CSL.format(doi=urllib.parse.quote(identifier["value"], safe="/"))
        turn = lambda: site_turn(address)   # the agency that doi.org sends the request on to has a turn of its own
        with _crossref_lock:
            turn()
            csl = http_get(address, "doi.org", CSL_ACCEPT, turn=turn)
        if csl is None:
            raise fetched["missed"] or StudyError("{0} was found on neither OpenAlex nor doi.org.".format(identifier["value"]))
        try:
            fetched["csl"] = json.loads(csl.decode("utf-8"))
        except ValueError:
            raise StudyError("doi.org returned no citation record for {0}.".format(identifier["value"]))
    elif not arxiv_id:
        raise StudyError("{0} was not found on OpenAlex.".format(identifier["value"]))
    return fetched


def read_checked(source: Path, digest: Optional[str]) -> bytes:
    """A file's bytes, a PDF's from its own start, which must still be the ones a caller compared and approved when it gives their
    SHA-256."""
    data = study_identity.from_pdf_start(source.read_bytes())
    if digest is not None and sha256_bytes(data) != digest:
        raise StudyError("{0} changed after it was checked; nothing was saved.".format(source))
    return data


def gather_web(identifier: dict, page_path: Optional[str], choice: Optional[str] = None,
               page_from: Optional[dict] = None) -> dict:
    """Read a web article from its address or from a page saved earlier; nothing is written here. choice is
    --page-address, as page_url takes it. page_from says what is known about a saved page: "served", the address that
    answered, "charset", which its headers declared, "sha256", its digest when it was checked, and "check", what the page was
    compared with, for the record's document_check."""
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
    if study_identity.is_pdf(data):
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


@contextlib.contextmanager
def store_held(root: Path, write: bool = False):
    """Hold the store while its works are looked up or, with write, while a save writes its files, so that no command reads what
    another one is writing. A store that no save has locked yet is read without the lock. What a thread does under the lock can ask
    for it again."""
    if getattr(_holding, "store", None) == root or not (write or os.path.lexists(root / STORE_LOCK)):
        yield
        return
    with _store_turn, locked(root / STORE_LOCK, "another save in {0} is writing; waiting for it to end".format(root)):
        _holding.store = root
        try:
            yield
        finally:
            _holding.store = None


def save_study(value: str, out_dir: Path, field: Optional[str] = None, add_files: tuple = (), want_document: bool = True,
               plan: bool = False, today: Optional[str] = None, kind: Optional[str] = None,
               page: Optional[str] = None, name: Optional[str] = None, links: tuple = (),
               title: Optional[str] = None, downloaded_from: Optional[str] = None,
               page_address: Optional[str] = None, confirmed: Optional[str] = None,
               version: Optional[str] = None, page_from: Optional[dict] = None) -> dict:
    """Save one work as _save_one does. Saves in one store, also from other threads and commands, run at the same time: only each
    service's own turns hold a request back, as the store's record of its services has them. When another save changed what this
    one had read, it is planned again with the answers it has."""
    options = dict(field=field, add_files=add_files, want_document=want_document, plan=plan, today=today, kind=kind,
                   page=page, name=name, links=links, title=title, downloaded_from=downloaded_from,
                   page_address=page_address, confirmed=confirmed, version=version, page_from=page_from)
    check_store(Path(out_dir))
    answers = {}
    with keeping_to(Path(out_dir), plan):
        while True:
            answers.pop("changed", None)
            try:
                saved = _save_one(value, out_dir, answers, **options)
            except (StudyError, OSError):
                changed = answers.pop("changed", None)
                if changed is None or not changed():
                    raise
            else:
                if saved is not None:
                    return saved


def _save_one(value: str, out_dir: Path, answers: dict, field: Optional[str] = None, add_files: tuple = (), want_document: bool = True,
              plan: bool = False, today: Optional[str] = None, kind: Optional[str] = None,
              page: Optional[str] = None, name: Optional[str] = None, links: tuple = (),
              title: Optional[str] = None, downloaded_from: Optional[str] = None,
              page_address: Optional[str] = None, confirmed: Optional[str] = None,
              version: Optional[str] = None, page_from: Optional[dict] = None) -> Optional[dict]:
    """Fetch one study, opinion or documentation page and save or update its folder; return what was written, or None when
    another save changed meanwhile what this one had read: nothing is written then, and answers, which holds what the services
    said, keeps the next try from asking again. links,
    (label, address) pairs, are tried for the study itself after the platforms find no copy. title, the work's title
    as published, replaces the source's and is recorded as given. downloaded_from, the web address the added files
    were downloaded from, such as an author's page, is recorded in each added file's source. page_address,
    "declared" or "served", settles which address names a web page (see page_url and find_page). An added file that
    becomes the study itself must match the record (see check_identity): another work's is refused, and a doubtful one
    is saved only with confirmed, who decided that it is the study and why. version names the version of that file, one
    of study_identity.VERSIONS, when a person or an agent read it there. Both go into the record's document_check, or, when
    another file stays the study, into the added file's own entry. An added file is a path, (name, path) or (name,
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
    told = {key: value.strip() for key, value in (("version", version), ("confirmed", confirmed)) if value}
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

    def once(what: str, ask: Callable):
        """What the services said to one question of this save, asked the first time."""
        if what not in answers:
            answers[what] = ask()
        return answers[what]
    fetched = dict(once("record", lambda: gather_web(identifier, page, page_address, page_from)
                        if identifier["type"] == "web" else gather(identifier)))
    web = fetched.get("web")
    ids = build_ids(identifier, fetched)

    def look_up() -> tuple:
        return find_page(root, fetched, ids, page_address) if web else (find_existing(root, ids), False)
    folder_name = None
    with store_held(root):
        existing, moves = look_up()
        state = folder_state(existing)

    def changed() -> bool:
        """Whether another save has written, since this one read them, the work's folder or one that has the name chosen for it."""
        with store_held(root, write=root.is_dir()):
            try:
                if look_up() != (existing, moves) or folder_state(existing) != state:
                    return True
            except (StudyError, OSError):
                return True
            return folder_name in store_names(root) - {existing.name if existing is not None else None}
    if not plan:
        answers["changed"] = changed
    id_kind, folder_id = primary_id(ids)

    def classify(custom: Optional[str], title: str) -> tuple:
        if web:
            return web_kind(web, custom)
        return (custom, "custom") if custom else resolve_kind(title, ids, fetched["openalex"], fetched["csl"])

    record, record_path, moved_from, old_id, left = None, None, None, None, []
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
        # The names that a save which was stopped had given up already: they go now, unless their files were changed since.
        left = [old for old in record.pop("replaced", []) if (existing / old["name"]).is_file() and not _is_link(existing / old["name"])
                and sha256_bytes((existing / old["name"]).read_bytes()) == old["sha256"]]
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
        shown = next((f.get("sha256") for f in record["files"] if f["name"] == record.get("document")), None)
        if (page_from or {}).get("check"):
            record["document_check"] = dict(page_from["check"], checked=today)
        elif shown != sha256_bytes(fetched["page_raw"]):   # the check was of another page than this one
            record.pop("document_check", None)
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
    if want_document and not web and (new_kind == "study" or locals_read):   # for another kind, only a file that is given
        available = {}
        if existing is not None:
            for entry in record.get("files", []):
                if (existing / entry["name"]).is_file():
                    available[entry["name"]] = lambda path=existing / entry["name"]: path.read_bytes()
        for name in skipped:
            available[name] = lambda path=current_dir / name: path.read_bytes()
        for name, data, _ in copies:
            available[name] = lambda data=data: data
        stored, found_check, untried = record.get("document"), {}, dict(available)
        held = stored if stored in available else held_document(untried)
        # A file that becomes the study itself in this run must be the study, and so must the study when its file is
        # given again with a version or a confirmation, which then replace the ones in its record. After a file that the
        # folder held already and that is not the study, the others it holds are tried.
        while held and (held != stored or held in given and (version or confirmed)):
            added, earlier = given.get(held), record.get("document_check") or {}
            entry = next((f for f in record.get("files", []) if f["name"] == held), {})
            confirmed = confirmed or (earlier.get("confirmed") if held == stored else None)
            origin = downloaded_from if added and downloaded_from else source_address(entry.get("source") or "")
            read = earlier.get("version") if held == stored and earlier.get("version") != "unknown" else None
            verdict = check_identity(record, available[held](), origin or "", version or read if added else None)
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
                del untried[held]
                held = held_document(untried)
            else:
                found_check["found"] = dict(verdict, **({"confirmed": confirmed.strip()} if verdict["verdict"] == "unsure"
                                                        else {}))
                break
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
        elif new_kind != "study":
            pass   # no copy is looked for, and what was added stays beside the record
        elif plan:  # a plan reads the records but fetches no copy: it lists the addresses a run tries first
            html_urls, pdf_urls = document_sources(record["ids"], arxiv_meta, openalex)
            tried += [{"source": label, "url": url, "result": unrequested(url) or "not fetched in a plan"}
                      for label, url in html_urls + pdf_urls + list(links) if not unused(url)]
            record["document"] = ""
        else:
            # A copy found for an earlier try was compared with the record as it was then. When another save has corrected that since,
            # the copy must match the record of now, or the search starts again.
            compared = json_text([record.get(key) for key in ("title", "authors", "published", "ids")])
            if "document" in answers and answers["compared"] != compared:
                copy, searched, _ = answers["document"]
                verdict = check_identity(record, copy[1], copy[2]) if copy else {"verdict": ""}
                if verdict["verdict"] == "match":
                    answers["document"] = (copy, searched, {"found": verdict})
                else:
                    del answers["document"]
                    answers.pop("references", None)   # they can come from the copy
            answers["compared"] = compared
            found, searched, checked = once("document", lambda: (*find_document(
                record["ids"], arxiv_meta, openalex, links, record, found_check), found_check))
            tried += searched
            found_check.update(checked)
            record["document"] = ""
            if found:
                # The first name that no file has, on a disk that takes A.pdf for a.pdf too, unless it is this very copy, left
                # there by a stopped save.
                taken, tail, number = {n.lower() for n in (*available, *reserved)}, "", 1
                while True:
                    name = "{0}{1}.{2}".format(folder_id, tail, found[0])
                    there = current_dir / name
                    if name.lower() not in taken and (not os.path.lexists(there) or (
                            there.is_file() and not _is_link(there) and there.read_bytes() == found[1])):
                        break
                    tail, number = ".study-copy" + ("-{0}".format(number) if number > 1 else ""), number + 1
                record["document"] = name
                writes.append((name, found[1], found[2]))
        if found_check.get("found"):  # what the copy was compared with, and which version it is
            record["document_check"] = dict(found_check["found"], checked=today)
        if record.get("document"):
            record.pop("document_search", None)
        elif new_kind == "study":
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

        def list_references() -> tuple:
            try:
                return build_references(record, openalex, document, today), "no reference list was found"
            except StudyError as err:
                return None, str(err)
        references, why = once("references", list_references)
        if references:
            writes.append((REFERENCES_FILE, json_text(references).encode("utf-8"), references["source"]))
            record.pop("references_search", None)
        else:
            record["references_search"] = {"checked": today, "result": why}

    # Whether Audit Science lists errors or signs of fraud in the study.
    audit_changes = []
    if new_kind != "study":
        record.pop("audit", None)
    elif not plan:
        earlier = record.get("audit")
        record["audit"] = study_audit.keep(earlier, once("audit", lambda: audit_study(record["ids"])), today)
        audit_changes = study_audit.changes(earlier, record["audit"])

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
    if told:   # what was said of a file that is kept beside the study belongs to that file
        for name in {dict(renames).get(n, n) for n in given} & files.keys() - {record.get("document")}:
            files[name] = dict(files[name], **told)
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
              "audit_changes": audit_changes, "address_note": address_note(fetched, old_id) if web else ""}
    if plan:
        return result

    root.mkdir(parents=True, exist_ok=True)
    _require_plain(root, "research store root", root)
    with store_held(root, write=True):
        if changed():
            return None
        del answers["changed"]   # from here on what changes is this save's own doing
        _publish(root, root / TREES[new_kind], study_dir, moved_from, renames, outputs, record_path, left)
    return result


def _publish(root: Path, tree_dir: Path, study_dir: Path, moved_from: Optional[Path], renames: list, outputs: list,
             record_path: Optional[Path], left: list) -> None:
    """Write a planned save. outputs, (name, bytes, source), end with the record. A new work's folder appears whole. In a
    stored work's folder the record is written last and in place of the old one, so until then the old record and all it
    names are still there, and a save that was stopped is made again from them. Only after it do the old names go, with those in
    left, which a stopped save gave up: until they are gone the record lists them under replaced, so that the next save removes them."""
    levels = [(tree_dir, "tree folder")]
    for part in study_dir.parent.relative_to(tree_dir).parts:
        levels.append((levels[-1][0] / part, "field folder"))
    for folder_path, label in levels:
        _require_plain(folder_path, label, root)
        if not folder_path.exists():
            folder_path.mkdir()
    if moved_from is not None:
        old_tree = root / TREES[tree_of(root, moved_from)]
        _patiently(os.rename, os.fspath(moved_from), os.fspath(study_dir))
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
    gone = [{"name": old, "sha256": sha256_bytes((study_dir / old).read_bytes())} for old, _ in renames if old not in files]
    gone += [old for old in left if old["name"] not in files and old not in gone]
    current = study_dir / (record_path.name if record_path is not None else record_name)
    _write(current, json_text(dict(json.loads(record_data.decode("utf-8")), replaced=gone)).encode("utf-8") if gone else record_data)
    if current.name != record_name:   # one step, so the folder never holds two records
        _patiently(os.replace, os.fspath(current), os.fspath(study_dir / record_name))
    if gone:
        for old in gone:
            _patiently(lambda name: (study_dir / name).unlink(missing_ok=True), old["name"])
        _write(study_dir / record_name, record_data)


def read_links(path: Path) -> dict:
    """Read a links file: a JSON object from each work's scholarly ID (DOI, arXiv, OpenAlex, PMC or PubMed ID) to the
    addresses to try for the study itself, each an address or {"url": address, "found_by": where it was found}. One on a
    site that is never used is left out. Return {ID: [(label, address)]}, the label being "<found_by> link" or "link"."""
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
            if pair not in pairs and not unused(pair[1]):
                pairs.append(pair)
        found[value] = pairs
    return found


def save_linked(path: Path, out_dir: Path, plan: bool = False) -> list:
    """Save every work a links file names with its links (see save_study), up to SAVERS at the same time, so that a work waits only for
    the services it needs itself. A platform is asked about several of their DOIs in one request (see batched), and arXiv about
    all their records first. Return [(ID, result or None, why it failed or "")], the works already stored first; one failure
    never stops the rest, and once arXiv refuses, the works that need it name the refusal without asking arXiv again."""
    entries = read_links(path)
    with keeping_to(Path(out_dir), plan):
        return _save_linked(entries, Path(out_dir), plan)


def _save_linked(entries: dict, root: Path, plan: bool) -> list:
    idents = {value: parse_identifier(value) for value in entries}
    index = index_store(root) if root.is_dir() else {}
    stored = [v for v in entries if any(index.get(key) for key in id_keys({idents[v]["type"]: idents[v]["value"]}))]
    results = {value: None for value in stored + [v for v in entries if v not in stored]}
    dois = {v: ident["value"].lower() for v, ident in idents.items()
            if ident["type"] == "doi" and DOI_QUERY_RE.match(ident["value"].lower())}

    def save(value: str) -> None:
        try:
            results[value] = (value, save_study(value, root, plan=plan, links=tuple(entries[value])), "")
        except StudyError as err:
            results[value] = (value, None, str(err))
        except Exception as err:  # one work's failure is reported and the batch goes on
            results[value] = (value, None, "{0}: {1}".format(type(err).__name__, err))
        finally:
            if value in dois:
                _batch.remove(dois[value])
    # A thread for each work: most of them only wait for a service, and those that wait for one hold up no other. They end with
    # the command, also when it is stopped. arXiv's requests come back to this thread, the only one its browser answers.
    waiting, savers, jobs = list(results), [], queue.SimpleQueue()

    def start_savers() -> None:
        """Start the next works, as many as may run beside those that still do. When the system gives no thread, they start once one
        of those has ended, or, when none runs, one after the other in this thread."""
        savers[:] = [saver for saver in savers if saver.is_alive()]
        while waiting and len(savers) < SAVERS:
            saver = threading.Thread(target=save, args=(waiting[0],), daemon=True)
            try:
                saver.start()
            except RuntimeError:
                if savers:
                    return
                save(waiting.pop(0))
            else:
                savers.append(saver)
                waiting.pop(0)
    _batch[:] = dois.values()
    with _jobs_lock:
        _browser_jobs[0] = (jobs, threading.get_ident())
    try:
        start_savers()
        prefetch_arxiv([ident["value"] for ident in idents.values() if ident["type"] == "arxiv"])
        while waiting or savers or not jobs.empty():
            start_savers()
            with contextlib.suppress(queue.Empty):
                ask, answer = jobs.get(timeout=0.1)
                try:
                    answer.set_result(ask())
                except Exception as err:
                    answer.set_exception(err)
    finally:
        with _jobs_lock:   # another thread of the program can have asked just now
            _browser_jobs[0] = None
            while not jobs.empty():
                jobs.get_nowait()[1].set_exception(Unreached("arXiv was not asked: the saves whose browser asks it have ended; ask again."))
        _batch.clear()
    return list(results.values())


def audit_lines(audit: Optional[dict], changed: list) -> list:
    """What a run says of a study's audit: the answer in one line, what changed, and why the site gave no answer this time."""
    if not audit:
        return []
    why = (audit.get("unanswered") or audit).get("why")
    return ["Audit Science: " + study_audit.statement(audit), *("  " + line for line in changed),
            *(["  no answer this time: " + why] if why else [])]


def main(argv=None) -> int:
    _unkept.clear()
    try:
        return run_command(argv)
    finally:
        end_store()   # also into a store that no save has made, so that the next run knows


def run_command(argv: Optional[list]) -> int:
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
                             "page of the author's; recorded in each added file's source")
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
    parser.add_argument("--audit", action="store_true",
                        help="ask Audit Science again whether it lists errors or signs of fraud in the stored study that the ID "
                             "names or, without one, in every stored study that got no answer today; save nothing else")
    parser.add_argument("--plan", action="store_true", help="print the folder and files without writing them; a store that is there still records "
                        "the turns of its lookups and a service's refusal")
    parser.add_argument("--self-test", action="store_true", help="run the self-test offline under --work and exit")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    args = parser.parse_args(argv)
    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --self-test needs --work, an approved folder for its sample files")
            return 2
        return run_self_test(args.work)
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
    if args.audit:
        others = [flag for flag, used in (("--field", args.field), ("--kind", args.kind), ("--name", args.name), ("--title", args.title),
                                          ("--page", args.page), ("--page-address", args.page_address), ("--links", args.links),
                                          ("--add-file", args.add_file or args.add_file_as), ("--downloaded-from", args.downloaded_from),
                                          ("--confirmed", args.confirmed), ("--copy-version", args.copy_version),
                                          ("--no-document", args.no_document), ("--plan", args.plan)) if used]
        if others or args.out_dir is None or not args.out_dir.is_dir():
            print("error: --audit asks about the studies in the store --out-dir names, which must exist, and takes only a stored "
                  "study's ID beside it{0}".format("; remove " + ", ".join(others) if others else ""), file=sys.stderr)
            return 2
        counts = {"findings": 0, "changed": 0}

        def tell(path: str, title: str, audit: dict, changed: list) -> None:
            counts["findings"] += audit["result"] == "findings"
            counts["changed"] += bool(changed)
            if args.study or changed or audit["result"] == "findings" or audit["result"] == "no answer" or audit.get("unanswered"):
                print("\n  ".join(["{0}\t{1}".format(path, title), *audit_lines(audit, changed)]), flush=True)
        try:
            use_named_store(args.out_dir, False)
            done = audit_store(args.out_dir, args.study, tell=tell)
        except StudyError as err:
            print("error: {0}".format(err), file=sys.stderr)
            return 1
        print("Studies: {0}; {1} asked about, {2} with a finding, {3} with a change, {4} left".format(
            done["stored"], done["asked"], counts["findings"], counts["changed"], done["left"]), file=sys.stderr)
        if done["why"]:
            print("error: Audit Science stopped answering: {0} The same command goes on where this one ended.".format(done["why"]),
                  file=sys.stderr)
        return 1 if done["why"] or done["left"] else 0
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
            use_named_store(args.out_dir, args.plan)
            results = save_linked(args.links, args.out_dir, args.plan)
        except StudyError as err:
            print("error: {0}".format(err), file=sys.stderr)
            return 1
        for value, result, why in results:
            if not why and result.get("title_current"):
                print("{0}: note: the source's title is now {1!r}; the record keeps {2!r}. Read the work and give "
                      "--title with its title as published.".format(value, result["title_current"],
                                                                     result["record"].get("title", "")), file=sys.stderr)
            if not why and not args.plan and (result["record"].get("audit") or {}).get("result") in ("findings", "no answer"):
                for line in audit_lines(result["record"]["audit"], result["audit_changes"]):
                    print("{0}: {1}".format(value, line), file=sys.stderr)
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
                   for entry in result["tried"] if entry.get("result") == ARXIV_NOTE]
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
        use_named_store(args.out_dir, args.plan)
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
    for line in audit_lines(result["record"].get("audit") if not args.plan else None, result["audit_changes"]):
        print("  " + line, file=sys.stderr)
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


# --------------------------------------------------------------------------- self-test


def run_self_test(work: Path) -> int:
    """Run the self-test offline, with cases that must pass and cases that must be refused, in an approved folder."""
    import email.message
    import io
    import itertools
    from unittest import mock

    real_browser_page = _browser_page  # the browser checks drive the real function against a fake Playwright
    real_identity = check_identity  # most fixtures hold no study's text, so only the identity checks drive the real one
    module = sys.modules[__name__]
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
        except StudyError as err:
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
            raise StudyError("example.test has no page at that address (HTTP 404).")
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
                return json.dumps(csl).encode("utf-8") if csl and accept == CSL_ACCEPT else None
            for key, work_record in openalex_works.items():
                if urllib.parse.unquote(url).endswith(key):
                    return json.dumps(work_record).encode("utf-8")
            return None
        return mock.patch.object(module, "http_get", side_effect=fake)

    def run(patch, func):
        _last_arxiv[0] = _last_core[0] = _last_s2[0] = _last_crossref[0] = _last_openalex[0] = _last_openaire[0] = 0.0
        _last_pubmed[0] = _last_audit[0] = 0.0
        _stopped.clear()
        _paused.clear()
        _own_services.clear()
        _arxiv_cache.clear()
        _core_cache.clear()
        _s2_cache.clear()
        _openaire_cache.clear()
        use_keys(None)
        offline = mock.patch.object(module, "_request", side_effect=StudyError("offline self-test: no network"))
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
        return (all(parse_identifier(v)["value"] == "2609.26532" for v in arxiv)
                and parse_identifier("2609.26532v2")["version"] == 2
                and parse_identifier("hep-th/9901001")["value"] == "hep-th/9901001"
                and all(parse_identifier(v) == {"type": "doi", "value": "10.1509/jmr.13.0350", "version": None}
                        for v in dois)
                and all(parse_identifier(v)["value"] == "W4236726206" for v in alex)
                and all(parse_identifier(v) == {"type": "pmcid", "value": "PMC8861750", "version": None} for v in
                        ["PMC8861750", "pmcid:pmc8861750", "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8861750/",
                         "https://pmc.ncbi.nlm.nih.gov/articles/PMC8861750/"])
                and all(parse_identifier(v) == {"type": "pmid", "value": "35308941", "version": None} for v in
                        ["pmid:35308941", "https://pubmed.ncbi.nlm.nih.gov/35308941/"]))

    @check("id_rejected", "unreadable text and other schemes are refused; another site's address is a web article")
    def _():
        return (parse_identifier("https://example.test/paper/1") == {"type": "web", "value": "https://example.test/paper/1",
                                                                     "version": None}
                and raises(lambda: parse_identifier("ftp://example.test/paper"), "Could not read")
                and raises(lambda: parse_identifier("https://example.test:99999/x"), "Not a web address")
                and raises(lambda: parse_identifier("not an id"), "Could not read"))

    @check("scholarly_host_pages", "a scholarly host's page that names no work is a web page; a work's address "
                                   "without a readable ID is refused")
    def _():
        pages = ["https://www.ncbi.nlm.nih.gov/books/NBK25497/", "https://arxiv.org/help/api/user-manual",
                 "https://pubmed.ncbi.nlm.nih.gov/help/", "https://europepmc.org/RestfulWebService"]
        works = ["https://arxiv.org/abs/not-an-id", "https://www.ncbi.nlm.nih.gov/pmc/articles/12345/",
                 "https://pmc.ncbi.nlm.nih.gov/articles/", "https://openalex.org/works/X1",
                 "https://europepmc.org/article/MED/35308941", "https://doi.org/not-a-doi",
                 "https://pubmed.ncbi.nlm.nih.gov/3530894l/", "https://www.ncbi.nlm.nih.gov/pubmed/35308941"]
        return (all(parse_identifier(v) == {"type": "web", "value": v, "version": None} for v in pages)
                and all(raises(lambda v=v: parse_identifier(v), "Could not read") for v in works)
                and parse_identifier("https://pmc.ncbi.nlm.nih.gov/articles/PMC8861750/")["type"] == "pmcid")

    @check("folder_id", "DOI first, then arXiv, then OpenAlex; old-style arXiv and long DOIs stay stable")
    def _():
        long_doi = "10.1002/(sici)1097-4571(199806)49:8<693::aid-asi4>3.0.co;2-o-with-a-very-long-tail"
        slug = doi_slug(long_doi)
        return (primary_id({"doi": "10.1509/jmr.13.0350", "arxiv": "2609.26532"}) == ("doi", "10.1509_jmr.13.0350")
                and primary_id({"arxiv": "hep-th/9901001", "openalex": "W1"}) == ("arxiv", "hep-th_9901001")
                and primary_id({"openalex": "W4236726206"}) == ("openalex", "W4236726206")
                and len(slug) == 64 and slug == doi_slug(long_doi.upper()) and re.match(r"^[a-z0-9._-]+$", slug))

    @check("custom_field", "--field is <main subject>/<sub topic>, each one or two words joined by _ within 32 "
                           "characters; a table folder or an OpenAlex subfield's slug takes the table's names")
    def _():
        ok = (resolve_field("business/viral_marketing", None) == ("business/viral_marketing", "business",
                                                                  "viral_marketing", "custom")
              and resolve_field("planetary_sciences/space", None) == (
                  "planetary_sciences/space", "Earth and Planetary Sciences", "Space and Planetary Science", "custom")
              and resolve_field("space-and-planetary-science", None)[0] == "planetary_sciences/space"
              and resolve_field("biology/biotechnology", None)[2] == "Biotechnology"
              and resolve_field("marketing", None)[0] == "business/marketing")
        bad = ["game_design", "computer_science", "earth-and-planetary-sciences", "a/b/c", "Business/x", "/x", "x/",
               "a/three_word_topic", "a/" + "b" * 33, "two__under/x", ""]
        return ok and all(raises(lambda v=v: resolve_field(v, None), "--field must") for v in bad)

    @check("openalex_field", "OpenAlex's subfield gives <main subject>/<sub topic> by ID or name; every table name "
                             "has at most two words; an unknown or missing subfield is refused")
    def _():
        def topic(name, number=None):
            subfield = dict({"display_name": name}, **({"id": "https://openalex.org/subfields/{0}".format(number)}
                                                        if number else {}))
            return {"primary_topic": {"field": {"display_name": "x"}, "subfield": subfield}}
        names = list(FIELD_SUBJECTS.values()) + [t for _, t in SUBFIELD_TOPICS.values()]
        folders = [subfield_folder(k) for k in SUBFIELD_TOPICS]
        return (resolve_field(None, work_doi) == ("business/marketing", "Business, Management and Accounting",
                                                  "Marketing", "openalex")
                and resolve_field(None, topic("Space and Planetary Science"))[0] == "planetary_sciences/space"
                and resolve_field(None, topic("A renamed subfield", 2406))[0] == "biology/virology"
                and resolve_field(None, topic("Immunology", 2403))[0] == "biology/immunology"
                and set(FIELD_SUBJECTS) == set(OPENALEX_FIELDS) and len(SUBFIELD_TOPICS) == 252
                and all(k // 100 in FIELD_SUBJECTS for k in SUBFIELD_TOPICS)
                and all(len(n) <= CUSTOM_FIELD_MAX and CUSTOM_FIELD_RE.match(n) for n in names)
                and sorted({f for f in folders if folders.count(f) > 1}) == ["biology/biotechnology"]
                and raises(lambda: resolve_field(None, topic("Space Law")), "no folder")
                and raises(lambda: resolve_field(None, {"primary_topic": None}), "no field"))

    @check("layout_arxiv", "an arXiv preprint lands in <field>/<the name its main title gives>/ with its one record and "
                           "no saved lookups; its full text is never requested but listed for the browser, and the "
                           "PDF added from there is the study itself")
    def _():
        root = temporary / "arxiv"
        net = lambda: network({"doi:10.48550/arxiv.2609.26532": work_arxiv})
        result = run(net(), lambda: save_study("https://arxiv.org/abs/2609.26532", root))
        folder = root / "studies" / "computer_science" / "artificial_intelligence" / "reflex-jev"
        first, tried = sorted(p.name for p in folder.iterdir()), result["record"]["document_search"]["tried"]
        saved = temporary / "arxiv-download"
        saved.mkdir()
        (saved / "2609.26532v2.pdf").write_bytes(fixture_pdf)
        run(net(), lambda: save_study("2609.26532", root, add_files=(str(saved / "2609.26532v2.pdf"),),
                                      downloaded_from="https://arxiv.org/pdf/2609.26532v2", version="preprint"))
        names = sorted(p.name for p in folder.iterdir())
        record = json.loads((folder / "2609.26532.study.json").read_text(encoding="utf-8"))
        return (result["directory"] == folder and first == ["2609.26532.study.json", "SUMMARY_2609.26532.md"]
                and tried == [{"source": "arXiv", "url": "https://arxiv.org/pdf/2609.26532v2", "result": ARXIV_NOTE}]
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
                     lambda: save_study("10.1509/jmr.13.0350", root))
        return (result["directory"] == root / "studies" / "business" / "marketing" / "valuable-virality"
                and result["record"]["kind_basis"] == "OpenAlex type article")

    @check("subfolder_move", "a work in a field subfolder is found again and moves to another tree with its subfolder")
    def _():
        root = temporary / "subfolder"
        net = lambda: network({"doi:10.48550/arxiv.2609.26532": work_arxiv})
        first = run(net(), lambda: save_study("https://arxiv.org/abs/2609.26532", root, want_document=False))
        again = run(net(), lambda: save_study("2609.26532", root, want_document=False))
        moved = run(net(), lambda: save_study("2609.26532", root, want_document=False, kind="opinion"))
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
            return resolve_kind(title, ids or {}, alex, csl)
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
                     lambda: save_study("10.3389/fpsyg.2017.01197", root))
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
        refused = raises(lambda: run(net(), lambda: save_study("10.1509/jmr.13.0350", root)), "pass --kind")
        result = run(net(), lambda: save_study("10.1509/jmr.13.0350", root, kind="opinion"))
        return (refused and result["directory"].parent.parent.parent == root / "opinions"
                and result["record"]["kind_basis"] == "custom"
                and raises(lambda: save_study("10.1509/jmr.13.0350", root, kind="news"), "--kind must"))

    @check("kind_move", "a stored kind stays; --kind moves the folder to the other tree; an unclassified record is classified")
    def _():
        root = temporary / "move"
        net = lambda: network({"doi:10.3389/fpsyg.2017.01197": work_editorial, "W2741234567": work_editorial})
        first = run(net(), lambda: save_study("10.3389/fpsyg.2017.01197", root, kind="study"))
        summary = first["directory"] / "SUMMARY_10.3389_fpsyg.2017.01197.md"
        summary.write_bytes((summary.read_text(encoding="utf-8") + "Body.\n").encode("utf-8"))
        sticky = run(net(), lambda: save_study("10.3389/fpsyg.2017.01197", root))
        planned = run(net(), lambda: save_study("W2741234567", root, kind="opinion", plan=True))
        plan_kept = first["directory"].exists() and not (root / "opinions").exists()
        moved = run(net(), lambda: save_study("W2741234567", root, kind="opinion"))
        target = root / "opinions" / "neuroscience" / "cognitive" / editorial_name
        names = sorted(p.name for p in target.iterdir())
        legacy = temporary / "legacy"
        made = run(net(), lambda: save_study("10.3389/fpsyg.2017.01197", legacy, kind="study"))
        path = made["directory"] / "10.3389_fpsyg.2017.01197.study.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("kind")
        data.pop("kind_basis")
        path.write_text(json.dumps(data), encoding="utf-8")
        again = run(net(), lambda: save_study("10.3389/fpsyg.2017.01197", legacy))
        wrong = json.loads((again["directory"] / "10.3389_fpsyg.2017.01197.opinion.json").read_text(encoding="utf-8"))
        wrong["kind"] = "study"
        (again["directory"] / "10.3389_fpsyg.2017.01197.opinion.json").write_text(json.dumps(wrong), encoding="utf-8")
        mismatch = raises(lambda: run(net(), lambda: save_study("10.3389/fpsyg.2017.01197", legacy)), "sits in opinions")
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
        refused = (raises(lambda: run(web_network({url: news_page}), lambda: save_study(url, root)), "no field")
                   and not root.exists())
        result = run(web_network({url: news_page}), lambda: save_study(url, root, field="biology/plants"))
        folder_id = web_id("https://www.bas.ac.uk/news/moss/")
        folder = root / "opinions" / "biology" / "plants" / "antarctic-moss-revived-after-centuries"
        names = sorted(p.name for p in folder.iterdir())
        record = result["record"]
        again = "https://www.bas.ac.uk/news/moss"
        second = run(web_network({again: news_page}), lambda: save_study(again, root))
        return (refused and result["directory"] == folder
                and re.match(r"^bas-ac-uk-[0-9a-f]{12}$", folder_id) and folder_id == web_id("https://bas.ac.uk/news/moss")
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
        undated = read_page(page(article_head))
        docs = read_page(page('<script type="application/ld+json">{"@type": "TechArticle", "datePublished": '
                              '"2025-01-02"}</script>' + article_head + dated))
        doi = read_page(page(article_head + dated + '<meta name="citation_doi" content="10.1509/JMR.13.0350">'))
        cited = read_page(page(article_head + dated + '<meta name="citation_title" content="A Paper">'))
        root = temporary / "web-gate"
        saved = run(web_network({"https://example.test/a": page(article_head)}),
                    lambda: save_study("https://example.test/a", root, field="misc/general", kind="opinion"))
        graph_dated = read_page(page(article_head + '<script type="application/ld+json">{"@graph": [{"@type": '
                                     '"WebPage", "datePublished": "2014-03-17T00:00:02+00:00"}]}</script>'))
        return (web_kind(read_page(page(article_head + dated)), None) == ("opinion", "web article")
                and web_kind(graph_dated, None) == ("opinion", "web article") and graph_dated["published"] == "2014-03-17"
                and raises(lambda: web_kind(undated, None), "dated article")
                and web_kind(docs, None) == ("documentation", "page type TechArticle")
                and raises(lambda: web_kind(undated, None), "--kind opinion or --kind documentation")
                and raises(lambda: web_kind(doi, "opinion"), "DOI 10.1509/jmr.13.0350")
                and raises(lambda: web_kind(cited, None), "citation tags")
                and saved["record"]["kind_basis"] == "custom"
                and raises(lambda: run(web_network({"https://example.test/r.pdf": b"%PDF-1.7 report"}),
                                       lambda: save_study("https://example.test/r.pdf", root, field="misc/general")), "serves a PDF"))

    @check("layout_documentation", "a documentation page, typed or named by --kind, lands in documentation/<field>/")
    def _():
        root = temporary / "docs"
        typed = page('<meta property="og:title" content="Limits"><script type="application/ld+json">{"@type": '
                     '"TechArticle", "headline": "Limits"}</script><link rel="canonical" href="https://docs.example.test/limits/">')
        plain = page('<title>Giant panda | Zoo</title><link rel="canonical" href="https://zoo.example.test/animals/panda">')
        net = lambda: web_network({"https://docs.example.test/limits": typed, "https://zoo.example.test/animals/panda": plain})
        first = run(net(), lambda: save_study("https://docs.example.test/limits", root, field="computer_science/software"))
        refused = raises(lambda: run(net(), lambda: save_study("https://zoo.example.test/animals/panda", root,
                                                               field="veterinary/small_animals")), "--kind opinion or --kind")
        second = run(net(), lambda: save_study("https://zoo.example.test/animals/panda", root, field="veterinary/small_animals",
                                               kind="documentation"))
        folder_id = web_id("https://docs.example.test/limits/")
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
                     lambda: save_study("https://www.bas.ac.uk/news/moss/", root, field="biology/plants",
                                        page=str(saved / "page.html")))
        entry = [f for f in result["record"]["files"] if f["name"].endswith(".page.html")][0]
        return (entry["source"].startswith("downloaded from https://www.bas.ac.uk/news/moss/, copied from ")
                and entry["source"].endswith("/saved/page.html")
                and raises(lambda: save_study("10.1509/jmr.13.0350", root, page=str(saved / "page.html")), "only for a web"))

    def site_pages(declared: str, *paths: str) -> dict:
        """Pages of one site, by address, that all declare the same og:url."""
        return {"https://design.example.test" + path: page(
            '<title>{0}</title><meta property="og:url" content="{1}">'.format(path.strip("/").title(), declared))
            for path in paths}

    def save_page(root: Path, pages: dict, path: str, **options) -> dict:
        return run(web_network(pages), lambda: save_study("https://design.example.test" + path, root,
                                                          field="computer_science/design", kind="documentation", **options))

    @check("declared_address", "a declared address is used only on the served page's host, and the site's front page only "
                               "for itself; --page-address settles it")
    def _():
        color = "https://www.design.example.test/color/"
        front = "https://design.example.test/"
        used = ["https://design.example.test/color", "http://design.example.test/colour"]
        refused = {"https://REPLACE_ME/": "another host", "https://internal.design.example.test/color": "another host",
                   front: "front page", "https://design.example.test:99999/x": "not a web address"}
        return (all(page_url(declared, color) == (declared, "") for declared in used)
                and all(page_url(declared, color)[0] == color and why in page_url(declared, color)[1]
                        for declared, why in refused.items())
                and all(page_url(declared, color) == (color, "") for declared in ("", "mailto:press@example.test"))
                and page_url(front, front + "?utm_source=x") == (front, "")
                and page_url(front, front + "?p=123") == (front + "?p=123", "it is the site's front page")
                and page_url(front, front + "?p=123", "declared") == (front, "")
                and page_url(front + "?p=123", front + "?p=123&utm_source=x") == (front + "?p=123", "")
                and page_url("https://REPLACE_ME/", color, "declared") == ("https://REPLACE_ME/", "")
                and page_url("https://design.example.test/colour", color, "served")[0] == color
                and source_address("downloaded from https://a.example/x, copied from D:/p.html") == "https://a.example/x"
                and source_address("https://a.example/x") == "https://a.example/x"
                and source_address("copied from D:/p.html") == "")

    @check("shared_placeholder", "two pages of one site that declare the same placeholder og:url are two works, and "
                                 "neither replaces the other")
    def _():
        root = temporary / "placeholder"
        pages = site_pages("https://REPLACE_ME/", "/color", "/onboarding")
        first = save_page(root, pages, "/color")
        second = save_page(root, pages, "/onboarding", name="fluent-onboarding")
        stored = first["directory"] / (first["id"] + ".page.html")
        return (first["id"] == web_id("https://design.example.test/color") and not second["existing"]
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
                and icons["id"] == web_id("https://design.example.test/icons")
                and replaced["directory"] == first["directory"]
                and stored.read_bytes() == pages["https://design.example.test/start"]
                and raises(lambda: save_study("10.1509/jmr.13.0350", root, page_address="served"), "only for a web"))

    @check("stored_file_page_kept", "a page given with --page records its address, so a page from another address stops "
                                    "too; one stored from a file without an address goes by its record's address")
    def _():
        root, saved = temporary / "file-address", temporary / "file-pages"
        saved.mkdir()
        pages = site_pages("https://design.example.test/start", "/color", "/start")
        (saved / "color.html").write_bytes(pages["https://design.example.test/color"])
        first = save_page(root, {}, "/color", page=str(saved / "color.html"))
        stops = raises(lambda: save_page(root, pages, "/start"), "holds the page from https://design.example.test/color")
        record_path = record_files(first["directory"])[0]
        record = json.loads(record_path.read_text(encoding="utf-8"))
        for entry in record["files"]:
            entry["source"] = "copied from D:/pages/color.html"  # as the script recorded such a page before
        record_path.write_bytes((json_text(record)).encode("utf-8"))
        return (stops and raises(lambda: save_page(root, pages, "/color"), "nothing was saved")
                and save_page(root, pages, "/start")["existing"])

    @check("wrong_address_moved", "a page stored under a declared address refused now is found again and keeps it, with a "
                                  "note; --page-address served moves its ID, files and summary body to its own address")
    def _():
        root = temporary / "wrong-address"
        pages = site_pages("https://internal.example.test/color", "/color", "/icons")
        first = save_page(root, pages, "/color", page_address="declared")   # as every earlier version stored it
        old = web_id("https://internal.example.test/color")
        summary = first["directory"] / "SUMMARY_{0}.md".format(old)
        summary.write_bytes((summary.read_text(encoding="utf-8") + "Read in full.\n").encode("utf-8"))
        kept = save_page(root, pages, "/color")
        other = save_page(root, pages, "/icons")
        planned = save_page(root, pages, "/color", page_address="served", plan=True)
        unmoved = summary.is_file()
        new, real_write, real_replace = web_id("https://design.example.test/color"), _write, os.replace

        def stopped(path, data):   # a stop just before the record, when the new names are written already
            if path.name.endswith(".documentation.json"):
                raise KeyboardInterrupt
            real_write(path, data)

        def unnamed(old_name, new_name):   # a stop between the new record and its name
            if str(new_name).endswith(new + ".documentation.json"):
                raise KeyboardInterrupt
            real_replace(old_name, new_name)
        between, real_unlink = [], Path.unlink

        def left(path, missing_ok=False):   # a stop before the old names go
            if old in path.name and not path.name.endswith(".json"):
                raise KeyboardInterrupt
            real_unlink(path, missing_ok=missing_ok)
        for target, name, broken in ((module, "_write", stopped), (os, "replace", unnamed), (Path, "unlink", left)):
            try:
                with mock.patch.object(target, name, new=broken):
                    save_page(root, pages, "/color", page_address="served")
            except KeyboardInterrupt:
                between.append((len(record_files(first["directory"])), summary.is_file()))
        other_root = temporary / "wrong-address-edited"   # the same, but the owner wrote in the old summary after the stop
        shutil.copytree(root, other_root)
        edited = other_root / summary.relative_to(root)
        edited.write_bytes(edited.read_bytes() + b"Written since.\n")
        kept_edit = save_page(other_root, pages, "/color")["directory"]
        kept_edit = (edited.is_file() and not (kept_edit / (old + ".page.html")).exists()
                     and "replaced" not in json.loads(record_files(kept_edit)[0].read_text(encoding="utf-8")))
        moved = save_page(root, pages, "/color", page_address="served")
        record = json.loads(record_files(moved["directory"])[0].read_text(encoding="utf-8"))
        return (between == [(1, True)] * 3 and kept_edit and "replaced" not in record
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
        given = all(raises(lambda n=n: save_study("https://example.test/a", root, field="biology/plants",
                                                  kind="documentation", page=str(saved / n)), "not the work")
                    for n in shells)
        fetched = raises(lambda: run(web_network({"https://example.test/b": shells["bot.html"]}),
                                     lambda: save_study("https://example.test/b", root, field="biology/plants",
                                                        kind="documentation")), "bot check")
        added = raises(lambda: run(network({"doi:10.1509/jmr.13.0350": work_doi}),
                                   lambda: save_study("10.1509/jmr.13.0350", root,
                                                      add_files=(str(saved / "recaptcha.html"),))), "not the work")
        shell = (b"<html><head><title>Docs</title></head><body><noscript>This website requires JavaScript."
                 b"</noscript></body></html>")
        return (given and fetched and added and not root.exists() and not_work_page(forum) == ""
                and not_work_page(shell) == "" and not_work_page(b"<title>Page not found</title><p>Gone</p>") == ""
                and not_work_page(news_page) == "" and not_work_page("Error handling in Python".join(
                    ["<html><head><title>", "</title></head><body>" + body_text + "</body></html>"]).encode()) == "")

    @check("web_id_stable", "scheme, www., port, fragment, tracking, query order and a trailing / do not change the ID")
    def _():
        same = ["https://www.bas.ac.uk/news/moss/", "http://bas.ac.uk/news/moss", "https://BAS.ac.uk/news/moss/#top",
                "https://bas.ac.uk/news/moss/?utm_source=x&utm_medium=y&fbclid=z", "https://bas.ac.uk:443/news/moss"]
        return (len({web_id(u) for u in same}) == 1
                and web_id("https://example.test/a?b=2&a=1") == web_id("https://example.test/a?a=1&b=2")
                and web_id("https://bas.ac.uk/news/moss?page=2") != web_id(same[0])
                and raises(lambda: normalize_url("ftp://example.test/x"), "Not a web address"))

    @check("page_charset", "a page is decoded by its declared charset, and JSON-LD gives authors and the date")
    def _():
        data = ('<html><head><meta charset="windows-1252"><title>Caf\xe9 news</title>'
                '<script type="application/ld+json">[{"@type": "BlogPosting", "datePublished": "2024/05/06", '
                '"author": [{"@type": "Person", "name": "A. Writer"}]}]</script></head></html>').encode("cp1252")
        found = read_page(data)
        return (found["title"] == "Caf\xe9 news" and found["published"] == "2024-05-06"
                and found["authors"] == ["A. Writer"] and found["article"])

    @check("no_field_refused", "a study without an OpenAlex field or --field writes nothing")
    def _():
        root = temporary / "nofield"
        unclassified = dict(work_doi, primary_topic=None)
        refused = raises(lambda: run(network({"doi:10.1509/jmr.13.0350": unclassified}),
                                     lambda: save_study("10.1509/jmr.13.0350", root)), "no field")
        return refused and not root.exists()

    @check("custom_field_saved", "--field places the study and is recorded as custom")
    def _():
        root = temporary / "custom"
        result = run(network({"doi:10.1509/jmr.13.0350": dict(work_doi, primary_topic=None)}),
                     lambda: save_study("10.1509/jmr.13.0350", root, field="business/viral_marketing"))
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
        refused = raises(lambda: run(net(), lambda: save_study("10.19011/sor.59.4_161", root)), "no field")
        unnamed = raises(lambda: run(net(), lambda: save_study("10.19011/sor.59.4_161", root,
                                                                field="psychology/reading")), "no folder name")
        result = run(net(), lambda: save_study("10.19011/sor.59.4_161", root, field="psychology/reading",
                                               name="positive-reading-mood"))
        saved = result["record"]
        return (refused and unnamed
                and result["directory"] == root / "studies" / "psychology" / "reading" / "positive-reading-mood"
                and result["record"]["name_basis"] == "given"
                and saved["kind_basis"] == "doi.org type article-journal"
                and not (result["directory"] / "10.19011_sor.59.4_161.doi-csl.json").exists()
                and saved["source"] == "doi.org" and saved["published"] == "2017-04"
                and saved["authors"] == ["Yuki Fukuda"] and saved["venue"] == "Reading Science"
                and raises(lambda: run(network({}), lambda: save_study("10.1234/missing", root, field="x")),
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
        first = run(network({"pmcid:PMC8861750": work_pmc}), lambda: save_study("PMC8861750", root))
        second = run(network({"pmid:35308941": work_pmc}), lambda: save_study("pmid:35308941", root))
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
        pubmed_url = PUBMED_SUMMARY.format(pmid="31000001")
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
                         lambda: save_study("W90000000{0}".format(number), root, want_document=False))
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
                raise Refused("PubMed request failed (HTTP 503).", 503)
            return json.dumps(refusing_work).encode("utf-8") if url.endswith("W900000006") else None
        kept = run(mock.patch.object(module, "http_get", side_effect=refusing),
                   lambda: save_study("W900000006", root, want_document=False))["record"]["venue"]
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
                       lambda: save_study(doi, root, want_document=False, title=title))

        first = save("Valuable Virality")
        same = save("<i>valuable</i> VIRALITY.")
        changed = save("Valuable Virality1")
        given = save("Valuable Virality1", title="Valuable Virality: What Makes Content Shared")
        after = save("Valuable Virality1")
        summary = (given["directory"] / "SUMMARY_10.1509_jmr.13.0350.md").read_text(encoding="utf-8")
        fresh_work = dict(work_doi, id="https://openalex.org/W5000000005", doi="https://doi.org/10.1000/fresh.1",
                          display_name="Fresh Findings1")
        fresh = run(network({"doi:10.1000/fresh.1": fresh_work}),
                    lambda: save_study("10.1000/fresh.1", root, want_document=False, title="Fresh Findings"))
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
        first = run(network({"doi:10.1509/jmr.13.0350": work_doi}), lambda: save_study("10.1509/jmr.13.0350", root))
        moved = dict(work_doi, display_name="A New Title", primary_topic=work_arxiv["primary_topic"])
        second = run(network({"W4236726206": moved}), lambda: save_study("W4236726206", root))
        return (second["existing"] and second["directory"] == first["directory"]
                and work_folders(root / "studies") == [first["directory"]])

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
                                  lambda: save_study("10.1509/jmr.13.0350", root)), "point to 2 folders")

    @check("add_file", "--add-file copies with its source and hash; same bytes skip; different bytes stop")
    def _():
        root, local = temporary / "add", temporary / "local"
        local.mkdir()
        (local / "paper.pdf").write_bytes(b"%PDF local")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        first = run(net(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "paper.pdf"),)))
        entry = [f for f in first["record"]["files"] if f["name"] == "paper.pdf"][0]
        again = run(net(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "paper.pdf"),)))
        (local / "paper.pdf").write_bytes(b"%PDF changed")
        refused = raises(lambda: run(net(), lambda: save_study("10.1509/jmr.13.0350", root,
                                                               add_files=(str(local / "paper.pdf"),))), "different")
        return (entry["source"].startswith("copied from ") and entry["sha256"] == sha256_bytes(b"%PDF local")
                and again["skipped"] == ["paper.pdf"] and refused)

    @check("downloaded_from_final_name", "--downloaded-from for a file already held goes to the name it ends with")
    def _():
        root, local = temporary / "add-renamed", temporary / "local-renamed"
        local.mkdir()
        (local / "paper.pdf").write_bytes(b"%PDF-1.4 held\n%%EOF")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        run(net(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "paper.pdf"),),
                                      want_document=False))
        page = "https://author.example/publications/1"
        again = run(net(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "paper.pdf"),),
                                              downloaded_from=page))
        names = {f["name"]: f["source"] for f in again["record"]["files"]}
        final = again["record"].get("document")
        return (again["skipped"] == ["paper.pdf"] and final and final != "paper.pdf" and "paper.pdf" not in names
                and names[final].startswith("downloaded from " + page))

    @check("redirect_listed_for_browser", "a candidate that redirects to an arXiv full text is listed under that address with its "
           "browser note, never requested")
    def _():
        target = "https://arxiv.org/pdf/2407.01407"

        def redirects(url, *args, **kwargs):
            raise UnrequestedRedirect(url, target, unrequested(target))
        with mock.patch.object(module, "http_get", side_effect=redirects), \
                mock.patch.object(module, "fetch_page", side_effect=redirects):
            found, why = fetch_document("Bing link", "https://example.org/paper.pdf", "pdf")
        entry = tried_entry("Bing link", "https://example.org/paper.pdf", why)
        return (found is None and entry["url"] == target and entry["result"] == ARXIV_NOTE
                and entry["redirected_from"] == "https://example.org/paper.pdf")

    @check("add_file_as", "--add-file-as copies under the given name; a path or hidden name is refused")
    def _():
        root, local = temporary / "add-as", temporary / "local-as"
        local.mkdir()
        (local / "paper.pdf").write_bytes(b"%PDF named")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        result = run(net(), lambda: main(["10.1509/jmr.13.0350", "--out-dir", str(root), "--add-file-as",
                                          "akpinar-2017.paper.pdf", str(local / "paper.pdf")]))
        folder = root / "studies" / "business" / "marketing" / "valuable-virality"
        record = json.loads((folder / "10.1509_jmr.13.0350.study.json").read_text(encoding="utf-8"))
        entry = [f for f in record["files"] if f["name"] == "akpinar-2017.paper.pdf"]
        bad = ["../escape.pdf", "sub/dir.pdf", ".hidden", "a" * 121]
        refused = all(raises(lambda n=n: run(net(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=(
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
                     lambda: save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.html" and "10.1509_jmr.13.0350.pdf" not in result["files"]
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [landing])

    text_pdf = study_identity.sample_pdf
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
            return run(patches, lambda: save_study("10.1509/jmr.13.0350", store, add_files=(str(local / name),), **options))
        wrong = raises(lambda: save("other.pdf", root), "is another work, not 'Valuable Virality'")
        forced = raises(lambda: save("other.pdf", root, confirmed="the owner: it is the one"), "is another work")
        doubtful = raises(lambda: save("retitled.pdf", root), "may not be 'Valuable Virality'.*--confirmed")
        untouched = not root.exists()
        own = save("own.pdf", root)["record"]
        confirmed = save("retitled.pdf", temporary / "identity-confirmed", confirmed="the owner: the 2016 working paper",
                         version="preprint")["record"]
        # What is said of a file that is kept beside the study goes to that file, and the study keeps what was said of it.
        second = save("retitled.pdf", root, confirmed="the owner: the 2016 working paper", version="preprint")["record"]
        beside = {f["name"]: (f.get("version"), f.get("confirmed")) for f in second["files"] if f["name"].endswith(".pdf")}
        return (wrong and forced and doubtful and untouched and own["document"] == "10.1509_jmr.13.0350.pdf"
                and beside == {"10.1509_jmr.13.0350.pdf": (None, None), "retitled.pdf": ("preprint", "the owner: the 2016 working paper")}
                and second["document_check"] == own["document_check"] and second["document"] == own["document"]
                and (own["document_check"]["verdict"], own["document_check"]["version"]) == ("match", "published")
                and own["document_check"]["authors"] == "2 of 2" and "confirmed" not in own["document_check"]
                and confirmed["document_check"]["confirmed"] == "the owner: the 2016 working paper"
                and confirmed["document_check"]["version"] == "preprint"
                and raises(lambda: save_study("10.1509/jmr.13.0350", root, confirmed="the owner"), "give both")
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
        result = run(patches, lambda: save_study("10.1509/jmr.13.0350", root,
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
        run(real(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=(str(local / "notes.pdf"),),
                                       want_document=False))
        later = run(real(), lambda: save_study("10.1509/jmr.13.0350", root))["record"]
        kept_root = temporary / "identity-kept"
        run(together(network({"doi:10.1509/jmr.13.0350": virality}), no_core()),
            lambda: save_study("10.1509/jmr.13.0350", kept_root, add_files=(str(local / "notes.pdf"),)))
        kept = run(real(), lambda: save_study("10.1509/jmr.13.0350", kept_root))["record"]
        # Of a page and a PDF, both kept beside the work, the page is tried first; when it is another work, the PDF is next.
        (local / "page.html").write_bytes(b"<html><head><title>Another Work Entirely</title></head><body><p>"
                                          + b"The page of another work, long enough to be a full text. " * 200 + b"</p></body></html>")
        (local / "own.pdf").write_bytes(own_pdf)
        both_root = temporary / "identity-both"
        run(real(), lambda: save_study("10.1509/jmr.13.0350", both_root, want_document=False, add_files=(
            str(local / "page.html"), str(local / "own.pdf"))))
        both = run(real(), lambda: save_study("10.1509/jmr.13.0350", both_root))["record"]
        return (both["document"] == "10.1509_jmr.13.0350.pdf" and both["document_check"]["verdict"] == "match"
                and {f["name"] for f in both["files"]} >= {"page.html", "10.1509_jmr.13.0350.pdf"}
                and later["document"] == "" and [f["name"] for f in later["files"]] == ["notes.pdf"]
                and later["document_search"]["tried"][0]["result"].startswith("notes.pdf is not taken as the study")
                and kept["document"] == "10.1509_jmr.13.0350.pdf")

    @check("found_copy_name", "a copy found online takes a name that no file in the folder has, and writes over none of them")
    def _():
        if not pdf_reader():
            return None
        root, local, address = temporary / "copy-name", temporary / "copy-name-files", "https://one.example/a.pdf"
        local.mkdir()
        names = ("10.1509_jmr.13.0350.pdf", "10.1509_jmr.13.0350.STUDY-COPY.pdf")
        others = [other_pdf, other_pdf + b"% another copy\n%%EOF"]
        for name, data in zip(names, others):
            (local / name).write_bytes(data)
        real = lambda **more: together(network({"doi:10.1509/jmr.13.0350": virality}, **more), no_core(), web_network({}),
                                       mock.patch.object(module, "check_identity", new=real_identity))
        folder = run(real(), lambda: save_study("10.1509/jmr.13.0350", root, want_document=False, add_files=tuple(
            str(local / name) for name in names)))["directory"]
        find = lambda: run(real(served={address: own_pdf}), lambda: save_study("10.1509/jmr.13.0350", root, links=(("link", address),)))
        (folder / "10.1509_jmr.13.0350.study-copy-2.pdf").write_bytes(own_pdf)   # left by a save that was stopped
        record = find()["record"]
        # A file given in the same save is not in the folder yet, and its name counts too, whatever its case.
        (local / "10.1509_JMR.13.0350.PDF").write_bytes(b"notes that are no PDF")
        beside = run(real(served={address: own_pdf}), lambda: save_study(
            "10.1509/jmr.13.0350", temporary / "copy-name-beside", links=(("link", address),),
            add_files=(str(local / "10.1509_JMR.13.0350.PDF"),)))
        return (record["document"] == "10.1509_jmr.13.0350.study-copy-2.pdf" and complete(folder)
                and beside["record"]["document"] == "10.1509_jmr.13.0350.study-copy.pdf" and complete(beside["directory"])
                and [(folder / name).read_bytes() for name in names] == others and len(list(folder.glob("*.pdf"))) == 3)

    @check("given_opinion", "the file that is given for a scholarly opinion or documentation becomes its document, checked as a "
                            "study's is; without one no copy is looked for")
    def _():
        if not pdf_reader():
            return None
        local, outcomes = temporary / "given-opinion-files", []
        local.mkdir()
        for name, data in (("own.pdf", own_pdf), ("other.pdf", other_pdf), ("notes.txt", b"notes")):
            (local / name).write_bytes(data)
        for kind in ("opinion", "documentation"):
            root = temporary / "given-{0}".format(kind)

            def save(*names, **options):
                patches = together(network({"doi:10.1509/jmr.13.0350": virality}), web_network({}),
                                   mock.patch.object(module, "find_document", side_effect=AssertionError("a copy was looked for")),
                                   mock.patch.object(module, "check_identity", new=real_identity))
                return run(patches, lambda: save_study("10.1509/jmr.13.0350", root, kind=kind, add_files=tuple(
                    str(local / name) for name in names), **options))
            bare = save()["record"]
            beside = save("notes.txt")["record"]
            wrong_one = raises(lambda: save("other.pdf"), "is another work")
            result = save("own.pdf")
            outcomes.append("document" not in bare and "document" not in beside and "document_search" not in beside and wrong_one
                            and result["record"]["document"] == "10.1509_jmr.13.0350.pdf" and result["kind"] == kind
                            and result["record"]["document_check"]["verdict"] == "match" and complete(result["directory"]))
        return outcomes == [True, True]

    @check("unfinished_download", "a browser's unfinished download and a PDF cut off before its end are refused, added "
                                  "or found")
    def _():
        root, local = temporary / "unfinished", temporary / "unfinished-files"
        local.mkdir()
        (local / "paper.pdf.crdownload").write_bytes(fixture_pdf)
        (local / "cut.pdf").write_bytes(b"%PDF-1.7 " + b"x" * 5000)
        net = lambda: together(network({"doi:10.1509/jmr.13.0350": work_doi},
                                       served={"https://one.example/a.pdf": b"%PDF-1.7 cut"}), no_core())
        found = run(net(), lambda: save_study("10.1509/jmr.13.0350", root, links=(("link", "https://one.example/a.pdf"),)))
        return (raises(lambda: run(net(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=(
                    ("paper.pdf", str(local / "paper.pdf.crdownload")),))), "has not finished")
                and raises(lambda: run(net(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=(
                    str(local / "cut.pdf"),))), "was cut off")
                and found["record"]["document"] == "" and "cut off" in found["tried"][-1]["result"])

    @check("service_stops", "after a service refuses with HTTP 403 or 429 no later request goes to it, at another "
                            "host or address of the same service or through a redirect either, and nothing is retried; "
                            "another service is not affected, and one that fails is asked once more and refuses nothing")
    def _():
        sent, told = [], []

        def fake_open(request, timeout=0):
            sent.append(request.full_url)
            code = 429 if "semanticscholar" in request.full_url else 403 if "one.ac.uk" in request.full_url else 500
            raise urllib.error.HTTPError(request.full_url, code, "Refused", {}, None)

        def asked(url: str) -> str:
            try:
                _request(url, "the site")
            except StudyError as err:
                return str(err)
            return ""
        _stopped.clear()
        _last_s2[0] = 0.0
        with mock.patch.object(_opener, "open", side_effect=fake_open), \
                mock.patch.object(module, "platform_key", return_value=""):
            _on_refusal[0] = lambda service, code: told.append((service, code))
            try:
                first = raises(lambda: s2_get("https://api.semanticscholar.org/graph/v1/paper/DOI:x",
                                              sleep=lambda seconds: None), "HTTP 429")
                again = asked("https://pdfs.semanticscholar.org/x.pdf")
                asked("https://www.one.ac.uk/a")
                other_host, other_site = asked("https://eprints.one.ac.uk/b"), asked("https://two.ac.uk/b")
                asked("https://two.ac.uk/c")
            finally:
                _on_refusal[0] = None
            handler, blocked = UnrequestedRedirects(), None
            request = urllib.request.Request("https://doi.org/10.1/x")
            blocked = raises(lambda: handler.redirect_request(request, None, 302, "Found", {}, "https://one.ac.uk/c"),
                             "refused an earlier request")
            # arXiv's help is a page like any other, but a work there is downloaded in a browser, whatever its address looks like.
            for target in ("https://info.arxiv.org/help/api/user-manual", "https://arxiv.org/help", "https://www.arxiv.org/help/x"):
                blocked = blocked and handler.redirect_request(request, None, 301, "Moved", {}, target).full_url == target
            for target in ("https://arxiv.org/pdf/2407.01407", "https://export.arxiv.org/e-print/2407.01407", "https://arxiv.org/helpful/2407.01407",
                           "https://arxiv.org/abs/2407.01407?u=info.arxiv.org/help", "https://doi.org/10.48550/arXiv.2407.01407"):
                blocked = blocked and raises(lambda: handler.redirect_request(request, None, 301, "Moved", {}, target), "which is not requested")
            _stopped["arxiv.org"] = "arXiv refused an earlier request"
            blocked = blocked and raises(lambda: handler.redirect_request(request, None, 301, "Moved", {}, "https://info.arxiv.org/help"), "refused")
        _stopped.clear()
        names = {"https://scholar.google.com/x": "google", "https://www.google.co.uk/x": "google",
                 "https://doi.org/10.48550/arXiv.1": "arxiv.org", "https://export.arxiv.org/api": "arxiv.org",
                 "https://pmc.ncbi.nlm.nih.gov/x": "nih.gov", "https://zenodo.org/x": "zenodo.org",
                 "http://127.0.0.1:8000/x": "127.0.0.1"}
        return (first and sent == ["https://api.semanticscholar.org/graph/v1/paper/DOI:x", "https://www.one.ac.uk/a",
                                   "https://two.ac.uk/b", "https://two.ac.uk/b"]
                and "refused an earlier request" in again and "refused an earlier request" in other_host
                and "HTTP 500" in other_site and blocked and told == [("semanticscholar.org", 429), ("one.ac.uk", 403)]
                and all(service_of(url) == name for url, name in names.items()))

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
            raise StudyError("no page")
        pdf_net = network({"doi:10.1509/jmr.13.0350": located}, served={located["best_oa_location"]["pdf_url"]: fixture_pdf})
        result = run(together(pdf_net, mock.patch.object(module, "fetch_page", side_effect=fake_page),
                              mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached"))),
                     lambda: save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        jats = b'<!DOCTYPE article PUBLIC "-//NLM//DTD JATS"><article><body>' + full_text("Valuable Virality") + \
            b"</body></article>"
        return (record["document"] == "10.1509_jmr.13.0350.pdf"
                and visited == [landing]
                and fulltext_reason(full_text("Valuable Virality")) == ""
                and fulltext_reason(full_text("Another Paper Entirely")) == ""
                and fulltext_reason(jats.replace(b"<html>", b"").replace(b"</html>", b"")) == "not an HTML page (JATS XML)")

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
                     lambda: save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        bare = []
        with mock.patch.object(module, "fetch_page", return_value=(b"<html><title>Valuable Virality</title></html>",
                                                                   handle, "utf-8")):
            fetch_document("OpenAlex", handle, "html", bare)
        return (record["document"] == "10.1509_jmr.13.0350.pdf"
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [pdf_address]
                and not bare and landing_pdfs(landing_page, "utf-8", handle) == [pdf_address])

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
                     lambda: save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.pdf"
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [pdf_address]
                and not any(f["name"].endswith(".html") for f in record["files"])
                and fulltext_reason(landing).startswith("a page of ")
                and held_document({"a.html": lambda: landing, "a.pdf": lambda: fixture_pdf}) == "a.pdf"
                and held_document({"a.html": lambda: full_text("Valuable Virality"),
                                   "a.pdf": lambda: fixture_pdf}) == "a.html")

    @check("arxiv_through_browser", "every arXiv API request goes through the headless browser and never through the "
                                    "Python client")
    def _():
        fresh_arxiv()
        sent = []
        with mock.patch.object(module, "browser_get", side_effect=lambda url, label="arXiv", **_: sent.append(url)
                               or b"x"), \
                mock.patch.object(module, "http_get", side_effect=AssertionError("the Python client reached arXiv")):
            answers = [arxiv_get(url, sleep=lambda seconds: None, clock=lambda: 500.0)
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
        close_browser()
        real = mock.patch.object(module, "_browser_page", new=real_browser_page)
        with mock.patch.dict(sys.modules, {"playwright": package, "playwright.sync_api": sync_api}), real, \
                mock.patch.object(atexit, "register"):
            got = browser_get("https://export.arxiv.org/api/query?id_list=2609.26532")
            page_ = _browser["page"]
            page_.handler(Route(Request(True, page_.main_frame)))
            page_.handler(Route(Request(False, page_.main_frame)))
            page_.handler(Route(Request(True, object())))
            missing = browser_get("https://export.arxiv.org/api/none")
            try:
                browser_get("https://export.arxiv.org/api/query?id_list=x")
                refused = None
            except Refused as err:
                refused = (err.code, err.retry_after)
            other = []   # a call from another thread says why it cannot be answered
            thread = threading.Thread(target=lambda: other.append(raises(
                lambda: browser_get("https://export.arxiv.org/api/none"), "must all come from one thread")))
            thread.start()
            thread.join()
            close_browser()
        closed = events[-2:] == ["browser closed", "driver stopped"] and not _browser
        with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}), \
                mock.patch.object(module, "_browser_page", new=real_browser_page):
            no_playwright = raises(lambda: browser_get("https://export.arxiv.org/api/query?id_list=2609.26532"),
                                   "Playwright for Python is not installed")
        return (got == b"<feed/>" and missing is None and refused == (429, 5.0)
                and events[:2] == ["launch msedge True", "launch chrome True"]
                and events.count("continue") == 1 and events.count("abort") == 2 and closed and no_playwright and other == [True])

    @contextlib.contextmanager
    def served_by(answer: Callable):
        """A clock that only a wait or a slow answer moves, and a network whose answers come from answer(request): bytes, or the code
        and headers of an HTTP error. Yields the list of (seconds since the start, address) of the requests sent."""
        moved, sent, begun = [0.0], [], time.time()

        def fake_open(request, timeout=60):
            sent.append((moved[0], request.full_url))
            said = answer(request, moved)
            if isinstance(said, tuple):
                headers = email.message.Message()
                for name, value in said[1].items():
                    headers[name] = value
                raise urllib.error.HTTPError(getattr(request, "at", request.full_url), said[0], "no", headers, None)
            response = mock.MagicMock()
            response.__enter__.return_value = response
            response.read.return_value, response.geturl.return_value = said, getattr(request, "at", request.full_url)
            response.headers.get_content_charset.return_value = "utf-8"
            return response
        clear()
        with mock.patch.object(_opener, "open", side_effect=fake_open), \
                mock.patch.object(time, "sleep", side_effect=lambda seconds: moved.__setitem__(0, moved[0] + seconds)), \
                mock.patch.object(time, "time", side_effect=lambda: begun + moved[0]), \
                mock.patch.object(time, "monotonic", side_effect=lambda: 1000 + moved[0]), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            try:
                yield sent
            finally:
                use_store(None)
                clear()

    def clear() -> None:
        for kept in (_stopped, _paused, _own_services, _down):
            kept.clear()
        for last in (_last_core, _last_s2, _last_crossref, _last_openalex, _last_openaire, _last_pubmed, _last_audit, _last_arxiv):
            last[0] = 0.0

    @check("site_spacing", "two downloads from one site are a random 25 to 50 seconds apart, counted from the answer, or the "
                           "owner's interval, while other sites wait for nothing; a redirect takes the turn of the site it leads "
                           "to, and doi.org, which only sends requests on, has no such pause")
    def _():
        def answer(request, moved):
            moved[0] += 10   # a slow answer
            if request.full_url.startswith("https://doi.org/"):
                target, follow = request.full_url.replace("https://doi.org/", "https://"), UnrequestedRedirects().redirect_request
                before = moved[0]
                again = follow(request, None, 302, "Found", {}, target)
                hops.append(moved[0] - before)
                before = moved[0]   # over another site and back, within one page: no second turn
                again = follow(again, None, 302, "Found", {}, "https://login{0}.test/x".format(len(sent)))
                follow(follow(again, None, 302, "Found", {}, target), None, 302, "Found", {}, target + "/full")
                backs.append(moved[0] - before)
                moved[0] += 10   # the site that the redirect leads to is slow too
                request.at = target
            return b"page"
        kept, backs = [], []
        for store in (temporary / "sites", None):
            hops = []
            if store:
                store.mkdir()
                with services(store) as entries:
                    service_entry(entries, "owner.test")["interval"] = [2, 3]
            pause = 25 if store else 50
            with served_by(answer) as sent, mock.patch.object(random, "uniform", side_effect=min if store else max):
                use_store(store)
                for address in ("https://a.test/1", "https://b.test/1", "https://www.a.test/2", "https://owner.test/1", "https://owner.test/2",
                                "https://doi.org/c.test/1", "https://doi.org/b.test/2", "https://doi.org/c.test/3", "https://doi.org/c.test/4"):
                    (http_get(address, "the site", site=True) if address.endswith("2") else fetch_page(address))
                at = {address: moment for moment, address in sent}
                gap = lambda first, second: at[second] - at[first] - 10   # since the first one's answer
                kept.append(at["https://b.test/1"] == at["https://a.test/1"] + 10
                            and round(gap("https://a.test/1", "https://www.a.test/2"), 3) == pause
                            and round(gap("https://owner.test/1", "https://owner.test/2"), 3) == (2 if store else 50)
                            and hops[0] == hops[1] == 0 and round(hops[3] + 10, 3) == pause   # doi.org's slow answer in between
                            and gap("https://doi.org/c.test/1", "https://doi.org/b.test/2") == 10 and backs[-4:] == [0] * 4)
                before = sent[-1][0]
                request = urllib.request.Request("https://doi.org/10.5555/x")   # a DOI's record: its agency's own interval
                turn_ended(store, "crossref.org", CROSSREF_INTERVAL)
                begun = time.monotonic()
                UnrequestedRedirects().redirect_request(request, None, 302, "Found", {}, "https://api.crossref.org/x")
                kept.append(0.2 < time.monotonic() - begun <= CROSSREF_INTERVAL + 0.1)
        return SITE_PAUSE == (25.0, 50.0) and kept == [True] * 4

    @check("rate_limit", "a limit that names its wait holds back that service alone, on the whole store, and the request is sent again "
                         "after it; one that names none, or that comes again right after the wait, and every other refusal, "
                         "stops the service until the owner allows it, while an HTTP 503 without a wait is a site that fails")
    def _():
        plan = {}

        def answer(request, moved):
            moved[0] += plan.get("takes", 0)
            said = plan.get(request.full_url)
            return said.pop(0) if said else b"page"

        def ask(address):
            try:
                return http_get(address, "the site", site=True)
            except StudyError as err:
                return str(err), err.temporary
        seen = {}
        for name in ("limits", None):
            store = temporary / name if name else None
            if store:
                store.mkdir()
            with served_by(answer) as sent:
                use_store(store)
                plan.update({"https://a.test/1": [(429, {"Retry-After": "120"})], "https://c.test/1": [(503, {"Retry-After": "60"})] * 2,
                             "https://d.test/1": [(429, {})], "https://e.test/1": [(403, {"Retry-After": "60"})],
                             "https://f.test/1": [(503, {})] * 2, "https://g.test/1": [(429, {"Retry-After": "7200"})]})
                got = ask("https://a.test/1")
                waited = [moment for moment, address in sent if address == "https://a.test/1"]
                over = store is None or read_services(store)["a.test"]["limited"] is None
                seen[name] = [got == b"page" and 119 < waited[1] - waited[0] < 121 and "a.test" not in _paused and over]
                # The second limit right after the wait, one without a wait and other refusals stop the service, and it is asked no more.
                for site, times in (("c", 2), ("d", 1), ("e", 1)):
                    ask("https://{0}.test/1".format(site))
                    count = len(sent)
                    again = ask("https://{0}.test/2".format(site))
                    seen[name].append(site + ".test" in _stopped and len(sent) == count and "refused" in again[0]
                                      and sum(site + ".test" in address for _, address in sent) == times)
                failed, other = ask("https://f.test/1"), ask("https://f.test/2")
                seen[name].append("failed twice" in failed[0] and failed[1] and other == b"page" and "f.test" not in _stopped)
                began, count = sent[-1][0], len(sent)
                far = [ask("https://g.test/1"), ask("https://g.test/2")]   # longer than a command waits: said at once
                seen[name].append(all(said[1] and "run this again after that" in said[0] for said in far) and len(sent) == count + 1
                                  and "g.test" not in _stopped and ask("https://h.test/1") == b"page" and sent[-1][0] - began < 1)
                if store is None:
                    continue
                # Another command on the store waits out what this one was told, and an answer to a request sent before says nothing new.
                plan["https://i.test/1"] = [(429, {"X-RateLimit-Retry-After": time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(time.time() + 90))})]
                begun = time.monotonic()
                paused = raises(lambda: _request("https://i.test/1", "the API"), "limiting") and "i.test" not in _stopped
                late = rate_limited("https://i.test/1", 429, 30.0, begun) and not refusal_of(store, "i.test")
                limit_over("https://i.test/1", begun)
                late = late and read_services(store)["i.test"]["limited"]["until"] > time.time() + 85 and "i.test" in _paused
                _paused.clear()   # as in a new process
                before = time.monotonic()
                shared = ask("https://i.test/2") == b"page" and 85 <= time.monotonic() - before <= 91
                shared = shared and read_services(store)["i.test"]["limited"] is None
                with services(store) as entries:   # a clock that was set back never makes the wait longer than the one named
                    service_entry(entries, "j.test")["limited"] = {"when": "", "code": 429, "until": time.time() + 9e6, "seconds": 30.0}
                before = time.monotonic()
                back = ask("https://j.test/1") == b"page" and time.monotonic() - before <= 31
                # A platform's own request and arXiv's wait in the same way.
                moment, tries = time.monotonic(), [Refused("limited", 503, 40.0), None]
                plan["https://api.openalex.org/works/W1"] = [(429, {"Retry-After": "15"})]
                with mock.patch.object(module, "platform_key", return_value=""):
                    api = openalex_get("W1") == b"page" and 14.5 < time.monotonic() - moment < 16

                def browser(url, label):
                    said = tries.pop(0)
                    if said:
                        raise said
                    return b"atom"
                moment = time.monotonic()
                with mock.patch.object(module, "browser_get", side_effect=browser):
                    api = api and arxiv_get("https://export.arxiv.org/api/query?id_list=x") == b"atom" and 39.5 < time.monotonic() - moment < 41
                    over = "arxiv.org" not in _paused and not _stopped.get("arxiv.org")
                    tries += [Refused("limited", 429, 40.0), Refused("limited", 429, 40.0)]
                    over = over and raises(lambda: arxiv_get("https://export.arxiv.org/api/query?id_list=y"), "limited") and not tries
                seen[name] += [paused, late, shared, back, api, over and "arxiv.org" in _stopped]
        return all(seen["limits"]) and all(seen[None]) and [len(seen[name]) for name in ("limits", None)] == [12, 6]

    @check("limit_put_off", "a search for a copy leaves a source that limits its requests for the end: another source's copy is taken at "
                            "once, and the wait is waited out only when no other source has one")
    def _():
        limits, free = {}, []

        def answer(request, moved):
            host = urllib.parse.urlsplit(request.full_url).hostname
            if limits.get(host):
                return 429, {"Retry-After": str(limits.pop(host))}
            if host == "api.openaire.eu":
                return json.dumps({"results": [{"pids": [{"scheme": "doi", "value": "10.5555/x"}], "instances": [{"urls": free}]}]}).encode("utf-8")
            return b"{}" if host.startswith("api.") else fixture_pdf
        look = lambda one: find_document({"doi": "10.5555/x"}, {}, {"locations": [{"is_oa": True, "pdf_url": one}]} if one else {})
        outcomes = []
        with mock.patch.object(module, "platform_key", return_value=""):
            one = "https://one.test/a.pdf"
            for waits, others in (({"one.test": 600}, ["https://two.test/a.pdf"]), ({"one.test": 600}, []),
                                  ({"api.openaire.eu": 900, "one.test": 600}, ["https://two.test/a.pdf"]), ({"one.test": 7200}, []),
                                  ({"api.openaire.eu": 900}, ["https://two.test/a.pdf"])):
                store = temporary / "put-off-{0}".format(len(outcomes))
                store.mkdir()
                limits.update(waits)
                free[:] = others
                for cache in (_core_cache, _s2_cache, _openaire_cache):
                    cache.clear()
                with served_by(answer) as sent:
                    use_store(store)
                    found, tried = look(one if len(outcomes) < 4 else "")
                    outcomes.append((found and found[2], int(sent[-1][0]), [entry["result"] for entry in tried if "limits" in entry["result"]]))
        return (outcomes[0][0] == "https://two.test/a.pdf" and outcomes[0][1] < 130 and outcomes[0][2] == []
                and outcomes[1][0] == "https://one.test/a.pdf" and 600 <= outcomes[1][1] < 660 and outcomes[1][2] == []
                and outcomes[2][0] == "https://one.test/a.pdf" and 600 <= outcomes[2][1] < 660
                and outcomes[4][0] == "https://two.test/a.pdf" and 900 <= outcomes[4][1] < 960 and outcomes[4][2] == []
                and outcomes[3][0] is None and outcomes[3][1] < 130 and len(outcomes[3][2]) == 1
                and isinstance(outcomes[3][2][0], Unanswered) and not hasattr(_waiting, "longest"))

    @check("limit_of_redirect", "a page whose redirect leads to a site that limits its requests is asked for again after that site's wait, "
                                "and a second limit right after the wait stops that site; the one that sent the request on has "
                                "answered, so its own limit is over")
    def _():
        limits, asked = [], []

        def answer(request, moved):
            if request.full_url in first:
                return first.pop(request.full_url)
            UnrequestedRedirects().redirect_request(request, None, 302, "Found", {}, "https://k.test/1")
            request.at = "https://k.test/1"
            asked.append(moved[0])
            return (429, {"Retry-After": "300"}) if limits and limits.pop() else b"page"
        results = []
        for store in (temporary / "redirect-limit", None):
            for address, count in (("https://doi.org/10.5555/k", 1), ("https://doi.org/10.5555/k", 2), ("https://j.test/1", 1)):
                first = {"https://j.test/1": (503, {"Retry-After": "40"})}
                limits[:], asked[:] = [True] * count, []
                with served_by(answer) as sent, mock.patch.object(random, "uniform", side_effect=min):
                    if store:
                        store.mkdir(exist_ok=True)
                        (store / SERVICES_FILE).unlink(missing_ok=True)
                        use_store(store)
                    try:
                        got = fetch_page(address)[0]
                    except Refused as err:
                        got = err.at
                    with services(current_store()) as entries:
                        results.append((got, len(sent), [round(moment) for moment in asked], sorted(_stopped), sorted(_paused),
                                        [name for name, entry in sorted(entries.items()) if entry["limited"] or entry["held"]]))
        return results == [(b"page", 2, [0, 300], [], [], []), ("https://k.test/1", 2, [0, 300], ["k.test"], [], []),
                           (b"page", 3, [40, 340], [], [], [])] * 2

    @check("site_held", "a page has its site to itself until its answer, however slow: the next one's pause counts from then, in this "
                        "process alone too; a request of the site's API does not wait for it, and one that is never told as answered "
                        "holds the site five minutes at most, also when the clock is set back")
    def _():
        results = []
        for store in (temporary / "held-site", None):
            if store:
                store.mkdir()
            with served_by(lambda *_: b"") as sent:
                use_store(store)
                begun, real = time.time(), time.sleep
                since = lambda: round(time.time() - begun)
                take_turn(store, "s.test", 10, 10, hold="one")
                take_turn(store, "api.s.test", 2)   # an API's requests may overlap: after the last turn's 10 seconds
                api, waits = since(), []

                def meanwhile(seconds: float) -> None:
                    waits.append(seconds)
                    real(seconds)
                    if since() >= 42 and len(told) == 0:
                        told.append(since())
                        turn_ended(store, "s.test", 10, hold="another")   # not this page's
                    elif since() >= 80 and len(told) == 1:
                        told.append(since())
                        turn_ended(store, "s.test", 10, hold="one")
                told = []
                with mock.patch.object(time, "sleep", side_effect=meanwhile):
                    take_turn(store, "www.s.test", 10, 10, hold="two")
                second = since()
                take_turn(store, "s.test", 0, hold="two")   # the holder itself
                own = since() - second
                take_turn(store, "s.test", 0, hold="three")
                forgotten = since() - second
                with services(store) as entries:
                    entries["s.test"]["held"]["until"] += 9e6
                before = since()
                take_turn(store, "s.test", 0, hold="four")
                results.append((api, second - told[1] == 10 and told[1] >= 80, own, forgotten, since() - before))
        return results == [(10, True, 10, SITE_HOLD + 10, SITE_HOLD)] * 2

    @check("page_holds_its_site", "a page's request has each site to itself while that one answers, over a redirect too, and leaves none held; "
                                  "a caller that took the first turn counts that site itself")
    def _():
        holds, results = [], []

        def held() -> dict:
            with services(current_store()) as entries:
                return {name: entry["held"]["id"] for name, entry in entries.items() if entry["held"]}

        def answer(request, moved):
            holds.append(held())
            UnrequestedRedirects().redirect_request(request, None, 302, "Found", {}, "https://b.test/1")
            holds.append(held())
            request.at = "https://b.test/1"
            return b"page"
        with served_by(answer) as sent:
            fetch_page("https://a.test/1")
            alone = [list(entry) for entry in holds] == [["a.test"], ["b.test"]] and not held()
            holds.clear()
            take_turn(None, "c.test", 1, hold="mine")
            with mock.patch.object(module, "turn_ended", side_effect=turn_ended) as ended:
                fetch_page("https://c.test/1", hold="mine")
                results = [call.args[1] for call in ended.call_args_list]
            called = holds == [{"c.test": "mine"}, {"b.test": "mine"}] and not held()
            holds.clear()
            with mock.patch.object(UnrequestedRedirects, "redirect_request"), \
                    mock.patch.object(module, "turn_ended", side_effect=turn_ended) as ended:   # an answer without a redirect
                take_turn(None, "d.test", 1, hold="mine")
                fetch_page("https://d.test/1", hold="mine")
                kept = held() == {"d.test": "mine"} and not ended.call_args_list
        return alone and called and kept and results == ["c.test", "b.test"]

    @check("hold_moved_in", "a page that is on its way when the store appears keeps its site there")
    def _():
        store = temporary / "hold-moved-in"
        with served_by(lambda *_: b"") as sent:
            use_named_store(store, False)
            take_turn(None, "t.test", 10, 10, hold="one")
            store.mkdir()
            current_store()
            return read_services(store)["t.test"]["held"]["id"] == "one"

    @check("turns_moved_in", "the turns, the page under way and the limit that a process kept before its store was there go into it, and so "
                             "does one taken while a request waited")
    def _():
        store = temporary / "moved-in"
        with served_by(lambda *_: b"") as sent:
            use_named_store(store, False)
            begun, real = time.time(), time.sleep
            take_turn(None, "t.test", 10, 10, hold="one")
            rate_limited("https://u.test/", 429, 600.0, time.monotonic())
            alone = not store.exists()

            def meanwhile(seconds: float) -> None:
                real(seconds)
                if not store.exists():
                    store.mkdir()
                    keep_refusal(store, "v.test", "captcha", "another queue's")
                    with services(store) as entries:   # another command took a later turn there
                        service_entry(entries, "t.test").update(next_at=begun + 400, longest=400.0)
            with mock.patch.object(time, "sleep", side_effect=meanwhile):
                take_turn(None, "t.test", 10, 10, hold="two")
            waited, entries = round(time.time() - begun), read_services(store)
        return (alone and waited == 400 and entries["t.test"]["held"]["id"] == "two" and entries["t.test"]["last"]
                and entries["u.test"]["limited"]["code"] == 429 and entries["v.test"]["refused"] and not _own_services)

    @check("no_answer_is_no_result", "a site that does not answer in time, breaks off or fails itself leaves the search incomplete, as "
                                     "its refusal does; a page that is gone does not")
    def _():
        errors = [TimeoutError("timed out"), urllib.error.URLError(TimeoutError("timed out")), http.client.IncompleteRead(b"half"),
                  ConnectionResetError("reset")]
        errors = [error for error in errors for _ in range(2)] + [urllib.error.URLError(PermissionError(13, "blocked"))]   # two tries each
        codes, kinds = [500, 500, 502, 502, 408, 408, 404, 410, 401], []

        def fails(request, timeout=0):
            if errors:
                raise errors.pop(0)
            raise urllib.error.HTTPError(request.full_url, codes.pop(0), "no", {}, None)
        clear()
        with mock.patch.object(_opener, "open", side_effect=fails), mock.patch.object(module, "site_turn"), \
                mock.patch.object(module, "site_ended"):
            while errors or codes:
                kinds.append(isinstance(fetch_document("OpenAlex", "https://w.test/a.pdf", "pdf")[1], Unanswered))
        clear()
        return kinds == [True] * 8 + [False] * 3

    @check("put_off_page_pdf", "a page that was left for the end because its site limited its requests, and that then names its PDF, leads "
                               "to that PDF")
    def _():
        limits = [True]
        landing_page = page("<title>Valuable Virality</title><meta name='citation_pdf_url' content='https://y.test/a.pdf'>")

        def answer(request, moved):
            if request.full_url.endswith(".pdf"):
                return fixture_pdf
            return (429, {"Retry-After": "600"}) if limits and limits.pop() else landing_page
        with served_by(answer) as sent:
            found, tried = find_document({}, {}, {"locations": [{"is_oa": True, "landing_page_url": "https://x.test/a"}]})
            limits.append(True)
            linked, _ = find_document({}, {}, {}, (("Bing link", "https://z.test/a"),))
        return ([one and one[2] for one in (found, linked)] == ["https://y.test/a.pdf"] * 2 and len(tried) == 1
                and [address for _, address in sent] == ["https://x.test/a"] * 2 + ["https://y.test/a.pdf"]
                + ["https://z.test/a"] * 2 + ["https://y.test/a.pdf"])

    @check("redirects_guarded", "every request, also of a program that only imports this module, goes through the redirect rules")
    def _():
        return any(isinstance(handler, UnrequestedRedirects) for handler in _opener.handlers)

    @check("summaries_read_whole", "the list of works without a summary is read while no save writes")
    def _():
        store, held = temporary / "summary-scan", []
        store.mkdir()
        (store / STORE_LOCK).write_bytes(b"")
        with mock.patch.object(module, "work_folders", side_effect=lambda _: held.append(_holding.store) or []):
            return summaries_without_body(store) == [] and held == [store] * len(TREES)

    @check("web_check_kept", "a web page's record holds what a caller compared the page with, until another page takes its place")
    def _():
        root, saved = temporary / "web-check", temporary / "web-check.html"
        words = page("<title>Icons that work</title><meta property='og:type' content='article'>")
        address, checks_ = "https://design.example.test/icons", []

        def save(data: bytes, check: Optional[dict]) -> None:
            saved.write_bytes(data)
            record = run(web_network({}), lambda: save_study(address, root, page=str(saved), kind="documentation",
                                                             field="computer_science/software", page_from={"check": check}))["record"]
            checks_.append(record.get("document_check"))
        save(words, {"verdict": "unsure", "why": ["x"], "confirmed": "the owner: yes"})
        save(words, None)
        save(words + b"<p>new</p>", None)
        return (checks_[0] == checks_[1] and checks_[2] is None
                and {"verdict": "unsure", "confirmed": "the owner: yes"}.items() <= checks_[0].items() and checks_[0]["checked"])

    @check("saves_at_once", "saves in one store run at the same time and still give each work one folder and each folder one work, "
                            "and a store that is a link is refused with nothing written through it")
    def _():
        root, meet = temporary / "at-once", threading.Barrier(4, timeout=20)
        root.mkdir()
        same = dict(work_doi, id="https://openalex.org/W99", doi="https://doi.org/10.5555/other")   # another work of the same title
        works, calls = {"doi:10.1509/jmr.13.0350": work_doi, "doi:10.5555/other": same}, []
        net, ended = network(works, calls), []

        def together_now(url, label, *args, **more):
            if label == "OpenAlex" and "filter=" not in url:
                meet.wait()   # every save has asked before one of them goes on
            return net.kwargs["side_effect"](url, label, *args, **more)

        def save(doi: str) -> None:
            try:
                ended.append((doi, save_study(doi, root, want_document=False)["existing"]))
            except StudyError as err:
                ended.append((doi, str(err)))

        def all_of_them() -> None:
            savers = [threading.Thread(target=save, args=(doi,)) for doi in ["10.1509/jmr.13.0350"] * 3 + ["10.5555/other"]]
            for saver in savers:
                saver.start()
            for saver in savers:
                saver.join(30)
        run(mock.patch.object(module, "http_get", side_effect=together_now), all_of_them)
        folders = [folder for tree in TREES.values() for folder in work_folders(root / tree)]
        first = sorted(str(said) for doi, said in ended if doi != "10.5555/other")
        other = [said for doi, said in ended if doi == "10.5555/other"]
        one = (first == ["False", "True", "True"] and "already named valuable-virality" in str(other[0])
               or sorted(map(str, first)) != ["False", "True", "True"] and other == [False] and all("already named" in said for said in first))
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
        refused = raises(lambda: save_study("10.1509/jmr.13.0350", linked), "symlink or junction")
        os.rmdir(linked) if os.name == "nt" else os.unlink(linked)
        return (len(ended) == 4 and one and [len(record_files(folder)) for folder in folders] == [1] and refused
                and not list(target.iterdir()))

    @check("links_at_once", "the works of a links file wait only for the services they need: one platform's slow answer holds up "
                            "no work that needs another, serves several works at once, and arXiv is asked from one thread")
    def _():
        root, links = temporary / "links-at-once", temporary / "links-at-once.json"
        copy, threads, asked, held_up, left = "https://repository.example/fast.pdf", set(), [], [], []
        works = {"doi:10.5555/work.{0}".format(n): dict(work_doi, id="https://openalex.org/W{0}000".format(n), display_name="Study number " + word,
                                                       doi="https://doi.org/10.5555/work.{0}".format(n))
                 for n, word in enumerate(("zero", "one", "two", "three"))}
        works["doi:10.5555/work.3"]["best_oa_location"] = {"is_oa": True, "pdf_url": copy}
        works["doi:10.48550/arxiv.2609.26532"] = work_arxiv
        names = ["10.5555/work.{0}".format(n) for n in range(4)] + ["2609.26532"]
        links.write_text(json.dumps({name: [] for name in names}), encoding="utf-8")

        def slow_openaire(url, **_):   # answers only once the work that has no need of it is stored
            asked.append(urllib.parse.unquote(url).count("10.5555/"))
            limit = time_ends()
            while not find_existing(root, {"doi": "10.5555/work.3"}):
                if limit():
                    held_up.append(url)
                    break
            while "10.5555/work.3" in _batch and not limit():   # a work that has ended is asked for no more
                pass
            left.append("10.5555/work.3" in _batch)
            return json.dumps({"results": []}).encode("utf-8")

        def time_ends() -> Callable:
            import time as clock
            until = clock.monotonic() + 20
            return lambda: clock.sleep(0.02) or clock.monotonic() > until

        def arxiv(url, *_, **__):
            threads.add(threading.get_ident())
            return None if "max_results" in url else atom   # the batch has no answer, so the work asks for itself
        results = run(together(network(works, served={copy: fixture_pdf}), mock.patch.object(module, "s2_get", return_value=None),
                               mock.patch.object(module, "core_get", return_value=None), mock.patch.object(module, "arxiv_get", side_effect=arxiv),
                               mock.patch.object(module, "openaire_get", side_effect=slow_openaire)), lambda: save_linked(links, root))
        documents = [bool(result and result["record"].get("document")) for _, result, _ in results]
        return ([name for name, _, _ in results] == names and [why for _, _, why in results] == [""] * 5 and not held_up
                and documents == [False, False, False, True, False] and len(asked) == 1 and asked[0] >= 3 and left == [False]
                and threads == {threading.get_ident()} and not _batch and _browser_jobs == [None])

    @check("stopped_save", "a stop while a new work is written leaves no folder, and one while a stored work is written "
                           "leaves it incomplete until it is saved again, without keeping the same file twice")
    def _():
        root, local = temporary / "stopped", temporary / "stopped-files"
        local.mkdir()
        (local / "paper.pdf").write_bytes(b"%PDF-1.4 the study\n%%EOF")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        save = lambda **more: run(net(), lambda: save_study("10.1509/jmr.13.0350", root, **more))
        given = {"add_files": (str(local / "paper.pdf"),)}

        def stop(*args):
            raise KeyboardInterrupt
        stops, whole = [], []
        folder = root / "studies" / "business" / "marketing" / "valuable-virality"
        for name, options in (("_rename", given), (None, dict(want_document=False)), ("_write", given)):
            real_write, count = _write, []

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
            stops.append(len(index_store(root)))
            whole.append(folder.is_dir() and complete(folder))
        half = any(whole) or not (folder / "10.1509_jmr.13.0350.pdf").is_file()
        save(**given)
        left = folder.parent / (STAGE + "0")   # a killed process leaves its half-written folder, which is no work
        shutil.copytree(folder, left)
        digest = sha256_bytes(b"%PDF-1.4 the study\n%%EOF")
        return (stops[0] == "_rename" and stops[1] == 0 and stops[2] > 0 and stops[3] == "_write" and not half
                and complete(folder, digest) and not complete(folder, sha256_bytes(b"other"))
                and sorted(p.name for p in folder.glob("*.pdf")) == ["10.1509_jmr.13.0350.pdf"]
                and find_existing(root, {"doi": "10.1509/jmr.13.0350"}) == folder)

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
            return run(patches, lambda: save_study("10.1509/jmr.13.0350", temporary / store,
                                                   add_files=(str(local / name),), **options))["record"]
        save("again-version", "own.pdf")
        versioned = save("again-version", "own.pdf", version="accepted manuscript")
        save("again-confirmed", "retitled.pdf", want_document=False)
        doubted = raises(lambda: save("again-confirmed", "retitled.pdf"), "may not be 'Valuable Virality'")
        confirmed = save("again-confirmed", "retitled.pdf", confirmed="the owner: the working paper")
        kept = save("again-confirmed", "retitled.pdf", version="accepted manuscript")
        reworded = save("again-confirmed", "retitled.pdf", confirmed="the owner: the 2016 paper")["document_check"]
        corrected = save("again-confirmed", "retitled.pdf", confirmed="the owner: the 2016 paper", version="published")
        save("again-other", "other.pdf", want_document=False)
        return (versioned["document_check"]["version"] == "accepted manuscript" and doubted
                and confirmed["document_check"]["confirmed"] == "the owner: the working paper"
                and kept["document_check"]["version"] == "accepted manuscript" and kept["document_check"]["confirmed"]
                and (reworded["version"], reworded["confirmed"]) == ("accepted manuscript", "the owner: the 2016 paper")
                and corrected["document_check"]["version"] == "published" and len(kept["files"]) == 1 and "version" not in kept["files"][0]
                and raises(lambda: save("again-other", "other.pdf", confirmed="the owner"), "is another work"))

    @check("approved_bytes", "a file or page that changed after it was checked is not saved, and a page keeps the address "
                             "that answered, so it cannot replace a page from another one unasked")
    def _():
        root, local = temporary / "approved", temporary / "approved.pdf"
        local.write_bytes(b"%PDF-1.4 approved\n%%EOF")
        digest = sha256_bytes(local.read_bytes())
        local.write_bytes(b"%PDF-1.4 changed\n%%EOF")
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        changed = raises(lambda: run(net(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=(
            ("downloaded.pdf", str(local), digest),))), "changed after it was checked")
        pages = site_pages("https://design.example.test/all", "/color", "/icons")   # both pages declare one address
        save_page(root, pages, "/color")
        saved = temporary / "approved.html"
        saved.write_bytes(pages["https://design.example.test/icons"])
        came = {"served": "https://design.example.test/icons", "charset": "utf-8", "sha256": sha256_bytes(saved.read_bytes())}
        give = lambda **more: run(web_network({}), lambda: save_study(
            "https://design.example.test/color", root, page=str(saved), kind="documentation", field="computer_science/software",
            page_from=came, **more))
        other_page = raises(lambda: give(), "this one comes from https://design.example.test/icons")
        came["sha256"] = "0" * 64
        return changed and other_page and raises(lambda: give(), "changed after it was checked")

    @check("shared_services", "requests from two commands on a store start an API's interval apart, a refusal one queue "
                              "recorded stops the other's requests, and a damaged record stops all")
    def _():
        import io
        store, waits, real, during = temporary / "services", [], time.time, []
        store.mkdir()

        def wait(seconds: float) -> None:
            waits.append(seconds)
            if during:   # what another command does during this wait, ending as the wait does
                during.pop()()
        clock = lambda: real() + sum(waits)
        with mock.patch.object(time, "sleep", side_effect=wait), mock.patch.object(time, "time", side_effect=clock):
            for _ in range(2):
                use_store(store)
                _last_openaire[0] = 0.0   # as in a new process
                _reserve(_last_openaire, OPENAIRE_INTERVAL, None, None)
            paced, waits[:] = list(waits), []
            # Two commands wait for one time: the other goes first, so this one waits a whole interval more.
            during.append(lambda: take_turn(store, "api.openaire.eu", OPENAIRE_INTERVAL))
            take_turn(store, "api.openaire.eu", OPENAIRE_INTERVAL)
            together, waits[:] = list(waits), []
            with services(store) as entries:
                service_entry(entries, "arxiv.org")["next_at"] = time.time() + 9e6
            take_turn(store, "export.arxiv.org", ARXIV_INTERVAL)
            set_back, waits[:] = sum(waits), []
            # The browser and the API ask one service, under whichever host: the browser's longer wait holds for the API too.
            take_turn(store, "crossref.org", 40, 60)
            waits[:] = []
            turn_ended(store, "crossref.org", 40, 60)
            left = read_services(store)["crossref.org"]["next_at"] - time.time()
            _last_crossref[0] = 0.0
            with mock.patch.object(sys, "stderr", io.StringIO()) as said:
                use_store(store)
                _reserve(_last_crossref, CROSSREF_INTERVAL, None, None)
            shared, waits[:] = (39 < left <= 60 and abs(sum(waits) - left) < 1 and "before the next request to api.crossref.org" in said.getvalue()
                                and "api.crossref.org" not in read_services(store)), []
            with services(store) as entries:
                service_entry(entries, "crossref.org")["next_at"] = time.time() + 9e6
            take_turn(store, "crossref.org", 40, 60)
            shared, waits[:] = shared and sum(waits) <= 61, []
            turn_ended(store, "later.test", 40, 60)   # a page whose turn this command did not take, such as after a redirect
            take_turn(store, "later.test", 1)
            shared, waits[:] = shared and 39 < sum(waits) <= 60, []
            take_turn(store, "unanswered.test", 40, 60)   # a turn whose answer has not come yet holds a shorter interval back too
            take_turn(store, "unanswered.test", 1)
            shared, waits[:] = shared and 39 < sum(waits) <= 60, []
            # A refusal that another command meets during the wait stops the request that waited.
            def refused() -> None:
                with services(store) as entries:
                    service_entry(entries, "arxiv.org")["refused"] = {"when": "2026-12-23T07:00:00", "sign": "http-429"}
            during.append(refused)
            _stopped.clear()
            _last_arxiv[0] = 0.0
            with mock.patch.object(module, "browser_get", side_effect=AssertionError("arXiv was asked")):
                held_back = raises(lambda: arxiv_get("https://export.arxiv.org/api/query?id_list=x"),
                                   "until the owner allows it\\.$") and len(waits) == 1
            # One recorded before the request asks for its turn stops it without a wait, and takes no turn.
            with services(store) as entries:
                turn = service_entry(entries, "openaire.eu")["next_at"] = time.time() + 60
                service_entry(entries, "openaire.eu")["refused"] = {
                    "when": "2026-12-23T07:00:00", "sign": "http-429"}
            _stopped.clear()
            waits[:] = []
            unwaited = raises(lambda: _reserve(_last_openaire, OPENAIRE_INTERVAL, None, None), "until the owner allows it\\.$")
            _stopped.clear()
            unwaited = (raises(lambda: take_turn(store, "api.openaire.eu", OPENAIRE_INTERVAL), "until the owner allows it\\.$")
                        and unwaited and not waits and read_services(store)["openaire.eu"]["next_at"] == turn)
            with services(store) as entries:
                entries["openaire.eu"]["refused"] = None
            use_store(None)
            _stopped.clear()
        with services(store) as entries:
            service_entry(entries, "example.test")["refused"] = {"when": "2026-12-23T07:00:00", "sign": "captcha", "note": ""}
        before = (store / SERVICES_FILE).read_bytes()
        use_store(store, make=False)
        _stopped.clear()
        _reserve(_last_openaire, OPENAIRE_INTERVAL, None, lambda: 100.0)
        stopped = raises(lambda: check_service("https://www.example.test/a"), "until the owner allows it\\.$")
        check_service("https://other.test/a")
        unwritten = (store / SERVICES_FILE).read_bytes() == before
        (store / SERVICES_FILE).write_text("[", encoding="utf-8")
        _stopped.clear()
        damaged = raises(lambda: check_service("https://www.example.test/a"), "is not the record of services")
        use_store(None)
        _stopped.clear()
        return (len(paced) == 1 and OPENAIRE_INTERVAL - 5 < paced[0] <= OPENAIRE_INTERVAL and set_back <= ARXIV_INTERVAL + 1
                and len(together) == 2 and together[1] > OPENAIRE_INTERVAL - 5 and held_back and unwaited and stopped
                and unwritten and damaged and shared)

    @check("store_made_meanwhile", "a run whose store is not there yet keeps to it as soon as it is: a refusal met before goes into it, and "
                                   "one that another command records there stops this run's next request")
    def _():
        store, asked, waits, begun = temporary / "made-meanwhile", [], [], time.time()

        def fake_open(request, timeout=60):
            asked.append(request.full_url)
            raise urllib.error.HTTPError(request.full_url, 403, "Refused", {}, None)
        _stopped.clear()
        _unkept.clear()
        with mock.patch.object(_opener, "open", side_effect=fake_open), mock.patch.object(time, "sleep", side_effect=waits.append), \
                mock.patch.object(time, "time", side_effect=lambda: begun + sum(waits)):
            _own_services.clear()
            use_named_store(store, False)
            _reserve(_last_openaire, OPENAIRE_INTERVAL, None, None)
            first = raises(lambda: _request("https://one.example.test/a", "the site"), "HTTP 403") and not store.exists()
            store.mkdir()   # this run's first save, or another project
            keep_refusal(store, "two.test", "captcha", "another queue's")
            second = raises(lambda: _request("https://two.test/b", "the site"), "until the owner allows it")
            _reserve(_last_openaire, OPENAIRE_INTERVAL, None, None)   # one interval after the turn taken before the store was there
            entries = read_services(store)
            plan = temporary / "plan-meanwhile"
            use_named_store(plan, True)
            _stopped.clear()
            planned = raises(lambda: _request("https://one.example.test/a", "the site"), "HTTP 403") and not plan.exists()
            plan.mkdir()   # a plan makes no store, but keeps to one that another command makes meanwhile
            end_store()
        planned = planned and "HTTP 403" not in read_services(plan)["example.test"]["refused"]["note"] and _store == [None, True, None]
        _stopped.clear()
        return (first and second and asked == ["https://one.example.test/a"] * 2 and len(entries["example.test"]["refusals"]) == 1 and not _unkept
                and [round(seconds, 3) for seconds in waits] == [OPENAIRE_INTERVAL] and "openaire.eu" in entries and planned)

    @check("own_interval", "a command waits out its own interval after a service was last asked or answered, also when the one that "
                           "asked it takes a shorter one, and so does a plan; an answer told again after a stop moves nothing")
    def _():
        store, waits, moved, real = temporary / "own-interval", [], [0.0], time.time
        store.mkdir()

        def wait(seconds: float) -> None:
            waits.append(seconds)
            moved[0] += seconds

        def api() -> float:   # what a new process waits before it asks the API
            waits[:], _last_openaire[0] = [], 0.0
            _reserve(_last_openaire, OPENAIRE_INTERVAL, None, None)
            return sum(waits)
        with mock.patch.object(time, "sleep", side_effect=wait), mock.patch.object(time, "time", side_effect=lambda: real() + moved[0]), \
                mock.patch.object(sys, "stderr"):
            use_store(store)
            take_turn(store, "openaire.eu", 2, 3)   # the browser, at the owner's interval
            after_turn = api()
            take_turn(store, "openaire.eu", 2, 3)
            moved[0] += 30   # a slow page
            turn_ended(store, "openaire.eu", 2, 3)
            use_store(store, make=False)
            after_answer = api()
            with services(store) as entries:   # written by an earlier version
                entries["openaire.eu"].pop("asked")
                entries["openaire.eu"]["next_at"] = 0.0
            earlier = api()
            ended = time.time()
            turn_ended(store, "openaire.eu", 2, 3, ended, ended + 200)
            once = read_services(store)
            moved[0] += 60
            turn_ended(store, "openaire.eu", 2, 3, ended, ended + 200)
            again = read_services(store) == once
            with services(store) as entries:   # the owner made it longer since the last page
                service_entry(entries, "page.test").update(interval=[100, 120], asked=time.time(), next_at=time.time())
            waits[:] = []
            site_turn("https://page.test/x")
            longer = 99 < sum(waits) <= 100
        use_store(None)
        _last_openaire[0] = 0.0
        return longer and (all(OPENAIRE_INTERVAL - 1 < seconds <= OPENAIRE_INTERVAL for seconds in (after_turn, after_answer)) and not earlier and again)

    @check("imported_calls", "a program that imports this module and never names the store sends nothing to a service that the store "
                             "holds as refused, and what it named before stays named after")
    def _():
        store, new, asked = temporary / "imported", temporary / "imported-new", []
        store.mkdir()
        for service in ("openalex.org", "core.ac.uk", "openaire.eu", "semanticscholar.org", "arxiv.org"):
            keep_refusal(store, service, "http-429", "another project's")
        links = temporary / "imported-links.json"
        links.write_text(json.dumps({"10.5555/new": ["https://one.example.test/a.pdf"]}), encoding="utf-8")

        def fake_open(request, timeout=60):
            asked.append(request.full_url)
            raise urllib.error.HTTPError(request.full_url, 403, "Refused", {}, None)
        told, stopped = [], []
        with mock.patch.object(_opener, "open", side_effect=fake_open), mock.patch.object(module, "browser_get", side_effect=fake_open), \
                mock.patch.object(module, "platform_key", return_value=""), mock.patch.object(time, "sleep"):
            for call in (lambda: save_study("10.5555/new", store), lambda: save_study("10.5555/new", store, plan=True),
                         lambda: save_linked(links, store), lambda: prefetch(["10.5555/new"], store), lambda: prefetch_arxiv(["2609.26532"], store)):
                _stopped.clear()
                try:
                    stopped.append(call())
                except StudyError as err:
                    stopped.append("until the owner allows it" in str(err))
            unasked, _stopped_before = not asked, _stopped.clear()
            use_store(temporary / "another")
            _on_refusal[0] = lambda service, code: told.append(service)
            try:
                raises(lambda: save_study("10.5555/new", new), "HTTP 403")
                kept = _store == [temporary / "another", True, None] and told == ["openalex.org"] and not new.exists()
            finally:
                _on_refusal[0] = None
                use_store(None)
            _stopped.clear()
            raises(lambda: save_study("10.5555/new", new), "HTTP 403")
            kept = kept and bool(refusal_of(new, "openalex.org")) and _store == [None, True, None] and not _unkept
            later = temporary / "imported-later"   # a store that is not there yet, whose refusal waits for it
            use_named_store(later, False)
            _unkept.append(("one.test", 403))
            _stopped.clear()
            raises(lambda: save_study("10.5555/new", new), "HTTP 403")
            kept = kept and _unkept == [("one.test", 403)] and "one.test" not in read_services(new)
            end_store()
            kept = kept and bool(refusal_of(later, "one.test")) and not _unkept
        _stopped.clear()
        return (unasked and kept and stopped[:2] == [True, True] and "until the owner allows it" in stopped[2][0][2]
                and stopped[3]["core_failed"] == stopped[3]["s2_failed"] == stopped[3]["openaire_failed"] == 1 and stopped[4]["arxiv_failed"] == 1)

    @check("limit_told_at_once", "a search with other sources is told of a limit at once, also while another work waits it out for the "
                                 "same service or the same platform")
    def _():
        store, asleep, go, real_sleep, told = temporary / "told-at-once", threading.Event(), threading.Event(), time.sleep, []
        answers = {}
        store.mkdir()

        def sleep(seconds: float) -> None:
            if seconds > 100:
                asleep.set()
                go.wait(20)
                raise StudyError("woken")
            real_sleep(seconds)

        def ask(_: str) -> None:
            take_turn(store, "api.core.ac.uk", 1)

        def waits(call: Callable) -> threading.Thread:
            asleep.clear()
            waiter = threading.Thread(target=lambda: raises(call, "woken"))
            waiter.start()
            return waiter if asleep.wait(20) else None

        def hurried(call: Callable) -> None:
            _waiting.longest = 0.0
            told.append(raises(call, "asks for none before"))

        def at_once(call: Callable) -> threading.Thread:   # one that waits too ends only after go
            hasty = threading.Thread(target=hurried, args=(call,))
            hasty.start()
            hasty.join(5)
            told.append(not hasty.is_alive())
            return hasty
        use_store(store)
        try:
            with mock.patch.object(time, "sleep", side_effect=sleep):
                for name, call in (("p.test", lambda: take_turn(store, "p.test", 1)),
                                   ("core.ac.uk", lambda: batched(_last_core, answers, "10.5555/x", 5, ask, ask))):
                    go.clear()
                    rate_limited("https://{0}/".format(name), 429, 600.0, time.monotonic())
                    waiter = waits(call)
                    hasty = at_once(call)
                    go.set()
                    waiter.join(20)
                    hasty.join(20)
        finally:
            use_store(None)
        return told == [True] * 4

    @check("calls_at_once", "of several calls that a program makes from its threads, the last one to end lets the store go, and two "
                            "stores at the same time are refused")
    def _():
        store, seen = temporary / "calls-at-once", []
        store.mkdir()
        first, second = keeping_to(store, plan=True), keeping_to(store)
        first.__enter__()
        second.__enter__()
        other = raises(lambda: keeping_to(temporary / "calls-other").__enter__(), "once that has ended")
        first.__exit__(None, None, None)
        seen.append(list(_store))
        second.__exit__(None, None, None)
        seen.append(list(_store))
        use_store(store)
        with keeping_to(store):
            pass
        seen.append(_store[0])
        use_store(None)
        return other and seen == [[store, True, None], [None, True, None], store] and _keepers[0] == 0

    @check("refusal_kept_once", "a refusal reported again under its request's ID is kept once: it neither comes back after the owner "
                                "allowed it nor takes the place of a newer one")
    def _():
        store = temporary / "kept-once"
        store.mkdir()
        keep_refusal(store, "a.test", "captcha", "first", "aaaaaaaa")
        keep_refusal(store, "a.test", "http-429", "newer")
        keep_refusal(store, "a.test", "captcha", "first again", "aaaaaaaa")
        entry = read_services(store)["a.test"]
        with services(store) as entries:
            entries["a.test"]["refused"] = None
        keep_refusal(store, "a.test", "captcha", "and again", "aaaaaaaa")
        return ([stop["note"] for stop in entry["refusals"]] == ["first", "newer"] and entry["refused"]["note"] == "newer"
                and not refusal_of(store, "a.test") and len(read_services(store)["a.test"]["refusals"]) == 2)

    @check("refusal_kept", "a refusal met without a queue is kept in the store, with an ID of its own, so that a later run "
                           "sends the service nothing; a plan keeps one too, but makes no store, and a store that was not there gets "
                           "it at the end, whether the run made it or not")
    def _():
        import io
        store, asked = temporary / "kept", []
        store.mkdir()

        def fake_open(request, timeout=60):
            asked.append(request.full_url)
            raise urllib.error.HTTPError(request.full_url, 403, "Refused", {}, None)

        def ask(url: str) -> bool:   # as in a new process
            _stopped.clear()
            return raises(lambda: _request(url, "the site"), "HTTP 403|until the owner allows it")
        with mock.patch.object(_opener, "open", side_effect=fake_open):
            use_store(store, make=False)
            planned = ask("https://one.example.test/a") and bool(refusal_of(store, "example.test"))
            use_store(store)
            answers = [ask("https://one.example.test/a"), ask("https://two.example.test/b")]
            entry = read_services(store)["example.test"]
            # A copy of the store without the lock file: a plan reads the stop and still makes nothing.
            (store / (SERVICES_FILE + ".lock")).unlink()
            use_store(store, make=False)
            answers.append(ask("https://one.example.test/a"))
            unmade = [path.name for path in store.iterdir()] == [SERVICES_FILE]
            made, unkept = temporary / "kept-new", temporary / "kept-never"

            def first_save(study, out_dir, *args, **kwargs):
                ask("https://new.test/a")
                if out_dir == made:
                    made.mkdir()
                raise StudyError("stopped here")
            with mock.patch.object(module, "save_study", side_effect=first_save), \
                    mock.patch.object(module, "project_keys", return_value=None), mock.patch.object(sys, "stderr", io.StringIO()) as said:
                main(["10.5555/new", "--out-dir", str(made)])
                planned = planned and main(["10.5555/new", "--out-dir", str(unkept), "--plan"]) == 1 and not unkept.exists()
                main(["10.5555/new", "--out-dir", str(unkept)])
                count = len(asked)
                _stopped.clear()   # the next run, in a process of its own
                main(["10.5555/new", "--out-dir", str(unkept)])
                quiet = len(asked) == count and [path.name for path in unkept.iterdir() if path.suffix != ".lock"] == [SERVICES_FILE]
                _stopped.clear()
                with mock.patch.object(module, "keep_refusal", side_effect=OSError("the disk is full")):
                    lost = main(["10.5555/new", "--out-dir", str(temporary / "kept-lost")]) == 1
                lost = lost and "could not keep that: the disk is full" in said.getvalue()
            later = read_services(made)["new.test"]["refused"]
        use_store(None)
        _stopped.clear()
        return (planned and quiet and lost and all(answers) and entry["refused"] == entry["refusals"][0] and unmade
                and [url for url in asked if "example" in url] == ["https://one.example.test/a"]   # by the plan, and by nothing after it
                and len(entry["refusals"]) == 1 and entry["refused"]["sign"] == "http-403" and len(entry["refused"]["id"]) == 8
                and later["sign"] == "http-403" and later["id"] != entry["refused"]["id"])

    @check("openalex_interval", "OpenAlex's single records are asked OPENALEX_INTERVAL seconds apart, as its lists are")
    def _():
        waits, begun = [], time.time()
        _own_services.clear()
        with mock.patch.object(module, "http_get", return_value=None), mock.patch.object(module, "platform_key", return_value=""), \
                mock.patch.object(time, "sleep", side_effect=waits.append), \
                mock.patch.object(time, "time", side_effect=lambda: begun + sum(waits)):
            openalex_get("W1")
            openalex_works("openalex", ["W2"])
            openalex_get("W3")
        _own_services.clear()
        return [round(seconds, 3) for seconds in waits] == [OPENALEX_INTERVAL] * 2

    @check("arxiv_one_command", "a request to arXiv's API keeps every other command on the store waiting from its turn to "
                                "its answer, and the interval counts from the answer, also in a store that is made for it")
    def _():
        store, moved, real, seen = temporary / "arxiv-turns", [0.0], time.time, []

        def another() -> None:   # another command, which does not wait
            with locked(store / ARXIV_LOCK, "arXiv is being asked", 0.0):
                seen.append("free")

        def slow(url: str, label: str) -> bytes:
            seen.append(raises(another, "being asked"))
            moved[0] += 40   # longer than the interval
            return b"answer"
        with mock.patch.object(time, "sleep", side_effect=lambda seconds: moved.__setitem__(0, moved[0] + seconds)), \
                mock.patch.object(time, "time", side_effect=lambda: real() + moved[0]), \
                mock.patch.object(module, "browser_get", side_effect=slow):
            use_store(store)
            _stopped.clear()
            _last_arxiv[0] = 0.0
            try:
                answer = arxiv_get("https://export.arxiv.org/api/query?id_list=x")
                left = read_services(store)["arxiv.org"]["next_at"] - time.time()
            finally:
                use_store(None)
                _last_arxiv[0] = 0.0
        another()
        return answer == b"answer" and seen == [True, "free"] and ARXIV_INTERVAL - 1 < left <= ARXIV_INTERVAL

    @check("raced_saves", "a save that another one overtakes plans again from what the store holds now, asks no service twice and "
                          "loses nothing the other wrote, in a new store too; one whose stored work was moved meanwhile finds it again")
    def _():
        root, local, real, calls = temporary / "raced", temporary / "raced.pdf", render_summary, []
        local.write_bytes(b"%PDF-1.4 the study\n%%EOF")
        save = lambda **more: save_study("10.1509/jmr.13.0350", root, **more)
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi}, calls)

        def overtaken_by(other: Callable, **options) -> dict:   # another save ends after this one was planned, before it writes
            waiting = [other]

            def overtake(*args):
                if waiting:
                    waiting.pop()()
                return real(*args)

            def first():
                with mock.patch.object(module, "render_summary", side_effect=overtake):
                    return save(**options)
            return run(net(), first)
        first = overtaken_by(lambda: save(want_document=False), add_files=(str(local),))
        asked = calls.count("OpenAlex")   # each of the two saves asked once
        summary = first["directory"] / "SUMMARY_10.1509_jmr.13.0350.md"

        def written_by_hand() -> None:
            summary.write_text(summary.read_text(encoding="utf-8") + "\nRead and summarized meanwhile.\n", encoding="utf-8")
        second = overtaken_by(written_by_hand, title="Valuable Virality: Given")
        kept = "summarized meanwhile" in summary.read_text(encoding="utf-8") and second["record"]["title"] == "Valuable Virality: Given"
        moved = overtaken_by(lambda: save(name="virality-moved"), title="Valuable Virality: Again")
        # The files that a plan reads can go while it reads them: that is no failure of its own.
        real_split, gone = split_summary, [None]

        def vanish(body: str) -> str:
            if gone:
                gone.pop()
                save(name="virality-again")
                raise FileNotFoundError("moved away")
            return real_split(body)

        def reading() -> dict:
            with mock.patch.object(module, "split_summary", side_effect=vanish):
                return save(title="Valuable Virality: Last")
        last = run(net(), reading)
        folders = [folder.name for tree in TREES.values() for folder in work_folders(root / tree)]
        root = temporary / "raced-name"   # the other one gives the same work a name of its own
        named = overtaken_by(lambda: save(name="virality-first"), want_document=False)
        folders += [folder.name for tree in TREES.values() for folder in work_folders(root / tree)]
        failing = []

        def fails(*args) -> None:
            failing.append(None)
            raise OSError("the disk is full")
        with mock.patch.object(module, "_publish", side_effect=fails):   # its own failure to write is no reason to plan again
            try:
                run(net(), lambda: save(title="Never written"))
            except OSError as err:
                failing.append(str(err))
        return (first["existing"] and first["record"]["document"] and asked == 2 and kept
                and moved["directory"].name == "virality-moved" and moved["record"]["title"] == "Valuable Virality: Again"
                and last["directory"].name == "virality-again" and last["record"]["title"] == "Valuable Virality: Last"
                and folders == ["virality-again", "virality-first"] and named["existing"] and failing == [None, "the disk is full"])

    @check("store_held", "a reader of the whole store waits for the save that writes there, a writer waits for a program that has a "
                         "file open, and a lock says that it waits only when that takes longer than a second")
    def _():
        store, seen, begun = temporary / "held", [], threading.Event()
        store.mkdir()

        def read() -> None:
            begun.set()
            seen.append(len(index_store(store)))
        with store_held(store, write=True):
            with store_held(store):   # the thread that holds it goes on
                reader = threading.Thread(target=read)
                reader.start()
                begun.wait(10)
                reader.join(0.3)
                seen.append("written")
        reader.join(10)
        tries, naps = [PermissionError(), PermissionError(), None], []

        def step(name: str) -> None:
            said = tries.pop(0)
            if said:
                raise said
            naps.append(name)
        with mock.patch.object(time, "sleep", side_effect=naps.append):
            _patiently(step, "done")
        said = []
        for seconds in (0.5, 1.5):
            clock, holder = [0.0], locked(store / "other.lock", "held")
            holder.__enter__()

            def nap(length: float) -> None:
                clock[0] += length
                if clock[0] >= seconds and holder is not None:
                    ends.pop()() if ends else None
            ends = [lambda: holder.__exit__(None, None, None)]
            with mock.patch.object(time, "sleep", side_effect=nap), mock.patch.object(time, "monotonic", side_effect=lambda: clock[0]), \
                    mock.patch.object(sys, "stderr", io.StringIO()) as stderr:
                with locked(store / "other.lock", "another one has it"):
                    said.append(stderr.getvalue().count("another one has it"))
        return seen == ["written", 0] and naps == [0.1, 0.1, "done"] and said == [0, 1]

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
                     lambda: save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.pdf" and asked == [S2_PAPER.format(doi="10.1509/jmr.13.0350")]
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [pdf_address])

    @check("prefetch_batches", "prefetch asks CORE about CORE_BATCH DOIs a search, Semantic Scholar about BATCH_MAX a "
                               "request and OpenAIRE about OPENAIRE_BATCH a request, and later lookups use the "
                               "answers without a request")
    def _():
        dois = ["10.1000/study.{0}".format(n) for n in range(45)] + ['10.1000/bad"quote']
        core_queries, s2_bodies = [], []

        def fake_core(url, sleep=None, clock=None, accept=JSON_ACCEPT):
            query = urllib.parse.unquote(urllib.parse.urlsplit(url).query.split("q=", 1)[1].split("&", 1)[0])
            core_queries.append((url.startswith(CORE_BATCH_SEARCH.split("?")[0])
                                 and "limit={0}".format(CORE_PAGE) in url,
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
            report = prefetch(dois)
        with mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached")), \
                mock.patch.object(module, "s2_get", side_effect=AssertionError("S2 reached")), \
                mock.patch.object(module, "openaire_get", side_effect=AssertionError("OpenAIRE reached")):
            cached = core_sources("10.1000/STUDY.4")
            empty = core_sources("10.1000/study.7")
            s2_hit, s2_miss = s2_sources("10.1000/study.3"), s2_sources("10.1000/study.4")
            openaire_hit, openaire_miss = openaire_sources("10.1000/study.5"), openaire_sources("10.1000/study.6")
        _core_cache.clear()
        _s2_cache.clear()
        _openaire_cache.clear()
        def sizes(total: int, size: int) -> list:
            return [min(size, total - i) for i in range(0, total, size)]
        return (core_queries == [(True, n) for n in sizes(45, CORE_BATCH)] and s2_bodies == sizes(45, S2_BATCH_SIZE)
                and openaire_asked == sizes(45, OPENAIRE_BATCH)
                and report == {"dois": 45, "core_searches": len(sizes(45, CORE_BATCH)), "core_failed": 0,
                               "s2_requests": len(sizes(45, S2_BATCH_SIZE)), "s2_failed": 0,
                               "openaire_requests": len(sizes(45, OPENAIRE_BATCH)), "openaire_failed": 0}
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
                     lambda: save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.pdf" and order == ["Semantic Scholar", "OpenAIRE"]
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [repository]
                and [t["url"] for t in result["tried"]] == ["https://closed.example/v.pdf"])

    @check("pacing_threads", "requests from several threads start CORE_INTERVAL seconds apart; arXiv takes one at a time")
    def _():
        sleeps, last = [], [0.0]
        for _ in range(3):
            _reserve(last, CORE_INTERVAL, sleeps.append, lambda: 100.0)
        return sleeps == [CORE_INTERVAL, 2 * CORE_INTERVAL] and last[0] == 100.0 + 2 * CORE_INTERVAL \
            and isinstance(_arxiv_lock, type(threading.Lock()))

    @check("study_core", "CORE's full-text link for the DOI is used when arXiv and OpenAlex have no copy")
    def _():
        root = temporary / "study-core"
        core_url = "https://repository.example/handle/123/valuable-virality"
        found = {"results": [{"doi": "10.1509/JMR.13.0350", "urls": [{"type": "fulltext", "url": core_url}],
                              "downloadUrl": "", "title": "Valuable Virality"},
                             {"doi": "10.9999/other", "urls": [{"type": "fulltext", "url": "https://wrong.example"}]}]}
        result = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(found),
                              web_network({core_url: full_text("Valuable Virality")})),
                     lambda: save_study("10.1509/jmr.13.0350", root))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.html"
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [core_url])

    @check("study_missing", "with no open copy anywhere the work is still saved, and its record says what was tried")
    def _():
        root = temporary / "study-missing"
        result = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(), web_network({})),
                     lambda: save_study("10.1509/jmr.13.0350", root))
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
        limited = Refused("Semantic Scholar is limiting this IP address (HTTP 429); wait before the next request.", 429)
        pages = {busy: Refused("busy.example request failed (HTTP 503).", 503),
                 closed: Refused("closed.example request failed (HTTP 403).", 403)}

        def search(s2, links: list) -> tuple:
            links_file = temporary / "unanswered-links.json"
            links_file.write_text(json.dumps({doi: links}), encoding="utf-8")
            errors = io.StringIO()
            patches = together(network({"doi:" + doi: work_doi}), no_core(),
                               mock.patch.object(module, "s2_get", side_effect=s2),
                               mock.patch.object(module, "fetch_page", side_effect=lambda url, **_: (_ for _ in ()).throw(
                                   pages[url])))
            with mock.patch.object(sys, "stderr", errors):
                run(patches, lambda: main(["--links", str(links_file), "--out-dir", str(root)]))
                run(patches, lambda: main([doi, "--out-dir", str(root)]))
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
                     lambda: save_study("10.1509/jmr.13.0350", root,
                                        links=(("Bing link", checking), ("session log link", own))))
        record = result["record"]
        return (record["document"] == "10.1509_jmr.13.0350.html"
                and [f["source"] for f in record["files"] if f["name"] == record["document"]] == [own]
                and [t["source"] for t in result["tried"]] == ["CORE", "Bing link"]
                and result["tried"][1]["result"].startswith("a bot check"))

    @check("ascii_address", "an address outside ASCII is sent percent-encoded, with an IDNA host; an ASCII one unchanged")
    def _():
        return (ascii_address("https://doi.org/10.1/x\u2020y?q=\u00e9") == "https://doi.org/10.1/x%E2%80%A0y?q=%C3%A9"
                and ascii_address("https://b\u00fccher.example/a b") == "https://xn--bcher-kva.example/a%20b"
                and ascii_address("https://a.example/p?q=1#f") == "https://a.example/p?q=1#f")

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
                      lambda: save_linked(good, root))
        errors = io.StringIO()
        with mock.patch.object(sys, "stderr", errors):
            mixed = main(["10.1509/jmr.13.0350", "--links", str(good), "--out-dir", str(root)])
            no_store = main(["--links", str(good)])
        return (read_links(good)["10.1509/jmr.13.0350"] == [("link", own), ("Bing link", own),
                                                             ("link", "https://b.example/x")]
                and raises(lambda: read_links(bad_id), "scholarly ID") and raises(lambda: read_links(bad_link), "http")
                and len(results) == 1 and results[0][2] == ""
                and results[0][1]["record"]["document"] == "10.1509_jmr.13.0350.html"
                and mixed == 2 and no_store == 2 and "remove a work's ID" in errors.getvalue())

    science = "https://www.sciencedirect.com/science/article/pii/S0000000000000001"
    linking = "https://linkinghub.elsevier.com/retrieve/pii/S0000000000000001"
    arxiv_pdf = "https://arxiv.org/pdf/2609.00001"
    author_page = "https://author.example/publications/1"
    left_out = "https://www." + UNUSED_SITES[0] + "/publication/1_Valuable_Virality"

    @check("unrequested_sites", "a closed OpenAlex location, a ScienceDirect address and an arXiv full text are never requested, "
                                "each address from elsewhere recorded once with why, and --plan lists it with why; an address on a "
                                "site that is never used is neither requested nor listed")
    def _():
        root, visited, calls = temporary / "study-unrequested", [], []
        closed = dict(work_doi, locations=[{"is_oa": False, "landing_page_url": "https://doi.org/10.1509/jmr.13.0350"}])
        links = (("Bing link", science), ("Bing link", arxiv_pdf), ("link", linking), ("link", left_out),
                 ("Bing link", arxiv_pdf))

        def fake_page(url, **_):
            visited.append(url)
            raise StudyError("no page")
        patches = lambda: together(network({"doi:10.1509/jmr.13.0350": closed}, calls=calls), no_core(),
                                   mock.patch.object(module, "fetch_page", side_effect=fake_page))
        result = run(patches(), lambda: save_study("10.1509/jmr.13.0350", root, links=links))
        planned = run(patches(), lambda: save_study("10.1509/jmr.13.0350", temporary / "study-unrequested-plan",
                                                    plan=True, links=links))
        searched = result["record"]["document_search"]["tried"]
        noted = [e for e in searched if e["result"].startswith("not requested")]
        return (result["record"]["document"] == "" and not visited
                and not any(label in ("arxiv.org", "www." + UNUSED_SITES[0], "www.sciencedirect.com", "doi.org") for label in calls)
                and noted == [{"source": "Bing link", "url": science, "result": PAYWALLED_NOTE},
                              {"source": "Bing link", "url": arxiv_pdf, "result": ARXIV_NOTE},
                              {"source": "link", "url": linking, "result": PAYWALLED_NOTE}]
                and {e["result"] for e in planned["tried"] if e["url"] == arxiv_pdf} == {ARXIV_NOTE}
                and left_out not in [e["url"] for e in planned["tried"] + searched]
                and not any("doi.org" in e["url"] for e in planned["tried"] + searched)
                and unrequested("https://{0}/publication/2".format(UNUSED_SITES[0])) == UNUSED_NOTE
                and unrequested("https://sciencedirect.com/x") == PAYWALLED_NOTE
                and unrequested("https://not{0}/x".format(UNUSED_SITES[0])) == unrequested("https://www.elsevier.com/x") == ""
                and unrequested("http://www.{0}./publication/1".format(UNUSED_SITES[0])) == UNUSED_NOTE
                and unrequested("https://www.sciencedirect.com./x") == PAYWALLED_NOTE
                and unrequested("https://not{0}./x".format(UNUSED_SITES[0])) == ""
                and unrequested("https://doi.org/10.1016/j.example.2020.1") == unrequested("") == "")

    @check("links_browser_list", "a --links run ends by listing each arXiv full text of a work left without a copy")
    def _():
        import io
        folder = temporary / "links-browser"
        folder.mkdir(parents=True, exist_ok=True)
        links_file = folder / "links.json"
        links_file.write_text(json.dumps({"10.1509/jmr.13.0350": [{"url": arxiv_pdf, "found_by": "Bing"}, science, left_out]}),
                              encoding="utf-8")
        errors = io.StringIO()
        with mock.patch.object(sys, "stderr", errors):
            code = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(), web_network({})),
                       lambda: main(["--links", str(links_file), "--out-dir", str(temporary / "study-links-browser")]))
        text = errors.getvalue()
        return (code == 0 and "1 page to download from in a browser" in text
                and "  10.1509/jmr.13.0350: " + arxiv_pdf + "\n" in text and science not in text.split("browser")[-1]
                and left_out not in text)

    @check("downloaded_from", "--downloaded-from adds the address an added file was downloaded from to its source; it "
                              "needs --add-file and an http(s) address, and --links refuses it")
    def _():
        import io
        root, local = temporary / "study-downloaded", temporary / "downloaded-files"
        local.mkdir()
        (local / "paper.pdf").write_bytes(fixture_pdf)
        links_file = local / "links.json"
        links_file.write_text(json.dumps({"10.1509/jmr.13.0350": [author_page]}), encoding="utf-8")
        patches = lambda: together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(), web_network({}))
        added = (str(local / "paper.pdf"),)
        result = run(patches(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=added, downloaded_from=author_page))
        bare = raises(lambda: run(patches(), lambda: save_study("10.1509/jmr.13.0350", root, downloaded_from=author_page)),
                      "give --add-file")
        wrong = raises(lambda: run(patches(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=added,
                                                                 downloaded_from="author.example/x")), "http")
        with mock.patch.object(sys, "stderr", io.StringIO()) as errors:
            refused = main(["--links", str(links_file), "--out-dir", str(root), "--downloaded-from", author_page])
        # The same bytes imported again from another address record it too, once, keeping the first.
        other = "https://example.org/copies/paper.pdf"
        same_name = (("10.1509_jmr.13.0350.pdf", str(local / "paper.pdf")),)   # the name the study already holds
        for address in (other, other, author_page):
            again = run(patches(), lambda: save_study("10.1509/jmr.13.0350", root, add_files=same_name,
                                                      downloaded_from=address))
        return ([f["source"] for f in result["record"]["files"] if f["name"] == "10.1509_jmr.13.0350.pdf"]
                == ["downloaded from {0}, copied from {1}".format(author_page, (local / "paper.pdf").as_posix())]
                and [f["source"] for f in again["record"]["files"] if f["name"] == "10.1509_jmr.13.0350.pdf"]
                == ["downloaded from {0}, downloaded from {1}, copied from {2}".format(
                    other, author_page, (local / "paper.pdf").as_posix())]
                and bare and wrong and refused == 2 and "remove --downloaded-from" in errors.getvalue())

    @check("study_held", "a study whose folder already holds its paper keeps it under the study's own name and "
                         "fetches nothing more")
    def _():
        root, local = temporary / "study-held", temporary / "held-files"
        local.mkdir()
        (local / "paper.pdf").write_bytes(fixture_pdf)
        first = run(together(network({"doi:10.1509/jmr.13.0350": work_doi}), no_core(), web_network({})),
                    lambda: save_study("10.1509/jmr.13.0350", root, add_files=(("smith.paper.pdf", str(local / "paper.pdf")),)))
        again = run(together(network({"doi:10.1509/jmr.13.0350": located}),
                             mock.patch.object(module, "core_get", side_effect=AssertionError("CORE reached")),
                             mock.patch.object(module, "fetch_page", side_effect=AssertionError("page fetched"))),
                    lambda: save_study("10.1509/jmr.13.0350", root))
        return (first["record"]["document"] == "10.1509_jmr.13.0350.pdf"
                and again["record"]["document"] == "10.1509_jmr.13.0350.pdf"
                and not (first["directory"] / "smith.paper.pdf").exists()
                and [f["source"] for f in first["record"]["files"] if f["name"] == "10.1509_jmr.13.0350.pdf"]
                == ["copied from " + (local / "paper.pdf").as_posix()]
                and "document_search" not in again["record"])

    @check("folder_name_rules", "a folder name is the main title's words without filler or the site's own segments, "
                                "a notice prefix kept; past 5 words, wordless or taken, --name is required and kept")
    def _():
        names = (title_name("REFLEX with Jev: Selective Control") == "reflex-jev"
                 and title_name("Giant panda | Zoo", site_words("Zoo", "https://zoo.example.test/x")) == "giant-panda"
                 and title_name("GitHub - libkrun/libkrun: A dynamic library", site_words("", "https://github.com/x"))
                 == "libkrun"
                 and title_name("Correction: Art Gets Liked: Evidence") == "correction-art-gets-liked"
                 and title_name("The Effect of Data on the Mind") == "effect-data-mind"
                 and title_name("Harness-of-Harness: Multi-Day Development") == "harness-harness")
        refusals = (raises(lambda: work_folder_name("Six Long Words Make One Name Fail", None, set()), "more than 5")
                    and raises(lambda: work_folder_name("ポジティブ", None, set()), "no folder name")
                    and raises(lambda: work_folder_name("Valuable Virality", None, {"valuable-virality"}),
                               "already named")
                    and raises(lambda: work_folder_name("", None, set(), "Bad_Name"), "--name must")
                    and raises(lambda: work_folder_name("", None, {"a-b"}, "a-b"), "already named")
                    and work_folder_name("", None, set(), "viral-content-value") == ("viral-content-value", "given"))
        root = temporary / "names"
        long_title = dict(work_doi, display_name="Valuable Virality of Shared Online Brand Content")
        net = lambda: network({"doi:10.1509/jmr.13.0350": long_title})
        refused = raises(lambda: run(net(), lambda: save_study("10.1509/jmr.13.0350", root, want_document=False)),
                         "--name with at most 5 words")
        named = run(net(), lambda: save_study("10.1509/jmr.13.0350", root, want_document=False,
                                              name="valuable-virality"))
        again = run(net(), lambda: save_study("10.1509/jmr.13.0350", root, want_document=False))
        clash = dict(work_doi, id="https://openalex.org/W999", doi="https://doi.org/10.1000/other")
        taken = raises(lambda: run(network({"doi:10.1000/other": clash}),
                                   lambda: save_study("10.1000/other", root, want_document=False)), "already named")
        renamed = run(net(), lambda: save_study("10.1509/jmr.13.0350", root, want_document=False,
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
        served = {CROSSREF_WORK.format(doi="10.1509/jmr.13.0350"): json.dumps(crossref).encode("utf-8"),
                  OPENALEX_LIST.format(filter=urllib.parse.quote("doi:10.1000/cited.1", safe=":|/")):
                      json.dumps(cited).encode("utf-8")}
        calls = []
        first = run(network({"doi:10.1509/jmr.13.0350": work_doi}, served=served, calls=calls),
                    lambda: save_study("10.1509/jmr.13.0350", root, want_document=False))
        saved = json.loads((first["directory"] / REFERENCES_FILE).read_text(encoding="utf-8"))
        first_calls = list(calls)
        calls.clear()
        again = run(network({"doi:10.1509/jmr.13.0350": work_doi}, served=served, calls=calls),
                    lambda: save_study("10.1509/jmr.13.0350", root, want_document=False))
        names = sorted(p.name for p in first["directory"].iterdir())
        return (saved["source"] == CROSSREF_WORK.format(doi="10.1509/jmr.13.0350") and saved["count"] == 2
                and saved["references"][0] == {"doi": "10.1000/cited.1", "text": "Smith J. Cited one. 2001.",
                                               "title": "Cited One", "year": 2001, "openalex": "W11"}
                and saved["references"][1] == {"text": "Jones, 1999, A Book Without a DOI",
                                               "title": "A Book Without a DOI", "year": "1999"}
                and first_calls.count("Crossref") == 1 and "Crossref" not in calls
                and names == ["10.1509_jmr.13.0350.study.json", REFERENCES_FILE, "SUMMARY_10.1509_jmr.13.0350.md"]
                and [f["name"] for f in again["record"]["files"]] == [REFERENCES_FILE]
                and "references_search" not in again["record"])

    @check("references_fallbacks", "without a Crossref list, OpenAlex's cited works fill REFERENCES.json, and "
                                   "without those, the list under the study page's references heading does")
    def _():
        root = temporary / "references-openalex"
        cites = dict(work_doi, referenced_works=["https://openalex.org/W21", "https://openalex.org/W22"])
        listed = {"results": [{"id": "https://openalex.org/W21", "doi": "https://doi.org/10.1000/a",
                               "display_name": "Work A", "publication_year": 2010}]}
        served = {OPENALEX_LIST.format(filter=urllib.parse.quote("openalex:W21|W22", safe=":|/")):
                  json.dumps(listed).encode("utf-8")}
        result = run(network({"doi:10.1509/jmr.13.0350": cites}, served=served),
                     lambda: save_study("10.1509/jmr.13.0350", root, want_document=False))
        saved = json.loads((result["directory"] / REFERENCES_FILE).read_text(encoding="utf-8"))
        page_html = (b"<html><body><h2>Methods</h2><p>We read a long methods paragraph here.</p><h2>References</h2>"
                     b"<ol><li>Smith, J. (2020). An earlier study. https://doi.org/10.1000/ABC.</li>"
                     b"<li>Jones, K. (2019). Another earlier study.</li></ol><h2>Appendix</h2><p>Extra.</p>"
                     b"</body></html>")
        from_page = document_references(page_html)
        return (saved["source"].endswith(" referenced_works") and saved["references"] == [
                    {"openalex": "W21", "doi": "10.1000/a", "title": "Work A", "year": 2010}, {"openalex": "W22"}]
                and from_page == [{"doi": "10.1000/abc", "text": "Smith, J. (2020). An earlier study. "
                                                                 "https://doi.org/10.1000/ABC."},
                                  {"text": "Jones, K. (2019). Another earlier study."}])

    @check("core_key_hidden", "CORE_API_KEY is sent as a bearer token in a header, never in the address or an error")
    def _():
        seen = []

        def fake(url, label, accept=None, limit=None, extra=None, timeout=60, **_):
            seen.append((url, extra, timeout))
            raise StudyError("CORE request failed (HTTP 500).")
        with mock.patch.dict(os.environ, {"CORE_API_KEY": "core-secret"}), \
                mock.patch.object(module, "_request", side_effect=fake):
            try:
                core_get(CORE_SEARCH.format(query="doi"))
                message = ""
            except StudyError as err:
                message = str(err)
        return (seen and seen[0][1] == {"Authorization": "Bearer core-secret"} and "core-secret" not in seen[0][0]
                and "core-secret" not in message and seen[0][2] == CORE_TIMEOUT)

    @check("keys_record_used", "with --keys a platform's record supplies its key, read once; a platform without a "
                               "record falls back to its environment variable; an unreadable record stops the fetch")
    def _():
        reads, sent = [], []

        def fake_read(folder, name):
            reads.append((Path(folder).name, name))
            return "record-core-key" if name == "core" else None

        def fake(url, label, accept=None, limit=None, extra=None, timeout=60, **_):
            sent.append((url, extra))
            return b"{}", url, None
        try:
            with mock.patch.dict(os.environ, {"CORE_API_KEY": "env-core-key", "OPENALEX_API_KEY": "env-alex-key"}), \
                    mock.patch.object(api_keys, "read_key", side_effect=fake_read), \
                    mock.patch.object(module, "_request", side_effect=fake), \
                    mock.patch.object(module, "time", **{"time.side_effect": itertools.count(1e9, 1000).__next__}):
                use_keys(temporary / "keys")
                core_get(CORE_SEARCH.format(query="a"))
                core_get(CORE_SEARCH.format(query="b"))
                openalex_get("doi:10.1509/jmr.13.0350")
            with mock.patch.object(api_keys, "read_key", side_effect=api_keys.KeysError("core.dpapi.json could "
                                                                                       "not decrypt")):
                use_keys(temporary / "keys")
                refused = raises(lambda: core_get(CORE_SEARCH.format(query="c")), "core key record could not be read")
        finally:
            use_keys(None)
        return (sent[0][1] == sent[1][1] == {"Authorization": "Bearer record-core-key"}
                and sent[2][0].endswith("api_key=env-alex-key") and reads == [("keys", "core"), ("keys", "openalex")]
                and refused and _keys["folder"] is None)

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
        with mock.patch.dict(api_keys.__dict__, inside), mock.patch.object(Path, "cwd", return_value=outside):
            found = [project_keys(None), project_keys(Path("secrets")), project_keys(temporary / "given")]
        alone = dict(inside, __file__=str(outside / "api_keys.py"))
        with mock.patch.dict(api_keys.__dict__, alone), mock.patch.object(Path, "cwd", return_value=outside):
            missing = project_keys(None)
            refused = raises(lambda: project_keys(Path("secrets")), "inside a project")
        return (found == [project / "secrets", project / "secrets", temporary / "given"] and missing is None
                and refused)

    @check("key_not_redirected", "a key header is sent to the address asked for and dropped by any redirect")
    def _():
        captured = []

        def fake_open(request, timeout=0):
            captured.append(request)
            raise urllib.error.HTTPError(request.full_url, 500, "x", {}, None)
        with mock.patch.object(_opener, "open", side_effect=fake_open):
            try:
                _request("https://api.core.ac.uk/v3/outputs/1/download", "CORE", extra={"Authorization": "Bearer k"})
            except StudyError:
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

        def fake_core(url, sleep=None, clock=None, accept=JSON_ACCEPT):
            accepts.append((url, accept))
            return json.dumps(search).encode("utf-8") if "search" in url else fixture_pdf
        with mock.patch.object(module, "core_get", side_effect=fake_core):
            with mock.patch.dict(os.environ, {"CORE_API_KEY": "k"}):
                keyed = core_sources("10.1509/jmr.13.0350")
                fetched = fetch_document("CORE API", CORE_DOWNLOAD.format(output=42), "pdf")
            with mock.patch.dict(os.environ, {"CORE_API_KEY": ""}):
                keyless = core_sources("10.1509/jmr.13.0350")
        return (keyed[1] == [("CORE", "https://core.example/42.pdf"),
                             ("CORE API", "https://api.core.ac.uk/v3/outputs/42/download")]
                and keyless[1] == [("CORE", "https://core.example/42.pdf")]
                and fetched == (("pdf", fixture_pdf), "") and accepts[1:] == [(CORE_DOWNLOAD.format(output=42), PDF_ACCEPT)])

    @check("check_keys", "--check-keys sends one request per platform with a key, reports PASS, FAIL with the reason "
                         "or no key, exits 1 on a failure, and never prints a key")
    def _():
        import contextlib
        import io
        env = {"OPENALEX_API_KEY": "alex-secret", "CORE_API_KEY": "core-secret", "S2_API_KEY": ""}
        sent = []

        def fake_request(url, label, accept=None, limit=None, extra=None, timeout=60, data=None, **_):
            sent.append((label, url, extra))
            if label == "CORE":
                raise StudyError("CORE request failed (HTTP 401).")
            return b'{"id": "W1"}', url, None
        out = io.StringIO()
        # Outside any project: the run reads only the environment, never the key records of the project it runs in.
        with mock.patch.dict(os.environ, env), mock.patch.object(module, "_request", side_effect=fake_request), \
                mock.patch.object(module, "project_keys", return_value=None), \
                mock.patch.object(module, "time") as fake_time, contextlib.redirect_stdout(out):
            fake_time.time.side_effect = itertools.count(1e9, 1000).__next__
            use_keys(None)
            code = main(["--check-keys"])
        use_keys(None)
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
            html_links, pdf_links = core_sources("10.1509/jmr.13.0350")
        return (html_links == [("CORE", "https://www.repo.example/bitstream/v.html")]
                and pdf_links == [("CORE", "https://repo.example/v.pdf")])

    @check("rate_limit_until", "an HTTP 429 names the time the platform gives to retry, and says so without one")
    def _():
        def limited(given):
            _stopped.clear()
            headers = email.message.Message()   # as urllib gives them, whatever case a name has
            for name, value in given.items():
                headers[name] = value

            def fake_open(request, timeout=0):
                raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", headers, None)
            with mock.patch.object(_opener, "open", side_effect=fake_open):
                try:
                    _request("https://api.core.ac.uk/v3/search/outputs/", "CORE")
                except StudyError as err:
                    return str(err)
            return ""
        return ("until 2026-11-27T18:04:37+0000;" in limited({"x-ratelimit-retry-after": "2026-11-27T18:04:37+0000"})
                and "until 120;" in limited({"Retry-After": "120"})
                and limited({}) == "CORE is limiting this IP address (HTTP 429); wait before the next request.")

    @check("summary_body_kept", "a rerun rewrites the summary's front matter and keeps the agent's body")
    def _():
        root = temporary / "summary"
        net = lambda: network({"doi:10.1509/jmr.13.0350": work_doi})
        first = run(net(), lambda: save_study("10.1509/jmr.13.0350", root))
        path = first["directory"] / "SUMMARY_10.1509_jmr.13.0350.md"
        path.write_bytes((path.read_text(encoding="utf-8") + "The study finds X.\n").encode("utf-8"))
        run(net(), lambda: save_study("10.1509/jmr.13.0350", root))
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
            code = main(["--without-body", "--out-dir", str(root)])
            refused = [main(["--without-body"]), main(["--without-body", "--out-dir", str(root / "none")]),
                       main(["--without-body", "10.1509/jmr.13.0350", "--out-dir", str(root)])]
        folder = "documentation/computer_science/design/"
        return (code == 0 and refused == [2, 2, 2] and out.getvalue().splitlines() == [
            "{0}{1}/SUMMARY_{2}.md\t{3}".format(folder, p.strip("/"), saved[p]["id"], p.strip("/").title())
            for p in ("/color", "/start")])

    @check("plan_writes_nothing","--plan reports the folder and files without writing")
    def _():
        root = temporary / "plan"
        result = run(network({"doi:10.1509/jmr.13.0350": work_doi}),
                     lambda: save_study("10.1509/jmr.13.0350", root, plan=True))
        return not root.exists() and "SUMMARY_10.1509_jmr.13.0350.md" in result["files"]

    def fresh_arxiv(last: float = 0.0):
        _last_arxiv[0] = last
        _stopped.clear()
        _arxiv_cache.clear()

    @check("arxiv_interval", "the script waits ARXIV_INTERVAL (six) seconds between its own arXiv requests")
    def _():
        fresh_arxiv(100.0)
        sleeps = []
        with mock.patch.object(module, "browser_get", return_value=b"x"):
            arxiv_get("https://export.arxiv.org/x", sleep=sleeps.append, clock=lambda: 101.0)
        fresh_arxiv()
        return sleeps == [ARXIV_INTERVAL - 1.0]

    @check("arxiv_refusal_stops", "after arXiv refuses with HTTP 429, 403 or 503 and names no wait, no further arXiv request "
                                  "is sent in the run")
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
                        outcomes.append(arxiv_get("https://export.arxiv.org/api/query?id_list=x",
                                                  sleep=sleeps.append, clock=lambda: 200.0))
                    except StudyError as err:
                        outcomes.append(str(err))
            return sent, sleeps, outcomes

        def limited(after: Optional[float] = None) -> Refused:
            return Refused("arXiv is limiting this IP address (HTTP 429); wait before the next request.", 429, after)

        def answered(code: int, headers: dict):
            _stopped.clear()
            _down.clear()

            def fake_open(request, timeout=0):
                raise urllib.error.HTTPError(request.full_url, code, "Refused", headers, None)
            with mock.patch.object(_opener, "open", side_effect=fake_open):
                try:
                    _request("https://export.arxiv.org/api/query?id_list=x", "arXiv")
                except Refused as err:
                    return err.code, err.retry_after
                except StudyError:
                    return "plain"
            return None
        sent, _, outcomes = attempt([limited(), b"never sent"])
        stopped = (len(sent) == 1 and "limiting this IP address" in outcomes[0]
                   and "refused an earlier request in this run (HTTP 429)" in outcomes[1])
        sent, _, outcomes = attempt([Refused("arXiv request failed (HTTP 403).", 403, 5.0), b"never sent"])
        not_retried = len(sent) == 1 and "refused an earlier request" in outcomes[1]
        sent, _, outcomes = attempt([Refused("arXiv request failed (HTTP 403).", 403), b"never sent"])
        denied = len(sent) == 1 and "(HTTP 403)" in outcomes[1]
        fresh_arxiv()
        typed = (answered(503, {"Retry-After": "30"}) == (503, 30.0) and answered(429, {}) == (429, None)
                 and answered(500, {}) == "plain")
        return stopped and not_retried and denied and typed

    @check("arxiv_copies_left_to_browser", "an arXiv full text is never requested whichever source lists it, on "
                                           "arxiv.org, a subdomain or an arXiv DOI on doi.org; another site or DOI is")
    def _():
        texts = ["https://arxiv.org/abs/2609.26532", "https://arxiv.org/pdf/2609.26532v2", "https://www.arxiv.org/html/x",
                 "https://doi.org/10.48550/arXiv.2609.26532", "https://export.arxiv.org/pdf/2609.26532", "https://arxiv.org./pdf/2609.26532"]
        others = ["https://doi.org/10.1509/jmr.13.0350", "https://notarxiv.org/abs/1"]
        with mock.patch.object(module, "http_get", side_effect=AssertionError("requested")), \
                mock.patch.object(module, "fetch_page", side_effect=AssertionError("requested")):
            found, tried = find_document({}, {}, {}, tuple(("link", url) for url in texts))
        return (found is None and [t["url"] for t in tried] == texts and {t["result"] for t in tried} == {ARXIV_NOTE}
                and all(is_arxiv_address(url) for url in texts) and not any(is_arxiv_address(url) for url in others)
                and not any(unrequested(url) for url in others))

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
                            lambda: (prefetch_arxiv(["2610.00001", "2609.26532", "2609.26532"]),
                                     gather({"type": "arxiv", "value": "2610.00001"})["arxiv"]["title"]))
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
                raise Refused("arXiv is limiting this IP address (HTTP 429); wait before the next request.", 429)
            return None
        results = run(mock.patch.object(module, "http_get", side_effect=fake),
                      lambda: save_linked(links, temporary / "store-refused"))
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
        ids = ["2610.{0:05d}".format(n) for n in range(1, 2 * BATCH_MAX + 6)]
        values = ["W{0}".format(n) for n in range(1, 2 * BATCH_MAX + 4)]
        run(mock.patch.object(module, "http_get", side_effect=fake),
            lambda: (prefetch_arxiv(ids), openalex_works("openalex", values)))
        fresh_arxiv()
        api = [urllib.parse.parse_qs(urllib.parse.urlsplit(u).query) for u in sent if "export.arxiv.org" in u]
        lists = [urllib.parse.parse_qs(urllib.parse.urlsplit(u).query) for u in sent if "api.openalex.org" in u]
        page = str(BATCH_MAX)
        return (BATCH_MAX == 50 and [len(q["id_list"][0].split(",")) for q in api] == [BATCH_MAX, BATCH_MAX, 5]
                and max(ARXIV_BATCH, OPENALEX_BATCH, S2_BATCH_SIZE, CORE_BATCH, CORE_PAGE, OPENAIRE_PAGE) <= BATCH_MAX
                and OPENAIRE_BATCH <= 10
                and all(int(q["max_results"][0]) <= BATCH_MAX for q in api)
                and [len(q["filter"][0].split(":", 1)[1].split("|")) for q in lists] == [BATCH_MAX, BATCH_MAX, 3]
                and all(q["per-page"] == [page] for q in lists)
                and "limit=" + page in CORE_BATCH_SEARCH and "pageSize=" + page in OPENAIRE_PRODUCTS)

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
                     lambda: save_study("2609.26532", root, plan=True))
        return (not root.exists() and not any("arxiv.org/html" in u or "arxiv.org/pdf" in u for u in sent)
                and result["record"]["document"] == ""
                and [(t["url"], t["result"]) for t in result["tried"]][:1]
                == [("https://arxiv.org/pdf/2609.26532v2", ARXIV_NOTE)])

    @check("api_key_hidden", "OPENALEX_API_KEY is sent but never appears in an error")
    def _():
        seen = []

        def fake_open(request, timeout=0):
            seen.append(request.full_url)
            raise urllib.error.HTTPError(request.full_url, 500, "x", {}, None)

        with mock.patch.dict(os.environ, {"OPENALEX_API_KEY": "secret-key"}), \
                mock.patch.object(_opener, "open", side_effect=fake_open):
            try:
                openalex_get("doi:10.1509/jmr.13.0350")
                return False
            except StudyError as err:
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
        return (raises(lambda: run(net(), lambda: save_study("10.1509/jmr.13.0350", root)), "symlink or junction")
                and raises(lambda: run(net(), lambda: save_study("10.1509/jmr.13.0350", tree_root)),
                           "symlink or junction")
                and raises(lambda: run(network({"doi:10.48550/arxiv.2609.26532": work_arxiv}),
                                       lambda: save_study("2609.26532", sub_root, want_document=False)),
                           "symlink or junction"))

    @check("out_dir_required", "a fetch without --out-dir is refused before any request")
    def _():
        with mock.patch.object(module, "http_get", side_effect=AssertionError("network reached")):
            return main(["10.1509/jmr.13.0350"]) == 2

    @check("out_dir_store_root", "--out-dir naming a kind's tree is refused before any request")
    def _():
        with mock.patch.object(module, "http_get", side_effect=AssertionError("network reached")):
            return (main(["10.1509/jmr.13.0350", "--out-dir", str(temporary / "research" / "studies")]) == 2
                    and main(["10.1509/jmr.13.0350", "--out-dir", str(temporary / "research" / "Opinions")]) == 2
                    and main(["10.1509/jmr.13.0350", "--out-dir", str(temporary / "research" / "documentation")]) == 2
                    and raises(lambda: save_study("10.1509/jmr.13.0350", temporary / "studies"), "research store"))

    results = []
    no_browser = mock.patch.object(module, "_browser_page", side_effect=AssertionError("the self-test started a browser"))
    at_once = mock.patch.object(module, "TRY_AGAIN", 0.0)   # scripts/tests holds the checks of the second try's time
    try:
        no_browser.start()
        at_once.start()
        for code, detail, func in checks:
            for kept in (_core_cache, _s2_cache, _openaire_cache, _paused, _own_services, _down):
                kept.clear()   # no check starts with what another one was told
            try:
                outcome = func()
            except Exception as exc:  # an exception fails only its own check
                outcome, detail = False, "{0} ({1}: {2})".format(detail, type(exc).__name__, exc)
            use_keys(None)  # no check leaves a keys folder behind for the next
            results.append(("skipped" if outcome is None else "passed" if outcome else "failed", code, detail))
    finally:
        at_once.stop()
        no_browser.stop()
        if os.path.commonpath((os.path.realpath(work), os.path.realpath(temporary))) == os.path.realpath(work):
            shutil.rmtree(temporary, ignore_errors=True)
    for status, code, detail in results:
        print("{0:8} {1}: {2}".format(status.upper(), code, detail))
    counts = {name: sum(1 for r in results if r[0] == name) for name in ("passed", "failed", "skipped")}
    print("passed {passed}, failed {failed}, skipped {skipped}".format(**counts))
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
