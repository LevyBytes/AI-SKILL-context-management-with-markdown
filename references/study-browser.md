# Study browser

Open when driving the owner's own Chrome to find and download studies: setting it up with Playwright MCP in extension mode, checking that no site can see automation, where to look for a copy and in which order, going through a queue unattended, a PDF that a tab shows or a download that starts, a site that fails, or a human check that waits for the owner.

[The browser script](../scripts/self_improvement/research/studies/study_browser.py) opens each page in the owner's own Google Chrome through [Playwright MCP](https://github.com/microsoft/playwright-mcp) in extension mode, takes the file that comes, and tells [the queue](study-queue.md), which decides what may be opened and when, checks the file and saves it. This Chrome does not say that it is automated: `navigator.webdriver` is false and its command line has no automation flag. In a browser that does say so the script opens nothing.

## Set up the browser once

The browser has a Chrome profile of its own, with the Playwright Extension in it. Ask the owner where the profile goes and suggest `$DEVROOT/tools/chrome-research-extension`; Chrome keeps the extension inside the profile, so this one folder holds both. The [setup script](../scripts/setup_tasks/set_research_browser.py) makes it, and [the master setup](master-setup.md) asks for it too:

```sh
python scripts/setup_tasks/set_research_browser.py --profile <profile folder> --apply
```

It opens the owner's Chrome on the profile, at the extension's page in the Chrome Web Store. The owner presses "Add to Chrome". The same command then says whether the extension is there.

The server needs Node.js and the package `@playwright/mcp`; ask the owner before installing either. Its entry is JSON, in a file of the task's work folder or, when the agent also calls the browser's tools itself and the owner approves it, in the project's `.mcp.json`:

```json
{
  "mcpServers": {
    "playwright": {
      "command": "<node>",
      "args": ["<folder of @playwright/mcp>/cli.js", "--extension", "--user-data-dir", "<profile folder>", "--output-dir", "<task's work folder>/playwright"]
    }
  }
}
```

- `--extension` connects to an ordinary Chrome through the Playwright Extension instead of starting an automated one. The script refuses an entry without it, or one with `--enable-automation` or `--disable-extensions`. Add no other restriction on the browser unless the owner asks for it.
- `--user-data-dir` names the profile's folder. One session uses a profile at a time.

Then start the server in the background and check the browser. `<state>` is a folder in the task's work folder, and `<downloads>` the folder for the studies, which you ask the owner for in chat before the first download:

```sh
python scripts/self_improvement/research/studies/study_browser.py serve --state <state> --mcp <file with the entry>
python scripts/self_improvement/research/studies/study_browser.py check --state <state> --downloads <downloads>
```

Chrome shows the extension's connect page for a new connection, and the owner allows it there. Every command that uses pages prints one `ASK THE OWNER:` line for it, waits and goes on by itself once it is allowed. `check` then reads `navigator.webdriver`, Chrome's own command line and its download folder, and exits 1 when a site could see automation or an extension could be missing. The script passes calls to the server only on this computer, with a key that the state folder holds. At the end of the work, `stop --state <state>` ends the server; Chrome stays open.

## Where to look, in order

This order is for the copy of a study that you know. To find which studies a subject has, search OpenAlex, arXiv and CORE first, as [Research store](research-store.md#fetch-related-studies) says.

1. The research store: `add` and `start` search it first.
2. PubMed Central, when the record has a PMC ID: its article page and that page's own Download PDF.
3. The pages and files that the study's record names, such as a repository's or the journal's own free one: pages first, because a page shows the file it has today, while a file's address in the metadata can be years old.
4. Google Scholar, for the exact title in quotes. Take a [PDF] or [HTML] link only from a result whose title is this work.
5. "All versions" of that result, which often names an author's, a laboratory's or a course's page, or an archived university page. Open it every time: a first result that names only a stopped publisher says nothing about the others.
6. The copies that CORE lists for the study's DOI, which `start --more` reads.
7. A web search for the title. This one is the agent's.

`next` names the step, and `get` takes the first six by itself. A search or an address whose site failed comes again only after the other sources. Of several works, the one whose service is free first comes first, so that one service's wait is spent on another. Use an article's main page or a link that a search shows today, and no address that is unlikely to work. No study is taken from ResearchGate: the scripts leave its addresses out of every list and refuse to open them. A paywalled publisher's page is never requested either; look for the authors' free copy instead.

## Go through the queue

Put the works in with `study_queue.py add`, then let the browser script go through the queue, in the background, and read what it prints:

```sh
python scripts/self_improvement/research/studies/study_browser.py get --state <state> --queue <queue.json> --downloads <downloads>
```

| It prints | What to do |
| --- | --- |
| `ASK THE OWNER: ...` | Tell the owner this one line at once, as [At a human check](#at-a-human-check) says; the script goes on meanwhile |
| `TELL THE OWNER: ...` | A site is down for everyone, or failed twice, as [Research pacing](research-pacing.md#a-site-that-fails-is-tried-once-more) explains: tell the owner; the script goes on with others |
| `THE OWNER DECIDES: work <n>, question <n>: ...` | Show the owner the question with its number and record the answer with `decide`; the next `get` goes on from there |
| `NOT SAVED: ...` | The file is another work, and the search goes on; or the store needs something more, such as `--name`: give it with `offer` |
| `LOOK YOURSELF: ...` | Search the web, or look at a page that the script could not read, with `open` and `press` |
| `WAIT: ...` | A service refused, which waits for the owner's words, or was down in this run, which a later `get` asks again |

When `get` was stopped after a file came or while it was saved, the next one offers that file and does not open its page again.

For one page at a time, `open --work <n>` takes the queue's next step for that work, or `--address <URL>`. When the page has no control for its file that the script knows, it stays open: `look` lists what the window shows, `press --work <n> --control <name>` presses one and records what comes, and `record --work <n> --request <n> --result <result> --note <what it shows>` ends the request when there is nothing to press: it reads the address from the window itself. For a file that you downloaded by hand, `record` takes `--result downloaded --file <file>` and reads where the file came from, which Chrome keeps beside it on Windows. When nothing says so, it counts for the site that was asked, and the script prints that. `tool <name> <JSON>` calls any tool of the server. An agent that drives the browser with the server's tools itself uses the queue's own commands, as [Study queue](study-queue.md#work-through-the-queue) lists them, and does what the next two sections and [A site that fails is tried once more](research-pacing.md#a-site-that-fails-is-tried-once-more) say.

## How a file comes

- **A PDF shown in the tab:** `document.contentType` is `application/pdf`. The page fetches its own address with `cache: 'force-cache'` and hands the bytes over as base64. Chrome often asks the site a second time for that, so it is done once. The bytes are saved when they are a PDF.
- **"Target page, context or browser has been closed":** the PDF replaced the page. List the tabs, select the one with the file and save it from there. An untitled tab alone proves nothing: an error page can have no title either.
- **"Download is starting":** the file goes to Chrome's own download folder. When that is not the owner's folder, the script moves this one file there.
- **A PDF that the site refuses to that fetch:** the script puts a link to the file on its page and clicks it, once, which downloads the file. When the site does not give it out that way either, the request is recorded as failed, or as a refusal when the site answered that fetch with HTTP 401, 403 or 429.
- **No save window:** a window that asks where to save a file disrupts the owner. Never press the buttons of Chrome's PDF viewer or Ctrl+S, which open one. In a Chrome that is set to ask where to save each file, the script opens nothing and says what to ask the owner in chat.
- **A page's own control:** press Download PDF, Open PDF in Browser or the like on the article's page. A control of the same name that leads to many addresses belongs to a list of other papers. When a redirect or a control ends at a service that is stopped, the script presses nothing there, asks for no PDF a second time and uses no file from it: the address waits for the owner's words like any other of that service. So does a page whose own service refused another request while it was open. A download shows no address in the window; on Windows Chrome keeps it beside the file, and the script reads it there.
- **Bytes before the PDF:** an old file header can stand before `%PDF-`. Within the first 1,024 bytes the file counts as a PDF and is kept from its own start.

## At a human check

A page such as "Just a moment", "Verify you are human" or a CAPTCHA is a human check:

1. Look twice, about ten seconds apart. Many pass by themselves.
2. When it is still on, tell the owner in one line which site and which study, and record it as a refusal with the sign `captcha`.
3. Stay connected, look about every five seconds, and take over the moment it is passed: `passed` opens the request again and gives the service back, without the owner's words. Never end the turn to wait, and never make the owner say that it was passed.
4. Meanwhile go on with other sites in a second tab, and leave the tab with the check in front.

`get` does all four, and `watch` only waits for the checks that are on. When a work got its copy elsewhere meanwhile, the script says that its check needs nobody any more. A check whose tab was closed counts as not passed, whatever file came meanwhile: the script names that file and the refusal's ID, and the service waits for the owner's words. Another open tab of the same site does not stand in for it. A tab behind the front one is read where it is, so the script puts it in front only once its check is over. Offer no theory about why a check has not passed: it waits for the owner.
