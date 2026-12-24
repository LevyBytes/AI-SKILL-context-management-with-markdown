# Text from video

Open when reading the text shown in a video, such as a recorded console, terminal or log window, burned-in captions or an on-screen counter, into a log with the time each line first appeared: checking that ffmpeg and Tesseract are present, choosing the area, the frame step and where the results go, reading the log and the report, or running the script's self-test.

## When to use it

[The video text script](../scripts/self_improvement/research/video_text/read_text_from_video.py) reads the text in one or more areas of a video, frame by frame, with Tesseract, and writes every line of text once, in the order it appeared, with the time it was first seen. It suits a screen recording of a console, terminal or log window, captions burned into the picture, and a counter or clock on screen. Text read from a video's picture is research evidence of the same kind as a transcript, for a video whose text exists only on screen.

Speech needs a transcript instead, as [Self-improvement research](self-improvement-research.md) describes, and the text in one still picture needs only Tesseract run on that picture.

## Requirements

The script needs Python 3.12 or newer with numpy 2 or newer, which the `requirements.txt` beside it names, and ffmpeg, ffprobe and Tesseract with the language data asked for. It installs none of them. It looks for each program in this order: its option (`--ffmpeg`, `--ffprobe`, `--tesseract`), its environment variable (`FFMPEG_PATH`, `FFPROBE_PATH`, `TESSERACT_PATH`), the `PATH`, then the usual install folders of Windows, macOS and Linux. It starts each program it finds with its version option to prove it runs, and Tesseract must list every part of `--language` in `--list-langs`; `--tessdata` names another folder of language data.

`--check` checks all of that and each video named, prints every item as `found` or `MISSING`, each missing one with its reason and a one-line fix, and stops; with `--json` it prints `{ok, requirements: [{name, found, detail, fix}]}`. A reading runs the same check first and does not start while anything is missing. The fixes:

| Missing | Fix |
| --- | --- |
| numpy | `python -m pip install -r scripts/self_improvement/research/video_text/requirements.txt`, run with the Python that runs the script |
| ffmpeg or ffprobe | `winget install --id Gyan.FFmpeg -e`, `brew install ffmpeg` or `sudo apt install ffmpeg` |
| Tesseract | `winget install --id UB-Mannheim.TesseractOCR -e`, `brew install tesseract` or `sudo apt install tesseract-ocr` |
| A language | Its `.traineddata` file from [tessdata_best](https://github.com/tesseract-ocr/tessdata_best) in a folder named with `--tessdata`, or on Linux the package `tesseract-ocr-<language>` |

## Read a video

```text
python scripts/self_improvement/research/video_text/read_text_from_video.py --check <video>
python scripts/self_improvement/research/video_text/read_text_from_video.py <video> --region <x,y,width,height> --output <folder>
```

`--output` is required, so the script never chooses a location itself. For a video kept in the research store, give a `text_from_video/` folder inside the video's own folder, where everything built from one video belongs, as [Self-improvement research](self-improvement-research.md#saved-layout) says; otherwise give the task's work folder. Version control ignores both, and text read from someone else's video stays there. The script refuses a folder that already holds results, with exit status 2, unless `--force` is given.

Several videos can be read in one run, each with its own part of the log. `--start <time>` once per video, in order, such as `2026-01-31T18:05:00Z`, gives clock times instead of times from the video's start; a time without a zone is local time. `--json` prints the result file on standard output instead of the log's path, and `-q` stops the progress messages. `--help` lists every option.

## How it reads

- **Changed frames.** Tesseract reads the first analyzed frame and each later one whose picture changed. A frame counts as unchanged when, against the last frame Tesseract read, no more than 0.05% of the pixels looked at, every other pixel of every other row, changed by more than 40 brightness levels; it keeps that frame's reading.
- **One reading.** The area is enlarged 2 times when it holds up to 4 megapixels, and not above (`--scale` from 1 to 6 sets it), and light text is inverted to dark on light. Tesseract reads it as one block of text (`--layout block`; `sparse`, `column` and `line` are its page segmentation modes 11, 4 and 7), in up to 12 processes side by side. Its words are joined into lines; a line needs two letters or digits, and lines under confidence 40 are dropped (`--min-confidence`).
- **Following lines.** A line in one frame is the same line as one in the frame before when their texts differ in at most 20% of their characters and keep their order. A line gone for up to two analyzed frames that comes back near its place continues its entry; gone longer, it is listed again. Each line's text is the reading most frames agree on, and its record keeps the three most frequent readings. `--min-frames` drops lines seen in fewer analyzed frames.
- **Light or dark text.** `--text light` or `--text dark` says whether the text is lighter or darker than what is behind it. Without it, the mean brightness of about a dozen frames spread over the video decides, a light area meaning dark text. `--language` names Tesseract's language, such as `eng` or `eng+deu`.

## Choose the area and the frame step

- **The area.** `--region x,y,width,height` names the area to read, in pixels, or as a share of the picture when a number ends in `%`. Measure it on one frame, saved with `ffmpeg -ss <seconds> -i <video> -frames:v 1 frame.png`. When the numbers were measured on another picture size, `--region-resolution <width>x<height>` names that size and they are scaled to each video's own. `--region` may be given again, and each area is read on its own. Without it the whole picture is read.
- **Keep the area tight.** Take only the text: the console panel or the caption band. Tesseract reads shapes in a moving picture as text, and any change in the area has the frame read again.
- **The frame step.** `--frame-step <n>` analyzes one frame in every n; the default is every frame. A larger step is quicker, but first-seen times are only as fine as the step, and text that comes and goes between two analyzed frames is not seen. For a console, keep the step under the number of frames its quickest output takes to scroll through the whole area.
- **Part of a video.** `--from <seconds>` and `--to <seconds>` read only that part of each video.
- **Speed.** Every changed frame costs one Tesseract reading. With 12 processes, a 1280x480 terminal area of a 30 frames a second video took 27 seconds for 900 frames, of which Tesseract read 212, and a 3840x810 area of a 60 frames a second video took 247 seconds for 3,600 frames, of which it read 468. The script prints a note when a reading will be long, and a larger step or a smaller area is quicker.

## Results

| File | What it holds |
| --- | --- |
| `text_from_video.log` | Every line once, in order of appearance, after its time in `<>` and one space; lines that start with `#` are the script's notes |
| `text_from_video_lines.jsonl` | One record per line: its video's name and `videoNumber`, the video's place on the command line, which tells apart two videos of one name; its first and last frames and times, the frames that showed it, its place, confidence and up to three readings |
| `text_from_video_frames.jsonl` | What was read in each frame Tesseract read, for text that changes in place, such as a counter |
| `text_from_video_report.md` | What was run, what was found and what needs a look |
| `text_from_video_result.json` | The same for a program, with the requirements found |

A time is `+hours:minutes:seconds.milliseconds` from the video's start, taken from the time stamps of the video's packets, or a clock time with `--start`.

```text
# ==== proportional.mp4 (video 1), area 0,0,1280,720 (x,y,width,height), 360 frames at 30 a second, one in 1 analyzed ====
<+00:00:00.000> The quick brown fox jumps over the lazy dog
<+00:00:00.000> Waltz, bad nymph, for quick jigs vex
<+00:00:02.233> Pack my box with five dozen liquor jugs
```

Read these before relying on the log:

- **`# no text was read from <time> to <time>`:** no line passed for 2 seconds or more.
- **Lines to doubt**, counted in the report: lines whose second reading came in at least half as many frames as the first. Their records give the readings to compare.
- **`Needs a look:`** lines on standard error, and the report's `What needs a look`, name a video whose frame rate is not steady and gives no usable time stamps, so its times can be off.

Exit status: 0 done, 1 the reading failed, 2 the command line is wrong, 3 a requirement is missing. Standard output carries the log's path, or the result with `--json`. Standard error carries progress every 10 seconds, the note on a long reading and the `Needs a look:` lines.

## Before sharing results

The report and the result file record absolute paths: each video, the output folder and the programs found, which can hold a user name. Remove them, or share only the log, before publishing a sample.

## Self-test

`--self-test --work <empty folder>` runs the script's checks under that folder and removes its samples afterward. With no outside program it checks the command line, area scaling, frame times from the video's packets, rounding, telling light from dark text, preparing the picture Tesseract reads, turning Tesseract's word table into lines, following lines from frame to frame and the report of a missing requirement.

With ffmpeg 7 or newer and its `drawtext` filter, the system's Georgia, Arial, Times New Roman, Verdana and Segoe UI or their DejaVu or Liberation stand-ins, and Tesseract with English, it also makes a video of five lines in proportional typefaces, dark on light, and the same video negated, and reads them. The 5 lines must come in order with exact first frames and text within the script's own 20% likeness, at every frame and at one in 15. It also checks `--check` and the refusal of a folder that holds results. Without those programs or typefaces, the video cases are reported as skipped.

## Limits

- Tesseract's mistakes stay in the text, and runs of spaces are read as one. Shapes in a picture can be read as text.
- A scrolling console reads roughly. On two made terminal videos, of 1280x480 and 3840x810 areas, 103 of 177 rows and 167 of 392 rows came out exactly, among 297 and 456 entries, of which 191 and 292 match no row exactly. A row that Tesseract reads too differently from one frame to the next starts a new entry.
- Text that changes in place, such as a counter, stays one entry while each reading is alike to the one before, and the log shows its most frequent reading; `text_from_video_frames.jsonl` holds what was read in each frame.
- Text that comes and goes between two analyzed frames is not seen.
- Tested on Windows 11 with ffmpeg 8.1.1, Tesseract 5.4.0 and English text, on test videos of 1280x720 at 30 frames a second and 3840x2160 at 60, up to a minute long. Not run on a video: the program search on macOS and Linux, other languages, `--layout`, `--scale`, `--min-frames`, `--software-decode`, a video without a steady frame rate and ffmpeg older than 5.1.
