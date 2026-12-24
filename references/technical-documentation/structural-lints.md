# Structural lints

Open when running the path, unit, route and catalog lints on a project's `references/` folder, reading their findings, waiving a reviewed finding, or checking the checkers copied from skill-drafting for drift.

## Running them

The lints live in `scripts/reference_lints/`, beside [`references_core.py`](../../scripts/reference_lints/references_core.py), which runs them. They need Python 3.12 or newer and markdown-it-py, the one package outside the standard library, as the `requirements.txt` beside them says. Run each by path with the project's interpreter:

```text
python scripts/reference_lints/custom_lint_paths.py --project-root <context root>
python scripts/reference_lints/custom_lint_units.py --project-root <context root>
python scripts/reference_lints/custom_lint_routes.py --project-root <context root>
python scripts/reference_lints/custom_lint_catalog.py --project-root <context root>
python scripts/reference_lints/references_core.py --project-root <context root>
```

The last command runs every lint at once, including the [audit lints](audit-lints.md). `--references <folder>` names a folder other than `references`, `--report <file>` writes every finding as JSON, and `--dispositions <file>` applies reviewed waivers; keep both files outside the references folder. Each lint prints its failing findings, then its review findings and warnings, then a summary line. It exits with status 0 when nothing fails, 1 when something fails, and 2 when it refuses the input, such as a missing folder, a junction or symbolic link inside it, or a missing dependency. The lints only read; they never change a page.

## What each lint checks

- `custom_lint_paths`: every file and folder name and path against the [name and path limits](organization-and-naming.md#name-and-path-limits); portable names; a folder name repeated further down the path, exactly or as a singular or plural, next to it or further apart, empty folders included; two paths, two spellings of a folder, or a file and a folder that differ only in letter case; and names that end in a counter, a part number or a hash, such as `-2.md`, unless the number is an approved code number, an HTTP status code from IANA's registry, as in `http-error-401.md`. Regular English plurals and a list of irregular nouns are compared across whole folder names; added words still count, so `integer-input` differs from `input`. Other languages and the plurals of special fields still need review.
- `custom_lint_units`: the limit of 100 lines on every text file, UTF-8 with LF and no byte order mark, fences that close, custom HTML tags a renderer would not show, and pages with headings but no content.
- `custom_lint_routes`: repeated route sentences and targets, routes that do not render on their own line, local links and heading anchors that lead somewhere, `references/INDEX.md` present, or in a skill without one, `SKILL.md` routing the folder; every page reachable from that router; and no index link to a page that picks a reference language.
- `custom_lint_catalog`: each catalog's schema, sentences, keywords and targets, repeated summaries or files, and the language selector entry when the folder has one, as [Routes and catalogs](routes-and-catalogs.md#catalog) describes.

A link to an existing project document outside `references/`, such as `context/FEATURES.md`, resolves; a link to a missing file fails wherever it points.

## How routes are compared

A route line holds an "Open when" sentence and at least one local link. Sentences are compared with spacing evened out and the final punctuation dropped; letter case still counts, because options such as `-b` and `-B` differ. The text before a route's link is its sentence unless the link finishes the sentence, as in `Open when checking [Database tokens](tokens.md).` One line that links several files is one route, and fenced examples are ignored. When the repeated lines link sections of one page, the finding says to keep one route to the page and list each section link as a nested item under it.

`route_line_rendering` reports three layouts: anchor tags before the list marker, which render as plain text with a visible hyphen (write `- <a id="x"></a> [Page](page.md)` instead); a route that continues the previous line's paragraph or list item; and a route followed by a text line that is not a list item or the start of a block, so that text renders on the route's line. Lines that hold only anchor tags are skipped when finding the lines around a route, and nested section links pass.

## Waivers

Only `suspect_ordinal_or_hash_name` and `unrendered_component_or_literal` can be waived, because a real identifier or an intended HTML example can look like either. A waiver file is a JSON list of entries with `path`, `code`, `sha256` and `reason`; the SHA-256 ties each waiver to the file's current bytes, so changing the file needs a new review. A waiver that is stale, matches nothing or targets a hard requirement stops the run, and the accepted waivers are counted in the output. Examples that look like HTML may need escaping or inline code, not a waiver.

## Drift from skill-drafting

The checkers in `scripts/reference_lints/drafting/` are copied byte for byte from the skill-drafting skill. `SOURCES.json` records each copy's SHA-256 and the skill-drafting file it came from, and also the skill-drafting files that these pages and `references_core.py` were adapted from. `references_core.py --drift` reports a copy that changed here; adding `--skill-drafting <skill-drafting root>` also reports each upstream file whose SHA-256 changed. Copy a changed checker again and record its new SHA-256; review an adapted page against its changed source before recording the new value.

`references_core.py --self-test --work <folder>` runs offline samples for every lint, the waivers, outside links, the command line, refused links and the drift check.

## What they cannot prove

The lints cannot show that grouping makes sense, that API owners are right, that a paraphrase is faithful, that reuse is lawful or that examples work. A passing run is not a review. Review the grouping separately: look at each page's subject, API owner and workflow, reject alphabetical, name range and count based groups, and check that the order of routes follows the task.

Adapted from the skill-drafting skill's `references/verification/structural-checks.md`.
