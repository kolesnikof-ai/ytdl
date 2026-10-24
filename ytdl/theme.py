"""Screen colors, catalog paths, and download content, loaded from config.toml."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from prompt_toolkit.styles.base import ANSI_COLOR_NAMES, ANSI_COLOR_NAMES_ALIASES

DEFAULT_COLORS = {
    "status_data": "ansicyan",
    "status_total": "ansiwhite",
    "status_queued": "ansiyellow",
    "status_done": "ansigreen",
    "status_failed": "ansired",
    "status_excluded": "ansimagenta",
    "status_not_selected": "ansibrightblack",
    "tab_search": "ansicyan",
    "tab_queue": "ansiyellow",
    "tab_done": "ansigreen",
    "tab_failed": "ansired",
    "tab_excluded": "ansimagenta",
    "row_done": "ansigreen",
    "row_undated": "ansimagenta",
    "row_mark": "ansiyellow",
    "row_number": "#888888",
    "hint_key": "ansiwhite",
    "hint_action": "ansicyan",
    "hint_common": "#888888",
    "hint_add": "ansigreen",
    "hint_remove": "ansired",
    "hint_exclude": "ansiyellow",
    "hint_start": "ansigreen",
    "hint_tab": "ansimagenta",
    "hint_stop": "ansired",
    "source_header": "ansiyellow",
    "source_active": "ansiyellow",
    "source_open": "ansigreen",
    "source_quit": "ansidarkgray",
}


def load_colors(path: Path | None = None) -> dict[str, str]:
    colors = dict(DEFAULT_COLORS)
    payload = _read_config(path)
    section = payload.get("colors")
    if not isinstance(section, dict):
        return colors
    for key, value in section.items():
        if key not in colors or not isinstance(value, str) or not value.strip():
            continue
        token = value.strip()
        if _known_color(token):
            colors[key] = token
    return colors


class DownloadSettings:
    def __init__(
        self,
        pause_between: float = 300,
        group_size: int = 10,
        group_pause: float = 7200,
        stop_after_failures: int = 3,
    ) -> None:
        self.pause_between = pause_between
        self.group_size = group_size
        self.group_pause = group_pause
        self.stop_after_failures = stop_after_failures


class ScreenSettings:
    def __init__(self, message_seconds: float = 10) -> None:
        self.message_seconds = message_seconds


def load_screen_settings(path: Path | None = None) -> ScreenSettings:
    settings = ScreenSettings()
    section = _read_config(path).get("screen")
    if not isinstance(section, dict):
        return settings
    seconds = parse_duration(section.get("message_seconds"))
    if seconds is not None:
        settings.message_seconds = seconds
    return settings


class ContentSettings:
    """What one queue item should fetch.

    ``None`` for video, audio, or subtitles means that part is off.
    """

    def __init__(
        self,
        video: str | None = "best",
        audio: str | None = "origin",
        subtitles: str | None = "ru",
        metadata: bool = True,
    ) -> None:
        self.video = video
        self.audio = audio
        self.subtitles = subtitles
        self.metadata = metadata

    @property
    def selected(self) -> bool:
        return bool(self.video or self.audio or self.subtitles or self.metadata)


_VIDEO_CHOICES = {"best", "1080", "720", "480"}
_AUDIO_CHOICES = {"origin", "m4a", "mp3", "opus"}
_LANG = re.compile(r"^[a-z][a-z0-9-]*$")


def load_content_settings(path: Path | None = None) -> ContentSettings:
    settings = ContentSettings()
    section = _read_config(path).get("content")
    if not isinstance(section, dict):
        return settings
    video = _choice(section.get("video"), _VIDEO_CHOICES)
    audio = _choice(section.get("audio"), _AUDIO_CHOICES)
    subtitles = _subtitle_choice(section.get("subtitles"))
    metadata = _metadata_choice(section.get("metadata"))
    if video is not None:
        settings.video = video[1]
    if audio is not None:
        settings.audio = audio[1]
    if subtitles is not None:
        settings.subtitles = subtitles[1]
    if metadata is not None:
        settings.metadata = metadata
    return settings


def load_download_settings(path: Path | None = None) -> DownloadSettings:
    settings = DownloadSettings()
    section = _read_config(path).get("download")
    if not isinstance(section, dict):
        return settings
    pause_between = parse_duration(section.get("pause_between"))
    group_pause = parse_duration(section.get("group_pause"))
    group_size = section.get("group_size")
    failures = section.get("stop_after_failures")
    if pause_between is not None:
        settings.pause_between = pause_between
    if group_pause is not None:
        settings.group_pause = group_pause
    if isinstance(group_size, int) and not isinstance(group_size, bool) and group_size > 0:
        settings.group_size = group_size
    if isinstance(failures, int) and not isinstance(failures, bool) and failures > 0:
        settings.stop_after_failures = failures
    return settings


def parse_duration(value: object) -> float | None:
    """Parse seconds, or a string such as ``30s``, ``5m``, or ``2h``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text:
        return None
    unit = text[-1]
    number_text = text
    scale = 1.0
    if unit in {"s", "m", "h"}:
        number_text = text[:-1]
        scale = {"s": 1.0, "m": 60.0, "h": 3600.0}[unit]
    try:
        number = float(number_text)
    except ValueError:
        return None
    if number < 0:
        return None
    return number * scale


def load_catalog_sort(path: Path | None = None) -> str:
    """Return ``asc`` or ``desc``. Anything else, including a missing key, is ``desc``."""
    section = _read_config(path).get("catalog")
    if not isinstance(section, dict):
        return "desc"
    value = section.get("sort")
    if isinstance(value, str) and value.strip().lower() == "asc":
        return "asc"
    return "desc"


def load_paths(path: Path | None = None) -> tuple[Path | None, Path | None]:
    """Return configured input and output paths without checking that they exist.

    An empty or missing value stays unset.
    """
    section = _read_config(path).get("paths")
    if not isinstance(section, dict):
        return None, None
    return _optional_path(section.get("input")), _optional_path(section.get("output"))


def _read_config(path: Path | None) -> dict[str, object]:
    config_path = path if path is not None else Path("config.toml")
    if not config_path.is_file():
        return {}
    try:
        payload = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _off(value: object) -> bool:
    if value is False:
        return True
    return isinstance(value, str) and value.strip().lower() == "false"


def _choice(value: object, allowed: set[str]) -> tuple[bool, str | None] | None:
    """Return ``(applied, value)``, or ``None`` when the key should stay at its default."""
    if _off(value):
        return True, None
    token = ""
    if isinstance(value, str):
        token = value.strip().lower()
    elif isinstance(value, int) and not isinstance(value, bool):
        token = str(value)
    if token in allowed:
        return True, token
    return None


def _subtitle_choice(value: object) -> tuple[bool, str | None] | None:
    if _off(value):
        return True, None
    if not isinstance(value, str):
        return None
    parts = [part.strip().lower() for part in value.split(",")]
    parts = [part for part in parts if part]
    if not parts or any(_LANG.fullmatch(part) is None for part in parts):
        return None
    return True, ",".join(parts)


def _metadata_choice(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        token = value.strip().lower()
        if token == "true":
            return True
        if token == "false":
            return False
    return None


def _optional_path(value: object) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return Path(value.strip())


def _known_color(token: str) -> bool:
    name = token.removeprefix("fg:")
    if name.startswith("#") and len(name) in {4, 7}:
        return True
    return name in ANSI_COLOR_NAMES or name in ANSI_COLOR_NAMES_ALIASES


def style_token(token: str) -> str:
    if token.startswith("fg:") or " " in token:
        return token
    return f"fg:{token}"
