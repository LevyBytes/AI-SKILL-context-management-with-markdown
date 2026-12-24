#!/usr/bin/env python3
"""Save the English transcripts YouTube serves for one video, as JSON with timestamps, for research.

The script fetches the caption tracks YouTube serves to its own player: the track the creator uploaded ("manual") and
the one YouTube's speech recognition made ("generated"). It writes each English track as JSON, and when both exist it
also writes a short comparison report. `--list` reports every caption track in every language.

How it works, with the Python standard library only (3.9 or newer) and no API key:
  1. GET the watch page and read its InnerTube API key.
  2. POST to the InnerTube `player` endpoint with a mobile client context to get the caption-track list.
  3. GET each track's timedtext XML and parse it into {text, start, duration} snippets.

Usage (run the script by its path, with the interpreter named):
  python yt_transcript.py <video-id-or-URL> --out-dir <transcript-root> [--name <name>] [--channel-name <name>]
                          [--print]
  python yt_transcript.py <video-id-or-URL> --list
  python yt_transcript.py --self-test --work <empty folder>

`--out-dir` is required for a fetch. Point it at `$RESEARCH/YouTube`, inside the research store every project shares,
outside every repository; others hold the copyright to transcripts. Each video is grouped beneath a
readable channel and video directory whose names carry no ID; the files inside name the video:
  <channel-slug>/<name>/<video_id>.manual.json      track the creator uploaded
  <channel-slug>/<name>/<video_id>.generated.json   track made by speech recognition (ASR)
  <channel-slug>/<name>/<video_id>.comparison.md    only when both tracks exist

Notes for agents driving this script
  - Accepts a bare video ID of 11 characters or any watch, youtu.be, shorts, embed or live URL, including share
    links with extra query parameters. An ID that starts with "-" reads as an option, so pass the URL or put `--` before
    the ID: `python yt_transcript.py --out-dir <root> -- -NFMsM2y0Vk`.
  - `--print` echoes each transcript JSON to stdout; the human summary always goes to stderr.
  - Before choosing a folder, the script looks for the video's ID in the names of the files inside each video folder
    in the store: <id>.manual.json, <id>.generated.json, <id>.comparison.md or SUMMARY_<id>.md. A video already
    stored is updated in its folder, even after its title or channel changes; a video found in two folders stops the
    script until they are merged.
  - A new video's folder name comes from its title: the words before its first ' | ', spaced dash or ' :: ', which
    usually only name the speaker, channel or event; lowercase ASCII, without filler words such as "the" or "of" or
    a word repeating the word before it, joined by "-". A name of more than 5 words, one without words, or one
    another video's folder in the store has stops the script before anything is written: run it again with
    `--name`, up to 5 words that name the video by meaning, true to it and unlike any other video's folder. Give
    `--name` too when the title's words are not true to the video, such as a performer's name or an event's.
    `--name` on a stored video renames its folder. A folder a failed run left empty is reused.
  - The channel folder is the channel name's slug. A channel name with no ASCII letters or digits stops the script;
    give `--channel-name`, lowercase ASCII words joined by "-", the same for each of the channel's videos.
  - The root, channel and video directories must be plain directories inside the root, not symlinks or junctions.
    Every track is built before anything is written; the new files are written beside the old ones and then
    replace them together, and a failed replace restores the previous files.
  - Exact output paths are printed to stderr; read them instead of working out the folder names again.
  - JSON shape: {video_id, video_url, title, channel, channel_id, source, is_generated, language, language_code,
    snippet_count, snippets: [{text, start, duration}]}; `start` and `duration` are seconds, and `source`
    ("manual" or "generated") matches the suffix of the file name.
  - Keep any later material built from a video, such as frames or screenshots, in that video's directory.
  Failure triage (each error prints one `error: ...` line to stderr and exits 1; bad arguments exit 2)
  - "Socket blocked (WinError 10013 / EACCES)": the OS refused the connection for this interpreter. Either the shell
    is sandboxed and keeps the programs it starts off the network, or a firewall rule for single programs
    does not match this interpreter. On Windows, when PowerShell's `Test-NetConnection www.youtube.com -Port 443`
    succeeds while this script fails, a firewall rule is blocking this program.
  - HTTP 429, reCAPTCHA or "requires sign-in": YouTube is blocking this IP. Wait or change networks; an immediate
    retry will not help.
  - "no transcripts/captions available": the video has none, or only non-English ones; run `--list` first.
  Etiquette: one video per run, with a pause between videos; rapid loops trigger the 429 path above.

This is an original implementation, written only from a description of YouTube's public player endpoints.
"""
from __future__ import annotations

import argparse
import difflib
import http.cookiejar
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import textwrap
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from html import unescape
from pathlib import Path
from typing import Callable, Optional
from xml.etree import ElementTree

TOOL_MAP = {
    "tags": ["design"],
    "lint": "none",
    "usage": "references/self-improvement-research.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

WATCH_URL = "https://www.youtube.com/watch?v={video_id}"
PLAYER_URL = "https://www.youtube.com/youtubei/v1/player?key={api_key}"
# YouTube hands caption tracks to this mobile client context without an extra token. YouTube retires client versions
# from time to time; update this value if otherwise valid player calls start failing.
INNERTUBE_CONTEXT = {"client": {"clientName": "ANDROID", "clientVersion": "20.10.38"}}
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US",
}

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_CHANNEL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_API_KEY_RE = re.compile(r'"INNERTUBE_API_KEY":\s*"([A-Za-z0-9_-]+)"')
_CONSENT_V_RE = re.compile(r'name="v" value="(.*?)"')
_TAG_RE = re.compile(r"<[^>]*>")
LABELS = ("manual", "generated", "comparison")
_ARTIFACT_SUFFIXES = {
    "manual": ".manual.json",
    "generated": ".generated.json",
    "comparison": ".comparison.md",
}
NAME_MAX_WORDS = 5
NAME_FILLER = frozenset("a an the of for and or in on at to from by with via into onto as about toward towards through "
                        "within its their our your my his her is are was were be been being do does did this that "
                        "these those".split())
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+){0,%d}$" % (NAME_MAX_WORDS - 1))
# A title segment ends at ' | ', a spaced hyphen, en dash or em dash, or ' :: '.
TITLE_SEGMENT_RE = re.compile(r"\s+[|" + chr(0x2013) + chr(0x2014) + r"-]\s+|\s+::\s+")


class TranscriptError(Exception):
    """A user-facing failure: bad input, an unavailable video, a block or an unsafe output path."""


def json_text(value, indent: Optional[int] = None) -> str:
    """Serialize JSON without escaping non-ASCII text, so titles and captions stay readable."""
    return json.dumps(value, indent=indent, ensure_ascii=False)


# --------------------------------------------------------------------------- input


def extract_video_id(value: str) -> str:
    """Accept a bare video ID of 11 characters or any common YouTube URL form and return the ID."""
    value = value.strip()
    if _ID_RE.match(value):
        return value
    parsed = urllib.parse.urlparse(value)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    candidate = ""
    if host == "youtu.be":
        candidate = parsed.path.lstrip("/").split("/")[0]
    elif host in ("youtube.com", "m.youtube.com", "music.youtube.com"):
        if parsed.path == "/watch":
            candidate = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
        else:
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) >= 2 and parts[0] in ("embed", "shorts", "live", "v"):
                candidate = parts[1]
    if _ID_RE.match(candidate):
        return candidate
    raise TranscriptError("Could not read a video ID of 11 characters from: {0!r}".format(value))


# --------------------------------------------------------------------------- http


def _blocked_socket_error() -> TranscriptError:
    return TranscriptError(
        "Socket blocked (WinError 10013 / EACCES): this host denied outbound network access to this interpreter "
        "({0}). Likely causes: a sandboxed shell that keeps the programs it starts off the network, or a firewall rule "
        "that does not match this program. On Windows, when PowerShell's `Test-NetConnection www.youtube.com -Port 443` "
        "succeeds while this script fails, a firewall rule is blocking this program.".format(sys.executable)
    )


def _is_blocked_socket(err: OSError) -> bool:
    """Return whether an OS error is a Windows WSAEACCES or POSIX EACCES socket denial."""
    return getattr(err, "winerror", None) == 10013 or getattr(err, "errno", None) == 13


def _build_opener():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    return opener, jar


def _set_cookie(jar: http.cookiejar.CookieJar, name: str, value: str) -> None:
    jar.set_cookie(http.cookiejar.Cookie(
        version=0, name=name, value=value, port=None, port_specified=False,
        domain=".youtube.com", domain_specified=True, domain_initial_dot=True,
        path="/", path_specified=True, secure=False, expires=None, discard=False,
        comment=None, comment_url=None, rest={},
    ))


def _request(opener, url: str, data: Optional[bytes] = None, content_type: Optional[str] = None) -> str:
    """Issue a GET or POST and map HTTP, URL and socket failures to short TranscriptError messages."""
    headers = dict(HEADERS)
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with opener.open(req, timeout=30) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        if err.code == 429:
            raise TranscriptError(
                "YouTube is rate-limiting or blocking this IP (HTTP 429). Try again later or from another network."
            )
        raise TranscriptError("YouTube request failed (HTTP {0}).".format(err.code))
    except urllib.error.URLError as err:
        if isinstance(err.reason, OSError) and _is_blocked_socket(err.reason):
            raise _blocked_socket_error()
        raise TranscriptError("Network error: {0}".format(err.reason))
    except OSError as err:  # some connect paths raise it directly instead of wrapping it in URLError
        if _is_blocked_socket(err):
            raise _blocked_socket_error()
        raise TranscriptError("Network error: {0}".format(err))


def _get(opener, url: str) -> str:
    return _request(opener, url)


def _post_json(opener, url: str, payload: dict) -> dict:
    text = _request(opener, url, data=json_text(payload).encode("utf-8"), content_type="application/json")
    try:
        return json.loads(text)
    except json.JSONDecodeError as err:
        raise TranscriptError("YouTube returned an unparsable player response: {0}".format(err))


# --------------------------------------------------------------------------- fetch flow


def fetch_watch_html(opener, jar, video_id: str) -> str:
    """Fetch a watch page, retrying once with a derived consent cookie when YouTube asks for consent."""
    url = WATCH_URL.format(video_id=video_id)
    html = unescape(_get(opener, url))
    if 'action="https://consent.youtube.com/s"' in html:
        match = _CONSENT_V_RE.search(html)
        if not match:
            raise TranscriptError("Hit YouTube's consent page and could not build a consent cookie.")
        _set_cookie(jar, "CONSENT", "YES+" + match.group(1))
        html = unescape(_get(opener, url))
        if 'action="https://consent.youtube.com/s"' in html:
            raise TranscriptError("Could not get past YouTube's consent page.")
    return html


def extract_api_key(html: str) -> str:
    match = _API_KEY_RE.search(html)
    if match:
        return match.group(1)
    if 'class="g-recaptcha"' in html:
        raise TranscriptError("YouTube served a reCAPTCHA; this IP is being blocked.")
    raise TranscriptError("Could not find the InnerTube API key (YouTube markup may have changed).")


def fetch_player(opener, video_id: str, api_key: str) -> dict:
    return _post_json(opener, PLAYER_URL.format(api_key=api_key), {"context": INNERTUBE_CONTEXT, "videoId": video_id})


def extract_caption_tracks(player: dict) -> list:
    """Return caption tracks, or raise for a blocking playability state or missing captions."""
    status = player.get("playabilityStatus") or {}
    state = status.get("status")
    reason = status.get("reason")
    if (state and state != "OK") or (not state and reason):
        reason = reason or state
        lowered = str(reason).lower()
        if "bot" in lowered or (state == "LOGIN_REQUIRED" and "sign in" in lowered):
            raise TranscriptError("YouTube requires sign-in (bot detection) for this video.")
        if "age" in lowered or state == "AGE_CHECK_REQUIRED":
            raise TranscriptError("Video is age-restricted: {0}".format(reason))
        raise TranscriptError("Video is not playable: {0}".format(reason))
    renderer = (player.get("captions") or {}).get("playerCaptionsTracklistRenderer") or {}
    tracks = renderer.get("captionTracks")
    if not tracks:
        raise TranscriptError("This video has no transcripts/captions available (or they are disabled).")
    return tracks


def _track_name(track: dict) -> str:
    try:
        return track["name"]["runs"][0]["text"]
    except (KeyError, IndexError, TypeError):
        return track.get("languageCode", "")


def _english(tracks: list, generated: bool) -> Optional[dict]:
    """Pick the best English track of one kind, preferring exact `en` over regional codes.

    `kind == "asr"` marks the track speech recognition made; manual tracks have no `kind`. None is normal, because most
    videos carry only one of the two kinds.
    """
    matches = [
        t for t in tracks
        if t.get("languageCode", "").lower().startswith("en") and (t.get("kind") == "asr") == generated
    ]
    for track in matches:
        if track.get("languageCode", "").lower() == "en":
            return track
    return matches[0] if matches else None


def _strip_srv3_format(url: str) -> str:
    """Remove an exact fmt=srv3 query item without reordering or decoding signed parameters."""
    return re.sub(
        r"([?&])fmt=srv3(?:&|$)",
        lambda match: match.group(1) if match.group(0).endswith("&") else "",
        url,
    )


def fetch_snippets(opener, track: dict) -> list:
    """Fetch timed-text XML and return text, start and duration snippets, rejecting proof-of-origin tracks."""
    url = track.get("baseUrl")
    if not url:
        raise TranscriptError("The selected caption track has no timedtext URL.")
    url = _strip_srv3_format(url)  # without fmt=srv3, YouTube serves the plain timedtext XML parsed below
    if "&exp=xpe" in url:
        raise TranscriptError("This transcript requires a PoToken and cannot be fetched without one.")
    xml = re.sub(r"^\ufeff?\s*<\?xml[^>]*\?>", "", _get(opener, url), count=1)
    try:
        root = ElementTree.fromstring(xml)
    except (ElementTree.ParseError, ValueError) as err:
        raise TranscriptError("Could not parse the transcript XML: {0}".format(err))
    snippets = []
    for element in root:
        text = "".join(element.itertext())
        if not text:
            continue
        try:
            start = round(float(element.attrib.get("start", "0.0")), 3)
            duration = round(float(element.attrib.get("dur", "0.0")), 3)
        except (TypeError, ValueError) as err:
            raise TranscriptError("Invalid transcript timing value: {0}".format(err))
        snippets.append({"text": _TAG_RE.sub("", unescape(text)), "start": start, "duration": duration})
    return snippets


def build_transcript(track: dict, snippets: list, video_id: str, source: str,
                     title: str, channel: str, channel_id: str) -> dict:
    return {
        "video_id": video_id,
        "video_url": WATCH_URL.format(video_id=video_id),
        "title": title,
        "channel": channel,
        "channel_id": channel_id,
        "source": source,
        "is_generated": track.get("kind") == "asr",
        "language": _track_name(track),
        "language_code": track.get("languageCode", ""),
        "snippet_count": len(snippets),
        "snippets": snippets,
    }


# --------------------------------------------------------------------------- comparison


def _plain_text(transcript: dict) -> str:
    return " ".join(s["text"].strip() for s in transcript["snippets"] if s["text"].strip())


def _span(transcript: dict):
    snips = transcript["snippets"]
    if not snips:
        return 0.0, 0.0
    return snips[0]["start"], round(snips[-1]["start"] + snips[-1]["duration"], 3)


def build_comparison(manual: dict, generated: dict, video_id: str) -> str:
    man_text, gen_text = _plain_text(manual), _plain_text(generated)
    man_words, gen_words = man_text.split(), gen_text.split()
    ratio = difflib.SequenceMatcher(None, man_words, gen_words).ratio()
    man_start, man_end = _span(manual)
    gen_start, gen_end = _span(generated)
    lines = [
        "# Transcript comparison - {0}".format(video_id),
        "",
        "This video has both an English transcript the creator uploaded (manual) and an English one speech "
        "recognition made (ASR). Here is how they compare.",
        "",
        "| Metric | Manual (uploaded) | Generated (ASR) |",
        "| --- | --- | --- |",
        "| Language | {0} | {1} |".format(manual["language"], generated["language"]),
        "| Language code | {0} | {1} |".format(manual["language_code"], generated["language_code"]),
        "| Snippets | {0} | {1} |".format(manual["snippet_count"], generated["snippet_count"]),
        "| Words | {0} | {1} |".format(len(man_words), len(gen_words)),
        "| Time span (s) | {0} -> {1} | {2} -> {3} |".format(man_start, man_end, gen_start, gen_end),
        "",
        "Similarity of the words: {0:.1f}% (difflib SequenceMatcher ratio over the words, split on whitespace)".format(ratio * 100),
        "",
        "Manual transcripts are human-authored and usually punctuated; generated transcripts come from speech "
        "recognition and can mis-hear words. Where they disagree, the manual track is normally more reliable.",
        "",
        "## Sample differences",
        "",
        "Unified diff of the wrapped plain text (manual = `-`, generated = `+`), first 60 changed lines:",
        "",
        "```diff",
    ]
    diff = difflib.unified_diff(textwrap.wrap(man_text, width=90) or [""], textwrap.wrap(gen_text, width=90) or [""],
                                fromfile="manual", tofile="generated", lineterm="")
    changed = [ln for ln in diff if ln and ln[0] in "+-" and not ln.startswith(("+++", "---"))]
    lines.extend(changed[:60] if changed else ["(no line of the wrapped text differs)"])
    lines.append("```")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- output layout


def sanitize_title(title: str, max_len: int = 60) -> str:
    """Turn a title into a folder name, the same each time: NFKD, ASCII only, no apostrophes, lowercase, words joined
    by single hyphens, cut at a word boundary.

    Returns "" for text with no ASCII letters or digits; callers fall back to a stable identifier.
    """
    ascii_text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii").replace("'", "")
    slug = _SLUG_RE.sub("-", ascii_text.lower()).strip("-")
    if len(slug) > max_len:
        cut = slug[:max_len]
        slug = cut.rsplit("-", 1)[0] if "-" in cut else cut
    return slug


def _require_video_id(video_id: str) -> str:
    if not _ID_RE.match(video_id):
        raise TranscriptError("The output folders need a YouTube video ID of 11 characters.")
    return video_id


def ascii_words(text: str) -> list:
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").replace("'", "")
    return re.findall(r"[a-z0-9]+", ascii_text.lower())


def title_name(title: str) -> str:
    """The folder name a video's title gives: the words before its first ' | ', spaced dash or ' :: ', since the
    segments after one usually name only the speaker, channel or event; lowercase ASCII, without filler words or a
    word that repeats the word just before it, joined by -."""
    main = TITLE_SEGMENT_RE.split(re.sub(r"\s+", " ", title or "").strip(), maxsplit=1)[0]
    words, previous = [], None
    for word in ascii_words(main):
        if word != previous and word not in NAME_FILLER:
            words.append(word)
        previous = word
    return "-".join(words)


def channel_directory_name(channel: str, given: Optional[str] = None) -> str:
    """Return the channel folder's name: --channel-name when given, else the channel's slug. A channel name with no
    ASCII letters or digits is refused, asking for --channel-name."""
    if given is not None:
        if not _CHANNEL_NAME_RE.match(given) or len(given) > 60:
            raise TranscriptError("--channel-name must be lowercase ASCII letters and digits joined by -, at most 60 "
                                  "characters: {0!r}".format(given))
        return given
    slug = sanitize_title(channel)
    if not slug:
        raise TranscriptError("The channel name {0!r} gives no folder name in ASCII words; give --channel-name with "
                              "lowercase ASCII words joined by - that name the channel, the same for each of its "
                              "videos.".format(channel))
    return slug


def video_directory_name(title: str, taken: frozenset = frozenset(), given: Optional[str] = None) -> str:
    """Return the video folder's name: --name when given, else the one the title gives. A name past NAME_MAX_WORDS
    words, one without words, or one another video's folder in the store has is refused, asking for --name."""
    if given is not None:
        if not NAME_RE.match(given):
            raise TranscriptError("--name must be 1 to {0} words of lowercase ASCII letters and digits joined by -: "
                                  "{1!r}".format(NAME_MAX_WORDS, given))
        if given in taken:
            raise TranscriptError("Another video's folder is already named {0}; choose another --name.".format(given))
        return given
    name = title_name(title)
    hint = ("give --name with at most {0} words that name the video by meaning, true to it and unlike any other "
            "video's folder".format(NAME_MAX_WORDS))
    if not name:
        raise TranscriptError("The title {0!r} gives no folder name in ASCII words; {1}.".format(title, hint))
    if len(name.split("-")) > NAME_MAX_WORDS:
        raise TranscriptError("The title gives the folder name {0}, {1} words, more than {2}; {3}.".format(
            name, len(name.split("-")), NAME_MAX_WORDS, hint))
    if name in taken:
        raise TranscriptError("Another video's folder is already named {0}; {1}.".format(name, hint))
    return name


def transcript_artifact_name(video_id: str, artifact: str) -> str:
    _require_video_id(video_id)
    if artifact not in _ARTIFACT_SUFFIXES:
        raise TranscriptError("Unknown kind of transcript file: {0!r}".format(artifact))
    return video_id + _ARTIFACT_SUFFIXES[artifact]


def paths_for_directory(video_dir: Path, video_id: str) -> dict:
    """Return the video folder and the path of each file in it."""
    paths = {"directory": video_dir}
    for label in LABELS:
        paths[label] = video_dir / transcript_artifact_name(video_id, label)
    return paths


def build_output_paths(transcript_root: Path, video_id: str, title: str, channel: str, name: Optional[str] = None,
                       channel_name: Optional[str] = None, taken: frozenset = frozenset()) -> dict:
    """Return the folder for a new video and the path of each of its files, for one checked video ID."""
    _require_video_id(video_id)
    return paths_for_directory(Path(transcript_root) / channel_directory_name(channel, channel_name)
                               / video_directory_name(title, taken, name), video_id)


def video_folders(transcript_root: Path) -> list:
    """Every video folder in the store: the plain folders inside its plain channel folders. Links are skipped here
    and refused when a video is prepared."""
    root = Path(transcript_root)
    if not root.is_dir():
        return []
    found = []
    for channel_dir in sorted(root.iterdir()):
        if channel_dir.is_dir() and not _is_link_or_reparse(channel_dir):
            found.extend(p for p in sorted(channel_dir.iterdir()) if p.is_dir() and not _is_link_or_reparse(p))
    return found


def stored_video_ids(video_dir: Path) -> set:
    """The video IDs a video folder's own files carry: <id>.manual.json, <id>.generated.json, <id>.comparison.md
    or SUMMARY_<id>.md."""
    ids = set()
    for path in video_dir.iterdir():
        if not path.is_file():
            continue
        stems = [path.name[:-len(suffix)] for suffix in _ARTIFACT_SUFFIXES.values() if path.name.endswith(suffix)]
        if path.name.startswith("SUMMARY_") and path.name.endswith(".md"):
            stems.append(path.name[len("SUMMARY_"):-len(".md")])
        ids.update(stem for stem in stems if _ID_RE.match(stem))
    return ids


def find_existing_video_dir(transcript_root: Path, video_id: str) -> Optional[Path]:
    """Return the folder already holding this video, found by the video ID its files carry, or None. Folder names
    carry no ID, so the files are what identify a stored video."""
    _require_video_id(video_id)
    found = [folder for folder in video_folders(transcript_root) if video_id in stored_video_ids(folder)]
    if len(found) > 1:
        raise TranscriptError("Video {0} is already in {1} folders; merge them first: {2}".format(
            video_id, len(found), ", ".join(str(p) for p in found)))
    return found[0] if found else None


def taken_names(transcript_root: Path, own: Optional[Path] = None) -> frozenset:
    """The names of the store's video folders that hold anything, other than own; an empty folder a failed run left
    is not taken, so the next run reuses it."""
    return frozenset(p.name for p in video_folders(transcript_root) if p != own and any(p.iterdir()))


# --------------------------------------------------------------------------- safe writes


def _lexists(path: Path) -> bool:
    return os.path.lexists(os.fspath(path))


def _is_link_or_reparse(path: Path) -> bool:
    """Detect POSIX links and Windows symlink or junction reparse points without following them."""
    try:
        metadata = os.lstat(os.fspath(path))
    except FileNotFoundError:
        return False
    except OSError as err:
        raise TranscriptError("Could not inspect output path {0}: {1}".format(path, err))
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    attributes = getattr(metadata, "st_file_attributes", 0)
    return stat.S_ISLNK(metadata.st_mode) or bool(reparse_flag and attributes & reparse_flag)


def _require_plain_directory(path: Path, label: str) -> None:
    if _is_link_or_reparse(path):
        raise TranscriptError("{0} must not be a symlink or junction: {1}".format(label, path))
    if not path.is_dir():
        raise TranscriptError("{0} is not a directory: {1}".format(label, path))


def _require_contained(root: Path, candidate: Path, label: str) -> None:
    root_resolved, candidate_resolved = root.resolve(), candidate.resolve()
    if candidate_resolved != root_resolved and root_resolved not in candidate_resolved.parents:
        raise TranscriptError("{0} escapes transcript root: {1}".format(label, candidate))


def _create_plain_directory(path: Path, label: str, root: Optional[Path] = None, parents: bool = False) -> Path:
    try:
        if not _lexists(path):
            path.mkdir(parents=parents, exist_ok=False)
        _require_plain_directory(path, label)
        resolved = path.resolve()
        if root is not None:
            _require_contained(root, resolved, label)
        return resolved
    except TranscriptError:
        raise
    except OSError as err:
        raise TranscriptError("Could not prepare {0} {1}: {2}".format(label, path, err))


def prepare_output_paths(transcript_root: Path, video_id: str, title: str, channel: str, name: Optional[str] = None,
                         channel_name: Optional[str] = None) -> dict:
    """Reuse the video's stored folder, renamed when --name differs from its name, or create and check plain
    channel and video folders; return the paths. Every name is checked before any folder is made or moved."""
    _require_video_id(video_id)
    root = _create_plain_directory(Path(transcript_root), "transcript root", parents=True)
    existing = find_existing_video_dir(root, video_id)
    if existing is not None:
        _require_plain_directory(existing.parent, "channel directory")
        _require_plain_directory(existing, "video directory")
        _require_contained(root, existing, "video directory")
        if name is not None and name != existing.name:
            target = existing.parent / video_directory_name(title, taken_names(root, existing), name)
            if _lexists(target):
                raise TranscriptError("{0} already exists; choose another --name.".format(target))
            try:
                existing.rename(target)
            except OSError as err:
                raise TranscriptError("Could not rename {0} to {1}: {2}".format(existing, target.name, err))
            existing = target
        return paths_for_directory(existing.resolve(), video_id)
    canonical = build_output_paths(root, video_id, title, channel, name, channel_name, taken_names(root))
    channel_dir = _create_plain_directory(canonical["directory"].parent, "channel directory", root=root)
    video_dir = _create_plain_directory(channel_dir / canonical["directory"].name, "video directory", root=root)
    if canonical["directory"].resolve() != video_dir:
        raise TranscriptError("The video folder changed while the files were being prepared.")
    return paths_for_directory(video_dir, video_id)


def _cleanup_paths(paths: list) -> None:
    for path in paths:
        try:
            if _lexists(path):
                os.unlink(os.fspath(path))
        except OSError:
            pass


def _require_existing_output_hierarchy(video_dir: Path) -> None:
    """Recheck the root, channel and video entries immediately before staging or committing files."""
    channel_dir = video_dir.parent
    transcript_root = channel_dir.parent
    _require_plain_directory(transcript_root, "transcript root")
    _require_plain_directory(channel_dir, "channel directory")
    _require_contained(transcript_root, channel_dir, "channel directory")
    _require_plain_directory(video_dir, "video directory")
    _require_contained(transcript_root, video_dir, "video directory")


def stage_artifacts(video_dir: Path, rendered: dict, mkstemp_func: Callable = tempfile.mkstemp) -> dict:
    """Write each built file to a temporary file beside the one it replaces, leaving the current files alone."""
    unknown = set(rendered) - set(LABELS)
    if unknown:
        raise TranscriptError("Unknown kinds of built file: {0}".format(sorted(unknown)))
    staged, created = {}, []
    try:
        _require_existing_output_hierarchy(Path(video_dir))
        for artifact in LABELS:
            if artifact not in rendered:
                continue
            fd, name = mkstemp_func(prefix=".yt-transcript-stage-{0}-".format(artifact), suffix=".tmp",
                                    dir=os.fspath(video_dir))
            os.close(fd)
            path = Path(name)
            created.append(path)
            path.write_text(rendered[artifact], encoding="utf-8", newline="\n")
            staged[artifact] = path
        return staged
    except Exception as err:
        _cleanup_paths(created)
        raise TranscriptError("Could not write the new transcript files: {0}".format(err))


def commit_staged_artifacts(output_paths: dict, staged: dict, replace_func: Callable = os.replace,
                            unlink_func: Callable = os.unlink, mkstemp_func: Callable = tempfile.mkstemp) -> None:
    """Replace the video's files with the new ones, removing any the new set lacks, and restore the old files if any step
    fails."""
    unknown = set(staged) - set(LABELS)
    if unknown:
        _cleanup_paths(list(staged.values()))
        raise TranscriptError("Unknown kinds of new file: {0}".format(sorted(unknown)))
    video_dir = Path(output_paths["directory"])
    finals = {label: Path(output_paths[label]) for label in LABELS}
    try:
        _require_existing_output_hierarchy(video_dir)
        for final in finals.values():
            _require_contained(video_dir, final, "transcript file")
            if _lexists(final) and (_is_link_or_reparse(final) or not final.is_file()):
                raise TranscriptError("A transcript file is not a plain file: {0}".format(final))
        for stage in staged.values():
            _require_contained(video_dir, Path(stage), "new file")
            if _is_link_or_reparse(Path(stage)) or not Path(stage).is_file():
                raise TranscriptError("A new file is not a plain file: {0}".format(stage))
    except Exception:
        _cleanup_paths(list(staged.values()))
        raise

    backups, created_backups = {}, []
    try:
        for label in LABELS:
            if not _lexists(finals[label]):
                continue
            fd, name = mkstemp_func(prefix=".yt-transcript-backup-{0}-".format(label), suffix=".tmp",
                                    dir=os.fspath(video_dir))
            os.close(fd)
            backup = Path(name)
            created_backups.append(backup)
            shutil.copyfile(os.fspath(finals[label]), os.fspath(backup))
            backups[label] = backup
    except Exception as err:
        _cleanup_paths(created_backups + list(staged.values()))
        raise TranscriptError("Could not keep copies of the old transcript files: {0}".format(err))

    try:
        for label in LABELS:
            if label in staged:
                replace_func(os.fspath(staged[label]), os.fspath(finals[label]))
        for label in LABELS:
            if label not in staged and _lexists(finals[label]):
                unlink_func(os.fspath(finals[label]))
        for label in LABELS:
            if _lexists(finals[label]) != (label in staged):
                raise OSError("after the replace, {0} is not as the new set says".format(label))
    except Exception as err:
        rollback_errors = []
        for label in LABELS:
            backup = backups.get(label)
            try:
                if backup is not None and _lexists(backup):
                    replace_func(os.fspath(backup), os.fspath(finals[label]))
                elif _lexists(finals[label]):
                    unlink_func(os.fspath(finals[label]))
            except Exception as rollback_error:
                rollback_errors.append("{0}: {1}".format(label, rollback_error))
        _cleanup_paths(created_backups + list(staged.values()))
        detail = "; the old files were not all restored: {0}".format(", ".join(rollback_errors)) if rollback_errors else ""
        raise TranscriptError("Could not replace the transcript files: {0}{1}".format(err, detail))
    _cleanup_paths(created_backups + list(staged.values()))


# --------------------------------------------------------------------------- command


def _caption_tracks(video_id: str) -> tuple:
    opener, jar = _build_opener()
    html = fetch_watch_html(opener, jar, video_id)
    player = fetch_player(opener, video_id, extract_api_key(html))
    return opener, player, extract_caption_tracks(player)


def fetch_video_transcripts(video: str, transcript_root: Path, name: Optional[str] = None,
                            channel_name: Optional[str] = None) -> dict:
    """Fetch every English track of one video and write its files under the transcript root."""
    video_id = extract_video_id(video)
    opener, player, tracks = _caption_tracks(video_id)
    found = [(label, track) for label, track in
             (("manual", _english(tracks, generated=False)), ("generated", _english(tracks, generated=True))) if track]
    if not found:
        raise TranscriptError("No English transcript found for this video. Run with --list to see what is available.")
    details = player.get("videoDetails") or {}
    title = (details.get("title") or "").strip()
    channel = (details.get("author") or "").strip()
    channel_id = (details.get("channelId") or "").strip()
    output_paths = prepare_output_paths(transcript_root, video_id, title, channel, name, channel_name)

    results, rendered = {}, {}
    for label, track in found:
        results[label] = build_transcript(track, fetch_snippets(opener, track), video_id, label, title, channel,
                                          channel_id)
        rendered[label] = json_text(results[label], indent=2) + "\n"
    if "manual" in results and "generated" in results:
        rendered["comparison"] = build_comparison(results["manual"], results["generated"], video_id)
    commit_staged_artifacts(output_paths, stage_artifacts(output_paths["directory"], rendered))

    artifacts = [{"artifact": label, "path": str(output_paths[label]), "language_code": track.get("languageCode", ""),
                  "snippet_count": results[label]["snippet_count"]} for label, track in found]
    if "comparison" in rendered:
        artifacts.append({"artifact": "comparison", "path": str(output_paths["comparison"])})
    return {"video_id": video_id, "title": title, "channel": channel, "channel_id": channel_id,
            "directory": str(output_paths["directory"]), "artifacts": artifacts, "rendered": rendered}


def print_languages(tracks: list) -> None:
    print("Available transcript tracks:")
    for track in tracks:
        kind = "generated (ASR)" if track.get("kind") == "asr" else "manual"
        translatable = " [translatable]" if track.get("isTranslatable") else ""
        print("  - {0:<8} {1:<16} {2}{3}".format(track.get("languageCode", "?"), kind, _track_name(track), translatable))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Save the English transcripts YouTube serves for one video.")
    parser.add_argument("video", nargs="?", help="YouTube video ID or full URL")
    parser.add_argument("--list", action="store_true", help="list every caption track in every language and exit")
    parser.add_argument("--out-dir", type=Path, help="the research store's YouTube folder, $RESEARCH/YouTube; outputs go under <channel>/<name>/")
    parser.add_argument("--name", help="the video folder's name, up to 5 words joined by - that name the video by meaning; asked for when the title gives no usable name, and renames a stored video's folder")
    parser.add_argument("--channel-name", help="the channel folder's name, asked for when the channel name has no ASCII letters or digits")
    parser.add_argument("--print", dest="to_stdout", action="store_true", help="also print each transcript JSON")
    parser.add_argument("--self-test", action="store_true", help="run the self-test offline under --work and exit")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    args = parser.parse_args(argv)

    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --self-test needs --work, an approved folder for its sample files")
            return 2
        return run_self_test(args.work)
    if not args.video:
        print("error: a video ID or URL is required", file=sys.stderr)
        return 2
    if not args.list and args.out_dir is None:
        print("error: --out-dir is required; name the research store's YouTube folder, $RESEARCH/YouTube", file=sys.stderr)
        return 2
    try:
        if args.list:
            print_languages(_caption_tracks(extract_video_id(args.video))[2])
            return 0
        fetched = fetch_video_transcripts(args.video, args.out_dir, args.name, args.channel_name)
    except TranscriptError as err:
        print("error: {0}".format(err), file=sys.stderr)
        return 1
    tracks = [entry for entry in fetched["artifacts"] if entry["artifact"] != "comparison"]
    if args.to_stdout:
        for entry in tracks:
            print(fetched["rendered"][entry["artifact"]], end="")
    print("Fetched {0} English transcript(s) for {1}:".format(len(tracks), fetched["video_id"]), file=sys.stderr)
    for entry in tracks:
        print("  - {0:<10} {1} snippets ({2})".format(entry["artifact"], entry["snippet_count"],
                                                     entry["language_code"]), file=sys.stderr)
    if len(tracks) == 2:
        print("  - both present -> wrote a comparison report", file=sys.stderr)
    print("Output:", file=sys.stderr)
    for entry in fetched["artifacts"]:
        print("  {0}".format(entry["path"]), file=sys.stderr)
    return 0


# --------------------------------------------------------------------------- self-test


def _make_directory_link(link: Path, target: Path) -> bool:
    """Create a junction on Windows or a symlink elsewhere; False when the platform refuses."""
    target.mkdir(parents=True, exist_ok=True)
    try:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(str(target), str(link), target_is_directory=True)
    except (AttributeError, ImportError, NotImplementedError, OSError, ValueError):
        return False
    return True


def _raises(func: Callable, pattern: str = "") -> bool:
    try:
        func()
    except TranscriptError as err:
        return re.search(pattern, str(err)) is not None
    return False


def run_self_test(work: Path) -> int:
    """Run the self-test offline, with cases that must pass and cases that must be refused, in an approved folder.

    Each check runs on its own, so an exception fails only that check and the rest still report.
    """
    from unittest import mock

    module = sys.modules[__name__]
    vid = "abcdefghijk"
    english = {"name": {"runs": [{"text": "English"}]}, "languageCode": "en"}
    player = {"videoDetails": {"title": "A title", "author": "Example Channel", "channelId": "UCchannel"}}
    snippets = [{"text": "text", "start": 0.0, "duration": 1.0}]
    layout_root = Path("transcripts")
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="yt-transcript-fixtures-", dir=work))
    checks: list = []

    def check(code: str, detail: str):
        def register(func):
            checks.append((code, detail, func))
            return func
        return register

    def patched(patches, func):
        for patch in patches:
            patch.start()
        try:
            return func()
        finally:
            for patch in reversed(patches):
                patch.stop()

    def fetch_patches(snippet_effect, extra=()):
        return [
            mock.patch.object(module, "_build_opener", return_value=(object(), object())),
            mock.patch.object(module, "fetch_watch_html", return_value="html"),
            mock.patch.object(module, "extract_api_key", return_value="key"),
            mock.patch.object(module, "fetch_player", return_value=player),
            mock.patch.object(module, "extract_caption_tracks", return_value=[dict(english), dict(english, kind="asr")]),
            mock.patch.object(module, "fetch_snippets", side_effect=snippet_effect),
        ] + list(extra)

    def seeded(name: str) -> tuple:
        paths = prepare_output_paths(temporary / name, vid, "A title", "Example Channel")
        values = {label: "old " + label for label in LABELS}
        for label, value in values.items():
            paths[label].write_text(value, encoding="utf-8", newline="\n")
        return paths, values

    def unchanged(paths: dict, values: dict) -> bool:
        same = all(paths[label].is_file() and paths[label].read_text(encoding="utf-8") == value
                   for label, value in values.items())
        return same and not list(paths["directory"].glob(".yt-transcript-*.tmp"))

    def prepare_in(name: str) -> Callable:
        return lambda: prepare_output_paths(temporary / name, vid, "A title", "Example Channel")

    @check("url_forms", "every common URL form, including a share link, yields the ID")
    def _():
        forms = ["https://youtu.be/{0}?si=share".format(vid), "https://www.youtube.com/watch?v={0}&t=5".format(vid),
                 "https://m.youtube.com/shorts/{0}".format(vid), "https://youtube.com/embed/{0}".format(vid),
                 "https://www.youtube.com/live/{0}".format(vid), vid]
        return all(extract_video_id(form) == vid for form in forms)

    @check("url_rejected", "a host other than YouTube is refused")
    def _():
        return _raises(lambda: extract_video_id("https://example.test/watch?v=" + vid), "video ID")

    @check("srv3_strip", "fmt=srv3 is removed in every position; other items and signed bytes are untouched")
    def _():
        cases = {
            "https://example.test/t?fmt=srv3&lang=en": "https://example.test/t?lang=en",
            "https://example.test/t?lang=en&fmt=srv3&kind=asr": "https://example.test/t?lang=en&kind=asr",
            "https://example.test/t?lang=en&fmt=srv3": "https://example.test/t?lang=en",
            "https://example.test/t?lang=en&fmt=json3": "https://example.test/t?lang=en&fmt=json3",
            "https://example.test/t?e=1&sig=A%2FB%2Bc%3D&fmt=srv3&key=k": "https://example.test/t?e=1&sig=A%2FB%2Bc%3D&key=k",
        }
        return all(_strip_srv3_format(a) == b for a, b in cases.items())

    @check("layout_exact_path", "a title's words before the speaker or channel segment name the folder, without an ID")
    def _():
        paths = build_output_paths(layout_root, "S6PqsZ65Mg4", "Implementing Undo - Computerphile", "Computerphile")
        want = layout_root / "computerphile" / "implementing-undo"
        return (paths["directory"] == want and paths["generated"] == want / "S6PqsZ65Mg4.generated.json"
                and title_name("Homa: The End of TCP for AI Clusters " + chr(0x2014) + " John Ousterhout")
                == "homa-end-tcp-ai-clusters" and title_name("Hackbots | DEF CON 34 | Masterclass") == "hackbots")

    @check("layout_long_title_refused", "a title giving more than 5 words asks for --name; --name names the folder")
    def _():
        title = "How to Use Unreal Engine's New Landscape System - Mesh Terrain Tutorial"
        named = build_output_paths(layout_root, "Lhj2LutYNjA", title, "Unreal Sensei", "unreal-mesh-terrain-landscape")
        return (_raises(lambda: build_output_paths(layout_root, "Lhj2LutYNjA", title, "Unreal Sensei"),
                        "how-use-unreal-engines-new-landscape-system, 7 words, more than 5; give --name")
                and named["directory"] == layout_root / "unreal-sensei" / "unreal-mesh-terrain-landscape"
                and _raises(lambda: build_output_paths(layout_root, vid, title, "C", "Not A Name"), "--name must be"))

    @check("layout_shared_channel", "one channel folder holds both videos; a name another video's folder has is "
                                    "refused, the title's or a given one")
    def _():
        first = build_output_paths(layout_root, vid, "Same title", "Example Channel")
        taken = frozenset([first["directory"].name])
        second = build_output_paths(layout_root, "lmnopqrstuv", "Same title", "Example Channel", "other-title",
                                    taken=taken)
        return (first["directory"].parent == second["directory"].parent == layout_root / "example-channel"
                and _raises(lambda: build_output_paths(layout_root, "lmnopqrstuv", "Same title", "C", taken=taken),
                            "already named same-title; give --name")
                and _raises(lambda: build_output_paths(layout_root, "lmnopqrstuv", "T", "C", "same-title",
                                                       taken=taken), "choose another --name"))

    @check("layout_channel_name", "a channel name without ASCII letters or digits asks for --channel-name")
    def _():
        named = build_output_paths(layout_root, vid, "A talk", "東京", channel_name="tokyo-talks")["directory"].parent
        return (_raises(lambda: build_output_paths(layout_root, vid, "A talk", "東京"), "give --channel-name")
                and named == layout_root / "tokyo-talks"
                and _raises(lambda: build_output_paths(layout_root, vid, "A talk", "東京", channel_name="Tokyo"),
                            "--channel-name must be"))

    @check("layout_title_no_words", "a title without ASCII words asks for --name, and the files keep their names")
    def _():
        bare = build_output_paths(layout_root, vid, "東京", "Example Channel", "tokyo-guide")
        names = {k: p.name for k, p in bare.items() if k != "directory"}
        want = {"manual": vid + ".manual.json", "generated": vid + ".generated.json", "comparison": vid + ".comparison.md"}
        return (_raises(lambda: build_output_paths(layout_root, vid, "東京", "Example Channel"), "give --name")
                and bare["directory"] == layout_root / "example-channel" / "tokyo-guide" and names == want)

    @check("layout_rejects_bad_id", "an ID that was not checked, or an unknown kind of file, is refused")
    def _():
        return (_raises(lambda: build_output_paths(layout_root, "../escape", "T", "C"), "of 11 characters")
                and _raises(lambda: transcript_artifact_name(vid, "unknown"), "Unknown"))

    @check("lookup_existing_folder", "a stored video is found by the ID its files carry, whatever its folder's name, "
                                     "and reused after a title and channel change")
    def _():
        root = temporary / "lookup"
        stored = root / "example-channel" / ("old-title_" + vid)
        stored.mkdir(parents=True)
        (stored / (vid + ".generated.json")).write_text("{}", encoding="utf-8", newline="\n")
        again = prepare_output_paths(root, vid, "New title", "Renamed Channel")
        folders = [p for c in root.iterdir() for p in c.iterdir()]
        return again["directory"] == stored.resolve() and len(folders) == 1 and not (root / "renamed-channel").exists()

    @check("lookup_duplicate_refused", "a video found in two folders stops before anything is written")
    def _():
        root = temporary / "lookup-dup"
        for folder in (root / "channel-a" / "first-title", root / "channel-b" / "second-title"):
            folder.mkdir(parents=True)
            (folder / (vid + ".generated.json")).write_text("{}", encoding="utf-8", newline="\n")
        other = root / "channel-a" / "other-video"
        other.mkdir()
        (other / "SUMMARY_lmnopqrstuv.md").write_text("x\n", encoding="utf-8", newline="\n")
        refused = _raises(lambda: prepare_output_paths(root, vid, "T", "Example Channel"), "already in 2 folders")
        return (refused and find_existing_video_dir(root, "lmnopqrstuv") == other
                and not (root / "example-channel").exists())

    @check("lookup_empty_folder_reused", "a video folder a failed run left empty is reused, not counted as taken")
    def _():
        root = temporary / "lookup-empty"
        (root / "example-channel" / "title").mkdir(parents=True)
        again = prepare_output_paths(root, vid, "A title", "Example Channel")
        return again["directory"] == (root / "example-channel" / "title").resolve()

    @check("name_renames_stored", "--name on a stored video renames its folder and keeps its files; a name another "
                                  "folder holds is refused and nothing moves")
    def _():
        root = temporary / "rename"
        paths, _values = seeded("rename")
        other = root / "example-channel" / "other-talk"
        other.mkdir()
        (other / "lmnopqrstuv.generated.json").write_text("{}", encoding="utf-8", newline="\n")
        refused = _raises(lambda: prepare_output_paths(root, vid, "A title", "Example Channel", "other-talk"),
                          "choose another --name")
        kept = paths["directory"].is_dir()
        moved = prepare_output_paths(root, vid, "A title", "Example Channel", "undo-history-talk")
        return (refused and kept and moved["directory"].name == "undo-history-talk"
                and not paths["directory"].exists() and moved["generated"].read_text(encoding="utf-8") == "old generated")

    @check("metadata_fields", "transcript JSON keeps the channel ID and track kind")
    def _():
        meta = build_transcript(dict(english, kind="asr"), [], vid, "generated", "T", "東京", "UCabc_123")
        return meta["channel_id"] == "UCabc_123" and meta["is_generated"] and meta["snippet_count"] == 0

    @check("safety_plain_hierarchy", "root, channel and video folders are created as plain directories")
    def _():
        prepared = prepare_in("plain")()
        return prepared["directory"].is_dir() and prepared["directory"].parent.parent == (temporary / "plain").resolve()

    @check("safety_non_directory", "a file at the root, channel or video level is refused")
    def _():
        (temporary / "file-root").write_text("x", encoding="utf-8")
        (temporary / "file-channel").mkdir()
        (temporary / "file-channel" / "example-channel").write_text("x", encoding="utf-8")
        (temporary / "file-video" / "example-channel").mkdir(parents=True)
        (temporary / "file-video" / "example-channel" / "title").write_text("x", encoding="utf-8")
        return (_raises(prepare_in("file-root"), "transcript root is not a directory")
                and _raises(prepare_in("file-channel"), "channel directory is not a directory")
                and _raises(prepare_in("file-video"), "video directory is not a directory"))

    @check("safety_links_refused", "a symlink or junction at the root, channel or video level is refused")
    def _():
        if not _make_directory_link(temporary / "probe-link", temporary / "probe-target"):
            return None
        (temporary / "link-channel").mkdir()
        (temporary / "link-video" / "example-channel").mkdir(parents=True)
        made = (_make_directory_link(temporary / "link-root", temporary / "outside-root")
                and _make_directory_link(temporary / "link-channel" / "example-channel", temporary / "outside-channel")
                and _make_directory_link(temporary / "link-video" / "example-channel" / "title",
                                         temporary / "outside-video"))
        return made and all(_raises(prepare_in(name), "symlink or junction")
                            for name in ("link-root", "link-channel", "link-video"))

    @check("commit_replaces_set", "a run with one track replaces its file and removes files left from before")
    def _():
        paths, _values = seeded("dual-to-single")
        commit_staged_artifacts(paths, stage_artifacts(paths["directory"], {"generated": "new generated"}))
        return (paths["generated"].read_text(encoding="utf-8") == "new generated" and not paths["manual"].exists()
                and not paths["comparison"].exists() and not list(paths["directory"].glob(".yt-transcript-*.tmp")))

    @check("commit_rollback", "a failed replace restores every previous file")
    def _():
        paths, values = seeded("commit-failure")
        staged = stage_artifacts(paths["directory"], {"manual": "new manual", "generated": "new generated"})
        calls = []

        def fail_second_replace(source: str, destination: str) -> None:
            calls.append(source)
            if len(calls) == 2:
                raise OSError("injected replace failure")
            os.replace(source, destination)

        refused = _raises(lambda: commit_staged_artifacts(paths, staged, replace_func=fail_second_replace),
                          "injected replace failure")
        return refused and unchanged(paths, values)

    @check("stage_failure", "a failed stage leaves the previous files")
    def _():
        paths, values = seeded("stage-failure")
        calls = []

        def fail_second_stage(**kwargs):
            calls.append(kwargs)
            if len(calls) == 2:
                raise OSError("injected stage failure")
            return tempfile.mkstemp(**kwargs)

        refused = _raises(lambda: stage_artifacts(paths["directory"], {"manual": "m", "generated": "g"},
                                                  mkstemp_func=fail_second_stage), "injected stage failure")
        return refused and unchanged(paths, values)

    @check("fetch_failure", "a failed second track writes nothing")
    def _():
        paths, values = seeded("fetch-failure")
        status = patched(fetch_patches([snippets, TranscriptError("injected fetch failure")]),
                         lambda: main([vid, "--out-dir", str(temporary / "fetch-failure")]))
        return status == 1 and unchanged(paths, values)

    @check("build_failure", "a failed comparison writes nothing")
    def _():
        paths, values = seeded("build-failure")
        failing = mock.patch.object(module, "build_comparison", side_effect=TranscriptError("injected build failure"))
        status = patched(fetch_patches([snippets, snippets], [failing]),
                         lambda: main([vid, "--out-dir", str(temporary / "build-failure")]))
        return status == 1 and unchanged(paths, values)

    @check("fetch_writes_all", "both tracks and the comparison land in the channel and video folder as LF text")
    def _():
        out = temporary / "fetch-ok"
        fetched = patched(fetch_patches([snippets, snippets]),
                          lambda: fetch_video_transcripts("https://youtu.be/{0}?si=x".format(vid), out))
        expected = build_output_paths(out.resolve(), vid, "A title", "Example Channel")
        entries = fetched["artifacts"]
        placed = all(Path(e["path"]) == expected[e["artifact"]] and Path(e["path"]).is_file() for e in entries)
        lf = all(b"\r" not in Path(e["path"]).read_bytes() for e in entries)
        return [e["artifact"] for e in entries] == ["manual", "generated", "comparison"] and placed and lf

    @check("out_dir_required", "a fetch without --out-dir is refused before any request")
    def _():
        guard = mock.patch.object(module, "_caption_tracks", side_effect=AssertionError("network reached"))
        return patched([guard], lambda: main([vid])) == 2

    results = []
    try:
        for code, detail, func in checks:
            try:
                outcome = func()
            except Exception as exc:  # an exception fails only its own check
                outcome, detail = False, "{0} ({1}: {2})".format(detail, type(exc).__name__, exc)
            results.append(("skipped" if outcome is None else "passed" if outcome else "failed", code, detail))
    finally:
        if os.path.commonpath((os.path.realpath(work), os.path.realpath(temporary))) == os.path.realpath(work):
            shutil.rmtree(temporary, ignore_errors=True)

    for status, code, detail in results:
        print("{0:8} {1}: {2}".format(status.upper(), code, detail))
    counts = {name: sum(1 for result in results if result[0] == name) for name in ("passed", "failed", "skipped")}
    print("passed {passed}, failed {failed}, skipped {skipped}".format(**counts))
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
