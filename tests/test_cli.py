import io
import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.keys import Keys
from prompt_toolkit.output import DummyOutput

from ytdl.cli import main, resolve_locations, resolve_source
from ytdl.library import prepare
from ytdl.session import _Screen, build_app
from ytdl.state import enqueue, save_state
from ytdl.theme import (
    load_catalog_sort,
    load_colors,
    load_content_settings,
    load_download_settings,
    load_paths,
    load_screen_settings,
    parse_duration,
    style_token,
)


class CliTests(unittest.TestCase):
    def test_status_queue_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "show.json"
            source.write_text(
                json.dumps(
                    [
                        {"id": "bbb", "title": "Second"},
                        {"id": "aaa", "title": "First"},
                    ]
                ),
                encoding="utf-8",
            )
            out = root / "downloads"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                code = main(["--source", str(source), "--out", str(out), "status"])
            self.assertEqual(code, 0)
            self.assertIn("Data: show.json", stdout.getvalue())
            self.assertIn("Total: 2", stdout.getvalue())
            self.assertIn("Excluded: 0", stdout.getvalue())
            self.assertNotIn("Search:", stdout.getvalue())

            prepared = prepare(source, out)
            enqueue(prepared.state, ["bbb", "aaa"])
            save_state(prepared.state_path, prepared.state)
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                self.assertEqual(main(["--source", str(source), "--out", str(out), "queue"]), 0)
            text = stdout.getvalue()
            self.assertLess(text.index("Second"), text.index("First"))

            stdout = io.StringIO()
            with redirect_stdout(stdout):
                self.assertEqual(
                    main(["--source", str(source), "--out", str(out), "queue", "clear"]),
                    0,
                )
            self.assertIn("Removed 2", stdout.getvalue())
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                main(["--source", str(source), "--out", str(out), "start"])
            self.assertIn("Queue is empty", stdout.getvalue())

    def test_prepare_loads_state_from_ytdl(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "show.json"
            source.write_text('[{"id": "aaa", "title": "One"}]', encoding="utf-8")
            folder = root / "downloads" / "show"
            folder.mkdir(parents=True)
            state_path = folder / ".ytdl" / "state.json"
            state_path.parent.mkdir()
            state_path.write_text(
                json.dumps(
                    {
                        "source": "show.json",
                        "queue": ["aaa"],
                        "items": {
                            "aaa": {
                                "status": "queued",
                                "attempts": 0,
                                "error": None,
                                "updated_at": "2020-01-01T00:00:00+00:00",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            (folder / "state.json").write_text('{"queue": ["bbb"]}\n', encoding="utf-8")
            (folder / "clip.mp4").write_bytes(b"x")
            prepared = prepare(source, root / "downloads")
            self.assertEqual(prepared.state_path, state_path)
            self.assertEqual(prepared.state.queue, ["aaa"])
            self.assertEqual((folder / "state.json").read_text(encoding="utf-8"), '{"queue": ["bbb"]}\n')
            self.assertTrue((folder / "clip.mp4").is_file())

    def test_prepare_marks_archived_ids_done(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "show.json"
            source.write_text(
                '[{"id": "aaa", "title": "One"}, {"id": "bbb", "title": "Two"}]',
                encoding="utf-8",
            )
            folder = root / "downloads" / "show"
            meta = folder / ".ytdl"
            meta.mkdir(parents=True)
            (meta / "archive.txt").write_text("youtube aaa\n", encoding="utf-8")
            (folder / "archive.txt").write_text("youtube bbb\n", encoding="utf-8")
            (folder / "bbb.mp4").write_bytes(b"x")
            prepared = prepare(source, root / "downloads")
            self.assertEqual(prepared.state.items["aaa"].status, "done")
            self.assertEqual(prepared.state.items["bbb"].status, "pending")
            self.assertEqual(prepared.state.queue, [])
            self.assertTrue((meta / "state.json").is_file())

    def test_missing_source_and_ambiguous_directory(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = main(["--source", "missing.json", "status"])
        self.assertEqual(code, 2)
        self.assertIn("source not found", stderr.getvalue())
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            (directory / "a.json").write_text("[]", encoding="utf-8")
            (directory / "b.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                resolve_source(None, directory, interactive=False)

    def test_screen_queues_marks_in_catalog_order_and_pages(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            entries = [{"id": f"id{number}", "title": f"Video {number}"} for number in range(1, 26)]
            source = root / "show.json"
            source.write_text(json.dumps(entries), encoding="utf-8")
            prepared = prepare(source, root / "downloads")
            screen = _Screen(prepared)
            screen.marks = {"id25", "id3", "id10"}
            screen.add_to_queue()
            self.assertEqual(prepared.state.queue, ["id3", "id10", "id25"])
            screen.view = "queue"
            hint = "".join(part for _style, part in screen.hints())
            self.assertIn("Delete: Remove", hint)
            self.assertIn("Tab: Done", hint)
            self.assertNotIn("Page:", hint)
            prepared.state.items["id1"].status = "failed"
            prepared.state.items["id1"].error = "ERROR: This video is unavailable"
            screen.view = "failed"
            failed_text = "".join(part for _style, part in screen.body())
            self.assertIn("FAILED", failed_text)
            self.assertIn("Video unavailable", failed_text)
            self.assertIn("Video 1", failed_text)
            fresh = _Screen(prepared)
            search_text = "".join(part for _style, part in fresh.body())
            search_hint = "".join(part for _style, part in fresh.hints())
            self.assertIn("SEARCH", search_text)
            self.assertNotIn(">", search_text)
            fresh.marks = {"id2", "id4"}
            marked = fresh.body()
            self.assertIn(("class:row_mark", "*"), marked)
            self.assertNotIn(("class:selected class:row_mark", "*"), marked)
            self.assertIn(("class:row_number", "02"), marked)
            self.assertIn(("class:selected class:row_mark", " "), marked)
            self.assertIn(("class:selected class:row_mark", "Video 2"), marked)
            self.assertIn(("class:row_number", "04"), marked)
            self.assertIn(("class:row_mark", "Video 4"), marked)
            self.assertIn("Enter: Add", search_hint)
            self.assertIn("Ctrl+E: Exclude", search_hint)

    def test_shift_arrows_invert_the_current_row(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            entries = [{"id": f"id{number}", "title": f"Video {number}"} for number in range(1, 6)]
            source = root / "show.json"
            source.write_text(json.dumps(entries), encoding="utf-8")
            prepared = prepare(source, root / "downloads")
            screen = _Screen(prepared)
            screen.marks = {"id2"}

            screen.shift_move(1)
            self.assertEqual(screen.marks, {"id1", "id2"})
            self.assertEqual(screen.list_index, 1)
            screen.shift_move(1)
            self.assertEqual(screen.marks, {"id1"})
            self.assertEqual(screen.list_index, 2)
            screen.shift_move(-1)
            self.assertEqual(screen.marks, {"id1", "id3"})
            self.assertEqual(screen.list_index, 1)
            screen.shift_move(-1)
            self.assertEqual(screen.marks, {"id1", "id2", "id3"})
            self.assertEqual(screen.list_index, 0)

            screen.move(1)
            self.assertEqual(screen.marks, {"id1", "id2", "id3"})
            self.assertEqual(screen.list_index, 1)

            screen.list_index = 4
            screen.shift_move(1)
            self.assertEqual(screen.list_index, 4)
            self.assertIn("id5", screen.marks)
            screen.shift_move(1)
            self.assertEqual(screen.list_index, 4)
            self.assertNotIn("id5", screen.marks)

            hint = "".join(part for _style, part in screen.hints())
            self.assertIn("Shift+Up/Down: Mark", hint)
            self.assertIn("Insert: Mark", hint)
            self.assertNotIn("Ctrl+Space", hint)
            bindings = screen.bindings().bindings
            bound = [binding.keys for binding in bindings]
            self.assertIn((Keys.ShiftUp,), bound)
            self.assertIn((Keys.ShiftDown,), bound)
            self.assertIn((Keys.Insert,), bound)
            self.assertNotIn((Keys.ControlSpace,), bound)
            screen.list_index = 0
            screen.marks = set()
            insert = next(binding for binding in bindings if binding.keys == (Keys.Insert,))
            insert.handler(object())
            self.assertEqual(screen.marks, {"id1"})
            self.assertEqual(screen.list_index, 1)

            enqueue(prepared.state, ["id1"])
            prepared.state.items["id1"].status = "done"
            queue = _Screen(prepared)
            queue.view = "queue"
            queue.marks = {"id1"}
            queue.shift_move(1)
            self.assertEqual(queue.marks, {"id1"})
            self.assertEqual(queue.list_index, 0)

            for item in prepared.state.items.values():
                item.status = "done"
            done = _Screen(prepared)
            done.view = "done"
            done.shift_move(1)
            self.assertEqual(done.list_index, 1)
            self.assertEqual(done.marks, set())
            insert = next(binding for binding in done.bindings().bindings if binding.keys == (Keys.Insert,))
            insert.handler(object())
            self.assertEqual(done.list_index, 2)
            self.assertEqual(done.marks, set())
            done_hint = "".join(part for _style, part in done.hints())
            self.assertIn("Ctrl+Q: Quit", done_hint)
            self.assertNotIn("Shift+Up/Down", done_hint)
            self.assertNotIn("Insert", done_hint)
            self.assertNotIn("Ctrl+Space", done_hint)

    def test_undated_titles_use_the_excluded_color(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "show.json"
            source.write_text(
                json.dumps(
                    [
                        {"id": "dated", "title": "Has date", "published": "2024-01-01"},
                        {"id": "plain", "title": "No date"},
                    ]
                ),
                encoding="utf-8",
            )
            screen = _Screen(prepare(source, root / "downloads"))
            body = screen.body()
            self.assertIn(("class:row_undated", "No date"), body)
            self.assertIn(("class:selected", "Has date"), body)
            self.assertNotIn(("class:row_undated", "Has date"), body)

    def test_interactive_search_adds_the_best_match(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            entries = [{"id": f"id{number}", "title": f"Video {number}"} for number in (1, 2, 25)]
            source = root / "show.json"
            source.write_text(json.dumps(entries), encoding="utf-8")
            prepared = prepare(source, root / "downloads")
            with create_pipe_input() as pipe:
                app = build_app(prepared, input=pipe, output=DummyOutput())
                thread = threading.Thread(target=app.run, daemon=True)
                thread.start()
                pipe.send_text("Video 25\r\x11")
                thread.join(3)
            self.assertFalse(thread.is_alive())
            self.assertEqual(prepared.state.queue, ["id25"])

    def test_theme_falls_back_and_prefixes_color_names(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "config.toml"
            path.write_text(
                '[colors]\nstatus_done = "ansigreen"\nstatus_failed = "ansibrightwhite"\nunknown = "nope"\n',
                encoding="utf-8",
            )
            colors = load_colors(path)
            self.assertEqual(colors["status_done"], "ansigreen")
            self.assertEqual(colors["status_failed"], "ansired")
            self.assertEqual(style_token("ansigreen"), "fg:ansigreen")
            self.assertEqual(load_colors(Path(raw) / "missing.toml")["status_queued"], "ansiyellow")
            self.assertEqual(load_colors(Path(raw) / "missing.toml")["row_mark"], "ansiyellow")
            self.assertEqual(load_colors(Path(raw) / "missing.toml")["row_number"], "#888888")
            self.assertEqual(load_colors(Path(raw) / "missing.toml")["row_undated"], "ansimagenta")
            self.assertEqual(load_colors(Path(raw) / "missing.toml")["source_header"], "ansiyellow")
            self.assertEqual(load_colors(Path(raw) / "missing.toml")["source_active"], "ansiyellow")
            self.assertEqual(load_colors(Path(raw) / "missing.toml")["source_open"], "ansigreen")
            self.assertEqual(load_colors(Path(raw) / "missing.toml")["source_quit"], "ansidarkgray")
            self.assertEqual(parse_duration("5m"), 300)
            self.assertEqual(parse_duration("2h"), 7200)
            self.assertEqual(parse_duration(12), 12)
            path.write_text("[download]\npause_between = \"30s\"\ngroup_size = 4\n", encoding="utf-8")
            settings = load_download_settings(path)
            self.assertEqual(settings.pause_between, 30)
            self.assertEqual(settings.group_size, 4)
            self.assertEqual(settings.stop_after_failures, 3)
            path.write_text('[screen]\nmessage_seconds = "2s"\n', encoding="utf-8")
            self.assertEqual(load_screen_settings(path).message_seconds, 2)
            self.assertEqual(load_catalog_sort(Path(raw) / "missing.toml"), "desc")
            path.write_text('[catalog]\nsort = "asc"\n', encoding="utf-8")
            self.assertEqual(load_catalog_sort(path), "asc")
            path.write_text('[catalog]\nsort = "sideways"\n', encoding="utf-8")
            self.assertEqual(load_catalog_sort(path), "desc")
            self.assertEqual(load_screen_settings(Path(raw) / "missing.toml").message_seconds, 10)

    def test_content_settings_fall_back_per_key(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "config.toml"
            path.write_text(
                "\n".join(
                    [
                        "[content.video]",
                        "file = true",
                        "audio = false",
                        "cover = false",
                        'format = "webm"',
                        "quality = 1080",
                        "[content.audio]",
                        "file = true",
                        'format = "mp3"',
                        'quality = "nope"',
                        "[content.subtitle]",
                        "file = true",
                        'format = "srt"',
                        'langs = "EN, ru"',
                        "[content.cover]",
                        "file = true",
                        'format = "png"',
                        "[content.info]",
                        "file = false",
                    ]
                ),
                encoding="utf-8",
            )
            settings = load_content_settings(path)
            self.assertTrue(settings.video_file)
            self.assertFalse(settings.video_audio)
            self.assertFalse(settings.video_cover)
            self.assertEqual(settings.video_format, "webm")
            self.assertEqual(settings.video_quality, "1080")
            self.assertTrue(settings.audio_file)
            self.assertEqual(settings.audio_format, "mp3")
            self.assertEqual(settings.audio_quality, "best")
            self.assertEqual(settings.subtitle_format, "srt")
            self.assertEqual(settings.subtitle_langs, "en,ru")
            self.assertTrue(settings.cover_file)
            self.assertEqual(settings.cover_format, "png")
            self.assertFalse(settings.info_file)
            path.write_text(
                '[content.video]\nquality = "nope"\n[content.subtitle]\nlangs = "ru, ???"\n',
                encoding="utf-8",
            )
            settings = load_content_settings(path)
            self.assertEqual(settings.video_quality, "best")
            self.assertEqual(settings.subtitle_langs, "ru")
            missing = load_content_settings(Path(raw) / "missing.toml")
            self.assertTrue(missing.video_file)
            self.assertTrue(missing.video_audio)
            self.assertTrue(missing.video_cover)
            self.assertEqual(missing.video_format, "mp4")
            self.assertEqual(missing.video_quality, "best")
            self.assertFalse(missing.audio_file)
            self.assertEqual(missing.subtitle_langs, "ru")
            self.assertEqual(missing.subtitle_format, "origin")
            self.assertFalse(missing.cover_file)
            self.assertTrue(missing.info_file)
            self.assertTrue(missing.selected)

    def test_start_refuses_an_empty_content_profile(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "show.json"
            source.write_text(
                '[{"id": "aaa", "title": "One", "published": "2024-01-01"}]',
                encoding="utf-8",
            )
            out = root / "downloads"
            out.mkdir()
            (root / "config.toml").write_text(
                "\n".join(
                    [
                        "[content.video]",
                        "file = false",
                        "[content.audio]",
                        "file = false",
                        "[content.subtitle]",
                        "file = false",
                        "[content.cover]",
                        "file = false",
                        "[content.info]",
                        "file = false",
                    ]
                ),
                encoding="utf-8",
            )
            prepared = prepare(source, out)
            enqueue(prepared.state, ["aaa"])
            save_state(prepared.state_path, prepared.state)
            previous = os.getcwd()
            os.chdir(root)
            try:
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    code = main(["--source", str(source), "--out", str(out), "start"])
            finally:
                os.chdir(previous)
            self.assertEqual(code, 2)
            self.assertIn("Nothing selected in [content]", stderr.getvalue())
            self.assertEqual(prepared.state.queue, ["aaa"])

    def test_notice_is_a_badge_and_then_disappears(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "show.json"
            source.write_text("[]", encoding="utf-8")
            screen = _Screen(prepare(source, root / "downloads"))
            screen.show_message("Stopped after 3 failures in a row", "error", seconds=0)
            self.assertEqual(
                screen.message_line(),
                [
                    ("class:message_error", " ERROR "),
                    ("class:message_text", "  Stopped after 3 failures in a row"),
                ],
            )
            screen.show_message("Queue finished", "done", seconds=0.05)
            self.assertEqual(screen.message_line()[0], ("class:message_done", " DONE "))
            screen.show_message("Stopped", "info", seconds=0.05)
            time.sleep(0.3)
            self.assertEqual(screen.message, "")

    def test_config_paths_fall_back_when_missing_and_flags_win(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            catalog = root / "clips.json"
            catalog.write_text("[]", encoding="utf-8")
            data_dir = root / "catalogs"
            data_dir.mkdir()
            output = root / "videos"
            output.mkdir()
            missing_output = root / "absent"
            config = root / "config.toml"

            config.write_text(
                f'[paths]\ninput = "{catalog}"\noutput = "{output}"\n',
                encoding="utf-8",
            )
            source, data, out = resolve_locations(None, None, config_path=config)
            self.assertEqual(source, catalog)
            self.assertEqual(data, Path("data"))
            self.assertEqual(out, output)

            config.write_text(
                f'[paths]\ninput = "{data_dir}"\noutput = "{missing_output}"\n',
                encoding="utf-8",
            )
            source, data, out = resolve_locations(None, None, config_path=config)
            self.assertIsNone(source)
            self.assertEqual(data, data_dir)
            self.assertEqual(out, Path("downloads"))
            self.assertFalse(missing_output.exists())

            config.write_text(
                '[paths]\ninput = "missing/nope.json"\noutput = ""\n',
                encoding="utf-8",
            )
            source, data, out = resolve_locations(None, None, config_path=config)
            self.assertIsNone(source)
            self.assertEqual(data, Path("data"))
            self.assertEqual(out, Path("downloads"))
            self.assertEqual(load_paths(config), (Path("missing/nope.json"), None))

            chosen = root / "forced"
            source, _data, out = resolve_locations(catalog, chosen, config_path=config)
            self.assertEqual(source, catalog)
            self.assertEqual(out, chosen)

    def test_out_flag_beats_catalog_output(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            catalog_out = root / "from-list"
            catalog_out.mkdir()
            forced = root / "from-flag"
            forced.mkdir()
            source = root / "show.json"
            source.write_text(
                json.dumps({"paths": {"output": str(catalog_out)}, "videos": []}),
                encoding="utf-8",
            )
            opened: dict[str, object] = {}

            def spy_prepare(*args: object, **kwargs: object):
                prepared = prepare(*args, **kwargs)
                opened["prepared"] = prepared
                opened["honor"] = kwargs.get("honor_catalog_output")
                return prepared

            with patch("ytdl.cli.prepare", side_effect=spy_prepare), redirect_stdout(io.StringIO()):
                code = main(["--source", str(source), "--out", str(forced), "status"])
            self.assertEqual(code, 0)
            self.assertFalse(opened["honor"])
            self.assertEqual(opened["prepared"].out_dir, forced / "show")

            with patch("ytdl.cli.prepare", side_effect=spy_prepare), redirect_stdout(io.StringIO()):
                code = main(["--source", str(source), "status"])
            self.assertEqual(code, 0)
            self.assertTrue(opened["honor"])
            self.assertEqual(opened["prepared"].out_dir, catalog_out / "show")

    def test_start_uses_the_catalog_content_profile(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "show.json"
            out = root / "downloads"
            out.mkdir()
            (root / "config.toml").write_text(
                "\n".join(
                    [
                        "[content.video]",
                        "file = true",
                        'format = "mp4"',
                        "[content.audio]",
                        "file = false",
                        "[content.subtitle]",
                        "file = false",
                        "[content.cover]",
                        "file = false",
                        "[content.info]",
                        "file = false",
                    ]
                ),
                encoding="utf-8",
            )
            source.write_text(
                json.dumps(
                    {
                        "content": _content_flags(False),
                        "videos": [{"id": "aaa", "title": "One"}],
                    }
                ),
                encoding="utf-8",
            )
            previous = os.getcwd()
            os.chdir(root)
            try:
                prepared = prepare(source, out)
                enqueue(prepared.state, ["aaa"])
                save_state(prepared.state_path, prepared.state)
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    code = main(["--source", str(source), "--out", str(out), "start"])
                self.assertEqual(code, 2)
                self.assertIn("Nothing selected in [content]", stderr.getvalue())

                source.write_text(
                    json.dumps(
                        {
                            "content": {
                                "video": {"file": True, "format": "webm"},
                            },
                            "videos": [{"id": "aaa", "title": "One"}],
                        }
                    ),
                    encoding="utf-8",
                )
                seen: dict[str, object] = {}

                def fake_run_queue(*_args: object, **kwargs: object) -> str:
                    seen["content"] = kwargs.get("content")
                    return "finished"

                with (
                    patch("ytdl.cli.missing_tools", return_value=[]),
                    patch("ytdl.cli.run_queue", side_effect=fake_run_queue),
                    redirect_stdout(io.StringIO()),
                ):
                    code = main(["--source", str(source), "--out", str(out), "start"])
            finally:
                os.chdir(previous)
            self.assertEqual(code, 0)
            content = seen["content"]
            self.assertEqual(content.video_format, "webm")
            self.assertTrue(content.video_file)

    def test_screen_uses_the_catalog_content_profile(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "show.json"
            out = root / "downloads"
            out.mkdir()
            (root / "config.toml").write_text(
                "\n".join(
                    [
                        "[content.video]",
                        "file = true",
                        'format = "mp4"',
                        'quality = "720"',
                        "[content.audio]",
                        "file = false",
                        "[content.subtitle]",
                        "file = true",
                        'langs = "en"',
                        "[content.cover]",
                        "file = false",
                        "[content.info]",
                        "file = true",
                    ]
                ),
                encoding="utf-8",
            )
            source.write_text(
                json.dumps(
                    {
                        "content": _content_flags(False),
                        "videos": [{"id": "aaa", "title": "One"}],
                    }
                ),
                encoding="utf-8",
            )
            previous = os.getcwd()
            os.chdir(root)
            try:
                blocked = _Screen(prepare(source, out))
                enqueue(blocked.prepared.state, ["aaa"])
                with patch("ytdl.session.run_queue") as run_queue:
                    blocked.start_download()
                self.assertFalse(blocked.downloading)
                self.assertEqual(blocked.message, "Nothing selected in [content]")
                run_queue.assert_not_called()

                source.write_text(
                    json.dumps(
                        {
                            "content": {
                                "video": {"format": "webm", "quality": "nope"},
                            },
                            "videos": [{"id": "aaa", "title": "One"}],
                        }
                    ),
                    encoding="utf-8",
                )
                screen = _Screen(prepare(source, out))
                enqueue(screen.prepared.state, ["aaa"])
                seen: dict[str, object] = {}

                def fake_run_queue(*_args: object, **kwargs: object) -> str:
                    seen["content"] = kwargs.get("content")
                    return "finished"

                with (
                    patch("ytdl.session.missing_tools", return_value=[]),
                    patch("ytdl.session.run_queue", side_effect=fake_run_queue),
                ):
                    screen.start_download()
                    assert screen.thread is not None
                    screen.thread.join(timeout=2)
            finally:
                os.chdir(previous)
            self.assertFalse(screen.downloading)
            content = seen["content"]
            self.assertIs(content, screen.prepared.content)
            self.assertEqual(content.video_format, "webm")
            self.assertEqual(content.video_quality, "720")
            self.assertEqual(content.subtitle_langs, "en")


def _content_flags(enabled: bool) -> dict[str, dict[str, bool]]:
    return {
        "video": {"file": enabled},
        "audio": {"file": enabled},
        "subtitle": {"file": enabled},
        "cover": {"file": enabled},
        "info": {"file": enabled},
    }


if __name__ == "__main__":
    unittest.main()
