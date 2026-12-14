import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agentbhai import clips
from agentbhai.workspace import WorkspaceError


class _Response:
    def __init__(self, body: dict):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


class ClipHandoffTests(unittest.TestCase):
    def test_links_and_files_go_to_clipit_clipstudio(self):
        sent = []

        def fake_urlopen(request, timeout):
            body = request.data
            sent.append((request.full_url, request.get_header("Origin"),
                         body if isinstance(body, bytes) else body.read()))
            return _Response({"id": "job-1"})

        with TemporaryDirectory() as tmp, patch.object(clips.urllib.request, "urlopen", side_effect=fake_urlopen):
            self.assertEqual(clips.submit("https://youtu.be/abc", shorts=20, notes="funny bits")["id"], "job-1")
            video = Path(tmp) / "talk.mp4"
            video.write_bytes(b"video-bytes")
            clips.submit(str(video), fast=False)
            with self.assertRaises(WorkspaceError):
                clips.submit(str(Path(tmp) / "notes.txt"))

        url, origin, body = sent[0]
        self.assertTrue(url.endswith("/api/jobs"))
        self.assertEqual(origin, clips.engine_url())
        payload = json.loads(body)
        self.assertEqual((payload["url"], payload["shorts"], payload["direction"]), ("https://youtu.be/abc", 10, "funny bits"))
        url, _, body = sent[1]
        self.assertIn("/api/upload?", url)
        self.assertIn("filename=talk.mp4", url)
        self.assertIn("processing_mode=full", url)
        self.assertEqual(body, b"video-bytes")

    def test_engine_down_is_a_clear_error(self):
        with patch.object(clips.urllib.request, "urlopen", side_effect=clips.urllib.error.URLError("refused")):
            with self.assertRaisesRegex(WorkspaceError, "not reachable"):
                clips.submit("https://youtu.be/abc")


if __name__ == "__main__":
    unittest.main()
