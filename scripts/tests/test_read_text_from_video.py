#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/video_text/read_text_from_video.py."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("self_improvement/research/video_text/read_text_from_video.py")

FONT_FOLDERS = [os.environ.get("WINDIR") and os.path.join(os.environ["WINDIR"], "Fonts"), "/System/Library/Fonts/Supplemental",
                "/Library/Fonts", "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation", "/usr/share/fonts/TTF"]


def find_font(*names: str):
    for folder in FONT_FOLDERS:
        for name in names:
            if folder and os.path.isfile(os.path.join(folder, name)):
                return os.path.join(folder, name)
    return None


def make_test_videos(ffmpeg: str, out_dir: Path) -> dict:
    """Makes two small videos whose text is known and returns what they show, or {"skip": reason}.
      proportional.mp4        five lines in proportional typefaces, dark on light, each on screen for known frames
      proportional_light.mp4  the same picture negated: light text on dark
    It needs ffmpeg 7 or newer with the drawtext filter and the system's typefaces."""
    in_filter = lambda file: "'" + file.replace("\\", "/").replace(":", "\\:") + "'"
    fonts = {
        "serif": find_font("georgia.ttf", "Georgia.ttf", "DejaVuSerif.ttf", "LiberationSerif-Regular.ttf"),
        "sans": find_font("arial.ttf", "Arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"),
        "times": find_font("times.ttf", "Times New Roman.ttf", "DejaVuSerif.ttf", "LiberationSerif-Regular.ttf"),
        "verdana": find_font("verdana.ttf", "Verdana.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"),
        "ui": find_font("segoeui.ttf", "Trebuchet MS.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"),
    }
    if not all(fonts.values()):
        return {"skip": "the typefaces for the test videos are not in the system's font folders"}
    (out_dir / "lines").mkdir(parents=True, exist_ok=True)

    def make(name: str, args: list) -> str | None:
        run = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-y"] + args, cwd=out_dir, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", creationflags=S.HIDDEN, stdin=subprocess.DEVNULL)
        return None if run.returncode == 0 else "%s: ffmpeg failed: %s" % (name, run.stderr.strip()[-300:])

    lines = [
        {"text": "The quick brown fox jumps over the lazy dog", "first": 0, "last": 119, "y": 70, "size": 40, "font": fonts["serif"]},
        {"text": "Pack my box with five dozen liquor jugs", "first": 67, "last": 239, "y": 190, "size": 36, "font": fonts["sans"]},
        {"text": "Sphinx of black quartz, judge my vow", "first": 152, "last": 359, "y": 310, "size": 44, "font": fonts["times"]},
        {"text": "Grumpy wizards make toxic brew: 0123456789", "first": 271, "last": 359, "y": 430, "size": 32, "font": fonts["verdana"]},
        {"text": "Waltz, bad nymph, for quick jigs vex", "first": 0, "last": 359, "y": 560, "size": 36, "font": fonts["ui"]},
    ]
    drawn = []
    for i, line in enumerate(lines):
        S.write_text(out_dir / "lines" / ("line_%d.txt" % i), line["text"])
        drawn.append("drawtext=fontfile=%s:textfile=lines/line_%d.txt:expansion=none:fontsize=%d:fontcolor=black:x=80:y=%d"
                     ":enable='between(n,%d,%d)'" % (in_filter(line["font"]), i, line["size"], line["y"], line["first"], line["last"]))
    S.write_text(out_dir / "proportional_filter.txt", ",\n".join(drawn) + ",\nformat=yuv420p\n")
    failed = make("proportional.mp4", ["-f", "lavfi", "-i", "color=c=0xE8E4D8:s=1280x720:r=30:d=12", "-/vf",
                                       "proportional_filter.txt", "-c:v", "libx264", "-crf", "18", "-g", "30", "proportional.mp4"]) \
        or make("proportional_light.mp4", ["-i", "proportional.mp4", "-vf", "negate,format=yuv420p", "-c:v", "libx264", "-crf",
                                           "18", "-g", "30", "proportional_light.mp4"])
    if failed:
        return {"skip": failed}
    return {"frames": 360, "lines": [{k: line[k] for k in ("text", "first", "last", "y")} for line in lines]}


def expected_lines(known: dict, step: int) -> list:
    """The lines a test video shows, each with the first analyzed frame it is on screen in, in order of appearance."""
    want = []
    for line in known["lines"]:
        frame = math.ceil(line["first"] / step) * step
        if frame <= line["last"]:
            want.append({"frame": frame, "y": line["y"], "text": line["text"]})
    want.sort(key=lambda w: (w["frame"], w["y"]))
    return want


def read_lines_file(path: Path) -> list:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_self_test(work: Path) -> int:
    """Run the self-test under work: cases on records made in memory, which need no outside program, and cases on
    videos made with ffmpeg and read with Tesseract, skipped when those are missing."""
    if S.np is None:
        print("FAILED   numpy: %s cannot import numpy; install %s into it" % (sys.executable, S.REQUIREMENTS_FILE))
        print("passed 0, failed 1, skipped 0")
        return 1
    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="read-text-from-video-test-", dir=work))
    checks: list = []

    def check(code: str, detail: str):
        def register(func):
            checks.append((code, detail, func))
            return func
        return register

    def usage_refused(argv: list) -> bool:
        try:
            S.read_command_line(argv)
        except S.UsageError:
            return True
        return False

    @check("command_line", "areas in pixels and in percent are read and the defaults set; a wrong area, scale, "
                           "confidence, layout, times or a missing --output are refused as usage errors")
    def _():
        s = S.read_command_line(["a.mp4", "--region", "10,20,300,40", "--region", "50%,0,25.5%,10%", "-o", "out"])
        good = s.regions[0][0] == {"value": 10.0, "percent": False} and s.regions[1][2] == {"value": 25.5, "percent": True}
        defaults = (s.step, s.scale, s.min_confidence, s.min_frames, s.layout, s.text_is, s.language) == \
            (1, None, 40.0, 1, "block", "auto", "eng")
        refused = all(usage_refused(argv) for argv in (
            ["a.mp4", "-o", "o", "--region", "1,2,3"], ["a.mp4", "-o", "o", "--from", "5", "--to", "4"],
            ["a.mp4", "b.mp4", "-o", "o", "--start", "2026-01-31T18:05:00Z"], ["-o", "o"], ["a.mp4"],
            ["a.mp4", "-o", "o", "--frame-step", "1.5"], ["a.mp4", "-o", "o", "--scale", "7"],
            ["a.mp4", "-o", "o", "--min-confidence", "101"], ["a.mp4", "-o", "o", "--layout", "grid"],
            ["a.mp4", "-o", "o", "--no-such-option"]))
        status = S.main(["a.mp4"]) == S.EXIT_USAGE
        return good and defaults and refused and status

    @check("region_scaling", "an area measured on another picture size is scaled; one in percent is a share; an area "
                             "past the edge is cut to it; an area under 8 by 8 pixels is refused")
    def _():
        video = SimpleNamespace(width=1920, height=1080, file="v.mp4")
        s = S.read_command_line(["v.mp4", "-o", "o", "--region", "0,40,3840,1000", "--region-resolution", "3840x2160"])
        scaled = S.resolve_region(s, video, s.regions[0]) == {"x": 0, "y": 20, "w": 1920, "h": 500}
        s = S.read_command_line(["v.mp4", "-o", "o", "--region", "60%,0,40%,35%"])
        share = S.resolve_region(s, video, s.regions[0]) == {"x": 1152, "y": 0, "w": 768, "h": 378}
        s = S.read_command_line(["v.mp4", "-o", "o", "--region", "1900,1000,100,100"])
        cut = S.resolve_region(s, video, s.regions[0]) == {"x": 1900, "y": 1000, "w": 20, "h": 80}
        s = S.read_command_line(["v.mp4", "-o", "o", "--region", "1915,0,100,100"])
        try:
            S.resolve_region(s, video, s.regions[0])
            small = False
        except S.UsageError:
            small = True
        whole = S.resolve_region(s, video, None) == {"x": 0, "y": 0, "w": 1920, "h": 1080}
        try:   # a whole picture under 8 by 8 pixels is refused too, before any frame is read
            S.resolve_region(s, SimpleNamespace(width=1, height=16, file="thin.mp4"), None)
            thin = False
        except S.UsageError:
            thin = True
        return scaled and share and cut and small and whole and thin

    @check("results_tell_videos_apart", "two videos of one name are told apart by their number in the log, both JSONL "
                                        "files and the result; a run with no line writes empty JSONL files")
    def _():
        def recording(number: int, path: str):
            video = SimpleNamespace(file=path, width=64, height=32, frames=10, fps=10.0, times=None)
            line = {"first": 0, "last": 2, "seen": 3, "box": [0, 0, 10, 10], "confidence": 90.0,
                    "readings": [{"text": "Hi", "frames": 3}], "text": "Hi"}
            read = {"lines": [line], "quiet": [], "frames": [{"n": 0, "lines": ["Hi"]}],
                    "stats": {"analyzed": 3, "picturesRead": 1, "unchanged": 2, "scale": 1}}
            return SimpleNamespace(video=video, region={"x": 0, "y": 0, "w": 64, "h": 32}, area="0,0,64,32",
                                   file=os.path.basename(path), fps=10.0, start=None, name=os.path.basename(path),
                                   number=number, read=read, text_is="dark")
        s = S.read_command_line(["a.mp4", "-o", "o"])
        two = temporary / "results-two"
        two.mkdir()
        result = S.write_results(s, {"items": []}, [recording(1, "a/recording.mp4"), recording(2, "b/recording.mp4")], two, [])
        lines = [json.loads(text) for text in (two / "text_from_video_lines.jsonl").read_text(encoding="utf-8").splitlines()]
        frames = [json.loads(text) for text in (two / "text_from_video_frames.jsonl").read_text(encoding="utf-8").splitlines()]
        log = (two / "text_from_video.log").read_text(encoding="utf-8")
        apart = ([r["videoNumber"] for r in lines] == [r["videoNumber"] for r in frames] == [1, 2]
                 and {r["video"] for r in lines} == {"recording.mp4"} and [v["number"] for v in result["videos"]] == [1, 2]
                 and "# ==== recording.mp4 (video 1), area" in log and "# ==== recording.mp4 (video 2), area" in log)
        none = temporary / "results-none"
        none.mkdir()
        quiet = recording(1, "a/recording.mp4")
        quiet.read = dict(quiet.read, lines=[], frames=[])
        S.write_results(s, {"items": []}, [quiet], none, [])
        empty = all((none / name).read_bytes() == b"" for name in ("text_from_video_lines.jsonl", "text_from_video_frames.jsonl"))
        return apart and empty

    @check("frame_times", "frame times come from the packets, decode-only packets left out, and from the frame rate "
                          "without them; times print as +h:m:s.ms or as clock times")
    def _():
        keys, times = S.parse_packets("0.033000,__\n0.000000,K_\n0.050000,_D\n0.066000,K_\n\n0.100000,__\n")
        packets = keys == 2 and times == [0.0, 0.033, 0.066, 0.1]
        video = SimpleNamespace(times=times, fps=30.0)
        timed = S.seconds_at(video, 2) == 0.066 and abs(S.seconds_at(video, 5) - (0.1 + 2 / 30)) < 1e-12 and S.frame_at(video, 0.05) == 2
        plain = SimpleNamespace(times=None, fps=30.0)
        steady = S.seconds_at(plain, 45) == 1.5 and S.frame_at(plain, 1.5) == 45 and S.frame_at(plain, 1.51) == 46
        texts = S.offset_text(3723.4567) == "+01:02:03.457" and S.offset_text(0) == "+00:00:00.000"
        rec = SimpleNamespace(start=S.parse_start("2026-01-31T18:05:00Z"), video=plain)
        clock = S.time_of(rec, 45) == "2026-01-31T18:05:01.500Z"
        return packets and timed and steady and texts and clock

    @check("rounding", "halves round up, and whole numbers print and store without a decimal point")
    def _():
        return (S.jsround(2.5) == 3 and S.jsround(-2.5) == -2 and S.jsround(0.49) == 0 and S.js_str(30.0) == "30"
                and S.js_str(29.97) == "29.97" and S.dump_json({"a": 5.0, "b": [1.5]}) == '{"a":5,"b":[1.5]}')

    @check("polarity", "light text on a dark ground and dark text on a light ground are told apart")
    def _():
        dark_ground = SimpleNamespace(data=S.np.full((40, 40), 30, dtype=S.np.uint8))
        light_ground = SimpleNamespace(data=S.np.full((40, 40), 230, dtype=S.np.uint8))
        return S.measure_polarity([dark_ground] * 3) == "light" and S.measure_polarity([light_ground] * 3) == "dark"

    @check("tesseract_picture", "light text is turned dark on a light ground before Tesseract reads it, dark text is "
                                "left as it is, and an area enlarged 2 times keeps the text where it was")
    def _():
        data = S.np.full((4, 6), 20, dtype=S.np.uint8)
        data[1:3, 1:3] = 220
        turned = S.tesseract_picture(data, 1, True)
        kept = S.tesseract_picture(data, 1, False)
        enlarged = S.tesseract_picture(data, 2, True)
        return (turned[0, 0] == 235 and turned[1, 1] == 35 and S.np.array_equal(kept, data)
                and enlarged.shape == (8, 12) and enlarged[0, 0] == 235 and enlarged[3, 3] < 128 and enlarged.dtype == S.np.uint8)

    @check("tesseract_tsv","Tesseract's words are joined per line with their mean confidence, placed in the video by "
                            "the enlargement and the area, and sorted top to bottom; lines with fewer than two letters "
                            "or digits, under the confidence limit or empty are dropped")
    def _():
        rows = ["level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
                "1\t1\t0\t0\t0\t0\t0\t0\t800\t200\t-1\t",
                "5\t1\t1\t1\t1\t1\t20\t100\t60\t20\t90\tSecond",
                "5\t1\t1\t1\t1\t2\t90\t102\t40\t20\t80\tline",
                "5\t1\t1\t1\t2\t1\t10\t40\t80\t24\t96\tFirst",
                "5\t1\t1\t1\t2\t2\t100\t40\t30\t24\t94\t1",
                "5\t1\t2\t1\t1\t1\t10\t160\t20\t20\t95\t.",
                "5\t1\t2\t1\t2\t1\t10\t180\t60\t20\t30\tfaint",
                "5\t1\t2\t1\t3\t1\t10\t190\t60\t20\t90\t   ",
                "5\t1\t3"]
        got = S.tesseract_lines("\n".join(rows), SimpleNamespace(min_confidence=40.0), 2, {"x": 5, "y": 7})
        return got == [{"text": "First 1", "confidence": 95, "x": 10, "y": 27, "w": 60, "h": 12},
                       {"text": "Second line", "confidence": 85, "x": 15, "y": 57, "w": 55, "h": 11}]

    @check("line_tracking", "a line read in many frames, unchanged frames included, is one entry with the reading most "
                            "frames agree on; a line gone for up to two frames continues its entry and one gone longer "
                            "starts a new one; a stretch without text is recorded; --min-frames drops short lines")
    def _():
        def line(text, y):
            return {"text": text, "confidence": 90, "x": 10, "y": y, "w": 100, "h": 20}

        first, second = "Build started", "Compiling module one"
        shown = [[line(first, 10)], None, [line(first, 10), line(second, 40)], [line("Bui1d started", 10), line(second, 40)],
                 [line(first, 10)], [line(first, 10), line(second, 40)], [], [], [line(second, 40)], [line(second, 40)],
                 [line(first, 10), line(second, 40)]]
        results = [{"n": n, "same": n - 1} if lines is None else {"n": n, "lines": lines} for n, lines in enumerate(shown)]
        tracked = S.track_lines(results, SimpleNamespace(min_frames=1), 1)
        entries = [(e["first"], e["last"], e["seen"], e["text"], [r["frames"] for r in e["readings"]]) for e in tracked["lines"]]
        whole = entries == [(0, 5, 6, first, [5, 1]), (2, 10, 6, second, [6]), (10, 10, 1, first, [1])]
        quiet = tracked["quiet"] == [{"from": 6, "until": 8}]
        short = [e["first"] for e in S.track_lines(results, SimpleNamespace(min_frames=2), 1)["lines"]] == [0, 2]
        return whole and quiet and short

    @check("requirements_missing", "a program that cannot be found is reported MISSING with a fix, and a reading then "
                                   "stops with exit status 3 before anything is written")
    def _():
        missing = str(temporary / "no-such-program.exe")
        s = S.read_command_line(["a.mp4", "-o", str(temporary / "never"), "--ffmpeg", missing, "--ffprobe", missing,
                               "--tesseract", missing])
        found = S.check_requirements(s)
        items = {item["name"]: item for item in found["items"]}
        reported = not found["ok"] and not items["ffmpeg"]["found"] and "Install it" in items["ffmpeg"]["fix"] \
            and "which is not a file" in items["tesseract"]["detail"]
        status = S.main(["a.mp4", "-o", str(temporary / "never"), "--ffmpeg", missing, "-q"]) == S.EXIT_MISSING
        return reported and status and not (temporary / "never").exists()

    # ---- cases on made videos ----
    programs = {name: S.locate(name, None, variable)["file"] for name, variable in
                (("ffmpeg", "FFMPEG_PATH"), ("ffprobe", "FFPROBE_PATH"), ("tesseract", "TESSERACT_PATH"))}
    known: dict = {}
    why_skipped = None
    if not all(programs.values()):
        why_skipped = "ffmpeg, ffprobe or Tesseract is not installed"
    elif "drawtext" not in S.run_hidden([programs["ffmpeg"], "-hide_banner", "-filters"], timeout=60).stdout:
        why_skipped = "this ffmpeg has no drawtext filter"
    elif "eng" not in S.first_line(programs["tesseract"], ["--list-langs"])["all"]:
        why_skipped = "Tesseract has no eng language data"
    else:
        known = make_test_videos(programs["ffmpeg"], temporary / "videos")
        why_skipped = known.get("skip")
    video_dir = temporary / "videos"

    def read(name: str, *options: str) -> dict:
        out = temporary / ("out_" + name + "_" + str(len(list(temporary.glob("out_*")))))
        argv = [str(video_dir / (name + ".mp4")), "-o", str(out), "-q"] + list(options)
        outcome = S.read_video_text(S.read_command_line(argv), lambda text: None)
        outcome["out"] = out
        return outcome

    def as_known(outcome: dict, step: int) -> bool:
        """The 5 lines in order, with exact first frames and text within the tool's own 20% likeness."""
        want = expected_lines(known, step)
        lines = read_lines_file(outcome["out"] / "text_from_video_lines.jsonl")
        return len(lines) == len(want) and all(
            w["frame"] == g["firstFrame"] and S.edit_distance(w["text"], g["text"], len(w["text"]) // 5) <= len(w["text"]) // 5
            for w, g in zip(want, lines))

    def on_video(code: str, detail: str):
        def register(func):
            def guarded():
                return None if why_skipped else func()
            checks.append((code, detail + ("" if not why_skipped else " (skipped: %s)" % why_skipped), guarded))
            return func
        return register

    @on_video("proportional_lines", "proportional.mp4 is measured as dark text, and its 5 lines come in order with exact "
                                    "first frames and text within the tool's own 20% likeness, also with --frame-step 15")
    def _():
        results = []
        for step in (1, 15):
            got = read("proportional", "--frame-step", str(step))
            results.append(got["result"]["videos"][0]["textIs"] == "dark" and as_known(got, step))
        return all(results)

    @on_video("light_text", "proportional_light.mp4, the same picture negated, is measured as light text and read the "
                            "same way")
    def _():
        got = read("proportional_light")
        return got["result"]["videos"][0]["textIs"] == "light" and as_known(got, 1)

    @on_video("check_and_refusal", "--check finds everything and exits 0; results already in the output folder are kept "
                                   "without --force (exit 2) and replaced with it")
    def _():
        checked = S.main(["--check", str(video_dir / "proportional.mp4")]) == S.EXIT_DONE
        out = temporary / "refusal"
        first = S.main([str(video_dir / "proportional.mp4"), "-o", str(out), "-q", "--to", "2"])
        again = S.main([str(video_dir / "proportional.mp4"), "-o", str(out), "-q", "--to", "2"])
        forced = S.main([str(video_dir / "proportional.mp4"), "-o", str(out), "-q", "--to", "2", "--force"])
        return checked and first == S.EXIT_DONE and again == S.EXIT_USAGE and forced == S.EXIT_DONE

    results = []
    quiet = open(os.devnull, "w", encoding="utf-8")
    real_stdout, real_stderr = sys.stdout, sys.stderr
    try:
        for code, detail, func in checks:
            began = time.monotonic()
            try:
                sys.stdout, sys.stderr = quiet, quiet
                outcome = func()
            except Exception as exc:  # an exception fails only its own check
                outcome, detail = False, "%s (%s: %s)" % (detail, type(exc).__name__, exc)
            finally:
                sys.stdout, sys.stderr = real_stdout, real_stderr
            status = "skipped" if outcome is None else "passed" if outcome else "failed"
            results.append((status, code, detail, time.monotonic() - began))
    finally:
        quiet.close()
        if os.path.commonpath((os.path.realpath(work), os.path.realpath(temporary))) == os.path.realpath(work):
            shutil.rmtree(temporary, ignore_errors=True)
    for status, code, detail, seconds in results:
        print("%-8s %s: %s [%.1f s]" % (status.upper(), code, detail, seconds))
    counts = {name: sum(1 for result in results if result[0] == name) for name in ("passed", "failed", "skipped")}
    print("passed {passed}, failed {failed}, skipped {skipped}".format(**counts))
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(support.main(run_self_test))
