"""Slice an ordered list into fixed-size pages."""

from __future__ import annotations

from typing import TypeVar

T = TypeVar("T")

PAGE_SIZE = 10


def paginate(items: list[T], page: int, page_size: int = PAGE_SIZE) -> tuple[list[T], int, int]:
    """Return the page slice, the clamped page index, and the page count.

    An empty list is one blank page so the label stays ``page 1/1``.
    """
    if page_size <= 0:
        raise ValueError("page_size must be positive")
    if not items:
        return [], 0, 1
    pages = (len(items) + page_size - 1) // page_size
    clamped = max(0, min(page, pages - 1))
    start = clamped * page_size
    return items[start : start + page_size], clamped, pages
