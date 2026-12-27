#!/usr/bin/env python3
"""Find and download the studies of a queue in the owner's own Chrome, through a Playwright MCP server in extension mode.

study_queue.py says which page may be opened and when, and checks, saves and records what came; this script opens that page in
the browser, reads it, takes the file and tells the queue. The browser is the owner's ordinary Chrome: the script opens nothing
in one that says it is automated.

Usage (run the script by its path, with the interpreter named; --state is a folder in the task's work folder):
  serve  --state <folder> --mcp <.mcp.json> [--server playwright]
                                     run that file's server and pass calls to it until stop; start it in the background
  check  --state <folder> --downloads <folder>
                                     whether sites can see automation, Chrome's command line and its download folder
  get    --state <folder> --queue <file> --downloads <folder> [--work <n> ...] [--seconds <n>] [--keys <folder>]
                                     go through the queue until nothing is left to do without the agent or the owner;
                                     --seconds: how long it waits for human checks once nothing else is left, else until they
                                     are passed
  open   --state ... --queue ... --downloads ... --work <n> [--address <URL> [--query <text>] [--again <why>]]
                                     one page: the address, or the queue's next step for the work
  press  --state ... --queue ... --downloads ... --work <n> --control <name or ref>
                                     press a button or link of the page that open left for you to look at
  watch  --state ... --queue ... --downloads ... [--work <n> ...] [--seconds <n>]
                                     only wait for the human checks that are on, and take over when they are passed
  record --state ... --queue ... --work <n> --request <n> --result <result> --note <text> [--sign <sign>] [--file <file>] [--copy <URL>] [--versions <URL>]
                                     the outcome of a page that you looked at, with the address that the window shows
  look   --state <folder>            what the window shows now, with its buttons and links to files
  tool   --state <folder> <tool> [<JSON arguments>]     one call of any tool of the server
  stop   --state <folder>            end the server that serve runs

What it does with a page
  - It waits for the queue's GO, opens the address once, and keeps out of a tab where a human check waits.
  - A PDF that the tab shows, also one that replaced the page or opened in a new tab, is fetched by its own page and written into
    --downloads, for which Chrome often asks the site a second time. When the site refuses that, a link of the page downloads the
    file, once. A download that Chrome made itself is taken from the folder Chrome saves to and moved there.
  - No window asks the owner where to save a file: ask in chat for the folder and give it as --downloads. The buttons of Chrome's PDF
    viewer and Ctrl+S open such a window, so nothing presses them, and nothing is opened in a Chrome that is set to ask each time.
    Only what the browser says is a PDF counts: a tab without a title is no proof of one.
  - On an article's page it presses the page's own control for the file, such as Download PDF or Open PDF in Browser, and not
    one of a list of other papers.
  - On a page of Google Scholar only the results whose title is the work's count: their [PDF] and [HTML] links become known
    copies of the work, and their list of all versions is the next step.
  - The file is offered to the queue, which compares it with the record, saves it or asks the owner.
  - A page that is not one of these is named, for the agent to look at.

A site that fails, with HTTP 500 or above or a page that does not load: study_fetch.py's STATUS_SITE is opened, which says whether it
is down for everyone. If so, one line "TELL THE OWNER: ..." names it, and the run goes on without that service. If no problem is
reported there, the address is opened once more, at least fifteen seconds after the first try, and a second failure is told to the
owner in the same way. A later run asks again. The platforms' APIs are looked up like this too.

A human check: it looks twice, ten seconds apart, since many pass by themselves. If the check is still on, it prints one line,
"ASK THE OWNER: ...", with the site and the study; tell the owner at once. It goes on with other sites in another tab, looks
every five seconds and takes over as soon as the check is passed. Never end the turn to wait for it.

Exit codes: 0 done; 1 one "error: ..." line on stderr; 2 bad arguments; 3 a human check waits for the owner; 4 a page waits for the
agent to look at it.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import io
import itertools
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study_fetch as fetch  # noqa: E402  the siblings: services and their pace, the check of a copy, the queue
import study_identity  # noqa: E402
import study_queue  # noqa: E402

TOOL_MAP = {
    "tags": ["design"],
    "lint": "none",
    "usage": "references/study-browser.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

BRIDGE_FILE = "bridge.json"  # in --state: how to reach the server that serve runs
UNWANTED_FLAGS = ("--enable-automation", "--disable-extensions")  # what Chrome's command line must not have
CONNECT_PAGE = re.compile(r"chrome-extension://[a-p]{32}/connect\.html", re.IGNORECASE)  # where the owner allows a new connection
CHECK_AGAIN = 10.0  # the seconds between the two looks at a human check before the owner is asked
CHECK_EVERY = 5.0  # the seconds between two looks at a check that waits for the owner
PAGE_WAIT = 8.0  # the seconds for a file to follow an opened page or a pressed control
STARTING_WAIT = 30.0  # the same, when the page or the browser says that a download is starting
DOWNLOAD_WAIT = 300.0  # the longest wait for a download that has begun
PRESSES = 4  # the most controls pressed on the way to one file
SHORT_PAGE = 3000  # a check shows little text: a page with more is one to read

# What real pages said, lower case or not: Cloudflare's human check, and a page that turns away what it takes for a robot. Any other
# page that refuses or fails is known by its HTTP status, and the owner is told what it shows.
CHECK_TITLE = re.compile(r"just a moment\b", re.IGNORECASE)
CHECK_TEXT = re.compile(r"performing security verification|verify you are human", re.IGNORECASE)
UNUSUAL = re.compile(r"unusual (?:traffic|activity)", re.IGNORECASE)
# A sign-in page mostly comes with HTTP 200: its title says so in a part of its own, or its address does and it asks for a password.
SIGN_IN_TITLE = re.compile(r"(?:please )?(?:(?:sign|log)[ -]?(?:in|on)|login|single sign-on)(?: page| required| (?:to|with|via) .{1,60}|"
                           r" or (?:register|sign up|create .{1,30}))?", re.IGNORECASE)
SIGN_IN_PATH = re.compile(r"/[\w.-]*(?:log-?in|sign-?in|log-?on|sso|saml|shibboleth|authori[sz]|authenticat)[\w.-]*(?:/|$)", re.IGNORECASE)
TITLE_PART = re.compile(r"\s+[|\u2013\u2014-]\s+|:\s+")
# What STATUS_SITE says of a site: "It's just you. ... is up", "we are not detecting any problems with ...", "It's not just you! ... is down".
STATUS_UP = re.compile(r"\bit.s just you\.|\bnot detecting any problems with\b", re.IGNORECASE)
STATUS_DOWN = re.compile(r"\bit.s not just you!", re.IGNORECASE)
STARTING = re.compile(r"preparing (?:your |to |the )?download|download (?:will|should) (?:start|begin)|download is starting|"
                      r"downloading file", re.IGNORECASE)
# The names of a page's own controls for its file, and of those that lead to something else.
FILE_CONTROL = re.compile(r"\b(?:download|open|view|see|get|read|save|full|article|complete)\b.{0,40}\bpdf\b|"
                          r"\bpdf\b.{0,20}\b(?:download|full.?text|article)\b|^(?:\S+ )?pdf(?: \(?[\d.,]+ ?[km]i?b\)?)?$", re.IGNORECASE)
DOWNLOAD_CONTROL = re.compile(r"^(?:download )?download(?: (?:this |the )?(?:file|article|paper|document|full.?text|publication))?$|"
                              r"^view ?/ ?open$", re.IGNORECASE)
OTHER_CONTROL = re.compile(r"supplement|supporting|appendi|citation|reference|figure|slide|poster|table|package|cookie|licen[cs]e|terms|"
                           r"polic|metadata|first page|issue|other ways|guide|\ball\b|\bhelp\b", re.IGNORECASE)
FILE_PATH = re.compile(r"\.pdf$|/bitstreams?/|/download(?:/|$)", re.IGNORECASE)

READ_PAGE = """() => { const e = performance.getEntriesByType('navigation')[0];
 const meta = document.querySelector('meta[name="citation_pdf_url" i]');
 const frames = Array.from(document.querySelectorAll('iframe')).map(f => f.src || '');
 const secret = Array.from(document.querySelectorAll('input[type="password" i]')).some(i => i.getClientRects().length > 0);
 return {at: location.href, type: document.contentType, title: document.title, status: (e && e.responseStatus) || 0,
  text: (document.body ? document.body.innerText || '' : '').slice(0, 6000), pdf: meta ? meta.content : '',
  captcha: frames.some(s => /captcha-delivery\\.com|\\/recaptcha\\/|hcaptcha\\.com/.test(s) && !/size=invisible/.test(s)),
  password: secret, driven: navigator.webdriver === true}; }"""
READ_FILE = """async () => { const r = await fetch(location.href, {cache: 'force-cache'});
 const b = new Uint8Array(await r.arrayBuffer()); let s = '';
 for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
 return {status: r.status, data: btoa(s)}; }"""


# A tab that is not in front, read where it is: the server's own evaluate only reads the one in front.
READ_BEHIND = """async (page) => { const found = page.context().pages().find(p => p.url() === ADDRESS);
 return found ? await found.evaluate(READ) : null; }"""

# A link of the page to itself, over the whole page, which Chrome downloads into its folder without a window. It is clicked with the
# server's own click: a second download that a script starts at the same site is stopped by Chrome, or asked about.
SAVE_LINK = """() => { const a = document.createElement('a'); a.id = 'study-file'; a.href = location.href; a.download = '';
 a.style.cssText = 'position:fixed;inset:0;z-index:2147483647'; a.onclick = () => setTimeout(() => a.remove(), 0);
 document.documentElement.append(a); return true; }"""


class BrowserError(Exception):
    """A user-facing failure: no server, a browser that sites can see is automated, or an answer that cannot be read."""


def say(text: str) -> None:
    print(text, flush=True)


# ------------------------------------------------------------------------------- the server

def server_entry(file: Path, name: str) -> dict:
    """The server's entry in an .mcp.json file, with its environment variables filled in."""
    try:
        entry = json.loads(Path(file).read_text(encoding="utf-8-sig"))["mcpServers"][name]
        command = [entry["command"], *entry.get("args", [])]
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise BrowserError("{0} has no server {1!r} with a command: {2}".format(file, name, err))
    return {"command": [os.path.expandvars(str(part)) for part in command],
            "env": {key: os.path.expandvars(str(value)) for key, value in (entry.get("env") or {}).items()}}


def entry_problem(command: list) -> str:
    """Why a server's command would not drive the owner's ordinary Chrome, or ""."""
    unwanted = [flag for flag in UNWANTED_FLAGS if any(flag in part for part in command)]
    if unwanted:
        return "its command has {0}".format(" and ".join(unwanted))
    return "" if "--extension" in command else "its command has no --extension, so it would start a browser that sites can see is automated"


def option_of(command: list, name: str) -> str:
    """The value of an option in a command line, as "--name value" or "--name=value", or ""."""
    for part, after in zip(command, command[1:] + [""]):
        if part == name or part.startswith(name + "="):
            return after if part == name else part[len(name) + 1:]
    return ""


def hidden() -> dict:
    """What starts a child process without a window."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def serve(state: Path, file: Path, name: str) -> int:
    """Run the server of an .mcp.json entry over its standard input and output, and pass it the calls that come as one line of
    JSON each to a port of this computer, with the key that only the state folder holds."""
    entry = server_entry(file, name)
    problem = entry_problem(entry["command"])
    if problem:
        raise BrowserError("The server {0!r} is not used: {1}.".format(name, problem))
    state.mkdir(parents=True, exist_ok=True)
    note, running = state / BRIDGE_FILE, None
    with contextlib.suppress(BrowserError):
        running = ask_bridge(state, {"method": "ping"}, 5)
    if running is not None:
        raise BrowserError("A server runs for {0} already; end it with stop.".format(state))
    with open(state / "server.log", "ab") as log:
        server = subprocess.Popen(entry["command"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, cwd=str(state),
                                  env=dict(os.environ, **entry["env"]), **hidden())
    waiting, writing, numbers, ended = {}, threading.Lock(), itertools.count(1), threading.Event()

    def send(message: dict) -> None:
        with writing:
            server.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
            server.stdin.flush()

    def read() -> None:
        for raw in server.stdout:
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if "method" in message and "id" in message:   # what the server asks of its client
                answers = {"ping": {}, "roots/list": {"roots": []}}
                send(dict({"jsonrpc": "2.0", "id": message["id"]}, **(
                    {"result": answers[message["method"]]} if message["method"] in answers else
                    {"error": {"code": -32601, "message": "not supported"}})))
            elif message.get("id") in waiting:
                slot = waiting.pop(message["id"])
                slot.append(message)
                slot[0].set()
        ended.set()
        for slot in list(waiting.values()):
            slot[0].set()

    def call(method: str, params: dict, seconds: float) -> dict:
        number, slot = next(numbers), [threading.Event()]
        waiting[number] = slot
        send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        if not slot[0].wait(seconds) or len(slot) < 2:
            waiting.pop(number, None)
            return {"error": {"message": "the server ended" if ended.is_set() else "no answer within {0:.0f} s".format(seconds)}}
        return slot[1]

    def answer(connection: socket.socket) -> None:
        with connection, contextlib.suppress(OSError):
            asked = read_line(connection)
            if not secrets.compare_digest(str(asked.get("key", "")).encode("utf-8"), key.encode("utf-8")):
                return
            if asked.get("stop"):
                connection.sendall(b'{"result": {}}\n')
                ended.set()
                return
            try:
                told = call(asked["method"], asked.get("params") or {}, float(asked.get("seconds", 60)))
            except (OSError, ValueError, KeyError) as err:   # such as when the server ended first
                told = {"error": {"message": str(err)}}
            connection.sendall((json.dumps(told) + "\n").encode("utf-8"))

    def listen(listener: socket.socket) -> None:
        with contextlib.suppress(OSError):   # closed at the end
            while True:
                threading.Thread(target=answer, args=(listener.accept()[0],), daemon=True).start()

    try:
        threading.Thread(target=read, daemon=True).start()
        hello = call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "study_browser", "version": "1"}}, 60)
        if "result" not in hello:
            raise BrowserError("The server did not start: {0}; see {1}.".format(hello["error"]["message"], state / "server.log"))
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        key = secrets.token_hex(16)
        with socket.create_server(("127.0.0.1", 0)) as listener:
            told = {"port": listener.getsockname()[1], "key": key, "pid": os.getpid(), "cwd": str(state),
                    "profile": option_of(entry["command"], "--user-data-dir"), "server": hello["result"].get("serverInfo")}
            fetch._write(note, json.dumps(told, indent=1).encode("utf-8"))
            with contextlib.suppress(OSError):
                note.chmod(0o600)
            say("ready: {0}".format(json.dumps(told["server"])))
            threading.Thread(target=listen, args=(listener,), daemon=True).start()
            while not ended.wait(0.5):
                pass
        time.sleep(0.2)   # for the answer to stop
    finally:
        note.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            server.stdin.close()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(10)
    say("the server ended")
    return 0


def read_line(connection: socket.socket) -> dict:
    """The one line of JSON that a connection brings."""
    data = bytearray()
    while not data.endswith(b"\n"):
        part = connection.recv(1 << 20)
        if not part:
            break
        data += part
    try:
        told = json.loads(bytes(data))
    except ValueError:
        return {}
    return told if isinstance(told, dict) else {}


def bridge_of(state: Path) -> dict:
    try:
        return json.loads((state / BRIDGE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BrowserError("No server runs for {0}: start serve in the background first.".format(state))


def ask_bridge(state: Path, request: dict, seconds: float) -> dict:
    """The server's answer to one request."""
    bridge = bridge_of(state)
    try:
        with socket.create_connection(("127.0.0.1", bridge["port"]), timeout=seconds + 10) as connection:
            connection.sendall((json.dumps(dict(request, key=bridge["key"], seconds=seconds)) + "\n").encode("utf-8"))
            told = read_line(connection)
    except OSError as err:
        raise BrowserError("The server for {0} does not answer: {1}".format(state, err))
    if "result" not in told:
        raise BrowserError("The server gave no answer: {0}".format((told.get("error") or {}).get("message", "none came")))
    return told["result"]


# ------------------------------------------------------------------------------- what a page is

def nodes_of(snapshot: str) -> list:
    """The elements of an accessibility snapshot in their order: role, name, level, ref, url, the index of the one that holds it and
    the index after its last one."""
    nodes, path = [], []
    for line in snapshot.splitlines():
        found = re.match(r"( *)- (.*)$", line)
        if not found:
            continue
        indent, body = len(found.group(1)), found.group(2).strip()
        if body[:1] == "'":   # YAML puts a key with a colon in quotes
            closed = re.match(r"'((?:[^']|'')*)'(.*)$", body)
            body = closed.group(1).replace("''", "'") + closed.group(2) if closed else body
        while path and path[-1][0] >= indent:
            nodes[path.pop()[1]]["end"] = len(nodes)
        holder = path[-1][1] if path else None
        if body.startswith("/url:"):
            if holder is not None:
                nodes[holder]["url"] = body[5:].strip().strip('"')
            continue
        part = re.match(r'([\w/]+)(?: "((?:[^"\\]|\\.)*)")?((?: \[[^\]]*\])*)(?::\s*(.*))?$', body)
        if not part:
            continue
        marks = dict(m.partition("=")[::2] for m in re.findall(r"\[([^\]]*)\]", part.group(3) or ""))
        text = (part.group(4) or "").strip()
        nodes.append({"role": part.group(1), "name": re.sub(r"\\(.)", r"\1", part.group(2) or ""), "text": text.strip('"'),
                      "level": marks.get("level", ""), "ref": marks.get("ref", ""), "url": "", "in": holder, "end": None})
        path.append((indent, len(nodes) - 1))
    for node in nodes:
        node["end"] = len(nodes) if node["end"] is None else node["end"]
    return nodes


def name_of(nodes: list, at: int) -> str:
    """An element's name, or the names and texts of what it holds."""
    if nodes[at]["name"]:
        return nodes[at]["name"]
    return " ".join(n["name"] or n["text"] for n in nodes[at:nodes[at]["end"]] if n["name"] or n["text"])


def title_grade(wanted: str, shown: str) -> int:
    """How well a search result's title is the work's: 2 for the same letters, but for a footnote's digit at its end or an end that
    the page cut off; 1 when one of the two leaves its subtitle out, which another paper's title can do too; else 0."""
    shown = re.sub(r"^(?:\s*\[[A-Z]+\])+", "", shown).strip()
    left, right = study_identity.squeeze(wanted), study_identity.squeeze(shown)
    if not left or not right:
        return 0
    if left == right or any(re.fullmatch(re.escape(a) + r"\d", b) for a, b in ((left, right), (right, left))):
        return 2
    if re.search(r"(?:\u2026|\.\.\.)$", shown):
        return 2 * (left.startswith(right) and len(right) >= 20)
    short = lambda title: study_identity.squeeze(study_identity.main_title(title))
    return int(short(wanted) == right or short(shown) == left)


def results_for(title: str, results: list) -> list:
    """The results that are the work: those with its title, or, when there is none, those that differ by a subtitle."""
    grades = [title_grade(title, result["title"]) for result in results]
    return [result for result, grade in zip(results, grades) if grade and grade == max(grades)]


def results_of(nodes: list, at: str) -> list:
    """The results of a Google Scholar page: title, address, the addresses of its [PDF] and [HTML] copies and of its versions."""
    heads = [i for i, n in enumerate(nodes) if n["role"] == "heading" and n["level"] == "3"]
    found = []
    for head in heads:
        block = head   # the largest part of the page that holds no other result
        while nodes[block]["in"] is not None and sum(nodes[block]["in"] <= i < nodes[nodes[block]["in"]]["end"] for i in heads) == 1:
            block = nodes[block]["in"]
        inside, link = nodes[block:nodes[block]["end"]], [i for i in range(head, nodes[head]["end"]) if nodes[i]["role"] == "link"]
        found.append({"title": name_of(nodes, link[0] if link else head),
                      "address": urllib.parse.urljoin(at, nodes[link[0]]["url"]) if link else "",
                      "copies": [urllib.parse.urljoin(at, n["url"]) for n in inside
                                 if n["role"] == "link" and re.match(r"\[(?:PDF|HTML)\] ", n["name"]) and n["url"]],
                      "versions": next((urllib.parse.urljoin(at, n["url"]) for n in inside if n["role"] == "link" and n["url"]
                                        and re.fullmatch(r"All \d+ versions", n["name"])), "")})
    return found


def controls_of(nodes: list, at: str) -> list:
    """A page's own controls for its file, the best first: name, ref, and the address when it is a link to another page. A name that
    stands for more than two addresses belongs to a list of other papers."""
    found, addresses = [], {}
    for index, node in enumerate(nodes):
        if node["role"] not in ("link", "button") or not node["ref"]:
            continue
        name = re.sub(r"\s+", " ", name_of(nodes, index)).strip()
        url = urllib.parse.urljoin(at, node["url"]) if node["url"] else ""
        if url.partition("#")[0] == at.partition("#")[0]:   # the page's own script answers it
            url = ""
        if url and not fetch.web_address(url) or OTHER_CONTROL.search(name):
            continue
        addresses.setdefault(name, set()).add(url)
        path = urllib.parse.urlsplit(url).path if url else ""
        rank = 0 if FILE_CONTROL.search(name) else 1 if DOWNLOAD_CONTROL.match(name) else 2 if path and FILE_PATH.search(path) else None
        if rank is not None:
            found.append((rank, index, {"name": name, "ref": node["ref"], "address": url, "sure": rank == 0}))
    return [control for _, _, control in sorted(found, key=lambda item: item[:2]) if len(addresses[control["name"]]) <= 2]


def not_loaded(page: dict) -> bool:
    return not page["at"] or page["at"].startswith(study_queue.NOT_LOADED)


def signs_in(page: dict) -> bool:
    """Whether a page asks to sign in instead of showing the work. A page with an article's text is one to read, also when its header
    has a form to sign in."""
    if len(page["text"]) >= SHORT_PAGE:
        return False
    if any(SIGN_IN_TITLE.fullmatch(part.strip()) for part in TITLE_PART.split(page["title"])):
        return True
    return bool(page.get("password") and SIGN_IN_PATH.search(urllib.parse.urlsplit(page["at"]).path))


def kind_of(page: dict) -> tuple:
    """What a page is: ("page" | "check" | "refused" | "nothing" | "failed", the queue's sign for a refusal)."""
    at, status, text = page["at"], page["status"], page["title"] + "\n" + page["text"]
    if not_loaded(page):
        return "failed", ""
    short = len(page["text"]) < SHORT_PAGE
    if short and (CHECK_TITLE.match(page["title"].strip()) or CHECK_TEXT.search(text) or page["captcha"] and len(page["text"]) < 600) or (
            fetch.service_of(at) == "google" and urllib.parse.urlsplit(at).path.startswith("/sorry")):
        return "check", study_queue.CHECK_SIGN
    if status in (401, 403, 429):
        return "refused", {401: "sign-in"}.get(status) or ("unusual-traffic" if UNUSUAL.search(text) else "http-{0}".format(status))
    if short and UNUSUAL.search(text):
        return "refused", "unusual-traffic"
    if status < 400 and signs_in(page):
        return "refused", "sign-in"
    return ("nothing" if status in (404, 410) else "failed" if status >= 400 else "page"), ""


def note_of(page: dict) -> str:
    """What the page showed, in a few words."""
    if not_loaded(page):   # its title is only the site's name
        error = re.search(r"\bERR_[A-Z_]+", page["text"])
        return "the page did not load" + (", " + error.group() if error else "")
    words = re.sub(r"\s+", " ", page["title"] or page["text"]).strip()[:120] or "a page without a title"
    return words + (" (HTTP {0})".format(page["status"]) if page["status"] not in (0, 200) else "")


# ------------------------------------------------------------------------------- the window

def came_from(file: Path) -> str:
    """The address that Chrome says it downloaded a file from, after every redirect, or "". On Windows it keeps that beside the file."""
    if os.name == "nt":
        with contextlib.suppress(OSError, ValueError), open("{0}:Zone.Identifier".format(file), encoding="utf-8", errors="replace") as kept:
            found = re.search(r"^HostUrl=(https?://\S+)", kept.read(8192), re.MULTILINE)
            return fetch.web_address(found.group(1)) if found else ""
    return ""


def mark(address: str) -> str:
    """A short digest of a tab's address, so that a queue file does not name what else the owner has open."""
    return fetch.sha256_bytes(address.encode("utf-8"))[:12]


class Browser:
    """The browser window that the server drives: its tabs, the page in front, and the files it brings."""

    def __init__(self, state: Path, downloads: Optional[Path] = None):
        self.state, self.downloads = state, downloads
        self.folders, self.taken = [downloads] if downloads else [], set()   # taken: the files that were offered for a work already
        self.mine = False   # whether this command has the window now
        # The address that was asked for, why nothing of the page at an address may be used then, which the queue's session knows, and
        # where Chrome says that the last file came from.
        self.asked, self.halted, self.origin = "", lambda at, asked: "", ""
        self.last_look = lambda: None   # called right before an address is asked for; it raises when that may not happen any more

    def connect(self) -> None:
        """Wait until the owner has allowed the connection, and find where Chrome itself saves its downloads. Until then no page can
        be read, so nothing would say whether sites see an automated browser."""
        if asks_where(bridge_of(self.state).get("profile", "")):
            raise BrowserError("Chrome is set to ask where to save each file, which would open a window in front of the owner for every "
                               "study. Ask the owner in chat to turn that off in chrome://settings/downloads; the files go to {0}.".format(
                                   self.downloads or "the folder that --downloads names"))
        asked = False
        while any(tab["current"] and CONNECT_PAGE.match(tab["address"]) for tab in self.tabs()):
            if not asked:
                say("ASK THE OWNER: Chrome shows the Playwright Extension's connect page; allow the connection there")
                asked = True
            time.sleep(CHECK_EVERY)
        if asked:
            say("The connection is allowed.")
        chrome = chrome_downloads(bridge_of(self.state).get("profile", ""))
        if chrome and place_of(chrome) not in map(place_of, self.folders):
            self.folders.append(chrome)

    def call(self, tool: str, seconds: float = 90, **arguments) -> tuple:
        """(what a tool of the server said, whether it was an error)."""
        told = ask_bridge(self.state, {"method": "tools/call", "params": {"name": tool, "arguments": arguments}}, seconds)
        return "\n".join(p.get("text", "") for p in told.get("content") or []), bool(told.get("isError"))

    @contextlib.contextmanager
    def turn(self, wait: Optional[float] = None):
        """The window for one step, which no other command of this script then uses. wait is as for study_fetch.py's locked."""
        if self.mine:
            yield
            return
        with fetch.locked(self.state / ".window.lock", "waiting for another command that uses the browser window", wait):
            self.mine = True
            try:
                yield
            finally:
                self.mine = False

    def evaluate(self, function: str):
        """The value of a function in the page in front, or None."""
        return self.value_of(*self.call("browser_evaluate", function=function))

    def behind(self, tab: dict) -> Optional[dict]:
        """The page of a tab that is not in front, which stays where it is, or None when it cannot be read or another tab shows the
        same address."""
        if sum(other["address"] == tab["address"] for other in self.tabs()) != 1:
            return None
        page = self.value_of(*self.call("browser_run_code_unsafe", code=READ_BEHIND.replace("ADDRESS", json.dumps(tab["address"])).replace(
            "READ", READ_PAGE)))
        return dict(page, saved=None) if isinstance(page, dict) and "text" in page else None

    @staticmethod
    def value_of(said: str, wrong: bool):
        """The value in what a tool of the server said, or None."""
        value = said.partition("### Result\n")[2].lstrip()
        if wrong or not value:
            return None
        try:
            return json.JSONDecoder().raw_decode(value)[0]
        except ValueError:
            return None

    def read(self) -> dict:
        """The page in front. Nothing is done in a browser that says it is automated."""
        page = self.evaluate(READ_PAGE)
        if not isinstance(page, dict):
            tab = next((t for t in self.tabs() if t["current"]), {"address": "", "title": ""})
            page = {"at": tab["address"], "type": "", "title": tab["title"], "status": 0, "text": "", "pdf": "", "captcha": False,
                    "password": False}
        if page.get("driven"):
            raise BrowserError("Sites can see that this browser is automated (navigator.webdriver is true), so nothing was opened. "
                               "Drive the owner's own Chrome through the Playwright Extension.")
        return dict(page, saved=None)

    def tabs(self) -> list:
        """The window's tabs: index, whether it is in front, title and address."""
        said, _ = self.call("browser_tabs", action="list")
        return [{"index": int(i), "current": bool(front), "title": title, "address": address} for i, front, title, address in
                re.findall(r"^- (\d+): (\(current\) )?\[(.*)\]\((.*)\)\s*$", said, re.MULTILINE)]

    def select(self, tab: dict, alone: bool = True) -> None:
        """Put a tab in front; one of several that are put there in turn can have lost its place since they were listed."""
        if not (alone and tab["current"]):
            self.call("browser_tabs", action="select", index=tab["index"])

    def free_tab(self, taken: set) -> None:
        """Put a tab in front that shows none of the taken services, where a human check waits."""
        tabs = self.tabs()
        free = [t for t in tabs if fetch.service_of(t["address"]) not in taken]
        if not free:
            self.call("browser_tabs", action="new")
        elif not any(t["current"] for t in free):
            self.select(free[0])

    def site_status(self, host: str, taken: set) -> str:
        """What study_fetch.py's STATUS_SITE says of a host: "down" for everyone, "up", or "" when it gives no answer in time. The tab
        of a human check that was in front is in front again afterwards."""
        before, end = next((t for t in self.tabs() if t["current"]), None), time.time() + STARTING_WAIT
        self.free_tab(taken)
        self.call("browser_navigate", url=fetch.STATUS_SITE.format(host))
        said = ""
        while not said and time.time() < end:
            time.sleep(1)
            page = self.read()
            if fetch.service_of(page["at"]) == fetch.service_of(fetch.STATUS_SITE):
                said = "down" if STATUS_DOWN.search(page["text"]) else "up" if STATUS_UP.search(page["text"]) else ""
        if before and fetch.service_of(before["address"]) in taken:
            self.select(dict(before, current=False))
        return said

    def controls(self, at: str) -> list:
        return controls_of(self.nodes(), at)

    def nodes(self) -> list:
        return nodes_of(self.call("browser_snapshot")[0])

    def open(self, address: str, since: float, taken: set) -> dict:
        """Open an address once and return the page or the file that came."""
        self.free_tab(taken)
        shown, before, self.asked = self.read()["at"], self.tabs(), address
        self.last_look()
        said, _ = self.call("browser_navigate", url=address)
        page = self.arrive(before, since, said)
        # A download leaves the window at the page it showed before, which has nothing to do with the file.
        return self.located(page, address) if page["saved"] and page["window"] == shown else page

    def press(self, control: dict, since: float) -> dict:
        before = self.tabs()
        said, _ = self.call("browser_click", element=control["name"] or "the control", target=control["ref"])
        return self.arrive(before, since, said)

    def arrive(self, before: list, since: float, said: str) -> dict:
        """What came after a page was opened or a control pressed: a file, as the page's saved, or the page that the window shows
        then. A PDF can replace the page, open in another tab or be downloaded, so each is looked for until one is there or the
        page has had its time. A PDF of a stopped service is not asked for again, and when the site refuses to give one out a second
        time, that is what the page then says."""
        known, read, refused = {(t["index"], t["address"]) for t in before}, False, 0
        begun, wait = time.time(), STARTING_WAIT if STARTING.search(said) else PAGE_WAIT
        while True:
            opened = sorted((t for t in self.tabs() if (t["index"], t["address"]) not in known), key=lambda t: t["current"])
            for tab in opened:   # the one in front comes last and stays there, unless another one shows a PDF
                self.select(tab, len(opened) == 1)
                page = self.read()
                if page["type"] == "application/pdf":
                    break
            if not opened:
                page = self.read()
            file = self.kept_by_server(said) or self.downloaded(since)
            if file is None and page["type"] == "application/pdf" and not read:
                why = self.halted(page["at"], self.asked)
                if why:
                    return dict(page, halted=why)
                (file, status), read = self.shown(page["at"]), True   # once: Chrome often asks the site for it again
                if file is None:
                    refused = status if status in (401, 403, 429) else 0
                    self.evaluate(SAVE_LINK)
                    self.call("browser_click", element="the page's link to its own file", target="#study-file")
                    wait = max(wait, STARTING_WAIT)
            if file is not None:
                return self.located(dict(page, saved=file, window=page["at"]), page["at"])
            if kind_of(page)[0] == "check":
                return page
            if STARTING.search(page["title"] + "\n" + page["text"][:SHORT_PAGE]):
                wait = max(wait, STARTING_WAIT)
            spent = time.time() - begun
            if spent >= (DOWNLOAD_WAIT if self.unfinished(since) else wait) or spent >= 2 and kind_of(page)[0] != "page":
                return dict(page, status=refused) if refused else page
            time.sleep(1)

    def located(self, page: dict, at: str) -> dict:
        """The page with a file that came, at the address the file came from: at, or the one that Chrome kept when a redirect led the
        download to another service, which the window does not show."""
        return dict(page, at=self.origin if self.origin and fetch.service_of(self.origin) != fetch.service_of(at) else at)

    def shown(self, address: str) -> tuple:
        """The PDF that the page in front shows, fetched by that page and written into the download folder, or None, and the HTTP
        status of that fetch."""
        told = self.evaluate(READ_FILE) or {}
        data = study_identity.from_pdf_start(base64.b64decode(told.get("data") or ""))
        if told.get("status") != 200 or not study_identity.is_pdf(data):
            return None, told.get("status") or 0
        name = re.sub(r"[^\w.-]+", "_", urllib.parse.unquote(urllib.parse.urlsplit(address).path.rstrip("/").rpartition("/")[2]))[-80:]
        file = self.unused(re.sub(r"\.pdf$", "", name.strip("._"), flags=re.IGNORECASE) or "study", ".pdf")
        fetch._write(file, data)
        return self.moved(file), 200

    def unused(self, stem: str, suffix: str) -> Path:
        """A name in the download folder that no file has."""
        names = itertools.chain([stem], ("{0}-{1}".format(stem, n) for n in itertools.count(2)))
        return next(file for file in (self.downloads / (name + suffix) for name in names) if not os.path.lexists(file))

    def kept_by_server(self, said: str) -> Optional[Path]:
        """The file that the server says it downloaded, moved into the download folder."""
        for path in re.findall(r'Downloaded file .+? to "(.+?)"', said):
            file = Path(bridge_of(self.state).get("cwd", "."), path)
            if file.is_file():
                return self.moved(file)
        return None

    def new_files(self, since: float) -> list:
        """The files that came into the folders since a time and were taken for no work yet."""
        found = []
        for folder in self.folders:
            with contextlib.suppress(OSError):
                for entry in os.scandir(folder):
                    with contextlib.suppress(OSError):   # renamed at its end, between the two looks
                        kept = entry.stat()
                        if entry.is_file() and max(kept.st_mtime, kept.st_ctime) >= since and place_of(entry.path) not in self.taken:
                            found.append(Path(entry.path))
        return found

    def unfinished(self, since: float) -> bool:
        return any(f.name.lower().endswith(fetch.UNFINISHED_SUFFIXES) for f in self.new_files(since))

    def downloaded(self, since: float) -> Optional[Path]:
        """The PDF that Chrome downloaded since a time. Of two, nothing says which one is this page's, so neither is taken."""
        files = [f for f in self.new_files(since) if not f.name.lower().endswith(fetch.UNFINISHED_SUFFIXES)]
        whole = []
        for file in files:
            with contextlib.suppress(OSError):
                data = file.read_bytes()
                if study_identity.is_pdf(data) and not fetch.unfinished(file.name, study_identity.from_pdf_start(data)):
                    whole.append(file)
        if len(whole) > 1:
            raise BrowserError("Two files came at once, {0}: offer the right one with study_queue.py.".format(
                " and ".join(str(f) for f in whole[:2])))
        return self.moved(whole[0]) if whole and not self.unfinished(since) else None

    def moved(self, file: Path) -> Path:
        """The file in the download folder, where a file of its name that is there already stays."""
        self.origin = came_from(file)   # before a move to another drive, which can lose it
        if place_of(file.parent) != place_of(self.downloads):
            kept = self.unused(file.stem, file.suffix)
            shutil.move(str(file), str(kept))
            file = kept
        self.taken.add(place_of(file))
        return file


def place_of(path) -> str:
    """A path in the one form that two spellings of it share."""
    return os.path.normcase(os.path.abspath(path))


def download_settings(profile: str) -> dict:
    """A Chrome profile's own settings for downloads, {} when it has none."""
    if profile:
        with contextlib.suppress(OSError, ValueError, AttributeError):
            return json.loads((Path(profile) / "Default" / "Preferences").read_text(encoding="utf-8")).get("download") or {}
    return {}


def asks_where(profile: str) -> bool:
    """Whether Chrome opens a window for each download that asks where to save it."""
    return download_settings(profile).get("prompt_for_download") is True


def chrome_downloads(profile: str) -> Optional[Path]:
    """The folder that Chrome saves downloads to: the profile's own setting, or the user's Downloads."""
    kept = download_settings(profile).get("default_directory") or ""
    folder = Path(kept) if kept else Path.home() / "Downloads"
    return folder if folder.is_dir() else None


def chrome_commands(profile: str) -> list:
    """The command lines of the running Chrome processes that are browsers, not their tabs, with that profile."""
    query = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process -Filter "
             "\"Name='chrome.exe' OR Name='msedge.exe'\" | ForEach-Object { $_.CommandLine }")
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query] if os.name == "nt" else ["ps", "-axww", "-o", "args="]
    try:
        told = subprocess.run(command, capture_output=True, timeout=60, stdin=subprocess.DEVNULL, **hidden()).stdout
    except (OSError, subprocess.TimeoutExpired) as err:
        raise BrowserError("Chrome's command line could not be read: {0}".format(err))
    program = re.compile(r"" if os.name == "nt" else r"(?:\S*/)?(?:google-)?(?:chrom(?:e|ium)|msedge|microsoft-edge)[\w-]*(?: |$)|"
                         r"/Applications/(?:Google Chrome|Chromium|Microsoft Edge)[^/]*\.app/Contents/MacOS/")
    alike = lambda text: os.path.normcase(text).replace("\\", "/")
    return [line for line in map(str.strip, told.decode("utf-8", "replace").splitlines())
            if line and program.match(line) and "--type=" not in line and (not profile or alike(profile) in alike(line))]


def check(browser: Browser) -> int:
    """Say whether sites can see that the browser is automated, and where its downloads go."""
    profile = bridge_of(browser.state).get("profile", "")
    browser.connect()
    driven = browser.evaluate("() => navigator.webdriver === true")
    say("navigator.webdriver: {0}".format("could not be read" if driven is None else str(driven).lower()))
    lines = chrome_commands(profile)
    flags = [flag for flag in UNWANTED_FLAGS if any(flag in line for line in lines)]
    say("Chrome's command line: {0}".format(", ".join("has " + flag for flag in flags) if flags else
                                            "neither " + " nor ".join(UNWANTED_FLAGS) if lines else "no running Chrome with that profile"))
    folder = chrome_downloads(profile)
    same = folder and place_of(folder) == place_of(browser.downloads)
    say("Chrome saves downloads to {0}{1}".format(folder or "a folder that is not there", "" if same else
                                                  "; what this script starts is moved to {0}".format(browser.downloads)))
    return 0 if driven is False and lines and not flags else 1


# ------------------------------------------------------------------------------- the queue

class Session:
    """The steps of a queue, done in the browser window."""

    def __init__(self, browser: Browser, queue: Path):
        self.browser, self.file = browser, queue
        # By the key of a check's request: its tab's title and address, and when it was last seen on. Then the checks whose tab was
        # closed and those that no work needs any more.
        self.shown, self.looked, self.gone, self.unneeded = {}, {}, set(), set()
        self.placed = {}   # and where its tab was then, as place_in gives it
        browser.halted, browser.last_look = lambda at, asked: self.stopped(at, asked) or self.meanwhile(at), self.may_open
        self.busy = set()   # the services in whose tabs a human check waits
        self.over = ""   # the refusal of the check that the window shows no more, until the queue has recorded that it was passed
        # By work and address, for a site that failed in this run: when, what STATUS_SITE said, and whether the second try is still to come.
        self.failures = {}
        fetch.site_status[0] = self.status_for_api

    def queue(self):
        return study_queue.opened(self.file)

    def checks(self) -> list:
        """The human checks that wait for the owner: work number, title, request number, the request, whether its work is still open,
        and whether an open work still has an address at that service."""
        with self.queue() as queue:
            entries, found = fetch.read_services(queue.store), []
            self.browser.taken.update(place_of(o["file"]) for w in queue.data["works"] for o in w["offers"] + w["requests"] if o.get("file"))
            wanted = {w["n"]: {fetch.service_of(c["address"]) for c in sum(study_queue.left_of(w), [])}
                      for w in queue.data["works"] if w["state"] in study_queue.OPEN}
            for work in queue.data["works"]:
                for number, made in enumerate(work["requests"], 1):
                    service = fetch.service_of(made.get("at") or made["address"])
                    stop = (entries.get(service) or {}).get("refused")
                    if (stop and made["outcome"] == "refused" and made.get("sign") == study_queue.CHECK_SIGN
                            and fetch.refusal_id(stop) == made.get("key") and made["key"] not in self.gone):
                        found.append({"work": work["n"], "title": work["title"] or work["citation"], "number": number, "made": made,
                                      "open": work["n"] in wanted, "needed": work["n"] in wanted or any(service in w for w in wanted.values())})
            self.busy = set().union(*(self.sites(waiting["made"]) for waiting in found))
            return found

    @staticmethod
    def sites(made: dict) -> set:
        return {fetch.service_of(made["address"]), fetch.service_of(made.get("at") or made["address"])}

    def status_for_api(self, host: str) -> str:
        """The window's site_status for a platform's API that failed. The queue is held meanwhile, so this waits only a short time for a
        command that has the window and could itself be waiting for the queue."""
        try:
            with self.browser.turn(CHECK_AGAIN):
                return self.browser.site_status(host, self.busy)
        except (fetch.StudyError, BrowserError):
            return ""

    def stopped(self, at: str, asked: str) -> str:
        """Why nothing of the page that the window shows may be used, or "": a redirect or a control led from the address that was asked
        to a service that refused an earlier request. No check could come before it. A human check that was passed just now stops nothing."""
        service = fetch.service_of(at) if fetch.web_address(at) else ""
        if not service or service == fetch.service_of(asked):
            return ""
        with self.queue() as queue:
            stops = [fetch.refusal_id(stop) for stop in (fetch.read_services(queue.store).get(service) or {}).get("refusals", []) if not stop.get("allowed")]
            return "it led to {0}, which is stopped, so nothing of that page is used".format(service) if queue.refused(
                service) and stops != [self.over] else ""

    def may_open(self) -> None:
        """The queue's last look at the open request, right before the browser asks for its page."""
        with self.queue() as queue:
            made = queue.open_request()[1]
            if made:
                study_queue.may_open(queue, made)

    def meanwhile(self, at: str) -> str:
        """Why the open request's page at this address may ask its service for nothing more, or "": another request met a refusal there
        since. After a redirect the page takes a turn there, and one that has run out meanwhile is taken again."""
        with self.queue() as queue:
            made = queue.open_request()[1]
            why = study_queue.turn_kept(queue, made, at) if made else ""
        return why and "{0}, so its page asked for nothing more".format(why)

    def failure(self, number: int, title: str, asked: str, page: dict, last: bool) -> tuple:
        """What follows when a site failed: (the queue's outcome, its note, the line to print). STATUS_SITE is asked once. Unless it says
        that the site is down for everyone, the address is opened once more; last means that nothing here opens it again. An outage and
        a failure that is the last one go to the owner."""
        host = urllib.parse.urlsplit(asked if not_loaded(page) else page["at"]).hostname or ""
        before, what = self.failures.get((number, asked)), note_of(page)
        said = before["said"] if before else self.browser.site_status(host, self.busy)
        last = last or before is not None or said == "down"
        self.failures[number, asked] = {"when": time.time(), "said": said, "again": not last}
        if not last:
            note = "{0}; {1} {2}".format(what, urllib.parse.urlsplit(fetch.STATUS_SITE).hostname, "reports no problem with " + host
                                         if said == "up" else "gave no answer about " + host)
            return "failed", note, "work {0}: {1} failed, {2}; it is opened once more, at least {3:.0f} seconds from now".format(
                number, host, note, fetch.TRY_AGAIN)
        why = fetch.failed_why(host, what, said, 2 if before else 1)
        if said == "down":
            fetch.mark_down(host, why)
        return "outage" if said == "down" else "failed", why, "TELL THE OWNER: {0}. It was asked for work {1}, {2!r}".format(why, number, title)

    def second_try(self, number: int, address: str) -> float:
        """When an address that failed in this run may be opened once more, or 0 when it may not."""
        failed = self.failures.get((number, fetch.web_address(address))) if address else None
        return failed["when"] + fetch.TRY_AGAIN if failed and failed["again"] else 0.0

    def tab_of(self, waiting: dict) -> Optional[dict]:
        """The tab where a check waits, also after its page changed, or None when it cannot be told from the other tabs. Another tab of
        the same service says nothing about the check."""
        made, tabs = waiting["made"], self.browser.tabs()
        marks = [mark(t["address"]) for t in tabs]
        known = self.placed.get(made["key"]) or made.get("tabs")
        if known:
            at, last = known["at"], known["open"][known["at"]]
            others = known["open"][:at] + known["open"][at + 1:]
            same = [n for n, one in enumerate(marks) if one == last]
            if same:
                found = at if at in same else same[0] if last not in others else None
            else:   # a closed tab moves those after it up, so with fewer tabs nothing says which one this was
                found = at if len(tabs) >= len(known["open"]) and marks[at] not in others and fetch.service_of(
                    tabs[at]["address"]) in self.sites(made) else None
        else:   # recorded without the browser script: the address it was recorded with
            found = next((n for n, t in enumerate(tabs) if t["address"] == made.get("at")), None)
        if found is None:
            return None
        self.placed[made["key"]] = {"at": found, "open": marks}
        return tabs[found]

    def place_in(self) -> dict:
        """Where the tab in front stands among all of them, to know it again: its place, and a digest of each address."""
        tabs = self.browser.tabs()
        return {"at": next((n for n, t in enumerate(tabs) if t["current"]), 0), "open": [mark(t["address"]) for t in tabs]}

    def front(self) -> None:
        """Leave the tab of a waiting check in front, where the owner looks for it."""
        for waiting in self.checks()[:1]:
            tab = self.tab_of(waiting)
            if tab:
                self.browser.select(tab)

    def visit(self, number: int, address: str, query: str = "", again: str = "", attended: bool = False) -> int:
        """Ask the queue for one address, open it once, and record what came."""
        failed = self.failures.get((number, fetch.web_address(address)))
        if failed:
            failed["again"] = False   # this is its second try
        with self.browser.turn():
            self.browser.read()   # before the request, so that a browser that is not to be used costs none
        with self.queue() as queue:
            work = queue.work(number)
            made = study_queue.request(queue, work, address, query, again)
            place, title = study_queue.number_of(work, made), work["title"] or work["citation"]
        say("work {0}: opening {1}".format(number, made["address"]))
        self.checks()   # which tabs are taken
        since = time.time() - 1
        with self.browser.turn():
            page = self.browser.open(made["address"], since, self.busy)
            for _ in range(2):
                if kind_of(page)[0] != "check" or page["saved"]:
                    break
                time.sleep(CHECK_AGAIN / 2)
                page = self.browser.arrive(self.browser.tabs(), since, "")
            code = self.settle(number, title, place, made["address"], page, since, attended)
            self.front()
        return code

    def settle(self, number: int, title: str, place: int, asked: str, page: dict, since: float, attended: bool = False,
               last: bool = False) -> int:
        """Record what the window shows as the outcome of the request for an address, and offer the file that came to the queue. last is
        as for failure."""
        copies, versions, note, line = [], "", "", ""
        listing, listed = ((urllib.parse.urlsplit(a).hostname or "").startswith("scholar.google.") for a in (page["at"], asked))
        stopped = page.get("halted") or self.stopped(page["at"], asked)
        if not (page["saved"] or stopped) and kind_of(page)[0] == "page" and page["type"] != "application/pdf" and (listing or not listed):
            if listing:
                mine = results_for(title, results_of(self.browser.nodes(), page["at"]))
                copies = list(dict.fromkeys(c for r in mine for c in r["copies"] if not fetch.unused(c)))
                versions = next((r["versions"] for r in mine if r["versions"]), "")
                note = "{0} results with this title, {1} copies".format(len(mine), len(copies))
            else:
                page, copies = self.take(page, since, asked)
                stopped = page.get("halted") or self.stopped(page["at"], asked)
        kind, sign = kind_of(page)
        at = page["at"] if fetch.web_address(page["at"]) or page["at"].startswith(study_queue.NOT_LOADED) else ""
        site = urllib.parse.urlsplit(page["at"]).hostname or ""
        if stopped and (page["saved"] or not sign):   # its address waits for the owner's words like any other of that service
            mine = fetch.service_of(page["at"]) == fetch.service_of(asked)   # then its own address is asked again once the owner allowed it
            kind, sign, note = "failed" if listed or mine else "nothing", "", stopped + (
                "; {0} came from it and stays there".format(page["saved"]) if page["saved"] else "")
            copies += [page["at"]] if not (listed or mine) and page["at"] not in copies else []
        elif page["saved"]:
            return self.offer(number, place, page["saved"], at)
        if kind == "page" and listed and not listing:   # such as a page that asks for consent first: the search was not read
            kind, note = "failed", "no list of results, but " + note_of(page)
        if kind == "page" and page["type"] == "application/pdf":
            kind, note = "failed", "the tab shows the PDF, but the site did not give it out a second time, so it was not saved"
        if kind == "page" and attended and not listing and not copies:
            say("LOOK: work {0}, request {1}: {2}, {3}. No control for its file was recognized: press one with press, or record the outcome "
                "with study_queue.py.".format(number, place, note_of(page), page["at"]))
            return 4
        if kind == "failed" and not stopped and (not_loaded(page) or page["status"] >= 500):
            kind, note, line = self.failure(number, title, asked, page, last)
        result = {"check": "refused", "page": "answered"}.get(kind, kind)
        printed = io.StringIO()
        with self.queue() as queue, contextlib.redirect_stdout(printed):
            work = queue.work(number)
            if result != "answered":   # what its page named before it ended so
                study_queue.add_copies(work, fetch.service_of(asked), copies)
            study_queue.outcome(queue, work, place, result, sign or None, note or note_of(page), at or None,
                                tuple(copies) if result == "answered" else (), versions, tabs=self.place_in() if kind == "check" else None)
        if kind == "check":
            say("ASK THE OWNER: please pass the human check of {0} in the browser window, for work {1}, {2!r}".format(site, number, title))
            return 3
        say(line or "work {0}: {1}, {2}{3}".format(number, result, note or note_of(page), "".join("\n  copy: " + c for c in copies)))
        if printed.getvalue().strip() and not line:
            say("  " + printed.getvalue().strip())
        return 0

    def take(self, page: dict, since: float, asked: str) -> tuple:
        """Press a page's own controls for its file, one after the other, until a file comes or the window shows something else than
        a page: (the page then, the addresses of its file at other services). Those need a request of their own. Nothing is pressed in
        Chrome's viewer of a PDF or on a page of a stopped service."""
        pressed, elsewhere, declared = set(), [], page["pdf"]
        for _ in range(PRESSES):
            here = fetch.service_of(page["at"])
            step = None
            for control in self.browser.controls(page["at"]):
                key = (control["name"], control["address"])
                if control["address"] and fetch.service_of(control["address"]) != here:
                    if control["sure"] and control["address"] not in elsewhere:
                        elsewhere.append(control["address"])
                elif key not in pressed and step is None:
                    step = control
                    pressed.add(key)
            if step is None:
                break
            why = self.meanwhile(page["at"])
            if why:
                return dict(page, halted=why), elsewhere
            say("  pressing {0!r}".format(step["name"][:80]))
            page = self.browser.press(step, since)
            if page["saved"] or kind_of(page)[0] != "page" or page["type"] == "application/pdf" or self.stopped(page["at"], asked):
                return page, elsewhere
        declared = fetch.web_address(urllib.parse.urljoin(page["at"], declared)) if declared else ""
        if declared and fetch.service_of(declared) == fetch.service_of(page["at"]) and declared not in {a for _, a in pressed}:
            before, why = self.browser.tabs(), self.meanwhile(page["at"])
            page = dict(page, halted=why) if why else self.browser.arrive(before, since, self.browser.call("browser_navigate", url=declared)[0])
        elif declared and fetch.service_of(declared) != fetch.service_of(page["at"]) and declared not in elsewhere:
            elsewhere.append(declared)
        return page, elsewhere

    def offer(self, number: int, place: int, file: Path, at: str) -> int:
        """Record a downloaded file, and let the queue compare it with the record and save it."""
        with self.queue() as queue:
            work = queue.work(number)
            made = work["requests"][place - 1]
            source = fetch.web_address(at) or made["address"]
            study_queue.outcome(queue, work, place, "downloaded", None, "saved as {0}".format(file.name), fetch.web_address(at) or None,
                                file=file)   # with it, so that a stop from here on does not ask the site for it again
            study_queue.choose(queue, work, source, "it gave a PDF")
        return self.save(number, file, source)

    def save(self, number: int, file: Path, source: str, version: Optional[str] = None) -> int:
        with self.queue() as queue:
            work, printed = queue.work(number), io.StringIO()
            try:
                with contextlib.redirect_stdout(printed):
                    study_queue.offer(queue, work, file, source, version, {})
            except (study_queue.QueueError, fetch.StudyError) as err:
                say("NOT SAVED: work {0}: {1}".format(number, err))
                return 0
            if work["state"] == "needs owner":
                place, question = next((n, q) for n, q in enumerate(work["questions"], 1) if q["answer"] is None)
                say("THE OWNER DECIDES: work {0}, question {1}: {2}".format(number, place, question["question"]))
            else:
                audit = (work["file"] or {}).get("audit")
                say("SAVED: work {0}, {1!r}: {2}{3}".format(number, work["title"], work["folder"],
                                                             "\n  Audit Science: " + audit if audit else ""))
        return 0

    def take_over(self, only: tuple = ()) -> tuple:
        """Look at the checks that wait: (how many that a work still needs are on, how many were taken over)."""
        still = taken = 0
        for waiting in self.checks():
            if only and waiting["work"] not in only:
                continue
            made, key = waiting["made"], waiting["made"]["key"]
            # Only a file that came after the check was last seen on can be behind it: an earlier one is the owner's own. A file proves
            # nothing by itself, so a check whose tab is closed counts as not passed.
            since, now = self.looked.get(key, study_queue.seconds_of(made["when"])), time.time()
            if not waiting["needed"] and key not in self.unneeded:
                self.unneeded.add(key)
                say("work {0} has its outcome from elsewhere: the check of {1} needs nobody any more".format(
                    waiting["work"], urllib.parse.urlsplit(made.get("at") or made["address"]).hostname))
            with self.browser.turn():
                tab, self.browser.asked = self.tab_of(waiting), ""   # so that any site that is stopped by another refusal stays alone, the asked one too
                if tab is None:
                    came = ", ".join(str(file) for file in self.browser.new_files(since))
                    say("the tab with the check of work {0} is closed, so nothing shows that it was passed; show the owner refusal {1} of {2}, allow "
                        "it with the words of the answer and open its page again{3}".format(
                            waiting["work"], key, fetch.service_of(made.get("at") or made["address"]),
                            ", or offer the file with study_queue.py when it is the study: " + came if came else ""))
                    self.gone.add(key)
                    continue
                # A tab behind the front one is read where it is, and only put in front once its check is over: that disturbs nobody. When it
                # cannot be read there, a change of its title or address says so.
                there = None if tab["current"] else self.browser.behind(tab)
                if not tab["current"] and (kind_of(there)[0] == "check" if there else self.shown.setdefault(
                        key, (tab["title"], tab["address"])) == (tab["title"], tab["address"])):
                    still, self.looked[key] = still + waiting["needed"], now
                    continue
                self.shown[key] = (tab["title"], tab["address"])
                self.browser.select(tab)
                if kind_of(self.browser.read())[0] == "check":
                    still, self.looked[key] = still + waiting["needed"], now
                    continue
                self.over = key
                page = self.browser.arrive(self.browser.tabs(), since, "") if waiting["open"] else None
                self.over = ""
                if page and kind_of(page)[0] == "check" and not page["saved"]:
                    still += 1
                    continue
                with self.queue() as queue:
                    work = queue.work(waiting["work"])
                    stopped = study_queue.passed(queue, work, waiting["number"])["outcome"] and queue.refused(
                        fetch.service_of(made.get("at") or made["address"]))
                    if not page and not stopped:
                        study_queue.outcome(queue, work, waiting["number"], "answered", None, "passed after the work had its outcome", None)
                say("work {0}: the check was passed{1}".format(waiting["work"], ", but {0}. Nothing of the page is used.".format(
                    stopped) if stopped else ""))
                if stopped or not page:
                    taken += 1
                    continue
                still += self.settle(waiting["work"], waiting["title"], waiting["number"], made["address"], page, since) == 3
                taken += 1
                self.front()
        return still, taken

    def watch(self, only: tuple, seconds: Optional[float]) -> int:
        """Look at the waiting checks every few seconds until all are passed or the time is over."""
        end = None if seconds is None else time.time() + seconds
        while True:
            still, _ = self.take_over(only)
            if not still:
                say("no human check is on")
                return 0
            if end is not None and time.time() >= end:
                say("{0} human checks are still on".format(still))
                return 3
            time.sleep(CHECK_EVERY)

    def step(self, number: int, step: dict) -> None:
        """Do one step that study_queue.steps_of named."""
        if step["do"] in ("queued", "start", "more"):
            with self.queue() as queue:
                study_queue.start(queue, queue.work(number), None, "", ("CORE",) if step["do"] == "more" else ())
        elif step["do"] == "offer":
            with self.queue() as queue:
                work = queue.work(number)
                last, chosen = work["offers"][-1] if work["offers"] else {}, (work["result"] or {}).get("address")
                kept = study_queue.unoffered(work)
            if kept:
                self.save(number, Path(kept["file"]), kept.get("at") or kept["address"])
            elif last and Path(last["file"]).is_file():
                self.save(number, Path(last["file"]), last["from"], (last.get("told") or {}).get("version"))
            elif chosen:
                self.visit(number, chosen, again="the chosen copy has no file yet")
        else:
            self.visit(number, step["address"], step["query"])

    def get(self, only: tuple, seconds: Optional[float]) -> int:
        """Go through the queue: every step that can be done, the one whose service is free first, each once in a run; then wait for
        the human checks. What is left for the agent and the owner is listed at the end."""
        done, end = set(), None
        while True:
            still, _ = self.take_over(only)
            with self.queue() as queue:
                other, waiting = queue.open_request()
                if waiting:
                    raise BrowserError("Work {0}: {1}.".format(other["n"], study_queue.next_step(queue)[1]))
                answers = {w["n"]: sum(q["answer"] is not None for q in w["questions"]) for w in queue.data["works"]}
                tried = {(key[0], key[1], key[2]) for key in done if len(key) == 4 and key[3] == answers[key[0]]}
                ready, waits = study_queue.steps_of(queue, only, tried)
                # A file is offered again only after another answer of the owner, when a service did not answer for its record, or when a
                # stop interrupted its save: nothing else here changes what the store says of it.
                todo = [(w["n"], s, (w["n"], s["do"], s.get("address", ""), answers[w["n"]]))
                        for w, s in ready if s["do"] not in ("look", "page")]
                todo = [item for item in todo if item[1]["do"] != "offer" or queue.work(item[0])["events"][-1]["by"] == "owner"
                        or not queue.work(item[0])["offers"] or queue.work(item[0])["offers"][-1].get("again")
                        or queue.work(item[0])["offers"][-1]["outcome"] == "interrupted"
                        or study_queue.unoffered(queue.work(item[0]))]
                todo = [item for item in todo if item[2] not in done]
                entries = fetch.read_services(queue.store)
                for number, address in [key for key, failed in self.failures.items() if failed["again"]]:
                    work = queue.work(number)   # it looks nowhere else before the second try, while the other works go on
                    if work["state"] in study_queue.OPEN and not queue.closed(fetch.service_of(address)):
                        query = next(made["query"] for made in reversed(work["requests"]) if made["address"] == address)
                        due = max(self.second_try(number, address), fetch.free_at(entries.get(fetch.service_of(address)) or {}))
                        todo = [item for item in todo if item[0] != number]
                        todo.insert(0 if due <= time.time() else len(todo), (
                            number, {"do": "request", "address": address, "query": query}, (number, "again", address)))
                    else:
                        self.failures[number, address]["again"] = False
                by_hand = ["work {0}, {1!r}: {2}".format(w["n"], w["title"] or w["citation"], s["text"]) for w, s in ready]
                held = ["work {0}: {1}".format(w["n"], why) for w, why in waits]
            if todo:
                number, step, key = todo[0]
                entry = entries.get(fetch.service_of(step["address"])) or {} if step.get("address") else {}
                left = max(fetch.free_at(entry), self.second_try(number, step.get("address", ""))) - time.time()
                if left > 0:   # outside the queue's lock, so that the owner's answers are recorded meanwhile
                    time.sleep(min(left, CHECK_EVERY))
                    continue
                done.add(key)
                try:
                    self.step(number, step)
                except (study_queue.QueueError, fetch.StudyError) as err:
                    say("work {0}: {1}".format(number, err))
                continue
            if still:
                end = time.time() + seconds if end is None and seconds is not None else end
                if end is None or time.time() < end:
                    time.sleep(CHECK_EVERY)
                    continue
            for heading, lines in (("LOOK YOURSELF:", by_hand), ("WAIT:", held)):
                for line in lines:
                    say("{0} {1}".format(heading, line))
            say("nothing is left to do" if not by_hand and not held else "nothing is left that this script can do now")
            return 3 if still else 0


# ------------------------------------------------------------------------------- the command line

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", metavar="command", required=True)

    def command(name: str, text: str, queue: bool = False, downloads: bool = False) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--state", type=Path, required=True, help="the folder in the task's work folder that serve uses")
        if queue:
            sub.add_argument("--queue", type=Path, required=True, help="study_queue.py's queue file")
            sub.add_argument("--keys", type=Path, help="the folder with the platforms' keys, as for study_queue.py")
        if queue or downloads:
            sub.add_argument("--downloads", type=Path, required=True, help="the owner's folder for downloads")
        return sub
    sub = command("serve", "run the server of an .mcp.json entry and pass calls to it")
    sub.add_argument("--mcp", type=Path, required=True, help="the .mcp.json file")
    sub.add_argument("--server", default="playwright", help="the entry's name")
    command("check", "say whether sites can see automation, and where downloads go", downloads=True)
    for name, text in (("get", "go through the queue unattended"), ("watch", "wait for the human checks that are on")):
        sub = command(name, text, queue=True)
        sub.add_argument("--work", type=int, action="append", default=[], help="only this work; can be repeated")
        sub.add_argument("--seconds", type=float, help="the longest wait for human checks")
    sub = command("open", "open one page for a work", queue=True)
    sub.add_argument("--work", type=int, required=True)
    sub.add_argument("--address", default="")
    sub.add_argument("--query", default="", help="what a search page is asked")
    sub.add_argument("--again", default="", help="why an address that was answered is opened again")
    sub = command("press", "press a control of the page that open left", queue=True)
    sub.add_argument("--work", type=int, required=True)
    sub.add_argument("--control", required=True, help="its name, or its ref in the snapshot")
    sub = command("record", "record the outcome of a page that you looked at, with the address that the window shows")
    sub.add_argument("--queue", type=Path, required=True, help="study_queue.py's queue file")
    for name in ("--work", "--request"):
        sub.add_argument(name, type=int, required=True)
    sub.add_argument("--result", choices=[result for result in study_queue.RESULTS if result != "unopened"], required=True)
    sub.add_argument("--file", type=Path, help="the file that --result downloaded brought")
    sub.add_argument("--sign", choices=study_queue.SIGNS, help="what the refusal looked like")
    sub.add_argument("--note", required=True, help="what the page showed")
    sub.add_argument("--copy", action="append", default=[], help="the address of a copy of this very work that a search showed")
    sub.add_argument("--versions", default="", help="the address of a search's list of all versions of this work")
    command("look", "say what the window shows")
    sub = command("tool", "call a tool of the server")
    sub.add_argument("tool")
    sub.add_argument("arguments", nargs="?", default="{}")
    command("stop", "end the server")
    return parser


def press_control(session: Session, number: int, wanted: str) -> int:
    """Press a control of the page of a work's open request, and record the file that comes."""
    with session.queue() as queue:
        work, made = queue.open_request()
        if not made or work["n"] != number:
            raise BrowserError("Work {0} has no open request; open its page first.".format(number))
        place, title, since = study_queue.number_of(work, made), work["title"] or work["citation"], study_queue.seconds_of(made["when"])
    session.checks()   # so that a file taken for another work is not taken for this one
    with session.browser.turn():
        page = session.browser.read()
        if page["type"] == "application/pdf":
            raise BrowserError("The tab shows a PDF. The buttons of Chrome's viewer open a window in front of the owner, so none is pressed; "
                               "open the address again instead.")
        nodes = session.browser.nodes()
        found = [{"name": name_of(nodes, i), "ref": n["ref"]} for i, n in enumerate(nodes)
                 if n["ref"] and (n["ref"] == wanted or n["role"] in ("link", "button") and name_of(nodes, i).strip() == wanted.strip())]
        if len(found) != 1:
            raise BrowserError("The page has {0} controls {1!r}; name one by its ref.".format(len(found), wanted))
        why = session.meanwhile(page["at"])
        if why:
            raise BrowserError("Nothing is pressed: {0}. Press it once the owner has allowed that, or record --result failed.".format(why))
        return session.settle(number, title, place, made["address"], session.browser.press(found[0], since), since, attended=True, last=True)


def run_command(args) -> int:
    state = Path(os.path.abspath(args.state))
    if args.command == "serve":
        return serve(state, args.mcp, args.server)
    bridge_of(state)
    if args.command == "stop":
        ask_bridge(state, {"stop": True}, 10)
        return 0
    downloads = Path(os.path.abspath(args.downloads)) if hasattr(args, "downloads") else None
    if downloads is not None and not downloads.is_dir():
        raise BrowserError("No such folder: {0}".format(downloads))
    browser = Browser(state, downloads)
    if args.command == "tool":
        arguments = json.loads(args.arguments)
        if not isinstance(arguments, dict):
            raise BrowserError("The arguments must be one JSON object.")
        said, wrong = browser.call(args.tool, **arguments)
        say(said)
        return int(wrong)
    if args.command == "check":
        with browser.turn():
            return check(browser)
    if args.command == "look":
        with browser.turn():
            page = browser.read()
            say("{0}\n{1}\n{2}".format(page["at"], note_of(page), " ".join(kind_of(page)).strip()))
            for control in browser.controls(page["at"]):
                say("  {0} {1!r} {2}".format(control["ref"], control["name"][:100], control["address"]))
        return 0
    if not args.queue.is_file():
        raise BrowserError("No such queue file: {0}".format(args.queue))
    if args.command == "record":
        if (args.result == "downloaded") != bool(args.file):
            raise BrowserError("--result downloaded goes with --file, the file on the disk that the page brought.")
        if args.file:   # the window still shows the page before it
            at = came_from(args.file)
            if not at:
                say("Nothing beside {0} says where it came from, so it counts for the site that was asked.".format(args.file.name))
        else:
            with browser.turn():
                at = browser.read()["at"]
        more = [part for name, value in (("--at", at), ("--sign", args.sign), ("--versions", args.versions), ("--file", args.file)) if value
                for part in (name, str(value))]
        return study_queue.main(["outcome", "--queue", str(args.queue), "--work", str(args.work), "--request", str(args.request), "--result", args.result,
                                 "--note", args.note, *more, *(part for copy in args.copy for part in ("--copy", copy))], window=at)
    browser.connect()
    session = Session(browser, args.queue)
    fetch.use_keys(fetch.project_keys(args.keys))
    if args.command == "get":
        return session.get(tuple(args.work), args.seconds)
    if args.command == "watch":
        return session.watch(tuple(args.work), args.seconds)
    if args.command == "press":
        return press_control(session, args.work, args.control)
    address, query = args.address, args.query
    if not address:
        with session.queue() as queue:
            ready, waits = study_queue.steps_of(queue, (args.work,))
        if not ready or not ready[0][1].get("address"):
            raise BrowserError("Work {0}: {1}.".format(args.work, ready[0][1]["text"] if ready else waits[0][1] if waits else "is done"))
        address, query = ready[0][1]["address"], ready[0][1]["query"]
    with session.queue() as queue:
        address = study_queue.leads_to(queue, address)   # as the request has it, so that a second try finds it
    code = session.visit(args.work, address, query, args.again, attended=True)
    due = session.second_try(args.work, address)
    if due:
        time.sleep(max(0.0, due - time.time()))
        code = session.visit(args.work, address, query, args.again, attended=True)
    return code


def main(argv=None) -> int:
    fetch.urllib.request.install_opener(fetch.urllib.request.build_opener(fetch.UnrequestedRedirects))
    args = build_parser().parse_args(argv)
    try:
        return run_command(args)
    except (BrowserError, study_queue.QueueError, fetch.StudyError, json.JSONDecodeError) as err:
        print("error: {0}".format(err), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
