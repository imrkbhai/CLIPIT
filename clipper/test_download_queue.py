import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from clipper import download_queue
from clipper.jobs import read_json, write_json


class DownloadQueueTests(unittest.TestCase):
    def test_download_worker_persists_progress_and_completed_media(self):
        download_id = "20260223-120000-abcd"
        with tempfile.TemporaryDirectory() as directory:
            clips_dir = Path(directory)
            item_dir = clips_dir / "downloads" / download_id
            item_dir.mkdir(parents=True)
            write_json(item_dir / "download.json", {
                "id": download_id, "url": "https://example.com/video",
                "media_type": "video", "max_height": 720, "state": "queued",
            })

            def finish_download(url, target, media_type, max_height, progress_hook):
                progress_hook({
                    "status": "downloading", "downloaded_bytes": 50,
                    "total_bytes": 100, "speed": 25, "eta": 2,
                })
                media = target / "source.mp4"
                media.write_bytes(b"finished")
                return {"path": str(media), "title": "Example", "creator": "Creator"}

            with (
                patch.object(download_queue, "CLIPS_DIR", clips_dir),
                patch.object(download_queue.download, "download_media", side_effect=finish_download),
            ):
                download_queue._download_worker(download_id, threading.Event())
                item = read_json(item_dir / "download.json", {})
                served_file = download_queue.download_file(download_id)

        self.assertEqual(item["state"], "finished")
        self.assertEqual(item["progress"], 100)
        self.assertEqual(item["title"], "Example")
        self.assertEqual(served_file.name, "source.mp4")

    def test_enqueue_and_cancel_queued_download(self):
        download_id = "20260223-120000-abcd"
        thread = Mock()
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(download_queue, "CLIPS_DIR", Path(directory)),
                patch.object(download_queue, "new_job_id", return_value=download_id),
                patch.object(download_queue.download, "check_url"),
                patch.object(download_queue.threading, "Thread", return_value=thread),
                patch.object(download_queue, "_threads", {}),
                patch.object(download_queue, "_cancel_events", {}),
            ):
                queued = download_queue.enqueue_download({
                    "url": "https://example.com/video",
                    "media_type": "video",
                    "max_height": 720,
                    "permission": "I own this video.",
                })
                cancellation = download_queue._cancel_events[download_id]
                cancelled = download_queue.cancel_download(download_id)

        self.assertEqual(queued["id"], download_id)
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertTrue(cancellation.is_set())
        thread.start.assert_called_once()

    def test_download_file_rejects_unsafe_filename(self):
        download_id = "20260223-120000-abcd"
        with tempfile.TemporaryDirectory() as directory:
            item_dir = Path(directory) / "downloads" / download_id
            item_dir.mkdir(parents=True)
            write_json(item_dir / "download.json", {
                "id": download_id, "state": "finished", "filename": "..\\private.mp4",
            })
            with patch.object(download_queue, "CLIPS_DIR", Path(directory)):
                with self.assertRaisesRegex(download_queue.DownloadQueueError, "not ready"):
                    download_queue.download_file(download_id)


if __name__ == "__main__":
    unittest.main()
