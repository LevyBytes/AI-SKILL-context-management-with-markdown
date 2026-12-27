# Research pacing

Open when saving several studies at once, or after a research platform limited or refused a request, to see how the study script spaces its requests to each service, what pauses or stops a service, and why no service slows down another

## Every service has its own pace

The [study script](../scripts/self_improvement/research/studies/study_fetch.py) has no pause between saves. Saves in one store run at the same time: those of separate commands, of separate projects and all the works of a `--links` list. A request waits only for the service it goes to:

- **A platform's API:** the platform's own interval, at least twice as far apart as its published free limit allows, such as six seconds between arXiv's API requests, as [Research store](research-store.md#fetch-related-studies) lists.
- **A page or a PDF from a site:** one at a time, however many commands ask, and a random 25 to 50 seconds after the last one from the same site was answered, the way a person opens one study after another there. An interval that the owner set for the site with [the queue](study-queue.md) replaces it. A request to another site waits for nothing. When a command is stopped before its page is answered, the site is free again after five minutes at most. On 2026-12-21 arXiv refused the fifth of a run of saves 18 to 25 seconds apart, so a site keeps this longer pause.
- **A DOI's link:** doi.org only sends the request on, so it has no such pause; the site that the link leads to has its own turn. So has each site that a redirect leads to.

A platform's API and its pages count as one service, so a request to the API also waits out a page that was just read there, in the queue's browser too. It does not wait for a page that is still on its way. The store's `.study_services.json` keeps each service's next free time, so the pace holds across runs, projects and [the queue](study-queue.md). Several commands that wait for one service go one at a time, and each request to arXiv's API holds the store's `.study_arxiv.lock` from its turn to its answer. A command starts no sooner than its own interval after the service was last asked or answered, also when the command that asked it takes a shorter one. Before the store's folder is there, each command keeps only its own pace, so let the first save in a new store end before starting others. Never get around a pace by pointing runs at another store.

## A limit pauses one service

HTTP 429, or 503, with the time to wait in `Retry-After` or CORE's `X-RateLimit-Retry-After` is a limit. It pauses that service alone:

- Nothing on the store asks the service before that time. Then the script sends the same request again by itself.
- Every other service goes on at its own pace, and so does each work that does not need the paused one. A search for a study's copy tries its other sources first and waits for the paused one only when none of them has a copy.
- A command waits up to an hour. A longer limit ends the request at once, and the message gives the time from which a new run can ask again.

## A refusal stops one service

These stop the service that answered, at all of its hosts, and no other one:

- a limit that names no time to wait;
- a second limit on the first request after the wait, also when a redirect led there;
- HTTP 403, or 503 without a time;
- in the queue's browser, also a CAPTCHA, a sign-in page or an "unusual traffic" page.

A stopped service gets no request, and nothing waits for its turn, until the owner allows it, as [Stop at a refusal](study-queue.md#stop-at-a-refusal) shows. The refusal is kept in `.study_services.json`, whether a run of the study script met it, with `--plan` too, or the queue. A refusal in the very first run, before a save has made the store, makes the folder so that it can be kept there. A plan takes its turns in a store that is there and keeps its refusals in it, and writes nothing else. It makes no store: a refusal it meets before there is one is only printed.

A request that gets no answer refuses nothing: after a timeout, a connection that breaks off, or a server's own error such as HTTP 500 or 502, the service is not stopped. Whether a study has a copy there is not known either, so the record names the site in `unanswered`, and a later run is worth trying.

## Writing at the same time

A save holds the store's `.study_fetch.lock` only while it looks up which works there are and while it writes its files. When another save has changed the same work meanwhile, or taken the folder name it chose, it is planned again with the answers it already has, so no service is asked twice and nothing is overwritten. The lock ends with its process, so a stopped save never blocks the store.
