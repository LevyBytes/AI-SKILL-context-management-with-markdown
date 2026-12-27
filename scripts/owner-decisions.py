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
import shutil
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from io import StringIO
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
AGENT_LINE = re.compile(rb'"role"\s*:\s*"assistant"')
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


def agent_messages_in(path: Path) -> list[Message]:
    """What the agent wrote to the owner in a session: no thinking, no tool call and nothing that a subagent wrote."""
    harness, found = "codex" if path.name.startswith("rollout-") else "claude", []
    for number, record in json_lines(path, AGENT_LINE):
        said = record.get("payload" if harness == "codex" else "message")
        if record.get("type") != ("response_item" if harness == "codex" else "assistant") or record.get("isSidechain") or not isinstance(said, dict):
            continue
        parts = said.get("content")
        parts = [{"type": "text", "text": parts}] if isinstance(parts, str) else parts if isinstance(parts, list) else []
        text = "\n\n".join(str(part.get("text") or "") for part in parts if isinstance(part, dict) and part.get("type") in ("text", "output_text"))
        if said.get("role") == "assistant" and text.strip():
            found.append(Message(harness, path, number, str(record.get("timestamp") or ""), path.stem, str(record.get("cwd") or ""), text))
    return found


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
    # A new name each time, so that nothing already there, such as a link that leads elsewhere, is written to.
    partial = record.with_name(f"{os.urandom(8).hex()}.adding")   # short, since the record's own name can be as long as one may be
    handle = open(partial, "xb")   # before the try: a file that is there already is not this call's to delete
    try:
        with handle:
            handle.write(updated.encode("utf-8"))
        os.replace(partial, record)
    except OSError:
        partial.unlink(missing_ok=True)
        raise
    print(f"ADDED    {identifier} under ## {subject} in {record}")
    return 0


# Self-test over synthetic logs.

FIXED_TZ = timezone(timedelta(hours=-8))


def jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(json.dumps(record, separators=(",", ":")).encode("utf-8") + b"\n" for record in records))


def claude_user(text: Any, stamp: str = "2026-11-24T05:30:00Z", **extra: Any) -> dict[str, Any]:
    record = {"type": "user", "message": {"role": "user", "content": text}, "timestamp": stamp, "cwd": "D:\\work\\Fixture", "origin": {"kind": "human"}}
    record.update(extra)
    return record


def codex_item(text: str, kinds: list[str], stamp: str = "2026-11-24T18:00:00Z", **metadata: Any) -> dict[str, Any]:
    return {
        "type": "response_item",
        "timestamp": stamp,
        "metadata": {"client_authored": False, **metadata},
        "payload": {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": text}],
            "internal_chat_message_metadata_passthrough": {"content_item_kinds": kinds},
        },
    }


def build_logs(base: Path) -> dict[str, Path]:
    claude = base / "claude" / "projects"
    folder = claude / claude_folder_name("D:\\work\\Fixture")
    session = folder / "11111111-aaaa.jsonl"
    jsonl(session, [
        {"type": "session-owner", "sessionId": "11111111-aaaa"},
        {"type": "queue-operation", "operation": "enqueue", "timestamp": "2026-11-24T05:29:59Z"},
        claude_user("Use tabs in Makefiles please, i keep fixing this"),
        claude_user([{"type": "text", "text": "<command-caveat>meta</command-caveat>"}], isMeta=True),
        claude_user([{"type": "tool_result", "content": "ok"}], toolUseResult={"stdout": "ok"}),
        {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Done."}]}},
        claude_user("<task-notification>agent finished</task-notification>", origin={"kind": "task-notification"}),
        {"type": "queue-operation", "operation": "enqueue", "content": "also no em dashes in docs", "deliveryId": "d1", "timestamp": "2026-11-24T06:00:00Z"},
        {"type": "attachment", "timestamp": "2026-11-24T06:00:01Z", "cwd": "D:\\work\\Fixture", "attachment": {"type": "queued_command", "prompt": [{"type": "text", "text": "also no em dashes in docs"}], "delivery_id": "d1", "origin": {"kind": "human"}}},
        {"type": "queue-operation", "operation": "remove", "content": "also no em dashes in docs", "deliveryId": "d1", "timestamp": "2026-11-24T06:00:02Z"},
        claude_user([{"type": "text", "text": "<ide_opened_file>The user opened a.txt</ide_opened_file>"}, {"type": "text", "text": "Check the build output first"}], stamp="2026-11-24T07:00:00Z"),
        claude_user("Summary of the earlier conversation", isCompactSummary=True),
        claude_user("<local-command-stdout>done</local-command-stdout>"),
        {"type": "attachment", "timestamp": "2026-11-24T08:00:00Z", "attachment": {"type": "queued_command", "prompt": "<task-notification>x</task-notification>", "origin": {"kind": "task-notification"}}},
    ])
    jsonl(folder / "11111111-aaaa" / "subagents" / "agent-1.jsonl", [claude_user("Subagent prompt text")])
    codex = base / "codex" / "sessions"
    day = codex / "2026" / "11" / "24"
    new = day / "rollout-2026-11-24T10-00-00-new.jsonl"
    jsonl(new, [
        {"type": "session_meta", "timestamp": "2026-11-24T18:00:00Z", "payload": {"id": "new", "cwd": "D:\\work\\Fixture", "source": "vscode"}},
        codex_item("# AGENTS.md instructions for D:\\work\\Fixture", ["agents_md.instructions", "environments.environment_context"]),
        codex_item("Prefer pathlib over os.path in scripts", ["user.text"]),
        codex_item("Prefer pathlib over os.path in scripts", ["user.text"], inherited_user_message=True),
        codex_item("# Files mentioned by the user:\n\n## a.txt: D:\\work\\a.txt\n\n## My request:\nKeep LF endings everywhere", ["user.text"]),
        {"type": "response_item", "timestamp": "2026-11-24T18:01:00Z", "payload": {"type": "message", "role": "assistant", "content": []}},
    ])
    old = day / "rollout-2026-11-24T09-00-00-old.jsonl"
    jsonl(old, [
        {"type": "session_meta", "timestamp": "2026-11-24T17:00:00Z", "payload": {"id": "old", "cwd": "D:\\work\\Other", "source": "cli"}},
        {"type": "response_item", "timestamp": "2026-11-24T17:00:01Z", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Old style rule text"}]}},
        {"type": "event_msg", "timestamp": "2026-11-24T17:00:01Z", "payload": {"type": "user_message", "message": "Old style rule text"}},
    ])
    sub = day / "rollout-2026-11-24T11-00-00-sub.jsonl"
    jsonl(sub, [
        {"type": "session_meta", "timestamp": "2026-11-24T19:00:00Z", "payload": {"id": "sub", "cwd": "D:\\work\\Fixture", "source": {"subagent": {"other": "guardian"}}}},
        codex_item("Subagent copy of a message", ["user.text"]),
    ])
    return {"claude": claude, "codex": codex, "session": session, "new": new, "old": old}


def link(log: Path, line: int) -> str:
    return f"[{log.name}, line {line}]({file_url(log)}#L{line})"


def meta(log: Path | None, line: int | None, words: str, identifier: str, edited: str = "2026-11-24", tags: str = "implementation", extra: str = "", lint: str = "none", rule_type: str = "duty") -> str:
    origin = f"log: {flow_text(log.as_posix())}, line: {line}" if log is not None else f"log: {NOT_ON_DISK}"
    return (
        f"  ```yaml\n  id: {identifier}\n{extra}  type: {rule_type}\n  tags: [{tags}]\n  edited: {edited}\n"
        f"  origin: {{{origin}, words: {json.dumps(words)}}}\n  lint: {lint}\n  ```\n"
    )


def record_text(logs: dict[str, Path], **change: str) -> str:
    claude_meta = change.get("claude", meta(logs["session"], 3, "Use tabs in Makefiles please,", "aaaaaaaaaaa1"))
    codex_meta = meta(logs["new"], 3, "Prefer pathlib over os.path", "bbbbbbbbbbb2", tags="design, implementation", extra="  strength: SHOULD\n")
    return (
        "# Owner decisions\n\nThis record holds the owner's rules.\n\n<!--\n- Not a rule: comments are skipped.\n-->\n\n"
        f"## Build files\n\n- Makefiles indent with tabs.\n{claude_meta}{change.get('extra', '')}"
        f"\n## Scripts\n\n- Scripts use pathlib for paths.\n{codex_meta}"
        f"- Shell scripts start with a shebang line.\n{meta(None, None, 'shebang first', 'ccccccccccc3', edited='2026-10-02', lint='custom_lint_text')}"
        f"{change.get('tail', '')}"
    )


def not_carried_text(logs: dict[str, Path], drop: int | None = None, reason: str = "one-time task") -> str:
    entries = [
        (8, logs["session"], "2026-11-23", "`also no em dashes in docs`", "replaced by a later rule: Documents use no em dashes."),
        (11, logs["session"], "2026-11-23", "`Check the build output first`", reason),
        (5, logs["new"], "2026-11-24", "`Keep LF endings everywhere`", "information"),
        (3, logs["old"], "2026-11-24", "`Old style rule text`", "question"),
    ]
    lines = [f"- {day}: {link(log, line)}, {key}: {why}" for line, log, day, key, why in entries if line != drop or log != logs["session"]]
    return "# Not carried over\n\n" + "\n".join(lines) + "\n"


def run_self_test(work: Path) -> int:
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="owner-decisions-fixtures-", dir=work))
    results: list[tuple[str, bool, str]] = []

    def check(name: str, test: Callable[[], str]) -> None:
        try:
            results.append((name, True, test()))
        except Exception as exc:  # each check reports on its own
            results.append((name, False, f"{type(exc).__name__}: {exc}"))

    try:
        logs = build_logs(temporary)
        before = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in temporary.rglob("*.jsonl")}
        claude = claude_messages(logs["session"])
        codex_new = codex_messages(logs["new"])

        def problem_codes(record: str, other: str | None = None, draft: bool = False, index: bool = True, copies: Path | None = None, second: str | None = None,
                          extra: list[dict] | None = None) -> set[str]:
            folder = Path(tempfile.mkdtemp(prefix="case-", dir=temporary))
            (folder / "OWNER_DECISIONS.md").write_text(record, encoding="utf-8", newline="\n")
            records = [folder / "OWNER_DECISIONS.md"]
            if second is not None:
                (folder / "other").mkdir()
                records.append(folder / "other" / "OWNER_DECISIONS.md")
                records[1].write_text(second, encoding="utf-8", newline="\n")
            other_path = folder / "not-carried-over.md"
            other_path.write_text(not_carried_text(logs) if other is None else other, encoding="utf-8", newline="\n")
            index_path = folder / "index.json"
            messages = all_messages(logs["claude"], logs["codex"])
            index_path.write_text(json.dumps({"messages": [index_entry(item, FIXED_TZ) for item in messages] + (extra or [])}), encoding="utf-8")
            found, _ = check_files(records, other_path, index_path if index else None, draft, FIXED_TZ, copies)
            return {item.code for item in found}

        def expect(record: str, codes: set[str], other: str | None = None, draft: bool = False) -> str:
            observed = problem_codes(record, other, draft)
            assert observed == codes, f"expected {sorted(codes)}, observed {sorted(observed)}"
            return f"rejected with only {sorted(codes) or 'no problems'}"

        def folder_name() -> str:
            assert claude_folder_name("D:\\work\\My_App") == "D--work-My-App"
            return "D:\\work\\My_App maps to D--work-My-App"

        def claude_index() -> str:
            assert [item.line for item in claude] == [3, 8, 11], [item.line for item in claude]
            return "three owner messages; meta, tool result, task notification, summary and command output skipped"

        def claude_queued() -> str:
            assert claude[1].line == 8 and claude[1].timestamp == "2026-11-24T06:00:00Z"
            return "a queued message cites its earliest line"

        def claude_ide() -> str:
            assert claude[2].text == "Check the build output first", claude[2].text
            return "IDE context parts are not typed text"

        def claude_subagents() -> str:
            found = all_messages(logs["claude"], None)
            assert len(found) == 3 and not any("Subagent" in item.text for item in found)
            return "subagent logs are not read"

        def codex_new_format() -> str:
            assert [item.line for item in codex_new] == [3, 5], [item.line for item in codex_new]
            return "user.text items count; instructions and inherited copies do not"

        def codex_ide() -> str:
            assert codex_new[1].text == "Keep LF endings everywhere", codex_new[1].text
            return "the typed text follows the My request line"

        def codex_old_format() -> str:
            found = codex_messages(logs["old"])
            assert [item.line for item in found] == [3], [item.line for item in found]
            return "user_message events are used once, without the duplicate item"

        def codex_subagent() -> str:
            found = all_messages(None, logs["codex"])
            assert len(found) == 3 and not any("Subagent" in item.text for item in found)
            return "subagent sessions are skipped"

        def agent_texts() -> str:
            folder = temporary / "agent"
            claude_log, codex_log = folder / "44444444-cccc.jsonl", folder / "rollout-2026-11-24T12-00-00-agent.jsonl"
            said = lambda content, **more: {"type": "assistant", "timestamp": "2026-11-24T06:00:00Z", "message": {"role": "assistant", "content": content}, **more}
            jsonl(claude_log, [
                claude_user("Look at \"role\": \"assistant\""),
                said([{"type": "thinking", "thinking": "Hidden"}, {"type": "text", "text": "Shown"}, {"type": "tool_use", "name": "Bash", "input": {}}]),
                said([{"type": "text", "text": "Of a subagent"}], isSidechain=True),
                said("Plain"), said([{"type": "thinking", "thinking": "Hidden"}]),
            ])
            item = lambda role, kind, text: {"type": "response_item", "timestamp": "2026-11-24T06:00:00Z", "payload": {
                "type": "message", "role": role, "content": [{"type": kind, "text": text}]}}
            quoting = item("developer", "output_text", "No")
            quoting["payload"]["about"] = {"role": "assistant"}
            jsonl(codex_log, [quoting, item("assistant", "output_text", "Shown"), {"type": "event_msg", "payload": {
                "type": "agent_message", "message": "Shown", "role": "assistant"}}])
            found = [[(one.harness, one.line, one.text) for one in agent_messages_in(log)] for log in (claude_log, codex_log)]
            assert found == [[("claude", 2, "Shown"), ("claude", 4, "Plain")], [("codex", 2, "Shown")]], found
            return "what the agent wrote to the owner is read once, without its thinking, its tool calls and its subagents"

        def harness_markup() -> str:
            folder = temporary / "markup"
            claude_log = folder / "claude" / "33333333-bbbb.jsonl"
            jsonl(claude_log, [
                claude_user("<command-message>model</command-message>\n<command-name>/model</command-name>\n<command-args>opus</command-args>"),
                claude_user('<pasted_content id="a1">\nTraceback: build failed\n</pasted_content>\nplease explain this'),
                claude_user([{"type": "text", "text": "[Request interrupted by user for tool use]"}]),
            ])
            reply = json.dumps([{"questionItemId": "q", "question": "Which folder?", "answer": "Use the docs folder"}])
            codex_log = folder / "codex" / "rollout-2026-11-24T12-00-00-markup.jsonl"
            jsonl(codex_log, [
                {"type": "session_meta", "timestamp": "2026-11-24T18:00:00Z", "payload": {"id": "markup", "cwd": "D:\\work\\Fixture", "source": "vscode"}},
                codex_item(f"{QUESTION_REPLY[0]}\n{reply}\n{QUESTION_REPLY[1]}", ["user.text"]),
                codex_item('<image name=[Image #1] path="D:\\shot.png"></image>', ["user.text", "user.image"]),
            ])
            claude_texts = [item.text for item in claude_messages(claude_log)]
            codex_texts = [item.text for item in codex_messages(codex_log)]
            assert claude_texts == ["/model opus", "\nTraceback: build failed\n\nplease explain this"], claude_texts
            assert codex_texts == ["Use the docs folder", ""], codex_texts
            unanswered = json.dumps([{"question": "Which folder?"}])
            assert not plain_text(QUESTION_REPLY[0] + unanswered + QUESTION_REPLY[1])
            assert not plain_text(QUESTION_REPLY[0] + reply)
            literal = f"Document {QUESTION_REPLY[1]} here"
            wrapped = QUESTION_REPLY[0] + json.dumps([{"answer": literal}])
            assert plain_text(wrapped + QUESTION_REPLY[1]) == literal
            assert not plain_text(wrapped)
            assert codex_typed('# Context from my IDE setup:\n## My request:\n<image name="label"></image>'
                               + wrapped + QUESTION_REPLY[1]) == literal
            return "slash commands, pasted text, dialog answers and messages with only an image reduce to what was typed; interruption notices are skipped"

        def session_folder() -> str:
            moved = Message("claude", logs["session"], 3, "2026-11-24T05:30:00Z", "s", "D:\\work\\Elsewhere", "Use tabs")
            assert select([moved], None, None, ["D:\\work\\Fixture"], FIXED_TZ) == [moved]
            assert select([moved], None, None, ["D:\\work\\Other"], FIXED_TZ) == []
            return "--cwd keeps a Claude Code message whose session started in the folder after its working folder moved"

        def local_dates() -> str:
            assert claude[0].local(FIXED_TZ).date().isoformat() == "2026-11-23"
            return "05:30 UTC on 2026-11-24 is 2026-11-23 at UTC-8"

        def source_round_trip() -> str:
            message = Message("claude", logs["session"], 3, "2026-11-24T05:30:00Z", "s", "", "Run `make` then tidy up the rest")
            line = "  " + source_line(message, FIXED_TZ)
            match = SOURCE.match(line)
            assert match and span_text(match.group("key")) == "Run `make` then tidy up the", line
            assert opening_words("  first words\nsecond line", 6) == "first words"
            return "a key with a backtick survives format and parse; keys end before the first line break"

        def url_round_trip() -> str:
            path = temporary / "a folder (x86)" / "log.jsonl"
            url = file_url(path)
            assert " " not in url and "(" not in url and url_to_path(url) == Path(os.path.abspath(path))
            return "spaces and parentheses are escaped and resolve back"

        def valid_record() -> str:
            observed = problem_codes(record_text(logs))
            assert not observed, sorted(observed)
            return "record, not-carried-over list and index agree with the logs"

        def wrong_line() -> str:
            return expect(record_text(logs, claude=meta(logs["session"], 4, "Use tabs in Makefiles please,", "aaaaaaaaaaa1")), {"origin_not_owner_message", "coverage_missing"})

        def wrong_words() -> str:
            return expect(record_text(logs, claude=meta(logs["session"], 3, "Use tabs in makefiles", "aaaaaaaaaaa1")), {"origin_words_mismatch"})

        def edited_early() -> str:
            return expect(record_text(logs, claude=meta(logs["session"], 3, "Use tabs in Makefiles please,", "aaaaaaaaaaa1", edited="2026-11-22")), {"edited_before_origin"})

        def missing_log() -> str:
            gone = logs["session"].with_name("22222222-gone.jsonl")
            return expect(record_text(logs, tail=f"- Tabs, not spaces.\n{meta(gone, 7, 'tabs not spaces', 'ddddddddddd4')}"), {"origin_log_missing"})

        def copy_fallback() -> str:
            copies = temporary / "copies"
            gone = logs["session"].with_name("33333333-copied.jsonl")
            (copies / "sub").mkdir(parents=True, exist_ok=True)
            (copies / "sub" / gone.name).write_bytes(logs["session"].read_bytes())
            record = record_text(logs, tail=f"- Tabs in every Makefile.\n{meta(gone, 3, 'Use tabs in Makefiles please,', 'eeeeeeeeeee5')}")
            assert problem_codes(record) == {"origin_log_missing"}
            observed = problem_codes(record, copies=copies)
            assert observed == set(), f"observed {sorted(observed)}"
            return "an origin log no longer on disk is read from its copy with --copies"

        def rewritten_fallback() -> str:
            copies = temporary / "rewritten_copies"
            live = temporary / "rewritten" / "44444444-rewritten.jsonl"   # outside the indexed log folders
            live.parent.mkdir(parents=True, exist_ok=True)
            original = logs["session"].read_bytes()
            (copies / "sub").mkdir(parents=True, exist_ok=True)
            (copies / "sub" / live.name).write_bytes(original)
            first, rest = original.split(b"\n", 1)
            live.write_bytes(first + b"\n" + json.dumps({"type": "summary", "summary": "inserted"}).encode("utf-8") + b"\n" + rest)
            record = record_text(logs, tail=f"- Tabs in each Makefile.\n{meta(live, 3, 'Use tabs in Makefiles please,', 'fffffffffff6')}")
            moved = problem_codes(record)
            assert moved and moved <= {"origin_not_owner_message", "origin_words_mismatch"}, f"observed {sorted(moved)}"
            observed = problem_codes(record, copies=copies)
            assert observed == set(), f"observed {sorted(observed)}"
            (copies / "sub" / live.name).write_bytes(live.read_bytes())
            observed = problem_codes(record, copies=copies)
            assert observed == moved, f"observed {sorted(observed)}"
            return "an origin log rewritten after the rule cited it is read from its copy with --copies"

        def rewritten_other_message_uncovered() -> str:
            copies = temporary / "replaced_copies"
            live = temporary / "replaced" / "55555555-replaced.jsonl"   # outside the indexed log folders
            live.parent.mkdir(parents=True, exist_ok=True)
            original = logs["session"].read_bytes()
            (copies / "sub").mkdir(parents=True, exist_ok=True)
            (copies / "sub" / live.name).write_bytes(original)
            lines = original.split(b"\n")
            assert b"Use tabs in Makefiles please," in lines[2]
            lines[2] = lines[2].replace(b"Use tabs in Makefiles please,", b"Keep the README short please,")
            live.write_bytes(b"\n".join(lines))
            record = record_text(logs, tail=f"- Tabs in all Makefiles.\n{meta(live, 3, 'Use tabs in Makefiles please,', 'fffffffffff7')}")
            assert problem_codes(record, copies=copies) == set()
            said = {message.line: message.text for message in messages_in(copies / "sub" / live.name)}[3]
            now_there = {message.line: message.text for message in messages_in(live)}[3]
            observed = problem_codes(record, copies=copies, extra=[{"log": str(live), "line": 3, "text": now_there}])
            assert observed == {"coverage_missing"}, f"observed {sorted(observed)}"
            # An index saved before the rewrite names the cited message: the rule covers it.
            observed = problem_codes(record, copies=copies, extra=[{"log": str(live), "line": 3, "text": said}])
            assert observed == set(), f"observed {sorted(observed)}"
            return ("a rule held through a copy covers the message an index saved before the rewrite names, and not "
                    "the other message now at its line in the live log")

        def copies_named_literally() -> str:
            folder = temporary / "bracket_copies"
            (folder / "sub").mkdir(parents=True)
            opening = json.dumps({"type": "session_meta", "payload": {"id": "run", "timestamp": "2026-11-24T18:00:00Z"}})
            for name in ("rollout-run[1].jsonl", "rollout-run[1].format-2.jsonl", "rollout-run1.jsonl"):
                (folder / "sub" / name).write_bytes(opening.encode("utf-8") + b"\n")   # one session's copies
            found = [path.name for path in copies_of(temporary / "rollout-run[1].jsonl", folder)]
            assert found == ["rollout-run[1].jsonl", "rollout-run[1].format-2.jsonl"], found
            return "a log name with brackets finds its copies, matched as written"

        def unreadable_copy_skipped() -> str:
            copies = temporary / "unreadable_copies"
            gone = temporary / "gone-unreadable" / "66666666-unreadable.jsonl"   # never on disk
            (copies / "sub").mkdir(parents=True)
            (copies / "sub" / gone.name).write_bytes(logs["session"].read_bytes())
            later = copies / "sub2" / gone.name   # a second copy of the same name, in another folder
            later.parent.mkdir()
            later.write_bytes(logs["session"].read_bytes())
            record = record_text(logs, tail=f"- Tabs in Makefiles.\n{meta(gone, 3, 'Use tabs in Makefiles please,', 'fffffffffff8')}")
            real = globals()["messages_in"]

            def failing(path: Path) -> list[Message]:
                if canonical(path) == canonical(copies / "sub" / gone.name):
                    raise PermissionError(13, "Permission denied")
                return real(path)
            globals()["messages_in"] = failing
            try:
                held = problem_codes(record, copies=copies)
                later.unlink()
                alone = problem_codes(record, copies=copies)
            finally:
                globals()["messages_in"] = real
            assert held == set() and alone == {"origin_log_unreadable"}, (held, alone)
            return "a copy that cannot be read is reported, and a later copy that holds the message still clears it"

        def format_copy_fallback() -> str:
            gone = logs["new"].with_name("rollout-2026-11-24T12-30-00-formatted.jsonl")
            head = [codex_item("# AGENTS.md instructions for D:\\work\\Fixture", ["agents_md.instructions"]), codex_item("Use semantic version tags", ["user.text"])]

            def opening(mode: str) -> dict[str, Any]:
                return {"type": "session_meta", "timestamp": "2026-11-24T18:00:00Z",
                        "payload": {"id": "formatted", "timestamp": "2026-11-24T18:00:00Z", "cwd": "D:\\work\\Fixture", "history_mode": mode}}

            legacy = [opening("legacy"), *head, codex_item("Tag every release", ["user.text"])]
            paginated = [opening("paginated"), *head, codex_item("Keep the changelog current", ["user.text"])]
            paginated = [{"ordinal": number, **record} for number, record in enumerate(paginated)]
            only_earlier, both = temporary / "format_copies_earlier", temporary / "format_copies_both"
            jsonl(only_earlier / gone.name, legacy)
            jsonl(only_earlier / f"{gone.stem}.format-02.jsonl", paginated)   # not a name session-log-copy.py gives
            jsonl(both / gone.name, legacy)
            jsonl(both / "sub" / f"{gone.stem}.format-2.jsonl", paginated)
            record = record_text(logs, tail=f"- Keep the changelog current.\n{meta(gone, 4, 'Keep the changelog current', 'a1a1a1a1a1a1')}")
            assert problem_codes(record) == {"origin_log_missing"}
            earlier = problem_codes(record, copies=only_earlier)
            assert earlier == {"origin_words_mismatch"}, f"observed {sorted(earlier)}"
            observed = problem_codes(record, copies=both)
            assert observed == set(), f"observed {sorted(observed)}"
            # A live log whose folder cannot be searched counts as not on disk: its copy is still read.
            real_is_file = Path.is_file

            def unsearchable(self: Path, *args: Any, **kwargs: Any) -> bool:
                if os.path.realpath(self) == os.path.realpath(gone):
                    raise PermissionError(13, "Permission denied")
                return real_is_file(self, *args, **kwargs)
            Path.is_file = unsearchable
            try:
                hidden, hidden_alone = problem_codes(record, copies=both), problem_codes(record)
            finally:
                Path.is_file = real_is_file
            assert hidden == set() and hidden_alone == {"origin_log_missing"}, (hidden, hidden_alone)
            unsaid = record_text(logs, tail=f"- Keep the changelog current.\n{meta(gone, 4, 'Keep the release notes', 'a1a1a1a1a1a1')}")
            observed = problem_codes(unsaid, copies=both)
            assert observed == {"origin_words_mismatch"}, f"observed {sorted(observed)}"
            return ("a message cited after a Codex history format change is read from the copy started then; other "
                    "names and unsaid words are still reported")

        def quotation() -> str:
            return expect(record_text(logs, extra="\n> Use tabs in Makefiles please, i keep fixing this\n"), {"record_quotation"})

        def no_metadata() -> str:
            return expect(record_text(logs, tail="- Every script has a self-test.\n"), {"rule_without_metadata"})

        def duplicate_id() -> str:
            repeated = f"- Every script has a self-test.\n{meta(None, None, 'self-test please', 'aaaaaaaaaaa1')}"
            observed = expect(record_text(logs, tail=repeated), {"duplicate_id"})
            other = f"# Owner decisions\n\n## Tests\n\n{repeated}"
            assert problem_codes(record_text(logs), second=other) == {"duplicate_id"}
            return observed + "; also across two records with the same file name"

        def bad_metadata() -> str:
            good = meta(logs["session"], 3, "Use tabs in Makefiles please,", "aaaaaaaaaaa1")
            cases = {
                "strength MUST": good.replace("  tags:", "  strength: MUST\n  tags:"),
                "unknown tag": good.replace("[implementation]", "[testing]"),
                "unknown type": good.replace("type: duty", "type: obligation"),
                "capitalized type": good.replace("type: duty", "type: Duty"),
                "short id": good.replace("aaaaaaaaaaa1", "aaaa"),
                "lint name": good.replace("lint: none", "lint: rules"),
                "unknown key": good.replace("  lint: none", "  lint: none\n  approval: owner-approved"),
                "missing edited": good.replace("  edited: 2026-11-24\n", ""),
                "line with not on disk": meta(None, None, "tabs", "aaaaaaaaaaa1").replace(f"log: {NOT_ON_DISK}", f"log: {NOT_ON_DISK}, line: 3"),
                "unclosed quote": good.replace('words: "Use tabs in Makefiles please,"', 'words: "Use tabs'),
            }
            for label, block in cases.items():
                origin_lost = label in ("line with not on disk", "unclosed quote")
                observed = problem_codes(record_text(logs, claude=block), index=not origin_lost)
                assert observed == {"metadata_format"}, f"{label}: {sorted(observed)}"
            return f"{len(cases)} malformed blocks, each rejected as metadata_format only"

        def untyped_rule() -> str:
            good = meta(logs["session"], 3, "Use tabs in Makefiles please,", "aaaaaaaaaaa1")
            observed = expect(record_text(logs, claude=good.replace("  type: duty\n", "")), {"rule_type"})
            typed, _ = parse_record(record_text(logs))
            assert [rule.rule_type for rule in typed] == ["duty", "duty", "duty"], [rule.rule_type for rule in typed]
            return observed + "; a typed rule reads its type back"

        def old_source_line() -> str:
            return expect(record_text(logs, extra=f"  - 2026-11-23: {link(logs['session'], 3)}, `Use tabs in Makefiles please,`\n"), {"old_source_line"})

        def metadata_command() -> str:
            out = temporary / "metadata.yaml"
            roots = ["--claude-root", str(logs["claude"]), "--codex-root", str(logs["codex"])]
            base = ["metadata", "--session", "11111111-aaaa", "--line", "3", "--rule", "Makefiles indent with tabs.", "--type", "duty", "--edited", "2026-11-24", *roots]
            assert main([*base, "--tags", "implementation", "--out", str(out)]) == 0
            block = out.read_text(encoding="utf-8")
            expected = rule_id("11111111-aaaa.jsonl", 3, "Makefiles indent with tabs.")
            rules, problems = parse_record(f"# R\n\n## S\n\n- Makefiles indent with tabs.\n{block}")
            assert not problems and rules[0].id == expected and rules[0].origin.key == "Use tabs in Makefiles please, i", (problems, block)
            assert rules[0].origin.log == logs["session"] and rules[0].origin.anchor == 3 and rules[0].rule_type == "duty"
            untyped = [item for item in base if item not in ("--type", "duty")]
            with redirect_stderr(StringIO()):
                try:
                    main([*untyped, "--tags", "implementation"])
                    refused_untyped = False
                except SystemExit as exc:
                    refused_untyped = exc.code == 2
            assert refused_untyped, "the metadata command must refuse a rule without --type"
            assert main([*base, "--tags", "implementation", "--id", "aaaaaaaaaaa1", "--should", "--out", str(out)]) == 0
            kept, _ = parse_record(f"# R\n\n## S\n\n- Makefiles indent with tabs.\n{out.read_text(encoding='utf-8')}")
            assert kept[0].id == "aaaaaaaaaaa1" and kept[0].strength == "SHOULD"
            assert main([*base[:4], "4", *base[5:], "--tags", "implementation"]) == 1
            assert main([*base, "--tags", "testing"]) == 2
            codex = main(["metadata", "--session", "new", "--line", "3", "--rule", "Scripts use pathlib.", "--type", "prohibition", "--tags", "design", "--edited", "2026-11-24", *roots, "--out", str(out)])
            assert codex == 0 and "rollout-2026-11-24T10-00-00-new.jsonl" in out.read_text(encoding="utf-8")
            assert "  type: prohibition\n" in out.read_text(encoding="utf-8")
            return "computes the ID once, resolves the log path and words, keeps an --id, writes SHOULD and the type, refuses a line the owner did not write, an unknown tag and a missing type"

        def add_command() -> str:
            record = temporary / "add" / "OWNER_DECISIONS.md"
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_bytes(record_text(logs).encode("utf-8"))
            # A file that waits under a temporary name can be a link; a hard link shows it without Windows rights.
            mine, planted = temporary / "mine.txt", record.with_name("OWNER_DECISIONS.md.adding")
            mine.write_bytes(b"mine")
            try:
                os.link(mine, planted)
            except OSError as error:   # a file system without hard links: a plain file waits there instead
                planted.write_bytes(b"mine")
                print(f"SKIPPED  that {planted.name} is a link: {error}")
            roots = ["--claude-root", str(logs["claude"]), "--codex-root", str(logs["codex"])]
            common = ["--session", "11111111-aaaa", "--type", "duty", "--tags", "implementation", "--edited", "2026-11-24",
                      *roots, "--record", str(record)]
            used, replace = [], os.replace
            os.replace = lambda source, target: (used.append(Path(source).name), replace(source, target))
            try:
                with redirect_stdout(StringIO()):
                    into = main(["add", "--subject", "Build files", "--line", "3", "--rule", "Makefiles keep one target per line.", *common])
                    new = main(["add", "--subject", "Documents", "--line", "8", "--rule", "Documents use no em dashes.", *common])
            finally:
                os.replace = replace
            # A record whose own name is as long as a file system takes still gets its temporary file.
            assert len(set(used)) == 2 and all(record.name not in name and len(name) < 30 for name in used), used
            theirs, before = record.with_name("0" * 16 + ".adding"), record.read_bytes()
            theirs.write_bytes(b"theirs")
            draw, os.urandom = os.urandom, bytes
            try:
                with redirect_stdout(StringIO()):
                    main(["add", "--subject", "Documents", "--line", "8", "--rule", "Documents have a title.", *common])
                raise AssertionError("a taken name was used")
            except FileExistsError:   # a file that already has the name drawn for the write stays as it is
                assert theirs.read_bytes() == b"theirs" and record.read_bytes() == before
            finally:
                os.urandom = draw
            theirs.unlink()
            with redirect_stdout(StringIO()):
                again = main(["add", "--subject", "Documents", "--line", "8", "--rule", "Documents use no em dashes.", *common])
                dash = main(["add", "--subject", "Documents", "--line", "8", "--rule", "Docs \u2014 none.", *common])
                not_owner = main(["add", "--subject", "Documents", "--line", "4", "--rule", "A rule from no message.", *common])
            text = record.read_text(encoding="utf-8")
            rules, problems = parse_record(text)
            assert (into, new, again, dash, not_owner) == (0, 0, 1, 2, 1), (into, new, again, dash, not_owner)
            assert not problems and "\r" not in text and text.endswith("\n"), problems
            placed = [(rule.subject, rule.text) for rule in rules]
            assert placed == [("Build files", "Makefiles indent with tabs."), ("Build files", "Makefiles keep one target per line."),
                              ("Scripts", "Scripts use pathlib for paths."), ("Scripts", "Shell scripts start with a shebang line."),
                              ("Documents", "Documents use no em dashes.")], placed
            left = sorted(path.name for path in record.parent.iterdir())
            assert mine.read_bytes() == b"mine" and left == [record.name, planted.name], left
            return ("adds a rule with its metadata at the end of its subject's section and a new subject at the end; refuses "
                    "the same rule twice, an em dash and a line with no owner message; never writes to a file that stands "
                    "under a temporary name")

        def flow_round_trip() -> str:
            path = temporary / "a, b {c}" / "log.jsonl"
            words = 'say "no", then: \\ stop'
            message = Message("claude", path, 2, "", "s", "", words)
            rules, problems = parse_record(f"# R\n\n## S\n\n- A rule.\n{metadata_block(message, 'fffffffffff6', ['runtime'], '2026-11-24', 'none', rule_type='duty')}")
            assert not problems and rules[0].origin.log == path and rules[0].origin.key == opening_words(words), (problems, rules[0].origin)
            return "a path with commas and braces and words with quotes, a colon and a backslash parse back unchanged"

        def review_note() -> str:
            text = record_text(logs, extra="  - Review note: rests on my reading of the message.\n")
            assert not problem_codes(text, draft=True)
            return expect(text, {"review_note"}) + "; allowed with --draft"

        def coverage_duplicate() -> str:
            other = not_carried_text(logs) + f"- 2026-11-23: {link(logs['session'], 3)}, `Use tabs in`: one-time task\n"
            return expect(record_text(logs), {"coverage_duplicate"}, other)

        def coverage_missing() -> str:
            return expect(record_text(logs), {"coverage_missing"}, not_carried_text(logs, drop=11))

        def reason() -> str:
            return expect(record_text(logs), {"not_carried_reason"}, not_carried_text(logs, reason="seemed minor"))

        def retention() -> str:
            settings = temporary / "claude" / "settings.json"
            unset = retention_report(settings, logs["claude"])
            assert "not set" in unset[0] and "logs on disk: 1;" in unset[1], unset
            settings.write_text('{"cleanupPeriodDays": 90}\n', encoding="utf-8", newline="\n")
            assert retention_report(settings, logs["claude"])[0] == "cleanupPeriodDays: 90"
            return "reports the setting, or its absence and the 30-day default"

        def cli_index() -> str:
            out = temporary / "index.json"
            code = main(["index", "--out", str(out), "--claude-root", str(logs["claude"]), "--codex-root", str(logs["codex"]), "--cwd", "D:\\work\\Fixture"])
            data = out.read_bytes()
            document = json.loads(data)
            assert code == 0 and len(document["messages"]) == 5 and b"\r" not in data and not data.startswith(b"\xef\xbb\xbf")
            return "index writes LF JSON without a BOM and filters by working folder"

        def search_record(text: str, *filters: str) -> tuple[int, str, str]:
            record = temporary / "rule search.md"
            snapshot = text.encode("utf-8")
            record.write_bytes(snapshot)
            mtime = record.stat().st_mtime_ns
            stdout, stderr = StringIO(), StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                status = main(["rules", "--record", str(record), *filters])
            assert record.read_bytes() == snapshot and record.stat().st_mtime_ns == mtime
            return status, stdout.getvalue(), stderr.getvalue()

        def rules_text_search() -> str:
            fake_rules = "\n<!--\n- pathlib for paths from a comment.\n-->\n\n~~~\n- pathlib for paths from an example.\n~~~\n"
            status, result, errors = search_record(record_text(logs) + fake_rules, "--query", " pAtHLiB   for paths ")
            assert status == 0 and not errors, (status, result, errors)
            assert result.count("\n") == 2 and result.startswith("- Scripts use pathlib for paths.\n"), result
            assert "[Record line " in result and "rule%20search.md#L" in result, result
            assert link(logs["new"], 3) in result, result
            return "only the rule wording matches, with links to the record and the owner message"

        def rules_tag_search() -> str:
            document = record_text(logs)
            status, result, errors = search_record(document, "--tag", "design")
            assert status == 0 and not errors and result.startswith("- Scripts use pathlib for paths.\n"), result
            assert result.count("\n") == 2, result
            status, result, errors = search_record(document, "--tag", "design", "--query", "Makefiles")
            assert status == 1 and not result and errors == "No matching rules.\n", (status, result, errors)
            return "a tag can be used on its own or narrow the wording matches"

        def rules_legacy_search() -> str:
            source_link = link(temporary / "older (fixture).jsonl", 17)
            document = f"# Decisions\n\n## Documents\n\n- Use LF line endings.\n  - 2026-11-24: {source_link}, `use LF`\n"
            status, result, errors = search_record(document, "--query", "line endings")
            assert status == 0 and not errors and source_link in result, (status, result, errors)
            status, result, errors = search_record(document, "--tag", "design")
            assert status == 1 and not result and "skipped 1 rules without stored tags" in errors, (status, result, errors)
            return "legacy rules remain searchable with their stored links, without opening the cited logs"

        def rules_without_source() -> str:
            status, result, errors = search_record(record_text(logs), "--query", "shebang")
            assert status == 0 and not errors and "Session log unavailable. Opening words `shebang first`." in result, result
            document = "# Decisions\n\n## Documents\n\n- Use LF line endings.\n"
            status, result, errors = search_record(document, "--query", "LF")
            assert status == 0 and not errors and "No owner message recorded." in result, result
            return "a text match remains visible when its owner message is unavailable or unrecorded"

        def rules_missing_query() -> str:
            status, result, errors = search_record(record_text(logs), "--query", " ")
            assert status == 2 and not result and "--query or --tag" in errors, (status, result, errors)
            return "a blank query without a tag reports how to specify a search"

        for name, test in [
            ("folder_name", folder_name), ("claude_index", claude_index), ("claude_queued_earliest", claude_queued),
            ("claude_ide_context", claude_ide), ("claude_subagents_skipped", claude_subagents),
            ("codex_response_items", codex_new_format), ("codex_ide_request", codex_ide), ("codex_user_message_events", codex_old_format),
            ("codex_subagents_skipped", codex_subagent), ("harness_markup", harness_markup), ("agent_texts", agent_texts), ("session_folder", session_folder), ("local_dates", local_dates), ("source_round_trip", source_round_trip),
            ("url_round_trip", url_round_trip), ("valid_record", valid_record), ("wrong_line", wrong_line), ("wrong_words", wrong_words),
            ("edited_before_origin", edited_early), ("missing_log", missing_log), ("copy_fallback", copy_fallback), ("rewritten_fallback", rewritten_fallback),
            ("copies_named_literally", copies_named_literally), ("unreadable_copy_skipped", unreadable_copy_skipped),
            ("rewritten_other_message_uncovered", rewritten_other_message_uncovered),
            ("format_copy_fallback", format_copy_fallback), ("quotation", quotation),
            ("rule_without_metadata", no_metadata), ("duplicate_id", duplicate_id), ("bad_metadata", bad_metadata), ("untyped_rule", untyped_rule), ("old_source_line", old_source_line),
            ("metadata_command", metadata_command), ("add_command", add_command), ("flow_round_trip", flow_round_trip), ("review_note", review_note),
            ("coverage_duplicate", coverage_duplicate), ("coverage_missing", coverage_missing), ("not_carried_reason", reason),
            ("retention", retention), ("cli_index", cli_index),
            ("rules_text_search", rules_text_search), ("rules_tag_search", rules_tag_search),
            ("rules_legacy_search", rules_legacy_search), ("rules_without_source", rules_without_source),
            ("rules_missing_query", rules_missing_query),
        ]:
            check(name, test)
        after = {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in before}
        results.append(("logs_read_only", before == after, f"{len(before)} sample logs kept their SHA-256 hashes"))
    finally:
        if within(work, temporary):
            shutil.rmtree(temporary)
    for name, passed, detail in results:
        print(f"{'PASSED' if passed else 'FAILED':8} {name}: {detail}")
    failed = sum(not passed for _, passed, _ in results)
    print(f"SUMMARY passed={len(results) - failed} failed={failed}")
    return 1 if failed else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    roots = argparse.ArgumentParser(add_help=False)
    roots.add_argument("--claude-root", type=Path, default=default_claude_home() / "projects", help="Claude Code projects folder")
    roots.add_argument("--codex-root", type=Path, default=default_codex_home() / "sessions", help="Codex sessions folder")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="run the self-test on sample logs")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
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
    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --self-test needs --work, an approved folder for its sample files")
            return 2
        return run_self_test(args.work)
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
    print("FAILED   arguments: choose index, find, rules, metadata, add, check or retention, or --self-test --work <folder>")
    return 2


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
