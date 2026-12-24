#!/usr/bin/env python3
"""Search recorded rules, find owner messages in session logs, and manage rule metadata.

It reads logs, records and settings; it writes only the --out file named for index, find or metadata, and the decision
record that add names.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.parse import quote, unquote, urlparse

TOOL_MAP = {
    "tags": ["design", "implementation"],
    "lint": "none",
    "usage": "references/owner-decisions.md",
    "skill": "context-management-with-markdown",
    "project": True,
}

KEY_WORDS = 6
CLAUDE_WRAPPERS = ("ide_opened_file", "ide_selection", "system-reminder")
CLAUDE_NOT_MESSAGES = (
    "<task-notification>",
    "<local-command-stdout>",
    "<local-command-stderr>",
    "<local-command-caveat>",
    "[Request interrupted by user",
)
LEADING_WRAPPER = re.compile(r"\A\s*<(" + "|".join(map(re.escape, CLAUDE_WRAPPERS)) + r")>.*?</\1>\s*", re.DOTALL)
PASTE_TAG = re.compile(r"</?pasted_content\b[^>]*>")
IMAGE_TAGS = re.compile(r"\A(?:\s*<image\b[^>]*>\s*</image>)+\s*")
COMMAND_NAME = re.compile(r"<command-name>(.*?)</command-name>", re.DOTALL)
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)
QUESTION_REPLY = ("<send_user_message_question_reply>", "</send_user_message_question_reply>")
IDE_PREFIXES = ("# Files mentioned by the user:", "# Context from my IDE setup:")
IDE_REQUEST = re.compile(r"^## My request(?: for Codex)?:[ \t]*\r?\n", re.MULTILINE)
CLAUDE_LINE = re.compile(rb'"type"\s*:\s*"(?:user|queue-operation)"|"queued_command"')
CODEX_LINE = re.compile(rb'"session_meta"|"user_message"|"role"\s*:\s*"user"')
TOOL_RESULT_KEY = b'"toolUseResult":'
REASONS = ("question", "information", "one-time task", "one-time exception", "repeats a rule", "replaced by a later rule")
TAGS = ("design", "implementation", "runtime")
TYPES = ("permission", "prohibition", "duty")
METADATA_KEYS = ("id", "strength", "type", "tags", "edited", "origin", "lint")
REQUIRED_KEYS = ("id", "tags", "edited", "origin", "lint")
ORIGIN_KEYS = ("log", "line", "words")
NOT_ON_DISK = "not on disk"
RULE_ID = re.compile(r"^[0-9a-f]{12}$")
LINT_NAME = re.compile(r"^custom_lint_[a-z0-9]+(?:_[a-z0-9]+)*$")
ANY_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
PLAIN_UNSAFE = re.compile(r"[,{}\[\]#\"]|: |^\s|\s$|^['&*!|>%@`]")
SOURCE = re.compile(
    r"^(?P<indent>[ \t]*)[-*+] (?P<date>\d{4}-\d{2}-\d{2}): "
    r"(?:\[(?P<label>[^\]\n]+), line (?P<label_line>\d+)\]\((?P<url>file:///[^)\s]+)\)"
    r"|(?P<gone>session log no longer on disk))"
    r", (?P<tick>`+)(?P<key>.+?)(?P=tick)(?!`)(?P<rest>.*)$"
)
HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t#]*$")
TOP_ITEM = re.compile(r"^[-*+][ \t]+(.*)$")
NESTED_ITEM = re.compile(r"^[ \t]+[-*+][ \t]+(.*)$")
QUOTE = re.compile(r"^ {0,3}>")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


@dataclass
class Message:
    harness: str
    log: Path
    line: int
    timestamp: str
    session: str
    cwd: str
    text: str

    def local(self, tz: tzinfo | None = None) -> datetime | None:
        return local_time(self.timestamp, tz)


@dataclass
class Source:
    file: str
    line_number: int
    date: str
    key: str
    rest: str
    label: str | None = None
    label_line: int | None = None
    url: str | None = None
    anchor: int | None = None
    gone: bool = False
    path: Path | None = None
    edited: str | None = None
    matched: Path | None = None   # the copy that holds the cited message, when the live log no longer does

    @property
    def log(self) -> Path | None:
        if self.path is not None:
            return self.path
        return url_to_path(self.url) if self.url else None


@dataclass
class Rule:
    line_number: int
    text: str
    subject: str | None
    metadata_line: int | None = None
    id: str = ""
    strength: str | None = None
    rule_type: str | None = None
    tags: list[str] = field(default_factory=list)
    edited: str = ""
    lint: str = ""
    origin: Source | None = None
    notes: int = 0


@dataclass
class Problem:
    code: str
    where: str
    detail: str


def local_time(timestamp: str, tz: tzinfo | None = None) -> datetime | None:
    if not timestamp:
        return None
    try:
        moment = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(tz)


def claude_folder_name(start_path: str) -> str:
    """Claude Code names a project folder after the session's start path, with '-' in place of each character that is
    not a letter or digit."""
    return re.sub(r"[^A-Za-z0-9]", "-", start_path)


def default_claude_home() -> Path:
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(configured) if configured else Path.home() / ".claude"


def default_codex_home() -> Path:
    configured = os.environ.get("CODEX_HOME")
    return Path(configured) if configured else Path.home() / ".codex"


def file_url(path: Path) -> str:
    text = Path(os.path.abspath(path)).as_posix()
    if not text.startswith("/"):
        text = "/" + text
    return "file://" + quote(text, safe="/:")


def url_to_path(url: str) -> Path:
    text = unquote(urlparse(url.split("#", 1)[0]).path)
    if re.match(r"^/[A-Za-z]:/", text):
        text = text[1:]
    return Path(text)


def canonical(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def within(root: str | Path, candidate: str | Path) -> bool:
    try:
        return os.path.commonpath((canonical(root), canonical(candidate))) == canonical(root)
    except ValueError:
        return False


def opening_words(text: str, words: int = KEY_WORDS) -> str:
    first = text.lstrip().split("\n", 1)[0].rstrip("\r")
    runs = list(re.finditer(r"\S+", first))
    return first[: runs[min(words, len(runs)) - 1].end()] if runs else ""


def code_span(key: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", key)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if key.startswith("`") or key.endswith("`") else ""
    return f"{fence}{pad}{key}{pad}{fence}"


def span_text(content: str) -> str:
    if len(content) >= 2 and content[0] == " " and content[-1] == " " and content.strip():
        return content[1:-1]
    return content


def source_line(message: Message, tz: tzinfo | None = None) -> str | None:
    key = opening_words(message.text)
    moment = message.local(tz)
    if not key or moment is None:
        return None
    link = f"[{message.log.name}, line {message.line}]({file_url(message.log)}#L{message.line})"
    return f"- {moment.date().isoformat()}: {link}, {code_span(key)}"


def rule_id(log_name: str, line: int, wording: str) -> str:
    """A rule's ID: the first 12 hexadecimal characters of the SHA-256 of its first origin's log file name, line and first wording."""
    return hashlib.sha256(f"{log_name}\n{line}\n{wording}".encode("utf-8")).hexdigest()[:12]


def flow_text(value: str) -> str:
    """A YAML flow scalar: plain when that parses back unchanged, otherwise double-quoted."""
    return json.dumps(value, ensure_ascii=False) if not value or PLAIN_UNSAFE.search(value) else value


def flow_items(body: str) -> list[str]:
    """Split a flow collection's body on commas outside double-quoted values."""
    parts: list[str] = []
    current: list[str] = []
    quoted = escaped = False
    for character in body:
        if quoted:
            current.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
            current.append(character)
        elif character == ",":
            parts.append("".join(current))
            current = []
        else:
            current.append(character)
    if quoted:
        raise ValueError("a double-quoted value is not closed")
    parts.append("".join(current))
    items = [part.strip() for part in parts]
    if items == [""]:
        return []
    if any(not item for item in items):
        raise ValueError("an empty item between commas")
    return items


def yaml_scalar(text: str) -> str:
    text = text.strip()
    if text.startswith('"'):
        value, end = json.JSONDecoder().raw_decode(text)
        if text[end:].strip():
            raise ValueError("text after a double-quoted value")
        return str(value)
    return text


def yaml_value(text: str) -> str | list[str] | dict[str, str]:
    """Parse the YAML subset a metadata block uses: a scalar, a flow sequence or a flow mapping of scalars."""
    text = text.strip()
    if text.startswith("["):
        if not text.endswith("]"):
            raise ValueError("a list must end with ]")
        return [yaml_scalar(item) for item in flow_items(text[1:-1])]
    if text.startswith("{"):
        if not text.endswith("}"):
            raise ValueError("a mapping must end with }")
        mapping: dict[str, str] = {}
        for item in flow_items(text[1:-1]):
            key, separator, value = item.partition(":")
            if not separator or not key.strip():
                raise ValueError(f"{item!r} is not key: value")
            if key.strip() in mapping:
                raise ValueError(f"{key.strip()} appears twice")
            mapping[key.strip()] = yaml_scalar(value)
        return mapping
    return yaml_scalar(text)


def metadata_block(message: Message, identifier: str, tags: list[str], edited: str, lint: str, strength: str | None = None, indent: str = "  ", rule_type: str | None = None) -> str:
    """The YAML block that sits under a rule, with the origin resolved from the message itself."""
    origin = f"{{log: {flow_text(message.log.as_posix())}, line: {message.line}, words: {json.dumps(opening_words(message.text), ensure_ascii=False)}}}"
    lines = ["```yaml", f"id: {identifier}", *([f"strength: {strength}"] if strength else []), *([f"type: {rule_type}"] if rule_type else []), f"tags: [{', '.join(tags)}]", f"edited: {edited}", f"origin: {origin}", f"lint: {lint}", "```"]
    return "".join(f"{indent}{line}\n" for line in lines)


def normalized(text: str) -> str:
    return " ".join(text.split())


def json_lines(path: Path, wanted: re.Pattern[bytes]) -> Iterator[tuple[int, dict[str, Any]]]:
    with path.open("rb") as handle:
        for number, raw in enumerate(handle, 1):
            if not wanted.search(raw) or TOOL_RESULT_KEY in raw:
                continue
            try:
                record = json.loads(raw)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield number, record


def is_human(origin: Any) -> bool:
    return not isinstance(origin, dict) or origin.get("kind") in (None, "human")


def strip_wrappers(text: str) -> str:
    changed = True
    while changed:
        changed = False
        match = LEADING_WRAPPER.match(text)
        if match:
            text, changed = text[match.end():], True
        for tag in CLAUDE_WRAPPERS:
            trimmed = text.rstrip()
            start = trimmed.rfind(f"<{tag}>")
            if trimmed.endswith(f"</{tag}>") and start >= 0:
                text, changed = trimmed[:start], True
    return text


def plain_text(text: str) -> str:
    """Reduce harness markup to what the owner typed: dialog answers, a slash command and its arguments, pasted text."""
    text = IMAGE_TAGS.sub("", text, count=1)
    stripped = text.lstrip()
    if stripped.startswith(QUESTION_REPLY[0]):
        body = stripped[len(QUESTION_REPLY[0]):].lstrip()
        try:
            items, offset = json.JSONDecoder().raw_decode(body)
        except ValueError:
            return ""
        if not isinstance(items, list) or not body[offset:].lstrip().startswith(QUESTION_REPLY[1]):
            return ""
        answers = [item["answer"] for item in items if isinstance(item, dict) and isinstance(item.get("answer"), str)]
        return "\n\n".join(answers).strip()
    if stripped.startswith(("<command-name>", "<command-message>")):
        name, arguments = COMMAND_NAME.search(stripped), COMMAND_ARGS.search(stripped)
        if name:
            extra = arguments.group(1).strip() if arguments else ""
            return name.group(1).strip() + (f" {extra}" if extra else "")
    return PASTE_TAG.sub("", text)


def claude_content(content: Any) -> tuple[str, bool]:
    """Return the typed text of a Claude Code message and whether it carries an image or document."""
    if isinstance(content, str):
        parts, attached = [content], False
    elif isinstance(content, list):
        parts = [str(item.get("text") or "") for item in content if isinstance(item, dict) and item.get("type") == "text"]
        attached = any(isinstance(item, dict) and item.get("type") in ("image", "document") for item in content)
    else:
        parts, attached = [], False
    kept = [text for text in (strip_wrappers(part) for part in parts) if text.strip()]
    joined = "\n\n".join(kept)
    return (joined if joined.lstrip().startswith(CLAUDE_NOT_MESSAGES) else plain_text(joined)), attached


def claude_messages(path: Path) -> list[Message]:
    session = path.stem
    typed: list[tuple[Message, bool]] = []
    queued: list[tuple[Message, Any]] = []
    operations: list[tuple[int, str, str, Any]] = []
    for number, record in json_lines(path, CLAUDE_LINE):
        kind = record.get("type")
        stamp = str(record.get("timestamp") or "")
        cwd = str(record.get("cwd") or "")
        if kind == "user":
            if record.get("isMeta") or "toolUseResult" in record or record.get("isCompactSummary"):
                continue
            if not is_human(record.get("origin")):
                continue
            text, attached = claude_content((record.get("message") or {}).get("content"))
            if text.lstrip().startswith(CLAUDE_NOT_MESSAGES) or not (text or attached):
                continue
            message = Message("claude", path, number, stamp, session, cwd, text)
            typed.append((message, record.get("promptSource") == "queued"))
        elif kind == "attachment":
            attachment = record.get("attachment") or {}
            if attachment.get("type") != "queued_command" or not is_human(attachment.get("origin")):
                continue
            text, attached = claude_content(attachment.get("prompt"))
            if text.lstrip().startswith(CLAUDE_NOT_MESSAGES) or not (text or attached):
                continue
            queued.append((Message("claude", path, number, stamp, session, cwd, text), attachment.get("delivery_id")))
        elif kind == "queue-operation":
            content = record.get("content")
            if isinstance(content, str) and content.strip():
                operations.append((number, stamp, content, record.get("deliveryId")))
    used: set[int] = set()
    for message, delivery in queued:
        for number, stamp, content, operation_delivery in operations:
            if number in used:
                continue
            if (delivery and operation_delivery == delivery) or normalized(content) == normalized(message.text):
                used.add(number)
                if number < message.line:
                    message.line, message.timestamp = number, stamp
    queued_texts = {normalized(message.text) for message, _ in queued}
    kept = [message for message, from_queue in typed if not (from_queue and normalized(message.text) in queued_texts)]
    return sorted(kept + [message for message, _ in queued], key=lambda item: item.line)


def codex_typed(text: str) -> str:
    stripped = IMAGE_TAGS.sub("", text, count=1).lstrip()
    if stripped.startswith(IDE_PREFIXES):
        requests = list(IDE_REQUEST.finditer(stripped))
        if requests:
            return plain_text(stripped[requests[-1].end():])
    return plain_text(text)


def codex_messages(path: Path) -> list[Message]:
    meta: dict[str, Any] = {}
    events: list[tuple[int, str, str]] = []
    items: list[tuple[int, str, str]] = []
    for number, record in json_lines(path, CODEX_LINE):
        kind = record.get("type")
        payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
        stamp = str(record.get("timestamp") or "")
        if kind == "session_meta" and not meta:
            meta = payload
        elif kind == "event_msg" and payload.get("type") == "user_message":
            events.append((number, stamp, str(payload.get("message") or "")))
        elif kind == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
            passthrough = payload.get("internal_chat_message_metadata_passthrough") or {}
            kinds = [str(item) for item in passthrough.get("content_item_kinds") or []]
            metadata = record.get("metadata") or {}
            if not kinds or not all(item.startswith("user.") for item in kinds) or metadata.get("inherited_user_message"):
                continue
            parts = payload.get("content") or []
            text = "".join(str(part.get("text") or "") for part in parts if isinstance(part, dict) and part.get("type") == "input_text")
            items.append((number, stamp, text))
    source = meta.get("source")
    if isinstance(source, dict) and "subagent" in source:
        return []
    session = str(meta.get("id") or path.stem)
    cwd = str(meta.get("cwd") or "")
    return [Message("codex", path, number, stamp, session, cwd, codex_typed(text)) for number, stamp, text in (events or items)]


def messages_in(path: Path) -> list[Message]:
    return codex_messages(path) if path.name.startswith("rollout-") else claude_messages(path)


def claude_logs(projects: Path) -> list[Path]:
    """Session logs sit directly in each project folder; subagent logs below a session folder are excluded."""
    return sorted(path for path in projects.glob("*/*.jsonl") if path.is_file()) if projects.is_dir() else []


def codex_logs(sessions: Path) -> list[Path]:
    return sorted(path for path in sessions.rglob("rollout-*.jsonl") if path.is_file()) if sessions.is_dir() else []


def all_messages(claude_root: Path | None, codex_root: Path | None) -> list[Message]:
    found: list[Message] = []
    for path in claude_logs(claude_root) if claude_root else []:
        found.extend(claude_messages(path))
    for path in codex_logs(codex_root) if codex_root else []:
        found.extend(codex_messages(path))
    return found


def index_entry(message: Message, tz: tzinfo | None = None) -> dict[str, Any]:
    moment = message.local(tz)
    return {
        "harness": message.harness,
        "log": str(message.log),
        "line": message.line,
        "session": message.session,
        "cwd": message.cwd,
        "local_time": moment.isoformat(timespec="seconds") if moment else None,
        "date": moment.date().isoformat() if moment else None,
        "key": opening_words(message.text),
        "source": source_line(message, tz),
        "text": message.text,
    }


def select(messages: list[Message], since: str | None, until: str | None, cwds: list[str], tz: tzinfo | None) -> list[Message]:
    chosen: list[Message] = []
    for message in messages:
        moment = message.local(tz)
        day = moment.date().isoformat() if moment else ""
        if since and day < since or until and day > until:
            continue
        if cwds and not any(in_folder(message, folder) for folder in cwds):
            continue
        chosen.append(message)
    return chosen


def in_folder(message: Message, folder: str) -> bool:
    """A message belongs to a folder when it was sent there, or, for Claude Code, when its session started there."""
    if message.cwd and within(folder, message.cwd):
        return True
    started = claude_folder_name(folder.rstrip("\\/")).casefold()
    return message.harness == "claude" and message.log.parent.name.casefold() == started


def write_text(path: Path, text: str) -> None:
    if not path.parent.is_dir():
        raise FileNotFoundError(f"the --out folder does not exist: {path.parent}")
    path.write_bytes(text.encode("utf-8"))


def visible_lines(text: str) -> Iterator[tuple[int, str]]:
    """Yield numbered lines outside HTML comments and fenced blocks."""
    blanked = re.sub(r"<!--.*?-->", lambda match: "\n" * match.group(0).count("\n"), text, flags=re.DOTALL)
    fence: tuple[str, int] | None = None
    for number, line in enumerate(blanked.split("\n"), 1):
        line = line.rstrip("\r")
        marker = FENCE.match(line)
        if marker:
            run = marker.group(1)
            if fence is None:
                fence = (run[0], len(run))
            elif fence[0] == run[0] and len(run) >= fence[1] and not marker.group(2).strip():
                fence = None
            continue
        if fence is None:
            yield number, line


def make_source(name: str, number: int, match: re.Match[str], problems: list[Problem]) -> Source:
    where = f"{name}:{number}"
    item = Source(name, number, match.group("date"), span_text(match.group("key")), match.group("rest"))
    try:
        date.fromisoformat(item.date)
    except ValueError:
        problems.append(Problem("source_format", where, f"not a calendar date: {item.date}"))
    if match.group("gone"):
        item.gone = True
        return item
    item.label, item.label_line = match.group("label"), int(match.group("label_line"))
    url, _, anchor = match.group("url").partition("#L")
    item.url = url
    if not anchor.isdigit():
        problems.append(Problem("source_format", where, "the link must end with #L and the line number"))
        return item
    item.anchor = int(anchor)
    if item.label_line != item.anchor or item.label != url_to_path(url).name:
        problems.append(Problem("source_link_mismatch", where, "the link text must name the log file and the line the link points to"))
    return item


def read_metadata(rule: Rule, body: list[tuple[int, str]], name: str, problems: list[Problem]) -> None:
    """Fill a rule from the YAML block under it; every problem names its line."""
    values: dict[str, tuple[int, Any]] = {}
    for number, raw in body:
        where = f"{name}:{number}"
        if not raw.strip():
            continue
        key, separator, value = raw.strip().partition(":")
        if not separator or key not in METADATA_KEYS:
            problems.append(Problem("metadata_format", where, f"{raw.strip()!r} is not one of the keys {', '.join(METADATA_KEYS)}"))
            continue
        if key in values:
            problems.append(Problem("metadata_format", where, f"{key} appears twice"))
            continue
        try:
            values[key] = (number, yaml_value(value))
        except ValueError as exc:
            problems.append(Problem("metadata_format", where, f"{key}: {exc}"))
    start = f"{name}:{rule.metadata_line}"
    for key in REQUIRED_KEYS:
        if key not in values:
            problems.append(Problem("metadata_format", start, f"the metadata has no {key}"))
    if "type" not in values:
        problems.append(Problem("rule_type", start, "the rule has no type: give it permission, prohibition or duty, or split it when it holds norms of more than one type"))

    def bad(key: str, detail: str) -> None:
        problems.append(Problem("metadata_format", f"{name}:{values[key][0]}", detail))

    if "id" in values:
        rule.id = str(values["id"][1])
        if not RULE_ID.match(rule.id):
            bad("id", "id is 12 lowercase hexadecimal characters")
    if "strength" in values:
        rule.strength = str(values["strength"][1])
        if rule.strength != "SHOULD":
            bad("strength", "only SHOULD is written; a rule without strength is MUST")
    if "type" in values:
        rule.rule_type = str(values["type"][1])
        if rule.rule_type not in TYPES:
            bad("type", f"type is one of {', '.join(TYPES)}: a permission allows an action, a prohibition forbids one, a duty requires one")
    if "tags" in values:
        tags = values["tags"][1]
        if not isinstance(tags, list) or not tags or any(tag not in TAGS for tag in tags) or len(set(tags)) != len(tags):
            bad("tags", f"tags is a list of one or more of {', '.join(TAGS)}")
        else:
            rule.tags = tags
    if "edited" in values:
        rule.edited = str(values["edited"][1])
        try:
            date.fromisoformat(rule.edited)
        except ValueError:
            bad("edited", f"not a calendar date: {rule.edited}")
            rule.edited = ""
    if "lint" in values:
        rule.lint = str(values["lint"][1])
        if rule.lint != "none" and not LINT_NAME.match(rule.lint):
            bad("lint", "lint is none or a custom_lint_<subject> name")
    if "origin" in values:
        number, origin = values["origin"]
        if not isinstance(origin, dict) or set(origin) - set(ORIGIN_KEYS) or not origin.get("log") or not origin.get("words"):
            bad("origin", "origin is {log: <path>, line: <number>, words: \"<first words>\"}")
            return
        gone = origin["log"] == NOT_ON_DISK
        line = origin.get("line")
        if gone and line is not None:
            bad("origin", f"an origin whose log is {NOT_ON_DISK} has no line")
            return
        if not gone and (line is None or not line.isdigit() or int(line) < 1):
            bad("origin", "the origin's line is the message's line number, counting from 1")
            return
        rule.origin = Source(
            name, number, "", origin["words"], "", anchor=None if gone else int(line), gone=gone,
            path=None if gone else Path(origin["log"]), edited=rule.edited or None,
        )


def parse_record(
    text: str, name: str = "record", draft: bool = False, *, read_legacy_origins: bool = False,
) -> tuple[list[Rule], list[Problem]]:
    rules: list[Rule] = []
    problems: list[Problem] = []
    subject: str | None = None
    rule: Rule | None = None
    lines = re.sub(r"<!--.*?-->", lambda match: "\n" * match.group(0).count("\n"), text, flags=re.DOTALL).split("\n")
    position = 0
    while position < len(lines):
        number, line = position + 1, lines[position].rstrip("\r")
        position += 1
        where = f"{name}:{number}"
        marker = ANY_FENCE.match(line)
        if marker:
            run, body = marker.group(1), []
            while position < len(lines):
                inner = lines[position].rstrip("\r")
                position += 1
                close = ANY_FENCE.match(inner)
                if close and close.group(1)[0] == run[0] and len(close.group(1)) >= len(run) and not close.group(2).strip():
                    break
                body.append((position, inner))
            if marker.group(2).strip() == "yaml" and line[:1] in (" ", "\t") and rule is not None:
                if rule.metadata_line is not None:
                    problems.append(Problem("metadata_format", where, "a rule has one metadata block"))
                else:
                    rule.metadata_line = number
                    read_metadata(rule, body, name, problems)
            continue
        heading = HEADING.match(line)
        if heading:
            if len(heading.group(1)) >= 2:
                subject, rule = heading.group(2), None
            continue
        if QUOTE.match(line):
            problems.append(Problem("record_quotation", where, "a quoted message; state the rule it gives instead"))
            continue
        top = TOP_ITEM.match(line)
        if top:
            if SOURCE.match(line):
                problems.append(Problem("old_source_line", where, "source lines are replaced by the rule's metadata block"))
                continue
            if subject is None:
                problems.append(Problem("rule_outside_subject", where, "group rules under subject headings"))
            rule = Rule(number, top.group(1).strip(), subject)
            rules.append(rule)
            continue
        nested = NESTED_ITEM.match(line)
        if not nested:
            continue
        if rule is None:
            problems.append(Problem("metadata_format", where, "an indented item with no rule above it"))
        elif citation := SOURCE.match(line):
            problems.append(Problem("old_source_line", where, "source lines are replaced by the rule's metadata block"))
            if read_legacy_origins and rule.origin is None:
                citation_problems: list[Problem] = []
                source = make_source(name, number, citation, citation_problems)
                if not citation_problems:
                    rule.origin = source
        elif nested.group(1).startswith("Review note"):
            rule.notes += 1
            if not draft:
                problems.append(Problem("review_note", where, "review notes belong in the draft, not the record"))
        else:
            problems.append(Problem("metadata_format", where, "under a rule sits only its metadata block and, in a draft, review notes"))
    seen: dict[str, int] = {}
    for item in rules:
        if item.metadata_line is None:
            problems.append(Problem("rule_without_metadata", f"{name}:{item.line_number}", "every rule has a metadata block with its origin"))
        elif item.id and RULE_ID.match(item.id):
            if item.id in seen:
                problems.append(Problem("duplicate_id", f"{name}:{item.metadata_line}", f"id {item.id} is also the id of the rule on line {seen[item.id]}"))
            else:
                seen[item.id] = item.line_number
    return rules, problems


def record_problems(text: str, draft: bool = False) -> tuple[list[Rule], list[Problem]]:
    """Checks of the record's form only, for the setup validator; check_files also checks each source against the logs."""
    return parse_record(text, "record", draft)


def parse_not_carried(text: str, name: str = "not-carried-over") -> tuple[list[Source], list[Problem]]:
    entries: list[Source] = []
    problems: list[Problem] = []
    for number, line in visible_lines(text):
        if not (TOP_ITEM.match(line) or NESTED_ITEM.match(line)):
            continue
        where = f"{name}:{number}"
        match = SOURCE.match(line)
        if not match:
            problems.append(Problem("source_format", where, "each entry is a source line followed by ': ' and its reason"))
            continue
        entry = make_source(name, number, match, problems)
        reason = entry.rest[2:].strip().lower() if entry.rest.startswith(": ") else ""
        if not reason.startswith(REASONS):
            problems.append(Problem("not_carried_reason", where, f"the reason must start with one of: {', '.join(REASONS)}"))
        entries.append(entry)
    return entries, problems


def copies_of(log: Path, copies: Path | None) -> list[Path]:
    """A log's copies in the session log copies folder: the files of the same name, then the copies session-log-copy.py
    starts after a Codex history format change, <stem>.format-<n><suffix>, by number."""
    if copies is None or not copies.is_dir():
        return []
    same = sorted(path for path in copies.rglob(glob.escape(log.name)) if path.is_file())   # [ ] * ? as written
    pattern = re.compile(re.escape(log.stem) + r"\.format-([2-9]|[1-9][0-9]+)" + re.escape(log.suffix))
    later = []
    for path in copies.rglob(f"{glob.escape(log.stem)}.format-*{glob.escape(log.suffix)}"):
        match = pattern.fullmatch(path.name)
        if match and path.is_file():
            later.append((int(match.group(1)), str(path), path))
    return same + [path for _, _, path in sorted(later)]


def check_against_logs(sources: list[Source], tz: tzinfo | None, cache: dict[str, dict[int, Message]], copies: Path | None = None) -> list[Problem]:
    """Problems with each source's cited message. With copies, a log no longer on disk is read from its copies, and so is
    a log rewritten after the source cited it, when the live log no longer holds the message but a copy does. A log's
    copies include those started after a Codex history format change, whose lines are numbered as in the rewritten log."""
    problems: list[Problem] = []
    for item in sources:
        if item.gone or item.anchor is None or item.log is None:
            continue
        where = f"{item.file}:{item.line_number}"
        kind = "origin" if item.path is not None else "source"
        gone_form = f"write log: {NOT_ON_DISK} and leave out the line" if kind == "origin" else "write 'session log no longer on disk' in place of the link"
        log, others = item.log, []
        try:
            present = log.is_file()
        except OSError:   # a folder that cannot be searched hides the log as surely as its removal: its copies are tried
            present = False
        if not present:
            others = copies_of(log, copies)
            if not others:
                problems.append(Problem(f"{kind}_log_missing", where, f"{log} is not on disk; {gone_form}"))
                continue
            log = others.pop(0)
        found = message_problems(item, log, where, kind, tz, cache)
        if not found and log != item.log:
            item.matched = log   # the copy read in place of a log no longer on disk
        if found and log == item.log:
            others = copies_of(log, copies)
        for copy in others:
            if not found:
                break
            if canonical(copy) != canonical(log) and not message_problems(item, copy, where, kind, tz, cache):
                found = []
                item.matched = copy   # the copy holds the cited message; the live log may hold another at this line
        problems.extend(found)
    return problems


def message_problems(item: Source, log: Path, where: str, kind: str, tz: tzinfo | None, cache: dict[str, dict[int, Message]]) -> list[Problem]:
    """Problems with the message one source cites, read from one log on disk."""
    problems: list[Problem] = []
    if canonical(log) not in cache:
        try:
            cache[canonical(log)] = {message.line: message for message in messages_in(log)}
        except OSError as error:   # reported, and the next copy is still read
            return [Problem(f"{kind}_log_unreadable", where, f"{log} cannot be read: {error.strerror or error}")]
    lines = cache[canonical(log)]
    message = lines.get(item.anchor)
    if message is None:
        starts = [number for number, found in lines.items() if found.text.lstrip().startswith(item.key)]
        hint = f"; those words start the owner message on line {starts}" if starts else ""
        return [Problem(f"{kind}_not_owner_message", where, f"line {item.anchor} of {log.name} holds no owner message{hint}")]
    if not message.text.lstrip().startswith(item.key):
        problems.append(Problem(f"{kind}_words_mismatch", where, f"the message starts with {opening_words(message.text)!r}"))
    moment = message.local(tz)
    day = moment.date().isoformat() if moment else "unknown"
    if item.date and day != item.date:
        problems.append(Problem("source_date_mismatch", where, f"the message's local date is {day}"))
    if item.edited and (moment is None or day > item.edited):
        problems.append(Problem("edited_before_origin", where, f"edited is {item.edited}, but the origin message's local date is {day}"))
    return problems


def check_files(
    records: list[Path], not_carried: Path | None, index: Path | None, draft: bool, tz: tzinfo | None = None, copies: Path | None = None,
) -> tuple[list[Problem], dict[str, int]]:
    rules: list[Rule] = []
    problems: list[Problem] = []
    owners: dict[str, tuple[int, str]] = {}
    for position, record in enumerate(records):
        found, more = parse_record(record.read_text(encoding="utf-8"), record.name, draft)
        problems.extend(more)
        for rule in found:
            if rule.id and RULE_ID.match(rule.id):
                where = f"{record}:{rule.metadata_line}"
                if rule.id in owners and owners[rule.id][0] != position:
                    problems.append(Problem("duplicate_id", where, f"id {rule.id} is also the id of the rule at {owners[rule.id][1]}"))
                owners.setdefault(rule.id, (position, where))
        rules.extend(found)
    record_sources = [rule.origin for rule in rules if rule.origin is not None]
    entries: list[Source] = []
    if not_carried is not None:
        entries, more = parse_not_carried(not_carried.read_text(encoding="utf-8"), not_carried.name)
        problems.extend(more)
    cache: dict[str, dict[int, Message]] = {}
    problems.extend(check_against_logs(record_sources + entries, tz, cache, copies))
    counts = {
        "records": len(records),
        "subjects": len({rule.subject for rule in rules}),
        "rules": len(rules),
        "should_rules": sum(rule.strength == "SHOULD" for rule in rules),
        "origins_off_disk": sum(item.gone for item in record_sources),
        "review_notes": sum(rule.notes for rule in rules),
        "not_carried_over": len(entries),
    }
    if index is not None:
        indexed = json.loads(index.read_text(encoding="utf-8")).get("messages") or []

        def covered(sources: list[Source]) -> dict[tuple[str, int], set[str | None]]:
            """For each log and line cited, the texts of the messages the citations verified: found there in the live
            log, or in the copy that held it. None, for a message no log was read for, stands for any text."""
            texts: dict[tuple[str, int], set[str | None]] = {}
            for item in sources:
                if item.log is not None:
                    message = cache.get(canonical(item.matched or item.log), {}).get(item.anchor)
                    texts.setdefault((canonical(item.log), item.anchor), set()).add(message.text if message else None)
            return texts

        def holds(texts: dict[tuple[str, int], set[str | None]], key: tuple[str, int], text: Any) -> bool:
            found = texts.get(key)
            return found is not None and (text is None or None in found or text in found)

        in_record, in_other = covered(record_sources), covered(entries)
        for entry in indexed:
            # An index row names its message by log, line and text, so a row saved before a log was rewritten is
            # covered by the citation that verified that message in a copy, and the message now at that line is not.
            key, text = (canonical(entry["log"]), int(entry["line"])), entry.get("text")
            where = f"{Path(entry['log']).name}:{entry['line']}"
            if holds(in_record, key, text) and holds(in_other, key, text):
                problems.append(Problem("coverage_duplicate", where, "an indexed message is in both files"))
            elif not holds(in_record, key, text) and not holds(in_other, key, text):
                problems.append(Problem("coverage_missing", where, "an indexed message is in neither file"))
        counts["indexed"] = len(indexed)
    return problems, counts


def retention_report(settings: Path, projects: Path) -> list[str]:
    value = None
    if settings.is_file():
        value = json.loads(settings.read_text(encoding="utf-8")).get("cleanupPeriodDays")
    lines = [
        f"cleanupPeriodDays: {value}" if value is not None
        else f"cleanupPeriodDays: not set in {settings}; Claude Code deletes session logs 30 days after their last write"
    ]
    logs = claude_logs(projects)
    if logs:
        oldest = min(datetime.fromtimestamp(path.stat().st_mtime) for path in logs)
        lines.append(f"Claude Code logs on disk: {len(logs)}; oldest last write {oldest.date().isoformat()}")
    else:
        lines.append(f"Claude Code logs on disk: 0 under {projects}")
    return lines


def emit_problems(problems: list[Problem], counts: dict[str, int]) -> None:
    for problem in problems:
        print(f"FAILED   {problem.code}: {problem.where}: {problem.detail}")
    print("COUNTS " + " ".join(f"{name}={value}" for name, value in counts.items()))
    print(f"SUMMARY problems={len(problems)}")


def run_index(args: argparse.Namespace, tz: tzinfo | None = None) -> int:
    messages = select(all_messages(args.claude_root, args.codex_root), args.since, args.until, args.cwd or [], tz)
    with_text = [message for message in messages if opening_words(message.text)]
    without = [message for message in messages if not opening_words(message.text)]
    document = {
        "claude_root": str(args.claude_root) if args.claude_root else None,
        "codex_root": str(args.codex_root) if args.codex_root else None,
        "filters": {"since": args.since, "until": args.until, "cwd": args.cwd or []},
        "messages": [index_entry(message, tz) for message in with_text],
        "without_text": [{"log": str(message.log), "line": message.line} for message in without],
    }
    write_text(args.out, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    counts = {harness: sum(message.harness == harness for message in with_text) for harness in ("claude", "codex")}
    print(f"INDEX claude={counts['claude']} codex={counts['codex']} without_text={len(without)} written={args.out}")
    return 0


def run_find(args: argparse.Namespace, tz: tzinfo | None = None) -> int:
    keys = list(args.keys or [])
    if args.keys_file:
        keys.extend(line.rstrip("\r") for line in args.keys_file.read_text(encoding="utf-8").split("\n") if line.strip())
    messages = all_messages(args.claude_root, args.codex_root)
    fold: Callable[[str], str] = (lambda value: value.casefold()) if args.ignore_case else (lambda value: value)
    results = []
    for key in keys:
        if args.contains:
            wanted = fold(normalized(key))
            hits = [message for message in messages if wanted in fold(normalized(message.text))]
        else:
            hits = [message for message in messages if fold(message.text.lstrip()).startswith(fold(key))]
        results.append({"key": key, "matches": [index_entry(message, tz) for message in hits]})
        for message in hits:
            print(f"FOUND    {key!r}: {source_line(message, tz) or f'{message.log}:{message.line}'}")
        if not hits:
            print(f"MISSING  {key!r}")
    missing = sum(not result["matches"] for result in results)
    if args.out:
        write_text(args.out, json.dumps({"results": results}, indent=2, ensure_ascii=False) + "\n")
    print(f"SUMMARY keys={len(keys)} found={len(keys) - missing} not_found={missing}")
    return 1 if missing else 0


def origin_reference(origin: Source | None) -> str:
    if origin is None:
        return "No owner message recorded."
    log = origin.log
    if log is None or not origin.anchor:
        return f"Session log unavailable. Opening words {code_span(origin.key)}."
    url = origin.url or file_url(log)
    return f"[{log.name}, line {origin.anchor}]({url}#L{origin.anchor})"


def run_rules(args: argparse.Namespace) -> int:
    query = normalized(args.query or "").casefold()
    if not query and args.tag is None:
        print("Give a rule search with --query or --tag.", file=sys.stderr)
        return 2
    try:
        rules, _ = parse_record(
            args.record.read_text(encoding="utf-8"), str(args.record), read_legacy_origins=True,
        )
    except (OSError, ValueError) as exc:
        print(f"Cannot read decision record {args.record}: {exc}", file=sys.stderr)
        return 2

    matches = [rule for rule in rules if rule.subject is not None and query in normalized(rule.text).casefold()]
    if args.tag is not None:
        untagged = sum(not rule.tags for rule in matches)
        if untagged:
            print(f"--tag skipped {untagged} rules without stored tags.", file=sys.stderr)
        matches = [rule for rule in matches if args.tag in rule.tags]
    if not matches:
        print("No matching rules.", file=sys.stderr)
        return 1

    record_url = file_url(args.record)
    for rule in matches:
        print(f"- {rule.text}")
        record_link = f"[Record line {rule.line_number}]({record_url}#L{rule.line_number})"
        print(f"  - {record_link} | {origin_reference(rule.origin)}")
    return 0


def run_check(args: argparse.Namespace, tz: tzinfo | None = None) -> int:
    problems, counts = check_files(args.record, args.not_carried_over, args.index, args.draft, tz, args.copies)
    emit_problems(problems, counts)
    return 1 if problems else 0


def session_log(session: str, claude_root: Path | None, codex_root: Path | None) -> Path:
    """The one log of a session: a Claude Code <session>.jsonl or a Codex rollout-*-<session>.jsonl."""
    found = [path for path in claude_logs(claude_root) if path.stem == session] if claude_root else []
    found += [path for path in codex_logs(codex_root) if path.stem.endswith(session)] if codex_root else []
    if len(found) != 1:
        raise LookupError(f"session {session} matches {len(found)} logs" + (f": {', '.join(map(str, found))}" if found else ""))
    return found[0]


def metadata_for(args: argparse.Namespace, tz: tzinfo | None = None) -> tuple[int, str, str]:
    """(status, metadata block, rule ID) for the metadata and add commands; a nonzero status has printed why."""
    tags = [tag.strip() for tag in args.tags.split(",") if tag.strip()]
    wrong = [tag for tag in tags if tag not in TAGS] or (["none given"] if not tags else []) or [tag for tag in tags if tags.count(tag) > 1]
    if wrong:
        print(f"FAILED   metadata_tags: {', '.join(wrong)}; tags are one or more of {', '.join(TAGS)}")
        return 2, "", ""
    if args.lint != "none" and not LINT_NAME.match(args.lint):
        print("FAILED   metadata_lint: lint is none or a custom_lint_<subject> name")
        return 2, "", ""
    if args.id is not None and not RULE_ID.match(args.id):
        print("FAILED   metadata_id: id is 12 lowercase hexadecimal characters")
        return 2, "", ""
    try:
        log = session_log(args.session, args.claude_root, args.codex_root)
    except LookupError as exc:
        print(f"FAILED   metadata_log: {exc}")
        return 1, "", ""
    message = next((item for item in messages_in(log) if item.line == args.line), None)
    if message is None or not opening_words(message.text):
        print(f"FAILED   metadata_origin: line {args.line} of {log} holds no owner message with text")
        return 1, "", ""
    moment = message.local(tz)
    edited = args.edited or (datetime.now(tz).date().isoformat())
    if moment is not None and moment.date().isoformat() > edited:
        print(f"FAILED   metadata_edited: {edited} is before the message's local date {moment.date().isoformat()}")
        return 2, "", ""
    identifier = args.id or rule_id(log.name, message.line, args.rule)
    block = metadata_block(message, identifier, tags, edited, args.lint, "SHOULD" if args.should else None, rule_type=args.type)
    return 0, block, identifier


def run_metadata(args: argparse.Namespace, tz: tzinfo | None = None) -> int:
    status, block, _ = metadata_for(args, tz)
    if status:
        return status
    if args.out:
        write_text(args.out, block)
    print(block, end="")
    return 0


def run_add(args: argparse.Namespace, tz: tzinfo | None = None) -> int:
    """Write the rule and its metadata block at the end of its subject's section in the decision record, making the
    section at the end of the record when no heading has that subject. The record is written only when it still
    parses with no new problem."""
    record = Path(os.path.abspath(args.record))
    rule, subject = args.rule.strip(), args.subject.strip()
    if not rule or "\n" in rule or "\r" in rule or chr(0x2014) in rule:
        print("FAILED   add_rule: a rule is one line of text without an em dash")
        return 2
    if not subject or "\n" in subject or "\r" in subject or subject.startswith("#"):
        print("FAILED   add_subject: the subject is a heading's text on one line, without #")
        return 2
    if not record.is_file():
        print(f"FAILED   add_record: {record} does not exist")
        return 1
    text = record.read_bytes().decode("utf-8")
    rules, before = parse_record(text, record.name)
    if any(item.text == rule for item in rules):
        print("FAILED   add_duplicate: the record already holds this rule; change it with metadata and an edit instead")
        return 1
    status, block, identifier = metadata_for(args, tz)
    if status:
        return status
    if any(item.id == identifier for item in rules):
        print(f"FAILED   add_id: the record already has a rule with id {identifier}")
        return 1
    lines = text.split("\n")
    headings = [(number, line) for number, line in visible_lines(text) if re.match(r"#{1,2} ", line)]
    found = next((number for number, line in headings if line.startswith("## ") and line[3:].strip() == subject), None)
    entry = f"- {rule}\n{block}".rstrip("\n").split("\n")
    if found is None:
        updated = text.rstrip("\n") + "\n\n## " + subject + "\n\n" + "\n".join(entry) + "\n"
    else:
        end = next((number - 1 for number, _ in headings if number > found), len(lines))
        while end > found and not lines[end - 1].strip():
            end -= 1
        updated = "\n".join(lines[:end] + entry + lines[end:])
        updated = updated if updated.endswith("\n") else updated + "\n"
    after_rules, after = parse_record(updated, record.name)
    if [item.id for item in after_rules].count(identifier) != 1 or len(after) > len(before):
        print("FAILED   add_parse: the record would not parse cleanly with the rule added; nothing was written")
        return 1
    partial = record.with_name(record.name + ".adding")
    partial.write_bytes(updated.encode("utf-8"))
    os.replace(partial, record)
    print(f"ADDED    {identifier} under ## {subject} in {record}")
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    roots = argparse.ArgumentParser(add_help=False)
    roots.add_argument("--claude-root", type=Path, default=default_claude_home() / "projects", help="Claude Code projects folder")
    roots.add_argument("--codex-root", type=Path, default=default_codex_home() / "sessions", help="Codex sessions folder")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    index = commands.add_parser("index", parents=[roots], help="list every owner message")
    index.add_argument("--out", type=Path, required=True)
    index.add_argument("--since", help="first local date, YYYY-MM-DD")
    index.add_argument("--until", help="last local date, YYYY-MM-DD")
    index.add_argument("--cwd", action="append", help="keep messages sent in this folder or inside it, and Claude Code sessions started there")
    find = commands.add_parser("find", parents=[roots], help="find the messages that start with, or contain, each key")
    find.add_argument("keys", nargs="*")
    find.add_argument("--keys-file", type=Path, help="one key per line")
    find.add_argument("--contains", action="store_true", help="match anywhere in the message, ignoring runs of whitespace")
    find.add_argument("--ignore-case", action="store_true")
    find.add_argument("--out", type=Path)
    rules = commands.add_parser("rules", help="search rules in a decision record and show their stored citations")
    rules.add_argument("--record", type=Path, required=True, help="the decision record Markdown file")
    rules.add_argument("--query", help="match a phrase in rule wording, ignoring case and runs of whitespace")
    rules.add_argument("--tag", choices=TAGS, help="return rules with this tag, also applying --query when given")
    rule = argparse.ArgumentParser(add_help=False)
    rule.add_argument("--session", required=True, help="session ID: a Claude Code log's file name without .jsonl, or the end of a Codex rollout file name")
    rule.add_argument("--line", type=int, required=True, help="line of the owner message the rule comes from")
    rule.add_argument("--rule", required=True, help="the rule's wording, which the ID is computed from")
    rule.add_argument("--type", required=True, choices=TYPES, help="what the rule does to an action: a permission allows it, a prohibition forbids it, a duty requires it")
    rule.add_argument("--tags", required=True, help="design, implementation or runtime, separated by commas")
    rule.add_argument("--lint", default="none", help="the custom_lint_<subject> lint the rule is included in, or none")
    rule.add_argument("--should", action="store_true", help="the rule is SHOULD, not MUST")
    rule.add_argument("--id", help="keep this existing ID when the rule's wording or origin changes")
    rule.add_argument("--edited", help="local date of the change, YYYY-MM-DD; defaults to today")
    metadata = commands.add_parser("metadata", parents=[roots, rule], help="write the metadata block for a rule, its origin resolved from the session log")
    metadata.add_argument("--out", type=Path)
    add = commands.add_parser("add", parents=[roots, rule], help="write a rule and its metadata block under its subject heading in the decision record")
    add.add_argument("--record", type=Path, required=True, help="the decision record Markdown file")
    add.add_argument("--subject", required=True, help="the subject heading's text; a new heading is added at the end when none matches")
    check = commands.add_parser("check", help="check records and a not-carried-over list against the logs")
    check.add_argument("--record", type=Path, action="append", required=True, help="a decision record; repeat to check IDs across records")
    check.add_argument("--not-carried-over", type=Path)
    check.add_argument("--index", type=Path, help="an index of messages, each of which must be in exactly one of --record and --not-carried-over")
    check.add_argument("--draft", action="store_true", help="allow review notes")
    check.add_argument("--copies", type=Path, help="session log copies folder to read a cited log from when it is no longer on disk, or was rewritten so the cited line no longer holds the message")
    retention = commands.add_parser("retention", parents=[roots], help="report cleanupPeriodDays and the oldest Claude Code log")
    retention.add_argument("--settings", type=Path, help="Claude Code settings.json; defaults to the one beside --claude-root")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print(f"FAILED   python_version: Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    args = parse_args(argv)
    if args.command == "index":
        return run_index(args)
    if args.command == "find":
        return run_find(args)
    if args.command == "rules":
        return run_rules(args)
    if args.command == "check":
        return run_check(args)
    if args.command == "metadata":
        return run_metadata(args)
    if args.command == "add":
        return run_add(args)
    if args.command == "retention":
        settings = args.settings or args.claude_root.parent / "settings.json"
        for line in retention_report(settings, args.claude_root):
            print(line)
        return 0
    print("FAILED   arguments: choose index, find, rules, metadata, add, check or retention")
    return 2


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
