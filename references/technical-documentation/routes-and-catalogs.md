# Routes and catalogs

Open when writing the `references/` folder's routers, area indexes and `topics.json` catalog, or routing to the folder from the project's router.

## Routers

The project's router routes to `references/INDEX.md` once, from Document Triggers, the way a skill's `SKILL.md` Context Router routes into its references. `references/INDEX.md` routes to each area, each area's `INDEX.md` routes to its topic documents, and a category folder inside an area can have its own `INDEX.md`. Every page under `references/` can be reached through these routes; `custom_lint_routes` reports any page no route leads to.

Each route is a list item: an "Open when ..." sentence that says what its target answers, then the link, such as `- Open when reading or writing TOML files. [TOML](toml.md)`. Write each route's sentence from what its target actually holds. When a page and a folder share a subject, read both: the page's sentence names what the page explains, and the folder index's sentence names the topics the folder holds.

Within one routing file, each route has its own sentence and its own target file, so link each file once per routing file. When several sections of one page each need a link, route the page once with a sentence that names those sections, and list each section's link, with its anchor, as a nested item under that route. Never drop section links to remove a repeat.

Write routes as list items, so each renders on its own line. Put any anchor tags after the list marker, never before it, and give text that follows a route its own nested item or a blank line. GitHub and other CommonMark renderers join consecutive text lines into one paragraph, so a route that continues the previous line, or a line of text right after a route, renders on the route's line.

Group routes by what their content is in every index: subject and workflow routes in task order, never alphabetical groups or ranges of names. When a group passes 100 lines, divide it by meaning and keep every destination. Do not split it into fixed or numbered batches.

## Catalog

Markdown routes must work for readers that never open the catalog. A catalog is a convention of this library that travels with it, not a discovery standard of Agent Skills. Include only material present in the folder. Every summary is an "Open when ..." sentence, with a meaningful topic name and an exact file path.

`references/topics.json` records `schema_version` 1 and a `topics` list that is not empty; each topic has `topic`, `summary` and `file` strings and a `keywords` list of strings. Paths are written from the context root, such as `references/python/typing.md`. An optional `owner` field names the folder that paths start from: `.` for the context root, or the area itself for a catalog that covers one area, which never reaches outside its area. Each file must lead to exactly one existing file. Markdown and HTML links are resolved from the file that holds them; never compare bare file names. Within a catalog, no two topics share a summary or a file.

## No language selector

A references folder has no page that picks a reference language: no `languages.md` that chooses one, and no catalog entry or index link for one. The lints refuse each of them. A page about a tool's own languages is ordinary content.

`custom_lint_routes` and `custom_lint_catalog` check these rules, as [Structural lints](structural-lints.md) describes.

Adapted from the skill-drafting skill's `references/authoring/catalogs.md` and the Context Router rule in `references/authoring/frontmatter-and-entrypoint.md`.
