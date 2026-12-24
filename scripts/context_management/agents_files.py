#!/usr/bin/env python3
"""Route other repositories' agent files from a project's routers, and expand one into the routers when asked.

Usage:
  python agents_files.py --project-root <root> [--input call.json]    one JSON call on stdin or in the file
  python agents_files.py --schema

Entries live in the routers' Repository Rules section, the same in CLAUDE.md, AGENTS.md and a GEMINI.md that stands
alone; one that imports AGENTS.md gets them with the import. When each agent has its own context, a call's optional
routers field names the ones it reads and writes, so an entry can be one agent's alone. Collapsed, an entry is one
route line: `- <name> rules (`<path>`): Open when ...`. The path is written as code, not as a link, because router links
stay inside the project and a repository's agent file usually sits outside it. Expanded, the route line is replaced by
the file's full text between two HTML comments that only this script reads: the begin marker holds the source path,
the SHA-256 of the source and of the copy, the date and the route line to restore. The copy opens with a ### heading
and a line naming its source, and every heading of the source moves down two levels, so the routers' ## sections stay
intact. Collapsing puts the route line back. A copy whose text was edited is not collapsed or refreshed, so an edit is
never lost silently; the source file is the one to edit. Expanding while another entry is expanded is allowed, with a
warning. The script writes only the routers, starts no process, uses no network and runs no Git.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tasks as task_list  # noqa: E402  the sibling script's lock file

TOOL_MAP = {
    "tags": ["implementation", "runtime"],
    "lint": "none",
    "usage": "references/context_management/agents-files.md",
    "skill": "context-management-with-markdown",
    "project": True,
}
ROUTERS = ("CLAUDE.md", "AGENTS.md", "GEMINI.md")
IMPORT = re.compile(r"(?<!\S)@(?:\./)?((?:AGENTS|CLAUDE|GEMINI)\.md)(?!\S)")   # takes another router into this one
SECTION = "## Repository Rules"
AFTER = "## When Documentation and Code Disagree"   # the section the Repository Rules section follows when present
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")
ROUTE = re.compile(r"^- ([A-Za-z0-9][A-Za-z0-9._-]{0,47}) rules \(`([^`]+)`\): (\S.*)$")
BEGIN = re.compile(r"^<!-- agents-file begin (\{.*\}) -->$")
END = re.compile(r'^<!-- agents-file end \{"name": "([^"]+)"\} -->$')
MARKER = "<!-- agents-file"
LOCK = ".agents-files.lock"   # held for the whole call, so two calls never interleave their router writes
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
ATX = re.compile(r"^ {0,3}(#{1,6})(?=[ \t]|$)(.*)$")
SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
NOT_PARAGRAPH = re.compile(r"^ {0,3}([-*+>|]|\d+[.)]|#|`{3,}|~{3,}|<)")
SCHEMA = {
    "add": {"action": "add", "name": "a short name for the repository, letters, digits, '.', '_' or '-'",
            "source": "the agent file's path, absolute or relative to the project root",
            "trigger": "one line starting 'Open when' or 'Open before' that says when to read the file"},
    "expand": {"action": "expand", "name": "an entry's name; replaces its route line with the file's full text"},
    "collapse": {"action": "collapse", "name": "an expanded entry's name; puts its route line back",
                 "discard": "optional: true to collapse a copy whose text was edited, dropping the edit"},
    "refresh": {"action": "refresh", "name": "an expanded entry's name; copies the source's current text again",
                "discard": "optional: true to refresh a copy whose text was edited, dropping the edit"},
    "remove": {"action": "remove", "name": "a collapsed entry's name; takes its route line out"},
    "status": {"action": "status"},
}
for fields in SCHEMA.values():
    fields["routers"] = ["optional: the routers this call reads and writes, such as GEMINI.md, for an entry that is one "
                         "agent's alone; left out, every router"]


class Refusal(Exception):
    def __init__(self, error, message, fix=None):
        super().__init__(message)
        self.error, self.message, self.fix = error, message, fix


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fenced(lines):
    """For each line, whether it opens, closes or sits inside a code block, by the fence rules demote() uses, so a
    heading shown in an example is never taken for a section."""
    return fence_state(lines)[0]


def fence_state(lines):
    """fenced()'s mask, and whether the lines end inside a code block that is never closed."""
    mask, fence = [], None
    for line in lines:
        opened = FENCE.match(line)
        if fence:
            mask.append(True)
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence) \
                    and not line.strip()[len(opened.group(1)):].strip():
                fence = None
        else:
            mask.append(bool(opened))
            fence = opened.group(1) if opened else None
    return mask, fence is not None


def demote(lines):
    """The lines with every heading moved down two levels (setext headings become ATX ones), code blocks untouched."""
    out, fence, index = [], None, 0
    while index < len(lines):
        line = lines[index]
        opened = FENCE.match(line)
        if fence:
            out.append(line)
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence) \
                    and not line.strip()[len(opened.group(1)):].strip():
                fence = None
            index += 1
            continue
        if opened:
            fence = opened.group(1)
            out.append(line)
            index += 1
            continue
        atx = ATX.match(line)
        if atx:
            out.append("#" * min(6, len(atx.group(1)) + 2) + atx.group(2))
            index += 1
            continue
        if (index + 1 < len(lines) and line.strip() and not NOT_PARAGRAPH.match(line) and not line.startswith(("    ", "\t"))
                and SETEXT.match(lines[index + 1]) and (index == 0 or not lines[index - 1].strip())):
            level = 1 if lines[index + 1].strip()[0] == "=" else 2
            out.append("#" * (level + 2) + " " + line.strip())
            index += 2
            continue
        out.append(line)
        index += 1
    if fence:   # the source leaves a code block open: close it so the router after the copy is not code
        out.append(fence)
    return out


class Router:
    """One router file split into the lines before, inside and after its Repository Rules section."""

    def __init__(self, path: Path):
        self.path = path
        raw = path.read_bytes().decode("utf-8")
        self.newline = "\r\n" if "\r\n" in raw else "\n"
        self.lines = raw.splitlines()
        self.start = self.end = None   # the section's heading line and the line after its last line
        index, inside = 0, None
        code = fenced(self.lines)
        while index < len(self.lines):
            line = self.lines[index]
            if code[index] and inside is not True:   # an example in a code block is no heading or marker
                pass
            elif inside is None and line.strip() == SECTION:
                if self.start is not None:
                    raise Refusal("two_sections", f"{path.name} has two {SECTION} sections", "keep one of them")
                self.start, inside = index, False
            elif inside is False and BEGIN.match(line):
                inside = True
            elif inside is True and END.match(line):
                inside = False
            elif inside is False and line.startswith("## "):
                self.end, inside = index, None
            index += 1
        if self.start is not None and self.end is None:
            self.end = len(self.lines)
        self.entries = self.parse() if self.start is not None else []

    def parse(self):
        """The section's items in order: route lines, expanded blocks and other lines, which are kept as written."""
        items, index = [], self.start + 1
        code = fenced(self.lines)
        while index < self.end:
            line = self.lines[index]
            # A line in a code block is text kept as written: a route or marker shown as an example is no entry.
            route = ROUTE.match(line) if not code[index] else None
            begin = BEGIN.match(line) if not code[index] else None
            if route:
                items.append({"kind": "route", "name": route.group(1), "path": route.group(2), "lines": [line]})
            elif begin:
                try:
                    meta = json.loads(begin.group(1))
                except ValueError:
                    raise Refusal("bad_marker", f"{self.path.name}:{index + 1}: an agents-file marker is not JSON",
                                  "restore the marker from the other router") from None
                last = next((i for i in range(index + 1, self.end) if END.match(self.lines[i])), None)
                if last is None or END.match(self.lines[last]).group(1) != meta.get("name"):
                    raise Refusal("bad_block", f"{self.path.name}:{index + 1}: the expanded {meta.get('name')} block "
                                  "has no matching end marker", "restore the block from the other router")
                items.append({"kind": "block", "name": meta["name"], "path": meta["source"], "meta": meta,
                              "lines": self.lines[index:last + 1]})
                index = last
            elif line.strip():
                items.append({"kind": "text", "name": None, "lines": [line]})
            index += 1
        return items

    def render(self, items):
        """Write the section back: route lines and text together, each expanded block between blank lines."""
        body, group = [], []
        for item in items:
            if item["kind"] == "block":
                if group:
                    body.append(group)
                    group = []
                body.append(item["lines"])
            else:
                group += item["lines"]
        if group:
            body.append(group)
        section = [SECTION, ""]
        for number, chunk in enumerate(body):
            section += ([""] if number else []) + chunk
        if self.start is None:
            code, _ = fence_state(self.lines)
            anchor = next((i for i, l in enumerate(self.lines) if l.strip() == AFTER and not code[i]), None)
            if anchor is not None:
                after = next((i for i in range(anchor + 1, len(self.lines))
                              if self.lines[i].startswith("## ") and not code[i]), len(self.lines))
            else:
                after = next((i for i, l in enumerate(self.lines) if l.startswith("## ") and not code[i]),
                             len(self.lines))
            head, tail = self.lines[:after], self.lines[after:]
        else:
            head, tail = self.lines[:self.start], self.lines[self.end:]
        while head and not head[-1].strip():
            head = head[:-1]
        if fence_state(head + [""] + section)[1]:
            # The section, or what follows it, would be read as code: its entries would no longer be entries.
            raise Refusal("open_code_block", f"{self.path.name} has a code block that is never closed where the "
                          f"{SECTION} section is or would go", "close the code block, then send the call again")
        lines = head + [""] + section + ([""] + tail if tail else [])
        text = self.newline.join(lines) + self.newline
        return text


def imported(text):
    """The routers a text takes in, read as Gemini CLI reads it: an @ word anywhere on a line, outside backtick code."""
    return IMPORT.findall(re.sub(r"(`+)[\s\S]*?\1", lambda code: "`" * len(code.group()), text))


def copy_hash(lines):
    """The SHA-256 of an expanded block's text between its markers."""
    return sha256("\n".join(lines).encode("utf-8"))


def block(name, stored, source, route, today):
    """The expanded block's lines for one source file."""
    data = source.read_bytes()
    text = data.decode("utf-8")
    if MARKER in text:
        raise Refusal("source_has_marker", f"{stored} itself holds an agents-file marker", "expand another file")
    if names := imported(text):   # in the copy, the line would take in this project's own router
        raise Refusal("source_imports_router", f"{stored} imports {names[0]} from its own folder, and a copy of that line "
                      f"would import this project's {names[0]}", f"route the {names[0]} beside {stored} and expand that, or "
                      "keep this entry collapsed")
    lines = text.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    copy = [f"### {name} rules", "",
            f"Copied from `{stored}` by agents_files.py. Do not edit this copy: edit that file, then refresh this copy.",
            "", *demote(lines)]
    meta = {"name": name, "source": stored, "sha256": sha256(data), "copy_sha256": copy_hash(copy),
            "expanded": today, "route": route}
    return [f"<!-- agents-file begin {json.dumps(meta, ensure_ascii=False)} -->", *copy,
            f'<!-- agents-file end {{"name": "{name}"}} -->']


def imported_router(root: Path):
    """The router GEMINI.md imports, or None when it stands alone or does not exist."""
    path = root / "GEMINI.md"
    names = imported(path.read_text(encoding="utf-8")) if path.is_file() else []
    return next((name for name in names if name != "GEMINI.md" and (root / name).is_file()), None)


def routers(root: Path, wanted=None):
    """The routers a call reads and writes: those it names, or every one that does not get its entries by import."""
    if wanted is not None and (not isinstance(wanted, list) or not wanted or any(name not in ROUTERS for name in wanted)):
        raise Refusal("bad_routers", f"routers must be a list of one or more of {', '.join(ROUTERS)}")
    source = imported_router(root)
    if source and wanted is not None and "GEMINI.md" in wanted:
        raise Refusal("router_imports", f"GEMINI.md imports {source}, so it gets that file's entries and holds none",
                      f"name {source} instead")
    for name in ROUTERS:
        if (root / name).is_symlink() and not (root / name).is_file():
            raise Refusal("router_link", f"{name} is a link whose target is missing, so the routers cannot be kept "
                          "the same", "point it at the other router or replace it with a file, then send the call again")
    absent = [name for name in wanted or [] if not (root / name).is_file()]
    if absent:
        raise Refusal("no_router", f"no {' or '.join(absent)} at {root}", "name routers the project has")
    found = [Router(root / name) for name in ROUTERS if (root / name).is_file()
             and (name in wanted if wanted is not None else not (source and name == "GEMINI.md"))]
    if not found:
        raise Refusal("no_router", f"no {' or '.join(ROUTERS)} at {root}", "run it from the project root")
    return found


def find(routers_found, name, kinds):
    """The entry named in each router, which must agree; refuses when it is missing or not of the kinds given."""
    hits = []
    for router in routers_found:
        hit = [item for item in router.entries if item["name"] == name]
        if not hit:
            raise Refusal("unknown_name", f"{router.path.name} has no {name} entry",
                          "send {\"action\": \"status\"} for the entries; name the routers in \"routers\" when only some hold it")
        hits.append(hit[0])
    if len({item["kind"] for item in hits}) != 1:
        raise Refusal("routers_differ", f"{name} is collapsed in one router and expanded in the other",
                      "restore the routers so both hold the same entry")
    if len({item["path"] for item in hits}) != 1:
        raise Refusal("routers_differ", f"{name} names a different source in each router",
                      "restore the routers so both hold the same entry")
    # The route line a collapse puts back: a route's own line, or the one an expanded block saved. Two different ones
    # would leave one router's trigger in place of the other's, so the routers must agree first.
    if len({item["lines"][0] if item["kind"] == "route" else item["meta"].get("route") for item in hits}) != 1:
        raise Refusal("routers_differ", f"{name} has a different route line in each router",
                      "make both routers' route lines for this entry the same, then send the call again")
    if hits[0]["kind"] not in kinds:
        state = "expanded" if hits[0]["kind"] == "block" else "collapsed"
        raise Refusal("wrong_state", f"{name} is {state}", f"this call works on {' or '.join(kinds)} entries")
    return hits


def edited(item):
    lines = item["lines"][1:-1]
    return copy_hash(lines) != item["meta"].get("copy_sha256")


def replace(router, name, new_item):
    return [new_item if item["name"] == name else item for item in router.entries]


def staged_copy(target: Path, data: bytes) -> Path:
    """A new file beside target holding data, created under a fresh name that no file had, so a link planted at a
    staging name is never written through; the caller moves it over target."""
    handle, name = tempfile.mkstemp(prefix=".agents-files.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return Path(name)


def replace_with(target: Path, data: bytes) -> None:
    """Put data in place of target through a staged copy; a copy a failed replacement could not use is removed, so a
    failed call leaves no temporary file."""
    staged = staged_copy(target, data)
    try:
        os.replace(staged, target)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def publish(texts: dict) -> None:
    """Replace each router with its new text. A router that is a link is written through to its target, once, so the
    link stays a link. When a replacement fails, a router this call already replaced gets back its text as the call
    read it, so a failed call leaves the routers as they were."""
    targets = {}
    for path, text in texts.items():
        targets.setdefault(path.resolve(), text)
    # Only this project's routers are written: a router that links anywhere else is refused before any write.
    allowed = {os.path.normcase(str(path.parent.resolve() / name)) for path in texts for name in ROUTERS}
    outside = [str(path) for path in targets if os.path.normcase(str(path)) not in allowed]
    if outside:
        raise Refusal("router_link", f"a router leads to {outside[0]}, which is not this project's "
                      f"{' or '.join(ROUTERS)}", "make the router a file, or a link to the other router, then send "
                      "the call again")
    done = []
    try:
        for path, text in targets.items():
            original = path.read_bytes() if path.is_file() else None
            replace_with(path, text.encode("utf-8"))
            done.append((path, original))
    except BaseException:
        for path, original in reversed(done):
            try:
                if original is None:
                    path.unlink()
                else:
                    replace_with(path, original)
            except OSError:
                pass   # the refusal stands; status then shows the routers apart
        raise


def answer(root: Path, call) -> dict:
    try:
        try:
            with task_list.locked(root / LOCK):   # one call at a time reads and writes the routers
                return run_call(root, call)
        except task_list.Refusal as busy:
            raise Refusal("busy", busy.message, "send the call again") from None
    except Refusal as refusal:
        reply = {"ok": False, "action": (call or {}).get("action") if isinstance(call, dict) else None,
                 "error": refusal.error, "message": refusal.message}
        if refusal.fix:
            reply["fix"] = refusal.fix
        return reply


def run_call(root: Path, call) -> dict:
    if not isinstance(call, dict) or call.get("action") not in SCHEMA:
        raise Refusal("bad_call", "the call must be a JSON object whose action is one of " + ", ".join(SCHEMA),
                      "run --schema")
    action = call["action"]
    extra = sorted(set(call) - set(SCHEMA[action]))
    if extra:
        raise Refusal("extra_field", f"{action} takes no field {extra[0]}", "run --schema")
    found = routers(root, call.get("routers"))
    today = datetime.date.today().isoformat()
    if action == "status":
        entries = {}   # each entry once, with the routers that hold it in that state
        for router in found:
            for item in router.entries:
                if item["kind"] == "text":
                    continue
                source = (root / item["path"]).resolve()
                entry = {"name": item["name"], "state": "expanded" if item["kind"] == "block" else "collapsed",
                         "source": item["path"], "source_exists": source.is_file()}
                if item["kind"] == "block":
                    entry["source_changed"] = (not source.is_file() or sha256(source.read_bytes()) != item["meta"]["sha256"])
                    entry["copy_edited"] = edited(item)
                    entry["expanded"] = item["meta"].get("expanded")
                held = entries.setdefault(json.dumps(entry, sort_keys=True), {**entry, "routers": []})
                held["routers"].append(router.path.name)
        same = len({tuple(tuple(i["lines"]) for i in r.entries) for r in found}) == 1
        reply = {"ok": True, "action": action, "entries": list(entries.values()), "routers_agree": same}
        return reply
    name = call.get("name")
    if not isinstance(name, str) or not NAME.match(name):
        raise Refusal("bad_name", "name must be 1 to 48 letters, digits, '.', '_' or '-', starting with a letter or digit")
    warnings = []
    if action == "add":
        trigger, source_text = call.get("trigger"), call.get("source")
        if not isinstance(trigger, str) or len(f"x{trigger}x".splitlines()) > 1 \
                or not trigger.startswith(("Open when", "Open before")):   # every separator splitlines() splits at
            raise Refusal("bad_trigger", "trigger must be one line starting 'Open when' or 'Open before'")
        if not isinstance(source_text, str) or not source_text.strip():
            raise Refusal("bad_source", "source must name the agent file")
        source = Path(os.path.expandvars(source_text.strip()))
        source = (source if source.is_absolute() else root / source).resolve()
        if not source.is_file():
            raise Refusal("missing_source", f"{source} is not a file")
        try:
            stored = Path(os.path.relpath(source, root.resolve())).as_posix()
        except ValueError:   # on another drive: no relative path reaches it
            stored = source.as_posix()
        if "`" in stored:
            raise Refusal("bad_source", f"{stored} holds a backtick, which a route line cannot hold",
                          "rename the file or route a copy of it")
        for router in found:
            if any(item["name"] == name for item in router.entries):
                raise Refusal("name_taken", f"{router.path.name} already has a {name} entry", "pick another name")
            if any(item.get("path") == stored for item in router.entries):
                raise Refusal("source_taken", f"{router.path.name} already routes {stored}")
        route = f"- {name} rules (`{stored}`): {trigger.strip()}"
        texts = {r.path: r.render(r.entries + [{"kind": "route", "name": name, "path": stored, "lines": [route]}])
                 for r in found}
    elif action == "remove":
        find(found, name, ("route",))
        texts = {r.path: r.render([i for i in r.entries if i["name"] != name]) for r in found}
    elif action == "expand":
        hits = find(found, name, ("route",))
        source = (root / hits[0]["path"]).resolve()
        if not source.is_file():
            raise Refusal("missing_source", f"{hits[0]['path']} is no longer a file", "fix the route's path first")
        others = [i for i in found[0].entries if i["kind"] == "block"]
        new = {"kind": "block", "name": name, "path": hits[0]["path"],
               "lines": block(name, hits[0]["path"], source, hits[0]["lines"][0], today)}
        if others:
            size = sum(len("\n".join(i["lines"])) for i in others) + len("\n".join(new["lines"]))
            warnings.append(f"{', '.join(i['name'] for i in others)} {'is' if len(others) == 1 else 'are'} already "
                            f"expanded; the expanded entries now hold {size:,} characters in each router, loaded at "
                            "every session start. Expand one repository at a time where you can.")
        texts = {r.path: r.render(replace(r, name, new)) for r in found}
    else:   # collapse or refresh
        hits = find(found, name, ("block",))
        if any(edited(item) for item in hits) and call.get("discard") is not True:
            raise Refusal("copy_edited", f"the expanded {name} text was edited in a router; {action} would lose the edit",
                          f"move the edit into {hits[0]['path']} and send {action} with \"discard\": true")
        meta = hits[0]["meta"]
        if action == "collapse":
            new = {"kind": "route", "name": name, "path": meta["source"], "lines": [meta["route"]]}
        else:
            source = (root / meta["source"]).resolve()
            if not source.is_file():
                raise Refusal("missing_source", f"{meta['source']} is no longer a file",
                              "collapse the entry and fix its path")
            new = {"kind": "block", "name": name, "path": meta["source"],
                   "lines": block(name, meta["source"], source, meta["route"], today)}
        texts = {r.path: r.render(replace(r, name, new)) for r in found}
    publish(texts)   # every text is built before the first write
    reply = {"ok": True, "action": action, "name": name, "routers": [p.name for p in texts]}
    if warnings:
        reply["warnings"] = warnings
    return reply


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--schema", action="store_true")
    args = parser.parse_args()
    if args.schema:
        print(json.dumps(SCHEMA, indent=1, ensure_ascii=False))
        return 0
    if not args.project_root:
        parser.error("--project-root is required")
    raw = args.input.read_text(encoding="utf-8") if args.input else sys.stdin.buffer.read().decode("utf-8")
    try:
        call = json.loads(raw)
    except ValueError:
        call = None
    reply = answer(args.project_root.resolve(), call)
    print(json.dumps(reply, ensure_ascii=False))
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
