# Fetching documentation

Open when the work needs documentation for a programming language, library, tool, protocol or file format the project uses: deciding to fetch it, choosing where it goes, finding what is already kept, fetching the version in use and keeping it current.

## Why keep it

Documentation kept next to the work is read the same way every time. Later sessions open the page instead of fetching it again or answering from memory, which may describe another version, and each documentation site gets fewer requests. Fetch it whenever the work depends on a language, library, tool or format and its documentation can be fetched.

## Where it goes

- Documentation that only this project needs goes in `references/<language or content name>/` at the context root, such as `references/python/` or `references/openvmm/`. Name the folder for what it actually covers, as [Organization and naming](organization-and-naming.md) describes.
- Documentation that any project using the subject would need goes in the references of the skill that covers that subject, so every project that installs the skill gets it. A skill is outside the project's own context, so present the exact change with its evidence and wait for the owner's approval before changing the skill. When the skill-drafting skill is installed, follow its staging, checking and deployment steps; its `verify` and `quality` commands check a skill's references the way the [structural lints](structural-lints.md) and [audit lints](audit-lints.md) check a project's.
- Studies, talks and transcripts go in the [research store](../research-store.md) instead. `references/` holds the documentation the work follows; `$RESEARCH/` holds what the project learns from.

The project's router routes to `references/INDEX.md` once, from Document Triggers, and that index routes to each area, as [Routes and catalogs](routes-and-catalogs.md) describes. The project's own context documents stay where [Context management](../context-management.md) puts them; `references/` holds outside documentation only.

## Scope and approval

Read the owner's current request and settled decisions before choosing what to fetch or reorganize. Reuse questions already answered, and ask only for missing information that changes the result. Do not widen the scope quietly, invent approval steps or treat a generated plan as approval.

Write the requirements down once in the task's work folder: what the documentation is for, which versions and sources it covers, their licenses, the conventions agreed on, the paths it may change and where the owner reviews it. Keep the task's checkpoint separate from that record.

The public [Agent Skills specification](https://agentskills.io/specification) defines a skill's portable frontmatter and file layout. It does not require the limit of 100 lines, `topics.json`, the routing rules or the review steps these pages describe; those come from the owner's skill-drafting rules and apply here because the owner decided they should. The owner may change those rules. Record the change before adapting the lints, and do not loosen a check just because an output fails it. No generated requirements file or checksum outranks a later decision the owner states.

Describe success in terms anyone can check: the right page is found from its route, the task it serves is done correctly, the source's examples and signatures stay intact, names read clearly, and nothing is published that should not be. List the checks before writing pages, and add any repair tasks before making those edits. Never let model memory, an outdated page or a template override the owner's instructions or the fetched source.

## Look before fetching

Read `references/INDEX.md` and search `references/topics.json` for the subject, its API names and its version, then open only the matching pages. Fetch only what is missing, or a version the project now uses that the kept pages do not cover.

## Fetch the version in use

Fetch the official documentation for the version the project uses, as its manifest, lockfile, toolchain file or installed tool reports it. Documentation for another version can describe calls, options and defaults that the project's version does not have.

- Save each raw fetch in the task's work folder, with its URL, the date it was fetched, its SHA-256 and the license the site states. The raw fetch is evidence and stays out of `references/`, which holds only the finished pages.
- Follow the site's published terms and rate limits, pause between requests, and send no personal details, as the [research store](../research-store.md) describes for research platforms.
- When the site offers the documentation's own download or source, such as a documentation repository or an offline bundle, use it instead of scraping rendered pages.

## Make it fit

Keep the upstream wording and code blocks word for word, then divide the material into topic documents of at most 100 lines, along complete units, as [Complete units](complete-units.md) describes. Each document carries its attribution at its own bottom: the source URL, the version, the date fetched and the license. Check fetched text and examples for damage as [Sources and code repairs](sources-and-code-repairs.md) describes, and account for every source file as [Source maps](source-maps.md) describes.

## Keep it current

When the project moves to a new version, fetch that version's documentation, compare it with the kept pages and replace the pages that changed. [Recycle](../recycling.md) the replaced pages with their SHA-256, update every route, index and catalog entry that named them in the same change, and run the lints again.

Scope and approval are adapted from the skill-drafting skill's `references/authoring/requirements-and-authority.md`.
