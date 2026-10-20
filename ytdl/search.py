"""Rank catalog titles against a typed query."""

from __future__ import annotations

import unicodedata

from ytdl.sources import Video

_PHRASE = 3_000_000
_WORDS = 2_000_000
_SUBSEQUENCE = 1_000_000


def rank(videos: list[Video], query: str) -> list[tuple[Video, tuple[tuple[int, int], ...]]]:
    """Return matching videos with highlight spans in the original title.

    An empty query keeps the catalog order. Otherwise higher scores come first,
    then the catalog number, then the id.
    """
    normalized_query = normalize(query)
    if not normalized_query:
        return [(video, ()) for video in videos]
    scored: list[tuple[int, int, str, Video, tuple[tuple[int, int], ...]]] = []
    for video in videos:
        result = score_title(normalized_query, video.title)
        if result is None:
            continue
        score, spans = result
        scored.append((score, video.n, video.id, video, spans))
    scored.sort(key=lambda row: (-row[0], row[1], row[2]))
    return [(video, spans) for _, _, _, video, spans in scored]


def score_title(
    normalized_query: str, title: str
) -> tuple[int, tuple[tuple[int, int], ...]] | None:
    normalized_title, mapping = normalize_with_map(title)
    if not normalized_query or not normalized_title:
        return None
    phrase_at = normalized_title.find(normalized_query)
    if phrase_at >= 0:
        span = _span(mapping, phrase_at, phrase_at + len(normalized_query))
        score = _PHRASE - min(phrase_at, _PHRASE - _WORDS - 1)
        return score, (span,)
    words = normalized_query.split(" ")
    word_spans: list[tuple[int, int]] = []
    positions: list[int] = []
    for word in words:
        found = normalized_title.find(word)
        if found < 0:
            word_spans = []
            break
        positions.append(found)
        word_spans.append(_span(mapping, found, found + len(word)))
    if word_spans:
        score = _WORDS - min(sum(positions), _WORDS - _SUBSEQUENCE - 1)
        return score, tuple(_merge_spans(word_spans))
    compact = normalized_query.replace(" ", "")
    matched = _subsequence_indexes(compact, normalized_title)
    if matched is None:
        return None
    span_width = matched[-1] - matched[0] + 1
    score = max(1, _SUBSEQUENCE - min(span_width, _SUBSEQUENCE - 1))
    spans = [_span(mapping, index, index + 1) for index in matched]
    return score, tuple(_merge_spans(spans))


def normalize(text: str) -> str:
    normalized, _mapping = normalize_with_map(text)
    return normalized


def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Casefold, map yo to ye, and collapse whitespace.

    The map gives the original index of each normalized character.
    """
    chars: list[str] = []
    mapping: list[int] = []
    previous_space = False
    for index, char in enumerate(text):
        folded = _fold_char(char)
        if folded is None:
            continue
        if folded.isspace():
            if chars and not previous_space:
                chars.append(" ")
                mapping.append(index)
                previous_space = True
            continue
        previous_space = False
        for piece in folded:
            chars.append(piece)
            mapping.append(index)
    if chars and chars[-1] == " ":
        chars.pop()
        mapping.pop()
    return "".join(chars), mapping


def highlight(
    title: str, spans: tuple[tuple[int, int], ...]
) -> list[tuple[str, str]]:
    """Split a title into ``(style, text)`` pieces. Matched parts use ``class:match``."""
    if not spans:
        return [("", title)]
    parts: list[tuple[str, str]] = []
    cursor = 0
    for start, end in spans:
        start = max(0, min(start, len(title)))
        end = max(start, min(end, len(title)))
        if start < cursor:
            continue
        if start > cursor:
            parts.append(("", title[cursor:start]))
        if end > start:
            parts.append(("class:match", title[start:end]))
        cursor = end
    if cursor < len(title):
        parts.append(("", title[cursor:]))
    return parts or [("", title)]


def _fold_char(char: str) -> str | None:
    if unicodedata.category(char).startswith("C") and char not in "\t\n\r ":
        return None
    if char in "ёЁ":
        folded = "е"
    else:
        folded = char.casefold()
    if any(piece.isspace() for piece in folded) or char.isspace():
        return " "
    return folded


def _span(mapping: list[int], start: int, end: int) -> tuple[int, int]:
    if start < 0 or end <= start or start >= len(mapping):
        return (0, 0)
    last = min(end - 1, len(mapping) - 1)
    return mapping[start], mapping[last] + 1


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    ordered = sorted((start, end) for start, end in spans if end > start)
    if not ordered:
        return []
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        previous_start, previous_end = merged[-1]
        if start <= previous_end:
            merged[-1] = (previous_start, max(previous_end, end))
        else:
            merged.append((start, end))
    return merged


def _subsequence_indexes(query: str, title: str) -> list[int] | None:
    if not query:
        return None
    indexes: list[int] = []
    cursor = 0
    for char in query:
        found = title.find(char, cursor)
        if found < 0:
            return None
        indexes.append(found)
        cursor = found + 1
    return indexes
