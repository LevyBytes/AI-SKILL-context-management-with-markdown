"""Find junk pages, dead-end routes and wasted reference tokens in a skill without changing it."""
import math
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from statistics import median
from .quality_pages import NAVIGATION_ONLY, inspect_page, is_router, load, split
from .quality_routes import INDEX_NAMES, collect, depths, identifier_index, inspect_routes, report_mangled
from .quality_topology import inspect_topology
from .quality_context import inspect as inspect_context
from .quality_context_routes import inspect as inspect_context_routes
from .quality_disclosure import inspect as inspect_disclosure
from .quality_links import inspect as inspect_links
from .storage import require, save

# Code: (pipeline step that let the junk through, default confidence).
CODES = {
    "table_structure_damage": ("extraction", "likely"),
    "orphan_table_fragment": ("extraction", "review"),
    "malformed_external_url": ("extraction", "likely"),
    "site_chrome": ("extraction", "definite"), "unlinked_related_list": ("extraction", "definite"),
    "encoding_damage": ("extraction", "definite"), "broken_markup": ("extraction", "likely"),
    "micro_page": ("splitting", "review"), "duplicated_title": ("naming", "definite"),
    "caption_residue": ("extraction", "likely"), "glued_sentences": ("extraction", "likely"),
    "section_numbers": ("extraction", "likely"), "duplicate_heading": ("splitting", "definite"),
    "slug_title": ("naming", "likely"), "trigger_in_content": ("routing", "definite"),
    "duplicate_route": ("routing", "definite"),
    "empty_code_block": ("extraction", "definite"), "promised_link_missing": ("extraction", "review"),
    "source_navigation": ("extraction", "review"), "comment_contains_code": ("extraction", "review"),
    "chrome_only_page": ("splitting", "definite"), "heading_only_page": ("splitting", "definite"),
    "redirect_page": ("splitting", "definite"), "stub_page": ("splitting", "review"),
    "single_page_folder": ("splitting", "likely"), "fragmented_folder": ("splitting", "likely"),
    "page_folder_pair": ("splitting", "review"), "em_dash": ("rewording", "definite"),
    "repeated_paragraph": ("rewording", "likely"), "slug_contraction": ("naming", "review"),
    "name_repeats_folder": ("naming", "review"), "route_to_junk": ("routing", "definite"),
    "duplicate_trigger": ("routing", "definite"), "trigger_restates_title": ("routing", "likely"),
    "pass_through_router": ("routing", "likely"), "mangled_identifier": ("routing", "likely"),
    "alphabetical_routes": ("routing", "review"), "multiple_titles": ("splitting", "definite"),
    "navigation_footer": ("extraction", "likely"), "glued_code": ("extraction", "likely"),
    "flattened_list": ("extraction", "likely"), "empty_section": ("splitting", "likely"),
    "boilerplate_line": ("rewording", "review"), "doc_tag_residue": ("extraction", "likely"),
    "catalog_repeats_router": ("routing", "review"), "doubled_router_name": ("naming", "likely"),
    "pass_through_chain": ("routing", "likely"), "squashed_identifier_filename": ("naming", "likely"),
    "empty_reference_name": ("naming", "definite"),
    "resource_only_page": ("splitting", "review"),
    "small_table_page": ("splitting", "review"),
    "promised_enumeration_missing": ("extraction", "review"),
    "unlinked_topic_list": ("routing", "review"),
    "numbered_step_gap": ("extraction", "review"),
    "suspicious_code_literal": ("extraction", "review"),
    "detached_shell_option": ("extraction", "review"),
    "shell_slash_comment": ("extraction", "review"),
    "python_keyword_parentheses": ("extraction", "review"),
    "promised_code_missing": ("extraction", "review"),
    "guide_metadata_only": ("routing", "review"),
    "route_to_guide_metadata": ("routing", "review"),
    "redundant_topic_landing": ("routing", "review"),
    "unlinked_guide_sections": ("routing", "review"),
    "empty_change_listing": ("routing", "review"),
    "unresolved_bracket": ("extraction", "review"),
    "catch_all_external_url": ("extraction", "review"),
}
NOT_PROVEN = ["meaning that drifted or broke during rewording", "facts that disagree with the source",
              "examples that no longer work", "whether a short page is complete for its subject"]


def tokens(text):
    return math.ceil(len(text) / 4)


def audit(root, out=None, samples=3, proposal=None):
    root, paths, folders, texts = load(root, proposal)
    if out is not None:
        out = Path(out).absolute()
        for folder in (root,) if proposal is None else (root, Path(proposal).absolute()):
            require(not out.is_relative_to(folder), f"Report path is inside the skill: {out}. "
                    f"Expected: a file outside {folder}. Try: a work folder outside the skill.")
    findings = []

    def add(code, path, detail=None, confidence=None):
        step, default = CODES[code]
        findings.append({"step": step, "code": code, "confidence": confidence or default, "path": path,
                         **({"detail": detail} if detail else {})})

    parsed = {p: split(t) for p, t in texts.items() if p.endswith(".md")}
    routers = [p for p in parsed if is_router(p, parsed[p][0], parsed[p][1])]
    content = sorted(set(parsed) - set(routers))
    inspect_context_routes(parsed, texts, content, add)
    catalogs = [p for p in texts if p.endswith(".json")]
    junk, pages = {}, {}
    common = boilerplate(content, parsed, add)
    for path in content:
        reason, pages[path] = inspect_page(path, parsed[path], folders, add, common)
        inspect_context(path, texts[path], add)
        if reason:
            junk[path] = reason
    inspect_links(parsed, texts, add)
    inspect_folders(pages, folders, add, paths)
    repeated(pages, add)
    footers(pages, add)
    index = identifier_index(texts, content)
    for path in content:
        title = next((t for (_, t), level in zip(parsed[path][2], parsed[path][3]) if level == 1), "")
        report_mangled(add, path, title, index, {"title": title[:80]})
    routes = collect(texts, paths, routers)
    all_routes = collect(texts, paths, parsed)
    inspect_disclosure(parsed, texts, paths, routers, all_routes, add)
    inspect_routes(routes, junk, index, add, {p: parsed[p][2][0][1] for p in routers if parsed[p][2]})
    inspect_topology(routes, routers, parsed, index, add)
    # Reachability follows actual document links even when the page contains substantive prose.
    depth = depths(all_routes)
    reached = [depth[p] for p in content if p in depth]
    counts = Counter(f["code"] for f in findings)
    confidence = Counter(f["confidence"] for f in findings)
    shown = defaultdict(list)
    for f in findings:
        if len(shown[f["code"]]) < samples:
            shown[f["code"]].append({"path": f["path"], **({"detail": f["detail"]} if "detail" in f else {})})
    report = {
        "passed": not (confidence["definite"] or confidence["likely"]), "root": str(root),
        "pages": {"content": len(content), "routers": len(routers), "catalogs": len(catalogs), "dead_ends": len(junk),
                  "with_findings": len({f["path"] for f in findings if f["path"] in pages})},
        "tokens_estimated": {"method": "characters / 4", "content": sum(tokens(texts[p]) for p in content),
                             "routers": sum(tokens(texts[p]) for p in routers),
                             "catalogs": sum(tokens(texts[p]) for p in catalogs),
                             "dead_end_pages": sum(tokens(texts[p]) for p in junk)},
        "route_depth": {"max": max(reached, default=0), "median": median(reached) if reached else 0,
                        "deeper_than_4": sum(d > 4 for d in reached), "content_not_routed": len(content) - len(reached)},
        "findings": dict(sorted(counts.items())), "by_step": dict(Counter(f["step"] for f in findings)),
        "by_confidence": dict(confidence), "samples": dict(shown), "report": str(out) if out else None,
        "not_proven": NOT_PROVEN}
    if out is not None:
        save(out, {**report, "all_findings": findings})
    return report


def inspect_folders(pages, folders, add, paths):
    by = defaultdict(list)
    for path, info in pages.items():
        by[str(PurePosixPath(path).parent)].append(info)
    parents = {str(PurePosixPath(f).parent) for f in folders}
    support = Counter(str(PurePosixPath(p).parent) for p in paths
                      if PurePosixPath(p).suffix not in {".md", ".json"} and PurePosixPath(p).name != ".gitkeep")
    # A page of links that was taken for a router still fills its folder; an index or README does not.
    filling = Counter(str(PurePosixPath(p).parent) for p in paths if p.endswith(".md")
                      and PurePosixPath(p).name.casefold() not in INDEX_NAMES)
    for folder, infos in by.items():
        if PurePosixPath(folder).name == "references":
            continue
        own = PurePosixPath(infos[0]["path"]).name.casefold() not in INDEX_NAMES
        if len(infos) == 1 and folder not in parents and filling[folder] == own:
            detail = {"page": infos[0]["path"]}
            if support[folder]:
                detail["support_files"] = support[folder]
            add("single_page_folder", folder, detail, "review" if support[folder] else None)
        lines = [i["lines"] for i in infos]
        fits = max(1, math.ceil(sum(lines) / 80))
        if len(infos) >= 4 and median(lines) < 12 and fits * 2 <= len(infos):
            add("fragmented_folder", folder, {"pages": len(infos), "lines": sum(lines), "fits_in_pages": fits})


def boilerplate(content, parsed, add):
    """Prose lines that many pages repeat word for word; each is reported once with its total cost."""
    where = defaultdict(list)
    for path in content:
        for line in {line for _, line in parsed[path][0] if not line.startswith("|")}:
            where[line].append(path)
    common = {line for line, found in where.items() if len(found) >= 20}
    for line in sorted(common):
        if len(line.split()) >= 4 and not NAVIGATION_ONLY.match(line):
            found = sorted(where[line])
            add("boilerplate_line", found[0], {"pages": len(found), "tokens_total": tokens(line) * len(found),
                                               "text": line[:80], "examples": found[1:4]})
    return common


def footers(pages, add):
    """The same closing link line on many pages: navigation a model already took to arrive there."""
    where = defaultdict(list)
    for path, info in pages.items():
        if info["footer"]:
            where[info["footer"][0]].append(path)
    for links, found in where.items():
        if len(found) >= 10:
            for path in found:
                add("navigation_footer", path, {"links": list(links)[:4], "pages": len(found),
                                                "tokens": pages[path]["footer"][1]}, "review")


def repeated(pages, add):
    where = defaultdict(set)
    for path, info in pages.items():
        for key in info["paragraphs"]:
            where[key].add(path)
    for key, found in where.items():
        if len(found) >= 3:
            ordered = sorted(found)
            add("repeated_paragraph", ordered[0], {"pages": len(ordered), "examples": ordered[1:4],
                                                   "tokens_each": tokens(key), "start": key[:80]})
