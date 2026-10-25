"""Two-line download block for the interactive screen."""

from __future__ import annotations

import re
from dataclasses import dataclass

_BAR = 20
_DOWNLOAD = re.compile(r"^\[download\]\s*(?P<body>.*)$")
_TAG = re.compile(r"^\[(?P<tag>[^]]+)\]\s*(?P<rest>.*)$")
_FRAG = re.compile(r"\s*\(frag\s+\d+(?:/\d+)?\)\s*$")
_PERCENT = re.compile(r"^(?P<percent>N/A|\d+(?:\.\d+)?)%")
_OF = re.compile(r"\bof\s+(?P<tilde>~)?\s*(?P<size>\S+)")
_AT = re.compile(r"\bat\s+(?P<speed>\S+)")
_ETA = re.compile(r"\bETA\s+(?P<eta>\S+)")
_IN = re.compile(r"\bin\s+(?P<elapsed>\d+:\d+(?::\d+)?)")
_AMOUNT = re.compile(r"^(?P<num>\d+(?:\.\d+)?)(?P<unit>(?:[KMGTPEZY]i)?B)(?P<rate>/s)?$")
_CLOCK = re.compile(r"^\d{2}:\d{2}:\d{2}$")
_SIZE_EMPTY = "   --.--  --"
_ETA_EMPTY = "--:--:--"
_SPEED_EMPTY = "  --.--  --/s"


@dataclass(frozen=True)
class _Amount:
    number: float
    unit: str
    approximate: bool = False


@dataclass(frozen=True)
class _Meter:
    percent: float
    size: _Amount | None
    eta: str
    speed: _Amount | None


def render_progress(
    *,
    index: int,
    total: int,
    number: int,
    title: str,
    line: str,
    width: int,
) -> list[tuple[str, str]]:
    """Badge, title, and either a meter or a quiet status line."""
    badge = f" {index}/{total} "
    number_text = str(number)
    title_width = width - len(badge) - 2 - len(number_text) - 2
    shown = _clip(title, title_width) if title_width > 0 else ""
    parts: list[tuple[str, str]] = [
        ("class:header_queue", badge),
        ("", "  "),
        ("class:row_number", number_text),
    ]
    if shown:
        parts.append(("", "  "))
        parts.append(("class:progress_text", shown))
    parts.append(("", "\n"))
    parts.extend(_second_line(line, width))
    return parts


def _second_line(line: str, width: int) -> list[tuple[str, str]]:
    meter = _parse_meter(line)
    if meter is not None:
        return _fit([*_bar(meter.percent), ("", "  "), *_fields(meter)], width)
    return _phase(line, width)


def _parse_meter(line: str) -> _Meter | None:
    match = _DOWNLOAD.match(line.strip())
    if match is None:
        return None
    body = _FRAG.sub("", match.group("body")).strip()
    percent = _PERCENT.match(body)
    if percent is None or percent.group("percent") == "N/A":
        return None
    rest = body[percent.end() :]
    elapsed = _IN.search(rest)
    eta = _ETA.search(rest)
    when = elapsed.group("elapsed") if elapsed else (eta.group("eta") if eta else "")
    return _Meter(
        float(percent.group("percent")),
        _size(rest),
        when,
        _speed(rest),
    )


def _size(rest: str) -> _Amount | None:
    match = _OF.search(rest)
    if match is None:
        return None
    parsed = _parse_amount(match.group("size"))
    if parsed is None:
        return None
    number, unit = parsed
    return _Amount(number, unit, approximate=match.group("tilde") is not None)


def _speed(rest: str) -> _Amount | None:
    match = _AT.search(rest)
    if match is None:
        return None
    parsed = _parse_amount(match.group("speed"))
    if parsed is None:
        return None
    number, unit = parsed
    return _Amount(number, unit)


def _parse_amount(token: str) -> tuple[float, str] | None:
    if token.lower().startswith("unknown") or token.upper() == "N/A":
        return None
    match = _AMOUNT.fullmatch(token)
    if match is None:
        return None
    return float(match.group("num")), match.group("unit")


def _format_size(amount: _Amount | None) -> str:
    if amount is None:
        return _SIZE_EMPTY
    mark = "~" if amount.approximate else " "
    return f"{mark}{amount.number:7.2f} {amount.unit:>3}"


def _format_speed(amount: _Amount | None) -> str:
    if amount is None:
        return _SPEED_EMPTY
    return f"{amount.number:7.2f} {amount.unit:>3}/s"


def _format_eta(token: str) -> str:
    """Always ``HH:MM:SS``. An ETA from yt-dlp has already lost one leading ``00:``."""
    text = token.strip()
    if text.count(":") == 1:
        text = "00:" + text
    if _CLOCK.fullmatch(text):
        return text
    return _ETA_EMPTY


def _bar(percent: float) -> list[tuple[str, str]]:
    clamped = min(100.0, max(0.0, percent))
    shown = round(clamped, 1)
    filled = max(0, min(_BAR, round(shown * _BAR / 100)))
    parts: list[tuple[str, str]] = []
    if filled:
        style = "class:tab_done" if shown >= 100 else "class:tab_queue"
        parts.append((style, "█" * filled))
    empty = _BAR - filled
    if empty:
        parts.append(("class:progress_track", "░" * empty))
    return parts


def _fields(meter: _Meter) -> list[tuple[str, str]]:
    fields = (
        ("class:progress_text", _percent_label(meter.percent)),
        ("class:hint_common", _format_size(meter.size)),
        ("class:hint_common", _format_eta(meter.eta)),
        ("class:status_data", _format_speed(meter.speed)),
    )
    parts: list[tuple[str, str]] = []
    for index, field in enumerate(fields):
        if index:
            parts.append(("", "  "))
        parts.append(field)
    return parts


def _percent_label(percent: float) -> str:
    shown = round(min(100.0, max(0.0, percent)), 1)
    return f"{shown:5.1f}%"


def _phase(line: str, width: int) -> list[tuple[str, str]]:
    text = line.strip()
    if not text:
        return []
    match = _TAG.match(text)
    if match is None:
        return _fit([("class:hint_common", text)], width)
    parts: list[tuple[str, str]] = [("class:hint_common", match.group("tag").strip())]
    rest = match.group("rest").strip()
    if rest:
        parts.append(("", "  "))
        parts.append(("class:hint_common", rest))
    return _fit(parts, width)


def _fit(parts: list[tuple[str, str]], width: int) -> list[tuple[str, str]]:
    remaining = width
    fitted: list[tuple[str, str]] = []
    for style, text in parts:
        if remaining <= 0:
            break
        if len(text) <= remaining:
            fitted.append((style, text))
            remaining -= len(text)
            continue
        fitted.append((style, _clip(text, remaining)))
        remaining = 0
    return fitted


def _clip(text: str, width: int) -> str:
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."
