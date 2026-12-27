#!/usr/bin/env python3
"""Route other repositories' agent files from a project's routers, and expand one into the routers when asked.

Usage:
  python agents_files.py --project-root <root> [--input call.json]    one JSON call on stdin or in the file
  python agents_files.py --schema
  python agents_files.py --self-test --work <empty folder>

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


def without_code(text):
    return re.sub(r"(`+)[\s\S]*?\1", lambda code: "`" * len(code.group()), text)


def imported(text):
    """The routers a text takes in, read as Gemini CLI reads it: an @ word anywhere on a line, outside backtick code."""
    return IMPORT.findall(without_code(text))


def imports_beside(text, source: Path, root: Path):
    """The first file that a text imports by a relative path, as Claude Code and Gemini CLI read @docs/rules.md: one that is
    there, seen from the text's own folder or, as a copy of the text would see it, from the project's. Any other @ word, such as
    a name or a package, is only text."""
    if source.parent == root:
        return None
    for word in re.findall(r"(?<!\S)@([^\s`]+)", without_code(text)):
        if not word.startswith(("/", "\\", "~")) and not os.path.isabs(word) and any(
                os.path.isfile(folder / name) for folder in (source.parent, root) for name in (word, word.rstrip(".,;:!?)"))):
            return word
    return None


def copy_hash(lines):
    """The SHA-256 of an expanded block's text between its markers."""
    return sha256("\n".join(lines).encode("utf-8"))


def block(name, stored, source, route, today, root):
    """The expanded block's lines for one source file."""
    data = source.read_bytes()
    text = data.decode("utf-8")
    if MARKER in text:
        raise Refusal("source_has_marker", f"{stored} itself holds an agents-file marker", "expand another file")
    if names := imported(text):   # in the copy, the line would take in this project's own router
        raise Refusal("source_imports_router", f"{stored} imports {names[0]} from its own folder, and a copy of that line "
                      f"would import this project's {names[0]}", f"route the {names[0]} beside {stored} and expand that, or "
                      "keep this entry collapsed")
    if word := imports_beside(text, source, root.resolve()):
        raise Refusal("source_imports_file", f"{stored} imports {word} by a relative path, and a copy of that line would look "
                      "for it in this project's folder", "keep this entry collapsed, so the agent opens the file where it is")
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


def router_file(root: Path, name: str) -> str:
    """The file that a router's name leads to, one for all the routers that are links to it."""
    return os.path.normcase(str((root / name).resolve()))


def imported_router(root: Path):
    """The router GEMINI.md imports, or None when it stands alone or does not exist."""
    path = root / "GEMINI.md"
    names = imported(path.read_text(encoding="utf-8")) if path.is_file() else []
    return next((name for name in names if (root / name).is_file() and router_file(root, name) != router_file(root, "GEMINI.md")), None)


def routers(root: Path, wanted=None):
    """The routers a call reads and writes: those it names, or every one that does not get its entries by import."""
    if wanted is not None and (not isinstance(wanted, list) or not wanted or any(name not in ROUTERS for name in wanted)):
        raise Refusal("bad_routers", f"routers must be a list of one or more of {', '.join(ROUTERS)}")
    for name in wanted or ROUTERS:
        if (root / name).is_symlink() and not (root / name).is_file():
            raise Refusal("router_link", f"{name} is a link whose target is missing, so the routers cannot be kept "
                          "the same", "point it at the other router or replace it with a file, then send the call again")
    absent = [name for name in wanted or [] if not (root / name).is_file()]
    if absent:
        raise Refusal("no_router", f"no {' or '.join(absent)} at {root}", "name routers the project has")
    # A router can be a link to another one, so what a call may write is told by the files, not by the names.
    files = {name: router_file(root, name) for name in ROUTERS if (root / name).is_file()}
    gemini = files.get("GEMINI.md")
    named = {files[name] for name in wanted or files}
    source = imported_router(root) if gemini in named else None   # one that is not named is not read
    if source and wanted is not None:
        name = next(name for name in wanted if files[name] == gemini)
        raise Refusal("router_imports", ("" if name == "GEMINI.md" else f"{name} is a link to GEMINI.md, and ")
                      + f"GEMINI.md imports {source}, so it gets that file's entries and holds none", f"name {source} instead")
    unnamed = [name for name in files if wanted is not None and files[name] in named and name not in wanted]
    if unnamed:
        same = [name for name in files if files[name] in {files[one] for one in unnamed}]
        raise Refusal("router_link", f"{' and '.join(same)} are one file, so a call for one of them changes the other too",
                      f"name {' and '.join(same)} together")
    found = [Router(root / name) for name in files if files[name] in named and not (source and files[name] == gemini)]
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
        new = {"kind": "block", "name": name, "path": hits[0]["path"],
               "lines": block(name, hits[0]["path"], source, hits[0]["lines"][0], today, root)}
        held = {}   # what a router has expanded already, with the size it reaches now, and the routers it is so in
        for router in found:
            others = [i for i in router.entries if i["kind"] == "block"]
            if others:
                size = sum(len("\n".join(i["lines"])) for i in [*others, new])
                held.setdefault((tuple(i["name"] for i in others), size), []).append(router.path.name)
        for (names, size), where in held.items():
            warnings.append(f"{', '.join(names)} {'is' if len(names) == 1 else 'are'} already expanded in {', '.join(where)}; "
                            f"the expanded entries there now hold {size:,} characters, loaded at every session start. Expand "
                            "one repository at a time where you can.")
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
                   "lines": block(name, meta["source"], source, meta["route"], today, root)}
        texts = {r.path: r.render(replace(r, name, new)) for r in found}
    publish(texts)   # every text is built before the first write
    reply = {"ok": True, "action": action, "name": name, "routers": [p.name for p in texts]}
    if warnings:
        reply["warnings"] = warnings
    return reply


def self_test(work: Path) -> int:
    if work.exists() and any(work.iterdir()):
        print(json.dumps({"ok": False, "error": "work_not_empty"}))
        return 1
    root = work / "project"
    repo = work / "repos" / "alpha"
    repo.mkdir(parents=True)
    (work / "repos" / "beta").mkdir()
    root.mkdir()
    router = ("# Project instructions\n\n## When Documentation and Code Disagree\n\nFollow the code.\n\n"
              "## Context Documents\n\n- [Brief](brief.md): Open before work.\n")
    for name in ROUTERS:
        (root / name).write_text(router, encoding="utf-8", newline="\n")
    (repo / "AGENTS.md").write_text(
        "# Alpha rules\n\nIntro.\n\n## Tests\n\n- Run the tests.\n\n```sh\n# not a heading\n## nor this\n```\n\n"
        "Setext title\n============\n\nText.\n\n###### Deep\n", encoding="utf-8", newline="\n")
    (work / "repos" / "beta" / "AGENTS.md").write_text("# Beta\n\nBeta rules.\n", encoding="utf-8", newline="\n")
    results = []

    def call(passes, case, **fields):
        reply = answer(root, fields)
        results.append({"case": case, "passed": reply["ok"] == passes, "detail": None if reply["ok"] == passes else reply})
        return reply

    skipped = []   # cases this machine cannot run, each with why

    def expect(case, passed, detail=None):
        results.append({"case": case, "passed": bool(passed), "detail": None if passed else detail})

    def text(name="CLAUDE.md"):
        return (root / name).read_text(encoding="utf-8")

    def sections_of(body):
        """The ## headings outside code blocks, as the validator reads them."""
        return re.findall(r"^## (.+)$", re.sub(r"^```.*?^```", "", body, flags=re.M | re.S), re.M)

    call(False, "bad_trigger", action="add", name="alpha", source="../repos/alpha/AGENTS.md", trigger="Read it")
    for separator in ("\r", "\u2028", "\x85"):
        call(False, "bad_trigger_separator", action="add", name="alpha", source="../repos/alpha/AGENTS.md",
             trigger=f"Open when alpha.{separator}## Repository Rules")
    expect("bad_trigger_left_routers_alone", text() == text("AGENTS.md") and "Repository Rules" not in text(), text())
    # A fenced example of the section's heading, and of the heading it follows, is not taken for either.
    plain = text()
    example = "## Example\n\n```md\n## When Documentation and Code Disagree\n\n## Repository Rules\n```\n\n"
    for name in ROUTERS:
        (root / name).write_text(example + plain, encoding="utf-8", newline="\n")
    call(True, "status_with_fenced_example", action="status")
    call(True, "add_with_fenced_example", action="add", name="fenced", source="../repos/beta/AGENTS.md",
         trigger="Open when fenced.")
    expect("fenced_example_left_alone", text().startswith(example) and text().count("\n## Repository Rules") == 2
           and text().index("- fenced rules") > text().index("## When Documentation and Code Disagree\n\n## Repository")
           and sections_of(text()) == ["Example", "When Documentation and Code Disagree", "Repository Rules",
                                       "Context Documents"], text())
    for name in ROUTERS:
        (root / name).write_text(plain, encoding="utf-8", newline="\n")
    call(False, "missing_source", action="add", name="alpha", source="../repos/none/AGENTS.md",
         trigger="Open before changing alpha.")
    call(True, "add", action="add", name="alpha", source="../repos/alpha/AGENTS.md",
         trigger="Open before reading or changing code in alpha; it holds alpha's agent rules.")
    sections = re.findall(r"^## (.+)$", text(), re.M)
    expect("section_after_precedence", sections == ["When Documentation and Code Disagree", "Repository Rules",
                                                     "Context Documents"], sections)
    expect("route_line", "- alpha rules (`../repos/alpha/AGENTS.md`): Open before reading" in text(), text())
    expect("routers_identical", text() == text("AGENTS.md"))
    call(False, "name_taken", action="add", name="alpha", source="../repos/beta/AGENTS.md", trigger="Open when x.")
    call(True, "add_second", action="add", name="beta", source="../repos/beta/AGENTS.md", trigger="Open when beta.")
    before = text()
    call(True, "expand", action="expand", name="alpha")
    expanded = text()
    sections = sections_of(expanded)
    expect("expand_keeps_sections", sections == ["When Documentation and Code Disagree", "Repository Rules",
                                                  "Context Documents"], sections)
    expect("headings_moved_down", "### Alpha rules" in expanded and "#### Tests" in expanded
           and "### Setext title" in expanded and "###### Deep" in expanded and "\n## Tests" not in expanded, expanded)
    expect("code_left_alone", "# not a heading\n## nor this\n```" in expanded, expanded)
    expect("copy_header", "### alpha rules\n\nCopied from `../repos/alpha/AGENTS.md`" in expanded, expanded)
    expect("blank_lines_around_block", "\n\n<!-- agents-file begin" in expanded
           and '<!-- agents-file end {"name": "alpha"} -->\n\n' in expanded, expanded)
    expect("both_routers_expanded", expanded == text("AGENTS.md"))
    status = call(True, "status", action="status")
    alpha = next(e for e in status["entries"] if e["name"] == "alpha")
    expect("status_fresh", alpha["state"] == "expanded" and not alpha["source_changed"] and not alpha["copy_edited"]
           and status["routers_agree"], status)
    second = call(True, "expand_second_warns", action="expand", name="beta")
    expect("warning_names_other", any("alpha is already expanded" in w for w in second.get("warnings", [])), second)
    call(True, "collapse_second", action="collapse", name="beta")
    for name in ROUTERS:
        path = root / name
        path.write_text(path.read_text(encoding="utf-8").replace("- Run the tests.", "- Run the tests twice."),
                        encoding="utf-8", newline="\n")
    call(False, "edited_copy_refused", action="collapse", name="alpha")
    call(False, "edited_refresh_refused", action="refresh", name="alpha")
    (repo / "AGENTS.md").write_text("# Alpha rules\n\nNew text.\n", encoding="utf-8", newline="\n")
    call(True, "refresh_discarding_edit", action="refresh", name="alpha", discard=True)
    expect("refresh_copies_new_text", "New text." in text() and "twice" not in text(), text())
    status = call(True, "status_after_refresh", action="status")
    expect("refresh_restamps", not next(e for e in status["entries"] if e["name"] == "alpha")["source_changed"], status)
    (repo / "AGENTS.md").write_text("# Alpha rules\n\nNewer text.\n", encoding="utf-8", newline="\n")
    status = call(True, "status_source_changed", action="status")
    expect("source_change_seen", next(e for e in status["entries"] if e["name"] == "alpha")["source_changed"], status)
    call(True, "collapse", action="collapse", name="alpha")
    expect("collapse_restores", text() == before and text("AGENTS.md") == before, text())
    call(False, "remove_expanded_refused_first", action="collapse", name="alpha")
    call(True, "remove", action="remove", name="beta")
    expect("remove_takes_line_out", "beta rules" not in text() and "alpha rules" in text(), text())
    (repo / "AGENTS.md").write_text(f"# Alpha\n\n{MARKER} begin {{}} -->\n", encoding="utf-8", newline="\n")
    call(False, "source_with_marker_refused", action="expand", name="alpha")
    call(False, "extra_field", action="status", name="alpha")
    lone = work / "lone"
    lone.mkdir()
    (lone / "CLAUDE.md").write_text("# Lone\n\n## Context Documents\n\n- x\n", encoding="utf-8", newline="\n")
    reply = answer(lone, {"action": "add", "name": "alpha", "source": str(work / "repos" / "beta" / "AGENTS.md"),
                          "trigger": "Open when beta."})
    lone_text = (lone / "CLAUDE.md").read_text(encoding="utf-8")
    expect("section_first_without_precedence", reply["ok"] and re.findall(r"^## (.+)$", lone_text, re.M)
           == ["Repository Rules", "Context Documents"], (reply, lone_text))
    # A replacement that fails after the first router was replaced puts that router back: the routers stay as they were.
    pair = work / "pair"
    pair.mkdir()
    for name in ROUTERS:
        (pair / name).write_text(router, encoding="utf-8", newline="\n")
    real_replace, count = os.replace, []

    def stop_after_first(source, target):
        if str(target).endswith(ROUTERS) and count and Path(source).read_bytes() != router.encode("utf-8"):
            raise OSError("interrupted")
        real_replace(source, target)
        if str(target).endswith(ROUTERS):
            count.append(target)
    os.replace = stop_after_first
    try:
        stopped = answer(pair, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                "trigger": "Open when alpha."})
    except OSError as error:
        stopped = {"ok": False, "error": str(error)}
    finally:
        os.replace = real_replace
    texts = [(pair / name).read_text(encoding="utf-8") for name in ROUTERS]
    expect("failed_replacement_puts_the_first_back", not stopped["ok"] and texts == [router] * len(ROUTERS)
           and not list(pair.glob(".agents-files.*.tmp")), stopped)
    added = answer(pair, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"), "trigger": "Open when alpha."})
    expect("add_after_a_failed_one_lands", added["ok"] and all("alpha rules" in (pair / name).read_text(encoding="utf-8")
                                                               for name in ROUTERS), added)
    # Links planted at the names staging once used are never written through: the files they reach keep their text.
    sibling = pair / "sibling.txt"
    sibling.write_text("keep me", encoding="utf-8")
    planted_names = [pair / "CLAUDE.md.agents-files.tmp"]
    try:
        for name in planted_names:
            os.link(sibling, name)
        can_hard_link = True
    except OSError as error:   # a volume without hard links: only this case is skipped
        can_hard_link = False
        skipped.append({"case": "staging_never_follows_a_planted_link", "why": f"no hard links here: {error}"})
    if can_hard_link:
        original = (pair / "CLAUDE.md").read_bytes()
        publish({pair / "CLAUDE.md": original.decode("utf-8") + "<!-- published -->\n"})
        published = (pair / "CLAUDE.md").read_text(encoding="utf-8")
        expect("staging_never_follows_a_planted_link", sibling.read_text(encoding="utf-8") == "keep me"
               and published.endswith("<!-- published -->\n") and not os.path.samefile(pair / "CLAUDE.md", sibling),
               published[-60:])
        (pair / "CLAUDE.md").write_bytes(original)
    for name in planted_names + [sibling]:
        name.unlink(missing_ok=True)
    # Routers whose route lines differ for one entry are refused, not overwritten with one router's line.
    other = (pair / "AGENTS.md").read_text(encoding="utf-8").replace("Open when alpha.", "Open before alpha work.")
    (pair / "AGENTS.md").write_text(other, encoding="utf-8", newline="\n")
    differ = answer(pair, {"action": "expand", "name": "alpha"})
    expect("different_route_lines_refused", differ.get("error") == "routers_differ"
           and "Open before alpha work." in (pair / "AGENTS.md").read_text(encoding="utf-8"), differ)
    # A router that links to the other stays a link, and the shared file is written once.
    linked = work / "linked"
    linked.mkdir()
    (linked / "AGENTS.md").write_text(router, encoding="utf-8", newline="\n")
    try:
        os.symlink(linked / "AGENTS.md", linked / "CLAUDE.md")
        can_link = True
    except OSError:
        can_link = False   # Windows without the symbolic-link privilege
    if can_link:
        added = answer(linked, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                "trigger": "Open when alpha."})
        expect("linked_router_stays_linked", added["ok"] and (linked / "CLAUDE.md").is_symlink()
               and (linked / "AGENTS.md").read_text(encoding="utf-8").count("- alpha rules") == 1, added)
    else:
        skipped.append({"case": "linked_router_stays_linked", "why": "no symbolic links here"})
    # Nothing but this project's routers is written: a target that is not a router is refused before any write.
    outside_file = work / "outside_router.md"
    outside_file.write_text("keep me", encoding="utf-8")
    before_pair = (pair / "CLAUDE.md").read_bytes()
    try:
        publish({pair / "CLAUDE.md": "replaced", outside_file: "replaced"})
        escaped = "written"
    except Refusal as refusal:
        escaped = refusal.error
    expect("non_router_target_refused", escaped == "router_link" and outside_file.read_text(encoding="utf-8") == "keep me"
           and (pair / "CLAUDE.md").read_bytes() == before_pair, escaped)
    # A router that is a link to a file that is missing is refused, never left out: the other router is not written.
    dangling = work / "dangling"
    dangling.mkdir()
    (dangling / "AGENTS.md").write_text(router, encoding="utf-8", newline="\n")
    real_is_symlink = Path.is_symlink
    Path.is_symlink = lambda self: self.name == "CLAUDE.md" or real_is_symlink(self)   # a stand-in link to nothing
    try:
        broken = answer(dangling, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                   "trigger": "Open when alpha."})
        untouched = (dangling / "AGENTS.md").read_text(encoding="utf-8") == router
        # A call that names its routers asks nothing of the others, neither of a broken link nor of a file that is not text.
        (dangling / "GEMINI.md").write_bytes(b"\xff\xfe")
        named = [answer(dangling, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"), "trigger": "Open when alpha.",
                                   "routers": names}) for names in (["CLAUDE.md"], ["AGENTS.md"])]
        (dangling / "GEMINI.md").unlink()
    finally:
        Path.is_symlink = real_is_symlink
    expect("dangling_router_link_refused", broken.get("error") == "router_link" and untouched, broken)
    expect("only_named_routers_checked", named[0].get("error") == "router_link" and named[1].get("ok")
           and "alpha" in (dangling / "AGENTS.md").read_text(encoding="utf-8"), named)
    (dangling / "AGENTS.md").write_text(router, encoding="utf-8", newline="\n")
    if can_link:
        os.symlink(dangling / "missing.md", dangling / "CLAUDE.md")
        broken = answer(dangling, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                   "trigger": "Open when alpha."})
        expect("real_dangling_router_link_refused", broken.get("error") == "router_link"
               and (dangling / "AGENTS.md").read_text(encoding="utf-8") == router, broken)
    else:
        skipped.append({"case": "real_dangling_router_link_refused", "why": "no symbolic links here"})
    if can_link:
        # A router that links outside the project is refused, and the file it links to keeps its text.
        escaping = work / "escaping"
        escaping.mkdir()
        (escaping / "AGENTS.md").write_text(router, encoding="utf-8", newline="\n")
        os.symlink(outside_file, escaping / "CLAUDE.md")
        linked_out = answer(escaping, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                       "trigger": "Open when alpha."})
        expect("router_linking_outside_refused", linked_out.get("error") == "router_link"
               and outside_file.read_text(encoding="utf-8") == "keep me", linked_out)
    else:
        skipped.append({"case": "router_linking_outside_refused", "why": "no symbolic links here"})
    # Two adds at once both land: each call holds the lock from its read to its write.
    import threading
    both = work / "both"
    both.mkdir()
    for name in ROUTERS:
        (both / name).write_text(router, encoding="utf-8", newline="\n")
    replies = []
    threads = [threading.Thread(target=lambda n=n, src=src: replies.append(answer(both, {
        "action": "add", "name": n, "source": str(src), "trigger": f"Open when {n}."})))
        for n, src in (("alpha", repo / "AGENTS.md"), ("beta", work / "repos" / "beta" / "AGENTS.md"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    final = (both / "CLAUDE.md").read_text(encoding="utf-8")
    expect("concurrent_adds_both_land", all(r["ok"] for r in replies) and len(replies) == 2
           and "- alpha rules" in final and "- beta rules" in final
           and final == (both / "AGENTS.md").read_text(encoding="utf-8"), replies)
    # A fenced route example in the section is text: status lists no entry for it, and remove leaves it.
    shown = work / "fenced_rules"
    shown.mkdir()
    rules = (router + "\n## Repository Rules\n\n- alpha rules (`../repos/alpha/AGENTS.md`): Open when alpha.\n\n"
             "```md\n- example rules (`../repos/example/AGENTS.md`): Open when example.\n```\n")
    for name in ROUTERS:
        (shown / name).write_text(rules, encoding="utf-8", newline="\n")
    listed = answer(shown, {"action": "status"})
    removed = answer(shown, {"action": "remove", "name": "example"})
    expect("fenced_route_example_is_text", listed.get("ok") and [e["name"] for e in listed["entries"]] == ["alpha"]
           and not removed.get("ok") and all((shown / name).read_text(encoding="utf-8") == rules for name in ROUTERS),
           [listed, removed])
    # A router that ends inside a code block never closed gets no section there: refused, both routers unchanged.
    unclosed = work / "unclosed"
    unclosed.mkdir()
    open_block = router.replace("\n\n## Context Documents", "\n\n```md\nan example never closed\n\n## Context Documents")
    for name in ROUTERS:
        (unclosed / name).write_text(open_block, encoding="utf-8", newline="\n")
    refused = answer(unclosed, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                "trigger": "Open when alpha."})
    expect("no_section_in_an_open_code_block", refused.get("error") == "open_code_block"
           and all((unclosed / name).read_text(encoding="utf-8") == open_block for name in ROUTERS), refused)
    # A section that already ends inside a code block never closed takes no new entry either.
    open_section = router + "\n## Repository Rules\n\n- alpha rules (`../repos/alpha/AGENTS.md`): Open when alpha.\n\n```md\nnever closed\n"
    for name in ROUTERS:
        (unclosed / name).write_text(open_section, encoding="utf-8", newline="\n")
    refused = answer(unclosed, {"action": "add", "name": "beta", "source": str(work / "repos" / "beta" / "AGENTS.md"),
                                "trigger": "Open when beta."})
    expect("no_entry_in_an_open_code_block_of_the_section", refused.get("error") == "open_code_block"
           and all((unclosed / name).read_text(encoding="utf-8") == open_section for name in ROUTERS), refused)
    # A replacement that fails leaves no staged copy, and the routers as they were.
    stuck = work / "stuck"
    stuck.mkdir()
    for name in ROUTERS:
        (stuck / name).write_text(router, encoding="utf-8", newline="\n")
    real_replace = os.replace

    def deny_routers(source, target):
        if Path(target).name in ROUTERS:
            raise PermissionError(13, "the router is open in another program")
        return real_replace(source, target)
    os.replace = deny_routers
    try:
        try:
            denied = answer(stuck, {"action": "add", "name": "alpha", "source": str(repo / "AGENTS.md"),
                                    "trigger": "Open when alpha."})
        except OSError as error:
            denied = {"ok": False, "raised": str(error)}
    finally:
        os.replace = real_replace
    leftovers = sorted(path.name for path in stuck.glob(".agents-files.*.tmp"))
    finished = answer(stuck, {"action": "status"})
    expect("failed_replacement_leaves_no_staged_copy", not denied.get("ok") and leftovers == []
           and finished.get("routers_agree") and "alpha rules" not in (stuck / "CLAUDE.md").read_text(encoding="utf-8"),
           [denied, leftovers, finished])
    # A GEMINI.md that imports AGENTS.md is left alone: the import brings it the entry.
    beta = str(work / "repos" / "beta" / "AGENTS.md")
    shared = work / "shared"
    shared.mkdir()
    for name in ROUTERS:
        (shared / name).write_text(router, encoding="utf-8", newline="\n")
    importing = "# Gemini\n\n@./AGENTS.md\n\n## Resume State\n\n- x\n"
    (shared / "GEMINI.md").write_text(importing, encoding="utf-8", newline="\n")
    added = answer(shared, {"action": "add", "name": "beta", "source": beta, "trigger": "Open when beta."})
    named = answer(shared, {"action": "remove", "name": "beta", "routers": ["GEMINI.md"]})
    expect("importing_router_left_alone", added.get("routers") == ["CLAUDE.md", "AGENTS.md"]
           and (shared / "GEMINI.md").read_text(encoding="utf-8") == importing and named.get("error") == "router_imports",
           [added, named])
    # What a router's name leads to counts, not the name: nothing is written into a GEMINI.md that imports the entry, or into a router
    # that the call does not name. Without the right to make links their places are given by a stand-in.
    global router_file
    real, outcomes = router_file, {}
    for case, link, to, wanted in (("to the importing one", "CLAUDE.md", "GEMINI.md", None), ("to the importing one, named", "CLAUDE.md", "GEMINI.md", ["CLAUDE.md"]),
                                   ("one of two names", "CLAUDE.md", "AGENTS.md", ["CLAUDE.md"]), ("the other of two names", "CLAUDE.md", "AGENTS.md", ["AGENTS.md"]),
                                   ("both names", "CLAUDE.md", "AGENTS.md", ["CLAUDE.md", "AGENTS.md"]),
                                   ("imported by itself", "AGENTS.md", "GEMINI.md", None)):
        place = work / f"links-{len(outcomes)}"
        place.mkdir()
        for name in ROUTERS:
            if name != link:
                (place / name).write_text(importing if name == "GEMINI.md" else router, encoding="utf-8", newline="\n")
        if can_link:
            os.symlink(place / to, place / link)
        else:
            (place / link).write_bytes((place / to).read_bytes())
            router_file = lambda root, name, link=link, to=to: real(root, to if name == link else name)
        try:
            told = answer(place, {"action": "add", "name": "beta", "source": beta, "trigger": "Open when beta.", **({"routers": wanted} if wanted else {})})
        finally:
            router_file = real
        outcomes[case] = (told.get("error") or told.get("routers"), [name for name in ROUTERS if "- beta rules" in (place / name).read_text(encoding="utf-8")])
    expect("links_followed", outcomes == {
        "to the importing one": (["AGENTS.md"], ["AGENTS.md"]), "to the importing one, named": ("router_imports", []), "one of two names": ("router_link", []),
        "the other of two names": ("router_link", []), "both names": (["CLAUDE.md", "AGENTS.md"], ["CLAUDE.md", "AGENTS.md"]),
        "imported by itself": (list(ROUTERS), list(ROUTERS))}, outcomes)
    # An indented import, or one inside a line, is an import too; one shown as code is not.
    found = {}
    for case, line in (("indented", "  @./AGENTS.md"), ("inline", "Read @AGENTS.md first."), ("fenced", "```\n@./AGENTS.md\n```"),
                       ("code", "Write `@./AGENTS.md` there.")):
        (shared / "GEMINI.md").write_text(f"# Gemini\n\n{line}\n", encoding="utf-8", newline="\n")
        found[case] = imported_router(shared)
    expect("import_forms", found == {"indented": "AGENTS.md", "inline": "AGENTS.md", "fenced": None, "code": None}, found)
    # A file that itself imports a router cannot be copied into one: the line would take in this project's router.
    (work / "repos" / "beta" / "GEMINI.md").write_text("# Beta\n\n@./AGENTS.md\n", encoding="utf-8", newline="\n")
    routed = answer(shared, {"action": "add", "name": "gem", "source": str(work / "repos" / "beta" / "GEMINI.md"),
                             "trigger": "Open when beta."})
    refused = answer(shared, {"action": "expand", "name": "gem"})
    expect("importing_source_refused", routed.get("ok") and refused.get("error") == "source_imports_router"
           and "agents-file begin" not in (shared / "CLAUDE.md").read_text(encoding="utf-8"), [routed, refused])
    # So is a file that imports another one by a relative path, which the copy would look for in this project.
    theirs, answers = work / "repos" / "beta", {}
    (theirs / "docs").mkdir()
    (theirs / "docs" / "rules.md").write_text("# Rules\n", encoding="utf-8", newline="\n")
    (shared / "ours.md").write_text("# Ours\n", encoding="utf-8", newline="\n")
    for case, line in (("beside", "@./docs/rules.md"), ("sentence", "Read @docs/rules.md, then go on."), ("ours", "@ours.md"),
                       ("code", "Write `@docs/rules.md` there."), ("words", "Ask @beta, use @types/node or a@docs/rules.md."),
                       ("absolute", f"@{(theirs / 'docs' / 'rules.md').as_posix()}")):
        (theirs / "GEMINI.md").write_text(f"# Beta\n\n{line}\n", encoding="utf-8", newline="\n")
        reply = answer(shared, {"action": "expand", "name": "gem"})
        answers[case] = reply.get("error") or "expanded"
        if reply["ok"]:
            answer(shared, {"action": "collapse", "name": "gem"})
    expect("importing_file_refused", answers == {"beside": "source_imports_file", "sentence": "source_imports_file",
                                                 "ours": "source_imports_file", "code": "expanded", "words": "expanded",
                                                 "absolute": "expanded"}, answers)
    # With a context of its own, one agent's router can hold an entry the others do not have.
    own = work / "own"
    own.mkdir()
    for name in ROUTERS:
        (own / name).write_text(router, encoding="utf-8", newline="\n")
    only = {"name": "beta", "routers": ["GEMINI.md"]}
    steps = [answer(own, {"action": "add", "source": beta, "trigger": "Open when beta.", **only}),
             answer(own, {"action": "expand", **only})]
    listed = answer(own, {"action": "status"})
    everywhere = answer(own, {"action": "collapse", "name": "beta"})
    kept = all((own / name).read_text(encoding="utf-8") == router for name in ("CLAUDE.md", "AGENTS.md"))
    steps += [answer(own, {"action": "collapse", **only}), answer(own, {"action": "remove", **only})]
    expect("entry_of_one_router", all(step.get("routers") == ["GEMINI.md"] for step in steps) and kept
           and [(e["name"], e["state"], e["routers"]) for e in listed["entries"]] == [("beta", "expanded", ["GEMINI.md"])]
           and listed["routers_agree"] is False and everywhere.get("error") == "unknown_name", [steps, listed, everywhere])
    # An entry that one router alone has expanded is warned about for that router, whichever router comes first.
    (own / "rules.md").write_text("# Own rules\n", encoding="utf-8", newline="\n")
    answer(own, {"action": "add", "source": beta, "trigger": "Open when beta.", **only})
    answer(own, {"action": "expand", **only})
    answer(own, {"action": "add", "name": "gamma", "source": "rules.md", "trigger": "Open when gamma."})
    warned = answer(own, {"action": "expand", "name": "gamma"}).get("warnings", [])
    sized = sum(len("\n".join(i["lines"])) for i in routers(own, ["GEMINI.md"])[0].entries if i["kind"] == "block")
    answer(own, {"action": "collapse", "name": "gamma"})
    alone = answer(own, {"action": "expand", "name": "gamma", "routers": ["CLAUDE.md", "AGENTS.md"]})
    expect("warning_for_each_router", len(warned) == 1 and "beta is already expanded in GEMINI.md;" in warned[0]
           and f"now hold {sized:,} characters" in warned[0] and alone["ok"] and "warnings" not in alone, [warned, sized, alone])
    for bad in ([], ["OTHER.md"], "GEMINI.md"):
        wrong = answer(own, {"action": "status", "routers": bad})
        expect("bad_routers", wrong.get("error") == "bad_routers", wrong)
    failed = [r for r in results if not r["passed"]]
    print(json.dumps({"ok": not failed, "cases": len(results), "failed": failed, "skipped": skipped}, indent=1,
                     ensure_ascii=False))
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--schema", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    if args.schema:
        print(json.dumps(SCHEMA, indent=1, ensure_ascii=False))
        return 0
    if args.self_test:
        if not args.work:
            parser.error("--self-test needs --work")
        return self_test(args.work.resolve())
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
