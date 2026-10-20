import io
import tempfile
import threading
import time
import unittest
from pathlib import Path

from ytdl.library import acquire_lock, release_lock
from ytdl.runner import build_argv, classify_error, human_error, is_bot_check, request_stop, run_queue, _read_output
from ytdl.theme import DownloadSettings
from ytdl.state import Item, empty_state


class FakeProcess:
    def __init__(self, output: str, code: int) -> None:
        self.stdout = io.StringIO(output)
        self.returncode: int | None = None
        self._code = code
        self.pid = None

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is None:
            self.returncode = self._code
        return self.returncode

    def poll(self) -> int | None:
        return self.returncode

    def kill(self) -> None:
        self.returncode = -15
        self._code = -15


def item(video_id: str, n: int = 1) -> Item:
    return Item(id=video_id, n=n, title=f"Title {video_id}", status="queued")


class RunnerTests(unittest.TestCase):
    def test_build_argv_matches_the_download_command(self) -> None:
        out = Path("/videos/show")
        self.assertEqual(
            build_argv("abc", out),
            [
                "yt-dlp",
                "-f",
                "bv*+ba/b",
                "--merge-output-format",
                "mp4",
                "--embed-thumbnail",
                "--write-subs",
                "--write-auto-subs",
                "--sub-langs",
                "ru",
                "--convert-subs",
                "srt",
                "-o",
                str(out / "%(id)s.%(ext)s"),
                "--continue",
                "--retries",
                "10",
                "--fragment-retries",
                "10",
                "--download-archive",
                str(out / "archive.txt"),
                "abc",
            ],
        )

    def test_classify_permanent_and_transient_errors(self) -> None:
        self.assertEqual(classify_error("ERROR: Video unavailable"), "permanent")
        self.assertEqual(classify_error("Private video"), "permanent")
        self.assertEqual(classify_error("ERROR: urlopen error timed out"), "transient")
        self.assertEqual(classify_error("HTTP Error 429: Too Many Requests"), "transient")
        self.assertEqual(classify_error("ERROR: something else"), "other")
        self.assertEqual(
            classify_error("Sign in to confirm you're not a bot"),
            "permanent",
        )

    def test_human_error_is_a_short_phrase(self) -> None:
        self.assertEqual(human_error("ERROR: Video unavailable"), "Video unavailable")
        self.assertEqual(human_error("Private video. Sign in"), "Private video")
        self.assertEqual(human_error("This video has been removed"), "Video removed")
        self.assertEqual(human_error("HTTP Error 429: Too Many Requests"), "Too many requests")
        self.assertEqual(human_error("ERROR: urlopen error timed out"), "Network problem")
        self.assertEqual(
            human_error("ERROR: Sign in to confirm you’re not a bot"),
            "Bot check",
        )
        self.assertEqual(human_error(""), "")
        self.assertEqual(len(human_error("x" * 120)), 80)

    def test_bot_check_kills_the_process_and_continues(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            calls: list[str] = []

            def popen(argv: list[str], **_kwargs: object) -> FakeProcess:
                video_id = argv[-1].rsplit("=", 1)[-1]
                calls.append(video_id)
                if video_id == "aaa":
                    return FakeProcess("ERROR: Sign in to confirm you're not a bot\n", 1)
                (out / f"{video_id}.mp4").write_bytes(b"x")
                return FakeProcess("done\n", 0)

            state = self._state(["aaa", "bbb"])
            result = run_queue(
                state,
                out,
                out / "state.json",
                popen=popen,
                sleep=lambda _seconds: None,
                settings=DownloadSettings(0, 10, 0, 3),
            )
            self.assertEqual(result, "finished")
            self.assertEqual(calls, ["aaa", "bbb"])
            self.assertEqual(state.items["aaa"].status, "failed")
            self.assertEqual(human_error(state.items["aaa"].error or ""), "Bot check")
            self.assertEqual(state.items["bbb"].status, "done")

    def test_bot_check_line_stops_a_blocked_read(self) -> None:
        released = threading.Event()

        class BlockingStdout:
            def __init__(self) -> None:
                self._sent = False

            def read(self, _size: int) -> str:
                if not self._sent:
                    self._sent = True
                    return "ERROR: Sign in to confirm you're not a bot\n"
                released.wait(2)
                return ""

        class BlockingProcess:
            def __init__(self) -> None:
                self.stdout = BlockingStdout()
                self.returncode: int | None = None
                self.pid = None

            def poll(self) -> int | None:
                return self.returncode

            def kill(self) -> None:
                self.returncode = -15
                released.set()

            def wait(self, timeout: float | None = None) -> int:
                self.returncode = -15 if self.returncode is None else self.returncode
                return self.returncode

        proc = BlockingProcess()
        text = _read_output(proc, None, None)
        self.assertTrue(is_bot_check(text))
        self.assertTrue(released.is_set())

    def test_three_failures_stop_before_the_rest(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            calls: list[str] = []

            def popen(argv: list[str], **_kwargs: object) -> FakeProcess:
                calls.append(argv[-1])
                return FakeProcess("ERROR: Video unavailable\n", 1)

            state = self._state(["aaa", "bbb", "ccc", "ddd"])
            result = run_queue(
                state,
                out,
                out / "state.json",
                popen=popen,
                sleep=lambda _seconds: None,
                settings=DownloadSettings(0, 10, 0, 3),
            )
            self.assertEqual(result, "failures")
            self.assertEqual(len(calls), 3)
            self.assertIn("ddd", state.queue)
            log = (out / "download.log").read_text(encoding="utf-8")
            self.assertIn("failures in a row", log)

    def test_pending_videos_outside_the_queue_are_not_downloaded(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            calls: list[str] = []

            def popen(argv: list[str], **_kwargs: object) -> FakeProcess:
                video_id = argv[-1].rsplit("=", 1)[-1]
                calls.append(video_id)
                (out / f"{video_id}.mp4").write_bytes(b"x")
                return FakeProcess("done\n", 0)

            state = self._state(["aaa"])
            state.items["bbb"] = item("bbb", 2)
            state.items["bbb"].status = "pending"
            result = run_queue(
                state,
                out,
                out / "state.json",
                popen=popen,
                sleep=lambda _seconds: None,
            )
            self.assertEqual(result, "finished")
            self.assertEqual(calls, ["aaa"])
            self.assertEqual(state.items["bbb"].status, "pending")
            self.assertNotIn("bbb", state.queue)

    def test_group_pause_replaces_the_short_pause(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            sleeps: list[float] = []

            def popen(argv: list[str], **_kwargs: object) -> FakeProcess:
                video_id = argv[-1].rsplit("=", 1)[-1]
                (out / f"{video_id}.mp4").write_bytes(b"x")
                return FakeProcess("done\n", 0)

            state = self._state(["aaa", "bbb"])
            run_queue(
                state,
                out,
                out / "state.json",
                popen=popen,
                sleep=sleeps.append,
                settings=DownloadSettings(5, 1, 99, 3),
            )
            self.assertEqual(sleeps, [99])

    def test_abort_and_stop_cut_the_pause_short(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            aborted = self._pause_case(out / "abort", kind="abort")
            self.assertEqual(aborted, "aborted")
            state = self._load_case(out / "abort")
            self.assertEqual(state.items["aaa"].status, "done")
            self.assertEqual(state.queue, ["bbb"])

            stopped = self._pause_case(out / "stop", kind="stop")
            self.assertEqual(stopped, "stopped")
            state = self._load_case(out / "stop")
            self.assertEqual(state.items["aaa"].status, "done")
            self.assertEqual(state.queue, ["bbb"])

    def test_success_failure_limit_stop_and_abort(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            self._run_case(out / "ok", ["aaa", "bbb"], success=True)
            state = self._load_case(out / "ok")
            self.assertEqual(state.queue, [])
            self.assertEqual(state.items["aaa"].status, "done")
            self.assertEqual(state.items["bbb"].status, "done")

            stopped = self._run_case(out / "stop", ["aaa", "bbb"], success=True, stop_after_first=True)
            self.assertEqual(stopped, "stopped")
            state = self._load_case(out / "stop")
            self.assertEqual(state.items["aaa"].status, "done")
            self.assertEqual(state.queue, ["bbb"])

            aborted = self._run_case(out / "abort", ["aaa", "bbb"], abort=True)
            self.assertEqual(aborted, "aborted")
            state = self._load_case(out / "abort")
            self.assertEqual(state.queue[0], "aaa")
            self.assertEqual(state.items["aaa"].status, "queued")
            self.assertEqual(state.items["bbb"].status, "queued")

            missing = self._run_case(out / "nofile", ["aaa"], success=False, code=0)
            self.assertEqual(self._load_case(out / "nofile").items["aaa"].status, "failed")

            limited = self._run_case(out / "limit", ["aaa", "bbb"], success=True, limit=1)
            state = self._load_case(out / "limit")
            self.assertEqual(state.items["aaa"].status, "done")
            self.assertEqual(state.queue, ["bbb"])

    def test_permanent_error_does_not_retry_and_transient_retries_three_times(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            calls: list[str] = []

            def popen(argv: list[str], **_kwargs: object) -> FakeProcess:
                calls.append(argv[-1])
                return FakeProcess("ERROR: This video is unavailable\n", 1)

            state = self._state(["aaa", "bbb"])
            result = run_queue(state, out / "perm", out / "perm" / "state.json", popen=popen, sleep=lambda _s: None)
            self.assertEqual(result, "finished")
            self.assertEqual(len(calls), 2)
            self.assertEqual(state.items["aaa"].attempts, 1)
            self.assertEqual(state.items["aaa"].status, "failed")
            self.assertEqual(state.queue, [])

            sleeps: list[float] = []
            calls.clear()

            def timeout(argv: list[str], **_kwargs: object) -> FakeProcess:
                calls.append(argv[-1])
                return FakeProcess("ERROR: urlopen error timed out\n", 1)

            state = self._state(["aaa"])
            run_queue(
                state,
                out / "temp",
                out / "temp" / "state.json",
                popen=timeout,
                sleep=sleeps.append,
            )
            self.assertEqual(len(calls), 3)
            self.assertEqual(sleeps, [2, 4])
            self.assertEqual(state.items["aaa"].status, "failed")
            self.assertNotIn("aaa", state.queue)

    def test_progress_splits_carriage_returns(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            lines: list[str] = []

            def popen(_argv: list[str], **_kwargs: object) -> FakeProcess:
                (out / "aaa.mp4").write_bytes(b"x")
                return FakeProcess("grab\rmerge\n", 0)

            state = self._state(["aaa"])
            run_queue(state, out, out / "state.json", popen=popen, on_progress=lines.append)
            self.assertEqual(lines, ["grab", "merge"])

    def test_second_lock_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw)
            acquire_lock(out)
            with self.assertRaises(RuntimeError):
                acquire_lock(out)
            release_lock(out)
            acquire_lock(out)
            release_lock(out)

    def _run_case(
        self,
        out: Path,
        ids: list[str],
        *,
        success: bool = False,
        code: int = 0,
        stop_after_first: bool = False,
        abort: bool = False,
        limit: int | None = None,
    ) -> str:
        calls: list[str] = []

        def popen(argv: list[str], **_kwargs: object) -> FakeProcess:
            video_id = argv[-1].rsplit("=", 1)[-1]
            calls.append(video_id)
            if abort:
                import threading

                # The event is closed over below; set it once the process exists.
                abort_flag.set()
                return FakeProcess("", 1)
            if success:
                (out / f"{video_id}.mp4").write_bytes(b"x")
            if stop_after_first:
                request_stop(out)
            return FakeProcess("done\n", code)

        abort_flag = __import__("threading").Event()
        state = self._state(ids)
        self._remember(out, state)
        result = run_queue(
            state,
            out,
            out / "state.json",
            limit=limit,
            abort_event=abort_flag,
            popen=popen,
            sleep=lambda _seconds: None,
        )
        self._remember(out, state)
        if abort:
            self.assertEqual(calls, [ids[0]])
        return result

    def _pause_case(self, out: Path, *, kind: str) -> str:
        ready = threading.Event()
        signal = threading.Event()

        def popen(argv: list[str], **_kwargs: object) -> FakeProcess:
            video_id = argv[-1].rsplit("=", 1)[-1]
            (out / f"{video_id}.mp4").write_bytes(b"x")
            ready.set()
            return FakeProcess("done\n", 0)

        def cancel() -> None:
            ready.wait(2)
            time.sleep(0.05)
            signal.set()

        threading.Thread(target=cancel, daemon=True).start()
        state = self._state(["aaa", "bbb"])
        self._remember(out, state)
        started = time.monotonic()
        result = run_queue(
            state,
            out,
            out / "state.json",
            abort_event=signal if kind == "abort" else None,
            stop_event=signal if kind == "stop" else None,
            popen=popen,
            settings=DownloadSettings(30, 10, 99, 3),
        )
        self.assertLess(time.monotonic() - started, 2)
        return result

    def _state(self, ids: list[str]):
        state = empty_state("show.json")
        for index, video_id in enumerate(ids, start=1):
            state.items[video_id] = item(video_id, index)
            state.queue.append(video_id)
        return state

    def _remember(self, out: Path, state) -> None:
        self._states[str(out)] = state

    def _load_case(self, out: Path):
        return self._states[str(out)]

    def setUp(self) -> None:
        self._states: dict[str, object] = {}


if __name__ == "__main__":
    unittest.main()
