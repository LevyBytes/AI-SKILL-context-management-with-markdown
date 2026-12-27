# Research pacing

Open when saving several studies at once, or after a research platform limited or refused a request or was down, to see how the study script spaces its requests to each service, what pauses or stops a service, and why no service slows down another

## Every service has its own pace

The [study script](../scripts/self_improvement/research/studies/study_fetch.py) has no pause between saves. Saves in one store run at the same time: those of separate commands, of separate projects and the works of a `--links` list, at most 100 of these at once. A request waits only for the service it goes to:

- **A platform's API:** the platform's own interval, at least twice as far apart as its published free limit allows, such as six seconds between arXiv's API requests, as [Research store](research-store.md#fetch-related-studies) lists.
- **A page or a PDF from a site:** one at a time, however many commands ask, and a random 25 to 50 seconds after the last one from the same site was answered, the way a person opens one study after another there. An interval that the owner set for the site with [the queue](study-queue.md) replaces it. A request to another site waits for nothing. When a command is stopped before its page is answered, the site is free again after five minutes at most. On 2026-12-21 arXiv refused the fifth of a run of saves 18 to 25 seconds apart, so a site keeps this longer pause.
- **A DOI's link:** doi.org only sends the request on, so it has no such pause: its requests, those that ask where a DOI leads included, start 0.4 seconds apart, like Crossref's. A published limit of doi.org itself was not found on 2026-12-27. The site that the link leads to has its own turn. So has each site that a redirect leads to. A redirect that leads back to an earlier site goes on there without a second wait, unless another request went to that site meanwhile.

A platform's API and its pages count as one service, so a request to the API also waits out a page that was just read there, in the queue's browser too. It does not wait for a page that is still on its way. The store's `.study_services.json` keeps each service's next free time, so the pace holds across runs, projects and [the queue](study-queue.md). Several commands that wait for one service go one at a time, and each request to arXiv's API holds the store's `.study_arxiv.lock` from its turn to its answer. A command starts no sooner than its own interval after the service was last asked or answered, also when the command that asked it takes a shorter one. Before the store's folder is there, each command keeps only its own pace, so let the first save in a new store end before starting others. Never get around a pace by pointing runs at another store.

## A limit pauses one service

HTTP 429, or 503, with the time to wait in `Retry-After` or CORE's `X-RateLimit-Retry-After` is a limit; when both name one, the longer wait counts. It pauses that service alone:

- Nothing on the store asks the service before that time. Then the script sends the same request again by itself. A refusal that the service gives another request meanwhile does not shorten the wait: when the owner allows the service early, the rest of the wait still counts.
- Every other service goes on at its own pace, and so does each work that does not need the paused one. A search for a study's copy tries its other sources first and waits for the paused one only when none of them has a copy.
- A command waits up to an hour. A longer limit ends the request at once, and the message gives the time from which a new run can ask again.

## A refusal stops one service

These stop the service that answered, at all of its hosts, and no other one:

- a limit that names no time to wait;
- a second limit on the first request after the wait, also when a redirect led there;
- HTTP 403, and an HTTP 503 of arXiv's API that names no time;
- in the queue's browser, also a human check, a sign-in page or an "unusual traffic" page.

A stopped service gets no request, and nothing waits for its turn, until the owner allows it, as [Stop at a refusal](study-queue.md#stop-at-a-refusal) shows. A work that met the refusal goes on with its other services. The refusal is kept in `.study_services.json`, whether a run of the study script met it, with `--plan` too, or the queue. A refusal in the very first run, before a save has made the store, makes the folder so that it can be kept there. A plan takes its turns in a store that is there and keeps its refusals in it, and writes nothing else. It makes no store: a refusal it meets before there is one is only printed.

## A site that fails is tried once more

HTTP 500 and above, 503 without a time to wait included, a timeout and a connection that breaks off refuse nothing, so the service is not stopped:

- In a run of the browser script the site is looked up on downforeveryoneorjustme.com first. When it is down for everyone, there is no second try, and that run asks it nothing more.
- When no problem is reported there, or no browser is at hand to look, the same request is sent once more, at least 15 seconds later and before the work looks elsewhere.
- A site that is down and a second failure are printed as `TELL THE OWNER: ...`: tell the owner. A platform's API that failed twice gets no other request in that run.

Whether a study has a copy there is not known, so the record names the site in `unanswered`. A later run asks it again, without the owner's words, after all the others. When you open a page yourself with [the queue's commands](study-queue.md#work-through-the-queue), take the same steps:

1. Open `https://downforeveryoneorjustme.com/<host>` in the browser, with the exact host name that failed, `www.` included: without it a working site can be called down.
2. "It's not just you!" means that the site is down for everyone. Record `--result outage`, tell the owner, and go on with other services.
3. With no problem reported there, or no answer, record `--result failed` and request the address again, at least 15 seconds after the first try. When it fails again, tell the owner.

## Writing at the same time

A save holds the store's `.study_fetch.lock` only while it looks up which works there are and while it writes its files. When another save has changed the same work meanwhile, or taken the folder name it chose, it is planned again with the answers it already has, so no service is asked twice and nothing is overwritten. The lock ends with its process, so a stopped save never blocks the store.
