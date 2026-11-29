"""Persistent download state and the ordered queue."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ytdl.sources import Video
from ytdl.theme import ContentSettings

STATUSES = ("pending", "queued", "downloading", "done", "failed", "excluded")
META_DIR = ".ytdl"


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def stored_on_disk(item: Item) -> bool:
    """A fresh pending row is the default and is not written."""
    if item.status != "pending":
        return True
    return item.attempts > 0 or item.error is not None


@dataclass
class Item:
    id: str
    n: int
    title: str
    status: str = "pending"
    attempts: int = 0
    error: str | None = None
    updated_at: str = ""

    def to_dict(self) -> dict[str, object] | None:
        """Progress only. Catalog fields and a fresh pending row are not stored."""
        if not stored_on_disk(self):
            return None
        return {
            "status": self.status,
            "attempts": self.attempts,
            "error": self.error,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, video_id: str, payload: dict[str, object]) -> Item:
        status = payload.get("status")
        if status not in STATUSES:
            status = "pending"
        attempts = payload.get("attempts", 0)
        error = payload.get("error")
        title = payload.get("title")
        return cls(
            id=video_id,
            n=0,
            title=title.strip() if isinstance(title, str) else "",
            status=str(status),
            attempts=int(attempts) if isinstance(attempts, int) else 0,
            error=error if isinstance(error, str) and error else None,
            updated_at=str(payload.get("updated_at") or ""),
        )


@dataclass
class State:
    source: str
    updated_at: str
    queue: list[str] = field(default_factory=list)
    items: dict[str, Item] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        items: dict[str, dict[str, object]] = {}
        for video_id, item in self.items.items():
            payload = item.to_dict()
            if payload is not None:
                items[video_id] = payload
        return {
            "source": self.source,
            "updated_at": self.updated_at,
            "queue": list(self.queue),
            "items": items,
        }


def empty_state(source_name: str) -> State:
    return State(source=source_name, updated_at=now())


def load_state(path: Path, source_name: str) -> State:
    if not path.is_file():
        return empty_state(source_name)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: state must be a JSON object")
    items: dict[str, Item] = {}
    raw_items = payload.get("items") or {}
    if isinstance(raw_items, dict):
        for video_id, raw in raw_items.items():
            if isinstance(video_id, str) and isinstance(raw, dict):
                items[video_id] = Item.from_dict(video_id, raw)
    queue = [video_id for video_id in payload.get("queue") or [] if isinstance(video_id, str)]
    updated = payload.get("updated_at")
    return State(
        source=str(payload.get("source") or source_name),
        updated_at=updated if isinstance(updated, str) and updated else now(),
        queue=queue,
        items=items,
    )


def save_state(path: Path, state: State) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    state.updated_at = now()
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def reconcile(
    state: State,
    videos: list[Video],
    out_dir: Path,
    *,
    pid_is_alive: bool,
) -> bool:
    """Align stored rows with the catalog and with ``.ytdl``.

    The queue is the list the user built. A date filter does not remove
    those ids. Rows outside the current catalog keep their status and
    their place, and show again when the catalog includes them.

    An id in ``.ytdl/archive.txt`` is done. A stored ``done`` stays done.
    Files in the download folder are not inspected.
    """
    changed = False
    for video in videos:
        current = state.items.get(video.id)
        if current is None:
            state.items[video.id] = Item(
                id=video.id,
                n=video.n,
                title=video.title,
                status="pending",
                updated_at=now(),
            )
            continue
        current.n = video.n
        current.title = video.title

    queue = _deduped_known(state)
    if queue != state.queue:
        state.queue = queue
        changed = True

    archived = archive_ids(out_dir)
    for item in list(state.items.values()):
        if item.id in archived and item.status not in {"done", "excluded"}:
            if item.status == "downloading" and pid_is_alive:
                continue
            _set_status(item, "done")
            item.error = None
            changed = True
            changed = _drop(state, item.id) or changed
        elif item.status == "downloading" and item.id not in archived and not pid_is_alive:
            _set_status(item, "queued")
            changed = True
            _drop(state, item.id)
            state.queue.insert(0, item.id)

    for video_id in list(state.queue):
        item = state.items.get(video_id)
        if item is None:
            continue
        if item.status in {"done", "failed", "pending", "excluded"}:
            _drop(state, video_id)
            changed = True
        elif item.status not in {"queued", "downloading"}:
            _set_status(item, "queued")
            changed = True

    queued = set(state.queue)
    for item in state.items.values():
        if item.status == "queued" and item.id not in queued:
            state.queue.append(item.id)
            queued.add(item.id)
            changed = True
    if changed:
        state.updated_at = now()
    return changed


def log_items(state: State) -> list[Item]:
    """Finished videos, newest first."""
    rows = [item for item in state.items.values() if item.status in {"done", "failed"}]
    rows.sort(key=lambda item: (item.updated_at, item.id), reverse=True)
    return rows


def enqueue_front(state: State, ids: list[str]) -> list[str]:
    """Insert ids at the front of the queue, in catalog order.

    A video that is downloading stays at the head.
    """
    unique = [video_id for video_id in dict.fromkeys(ids) if video_id in state.items]
    unique.sort(key=lambda video_id: (state.items[video_id].n, video_id))
    present = set(state.queue)
    added: list[str] = []
    for video_id in unique:
        item = state.items[video_id]
        if item.status in {"done", "downloading"} or video_id in present:
            continue
        _set_status(item, "queued")
        item.error = None
        added.append(video_id)
        present.add(video_id)
    if not added:
        return []
    insert_at = 0
    if state.queue:
        head = state.items.get(state.queue[0])
        if head is not None and head.status == "downloading":
            insert_at = 1
    for offset, video_id in enumerate(added):
        state.queue.insert(insert_at + offset, video_id)
    state.updated_at = now()
    return added


def exclude_items(state: State, ids: list[str]) -> list[str]:
    """Hide ids from Search. A video that is downloading stays."""
    excluded: list[str] = []
    for video_id in dict.fromkeys(ids):
        item = state.items.get(video_id)
        if item is None or item.status in {"done", "downloading"}:
            continue
        _drop(state, video_id)
        _set_status(item, "excluded")
        item.error = None
        excluded.append(video_id)
    if excluded:
        state.updated_at = now()
    return excluded


def restore_excluded(state: State, ids: list[str]) -> list[str]:
    """Move excluded ids back to Search."""
    restored: list[str] = []
    for video_id in dict.fromkeys(ids):
        item = state.items.get(video_id)
        if item is None or item.status != "excluded":
            continue
        _set_status(item, "pending")
        restored.append(video_id)
    if restored:
        state.updated_at = now()
    return restored


def requeue_failed(state: State, ids: list[str]) -> list[str]:
    """Append failed ids to the end of the queue."""
    added: list[str] = []
    present = set(state.queue)
    for video_id in dict.fromkeys(ids):
        item = state.items.get(video_id)
        if item is None or item.status != "failed" or video_id in present:
            continue
        _set_status(item, "queued")
        item.error = None
        state.queue.append(video_id)
        present.add(video_id)
        added.append(video_id)
    if added:
        state.updated_at = now()
    return added


def enqueue(state: State, ids: list[str]) -> list[str]:
    """Append ids that are not done and not already queued, in catalog order."""
    unique = [video_id for video_id in dict.fromkeys(ids) if video_id in state.items]
    unique.sort(key=lambda video_id: (state.items[video_id].n, video_id))
    present = set(state.queue)
    added: list[str] = []
    for video_id in unique:
        item = state.items[video_id]
        if item.status in {"done", "downloading"} or video_id in present:
            continue
        _set_status(item, "queued")
        item.error = None
        state.queue.append(video_id)
        present.add(video_id)
        added.append(video_id)
    if added:
        state.updated_at = now()
    return added


def dequeue(state: State, ids: list[str]) -> list[str]:
    """Remove ids from the queue. A video that is downloading stays."""
    removed: list[str] = []
    for video_id in dict.fromkeys(ids):
        item = state.items.get(video_id)
        if item is None or video_id not in state.queue:
            continue
        if item.status == "downloading":
            continue
        state.queue.remove(video_id)
        if item.status == "queued":
            _set_status(item, "pending")
        removed.append(video_id)
    if removed:
        state.updated_at = now()
    return removed


def clear_queue(state: State) -> int:
    kept: list[str] = []
    removed = 0
    for video_id in state.queue:
        item = state.items[video_id]
        if item.status == "downloading":
            kept.append(video_id)
            continue
        if item.status == "queued":
            _set_status(item, "pending")
        removed += 1
    state.queue = kept
    if removed:
        state.updated_at = now()
    return removed


def counts(videos: list[Video], state: State) -> dict[str, int]:
    known = {video.id for video in videos}
    statuses = [state.items[video.id].status for video in videos if video.id in state.items]
    return {
        "total": len(videos),
        "queued": sum(video_id in known for video_id in state.queue),
        "done": sum(status == "done" for status in statuses),
        "failed": sum(status == "failed" for status in statuses),
        "pending": sum(status == "pending" for status in statuses),
        "excluded": sum(status == "excluded" for status in statuses),
    }


def format_counts(values: dict[str, int], source_name: str) -> str:
    return (
        f"Data: {source_name}  Total: {values['total']}  Queued: {values['queued']}  "
        f"Done: {values['done']}  Failed: {values['failed']}  "
        f"Excluded: {values['excluded']}"
    )


def failed_rows(videos: list[Video], state: State) -> list[str]:
    rows: list[str] = []
    for video in videos:
        item = state.items.get(video.id)
        if item is None or item.status != "failed":
            continue
        rows.append(f"{item.id}  {item.title}  {item.error or ''}")
    return rows


def format_queue(state: State) -> list[str]:
    lines: list[str] = []
    for position, video_id in enumerate(state.queue, start=1):
        item = state.items[video_id]
        lines.append(f"{position:>4}  {item.n:>4}  {item.status:<12}  {item.title}")
    return lines


def _deduped_known(state: State) -> list[str]:
    queue: list[str] = []
    seen: set[str] = set()
    for video_id in state.queue:
        if video_id in seen or video_id not in state.items:
            continue
        seen.add(video_id)
        queue.append(video_id)
    return queue


_VIDEO_EXTS = {"mp4", "webm", "mkv"}
_AUDIO_EXTS = {"m4a", "webm", "opus", "ogg", "mp3", "aac", "flac", "wav", "mka"}
_COVER_EXTS = {"jpg", "jpeg", "png", "webp"}
_SUBTITLE_EXTS = {"srt", "vtt", "ass", "srv3", "ttml"}


def archive_ids(out_dir: Path) -> set[str]:
    """Ids recorded by yt-dlp in ``.ytdl/archive.txt``.

    The download folder itself is not read. A missing archive is an empty set.
    """
    path = out_dir / META_DIR / "archive.txt"
    if not path.is_file():
        return set()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return set()
    found: set[str] = set()
    for line in text.splitlines():
        parts = line.split()
        if parts:
            found.add(parts[-1])
    return found


def artifacts_ready(out_dir: Path, video_id: str, content: ContentSettings) -> bool:
    """True when every required file for this content profile is on disk.

    Subtitles are required only when no video or audio file was requested.
    A video that has no subtitles in the chosen languages still counts as done.
    An embedded cover is not a separate file and is not checked here.
    """
    if not content.selected:
        return False
    if content.video_file and not _video_ready(out_dir, video_id, content):
        return False
    if content.audio_file and not _audio_ready(out_dir, video_id, content):
        return False
    if content.cover_file and not _cover_ready(out_dir, video_id, content):
        return False
    if content.info_file and not _nonempty(out_dir / f"{video_id}.info.json"):
        return False
    subtitle_only = content.subtitle_file and content.subtitle_langs and not content.video_file and not content.audio_file
    if subtitle_only and not _subtitle_ready(out_dir, video_id, content):
        return False
    return True


def _video_ready(out_dir: Path, video_id: str, content: ContentSettings) -> bool:
    if content.video_format in {"mp4", "webm"}:
        return _nonempty(out_dir / f"{video_id}.{content.video_format}")
    return any(_nonempty(out_dir / f"{video_id}.{ext}") for ext in _VIDEO_EXTS)


def _audio_ready(out_dir: Path, video_id: str, content: ContentSettings) -> bool:
    if content.audio_format in {"m4a", "mp3", "opus"}:
        return _nonempty(out_dir / f"{video_id}.{content.audio_format}")
    return any(_nonempty(out_dir / f"{video_id}.{ext}") for ext in _AUDIO_EXTS)


def _cover_ready(out_dir: Path, video_id: str, content: ContentSettings) -> bool:
    if content.cover_format in {"jpg", "png", "webp"}:
        extensions = {"jpg", "jpeg"} if content.cover_format == "jpg" else {content.cover_format}
    else:
        extensions = _COVER_EXTS
    return any(_nonempty(out_dir / f"{video_id}.{ext}") for ext in extensions)


def _subtitle_ready(out_dir: Path, video_id: str, content: ContentSettings) -> bool:
    """True when a requested language has a non-empty subtitle file."""
    if not content.subtitle_langs:
        return False
    if content.subtitle_format in {"srt", "vtt"}:
        extensions = {content.subtitle_format}
    else:
        extensions = _SUBTITLE_EXTS
    langs = [part.strip().lower() for part in content.subtitle_langs.split(",") if part.strip()]
    return any(
        _nonempty(out_dir / f"{video_id}.{lang}.{ext}")
        for lang in langs
        for ext in extensions
    )


def _nonempty(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _drop(state: State, video_id: str) -> bool:
    if video_id not in state.queue:
        return False
    state.queue.remove(video_id)
    return True


def _set_status(item: Item, status: str) -> None:
    item.status = status
    item.updated_at = now()
