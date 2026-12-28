# Audit findings

Open when an audit finding from a reference lint needs explaining: what it means, what it leaves out and how it is usually repaired, with the findings listed by pipeline step, how pages and routes are classed, and the routing findings.

## Findings by step

Each step reports through one lint, as [Audit lints](audit-lints.md) describes. [Extraction findings](extraction-findings.md) explains the extraction detectors one at a time.

| Step | Findings | Usual repair |
| --- | --- | --- |
| Extraction | `table_structure_damage`, `orphan_table_fragment`, `malformed_external_url`, `numbered_step_gap`, `suspicious_code_literal`, `detached_shell_option`, `shell_slash_comment`, `python_keyword_parentheses`, `promised_code_missing`, `unresolved_bracket`, `catch_all_external_url` | Restore the tables, URL paths, link targets, procedure steps, examples, code literals, shell continuations, comments or keyword syntax the source shows; keep valid examples and excerpts cut short on purpose. |
| Extraction | `site_chrome`, `encoding_damage`, `broken_markup`, `unlinked_related_list`, `caption_residue`, `glued_sentences`, `glued_code`, `flattened_list`, `doc_tag_residue`, `navigation_footer`, `empty_code_block`, `promised_link_missing`, `source_navigation`, `comment_contains_code`, `section_numbers` | Remove what is left of the website's interface. Restore characters, lists, markup and the edges of code from the source. Keep return links that help the reader, and source citations. |
| Splitting | `chrome_only_page`, `heading_only_page`, `redirect_page`, `stub_page`, `micro_page`, `small_table_page`, `resource_only_page`, `single_page_folder`, `fragmented_folder`, `page_folder_pair`, `duplicate_heading`, `multiple_titles`, `empty_section` | Keep the useful text before retiring an empty or redundant page. Remove empty headings. Get the owner's decision on structure before merging pages about technical members, such as properties. Pages of resources only and pages with a small table need review, not automatic removal. |
| Rewording | `em_dash`, `repeated_paragraph`, `boilerplate_line` | Use ordinary punctuation. Before merging repeated text, check whether it is an instruction several pages share. |
| Naming | `duplicated_title`, `slug_title`, `slug_contraction`, `name_repeats_folder`, `doubled_router_name`, `squashed_identifier_filename`, `empty_reference_name` | Keep exact identifiers, and update every link and catalog entry that points to a renamed file. A file named only `.md` needs a name for its subject; keep its content. |
| Routing | `route_to_junk`, `duplicate_route`, `duplicate_trigger`, `trigger_restates_title`, `trigger_in_content`, `pass_through_router`, `pass_through_chain`, `catalog_repeats_router`, `mangled_identifier`, `alphabetical_routes`, `unlinked_topic_list` | Remove routes that lead nowhere. Give each trigger a task beyond the page title. Skip routers that only pass the reader on, but keep branching that means something and every program that reads the catalog. Restore topic links after checking them; a matching title is no reason to remove a page. |

## How pages are classed

A stub has two sentences or fewer, no code or table, and nothing technical; it is short prose to review. A micro page has two sentences or fewer and at most five code lines that are not blank, along with an identifier, a formatted value or label, a code span, a command the reader can carry out in the interface, or a title of one word that looks like code. It may hold technical content, so it is not a dead end by default. Repeated API signatures stay technical even when all the prose around them is shared. A page beside a folder of the same name may hold an introduction worth keeping. A redirect is a page whose prose only points the reader elsewhere; a short sentence of fact that holds a link is not one.

When judging a short page, a metadata table with one row, such as Type or Access, counts as one technical entry. A page with a reference table of several entries is never reported as a micro page. A promise that points by position, such as "the third example below", gets review as source navigation; a link to the example itself is fine.

`small_table_page` reports, on its own, a page with one or two rows of table data in all, two sentences of prose or fewer and five code lines or fewer. It is review only, even for a complete short release note, and never makes a route a dead end.

A page that holds only links to outside resources or figures is a `resource_only_page`: review only, and never counted as a dead end. A page holding one bare local link is a redirect, not a page of headings only.

When counting sentences, each list item or table row counts as one, quote markers are removed, and short labels with no sentence punctuation are ignored. Lines repeated on twenty pages or more do not count toward a page's substance. `boilerplate_line` reports their total cost once; it does not show that the repeated instruction can go. `repeated_paragraph` reports a paragraph of 25 words or more found on three pages or more. It counts the words a reader sees: a link adds its text and not its address, while a link shown in a code span or escaped counts whole, so paragraphs that differ only in link addresses are the same text.

A folder of the same name beside a stub does not raise the stub to definite. The edges of code blocks follow CommonMark, including fences inside quotes and nested lists, and indented blocks. Inline code checks respect delimiters of several backticks.

Identifier words written with spaces between them can be ordinary prose about a task, so they stay review only. Identifiers squashed together are stronger evidence. An exact API title written with underscores or dots is not checked as an English title built from a file name.

A single reference page beside runtime files or other supporting files is review only; the folder may be one complete unit that runs. `single_page_folder` stays silent when the folder holds another Markdown page besides an index or README, including a page of links that was classed as a router.

A word that could be interface residue, such as a Feedback parameter, stays in the body of a page with real content and is review only. Version headings that carry release details are kept, not treated as section numbers. A heading that starts with a year from 1900 to 2099 and a space, such as "2021 and later", is not a section number either.

`empty_section` looks for body text or code before the next heading; a heading whose only content is subheadings is fine. A declaration from the code written in a heading is technical content, so its section is not empty and its page is not a dead end of headings only. Table headers and separator rows are not counted when deciding whether a page is a router. Apart from the project's router, a page counts as content when it has a code block that is not empty, or a line of prose without links that is longer than thirty-five words or two sentences. A single See also link in a content table does not make the page a router; a linked table row with its own trigger, or a table of several rows that are all links, can route. A trigger restates its title when it adds no words beyond the link title, the router's heading and the words its sibling triggers share.

## Routes and reachability

A finding in Markdown gives its location as the file's `line` number. A finding in a catalog gives a `topic_index` counted from one; it names the topic entry, not a line of the JSON file.

Routes are collected from every Markdown link that renders, including several links on one line and reference style links. Links inside fenced or indented code examples are not routes.

To find which pages can be reached, the lint follows links through every Markdown page and catalog in the folder, content pages included; it follows a link whether or not its page counts as a router. Links to local source files count as routes, like Markdown and JSON links; images, outside URLs and links that hold only a heading anchor do not. An `INDEX.md` or `reference-index.md` whose routes depend on topic, catalog or language stays a router even when it also explains the product or runtime. The file name alone exempts nothing, and code examples in it are still content. These classes are guesses by pattern: inspect any page whose class changed, and keep unresolved findings when the counts change.

`catalog_repeats_router` reports a catalog that a router links when both lead to the same targets, leaving language entries aside. It is review only: the same targets do not show that the keywords, or a separate program that reads the catalog, are useless. Its detail counts the repeated language entries. `pass_through_chain` reports each link in a chain of routers that each have one target, loops included. `doubled_router_name` finds names made of the same part written twice. `squashed_identifier_filename` needs the exact identifier on that page, and skips lowercase spellings the code also uses as written; plain snake case matches stay review only.

The check for routers that only pass the reader on counts bare linked list items, even without trigger text; a plain link back to the parent page is not a route to content.

## Routing findings

`guide_metadata_only` and `route_to_guide_metadata` ask for review when a route promises a guide, manual or documentation, but the page it leads to holds only sentences the check recognizes about the repository host, community documentation or where the source came from. They report the whole target and every route that promises it, catalog locations included. Routes that say they lead to a source, contributing, licensing or history page are left out, and so are pages with code, links or other real prose. This narrow wording check cannot prove a guide complete or find every form of source boilerplate.

`redundant_topic_landing` asks for review of an index that routes only to an `overview.md` or `overview-*.md` beside it, with no other local branches, subfolders or supporting files, and only catalogs that link the same. Consider putting the whole topic on the landing page, while keeping every caller, catalog reader, keyword and language route. It is not permission to merge API members or remove useful short topics. The pass through and single page folder findings stay the broader signals for review.

`unlinked_guide_sections` asks for review of a short Navigating the Guide or Navigating the Manual page that sends readers to several named sections, such as Overview, What is Scripting or Changelog, with no links or source URLs. Pages with filled subsections, code, quoted examples, menu paths or inline commands are left out. The check does not find every missing navigation link, and does not show that the linked pages are useful.

`empty_change_listing` asks for review of a short changelog or history page that holds only a description of recent changes the check recognizes, or an unanswered question about them, even one that names a version. Real release entries with versions, lists, tables, code and links are left out. A short release note of fact is useful content. Confirm where the real releases are before recycling a hollow page.

`unlinked_topic_list` reports a page made only of two or more plain paragraphs naming topics, when every name exactly matches the title of another reference in the same folder or its parent. It lists every matching page and each location in the file. It is review only: confirm the text is an outline for navigation before restoring the routes. Complete facts, structured lists and tables, quoted or code examples, and existing links are left out; the check cannot prove that a matching title was meant as a link.

Adapted from the skill-drafting skill's `references/verification/reference-quality.md`.
