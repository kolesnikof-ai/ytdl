"""Run yt-dlp over the queue, one video at a time."""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from ytdl.library import acquire_lock, release_lock
from ytdl.state import Item, State, artifacts_ready, now, save_state
from ytdl.theme import ContentSettings, DownloadSettings, load_content_settings, load_download_settings

TRANSIENT_LIMIT = 3
_SPLIT = re.compile(r"[\r\n]")

_PERMANENT = (
    "video unavailable",
    "video is unavailable",
    "private video",
    "has been removed",
    "removed by the uploader",
    "account associated with this video has been terminated",
    "sign in to confirm",
    "not a bot",
)
_TRANSIENT = (
    "429",
    "too many request",
    "timed out",
    "timeout",
    "connection reset",
    "connection refused",
    "network is unreachable",
    "temporary failure in name resolution",
    "urlopen error",
    "http error 5",
)


class ProcessSlot:
    """Holds the yt-dlp process so another thread can stop it."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen[str] | None = None

    def set(self, proc: subprocess.Popen[str] | None) -> None:
        self.proc = proc

    def kill(self) -> None:
        kill_process(self.proc)


def missing_tools() -> list[str]:
    return [name for name in ("yt-dlp", "ffmpeg") if shutil.which(name) is None]


def build_argv(
    video_id: str,
    out_dir: Path,
    content: ContentSettings | None = None,
) -> list[str]:
    profile = content if content is not None else ContentSettings()
    return [
        "yt-dlp",
        *_media_args(profile),
        *_subtitle_args(profile),
        *_metadata_args(profile),
        "-o",
        str(out_dir / "%(id)s.%(ext)s"),
        "--continue",
        "--retries",
        "10",
        "--fragment-retries",
        "10",
        "--download-archive",
        str(out_dir / "archive.txt"),
        video_id,
    ]


def _media_args(content: ContentSettings) -> list[str]:
    if content.video and content.audio:
        return ["-f", _merged_format(content.video, content.audio), "--merge-output-format", "mp4"]
    if content.video:
        return ["-f", _video_only_format(content.video), "--merge-output-format", "mp4"]
    if content.audio:
        return ["-f", "ba/b", "-x", "--audio-format", content.audio]
    return ["--skip-download"]


def _merged_format(video: str, audio: str) -> str:
    picture = "bv*" if video == "best" else f"bv*[height<={video}]"
    cap = "" if video == "best" else f"[height<={video}]"
    if audio == "best":
        return f"{picture}+ba/b{cap}"
    if audio == "m4a":
        prefer = "ba[ext=m4a]"
    elif audio == "mp3":
        prefer = "ba[ext=mp3]"
    else:
        prefer = "ba[acodec^=opus]"
    return f"{picture}+{prefer}/{picture}+ba/b{cap}"


def _video_only_format(video: str) -> str:
    if video == "best":
        return "bv*"
    return f"bv*[height<={video}]"


def _subtitle_args(content: ContentSettings) -> list[str]:
    if not content.subtitles:
        return []
    return [
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        content.subtitles,
        "--convert-subs",
        "srt",
    ]


def _metadata_args(content: ContentSettings) -> list[str]:
    if not content.metadata:
        return []
    if content.video or content.audio:
        return ["--embed-thumbnail", "--write-info-json"]
    return ["--write-thumbnail", "--write-info-json"]


def release_archive(out_dir: Path, video_id: str) -> None:
    """Drop one id from yt-dlp's archive so a missing product can be fetched again."""
    path = out_dir / "archive.txt"
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    kept = [line for line in lines if line.split()[-1:] != [video_id]]
    if len(kept) == len(lines):
        return
    text = ("\n".join(kept) + "\n") if kept else ""
    try:
        path.write_text(text, encoding="utf-8")
    except OSError:
        return


def is_bot_check(text: str) -> bool:
    lowered = text.lower().replace("’", "'")
    return "not a bot" in lowered or "sign in to confirm" in lowered


def classify_error(text: str) -> str:
    lowered = text.lower().replace("’", "'")
    if any(pattern in lowered for pattern in _PERMANENT):
        return "permanent"
    if any(pattern in lowered for pattern in _TRANSIENT):
        return "transient"
    return "other"


def human_error(text: str) -> str:
    """Turn a stored yt-dlp error into one short phrase."""
    if not text or not text.strip():
        return ""
    lowered = text.lower().replace("’", "'")
    if is_bot_check(lowered):
        return "Bot check"
    if "private video" in lowered:
        return "Private video"
    if any(
        pattern in lowered
        for pattern in ("has been removed", "removed by the uploader", "video has been removed")
    ):
        return "Video removed"
    if "video unavailable" in lowered or "video is unavailable" in lowered:
        return "Video unavailable"
    if "429" in lowered or "too many request" in lowered:
        return "Too many requests"
    if any(
        pattern in lowered
        for pattern in (
            "timed out",
            "timeout",
            "connection reset",
            "connection refused",
            "network is unreachable",
            "temporary failure in name resolution",
            "urlopen error",
            "http error 5",
        )
    ):
        return "Network problem"
    compact = " ".join(text.split())
    for separator in (". ", "; "):
        if separator in compact:
            compact = compact.split(separator, 1)[0]
            break
    if len(compact) > 80:
        return compact[:77] + "..."
    return compact


def tail_error(text: str, limit: int = 500) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[-limit:]


def stop_path(out_dir: Path) -> Path:
    return out_dir / "stop"


def stop_requested(out_dir: Path) -> bool:
    return stop_path(out_dir).is_file()


def request_stop(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stop_path(out_dir).write_text("stop\n", encoding="utf-8")


def clear_stop(out_dir: Path) -> None:
    stop_path(out_dir).unlink(missing_ok=True)


def run_queue(
    state: State,
    out_dir: Path,
    state_path: Path,
    *,
    lock: threading.RLock | None = None,
    limit: int | None = None,
    abort_event: threading.Event | None = None,
    stop_event: threading.Event | None = None,
    process_slot: ProcessSlot | None = None,
    popen: Callable[..., subprocess.Popen[str]] = subprocess.Popen,
    sleep: Callable[[float], None] | None = None,
    on_item: Callable[[int, int, Item], None] | None = None,
    on_progress: Callable[[str], None] | None = None,
    on_update: Callable[[], None] | None = None,
    settings: DownloadSettings | None = None,
    content: ContentSettings | None = None,
) -> str:
    """Download the queue head until it is empty, limited, stopped, or aborted.

    Returns ``finished``, ``stopped``, ``aborted``, ``empty``, ``failures``, or ``unconfigured``.
    """
    held = lock if lock is not None else threading.RLock()
    slot = process_slot if process_slot is not None else ProcessSlot()
    pause = sleep if sleep is not None else _sleep
    options = settings if settings is not None else load_download_settings()
    profile = content if content is not None else load_content_settings()
    if not profile.selected:
        return "unconfigured"
    out_dir.mkdir(parents=True, exist_ok=True)
    log_file = out_dir / "download.log"
    acquired = False
    current_id: str | None = None
    try:
        acquire_lock(out_dir)
        acquired = True
        clear_stop(out_dir)
        with held:
            planned = len(state.queue)
            if limit is not None:
                planned = min(planned, limit)
        processed = 0
        consecutive_failures = 0
        while True:
            if _should_stop(out_dir, stop_event):
                return "stopped" if processed or _queue_nonempty(state, held) else "empty"
            if limit is not None and processed >= limit:
                return "finished"
            with held:
                if not state.queue:
                    return "finished" if processed else "empty"
                current_id = state.queue[0]
                item = state.items[current_id]
            if on_item is not None:
                on_item(processed + 1, planned, item)
            _append_log(log_file, "start", item, "")
            try:
                outcome, output = _download_item(
                    item,
                    out_dir,
                    state_path,
                    state,
                    held,
                    profile,
                    abort_event=abort_event,
                    stop_event=stop_event,
                    slot=slot,
                    popen=popen,
                    sleep=pause,
                    on_progress=on_progress,
                    on_update=on_update,
                )
            except KeyboardInterrupt:
                if abort_event is not None:
                    abort_event.set()
                slot.kill()
                _requeue(state, held, state_path, current_id, on_update)
                return "aborted"
            if outcome == "aborted":
                _requeue(state, held, state_path, current_id, on_update)
                return "aborted"
            if outcome == "pause":
                _requeue(state, held, state_path, current_id, on_update)
                return "stopped"
            with held:
                current = state.items[current_id]
                if outcome == "ok":
                    current.status = "done"
                    current.error = None
                    _drop(state, current_id)
                else:
                    current.status = "failed"
                    current.error = tail_error(output) or "download failed"
                    _drop(state, current_id)
                current.updated_at = now()
                save_state(state_path, state)
                finished = current
                finished_ok = outcome == "ok"
                finished_error = current.error or ""
            current_id = None
            _notify(on_update)
            if finished_ok:
                consecutive_failures = 0
                _append_log(log_file, "ok", finished, "")
            else:
                consecutive_failures += 1
                _append_log(log_file, "failed", finished, human_error(finished_error) or finished_error)
            processed += 1
            if consecutive_failures >= options.stop_after_failures:
                _append_log(
                    log_file,
                    "stop",
                    None,
                    f"{consecutive_failures} failures in a row",
                )
                return "failures"
            with held:
                more = bool(state.queue)
            if not more or _should_stop(out_dir, stop_event):
                continue
            delay = (
                options.group_pause
                if options.group_size > 0 and processed % options.group_size == 0
                else options.pause_between
            )
            if delay > 0:
                _append_log(log_file, "pause", None, f"{delay:g}s")
                try:
                    _pause(
                        delay,
                        pause,
                        abort_event=abort_event,
                        stop_event=stop_event,
                        out_dir=out_dir,
                    )
                except KeyboardInterrupt:
                    if abort_event is not None:
                        abort_event.set()
                    return "aborted"
            if abort_event is not None and abort_event.is_set():
                return "aborted"
            if _should_stop(out_dir, stop_event):
                return "stopped"
    except KeyboardInterrupt:
        if abort_event is not None:
            abort_event.set()
        slot.kill()
        if current_id is not None:
            _requeue(state, held, state_path, current_id, on_update)
        return "aborted"
    finally:
        if acquired:
            clear_stop(out_dir)
            release_lock(out_dir)


def kill_process(proc: subprocess.Popen[str] | None) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception:
        return
    pid = getattr(proc, "pid", None)
    if not isinstance(pid, int):
        killer = getattr(proc, "kill", None)
        if callable(killer):
            killer()
        return
    try:
        if os.name == "nt":
            proc.terminate()
        else:
            os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "nt":
                proc.kill()
            else:
                os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _download_item(
    item: Item,
    out_dir: Path,
    state_path: Path,
    state: State,
    lock: threading.RLock,
    content: ContentSettings,
    *,
    abort_event: threading.Event | None,
    stop_event: threading.Event | None,
    slot: ProcessSlot,
    popen: Callable[..., subprocess.Popen[str]],
    sleep: Callable[[float], None],
    on_progress: Callable[[str], None] | None,
    on_update: Callable[[], None] | None,
) -> tuple[str, str]:
    transient = 0
    output = ""
    while True:
        if abort_event is not None and abort_event.is_set():
            return "aborted", output
        with lock:
            item.attempts += 1
            item.status = "downloading"
            item.updated_at = now()
            save_state(state_path, state)
        _notify(on_update)
        try:
            if not artifacts_ready(out_dir, item.id, content):
                release_archive(out_dir, item.id)
            code, output = _run_once(
                build_argv(item.id, out_dir, content),
                slot=slot,
                popen=popen,
                on_progress=on_progress,
                abort_event=abort_event,
            )
        except FileNotFoundError:
            return "failed", "yt-dlp not found in PATH"
        except KeyboardInterrupt:
            if abort_event is not None:
                abort_event.set()
            slot.kill()
            return "aborted", output
        if code == 0 and artifacts_ready(out_dir, item.id, content):
            return "ok", output
        if abort_event is not None and abort_event.is_set():
            return "aborted", output
        if classify_error(output) == "transient":
            transient += 1
            if _should_stop(out_dir, stop_event):
                return "pause", output
            if transient >= TRANSIENT_LIMIT:
                return "failed", output
            try:
                sleep(2 * transient)
            except KeyboardInterrupt:
                if abort_event is not None:
                    abort_event.set()
                return "aborted", output
            continue
        return "failed", output


def _run_once(
    argv: list[str],
    *,
    slot: ProcessSlot,
    popen: Callable[..., subprocess.Popen[str]],
    on_progress: Callable[[str], None] | None,
    abort_event: threading.Event | None,
) -> tuple[int, str]:
    proc = popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=(os.name != "nt"),
    )
    slot.set(proc)
    try:
        output = _read_output(proc, on_progress, abort_event)
        if abort_event is not None and abort_event.is_set():
            kill_process(proc)
        code = proc.wait()
        return code if code is not None else 1, output
    finally:
        slot.set(None)


def _read_output(
    proc: subprocess.Popen[str],
    on_progress: Callable[[str], None] | None,
    abort_event: threading.Event | None,
) -> str:
    stream = proc.stdout
    if stream is None:
        return ""
    if abort_event is not None and abort_event.is_set():
        kill_process(proc)
        return ""
    pending = ""
    collected: list[str] = []
    while True:
        if abort_event is not None and abort_event.is_set():
            kill_process(proc)
            break
        chunk = stream.read(512)
        if chunk == "":
            break
        pending += chunk
        pending, bot_check = _drain(pending, collected, on_progress, flush=False)
        if bot_check:
            kill_process(proc)
            break
    if pending.strip():
        _emit(pending, collected, on_progress)
        if is_bot_check(pending):
            kill_process(proc)
    text = "\n".join(collected)
    if len(text) > 64_000:
        text = text[-64_000:]
    return text


def _drain(
    pending: str,
    collected: list[str],
    on_progress: Callable[[str], None] | None,
    *,
    flush: bool,
) -> tuple[str, bool]:
    parts = _SPLIT.split(pending)
    if not flush:
        pending = parts.pop() if parts else ""
    else:
        pending = ""
    for part in parts:
        _emit(part, collected, on_progress)
        if is_bot_check(part):
            return pending, True
    return pending, False


def _emit(part: str, collected: list[str], on_progress: Callable[[str], None] | None) -> None:
    text = part.strip()
    if not text:
        return
    collected.append(text)
    if on_progress is not None:
        on_progress(text)


def _should_stop(out_dir: Path, stop_event: threading.Event | None) -> bool:
    if stop_event is not None and stop_event.is_set():
        return True
    return stop_requested(out_dir)


def _queue_nonempty(state: State, lock: threading.RLock) -> bool:
    with lock:
        return bool(state.queue)


def _requeue(
    state: State,
    lock: threading.RLock,
    state_path: Path,
    video_id: str | None,
    on_update: Callable[[], None] | None,
) -> None:
    if video_id is None:
        return
    with lock:
        item = state.items.get(video_id)
        if item is None:
            return
        if video_id in state.queue:
            state.queue.remove(video_id)
        item.status = "queued"
        item.error = None
        item.updated_at = now()
        state.queue.insert(0, video_id)
        save_state(state_path, state)
    _notify(on_update)


def _drop(state: State, video_id: str) -> None:
    if video_id in state.queue:
        state.queue.remove(video_id)


def _notify(on_update: Callable[[], None] | None) -> None:
    if on_update is not None:
        on_update()


def _append_log(path: Path, event: str, item: Item | None, detail: str) -> None:
    video_id = item.id if item is not None else "-"
    title = item.title if item is not None else ""
    line = f"{now()}  {event}  {video_id}  {title}  {detail}".rstrip()
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        return


def _pause(
    seconds: float,
    sleep: Callable[[float], None],
    *,
    abort_event: threading.Event | None,
    stop_event: threading.Event | None,
    out_dir: Path,
) -> None:
    """Wait between videos.

    A test double runs once for the whole delay. The real wait returns as soon
    as abort or stop is requested, so Ctrl+C, Ctrl+S, and Ctrl+Q cut it short.
    """
    if sleep is not _sleep:
        sleep(seconds)
        return
    import time

    deadline = time.monotonic() + seconds
    while True:
        if abort_event is not None and abort_event.is_set():
            return
        if _should_stop(out_dir, stop_event):
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.2, remaining))


def _sleep(seconds: float) -> None:
    import time

    time.sleep(seconds)
