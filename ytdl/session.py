"""Interactive screen: search, queue table, and download control."""

from __future__ import annotations

import threading
from pathlib import Path

from prompt_toolkit.application import Application, get_app
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import ConditionalContainer, HSplit, VSplit, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.styles import Style

from ytdl import __version__
from ytdl.library import Prepared
from ytdl.progress import render_progress
from ytdl.runner import ProcessSlot, clear_stop, human_error, missing_tools, request_stop, run_queue
from ytdl.search import highlight, rank
from ytdl.sources import Video
from ytdl.state import (
    Item,
    counts,
    dequeue,
    enqueue_front,
    exclude_items,
    requeue_failed,
    restore_excluded,
    save_state,
)
from ytdl.theme import (
    load_colors,
    load_download_settings,
    load_screen_settings,
    style_token,
)

_VIEWS = ("search", "queue", "done", "failed", "excluded")
_VIEW_TITLES = {
    "search": "Search",
    "queue": "Queue",
    "done": "Done",
    "excluded": "Excluded",
    "failed": "Failed",
}
_MARKABLE = {"search", "queue", "excluded", "failed"}
_APP_NAME = "YTDL"


def source_banner(version: str) -> list[tuple[str, str]]:
    """Rounded plate: one space on each side of ``YTDL | version``."""
    inner = f" {_APP_NAME} | {version} "
    rule = "─" * len(inner)
    return [
        ("class:app_border", f"╭{rule}╮\n"),
        ("class:app_border", "│"),
        ("", " "),
        ("class:app_name", _APP_NAME),
        ("class:app_version", f" | {version}"),
        ("", " "),
        ("class:app_border", "│\n"),
        ("class:app_border", f"╰{rule}╯\n"),
    ]


def run_session(prepared: Prepared) -> int:
    application = build_app(prepared)
    application.run()
    return 0


def choose_source(paths: list[Path]) -> Path | None:
    if len(paths) == 1:
        return paths[0]
    index = 0
    chosen: list[Path | None] = [None]

    def fragments() -> list[tuple[str, str]]:
        lines = [
            *source_banner(__version__),
            ("", "\n"),
            ("class:header_source", " SELECT A SOURCE "),
            ("", "\n\n"),
        ]
        for row, path in enumerate(paths):
            style = "class:source_active" if row == index else ""
            prefix = "> " if row == index else "  "
            lines.append((style, f"{prefix}{path.name}\n"))
        lines.append(("", "\n"))
        lines.append(("class:source_open", "Enter: Open"))
        lines.append(("class:hint_common", "  "))
        lines.append(("class:source_quit", "Ctrl+Q: Quit"))
        return lines

    bindings = KeyBindings()

    @bindings.add("up")
    def _up(event: object) -> None:
        nonlocal index
        index = max(0, index - 1)
        _invalidate(event)

    @bindings.add("down")
    def _down(event: object) -> None:
        nonlocal index
        index = min(len(paths) - 1, index + 1)
        _invalidate(event)

    @bindings.add("enter")
    def _enter(event: object) -> None:
        chosen[0] = paths[index]
        _exit(event)

    @bindings.add("c-q")
    @bindings.add("c-c")
    def _quit(event: object) -> None:
        _exit(event)

    app = Application(
        layout=Layout(Window(FormattedTextControl(fragments), always_hide_cursor=True)),
        key_bindings=bindings,
        full_screen=True,
        mouse_support=False,
        style=_style(),
    )
    app.run()
    return chosen[0]


def build_app(prepared: Prepared, *, input=None, output=None) -> Application:  # type: ignore[no-untyped-def]
    screen = _Screen(prepared)
    search = Window(
        BufferControl(buffer=screen.buffer),
        height=1,
        wrap_lines=False,
        dont_extend_height=True,
    )
    downloading = Condition(lambda: screen.downloading)
    has_message = Condition(lambda: bool(screen.message))
    body = Window(FormattedTextControl(screen.body), always_hide_cursor=True, wrap_lines=False)
    container = HSplit(
        [
            Window(FormattedTextControl(screen.status_line), height=1),
            Window(FormattedTextControl(lambda: ""), height=1),
            ConditionalContainer(
                Window(FormattedTextControl(screen.progress), height=2, wrap_lines=False),
                filter=downloading,
            ),
            ConditionalContainer(
                Window(FormattedTextControl(lambda: ""), height=1),
                filter=downloading,
            ),
            ConditionalContainer(
                Window(FormattedTextControl(screen.message_line), height=1),
                filter=has_message,
            ),
            ConditionalContainer(
                Window(FormattedTextControl(lambda: ""), height=1),
                filter=has_message,
            ),
            body,
            Window(FormattedTextControl(lambda: ""), height=1),
            Window(FormattedTextControl(screen.hints), height=2),
            Window(FormattedTextControl(lambda: ""), height=1),
            VSplit(
                [
                    Window(
                        FormattedTextControl(lambda: [("class:hint_key", "Search: ")]),
                        width=8,
                        height=1,
                        dont_extend_width=True,
                    ),
                    search,
                ],
                height=1,
            ),
        ]
    )
    app: Application = Application(
        layout=Layout(container, focused_element=search),
        key_bindings=screen.bindings(),
        style=_style(screen.colors),
        full_screen=True,
        mouse_support=False,
        enable_page_navigation_bindings=False,
        input=input,
        output=output,
    )
    screen.attach(app)
    return app


class _Screen:
    def __init__(self, prepared: Prepared) -> None:
        self.prepared = prepared
        self.view = "search"
        self.list_index = 0
        self.list_offset = 0
        self.colors = load_colors()
        self.marks: set[str] = set()
        self.message = ""
        self.message_kind = "info"
        self._message_token = 0
        self._message_timer: threading.Timer | None = None
        self.downloading = False
        self._reset_progress()
        self.abort_event = threading.Event()
        self.stop_event = threading.Event()
        self.process_slot = ProcessSlot()
        self.thread: threading.Thread | None = None
        self.app: Application | None = None
        self.buffer = Buffer(multiline=False)

        def on_change(_buffer: Buffer) -> None:
            self.list_index = 0
            self.list_offset = 0
            if self.app is not None:
                self.app.invalidate()

        self.buffer.on_text_changed += on_change

    def attach(self, app: Application) -> None:
        self.app = app

    def bindings(self) -> KeyBindings:
        screen = self
        search = Condition(lambda: screen.view == "search")
        markable = Condition(lambda: screen.view in _MARKABLE)
        removable = Condition(lambda: screen.view in {"queue", "excluded", "failed"})
        queue_view = Condition(lambda: screen.view == "queue")
        stopping = Condition(lambda: screen.downloading and screen.view == "queue")
        bindings = KeyBindings()

        @bindings.add("up")
        def _up(event: object) -> None:
            screen.move(-1)
            _invalidate(event)

        @bindings.add("down")
        def _down(event: object) -> None:
            screen.move(1)
            _invalidate(event)

        @bindings.add("s-up")
        def _shift_up(event: object) -> None:
            screen.shift_move(-1)
            _invalidate(event)

        @bindings.add("s-down")
        def _shift_down(event: object) -> None:
            screen.shift_move(1)
            _invalidate(event)

        @bindings.add("insert")
        def _insert(event: object) -> None:
            screen.shift_move(1)
            _invalidate(event)

        @bindings.add("tab")
        def _tab(event: object) -> None:
            screen._cycle(1)
            _invalidate(event)

        @bindings.add("s-tab")
        def _back_tab(event: object) -> None:
            screen._cycle(-1)
            _invalidate(event)

        @bindings.add("pageup")
        def _page_up(event: object) -> None:
            screen.move(-10)
            _invalidate(event)

        @bindings.add("pagedown")
        def _page_down(event: object) -> None:
            screen.move(10)
            _invalidate(event)

        @bindings.add("c-a", filter=markable)
        def _mark_all(event: object) -> None:
            screen.toggle_all()

        @bindings.add("enter", filter=search)
        def _add(event: object) -> None:
            screen.add_to_queue()

        @bindings.add("c-e", filter=search)
        def _exclude(event: object) -> None:
            screen.exclude_marked()

        @bindings.add("delete", filter=removable)
        def _remove(event: object) -> None:
            screen.remove_marked()

        @bindings.add("c-r", filter=queue_view)
        def _start(event: object) -> None:
            screen.start_download()

        @bindings.add("c-s", filter=stopping)
        def _soft(event: object) -> None:
            screen.soft_stop()

        @bindings.add("c-c", filter=stopping)
        def _abort(event: object) -> None:
            screen.abort_download()

        @bindings.add("c-q")
        def _quit(event: object) -> None:
            screen.quit(event)

        return bindings

    def _cycle(self, step: int) -> None:
        index = _VIEWS.index(self.view) if self.view in _VIEWS else 0
        self.view = _VIEWS[(index + step) % len(_VIEWS)]
        self.list_index = 0
        self.list_offset = 0

    def move(self, delta: int) -> None:
        count = len(self._visible())
        if count <= 0:
            self.list_index = 0
            return
        self.list_index = max(0, min(self.list_index + delta, count - 1))

    def shift_move(self, delta: int) -> None:
        if self.view not in _MARKABLE:
            self.move(delta)
            return
        video_id = self._current_id()
        if video_id is None:
            self.move(delta)
            return
        with self.prepared.lock:
            item = self.prepared.state.items.get(video_id)
            status = item.status if item is not None else ""
        if status != "done":
            if video_id in self.marks:
                self.marks.remove(video_id)
            else:
                self.marks.add(video_id)
        self.move(delta)
        self.clear_message()
        self._redraw()

    def toggle_all(self) -> None:
        visible = [item.id for item, _spans in self._visible() if item.status != "done"]
        if visible and all(video_id in self.marks for video_id in visible):
            for video_id in visible:
                self.marks.discard(video_id)
        else:
            self.marks.update(visible)
        self._redraw()

    def add_to_queue(self) -> None:
        if self.view != "search":
            return
        ids = self._target_ids()
        with self.prepared.lock:
            added = enqueue_front(self.prepared.state, ids)
            if added:
                save_state(self.prepared.state_path, self.prepared.state)
        for video_id in added:
            self.marks.discard(video_id)
        self.clear_message()
        self._redraw()

    def exclude_marked(self) -> None:
        if self.view != "search":
            return
        ids = self._target_ids()
        with self.prepared.lock:
            excluded = exclude_items(self.prepared.state, ids)
            if excluded:
                save_state(self.prepared.state_path, self.prepared.state)
        for video_id in excluded:
            self.marks.discard(video_id)
        self.clear_message()
        self._redraw()

    def remove_marked(self) -> None:
        ids = self._target_ids()
        with self.prepared.lock:
            if self.view == "excluded":
                changed = restore_excluded(self.prepared.state, ids)
            elif self.view == "failed":
                changed = requeue_failed(self.prepared.state, ids)
            else:
                changed = dequeue(self.prepared.state, ids)
            if changed:
                save_state(self.prepared.state_path, self.prepared.state)
        for video_id in changed:
            self.marks.discard(video_id)
        self.clear_message()
        self._redraw()

    def start_download(self) -> None:
        if self.downloading:
            return
        with self.prepared.lock:
            has_items = bool(self.prepared.state.queue)
        if not has_items:
            self.show_message("Queue is empty", "info")
            return
        if not self.prepared.content.selected:
            self.show_message("Nothing selected in [content]", "error")
            return
        missing = missing_tools()
        if missing:
            self.show_message("Not found in PATH: " + ", ".join(missing), "error")
            return
        self.stop_event.clear()
        self.abort_event.clear()
        clear_stop(self.prepared.out_dir)
        self.downloading = True
        self.view = "queue"
        self.list_index = 0
        self.list_offset = 0
        self.clear_message()
        self._reset_progress()
        if self.app is not None:
            self.app.refresh_interval = 0.2
        self.thread = threading.Thread(target=self._download, name="ytdl-download", daemon=True)
        self.thread.start()
        self._redraw()

    def soft_stop(self) -> None:
        if not self.downloading:
            return
        self.stop_event.set()
        request_stop(self.prepared.out_dir)
        self.show_message("Stopping after the current video", "info")

    def abort_download(self) -> None:
        if not self.downloading:
            return
        self.abort_event.set()
        self.process_slot.kill()
        self.show_message("Aborting the current video", "info")

    def quit(self, event: object) -> None:
        self._cancel_message_timer()
        if self.downloading:
            self.abort_event.set()
            self.process_slot.kill()
            if self.thread is not None:
                self.thread.join(timeout=8)
        _exit(event)

    def status_line(self) -> list[tuple[str, str]]:
        with self.prepared.lock:
            values = counts(self.prepared.videos, self.prepared.state)
        fields = (
            ("status_data", "Data", self.prepared.source.name),
            ("status_total", "Total", str(values["total"])),
            ("status_queued", "Queued", str(values["queued"])),
            ("status_done", "Done", str(values["done"])),
            ("status_failed", "Failed", str(values["failed"])),
            ("status_excluded", "Excluded", str(values["excluded"])),
        )
        parts: list[tuple[str, str]] = []
        for index, (key, label, value) in enumerate(fields):
            if index:
                parts.append(("", "  "))
            parts.append((f"class:{key}", f"{label}: {value}"))
        return parts

    def _reset_progress(self) -> None:
        self.progress_index = 0
        self.progress_total = 0
        self.progress_number = 0
        self.progress_title = ""
        self.progress_line = ""

    def progress(self) -> list[tuple[str, str]]:
        if self.progress_total <= 0:
            return [("", "\n")]
        return render_progress(
            index=self.progress_index,
            total=self.progress_total,
            number=self.progress_number,
            title=self.progress_title,
            line=self.progress_line,
            width=_columns(),
        )

    def show_message(self, text: str, kind: str = "info", *, seconds: float | None = None) -> None:
        self._cancel_message_timer()
        self._message_token += 1
        token = self._message_token
        self.message = text
        self.message_kind = kind if kind in _MESSAGE_LABELS else "info"
        delay = load_screen_settings().message_seconds if seconds is None else seconds
        if text and delay > 0:
            timer = threading.Timer(delay, self._expire_message, args=(token,))
            timer.daemon = True
            self._message_timer = timer
            timer.start()
        self._redraw()

    def clear_message(self) -> None:
        self._cancel_message_timer()
        self._message_token += 1
        self.message = ""

    def message_line(self) -> list[tuple[str, str]]:
        if not self.message:
            return []
        label = _MESSAGE_LABELS.get(self.message_kind, _MESSAGE_LABELS["info"])
        return [
            (f"class:message_{self.message_kind}", f" {label} "),
            ("class:message_text", f"  {self.message}"),
        ]

    def _expire_message(self, token: int) -> None:
        if token != self._message_token:
            return
        self.message = ""
        self._redraw()

    def _cancel_message_timer(self) -> None:
        timer = self._message_timer
        self._message_timer = None
        if timer is not None:
            timer.cancel()

    def hints(self) -> list[tuple[str, str]]:
        if self.view == "done":
            first = [("class:hint_common", "Ctrl+Q: Quit")]
        else:
            first = _mono_hints(
                (
                    ("Shift+Up/Down", "Mark"),
                    ("Insert", "Mark"),
                    ("Ctrl+A", "Mark/Clear All"),
                    ("Ctrl+Q", "Quit"),
                )
            )
        second_rows = {
            "search": (
                ("Enter", "Add", "hint_add"),
                ("Ctrl+E", "Exclude", "hint_exclude"),
                ("Tab", "Queue", "hint_tab"),
            ),
            "queue": (
                ("Delete", "Remove", "hint_remove"),
                ("Tab", "Done", "hint_tab"),
            )
            if self.downloading
            else (
                ("Delete", "Remove", "hint_remove"),
                ("Ctrl+R", "Start", "hint_start"),
                ("Tab", "Done", "hint_tab"),
            ),
            "done": (("Tab", "Failed", "hint_tab"),),
            "failed": (
                ("Delete", "Remove", "hint_remove"),
                ("Tab", "Excluded", "hint_tab"),
            ),
            "excluded": (
                ("Delete", "Remove", "hint_remove"),
                ("Tab", "Search", "hint_tab"),
            ),
        }
        second = list(second_rows[self.view])
        if self.downloading and self.view == "queue":
            second.extend(
                (
                    ("Ctrl+S", "Stop after current", "tab_queue"),
                    ("Ctrl+C", "Abort", "hint_stop"),
                )
            )
        return [*first, ("", "\n"), *_colored_hints(second)]

    def body(self) -> list[tuple[str, str]]:
        rows = self._visible()
        extra = 0
        if self.downloading:
            extra += 3
        if self.message:
            extra += 2
        height = _visible_rows(extra)
        self._clamp_list(len(rows), height)
        lines: list[tuple[str, str]] = [
            ("class:header_" + self.view, f" {_VIEW_TITLES[self.view].upper()} "),
            ("", "\n\n"),
        ]
        if not rows:
            lines.append(("", "No matches\n"))
            return lines
        window = rows[self.list_offset : self.list_offset + height]
        width = _columns()
        digits = self._number_width()
        undated_ids = {video.id for video in self.prepared.videos if not video.published}
        for offset, (item, spans) in enumerate(window):
            index = self.list_offset + offset
            selected = index == self.list_index
            marked = item.id in self.marks
            undated = item.id in undated_ids
            number = f"{item.n:0{digits}d}"
            title_width = max(8, width - len(number) - 5)
            detail = item.title
            if item.status == "failed" and item.error:
                detail = f"{item.title}  {human_error(item.error)}"
            pieces = _clip_parts(highlight(detail, spans), title_width)
            mark_style = _paint("", False, False, marked)
            title_style = _paint("", selected, item.status == "done", marked, undated)
            lines.append((mark_style, "*" if marked else " "))
            lines.append(("", " "))
            lines.append(("class:row_number", number))
            lines.append(("", " "))
            lines.append((title_style, " "))
            for style, text in pieces:
                lines.append((_paint(style, selected, item.status == "done", marked, undated), text))
            lines.append((title_style, " "))
            lines.append(("", "\n"))
        return lines

    def _download(self) -> None:
        result = "error"
        try:
            result = run_queue(
                self.prepared.state,
                self.prepared.out_dir,
                self.prepared.state_path,
                lock=self.prepared.lock,
                abort_event=self.abort_event,
                stop_event=self.stop_event,
                process_slot=self.process_slot,
                on_item=self._on_item,
                on_progress=self._on_progress,
                on_update=self._redraw,
                content=self.prepared.content,
            )
        except RuntimeError as exc:
            self.show_message(str(exc), "error")
        except Exception as exc:
            self.show_message(str(exc), "error")
        else:
            text, kind = _result_message(result)
            self.show_message(text, kind)
        finally:
            self.downloading = False
            self._reset_progress()
            if self.app is not None:
                self.app.refresh_interval = None
                self.app.invalidate()

    def _on_item(self, index: int, total: int, item: Item) -> None:
        self.progress_index = index
        self.progress_total = total
        self.progress_number = item.n
        self.progress_title = item.title
        self.progress_line = ""
        self._redraw()

    def _on_progress(self, line: str) -> None:
        self.progress_line = line
        self._redraw()

    def _visible(self) -> list[tuple[Item, tuple[tuple[int, int], ...]]]:
        with self.prepared.lock:
            base = self._base_items()
        videos = [
            Video(n=item.n, id=item.id, title=item.title, published=None)
            for item in base
        ]
        ranked = rank(videos, self.buffer.text)
        by_id = {item.id: item for item in base}
        return [(by_id[video.id], spans) for video, spans in ranked]

    def _base_items(self) -> list[Item]:
        items = self.prepared.state.items
        videos = self.prepared.videos
        if self.view == "queue":
            catalog_ids = {video.id for video in videos}
            return [
                items[video_id]
                for video_id in self.prepared.state.queue
                if video_id in items and video_id in catalog_ids
            ]
        if self.view == "failed":
            rows = [items[video.id] for video in videos if video.id in items and items[video.id].status == "failed"]
            rows.sort(key=lambda item: (item.updated_at, item.id), reverse=True)
            return rows
        wanted = {"search": "pending", "done": "done", "excluded": "excluded"}.get(self.view, "pending")
        return [items[video.id] for video in videos if video.id in items and items[video.id].status == wanted]

    def _target_ids(self) -> list[str]:
        rows = self._visible()
        visible_ids = [item.id for item, _spans in rows]
        marked = [video_id for video_id in visible_ids if video_id in self.marks]
        if marked:
            return marked
        if not visible_ids:
            return []
        index = max(0, min(self.list_index, len(visible_ids) - 1))
        return [visible_ids[index]]

    def _current_id(self) -> str | None:
        rows = self._visible()
        if not rows:
            return None
        index = max(0, min(self.list_index, len(rows) - 1))
        return rows[index][0].id

    def _clamp_list(self, count: int, height: int) -> None:
        if count <= 0:
            self.list_index = 0
            self.list_offset = 0
            return
        self.list_index = max(0, min(self.list_index, count - 1))
        if self.list_index < self.list_offset:
            self.list_offset = self.list_index
        elif self.list_index >= self.list_offset + height:
            self.list_offset = self.list_index - height + 1
        self.list_offset = max(0, min(self.list_offset, max(0, count - height)))

    def _number_width(self) -> int:
        largest = max((video.n for video in self.prepared.videos), default=0)
        return max(1, len(str(largest)))

    def _redraw(self) -> None:
        if self.app is not None:
            self.app.invalidate()


_MESSAGE_LABELS = {
    "error": "ERROR",
    "done": "DONE",
    "info": "INFO",
}


def _result_message(result: str) -> tuple[str, str]:
    if result == "stopped":
        return "Stopped", "info"
    if result == "aborted":
        return "Download aborted", "info"
    if result == "empty":
        return "Queue is empty", "info"
    if result == "failures":
        count = load_download_settings().stop_after_failures
        return f"Stopped after {count} failures in a row", "error"
    if result == "unconfigured":
        return "Nothing selected in [content]", "error"
    if result == "finished":
        return "Queue finished", "done"
    return "", "info"


def _paint(style: str, selected: bool, done: bool, marked: bool = False, undated: bool = False) -> str:
    if marked and selected:
        return "class:selected class:row_mark"
    if marked:
        return "class:row_mark"
    if selected:
        return "class:selected"
    if done:
        return "class:row_done"
    if undated and not style:
        return "class:row_undated"
    return style


def _clip(text: str, width: int) -> str:
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."


def _clip_parts(parts: list[tuple[str, str]], width: int) -> list[tuple[str, str]]:
    remaining = width
    clipped: list[tuple[str, str]] = []
    for style, text in parts:
        if remaining <= 0:
            break
        if len(text) <= remaining:
            clipped.append((style, text))
            remaining -= len(text)
            continue
        clipped.append((style, _clip(text, remaining)))
        remaining = 0
    return clipped


def _visible_rows(extra: int = 0) -> int:
    try:
        available = get_app().output.get_size().rows - 9 - extra
    except Exception:
        available = 12
    return max(3, available)


def _columns() -> int:
    try:
        return max(40, get_app().output.get_size().columns)
    except Exception:
        return 80


def _mono_hints(pairs: tuple[tuple[str, str], ...]) -> list[tuple[str, str]]:
    parts: list[tuple[str, str]] = []
    for index, (key, action) in enumerate(pairs):
        if index:
            parts.append(("class:hint_common", "  "))
        parts.append(("class:hint_common", f"{key}: {action}"))
    return parts


def _colored_hints(pairs: list[tuple[str, str, str]]) -> list[tuple[str, str]]:
    parts: list[tuple[str, str]] = []
    for index, (key, action, color) in enumerate(pairs):
        if index:
            parts.append(("", "  "))
        parts.append((f"class:{color}", f"{key}: {action}"))
    return parts


def _style(colors: dict[str, str] | None = None) -> Style:
    palette = colors if colors is not None else load_colors()
    rules = {key: style_token(value) for key, value in palette.items()}
    for view, color_key in (
        ("search", "tab_search"),
        ("queue", "tab_queue"),
        ("done", "tab_done"),
        ("excluded", "tab_excluded"),
        ("failed", "tab_failed"),
    ):
        rules[f"header_{view}"] = f"bold reverse {style_token(palette[color_key])}"
    rules["header_source"] = f"bold reverse {style_token(palette['source_header'])}"
    rules.update(
        {
            "status": "reverse",
            "header": "bold reverse",
            "match": "bold fg:ansiyellow",
            "selected": "reverse",
            "progress_text": "fg:ansiwhite",
            "progress_track": "fg:ansibrightblack",
            "message_error": f"bold reverse {style_token(palette['tab_failed'])}",
            "message_done": f"bold reverse {style_token(palette['tab_done'])}",
            "message_info": f"bold reverse {style_token(palette['tab_search'])}",
            "message_text": "fg:ansiwhite",
            "app_border": style_token(palette["source_header"]),
            "app_name": "fg:ansiwhite",
            "app_version": "fg:#888888",
        }
    )
    return Style.from_dict(rules)


def _invalidate(event: object) -> None:
    app = getattr(event, "app", None)
    if app is not None:
        app.invalidate()


def _exit(event: object) -> None:
    app = getattr(event, "app", None)
    if app is not None:
        app.exit()
