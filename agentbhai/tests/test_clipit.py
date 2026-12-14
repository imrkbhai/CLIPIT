import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from agentbhai import clipit
from agentbhai.dashboard import ACTION_TOKEN, render_clipit
from agentbhai.server import coerce_json, make_server, wants_json
from agentbhai.workspace import initialize

BLOCKED = ("ERROR: [youtube] x: Unable to download API page: Failed to establish a new connection: "
           "[WinError 10013] An attempt was made to access a socket in a way forbidden by its access permissions")


class ClipitBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root = base / "kb"
        initialize(self.root)
        self.app = base / "CLIPIT"
        (self.app / "clipper").mkdir(parents=True)
        (self.app / "server.js").write_text("", encoding="utf-8")
        (self.app / ".env").write_text("CLIPPER_LLM_PROVIDER=freellmapi\n"
                                       "CLIPPER_FREELLMAPI_BASE_URL=http://127.0.0.1:8790/v1\n"
                                       "CLIPPER_FREELLMAPI_MODEL=agentbhai\n"
                                       "GEMINI_API_KEY=super-secret-value\n", encoding="utf-8")
        data = self.app / "data" / "clips"
        self._job(data, "20260101-000000-aaaa", {"state": "failed", "error": BLOCKED, "kind": "video"})
        self._job(data, "20260102-000000-bbbb", {"state": "failed", "error": BLOCKED, "kind": "video",
                                                 "retried_from": "20260101-000000-aaaa"})
        good = self._job(data, "20260103-000000-cccc", {"state": "finished", "kind": "video",
                                                        "template": {"name": "<Gaming>"}})
        (good / "manifest.json").write_text(json.dumps({"clips": [
            {"file": "short-01.mp4", "title": "Big moment", "scores": {"hook": 90, "value": 80}}]}), encoding="utf-8")
        (good / "short-01.mp4").write_bytes(b"0123456789")
        (data / "secret.mp4").write_bytes(b"x")
        (self.root / "agentbhai.json").write_text(json.dumps({"clipit_dir": str(self.app)}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _job(data: Path, job_id: str, payload: dict) -> Path:
        job = data / job_id
        job.mkdir(parents=True)
        (job / "job.json").write_text(json.dumps({"id": job_id, "created_at": job_id, **payload}), encoding="utf-8")
        return job

    def test_trace_diagnoses_repeated_failures_and_finds_best_so_far(self):
        jobs = clipit.load_jobs(self.app)
        nodes, sota = clipit.trace(jobs)
        self.assertEqual(nodes[0]["feedback"], "network blocked")
        self.assertTrue(nodes[1]["repeated"])
        self.assertEqual(sota.id, "20260103-000000-cccc")
        self.assertEqual(sota.best_score(), 85.0)

        self.assertEqual(clipit.learn(self.root, self.app), (3, 3))
        self.assertEqual(clipit.learn(self.root, self.app), (3, 0))
        lessons = (self.root / "LESSONS.md").read_text(encoding="utf-8")
        self.assertIn("network blocked", lessons)
        self.assertIn("retrying blindly", lessons)

    def test_page_hides_secrets_escapes_and_serves_only_job_media(self):
        page = render_clipit(self.root)
        self.assertNotIn("super-secret-value", page)
        self.assertIn("&lt;Gaming&gt;", page)
        self.assertIn("ViralClone scripts through AgentBhai", page)

        server = make_server(self.root, None, "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with urlopen(base + "/dashboard/clipit-media/20260103-000000-cccc/short-01.mp4") as response:
                self.assertEqual(response.read(), b"0123456789")
            for bad in ("/dashboard/clipit-media/20260103-000000-cccc/job.json",
                        "/dashboard/clipit-media/..%2F..%2F/secret.mp4"):
                with self.assertRaises(HTTPError):
                    urlopen(base + bad)
            forged = Request(base + "/dashboard/clipit/action", data=b"action=learn&token=x", method="POST")
            urlopen(forged).read()
            self.assertFalse((self.root / "LESSONS.md").is_file()
                             and "CLIPIT" in (self.root / "LESSONS.md").read_text(encoding="utf-8"))
            urlopen(Request(base + "/dashboard/clipit/action", method="POST",
                            data=f"action=learn&token={ACTION_TOKEN}".encode())).read()
            self.assertIn("CLIPIT", (self.root / "LESSONS.md").read_text(encoding="utf-8"))
        finally:
            server.shutdown()
            server.server_close()

    def test_json_mode_detection_and_cleanup(self):
        self.assertTrue(wants_json({"messages": [{"role": "user", "content": "Pick clips.\nReturn ONLY JSON, no markdown:"}]}))
        self.assertFalse(wants_json({"messages": [{"role": "user", "content": "What is JSON?"}]}))
        self.assertEqual(json.loads(coerce_json('Sure:\n```json\n{"a": [1, {"b": 2}]}\n```')), {"a": [1, {"b": 2}]})
        self.assertEqual(coerce_json("no json here"), "no json here")


if __name__ == "__main__":
    unittest.main()
