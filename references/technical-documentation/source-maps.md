# Source maps

Open when a change to the `references/` folder splits, merges, rewrites or removes source files, and every source file and line needs a recorded decision.

## One decision per source file

Every input file the change replaces, moves or removes gets one decision: preserve, rewrite or exclude. An input file with no decision stays as it is. Preserve requires one output with the same bytes, which may have a new name. Exclude has no output and needs a specific reason. Rewrite lists every resulting file, a reason and the source line ranges that were reviewed, and the ranges must cover every line of the source exactly once, including the preamble.

Every output must come from a source, or have a stated reason for being created. Record every changed, created and removed path in the task's work folder as one change, with its SHA-256 before and after and a diff. Files that did not change need no entry.

## Protected code

When code is kept, compare the code blocks of the whole rewrite before and after as a set that allows repeats. A block may move between files that were split from one page, but an added or removed block fails the comparison. Raw source files are protected as complete text. When code is repaired, list the paths of the evidence and the exact result of the behavior check, or an honest reason it was not run.

## What a map proves

Covering every line proves the decisions cover the source, not that a paraphrase kept its meaning. Review each output against its source, including identifiers, API owners, tables and prerequisites. Explain each deletion; an exclude decision is not approval by itself.

Binary files are kept exactly, or excluded after review with a replacement supplied separately. Keep a source's license and notice files exactly, unless the owner separately approves a change.

Keep the requirements, source evidence, decisions, source maps and the changed files' bytes from before and after in the task's work folder, never inside `references/`. Removed pages are [recycled](../recycling.md) with their SHA-256.

Adapted from the skill-drafting skill's `references/verification/source-maps-and-preservation.md`.
