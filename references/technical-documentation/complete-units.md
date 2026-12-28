# Complete units

Open when splitting or merging documentation pages under the limit of 100 lines, deciding where a page starts and ends, or keeping signatures, examples and tables with what they describe.

## The limit

Count physical lines, including blank lines, headings, fences, tables, metadata and navigation. The limit is 100, because an agent can stop reading a long file partway and reads a short one whole. Report the longest file separately; a page of 97 lines is a measurement, not a new limit. Do not flatten code, or pack unrelated material onto long lines. When a page would pass the limit, split it by subject into pages that each stand on their own; never cut prose it needs.

## Find complete units

Use the parser's source positions to find complete units, then read them in context. Keep imports, preambles, setup, callbacks, signatures, parameter descriptions, return values and the examples that depend on them together. Avoid pieces that hold only a heading, and tables cut off from their subject. Do not mistake a heading inside a fence for the start of a new document.

A complete example of 140 lines cannot fit by simple splitting. Either rebuild it as linked modules that each work on their own, with their dependencies stated, or report the exact conflict. Do not cut it short, quietly summarize protected code or invent continuation files.

Decide the units and where they end yourself, from the content; never let a byte count or the next heading choose a split.

## Landings and promises

When a topic has one complete overview and no branches or supporting files, put that content directly at the topic's landing page. Do not add an index and a catalog just to route to that overview. Keep the catalog's readers and keywords in the page that routes there.

Follow each incoming promise to its answer: a route that promises a guide must lead to a page that teaches the task, or straight to useful guide sections. The repository's history alone cannot do that. A page that tells readers how to navigate a guide must link the destinations it names. A changelog must give real entries or links to them; a description of changes, or a question about them, is no answer. For a larger reorganization, write explicit topic indexes and area catalogs; do not shrink a catalog just to hide a structure that is too large.

## Keep meaning and code

Keep the meaning of the prose and the exact technical identifiers. A deliberate rewrite of prose needs a review of its line ranges and an explanation. Kept code is compared separately as the parsed text of each code block, language labels included; full source files are compared as exact text. This protects the examples, not the meaning of the prose or every inline literal; review those separately.

Tables belong to the API or procedure they describe. Link the context explicitly when a complete table stands on its own. A valid Markdown table can still describe the wrong owner. Tell short code fragments that illustrate an idea apart from examples meant to run; never claim every fragment compiles.

`custom_lint_units` checks the limit, encoding, closed fences and pages with only headings, and reports the audit's splitting findings, as [Structural lints](structural-lints.md) and [Audit findings](audit-findings.md) describe. It cannot judge whether a split keeps a unit whole; read the pages.

Adapted from the skill-drafting skill's `references/authoring/coherent-reference-units.md`.
