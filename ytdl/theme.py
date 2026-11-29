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
    """Which files one queue item should fetch, and what goes inside the video."""

    def __init__(
        self,
        *,
        video_file: bool = True,
        video_audio: bool = True,
        video_cover: bool = True,
        video_format: str = "mp4",
        video_quality: str = "best",
        audio_file: bool = False,
        audio_format: str = "origin",
        audio_quality: str = "best",
        subtitle_file: bool = True,
        subtitle_format: str = "origin",
        subtitle_langs: str = "ru",
        cover_file: bool = False,
        cover_format: str = "origin",
        cover_quality: str = "best",
        info_file: bool = True,
    ) -> None:
        self.video_file = video_file
        self.video_audio = video_audio
        self.video_cover = video_cover
        self.video_format = video_format
        self.video_quality = video_quality
        self.audio_file = audio_file
        self.audio_format = audio_format
        self.audio_quality = audio_quality
        self.subtitle_file = subtitle_file
        self.subtitle_format = subtitle_format
        self.subtitle_langs = subtitle_langs
        self.cover_file = cover_file
        self.cover_format = cover_format
        self.cover_quality = cover_quality
        self.info_file = info_file

    @property
    def selected(self) -> bool:
        return bool(
            self.video_file
            or self.audio_file
            or (self.subtitle_file and self.subtitle_langs)
            or self.cover_file
            or self.info_file
        )


_VIDEO_FORMATS = {"origin", "mp4", "webm"}
_VIDEO_QUALITIES = {"best", "2160", "1440", "1080", "720", "480"}
_AUDIO_FORMATS = {"origin", "m4a", "mp3", "opus"}
_SUBTITLE_FORMATS = {"origin", "vtt", "srt"}
_COVER_FORMATS = {"origin", "jpg", "png", "webp"}
_LANG = re.compile(r"^[a-z][a-z0-9-]*$")


def load_content_settings(path: Path | None = None, overlay: object = None) -> ContentSettings:
    """Read ``config.toml``, then apply a catalog ``content`` object on top.

    A missing section or a value that does not parse leaves the current field.
    """
    settings = ContentSettings()
    _apply_content(settings, _read_config(path).get("content"))
    _apply_content(settings, overlay)
    return settings


def _apply_content(settings: ContentSettings, section: object) -> None:
    if not isinstance(section, dict):
        return
    _apply_video(settings, section.get("video"))
    _apply_audio(settings, section.get("audio"))
    _apply_subtitle(settings, section.get("subtitle"))
    _apply_cover(settings, section.get("cover"))
    _apply_info(settings, section.get("info"))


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


def _apply_video(settings: ContentSettings, section: object) -> None:
    if not isinstance(section, dict):
        return
    file_flag = _bool_choice(section.get("file"))
    audio = _bool_choice(section.get("audio"))
    cover = _bool_choice(section.get("cover"))
    container = _token(section.get("format"), _VIDEO_FORMATS)
    quality = _token(section.get("quality"), _VIDEO_QUALITIES)
    if file_flag is not None:
        settings.video_file = file_flag
    if audio is not None:
        settings.video_audio = audio
    if cover is not None:
        settings.video_cover = cover
    if container is not None:
        settings.video_format = container
    if quality is not None:
        settings.video_quality = quality


def _apply_audio(settings: ContentSettings, section: object) -> None:
    if not isinstance(section, dict):
        return
    file_flag = _bool_choice(section.get("file"))
    container = _token(section.get("format"), _AUDIO_FORMATS)
    quality = _token(section.get("quality"), {"best"})
    if file_flag is not None:
        settings.audio_file = file_flag
    if container is not None:
        settings.audio_format = container
    if quality is not None:
        settings.audio_quality = quality


def _apply_subtitle(settings: ContentSettings, section: object) -> None:
    if not isinstance(section, dict):
        return
    file_flag = _bool_choice(section.get("file"))
    container = _token(section.get("format"), _SUBTITLE_FORMATS)
    langs = _langs(section.get("langs"))
    if file_flag is not None:
        settings.subtitle_file = file_flag
    if container is not None:
        settings.subtitle_format = container
    if langs is not None:
        settings.subtitle_langs = langs


def _apply_cover(settings: ContentSettings, section: object) -> None:
    if not isinstance(section, dict):
        return
    file_flag = _bool_choice(section.get("file"))
    container = _token(section.get("format"), _COVER_FORMATS)
    quality = _token(section.get("quality"), {"best"})
    if file_flag is not None:
        settings.cover_file = file_flag
    if container is not None:
        settings.cover_format = container
    if quality is not None:
        settings.cover_quality = quality


def _apply_info(settings: ContentSettings, section: object) -> None:
    if not isinstance(section, dict):
        return
    file_flag = _bool_choice(section.get("file"))
    if file_flag is not None:
        settings.info_file = file_flag


def _bool_choice(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        token = value.strip().lower()
        if token == "true":
            return True
        if token == "false":
            return False
    return None


def _token(value: object, allowed: set[str]) -> str | None:
    if isinstance(value, str):
        token = value.strip().lower()
    elif isinstance(value, int) and not isinstance(value, bool):
        token = str(value)
    else:
        return None
    if token in allowed:
        return token
    return None


def _langs(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    parts = [part.strip().lower() for part in value.split(",")]
    parts = [part for part in parts if part]
    if not parts or any(_LANG.fullmatch(part) is None for part in parts):
        return None
    return ",".join(parts)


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
