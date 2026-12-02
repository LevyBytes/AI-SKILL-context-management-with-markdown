# Research store

Open when keeping fetched studies, opinions, loose documentation and transcripts in the project's `research/` store, deciding whether a work is a study, an opinion or documentation, searching the store's summaries before fetching, saving a study or a web page with the study script, gathering a study's own copy and its REFERENCES.json, fetching related studies from OpenAlex, arXiv or CORE within their limits, or writing a folder's summary.

## One store, one folder per work or video

Keep fetched research in one store, `research/` at the context root. Studies from arXiv and similar platforms go in `research/studies/`; published reports and articles that look like a study but fall short of a study's rigor go in `research/opinions/`; loose documentation that is neither, such as a documentation page, guide, fact sheet, specification, product page or other reference page saved on its own, goes in `research/documentation/`; and YouTube transcripts go in `research/YouTube/`. A source fetched once is read from the store after that, so later sessions reuse it without fetching it again and each platform gets fewer requests. Technical documentation the work follows, such as a language's or library's own documentation organized into complete units, goes in `references/` instead, as [Fetching documentation](technical-documentation/fetching-documentation.md) describes.

Make sure version control ignores `research/`. Papers, pages and transcripts are copyrighted by others, and arXiv's [terms of use](https://info.arxiv.org/help/api/tou.html) allow storing and using e-prints for personal use or research, but not serving them from your own servers. Keep store files out of skills, deliverables, commits and published pages, and quote only short passages, with the source and its page, section or timestamp.

Each study, opinion or documentation page has its own folder, `research/<studies, opinions or documentation>/<main subject>/<sub topic>/<name>/`, and each video its own folder, as [Self-improvement research](self-improvement-research.md#saved-layout) shows. Everything fetched for or built from one work or video stays in its folder, and one `SUMMARY_<id>.md` in the folder covers all of its files, such as `SUMMARY_2609.26532.md` or `SUMMARY_10.1509_jmr.13.0350.md`. The summaries make the store quick to search before searching all of its files or the web.

## Study, opinion or documentation

The study script decides the kind from what the work carries, in this order:

1. A work with an arXiv ID is a study.
2. A title that starts with a notice or comment prefix makes an opinion: Book Review, Comment, Commentary, Correction, Corrigendum, Editorial, Erratum, Expression of Concern, Letter, Opinion, Reply, Response or Retraction, followed by `:`.
3. OpenAlex's type: `article`, `review`, `preprint`, `conference-paper`, `book-chapter`, `book` and `dissertation` are studies; `editorial`, `erratum`, `letter`, `peer-review` and `retraction` are opinions; `reference-entry` and `standard` are documentation. For a DOI read from doi.org, the CSL types `article`, `article-journal`, `paper-conference`, `chapter`, `book`, `thesis` and `posted-content` are studies, `article-magazine`, `article-newspaper`, `interview`, `post`, `post-weblog`, `review`, `review-book` and `speech` are opinions, and `entry`, `entry-dictionary`, `entry-encyclopedia` and `standard` are documentation.
4. A web page that declares itself a dated article is an opinion: `og:type` `article`, or a JSON-LD `Article`, `NewsArticle`, `BlogPosting`, `Report` or other news article type, with a publication date. A page that declares itself documentation, with a JSON-LD `TechArticle` or `APIReference`, is documentation. A page that declares a DOI of its own is saved by that DOI instead.

Any other type, such as OpenAlex's `report`, and any page without those markers, stops the script until `--kind study`, `--kind opinion` or `--kind documentation` names the kind after reading the work; the record marks that kind as custom. Sites also mark reference pages, such as fact sheets, as dated articles, so read a dated page before saving it, and give `--kind documentation` when it reports no research or analysis. A stored work keeps its kind; `--kind` with another kind moves its folder to that kind's tree, keeping its field and name.

## Folder names

A work's folder name carries no ID. `<name>` is the work's main title simplified, at most 5 words, true to the work and unlike any other work's folder, such as `valuable-virality`, and the record inside identifies the work and its source. A title of more than 5 words, one without ASCII words, or one whose name another folder already has stops the study script until `--name` gives a name by meaning, and the record keeps that name. `<main subject>/<sub topic>` comes from the work's OpenAlex field and subfield, such as `planetary_sciences/space`, or from a custom field. `<id>`, the work's DOI, arXiv ID, OpenAlex work ID or web page ID, names the files inside. [Research folder names](research-folder-names.md) gives each rule and how OpenAlex's field and subfield names become folders. A stored work keeps its field and name: the record written the first time fixes its folder, and `--name` renames it.

## Save a study, opinion or documentation page

Use [the study script](../scripts/self_improvement/research/studies/study_fetch.py) with a Python 3.9 or newer interpreter you choose on purpose. It needs only the standard library, and network access to arXiv, OpenAlex, Semantic Scholar, OpenAIRE, CORE, the page's site and the sites that hold open copies of studies. `--out-dir` is the store itself, which holds every tree, and `--keys <keys folder>` sends the platforms' API keys from the records the owner stored, as [Research API keys](research-api-keys.md) describes.

```text
python scripts/self_improvement/research/studies/study_fetch.py --out-dir research <arXiv-ID|DOI|OpenAlex-ID|PMC-ID|pmid:N|URL>
python scripts/self_improvement/research/studies/study_fetch.py --out-dir research <DOI> --field <main subject>/<sub topic> --add-file <path>
python scripts/self_improvement/research/studies/study_fetch.py --out-dir research <article-URL> --field <main subject>/<sub topic> --page <saved-page>
python scripts/self_improvement/research/studies/study_fetch.py --out-dir research <page-URL> --field <main subject>/<sub topic> --kind documentation
python scripts/self_improvement/research/studies/study_fetch.py --out-dir research --links <links.json>
```

A PubMed Central or PubMed ID is looked up through OpenAlex. For a DOI that OpenAlex has not indexed, the script reads the record of the DOI's own registration agency through doi.org; that record carries no field, so give `--field`.

A folder holds only the work's one record, the work itself, a study's `REFERENCES.json` and the summary. The record, `<id>.study.json`, `<id>.opinion.json` or `<id>.documentation.json`, holds the work's IDs, title, folder name, field, kind and the basis of each, authors, date, venue, open access status, the study itself in `document`, and every file with its source and SHA-256. What the record needs from OpenAlex, arXiv, doi.org or the page is read into it, and those lookups are not kept as files. The work itself is a study's HTML or PDF, as the next paragraph describes, or a web page saved as `<id>.page.html`. The script also writes the summary's front matter, keeping any body already written. `--page` reads a page saved earlier, for a site that refuses scripted requests or a page already in the project, and the address argument still names the page. `--add-file` copies a file saved elsewhere, such as a publisher's PDF or a report's PDF, into the folder and records where it came from; `--add-file-as <name> <path>` does the same under a name you give, so a generic `paper.pdf` arrives as `<key>.paper.pdf`. `--plan` shows the folder and files without writing anything; it reads the work's records but fetches no copy of the study, and lists the addresses a run would try first.

Each study folder holds the study itself, as HTML when possible and PDF otherwise, and the record names that file in `document`. A file the folder already has, or one that `--add-file` brings, is used first: an HTML file the script accepts, or else the folder's PDF when it holds exactly one. Otherwise the script tries arXiv's HTML version and every location OpenAlex lists, HTML before PDF, then Semantic Scholar's open access PDF, then the copies OpenAIRE lists, and only then the copies that CORE's records of the DOI link to, again HTML before PDF, because CORE allows few requests and answers slowly. These other sources add to the research platforms when finding a study's links; none of them replaces a platform's search. Each address gets 30 seconds. A repository or journal landing page often names its PDF in a `citation_pdf_url` meta tag, as [Google Scholar's indexing guidelines](https://scholar.google.com/intl/en/scholar/inclusion.html#indexing) ask, and when the script refuses that page it tries the PDF after the source's own. A PDF is a file that starts with `%PDF-`. An HTML page is refused when it is JATS XML or another file that is not an HTML page, a bot check or an empty page, and the first copy not refused is saved. Nothing checks that the copy is the study, so read what was saved. The copy found is saved as `<id>.html` or `<id>.pdf` with its address, and a copy the folder holds under another name takes that name. With no copy, the work is still saved, `document` is empty, and `document_search` lists the date and each address tried with what it turned out to be; a later run tries again, and a copy the owner saves from a browser goes in with `--add-file`. `--no-document` skips the search.

Links found elsewhere add to the platforms when it is unclear which platform holds a study, or when none holds a copy: a search engine's results, such as Google Scholar's or Bing's, or the addresses earlier sessions fetched about the study. `--links <file>` takes a JSON object from each work's ID to those addresses, each an address or `{"url": ..., "found_by": ...}`, and saves every work it names, one at a time, after one prefetch of their DOIs and their arXiv records, 50 IDs to an API request. Once arXiv refuses, the works still to come record that refusal without asking arXiv again. A work's links are tried only after every platform has found no copy, in their order and the same way. Each address tried is recorded with what it turned out to be, under its `found_by` label, such as `Bing link`.

A study's `REFERENCES.json` lists its references once: the list its publisher filed with Crossref, in order, each with its DOI and text, plus OpenAlex's ID, title and year for each cited DOI that OpenAlex has; without a Crossref list, the works OpenAlex records as cited; without those, the list under the references heading of the study's own HTML. With none, or when a platform fails, the record's `references_search` gives the date and the reason, and a later save tries again. The script sends its [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/) requests one at a time, a quarter second apart, within the public pool's limit of five requests a second for single records, and sends no contact details.

To save many studies, a script that imports the study script calls its `prefetch(dois)` first, which asks CORE about 25 DOIs in one search, Semantic Scholar about 50 in one request and OpenAIRE about 10 in one request, one request at a time, and keeps the answers; then it saves the studies one at a time.

Requests stay small whatever a platform allows, because these are free services: no request asks for more than 50 items, and requests go one at a time, within each platform's own limits.

No bot check or empty page is saved as a document. A page, whether fetched, given with `--page` or added as an HTML file, stops the script when its title is a bot check's or when it is empty, with no readable text; save it from a browser once it shows the work.

Save one work per run, with a pause of at least 15 seconds between runs, and read the folder the script prints to stderr. Its opening docstring explains each failure, and `--self-test --work <empty folder>` runs its offline checks.

## Search the store first

Before fetching anything, search `research/**/SUMMARY_*.md` for the subject's terms, a DOI, an address or an ID, read the matching summaries, and open the full files only for the matches. Fetch only what the store lacks, and a newer version only when the work needs it.

## Fetch related studies

Whenever a subject has published research, look for related studies on [OpenAlex](https://openalex.org/), [arXiv](https://arxiv.org/) and [CORE](https://core.ac.uk/), and save the ones the work relies on with the study script. Pause between requests to stay inside each platform's limit. YouTube transcripts come from the transcript script, as [Self-improvement research](self-improvement-research.md#fetch-a-transcript) describes.

- OpenAlex indexes scholarly works, their citations and their open access copies, which makes it a good first search for related studies. Without a key it allows 10 requests per second per IP address; a free key allows 30 and ten times the daily budget without a key, which resets at midnight UTC ([authentication](https://help.openalex.org/api/authentication/)). A key belongs to a verified email address, so getting one is the owner's decision; never send the owner's email or other personal details yourself. The study script sends a key from its key record or the `OPENALEX_API_KEY` environment variable, as [Research API keys](research-api-keys.md) describes.
- arXiv holds preprints. Its API allows one request every three seconds over a single connection, across all the machines you control, and its terms forbid getting around that limit ([terms of use](https://info.arxiv.org/help/api/tou.html)). arxiv.org's [robots.txt](https://arxiv.org/robots.txt) asks automated clients to leave 15 seconds between page requests and forbids indiscriminate downloads ([Robots Beware](https://info.arxiv.org/help/robots.html)). The study script sends every request to an arXiv address, arxiv.org, export.arxiv.org or an arXiv DOI on doi.org, whichever source listed it, one at a time: an API request three seconds after the previous arXiv request ends, a page or PDF 15 seconds after the previous one. Once arXiv refuses a request with HTTP 429, 403 or 503, the script sends no further arXiv request in that run, after waiting out a Retry-After of at most 60 seconds once. arXiv states no wait time, so leave hours before one new request, and never fetch the same works from another arXiv address to get around a refusal. A refusal that lasts goes to arXiv through its [contact page](https://info.arxiv.org/help/contact.html), which is the owner's decision. For many papers, use arXiv's [bulk data access](https://info.arxiv.org/help/bulk_data.html) instead.
- CORE gathers open access papers and their full texts from more than 16,000 data providers. The study script searches CORE's records by DOI for the study itself, sending a key from its key record or the `CORE_API_KEY` environment variable, and starts its CORE requests six seconds apart. Without a key, CORE allows 100 tokens a day and at most 10 a minute and serves no full texts; a free registered key raises both, as [Research API keys](research-api-keys.md#free-research-keys) lists ([CORE API v3](https://api.core.ac.uk/docs/v3)). Each response states the limit in its `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Retry-After` headers, and the script's HTTP 429 error names the retry time. CORE's download policy asks for a record's `downloadUrl` first and, when that is blocked, its API's own download, which the script tries only with a key; its website's download and reader pages sit behind a browser check, and harvesting PDFs around the API is not allowed. CORE asks users to cite one of its publications ([CORE API](https://core.ac.uk/services/api)).
- Semantic Scholar indexes scholarly works and links an open access PDF for many of them. The study script asks it for the study's PDF by DOI after OpenAlex's locations, starting its requests 1.1 seconds apart, and sends a key from its key record or the `S2_API_KEY` environment variable in the `x-api-key` header. Callers without a key share 1,000 requests a second among them all and can be refused with HTTP 429 when it is busy, which the script retries three times; a free key allows one request a second across all endpoints ([Semantic Scholar API](https://www.semanticscholar.org/product/api)).
- OpenAIRE is a search engine over the research that repositories and publishers make available, and its Graph API lists each copy of a work with its address and access rights. The study script asks it for the copies of a study's DOI, 10 DOIs per request when saving many, the most one request takes, and tries those copies after Semantic Scholar and before CORE. Each answer states the limit in its `X-RateLimit-Limit` header, 7,200 requests an hour without a token when checked on 2026-11-27, and the script starts its requests 0.6 seconds apart ([Graph API](https://graph.openaire.eu/docs/apis/graph-api/)).

The same study often appears on more than one platform. The study script records its DOI, arXiv and OpenAlex IDs and finds it by any of them, so search by DOI before saving another copy. Keep any API key in a key record the owner stores, as [Research API keys](research-api-keys.md) describes, or in an environment variable the owner sets: never in chat, the store, a context file or a logged command line.

## Write each summary

Write the summary's body after reading the source in full. For a study, opinion or documentation page, the study script writes the front matter from its records and refreshes it on each run, keeping the body; for a video, the agent writes both. The front matter is read without the body, the way a skill's `SKILL.md` front matter is:

```markdown
---
source: "arXiv"
id: "<id>"
doi: "<DOI, or none>"
other_ids: ["arXiv:<arXiv ID>", "OpenAlex:<work ID>"]
title: "<title>"
authors: ["<author>", "<author>"]
published: "YYYY-MM-DD"
venue: "<journal, conference or site>"
url: "<abstract page or article>"
fetched: "YYYY-MM-DD"
license: "<license the source states, or unknown>"
field: "<main subject>/<sub topic>"
kind: "<study, opinion or documentation>"
files: ["<file>", "<file>"]
keywords: ["<term>", "<term>"]
---
```

The body says what the source studies, argues or reports and what it finds, lists the passages the work relies on with their page, section or timestamp, and says how they bear on the project. Keep what the source claims apart from what was checked locally; an opinion's claims rest on the studies it cites, so note those studies and save the ones the work relies on. A video's summary uses `source: YouTube`, the video's ID, its channel in place of the authors, and its upload date.
