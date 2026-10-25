import json
import tempfile
import unittest
from pathlib import Path

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.layout.containers import ConditionalContainer, HSplit, Window
from prompt_toolkit.output import DummyOutput

from ytdl.library import prepare
from ytdl.progress import render_progress
from ytdl.session import _Screen, build_app

_LIVE = (
    "[download]  16.6% of ~  900.21MiB at    3.10MiB/s ETA     04:00 (frag 114/694)"
)
_DONE = "[download] 100% of    10.00MiB in 00:00:03 at 3.33MiB/s"
_UNKNOWN = "[download]   N/A% of ~       N/A at  Unknown B/s ETA  Unknown"


def _text(parts: list[tuple[str, str]]) -> str:
    return "".join(piece for _style, piece in parts)


def _meter(line: str) -> tuple[str, str, str, str]:
    parts = render_progress(index=1, total=1, number=1, title="One", line=line, width=80)
    percent = next(piece for style, piece in parts if style == "class:progress_text" and piece.endswith("%"))
    size, eta = [piece for style, piece in parts if style == "class:hint_common"]
    speed = next(piece for style, piece in parts if style == "class:status_data")
    return percent, size, eta, speed


class ProgressRenderTests(unittest.TestCase):
    def test_live_line_orders_percent_size_eta_and_speed(self) -> None:
        parts = render_progress(
            index=1,
            total=8,
            number=11,
            title="Trade wars",
            line=_LIVE,
            width=80,
        )
        self.assertIn(("class:header_queue", " 1/8 "), parts)
        self.assertIn(("class:row_number", "11"), parts)
        self.assertIn(("class:progress_text", "Trade wars"), parts)
        self.assertIn(("class:tab_queue", "███"), parts)
        self.assertIn(("class:progress_text", " 16.6%"), parts)
        self.assertIn(("class:hint_common", "~ 900.21 MiB"), parts)
        self.assertIn(("class:hint_common", "00:04:00"), parts)
        self.assertIn(("class:status_data", "   3.10 MiB/s"), parts)
        second = _text(parts).split("\n", 1)[1]
        self.assertLess(second.index(" 16.6%"), second.index("~ 900.21 MiB"))
        self.assertLess(second.index("~ 900.21 MiB"), second.index("00:04:00"))
        self.assertLess(second.index("00:04:00"), second.index("   3.10 MiB/s"))
        self.assertNotIn("frag", second)
        self.assertNotIn("114/694", second)

    def test_finished_line_fills_the_bar_and_shows_elapsed(self) -> None:
        parts = render_progress(
            index=2,
            total=8,
            number=12,
            title="Parks",
            line=_DONE,
            width=80,
        )
        self.assertIn(("class:tab_done", "█" * 20), parts)
        self.assertFalse(any(style == "class:progress_track" for style, _piece in parts))
        self.assertIn(("class:progress_text", "100.0%"), parts)
        self.assertIn(("class:hint_common", "   10.00 MiB"), parts)
        self.assertIn(("class:hint_common", "00:00:03"), parts)
        self.assertIn(("class:status_data", "   3.33 MiB/s"), parts)
        second = _text(parts).split("\n", 1)[1]
        self.assertLess(second.index("   10.00 MiB"), second.index("00:00:03"))
        self.assertLess(second.index("00:00:03"), second.index("   3.33 MiB/s"))

    def test_unknown_fields_keep_their_columns(self) -> None:
        parts = render_progress(
            index=1,
            total=1,
            number=1,
            title="One",
            line="[download]   0.0% of ~       N/A at  Unknown B/s ETA  Unknown",
            width=80,
        )
        second = _text(parts).split("\n", 1)[1]
        self.assertIn(("class:progress_track", "░" * 20), parts)
        self.assertIn(("class:progress_text", "  0.0%"), parts)
        self.assertIn(("class:hint_common", "   --.--  --"), parts)
        self.assertIn(("class:hint_common", "--:--:--"), parts)
        self.assertIn(("class:status_data", "  --.--  --/s"), parts)
        self.assertNotIn("N/A", second)
        self.assertNotIn("Unknown", second)

    def test_meter_columns_keep_the_same_width(self) -> None:
        live = _meter(
            "[download]  16.6% of ~  900.21MiB at    3.10MiB/s ETA     04:00"
        )
        short = _meter(
            "[download]  78.8% of    63.91MiB at    7.95MiB/s ETA     00:01"
        )
        blank = _meter("[download]   0.0% of ~       N/A at  Unknown B/s ETA  Unknown")
        for fields in (live, short, blank):
            self.assertEqual([len(field) for field in fields], [6, 12, 8, 13])
        self.assertEqual(short[2], "00:00:01")
        self.assertEqual(live[2], "00:04:00")

    def test_unknown_values_stay_a_quiet_phase(self) -> None:
        parts = render_progress(
            index=1,
            total=1,
            number=1,
            title="One",
            line=_UNKNOWN,
            width=80,
        )
        second = _text(parts).split("\n", 1)[1]
        self.assertEqual(second, "download  N/A% of ~       N/A at  Unknown B/s ETA  Unknown")
        self.assertNotIn("█", second)
        self.assertIn(("class:hint_common", "download"), parts)

    def test_tagged_line_is_a_quiet_phase(self) -> None:
        parts = render_progress(
            index=1,
            total=1,
            number=1,
            title="One",
            line='[Merger] Merging formats into "one.mp4"',
            width=80,
        )
        second = _text(parts).split("\n", 1)[1]
        self.assertEqual(second, 'Merger  Merging formats into "one.mp4"')
        self.assertIn(("class:hint_common", "Merger"), parts)

    def test_empty_progress_leaves_the_second_line_blank(self) -> None:
        text = _text(
            render_progress(index=1, total=8, number=11, title="Trade wars", line="", width=80)
        )
        head, _, tail = text.partition("\n")
        self.assertIn("Trade wars", head)
        self.assertEqual(tail, "")

    def test_long_title_is_clipped(self) -> None:
        title = "Торговые войны: Как пошлины меняют историю @МИНАЕВ LIVE"
        parts = render_progress(index=1, total=8, number=11, title=title, line="", width=40)
        shown = next(piece for style, piece in parts if style == "class:progress_text")
        self.assertTrue(shown.endswith("..."))
        self.assertLess(len(shown), len(title))
        self.assertNotIn(title, _text(parts))
        self.assertIn(("class:header_queue", " 1/8 "), parts)
        self.assertIn(("class:row_number", "11"), parts)


class ProgressScreenTests(unittest.TestCase):
    def test_screen_drops_the_id_and_keeps_a_gap_under_the_block(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "show.json"
            source.write_text(
                json.dumps([{"id": "uQupZnXJZno", "title": "Trade wars"}]),
                encoding="utf-8",
            )
            prepared = prepare(source, root / "downloads")
            with create_pipe_input() as pipe:
                app = build_app(prepared, input=pipe, output=DummyOutput())
                container = app.layout.container
                self.assertIsInstance(container, HSplit)
                progress, spacer = container.children[2], container.children[3]
                self.assertIsInstance(progress, ConditionalContainer)
                self.assertIsInstance(spacer, ConditionalContainer)
                self.assertIs(progress.filter, spacer.filter)
                self.assertIsInstance(spacer.content, Window)
                self.assertEqual(spacer.content.height, 1)
            screen = _Screen(prepared)
            item = prepared.state.items["uQupZnXJZno"]
            screen._on_item(1, 8, item)
            screen._on_progress(_LIVE)
            text = _text(screen.progress())
            self.assertIn(" 1/8 ", text)
            self.assertIn("Trade wars", text)
            self.assertNotIn("uQupZnXJZno", text)
            self.assertNotIn("frag", text)
            self.assertLess(text.index(" 16.6%"), text.index("~ 900.21 MiB"))
            self.assertLess(text.index("~ 900.21 MiB"), text.index("00:04:00"))
            self.assertLess(text.index("00:04:00"), text.index("3.10 MiB/s"))
