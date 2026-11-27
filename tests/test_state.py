import json
import tempfile
import unittest
from pathlib import Path

from ytdl.sources import Video
from ytdl.state import (
    Item,
    State,
    clear_queue,
    counts,
    dequeue,
    empty_state,
    enqueue,
    enqueue_front,
    exclude_items,
    format_counts,
    load_state,
    log_items,
    artifacts_ready,
    reconcile,
    requeue_failed,
    restore_excluded,
    save_state,
)
from ytdl.theme import ContentSettings


def video(n: int, video_id: str, title: str = "Title") -> Video:
    return Video(n=n, id=video_id, title=title, published=None)


class StateTests(unittest.TestCase):
    def test_reconcile_new_done_and_interrupted(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            videos = [video(1, "aaa", "One"), video(2, "bbb", "Two"), video(3, "ccc", "Three")]
            state = empty_state("show.json")
            state.items["bbb"] = Item(id="bbb", n=2, title="Old", status="done")
            state.queue = ["bbb"]
            state.items["ccc"] = Item(
                id="ccc",
                n=3,
                title="Three",
                status="downloading",
            )
            state.queue.append("ccc")
            (out / "ddd-ignored").write_text("x", encoding="utf-8")
            (out / "bbb.mp4").write_bytes(b"")
            self.assertTrue(reconcile(state, videos, out, pid_is_alive=False))
            self.assertEqual(state.items["aaa"].status, "pending")
            self.assertNotIn("aaa", state.queue)
            self.assertEqual(state.items["bbb"].status, "pending")
            self.assertNotIn("bbb", state.queue)
            self.assertEqual(state.items["ccc"].status, "queued")
            self.assertEqual(state.queue[0], "ccc")
            (out / "ccc.mp4").write_bytes(b"video")
            (out / "ccc.info.json").write_text("{}", encoding="utf-8")
            state.items["ccc"].status = "downloading"
            reconcile(state, videos, out, pid_is_alive=False)
            self.assertEqual(state.items["ccc"].status, "done")
            self.assertNotIn("ccc", state.queue)

    def test_reconcile_keeps_manual_queue_outside_the_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            videos = [video(5, "keep", "In range")]
            state = empty_state("show.json")
            state.items["keep"] = Item(id="keep", n=5, title="In range", status="queued")
            state.items["ghost"] = Item(id="ghost", n=9, title="Added by hand", status="queued")
            state.items["later"] = Item(id="later", n=12, title="Also added", status="queued")
            state.items["old"] = Item(id="old", n=0, title="", status="done")
            state.items["bad"] = Item(id="bad", n=0, title="", status="failed", error="Video unavailable")
            state.items["hide"] = Item(id="hide", n=0, title="", status="excluded")
            state.queue = ["ghost", "keep", "later", "old"]
            (out / "old.mp4").write_bytes(b"video")
            (out / "old.info.json").write_text("{}", encoding="utf-8")
            self.assertTrue(reconcile(state, videos, out, pid_is_alive=False))
            self.assertEqual(state.queue, ["ghost", "keep", "later"])
            self.assertEqual(state.items["ghost"].status, "queued")
            self.assertEqual(state.items["later"].status, "queued")
            self.assertEqual(state.items["keep"].status, "queued")
            self.assertEqual(state.items["keep"].title, "In range")
            self.assertEqual(state.items["old"].status, "done")
            self.assertEqual(state.items["bad"].status, "failed")
            self.assertEqual(state.items["hide"].status, "excluded")
            self.assertEqual(counts(videos, state)["queued"], 1)
            wider = [
                video(2, "ghost", "Added by hand"),
                video(5, "keep", "In range"),
                video(8, "later", "Also added"),
            ]
            reconcile(state, wider, out, pid_is_alive=False)
            self.assertEqual(state.queue, ["ghost", "keep", "later"])
            self.assertEqual(state.items["ghost"].title, "Added by hand")
            self.assertEqual(state.items["ghost"].n, 2)
            self.assertEqual(state.items["later"].n, 8)
            self.assertEqual(counts(wider, state)["queued"], 3)

    def test_reconcile_accepts_audio_without_mp4(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            profile = ContentSettings(
                video_file=False,
                audio_file=True,
                audio_format="m4a",
                subtitle_file=False,
                cover_file=False,
                info_file=False,
                video_cover=False,
            )
            state = empty_state("show.json")
            state.items["aaa"] = Item(id="aaa", n=1, title="One", status="done")
            (out / "aaa.m4a").write_bytes(b"audio")
            reconcile(state, [video(1, "aaa", "One")], out, pid_is_alive=False, content=profile)
            self.assertEqual(state.items["aaa"].status, "done")
            (out / "aaa.m4a").unlink()
            self.assertTrue(
                reconcile(state, [video(1, "aaa", "One")], out, pid_is_alive=False, content=profile)
            )
            self.assertEqual(state.items["aaa"].status, "pending")

    def test_artifacts_follow_each_selected_part(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            subs = ContentSettings(
                video_file=False,
                subtitle_file=True,
                subtitle_format="srt",
                subtitle_langs="ru",
                info_file=False,
                cover_file=False,
                video_cover=False,
            )
            self.assertFalse(artifacts_ready(out, "aaa", subs))
            (out / "aaa.en.srt").write_text("1\n", encoding="utf-8")
            self.assertFalse(artifacts_ready(out, "aaa", subs))
            (out / "aaa.ru.srt").write_bytes(b"")
            self.assertFalse(artifacts_ready(out, "aaa", subs))
            (out / "aaa.ru.srt").write_text("1\n", encoding="utf-8")
            self.assertTrue(artifacts_ready(out, "aaa", subs))
            pair = ContentSettings(
                video_file=False,
                subtitle_format="srt",
                subtitle_langs="ru,en",
                info_file=False,
                cover_file=False,
                video_cover=False,
            )
            self.assertTrue(artifacts_ready(out, "aaa", pair))
            (out / "bbb.fr.srt").write_text("1\n", encoding="utf-8")
            self.assertFalse(artifacts_ready(out, "bbb", pair))
            (out / "bbb.en.srt").write_text("1\n", encoding="utf-8")
            self.assertTrue(artifacts_ready(out, "bbb", pair))
            meta = ContentSettings(
                video_file=False,
                subtitle_file=False,
                cover_file=False,
                info_file=True,
                video_cover=False,
            )
            self.assertFalse(artifacts_ready(out, "aaa", meta))
            (out / "aaa.info.json").write_text("{}", encoding="utf-8")
            self.assertTrue(artifacts_ready(out, "aaa", meta))
            picture = ContentSettings(subtitle_file=False, cover_file=False)
            self.assertFalse(artifacts_ready(out, "ccc", picture))
            (out / "ccc.mp4").write_bytes(b"x")
            self.assertFalse(artifacts_ready(out, "ccc", picture))
            (out / "ccc.info.json").write_text("{}", encoding="utf-8")
            self.assertTrue(artifacts_ready(out, "ccc", picture))
            cover = ContentSettings(
                video_file=False,
                subtitle_file=False,
                cover_file=True,
                cover_format="jpg",
                info_file=False,
                video_cover=False,
            )
            self.assertFalse(artifacts_ready(out, "ddd", cover))
            (out / "ddd.jpg").write_bytes(b"x")
            self.assertTrue(artifacts_ready(out, "ddd", cover))

    def test_live_pid_keeps_downloading_item(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            state = empty_state("show.json")
            state.items["aaa"] = Item(
                id="aaa",
                n=1,
                title="One",
                status="downloading",
            )
            state.queue = ["aaa"]
            reconcile(state, [video(1, "aaa", "One")], out, pid_is_alive=True)
            self.assertEqual(state.items["aaa"].status, "downloading")
            self.assertEqual(state.queue, ["aaa"])

    def test_enqueue_follows_catalog_order_and_skips_done(self) -> None:
        state = empty_state("show.json")
        for number, video_id in ((30, "late"), (10, "early"), (20, "mid")):
            state.items[video_id] = Item(id=video_id, n=number, title=video_id)
        state.items["gone"] = Item(id="gone", n=1, title="gone", status="done")
        added = enqueue(state, ["late", "gone", "early", "early", "mid"])
        self.assertEqual(added, ["early", "mid", "late"])
        self.assertEqual(state.queue, ["early", "mid", "late"])
        self.assertEqual(dequeue(state, ["mid"]), ["mid"])
        self.assertEqual(state.items["mid"].status, "pending")
        state.items["early"].status = "downloading"
        self.assertEqual(dequeue(state, ["early"]), [])
        self.assertIn("early", state.queue)
        self.assertEqual(clear_queue(state), 1)
        self.assertEqual(state.queue, ["early"])

    def test_roundtrip_and_counts(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "state.json"
            state = empty_state("show.json")
            state.items["aaa"] = Item(
                id="aaa",
                n=1,
                title="Один",
                status="failed",
                error="gone",
            )
            state.items["wait"] = Item(id="wait", n=2, title="Wait")
            state.items["retry"] = Item(id="retry", n=3, title="Retry", status="pending", attempts=2)
            save_state(path, state)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(set(saved["items"]), {"aaa", "retry"})
            self.assertEqual(
                set(saved["items"]["aaa"]),
                {"status", "attempts", "error", "updated_at"},
            )
            loaded = load_state(path, "show.json")
            self.assertEqual(loaded.items["aaa"].title, "")
            self.assertEqual(loaded.items["aaa"].n, 0)
            self.assertEqual(loaded.items["aaa"].error, "gone")
            self.assertNotIn("wait", loaded.items)
            videos = [video(7, "aaa", "Один")]
            reconcile(loaded, videos, Path(raw), pid_is_alive=True)
            self.assertEqual(loaded.items["aaa"].title, "Один")
            self.assertEqual(loaded.items["aaa"].n, 7)
            self.assertEqual(counts(videos, loaded)["failed"], 1)
            text = format_counts(counts(videos, loaded), "show.json")
            self.assertIn("Data: show.json", text)
            self.assertIn("Total: 1", text)
            self.assertIn("Failed: 1", text)
            self.assertIn("Excluded: 0", text)
            self.assertNotIn("Search:", text)

    def test_old_state_file_keeps_status_and_queue(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "state.json"
            path.write_text(
                json.dumps(
                    {
                        "source": "show.json",
                        "updated_at": "2020-01-01T00:00:00+00:00",
                        "queue": ["aaa"],
                        "items": {
                            "aaa": {
                                "n": 5,
                                "url": "https://www.youtube.com/watch?v=aaa",
                                "title": "Old title",
                                "status": "queued",
                                "attempts": 1,
                                "error": None,
                                "updated_at": "2020-01-01T00:00:00+00:00",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            loaded = load_state(path, "show.json")
            self.assertEqual(loaded.queue, ["aaa"])
            self.assertEqual(loaded.items["aaa"].status, "queued")
            self.assertEqual(loaded.items["aaa"].attempts, 1)
            self.assertEqual(loaded.items["aaa"].title, "Old title")
            reconcile(loaded, [video(3, "aaa", "New title")], Path(raw), pid_is_alive=True)
            self.assertEqual(loaded.items["aaa"].n, 3)
            self.assertEqual(loaded.items["aaa"].title, "New title")
            self.assertEqual(loaded.items["aaa"].status, "queued")

    def test_log_lists_newest_finished_items(self) -> None:
        state = empty_state("show.json")
        state.items["old"] = Item(
            id="old", n=1, title="Old", status="done", updated_at="2020-01-01T00:00:00+00:00"
        )
        state.items["bad"] = Item(
            id="bad",
            n=2,
            title="Bad",
            status="failed",
            error="Video unavailable",
            updated_at="2024-01-01T00:00:00+00:00",
        )
        state.items["wait"] = Item(id="wait", n=3, title="Wait", status="pending")
        self.assertEqual([item.id for item in log_items(state)], ["bad", "old"])

    def test_front_insert_exclude_and_requeue(self) -> None:
        state = empty_state("show.json")
        for number, video_id in ((1, "aaa"), (2, "bbb"), (3, "ccc")):
            state.items[video_id] = Item(id=video_id, n=number, title=video_id)
        enqueue(state, ["ccc"])
        state.items["ccc"].status = "downloading"
        added = enqueue_front(state, ["bbb", "aaa"])
        self.assertEqual(added, ["aaa", "bbb"])
        self.assertEqual(state.queue, ["ccc", "aaa", "bbb"])
        self.assertEqual(exclude_items(state, ["aaa"]), ["aaa"])
        self.assertEqual(state.queue, ["ccc", "bbb"])
        self.assertEqual(state.items["aaa"].status, "excluded")
        self.assertEqual(restore_excluded(state, ["aaa"]), ["aaa"])
        self.assertEqual(state.items["aaa"].status, "pending")
        state.items["bbb"].status = "failed"
        state.queue.remove("bbb")
        self.assertEqual(requeue_failed(state, ["bbb"]), ["bbb"])
        self.assertEqual(state.queue, ["ccc", "bbb"])


if __name__ == "__main__":
    unittest.main()
