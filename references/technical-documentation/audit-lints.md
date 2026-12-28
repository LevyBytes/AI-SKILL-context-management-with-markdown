# Audit lints

Open when running the reference quality audit on a project's `references/` folder through its lints, judging how sure a finding is, choosing the order of repairs, or reviewing a sample of findings.

## The audit and its lints

The audit finds junk pages, routes that lead nowhere useful and wasted reference tokens. It runs skill-drafting's own detectors, copied byte for byte into `scripts/reference_lints/drafting/`, over the folder, with the project's router taking the place of a skill's `SKILL.md` as the place where routes start. Each finding names the step of the pipeline that let the junk through, and each step reports through one lint:

| Step | Lint |
| --- | --- |
| Extraction | `custom_lint_extraction` |
| Splitting | `custom_lint_units` |
| Rewording | `custom_lint_wording` |
| Naming | `custom_lint_paths` |
| Routing | `custom_lint_routes` |

```text
python scripts/reference_lints/custom_lint_extraction.py --project-root <context root>
python scripts/reference_lints/custom_lint_wording.py --project-root <context root>
```

The other lints add their step's audit findings to their structural ones, as [Structural lints](structural-lints.md) describes, and `references_core.py` runs every lint at once. `--report <file>`, kept outside the folder, saves every finding with its location and detail. A finding in the project's router is labeled `(project router)`. The run also prints the route depth: the longest chain of routes from the project's router to a page, how many pages sit more than four steps deep, and how many are not routed at all. More than four steps means several router reads before an answer.

## How sure a finding is

- definite: certain by rule. Fix it.
- likely: almost always waste. Confirm it against the page, then fix it.
- review: a pattern worth a look. It may be fine.

A lint fails on definite and likely findings, and lists review findings without failing. Stubs and micro pages are review only, and are left out of the totals of dead ends and routes to junk, because short prose can hold complete facts or instructions. Confirm such a page against its source, and keep its useful content, before merging it. Repeated destinations whose routes serve different purposes are review only; repeated route text that is the same word for word stays definite. A changelog or a list of released APIs is mostly links without being a router, so on a page that is not the project's router, an `INDEX.md`, a `reference-index.md` or a `README.md`, is not a catalog and has no "Open when" trigger on the line of its link, `duplicate_route`, `duplicate_trigger` and `trigger_restates_title` are review only. No page is safe to remove just because a pattern flagged it.

## Order of repairs

Fix confirmed dead ends first, then redundant routing, fragmentation, naming and wording. [Recycle](../recycling.md) removed files with their SHA-256. Run the lints again after each kind of repair, look at new findings, and check every local link and catalog target affected. A falling count alone does not show that content was kept.

List the whole set of pages and routes first. Check every finding that a program can check, and every affected route, on your own; do not use the detector's own helpers as the check. Record every disagreement and every case whose meaning is still open. Full agreement on structure does not prove meaning or completeness.

## Sampled review

For an extra review, fix the set of findings, the random seed and the selection before any repair. Use at least thirty random findings for each code found, or all of them when there are fewer, plus separate sets of pages and routers that were not flagged: a review in layers, with a simple random sample inside each layer. Thirty is a minimum for coverage, not a promise of accuracy. Cases used to improve a detector become development evidence; an accuracy estimate needs fresh judgments held back for that, and a stated confidence model. Report the sampled and the complete totals separately.

Report definite, likely and review counts separately, including harmless findings and cases still unclear. Token estimates divide characters by four; they are not counts from a tokenizer. The audit cannot prove the meaning of a source, that facts were kept, that examples work or that a short page is complete. A clean report also does not show that a link leads to the right page, or that a page names the right owner of a method; those checks need the source. After the rule based repairs, review the meaning against the original source evidence.

## Defects worth a regression case

When a lint misses a defect or reports one wrongly, keep the failing input, the repaired output and the expected finding with the task's evidence, and report the case to the skill-drafting skill, where the detectors are maintained. Defects these checks exist to catch include:

- flattened comments, where lost line breaks hide imports or calls;
- nested collections, organized first and then checked for repeated folder names and nested references, with negative controls for words such as `status` and `news`;
- shared names, where an implementation excerpt and an API signature use the same names;
- dynamic properties, where strict property mocks catch a wrong setting and keep a valid default;
- faithfulness to the source: preambles, API owners, complete declarations and tables, hidden literals, broken fences and missing image targets.

Adapted from the skill-drafting skill's `references/verification/reference-quality.md` and `references/evaluation/regression-and-behavior.md`.
