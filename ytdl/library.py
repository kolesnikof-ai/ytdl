"""Open a catalog, its output directory, and its saved state."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path

from ytdl.sources import Video, load_source, order_catalog
from ytdl.state import META_DIR, State, load_state, reconcile, save_state
from ytdl.theme import ContentSettings, load_content_settings


@dataclass
class Prepared:
    source: Path
    videos: list[Video]
    state: State
    out_dir: Path
    content: ContentSettings
    state_path: Path
    lock: threading.RLock


def prepare(
    source: Path,
    out_root: Path,
    *,
    sort: str = "desc",
    honor_catalog_output: bool = False,
) -> Prepared:
    catalog = load_source(source)
    videos = order_catalog(catalog.videos, catalog.sort or sort)
    if honor_catalog_output and catalog.output is not None and catalog.output.is_dir():
        out_root = catalog.output
    out_dir = out_root / source.stem
    path = meta_dir(out_dir) / "state.json"
    state = load_state(path, source.name)
    alive = running_pid(out_dir) is not None
    if reconcile(state, videos, out_dir, pid_is_alive=alive):
        save_state(path, state)
    return Prepared(
        source=source,
        videos=videos,
        state=state,
        out_dir=out_dir,
        content=load_content_settings(overlay=catalog.content),
        state_path=path,
        lock=threading.RLock(),
    )


def read_pid(path: Path) -> int | None:
    if not path.is_file():
        return None
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def meta_dir(out_dir: Path) -> Path:
    return out_dir / META_DIR


def running_pid(out_dir: Path) -> int | None:
    return _pid_in(meta_dir(out_dir))


def acquire_lock(out_dir: Path) -> None:
    if running_pid(out_dir) is not None:
        raise RuntimeError("download already running")
    meta_dir(out_dir).mkdir(parents=True, exist_ok=True)
    try:
        _create_lock(out_dir)
    except FileExistsError:
        if running_pid(out_dir) is not None:
            raise RuntimeError("download already running") from None
        _drop_dead_pid_files(out_dir)
        try:
            _create_lock(out_dir)
        except FileExistsError:
            raise RuntimeError("download already running") from None


def release_lock(out_dir: Path) -> None:
    directory = meta_dir(out_dir)
    for name in ("pid", ".lock"):
        path = directory / name
        pid = read_pid(path)
        if pid is None or pid == os.getpid():
            path.unlink(missing_ok=True)


def _create_lock(out_dir: Path) -> None:
    if running_pid(out_dir) is not None:
        raise RuntimeError("download already running")
    _drop_dead_pid_files(out_dir)
    directory = meta_dir(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    lock_path = directory / ".lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, f"{os.getpid()}\n".encode())
    finally:
        os.close(fd)
    (directory / "pid").write_text(f"{os.getpid()}\n", encoding="utf-8")


def _drop_dead_pid_files(out_dir: Path) -> None:
    directory = meta_dir(out_dir)
    for name in (".lock", "pid"):
        path = directory / name
        if not path.exists():
            continue
        pid = read_pid(path)
        if pid is not None and pid_alive(pid):
            continue
        path.unlink(missing_ok=True)


def _pid_in(directory: Path) -> int | None:
    for name in ("pid", ".lock"):
        pid = read_pid(directory / name)
        if pid is not None and pid_alive(pid):
            return pid
    return None
