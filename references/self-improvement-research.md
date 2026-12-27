# Self-improvement research

Open when gathering talks, articles or other outside material to improve a project's context, workflow or skills, saving YouTube transcripts with the transcript script, or presenting findings for approval.

## Research before changing context

Read each source in full, pull out its ideas, compare them with the project's current context and present them for approval. Change routers, decisions, feature documents or skills only after the owner approves specific items.

Keep the research in the task's evidence folder, never in the router that every session loads. Record each approval, by item number, in the task's checkpoint before applying it; when an approval sets a rule that holds beyond the task, also record that rule in the decision record, as [Owner decisions](owner-decisions.md) describes.

## Research store

Fetched studies, opinions, loose documentation and transcripts live in the research store every project shares, the folder `RESEARCH` names outside every repository: studies in `$RESEARCH/studies/`, published reports and articles that fall short of a study in `$RESEARCH/opinions/`, loose documentation in `$RESEARCH/documentation/` and transcripts in `$RESEARCH/YouTube/`. Each work or video has one folder, with one `SUMMARY_<id>.md` covering its files, and the store is searched before anything new is fetched. [Research store](research-store.md) covers the store, how a study is told apart from an opinion or documentation, saving each with the study script, finding related studies on OpenAlex, arXiv and CORE, and each summary's fields. Studies are found and downloaded in the owner's own Chrome, whose profile and Playwright Extension are [set up once](study-browser.md#set-up-the-browser-once).

## Fetch a transcript

Use [the transcript script](../scripts/self_improvement/research/YouTube_transcript/yt_transcript.py) with a Python 3.9 or newer interpreter you choose on purpose. It needs only the standard library and network access to YouTube.

```text
python scripts/self_improvement/research/YouTube_transcript/yt_transcript.py --out-dir "$RESEARCH/YouTube" <video-id-or-URL>
python scripts/self_improvement/research/YouTube_transcript/yt_transcript.py --list <video-id-or-URL>
```

`--out-dir` is required for a fetch, so the script never chooses a location itself; give it the store's `$RESEARCH/YouTube` folder, which PowerShell reads as `"$env:RESEARCH/YouTube"`. Share links with `?si=` parameters work as given. An ID that starts with `-` reads as an option, so pass the URL or put `--` before the ID. `--print` also writes each transcript's JSON to stdout.

Fetch one video per run, with a pause between videos; quick loops trigger YouTube's rate limit. Read the exact output paths the script prints to stderr instead of rebuilding the folder names. The script's opening docstring explains each failure: a blocked socket, HTTP 429, reCAPTCHA, sign-in and missing captions.

## Saved layout

Each video gets its own folder under a readable channel folder. Folder names carry no ID; the files inside name the video:

```text
$RESEARCH/YouTube/<channel-slug>/<name>/<video-id>.manual.json
$RESEARCH/YouTube/<channel-slug>/<name>/<video-id>.generated.json
$RESEARCH/YouTube/<channel-slug>/<name>/<video-id>.comparison.md
$RESEARCH/YouTube/<channel-slug>/<name>/SUMMARY_<video-id>.md
```

The manual file is the track the creator uploaded, the generated file is YouTube's speech recognition, and the comparison is written only when both exist. The agent writes the summary, which covers every file in the folder, after reading the transcript.

Before choosing a folder, the script looks for the video's ID in the names of the files inside each video folder, so a second run updates the stored folder even after the title or channel changes. A video found in two folders stops the script until they are merged.

A new video's `<name>` comes from its title: the words before its first ` | `, spaced dash or ` :: `, since what follows usually names only the speaker, channel or event. The words are written in lowercase ASCII, without filler words or a word that repeats the one before it, joined by `-`. The script stops before writing anything when that name has more than 5 words, has no words, or is already another video's folder name anywhere in `$RESEARCH/YouTube/`. Run it again with `--name`, up to 5 words that name the video by meaning, true to it and unlike any other video's folder. Also give `--name` when the title's words are not true to the video, such as a performer's name or an event's: `--name never-gonna-give-you-up`, not `rick-astley`. `--name` on a stored video renames its folder. A folder that a failed run left empty is reused.

The channel folder is the slug of the channel's name. A channel name with no ASCII letters or digits stops the script; give `--channel-name`, lowercase ASCII words joined by `-`, and use the same value for each of that channel's videos.

Keep anything later built from one video, such as frames, screenshots or notes, inside that video's folder, and text read from its picture with [the video text script](text-from-video.md) in a `text_from_video/` folder there.

Each JSON file holds `video_id`, `video_url`, `title`, `channel`, `channel_id`, `source`, `is_generated`, `language`, `language_code`, `snippet_count` and `snippets`, a list of `text`, `start` and `duration` values in seconds. Cite an idea by the video's ID and the `start` time it comes from.

Generated tracks mishear names and product terms. Check names against the title and the speaker's own wording before relying on them, and prefer the manual track when both exist.

The script writes every file beside its final name, then puts the set in place together, restoring the previous files if any step fails. It refuses a root, channel or video folder that is a symbolic link or junction.

## Save web sources

Save a fetched article in the research store with the study script, which files a dated article as an opinion in `$RESEARCH/opinions/` and a reference page as documentation, with its address in the record, as [Research store](research-store.md) describes. Confirm that the extracted text is complete before relying on it.

## Present the findings

Write one ideas file in the work folder that numbers every idea once across all sources. For each idea, give its name, what it does, its source and how it fits the current context: new, partly covered, already covered or out of scope.

Show the same numbers in chat, so the owner can approve items by number, and record in the task's checkpoint that nothing is approved yet. Point out any idea that conflicts with an existing rule, instead of settling the conflict quietly.

Keep what a source claims apart from what was checked locally.

## Self-test

`--self-test --work <empty folder>` runs its checks offline under the given folder and removes its samples afterwards. They cover URL forms; the folder names a title gives, and the titles, channels and names already taken that call for `--name` or `--channel-name`; finding a video by the ID in a folder's files, refusing a video in two folders and reusing an empty folder; `--name` renaming a stored video; refusing files and links in the folder path; putting the files in place together and restoring them on failure; and the required `--out-dir`. On a system that cannot create a junction or symbolic link without extra rights, the link check is reported as skipped.
