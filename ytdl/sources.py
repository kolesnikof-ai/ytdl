"""Load video catalogs from JSON files."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class Video:
    n: int
    id: str
    title: str
    published: str | None


@dataclass(frozen=True)
class Catalog:
    videos: list[Video]
    sort: str | None = None
    output: Path | None = None
    content: dict[str, object] | None = None


def list_sources(data_dir: Path) -> list[Path]:
    if not data_dir.is_dir():
        return []
    return sorted(path for path in data_dir.glob("*.json") if path.is_file())


def load_source(path: Path) -> Catalog:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return Catalog(videos=_parse_videos(path, raw))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: catalog must be a JSON array or object")
    raw_object: dict[str, object] = raw
    videos = raw_object.get("videos")
    if not isinstance(videos, list):
        raise ValueError(f"{path}: videos must be a JSON array")
    start = _parse_bound(raw_object.get("from"), "from", str(path)) if "from" in raw_object else None
    end = _parse_bound(raw_object.get("to"), "to", str(path)) if "to" in raw_object else None
    if start is not None and end is not None and start > end:
        raise ValueError(f"{path}: from is after to")
    parsed = _parse_videos(path, videos)
    if start is not None or end is not None:
        parsed = [video for video in parsed if _in_range(video.published, start, end)]
    sort = _parse_sort(raw_object.get("sort"), str(path)) if "sort" in raw_object else None
    return Catalog(
        videos=parsed,
        sort=sort,
        output=_parse_output(raw_object),
        content=_parse_content(raw_object),
    )


def order_catalog(videos: list[Video], sort: str = "desc") -> list[Video]:
    """Number the catalog by publication date.

    Dated videos come first. ``asc`` is oldest first; any other value is newest
    first. Equal dates keep file order. Videos with no date stay at the end,
    also in file order. The number is the place in this full list.
    """
    dated = [video for video in videos if video.published]
    undated = [video for video in videos if not video.published]
    dated.sort(key=lambda video: video.published or "", reverse=sort != "asc")
    ordered = dated + undated
    return [
        Video(n=index, id=video.id, title=video.title, published=video.published)
        for index, video in enumerate(ordered, start=1)
    ]


def _parse_videos(path: Path, raw: list[object]) -> list[Video]:
    videos: list[Video] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        videos.append(_parse_entry(path, index, entry, seen))
    return videos


def _parse_output(raw: dict[str, object]) -> Path | None:
    paths = raw.get("paths")
    if not isinstance(paths, dict):
        return None
    value = paths.get("output")
    if not isinstance(value, str) or not value.strip():
        return None
    return Path(value.strip())


def _parse_content(raw: dict[str, object]) -> dict[str, object] | None:
    content = raw.get("content")
    if not isinstance(content, dict):
        return None
    return content


def _parse_sort(value: object, where: str) -> str:
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"asc", "desc"}:
            return text
    raise ValueError(f"{where}: sort must be asc or desc")


def _parse_bound(value: object, key: str, where: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{where}: {key} must be a YYYY-MM-DD date")
    text = value.strip()
    if not text:
        return None
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{where}: {key} must be a YYYY-MM-DD date") from exc
    return text


def _in_range(published: str | None, start: str | None, end: str | None) -> bool:
    if not published:
        return False
    if start is not None and published < start:
        return False
    return end is None or published <= end


def _parse_entry(path: Path, index: int, entry: object, seen: set[str]) -> Video:
    where = f"{path} item {index}"
    if not isinstance(entry, dict):
        raise ValueError(f"{where}: expected an object")
    video_id = _required_text(entry, "id", where)
    title = _required_text(entry, "title", where)
    if video_id in seen:
        raise ValueError(f"{where}: duplicate id {video_id}")
    seen.add(video_id)
    published = entry.get("published")
    if published is not None and not isinstance(published, str):
        raise ValueError(f"{where}: published must be a string or null")
    if isinstance(published, str):
        published = published.strip() or None
    return Video(n=0, id=video_id, title=title, published=published)


def _required_text(entry: dict[str, object], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: {key} is required")
    return value.strip()
