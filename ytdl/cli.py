"""Command line entry point for the batch downloader."""

from __future__ import annotations

import argparse
import signal
import sys
import threading
from pathlib import Path

from ytdl.library import Prepared, prepare
from ytdl.runner import ProcessSlot, missing_tools, request_stop, run_queue
from ytdl.session import choose_source, run_session
from ytdl.sources import list_sources
from ytdl.theme import load_catalog_sort, load_paths
from ytdl.state import (
    Item,
    clear_queue,
    counts,
    failed_rows,
    format_counts,
    format_queue,
    save_state,
)


DEFAULT_DATA = Path("data")
DEFAULT_OUTPUT = Path("downloads")


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(sys.argv[1:] if argv is None else argv)
    except KeyboardInterrupt:
        return 130
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def resolve_source(
    explicit: Path | None,
    data_dir: Path,
    *,
    interactive: bool,
) -> Path | None:
    if explicit is not None:
        if not explicit.is_file():
            raise ValueError(f"source not found: {explicit}")
        return explicit
    found = list_sources(data_dir)
    if not found:
        raise ValueError(f"no json files in {data_dir}")
    if len(found) == 1:
        return found[0]
    if not interactive:
        names = ", ".join(path.name for path in found)
        raise ValueError(f"several sources, pass --source: {names}")
    return choose_source(found)


def resolve_locations(
    cli_source: Path | None,
    cli_out: Path | None,
    *,
    config_path: Path | None = None,
) -> tuple[Path | None, Path, Path]:
    """Apply config paths when the command did not set them and the path exists.

    Returns the source file, the catalog directory, and the downloads root.
    """
    configured_input, configured_output = load_paths(config_path)
    source = cli_source
    data_dir = DEFAULT_DATA
    if source is None and configured_input is not None:
        if configured_input.is_file():
            source = configured_input
        elif configured_input.is_dir():
            data_dir = configured_input
    if cli_out is not None:
        out_root = cli_out
    elif configured_output is not None and configured_output.is_dir():
        out_root = configured_output
    else:
        out_root = DEFAULT_OUTPUT
    return source, data_dir, out_root


def _main(argv: list[str]) -> int:
    source, out_flag, rest = _split_globals(argv)
    source, data_dir, out_root = resolve_locations(source, out_flag)
    parser = _parser()
    args = parser.parse_args(rest)
    interactive = args.command is None
    if args.command in {"start", "resume"} and args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be at least 1")
    selected = resolve_source(source, data_dir, interactive=interactive)
    if selected is None:
        return 0
    prepared = prepare(
        selected,
        out_root,
        sort=load_catalog_sort(),
        honor_catalog_output=out_flag is None,
    )
    if args.command in {None, ""}:
        return run_session(prepared)
    if args.command == "start":
        return _download(prepared, args.limit)
    if args.command == "resume":
        return _download(prepared, args.limit)
    if args.command == "stop":
        request_stop(prepared.out_dir)
        print("Stop requested")
        return 0
    if args.command == "status":
        print(format_counts(counts(prepared.videos, prepared.state), prepared.source.name))
        if args.failed:
            for row in failed_rows(prepared.videos, prepared.state):
                print(row)
        return 0
    if args.command == "queue":
        if args.queue_command == "clear":
            with prepared.lock:
                removed = clear_queue(prepared.state)
                save_state(prepared.state_path, prepared.state)
            print(f"Removed {removed} from the queue")
            return 0
        lines = format_queue(prepared.state)
        if not lines:
            print("Queue is empty")
            return 0
        for line in lines:
            print(line)
        return 0
    raise ValueError(f"unknown command: {args.command}")


def _download(prepared: Prepared, limit: int | None) -> int:
    with prepared.lock:
        if not prepared.state.queue:
            print("Queue is empty")
            return 0
    if not prepared.content.selected:
        print("Nothing selected in [content]", file=sys.stderr)
        return 2
    missing = missing_tools()
    if missing:
        print("Not found in PATH: " + ", ".join(missing), file=sys.stderr)
        return 1
    abort_event = threading.Event()
    slot = ProcessSlot()
    previous = signal.getsignal(signal.SIGINT)

    def handler(signum: int, frame: object) -> None:
        abort_event.set()
        slot.kill()
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, handler)
    try:
        result = run_queue(
            prepared.state,
            prepared.out_dir,
            prepared.state_path,
            lock=prepared.lock,
            limit=limit,
            abort_event=abort_event,
            process_slot=slot,
            on_item=_print_item,
            on_progress=lambda line: print(line, flush=True),
            content=prepared.content,
        )
    finally:
        signal.signal(signal.SIGINT, previous)
    if result == "aborted":
        print("Download aborted")
        return 130
    if result == "stopped":
        print("Stopped")
        return 0
    if result == "empty":
        print("Queue is empty")
        return 0
    if result == "failures":
        print("Stopped after 3 failures in a row")
        return 0
    if result == "unconfigured":
        print("Nothing selected in [content]", file=sys.stderr)
        return 2
    print("Queue finished")
    return 0


def _print_item(index: int, total: int, item: Item) -> None:
    print(f"[{index}/{total}] {item.n} {item.id} - {item.title}", flush=True)


def _split_globals(argv: list[str]) -> tuple[Path | None, Path | None, list[str]]:
    source: Path | None = None
    out: Path | None = None
    rest: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token in {"--source", "--out"} and index + 1 >= len(argv):
            raise ValueError(f"{token} needs a path")
        if token == "--source":
            source = Path(argv[index + 1])
            index += 2
            continue
        if token == "--out":
            out = Path(argv[index + 1])
            index += 2
            continue
        rest.append(token)
        index += 1
    return source, out, rest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ytdl",
        description=(
            "Batch YouTube downloader. With no command, open the interactive screen. "
            "Global options may appear before or after the command: --source FILE --out DIR"
        ),
    )
    sub = parser.add_subparsers(dest="command")
    start = sub.add_parser("start", help="Download the queue from the beginning")
    start.add_argument("--limit", type=int, default=None, help="How many videos to start this run")
    resume = sub.add_parser("resume", help="Continue the saved queue")
    resume.add_argument("--limit", type=int, default=None, help="How many videos to start this run")
    sub.add_parser("stop", help="Stop after the video that is downloading now")
    status = sub.add_parser("status", help="Show catalog counts")
    status.add_argument("--failed", action="store_true", help="List failed videos")
    queue = sub.add_parser("queue", help="Show the download queue")
    queue_sub = queue.add_subparsers(dest="queue_command")
    queue_sub.add_parser("clear", help="Remove every video that is not downloading")
    return parser
