# YTDL - batch downloader for YouTube

Version 0.1.0

![Search tab with the catalog list, counters, and the search field](img/screenshot.webp)

[Русская версия](README.ru.md)

Batch downloader for YouTube videos. It reads a JSON catalog, shows it on a full screen, and downloads the queue you build with [yt-dlp](https://github.com/yt-dlp/yt-dlp).

The catalog says which videos exist and what number each one has. The queue, exclusions, and download results live apart from it, in `state.json` next to the files. The next launch continues that queue and does not start the catalog over.

## Requirements

- Python 3.11 or newer
- `yt-dlp` and `ffmpeg` on `PATH`

`prompt_toolkit` is installed with the package. `yt-dlp` and `ffmpeg` are not: the program looks them up on `PATH` when a download starts.

## Install

From the project folder:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/ytdl
```

Use `python3 -m pip` if the `pip` command itself is not installed. After `source .venv/bin/activate`, run `ytdl` without the path.

### Windows

In PowerShell, from the project folder:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\ytdl
```

In Command Prompt the same commands work without the `.\` prefix: `.venv\Scripts\python` and `.venv\Scripts\ytdl`. Activate the environment with `.\.venv\Scripts\Activate.ps1` in PowerShell or `.venv\Scripts\activate.bat` in Command Prompt. If `py` is not found, use `python`. `yt-dlp` and `ffmpeg` still have to be on `PATH`. One way to install them is `winget install yt-dlp.yt-dlp` and `winget install Gyan.FFmpeg`. Open a new terminal after that so `PATH` is picked up.

## First run

1. Put one or more JSON catalogs in `data/`, or point `[paths].input` at a file or a folder.
2. Run `ytdl` with no command.
3. If there are several catalogs, pick a file on the first screen.
4. On Search, find the videos and press `Enter` to queue them.
5. Open Queue and press `Ctrl+R`.

With the default `[content]` profile the finished files are `downloads/<catalog-name>/<id>.mp4`, a separate best-audio file in its original container, `<id>.info.json`, and, when subtitles exist, `<id>.ru.srt`. The catalog name is the JSON file name without the extension.

## Where the catalog comes from

The path is chosen in this order:

1. `--source FILE`, when it is set. The file has to exist.
2. `[paths].input`, when that path is on disk. A file opens directly. A directory becomes the folder of sources.
3. The `data/` folder in the current working directory.

A folder contributes only `*.json` files, sorted by file name. One file opens directly. Several files show the picker on an interactive launch. A command without a screen (`start`, `status`, `queue`, and the rest) stops and asks for `--source`. An empty folder is the error `no json files in ...`.

`--source` and `--out` may appear before or after the command:

```bash
ytdl --source data/example.json status
ytdl start --source data/example.json --out /mnt/video --limit 5
```

## Screen

`ytdl` with no command opens a full screen. The counts sit at the top, then the tab badge and the list, then two hint lines and the `Search:` field.

The list fills the terminal and scrolls with the cursor. Page Up and Page Down move the cursor by 10 rows. Search filters whichever tab is open.

A row is a `*` or a space, the catalog number, and the title. The number is the same on every tab. A long title is cut to the terminal width.

### Status line

`Data` is the JSON file name. `Total` is how many videos remain after the date filter. `Queued` is the length of the queue among videos in that catalog, including the one downloading now. `Done`, `Failed`, and `Excluded` also count only videos in the current catalog.

### Tabs

Tab moves forward: Search, Queue, Done, Failed, Excluded. Shift+Tab moves backward. Changing tabs puts the cursor on the first row. Tab itself is not listed in the hints, apart from the jump to the next tab.

**Search** lists videos with status `pending`: not queued, not excluded, and not downloaded. Finished videos are not shown here. `Enter` puts the marked visible rows, or the row under the cursor, at the front of the queue. New rows are inserted in catalog-number order. If the first queued video is already downloading, the insert goes right after it. `Ctrl+E` moves the same rows to Excluded.

**Queue** is the download order. It is the `queue` array from `state.json`, and it is not the catalog order. Rows whose ids are outside the current catalog are left off this tab. `Delete` sends the marked rows back to Search. A video with status `downloading` stays where it is. `Ctrl+R` downloads the saved queue and switches the screen to Queue. While that download is running, this tab also shows `Ctrl+S` and `Ctrl+C`. Those two keys do nothing on the other tabs. Switching tabs, adding, and excluding still work during a download.

**Done** lists finished videos in catalog order. There are no marks and no `Delete`. The title uses `row_done`.

**Failed** lists errors, newest first. The title is followed by a short reason: `Video unavailable`, `Private video`, `Video removed`, `Bot check`, `Too many requests`, `Network problem`, or the start of the yt-dlp text, at most 80 characters. `Delete` appends the marked rows to the queue and clears the stored error.

**Excluded** lists videos hidden from Search, in catalog order. `Delete` sends them back to Search.

An empty filtered list says `No matches`.

### Search

The `Search:` field is always active. An empty query keeps the tab's own order.

Otherwise matches are ordered like this:

1. The whole phrase. A match closer to the start of the title ranks higher.
2. Every word of the query, each found anywhere in the title.
3. The query letters in order, with spaces removed, when the whole words are absent.

Equal scores then follow the catalog number, then the id. Case does not matter, `ё` matches `е`, and repeated spaces collapse. The matched piece of the title is bold yellow.

`Enter`, `Delete`, and `Ctrl+E` act on marked rows that are still visible after the filter. If none of the visible rows are marked, the row under the cursor is used.

### Marks

`Ctrl+Space` toggles `*` on the row under the cursor. `Ctrl+A` marks every visible row on the current tab. If those rows are already marked, `Ctrl+A` clears only them. A finished row cannot be marked. Marks are remembered by id and survive a tab change, but a command only sees the marks that are on screen after the search.

### Keys

| Key | Where | Action |
| --- | --- | --- |
| Up, Down | every tab | move the cursor by one row |
| Page Up, Page Down | every tab | move the cursor by 10 rows |
| Tab, Shift+Tab | every tab | next tab, previous tab |
| Ctrl+Space | except Done | mark the row |
| Ctrl+A | except Done | mark the visible rows, or clear them |
| Enter | Search | insert at the front of the queue |
| Ctrl+E | Search | move to Excluded |
| Delete | Queue | send back to Search |
| Delete | Failed | append to the queue |
| Delete | Excluded | send back to Search |
| Ctrl+R | Queue | start the download |
| Ctrl+S | Queue, while downloading | stop after the current video |
| Ctrl+C | Queue, while downloading | abort the current video |
| Ctrl+Q | everywhere | quit |

`Ctrl+S` lets the current file finish and does not wait out the pause between videos. The next video does not start. `Ctrl+C` stops yt-dlp immediately and puts that video back at the front of the queue. `Ctrl+Q` during a download does the same as `Ctrl+C`, waits for the download thread, and closes the screen. The queue is already on disk: every add, exclude, and status change is written to `state.json` at once.

On the source picker, Up and Down move the row even though the hint does not list them. Enter opens the file. Ctrl+Q and Ctrl+C leave the picker and exit without an error.

### Messages

A badge, `INFO`, `DONE`, or `ERROR`, and a line of text appear above the hints for a few seconds. `[screen].message_seconds` sets that time. A later action that changes the queue clears the previous message at once.

Typical texts: `Queue is empty`, `Nothing selected in [content]`, `Not found in PATH: yt-dlp, ffmpeg`, `Stopping after the current video`, `Aborting the current video`, `Stopped`, `Download aborted`, `Queue finished`, `Stopped after N failures in a row`, `download already running`.

### Source picker

Above `SELECT A SOURCE` sits a frame, `YTDL | <version>`. The `SELECT A SOURCE` title is drawn like a tab badge. The active row has no background and a `>` prefix. The colors are `source_header`, `source_active`, `source_open`, and `source_quit`.

## Catalog

A file is a JSON array of videos, or an object with a `videos` array. The encoding is UTF-8.

```json
{
  "sort": "desc",
  "from": "2024-01-01",
  "to": "2026-06-08",
  "videos": [
    {
      "id": "acASMkG_LvQ",
      "published": "2026-06-08",
      "title": "Example title"
    }
  ]
}
```

A bare array is valid too. Sorting then comes from the config, and there is no date range:

```json
[
  {"id": "acASMkG_LvQ", "title": "Example title", "published": "2026-06-08"}
]
```

### Video fields

`id` and `title` are required non-empty strings. Surrounding whitespace is stripped. A repeated `id` in one file is an error. Extra fields are ignored. A URL is not needed: yt-dlp receives the bare id.

`published` is a `YYYY-MM-DD` date, an empty string, or `null`. An empty string and `null` mean the video has no date. A non-string value is an error. A non-empty string is kept as written and sorts as text. The `from` and `to` bounds are stricter: each one has to be a real calendar date.

### Sort and numbers

The number is not stored in the catalog and not stored in `state.json`. It is computed on every launch.

The date range is applied first, when one is set. Dated videos are sorted next. Undated videos stay at the end, in file order. Equal dates also keep file order. `desc` is newest first, `asc` is oldest first. The number `1..N` is the place in that filtered list. The same video therefore has the same number on Search, Queue, Done, Failed, and Excluded.

A `sort` value in the catalog file wins over `[catalog].sort`. The file accepts only `asc` and `desc`, case-insensitive, with surrounding whitespace stripped. Any other value is an error and the program does not start. In the config, only an exact `asc` means oldest first. Any other value, an empty key, and a missing key mean `desc`. Changing the sort does not reshuffle a queue that is already built: the queue stores ids in the order they were added.

### Date range

`from` and `to` are optional. Both bounds are inclusive. Either one may be set alone. `null`, an empty string, and a string of spaces mean that bound is unset. That is valid, including when only one of the two is empty. A value that is not `YYYY-MM-DD`, and a non-string value, is an error. If both bounds are set and `from` is after `to`, that is an error too.

While at least one bound is set, a video with no date is left out of the catalog. With no bounds, it stays at the end of the list and its title uses `row_undated`. Selection, a mark, and status `done` paint over that color. The number stays `row_number`.

A video that falls outside a new range disappears from every tab, so there are no blank rows. Its place in the queue and its status stay stored. When the filter is cleared and the video is part of the catalog again, it returns to the same position. Stored `done`, `failed`, and `excluded` rows do the same. A download still walks the full saved queue, including ids hidden by the current range.

## Download

The head of the saved queue is downloaded, one video at a time, including videos the current date range hides on screen. `start` and `resume` do the same thing: they take the saved queue and do not add the rest of the catalog. `--limit N` starts at most N videos in that run, and `N` is at least 1. The tail of the queue stays in place.

While a download runs, the catalog folder holds `pid` and `.lock` with the process id. A second launch of the same catalog gets `download already running`. A dead process does not keep those files: the next start checks whether the pid is alive.

While a video downloads, its status is `downloading`. It moves to `done` and leaves the queue when every file `[content]` requires is present and non-empty. The default profile requires `<id>.mp4`, a separate audio file, and `<id>.info.json`. If the previous process died halfway, the next launch treats a finished set of files as `done` and puts an unfinished video back at the front of the queue.

### What yt-dlp is called with

`[content]` builds the arguments. The default is an mp4 of the best video with its audio, a separate best-audio file in the original container, Russian subtitles, an embedded thumbnail, and `<id>.info.json`:

```text
yt-dlp -f bv*+ba/b --merge-output-format mp4
  -x --audio-format best --keep-video
  --write-subs --write-auto-subs --sub-langs ru --convert-subs srt
  --embed-thumbnail --write-info-json
  -o <folder>/%(id)s.%(ext)s --continue --retries 10 --fragment-retries 10
  --download-archive <folder>/archive.txt <id>
```

`video` writes `<id>.mp4` and always includes audio, except when it is `false`. `best` is `bv*+ba/b`. A number is a height cap, so `1080` is `bv*[height<=1080]+ba/b[height<=1080]`. The soundtrack in that file follows the chosen video quality.

`audio` writes a separate file of the best audio and only chooses the container. `origin` leaves the original container (`--audio-format best`). `m4a`, `mp3`, and `opus` convert to that container. `false` writes no separate audio file. When video and audio are both on, the same call adds `-x --audio-format <container> --keep-video`, so the mp4 stays. Audio alone is `-f ba/b -x --audio-format best|m4a|mp3|opus`. With video and audio both off, the call uses `--skip-download`, and subtitles and metadata are still requested. An unknown audio value, including the old `best`, leaves `origin`.

Subtitles, when languages are set, use `--write-subs --write-auto-subs --sub-langs <langs> --convert-subs srt`. A video or audio download still succeeds when yt-dlp finds no subtitles. Subtitles alone count as success only when a non-empty `<id>*.srt` is written.

Metadata writes `<id>.info.json`. With a media file it also embeds the thumbnail. Without a media file it writes the thumbnail next to the other files, and success requires the json. The picture itself is optional.

If every `[content]` key is off, the queue does not start. The screen and the terminal say `Nothing selected in [content]`, and `start` exits with code 2.

`--continue` resumes a partial file. When a required file is missing, that id is removed from `archive.txt` before the call, so a later change of `[content]` can fetch the new product. When the required files are already present, the archive line stays and yt-dlp skips the id.

### Pauses and stopping

After a successful or failed video the program waits `pause_between`. After every `group_size` processed videos that wait is `group_pause` instead. Zero turns the pause off. In this repository's `config.toml`, `pause_between` is `0`. When the key is missing, the pause is 5 minutes, the group pause is 2 hours, and the group size is 10.

A duration is a number of seconds or a string `30s`, `5m`, `2h`. The unit's case does not matter. A negative number and a string that cannot be parsed leave the default in place.

`Ctrl+S` and `ytdl stop` create a `stop` file in the catalog folder. The current yt-dlp process runs to the end. The pause after it is cut short, and the next video does not start. The `stop` file is removed when the run ends.

`Ctrl+C` and quitting with `Ctrl+Q` kill the current yt-dlp process. That video becomes `queued` again and moves to the front.

`stop_after_failures` is how many failures in a row stop the run. A successful video resets the counter. An aborted video is not counted: it was put back on the queue.

A network error inside one video is retried up to three times, with waits of 2 and 4 seconds. That covers a timeout, a dropped connection, HTTP 5xx, and `429`. A permanent error gets no second try: the video is unavailable, removed, private, or blocked by a bot check. A bot check also stops the yt-dlp process immediately. Any other error finishes the video on the first try as well.

### One process per catalog

A download from the screen and `ytdl start` take the same lock. Two catalogs in different folders download independently: each has its own `downloads/<name>/`.

## Files

For a catalog `data/example.json` and a root `downloads`:

```text
downloads/example/
  acASMkG_LvQ.mp4
  acASMkG_LvQ.m4a
  acASMkG_LvQ.info.json
  acASMkG_LvQ.ru.srt
  archive.txt
  download.log
  state.json
  pid
  .lock
  stop
```

`pid`, `.lock`, and `stop` exist only while they are needed. The files chosen in `[content]` appear as videos finish.

`download.log` appends `start`, `ok`, `failed`, `pause`, and `stop` lines. A line holds the UTC time, the event, the id, the title, and a short detail. For a pause that detail is the number of seconds. For a stop after a run of failures it is how many failures there were.

A configured download root is used only when that directory already exists. The program does not create it, and writes to `downloads/` instead. The catalog folder inside the root is created by the program.

## state.json

The file lives in the catalog folder and stores progress only. The title and the number are read from the catalog again on every launch. A fresh `pending` video, with zero attempts and no error, is not written.

```json
{
  "source": "example.json",
  "updated_at": "2026-10-20T12:00:00+00:00",
  "queue": ["acASMkG_LvQ"],
  "items": {
    "acASMkG_LvQ": {
      "status": "queued",
      "attempts": 0,
      "error": null,
      "updated_at": "2026-10-20T12:00:00+00:00"
    }
  }
}
```

Statuses are `pending`, `queued`, `downloading`, `done`, `failed`, and `excluded`. An unknown status becomes `pending` when the file is read.

`pending` is written only when there has already been an attempt or a stored error. `queue` is the download order, a list of ids. The write goes to a temporary file and then replaces `state.json`, so an interrupted write does not leave a half-empty file.

An older `state.json` that still has `title`, `url`, or `n` still loads. The next real save keeps only the four progress fields. A title or number change in the catalog does not move `updated_at` and does not rewrite the file until the progress itself changes.

Opening a catalog also checks the disk against `[content]`. `done` without the required files returns to `pending`. `downloading` with those files present becomes `done`. `downloading` without them and without a live process returns to the front of the queue. An empty `[content]` profile does not change those statuses.

## Config

`config.toml` is read from the current working directory. A missing file, broken TOML, or an empty key falls back to the default for that setting. An unknown key and a bad color are skipped on their own, and the other colors stay.

```toml
[paths]
input = "data/example.json"
output = "downloads"

[catalog]
sort = "desc"

[screen]
message_seconds = 10

[content]
video = "best"
audio = "origin"
subtitles = "ru"
metadata = true

[download]
pause_between = 0
group_size = 10
group_pause = "2h"
stop_after_failures = 3

[colors]
status_data = "ansicyan"
status_total = "ansiwhite"
status_queued = "ansiyellow"
status_done = "ansigreen"
status_failed = "ansired"
status_excluded = "ansimagenta"
tab_search = "ansicyan"
tab_queue = "ansiyellow"
tab_done = "ansigreen"
tab_failed = "ansired"
tab_excluded = "ansimagenta"
row_done = "ansigreen"
row_undated = "ansimagenta"
row_mark = "ansiyellow"
row_number = "#888888"
hint_key = "ansiwhite"
hint_common = "#888888"
hint_add = "ansigreen"
hint_remove = "ansired"
hint_exclude = "ansiyellow"
hint_start = "ansigreen"
hint_tab = "ansimagenta"
hint_stop = "ansired"
source_header = "ansiyellow"
source_active = "ansiyellow"
source_open = "ansigreen"
source_quit = "ansidarkgray"
```

### paths

`input` is a catalog file or a folder of JSON files. An empty string and a missing key leave the `data/` folder. A path that is not on disk also leaves `data/`.

`output` is the download root. The directory has to exist already, otherwise `downloads/` is used.

### catalog

`sort` is `asc` or, for any other value, `desc`. The catalog file overrides this key.

### screen

`message_seconds` is how long a message stays visible. `0` leaves it until the next action that clears the line itself. The format is the same as a pause: seconds, `30s`, `5m`, `2h`. The default is 10 seconds.

### content

| Key | Default | Meaning |
| --- | --- | --- |
| `video` | `best` | `best`, `1080`, `720`, `480`, or `false` |
| `audio` | `origin` | `origin`, `m4a`, `mp3`, `opus`, or `false`. Best audio, container only |
| `subtitles` | `ru` | comma-separated language codes, or `false` |
| `metadata` | `true` | embed the thumbnail and write `<id>.info.json` |

`false` and the string `"false"` turn that part off. A bad value leaves the default for that key. A height may be the number `1080` or the string `"1080"`. Language codes are trimmed, lowercased, and joined without spaces. An empty list or an unknown token leaves `ru`. The video container is always mp4, and that file includes audio whenever video is on. `audio` does not change that soundtrack: it adds a separate best-audio file and chooses only its container. `origin` keeps the original container. Subtitles are always srt, including automatic ones.

### download

| Key | Default | Meaning |
| --- | --- | --- |
| `pause_between` | `300` (5 minutes) | wait after every video |
| `group_size` | `10` | how many videos between long waits |
| `group_pause` | `7200` (2 hours) | the long wait, used instead of the short one |
| `stop_after_failures` | `3` | stop after this many failures in a row |

`group_size` and `stop_after_failures` are integers greater than zero. A fractional, zero, or negative value leaves the default.

### colors

A color is a prompt_toolkit ANSI name or `#rrggbb`. Names such as `ansigreen`, `ansiwhite`, `ansicyan`, `ansiyellow`, `ansired`, `ansimagenta`, `ansiblack`, `ansibrightblack`, `ansidarkgray`, `ansigray`, and `ansilightgray` work, along with the rest of that set. There is no `ansigrey`: an unknown name is skipped and the default color stays. `#888888` is valid too.

The prefix says which part of the screen the key paints. The same hue on the counter, the tab, and a row is three keys.

| Key | What it paints |
| --- | --- |
| `status_data` | `Data` on the top line |
| `status_total` | `Total` |
| `status_queued` | `Queued` |
| `status_done` | `Done` |
| `status_failed` | `Failed` |
| `status_excluded` | `Excluded` |
| `tab_search` | the Search badge and the INFO message |
| `tab_queue` | the Queue badge and the Ctrl+S hint |
| `tab_done` | the Done badge and the DONE message |
| `tab_failed` | the Failed badge and the ERROR message |
| `tab_excluded` | the Excluded badge |
| `row_done` | the title of a finished video |
| `row_undated` | the title of a video with no date |
| `row_mark` | the star and the title of a marked row |
| `row_number` | the catalog number |
| `hint_key` | the `Search:` label |
| `hint_common` | hint separators and `Ctrl+Q` on Done |
| `hint_add` | `Enter: Add` |
| `hint_remove` | `Delete: Remove` |
| `hint_exclude` | `Ctrl+E: Exclude` |
| `hint_start` | `Ctrl+R: Start` |
| `hint_tab` | the Tab hint |
| `hint_stop` | `Ctrl+C: Abort` |
| `source_header` | the source-picker badge |
| `source_active` | the active picker row |
| `source_open` | `Enter: Open` |
| `source_quit` | `Ctrl+Q: Quit` on the picker |

The list cursor is drawn in reverse on top of these rules. A marked row under the cursor uses both reverse and `row_mark`.

`status_not_selected` and `hint_action` are read from the config and are not used anywhere on the current screen.

## Commands

```text
ytdl
ytdl start [--limit N]
ytdl resume [--limit N]
ytdl stop
ytdl status [--failed]
ytdl queue
ytdl queue clear
```

`ytdl` opens the screen. Flag help is `ytdl -h` and `ytdl start -h`.

`start` and `resume` download the queue from its head. An empty queue prints `Queue is empty` and exits with code 0. In the terminal every yt-dlp progress line is printed as it arrives. Before a video the program prints `[index-in-this-run/planned] catalog-number id - title`.

`stop` from another terminal asks the running download to finish the current video. The command only creates a `stop` file in that catalog's folder and prints `Stop requested`. A download that is already running reads the file between videos and during a pause. The next download deletes `stop` before the first video, so a stop issued while nothing is running does not stop that later run.

`status` prints one line of counts. `status --failed` adds lines with the id, the title, and the stored error text, in catalog order.

`queue` prints the saved queue: position, catalog number, status, title. Ids hidden by the current date range are included; until that video is in the catalog again, the number is `0` and the title is empty. An empty queue prints `Queue is empty`. `queue clear` drops everything except the video that is downloading now and sends the dropped rows back to Search. It prints `Removed N from the queue`.

## Exit codes

| Code | When |
| --- | --- |
| 0 | the screen closed, the queue finished, a stop was requested, the queue is empty, a run of failures, the source picker was cancelled |
| 1 | `yt-dlp` or `ffmpeg` is missing, a download of this catalog is already running, or another runtime error |
| 2 | a bad catalog, no sources, `--source` missing when there are several files, `--limit` below 1, a bad flag, nothing selected in `[content]` |
| 130 | Ctrl+C in the terminal, or the download was aborted |
