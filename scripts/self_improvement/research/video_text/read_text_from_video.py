#!/usr/bin/env python3
"""Read the text shown in one area of a video, frame by frame, into one log with the time each line was first seen.

Tesseract reads the area in every analyzed frame whose picture changed. The same line seen in many frames is one
entry, written once in the order the lines appeared, and its text is the reading most frames agree on. Nothing in the
tool belongs to one program, game or typeface. It needs Python 3.12 or newer with numpy (requirements.txt beside this
script), and ffmpeg, ffprobe and Tesseract with the language asked for. It looks for them first and, when one is
missing, says which and how to get it (exit status 3) instead of starting. --check does only that. It installs nothing.

Usage (run the script by its path, with the interpreter named):
  python read_text_from_video.py <video> [<video> ...] --output <folder> [options]
  python read_text_from_video.py --check [<video> ...]

--output is required for a reading, so the script never chooses a location itself. Results: text_from_video.log,
text_from_video_lines.jsonl, text_from_video_frames.jsonl, text_from_video_report.md and text_from_video_result.json.
The report and the result file hold absolute paths. Exit status: 0 done, 1 the reading failed, 2 the command line is
wrong, 3 a requirement is missing.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

try:
    import numpy as np
except ImportError:  # the requirements check reports it
    np = None

TOOL_MAP = {
    "tags": ["design"],
    "lint": "none",
    "usage": "references/text-from-video.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

TOOL = "read_text_from_video.py"
EXIT_DONE, EXIT_FAILED, EXIT_USAGE, EXIT_MISSING = 0, 1, 2, 3
HIDDEN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
REQUIREMENTS_FILE = Path(__file__).resolve().parent / "requirements.txt"
LAYOUT = {"block": "6", "sparse": "11", "column": "4", "line": "7"}

EPILOG = """\
HOW IT READS
  Tesseract reads the area in each analyzed frame whose picture changed. A line seen in many frames is one entry; its
  text is the reading most frames agree on. Expect Tesseract's mistakes, and runs of spaces read as one. A line gone
  for more than two analyzed frames that comes back is listed again.

RESULTS
  text_from_video.log            every line once, in order of appearance: <time> then the text
  text_from_video_lines.jsonl    one record per line: frames, place, confidence, other readings
  text_from_video_frames.jsonl   what was read in each frame, for text that changes in place, such as a counter
  text_from_video_report.md      what was run, what was found, what needs a look
  text_from_video_result.json    the same for a program

EXIT STATUS
  0 done   1 the reading failed   2 the command line is wrong   3 a requirement is missing
"""


class UsageError(Exception):
    """A wrong command line: exit status 2."""


class ToolError(Exception):
    """The reading failed: exit status 1."""


# ---- small helpers ------------------------------------------------------------------------------------------------
def jsround(x: float) -> int:
    """Round half up, as JavaScript's Math.round does; Python's round() rounds half to even."""
    return math.floor(x + 0.5)


def js_str(x) -> str:
    """A number as JavaScript writes it: whole numbers without a decimal point."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return repr(x) if isinstance(x, float) else str(x)


def jsonable(value):
    """Whole floats become ints and tuples lists, so the JSON reads as the numbers it holds."""
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if np is not None and isinstance(value, np.integer):
        return int(value)
    if np is not None and isinstance(value, np.floating):
        value = float(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def dump_json(value, indent=None) -> str:
    if indent is None:
        return json.dumps(jsonable(value), ensure_ascii=False, separators=(",", ":"))
    return json.dumps(jsonable(value), ensure_ascii=False, indent=indent)


def write_text(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def offset_text(seconds: float) -> str:
    ms = jsround(seconds * 1000)
    return "+%02d:%02d:%02d.%03d" % (ms // 3600000, (ms // 60000) % 60, (ms // 1000) % 60, ms % 1000)


def iso_from_ms(ms: int) -> str:
    moment = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(milliseconds=ms)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (ms % 1000)


def run_hidden(args: list, timeout: float | None = None, capture_text: bool = True, env=None):
    """Run a program without a console window, capturing its output; an OSError becomes returncode -1."""
    try:
        return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=capture_text,
                              encoding="utf-8" if capture_text else None, errors="replace" if capture_text else None,
                              timeout=timeout, creationflags=HIDDEN, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return SimpleNamespace(returncode=-1, stdout="" if capture_text else b"", stderr=str(exc))


def edit_distance(a: str, b: str, limit: int) -> int:
    """Edit distance, giving up (returning limit + 1) as soon as it must exceed the limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        current = [i] + [0] * len(b)
        least = i
        ca = a[i - 1]
        for j in range(1, len(b) + 1):
            v = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (0 if ca == b[j - 1] else 1))
            current[j] = v
            if v < least:
                least = v
        if least > limit:
            return limit + 1
        previous = current
    return previous[len(b)]


def write_grey(path: Path, width: int, height: int, pixels: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(("P5\n%d %d\n255\n" % (width, height)).encode("ascii"))
        handle.write(pixels)


def parallelism() -> int:
    count = os.process_cpu_count() if hasattr(os, "process_cpu_count") else os.cpu_count()
    return max(1, min(12, (count or 1) - 2))


# ---- command line -------------------------------------------------------------------------------------------------
class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(prog=TOOL, description=__doc__.splitlines()[0], epilog=EPILOG,
                    formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("videos", nargs="*", metavar="video", help="the video files to read")
    what = parser.add_argument_group("what to read")
    what.add_argument("--region", action="append", metavar="X,Y,WIDTH,HEIGHT",
                      help="the area to read, in pixels or with %% as a share of the picture; may be given again, and "
                           "each area is read on its own (default: the whole picture)")
    what.add_argument("--region-resolution", metavar="SIZE",
                      help="the picture size the pixel numbers of --region were measured on, such as 3840x2160; they are "
                           "scaled to each video's own size")
    what.add_argument("--frame-step", metavar="N", help="analyze one frame in every N (default 1)")
    what.add_argument("--from", dest="from_", metavar="SECONDS", help="read from this second of each video")
    what.add_argument("--to", metavar="SECONDS", help="read up to this second of each video")
    what.add_argument("--start", action="append", metavar="TIME",
                      help="the clock time of a video's first frame, such as 2026-01-31T18:05:00Z, once per video, "
                           "in order; times are then clock times instead of counted from the video's start")
    where = parser.add_argument_group("where the results go")
    where.add_argument("-o", "--output", metavar="FOLDER",
                       help="the folder for the results, required for a reading: a text_from_video folder inside the "
                            "video's folder in the research store, $RESEARCH")
    where.add_argument("-f", "--force", action="store_true", help="replace results already in the output folder")
    how = parser.add_argument_group("how to read")
    how.add_argument("--language", metavar="CODE", help="Tesseract language, such as eng or eng+deu (default eng)")
    how.add_argument("--text", choices=["auto", "light", "dark"],
                     help="whether the text is lighter or darker than what is behind it (default auto)")
    how.add_argument("--layout", choices=["block", "sparse", "column", "line"],
                     help="Tesseract page segmentation 6, 11, 4 or 7 (default block)")
    how.add_argument("--scale", metavar="N",
                     help="enlarge the area 1 to 6 times before reading (default 2 up to 4 megapixels, else 1)")
    how.add_argument("--min-confidence", metavar="0-100", help="drop lines Tesseract is less sure of (default 40)")
    how.add_argument("--min-frames", metavar="N", help="drop lines seen in fewer analyzed frames (default 1)")
    programs = parser.add_argument_group("programs")
    programs.add_argument("--ffmpeg", metavar="FILE", help="use this ffmpeg (else FFMPEG_PATH, the PATH, the usual folders)")
    programs.add_argument("--ffprobe", metavar="FILE", help="use this ffprobe (else FFPROBE_PATH, the PATH, the usual folders)")
    programs.add_argument("--tesseract", metavar="FILE",
                          help="use this Tesseract (else TESSERACT_PATH, the PATH, the usual folders)")
    programs.add_argument("--tessdata", metavar="FOLDER", help="the folder with Tesseract's language data")
    programs.add_argument("--software-decode", action="store_true", help="do not ask ffmpeg for hardware decoding")
    other = parser.add_argument_group("other")
    other.add_argument("--check", action="store_true", help="check the requirements, report, and stop")
    other.add_argument("--json", action="store_true", help="print the result, or the check, as JSON on standard output")
    other.add_argument("-q", "--quiet", action="store_true", help="no progress messages")
    return parser


NUMBER = re.compile(r"^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*$")
REGION_PART = re.compile(r"^(\d+(?:\.\d+)?)(%?)$")


def parse_start(text: str) -> int:
    """A clock time as milliseconds since 1970; a time without a zone is local time."""
    try:
        moment = dt.datetime.fromisoformat(text.strip())
    except ValueError:
        raise UsageError('--start takes a time such as 2026-01-31T18:05:00Z; got "%s".' % text) from None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return jsround(moment.timestamp() * 1000)


def read_command_line(argv: list) -> SimpleNamespace:
    v = build_parser().parse_args(argv)

    def number(name, raw, fallback, low=-math.inf, high=math.inf, whole=False):
        if raw is None:
            return fallback
        value = float(raw) if NUMBER.match(raw) else math.nan
        if not math.isfinite(value) or value < low or value > high or (whole and not value.is_integer()):
            raise UsageError("--%s must be %s%s%s; got \"%s\"." % (
                name, "a whole number" if whole else "a number", " of at least %s" % js_str(low) if low > -math.inf else "",
                " and at most %s" % js_str(high) if high < math.inf else "", raw))
        return int(value) if whole else value

    regions = []
    for text in v.region or []:
        parts = [REGION_PART.match(p.strip()) for p in text.split(",")]
        if len(parts) != 4 or not all(parts):
            raise UsageError('--region takes four numbers, x,y,width,height, each in pixels or with %% for a share of '
                             'the picture; got "%s".' % text)
        regions.append([{"value": float(p.group(1)), "percent": p.group(2) == "%"} for p in parts])
    if not regions:
        regions.append(None)  # the whole picture
    region_resolution = None
    if v.region_resolution is not None:
        m = re.match(r"^(\d+)[xX](\d+)$", v.region_resolution)
        if not m or not int(m.group(1)) or not int(m.group(2)):
            raise UsageError('--region-resolution takes a picture size such as 3840x2160; got "%s".' % v.region_resolution)
        region_resolution = {"w": int(m.group(1)), "h": int(m.group(2))}
    starts = [parse_start(text) for text in v.start or []]
    if starts and len(starts) != len(v.videos):
        raise UsageError("--start was given %d times for %d videos; give it once per video, in order, or not at all."
                         % (len(starts), len(v.videos)))
    s = SimpleNamespace(
        check=v.check, json=v.json, quiet=v.quiet, force=v.force, videos=list(v.videos),
        starts=starts, output=v.output, regions=regions, region_resolution=region_resolution,
        step=number("frame-step", v.frame_step, 1, low=1, whole=True), from_=number("from", v.from_, 0.0, low=0),
        to=number("to", v.to, None, low=0), language=v.language or "eng", text_is=v.text or "auto",
        layout=v.layout or "block", scale=number("scale", v.scale, None, low=1, high=6),
        min_confidence=number("min-confidence", v.min_confidence, 40.0, low=0, high=100),
        min_frames=number("min-frames", v.min_frames, 1, low=1, whole=True),
        programs={"ffmpeg": v.ffmpeg, "ffprobe": v.ffprobe, "tesseract": v.tesseract}, tessdata=v.tessdata,
        software_decode=v.software_decode)
    if s.to is not None and s.to <= s.from_:
        raise UsageError("--to (%s) must be later than --from (%s)." % (js_str(s.to), js_str(s.from_)))
    if not s.check:
        if not s.videos:
            raise UsageError("No video was given.")
        if not s.output:
            raise UsageError("--output is required: name the folder for the results, a text_from_video folder "
                             "inside the video's folder in the research store, $RESEARCH.")
    return s


# ---- requirements -------------------------------------------------------------------------------------------------
INSTALL = {
    "win32": {"ffmpeg": "winget install --id Gyan.FFmpeg -e", "tesseract": "winget install --id UB-Mannheim.TesseractOCR -e", "note": ""},
    "darwin": {"ffmpeg": "brew install ffmpeg", "tesseract": "brew install tesseract", "note": ""},
    "linux": {"ffmpeg": "sudo apt install ffmpeg", "tesseract": "sudo apt install tesseract-ocr",
              "note": " (Debian and Ubuntu; other systems use their own package manager)"},
}


def is_file(path) -> bool:
    try:
        return bool(path) and os.path.isfile(path)
    except (OSError, ValueError):
        return False


def usual_places(name: str) -> list:
    exe = name + ".exe" if os.name == "nt" else name
    if os.name == "nt":
        roots = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA") and os.path.join(os.environ["LOCALAPPDATA"], "Programs")]
        roots = [r for r in roots if r]
        places = [os.path.join(r, "Tesseract-OCR", exe) for r in roots] if name == "tesseract" \
            else [os.path.join(r, "ffmpeg", "bin", exe) for r in roots]
        if os.environ.get("LOCALAPPDATA"):
            places.append(os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "WinGet", "Links", exe))
        return places
    return [os.path.join(d, exe) for d in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/snap/bin")]


def locate(name: str, flag_value, variable: str) -> dict:
    if flag_value:
        if is_file(flag_value):
            return {"file": flag_value, "from": "the --%s option" % name}
        return {"file": None, "why": 'the --%s option names "%s", which is not a file' % (name, flag_value)}
    from_variable = os.environ.get(variable)
    if from_variable:
        if is_file(from_variable):
            return {"file": from_variable, "from": "the environment variable " + variable}
        return {"file": None, "why": 'the environment variable %s names "%s", which is not a file' % (variable, from_variable)}
    on_path = shutil.which(name)
    if on_path:
        return {"file": on_path, "from": "the PATH"}
    for place in usual_places(name):
        if is_file(place):
            return {"file": place, "from": "its usual folder"}
    return {"file": None, "why": "it is not on the PATH and not in its usual folders"}


def first_line(file: str, args: list) -> dict:
    run = run_hidden([file] + args, timeout=20)
    lines = [line.strip() for line in ((run.stdout or "") + "\n" + (run.stderr or "")).splitlines() if line.strip()]
    if run.returncode == -1 and not lines:
        lines = ["it could not be started"]
    return {"ok": run.returncode == 0, "text": lines[0] if lines else "", "all": lines}


def probe_video(ffprobe: str, file: str) -> dict:
    run = run_hidden([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                      "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames,duration:stream_side_data=rotation:"
                      "stream_tags=rotate:format=duration",
                      "-of", "json", file], timeout=60)
    if run.returncode != 0:
        return {"error": ((run.stderr or "ffprobe could not read it").strip().splitlines() or ["ffprobe could not read it"])[0]}
    try:
        data = json.loads(run.stdout)
    except ValueError:
        return {"error": "ffprobe gave no usable answer"}
    stream = (data.get("streams") or [None])[0]
    if not stream or not stream.get("width"):
        return {"error": "it has no picture stream"}

    def rate(text):
        try:
            a, b = (float(p) for p in str(text or "").split("/"))
        except ValueError:
            return 0.0
        return a / b if a > 0 and b > 0 else 0.0

    def num(text):
        try:
            value = float(text)
        except (TypeError, ValueError):
            return 0.0
        return value if math.isfinite(value) else 0.0

    fps = rate(stream.get("avg_frame_rate")) or rate(stream.get("r_frame_rate"))
    if not fps:
        return {"error": "its frame rate is not stated"}
    duration = num(stream.get("duration")) or num((data.get("format") or {}).get("duration")) or 0.0
    frames = int(num(stream.get("nb_frames"))) or jsround(duration * fps)
    nominal = rate(stream.get("r_frame_rate"))
    # ffmpeg turns a video whose display matrix or rotate tag says so, so the frames it gives are that size.
    turns = [item.get("rotation") for item in stream.get("side_data_list") or [] if isinstance(item, dict)]
    turns.append((stream.get("tags") or {}).get("rotate"))
    turned = any(abs(int(num(turn))) % 180 == 90 for turn in turns)
    width, height = (int(stream["height"]), int(stream["width"])) if turned else (int(stream["width"]), int(stream["height"]))
    return {"width": width, "height": height, "fps": fps, "frames": frames,
            "duration": duration, "uneven_rate": nominal > 0 and abs(nominal - fps) / fps > 0.01}


def check_requirements(s: SimpleNamespace) -> dict:
    items = []
    hints = INSTALL.get(sys.platform, INSTALL["linux"])

    def add(name, found, detail, fix=""):
        items.append({"name": name, "found": bool(found), "detail": detail, "fix": fix})

    python_ok = sys.version_info >= (3, 12)
    add("Python 3.12 or newer", python_ok, "this is Python %d.%d.%d" % sys.version_info[:3],
        "" if python_ok else "Run the tool with Python 3.12 or newer.")
    numpy_ok = np is not None and int(np.__version__.split(".")[0]) >= 2
    add("numpy 2 or newer", numpy_ok, "numpy %s" % np.__version__ if np is not None else "numpy cannot be imported",
        "" if numpy_ok else 'Install it into this Python: "%s" -m pip install -r "%s"' % (sys.executable, REQUIREMENTS_FILE))
    programs = {}
    for name, variable in (("ffmpeg", "FFMPEG_PATH"), ("ffprobe", "FFPROBE_PATH"), ("tesseract", "TESSERACT_PATH")):
        place = locate(name, s.programs.get(name), variable)
        fix = "Install it: %s%s. Or name the program with --%s or the environment variable %s." % (
            hints["ffmpeg" if name == "ffprobe" else name], hints["note"], name, variable)
        if not place["file"]:
            add(name, False, place["why"], fix)
            continue
        version = first_line(place["file"], ["--version" if name == "tesseract" else "-version"])
        if not version["ok"]:
            add(name, False, "%s does not run: %s" % (place["file"], version["text"]), fix)
            continue
        programs[name] = place["file"]
        add(name, True, "%s (%s, from %s)" % (version["text"], place["file"], place["from"]))
    if "tesseract" in programs:
        listed = first_line(programs["tesseract"], (["--tessdata-dir", s.tessdata] if s.tessdata else []) + ["--list-langs"])
        languages = [line for line in listed["all"][1:] if re.match(r"^[\w/-]+$", line)]
        missing = [lang for lang in s.language.split("+") if lang not in languages]
        if not listed["ok"]:
            detail = "Tesseract could not list its languages%s: %s" % (" in " + s.tessdata if s.tessdata else "", listed["text"])
        elif missing:
            detail = "missing: %s; present: %s" % (", ".join(missing), ", ".join(languages) or "none")
        else:
            detail = "present" + (" in " + s.tessdata if s.tessdata else "")
        add('Tesseract language data for "%s"' % s.language, listed["ok"] and not missing, detail,
            "Put %s from https://github.com/tesseract-ocr/tessdata_best in a folder and name that folder with --tessdata%s"
            % (", ".join(lang + ".traineddata" for lang in (missing or [s.language])),
               ", or install the package tesseract-ocr-<language>." if sys.platform.startswith("linux") else "."))
    videos = []
    for file in s.videos:
        if not is_file(file):
            add("video " + file, False, "there is no such file", "Check the path.")
            continue
        if "ffprobe" not in programs:
            continue
        info = probe_video(programs["ffprobe"], file)
        if "error" in info:
            add("video " + file, False, info["error"], "Give a video file that ffprobe can read.")
        else:
            videos.append(SimpleNamespace(file=file, key_frames=0, times=None, **info))
            add("video " + file, True, "%dx%d, %s frames a second, %d frames"
                % (info["width"], info["height"], js_str(jsround(info["fps"] * 1000) / 1000), info["frames"]))
    return {"ok": all(item["found"] for item in items), "items": items, "programs": programs, "videos": videos}


def requirements_text(check: dict) -> str:
    out = ["Requirements of %s:" % TOOL]
    for item in check["items"]:
        out.append("  %s%s: %s" % ("found    " if item["found"] else "MISSING  ", item["name"], item["detail"]))
        if not item["found"] and item["fix"]:
            out.append("           Fix: " + item["fix"])
    missing = sum(1 for item in check["items"] if not item["found"])
    out.append("Everything needed is here." if check["ok"] else "Not started: %d requirement(s) missing." % missing)
    return "\n".join(out)


# ---- times --------------------------------------------------------------------------------------------------------
TIME_PART = re.compile(r"^-?\d+(\.\d+)?$")
FLAGS_PART = re.compile(r"^[A-Z_]+$")


def parse_packets(text: str):
    """From ffprobe's packet list (pts_time and flags, CSV): the key frame count and each shown frame's time, or None."""
    key_frames = 0
    shown = []
    for line in text.split("\n"):
        parts = line.strip().split(",")
        flags = next((p for p in parts if FLAGS_PART.match(p)), None)
        if flags is None or "D" in flags:
            continue
        if "K" in flags:
            key_frames += 1
        moment = next((p for p in parts if TIME_PART.match(p)), None)
        if moment is not None:
            shown.append(float(moment))
    if len(shown) < 2:
        return key_frames, None
    shown.sort()
    return key_frames, [t - shown[0] for t in shown]


def read_packets(env: SimpleNamespace, video: SimpleNamespace) -> None:
    """Reads from a video's packets, without decoding anything, when each frame is shown and how many key frames there
    are. Videos do not all keep a steady frame rate, so the frame number alone does not give the time."""
    video.key_frames = 0
    video.times = None
    run = run_hidden([env.programs["ffprobe"], "-v", "error", "-select_streams", "v:0", "-show_entries",
                      "packet=pts_time,flags", "-of", "csv=p=0", video.file], timeout=600)
    if run.returncode != 0 or not run.stdout:
        return
    video.key_frames, video.times = parse_packets(run.stdout)
    if video.times is not None:
        video.frames = len(video.times)


def seconds_at(video, frame: int) -> float:
    times = video.times
    if not times:
        return frame / video.fps
    return times[frame] if frame < len(times) else times[-1] + (frame - len(times) + 1) / video.fps


def frame_at(video, seconds: float) -> int:
    """The number of the first frame shown at or after the given second."""
    times = video.times
    if not times:
        return math.ceil(seconds * video.fps - 1e-6)
    low, high = 0, len(times)
    while low < high:
        mid = (low + high) >> 1
        if times[mid] < seconds - 1e-6:
            low = mid + 1
        else:
            high = mid
    return low


def time_of(rec, frame: int) -> str:
    if rec.start is None:
        return offset_text(seconds_at(rec.video, frame))
    return iso_from_ms(jsround(rec.start + seconds_at(rec.video, frame) * 1000))


def resolve_region(s, video, wanted) -> dict:
    if not wanted:
        if video.width < 8 or video.height < 8:   # a smaller picture would be cut to no pixels at all
            raise UsageError("%s is %dx%d pixels; text is read from pictures of at least 8x8."
                             % (video.file, video.width, video.height))
        return {"x": 0, "y": 0, "w": video.width, "h": video.height}
    size = [video.width, video.height, video.width, video.height]
    measured = [s.region_resolution["w"], s.region_resolution["h"]] * 2 if s.region_resolution else size
    x, y, w, h = (jsround((part["value"] / 100) * size[i] if part["percent"] else (part["value"] * size[i]) / measured[i])
                  for i, part in enumerate(wanted))
    region = {"x": min(max(0, x), video.width - 1), "y": min(max(0, y), video.height - 1)}
    region["w"] = min(w, video.width - region["x"])
    region["h"] = min(h, video.height - region["y"])
    if region["w"] < 8 or region["h"] < 8:
        raise UsageError("--region leaves an area of %dx%d pixels in %s (%dx%d); it must be at least 8x8."
                         % (region["w"], region["h"], video.file, video.width, video.height))
    return region


# ---- frames -------------------------------------------------------------------------------------------------------
def read_frames(env, job):
    """Gives the pixels of the area, one byte of brightness each, for every analyzed frame, in order. ffmpeg cuts 4:2:0
    video at even positions only, so an even-sided cut is read and the area taken from it in memory."""
    region, video, step = job["region"], job["video"], job["step"]
    cut_x = region["x"] - region["x"] % 2
    cut_y = region["y"] - region["y"] % 2
    cut_w = min(video.width - cut_x, region["x"] + region["w"] - cut_x + (region["x"] + region["w"] - cut_x) % 2)
    cut_h = min(video.height - cut_y, region["y"] + region["h"] - cut_y + (region["y"] + region["h"] - cut_y) % 2)
    cut_w -= cut_w % 2
    cut_h -= cut_h % 2
    w = min(region["w"], cut_w - (region["x"] - cut_x))
    h = min(region["h"], cut_h - (region["y"] - cut_y))
    filters = []
    if step > 1:
        filters.append("select='not(mod(n,%d))'" % step)
    filters += ["crop=%d:%d:%d:%d:exact=1" % (cut_w, cut_h, cut_x, cut_y), "format=gray"]
    args = [env.programs["ffmpeg"], "-v", "error", "-nostdin"]
    if not env.software_decode:
        args += ["-hwaccel", "auto"]
    if job.get("key_only"):
        args += ["-skip_frame", "nokey"]
    if job["from_"] > 0:
        args += ["-ss", js_str(job["from_"])]
    if job["to"] is not None:
        args += ["-to", js_str(job["to"])]
    args += ["-i", video.file, "-map", "0:v:0", "-vf", ",".join(filters)]   # the stream ffprobe measured
    args += ["-vsync", "passthrough"] if env.old_ffmpeg else ["-fps_mode", "passthrough"]
    args += ["-f", "rawvideo", "-"]
    try:
        child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 creationflags=HIDDEN, bufsize=0)
    except OSError as exc:
        raise ToolError("ffmpeg could not be started: %s" % exc) from None
    complaint = bytearray()

    def drain():
        for chunk in iter(lambda: child.stderr.read(4096), b""):
            if len(complaint) < 4000:
                complaint.extend(chunk)

    drainer = threading.Thread(target=drain, daemon=True)
    drainer.start()
    size = cut_w * cut_h
    skip_rows, skip_columns = region["y"] - cut_y, region["x"] - cut_x
    first_frame = frame_at(video, job["from_"])
    count = 0
    finished = False
    try:
        while True:
            whole = np.empty(size, dtype=np.uint8)
            view = memoryview(whole)
            filled = 0
            while filled < size:
                n = child.stdout.readinto(view[filled:])
                if not n:
                    break
                filled += n
            if filled < size:
                break
            data = whole.reshape(cut_h, cut_w)[skip_rows:skip_rows + h, skip_columns:skip_columns + w]
            yield SimpleNamespace(n=first_frame + count * step, data=np.ascontiguousarray(data), width=w, height=h)
            count += 1
        status = child.wait()
        drainer.join(timeout=5)
        finished = True
        if status != 0:
            said = " | ".join(bytes(complaint).decode("utf-8", "replace").strip().splitlines()[-3:])
            raise ToolError("ffmpeg stopped with status %d while reading %s%s" % (status, video.file, ": " + said if said else ""))
    finally:
        if not finished and child.poll() is None:
            child.kill()
            child.wait()
        child.stdout.close()


def frames_in_range(job) -> int:
    video = job["video"]
    if job["to"] is None:
        return max(1, jsround(video.frames - job["from_"] * video.fps))
    return max(1, jsround((job["to"] - job["from_"]) * video.fps))


def sample_frames(env, job, wanted: int):
    """About the wanted number of frames, spread over the video, for measuring. Key frames are used when the video has
    enough of them, because they can be had without decoding the frames between."""
    in_range = frames_in_range(job)
    keys = jsround((job["video"].key_frames or 0) * in_range / max(1, job["video"].frames))
    if keys >= min(wanted, 24):
        given = 0
        for frame in read_frames(env, dict(job, step=max(1, keys // wanted), key_only=True)):
            given += 1
            yield frame
        if given:
            return
    yield from read_frames(env, dict(job, step=max(1, in_range // wanted)))


def measure_polarity(frames) -> str:
    """Decides whether the text is lighter or darker than its surroundings: what covers most of the area is taken to
    be the surroundings."""
    total = 0
    n = 0
    for frame in frames:
        flat = frame.data.ravel()
        total += int(flat[::7].sum(dtype=np.int64))
        n += -(-flat.size // 7)
    return "dark" if n and total / n >= 128 else "light"


# ---- reading: Tesseract on every changed frame ---------------------------------------------------------------------
def run_tesseract(env, s, args: list):
    """Tesseract's standard output; one thread each, as many run side by side. A Tesseract that cannot be started or
    that fails stops the run with a ToolError, so a failure never reads as a frame without text."""
    command = [env.programs["tesseract"]] + args + (["--tessdata-dir", s.tessdata] if s.tessdata else []) + ["-l", s.language]
    environment = dict(os.environ, OMP_THREAD_LIMIT="1")
    try:
        run = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             creationflags=HIDDEN, env=environment)
    except OSError as exc:
        raise ToolError("Tesseract could not be started: %s" % exc) from None
    if run.returncode != 0:
        complaint = run.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ToolError("Tesseract failed (exit %d): %s" % (run.returncode, complaint[-1] if complaint else "no message"))
    return run.stdout.decode("utf-8", "replace")


def bilinear(values, out_h: int, out_w: int, scale: float):
    """Enlarge a picture of floats by bilinear sampling from pixel centres."""
    h, w = values.shape
    sy = np.minimum(h - 1, np.maximum(0, (np.arange(out_h) + 0.5) / scale - 0.5))
    y0 = np.floor(sy).astype(np.int64)
    y1 = np.minimum(h - 1, y0 + 1)
    fy = (sy - y0)[:, None]
    sx = np.minimum(w - 1, np.maximum(0, (np.arange(out_w) + 0.5) / scale - 0.5))
    x0 = np.floor(sx).astype(np.int64)
    x1 = np.minimum(w - 1, x0 + 1)
    fx = (sx - x0)[None, :]
    top_row = values[y0]
    bottom_row = values[y1]
    return (top_row[:, x0] * (1 - fx) + top_row[:, x1] * fx) * (1 - fy) + (bottom_row[:, x0] * (1 - fx) + bottom_row[:, x1] * fx) * fy


def tesseract_picture(data, scale: float, light_text: bool):
    """The area as Tesseract reads it: enlarged by scale, with light text turned dark on a light ground."""
    if scale == 1:
        picture = data
    else:
        h, w = data.shape
        picture = np.floor(bilinear(data.astype(np.float64), jsround(h * scale), jsround(w * scale), scale) + 0.5)
    if light_text:
        picture = 255 - picture
    return np.ascontiguousarray(picture, dtype=np.uint8)


def has_text(text: str) -> bool:
    """Two letters or digits at least, as a line of text has."""
    return sum(1 for char in text if char.isalpha() or char.isnumeric()) >= 2


def tesseract_lines(text: str, s, scale: float, region: dict) -> list:
    """The lines of one Tesseract TSV reading: words joined per line, with confidence and place in the video."""
    groups: dict = {}
    for line in text.splitlines():
        f = line.split("\t")
        if f[0] != "5" or len(f) < 12 or not "".join(f[11:]).strip():
            continue
        key = "%s.%s.%s" % (f[2], f[3], f[4])
        groups.setdefault(key, []).append({"x": int(f[6]), "y": int(f[7]), "w": int(f[8]), "h": int(f[9]),
                                           "conf": float(f[10]), "text": "\t".join(f[11:])})
    lines = []
    for words in groups.values():
        joined = " ".join(word["text"] for word in words).strip()
        confidence = sum(word["conf"] for word in words) / len(words)
        if not has_text(joined) or confidence < s.min_confidence:
            continue
        x = min(word["x"] for word in words)
        y = min(word["y"] for word in words)
        lines.append({"text": joined, "confidence": jsround(confidence),
                      "x": jsround(x / scale) + region["x"], "y": jsround(y / scale) + region["y"],
                      "w": jsround((max(word["x"] + word["w"] for word in words) - x) / scale),
                      "h": jsround((max(word["y"] + word["h"] for word in words) - y) / scale)})
    lines.sort(key=lambda line: (line["y"], line["x"]))
    return lines


def read_lines(env, job, s, work_dir: Path, say) -> dict:
    """Tesseract reads every analyzed frame whose picture changed, in up to 12 processes side by side; a frame counts
    as unchanged when at most 0.05% of every other pixel of every other row moved by more than 40."""
    light_text = job["text_is"] == "light"
    results = []
    workers = parallelism()
    last = None
    last_index = -1
    read = 0
    scale = 1
    began = time.monotonic()
    told = began
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        pending = set()
        for frame in read_frames(env, job):
            W, H = frame.width, frame.height
            scale = s.scale if s.scale is not None else (2 if W * H <= 4e6 else 1)
            index = len(results)
            data = frame.data
            if last is not None:
                changed = int(np.count_nonzero(np.abs(data[0::2, 0::2].astype(np.int16) - last[0::2, 0::2]) > 40))
                looked = -(-H // 2) * -(-W // 2)
                if changed <= 0.0005 * looked:
                    results.append({"n": frame.n, "same": last_index})
                    continue
            last = data.copy()
            last_index = index
            record = {"n": frame.n, "lines": []}
            results.append(record)
            picture = tesseract_picture(data, scale, light_text)
            path = work_dir / ("frame_%d.pgm" % index)
            write_grey(path, picture.shape[1], picture.shape[0], picture.tobytes())
            read += 1

            def reading(path=path, record=record, scale=scale):
                text = run_tesseract(env, s, [str(path), "stdout", "--psm", LAYOUT[s.layout], "-c", "tessedit_create_tsv=1"])
                record["lines"] = tesseract_lines(text, s, scale, job["region"])
                try:
                    path.unlink()
                except OSError:
                    pass

            pending.add(executor.submit(reading))
            if len(pending) >= workers:
                done, pending = concurrent.futures.wait(pending, return_when=concurrent.futures.FIRST_COMPLETED)
                for future in done:
                    future.result()
            if time.monotonic() - told > 10:
                told = time.monotonic()
                say("  frame %d of %d, pictures read %d, unchanged %d" % (frame.n, job["video"].frames, read, len(results) - read))
        for future in concurrent.futures.as_completed(pending):
            future.result()
    tracked = track_lines(results, s, job["step"])
    tracked["stats"] = {"analyzed": len(results), "picturesRead": read, "unchanged": len(results) - read, "scale": scale,
                        "seconds": jsround(time.monotonic() - began)}
    return tracked


def track_lines(results: list, s, step: int) -> dict:
    """One entry per line of text: a line read in this frame and in the one before, alike and in the same order, is
    the same line. A line that left for up to two frames and came back near its place continues its entry."""
    cache: dict = {}

    def alike(a: str, b: str) -> bool:
        if a == b:
            return True
        key = (a, b)
        known = cache.get(key)
        if known is None:
            allowed = math.floor(max(len(a), len(b)) * 0.2)
            known = edit_distance(a, b, allowed) <= allowed
            if len(cache) > 200000:
                cache.clear()
            cache[key] = known
        return known

    tracks, quiet, active, recent = [], [], [], []
    empty_since = None
    for index, frame in enumerate(results):
        lines = frame["lines"] if "same" not in frame else results[frame["same"]]["lines"]
        if not lines:
            if empty_since is None:
                empty_since = frame["n"]
        elif empty_since is not None:
            quiet.append({"from": empty_since, "until": frame["n"]})
            empty_since = None
        # the longest run of lines that are alike and in the same order, between the last frame and this one
        n, m = len(active), len(lines)
        table = [[0] * (m + 1) for _ in range(n + 1)]
        for i in range(n - 1, -1, -1):
            for j in range(m - 1, -1, -1):
                table[i][j] = table[i + 1][j + 1] + 1 if alike(active[i]["last_text"], lines[j]["text"]) \
                    else max(table[i + 1][j], table[i][j + 1])
        following = [None] * m
        i = j = 0
        while i < n and j < m:
            if alike(active[i]["last_text"], lines[j]["text"]) and table[i][j] == table[i + 1][j + 1] + 1:
                following[j] = active[i]
                active[i]["kept"] = index
                i += 1
                j += 1
            elif table[i + 1][j] >= table[i][j + 1]:
                i += 1
            else:
                j += 1
        for track in active:
            if track["kept"] != index:
                recent.append({"track": track, "at": index})
        recent = [r for r in recent if index - r["at"] <= 2]
        for position, line in enumerate(lines):
            track = following[position]
            if track is None:
                again = next((k for k, r in enumerate(recent) if alike(r["track"]["last_text"], line["text"])
                              and abs(r["track"]["last_y"] - line["y"]) <= 1.5 * line["h"]), -1)
                if again >= 0:
                    track = recent.pop(again)["track"]
                else:
                    track = {"first": frame["n"], "readings": {}, "seen": 0, "kept": -1,
                             "box": {"x": line["x"], "y": line["y"], "width": line["w"], "height": line["h"]}}
                    tracks.append(track)
                following[position] = track
            track["last"] = frame["n"]
            track["seen"] += 1
            track["last_text"] = line["text"]
            track["last_y"] = line["y"]
            track["kept"] = index
            reading = track["readings"].setdefault(line["text"], {"count": 0, "confidence": 0})
            reading["count"] += 1
            reading["confidence"] += line["confidence"]
        active = following
    if empty_since is not None and results:
        quiet.append({"from": empty_since, "until": results[-1]["n"] + step})
    found = []
    for track in tracks:
        if track["seen"] < s.min_frames:
            continue
        ranked = sorted(track["readings"].items(),
                        key=lambda item: (-item[1]["count"], -(item[1]["confidence"] / item[1]["count"])))
        found.append({"first": track["first"], "last": track["last"], "seen": track["seen"], "box": track["box"],
                      "text": ranked[0][0], "confidence": jsround(ranked[0][1]["confidence"] / ranked[0][1]["count"]),
                      "readings": [{"text": text, "frames": r["count"]} for text, r in ranked[:3]]})
    return {"lines": found, "quiet": quiet, "frames": results}


# ---- the whole reading --------------------------------------------------------------------------------------------
def read_video_text(s, say) -> dict:
    """Read every video and area and write the results."""
    check = check_requirements(s)
    if s.check or not check["ok"]:
        return {"status": EXIT_DONE if check["ok"] else EXIT_MISSING, "check": check}
    version = re.search(r"version (\d+)\.(\d+)", next(i for i in check["items"] if i["name"] == "ffmpeg")["detail"])
    env = SimpleNamespace(programs=check["programs"], software_decode=s.software_decode,
                          old_ffmpeg=bool(version) and (int(version.group(1)) < 5 or (int(version.group(1)) == 5 and int(version.group(2)) < 1)))
    for video in check["videos"]:
        read_packets(env, video)
    out_dir = Path(os.path.abspath(s.output))
    if (out_dir / "text_from_video.log").exists() and not s.force:
        raise UsageError("The output folder %s already holds results. Give another folder with --output, or pass "
                         "--force to replace them." % out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise UsageError("The output folder %s cannot be made: %s" % (out_dir, exc)) from None
    work_dir = Path(tempfile.mkdtemp(prefix="read-text-from-video-"))
    warnings: list = []
    recordings: list = []
    try:
        for video_index, video in enumerate(check["videos"]):
            for wanted in s.regions:
                region = resolve_region(s, video, wanted)
                area = "%d,%d,%d,%d" % (region["x"], region["y"], region["w"], region["h"])
                file = os.path.basename(video.file)
                rec = SimpleNamespace(video=video, region=region, area=area, file=file, fps=video.fps,
                                      number=video_index + 1,   # its place on the command line: names can repeat
                                      start=s.starts[video_index] if s.starts else None,
                                      name=file + (" area " + area if len(s.regions) > 1 else ""))
                job = {"video": video, "region": region, "step": s.step, "from_": s.from_, "to": s.to}
                say("%s: %dx%d, area %d,%d %dx%d, one frame in %d" % (rec.name, video.width, video.height, region["x"],
                                                                      region["y"], region["w"], region["h"], s.step))
                if not video.times and video.uneven_rate:
                    warnings.append(rec.name + ": the frame rate is not steady. Times are counted as frame number "
                                               "divided by the average rate and can be off.")
                rec.text_is = measure_polarity(sample_frames(env, job, 12)) if s.text_is == "auto" else s.text_is
                load = (frames_in_range(job) / s.step) * ((region["w"] * region["h"]) / 1e6)
                if load > 3000:
                    say("  note: %d frames of %dx%d pixels are to be read by Tesseract wherever the picture changed; a "
                        "higher --frame-step or a smaller --region is quicker" % (jsround(frames_in_range(job) / s.step),
                                                                                 region["w"], region["h"]))
                rec.read = read_lines(env, dict(job, text_is=rec.text_is), s, work_dir, say)
                say("  %d lines in %d pictures read" % (len(rec.read["lines"]), rec.read["stats"]["picturesRead"]))
                recordings.append(rec)
        result = write_results(s, check, recordings, out_dir, warnings)
        say("Done: %d lines. Report: %s" % (result["lines"], out_dir / "text_from_video_report.md"))
        for warning in warnings:
            say("Needs a look: " + warning)
        return {"status": EXIT_DONE, "check": check, "result": result}
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def write_results(s, check, recordings, out_dir: Path, warnings: list) -> dict:
    """The log and its companions."""
    log, side = [], []
    log.append("# Text read from video by %s (%s)." % (TOOL, ", ".join(dict.fromkeys(r.file for r in recordings))))
    log.append("# One line per line of text, in the order the lines appeared. Lines that start with # are notes of the "
               "tool, not text from the video.")
    log.append("# <time> is when the line was first SEEN: %s." % (
        "counted from the start of the video (+hours:minutes:seconds)" if any(r.start is None for r in recordings)
        else "the clock time given for the first frame plus the frame's place in the video"))
    log.append("# Each line follows the closing > after one space.")
    log.append("# Detail per line: text_from_video_lines.jsonl. What was run and what needs a look: "
               "text_from_video_report.md.")
    number = 0
    doubtful = 0
    for rec in recordings:
        log.append("# ==== %s (video %d), area %s (x,y,width,height), %d frames at %s a second, one in %d analyzed ===="
                   % (rec.file, rec.number, rec.area, rec.video.frames, js_str(jsround(rec.fps * 1000) / 1000), s.step))
        items = []
        for q in rec.read["quiet"]:
            if seconds_at(rec.video, q["until"]) - seconds_at(rec.video, q["from"]) >= 2:
                items.append({"frame": q["from"], "rank": 1, "note": "# no text was read from %s to %s"
                              % (time_of(rec, q["from"]), time_of(rec, q["until"]))})
        for line_id, line in enumerate(rec.read["lines"]):
            items.append({"frame": line["first"], "rank": 2, "id": line_id, "line": line})
        items.sort(key=lambda item: (item["frame"], item["rank"], item.get("id", 0)))
        for item in items:
            if "note" in item:
                log.append(item["note"])
                continue
            line = item["line"]
            number += 1
            if len(line["readings"]) > 1 and line["readings"][1]["frames"] * 2 >= line["readings"][0]["frames"]:
                doubtful += 1
            log.append("<%s> %s" % (time_of(rec, line["first"]), line["text"]))
            side.append({"number": number, "video": rec.file, "videoNumber": rec.number, "area": rec.area,
                         "firstFrame": line["first"],
                         "lastFrame": line["last"], "firstSeen": time_of(rec, line["first"]),
                         "seconds": jsround(seconds_at(rec.video, line["first"]) * 1000) / 1000,
                         "lastSeen": time_of(rec, line["last"]), "framesSeen": line["seen"], "place": line["box"],
                         "confidence": line["confidence"], "readings": line["readings"], "text": line["text"]})
    files = ["text_from_video.log", "text_from_video_lines.jsonl", "text_from_video_frames.jsonl",
             "text_from_video_report.md", "text_from_video_result.json"]
    write_text(out_dir / "text_from_video.log", "\n".join(log) + "\n")
    write_text(out_dir / "text_from_video_lines.jsonl", "".join(dump_json(record) + "\n" for record in side))
    frames = [dump_json({"video": rec.file, "videoNumber": rec.number, "area": rec.area, "frame": f["n"],
                         "time": time_of(rec, f["n"]), "lines": f["lines"]})
              for rec in recordings for f in rec.read["frames"] if "same" not in f]
    write_text(out_dir / "text_from_video_frames.jsonl", "".join(frame + "\n" for frame in frames))   # empty: no record

    result = {
        "ok": True, "tool": TOOL, "madeAt": iso_from_ms(int(time.time() * 1000)), "output": str(out_dir), "files": files,
        "lines": number, "linesToDoubt": doubtful,
        "videos": [{"number": r.number, "file": r.video.file, "width": r.video.width, "height": r.video.height, "framesPerSecond": r.fps,
                    "frames": r.video.frames, "area": r.region, "textIs": r.text_is,
                    "analyzedFrames": r.read["stats"]["analyzed"],
                    "picturesReadByTesseract": r.read["stats"]["picturesRead"]} for r in recordings],
        "warnings": warnings,
        "settings": {"frameStep": s.step, "from": s.from_, "to": s.to, "language": s.language, "layout": s.layout,
                     "minConfidence": s.min_confidence, "minFrames": s.min_frames},
        "requirements": check["items"],
    }
    write_text(out_dir / "text_from_video_result.json", dump_json(result, indent=2) + "\n")

    report = ["# Text read from video", "", "Made by `%s` on %s." % (TOOL, result["madeAt"]), "",
              "## Result", "", "- **Lines of text:** %d, in `text_from_video.log`." % number,
              "- **Lines to doubt:** %d (lines whose second reading is nearly as frequent as the first)." % doubtful, "",
              "## What needs a look", ""] + (["- " + w for w in warnings] if warnings else ["- Nothing."]) + [
              "", "## Videos", "",
              "| Video | Picture | Frames a second | Frames | Area read (x,y width x height) | Text is | Analyzed frames |",
              "| --- | --- | ---: | ---: | --- | --- | ---: |"]
    for v in result["videos"]:
        report.append("| `%s` | %dx%d | %s | %d | %d,%d %dx%d | %s | %d |" % (
            os.path.basename(v["file"]), v["width"], v["height"], js_str(jsround(v["framesPerSecond"] * 1000) / 1000),
            v["frames"], v["area"]["x"], v["area"]["y"], v["area"]["w"], v["area"]["h"], v["textIs"], v["analyzedFrames"]))
    report.append("")
    for rec in recordings:
        st = rec.read["stats"]
        report += [
            "### Video %d: %s" % (rec.number, rec.name), "",
            "- **Frames:** %d analyzed; Tesseract read %d, and %d showed the same picture as the frame before."
            % (st["analyzed"], st["picturesRead"], st["unchanged"]),
            "- **Lines:** %d. Enlarged %s times before reading; layout `%s`; lines under confidence %s dropped%s."
            % (len(rec.read["lines"]), js_str(st["scale"]), s.layout, js_str(s.min_confidence),
               ", and lines seen in fewer than %d analyzed frames" % s.min_frames if s.min_frames > 1 else ""), ""]
    report += ["## Settings", "",
               "- Frame step %d; from %s s%s; language `%s`." % (
                   s.step, js_str(s.from_), "" if s.to is None else " to %s s" % js_str(s.to), s.language),
               "- Frame times: " + ("the time stamps the video gives its frames." if all(r.video.times for r in recordings)
                                    else "frame number divided by the frame rate, where a video gave no usable time stamps."),
               "", "## Programs", ""] + ["- %s: %s" % (i["name"], i["detail"]) for i in check["items"] if not i["name"].startswith("video ")] + [
               "", "## Files", ""] + ["- `%s`" % f for f in files] + [""]
    write_text(out_dir / "text_from_video_report.md", "\n".join(report))
    return result


def main(argv=None) -> int:
    try:
        s = read_command_line(sys.argv[1:] if argv is None else argv)

        def say(text: str) -> None:
            if not s.quiet:
                print(text, file=sys.stderr, flush=True)

        outcome = read_video_text(s, say)
        if "result" not in outcome:
            check = outcome["check"]
            if s.json:
                print(json.dumps({"ok": check["ok"], "requirements": check["items"]}, indent=2, ensure_ascii=False))
            else:
                print(requirements_text(check), file=sys.stdout if check["ok"] else sys.stderr)
            return outcome["status"]
        if s.json:
            print(dump_json(outcome["result"], indent=2))
        else:
            print(Path(outcome["result"]["output"]) / "text_from_video.log")
        return EXIT_DONE
    except UsageError as exc:
        print("Error: %s\nTry: python %s --help" % (exc, TOOL), file=sys.stderr)
        return EXIT_USAGE
    except ToolError as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return EXIT_FAILED
    except OSError as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":
    raise SystemExit(main())
