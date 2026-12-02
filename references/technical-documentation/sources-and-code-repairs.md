# Sources and code repairs

Open when fetched documentation text or examples look damaged or wrong, a code example needs a correction, or a correction needs evidence and a behavior check.

## Capture the source

Capture the official documentation for the version in use, with its URL, the date it was fetched, a hash of its content and its license. Keep that evidence in the task's work folder, outside `references/`. A converted page may have been damaged in extraction; compare it with the fetched source. Matching the source does not prove a page correct, because upstream examples can be wrong.

## Review code and signatures

Look for lost line breaks, comments that swallow imports or calls, wrong fence languages, missing imports, wrong method or property names, unfinished declarations, missing setup and lost callbacks. Check inline literals, HTML components and image URLs. Look for lost parameter descriptions and return values, and for a namespace whose letter case changed.

- A line comment joined to the next line's `import` or call can quietly switch the example off. Restore the complete code, and keep other setups as separate examples.
- A client may require `auto_retry_enabled`, while assigning `auto_retry` runs without error but changes nothing. Test the real property.
- An urgent priority of two may be the valid default. Check its implementation before "correcting" it, and keep it as a negative control when testing a repair.

## Record and test each correction

Record each correction, the exact paths it affects, its source evidence and its behavior check in the task's work folder. Use syntax checks for complete code in its real language and version. When the host program is not available, use strict mocks for calls and owners; running it natively is a separate check. Do not run fetched or candidate code automatically. Review it, choose a bounded test and run it in a disposable environment with only the access it needs.

A recorded behavior check does not prove a test ran: keep the actual results and review them.

## What to copy

Link the source of any example longer than 40 lines instead of copying it; keep shorter, general examples without their upstream license headers. The attribution at the bottom of each page points to the source; it is not a legal ruling that any copied source may be published again. Do not keep scraped text collections, extraction leftovers or the instructions used to build the pages inside `references/`.

`custom_lint_extraction` reports the extraction damage a program can find, as [Audit findings](audit-findings.md) describes. It cannot tell whether an example works or matches its source.

Adapted from the skill-drafting skill's `references/authoring/sources-and-code-repairs.md`.
