# Research pacing

Open when saving several studies in a row, or after a research platform refused a request, to see how the study script spaces its saves, slows down after a refusal and comes back to its normal pace

## The pause between saves

Between saves the [study script](../scripts/self_improvement/research/studies/study_fetch.py) pauses on its own, the way a person does who finds one study after another from a list: each save starts a random 25 to 50 seconds after the previous save in the same store ended, whether that save came from another run, the previous work of `--links` or a script that imports the study script. The store's `.study_fetch_last_save` file keeps when the last save ended, so separate runs keep the pause, and the script prints how long it waits. Saves in one store go one at a time, also from two projects: a save holds the store's `.study_fetch.lock` from its pause to its last file, and the next one says that it waits. A lock ends with its process, so a stopped save never blocks the store. The requests `--links` sends before its first save take a turn of their own, and a refusal of one of them counts like a refusal during a save. A random pause of that length is appropriate because one save can send a platform two or three requests, so saves 15 seconds apart still added up: on 2026-12-21 arXiv refused the fifth of a run of saves 18 to 25 seconds apart. Never get around the pause by pointing runs at another store.

## Slowing down and coming back

The pause also follows the answers, the way a client that backs off when a service limits it does, and the same file keeps that state across runs:

- When a service refuses a request during a save, with HTTP 429, 403 or 503, the whole pause doubles for the saves that follow, both its shortest and its longest, so 50 to 100 seconds after one refusal and up to 200 to 400 seconds. Raising only the longest pause would still let a draw land on 25 seconds.
- The pace that was refused is remembered. Each save without a refusal makes the pause 1.2 times shorter, but not shorter than 1.25 times the refused pace until a re-test 5 minutes after the refusal. A save at or below the refused pace that is not refused passes the re-test, and the refused pace is forgotten; one that is refused fails it, and the next re-test waits 10 minutes, then 20.
- A `Retry-After` the service sent is the least time before the next save, up to an hour, never a reason to come back sooner.

So a store that met a refusal slows down and comes back on its own, without anyone having to remember it. A service that refuses gets no further request at all, at any of its hosts, and nothing is retried. The script also keeps each platform's own spacing, at least twice as far apart as its published free limit allows, such as six seconds between arXiv's API requests, as [Research store](research-store.md#fetch-related-studies) lists. Requests to arXiv's API also go one at a time across commands: each holds the store's `.study_arxiv.lock` from its turn to its answer. Those spacings hold across runs and projects too, from the store's `.study_services.json`, which also keeps the services that refused a request, in a run of the study script or in [the queue](study-queue.md#stop-at-a-refusal); no run asks one of those, or waits for its turn, until the owner allows it.
