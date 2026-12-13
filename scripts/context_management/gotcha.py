#!/usr/bin/env python3
"""Write a project's gotcha documents, one JSON call at a time.

Usage:
  gotcha.py --project-root <home project> [--docs context] [--input <call.json>]   the call on stdin or in the file
  gotcha.py --schema                                                               every action's fields
  gotcha.py --self-test --work <folder>

A gotcha is when an agent breaks an owner instruction or rule, takes a logical shortcut to avoid an instruction or rule,
acts on an unverified assumption, or contradicts its own plan. A call is one JSON object with an "action": create, add,
update, repeat, frontmatter or adopt. The reply is one JSON object on stdout: {"ok": true, ...} with exit status 0, or
{"ok": false, "error": <code>, "field": ..., "message": ..., "fix": ...} with exit status 1. A call the script refuses
changes nothing except the hand edits it records first. The script does not list entries or run other checks: an agent
reads the Markdown to see what is recorded, and custom_lint_gotcha.py catches what gets past the script.

Each entry's metadata starts with a CRC-32 of the rest of its line, and each document holds a CRC-32 of its whole text
and a count of its entries. With these, each call first finds what was edited by hand since a script last wrote: an
edited entry takes a manual edit as its source, a line added by hand waits for an adopt call, and the reply reports
both.

The home project's gotchas live in <docs>/GOTCHA.md. Another project is the root folder of its own repository, outside
the home project or inside it, and every call names it by a path at or inside that folder. Its documents are named
<Noun1>_<Noun2>_<Noun3>_GOTCHA.md, from up to three nouns of the folder's name, and routed from GOTCHA.md. Every entry
is one line, its metadata first in an HTML comment and its prose after it. It names the failure modes of MAST, the
Multi-Agent System Failure Taxonomy of Cemri et al., "Why Do Multi-Agent LLM Systems Fail?" (arXiv:2503.13657), that the
mistake shows, the related files of the project's codebase, and the session log record where the mistake is visible, by
its line and an exact excerpt that finds the record again. No document reaches 100 lines: when an add would bring one to
100, its entries break out by topic and subtopic into <name>_<topic>.md, <name>_<topic>_<sub>.md and deeper documents,
each routed from its parent with a trigger sentence.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import glob
import hashlib
import importlib.util
import io
import json
import os
import re
import sys
import shutil
import tempfile
import time
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Iterator

sys.dont_write_bytecode = True

TOOL_MAP = {
    "tags": ["implementation", "runtime"],
    "lint": "custom_lint_gotcha",
    "usage": "references/context_management/gotcha.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

HERE = Path(__file__).resolve().parent
KIND = "GOTCHA"
LABEL = "gotchas"
DOCUMENT_TYPE = "gotcha"
TYPE_FIELD = "Document Type"
COUNT = "gotchas"
MAX_LINES = 99
MAX_CHARS = 48000   # characters: a document that passes either limit breaks out by topic, so it can be read whole
PATH_LIMIT = 259
NAME_LIMIT = 255
LOCK_WAIT = 10.0
EXCERPT_LIMIT = 200
# MAST failure modes by their names in the study's Figure 1, each with its failure category.
FAILURE_MODES = {
    "Disobey Task Specification": "System Design Issues",
    "Disobey Role Specification": "System Design Issues",
    "Step Repetition": "System Design Issues",
    "Loss of Conversation History": "System Design Issues",
    "Unaware of Termination Conditions": "System Design Issues",
    "Conversation Reset": "Inter-Agent Misalignment",
    "Fail to Ask for Clarification": "Inter-Agent Misalignment",
    "Task Derailment": "Inter-Agent Misalignment",
    "Information Withholding": "Inter-Agent Misalignment",
    "Ignored Other Agent's Input": "Inter-Agent Misalignment",
    "Reasoning-Action Mismatch": "Inter-Agent Misalignment",
    "Premature Termination": "Task Verification",
    "No or Incomplete Verification": "Task Verification",
    "Incorrect Verification": "Task Verification",
}
STATUSES = ("open", "solved", "deferred")
PRIORITIES = ("low", "medium", "high", "critical")
META_KEYS = ("id", "path", "status", "priority", "date", "source", "topic", "subtopic", "failure", "repeats",
             "codebase", "tests")
UPDATABLE = ("status", "priority", "subtopic", "failure", "repeats", "codebase", "tests", "text")
WORD = re.compile(r"[a-z][a-z0-9]*")
NOUN = re.compile(r"[A-Za-z][A-Za-z0-9]*")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
ID = re.compile(r"[0-9a-f]{12}")
ENTRY_HEAD = "- <!-- "
ENTRY_TAIL = " --> "
SECTIONS = ("## Projects", "## Topics", "## Entries")
ROUTE = re.compile(r"^- \[(?P<label>[^\]]+)\]\((?P<target>[^)\s]+)\): (?P<trigger>.+)$")
EM_DASH = chr(0x2014)
# < and > keep the comment closed; the line separators json.dumps leaves as they are keep the entry on one line.
ESCAPES = {"<": "\\u003c", ">": "\\u003e", EM_DASH: "\\u2014", "\x85": "\\u0085", "\u2028": "\\u2028",
           "\u2029": "\\u2029"}
HASH = re.compile(r"[0-9a-f]{8}")
HASH_HEAD = ENTRY_HEAD + '{"hash": "'
MANUAL_EDIT = {"manual edit": {"time stamp": "research to discover"}}
LOG_COPIES = Path("work") / "codex_sessions"   # the session log copies folder session-log-copy.py keeps, project-relative


class Refusal(Exception):
    """A call the script refuses: its reply names the error, the field and how to send the call again."""

    def __init__(self, error: str, message: str, field: str | None = None, fix: str | None = None) -> None:
        super().__init__(message)
        self.error, self.message, self.field, self.fix = error, message, field, fix

    def reply(self, action: Any) -> dict[str, Any]:
        reply: dict[str, Any] = {"ok": False, "action": action, "error": self.error, "message": self.message}
        if self.field is not None:
            reply["field"] = self.field
        if self.fix is not None:
            reply["fix"] = self.fix
        return reply


# Nouns: a heuristic part-of-speech pass over a folder name, with no dependencies. Closed word classes end a phrase; the
# last content word of a phrase is its head and counts as a noun; other words count as nouns unless their suffix or a
# short list of common adjectives marks them as modifiers. Unknown words, such as product names, count as nouns.

DETERMINERS = set("a an the this that these those my your our their its his her every each some any no all both either "
                  "neither another such what which whose".split())
PREPOSITIONS = set("about above across after against along among around as at before behind below beneath beside between "
                   "beyond by despite down during except for from in inside into like near of off on onto out outside over "
                   "past per since than through throughout till to toward towards under underneath until unto up upon via "
                   "with within without".split())
CONJUNCTIONS = set("and or but nor so yet if because although though while whereas unless whether".split())
PRONOUNS = set("i me you he him she it we us they them myself yourself itself ourselves themselves who whom".split())
AUXILIARIES = set("am is are was were be been being have has had do does did can could shall should will would may might "
                  "must not".split())
ADVERBS = set("very too also just only even still already almost always never often again here there now then soon "
              "quite rather really".split())
CLOSED = DETERMINERS | PREPOSITIONS | CONJUNCTIONS | PRONOUNS | AUXILIARIES | ADVERBS
ADJECTIVES = set("new old modern young big small large little great good bad best better worst high low long short full "
                 "empty open free basic simple easy hard fast quick slow smart safe secure main major minor general common "
                 "special generic custom local global public private internal external legacy dynamic static visual "
                 "digital virtual mobile native live real raw deep wide final early late next last first second third "
                 "primary secondary temporary necessary ordinary arbitrary elementary preliminary auxiliary various "
                 "proper certain likely ready busy clean clear dark light hot cold warm cool rich poor true false whole "
                 "same different other own original official critical".split())
AL_NOUNS = set("terminal portal manual journal signal tutorial credential material capital hospital animal interval festival "
               "proposal approval rental arrival trial total metal crystal pedal petal channel panel model level label "
               "tunnel hotel novel vessel kernel pixel".split())
IC_NOUNS = set("music logic topic graphic traffic clinic comic mechanic magic tactic panic rubric metric fabric plastic "
               "relic critic epic".split())
IVE_NOUNS = set("archive directive executive initiative objective perspective detective alternative narrative motive "
                "incentive explosive adhesive drive hive olive".split())
ABLE_NOUNS = set("table cable variable vegetable timetable deliverable fable".split())
LY_NOUNS = set("family supply assembly anomaly rally reply ally belly jelly bully lily".split())
NOUN_SUFFIXES = ("tion", "sion", "ment", "ness", "ity", "ance", "ence", "ship", "ism", "ist", "ure", "age", "ery", "dom",
                 "hood", "ing", "er", "or", "ee", "ics", "ogy", "ware", "ary")
ADJECTIVE_SUFFIXES = ("ous", "ful", "less", "ive", "able", "ible", "ical", "ial", "ic", "ish", "al")
VERB_SUFFIXES = ("ize", "ise", "ify")


def name_tokens(name: str) -> list[str]:
    """Split a folder name on separators and camel case into lowercase words and numbers."""
    tokens: list[str] = []
    for part in re.split(r"[^A-Za-z0-9]+", name):
        tokens += [token.lower() for token in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", part)]
    return tokens


def word_class(word: str, head: bool) -> str:
    """Classify one content word as noun or modifier, the phrase head counting as a noun unless it is plainly not."""
    match word:
        case _ if word.endswith("ly") and len(word) > 4 and word not in LY_NOUNS:
            return "adverb"
        case _ if word.endswith("ed") and len(word) > 4:
            return "participle"
        case _ if word.endswith(VERB_SUFFIXES) and len(word) > 5:
            return "verb"
        case _ if head:
            return "noun"
        case _ if word in ADJECTIVES:
            return "adjective"
        case _ if word in AL_NOUNS | IC_NOUNS | IVE_NOUNS | ABLE_NOUNS:
            return "noun"
        case _ if word.endswith(NOUN_SUFFIXES) and len(word) > 4:
            return "noun"
        case _ if word.endswith(ADJECTIVE_SUFFIXES) and len(word) > 4:
            return "adjective"
        case _:
            return "noun"


def folder_nouns(name: str) -> list[str]:
    """Up to the first three nouns of a folder name, title case, in their order; [] when it has none."""
    phrases: list[list[str]] = [[]]
    for token in name_tokens(name):
        if token.isdigit() or token in CLOSED:
            phrases.append([])
        else:
            phrases[-1].append(token)
    nouns = []
    for phrase in phrases:
        for index, word in enumerate(phrase):
            if word_class(word, head=index == len(phrase) - 1) == "noun":
                nouns.append(word[0].upper() + word[1:])
    return nouns[:3]


# Paths: every path a call gives is read the same way, so a subfolder, a junction or another spelling of a project's
# folder always finds that project.

def env_value(name: str, field: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise Refusal("unknown_variable", f"{field} names ${name}, which is not set", field,
                      "give the path as an absolute path or with a variable that is set")
    return value


def expand_text(value: str, field: str) -> Path:
    """A path with $NAME, ${NAME}, $env:NAME, %NAME% and ~ expanded."""
    text = re.sub(r"\$env:([A-Za-z_]\w*)", lambda match: env_value(match[1], field), value.strip())
    text = re.sub(r"\$\{([A-Za-z_]\w*)\}", lambda match: env_value(match[1], field), text)
    text = re.sub(r"\$([A-Za-z_]\w*)", lambda match: env_value(match[1], field), text)
    text = re.sub(r"%([A-Za-z_]\w*)%", lambda match: env_value(match[1], field), text)
    return Path(os.path.expanduser(text))


def expand(value: Any, home: Path, field: str = "path", literal: bool = False) -> Path:
    """A path value as an existing folder: variables expanded, relative paths read against home, links resolved.
    literal reads a saved path, which holds the real folder's name, as written, with no variables."""
    if not isinstance(value, str) or not value.strip() or "\n" in value or "\0" in value:
        raise Refusal("invalid_value", f"{field} must be a folder path on one line, without NUL", field)
    path = Path(value) if literal else expand_text(value, field)
    if not path.is_absolute():
        path = home / path
    real = Path(os.path.realpath(path))
    if not real.exists():
        raise Refusal("path_missing", f"{value} does not exist", field, "give an existing folder")
    if not real.is_dir():
        raise Refusal("path_not_folder", f"{value} is a file", field, "give the folder that holds the project")
    return real


def same(first: Path, second: Path) -> bool:
    return os.path.normcase(str(first)) == os.path.normcase(str(second))


def inside(child: Path, parent: Path) -> bool:
    try:
        return os.path.normcase(os.path.commonpath([str(child), str(parent)])) == os.path.normcase(str(parent))
    except ValueError:
        return False


def portable(real: Path, home: Path) -> str:
    """How a folder is written in documents: relative to home with forward slashes, '.' for home itself, or absolute
    when the folder is on another drive."""
    try:
        relative = os.path.relpath(real, home).replace(os.sep, "/")
    except ValueError:
        return real.as_posix()
    return relative


def repository_root(folder: Path, home: Path) -> Path | None:
    """The nearest folder at or above this one that holds a .git entry, short of the folders that hold the home project,
    whose repository is the home project's own; checking for the entry runs no Git command."""
    for candidate in [folder, *folder.parents]:
        if inside(home, candidate) and not same(candidate, folder):
            return None
        if (candidate / ".git").exists():
            return candidate
    return None


# Documents: frontmatter keys, script-managed sections and entry lines, edited in place so text a model improved by
# hand, such as a trigger sentence, stays as it is.

@dataclass
class Doc:
    path: Path
    lines: list[str]
    changed: bool = False
    text: str = ""

    @property
    def name(self) -> str:
        return self.path.name


def read_doc(path: Path) -> Doc:
    text = path.read_bytes().decode("utf-8")
    if "\r" in text:
        raise Refusal("document_line_endings", f"{path.name} has carriage returns", fix="convert it to LF line endings")
    return Doc(path, text.splitlines(), text=text)


def frontmatter_end(lines: list[str]) -> int | None:
    if lines and lines[0] == "---":
        for index in range(1, len(lines)):
            if lines[index] == "---":
                return index
    return None


def get_field(doc: Doc, key: str) -> str | None:
    end = frontmatter_end(doc.lines)
    for line in doc.lines[1:end] if end else []:
        if line.startswith(key + ": "):
            raw = line[len(key) + 2:]
            try:
                value = json.loads(raw) if raw.startswith('"') else raw
            except ValueError:
                return None
            return value if isinstance(value, str) else None
    return None


def has_field(doc: Doc, key: str) -> bool:
    end = frontmatter_end(doc.lines)
    return any(line.startswith(key + ":") for line in doc.lines[1:end]) if end else False


def set_field(doc: Doc, key: str, value: str) -> None:
    end = frontmatter_end(doc.lines)
    rendered = f"{key}: {json.dumps(value, ensure_ascii=False)}"
    if end is None:
        doc.lines[0:0] = ["---", rendered, "---", ""]
    else:
        for index in range(1, end):
            if doc.lines[index].startswith(key + ": "):
                doc.lines[index] = rendered
                break
        else:
            doc.lines.insert(end, rendered)
    doc.changed = True


def section_bounds(lines: list[str], heading: str) -> tuple[int, int] | None:
    starts = [index for index, line in enumerate(lines) if line == heading]
    if not starts:
        return None
    start = starts[0]
    end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith("## ")), len(lines))
    return start, end


def section_items(doc: Doc, heading: str) -> list[int]:
    bounds = section_bounds(doc.lines, heading)
    if bounds is None:
        return []
    return [index for index in range(bounds[0] + 1, bounds[1]) if doc.lines[index].startswith("- ")]


def append_item(doc: Doc, heading: str, line: str) -> None:
    """Add a list item at the end of a managed section, creating the section in its place when missing."""
    lines = doc.lines
    bounds = section_bounds(lines, heading)
    if bounds is None:
        later = [section_bounds(lines, other) for other in SECTIONS[SECTIONS.index(heading) + 1:]]
        position = min((bound[0] for bound in later if bound), default=len(lines))
        block = [heading, "", line, ""] if position < len(lines) else [heading, "", line]
        if position > 0 and lines[position - 1] != "":
            block.insert(0, "")
        lines[position:position] = block
    else:
        items = section_items(doc, heading)
        position = items[-1] + 1 if items else bounds[0] + 2
        if not items and (bounds[0] + 1 >= len(lines) or lines[bounds[0] + 1] != ""):
            lines.insert(bounds[0] + 1, "")
        lines.insert(position, line)
    doc.changed = True


def drop_empty_section(doc: Doc, heading: str) -> None:
    bounds = section_bounds(doc.lines, heading)
    if bounds is None or section_items(doc, heading):
        return
    start, end = bounds
    del doc.lines[start:end]
    while 0 < start < len(doc.lines) and doc.lines[start - 1] == "" and doc.lines[start] == "":
        del doc.lines[start]
    while doc.lines and doc.lines[-1] == "":
        doc.lines.pop()
    doc.changed = True


def entry_line(meta: dict[str, Any], text: str) -> str:
    """One entry: its metadata as JSON in an HTML comment, then its prose. JSON holds < and > only inside strings, so
    escaping them there keeps the comment closed at the first -->, whatever the values and the prose contain. The
    metadata opens with the hash of the rest of the line, so any later change to the line shows."""
    raw = json.dumps({key: value for key, value in meta.items() if key != "hash"}, ensure_ascii=False,
                     separators=(", ", ": "))
    for character, escape in ESCAPES.items():
        raw = raw.replace(character, escape)
    line = ENTRY_HEAD + raw + ENTRY_TAIL + text
    return HASH_HEAD + crc(line) + '", ' + line[len(ENTRY_HEAD) + 1:]


# Hashes: a CRC-32 of each entry's line without its hash, and of each document's text without its hash line, written
# with every script write beside the document's count of entries. A hash that no longer matches shows a hand edit.

def crc(text: str) -> str:
    return f"{zlib.crc32(text.encode('utf-8')):08x}"


def split_hash(line: str) -> tuple[str | None, str]:
    """An entry line's hash and the line without it, or None and the line when no hash opens its metadata."""
    if line.startswith(HASH_HEAD):
        value, rest = line[len(HASH_HEAD):len(HASH_HEAD) + 8], line[len(HASH_HEAD) + 8:]
        if HASH.fullmatch(value) and rest.startswith('", '):
            return value, ENTRY_HEAD + "{" + rest[3:]
    return None, line


def entry_edited(line: str) -> bool:
    recorded, bare = split_hash(line)
    return recorded != crc(bare)


def is_entry(line: str) -> bool:
    """An entry line, well formed or not; a list item under ## Entries without one was added by hand."""
    return line.startswith(ENTRY_HEAD.rstrip())


def doc_hash(text: str) -> str:
    """The hash of a document's whole text without its hash line."""
    lines = text.split("\n")
    end = frontmatter_end(lines)
    return crc("\n".join(line for index, line in enumerate(lines)
                         if not (end and 0 < index < end and line.startswith("hash: "))))


def entry_count(doc: Doc) -> int:
    return sum(1 for index in section_items(doc, "## Entries") if is_entry(doc.lines[index]))


def recorded_count(doc: Doc) -> int | None:
    end = frontmatter_end(doc.lines)
    for line in doc.lines[1:end] if end else []:
        if line.startswith(COUNT + ": "):
            value = line[len(COUNT) + 2:]
            return int(value) if value.isascii() and value.isdigit() else None   # not "²", which int() refuses
    return None


def finish_document(doc: Doc, stamp: str) -> str:
    """The text a script writes: last_modified and the count of entries refreshed, then the hash of the rest of the
    text as the first frontmatter field, as it is first in each entry's metadata."""
    set_field(doc, "last_modified", stamp)
    set_field(doc, COUNT, entry_count(doc))
    end = frontmatter_end(doc.lines)
    doc.lines[1:end] = [line for line in doc.lines[1:end] if not line.startswith("hash: ")]
    doc.lines.insert(1, "hash: " + json.dumps(doc_hash("\n".join(doc.lines) + "\n")))
    doc.text = "\n".join(doc.lines) + "\n"
    return doc.text


def hash_problems(doc: Doc) -> list[tuple[str, int, str]]:
    """What a hand edit left for the next call to record, as (code, line, detail) findings for the lint."""
    found = []
    recorded = get_field(doc, "hash")
    if recorded is None:
        found.append(("edited", 1, "no hash; the next call records one"))
    elif recorded != doc_hash(doc.text):
        found.append(("edited", 1, "edited by hand since a script last wrote it; the next call records it"))
    count, held = recorded_count(doc), entry_count(doc)
    if count != held:
        found.append(("count", 1, f"{COUNT} is {'missing' if count is None else count}; the document holds {held}"))
    for index in section_items(doc, "## Entries"):
        line = doc.lines[index]
        if not is_entry(line):
            found.append(("unrecorded", index + 1, "added by hand; record it with an adopt call"))
        elif recorded is not None and entry_edited(line):
            found.append(("edited", index + 1, "edited by hand; the next call records it as a manual edit"))
    return found


def parse_entry(line: str, where: str) -> tuple[dict[str, Any], str]:
    line = split_hash(line)[1]
    if not line.startswith(ENTRY_HEAD) or ENTRY_TAIL not in line:
        raise Refusal("malformed_entry", f"{where} is not an entry line", fix="repair the line by hand; see the manual")
    raw, text = line[len(ENTRY_HEAD):].split(ENTRY_TAIL, 1)
    try:
        meta = json.loads(raw)
    except ValueError as exc:
        raise Refusal("malformed_entry", f"{where} has metadata that is not JSON: {exc}",
                      fix="repair the line by hand; see the manual") from exc
    if not isinstance(meta, dict) or tuple(meta) != META_KEYS:
        raise Refusal("malformed_entry", f"{where} metadata must hold {', '.join(META_KEYS)} in that order",
                      fix="repair the line by hand; see the manual")
    return meta, text


def entries(doc: Doc) -> Iterator[tuple[int, dict[str, Any], str]]:
    """Every entry, leaving a line added by hand for an adopt call."""
    for index in section_items(doc, "## Entries"):
        if is_entry(doc.lines[index]):
            meta, text = parse_entry(doc.lines[index], f"{doc.name} line {index + 1}")
            yield index, meta, text


# Document names: a project's documents in the docs folder, named <prefix>_GOTCHA[_<topic>[_<subtopic>...]].md.

def doc_name(prefix: str, chain: list[str]) -> str:
    return "_".join([*([prefix] if prefix else []), KIND, *chain]) + ".md"


def parse_name(name: str) -> tuple[str, list[str]] | None:
    """The project prefix and topic chain a document name encodes, or None when it is not a valid name."""
    if not name.endswith(".md"):
        return None
    tokens = name[:-3].split("_")
    if KIND not in tokens:
        return None
    index = tokens.index(KIND)
    prefix, chain = tokens[:index], tokens[index + 1:]
    if not all(NOUN.fullmatch(token) and token[0].isupper() for token in prefix) or len(prefix) > 3:
        return None
    if not all(WORD.fullmatch(token) for token in chain):
        return None
    return "_".join(prefix), chain


def place(chain: list[str], prefix: str = "") -> dict[str, str]:
    """The fields naming where a document sits, in frontmatter order: its Document Type, then project for a project's
    document, topic for a topic document and subtopic below the topic, each left out where it does not apply."""
    values = {TYPE_FIELD: DOCUMENT_TYPE, "project": prefix.replace("_", " ").lower(),
              "topic": chain[0] if chain else "", "subtopic": " ".join(chain[1:])}
    return {key: value for key, value in values.items() if value}


def place_lines(chain: list[str], prefix: str = "") -> list[str]:
    return [f"{key}: {json.dumps(value)}" for key, value in place(chain, prefix).items()]


def place_problems(doc: Doc, chain: list[str], prefix: str = "") -> list[str]:
    """Each field naming the document's place that differs from what its name gives, or that does not apply to it."""
    expected, found = place(chain, prefix), []
    for key in (TYPE_FIELD, "project", "topic", "subtopic"):
        if key in expected and get_field(doc, key) != expected[key]:
            found.append(f"{key} must be {expected[key]!r}, found {get_field(doc, key)!r}")
        elif key not in expected and has_field(doc, key):
            found.append(f"{key} does not apply to this document; remove it")
    return found


@dataclass
class Project:
    prefix: str
    real: Path
    portable: str
    words: str


def home_words(home: Path) -> str:
    return " ".join(folder_nouns(home.name)) or home.name


def new_file_mode() -> int:
    """The mode a new file gets under the caller's umask, such as 0o600 under umask 077."""
    umask = os.umask(0)
    os.umask(umask)
    return 0o666 & ~umask


# In the documents' folder while a write swaps its documents in. Each script has its own, as it has its own lock, so
# no script ever undoes another's write while that write runs.
JOURNAL = f".{LABEL}.write-journal.json"
OLD_JOURNAL = ".write-journal.json"   # the name all seven scripts once shared: recovered only for this kind's documents


def sync_folder(folder: Path) -> None:
    """Make the folder's new, renamed and removed entries durable. Windows gives no handle to a folder to sync, and
    NTFS logs its own folder changes."""
    if os.name == "nt":
        return
    handle = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def drop_journal(docs: Path, name: str = JOURNAL) -> None:
    """Remove a journal once what it guards is done. The folder's changes are made durable first, and the removal
    itself before anything the journal names is discarded, so a journal that survives a crash always finds the copies
    it names."""
    sync_folder(docs)
    (docs / name).unlink()
    sync_folder(docs)


def digest(path: Path) -> str | None:
    """The SHA-256 of a file's bytes; None when there is no file."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def discard(path: Path) -> None:
    """Remove one of this script's temporary files, a read-only one too: Windows refuses to remove a read-only file
    until it is made writable."""
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except PermissionError:
        if os.name != "nt":
            raise
        os.chmod(path, 0o600)
        path.unlink()


def write_journal(docs: Path, plan: list[tuple[Path, Path, Path | None]]) -> None:
    """Name each document a write is about to replace, its staged text, the copy of its original and the SHA-256 of
    both, durably, with the folder entries of all three, before the first swap."""
    entries = [{"target": target.name, "staged": temporary.name, "backup": backup.name if backup else None,
                "new": digest(temporary), "old": digest(backup) if backup else None}
               for temporary, target, backup in plan]
    with open(docs / JOURNAL, "x", encoding="utf-8") as out:
        out.write(json.dumps({"documents": entries}) + "\n")
        out.flush()
        os.fsync(out.fileno())
    sync_folder(docs)


def recover(docs: Path) -> list[str]:
    """Undo a write of this script's that stopped between its swaps, before anything else reads the documents, from
    its journal and then from the former shared one: each document goes back to its copy, one that was new is removed,
    and the staged texts, the copies and the journal go. A document changed since that write stopped is never
    overwritten: the call is refused and every file is kept. Returns the names of the documents put back."""
    return replay(docs, JOURNAL) + replay(docs, OLD_JOURNAL)


def replay(docs: Path, name: str) -> list[str]:
    journal = docs / name
    keep = f"{name} holds the plan for undoing a write that stopped, so it is kept"
    try:
        text = journal.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:   # ValueError: bytes that are not UTF-8
        raise Refusal("write_journal", f"{name} cannot be read ({error}); {keep}",
                      fix=f"make {name} readable, then send the call again") from None
    try:
        entries = json.loads(text)["documents"]
        names = [(entry["target"], entry["staged"], entry["backup"], entry.get("new"), entry.get("old"))
                 for entry in entries]
    except json.JSONDecodeError:
        # Cut short while it was written: no swap starts before the journal is whole and synced, so no document
        # changed and there is nothing to undo.
        journal.unlink()
        return []
    except (KeyError, TypeError, AttributeError):
        raise Refusal("write_journal", f"{name} is not a write plan; {keep}",
                      fix=f"read {name} and the documents it names, put each right by hand, then remove it") from None
    for target, staged, backup, new, old in names:
        # Only names in this folder: one of this script's documents, and the short temporary names write gives its
        # staged text and copy; and hashes as write records them, or none, as an earlier write left them.
        allowed = (isinstance(target, str) and Path(target).name == target and parse_name(target) is not None
                   and isinstance(staged, str) and re.fullmatch(r"\.w[^/\\]*\.tmp", staged)
                   and (backup is None or (isinstance(backup, str) and re.fullmatch(r"\.b[^/\\]*\.tmp", backup)))
                   and all(value is None or (isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value))
                           for value in (new, old)))
        if not allowed and name == OLD_JOURNAL:
            return []   # another script's write: that script recovers it
        if not allowed:
            raise Refusal("write_journal", f"{name} names a file other than a {LABEL} document and its temporary "
                          f"files; {keep}",
                          fix=f"read {name} and the documents it names, put each right by hand, then remove it")
    # A document that holds neither the text that write staged nor the original it copied was changed after the write
    # stopped, by hand or by another program: putting the copy back would lose that change.
    changed = []
    for target, staged, backup, new, old in names:
        if new is None or (backup is not None and not (docs / backup).exists()):
            continue   # no hashes to compare, or this document was already put back
        found = digest(docs / target)
        if (backup is None and found is not None and found != new) or (backup is not None and found not in (new, old)):
            changed.append(f"{target} (its original is {backup})" if backup else f"{target} (new in that write)")
    if changed:
        raise Refusal("write_journal", f"documents changed after the write {name} records stopped: "
                      f"{', '.join(changed)}; {keep}, with every copy it names",
                      fix=f"compare each document with its original and keep the text you want in the document, then "
                          f"remove {name} and the temporary files it names")
    restored = []
    try:
        for target, staged, backup, _, _ in names:
            if backup is not None and (docs / backup).exists():
                os.replace(docs / backup, docs / target)
                restored.append(target)
            elif backup is None and (docs / target).exists() and not (docs / staged).exists():
                (docs / target).unlink()   # new in that write, and swapped in before it stopped
                restored.append(target)
            discard(docs / staged)
        drop_journal(docs, name)   # the documents are back, durably, before the plan goes
    except OSError as error:
        raise Refusal("write_journal", f"putting back the documents {name} names failed ({error}); {keep}",
                      fix="make the documents and their temporary files writable, then send the call again") from None
    return restored


class Workspace:
    def __init__(self, home: Path, docs: Path) -> None:
        self.home, self.docs = home, docs
        self.cache: dict[str, Doc] = {}
        # Documents whose hand edits recording would take past their limit, left as found: name -> (the hash the
        # document recorded, its hand_edits report). A write of one records them first (write).
        self.deferred: dict[str, tuple[str | None, dict[str, Any]]] = {}

    def doc(self, name: str) -> Doc | None:
        if name not in self.cache:
            path = self.docs / name
            if not path.is_file():
                return None
            self.cache[name] = read_doc(path)
        return self.cache[name]

    def new_doc(self, name: str, lines: list[str]) -> Doc:
        path = self.docs / name
        if len(str(path)) > PATH_LIMIT or len(name) > NAME_LIMIT:
            raise Refusal("path_limit", f"{name} would pass the file system's path limit of {PATH_LIMIT} characters",
                          fix="stop and work out a new structure with the owner, suggesting more main topics and "
                              "first subtopics; see the manual")
        doc = Doc(path, lines, changed=True)
        self.cache[name] = doc
        return doc

    def home_name(self) -> str:
        return self.relative_path(self.docs / doc_name("", []))

    def home_project(self) -> Project | None:
        if self.doc(doc_name("", [])) is None:
            return None
        return Project("", self.home, ".", home_words(self.home))

    def projects(self) -> list[Project]:
        found = [project for project in [self.home_project()] if project]
        for path in sorted(self.docs.glob(f"*_{KIND}.md")) if self.docs.is_dir() else []:
            parsed = parse_name(path.name)
            if parsed is None or parsed[1] or not parsed[0]:
                continue
            doc = self.doc(path.name)
            value = get_field(doc, "path") if doc else None
            if not value:
                raise Refusal("malformed_document", f"{path.name} has no path in its frontmatter",
                              fix="restore the path field by hand; see the manual")
            real = expand(value, self.home, f"{path.name} path", literal=True)
            found.append(Project(parsed[0], real, value, parsed[0].replace("_", " ")))
        return found

    def resolve(self, value: Any) -> Project:
        """The project a path belongs to: the deepest known project folder at or above it."""
        real = expand(value, self.home)
        owners = [project for project in self.projects() if inside(real, project.real)]
        if not owners:
            raise Refusal("unknown_project", f"{value} belongs to no project with {LABEL} documents", "path",
                          "create the project's document first: {\"action\": \"create\", \"path\": <project folder>}")
        return max(owners, key=lambda project: len(str(project.real)))

    def tree(self, project: Project) -> dict[str, Doc]:
        names = [path.name for path in self.docs.glob("*.md")] + list(self.cache)
        tree = {}
        for name in dict.fromkeys(names):
            parsed = parse_name(name)
            if parsed and parsed[0] == project.prefix:
                doc = self.doc(name)
                if doc is not None:
                    tree[name] = doc
        return tree

    def write(self) -> list[str]:
        """Stage every changed document beside its target, each in a temporary file created for it alone with the
        document's own mode, then swap them all in. A failure while staging leaves every document as it was; a failure
        while swapping puts back the documents already swapped, so the next call sees the tree as it was."""
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        changed = [doc for doc in self.cache.values() if doc.changed]
        # No document is written past its limit, and none gets a new hash over hand edits not yet recorded: a document
        # left as found for its hand edits has them recorded in its final lines first, and is refused when they still
        # would not fit. A call that changes only other documents goes on.
        for doc in changed:
            held = self.deferred.get(doc.name)
            if held is not None:
                record_doc(doc, held[0], dt.date.today().isoformat(), held[1])
                if full(doc.lines):
                    raise Refusal("document_full", f"{doc.name} has hand edits that recording would take past its line "
                                  "or size limit, so this call writes nothing",
                                  fix="move entries out of it by hand, then send the call again")
                held[1].pop("not_recorded", None)
                del self.deferred[doc.name]
            elif full(doc.lines):
                raise Refusal("document_full", f"{doc.name} would pass its line or size limit, so this call writes "
                              "nothing", fix="move entries out of it by hand, then send the call again")
        staged = []
        try:
            for doc in changed:
                text = finish_document(doc, stamp)
                if "\r" in text or EM_DASH in text:
                    raise Refusal("document_text", f"{doc.name} would hold a carriage return or an em dash",
                                  fix="repair the document by hand; see the manual")
                # A short name of its own, so a long document name never makes the temporary name too long.
                handle, name = tempfile.mkstemp(prefix=".w", suffix=".tmp", dir=doc.path.parent)
                staged.append((Path(name), doc.path))
                with os.fdopen(handle, "wb") as out:
                    out.write(text.encode("utf-8"))
                    out.flush()
                    # An existing document keeps its mode; a new one gets the mode the caller's umask gives a new
                    # file. The mode is set before the sync, while this descriptor still writes the file.
                    os.chmod(name, doc.path.stat().st_mode & 0o7777 if doc.path.exists() else new_file_mode())
                    os.fsync(out.fileno())
        except BaseException:
            for temporary, _ in staged:
                with contextlib.suppress(OSError):
                    discard(temporary)
            raise
        # Every document's original is copied aside, and a journal naming each document, its staged text and its
        # copy is written, before the first swap. A failure puts the originals back by renaming each copy over its
        # document, never by rewriting it, so a failed restore leaves a whole file and names the copy; a call stopped
        # between two swaps is undone by the next call, which finds the journal (recover), so a change across
        # documents, such as a move, is all or none.
        plan, copies = [], []
        try:
            for temporary, target in staged:
                backup = None
                if target.exists():
                    # The copy gets the original's bytes, mode and times, and is synced, through the descriptor that
                    # created it: a read-only original is copied as it is, and its copy is never reopened to write.
                    handle, name = tempfile.mkstemp(prefix=".b", suffix=".tmp", dir=target.parent)
                    backup = Path(name)
                    copies.append(backup)
                    with os.fdopen(handle, "wb") as out, open(target, "rb") as original:
                        shutil.copyfileobj(original, out)
                        out.flush()
                        shutil.copystat(target, backup)
                        os.fsync(out.fileno())
                plan.append((temporary, target, backup))
            write_journal(self.docs, plan)
        except BaseException:
            for leftover in [temporary for temporary, _ in staged] + copies:
                with contextlib.suppress(OSError):
                    discard(leftover)
            with contextlib.suppress(OSError):
                (self.docs / JOURNAL).unlink()
            raise
        swapped, pending = [], None
        try:
            for temporary, target, backup in plan:
                pending = backup
                os.replace(temporary, target)
                swapped.append((target, backup))
                pending = None
        except BaseException:
            kept = []
            for target, backup in reversed(swapped):
                try:
                    if backup is None:
                        target.unlink()
                    else:
                        os.replace(backup, target)
                except OSError:
                    kept.append(f"{backup.name} for {target.name}" if backup is not None
                                else f"{target.name}, new in this write")
            done = {target for target, _ in swapped}
            unswapped = [backup for _, target, backup in plan if target not in done and backup is not None]
            for leftover in [temporary for temporary, _ in staged] + unswapped:
                with contextlib.suppress(OSError):
                    discard(leftover)
            if kept:
                # The journal stays: it is the plan the next call follows to put these back.
                raise Refusal("rollback_incomplete", "a document could not be replaced, and putting back the ones "
                              f"already replaced failed too: {', '.join(kept)}; {JOURNAL} keeps the plan, and the "
                              "next call puts them back",
                              fix="make the documents writable, then send any call again") from None
            with contextlib.suppress(OSError):   # everything swapped is back: nothing is left to undo
                drop_journal(self.docs)
            raise
        # The swaps are durable before the plan goes, and the plan's removal before any copy goes: a journal that
        # survives a crash always has the copies it names, and a write that replied ok stays written.
        drop_journal(self.docs)
        for _, backup in swapped:
            if backup is not None:
                with contextlib.suppress(OSError):
                    discard(backup)
        return [doc.name for doc in changed]

    def relative_path(self, path: Path) -> str:
        return portable(path, self.home)

    def relative(self, doc: Doc) -> str:
        return self.relative_path(doc.path)


# Triggers: a document's default description gives the condition for opening it. A project's or topic's document
# names its project and topics first, so no two routes in one document share a sentence.
CONDITION = ("an agent breaks an owner instruction or rule, takes a logical shortcut to avoid an instruction or rule, "
             "acts on an unverified assumption, or contradicts its own plan.")


def trigger(project: Project, chain: list[str]) -> str:
    subject = " ".join([project.words, *chain] if project.prefix else chain)
    return f"Open when working on {subject} and {CONDITION}" if subject else f"Open when {CONDITION}"


def new_document(workspace: Workspace, project: Project, chain: list[str]) -> Doc:
    name = doc_name(project.prefix, chain)
    title = f"# {project.words} {LABEL}" + (f": {' '.join(chain)}" if chain else "")
    lines = ["---", *place_lines(chain, project.prefix), f"description: {json.dumps(trigger(project, chain))}",
             f"path: {json.dumps(project.portable)}", "---", "", title]
    return workspace.new_doc(name, lines)


# Fields: every field is required, unknown fields are refused, and text is one line without characters the entry
# format or the project's text rules forbid. The same checks serve the calls and custom_lint_gotcha.py.

SCHEMA = {
    "create": {"action": "create", "path": "the project's folder; '.' or the home folder for the home GOTCHA.md",
               "nouns": "only when a reply asks for it: 1 to 3 words naming the project"},
    "add": {"action": "add", "path": "a folder in the project", "status": list(STATUSES), "priority": list(PRIORITIES),
            "date": "YYYY-MM-DD, the local date of the cited record, or the day a skill default is written",
            "source": [{"log": "the session log's absolute path, or one starting with an environment variable or ~",
                        "line": "the line of the record where the mistake is visible, counting from 1",
                        "words": f"an exact excerpt of that record's text, one line of at most {EXCERPT_LIMIT} characters"},
                       {"path": "the skill's defaults file's absolute path, or one starting with an environment "
                                "variable or ~", "line": "the line the default is written on, counting from 1",
                        "words": "the line's first six words exactly as written, or all of a shorter line"}],
            "topic": "one lowercase word, always given",
            "subtopic": ["lowercase words, one per level; [] only while no other entry has this topic"],
            "failure": dict(FAILURE_MODES),
            "codebase": ["the related files, relative to the project folder with forward slashes; [] when none"],
            "tests": ["commands of one line each that check the mitigation, or none"], "text": "the entry prose, one line"},
    "update": {"action": "update", "path": "a folder in the project", "id": "the entry's id of 12 characters",
               "set": {"status": list(STATUSES), "priority": list(PRIORITIES), "failure": ["MAST failure mode names, as add lists them"],
                       "repeats": "a corrected count, a whole number from 0",
                       "codebase": ["the related files"], "tests": ["commands of one line each"],
                       "subtopic": ["the new subtopic levels; the entry moves to the deepest document of its topics"],
                       "text": "the new prose; give one or more of these eight, the rest stay as recorded"}},
    "repeat": {"action": "repeat", "path": "a folder in the project",
               "id": "the entry's id of 12 characters; adds one to its repeats each time the same mistake happens again"},
    "frontmatter": {"action": "frontmatter", "path": "a folder in the project",
                    "topic": "the document's topic, or null for the project's main document",
                    "subtopic": ["the document's subtopics, [] for a topic document"],
                    "description": "the trigger sentence, starting with Open and ending with a period"},
}


def require(call: dict[str, Any], required: tuple[str, ...], optional: tuple[str, ...] = ()) -> None:
    unknown = sorted(set(call) - set(required) - set(optional))
    if unknown:
        raise Refusal("unknown_field", f"unknown field {unknown[0]}", unknown[0], f"use only {', '.join(required)}")
    missing = [field for field in required if field not in call]
    if missing:
        raise Refusal("missing_field", f"missing field {missing[0]}", missing[0], f"give every one of {', '.join(required)}")


def full(lines: list[str]) -> bool:
    """Whether a document of these lines passes its line limit or its size limit as finish_document writes it: a copy
    is finished, with its hash, last_modified and refreshed count, and measured. A document of exactly the limit fits."""
    if lines[:1] == ["---"] and frontmatter_end(lines):
        probe = Doc(Path(PROBE_NAME), list(lines))
        finish_document(probe, PROBE_STAMP)
        lines = probe.lines
    return len(lines) > MAX_LINES or sum(len(line) + 1 for line in lines) > MAX_CHARS


PROBE_NAME = "probe.md"                  # the copy full() finishes is never written
PROBE_STAMP = "2000-01-01T00:00:00Z"     # the width of every last_modified finish_document writes


def one_line(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise Refusal("invalid_value", f"{field} must be nonempty text without surrounding spaces", field)
    if len(f"x{value}x".splitlines()) > 1:   # every separator read_doc's line split would split at
        raise Refusal("invalid_value", f"{field} must be one line", field)
    if "\0" in value:   # no file system holds it in a path, and realpath raises on it
        raise Refusal("invalid_value", f"{field} must not hold a NUL character", field)
    if EM_DASH in value:
        raise Refusal("invalid_value", f"{field} has an em dash, which the project's text rules forbid", field,
                      "use a comma, colon, semicolon or parentheses instead")
    return value


def word(value: Any, field: str) -> str:
    if not isinstance(value, str) or not WORD.fullmatch(value):
        raise Refusal("invalid_value", f"{field} must be one lowercase word of letters and digits, starting with a letter",
                      field, "no spaces, hyphens or underscores; one word per level")
    return value


def subtopics(value: Any, field: str = "subtopic") -> list[str]:
    """Subtopic levels: [] while no other entry of the tree has the same topic, which topic_shared checks."""
    if not isinstance(value, list):
        raise Refusal("invalid_value", f"{field} must be a list of words, one per level, [] for none", field)
    return [word(item, f"{field}[{n}]") for n, item in enumerate(value)]


def tests_of(value: Any, field: str = "tests") -> list[str]:
    if not isinstance(value, list):
        raise Refusal("invalid_value", f"{field} must be a list of commands of one line each, [] when there are none", field)
    return [one_line(item, f"{field}[{n}]") for n, item in enumerate(value)]


def choice(value: Any, options: tuple[str, ...], field: str) -> str:
    if value not in options:
        raise Refusal("invalid_value", f"{field} must be one of {', '.join(options)}", field)
    return value


def calendar_date(value: Any, field: str = "date") -> str:
    try:
        if not isinstance(value, str) or not DATE.fullmatch(value):
            raise ValueError
        dt.date.fromisoformat(value)
    except ValueError:
        raise Refusal("invalid_value", f"{field} must be a calendar date written YYYY-MM-DD", field) from None
    return value


def identifier_of(value: Any, field: str = "id") -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise Refusal("invalid_value", f"{field} must be the entry's 12 lowercase hexadecimal characters", field)
    return value


def source_shape(value: Any, field: str = "source") -> str:
    """Which of the three sources a value is, once its fields check out: "session" for the session log line it came
    from, "default" for the line of a skill's defaults file it was written from, "manual" for a hand edit a call found."""
    keys = sorted(value) if isinstance(value, dict) else None
    if keys == ["manual edit"]:
        if value["manual edit"] != MANUAL_EDIT["manual edit"]:
            raise Refusal("invalid_value", f'{field}["manual edit"] must be {json.dumps(MANUAL_EDIT["manual edit"])}',
                          f"{field}.manual edit")
        return "manual"
    if keys not in (["line", "log", "words"], ["line", "path", "words"]):
        raise Refusal("invalid_value", f"{field} must hold exactly log, line and words; path, line and words for a skill "
                      'default; or "manual edit" for a hand edit', field)
    place = "log" if "log" in value else "path"
    if type(value["line"]) is not int or value["line"] < 1:
        raise Refusal("invalid_value", f"{field}.line must be a positive integer", f"{field}.line")
    words = value["words"]
    if not isinstance(words, str) or not words.strip() or words != words.strip() or "\n" in words or "\r" in words \
            or len(words) > EXCERPT_LIMIT:
        raise Refusal("invalid_value", f"{field}.words must be an exact excerpt of one line of the record, without "
                      f"surrounding spaces, of at most {EXCERPT_LIMIT} characters", f"{field}.words")
    if not isinstance(value[place], str) or not value[place].strip() or "\n" in value[place] or "\0" in value[place]:
        what = "the session log's path" if place == "log" else "the defaults file's path"
        raise Refusal("invalid_value", f"{field}.{place} must be {what}", f"{field}.{place}")
    return "session" if place == "log" else "default"


def failures_of(value: Any, field: str = "failure") -> list[str]:
    """One or more MAST failure modes, each by its name in the study and named once."""
    if not isinstance(value, list) or not value:
        raise Refusal("invalid_value", f"{field} must be a list of one or more MAST failure mode names", field,
                      "name the modes the mistake shows, such as [\"No or Incomplete Verification\"]; run --schema "
                      "for every name and its category")
    for n, item in enumerate(value):
        if item not in FAILURE_MODES:
            raise Refusal("invalid_value", f"{field}[{n}] is not a MAST failure mode name", f"{field}[{n}]",
                          "use one of " + ", ".join(FAILURE_MODES))
    if len(set(value)) != len(value):
        raise Refusal("invalid_value", f"{field} names a failure mode more than once", field, "name each mode once")
    return value


def repeats_of(value: Any, field: str = "repeats") -> int:
    """How many times the same mistake happened again after it was recorded: a whole number from 0."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise Refusal("invalid_value", f"{field} must be a whole number from 0", field,
                      "count the times the mistake happened again; the repeat action adds one")
    return value


def codebase_shape(value: Any, field: str = "codebase") -> list[str]:
    """The related files as written: paths relative to the project folder, with forward slashes, each named once."""
    if not isinstance(value, list):
        raise Refusal("invalid_value", f"{field} must be a list of the related files, [] when no file is implicated", field)
    seen = set()
    for n, item in enumerate(value):
        name = f"{field}[{n}]"
        one_line(item, name)
        if "\\" in item or item.startswith("/") or re.match(r"[A-Za-z]:", item) or \
                any(part in ("", ".", "..") for part in item.split("/")):
            raise Refusal("invalid_value", f"{name} must be a path relative to the project folder, with forward slashes",
                          name, "write it like src/module.py, without .., a drive or a leading slash")
        key = os.path.normcase(item)
        if key in seen:
            raise Refusal("invalid_value", f"{name} repeats {item}", name, "name each file once")
        seen.add(key)
    return value


def missing_files(files: list[str], project: Path) -> list[tuple[int, str]]:
    problems = []
    for n, item in enumerate(files):
        real = Path(os.path.realpath(project / item))
        if not inside(real, project):
            problems.append((n, f"{item} leads outside the project folder"))
        elif not real.is_file():
            problems.append((n, f"{item} is not a file in the project folder"))
    return problems


def codebase_of(value: Any, project: Path, field: str = "codebase") -> list[str]:
    files = codebase_shape(value, field)
    for n, problem in missing_files(files, project):
        raise Refusal("codebase_missing", problem, f"{field}[{n}]", "name files that exist in the project folder")
    return files


def live_problems(meta: dict[str, Any], project: Path) -> list[str]:
    """What an entry's related files say against the project folder now: a file moved or removed since."""
    files = meta.get("codebase")
    if not isinstance(files, list) or not all(isinstance(item, str) for item in files):
        return []
    valid = []
    for item in files:   # a path that fails its shape check is reported by meta_problems, never looked up
        try:
            codebase_shape([item])
        except Refusal:
            continue
        valid.append(item)
    return [problem for _, problem in missing_files(valid, project)]


VALIDATORS: dict[str, Callable[[Any, str], Any]] = {
    "id": identifier_of,
    "path": lambda value, field: one_line(value, field),
    "status": lambda value, field: choice(value, STATUSES, field),
    "priority": lambda value, field: choice(value, PRIORITIES, field),
    "date": calendar_date,
    "source": source_shape,
    "topic": word,
    "subtopic": subtopics,
    "failure": failures_of,
    "repeats": repeats_of,
    "codebase": codebase_shape,
    "tests": tests_of,
}


def meta_problems(meta: dict[str, Any], text: str) -> list[str]:
    """What is wrong with an entry's recorded values, by the same checks a call's values pass."""
    problems = []
    for key, check in VALIDATORS.items():
        try:
            check(meta[key], key)
        except Refusal as refusal:
            problems.append(refusal.message)
    try:
        one_line(text, "text")
    except Refusal as refusal:
        problems.append(refusal.message)
    if isinstance(meta.get("source"), dict) and isinstance(meta["source"].get("log"), str):
        log = meta["source"]["log"]
        absolute = PurePosixPath(log).is_absolute() or PureWindowsPath(log).is_absolute()
        if not absolute or not log.lower().endswith(".jsonl"):
            problems.append("source.log must be an absolute path to a .jsonl session log")
    if isinstance(meta.get("source"), dict) and isinstance(meta["source"].get("path"), str):
        path = meta["source"]["path"]
        if not (PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute()):
            problems.append("source.path must be an absolute path to the defaults file")
    return problems


# Skill defaults and manual edits: two sources every document kind shares. An entry written from a skill's defaults
# file cites that file's path, the line and that line's first six words. An entry a call found edited by hand cites
# the manual edit, whose time stamp waits for research; only the script writes one, when it records the edit or adopts
# a line added by hand, so a call that gives one is refused.

ADOPTING = False


def opening(text: str, words: int = 6) -> str:
    """A line's first six words exactly as written, or all of a shorter line."""
    first = text.lstrip()
    runs = list(re.finditer(r"\S+", first))
    return first[: runs[min(words, len(runs)) - 1].end()] if runs else ""


def check_default(source: dict[str, Any], by_hand: bool = False) -> dict[str, Any]:
    """A skill default's citation, checked against the defaults file. A saved one (by_hand) holds when an update of the
    skill moved the default: its words open exactly one line of the file, which it then cites."""
    path = Path(source["path"]) if by_hand else expand_text(source["path"], "source.path")
    if not path.is_absolute():
        raise Refusal("invalid_value", "source.path must be an absolute path to the defaults file", "source.path")
    if not path.is_file():
        raise Refusal("source_missing", f"{source['path']} does not exist", "source.path",
                      "cite the skill's defaults file on disk")
    lines = path.read_text(encoding="utf-8").split("\n")
    line = source["line"]
    if by_hand and (line > len(lines) or opening(lines[line - 1]) != source["words"]):
        moved = [number for number, text in enumerate(lines, 1) if text.strip() and opening(text) == source["words"]]
        line = moved[0] if len(moved) == 1 else line
    if line > len(lines) or not lines[line - 1].strip():
        raise Refusal("source_line", f"line {line} of {path.name} holds no default", "source.line",
                      "cite the line the default is written on")
    expected = opening(lines[line - 1])
    if source["words"] != expected:
        raise Refusal("source_words", f"line {line} of {path.name} opens with {expected!r}", "source.words",
                      f"use words {json.dumps(expected, ensure_ascii=False)}")
    return {"path": Path(os.path.realpath(path)).as_posix(), "line": line, "words": source["words"]}


def check_shared(source: Any, kind: str, by_hand: bool) -> dict[str, Any] | None:
    """The recorded form of a skill default or a manual edit, or None for a session source, which each kind checks."""
    if kind == "manual":
        if not (by_hand or ADOPTING):
            raise Refusal("source_manual", "a manual edit is recorded by the script when it finds a hand edit, never "
                          "given in a call", "source", "give the session record or the skill default it comes from")
        return json.loads(json.dumps(MANUAL_EDIT))
    if kind == "default":
        return check_default(source, by_hand)
    return None


# Sources: an entry's source is the session log record where the mistake is visible, usually the assistant's text,
# sometimes a tool's output or an owner's message: its log, its line and an exact excerpt of its text, which finds the record again if the
# line number ever changes.

def log_path(value: str, expand: bool = True) -> Path:
    path = expand_text(value, "source.log") if expand else Path(value)
    if not path.is_absolute() or path.suffix.lower() != ".jsonl":
        raise Refusal("invalid_value", "source.log must be an absolute path to a .jsonl session log", "source.log")
    if not path.is_file():
        raise Refusal("source_missing", f"{value} does not exist", "source.log", "cite a session log on disk")
    real = Path(os.path.realpath(path))
    if real.suffix.lower() != ".jsonl":   # the path saved is the real one, which the lint checks again on reading
        raise Refusal("invalid_value", f"{value} leads to {real.name}, not a .jsonl session log", "source.log",
                      "cite the session log itself")
    return real


def record_texts(record: Any) -> list[str]:
    """Every string value in a decoded log record, which holds its text wherever the harness put it."""
    found, stack = [], [record]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return found


def holds(record: Any, words: str) -> bool:
    return any(words in text for text in record_texts(record))


def record_at(path: Path, line: int) -> dict[str, Any] | None:
    with path.open("rb") as handle:
        for number, raw in enumerate(handle, 1):
            if number == line:
                try:
                    record = json.loads(raw)
                except ValueError:
                    return None
                return record if isinstance(record, dict) else None
    return None


def excerpt_lines(path: Path, words: str, limit: int = 3) -> list[int]:
    """The first lines whose record holds the excerpt, which locate a record whose line number changed."""
    probe = max(re.findall(r"[A-Za-z0-9 ]+", words), key=len, default="").strip().encode("utf-8")
    found = []
    with path.open("rb") as handle:
        for number, raw in enumerate(handle, 1):
            if len(probe) >= 4 and probe not in raw and b"\\u" not in raw:   # an escape can hide the probe's characters
                continue
            try:
                record = json.loads(raw)
            except ValueError:
                continue
            if holds(record, words):
                found.append(number)
                if len(found) == limit:
                    break
    return found


def check_source(source: Any, date: str, by_hand: bool = False, copies: Path | None = None) -> dict[str, Any]:
    """The source as it is recorded, once checked against what it cites; by_hand accepts a manual edit, for the lint.
    copies, for the lint, is the session log copies folder: when the live log no longer holds the cited record at its
    line, because the log was rewritten after the source cited it, a copy there may hold it: the one of the same name, or
    one started after a Codex history format change."""
    shared = check_shared(source, source_shape(source), by_hand)
    if shared is not None:
        return shared
    log, line, words = source["log"], source["line"], source["words"]
    # A saved citation holds the real path, read as written; a new one may use variables and ~, expanded once.
    literal = Path(log) if by_hand and isinstance(log, str) else None
    try:
        path = log_path(log) if literal is None else log_path(str(literal), expand=False)
    except Refusal as refusal:
        # The live log is gone: a copy kept for the lint may still hold the record.
        if refusal.error != "source_missing" or copies is None:
            raise
        path = Path(os.path.realpath(literal if literal is not None else expand_text(log, "source.log")))
        unreadable: list[str] = []
        if any(copy_holds(copy, line, words, date, unreadable) for copy in log_copies(path, copies)):
            return {"log": path.as_posix(), "line": line, "words": words}
        raise unread(refusal, unreadable)
    try:
        try:
            check_record(path, line, words, date)
        except OSError as error:   # a live log that cannot be read: a copy may still hold the citation
            raise Refusal("source_unreadable", f"{path.name} cannot be read ({error.strerror or error})", "source.log",
                          "make the session log readable, then send the call again") from None
    except Refusal as refusal:
        unreadable = []
        if not any(Path(os.path.realpath(copy)) != path and copy_holds(copy, line, words, date, unreadable)
                   for copy in log_copies(path, copies)):
            raise unread(refusal, unreadable)
    return {"log": path.as_posix(), "line": line, "words": words}


COPIER = None   # session-log-copy.py, loaded when a numbered copy is first weighed


def log_copier() -> Any:
    """session-log-copy.py, beside this script or one folder up as in the skill, loaded once: the copier decides
    which files open one session."""
    global COPIER
    if COPIER is None:
        path = next((folder / "session-log-copy.py" for folder in (HERE, HERE.parent)
                     if (folder / "session-log-copy.py").is_file()), None)
        if path is None:
            raise Refusal("tool_missing", f"session-log-copy.py is neither beside {Path(__file__).name} nor one folder up",
                          fix="restore session-log-copy.py in the skill's scripts folder; see the manual")
        spec = importlib.util.spec_from_file_location("session_log_copy", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        COPIER = module
    return COPIER


def log_copies(path: Path, copies: Path | None) -> list[Path]:
    """A session log's copies in the copies folder: the files of the same name under it, then the copies
    session-log-copy.py starts after a Codex history format change, <stem>.format-<n><suffix>, by number. A numbered
    copy counts only when it opens the same Codex session as a copy of the same name or the live log, by session id and
    opening time, as the copier decides it: another session's log can carry such a name when given with --log."""
    if copies is None or not copies.is_dir():
        return []
    same = sorted(found for found in copies.rglob(glob.escape(path.name)) if found.is_file())   # [ ] * ? as written
    family = same + ([path] if path.is_file() else [])
    pattern = re.compile(re.escape(path.stem) + r"\.format-([2-9]|[1-9][0-9]+)" + re.escape(path.suffix))
    later = []
    for found in copies.rglob(f"{glob.escape(path.stem)}.format-*{glob.escape(path.suffix)}"):
        match = pattern.fullmatch(found.name)
        if match and found.is_file() and any(log_copier().same_session(member, found) for member in family):
            later.append((int(match.group(1)), str(found), found))
    return same + [found for _, _, found in sorted(later)]


def unread(refusal: Refusal, unreadable: list[str]) -> Refusal:
    """The refusal, naming the session log copies that could not be read, when there were any."""
    if unreadable:
        refusal.message += "; copies that could not be read: " + ", ".join(unreadable)
    return refusal


def copy_holds(copy: Path, line: int, words: str, date: str, unreadable: list[str] | None = None) -> bool:
    """Whether a session log copy holds the cited record where the source says."""
    try:
        check_record(copy, line, words, date)
    except Refusal:
        return False
    except OSError as error:   # one copy that cannot be read never hides a later one that holds the citation
        if unreadable is not None:
            unreadable.append(f"{copy.name} ({error.strerror or error})")
        return False
    return True


def check_record(path: Path, line: int, words: str, date: str) -> None:
    """Refuse unless line `line` of the log at path is a record that holds words and was written on date."""
    record = record_at(path, line)
    if record is None or not holds(record, words):
        where = excerpt_lines(path, words)
        found = f"the excerpt is at line {', '.join(map(str, where))}" if where else "the excerpt is in no record"
        raise Refusal("source_words", f"line {line} of {path.name} does not hold {words!r}", "source.words",
                      f"{found}; cite the line of the record where the mistake is visible, with an exact excerpt of its text")
    try:
        moment = dt.datetime.fromisoformat(str(record.get("timestamp")).replace("Z", "+00:00"))
    except ValueError:
        raise Refusal("source_time", f"the record at line {line} of {path.name} has no timestamp", "source.line",
                      "cite a record that has one") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    sent = moment.astimezone().date().isoformat()
    if sent != date:
        raise Refusal("source_date", f"the record was written on {sent}, not {date}", "date", f"use date {sent}")


# Actions.

def find_entry(tree: dict[str, Doc], identifier: str) -> tuple[Doc, int, dict[str, Any], str] | None:
    for doc in tree.values():
        for index, meta, text in entries(doc):
            if meta["id"] == identifier:
                return doc, index, meta, text
    return None


def topic_shared(tree: dict[str, Doc], meta: dict[str, Any]) -> None:
    """Refuse an entry that shares its topic with another entry of the tree unless every entry with that topic names a
    subtopic: an entry alone in its topic needs none."""
    others = [found for doc in tree.values() for _, found, _ in entries(doc)
              if found["topic"] == meta["topic"] and found["id"] != meta["id"]]
    if others and not meta["subtopic"]:
        raise Refusal("subtopic_required", f"topic {meta['topic']} is also the topic of "
                      f"{', '.join(found['id'] for found in others)}", "subtopic",
                      "give this entry a subtopic; every entry that shares a topic names one")
    bare = [found["id"] for found in others if not found["subtopic"]]
    if bare:
        raise Refusal("subtopic_required", f"{', '.join(bare)} share topic {meta['topic']} without a subtopic",
                      "subtopic", "give each of them a subtopic with update first, then send this call again")


def rebalance(workspace: Workspace, project: Project, tree: dict[str, Doc], start: Doc) -> tuple[list[str], int]:
    """Break out every document that passes the limit by the next level of its entries' topics, as often as needed."""
    queue, created, moved = [start], [], 0
    while queue:
        doc = queue.pop(0)
        if not full(doc.lines):
            continue
        chain = parse_name(doc.name)[1]
        depth = len(chain)
        groups: dict[str, list[int]] = {}
        for index, meta, _ in entries(doc):
            path = [meta["topic"], *meta["subtopic"]]
            if len(path) > depth and path[:depth] == chain:
                groups.setdefault(path[depth], []).append(index)
        if not groups:
            raise Refusal("document_full", f"{doc.name} would pass 100 lines or its size limit and its entries go no deeper", "subtopic",
                          "give this entry a deeper subtopic, or work out a new structure with the owner; see the manual")
        lines_by_group = {key: [doc.lines[index] for index in indexes] for key, indexes in groups.items()}
        for index in sorted((index for indexes in groups.values() for index in indexes), reverse=True):
            del doc.lines[index]
        for key, lines in lines_by_group.items():
            name = doc_name(project.prefix, [*chain, key])
            child = tree.get(name)
            if child is None:
                child = tree[name] = new_document(workspace, project, [*chain, key])
                append_item(doc, "## Topics", f"- [{key}]({name}): {trigger(project, [*chain, key])}")
                created.append(workspace.relative(child))
            for line in lines:
                append_item(child, "## Entries", line)
            moved += len(lines)
            queue.append(child)
        drop_empty_section(doc, "## Entries")
        doc.changed = True
        if full(doc.lines):
            raise Refusal("document_full", f"{doc.name} would still pass 100 lines or its size limit with its topics broken out",
                          "topic", "work out a new structure with the owner; see the manual")
    return created, moved


def tool_documents(workspace: Workspace) -> list[Doc]:
    """Every document of this kind in the docs folder, whichever project it belongs to."""
    names = sorted(path.name for path in workspace.docs.glob("*.md")) if workspace.docs.is_dir() else []
    return [doc for name in names if parse_name(name) is not None and (doc := workspace.doc(name)) is not None]


def record_doc(doc: Doc, recorded: str | None, today: str, report: dict[str, Any]) -> None:
    """Record one document's hand edits in its lines: when the document had a hash, each entry whose hash no longer
    matches takes the manual edit as its source and today as its date; every edited entry gets its hash again. The
    report gets the ids recorded, the lines added by hand and the malformed lines."""
    report["edited"], report["added"], report["malformed"] = [], [], []
    for index in section_items(doc, "## Entries"):
        line = doc.lines[index]
        if not is_entry(line):
            report["added"].append({"line": index + 1, "text": line[2:]})
            continue
        if not entry_edited(line):
            continue
        try:
            meta, text = parse_entry(line, f"{doc.name} line {index + 1}")
        except Refusal:
            report["malformed"].append(index + 1)
            continue
        if recorded is not None:
            meta["source"], meta["date"] = json.loads(json.dumps(MANUAL_EDIT)), today
            report["edited"].append(meta["id"])
        doc.lines[index] = entry_line(meta, text)


def record_hand_edits(workspace: Workspace) -> list[dict[str, Any]]:
    """Record what was edited by hand since a script last wrote, before a call does anything else. In a document whose
    hash no longer matches, each entry whose hash no longer matches takes the manual edit as its source and the day it
    was found as its date; a line added by hand waits for an adopt call; and the report gives the count of entries the
    document recorded beside the count it holds. A document without a hash was last written before hashes: it gets its
    hashes and count, and no edit is recorded."""
    found, today = [], dt.date.today().isoformat()
    for doc in tool_documents(workspace):
        recorded = get_field(doc, "hash")
        if recorded is not None and recorded == doc_hash(doc.text):
            continue
        report: dict[str, Any] = {"document": workspace.relative(doc), "count": [recorded_count(doc), entry_count(doc)]}
        as_found = list(doc.lines)
        record_doc(doc, recorded, today, report)
        doc.changed = True
        if full(doc.lines):
            # Written now, it would pass its limit: left as found, and the report says so. The edits stay unrecorded,
            # and a write of this document in the same call records them first, or is refused (Workspace.write).
            doc.lines[:] = as_found
            doc.changed = False
            report["not_recorded"] = "recording these edits would take the document past its line or size limit, so it is left as found; move entries out of it by hand, then send a call again"
            workspace.deferred[doc.name] = (recorded, report)
        if recorded is not None or "not_recorded" in report:
            found.append(report)
    if any(doc.changed for doc in workspace.cache.values()):
        workspace.write()
    return found


def do_adopt(workspace: Workspace, call: dict[str, Any]) -> dict[str, Any]:
    """Record a line added by hand under ## Entries as an entry. The call gives the line's text and every other field
    add takes except date and source; the entry cites the manual edit, dated the day it is adopted."""
    global ADOPTING
    for field in ("date", "source"):
        if field in call:
            raise Refusal("unknown_field", f"unknown field {field}", field, "adopt records the manual edit itself")
    if "text" not in call:
        raise Refusal("missing_field", "missing field text", "text", "give the text of the line added by hand")
    text = one_line(call["text"], "text")
    found = [(doc, index) for doc in workspace.tree(workspace.resolve(call.get("path"))).values()   # the call's project only
             for index in section_items(doc, "## Entries")
             if doc.lines[index] == "- " + text]
    if len(found) != 1:
        raise Refusal("unknown_line", f"{len(found)} lines added by hand read '- {text}'", "text",
                      "give the text of one line added by hand, as the reply's hand_edits or the lint shows it")
    doc, index = found[0]
    del doc.lines[index]
    doc.changed = True
    ADOPTING = True
    try:
        reply = ACTIONS["add"](workspace, {**call, "action": "add", "date": dt.date.today().isoformat(),
                                           "source": json.loads(json.dumps(MANUAL_EDIT))})
    finally:
        ADOPTING = False
    return {**reply, "action": "adopt"}


def do_create(workspace: Workspace, call: dict[str, Any]) -> dict[str, Any]:
    require(call, ("action", "path"), ("nouns",))
    real = expand(call["path"], workspace.home)
    home_doc_name = doc_name("", [])
    if same(real, workspace.home):
        if "nouns" in call:
            raise Refusal("nouns_not_needed", f"the home project's document is {home_doc_name}", "nouns", "leave out nouns")
        if workspace.doc(home_doc_name) is not None:
            raise Refusal("exists", f"the home project already has {workspace.home_name()}", "path",
                          "add entries with {\"action\": \"add\", \"path\": \".\", ...}")
        doc = new_document(workspace, Project("", workspace.home, ".", home_words(workspace.home)), [])
        workspace.write()
        return {"ok": True, "action": "create", "document": workspace.relative(doc), "path": ".", "lines": len(doc.lines)}
    projects = workspace.projects()
    owners = [project for project in projects if inside(real, project.real)]
    owner = max(owners, key=lambda project: len(str(project.real))) if owners else None
    if owner is not None and same(owner.real, real):
        raise Refusal("exists", f"{owner.portable} already has {doc_name(owner.prefix, [])}", "path",
                      "add entries with this path")
    if owner is not None and owner.prefix:
        raise Refusal("inside_project", f"this folder is inside the project at {owner.portable}", "path",
                      f"send the call again with path {owner.portable}")
    repository = repository_root(real, workspace.home)
    if repository is not None and not same(repository, real):
        root = portable(repository, workspace.home)
        raise Refusal("inside_repository", f"this folder is inside the repository at {root}", "path",
                      f"send the call again with path {root}")
    if repository is None and inside(real, workspace.home):
        raise Refusal("inside_home", f"{portable(real, workspace.home)} is part of the home project", "path",
                      "add its entries with {\"path\": \".\"}")
    if workspace.home_project() is None:
        raise Refusal("no_home", f"the home project has no {workspace.home_name()} yet", "path",
                      "create it first with {\"action\": \"create\", \"path\": \".\"}")
    nouns = folder_nouns(real.name)
    taken = {project.prefix.casefold(): project for project in projects}
    reason = "no_nouns" if not nouns else "name_taken" if "_".join(nouns).casefold() in taken else None
    if "nouns" in call:
        if reason is None:
            raise Refusal("nouns_not_needed", f"the folder name gives {'_'.join(nouns)}", "nouns", "leave out nouns")
        given = call["nouns"]
        if not isinstance(given, list) or not 1 <= len(given) <= 3 or not all(isinstance(item, str) and NOUN.fullmatch(item)
                                                                           for item in given):
            raise Refusal("invalid_value", "nouns must be 1 to 3 words of letters and digits", "nouns")
        nouns = [item[0].upper() + item[1:] for item in given]
        if KIND in nouns:   # the name's own separator: a document named with it could not be read back
            raise Refusal("invalid_value", f"{KIND} is the document kind and cannot be a noun", "nouns",
                          "choose other nouns")
        if "_".join(nouns).casefold() in taken:
            raise Refusal("name_taken", f"{'_'.join(nouns)} already names another project", "nouns", "choose other nouns")
    elif reason == "no_nouns":
        raise Refusal("no_nouns", f"the folder name {real.name!r} gives no noun", "nouns",
                      "send the call again with nouns: 1 to 3 words that say what the project is")
    elif reason == "name_taken":
        other = taken["_".join(nouns).casefold()]
        raise Refusal("name_taken", f"{'_'.join(nouns)} already names the project at {other.portable}", "nouns",
                      "send the call again with nouns: 1 to 3 words that tell this project apart")
    project = Project("_".join(nouns), real, portable(real, workspace.home), " ".join(nouns))
    doc = new_document(workspace, project, [])
    home_doc = workspace.doc(home_doc_name)
    append_item(home_doc, "## Projects", f"- [{project.words}]({doc.name}): {trigger(project, [])}")
    if full(home_doc.lines):
        raise Refusal("document_full", f"{workspace.home_name()} would pass 100 lines or its size limit with this project's route", "path",
                      "work out a new structure with the owner; see the manual")
    workspace.write()
    return {"ok": True, "action": "create", "document": workspace.relative(doc), "path": project.portable,
            "lines": len(doc.lines)}


def source_origin(source: dict[str, Any]) -> list[str]:
    """What an id is made from besides the wording: the session log or defaults file and its line, or the manual edit."""
    if "manual edit" in source:
        return ["manual edit"]
    return [source["log"] if "log" in source else source["path"], str(source["line"])]


def entry_id(project: Project, source: dict[str, Any], text: str) -> str:
    return hashlib.sha256("\n".join([project.portable, *source_origin(source), text])
                          .encode("utf-8")).hexdigest()[:12]


def add_entry(workspace: Workspace, project: Project, meta: dict[str, Any], text: str) -> dict[str, Any]:
    """Place a new entry in the deepest existing document of its topic chain, then break out what passes the limit."""
    tree = workspace.tree(project)
    found = find_entry(tree, meta["id"])
    if found is not None:
        raise Refusal("duplicate", f"this entry is already recorded as {meta['id']} in {found[0].name}", "text",
                      "use update with this id to change it")
    topic_shared(tree, meta)
    chain = [meta["topic"], *meta["subtopic"]]
    target = tree[doc_name(project.prefix, [])]
    for depth in range(1, len(chain) + 1):
        deeper = tree.get(doc_name(project.prefix, chain[:depth]))
        if deeper is None:
            break
        target = deeper
    append_item(target, "## Entries", entry_line(meta, text))
    created, moved = rebalance(workspace, project, tree, target)
    doc, index, _, _ = find_entry(tree, meta["id"])
    workspace.write()
    doc, index, _, _ = find_entry(tree, meta["id"])   # after the write: finishing a new document adds frontmatter lines
    return {"ok": True, "action": "add", "id": meta["id"], "path": project.portable, "document": workspace.relative(doc),
            "line": index + 1, "lines": len(doc.lines), "created": created, "moved": moved}


def do_add(workspace: Workspace, call: dict[str, Any]) -> dict[str, Any]:
    require(call, ("action", "path", "status", "priority", "date", "source", "topic", "subtopic", "failure", "codebase",
                   "tests", "text"))
    project = workspace.resolve(call["path"])
    status = choice(call["status"], STATUSES, "status")
    priority = choice(call["priority"], PRIORITIES, "priority")
    date = calendar_date(call["date"])
    chain = [word(call["topic"], "topic"), *subtopics(call["subtopic"])]
    failure = failures_of(call["failure"])
    codebase = codebase_of(call["codebase"], project.real)
    tests = tests_of(call["tests"])
    text = one_line(call["text"], "text")
    source = check_source(call["source"], date)
    meta = {"id": entry_id(project, source, text), "path": project.portable, "status": status, "priority": priority,
            "date": date, "source": source, "topic": chain[0], "subtopic": chain[1:], "failure": failure,
            "repeats": 0, "codebase": codebase,
            "tests": tests}
    return add_entry(workspace, project, meta, text)


def do_update(workspace: Workspace, call: dict[str, Any]) -> dict[str, Any]:
    require(call, ("action", "path", "id", "set"))
    project = workspace.resolve(call["path"])
    identifier = identifier_of(call["id"])
    changes = call["set"]
    if not isinstance(changes, dict) or not changes:
        raise Refusal("invalid_value", f"set must hold one or more of {', '.join(UPDATABLE)}", "set")
    unknown = sorted(set(changes) - set(UPDATABLE))
    if unknown:
        raise Refusal("not_updatable", f"{unknown[0]} cannot be updated", f"set.{unknown[0]}",
                      f"update only {', '.join(UPDATABLE)}; the other fields stay as recorded")
    tree = workspace.tree(project)
    found = find_entry(tree, identifier)
    if found is None:
        raise Refusal("unknown_id", f"no entry {identifier} in the {LABEL} documents of {project.portable}", "id",
                      f"read the {LABEL} documents for the entry's id")
    doc, index, meta, text = found
    if "status" in changes:
        meta["status"] = choice(changes["status"], STATUSES, "set.status")
    if "priority" in changes:
        meta["priority"] = choice(changes["priority"], PRIORITIES, "set.priority")
    if "subtopic" in changes:
        meta["subtopic"] = subtopics(changes["subtopic"], "set.subtopic")
        topic_shared(tree, meta)
    if "failure" in changes:
        meta["failure"] = failures_of(changes["failure"], "set.failure")
    if "repeats" in changes:
        meta["repeats"] = repeats_of(changes["repeats"], "set.repeats")
    if "codebase" in changes:
        meta["codebase"] = codebase_of(changes["codebase"], project.real, "set.codebase")
    if "tests" in changes:
        meta["tests"] = tests_of(changes["tests"], "set.tests")
    if "text" in changes:
        text = one_line(changes["text"], "set.text")
    chain = [meta["topic"], *meta["subtopic"]]
    line = entry_line(meta, text)
    target = doc
    if "subtopic" in changes:
        target = tree[doc_name(project.prefix, [])]
        for depth in range(1, len(chain) + 1):
            deeper = tree.get(doc_name(project.prefix, chain[:depth]))
            if deeper is None:
                break
            target = deeper
    doc.changed = True
    if target is doc:
        doc.lines[index] = line
        if full(doc.lines):   # longer text: break out, or refuse with nothing written
            rebalance(workspace, project, tree, doc)
            doc, index, _, _ = find_entry(tree, identifier)
    else:
        del doc.lines[index]
        drop_empty_section(doc, "## Entries")
        append_item(target, "## Entries", line)
        rebalance(workspace, project, tree, target)
        doc, index, _, _ = find_entry(tree, identifier)
    workspace.write()
    doc, index, _, _ = find_entry(tree, identifier)   # after the write: finishing a new document adds frontmatter lines
    return {"ok": True, "action": "update", "id": identifier, "document": workspace.relative(doc), "line": index + 1}


def do_repeat(workspace: Workspace, call: dict[str, Any]) -> dict[str, Any]:
    """Count one more time the same mistake happened again, without reading the entry first."""
    require(call, ("action", "path", "id"))
    project = workspace.resolve(call["path"])
    identifier = identifier_of(call["id"])
    tree = workspace.tree(project)
    found = find_entry(tree, identifier)
    if found is None:
        raise Refusal("unknown_id", f"no entry {identifier} in the {LABEL} documents of {project.portable}", "id",
                      f"read the {LABEL} documents for the entry's id")
    doc, index, meta, text = found
    meta["repeats"] = repeats_of(meta["repeats"]) + 1
    doc.lines[index] = entry_line(meta, text)
    doc.changed = True
    if full(doc.lines):   # a longer count: break out, or refuse with nothing written
        rebalance(workspace, project, tree, doc)
    workspace.write()
    doc, index, _, _ = find_entry(tree, identifier)   # after the write: finishing a new document adds frontmatter lines
    return {"ok": True, "action": "repeat", "id": identifier, "repeats": meta["repeats"],
            "document": workspace.relative(doc), "line": index + 1}


def do_frontmatter(workspace: Workspace, call: dict[str, Any]) -> dict[str, Any]:
    require(call, ("action", "path", "topic", "subtopic", "description"))
    project = workspace.resolve(call["path"])
    if call["topic"] is None:
        if call["subtopic"] != []:
            raise Refusal("invalid_value", "subtopic must be [] when topic is null", "subtopic")
        chain: list[str] = []
    else:
        if not isinstance(call["subtopic"], list):
            raise Refusal("invalid_value", "subtopic must be a list of words, [] for a topic document", "subtopic")
        chain = [word(call["topic"], "topic"), *(subtopics(call["subtopic"]) if call["subtopic"] else [])]
    description = one_line(call["description"], "description")
    if not description.startswith("Open ") or not description.endswith(".") or len(description) >= 1024:
        raise Refusal("invalid_value", "description must start with Open, end with a period and stay under 1024 "
                      "characters", "description")
    name = doc_name(project.prefix, chain)
    doc = workspace.doc(name)
    if doc is None:
        raise Refusal("unknown_document", f"{name} does not exist", "topic", "name a document that exists")
    parent = workspace.doc(doc_name(project.prefix, chain[:-1])) if chain else (
        workspace.doc(doc_name("", [])) if project.prefix else None)
    if parent is not None:
        heading = "## Topics" if chain else "## Projects"
        routes = [index for index in section_items(parent, heading)
                  if (match := ROUTE.match(parent.lines[index])) and match["target"] == name]
        if len(routes) != 1:
            raise Refusal("route_missing", f"{parent.name} has {len(routes)} routes to {name}", "topic",
                          "repair the route by hand; see the manual")
        match = ROUTE.match(parent.lines[routes[0]])
        parent.lines[routes[0]] = f"- [{match['label']}]({name}): {description}"
        parent.changed = True
    set_field(doc, "description", description)
    for changed in (doc, parent):
        if changed is not None and full(changed.lines):
            raise Refusal("document_full", f"{changed.name} would pass 100 lines or its size limit with this "
                          "description", "description", "shorten the description")
    workspace.write()
    return {"ok": True, "action": "frontmatter", "document": workspace.relative(doc),
            "route": parent.name if parent is not None else None}


ACTIONS = {"create": do_create, "add": do_add, "update": do_update, "repeat": do_repeat,
           "frontmatter": do_frontmatter}
ACTIONS["adopt"] = do_adopt
SCHEMA["adopt"] = {"action": "adopt", **{key: value for key, value in SCHEMA["add"].items()
                                         if key not in ("action", "date", "source", "text")},
                   "text": "the text of a line added by hand under ## Entries, without its leading '- '"}


def hold_lock(handle: int) -> bool:
    """Take the operating system's lock on an open file without waiting; True when this handle now holds it. The
    system drops the lock when the process ends, so a call that stops never leaves it held."""
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def lock_named(handle: int, path: Path) -> bool:
    """Whether the name still leads to the file this handle has open."""
    try:
        return os.path.samestat(os.fstat(handle), os.stat(path))
    except OSError:
        return False


def release_lock(handle: int, lock: Path) -> None:
    """Drop the lock and remove its name. POSIX removes the name while the lock is still held, so a caller that was
    waiting on the old file finds the name gone and opens it again. Windows cannot remove a file another handle has
    open, so it drops the lock first and leaves the name to the caller that has it open."""
    if os.name == "nt":
        import msvcrt
        with contextlib.suppress(OSError):
            os.lseek(handle, 0, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)
        os.close(handle)
        with contextlib.suppress(OSError):
            lock.unlink()
    else:
        with contextlib.suppress(OSError):
            lock.unlink()
        os.close(handle)


@contextlib.contextmanager
def locked(docs: Path) -> Iterator[None]:
    """One call at a time per docs folder, so Claude Code and Codex never write the same documents at once. The lock
    on .<label>.lock is the operating system's, held for the whole call; the file exists only while a call holds or
    waits for it."""
    lock = docs / f".{LABEL}.lock"
    deadline = time.monotonic() + LOCK_WAIT
    problem = None
    while True:
        try:
            handle = os.open(lock, os.O_RDONLY | os.O_CREAT, 0o666)
        except OSError as error:   # on Windows, also a name being removed, until it is gone
            problem, handle = error, None
        if handle is not None:
            if hold_lock(handle) and lock_named(handle, lock):
                break
            os.close(handle)   # held by another call, or removed by its holder: open the name again
        if time.monotonic() > deadline:
            if handle is None and problem is not None:
                raise Refusal("busy", f"the lock {lock.name} cannot be opened ({problem.strerror or problem})",
                              fix="make the documents' folder writable, then send the call again") from None
            raise Refusal("busy", f"another call is writing these {LABEL} documents", fix="send the call again") from None
        time.sleep(0.05)
    try:
        yield
    finally:
        release_lock(handle, lock)


def run(call: Any, home: Path, docs: Path) -> dict[str, Any]:
    action = call.get("action") if isinstance(call, dict) else None
    try:
        if not isinstance(call, dict):
            raise Refusal("invalid_call", "the call must be one JSON object", fix="send {\"action\": ..., ...}")
        if action not in ACTIONS:
            raise Refusal("unknown_action", f"action must be one of {', '.join(ACTIONS)}", "action",
                          f"run {Path(__file__).name} --schema for every action's fields")
        if not docs.is_dir():
            raise Refusal("no_docs", f"{docs} does not exist", fix="run the project initialization first")
        with locked(docs):
            recovered = recover(docs)
            workspace = Workspace(home, docs)
            edits = record_hand_edits(workspace)
            try:
                reply = ACTIONS[action](workspace, call)
            except Refusal as refusal:
                reply = refusal.reply(action)
            if edits:
                reply["hand_edits"] = edits
            if recovered:
                reply["recovered"] = {"documents": recovered, "note": "an earlier call stopped while it replaced "
                                      "these documents; each was put back as it was before that call"}
            return reply
    except Refusal as refusal:
        return refusal.reply(action)
    except Exception as exc:
        return Refusal("internal_error", f"{type(exc).__name__}: {exc}",
                       fix="report this reply to the owner and read the documents before another call").reply(action)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--project-root", type=Path, help="the home project's folder")
    parser.add_argument("--docs", default="context", help=f"the {LABEL} documents' folder, relative to the project root")
    parser.add_argument("--input", type=Path, help="a file holding the JSON call, instead of stdin")
    parser.add_argument("--schema", action="store_true", help="print every action's fields")
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample projects")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    args = parser.parse_args(argv)
    if args.schema:
        print(json.dumps(SCHEMA, indent=2, ensure_ascii=False))
        return 0
    if args.self_test:
        if args.work is None:
            parser.error("--self-test needs --work")
        return self_test(args.work)
    if args.project_root is None:
        parser.error("--project-root is required")
    home = Path(os.path.realpath(args.project_root))
    try:
        raw = args.input.read_bytes().decode("utf-8") if args.input else sys.stdin.read()
        call = json.loads(raw)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        reply = Refusal("invalid_json", f"the call is not readable JSON: {exc}",
                        fix="send one JSON object on stdin or with --input").reply(None)
    else:
        reply = run(call, home, home / args.docs)
    print(json.dumps(reply, ensure_ascii=False))
    return 0 if reply["ok"] else 1


# Self-test: isolated fixtures under --work.

def self_test(work: Path) -> int:
    global MAX_LINES, PATH_LIMIT, LOCK_WAIT, MAX_CHARS
    from unittest import TestCase

    work.mkdir(parents=True, exist_ok=True)
    checks = TestCase()
    checks.maxDiff = None
    saved = (MAX_LINES, PATH_LIMIT, LOCK_WAIT, os.environ.get("FIXTURE_ROOT"))
    results = []
    try:
        for name, expected in [("inventory-tracking-with-sqlite", ["Inventory", "Tracking", "Sqlite"]),
                               ("critical-path-planner", ["Path", "Planner"]), ("release-3-14", ["Release"]),
                               ("MyServicePlanner", ["Service", "Planner"]), ("the-of-and", [])]:
            checks.assertEqual(folder_nouns(name), expected, name)
        results.append("nouns")

        with tempfile.TemporaryDirectory(prefix="gotcha-", dir=work) as folder:
            base = Path(os.path.realpath(folder))
            os.environ["FIXTURE_ROOT"] = str(base)
            home = base / "hub" / "Example_HUB"
            docs = home / "context"
            docs.mkdir(parents=True)
            (home / ".git").mkdir()
            (home / "support").mkdir()
            (home / "support" / "tool.py").write_text("print(1)\n", encoding="utf-8")
            (home / "vendor" / "lib" / ".git").mkdir(parents=True)
            (home / "vendor" / "lib" / "src").mkdir()
            inventory = base / "repos" / "inventory-tracking-with-sqlite"
            (inventory / "scripts" / "deep").mkdir(parents=True)
            (inventory / ".git").mkdir()
            (inventory / "src").mkdir()
            (inventory / "tests").mkdir()
            (inventory / "src" / "store.py").write_text("STORE = {}\n", encoding="utf-8")
            (inventory / "tests" / "test_store.py").write_text("import store\n", encoding="utf-8")
            outside = base / "repos" / "outside.py"
            outside.write_text("x = 1\n", encoding="utf-8")
            other = base / "repos" / "release-3-14"
            (other / ".git").mkdir(parents=True)
            twin = base / "repos" / "release-3-15"
            (twin / ".git").mkdir(parents=True)
            loose = base / "loose"
            loose.mkdir()
            log = base / "session.jsonl"
            stamp = "2026-11-28T12:00:00.000Z"
            day = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date().isoformat()
            records: list[dict[str, Any]] = [
                {"type": "user", "timestamp": stamp, "message": {"role": "user", "content": f"Rule {n} applies."}}
                for n in range(400)]
            records[1] = {"type": "assistant", "timestamp": stamp, "message": {"content": [
                {"type": "text", "text": "The build fails with error E42 in store.py.\nIt fails again after the retry."}]}}
            records[2] = {"type": "user", "timestamp": stamp, "toolUseResult": {"stdout": "x"}, "message": {"content": [
                {"type": "tool_result", "content": "Traceback: KeyError 'sku' at store.py line 9"}]}}
            records[3] = {"type": "summary", "summary": "No timestamp on this record."}
            records[4] = {"type": "assistant", "timestamp": stamp, "message": {"content": [
                {"type": "text", "text": "Retry " + EM_DASH + " same failure."}]}}
            log.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8", newline="\n")

            def call(**fields: Any) -> dict[str, Any]:
                return run(fields, home, docs)

            def entry(path: str, n: int, topic: str, subtopic: list[str], codebase: list[str] | None = None,
                      text: str | None = None) -> dict[str, Any]:
                return call(action="add", path=path, status="open", priority="medium", date=day,
                            source={"log": log.as_posix(), "line": n + 1, "words": f"Rule {n} applies."}, topic=topic,
                            subtopic=subtopic, failure=["No or Incomplete Verification"],
                            codebase=codebase or [], tests=[], text=text or f"Gotcha {n} stops work.")

            def refused(reply: dict[str, Any], error: str) -> None:
                checks.assertFalse(reply["ok"], reply)
                checks.assertEqual(reply["error"], error, reply)

            refused(entry(".", 10, "core", ["start"]), "unknown_project")
            refused(call(action="create", path=str(inventory)), "no_home")
            home_reply = call(action="create", path=".")
            checks.assertTrue(home_reply["ok"], home_reply)
            checks.assertEqual(home_reply["document"], "context/GOTCHA.md")
            checks.assertIn('description: "Open when an agent breaks an owner instruction or rule',
                            (docs / "GOTCHA.md").read_text(encoding="utf-8"))
            refused(call(action="create", path="."), "exists")
            refused(call(action="create", path=str(home / "support")), "inside_home")
            nested = call(action="create", path=str(home / "vendor" / "lib" / "src"))
            refused(nested, "inside_repository")
            checks.assertEqual(nested["fix"], "send the call again with path vendor/lib")
            checks.assertTrue(call(action="create", path="vendor/lib")["ok"])
            deep = call(action="create", path=str(inventory / "scripts" / "deep"))
            refused(deep, "inside_repository")
            checks.assertEqual(deep["fix"], "send the call again with path ../../repos/inventory-tracking-with-sqlite")
            created = call(action="create", path="$FIXTURE_ROOT/repos/inventory-tracking-with-sqlite")
            checks.assertTrue(created["ok"], created)
            checks.assertEqual((created["document"], created["path"]), ("context/Inventory_Tracking_Sqlite_GOTCHA.md",
                                                                       "../../repos/inventory-tracking-with-sqlite"))
            checks.assertIn("- [Inventory Tracking Sqlite](Inventory_Tracking_Sqlite_GOTCHA.md): Open when working on "
                            "Inventory Tracking Sqlite and an agent breaks an owner instruction or rule",
                            (docs / "GOTCHA.md").read_text(encoding="utf-8"))
            refused(call(action="create", path=str(inventory)), "exists")
            refused(call(action="create", path=str(inventory / "scripts")), "inside_project")
            refused(call(action="create", path=str(other), nouns=["Release"]), "nouns_not_needed")
            checks.assertTrue(call(action="create", path=str(other))["ok"])
            refused(call(action="create", path=str(twin)), "name_taken")
            checks.assertTrue(call(action="create", path=str(twin), nouns=["Release", "Next"])["ok"])
            refused(call(action="create", path=str(loose / "missing")), "path_missing")
            refused(call(action="create", path=str(log)), "path_not_folder")
            ledger = base / "the-of"
            ledger.mkdir()
            refused(call(action="create", path=str(ledger)), "no_nouns")
            # The document kind is never a project noun: a name made with it could not be read back.
            refused(call(action="create", path=str(ledger), nouns=[KIND]), "invalid_value")
            checks.assertTrue(call(action="create", path=str(ledger), nouns=["Ledger"])["ok"])
            # A project reached through a link is saved by its real folder's name, read back as written: a $ in it is
            # no variable, and later calls, which read every project's path, still work.
            dollar_real = base / "real$nosuchvariable"
            dollar_real.mkdir()
            (dollar_real / "a.py").write_text("A = 1\n", encoding="utf-8")
            dollar_link = base / "dollar-link"
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(dollar_real), str(dollar_link))
            else:
                dollar_link.symlink_to(dollar_real, target_is_directory=True)
            dollar_reply = call(action="create", path=str(dollar_link))
            checks.assertTrue(dollar_reply["ok"], dollar_reply)
            checks.assertTrue(dollar_reply["path"].endswith("real$nosuchvariable"), dollar_reply)
            refused(call(action="create", path=str(ledger), nouns=["Ledger"]), "exists")
            results.append("create, project roots and names")

            first = entry(str(inventory / "scripts" / "deep"), 10, "store", ["keys"], ["src/store.py", "tests/test_store.py"])
            checks.assertTrue(first["ok"], first)
            checks.assertEqual((first["path"], first["document"]), ("../../repos/inventory-tracking-with-sqlite",
                                                                   "context/Inventory_Tracking_Sqlite_GOTCHA.md"))
            first_meta = parse_entry(read_doc(docs / "Inventory_Tracking_Sqlite_GOTCHA.md").lines[first["line"] - 1],
                                     "")[0]
            checks.assertEqual(tuple(first_meta), META_KEYS)
            checks.assertEqual(first_meta["codebase"], ["src/store.py", "tests/test_store.py"])
            refused(entry(str(inventory), 10, "store", ["keys"], ["src/store.py", "tests/test_store.py"]), "duplicate")
            refused(entry(str(loose), 11, "core", ["start"]), "unknown_project")
            checks.assertTrue(entry(".", 11, "home", ["notes"], ["support/tool.py"])["ok"])
            bad = {"action": "add", "path": str(inventory), "status": "open", "priority": "medium", "date": day,
                   "source": {"log": log.as_posix(), "line": 2, "words": "error E42 in store.py"}, "topic": "store",
                   "subtopic": ["keys"], "failure": ["No or Incomplete Verification"], "codebase": ["src/store.py"],
                   "tests": [], "text": "Valid text."}
            for change, error in [({"extra": 1}, "unknown_field"), ({"status": "planned"}, "invalid_value"),
                                  ({"topic": "Core"}, "invalid_value"), ({"topic": "core_store"}, "invalid_value"),
                                  ({"subtopic": ["core_store"]}, "invalid_value"), ({"priority": "urgent"}, "invalid_value"),
                                  ({"text": "Bad " + EM_DASH + " text."}, "invalid_value"),
                                  ({"text": "Two\nlines."}, "invalid_value"), ({"date": "2026-02-30"}, "invalid_value"),
                                  ({"tests": "pytest"}, "invalid_value"), ({"codebase": "src/store.py"}, "invalid_value"),
                                  ({"failure": []}, "invalid_value"), ({"failure": "Step Repetition"}, "invalid_value"),
                                  ({"failure": ["Unknown Mode"]}, "invalid_value"),
                                  ({"failure": ["FM-3.2"]}, "invalid_value"),
                                  ({"failure": ["Step Repetition", "Step Repetition"]}, "invalid_value"),
                                  ({"codebase": ["../outside.py"]}, "invalid_value"),
                                  ({"codebase": ["/src/store.py"]}, "invalid_value"),
                                  ({"codebase": ["src\\store.py"]}, "invalid_value"),
                                  ({"codebase": ["C:/src/store.py"]}, "invalid_value"),
                                  ({"codebase": ["src//store.py"]}, "invalid_value"),
                                  ({"codebase": ["src/store.py", "src/store.py"]}, "invalid_value"),
                                  ({"codebase": ["src/missing.py"]}, "codebase_missing"),
                                  ({"codebase": ["src"]}, "codebase_missing"),
                                  ({"codebase": ["src/nul\u0000.py"]}, "invalid_value"),
                                  ({"source": {**bad["source"], "words": "E43"}}, "source_words"),
                                  ({"source": {**bad["source"], "words": "x" * (EXCERPT_LIMIT + 1)}}, "invalid_value"),
                                  ({"source": {**bad["source"], "words": " error E42"}}, "invalid_value"),
                                  ({"source": {**bad["source"], "extra": 1}}, "invalid_value"),
                                  ({"source": {**bad["source"], "line": "2"}}, "invalid_value"),
                                  ({"source": {**bad["source"], "log": "session.jsonl"}}, "invalid_value"),
                                  ({"source": {**bad["source"], "log": str(base / "gone.jsonl")}}, "source_missing"),
                                  ({"source": {**bad["source"], "line": 9999}}, "source_words"),
                                  ({"source": {"log": log.as_posix(), "line": 4, "words": "No timestamp"}}, "source_time"),
                                  ({"date": "2001-01-01"}, "source_date")]:
                refused(run({**bad, **change}, home, docs), error)
            moved = run({**bad, "source": {**bad["source"], "line": 7}}, home, docs)
            refused(moved, "source_words")
            checks.assertTrue(moved["fix"].startswith("the excerpt is at line 2;"), moved)
            # A hand-edited related path with a NUL is skipped by the live check, which still reports the others.
            checks.assertEqual(live_problems({"codebase": ["src/nul\u0000.py", "src/gone.py"]}, base),
                               ["src/gone.py is not a file in the project folder"])
            missing = dict(bad)
            del missing["codebase"]
            refused(run(missing, home, docs), "missing_field")
            no_failure = dict(bad)
            del no_failure["failure"]
            refused(run(no_failure, home, docs), "missing_field")
            checks.assertEqual(len(SCHEMA["add"]["failure"]), 14)
            checks.assertEqual(first_meta["failure"], ["No or Incomplete Verification"])
            checks.assertEqual(first_meta["repeats"], 0)
            assistant = run(bad, home, docs)
            tool_output = run({**bad, "source": {"log": log.as_posix(), "line": 3, "words": "KeyError 'sku' at store.py"},
                               "text": "The store has no sku key."}, home, docs)
            dash = run({**bad, "source": {"log": "$FIXTURE_ROOT/session.jsonl", "line": 5,
                                          "words": "Retry " + EM_DASH + " same failure."}, "text": "Retries fail."}, home, docs)
            checks.assertTrue(assistant["ok"] and tool_output["ok"] and dash["ok"], (assistant, tool_output, dash))
            project_doc = docs / "Inventory_Tracking_Sqlite_GOTCHA.md"
            checks.assertNotIn(EM_DASH.encode("utf-8"), project_doc.read_bytes())
            dash_meta = parse_entry(read_doc(project_doc).lines[dash["line"] - 1], "")[0]
            checks.assertEqual(dash_meta["source"]["words"], "Retry " + EM_DASH + " same failure.")
            marked = run({**bad, "tests": ["tool --check > out.txt"], "text": "Prose may hold --> and <b>."}, home, docs)
            checks.assertTrue(marked["ok"], marked)
            marked_line = read_doc(project_doc).lines[marked["line"] - 1]
            checks.assertNotIn(">", marked_line.split(ENTRY_TAIL, 1)[0][len(ENTRY_HEAD):])
            marked_meta, marked_text = parse_entry(marked_line, "")
            checks.assertEqual((marked_meta["tests"], marked_text), (["tool --check > out.txt"],
                                                                     "Prose may hold --> and <b>."))
            checks.assertEqual(meta_problems(marked_meta, marked_text), [])
            for log_text, count in (("/home/user/session.jsonl", 0), ("C:/Users/user/session.jsonl", 0),
                                    ("session.jsonl", 1), ("/home/user/session.txt", 1)):
                moved_source = {**marked_meta, "source": {**marked_meta["source"], "log": log_text}}
                checks.assertEqual(len(meta_problems(moved_source, marked_text)), count, log_text)
            checks.assertEqual(len(meta_problems({**marked_meta, "status": "planned", "date": "2026-13-01",
                                                  "codebase": ["../x.py"], "failure": ["Unknown Mode"]}, "")), 5)
            checks.assertEqual(live_problems(marked_meta, inventory), [])
            (inventory / "src" / "store.py").rename(inventory / "src" / "kept.py")
            checks.assertEqual(live_problems(marked_meta, inventory), ["src/store.py is not a file in the project folder"])
            (inventory / "src" / "kept.py").rename(inventory / "src" / "store.py")
            refused(run({"action": "remove"}, home, docs), "unknown_action")
            refused(run([], home, docs), "invalid_call")
            results.append("add, failure modes, repeats, codebase, sources and field refusals")

            for n in range(10, 100):
                reply = entry(str(ledger), n, ["alpha", "beta", "gamma"][n % 3], ["one"])
                checks.assertTrue(reply["ok"], reply)
                checks.assertIn(f'"id": "{reply["id"]}"', (docs / Path(reply["document"]).name).read_text(encoding="utf-8").split("\n")[reply["line"] - 1], reply)   # the line after finishing
            checks.assertEqual(sorted(path.name for path in docs.glob("Ledger_GOTCHA*.md")),
                               ["Ledger_GOTCHA.md", "Ledger_GOTCHA_alpha.md", "Ledger_GOTCHA_beta.md",
                                "Ledger_GOTCHA_gamma.md"])
            root_text = (docs / "Ledger_GOTCHA.md").read_text(encoding="utf-8")
            checks.assertIn("- [alpha](Ledger_GOTCHA_alpha.md): Open when working on Ledger alpha and "
                            "an agent breaks an owner instruction or rule", root_text)
            checks.assertNotIn("## Entries", root_text)
            results.append("breakout by topic")

            for n in range(100, 400):
                reply = entry(str(other), n, "core", [f"s{n % 4}"] + (["deep"] if n % 2 else []))
                checks.assertTrue(reply["ok"], reply)
                checks.assertIn(f'"id": "{reply["id"]}"', (docs / Path(reply["document"]).name).read_text(encoding="utf-8").split("\n")[reply["line"] - 1], reply)   # the line after finishing
            release_docs = sorted(path.name for path in docs.glob("Release_GOTCHA*.md"))
            checks.assertIn("Release_GOTCHA_core.md", release_docs)
            checks.assertIn("Release_GOTCHA_core_s0.md", release_docs)
            for path in docs.glob("*.md"):
                checks.assertLessEqual(len(path.read_text(encoding="utf-8").splitlines()), MAX_LINES, path.name)
                checks.assertNotIn(b"\r", path.read_bytes())
            results.append("breakout in two steps")
            # A write that fails while swapping documents in puts back the ones it swapped: the tree stays as it was.
            names = sorted(path.name for path in docs.glob("*.md"))[:2]
            before = {name: (docs / name).read_bytes() for name in names}
            failing = Workspace(home, docs)
            for name in names:
                failing.doc(name).changed = True
            real_replace, swaps = os.replace, []

            def second_swap_fails(source, target):   # only swaps of a staged text in; putting back still works
                if Path(source).name.startswith(".w") and swaps:
                    raise OSError("the disk is full")
                real_replace(source, target)
                if Path(source).name.startswith(".w"):
                    swaps.append(target)
            os.replace = second_swap_fails
            try:
                failing.write()
                checks.fail("a failed swap was reported as written")
            except OSError:
                pass
            finally:
                os.replace = real_replace
            checks.assertEqual({name: (docs / name).read_bytes() for name in names}, before)
            checks.assertEqual(sorted(path.name for path in docs.glob(".[wb]*.tmp")), [])
            results.append("a failed swap puts back what it swapped")
            # When putting back fails too, the swapped document stays whole, never cut short, and its original is
            # kept beside it and named in the refusal.
            failing = Workspace(home, docs)
            for name in names:
                failing.doc(name).changed = True
            swaps.clear()

            def everything_fails_after_one(source, target):
                if swaps:
                    raise OSError("the disk is full")
                real_replace(source, target)
                swaps.append(target)
            os.replace = everything_fails_after_one
            try:
                failing.write()
                checks.fail("a failed swap was reported as written")
            except Refusal as refusal:
                checks.assertEqual(refusal.error, "rollback_incomplete")
                kept = sorted(docs.glob(".b*.tmp"))
                checks.assertEqual(len(kept), 1)
                checks.assertIn(kept[0].name, refusal.message)
                checks.assertEqual(kept[0].read_bytes(), before[swaps[0].name])
                checks.assertEqual(swaps[0].read_bytes().decode("utf-8")[-1:], "\n")   # whole, ending as written
                checks.assertTrue((docs / JOURNAL).is_file())   # the plan stays for the next call
            finally:
                os.replace = real_replace
            checks.assertEqual(recover(docs), [swaps[0].name])
            checks.assertEqual({name: (docs / name).read_bytes() for name in names}, before)
            checks.assertEqual(sorted(path.name for path in docs.glob(".[wb]*.tmp")), [])
            checks.assertFalse((docs / JOURNAL).exists())
            results.append("a failed restore keeps the original whole and names it")
            # A new document that cannot be removed again keeps the plan too, and the next call removes it.
            fresh_name = f"{KIND}_journaltest.md"
            checks.assertIsNotNone(parse_name(fresh_name))
            failing = Workspace(home, docs)
            failing.new_doc(fresh_name, (docs / names[0]).read_text(encoding="utf-8").splitlines())   # swapped first
            failing.doc(names[0]).changed = True
            swaps.clear()
            real_unlink = Path.unlink

            def fresh_stays(path, *args, **kwargs):
                if path.name == fresh_name:
                    raise OSError("the file is in use")
                return real_unlink(path, *args, **kwargs)
            os.replace, Path.unlink = everything_fails_after_one, fresh_stays
            try:
                failing.write()
                checks.fail("a failed swap was reported as written")
            except Refusal as refusal:
                checks.assertEqual(refusal.error, "rollback_incomplete")
                checks.assertIn(fresh_name, refusal.message)
                checks.assertTrue((docs / JOURNAL).is_file() and (docs / fresh_name).is_file())
            finally:
                os.replace, Path.unlink = real_replace, real_unlink
            checks.assertEqual(recover(docs), [fresh_name])
            checks.assertFalse((docs / fresh_name).exists() or (docs / JOURNAL).exists())
            checks.assertEqual({name: (docs / name).read_bytes() for name in names}, before)
            results.append("a new document that cannot be removed again is removed by the next call")
            # A journal that cannot be read is kept and refused; one cut short before any swap is removed; another
            # kind's plan in the former shared journal is left for its own script.
            (docs / JOURNAL).write_bytes(b"\xff\xfe not UTF-8")
            try:
                recover(docs)
                checks.fail("an unreadable journal was passed over")
            except Refusal as refusal:
                checks.assertEqual(refusal.error, "write_journal")
            checks.assertTrue((docs / JOURNAL).is_file())
            (docs / JOURNAL).write_text('{"documents": [{"tar', encoding="utf-8")
            checks.assertEqual(recover(docs), [])
            checks.assertFalse((docs / JOURNAL).exists())
            foreign_doc = "OTHERKIND_x.md" if parse_name("OTHERKIND_x.md") is None else "zz_OTHER_x.md"
            (docs / OLD_JOURNAL).write_text(json.dumps({"documents": [
                {"target": foreign_doc, "staged": ".wother.tmp", "backup": None}]}), encoding="utf-8")
            checks.assertEqual(recover(docs), [])
            checks.assertTrue((docs / OLD_JOURNAL).is_file())
            (docs / OLD_JOURNAL).unlink()
            results.append("a journal is kept when unreadable, removed when cut short, and left to its own script")
            # A write stopped between two swaps, as a killed process stops, is undone by the next call.
            import subprocess
            stopper = (
                "import importlib.util, os, sys\n"
                "from pathlib import Path\n"
                "spec = importlib.util.spec_from_file_location('tool', sys.argv[1])\n"
                "tool = importlib.util.module_from_spec(spec)\n"
                "sys.modules['tool'] = tool\n"
                "spec.loader.exec_module(tool)\n"
                "work = tool.Workspace(Path(sys.argv[2]), Path(sys.argv[3]))\n"
                "for name in sys.argv[4:]:\n"
                "    work.doc(name).changed = True\n"
                "real, seen = os.replace, []\n"
                "def stop(source, target):\n"
                "    if Path(source).name.startswith('.w') and seen:\n"
                "        os._exit(9)\n"
                "    real(source, target)\n"
                "    if Path(source).name.startswith('.w'):\n"
                "        seen.append(target)\n"
                "os.replace = stop\n"
                "work.write()\n")
            stopped = subprocess.run([sys.executable, "-I", "-B", "-c", stopper, str(Path(__file__).resolve()),
                                      str(home), str(docs), *names], capture_output=True, text=True,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            checks.assertEqual(stopped.returncode, 9, stopped.stderr)
            checks.assertTrue((docs / JOURNAL).is_file())
            reply = run({"action": "add"}, home, docs)
            checks.assertEqual(sorted(reply.get("recovered", {}).get("documents", [])), sorted(names), reply)
            checks.assertEqual({name: (docs / name).read_bytes() for name in names}, before)
            checks.assertEqual(sorted(path.name for path in docs.glob(".[wb]*.tmp")), [])
            checks.assertFalse((docs / JOURNAL).exists())
            results.append("a write stopped between its swaps is undone by the next call")
            # A document changed after a write stopped is never overwritten: the next call is refused, and the
            # document, the journal and every copy it names stay as they are until put right by hand.
            stopped = subprocess.run([sys.executable, "-I", "-B", "-c", stopper, str(Path(__file__).resolve()),
                                      str(home), str(docs), *names], capture_output=True, text=True,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            checks.assertEqual(stopped.returncode, 9, stopped.stderr)
            edited = (docs / names[0]).read_bytes() + b"Edited by hand after the stop.\n"
            (docs / names[0]).write_bytes(edited)
            reply = run({"action": "add"}, home, docs)
            checks.assertEqual(reply.get("error"), "write_journal", reply)
            checks.assertEqual((docs / names[0]).read_bytes(), edited)
            plan = json.loads((docs / JOURNAL).read_text(encoding="utf-8"))["documents"]
            checks.assertTrue(plan and all((docs / entry["backup"]).is_file() for entry in plan if entry["backup"]))
            (docs / JOURNAL).unlink()
            for leftover in docs.glob(".[wb]*.tmp"):
                leftover.unlink()
            for name in names:
                (docs / name).write_bytes(before[name])
            checks.assertNotIn("recovered", run({"action": "add"}, home, docs))
            results.append("a document changed after a write stopped is kept, and the call refused")
            # A read-only document is copied as it is: the copy keeps its bytes, mode and times, and is synced through
            # the descriptor that made it, never reopened to write.
            target = docs / names[0]
            mode = target.stat().st_mode & 0o7777
            os.chmod(target, 0o444)
            copied = []
            real_journal = write_journal

            def stop_at_journal(folder: Path, plan: list[tuple[Path, Path, Path | None]]) -> None:
                for _, document, copy in plan:
                    if copy is not None:
                        copied.append((copy.read_bytes() == document.read_bytes(), copy.stat().st_mode & 0o222 == 0,
                                       copy.stat().st_mtime == document.stat().st_mtime))
                raise OSError("stopped before the journal")
            globals()["write_journal"] = stop_at_journal
            try:
                failing = Workspace(home, docs)
                failing.doc(names[0]).changed = True
                with checks.assertRaises(OSError) as raised:
                    failing.write()
                checks.assertEqual(str(raised.exception), "stopped before the journal")
            finally:
                globals()["write_journal"] = real_journal
                os.chmod(target, mode)
            checks.assertEqual(copied, [(True, True, True)])
            checks.assertEqual(sorted(path.name for path in docs.glob(".[wb]*.tmp")), [])
            # The journal goes only once the swaps are durable, and its removal is durable before any copy goes.
            events = []
            real_sync = sync_folder

            def watch(folder: Path) -> None:
                events.append(((folder / JOURNAL).exists(), len(list(folder.glob(".b*.tmp")))))
                real_sync(folder)
            globals()["sync_folder"] = watch
            try:
                writing = Workspace(home, docs)
                writing.doc(names[0]).changed = True
                writing.write()
            finally:
                globals()["sync_folder"] = real_sync
            removal = events.index((False, 1)) if (False, 1) in events else -1
            checks.assertTrue(removal > 0 and events[removal - 1] == (True, 1), events)
            checks.assertEqual(sorted(path.name for path in docs.glob(".[wb]*.tmp")), [])
            results.append("a read-only document's copy, and the journal's removal synced before the copies go")
            # The temporary name is short whatever the document's, and a new document honors the caller's umask.
            created = []
            real_mkstemp = tempfile.mkstemp

            def recording_mkstemp(*args, **kwargs):
                handle, made = real_mkstemp(*args, **kwargs)
                created.append(Path(made).name)
                return handle, made
            tempfile.mkstemp = recording_mkstemp
            try:
                failing = Workspace(home, docs)
                failing.doc(names[0]).changed = True
                failing.write()
            finally:
                tempfile.mkstemp = real_mkstemp
            checks.assertTrue(created and all(len(made) < 24 and names[0] not in made for made in created), created)
            if os.name != "nt":
                saved_umask = os.umask(0o077)
                try:
                    checks.assertEqual(new_file_mode(), 0o600)
                finally:
                    os.umask(saved_umask)
            results.append("short temporary names and the umask's mode")
            # The lock is the operating system's: a file left by a call that stopped, or by a process that ended while
            # it held the lock, never blocks the next call, and a call leaves no lock file behind.
            held = docs / f".{LABEL}.lock"
            held.write_bytes(b"12345 left by a call that stopped")
            with locked(docs):
                pass
            checks.assertFalse(held.exists())
            import subprocess
            import threading
            take = ("import msvcrt, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
                    "msvcrt.locking(h, msvcrt.LK_NBLCK, 1)" if os.name == "nt" else
                    "import fcntl, os, sys; h = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT); "
                    "fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)")
            hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run([sys.executable, "-c", take + "; os._exit(0)", str(held)], check=True, creationflags=hidden)
            with locked(docs):
                pass
            checks.assertFalse(held.exists())
            # Held by a process that runs, the lock makes a call wait, then refuse as busy, and stays with its holder.
            holder = subprocess.Popen([sys.executable, "-c", take + "; print('held', flush=True); sys.stdin.read()",
                                       str(held)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                      creationflags=hidden)
            try:
                checks.assertEqual(holder.stdout.readline().strip(), "held")
                saved_wait, LOCK_WAIT = LOCK_WAIT, 0.3
                try:
                    with checks.assertRaises(Refusal):
                        with locked(docs):
                            pass
                finally:
                    LOCK_WAIT = saved_wait
                checks.assertTrue(held.exists())
            finally:
                holder.stdin.close()
                holder.wait()
                holder.stdout.close()
            with locked(docs):
                pass
            # Callers that arrive together run one at a time, each with its own handle, and leave no lock file.
            inside, overlaps = [], []

            def enter() -> None:
                for _ in range(15):
                    with locked(docs):
                        inside.append(1)
                        if len(inside) > 1:
                            overlaps.append(len(inside))
                        time.sleep(0.002)
                        inside.pop()
            workers = [threading.Thread(target=enter) for _ in range(4)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
            checks.assertEqual(overlaps, [])
            checks.assertFalse(held.exists())
            results.append("an operating-system lock: never stale, one holder at a time, no file left")
            # The path saved for a log is its real one, so a .jsonl name leading to another file is refused.
            real_realpath = os.path.realpath
            os.path.realpath = lambda value, *args, **kwargs: str(Path(str(value)).with_suffix(".txt"))
            try:
                with checks.assertRaises(Refusal):
                    log_path(str(log))
            finally:
                os.path.realpath = real_realpath
            results.append("own lock only, and real log paths")

            MAX_LINES = 30
            full = None
            for n in range(12, 60):
                reply = entry(".", n + 300, "flat", ["only"], text=f"Flat gotcha {n}.")
                if not reply["ok"]:
                    full = reply
                    break
            checks.assertIsNotNone(full)
            checks.assertEqual(full["error"], "document_full", full)
            checks.assertIn("Open when working on flat and an agent breaks an owner instruction or rule",
                            (docs / "GOTCHA.md").read_text(encoding="utf-8"))
            MAX_LINES = saved[0]
            results.append("full document refusal")

            # The size limit counts characters, so a document of long lines is full well under the line limit.
            long_line, over_limit = "x" * 999, globals()["full"]   # this test has a local named full
            checks.assertFalse(over_limit([long_line] * (MAX_CHARS // 1000)))
            checks.assertTrue(over_limit([long_line] * (MAX_CHARS // 1000 + 1)))
            checks.assertLess(MAX_CHARS // 1000 + 1, MAX_LINES)
            # The size is measured as the document is written: a finished document of exactly MAX_CHARS fits, and one
            # more character does not, with the hash, last_modified and count finish_document adds counted at their width.
            head = ["---", 'description: "Open when testing sizes."', "---", "", "# Sizes", ""]

            def finished_size(lines):
                probe = Doc(Path(PROBE_NAME), list(lines))
                finish_document(probe, PROBE_STAMP)
                return sum(len(line) + 1 for line in probe.lines)
            filler = MAX_CHARS - finished_size(head + [""])
            checks.assertEqual(finished_size(head + ["y" * filler]), MAX_CHARS)
            checks.assertFalse(over_limit(head + ["y" * filler]))
            checks.assertTrue(over_limit(head + ["y" * (filler + 1)]))
            results.append("full by size under the line limit")

            identifier = first["id"]
            updated = call(action="update", path=str(inventory), id=identifier,
                           set={"status": "solved", "failure": ["No or Incomplete Verification", "Disobey Task Specification"],
                                "codebase": ["src/store.py"], "tests": ["tool -q"]})
            checks.assertTrue(updated["ok"], updated)
            meta, text = parse_entry(read_doc(project_doc).lines[updated["line"] - 1], "")
            checks.assertEqual((meta["status"], meta["codebase"], meta["tests"], text),
                               ("solved", ["src/store.py"], ["tool -q"], "Gotcha 10 stops work."))
            checks.assertEqual(meta["failure"], ["No or Incomplete Verification", "Disobey Task Specification"])
            repeated = call(action="repeat", path=str(inventory), id=identifier)
            checks.assertEqual((repeated["ok"], repeated["repeats"]), (True, 1), repeated)
            checks.assertEqual(call(action="repeat", path=str(inventory), id=identifier)["repeats"], 2)
            meta, _ = parse_entry(read_doc(project_doc).lines[repeated["line"] - 1], "")
            checks.assertEqual((meta["repeats"], meta["status"]), (2, "solved"))
            # At exactly the size limit, a count that grows by a digit must not leave the document over it.
            checks.assertTrue(call(action="update", path=str(inventory), id=identifier, set={"repeats": 9})["ok"])
            saved_chars, MAX_CHARS = MAX_CHARS, len(project_doc.read_text(encoding="utf-8"))
            try:
                before = project_doc.read_bytes()
                tenth = call(action="repeat", path=str(inventory), id=identifier)
                if tenth["ok"]:
                    checks.assertTrue(all(len(path.read_text(encoding="utf-8")) <= MAX_CHARS
                                          for path in project_doc.parent.glob("*.md")), tenth)
                else:
                    checks.assertEqual((tenth["error"], project_doc.read_bytes()), ("document_full", before))
            finally:
                MAX_CHARS = saved_chars
            checks.assertTrue(call(action="update", path=str(inventory), id=identifier, set={"repeats": 2})["ok"])
            refused(call(action="repeat", path=str(inventory), id="0" * 12), "unknown_id")
            refused(call(action="repeat", path=str(inventory), id=identifier, set={}), "unknown_field")
            for bad_count in (-1, True, 1.5, "2"):
                refused(call(action="update", path=str(inventory), id=identifier, set={"repeats": bad_count}),
                        "invalid_value")
            checks.assertTrue(call(action="update", path=str(inventory), id=identifier, set={"repeats": 0})["ok"])
            refused(call(action="update", path=str(inventory), id=identifier, set={"failure": ["Unknown Mode"]}),
                    "invalid_value")
            refused(call(action="update", path=str(inventory), id=identifier, set={"codebase": ["src/gone.py"]}),
                    "codebase_missing")
            refused(call(action="update", path=str(inventory), id=identifier, set={"status": "done"}), "invalid_value")
            refused(call(action="update", path=str(inventory), id=identifier, set={"topic": "other"}), "not_updatable")
            refused(call(action="update", path=str(inventory), id="0" * 12, set={"status": "solved"}), "unknown_id")
            refused(call(action="update", path=str(other), id=identifier, set={"status": "solved"}), "unknown_id")
            results.append("update")

            described = call(action="frontmatter", path=str(ledger), topic="alpha", subtopic=[],
                             description="Open when the Ledger alpha import stops.")
            checks.assertTrue(described["ok"], described)
            checks.assertIn("- [alpha](Ledger_GOTCHA_alpha.md): Open when the Ledger alpha import stops.",
                            (docs / "Ledger_GOTCHA.md").read_text(encoding="utf-8"))
            checks.assertEqual(get_field(read_doc(docs / "Ledger_GOTCHA_alpha.md"), "description"),
                               "Open when the Ledger alpha import stops.")
            refused(call(action="frontmatter", path=str(ledger), topic="omega", subtopic=[],
                         description="Open when x."), "unknown_document")
            checks.assertTrue(call(action="frontmatter", path=str(ledger), topic=None, subtopic=[],
                                   description="Open when the Ledger stops.")["ok"])
            checks.assertIn("- [Ledger](Ledger_GOTCHA.md): Open when the Ledger stops.",
                            (docs / "GOTCHA.md").read_text(encoding="utf-8"))
            results.append("frontmatter and routes")

            PATH_LIMIT = len(str(docs / "Ledger_GOTCHA_alpha.md")) + 3
            MAX_LINES = 20
            refused(entry(str(ledger), 399, "alpha", ["longword"]), "path_limit")
            MAX_LINES, PATH_LIMIT = saved[0], saved[1]
            for literal in (True, False):   # NUL names no file: refused, never an error from the file system
                with checks.assertRaises(Refusal) as nul:
                    expand("missing\0name", base, literal=literal)
                checks.assertEqual(nul.exception.error, "invalid_value")
            results.append("path limit")

            LOCK_WAIT = 0.3
            with locked(docs):   # another call holds the lock
                refused(entry(str(inventory), 12, "store", ["keys"]), "busy")
            checks.assertTrue(entry(str(inventory), 12, "store", ["keys"])["ok"])
            saved_update = ACTIONS["update"]
            ACTIONS["update"] = lambda workspace, call: 1 / 0
            try:
                refused(call(action="update", path=".", id="0" * 12, set={"status": "solved"}), "internal_error")
            finally:
                ACTIONS["update"] = saved_update
            checks.assertFalse((docs / f".{LABEL}.lock").exists())
            results.append("lock and internal errors")

            today = dt.date.today().isoformat()
            for path in sorted(docs.glob("*.md")):
                if parse_name(path.name) is not None:
                    written = read_doc(path)
                    checks.assertEqual(hash_problems(written), [], path.name)
                    checks.assertTrue(written.lines[1].startswith("hash: "), path.name)
                    checks.assertTrue(all(written.lines[index].startswith(HASH_HEAD)
                                          for index in section_items(written, "## Entries")), path.name)
            hand = run({**bad, "text": "An entry to edit by hand."}, home, docs)
            checks.assertTrue(hand["ok"], hand)
            hand_doc = docs / hand["document"].removeprefix("context/")
            held = entry_count(read_doc(hand_doc))

            def rewrite(old: str, new: str) -> None:
                text = hand_doc.read_text(encoding="utf-8")
                checks.assertEqual(text.count(old), 1, old)
                hand_doc.write_bytes(text.replace(old, new).encode("utf-8"))

            def hand_line(ending: str) -> str:
                return next(line for line in hand_doc.read_text(encoding="utf-8").split("\n") if line.endswith(ending))

            def touch() -> dict[str, Any]:
                return run({"action": "frontmatter"}, home, docs)

            def codes() -> list[str]:
                return [code for code, _, _ in hash_problems(read_doc(hand_doc))]

            rewrite(" --> An entry to edit by hand.", " --> An entry edited by hand.")
            checks.assertEqual(codes(), ["edited", "edited"])
            # Recording the edit would pass the size limit: the document is left as found and the report says so; a
            # finished document of exactly the limit is written.
            as_found = hand_doc.read_bytes()
            touch()
            finished = sum(len(line) + 1 for line in read_doc(hand_doc).lines)
            hand_doc.write_bytes(as_found)
            saved_chars = globals()["MAX_CHARS"]
            try:
                globals()["MAX_CHARS"] = finished - 1
                over = touch()["hand_edits"][0]
                checks.assertEqual((over["edited"], hand_doc.read_bytes()), ([hand["id"]], as_found))
                checks.assertIn("past its line or size limit", over["not_recorded"])
                # Left as found, the edit stays detectable. A write of only other documents goes on; a write of this
                # one, when the edit still would not fit, is refused with nothing written.
                deferred = Workspace(home, docs)
                checks.assertIn("not_recorded", record_hand_edits(deferred)[0])
                other = next(doc for doc in tool_documents(deferred) if doc.name != hand_doc.name)
                other.changed = True
                deferred.write()
                checks.assertEqual(hand_doc.read_bytes(), as_found)
                deferred.doc(hand_doc.name).changed = True
                with checks.assertRaises(Refusal) as too_full:
                    deferred.write()
                checks.assertEqual(too_full.exception.error, "document_full")
                checks.assertEqual(hand_doc.read_bytes(), as_found)
                # When the call's own change makes room, as shortening another entry does, the edit is recorded in the
                # same write, and the document's new hash covers it.
                deferred = Workspace(home, docs)
                found = record_hand_edits(deferred)
                globals()["MAX_CHARS"] = finished
                deferred.doc(hand_doc.name).changed = True
                deferred.write()
                checks.assertEqual((found[0]["edited"], "not_recorded" in found[0]), ([hand["id"]], False))
                checks.assertEqual(codes(), [])
                hand_doc.write_bytes(as_found)
                globals()["MAX_CHARS"] = finished - 1
                globals()["MAX_CHARS"] = finished
                checks.assertNotIn("not_recorded", touch()["hand_edits"][0])
                checks.assertNotEqual(hand_doc.read_bytes(), as_found)
            finally:
                globals()["MAX_CHARS"] = saved_chars
            hand_doc.write_bytes(as_found)
            noted = touch()
            refused(noted, "missing_field")
            checks.assertEqual(noted["hand_edits"], [{"document": hand["document"], "count": [held, held],
                                                      "edited": [hand["id"]], "added": [], "malformed": []}])
            edited_line = hand_line(" --> An entry edited by hand.")
            meta, _ = parse_entry(edited_line, "")
            checks.assertEqual((meta["id"], meta["source"], meta["date"], entry_edited(edited_line)),
                               (hand["id"], MANUAL_EDIT, today, False))
            checks.assertEqual(codes(), [])
            checks.assertNotIn("hand_edits", touch())
            rewrite(edited_line, edited_line + "\n- A line added by hand.")
            checks.assertEqual(codes(), ["edited", "unrecorded"])
            added = touch()["hand_edits"][0]
            checks.assertEqual((added["count"], added["edited"], [item["text"] for item in added["added"]]),
                               ([held, held], [], ["A line added by hand."]))
            checks.assertEqual(codes(), ["unrecorded"])
            adopt = {key: value for key, value in bad.items() if key not in ("date", "source")}
            checks.assertEqual(sorted(SCHEMA["adopt"]), sorted(adopt))
            refused(run({**adopt, "action": "adopt", "text": "A line nobody added."}, home, docs), "unknown_line")
            refused(run({**adopt, "action": "adopt", "date": day, "text": "A line added by hand."}, home, docs),
                    "unknown_field")
            adopted = run({**adopt, "action": "adopt", "text": "A line added by hand."}, home, docs)
            checks.assertTrue(adopted["ok"], adopted)
            adopted_doc = read_doc(docs / adopted["document"].removeprefix("context/"))
            meta, text = parse_entry(adopted_doc.lines[adopted["line"] - 1], "")
            checks.assertEqual((meta["source"], meta["date"], text), (MANUAL_EDIT, today, "A line added by hand."))
            checks.assertEqual((codes(), hash_problems(adopted_doc)), ([], []))
            held = entry_count(read_doc(hand_doc))
            rewrite(edited_line + "\n", "")
            checks.assertEqual(codes(), ["edited", "count"])
            removed = touch()["hand_edits"][0]
            checks.assertEqual((removed["count"], removed["edited"], removed["added"]), ([held, held - 1], [], []))
            checks.assertEqual(codes(), [])
            before = hand_doc.read_text(encoding="utf-8").split("\n")
            legacy = [split_hash(line)[1] for line in before if not line.startswith(("hash: ", COUNT + ": "))]
            hand_doc.write_bytes("\n".join(legacy).encode("utf-8"))
            sources = [parse_entry(line, "")[0]["source"] for line in legacy if is_entry(line)]
            checks.assertNotIn("hand_edits", touch())
            after = hand_doc.read_text(encoding="utf-8").split("\n")
            checks.assertEqual([parse_entry(line, "")[0]["source"] for line in after if is_entry(line)], sources)
            checks.assertEqual(codes(), [])
            defaults = base / "defaults.md"
            defaults.write_text("# Defaults\n\n- Default entry one holds in every project.\n", encoding="utf-8",
                                newline="\n")
            default = {"path": defaults.as_posix(), "line": 3, "words": "- Default entry one holds in"}
            seeded = run({**bad, "source": default, "text": "Default entry one holds in every project."}, home, docs)
            checks.assertTrue(seeded["ok"], seeded)
            seeded_doc = read_doc(docs / seeded["document"].removeprefix("context/"))
            checks.assertEqual(parse_entry(seeded_doc.lines[seeded["line"] - 1], "")[0]["source"],
                               {**default, "path": Path(os.path.realpath(defaults)).as_posix()})
            for change, error in [({"words": "- Default entry"}, "source_words"), ({"line": 2}, "source_line"),
                                  ({"line": 9}, "source_line"), ({"path": "defaults.md"}, "invalid_value"),
                                  ({"path": str(base / "gone.md")}, "source_missing"),
                                  ({"log": log.as_posix()}, "invalid_value")]:
                refused(run({**bad, "source": {**default, **change}, "text": "Another default."}, home, docs), error)
            refused(run({**bad, "source": MANUAL_EDIT, "text": "A manual entry."}, home, docs), "source_manual")
            refused(run({**bad, "source": {"manual edit": {"time stamp": "2026-11-28T12:00:00Z"}}, "text": "A manual entry."},
                        home, docs), "invalid_value")
            checks.assertEqual(check_source(MANUAL_EDIT, day, by_hand=True), MANUAL_EDIT)
            # An update of the skill that moves a cited default keeps a saved citation, whose words open one line.
            default_lines = defaults.read_text(encoding="utf-8").split("\n")
            moved_defaults = base / "moved-defaults.md"
            moved_defaults.write_text("\n".join(default_lines[:default["line"] - 1] + ["- A rule added above."]
                                                + default_lines[default["line"] - 1:]), encoding="utf-8", newline="\n")
            moved_cite = {**default, "path": Path(os.path.realpath(moved_defaults)).as_posix()}
            checks.assertEqual(check_source(moved_cite, day, by_hand=True)["line"], default["line"] + 1)
            with checks.assertRaises(Refusal) as caught:
                check_source(moved_cite, day)   # a new call names the line
            checks.assertEqual(caught.exception.error, "source_words")
            with moved_defaults.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write("\n" + default_lines[default["line"] - 1] + "\n")
            with checks.assertRaises(Refusal) as caught:
                check_source(moved_cite, day, by_hand=True)   # words that open two lines name no one default
            checks.assertEqual(caught.exception.error, "source_words")
            moved = base / "moved.jsonl"
            cited = {"log": moved.as_posix(), "line": 2, "words": "error E42 in store.py"}
            copies = base / "log_copies"
            (copies / "claude").mkdir(parents=True)
            (copies / "claude" / moved.name).write_bytes(log.read_bytes())
            first, rest = log.read_bytes().split(b"\n", 1)
            inserted = json.dumps({"type": "summary", "summary": "Inserted when the log was rewritten."}).encode("utf-8")
            moved.write_bytes(first + b"\n" + inserted + b"\n" + rest)
            for where in (None, base / "no_copies"):
                with checks.assertRaises(Refusal) as caught:
                    check_source(cited, day, by_hand=True, copies=where)
                checks.assertEqual(caught.exception.error, "source_words")
            checks.assertEqual(check_source(cited, day, by_hand=True, copies=copies)["line"], 2)
            # A live log that cannot be read is no stop: its copy still verifies the citation, and without copies the
            # refusal names the log.
            real_check = check_record

            def unreadable_live(path: Path, *args: Any) -> None:
                if os.path.realpath(path) == os.path.realpath(moved):
                    raise PermissionError(13, "Permission denied")
                real_check(path, *args)
            globals()["check_record"] = unreadable_live
            try:
                checks.assertEqual(check_source(cited, day, by_hand=True, copies=copies)["line"], 2)
                with checks.assertRaises(Refusal) as caught:
                    check_source(cited, day, by_hand=True)
                checks.assertEqual(caught.exception.error, "source_unreadable")
            finally:
                globals()["check_record"] = real_check
            (copies / "claude" / moved.name).write_bytes(moved.read_bytes())
            with checks.assertRaises(Refusal) as caught:
                check_source(cited, day, by_hand=True, copies=copies)
            checks.assertEqual(caught.exception.error, "source_words")
            (copies / "claude" / f"{moved.stem}.format-02.jsonl").write_bytes(log.read_bytes())  # not a name the copier gives
            with checks.assertRaises(Refusal) as caught:
                check_source(cited, day, by_hand=True, copies=copies)
            checks.assertEqual(caught.exception.error, "source_words")
            # A numbered copy counts only when it opens the log's Codex session: a Claude log has none.
            (copies / "claude" / f"{moved.stem}.format-2.jsonl").write_bytes(log.read_bytes())
            with checks.assertRaises(Refusal) as caught:
                check_source(cited, day, by_hand=True, copies=copies)
            checks.assertEqual(caught.exception.error, "source_words")
            (copies / "claude" / moved.name).write_bytes(log.read_bytes())
            # The live log gone, a copy still verifies the citation for the lint; without copies it is missing.
            moved.unlink()
            checks.assertEqual(check_source(cited, day, by_hand=True, copies=copies)["line"], 2)
            with checks.assertRaises(Refusal) as caught:
                check_source(cited, day, by_hand=True)
            checks.assertEqual(caught.exception.error, "source_missing")
            # A saved path is read as written: a $ in a file name is no variable.
            dollar = base / "run$nosuchvariable.jsonl"
            dollar.write_bytes(log.read_bytes())
            checks.assertEqual(check_source({**cited, "log": dollar.as_posix()}, day, by_hand=True)["line"], 2)
            # It is read as written once the live log is gone too, so its copy is found.
            (copies / "claude" / dollar.name).write_bytes(dollar.read_bytes())
            dollar.unlink()
            checks.assertEqual(check_source({**cited, "log": dollar.as_posix()}, day, by_hand=True, copies=copies)["line"], 2)
            # A log name with brackets finds its copies: the name is matched as written, not as a pattern.
            bracket_copies = base / "bracket_copies"
            (bracket_copies / "claude").mkdir(parents=True)
            opening = json.dumps({"type": "session_meta", "payload": {"id": "run", "timestamp": "2026-12-12T00:00:00Z"}})
            for name in ("run[1].jsonl", "run[1].format-2.jsonl", "run1.jsonl"):
                (bracket_copies / "claude" / name).write_bytes(opening.encode("utf-8") + b"\n")   # one session's copies
            checks.assertEqual([found.name for found in log_copies(base / "run[1].jsonl", bracket_copies)],
                               ["run[1].jsonl", "run[1].format-2.jsonl"])
            # A copy that cannot be read is skipped for a later one that holds the record, and named when none does.
            unreadable_copy, real_record_at = copies / "claude" / dollar.name, record_at

            def failing_record_at(path: Path, line: int) -> dict[str, Any] | None:
                if Path(path) == unreadable_copy:
                    raise PermissionError(13, "Permission denied")
                return real_record_at(path, line)
            globals()["record_at"] = failing_record_at
            try:
                later_copy = copies / "later" / dollar.name   # a second copy of the same name, in another folder
                later_copy.parent.mkdir(exist_ok=True)
                later_copy.write_bytes(unreadable_copy.read_bytes())
                checks.assertEqual(check_source({**cited, "log": dollar.as_posix()}, day, by_hand=True, copies=copies)["line"], 2)
                later_copy.unlink()
                with checks.assertRaises(Refusal) as caught:
                    check_source({**cited, "log": dollar.as_posix()}, day, by_hand=True, copies=copies)
                checks.assertIn(f"copies that could not be read: {dollar.name} (Permission denied)", caught.exception.message)
            finally:
                globals()["record_at"] = real_record_at
            # A moved record whose serializer escaped the excerpt's letters is still found by the relocation search.
            lines = log.read_bytes().split(b"\n")
            checks.assertIn(b"error E42", lines[1])
            escaped = base / "escaped.jsonl"
            escaped.write_bytes(b"\n".join([lines[0], inserted, lines[1].replace(b"error E42", b"\\u0065rror E42"), *lines[2:]]))
            checks.assertEqual(excerpt_lines(escaped, cited["words"]), [3])
            # Line separators in metadata are escaped, so an entry stays on one line; a count int() refuses is no count.
            one = entry_line({"id": "0" * 12, "words": "first\u2028second\u2029third\x85fourth"}, "A prose line.")
            checks.assertEqual(len(one.splitlines()), 1)
            checks.assertIn("\\u2028", one)
            checks.assertIsNone(recorded_count(Doc(Path("count.md"), ["---", f"{COUNT}: \u00b2", "---"])))
            results.append("hashes, hand edits, adopt and skill defaults")

            with contextlib.redirect_stdout(io.StringIO()) as output:
                status = main(["--project-root", str(home), "--input", str(base / "missing.json")])
            checks.assertEqual((status, json.loads(output.getvalue())["error"]), (1, "invalid_json"))
            call_file = base / "call.json"
            call_file.write_text(json.dumps({"action": "update", "path": ".", "id": "0" * 12, "set": {"status": "solved"}}),
                                 encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                status = main(["--project-root", str(home), "--input", str(call_file)])
            checks.assertEqual((status, json.loads(output.getvalue())["error"]), (1, "unknown_id"))
            results.append("command line")
    finally:
        MAX_LINES, PATH_LIMIT, LOCK_WAIT = saved[0], saved[1], saved[2]
        if saved[3] is None:
            os.environ.pop("FIXTURE_ROOT", None)
        else:
            os.environ["FIXTURE_ROOT"] = saved[3]
    print("PASS " + ", ".join(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
