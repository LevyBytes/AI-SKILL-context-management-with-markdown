#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/YouTube_transcript/yt_transcript.py."""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("self_improvement/research/YouTube_transcript/yt_transcript.py")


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
    except S.TranscriptError as err:
        return re.search(pattern, str(err)) is not None
    return False


def run_self_test(work: Path) -> int:
    """Run the self-test offline, with cases that must pass and cases that must be refused, in an approved folder.

    Each check runs on its own, so an exception fails only that check and the rest still report.
    """
    from unittest import mock

    module = sys.modules[S.__name__]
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
        paths = S.prepare_output_paths(temporary / name, vid, "A title", "Example Channel")
        values = {label: "old " + label for label in S.LABELS}
        for label, value in values.items():
            paths[label].write_text(value, encoding="utf-8", newline="\n")
        return paths, values

    def unchanged(paths: dict, values: dict) -> bool:
        same = all(paths[label].is_file() and paths[label].read_text(encoding="utf-8") == value
                   for label, value in values.items())
        return same and not list(paths["directory"].glob(".yt-transcript-*.tmp"))

    def prepare_in(name: str) -> Callable:
        return lambda: S.prepare_output_paths(temporary / name, vid, "A title", "Example Channel")

    @check("url_forms", "every common URL form, including a share link, yields the ID")
    def _():
        forms = ["https://youtu.be/{0}?si=share".format(vid), "https://www.youtube.com/watch?v={0}&t=5".format(vid),
                 "https://m.youtube.com/shorts/{0}".format(vid), "https://youtube.com/embed/{0}".format(vid),
                 "https://www.youtube.com/live/{0}".format(vid), vid]
        return all(S.extract_video_id(form) == vid for form in forms)

    @check("url_rejected", "a host other than YouTube is refused")
    def _():
        return _raises(lambda: S.extract_video_id("https://example.test/watch?v=" + vid), "video ID")

    @check("srv3_strip", "fmt=srv3 is removed in every position; other items and signed bytes are untouched")
    def _():
        cases = {
            "https://example.test/t?fmt=srv3&lang=en": "https://example.test/t?lang=en",
            "https://example.test/t?lang=en&fmt=srv3&kind=asr": "https://example.test/t?lang=en&kind=asr",
            "https://example.test/t?lang=en&fmt=srv3": "https://example.test/t?lang=en",
            "https://example.test/t?lang=en&fmt=json3": "https://example.test/t?lang=en&fmt=json3",
            "https://example.test/t?e=1&sig=A%2FB%2Bc%3D&fmt=srv3&key=k": "https://example.test/t?e=1&sig=A%2FB%2Bc%3D&key=k",
        }
        return all(S._strip_srv3_format(a) == b for a, b in cases.items())

    @check("layout_exact_path", "a title's words before the speaker or channel segment name the folder, without an ID")
    def _():
        paths = S.build_output_paths(layout_root, "S6PqsZ65Mg4", "Implementing Undo - Computerphile", "Computerphile")
        want = layout_root / "computerphile" / "implementing-undo"
        return (paths["directory"] == want and paths["generated"] == want / "S6PqsZ65Mg4.generated.json"
                and S.title_name("Homa: The End of TCP for AI Clusters " + chr(0x2014) + " John Ousterhout")
                == "homa-end-tcp-ai-clusters" and S.title_name("Hackbots | DEF CON 34 | Masterclass") == "hackbots")

    @check("layout_long_title_refused", "a title giving more than 5 words asks for --name; --name names the folder")
    def _():
        title = "How to Use Unreal Engine's New Landscape System - Mesh Terrain Tutorial"
        named = S.build_output_paths(layout_root, "Lhj2LutYNjA", title, "Unreal Sensei", "unreal-mesh-terrain-landscape")
        return (_raises(lambda: S.build_output_paths(layout_root, "Lhj2LutYNjA", title, "Unreal Sensei"),
                        "how-use-unreal-engines-new-landscape-system, 7 words, more than 5; give --name")
                and named["directory"] == layout_root / "unreal-sensei" / "unreal-mesh-terrain-landscape"
                and _raises(lambda: S.build_output_paths(layout_root, vid, title, "C", "Not A Name"), "--name must be"))

    @check("layout_shared_channel", "one channel folder holds both videos; a name another video's folder has is "
                                    "refused, the title's or a given one")
    def _():
        first = S.build_output_paths(layout_root, vid, "Same title", "Example Channel")
        taken = frozenset([first["directory"].name])
        second = S.build_output_paths(layout_root, "lmnopqrstuv", "Same title", "Example Channel", "other-title",
                                    taken=taken)
        return (first["directory"].parent == second["directory"].parent == layout_root / "example-channel"
                and _raises(lambda: S.build_output_paths(layout_root, "lmnopqrstuv", "Same title", "C", taken=taken),
                            "already named same-title; give --name")
                and _raises(lambda: S.build_output_paths(layout_root, "lmnopqrstuv", "T", "C", "same-title",
                                                       taken=taken), "choose another --name"))

    @check("layout_channel_name", "a channel name without ASCII letters or digits asks for --channel-name")
    def _():
        named = S.build_output_paths(layout_root, vid, "A talk", "東京", channel_name="tokyo-talks")["directory"].parent
        return (_raises(lambda: S.build_output_paths(layout_root, vid, "A talk", "東京"), "give --channel-name")
                and named == layout_root / "tokyo-talks"
                and _raises(lambda: S.build_output_paths(layout_root, vid, "A talk", "東京", channel_name="Tokyo"),
                            "--channel-name must be"))

    @check("layout_title_no_words", "a title without ASCII words asks for --name, and the files keep their names")
    def _():
        bare = S.build_output_paths(layout_root, vid, "東京", "Example Channel", "tokyo-guide")
        names = {k: p.name for k, p in bare.items() if k != "directory"}
        want = {"manual": vid + ".manual.json", "generated": vid + ".generated.json", "comparison": vid + ".comparison.md"}
        return (_raises(lambda: S.build_output_paths(layout_root, vid, "東京", "Example Channel"), "give --name")
                and bare["directory"] == layout_root / "example-channel" / "tokyo-guide" and names == want)

    @check("layout_rejects_bad_id", "an ID that was not checked, or an unknown kind of file, is refused")
    def _():
        return (_raises(lambda: S.build_output_paths(layout_root, "../escape", "T", "C"), "of 11 characters")
                and _raises(lambda: S.transcript_artifact_name(vid, "unknown"), "Unknown"))

    @check("lookup_existing_folder", "a stored video is found by the ID its files carry, whatever its folder's name, "
                                     "and reused after a title and channel change")
    def _():
        root = temporary / "lookup"
        stored = root / "example-channel" / ("old-title_" + vid)
        stored.mkdir(parents=True)
        (stored / (vid + ".generated.json")).write_text("{}", encoding="utf-8", newline="\n")
        again = S.prepare_output_paths(root, vid, "New title", "Renamed Channel")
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
        refused = _raises(lambda: S.prepare_output_paths(root, vid, "T", "Example Channel"), "already in 2 folders")
        return (refused and S.find_existing_video_dir(root, "lmnopqrstuv") == other
                and not (root / "example-channel").exists())

    @check("lookup_empty_folder_reused", "a video folder a failed run left empty is reused, not counted as taken")
    def _():
        root = temporary / "lookup-empty"
        (root / "example-channel" / "title").mkdir(parents=True)
        again = S.prepare_output_paths(root, vid, "A title", "Example Channel")
        return again["directory"] == (root / "example-channel" / "title").resolve()

    @check("name_renames_stored", "--name on a stored video renames its folder and keeps its files; a name another "
                                  "folder holds is refused and nothing moves")
    def _():
        root = temporary / "rename"
        paths, _values = seeded("rename")
        other = root / "example-channel" / "other-talk"
        other.mkdir()
        (other / "lmnopqrstuv.generated.json").write_text("{}", encoding="utf-8", newline="\n")
        refused = _raises(lambda: S.prepare_output_paths(root, vid, "A title", "Example Channel", "other-talk"),
                          "choose another --name")
        kept = paths["directory"].is_dir()
        moved = S.prepare_output_paths(root, vid, "A title", "Example Channel", "undo-history-talk")
        return (refused and kept and moved["directory"].name == "undo-history-talk"
                and not paths["directory"].exists() and moved["generated"].read_text(encoding="utf-8") == "old generated")

    @check("metadata_fields", "transcript JSON keeps the channel ID and track kind")
    def _():
        meta = S.build_transcript(dict(english, kind="asr"), [], vid, "generated", "T", "東京", "UCabc_123")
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
        S.commit_staged_artifacts(paths, S.stage_artifacts(paths["directory"], {"generated": "new generated"}))
        return (paths["generated"].read_text(encoding="utf-8") == "new generated" and not paths["manual"].exists()
                and not paths["comparison"].exists() and not list(paths["directory"].glob(".yt-transcript-*.tmp")))

    @check("commit_rollback", "a failed replace restores every previous file")
    def _():
        paths, values = seeded("commit-failure")
        staged = S.stage_artifacts(paths["directory"], {"manual": "new manual", "generated": "new generated"})
        calls = []

        def fail_second_replace(source: str, destination: str) -> None:
            calls.append(source)
            if len(calls) == 2:
                raise OSError("injected replace failure")
            os.replace(source, destination)

        refused = _raises(lambda: S.commit_staged_artifacts(paths, staged, replace_func=fail_second_replace),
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

        refused = _raises(lambda: S.stage_artifacts(paths["directory"], {"manual": "m", "generated": "g"},
                                                  mkstemp_func=fail_second_stage), "injected stage failure")
        return refused and unchanged(paths, values)

    @check("fetch_failure", "a failed second track writes nothing")
    def _():
        paths, values = seeded("fetch-failure")
        status = patched(fetch_patches([snippets, S.TranscriptError("injected fetch failure")]),
                         lambda: S.main([vid, "--out-dir", str(temporary / "fetch-failure")]))
        return status == 1 and unchanged(paths, values)

    @check("build_failure", "a failed comparison writes nothing")
    def _():
        paths, values = seeded("build-failure")
        failing = mock.patch.object(module, "build_comparison", side_effect=S.TranscriptError("injected build failure"))
        status = patched(fetch_patches([snippets, snippets], [failing]),
                         lambda: S.main([vid, "--out-dir", str(temporary / "build-failure")]))
        return status == 1 and unchanged(paths, values)

    @check("fetch_writes_all", "both tracks and the comparison land in the channel and video folder as LF text")
    def _():
        out = temporary / "fetch-ok"
        fetched = patched(fetch_patches([snippets, snippets]),
                          lambda: S.fetch_video_transcripts("https://youtu.be/{0}?si=x".format(vid), out))
        expected = S.build_output_paths(out.resolve(), vid, "A title", "Example Channel")
        entries = fetched["artifacts"]
        placed = all(Path(e["path"]) == expected[e["artifact"]] and Path(e["path"]).is_file() for e in entries)
        lf = all(b"\r" not in Path(e["path"]).read_bytes() for e in entries)
        return [e["artifact"] for e in entries] == ["manual", "generated", "comparison"] and placed and lf

    @check("out_dir_required", "a fetch without --out-dir is refused before any request")
    def _():
        guard = mock.patch.object(module, "_caption_tracks", side_effect=AssertionError("network reached"))
        return patched([guard], lambda: S.main([vid])) == 2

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
    raise SystemExit(support.main(run_self_test))
