#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/studies/study_browser.py, with a window and a server that stand in for the real ones.

The window answers in the words of @playwright/mcp 0.0.88. No browser runs and nothing leaves this computer.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("self_improvement/research/studies/study_browser.py")
fetch, identity = S.fetch, S.study_identity
check = support.Checks()

FILLER = ["Developers read each change and say what they would do differently and why."] * 6
AUTHORS = ["Ada Stone", "Ben Ruiz"]
GOOD = identity.sample_pdf("Reviews That Teach", "Ada Stone and Ben Ruiz", "2020", *FILLER)
DEFECTS = identity.sample_pdf("Defects Nobody Reports", "Cleo Vance", "2008", *FILLER)
JOURNAL, LIBRARY = "https://journal.example/reviews", "https://library.example/reviews"
OTHER = "https://other.example/defects.pdf"
SCHOLAR = "https://scholar.google.com/scholar?q=%22Reviews+That+Teach%22"
CHECK = {"title": "Just a moment...", "text": "Performing security verification", "status": 403}
ERROR = "chrome-error://chromewebdata/"

# A page of results as the server's snapshot shows it: a result with a copy at a site and a list of its versions, and one that is
# another paper with a longer title.
RESULTS = """- main [ref=e1]:
  - generic [ref=e2]:
    - generic [ref=e3]:
      - generic [ref=e4]:
        - link "[PDF] {site}" [ref=e5] [cursor=pointer]:
          - /url: {copy}
      - generic [ref=e6]:
        - heading [level=3] [ref=e7]:
          - 'link "Reviews that teach: How changes are read" [ref=e8] [cursor=pointer]':
            - /url: https://journal.example/follow-up
        - link "All 9 versions" [ref=e9] [cursor=pointer]:
          - /url: /scholar?cluster=99&hl=en
    - generic [ref=e10]:
      - generic [ref=e11]:
        - link "[PDF] author.example" [ref=e12] [cursor=pointer]:
          - /url: "https://author.example/reviews.pdf"
      - generic [ref=e13]:
        - 'heading "[PDF] Reviews that teach" [level=3] [ref=e14]':
          - generic [ref=e15]: "[PDF]"
          - link [ref=e16] [cursor=pointer]:
            - /url: https://journal.example/reviews
            - text: Reviews that teach
            - superscript [ref=e17]: "1"
        - link "All 4 versions" [ref=e18] [cursor=pointer]:
          - /url: /scholar?cluster=7&hl=en
""".replace("{site}", "wrong.example").replace("{copy}", "https://wrong.example/follow-up.pdf")


def controls(*names: str) -> str:
    """The snapshot of a page with these controls: "button Download PDF", or "link PDF -> /files/1.pdf"."""
    lines = []
    for number, name in enumerate(names, 1):
        kind, _, rest = name.partition(" ")
        label, _, url = rest.partition(" -> ")
        lines.append('- {0} "{1}" [ref=c{2}] [cursor=pointer]{3}'.format(kind, label, number, ":" if url else ""))
        if url:
            lines.append("  - /url: " + url)
    return "\n".join(lines)


class Window(S.Browser):
    """A window whose pages come from a dict: address to {title, text, status, pdf, snapshot, press: {ref: address}, attach}.
    pdf shows a file, attach downloads one into Chrome's own folder, new opens a control's page in another tab, and dead gives no
    page. to is where a redirect leads. once is a PDF that the site gives out a second time only to the page's own link, or with
    once: False not at all; reread is then the status of the page's own fetch, 503 without one. A value can be a list, one page for each
    look, the last one for all later ones."""

    def __init__(self, folder: Path, site: dict):
        super().__init__(folder / "state", folder / "downloads")
        self.chrome, self.site, self.driven = folder / "chrome", site, False
        for place in (self.state, self.downloads, self.chrome):   # and with them the folder that they are in
            place.mkdir(parents=True, exist_ok=True)
        self.folders.append(self.chrome)
        self.open_tabs, self.front, self.opened, self.pressed = ["about:blank"], 0, [], []
        self.unreadable = False   # as when the server has no tool for a tab behind
        self.reads, self.links, self.linked = 0, 0, False   # how often a PDF was read from the cache, and downloaded through its page's link

    def connect(self) -> None:
        pass

    def page(self) -> dict:
        address = self.open_tabs[self.front]
        shown = self.site.get(address, {} if address.startswith("about:") else {"title": "Not found", "status": 404})
        return (shown.pop(0) if len(shown) > 1 else shown[0]) if isinstance(shown, list) else shown

    def go(self, address: str) -> str:
        page = self.site.get(address)
        if isinstance(page, dict) and "attach" in page:
            file = self.chrome / address.rpartition("/")[2]
            file.write_bytes(page["attach"])
            os.utime(file, (time.time(), time.time()))
            return "Error: browserBackend.callTool: page.goto: Download is starting"
        self.open_tabs[self.front] = ERROR if isinstance(page, dict) and page.get("dead") else isinstance(page, dict) and page.get("to") or address
        return "### Page\n- Page URL: " + address

    def call(self, tool: str, seconds: float = 90, **asked) -> tuple:
        if tool == "browser_tabs":
            if asked["action"] == "new":
                self.open_tabs.append("about:blank")
                self.front = len(self.open_tabs) - 1
            elif asked["action"] == "select":
                self.front = asked["index"]
            title = lambda a: ("" if a.endswith(".pdf") else (self.site.get(a) or [{}])[0].get("title", "") if isinstance(self.site.get(a), list)
                               else (self.site.get(a) or {}).get("title", ""))
            return "### Result\n" + "\n".join("- {0}: {1}[{2}]({3})".format(i, "(current) " if i == self.front else "", title(a), a)
                                              for i, a in enumerate(self.open_tabs)), False
        if tool == "browser_navigate":
            self.opened.append(asked["url"])
            return self.go(asked["url"]), False
        if tool == "browser_click":
            page = self.page()
            if asked["target"] == "#study-file":
                self.links += self.linked
                if self.linked and page["once"]:
                    file = self.chrome / "from-the-link.pdf"
                    file.write_bytes(page["pdf"])
                    os.utime(file, (time.time(), time.time()))
                self.linked = False
                return "", False
            self.pressed.append(asked["element"])
            if page.get("new"):
                self.open_tabs.append("about:blank")
                self.front = len(self.open_tabs) - 1
            return self.go(page.get("press", {}).get(asked["target"], self.open_tabs[self.front])), False
        if tool == "browser_snapshot":
            return "### Page\n### Snapshot\n```yaml\n" + self.page().get("snapshot", "") + "\n```", False
        if tool == "browser_run_code_unsafe":   # the page of a tab that stays behind
            behind = [a for a in self.open_tabs if json.dumps(a) in asked["code"]]
            front, self.front = self.front, self.open_tabs.index(behind[0]) if behind else self.front
            told = self.call("browser_evaluate", function=S.READ_PAGE) if behind and not self.unreadable else ("### Result\nnull", False)
            self.front = front
            return told
        page = self.page()
        if asked["function"] == S.READ_FILE:
            self.reads += 1
            value = {"status": page.get("reread", 503), "data": ""} if "once" in page else {"status": 200, "data": base64.b64encode(page["pdf"]).decode("ascii")}
        elif asked["function"] == S.SAVE_LINK:
            self.linked = value = True
        else:
            value = {"at": self.open_tabs[self.front], "type": "application/pdf" if "pdf" in page else "text/html", "title": page.get("title", ""),
                     "status": page.get("status", 200), "text": page.get("text", ""), "pdf": page.get("declared", ""),
                     "captcha": page.get("captcha", False), "password": page.get("password", False), "driven": self.driven}
        return "### Result\n" + json.dumps(value, indent=2) + "\n### Ran Playwright code\n```js\nawait page.evaluate();\n```", False


class Room:
    """A queue, a window and a clock that moves on by each wait."""

    def __init__(self, folder: Path, site: dict, *records: dict):
        self.file, self.store, self.moved, self.lines = folder / "queue.json", folder / "store", 0.0, []
        self.window, self.records, self.on_sleep, self.registry = Window(folder, site), list(records), None, False
        self.session = S.Session(self.window, self.file)
        fetch._s2_cache.clear()
        with self.clock():
            S.study_queue.main(["add", "--queue", str(self.file), "--out-dir", str(self.store), *[
                part for r in records for part in ("--id", r["doi"].removeprefix("https://doi.org/"))]])

    @contextlib.contextmanager
    def clock(self):
        real, out = time.time, io.StringIO()

        def sleep(seconds: float) -> None:
            self.moved += seconds
            if self.on_sleep:
                self.on_sleep(self)
        fetch._stopped.clear()   # as in a new process
        fetch._down.clear()
        with mock.patch.object(fetch, "_request", support.platforms(self.records, [], self.registry)), mock.patch.object(time, "sleep", sleep), \
                mock.patch.object(time, "time", lambda: real() + self.moved), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                yield
            finally:
                self.lines += out.getvalue().splitlines()

    def get(self, seconds: float | None = 0) -> int:
        with self.clock():
            return self.session.get((), seconds)

    def pace(self, service: str, seconds: float) -> None:
        """The owner's interval for a service."""
        with fetch.services(fetch.opened_store(self.store)) as entries:
            fetch.service_entry(entries, service)["interval"] = [seconds, seconds]

    def allow(self, service: str, refusal: str, words: str = "go on") -> None:
        given = ["--service", service, "--refusal", refusal, "--words", words]
        with self.clock(), support.owner_says(self.file.parent, words, support.question(given)):
            S.study_queue.main(["allow", "--queue", str(self.file), *given])

    def later(self) -> None:
        """Go through the queue in another run."""
        self.session = S.Session(self.window, self.file)
        self.get()

    def said(self, start: str) -> list[str]:
        return [line for line in self.lines if line.startswith(start)]

    def work(self, number: int = 1) -> dict:
        return json.loads(self.file.read_text(encoding="utf-8"))["works"][number - 1]

    def outcomes(self, number: int = 1) -> list:
        return [(made["address"], made["outcome"]) for made in self.work(number)["requests"]]


def reviews(*pages: str, files: tuple = ()) -> dict:
    return support.openalex(4000000001, "Reviews That Teach", AUTHORS, "2020-05-01", "10.5555/reviews", pages, files)


def defects(*files: str) -> dict:
    return support.openalex(4000000002, "Defects Nobody Reports", ["Cleo Vance"], "2008-03-01", "10.5555/defects", (), files)


@check("server_entry", "only a server that drives the owner's own Chrome through its extension is used, with nothing that shows automation or "
                       "turns extensions off")
def _(folder):
    file = folder / ".mcp.json"
    good = {"command": "node", "args": ["cli.js", "--extension", "--user-data-dir", "$PROFILE_PLACE/chrome"], "env": {"A": "${PROFILE_PLACE}"}}
    file.write_text(json.dumps({"mcpServers": {"playwright": good, "empty": {}}}), encoding="utf-8")
    with mock.patch.dict(os.environ, {"PROFILE_PLACE": "/profiles"}):
        entry = S.server_entry(file, "playwright")
    missing = 0
    for name in ("empty", "none"):
        try:
            S.server_entry(file, name)
        except S.BrowserError:
            missing += 1
    bad = [["node", "cli.js"], ["node", "cli.js", "--extension", "--enable-automation"], ["node", "cli.js", "--extension", "--arg=--disable-extensions"]]
    return (S.entry_problem(entry["command"]) == "" and S.option_of(entry["command"], "--user-data-dir") == "/profiles/chrome"
            and entry["env"] == {"A": "/profiles"} and missing == 2 and all(map(S.entry_problem, bad))
            and S.option_of(["x", "--user-data-dir=/p"], "--user-data-dir") == "/p")


SERVER = '''import json, sys
for line in sys.stdin:
    asked = json.loads(line)
    if "id" not in asked or "method" not in asked:
        continue
    if asked["method"] == "initialize":
        told = {"serverInfo": {"name": "sample"}}
        print(json.dumps({"jsonrpc": "2.0", "id": "s1", "method": "roots/list"}), flush=True)
        print("not a message", flush=True)
    elif asked["method"] == "tools/call":
        told = {"content": [{"type": "text", "text": "called " + json.dumps(asked["params"])}], "isError": asked["params"]["name"] == "bad"}
    else:
        told = {}
    print(json.dumps({"jsonrpc": "2.0", "id": asked["id"], "result": told}), flush=True)
'''


@check("bridge", "serve starts the server of the entry, passes calls to it for those who hold its key, runs once for a folder, and ends it on stop")
def _(folder):
    (folder / "server.py").write_text(SERVER, encoding="utf-8")
    file, state, out = folder / "mcp.json", folder / "state", io.StringIO()
    file.write_text(json.dumps({"mcpServers": {"playwright": {"command": sys.executable, "args": [
        "-I", "-B", str(folder / "server.py"), "--extension"]}}}), encoding="utf-8")
    run = lambda *words: S.main([words[0], "--state", str(state), *words[1:]])
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        early = run("look")
        serving = threading.Thread(target=run, args=("serve", "--mcp", str(file)), daemon=True)
        serving.start()
        end = time.monotonic() + 20
        while not (state / S.BRIDGE_FILE).exists() and time.monotonic() < end:
            time.sleep(0.05)
        bridge = S.bridge_of(state)
        called, wrong = run("tool", "browser_x", '{"a": 1}'), run("tool", "bad")
        second = run("serve", "--mcp", str(file))
        with socket.create_connection(("127.0.0.1", bridge["port"]), timeout=10) as stranger:
            stranger.sendall(b'{"key": "0", "method": "tools/call", "params": {"name": "browser_x"}}\n')
            refused = stranger.recv(100)
        stopped = run("stop")
        serving.join(20)
        after = run("stop")
    text = out.getvalue()
    return (early == 1 and "start serve in the background first" in text and called == 0 and '"arguments": {"a": 1}' in text and wrong == 1
            and second == 1 and "A server runs for" in text and refused == b"" and len(bridge["key"]) == 32 and stopped == 0
            and not serving.is_alive() and after == 1 and not (state / S.BRIDGE_FILE).exists())


@check("scholar_page", "of a page of results only those with the work's title count, each with its own copies and versions; a longer title counts "
                       "when no result has the title itself")
def _(folder):
    found = S.results_of(S.nodes_of(RESULTS), SCHOLAR)
    mine = S.results_for("Reviews That Teach", found)
    longer = S.results_for("Reviews That Teach", found[:1])
    return ([r["title"] for r in found] == ["Reviews that teach: How changes are read", "Reviews that teach 1"]
            and [(r["copies"], r["versions"]) for r in mine] == [(["https://author.example/reviews.pdf"],
                                                                "https://scholar.google.com/scholar?cluster=7&hl=en")]
            and len(longer) == 1 and S.results_for("Defects Nobody Reports", found) == [])


@check("titles", "a title is the same with a footnote's digit on either side, a tag before it or its end cut off, and another one is not")
def _(folder):
    long = "Reviews that teach new developers to read changes well"
    return ([S.title_grade(long, shown) for shown in (long.upper() + "1", "[PDF][PDF] " + long, "Reviews that teach new developers to \u2026")]
            == [2, 2, 2] and S.title_grade(long + "1", long) == 2 and S.title_grade(long, "Reviews that \u2026") == 0
            and S.title_grade("Reviews: How they teach", "Reviews") == 1 and S.title_grade(long, "Defects nobody reports") == 0
            and S.title_grade("", "") == 0)


@check("own_controls", "a page's own control for its file is pressed first; what leads to other papers, citations or supplements never is")
def _(folder):
    at = "https://journal.example/reviews"
    shown = controls("link View PDF next -> /a", "link View PDF next -> /b", "link View PDF next -> /c", "button Download citation",
                     "link Supplementary PDF -> /s.pdf", "link Reviews, final version -> /files/1/reviews.pdf", "button Download",
                     "button Open PDF in Browser", "link PDF (1.2 MB) -> https://files.example/r", "link Mail -> mailto:a@b.example", "link Top -> #top",
                     "button View/Open")
    found = S.controls_of(S.nodes_of(shown), at)
    return ([c["name"] for c in found] == ["Open PDF in Browser", "PDF (1.2 MB)", "Download", "View/Open", "Reviews, final version"]
            and [c["address"] for c in found][1] == "https://files.example/r" and found[4]["address"] == "https://journal.example/files/1/reviews.pdf")


@check("kinds_of_page", "a check, a refusal, a missing page and a site that failed are told apart by what real pages show and by their HTTP status, "
                        "and a long page about robots is a page")
def _(folder):
    page = lambda status=200, title="Reviews That Teach", text="Read it here.", at=JOURNAL, captcha=False: S.kind_of(
        {"at": at, "status": status, "title": title, "text": text, "captcha": captcha})
    lost = S.note_of({"at": ERROR, "title": "journal.example", "text": "This site can't be reached. ERR_CONNECTION_RESET", "status": 0})
    return (lost == "the page did not load, ERR_CONNECTION_RESET" and [page(403, "Just a moment..."), page(403, "journal.example", "", captcha=True), page(429, "Sorry", at="https://www.google.com/sorry/index?q=x"),
             page(200, "Security check", "Verify you are human")] == [("check", "captcha")] * 4
            and page(403, "Attention Required! | Cloudflare", "Sorry, you have been blocked") == ("refused", "http-403")
            and [page(code)[1] for code in (401, 403, 429)] == ["sign-in", "http-403", "http-429"]
            and page(403, text="We noticed unusual activity") == page(200, text="We noticed unusual activity") == ("refused", "unusual-traffic")
            and [page(code)[0] for code in (500, 502, 503, 522)] + [page(0, at=ERROR)[0]] == ["failed"] * 5
            and page(503, "Just a moment...")[0] == "check" and [page(404)[0], page(410)[0]] == ["nothing", "nothing"]
            and page() == page(200, "Are you a robot? How people answer", "Are you a robot is a question. " * 200) == ("page", ""))


@check("sign_in_pages", "a page that asks to sign in stops its service, also with HTTP 200, by its title or by its address with a password field; an "
                        "article is a page, whatever its header offers")
def _(folder):
    page = lambda title, at=JOURNAL, password=False, text="Email Password", status=200: S.kind_of(
        {"at": at, "status": status, "title": title, "text": text, "captcha": False, "password": password})
    login, stop = "https://id.journal.example/as/authorization.oauth2?x=1", ("refused", "sign-in")
    site = {JOURNAL: {"title": "Sign in | Journal", "text": "Email Password"}, "https://journal.example/defects": {"pdf": DEFECTS}}
    room = Room(folder, site, reviews(JOURNAL), defects("https://journal.example/defects"))
    room.get()
    return ([page(title) for title in ("Sign in", "Log in to Journal Online", "Journal - Login", "Journal: Please log in", "Sign in or register")] == [stop] * 5
            and page("Welcome", login, True) == page("Welcome", "https://journal.example/login", True) == stop
            and [page(*one)[0] for one in (("Reviews That Teach", JOURNAL, True), ("Welcome", login), ("Logging in Tropical Forests",),
                                           ("Sign in", JOURNAL, True, "The full text. " * 300))] == ["page"] * 4
            and room.outcomes()[0] == (JOURNAL, "refused") and room.work()["requests"][0]["sign"] == "sign-in"
            and "https://journal.example/defects" not in room.window.opened)


@check("files_taken", "a PDF that the tab shows, one behind the page's own button in another tab, and a download that Chrome keeps elsewhere are all "
                      "saved, each with the address it came from")
def _(folder):
    site = {JOURNAL: {"title": "Reviews", "snapshot": controls("button Download PDF"), "press": {"c1": "https://journal.example/r.pdf"}, "new": True},
            "https://journal.example/r.pdf": {"pdf": GOOD}, OTHER: {"attach": DEFECTS}}
    room = Room(folder, site, reviews(JOURNAL), defects(OTHER))
    code = room.get()
    kept = [json.loads(f.read_text(encoding="utf-8")) for f in room.store.rglob("*.study.json")]
    sources = sorted(f["source"] for record in kept for f in record["files"] if "downloaded from" in f["source"])
    return (code == 0 and [room.work(n)["state"] for n in (1, 2)] == ["saved", "saved"] and room.window.pressed == ["Download PDF"]
            and OTHER in sources[1] and "journal.example/r.pdf" in sources[0]
            and sorted(f.name for f in room.window.downloads.iterdir()) == ["defects.pdf", "r.pdf"] and not list(room.window.chrome.iterdir()))


@check("search_path", "without a known copy the exact title is searched; the copy of another title is never opened, and the versions list is")
def _(folder):
    versions = "https://scholar.google.com/scholar?cluster=7&hl=en"
    listed = RESULTS.replace("https://author.example/reviews.pdf", "https://lab.example/papers/reviews.pdf")
    site = {SCHOLAR: {"title": "Google Scholar", "snapshot": RESULTS}, versions: {"title": "Google Scholar", "snapshot": listed},
            "https://author.example/reviews.pdf": {"title": "Gone", "status": 404}, "https://lab.example/papers/reviews.pdf": {"pdf": GOOD}}
    room = Room(folder, site, reviews())
    room.get()
    return (room.work()["state"] == "saved" and room.window.opened == [SCHOLAR, "https://author.example/reviews.pdf", versions,
                                                                      "https://lab.example/papers/reviews.pdf"]
            and room.work()["queries"][0]["query"] == '"Reviews That Teach"')


@check("core_asked", "an unattended run asks CORE for its copies, and no slower platform, before it leaves the search to the agent")
def _(folder):
    core = "https://repository.example/reviews.pdf"
    room = Room(folder, {SCHOLAR: {"title": "Google Scholar"}, core: {"pdf": GOOD}}, reviews())
    with mock.patch.object(fetch, "core_sources", return_value=([], [("CORE", core)])), mock.patch.object(fetch, "openaire_sources") as slow:
        room.get()
    return room.work()["state"] == "saved" and room.window.opened == [SCHOLAR, core] and not slow.called


@check("unused_not_named", "a copy that a search shows on a site that is never used is neither counted, named nor opened")
def _(folder):
    never = "https://www." + fetch.UNUSED_SITES[0] + "/publication/1.pdf"
    page = {"title": "Google Scholar", "snapshot": RESULTS.replace("https://author.example/reviews.pdf", never)}
    room = Room(folder, {SCHOLAR: page}, reviews())
    room.get()
    searched = room.said("work 1: answered, 1 results with this title")
    return len(searched) == 1 and searched[0].endswith("0 copies") and fetch.UNUSED_SITES[0] not in "\n".join(room.lines) \
        and not any(fetch.UNUSED_SITES[0] in address for address in room.window.opened)


@check("saved_later", "a file that came while OpenAlex was limited is saved by a later run by itself, and no page is opened for it again")
def _(folder):
    copy = "https://author.example/reviews.pdf"
    room = Room(folder, {SCHOLAR: {"title": "Google Scholar", "snapshot": RESULTS}, copy: {"pdf": GOOD}}, reviews())
    room.registry = True
    with fetch.services(room.store) as entries:
        fetch.service_entry(entries, "openalex.org")["limited"] = {"when": "today", "code": 429, "until": time.time() + 40000, "seconds": 40000}
    room.get()
    state, opened, waits = room.work()["state"], list(room.window.opened), room.said("WAIT: work 1")
    room.moved += 40001
    room.get()
    return (state == "found" and opened[-1] == copy and len(waits) == 1 and "reviews.pdf" in waits[0] and "openalex.org limits" in waits[0]
            and room.work()["state"] == "saved" and room.window.opened == opened)


@check("search_not_read", "a page that comes instead of the results, such as one that asks for consent, does not count as the search")
def _(folder):
    room = Room(folder, {SCHOLAR: {"title": "x"}}, reviews())
    room.window.go = lambda address: room.window.open_tabs.__setitem__(room.window.front, "https://consent.google.com/m") or ""
    room.window.site["https://consent.google.com/m"] = {"title": "Before you continue"}
    room.get()
    return room.outcomes() == [(SCHOLAR, "failed")] and len(room.said("LOOK YOURSELF: work 1")) == 1


@check("check_for_the_owner", "a check that stays on is put to the owner once, in one line; other works go on in another tab; once it is passed the "
                              "script takes over by itself, and leaves a file that the owner downloaded meanwhile where it is")
def _(folder):
    room = Room(folder, {JOURNAL: CHECK, OTHER: {"pdf": DEFECTS}, SCHOLAR: {"title": "Google Scholar"}}, reviews(JOURNAL), defects(OTHER))
    seen = {}

    def owner(room):   # passes the check a while after the other work was saved
        if room.work(2)["state"] == "saved" and "since" not in seen:
            seen.update(since=room.moved, tab=room.window.open_tabs[0], front=room.window.front, work=room.work()["state"])
            (room.window.chrome / "own.pdf").write_bytes(DEFECTS)
            os.utime(room.window.chrome / "own.pdf", (time.time(), time.time()))
        if "since" in seen and room.moved > seen["since"] + 60:
            room.window.site[JOURNAL] = {"pdf": GOOD, "title": ""}
    room.on_sleep = owner
    code = room.get(None)
    asked = room.said("ASK THE OWNER")
    entry = fetch.read_services(room.store)["journal.example"]
    return (code == 0 and len(asked) == 1 and "journal.example" in asked[0] and "Reviews That Teach" in asked[0]
            and seen["tab"] == JOURNAL and seen["front"] == 0 and seen["work"] == "searching"
            and sorted(room.window.opened) == sorted([JOURNAL, OTHER, SCHOLAR]) and (room.window.chrome / "own.pdf").is_file()
            and [room.work(n)["state"] for n in (1, 2)] == ["saved", "saved"] and entry["refused"] is None
            and room.outcomes() == [(JOURNAL, "downloaded"), (SCHOLAR, "answered")])


@check("check_not_needed", "a check whose work got its copy elsewhere holds nothing up and is taken back, unless another work needs that service")
def _(folder):
    listed = {"title": "Google Scholar", "snapshot": RESULTS}
    site = {JOURNAL: CHECK, SCHOLAR: listed, "https://author.example/reviews.pdf": {"pdf": GOOD}}
    room = Room(folder / "one", site, reviews(JOURNAL))
    alone = room.get(None)
    second = support.openalex(4000000002, "Defects Nobody Reports", ["Cleo Vance"], "2008-03-01", "10.5555/defects", ("https://journal.example/defects",))
    both = Room(folder / "two", {**site, SCHOLAR.replace("Reviews+That+Teach", "Defects+Nobody+Reports"): {"title": "Google Scholar"}},
                reviews(JOURNAL), second)
    needed = both.get(30)
    both.window.site.update({JOURNAL: {"title": "Reviews"}, "https://journal.example/defects": {"pdf": DEFECTS}})
    after = both.get(30)
    # Two such checks: the tab of the second one stays behind the first one's.
    other = {"title": "Google Scholar", "snapshot": RESULTS.replace("Reviews that teach", "Defects nobody reports").replace(
        "https://author.example/reviews.pdf", OTHER)}
    pair = Room(folder / "three", {**site, SCHOLAR.replace("Reviews+That+Teach", "Defects+Nobody+Reports"): other, OTHER: {"pdf": DEFECTS},
                                   LIBRARY: CHECK}, reviews(JOURNAL), {**second, "locations": [{"is_oa": True, "landing_page_url": LIBRARY}],
                                                                       "best_oa_location": None})
    ended = pair.get(None)
    return (ended == 0 and len(pair.said("ASK THE OWNER")) == 2 and [pair.work(n)["state"] for n in (1, 2)] == ["saved", "saved"] and alone == 0 and room.work()["state"] == "saved" and len(room.said("work 1 has its outcome from elsewhere")) == 1
            and needed == 3 and not both.said("work 1 has its outcome from elsewhere") and after == 0 and both.work(2)["state"] == "saved"
            and both.outcomes()[0] == (JOURNAL, "answered"))


@check("check_tab_closed", "a check whose tab was closed counts as not passed, whatever file came meanwhile: its service stays stopped, the file stays "
                           "where it is, and the script names it")
def _(folder):
    seen = []
    for name, data in (("notes.txt", b"mine"), ("reviews.pdf", GOOD), ("", b"")):
        place = folder / (name or "none")
        place.mkdir()
        room = Room(place, {JOURNAL: CHECK, SCHOLAR: {"title": "Google Scholar"}}, reviews(JOURNAL))

        def owner(room, name=name, data=data, done=[]):
            if room.said("ASK THE OWNER") or len(room.window.open_tabs) > 1 and room.moved > 60 and not room.window.site.get("closed"):
                room.window.site["closed"] = {}
                room.window.open_tabs, room.window.front = ["about:blank"], 0
                if name:
                    (room.window.chrome / name).write_bytes(data)
                    os.utime(room.window.chrome / name, (time.time(), time.time()))
        room.on_sleep = owner
        room.get(200)
        closed, entry = room.said("the tab with the check of work 1 is closed"), fetch.read_services(room.store)["journal.example"]
        seen.append((len(closed), bool(entry["refused"]), room.work()["state"], room.outcomes()[0], not name or (room.window.chrome / name).is_file(),
                     name in closed[0] if closed else None, bool(closed) and "when it is the study" in closed[0]))
    return seen == [(1, True, "searching", (JOURNAL, "refused"), True, True, bool(name)) for name in ("notes.txt", "reviews.pdf", "")]


@check("other_tab_of_the_site", "when the tab of a check is closed, another tab of its site is not taken for it, also not in a later run and after a new tab was "
                                "opened; while a check whose page changed in its own tab is taken over")
def _(folder):
    older, seen = "https://journal.example/older", []
    for number, (closed, run, tabs) in enumerate(((True, "same", 0), (True, "later", 0), (True, "later", 1), (False, "same", 0), (False, "later", 1))):
        place = folder / str(number)
        place.mkdir()
        room = Room(place, {JOURNAL: CHECK, older: {"title": "An older article"}, SCHOLAR: {"title": "Google Scholar"},
                            "https://journal.example/article": {"pdf": GOOD}}, reviews(JOURNAL))
        room.window.open_tabs = [older, "about:blank"]
        room.window.front = 1
        room.get()

        def owner(room, closed=closed, tabs=tabs) -> None:
            window = room.window
            if JOURNAL in window.open_tabs:
                at = window.open_tabs.index(JOURNAL)
                if closed:
                    del window.open_tabs[at]
                    window.front = window.open_tabs.index(older)
                else:
                    window.open_tabs[at], window.front = "https://journal.example/article", at
                window.open_tabs += ["about:blank"] * tabs
        if run == "later":
            owner(room)
            room.later()
        else:
            room.on_sleep = owner
            room.get(60)
        entry = fetch.read_services(room.store)["journal.example"]
        seen.append((bool(entry["refused"]), len(room.said("the tab with the check of work 1 is closed")), room.outcomes()[0][1],
                     room.work()["state"], "tabs" in room.work()["requests"][0]))
    return seen == [(True, 1, "refused", "searching", True)] * 3 + [(False, 0, "downloaded", "saved", False)] * 2


@check("tab_told_apart", "the tab of a check is known by its place and its address among all tabs, also when others are closed or opened; when they do not "
                         "tell it from another tab, none is taken for it")
def _(folder):
    site = "https://journal.example/"
    seen = []
    for at, before, looks in ((1, "cc", ["cc"]), (1, "cc", ["c"]), (0, "cb", ["d"]), (0, "cb", ["bd"]), (0, "cb", ["db", "eb"]), (1, "bc", ["c", "d"]),
                              (0, "cb", ["bc"]), (0, "cb", ["xb"])):
        tabs = lambda names, front=0: [{"index": n, "current": n == front, "address": ("https://other.example/" if name == "x" else site) + name}
                                       for n, name in enumerate(names)]
        window = mock.Mock()
        session = S.Session(window, folder / "queue.json")
        window.tabs = lambda: tabs(before, at)
        made, found = {"key": "k", "address": site + "c", "at": site + "c", "tabs": session.place_in()}, []
        for names in looks:
            window.tabs = lambda: tabs(names)
            tab = session.tab_of({"made": made})
            found.append(tab and tab["index"])
        seen.append(found)
    return seen == [[1], [None], [None], [None], [0, 0], [0, 0], [1], [None]]


@check("other_refusal_stays", "a check that was passed while an older refusal still stops its service is told, and nothing of its page is used until the owner "
                              "allows that one; then its address is opened again")
def _(folder):
    room = Room(folder, {JOURNAL: CHECK, SCHOLAR: {"title": "Google Scholar"}}, reviews(JOURNAL))
    real = S.study_queue.outcome

    def overtaken(queue, work, number, result, *rest, **more):
        if result == "refused" and "journal.example" not in fetch.read_services(room.store).get("journal.example", {}).get("refusals", []):
            with contextlib.suppress(StopIteration):
                next(iter_once)
                fetch.keep_refusal(room.store, "journal.example", "http-403", "another queue", "older")
        real(queue, work, number, result, *rest, **more)
    iter_once = iter([1])
    with mock.patch.object(S.study_queue, "outcome", overtaken):
        first = room.get(20)
    room.window.site[JOURNAL] = {"pdf": GOOD}
    room.get(20)
    told, state, refused = room.said("work 1: the check was passed, but"), room.work()["state"], fetch.read_services(room.store)["journal.example"]["refused"]
    reads = room.window.reads
    room.allow("journal.example", "older")
    room.later()
    return (first == 3 and len(told) == 1 and "refusal older" in told[0] and state == "searching" and refused["id"] == "older" and reads == 0
            and room.work()["state"] == "saved" and room.window.opened.count(JOURNAL) == 2)


@check("led_to_a_stopped_service", "nothing is pressed on, or saved from, a page that a redirect or a control led to at a stopped service; its address waits "
                                   "for the owner like any other there, and is opened once the owner allowed it")
def _(folder):
    seen, there = [], "https://library.example/reviews.pdf"
    page = {"title": "Reviews", "snapshot": controls("link Download PDF -> /reviews.pdf"), "press": {"c1": there}}
    for name, site in (("file", {JOURNAL: {"to": there}, there: {"pdf": GOOD}}), ("page", {JOURNAL: {"to": LIBRARY}, LIBRARY: page, there: {"pdf": GOOD}}),
                       ("pressed", {JOURNAL: {"title": "Reviews", "snapshot": controls("button Download PDF"), "press": {"c1": there}}, there: {"pdf": GOOD}}),
                       ("led on", {JOURNAL: {"title": "Reviews", "snapshot": controls("button Download PDF"), "press": {"c1": LIBRARY}}, LIBRARY: page,
                                   there: {"pdf": GOOD}})):
        place = folder / name
        place.mkdir()
        room = Room(place, dict(site, **{SCHOLAR: {"title": "Google Scholar"}}), reviews(JOURNAL))
        fetch.keep_refusal(room.store, "library.example", "http-403", "another queue", "older")
        room.get()
        before = (room.work()["state"], len(room.work()["offers"]), room.outcomes()[0], len(room.window.pressed),
                  "is stopped, so nothing" in room.work()["requests"][0]["note"], room.window.reads + room.window.links)
        room.allow("library.example", "older")
        room.later()
        seen.append((before, room.work()["state"], room.window.opened.count(JOURNAL)))
    return seen == [(("searching", 0, (JOURNAL, "nothing"), pressed, True, 0), "saved", 1) for pressed in (0, 0, 1, 1)]


@check("download_from_elsewhere", "a download that a redirect led to another service counts as that service's, as Chrome keeps it: that service gets the pause, and "
                                  "when it is stopped the file is not used and its address waits; one of the asked service keeps its address")
def _(folder):
    seen, there = [], "https://library.example/files/reviews.pdf"
    for name, origin, stop in (("stopped", there, True), ("free", there, False), ("same", "https://journal.example/x.pdf?key=1", True), ("unknown", "", True)):
        place = folder / name
        place.mkdir()
        room = Room(place, {JOURNAL: {"attach": GOOD}, SCHOLAR: {"title": "Google Scholar"}, there: {"pdf": GOOD}}, reviews(JOURNAL))
        if stop:
            fetch.keep_refusal(room.store, "library.example", "http-403", "another queue", "older")
        with mock.patch.object(S, "came_from", lambda file, origin=origin: origin if Path(file).parent == room.window.chrome else ""):
            room.get()
        work, asked = room.work(), fetch.read_services(room.store).get("library.example", {}).get("asked") or 0
        source = json.loads(next(room.store.rglob("*.study.json")).read_text(encoding="utf-8"))["files"][0]["source"] if work["state"] == "saved" else ""
        seen.append((work["state"], room.outcomes()[0][1], [c["address"] for c in work["candidates"] if c["address"] == there], asked > 0,
                     len(list(room.window.downloads.glob("*"))), next((a for a in (JOURNAL, there) if a in source), "")))
    return seen == [("searching", "nothing", [there], True, 1, ""), ("saved", "downloaded", [], True, 1, there),
                    ("saved", "downloaded", [], False, 1, JOURNAL), ("saved", "downloaded", [], False, 1, JOURNAL)]


@check("origin_kept_by_chrome", "the address that Chrome keeps beside a downloaded file on Windows is read, and a file without one, or with another word there, has none")
def _(folder):
    if os.name != "nt":
        return None
    found = []
    for number, text in enumerate(("[ZoneTransfer]\r\nZoneId=3\r\nReferrerUrl=https://a.example/\r\nHostUrl=https://b.example/x.pdf?key=1\r\n",
                                   "[ZoneTransfer]\nZoneId=3\nHostUrl=about:internet\n", "", None)):
        file = folder / "{0}.pdf".format(number)
        file.write_bytes(GOOD)
        if text is not None:
            try:
                with open("{0}:Zone.Identifier".format(file), "w", encoding="utf-8", newline="") as kept:
                    kept.write(text)
            except OSError:   # such as exFAT
                return None
        found.append(S.came_from(file))
    return found == ["https://b.example/x.pdf?key=1", "", "", ""] and S.came_from(folder / "missing.pdf") == ""


@check("second_fetch_refused", "when a site shows a PDF and answers HTTP 403 or 429 to the page's own fetch of it, that is a refusal, unless the page's link still "
                               "brings the file")
def _(folder):
    seen = []
    for number, (status, once) in enumerate(((403, False), (429, False), (503, False), (403, True))):
        place = folder / str(number)
        place.mkdir()
        room = Room(place, {JOURNAL: {"pdf": GOOD, "once": once, "reread": status}, SCHOLAR: {"title": "Google Scholar"}}, reviews(JOURNAL))
        room.get()
        made, stop = room.work()["requests"][0], fetch.read_services(room.store)["journal.example"].get("refused")
        seen.append((made["outcome"], made.get("sign"), bool(stop), room.window.links))
    return seen == [("refused", "http-403", True, 1), ("refused", "http-429", True, 1), ("failed", None, False, 1), ("downloaded", None, False, 1)]


@check("interrupted_save", "a save that a stop interrupted is made again by the next run, with the version that was given for it, and no page is opened again")
def _(folder):
    room = Room(folder, {JOURNAL: {"pdf": GOOD}}, reviews(JOURNAL))
    with contextlib.suppress(KeyboardInterrupt), mock.patch.object(fetch, "save_study", side_effect=KeyboardInterrupt):
        room.get()
    data = json.loads(room.file.read_text(encoding="utf-8"))
    saving = data["works"][0]["offers"][-1]["outcome"]
    data["works"][0]["offers"][-1]["told"] = {"version": "accepted manuscript"}
    room.file.write_text(json.dumps(data), encoding="utf-8")
    room.later()
    work = room.work()
    return (saving, [offer["outcome"] for offer in work["offers"]], work["state"], work["file"]["version"], room.window.opened) == (
        "saving", ["interrupted", "saved"], "saved", "accepted manuscript", [JOURNAL])


@check("viewer_left_alone", "no control is pressed by itself in the tab of a PDF that could not be saved")
def _(folder):
    room = Room(folder, {JOURNAL: {"pdf": GOOD, "once": False, "snapshot": controls("button Download")},
                         LIBRARY: {"title": "Reviews", "snapshot": controls("button Download PDF"), "press": {"c1": OTHER}},
                         OTHER: {"pdf": GOOD, "once": False, "snapshot": controls("button Download")}}, reviews(JOURNAL, LIBRARY))
    room.get()
    return (room.window.pressed == ["Download PDF"] and [outcome for _, outcome in room.outcomes()[:2]] == ["failed", "failed"]
            and "not give it out a second time" in room.work()["requests"][0]["note"])


@check("stopped_before_the_offer", "a file that came before the run was stopped is offered by the next run, and its page is not opened again, also when "
                                   "the stop came while the outcome of its request was recorded")
def _(folder):
    seen = []
    for number, (holder, name) in enumerate(((S.Session, "save"), (S.study_queue, "choose"), (S.study_queue, "offer"), (fetch, "turn_ended"))):
        place = folder / str(number)
        place.mkdir()
        room = Room(place, {JOURNAL: {"pdf": GOOD}}, reviews(JOURNAL))
        with contextlib.suppress(KeyboardInterrupt), mock.patch.object(holder, name, side_effect=KeyboardInterrupt):
            room.get()
        between = (room.work()["state"], len(room.work()["offers"]))
        with room.clock():
            S.study_queue.main(["next", "--queue", str(room.file)])
        named = any(line.startswith("NEXT: offer ") and "reviews" in line for line in room.lines)
        room.later()
        seen.append((between[1], named, room.work()["state"], room.window.opened))
    return seen == [(0, True, "saved", [JOURNAL])] * 4


@check("stopped_outcome_ended", "a stop while the outcome of a download is recorded holds up no work: its request gets the outcome, its site the pause "
                                "that was drawn before the stop, and only when the file is gone is the page opened again")
def _(folder):
    seen, led = [], "https://library.example/reviews.pdf"
    for name in ("there", "gone", "led", "sent"):   # led: to a page elsewhere, which shows the file; sent: the file comes from elsewhere at once
        place = folder / name
        place.mkdir()
        page = {"led": {"to": led}, "sent": {"attach": GOOD}}.get(name, {"pdf": GOOD})
        room = Room(place, {JOURNAL: page, led: {"pdf": GOOD}, OTHER: {"pdf": DEFECTS}}, reviews(JOURNAL), defects(OTHER))
        with contextlib.suppress(KeyboardInterrupt), mock.patch.object(fetch, "turn_ended", side_effect=KeyboardInterrupt), mock.patch.object(
                S, "came_from", lambda file, name=name: led if name == "sent" else ""):
            room.get()
        made = room.work()["requests"][0]
        first, (service, (came, free)), held = made["outcome"], list(made["ended"].items())[-1], Path(made["file"])
        if name == "gone":
            held.unlink()
        with room.clock():
            S.study_queue.main(["status", "--queue", str(room.file)])
        entries, ended = fetch.read_services(room.store), room.work()["requests"][0]["outcome"]
        told = entries[service]["asked"] == came and entries[service]["next_at"] >= free
        room.later()
        seen.append((first, service, ended, told, any(entry.get("held") for entry in entries.values()),
                     [room.work(n)["state"] for n in (1, 2)], room.window.opened.count(JOURNAL)))
    return seen == [(None, service, ended, True, False, ["saved"] * 2, times) for service, ended, times in (
        ("journal.example", "downloaded", 1), ("journal.example", "stopped", 2), ("library.example", "downloaded", 1), ("library.example", "downloaded", 1))]


@check("limited_site_holds_up_nobody", "while a site that named a wait is not to be asked, the other works go on, and its own page follows after the wait")
def _(folder):
    room, seen = Room(folder, {JOURNAL: {"pdf": GOOD}, OTHER: {"pdf": DEFECTS}}, reviews(JOURNAL), defects(OTHER)), {}
    with fetch.services(room.store) as entries:
        fetch.service_entry(entries, "journal.example")["limited"] = {"when": "", "code": 429, "until": time.time() + 600, "seconds": 600.0}

    def watched(room):
        if room.work(2)["state"] == "saved":
            seen.setdefault("other", room.moved)
    room.on_sleep = watched
    room.get()
    fetch._paused.clear()
    return room.window.opened == [OTHER, JOURNAL] and seen["other"] < 100 and room.moved > 590 and [room.work(n)["state"] for n in (1, 2)] == ["saved"] * 2


@check("check_by_itself", "a check that passes by itself within ten seconds costs the owner nothing")
def _(folder):
    room = Room(folder, {JOURNAL: CHECK}, reviews(JOURNAL))
    since = {}

    def passes(room):
        if room.window.opened:
            if room.moved - since.setdefault("at", room.moved) >= 5:
                room.window.site[JOURNAL] = {"pdf": GOOD}
    room.on_sleep = passes
    room.get()
    return room.work()["state"] == "saved" and not room.said("ASK THE OWNER") and "journal.example" in fetch.read_services(room.store)


@check("check_not_passed", "after the given time a check that is still on ends the run with its own exit code, and a later run takes it up again")
def _(folder):
    room = Room(folder, {JOURNAL: CHECK}, reviews(JOURNAL))
    room.window.site[SCHOLAR] = {"title": "Google Scholar"}
    first = room.get(20)
    room.window.site[JOURNAL] = {"pdf": GOOD}
    second = room.get(20)
    return first == 3 and second == 0 and room.work()["state"] == "saved" and room.window.opened == [JOURNAL, SCHOLAR]


@check("automation_seen", "in a browser that says it is automated nothing is opened and no request is spent")
def _(folder):
    room = Room(folder, {JOURNAL: {"pdf": GOOD}}, reviews(JOURNAL))
    room.window.driven = True
    try:
        room.get()
        told = ""
    except S.BrowserError as err:
        told = str(err)
    return "navigator.webdriver is true" in told and not room.window.opened and not room.work()["requests"]


def status(host: str, words: str) -> dict:
    """The status site's page about a host, which first says that it is still checking."""
    return {S.fetch.STATUS_SITE.format(host): [{"text": "Checking server."}, {"text": words}]}


UP, DOWN = "It's just you. journal.example is up.", "It's not just you! journal.example is down."
BROKEN = {"title": "503 Backend is unhealthy", "status": 503}


@check("second_try", "a site that fails while the status site reports no problem is opened once more, at least 15 seconds later and before the work "
                     "looks elsewhere, and the file that comes then is saved without a word to the owner")
def _(folder):
    seen = []
    for number, (first, words) in enumerate(((BROKEN, UP), ({"dead": True}, "No, we are not detecting any problems with journal.example right now."))):
        room = Room(folder / str(number), {JOURNAL: first, **status("journal.example", words)}, reviews(JOURNAL))
        opened = room.window.go
        room.pace("journal.example", 1)   # the owner's interval is shorter than the wait for a second try

        def go(address: str, room=room, opened=opened) -> str:
            if address == JOURNAL and room.window.opened.count(JOURNAL) == 2:
                room.window.site[JOURNAL] = {"pdf": GOOD}
            return opened(address)
        room.window.go = go
        room.get()
        when = [S.study_queue.seconds_of(made["when"]) for made in room.work()["requests"] if made["address"] == JOURNAL]
        seen.append(room.outcomes() == [(JOURNAL, "failed"), (JOURNAL, "downloaded")]
                    and room.work()["state"] == "saved" and when[1] - when[0] >= fetch.TRY_AGAIN and not room.said("TELL THE OWNER")
                    and room.window.opened.count(fetch.STATUS_SITE.format("journal.example")) == 1)
    return seen == [True, True]


@check("failed_search_goes_on", "a search that fails twice or shows no results leaves the other sources in the same run: CORE is asked, its copy is "
                                "taken, and an address that failed does not hide the next one")
def _(folder):
    core, seen = "https://repository.example/reviews.pdf", []
    for number, search in enumerate((BROKEN, {"title": "Before you continue", "status": 200, "text": "Accept cookies"})):
        room = Room(folder / str(number), {SCHOLAR: search, core: {"pdf": GOOD}, **status("scholar.google.com", "It's just you.")}, reviews())
        if number:
            room.window.site["https://consent.google.com/m"], opened = search, room.window.go
            room.window.go = lambda address, room=room, opened=opened: opened("https://consent.google.com/m" if address == SCHOLAR else address)
        with mock.patch.object(fetch, "core_sources", return_value=([], [("CORE", core)])):
            room.get()
        seen.append(room.work()["state"] == "saved" and room.window.opened[-1] == core and {result for address, result in room.outcomes()
                                                                                           if address == SCHOLAR} == {"failed"})
    room = Room(folder / "later", {JOURNAL: BROKEN, OTHER: BROKEN, SCHOLAR: {"title": "Google Scholar"}}, reviews(JOURNAL, OTHER))
    with mock.patch.object(fetch, "core_sources", return_value=([], [])):
        room.get()
        room.window.site[OTHER] = {"pdf": GOOD}
        room.later()
    return seen == [True, True] and room.work()["state"] == "saved"


@check("others_meanwhile", "while a second try is not due, the other works go on, and a search that failed is asked again with its words")
def _(folder):
    room = Room(folder, {JOURNAL: BROKEN, OTHER: {"pdf": DEFECTS}, SCHOLAR: BROKEN, **status("journal.example", UP)}, reviews(JOURNAL), defects(OTHER))
    room.get()
    opened = [address for address in room.window.opened if address in (JOURNAL, OTHER, SCHOLAR)]
    searches = [made["query"] for made in room.work()["requests"] if made["address"] == SCHOLAR]
    return opened == [JOURNAL, OTHER, JOURNAL, SCHOLAR, SCHOLAR] and len(searches) == 2 and searches[0] == searches[1] != ""


@check("due_goes_first", "a second try that is due goes before the pages of other works that still wait for their site")
def _(folder):
    pages = ("https://other.example/a", "https://other.example/b")
    second = support.openalex(4000000003, "Defects Nobody Reports", ["Cleo Vance"], "2008-03-01", "10.5555/defects", pages)
    room = Room(folder, {JOURNAL: BROKEN, **status("journal.example", UP)}, reviews(JOURNAL), second)
    room.pace("journal.example", 1)
    room.pace("other.example", 100)
    room.get()
    return [address for address in room.window.opened if address in (JOURNAL, *pages)] == [JOURNAL, pages[0], JOURNAL, pages[1]]


@check("failed_twice_told", "a second failure is told to the owner with what the status site says, once, and the address is left alone until a later run")
def _(folder):
    room = Room(folder, {JOURNAL: BROKEN, **status("journal.example", UP)}, reviews(JOURNAL))
    room.get()
    told, opened = room.said("TELL THE OWNER"), room.window.opened.count(JOURNAL)
    room.window.site[JOURNAL] = {"pdf": GOOD}
    room.later()
    return (len(told) == 1 and "journal.example failed twice" in told[0] and "reports no problem with it" in told[0] and "work 1" in told[0]
            and opened == 2 and room.work()["state"] == "saved" and not any(event["by"] == "owner" for event in room.work()["events"]))


@check("down_told", "a site that the status site calls down is told to the owner at once and gets no other request in the run, for any work; the works go "
                    "on elsewhere, and a later run asks it again")
def _(folder):
    second = support.openalex(4000000003, "Defects Nobody Reports", ["Cleo Vance"], "2008-03-01", "10.5555/defects", ("https://journal.example/defects", LIBRARY))
    room = Room(folder, {JOURNAL: BROKEN, LIBRARY: {"pdf": DEFECTS}, **status("journal.example", DOWN)}, reviews(JOURNAL), second)
    room.get()
    told, opened = room.said("TELL THE OWNER"), [a for a in room.window.opened if a.startswith("https://journal.example")]
    outcomes, held = room.outcomes(), [line for line in room.said("WAIT") + room.said("LOOK") if "work 1" in line]
    room.window.site[JOURNAL] = {"pdf": GOOD}
    room.later()
    return (len(told) == 1 and "journal.example is down" in told[0] and "says so too" in told[0] and opened == [JOURNAL]
            and (JOURNAL, "outage") in outcomes and room.work(2)["state"] == "saved" and "no other request in this run" in held[0]
            and room.work()["state"] == "saved" and fetch.read_services(room.store)["journal.example"]["refused"] is None)


@check("status_unknown", "without an answer of the status site the second try is made all the same, and the owner gets the address to look at; a human "
                         "check that waits in another tab stays there and in front")
def _(folder):
    room = Room(folder, {JOURNAL: CHECK, OTHER: BROKEN}, reviews(JOURNAL), defects(OTHER))
    room.get()
    told = room.said("TELL THE OWNER")
    return (len(told) == 1 and "https://downforeveryoneorjustme.com/other.example" in told[0] and room.window.opened.count(OTHER) == 2
            and room.window.open_tabs[room.window.front] == JOURNAL and fetch.STATUS_SITE.format("other.example") in room.window.opened)


@check("api_status", "the status site is asked about a platform's API too, also while this command has the window, and not for long while another one has it")
def _(folder):
    room = Room(folder, status("api.openalex.org", "It's not just you! api.openalex.org is down."), reviews(JOURNAL))
    with room.clock():
        room.window.open_tabs, room.session.busy = [JOURNAL], {"journal.example"}   # a human check waits there
        alone = fetch.site_status[0]("api.openalex.org")
        front = room.window.open_tabs[room.window.front]
        with room.window.turn():
            mine = fetch.site_status[0]("api.openalex.org")
        other = S.Browser(room.window.state, room.window.downloads)
        with other.turn():
            began = time.monotonic()
            with mock.patch.object(S, "CHECK_AGAIN", 0.2):
                busy = fetch.site_status[0]("api.openalex.org")
            waited = time.monotonic() - began
    return alone == mine == "down" and front == JOURNAL and busy == "" and waited < 5


@check("no_second_reading", "a PDF that the site refuses to its page's fetch is downloaded through a link of the page and saved; one that the site does "
                            "not give out again is recorded as failed, and the site is not asked again and again")
def _(folder):
    room = Room(folder, {JOURNAL: {"pdf": GOOD, "once": True}, OTHER: {"pdf": DEFECTS, "once": False}}, reviews(JOURNAL), defects(OTHER))
    room.get()
    with room.clock():
        reads, links = room.window.reads, room.window.links
        room.window.opened.clear()
        alone = room.session.visit(2, OTHER, attended=True)
        room.window.reads, room.window.links = reads, links
    return (room.work()["state"] == "saved" and [f.name for f in room.window.downloads.iterdir()] == ["from-the-link.pdf"]
            and room.outcomes(2)[0] == (OTHER, "failed") and "not give it out a second time" in room.work(2)["requests"][0]["note"]
            and room.window.reads == room.window.links == 2 and room.window.opened.count(OTHER) == 1 and not room.said("TELL THE OWNER")
            and alone == 0 and not room.said("LOOK: "))


@check("no_save_window", "in a Chrome that asks where to save each file nothing is opened and the owner is asked in chat; no button of a PDF's viewer is "
                         "pressed")
def _(folder):
    room = Room(folder, {JOURNAL: {"pdf": GOOD, "once": False, "snapshot": controls("button Download")}}, reviews(JOURNAL))
    profile = folder / "profile"
    (profile / "Default").mkdir(parents=True)
    settings = profile / "Default" / "Preferences"
    (room.window.state / S.BRIDGE_FILE).write_text(json.dumps({"profile": str(profile)}), encoding="utf-8")
    told = []
    for asks in (True, False):
        settings.write_text(json.dumps({"download": {"prompt_for_download": asks}}), encoding="utf-8")
        try:
            with mock.patch.object(S.Browser, "tabs", return_value=[]):
                S.Browser.connect(room.window)
            told.append("")
        except S.BrowserError as err:
            told.append(str(err))
    with room.clock():
        with room.session.queue() as queue:
            S.study_queue.start(queue, queue.work(1), None, "")
            S.study_queue.request(queue, queue.work(1), JOURNAL, "", "")
        room.window.go(JOURNAL)
        try:
            S.press_control(room.session, 1, "Download")
        except S.BrowserError as err:
            told.append(str(err))
    return ("Ask the owner in chat" in told[0] and told[1] == "" and "none is pressed" in told[2] and not room.window.pressed
            and not S.asks_where("") and not S.asks_where(str(folder / "none")))


@check("audit_told", "the line about a saved study is followed by what Audit Science lists about it")
def _(folder):
    room = Room(folder, {JOURNAL: {"pdf": GOOD}}, reviews(JOURNAL))
    with mock.patch.object(fetch.study_audit, "look_up", lambda ids, ask: {"result": "none listed"}):
        room.get()
    place = next(n for n, line in enumerate(room.lines) if line.startswith("SAVED: work 1"))
    return room.lines[place + 1].startswith("  Audit Science: no finding listed on audit.science, checked ")


@check("offered_once", "a file that the store cannot take is offered once, and what it lacked is said")
def _(folder):
    second = support.openalex(4000000003, "Reviews That Teach", AUTHORS, "2020-05-01", "10.5555/second", (LIBRARY,))
    room = Room(folder, {JOURNAL: {"pdf": GOOD}, LIBRARY: {"pdf": GOOD}}, reviews(JOURNAL), second)
    room.get()
    return len(room.said("NOT SAVED: work 2")) == 1 and len(room.work(2)["offers"]) == 1 and "--name" in room.said("LOOK YOURSELF: work 2")[0]


@check("doubt_for_the_owner", "a doubt is put to the owner with its number, and the file is saved by the next run after the yes")
def _(folder):
    doubtful = identity.sample_pdf("Teaching Through Code Review", "Ada Stone and Ben Ruiz", "2020", *FILLER)
    room = Room(folder, {JOURNAL: {"pdf": doubtful}}, reviews(JOURNAL))
    room.get()
    asked = room.said("THE OWNER DECIDES: work 1, question 1")
    with room.clock():
        S.study_queue.main(["decide", "--queue", str(room.file), "--work", "1", "--question", "1", "--words", "yes", "--then", "found"])
    room.get()
    return len(asked) == 1 and room.work()["state"] == "saved" and room.window.opened == [JOURNAL]


@check("copy_elsewhere", "a page's link to its file at another service becomes a request of its own")
def _(folder):
    shown = controls("link Download PDF -> https://files.example/reviews.pdf")
    room = Room(folder, {JOURNAL: {"title": "Reviews", "snapshot": shown}, "https://files.example/reviews.pdf": {"pdf": GOOD}}, reviews(JOURNAL))
    room.get()
    return room.work()["state"] == "saved" and room.outcomes() == [(JOURNAL, "answered"), ("https://files.example/reviews.pdf", "downloaded")] \
        and not room.window.pressed


@check("page_for_the_agent", "a page without a control that the script knows stays open for the agent, who presses the right one by its name; not "
                             "while another queue's refusal stops that service")
def _(folder):
    site = {JOURNAL: {"title": "Reviews", "snapshot": controls("button Continue to the text", "button Continue to the text", "button Read on"),
                      "press": {"c3": "https://journal.example/r.pdf"}}, "https://journal.example/r.pdf": {"pdf": GOOD}}
    room = Room(folder, site, reviews(JOURNAL))
    with room.clock():
        S.study_queue.main(["start", "--queue", str(room.file), "--work", "1"])
        code = room.session.visit(1, JOURNAL, attended=True)
        left = room.work()["requests"][0]["outcome"]
        try:
            S.press_control(room.session, 1, "Continue to the text")
            two = ""
        except S.BrowserError as err:
            two = str(err)
        fetch.keep_refusal(room.store, "journal.example", "http-403", "another queue", "older")
        try:
            S.press_control(room.session, 1, "Read on")
            stopped = ""
        except S.BrowserError as err:
            stopped = str(err)
        pressed = list(room.window.pressed)
    room.allow("journal.example", "older")
    with room.clock():
        S.press_control(room.session, 1, "Read on")
    return ("refusal older" in stopped and not pressed and code == 4 and left is None
            and "2 controls" in two and room.work()["state"] == "saved" and len(room.said("LOOK: work 1, request 1")) == 1)


@check("last_look", "right before a page is asked for the queue looks once more: after another queue's refusal it is not opened, and when its turn ran out "
                    "while the window was busy and another page had the site, it waits for a new one")
def _(folder):
    seen = []
    for name in ("refused", "late", "taken"):
        place = folder / name
        place.mkdir()
        room = Room(place, {JOURNAL: {"pdf": GOOD}, SCHOLAR: {"title": "Google Scholar"}}, reviews(JOURNAL))
        real, times = room.session.checks, []

        def checks(room=room, name=name, real=real):
            made = room.work()["requests"]
            if made and made[-1]["outcome"] is None and not times:   # after the queue gave its leave, before the page is opened
                times.append(room.moved)
                if name == "refused":
                    fetch.keep_refusal(room.store, "journal.example", "http-403", "another queue", "older")
                else:
                    room.moved += 400
                if name == "taken":
                    fetch.take_turn(room.store, "journal.example", 25, 50, hold="other")
            return real()
        room.session.checks = checks
        go = room.window.go
        room.window.go = lambda address, go=go: (times.append(room.moved) if address == JOURNAL else None, go(address))[1]
        room.get()
        seen.append((room.window.opened.count(JOURNAL), room.outcomes()[0][1], round(times[1] - times[0]) - 400 if len(times) > 1 else None))
    refused, late, taken = seen
    return refused == (0, "unopened", None) and late[:2] == taken[:2] == (1, "downloaded") and late[2] == 0 and taken[2] >= 25


@check("stopped_meanwhile", "when another queue meets a refusal while a page is open, no control of that page is pressed and its PDF is not fetched; its address "
                            "is asked again once the owner has allowed that refusal")
def _(folder):
    seen, landing = [], "https://journal.example/landing"
    for name, page in (("control", {"title": "Reviews", "snapshot": controls("button Download PDF"), "press": {"c1": "https://journal.example/r.pdf"}}),
                       ("declared", {"title": "Reviews", "declared": "/r.pdf"}), ("shown", {"pdf": GOOD}), ("moved", {"to": landing})):
        place = folder / name
        place.mkdir()
        room = Room(place, {JOURNAL: page, "https://journal.example/r.pdf": {"pdf": GOOD}, SCHOLAR: {"title": "Google Scholar"}, landing: {
            "title": "Reviews", "declared": "/r.pdf"}}, reviews(JOURNAL))
        go = room.window.go

        def opened(address, go=go, room=room):
            if address == JOURNAL and "journal.example" not in str(fetch.read_services(room.store).get("journal.example", {}).get("refusals")):
                if not fetch.read_services(room.store).get("journal.example", {}).get("refusals"):
                    fetch.keep_refusal(room.store, "journal.example", "http-403", "another queue", "older")
            return go(address)
        room.window.go = opened
        room.get()
        before = (room.outcomes()[0], len(room.window.pressed), room.window.reads, "https://journal.example/r.pdf" in room.window.opened,
                  landing in str(room.work()["candidates"]),
                  "asked for nothing more" in room.work()["requests"][0]["note"])
        room.allow("journal.example", "older")
        room.later()
        seen.append((before, room.work()["state"], room.window.opened.count(JOURNAL)))
    return seen == [(((JOURNAL, "failed"), 0, 0, False, False, True), "saved", 2)] * 4


@check("read_behind", "a check in a tab behind another one that is passed without a new title or address is seen where it is, and the tab in front stays "
                      "there until then; a tab that cannot be read there counts by its title and address as before")
def _(folder):
    seen = []
    for unreadable in (False, True):
        place = folder / str(unreadable)
        place.mkdir()
        quiet = dict(CHECK, title="Journal", text="Verify you are human")
        room = Room(place, {JOURNAL: quiet, LIBRARY: {"title": "Library", "text": "An article"}, SCHOLAR: {"title": "Google Scholar"}}, reviews(JOURNAL))
        room.window.unreadable = unreadable
        room.get()
        room.window.open_tabs.append(LIBRARY)
        room.window.front = len(room.window.open_tabs) - 1
        fronts, looks = [], []

        def owner(room, fronts=fronts, looks=looks):
            fronts.append(room.window.open_tabs[room.window.front])
            looks.append(1)
            if len(looks) == 3:
                room.window.site[JOURNAL] = {"title": "Journal", "snapshot": controls("button Download PDF"), "press": {"c1": "https://journal.example/r.pdf"}}
        room.window.site["https://journal.example/r.pdf"] = {"pdf": GOOD}
        room.on_sleep = owner
        code = room.get(40)
        seen.append((set(fronts[:3]), code, room.work()["state"]))
    window = Window(folder / "twins", {JOURNAL: {"title": "Journal", "text": "An article"}})
    window.open_tabs += [JOURNAL]
    alone = window.behind(window.tabs()[1])
    window.open_tabs += [JOURNAL]
    return seen == [({LIBRARY}, 0, "saved"), ({LIBRARY}, 3, "searching")] and alone["text"] == "An article" and window.behind(window.tabs()[1]) is None


@check("record_from_the_window", "record gives the queue the address that the window shows, also at another service than the one asked")
def _(folder):
    room = Room(folder, {JOURNAL: {"to": LIBRARY}, LIBRARY: {"title": "Reviews", "text": "Read here"}}, reviews(JOURNAL))
    with room.clock():
        S.study_queue.main(["start", "--queue", str(room.file), "--work", "1"])
        S.study_queue.main(["request", "--queue", str(room.file), "--work", "1", "--address", JOURNAL])
        room.window.go(JOURNAL)
    words = ["--queue", str(room.file), "--work", "1", "--request", "1", "--result", "refused", "--sign", "http-403", "--note", "denied"]
    with room.clock(), mock.patch.object(S, "Browser", lambda *_: room.window), mock.patch.object(S, "bridge_of", lambda state: {}):
        by_hand = S.study_queue.main(["outcome", *words, "--at", LIBRARY])
        open_still = room.work()["requests"][0]["outcome"]
        code = S.main(["record", "--state", str(folder), *words])
    stops = {name: bool(entry["refused"]) for name, entry in fetch.read_services(room.store).items()}
    return (by_hand == 1 and open_still is None and code == 0 and room.work()["requests"][0]["at"] == LIBRARY and stops["library.example"]
            and not stops["journal.example"])


@check("record_a_download", "record takes a file that came with the address that Chrome keeps beside it: another site that a redirect led to gets its pause, and the "
                            "file is offered from there; without one it counts for the site that was asked, and that is said")
def _(folder):
    seen, there = [], "https://library.example/files/reviews.pdf"
    for name, origin in (("known", there), ("unknown", "")):
        place = folder / name
        room = Room(place, {}, reviews(JOURNAL))
        file, state = room.window.downloads / "reviews.pdf", ["--state", str(place)]
        file.write_bytes(GOOD)
        words = ["--queue", str(room.file), "--work", "1", "--request", "1", "--note", "it came"]
        with room.clock(), mock.patch.object(S, "Browser", lambda *_: room.window), mock.patch.object(S, "bridge_of", lambda state: {}), \
                mock.patch.object(S, "came_from", lambda file, origin=origin: origin):
            S.study_queue.main(["start", "--queue", str(room.file), "--work", "1"])
            S.study_queue.main(["request", "--queue", str(room.file), "--work", "1", "--address", JOURNAL])
            wrong = [S.main(["record", *state, *words, "--result", "downloaded"]), S.main(["record", *state, *words, "--result", "answered", "--file", str(file)]),
                     S.main(["record", *state, *words, "--result", "downloaded", "--file", str(file) + ".part"])]
            untouched = room.work()["requests"][0]["outcome"] is None
            by_hand = S.study_queue.main(["outcome", *words, "--result", "downloaded", "--file", str(file), "--at", there])
            code = S.main(["record", *state, *words, "--result", "downloaded", "--file", str(file)])
        made, asked = room.work()["requests"][0], fetch.read_services(room.store).get("library.example", {}).get("asked") or 0
        room.get()
        record = json.loads(next(room.store.rglob("*.study.json")).read_text(encoding="utf-8"))
        seen.append((wrong, untouched, by_hand, code, made["outcome"], made.get("at", ""), asked > 0, len(room.said("Nothing beside reviews.pdf says")),
                     room.window.opened, (origin or JOURNAL) in record["files"][0]["source"]))
    return seen == [([1] * 3, True, 1, 0, "downloaded", there, True, 0, [], True), ([1] * 3, True, 1, 0, "downloaded", "", False, 1, [], True)]


@check("led_page_waits_there", "a control and a PDF of a page that a redirect led to another site wait for that site's turn, and a refusal there meanwhile leaves them "
                               "alone; the site that was asked is not held up by them")
def _(folder):
    seen = []
    there = "https://library.example/r.pdf"
    for name, page in (("control", {"title": "Reviews", "snapshot": controls("button Download PDF"), "press": {"c1": there}}), ("declared", {"title": "Reviews", "declared": "/r.pdf"}),
                       ("shown", {"pdf": GOOD})):
        for refused in (False, True):
            place = folder / (name + str(refused))
            room, times = Room(place, {JOURNAL: {"to": LIBRARY}, LIBRARY: page, there: {"pdf": GOOD}, SCHOLAR: {"title": "Google Scholar"}}, reviews(JOURNAL)), []
            go, evaluate = room.window.go, room.window.evaluate

            def opened(address, go=go, room=room, times=times, refused=refused):
                told = go(address)
                if address == JOURNAL and not times:   # another command has the site to itself since a moment ago, or was refused there
                    times.append(room.moved)
                    if refused:
                        fetch.take_turn(room.store, "library.example", 25, 25)
                        room.on_sleep = lambda room: room.moved - times[0] < 20 or room.window.reads or "older" in str(fetch.read_services(
                            room.store)["library.example"]["refusals"]) or fetch.keep_refusal(room.store, "library.example", "http-403", "another queue", "older")
                    else:
                        fetch.take_turn(room.store, "library.example", 25, 25)
                elif address == there:
                    times.append(room.moved)
                return told

            def looked(function, evaluate=evaluate, room=room, times=times):
                if function == S.READ_FILE:
                    times.append(room.moved)
                return evaluate(function)
            room.window.go, room.window.evaluate = opened, looked
            room.get()
            first = room.outcomes()[0]
            seen.append((name, refused, first[1], len(room.window.pressed), room.window.reads, len(times) > 1 and 24.9 <= times[1] - times[0] <= 31))
    return seen == [(name, refused, "nothing" if refused else "downloaded", int(name == "control" and not refused), int(not refused), not refused)
                    for name in ("control", "declared", "shown") for refused in (False, True)]


@check("check_behind_a_redirect", "when a redirect led to a check at another site, the PDF behind it is taken once it was passed, unless another refusal stops that site too")
def _(folder):
    seen = []
    for name in ("passed", "older", "back"):
        room = Room(folder / name, {JOURNAL: {"to": LIBRARY}, LIBRARY: CHECK, SCHOLAR: {"title": "Google Scholar"}}, reviews(JOURNAL))
        go = room.window.go

        def opened(address, go=go, room=room, name=name):
            if address == JOURNAL and name == "older":
                fetch.keep_refusal(room.store, "library.example", "http-403", "another queue", "older")
            return go(address)
        room.window.go = opened
        first = room.get(20)
        room.window.site[LIBRARY] = {"pdf": GOOD} if name != "back" else [{"title": "Library"}, CHECK]   # gone for a moment only
        room.get(20)
        seen.append((first, room.outcomes()[0][1], room.work()["state"], room.window.reads, bool(fetch.read_services(room.store)["library.example"]["refused"]),
                     room.session.over))
    # Behind the check the window is sent back to the site that was asked, which another queue was refused at meanwhile.
    room = Room(folder / "sent back", {JOURNAL: {"to": LIBRARY}, LIBRARY: CHECK, "https://journal.example/r.pdf": {"pdf": GOOD}}, reviews(JOURNAL))
    with room.clock():
        S.study_queue.main(["start", "--queue", str(room.file), "--work", "1"])
        room.session.visit(1, JOURNAL)
        fetch.keep_refusal(room.store, "journal.example", "http-403", "another queue", "older")
        room.window.open_tabs[room.window.front] = "https://journal.example/r.pdf"
        room.session.take_over()
    return (seen == [(3, "downloaded", "saved", 1, False, ""), (3, "refused", "searching", 0, True, ""), (3, "refused", "searching", 0, True, "")]
            and (room.outcomes(), room.window.reads) == ([(JOURNAL, "failed")], 0))


@check("open_keeps_to_doi_org", "open asks doi.org where a DOI leads under the store's record, as the queue does: while doi.org is stopped nothing is asked and nothing opened")
def _(folder):
    seen = []
    for stop in (False, True):
        room = Room(folder / str(stop), {JOURNAL: {"pdf": GOOD}}, reviews())
        sent, answer = [], support.platforms(room.records, [], leads={"10.5555/other": JOURNAL})

        def asked(url, label, *rest, sent=sent, answer=answer, **more):
            sent.append((url, fetch.current_store() == room.store))
            fetch.check_service(url)
            return answer(url, label, *rest, **more)
        fetch._leads.clear()
        with room.clock(), mock.patch.object(S, "Browser", lambda *_: room.window), mock.patch.object(S, "bridge_of", lambda state: {}), \
                mock.patch.object(fetch, "_request", asked):
            S.study_queue.main(["start", "--queue", str(room.file), "--work", "1"])
            sent.clear()
            if stop:
                fetch.keep_refusal(room.store, "doi.org", "http-403", "another queue", "older")
            code = S.main(["open", "--state", str(folder), "--queue", str(room.file), "--downloads", str(room.window.downloads), "--work", "1", "--address",
                           "https://doi.org/10.5555/other"])
        seen.append((code, [kept for url, kept in sent if "api/handles" in url], room.window.opened, len(room.said("error: doi.org refused"))))
    fetch._leads.clear()
    return seen == [(0, [True], [JOURNAL], 0), (1, [], [], 1)]


@check("chrome_command", "Chrome's own command line is told from its tabs' and from other programs', and its download folder is read from the profile")
def _(folder):
    profile = folder / "profile"
    (profile / "Default").mkdir(parents=True)
    (folder / "kept").mkdir()
    (profile / "Default" / "Preferences").write_text(json.dumps({"download": {"default_directory": str(folder / "kept")}}), encoding="utf-8")
    program = '"C:\\Chrome\\chrome.exe"' if os.name == "nt" else "/opt/google/chrome/chrome"
    lines = ["{0} --user-data-dir={1} --enable-automation".format(program, profile), "{0} --type=renderer --user-data-dir={1}".format(program, profile),
             "{0} --user-data-dir={1}".format(program, folder / "another")]
    done = mock.Mock(stdout="\r\n".join(lines).encode("utf-8"))
    with mock.patch.object(S.subprocess, "run", return_value=done) as run:
        found = S.chrome_commands(str(profile))
    hidden = run.call_args.kwargs.get("creationflags", 0) or os.name != "nt"
    return found == lines[:1] and bool(hidden) and S.chrome_downloads(str(profile)) == folder / "kept"


@check("connection_waits", "while the extension's connect page is in front, the script asks the owner once, opens nothing and goes on once it is allowed")
def _(folder):
    window, looks = Window(folder, {}), []
    window.open_tabs = ["chrome-extension://" + "abcdefghijklmnop" * 2 + "/connect.html?client=x"]

    def later(seconds):
        looks.append(seconds)
        if len(looks) == 2:
            window.open_tabs[0] = "about:blank"
    told = io.StringIO()
    with mock.patch.object(S, "bridge_of", return_value={}), mock.patch.object(S.time, "sleep", later), contextlib.redirect_stdout(told):
        S.Browser.connect(window)
        first = told.getvalue()
        S.Browser.connect(window)
    return len(looks) == 2 and first.count("ASK THE OWNER") == 1 and told.getvalue() == first and not window.opened


if __name__ == "__main__":
    sys.exit(check.main())
