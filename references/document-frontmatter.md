# Document frontmatter

## Fields

Start each Markdown document that shapes the project with YAML frontmatter. Its fields describe that document and what it covers.

```yaml
---
Document Type: "project-brief"
description: "Open when checking the project's purpose, scope, workspace roots or provider access."
last_modified: "YYYY-MM-DDTHH:MM:SSZ"
---
```

- `Document Type` tells tools what the document is for. Setup uses `router`, `project-brief`, `owner-decisions` and `checkpoint`. The [main document](context-management.md#main-documents) scripts write `definitions`, `universal`, `features`, `blockers`, `gotcha`, `debrief` or `vulnerabilities` on every document they keep, main documents and breakouts alike, and each main document's lint finds its documents by that type.
  - All of them except the definition and universal rule documents add `path`, the project's folder, `.` for the home project.
  - Each level adds only the fields that apply to it: `project` on a project's documents, `topic` on a topic document and `subtopic` below it, as [the features manual](context_management/features-hand-edits.md#by-hand) shows.
  - Each also starts with its `hash` and ends with its count of entries.

  For any other project document, choose a Document Type that names what it is for.
- `description` is a string of 1 to 1023 characters that says what the document covers and when to use it. Put it in double quotes when it holds punctuation such as a colon followed by a space.
- `last_modified` is when the document was saved, in UTC, to the second. Setup and the updater write the real value in the format above. Each document gets its own, including each harness's router and checkpoint.

These fields are YAML strings of one line. A rule's `edited` and `origin` fields stay in that rule's own [metadata block](rule-metadata.md).

## Add or refresh a header

Setup writes the header of each context document it creates. The main document scripts keep their own documents' headers, including `last_modified`, the count and the hash; change such a description with the script's `frontmatter` call. For a generated router, change the source through the workflow that generates it, then refresh the header that workflow writes.

Run the skill's [frontmatter.py](../scripts/document_metadata/frontmatter.py) with Python 3.12 or newer; the routers give the full command. The examples run from the project's folder, with `<skill>` standing for the skill's folder. The first command shows what adding a header to an existing document would do; add `--apply` once the plan is right. The second refreshes an existing header with its current Document Type and description; `--document` can be repeated. The third refreshes every Markdown document in the project whose header already holds all three fields, without following a link or junction, so a linked skill's documents are left alone. The fourth checks the headers of the named documents.

```text
python <skill>/scripts/document_metadata/frontmatter.py --project-root . --document PROJECT_BRIEF.md --document-type project-brief --description "Open when checking the project's purpose, scope, workspace roots or provider access."
python <skill>/scripts/document_metadata/frontmatter.py --project-root . --document PROJECT_BRIEF.md --apply
python <skill>/scripts/document_metadata/frontmatter.py --project-root . --all --apply
python <skill>/scripts/document_metadata/custom_lint_frontmatter.py --project-root . PROJECT_BRIEF.md AGENTS.md
```

The updater takes the time from the saved file's modification time, and a refresh keeps that file time, so running the command again leaves the bytes unchanged. It keeps the document's body and any other header fields, and it changes only the documents it is given or, with `--all`, the ones that already have a full header.

## Checking setup and existing documents

Both setup manifest templates set `context.document_frontmatter` to `true`, so the setup validator checks every declared Markdown document that shapes the project and the Document Type of each known kind. An existing project can turn the check on once its documents have headers. The standalone lint checks the fields of the documents named to it and exits with status 1 when it finds a problem. Both check the format of the time. A checkout can give a file a new modification time, so refresh the field whenever the document is edited.

`frontmatter.py --self-test --work <empty folder>`, run with the project's interpreter, checks the 1023 and 1024 character limits, that the body and the file time are kept, that a refresh can be repeated, that `--all` refreshes only documents with a full header and never one behind a link, and that the lint only reads.

## Related studies

These studies informed this feature's development:

- Dylan Zhang, Yanshan Lin, Zhengkun Wu, Yihang Sun, Bingxuan Li, Dianqi Li, and Hao Peng. 2026. Useful Memories Become Faulty When Continuously Updated by LLMs. *arXiv preprint* arXiv:2605.12978. [https://arxiv.org/abs/2605.12978](https://arxiv.org/abs/2605.12978). Accuracy was 43.2% when memory was rewritten in place and 64.0% when entries were added and deleted but never rewritten. Benchmarks of agent memory. This is why a document's hash shows a change made outside its script, for the next call to record.
- Hanxiang Chao, Yihan Bai, Rui Sheng, Tianle Li, and Yushi Sun. 2026. STALE: Can LLM Agents Know When Their Memories Are No Longer Valid? *arXiv preprint* arXiv:2605.06527. [https://arxiv.org/abs/2605.06527](https://arxiv.org/abs/2605.06527). Deciding at write time whether an older memory stays current raised one system from 8.7% to 68.0%. Synthetic scenarios and a model judge. This is why the time of the last change is written with every change.
