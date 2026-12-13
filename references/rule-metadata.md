# Rule metadata

Open when writing, reading or checking the metadata block under a rule in the decision record, or deciding a rule's ID, strength, type, tags, edited date, origin or lint, with the reason and source for each.

## The block

Under each rule sits a small YAML block that a tool can read without reading the rest of the record, the way a skill's `SKILL.md` front matter is read before its body ([Agent Skills specification](https://agentskills.io/specification)). It holds what a later session or tool needs to find, filter and trace the rule, and nothing the session log already proves. The `metadata` command of [`scripts/owner-decisions.py`](../scripts/owner-decisions.py) writes the block, so the agent never types an ID, a date or a path; the example shows the generated `id` and `edited` as `null`.

````markdown
- Documents use no em dashes.
  ```yaml
  id: null
  type: prohibition
  tags: [implementation]
  edited: null
  origin: {log: C:/Users/<user>/.claude/projects/<folder>/0f3c9a1e-5b7d.jsonl, line: 812, words: "pls stop putting em dashes"}
  lint: custom_lint_text
  ```
````

## id

The first 12 hexadecimal characters of a SHA-256 hash ([FIPS 180-4](https://csrc.nist.gov/pubs/fips/180-4/upd1/final)). `metadata` computes it once, when the rule is first recorded, from the origin's log file name, its line and the rule's first wording, each on its own line. It is never computed again, so the ID stays the same when the wording, the origin or the document changes, and a waiver, finding or checkpoint that cites it keeps pointing at the same rule.

- A hash, instead of a number counted within each document, makes the ID unique across every project and document, so a tool can find and read a rule wherever its ID appears.
- The wording is part of the input because one message can give several rules, and the wording tells them apart.
- Twelve characters are 48 bits. By the birthday bound, the chance that any two of n IDs match is about n² / 2⁴⁹: about 1 in 5.6 million across 10,000 rules, and 1 in 56,000 across 100,000. A longer ID costs tokens in every citation, and `check` refuses any duplicate among the records it reads, so a match is caught rather than shared.

## strength

Only a rule that is not MUST carries a strength, as `strength: SHOULD`. The words follow [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119), the 1997 definition that Cloudflare's [engineering standards](https://blog.cloudflare.com/engineering-standards-enforcement/) also use: MUST is an absolute requirement, and SHOULD means there may be valid reasons to depart from the rule in particular circumstances, once the full consequences are understood and weighed. [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174) adds that the words carry this meaning only in capitals. Most rules bind, so writing MUST on each would spend tokens on the default; a rule without `strength` is MUST.

## type

What the rule does to an action, one of the three norm types of the W3C [ODRL Information Model 2.2](https://www.w3.org/TR/odrl-model/): a `permission` allows an action, a `prohibition` forbids one and a `duty` requires one. Every rule has exactly one type, so a rule that states norms of more than one type is split into one rule per type, and a rule that states one norm and then repeats it as its own negation is reworded to state it once. A condition, such as "unless the owner asks", limits when a rule applies and does not give it a second type. The type also says where a rule can be enforced: a prohibition on a tool action can be refused before the action runs, a duty on written output can be a lint, and the rest are given to the agent to follow.

## tags

One or more of `design`, `implementation` and `runtime`, the stages of the software development life cycle that Cloudflare plans to mark its standards with, so agents can pick out the statements they need ([engineering standards](https://blog.cloudflare.com/engineering-standards-enforcement/)). A rule for every stage lists all three, and a review of a design specification loads only the `design` rules.

- `design`: what gets built and its shape, such as specifications, schemas, interfaces and file layouts.
- `implementation`: making the change, such as writing code, documents and scripts.
- `runtime`: how the agent and the project's programs behave while they run, such as commands, processes, windows and settings.

## edited

The local date of the rule's last change, to its wording or its metadata. When the wording changes, the origin moves to the message that changed it, so `edited` and the origin usually agree; a metadata change, such as a new tag, changes only `edited`. The script writes the date, so the agent never types one.

## origin

The one message the rule came from: `log`, the session log's path and file name; `line`, the line of the message, counting from 1; and `words`, the first few words of the message exactly as typed, typos included. [Where the messages are](owner-decisions.md#where-the-messages-are) says which records count as the owner's messages.

- One message, not a list: when the owner says a rule again, its origin stays; when the owner changes it, the origin moves to the message that changed it. A list of every message would grow with each repeat and become unmanageable.
- No approval field: the lines around the origin show, when the owner asks for a quick look, whether the owner made the rule, approved wording the agent drafted, or whether the agent stretched the owner's words or made the rule without direction. A field would only repeat the agent's claim; the log is the evidence.
- `words`: a [session log copy](session-log-copies.md) starts at its first run, so its line numbers can differ from the original log's. When the original is gone, the words find the message in the copy.
- The script finds the harness's session folder from the environment, as [Where the messages are](owner-decisions.md#where-the-messages-are) describes, and writes the full path, so the agent never types one. When neither the log nor a copy holds the message, `log` is `not on disk`, `line` is left out and `words` stays. Never guess a line.

## lint

The `custom_lint_<subject>` lint that checks the rule, or `none` when no program can check it. Anything a program can check runs as a lint, which reports a problem in milliseconds, the way Cloudflare's linter packages cover the standards that can be checked mechanically ([engineering standards](https://blog.cloudflare.com/engineering-standards-enforcement/)). Each lint covers one subject, so its name says what it checks. The rules marked `lint: none` are the ones a review reads.

## Related studies

These studies informed this feature's development:

- Arshan Dabirsiaghi. 2026. Compaction Laundering: Provenance Destruction in Context-Compacting Coding Agents. *arXiv preprint* arXiv:2610.29869. [https://arxiv.org/abs/2610.29869](https://arxiv.org/abs/2610.29869). A code check of claims attributed to the user against the real user turns caught 77% of forged approvals, while a prompt rule left at least 60%. Small samples for execution. This is why `origin` cites the one message a rule came from, so a check can find it.
- Reshabh K Sharma. 2026. ContextCov: Deriving and Enforcing Executable Constraints from Agent Instruction Files. *arXiv preprint* arXiv:2603.00822. [https://arxiv.org/abs/2603.00822](https://arxiv.org/abs/2603.00822). Rules compiled into checks gave 88.3% compliant patches, against 67.0% with the instruction file in context and 50.3% with a second model reviewing. One model, 300 Python tasks. This is why each rule names the `lint` that checks it.
- Shiyang Chen. 2026. Governance Decay: How Context Compaction Silently Erases Safety Constraints in Long-Horizon LLM Agents. *arXiv preprint* arXiv:2606.22528. [https://arxiv.org/abs/2606.22528](https://arxiv.org/abs/2606.22528). Soft organizational policies decayed 50 points after compaction against 6 for hard safety norms, and rules sent again after every compaction brought violations to 0%. Simulated tools. This is why the `runtime` tag marks the rules the hooks send again.
- Junyu Guo, Yuchen Fang, Shangding Gu, Costas Spanos, James Demmel, and Javad Lavaei. 2026. When Context Changes: Understanding Update Failures in LLMs. *arXiv preprint* arXiv:2609.38866. [https://arxiv.org/abs/2609.38866](https://arxiv.org/abs/2609.38866). With an old value mentioned again near the question, models returned it 75.5% to 94.5% of the time. Constructed dialogues and logs. This is why a rule keeps one origin and the date it last changed, not a history.
- Guangzong Cai, Ruiyin Li, Peng Liang, Zengyang Li, and Mojtaba Shahin. 2026. Rule Taxonomy and Evolution in AI IDEs: A Mining and Survey Study. *arXiv preprint* arXiv:2606.12231. [https://arxiv.org/abs/2606.12231](https://arxiv.org/abs/2606.12231). In 83 projects, rules grew mostly by addition, and 68.75% of corrections added a new negative rule; for 160 rules a script could check, compliance rose from 49.14% to 72.13% after an update. The rise is over time, not shown to be caused by the rule, and one model judged it. This is why a rule records the lint that checks it and tags for when it applies.
