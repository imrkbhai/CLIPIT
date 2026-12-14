"""Persistent local queue for permitted video and audio downloads."""
import math
import threading
import time
from pathlib import Path

from yt_dlp.utils import DownloadCancelled

from clipper import download
from clipper.cli import CLIPS_DIR
from clipper.jobs import JOB_ID, new_job_id, now, read_json, write_json

_lock = threading.Lock()
_threads: dict[str, threading.Thread] = {}
_cancel_events: dict[str, threading.Event] = {}
_slots = threading.BoundedSemaphore(2)


class DownloadQueueError(Exception):
    pass


def _root() -> Path:
    return CLIPS_DIR / "downloads"


def _item_dir(download_id: str) -> Path:
    if not JOB_ID.fullmatch(download_id or ""):
        raise DownloadQueueError("Unknown download.")
    path = _root() / download_id
    if not (path / "download.json").is_file():
        raise DownloadQueueError("Unknown download.")
    return path


def _write_item(path: Path, item: dict, **fields) -> dict:
    item.update(fields, updated_at=now())
    write_json(path / "download.json", item)
    return item


def _download_worker(download_id: str, cancellation: threading.Event) -> None:
    item_dir = _root() / download_id
    acquired = False
    try:
        while not _slots.acquire(timeout=0.25):
            if cancellation.is_set():
                with _lock:
                    item = read_json(item_dir / "download.json", {}) or {}
                    _write_item(item_dir, item, state="cancelled", stage="Cancelled before download started")
                return
        acquired = True
        with _lock:
            item = read_json(item_dir / "download.json", {}) or {}
            if item.get("state") == "cancelled" or cancellation.is_set():
                _write_item(item_dir, item, state="cancelled", stage="Cancelled before download started")
                return
            _write_item(item_dir, item, state="running", stage="Connecting to source")

        last_write = [0.0]

        def progress_hook(status: dict) -> None:
            if cancellation.is_set():
                raise DownloadCancelled("Download cancelled by user.")
            if status.get("status") not in {"downloading", "finished"}:
                return
            current = time.monotonic()
            if status.get("status") != "finished" and current - last_write[0] < 0.5:
                return
            last_write[0] = current
            downloaded = status.get("downloaded_bytes")
            total = status.get("total_bytes") or status.get("total_bytes_estimate")
            speed = status.get("speed")
            eta = status.get("eta")
            downloaded = downloaded if isinstance(downloaded, (int, float)) and downloaded >= 0 else 0
            total = total if isinstance(total, (int, float)) and total > 0 else None
            speed = speed if isinstance(speed, (int, float)) and math.isfinite(speed) and speed >= 0 else None
            eta = eta if isinstance(eta, (int, float)) and math.isfinite(eta) and eta >= 0 else None
            progress = min(99.9, downloaded * 100 / total) if total else None
            if status.get("status") == "finished":
                progress = 99.9
            with _lock:
                current_item = read_json(item_dir / "download.json", {}) or {}
                if current_item.get("state") == "running":
                    _write_item(
                        item_dir, current_item,
                        stage="Downloading media" if status.get("status") == "downloading" else "Finalizing download",
                        bytes_downloaded=int(downloaded),
                        bytes_total=int(total) if total else None,
                        speed_bytes_per_second=int(speed) if speed is not None else None,
                        eta_seconds=int(eta) if eta is not None else None,
                        progress=round(progress, 1) if progress is not None else None,
                    )

        result = download.download_media(
            item["url"],
            item_dir,
            item["media_type"],
            int(item.get("max_height") or 1080),
            progress_hook,
        )
        path = Path(result["path"]).resolve()
        if item_dir.resolve() not in path.parents or not path.is_file():
            raise RuntimeError("The downloader returned a file outside its assigned folder.")
        with _lock:
            item = read_json(item_dir / "download.json", {}) or {}
            _write_item(
                item_dir, item,
                state="finished",
                stage="Download ready",
                progress=100,
                bytes_downloaded=path.stat().st_size,
                bytes_total=path.stat().st_size,
                speed_bytes_per_second=None,
                eta_seconds=0,
                filename=path.name,
                title=str(result.get("title") or path.stem)[:200],
                creator=str(result.get("creator") or "")[:200],
                duration=result.get("duration"),
                ext=path.suffix.lstrip(".").lower(),
            )
    except DownloadCancelled:
        with _lock:
            item = read_json(item_dir / "download.json", {}) or {}
            _write_item(item_dir, item, state="cancelled", stage="Download cancelled")
    except Exception as error:
        with _lock:
            item = read_json(item_dir / "download.json", {}) or {}
            _write_item(item_dir, item, state="failed", stage="Download failed", error=str(error)[:500])
    finally:
        if acquired:
            _slots.release()
        with _lock:
            _threads.pop(download_id, None)
            _cancel_events.pop(download_id, None)


def enqueue_download(body: dict) -> dict:
    url = str(body.get("url") or "").strip()
    media_type = str(body.get("media_type") or "video").strip().lower()
    permission = str(body.get("permission") or "").strip()[:300]
    if media_type not in {"video", "audio"}:
        raise DownloadQueueError("Choose video or audio.")
    if not permission:
        raise DownloadQueueError("Describe your rights to download this media.")
    try:
        download.check_url(url)
    except ValueError as error:
        raise DownloadQueueError(str(error)) from error
    try:
        max_height = int(body.get("max_height", 1080))
    except (TypeError, ValueError) as error:
        raise DownloadQueueError("Maximum video resolution must be a number.") from error
    if media_type == "video" and not 144 <= max_height <= 4320:
        raise DownloadQueueError("Maximum video resolution must be between 144 and 4320.")

    download_id = new_job_id()
    if not JOB_ID.fullmatch(download_id):
        raise RuntimeError("The download queue could not reserve a valid ID.")
    item_dir = _root() / download_id
    try:
        item_dir.mkdir(parents=True, exist_ok=False)
    except OSError as error:
        raise DownloadQueueError(f"Could not create a download folder: {error}") from error
    item = {
        "id": download_id,
        "created_at": now(),
        "updated_at": now(),
        "url": url,
        "media_type": media_type,
        "max_height": max_height if media_type == "video" else None,
        "permission": permission,
        "state": "queued",
        "stage": "Waiting for a download slot",
        "progress": 0,
        "bytes_downloaded": 0,
        "bytes_total": None,
    }
    write_json(item_dir / "download.json", item)
    cancellation = threading.Event()
    worker = threading.Thread(target=_download_worker, args=(download_id, cancellation),
                              daemon=True, name=f"clipit-download-{download_id}")
    with _lock:
        _cancel_events[download_id] = cancellation
        _threads[download_id] = worker
        try:
            worker.start()
        except RuntimeError as error:
            _cancel_events.pop(download_id, None)
            _threads.pop(download_id, None)
            _write_item(item_dir, item, state="failed", stage="Could not start download", error=str(error)[:500])
            raise DownloadQueueError("Could not start the download worker.") from error
    return {"id": download_id}


def list_downloads() -> list[dict]:
    root = _root()
    if not root.is_dir():
        return []
    with _lock:
        items = []
        for item_dir in root.iterdir():
            if not item_dir.is_dir() or not (item_dir / "download.json").is_file():
                continue
            item = read_json(item_dir / "download.json", {}) or {}
            if item.get("state") in {"queued", "running"}:
                worker = _threads.get(str(item.get("id") or ""))
                if worker is None or not worker.is_alive():
                    item = _write_item(
                        item_dir, item, state="interrupted",
                        stage="CLIPIT restarted before this download completed",
                    )
            items.append(item)
    return sorted(items, key=lambda item: item.get("created_at", ""), reverse=True)


def cancel_download(download_id: str) -> dict:
    item_dir = _item_dir(download_id)
    with _lock:
        item = read_json(item_dir / "download.json", {}) or {}
        if item.get("state") not in {"queued", "running"}:
            raise DownloadQueueError("Only queued or running downloads can be cancelled.")
        cancellation = _cancel_events.get(download_id)
        if cancellation is None:
            raise DownloadQueueError("The download worker is no longer active.")
        cancellation.set()
        if item.get("state") == "queued":
            item = _write_item(item_dir, item, state="cancelled", stage="Cancelled before download started")
        else:
            item = _write_item(item_dir, item, stage="Cancellation requested")
        return item


def download_file(download_id: str) -> Path:
    item_dir = _item_dir(download_id)
    item = read_json(item_dir / "download.json", {}) or {}
    filename = item.get("filename")
    if item.get("state") != "finished" or not isinstance(filename, str) or Path(filename).name != filename:
        raise DownloadQueueError("This download is not ready.")
    path = item_dir / filename
    if not path.is_file() or item_dir.resolve() not in path.resolve().parents:
        raise DownloadQueueError("The downloaded media file is missing.")
    return path
