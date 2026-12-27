# Repository agent files

## Purpose

A project that works across several repositories often has an agent file in each of them, `AGENTS.md` or `CLAUDE.md`, holding rules an agent must follow when it changes that repository's code. Those files sit outside the project, so the harness does not load them. [`agents_files.py`](../../scripts/context_management/agents_files.py) routes each one from the project's routers with a trigger sentence, and, when the owner asks, replaces one route with the file's full text, so the agent reads that repository's rules at every session start while it works there. When the work there is done, the owner asks again and the text collapses back to its route.

This is a workflow with the owner in the loop: the owner asks to expand or collapse, and the agent runs the script and reports what changed. An agent never expands or collapses an entry on its own initiative.

## What the script keeps

Entries live in the routers' Repository Rules section, which follows When Documentation and Code Disagree, the same in `CLAUDE.md`, `AGENTS.md` and a `GEMINI.md` that stands alone; the script writes the routers in one call and creates the section with the first entry. It leaves a `GEMINI.md` that imports `AGENTS.md`, with `@./AGENTS.md` anywhere outside backtick code as Gemini CLI reads it, as it is, because the import brings it the entries. When each agent has [its own context](../routers-and-rules.md#shared-or-separate-contexts), a call can name the `routers` it reads and writes, so one agent's router can hold an entry the others do not have. A route line or marker inside a code block is an example, kept as text and never an entry, and a router whose new section would land in a code block that is never closed is refused with `open_code_block`, both routers unchanged. It needs Python 3.12 or newer and only the standard library, writes only the routers and its two working files beside them, starts no process, uses no network and runs no Git.

Each call holds `.agents-files.lock` from reading the routers to writing them, so two calls never interleave. When replacing the second router fails, the call puts the first back as it read it; when that fails too, or a process stops between the two replacements, the routers can be left apart, and `status` reports that as `routers_agree: false`. A router that links to the other is written through the link, once, and a call that names only one of the two is refused as `router_link`; a router that links to a `GEMINI.md` which imports another router gets no entries, like that file; a router that links anywhere else, or to a file that is missing, is refused as `router_link`, and nothing is written. A call refuses an entry whose route line differs between the routers, rather than writing one router's line into both.

- **Collapsed**, an entry is one route line: ``- pdfcraft rules (`../programs/pdfcraft/AGENTS.md`): Open before reading or changing code in pdfcraft; it holds that repository's agent rules.`` The path is written as code, not as a link, because [validation](../validation.md) keeps router links inside the project, and a repository's agent file usually sits outside it. [The freshness check](freshness.md) still checks the path.
- **Expanded**, the route line is replaced by the file's full text, which opens with a `### <name> rules` heading and a line naming its source and saying not to edit the copy.

### Why the headings move down

The routers are divided into sections at their `##` headings: the routers' shared sections are compared by those headings, and routes are found by them. A `#` or `##` heading inside an expanded file would cut the router into sections of its own. So every heading of the source moves down two levels when it is copied, `#` to `###`, `##` to `####`, and so on to `######`; a heading underlined with `=` or `-` becomes `###` or `####`. Headings at levels three to six never divide a router, so the copy keeps its structure and both harnesses still read it as headings. Lines inside code blocks are copied exactly.

### The markers

The copy sits between two HTML comments, `<!-- agents-file begin {...} -->` and `<!-- agents-file end {"name": ...} -->`. The begin marker holds the source path, the SHA-256 of the source and of the copy, the date it was expanded and the route line that collapsing restores. Claude Code removes HTML comments that stand on their own lines before a router reaches the model ([CLAUDE.md](https://code.claude.com/docs/en/claude-md)), so these markers are for the tooling only; anything an agent must read is ordinary text.

## Calls

A call is one JSON object, sent on stdin or with `--input`; `--schema` lists each call's fields.

```sh
python context/scripts/agents_files.py --project-root . --input call.json
python context/scripts/agents_files.py --schema
```

- `add` takes `name`, `source` and `trigger`, and writes the route line. The trigger is one line starting `Open when` or `Open before`.
- `expand` takes `name` and replaces the route line with the file's full text. A file that itself imports a router, such as a `GEMINI.md` holding `@./AGENTS.md`, is refused with `source_imports_router`, since the copied line would import this project's router; route the imported file instead. One in another folder that imports a file by a relative path, such as `@docs/rules.md`, is refused with `source_imports_file`, since the copied line would look for that file in this project; leave its entry collapsed.
- `collapse` takes `name` and puts the route line back.
- `refresh` takes `name` and copies the source's current text into an expanded entry again.
- `remove` takes `name` and takes a collapsed entry's route line out.
- `status` lists each entry: collapsed or expanded, whether the source exists, and for an expanded entry whether the source changed and whether the copy was edited. It names the routers that hold the entry.

Every call also takes an optional `routers`, a list such as `["GEMINI.md"]`. Without it a call works on every router, and `expand`, `collapse`, `refresh` and `remove` refuse an entry that only some of them hold. While routers hold different entries, `status` gives `routers_agree: false`.

A reply is one JSON object with `ok`; a refusal names its `error`, a `message` and, where there is one, a `fix`.

## Before expanding

Compare the repository's rules with the owner's rules, the universal rules and the task's constraints, and report each conflict to the owner before expanding, so the owner decides which applies, and again before a `refresh`, which copies the source's new text. A repository file may, for example, describe opening pull requests where the owner's rules forbid an agent any Git that changes something. Rules that repeat the owner's are fine.

Expand one repository at a time where you can. Each expanded file is loaded at every session start in both harnesses; context files raise cost without raising success, and models follow fewer of many simultaneous instructions. `expand` warns about each router that already holds another expanded entry and gives the size its expanded entries reach together, but it does not refuse.

## Keeping the copy current

Do not edit the expanded text. Edit the source file, then send `refresh`. `collapse` and `refresh` refuse a copy whose text no longer matches what was copied, so an edit is never lost silently; move the edit into the source, then send the call again with `"discard": true`.

When the source changes after it was expanded, [the freshness check](freshness.md) reports it, and the session-start freshness line names the entry until it is refreshed.

## Related studies

These studies informed this feature's development:

- Thibaud Gloaguen, Niels Mündler-Sasahara, Mark Niklas Müller, Veselin Raychev, and Martin Vechev. 2026. Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents? *arXiv preprint* arXiv:2602.11988. [https://arxiv.org/abs/2602.11988](https://arxiv.org/abs/2602.11988). Context files gave no gain in success and raised cost about 20%; their instructions were followed, but codebase overviews did not help. Python repositories, one run per task. This is why a repository's file stays a route until the owner asks for it, and why one is expanded at a time.
- Daniel Jaroslawicz, Brendan Whiting, Parth Shah, and Karime Maamari. 2025. How Many Instructions Can LLMs Follow at Once? *arXiv preprint* arXiv:2507.11538. [https://arxiv.org/abs/2507.11538](https://arxiv.org/abs/2507.11538). The best of 20 models followed 68% of 500 simultaneous instructions, favoring the earlier ones. One task with one-keyword instructions. This is why the Repository Rules section sits near the top and why expanding several files at once draws a warning.
- Xiaonan Xu and Wenjing Wu. 2026. Stale Instruction Files Override the Code in Coding Agents: A One-Sentence Fix. *arXiv preprint* arXiv:2610.30571. [https://arxiv.org/abs/2610.30571](https://arxiv.org/abs/2610.30571). Agents followed a stale instruction file over the code in 90.1% of conflicting choices. This is why an expanded copy records its source's hash and the freshness check reports a copy whose source changed.
