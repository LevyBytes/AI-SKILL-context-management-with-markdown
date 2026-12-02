# Organization and naming

Open when grouping fetched documentation into areas, choosing folder and file names, fixing misleading names, settling name collisions or checking name and path limits.

## Group by what the content is

Look at the actual content across the whole folder before grouping it. The source site's navigation, download folders, file names and shared prefixes are clues, not the final grouping. Group content by what it is, using its real subject, the API that owns it and the workflow it serves. Order groups and their routes by the task and what depends on what, never alphabetically. Do not use first letters, ranges of names or arbitrary counts of entries as categories. For example, group a product's references into setup, everyday tasks, automation and troubleshooting, not A to C or names beginning with one letter.

Keep guides and API material easy to find together while making their different purposes clear. Keep exact API owners, letter case, versions, signatures, parameters and return values.

Classify an API by its own behavior and definition. Inherited properties and boilerplate shared with other APIs do not decide its subject: a date formatting helper belongs with text formatting, not with database access, just because both expose the same base methods. Review unclear cases one at a time. Fix the context problems you find, and check related routes for the same mistake, before accepting the change.

## Areas and products

Put each area directly inside `references/`, with its documents directly in the area. Use `references/api-reference/example.md`, never `references/api-reference/references/example.md`. Do not turn an area, such as a scripting API, into a separate product just because it has a router.

When the project documents several products, group each product's documentation at `references/<product>/`, with topic files directly beneath each product area and an `INDEX.md` for its routes. A product area needs no separate entry page or repeated supporting files. Resources that belong with a product, such as its images or sample files, stay inside its area. Keep supporting files that have content when reorganizing.

## Fix the organization before flattening

Check every folder above a file, including repeats that are separated, differ in letter case, or are singular and plural. `references/reference`, `orders/order`, `handlers/handler` and `references/topics/reference` are redundant nesting too. Name an area for its real subject, such as `references/language` for a programming language's definition. Keep each API class with its owner when reorganizing classes. If a redundant layer is left after organizing, merge it while keeping its contents.

If names collide, compare both contents, keep separate subjects separate and update the indexes. Never overwrite the destination, or add a hash or counter to the name to avoid the decision.

## Name files for their content

Name every file for what it actually holds after splitting; there is no fixed limit on its number of words. Prefer `client-to-server-message-lifecycle.md` and `server-to-client-message-lifecycle.md` over two direction folders that hide the same vague name. Use a shared folder when many related topics call for one, without repeating unneeded words in every path below it.

Use `form-submission-actions.md` and `report-scheduling-actions.md` when those are different owners. A file name ends in a word or in an approved code number, an HTTP status code such as `http-error-401.md`; the paths lint flags any other number at the end. Write the number of a member or counter as words, as `channel-one.md` for `channel_1` and `us-east-one.md` for `us-east-1`. Write a date year first, with the month's name and the day as an ordinal word, as `2023-january.md` and `2021-october-twentieth.md`. Put a version, build or product year before the word it describes, as `python-3-10-porting.md`. Never drop a real number from the name.

## Name and path limits

The owner's rules apply to every file and folder under `references/`, including catalogs, binary files and empty folders. These are local writing limits, not Agent Skills requirements.

| Measurement | Target | Hard limit |
| --- | --- | --- |
| Filename, including extension | 48 characters | 64 characters |
| Each folder name | 48 characters | 64 characters |
| Path from the context root | 100 characters | 160 characters |
| Directory levels below the context root | 4 | 4 |

Count Unicode code points, and one slash per path separator. Targets guide choices; only passing a hard limit fails `custom_lint_paths`. Shorten repeated words in the folders above a file after reading the subject. Do not cut names short, add counters, raise limits or require long path modes to hide a failing path. Check the project's real location separately against the system's limit on absolute paths.

Names also stay portable: no `..`, `.git`, control characters, the characters `<>:"|?*`, Windows reserved names, or a trailing space or period, and no two paths that differ only in letter case.

## Record every move

Record every old and new path in the task's work folder. Update Markdown, HTML, fragments, catalogs, images and routes between products. Passing link checks does not show that each subject has the right owner.

Adapted from the skill-drafting skill's `references/authoring/organization-and-naming.md`.
