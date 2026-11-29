import json
import os
import tempfile
import unittest
from pathlib import Path

from ytdl.library import prepare
from ytdl.sources import list_sources, load_source, order_catalog

ROOT = Path(__file__).resolve().parents[1]


class SourceTests(unittest.TestCase):
    def test_real_catalog_loads(self) -> None:
        catalog = load_source(ROOT / "data" / "minaev-live.json")
        videos = catalog.videos
        self.assertEqual(catalog.sort, "desc")
        self.assertEqual(len(videos), 224)
        self.assertEqual(videos[0].id, "acASMkG_LvQ")
        self.assertIn("Скобелева", videos[0].title)
        self.assertTrue(any(video.published is None for video in videos))

    def test_null_published_and_list_sources(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            payload = [
                {
                    "id": "abc",
                    "title": "Second",
                    "published": None,
                }
            ]
            path = directory / "show.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            videos = load_source(path).videos
            self.assertEqual(videos[0].published, None)
            self.assertEqual(list_sources(directory), [path])

    def test_duplicate_id_and_missing_title(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "bad.json"
            path.write_text(
                json.dumps(
                    [
                        {"id": "abc", "title": "One"},
                        {"id": "abc", "title": "Two", "url": "https://youtu.be/abc", "n": 2},
                    ]
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_source(path)
            path.write_text(
                json.dumps([{"id": "abc"}]),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_source(path)

    def test_order_by_published_ignores_stored_number(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "show.json"
            path.write_text(
                json.dumps(
                    [
                        {"n": 1, "id": "old", "title": "Old", "published": "2020-01-01"},
                        {"n": 9, "id": "new", "title": "New", "published": "2024-05-01"},
                        {"id": "same", "title": "Same day", "published": "2024-05-01"},
                        {"id": "blank", "title": "Blank", "published": "  "},
                        {"id": "none", "title": "None", "published": None},
                    ]
                ),
                encoding="utf-8",
            )
            videos = load_source(path).videos
            self.assertEqual([video.n for video in videos], [0, 0, 0, 0, 0])
            self.assertIsNone(videos[3].published)
            newest_first = order_catalog(videos, "desc")
            self.assertEqual([video.id for video in newest_first], ["new", "same", "old", "blank", "none"])
            self.assertEqual([video.n for video in newest_first], [1, 2, 3, 4, 5])
            oldest_first = order_catalog(videos, "asc")
            self.assertEqual([video.id for video in oldest_first], ["old", "new", "same", "blank", "none"])
            self.assertEqual(order_catalog(videos, "nope")[0].id, "new")

    def test_file_sort_overrides_the_config_and_range_filters_dates(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            path = root / "show.json"
            path.write_text(
                json.dumps(
                    {
                        "sort": "asc",
                        "from": "2024-05-01",
                        "to": "2024-05-01",
                        "videos": [
                            {"id": "new", "title": "New", "published": "2024-06-01"},
                            {"id": "same", "title": "Same", "published": "2024-05-01"},
                            {"id": "old", "title": "Old", "published": "2020-01-01"},
                            {"id": "none", "title": "None", "published": None},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            prepared = prepare(path, root / "downloads", sort="desc")
            self.assertEqual([video.id for video in prepared.videos], ["same"])
            self.assertEqual(prepared.videos[0].n, 1)

            path.write_text(
                json.dumps(
                    {
                        "from": "2024-05-01",
                        "videos": [
                            {"id": "new", "title": "New", "published": "2024-06-01"},
                            {"id": "edge", "title": "Edge", "published": "2024-05-01"},
                            {"id": "old", "title": "Old", "published": "2020-01-01"},
                            {"id": "none", "title": "None"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            catalog = load_source(path)
            self.assertIsNone(catalog.sort)
            self.assertEqual([video.id for video in catalog.videos], ["new", "edge"])

            path.write_text(
                json.dumps(
                    {
                        "to": "2024-05-01",
                        "videos": [
                            {"id": "new", "title": "New", "published": "2024-06-01"},
                            {"id": "edge", "title": "Edge", "published": "2024-05-01"},
                            {"id": "old", "title": "Old", "published": "2020-01-01"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual([video.id for video in load_source(path).videos], ["edge", "old"])

            path.write_text(
                json.dumps(
                    {
                        "from": "",
                        "to": "  ",
                        "videos": [
                            {"id": "new", "title": "New", "published": "2024-06-01"},
                            {"id": "none", "title": "None", "published": None},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual([video.id for video in load_source(path).videos], ["new", "none"])

    def test_bad_range_and_sort_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "bad.json"
            path.write_text(
                json.dumps({"sort": "sideways", "videos": [{"id": "a", "title": "A"}]}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_source(path)
            path.write_text(
                json.dumps(
                    {
                        "from": "2024-06-01",
                        "to": "2024-01-01",
                        "videos": [{"id": "a", "title": "A", "published": "2024-02-01"}],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_source(path)
            path.write_text(json.dumps({"videos": "nope"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_source(path)

    def test_catalog_reads_output_and_content(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "show.json"
            path.write_text(
                json.dumps(
                    {
                        "paths": {"output": "  downloads  "},
                        "content": {
                            "video": {"format": "webm", "quality": "nope", "extra": 1},
                            "subtitle": {"langs": "ru"},
                        },
                        "videos": [{"id": "a", "title": "A"}],
                    }
                ),
                encoding="utf-8",
            )
            catalog = load_source(path)
            self.assertEqual(catalog.output, Path("downloads"))
            assert catalog.content is not None
            video = catalog.content["video"]
            assert isinstance(video, dict)
            self.assertEqual(video["format"], "webm")
            self.assertEqual([item.id for item in catalog.videos], ["a"])

            path.write_text(
                json.dumps({"paths": {"output": ""}, "videos": [{"id": "a", "title": "A"}]}),
                encoding="utf-8",
            )
            self.assertIsNone(load_source(path).output)
            path.write_text(
                json.dumps({"paths": {"output": 3}, "videos": [{"id": "a", "title": "A"}]}),
                encoding="utf-8",
            )
            self.assertIsNone(load_source(path).output)
            path.write_text(
                json.dumps(
                    {
                        "paths": "downloads",
                        "content": ["nope"],
                        "videos": [{"id": "a", "title": "A"}],
                    }
                ),
                encoding="utf-8",
            )
            catalog = load_source(path)
            self.assertIsNone(catalog.output)
            self.assertIsNone(catalog.content)
            path.write_text(json.dumps([{"id": "a", "title": "A"}]), encoding="utf-8")
            catalog = load_source(path)
            self.assertIsNone(catalog.output)
            self.assertIsNone(catalog.content)

    def test_catalog_output_and_content_apply_on_open(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            listed = root / "from-list"
            listed.mkdir()
            other = root / "other"
            other.mkdir()
            missing = root / "absent"
            (root / "clips").mkdir()
            source = root / "show.json"
            (root / "config.toml").write_text(
                "\n".join(
                    [
                        "[content.video]",
                        'format = "mp4"',
                        'quality = "720"',
                        "[content.audio]",
                        "file = false",
                        "[content.subtitle]",
                        'langs = "en"',
                    ]
                ),
                encoding="utf-8",
            )
            source.write_text(
                json.dumps(
                    {
                        "paths": {"output": str(listed)},
                        "content": {
                            "video": {"format": "webm", "quality": "nope"},
                            "audio": {"file": True},
                        },
                        "videos": [{"id": "a", "title": "A"}],
                    }
                ),
                encoding="utf-8",
            )
            previous = os.getcwd()
            os.chdir(root)
            try:
                honored = prepare(source, other, honor_catalog_output=True)
                self.assertEqual(honored.out_dir, listed / "show")
                self.assertEqual(honored.content.video_format, "webm")
                self.assertEqual(honored.content.video_quality, "720")
                self.assertTrue(honored.content.audio_file)
                self.assertEqual(honored.content.subtitle_langs, "en")
                self.assertTrue(honored.content.video_file)

                source.write_text(
                    json.dumps(
                        {
                            "paths": {"output": str(missing)},
                            "videos": [{"id": "a", "title": "A"}],
                        }
                    ),
                    encoding="utf-8",
                )
                fallback = prepare(source, other, honor_catalog_output=True)
                self.assertEqual(fallback.out_dir, other / "show")
                self.assertFalse(missing.exists())

                source.write_text(
                    json.dumps(
                        {
                            "paths": {"output": str(listed)},
                            "videos": [{"id": "a", "title": "A"}],
                        }
                    ),
                    encoding="utf-8",
                )
                forced = prepare(source, other, honor_catalog_output=False)
                self.assertEqual(forced.out_dir, other / "show")

                source.write_text(
                    json.dumps({"paths": {"output": "clips"}, "videos": []}),
                    encoding="utf-8",
                )
                relative = prepare(source, other, honor_catalog_output=True)
                self.assertEqual(relative.out_dir, Path("clips") / "show")
                self.assertEqual(relative.out_dir.resolve(), (root / "clips" / "show").resolve())
            finally:
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
