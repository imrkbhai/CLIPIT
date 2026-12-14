import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from clipper import dashboard


class DashboardJobTests(unittest.TestCase):
    def test_agent_reach_youtube_search_validates_and_delegates(self):
        expected = {"query": "AI video editing", "results": []}
        with patch.object(dashboard.trend_research, "agent_reach_youtube_search", return_value=expected) as search:
            result = dashboard.agent_reach_youtube_research({"topic": "AI video editing", "limit": 3})

        self.assertEqual(result, expected)
        search.assert_called_once_with("AI video editing", 3)

    def test_agent_reach_youtube_search_rejects_bad_limit_without_running(self):
        with patch.object(dashboard.trend_research, "agent_reach_youtube_search") as search:
            with self.assertRaisesRegex(dashboard.BadRequest, "1 to 10"):
                dashboard.agent_reach_youtube_research({"topic": "AI video editing", "limit": 0})

        search.assert_not_called()

    def test_agent_reach_youtube_search_reports_unavailable_cli(self):
        with patch.object(
            dashboard.trend_research, "agent_reach_youtube_search",
            side_effect=dashboard.trend_research.TrendResearchError("Agent-Reach CLI not found."),
        ):
            with self.assertRaisesRegex(dashboard.BadRequest, "CLI not found"):
                dashboard.agent_reach_youtube_research({"topic": "AI video editing"})

    @unittest.skipUnless(os.name == "nt", "Windows process-tree termination is platform-specific")
    def test_stop_job_terminates_the_worker_process_tree(self):
        job_id = "20261126-120000-acde"
        with tempfile.TemporaryDirectory() as directory:
            job_dir = Path(directory) / job_id
            job_dir.mkdir()
            dashboard.write_json(job_dir / "job.json", {
                "id": job_id, "kind": "video", "pid": 12345, "state": "running",
            })

            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "_pid_alive", side_effect=[True, False]),
                patch.dict(dashboard._processes, {}, clear=True),
                patch("clipper.dashboard.subprocess.run", return_value=SimpleNamespace(
                    returncode=0, stderr="",
                )) as taskkill,
            ):
                dashboard.stop_job(job_id)
                job = dashboard.read_json(job_dir / "job.json")

        taskkill.assert_called_once_with(
            ["taskkill", "/PID", "12345", "/T", "/F"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(job["state"], "stopped")

    def test_automation_agent_starts_a_persisted_worker_job(self):
        job_id = "20260223-120000-auto"
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "new_job_id", return_value=job_id),
                patch.object(dashboard, "_clone_model_environment", return_value={"CLIPPER_LLM_PROVIDER": "ollama"}),
                patch.object(dashboard, "_spawn", return_value={"id": job_id}) as spawn,
            ):
                result = dashboard.start_automation_agent({
                    "topic": "Urban gardening",
                    "audience": "New gardeners",
                    "platform": "youtube",
                    "format": "short",
                    "trend_notes": "Creator-provided observations",
                    "llm_provider": "ollama",
                    "llm_model": "qwen3:1.7b",
                })
                job = dashboard.read_json(Path(directory) / "automation-agent" / job_id / "job.json")

        self.assertEqual(result["id"], job_id)
        self.assertEqual(job["kind"], "automation_agent")
        self.assertEqual(job["workflow_name"], "Automation Agent")
        self.assertEqual(job["inputs"]["trend_notes"], "Creator-provided observations")
        self.assertIn("clipper.automation_agent_cli", spawn.call_args.args[2])

    def test_trend_scout_jobs_are_labelled_separately_from_video_studio(self):
        job_id = "20260223-120000-trend"
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "new_job_id", return_value=job_id),
                patch.object(dashboard, "_clone_model_environment", return_value={}),
                patch.object(dashboard, "_spawn", return_value={"id": job_id}),
            ):
                dashboard.start_automation_agent({
                    "topic": "Home fitness for beginners",
                    "workflow": "trend_scout",
                })
                job = dashboard.read_json(Path(directory) / "automation-agent" / job_id / "job.json")

        self.assertEqual(job["workflow_name"], "Trend Scout")
        self.assertTrue(job["source_url"].startswith("Trend Scout:"))

    def test_automation_agent_rejects_unsupported_format_before_spawning(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "_clone_model_environment"),
                patch.object(dashboard, "_spawn") as spawn,
            ):
                with self.assertRaisesRegex(dashboard.BadRequest, "format"):
                    dashboard.start_automation_agent({"topic": "Urban gardening", "format": "square"})

        spawn.assert_not_called()

    def test_creator_workflow_starts_a_persisted_worker_job(self):
        job_id = "20260223-120000-abcd"
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "new_job_id", return_value=job_id),
                patch.object(dashboard, "_clone_model_environment", return_value={"CLIPPER_LLM_PROVIDER": "ollama"}),
                patch.object(dashboard, "_spawn", return_value={"id": job_id}) as spawn,
            ):
                result = dashboard.start_creator_workflow({
                    "workflow_id": "scriptwriter",
                    "brief": "Create a short explainer about sustainable gardening.",
                    "audience": "New gardeners",
                    "platform": "youtube",
                    "tone": "friendly",
                    "llm_provider": "ollama",
                    "llm_model": "qwen3:1.7b",
                })
                job = dashboard.read_json(Path(directory) / "creator-workflows" / job_id / "job.json")

        self.assertEqual(result["id"], job_id)
        self.assertEqual(job["kind"], "creator_workflow")
        self.assertEqual(job["inputs"]["audience"], "New gardeners")
        self.assertIn("clipper.creator_workflow_cli", spawn.call_args.args[2])

    def test_video_job_passes_source_resolution_to_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "new_job_id", return_value="test-job"),
                patch.object(dashboard, "_spawn", return_value={"id": "test-job"}) as spawn,
            ):
                dashboard.start_job({
                    "mode": "video",
                    "url": "https://example.com/video",
                    "permission": "Permission from the creator",
                    "max_height": 720,
                    "captions": False,
                    "caption_style": "clean",
                })

        command = spawn.call_args.args[2]
        self.assertIn("--shorts=10", command)
        self.assertIn("--long=1", command)
        self.assertIn("--max-height=720", command)
        self.assertIn("--no-captions", command)
        self.assertIn("--caption-style=clean", command)

    def test_fast_video_job_passes_local_only_flag_to_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "new_job_id", return_value="test-job"),
                patch.object(dashboard, "_spawn", return_value={"id": "test-job"}) as spawn,
            ):
                dashboard.start_job({
                    "mode": "video",
                    "url": "https://example.com/video",
                    "permission": "Permission from the creator",
                    "processing_mode": "fast",
                })

        self.assertIn("--fast", spawn.call_args.args[2])

    def test_video_job_rejects_unknown_processing_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "_spawn") as spawn,
            ):
                with self.assertRaisesRegex(dashboard.BadRequest, "processing_mode"):
                    dashboard.start_job({
                        "mode": "video",
                        "url": "https://example.com/video",
                        "permission": "Permission from the creator",
                        "processing_mode": "unknown",
                    })

        spawn.assert_not_called()

    def test_video_job_clamps_short_count_to_five_through_ten(self):
        for requested, expected in ((4, 5), (11, 10)):
            with self.subTest(shorts=requested), tempfile.TemporaryDirectory() as directory:
                with (
                    patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                    patch.object(dashboard, "new_job_id", return_value="test-job"),
                    patch.object(dashboard, "_spawn") as spawn,
                ):
                    dashboard.start_job({
                        "mode": "video",
                        "url": "https://example.com/video",
                        "permission": "Permission from the creator",
                        "shorts": requested,
                    })
                self.assertIn(f"--shorts={expected}", spawn.call_args.args[2])

    def test_uploaded_video_job_uses_same_output_limits(self):
        import io
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as directory:
            handler = SimpleNamespace(
                path=(
                    "/api/clipper/upload?mode=video&filename=source.mp4"
                    "&permission=permission&processing_mode=fast"
                ),
                headers={"Content-Length": "4"},
                rfile=io.BytesIO(b"data"),
            )
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "new_job_id", return_value="test-job"),
                patch.object(dashboard, "_spawn", return_value={"id": "test-job"}) as spawn,
            ):
                dashboard.start_upload(handler)

        command = spawn.call_args.args[2]
        self.assertIn("--shorts=10", command)
        self.assertIn("--long=1", command)
        self.assertIn("--fast", command)

    def test_uploaded_clone_reference_is_saved_and_started(self):
        import io
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as directory:
            handler = SimpleNamespace(
                path=(
                    "/api/clipper/upload?mode=clone&filename=reference.mp4"
                    "&topic=New+story&direction=2D+style&variants=3"
                    "&llm_provider=ollama&llm_model=qwen3%3A1.7b"
                ),
                headers={"Content-Length": "4"},
                rfile=io.BytesIO(b"data"),
            )
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "new_job_id", return_value="test-clone"),
                patch.object(dashboard, "_spawn", return_value={"id": "test-clone"}) as spawn,
            ):
                dashboard.start_upload(handler)

            reference = Path(directory) / "test-clone" / "reference.mp4"
            self.assertEqual(reference.read_bytes(), b"data")

        command = spawn.call_args.args[2]
        self.assertIn("--clone-topic=New story", command)
        self.assertIn("--clone-direction=2D style", command)
        self.assertIn("--variants=3", command)
        self.assertEqual(spawn.call_args.kwargs["env_overrides"], {
            "CLIPPER_LLM_PROVIDER": "ollama",
            "CLIPPER_OLLAMA_MODEL": "qwen3:1.7b",
        })

    def test_freellmapi_clone_config_keeps_key_out_of_job_overrides(self):
        secret = "test-unified-key"
        with patch.dict("os.environ", {
            "CLIPPER_FREELLMAPI_API_KEY": secret,
            "CLIPPER_FREELLMAPI_BASE_URL": "http://127.0.0.1:31415/v1",
            "CLIPPER_FREELLMAPI_MODEL": "auto",
        }):
            environment = dashboard._clone_model_environment({
                "llm_provider": "freellmapi",
                "llm_model": "auto",
            })

        self.assertEqual(environment["CLIPPER_LLM_PROVIDER"], "freellmapi")
        self.assertEqual(environment["CLIPPER_FREELLMAPI_BASE_URL"], "http://127.0.0.1:31415/v1")
        self.assertEqual(environment["CLIPPER_FREELLMAPI_MODEL"], "auto")
        self.assertNotIn("CLIPPER_FREELLMAPI_API_KEY", environment)

    def test_freellmapi_requires_local_url_and_configured_key(self):
        with patch.dict("os.environ", {
            "CLIPPER_FREELLMAPI_API_KEY": "",
            "CLIPPER_FREELLMAPI_BASE_URL": "http://127.0.0.1:3001/v1",
        }):
            with self.assertRaisesRegex(dashboard.BadRequest, "CLIPPER_FREELLMAPI_API_KEY"):
                dashboard._clone_model_environment({"llm_provider": "freellmapi"})

        with patch.dict("os.environ", {
            "CLIPPER_FREELLMAPI_API_KEY": "test-unified-key",
            "CLIPPER_FREELLMAPI_BASE_URL": "https://router.example/v1",
        }):
            with self.assertRaisesRegex(dashboard.BadRequest, "local HTTP URL"):
                dashboard._clone_model_environment({"llm_provider": "freellmapi"})

    def test_video_job_rejects_unknown_caption_style(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.object(dashboard, "_spawn") as spawn,
            ):
                with self.assertRaisesRegex(dashboard.BadRequest, "caption_style"):
                    dashboard.start_job({
                        "mode": "video",
                        "url": "https://example.com/video",
                        "permission": "Permission from the creator",
                        "caption_style": "animated",
                    })

        spawn.assert_not_called()

    def test_running_job_with_live_worker_is_reported_stalled_but_not_retryable(self):
        job_id = "20260101-000000-abcd"
        with tempfile.TemporaryDirectory() as directory:
            job_dir = Path(directory) / job_id
            job_dir.mkdir()
            updated = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
            dashboard.write_json(job_dir / "job.json", {
                "id": job_id,
                "kind": "video",
                "state": "running",
                "stage": "Downloading only the selected video sections",
                "updated_at": updated,
                "retry": {
                    "mode": "video",
                    "url": "https://example.com/video",
                    "permission": "Permission from the creator",
                },
            })
            live_process = SimpleNamespace(poll=lambda: None)
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.dict(dashboard._processes, {job_id: live_process}, clear=True),
            ):
                summary, _, _ = dashboard._job_summary(job_dir)

        self.assertTrue(summary["stalled"])
        self.assertGreaterEqual(summary["stalled_for_seconds"], 5 * 60)
        self.assertTrue(summary["worker_alive"])
        self.assertFalse(summary["retryable"])
        self.assertEqual(summary["state"], "running")

    def test_retry_creates_new_video_job_and_preserves_original(self):
        parent_id = "20260101-000000-abcd"
        retry_id = "20260101-000001-bcde"
        with tempfile.TemporaryDirectory() as directory:
            clips_dir = Path(directory)
            parent_dir = clips_dir / parent_id
            parent_dir.mkdir()
            original = {
                "id": parent_id,
                "kind": "video",
                "source_url": "https://example.com/video",
                "permission": "Permission from the creator",
                "state": "failed",
                "retry": {
                    "mode": "video",
                    "url": "https://example.com/video",
                    "permission": "Permission from the creator",
                    "shorts": 6,
                    "processing_mode": "fast",
                },
            }
            dashboard.write_json(parent_dir / "job.json", original)
            with (
                patch.object(dashboard, "CLIPS_DIR", clips_dir),
                patch.object(dashboard, "new_job_id", return_value=retry_id),
                patch.object(dashboard, "_spawn", return_value={"id": retry_id}) as spawn,
                patch.dict(dashboard._processes, {}, clear=True),
            ):
                result = dashboard.retry_job(parent_id)
                child = dashboard.read_json(clips_dir / retry_id / "job.json")
                parent = dashboard.read_json(parent_dir / "job.json")

        self.assertEqual(result, {"id": retry_id, "retried_from": parent_id})
        self.assertEqual(spawn.call_args.args[2][0:2], [dashboard.sys.executable, "-m"])
        self.assertIn("--shorts=6", spawn.call_args.args[2])
        self.assertIn("--fast", spawn.call_args.args[2])
        self.assertEqual(child["retried_from"], parent_id)
        self.assertEqual(parent["last_retry_id"], retry_id)
        self.assertEqual(parent["retry_count"], 1)
        self.assertEqual(parent["state"], "failed")

    def test_retry_copies_uploaded_clone_source_into_new_job(self):
        parent_id = "20260101-000000-abcd"
        retry_id = "20260101-000001-bcde"
        with tempfile.TemporaryDirectory() as directory:
            clips_dir = Path(directory)
            parent_dir = clips_dir / parent_id
            parent_dir.mkdir()
            (parent_dir / "reference.mp4").write_bytes(b"reference video bytes")
            dashboard.write_json(parent_dir / "job.json", {
                "id": parent_id,
                "kind": "clone",
                "state": "interrupted",
                "retry": {
                    "mode": "clone",
                    "source_file": "reference.mp4",
                    "filename": "reference.mp4",
                    "topic": "A new story",
                    "direction": "2D animation",
                    "variant_mode": "full",
                    "variants": 2,
                    "llm_provider": "ollama",
                    "llm_model": "qwen3:1.7b",
                },
            })
            with (
                patch.object(dashboard, "CLIPS_DIR", clips_dir),
                patch.object(dashboard, "new_job_id", return_value=retry_id),
                patch.object(dashboard, "_spawn", return_value={"id": retry_id}),
                patch.dict(dashboard._processes, {}, clear=True),
            ):
                dashboard.retry_job(parent_id)
                child = dashboard.read_json(clips_dir / retry_id / "job.json")
                copied_reference = (clips_dir / retry_id / "reference.mp4").read_bytes()

        self.assertEqual(copied_reference, b"reference video bytes")
        self.assertEqual(child["retried_from"], parent_id)
        self.assertEqual(child["retry"]["topic"], "A new story")
        self.assertEqual(child["retry"]["variant_mode"], "full")

    def test_retry_preserves_video_studio_script(self):
        parent_id = "20260101-000000-abcd"
        retry_id = "20260101-000001-bcde"
        script = "A complete original script for a short video about local gardening."
        with tempfile.TemporaryDirectory() as directory:
            clips_dir = Path(directory)
            parent_dir = clips_dir / parent_id
            parent_dir.mkdir()
            (parent_dir / "input.txt").write_text(script, encoding="utf-8")
            dashboard.write_json(parent_dir / "job.json", {
                "id": parent_id,
                "kind": "create",
                "state": "failed",
                "retry": {
                    "mode": "create",
                    "source": "script",
                    "input_file": "input.txt",
                    "format": "short",
                    "look": "documentary",
                    "voice": "en-US-AndrewNeural",
                    "niche": "gardening",
                },
            })
            with (
                patch.object(dashboard, "CLIPS_DIR", clips_dir),
                patch.object(dashboard, "new_job_id", return_value=retry_id),
                patch.object(dashboard, "_spawn", return_value={"id": retry_id}),
                patch.dict(dashboard._processes, {}, clear=True),
            ):
                dashboard.retry_job(parent_id)
                copied_script = (clips_dir / retry_id / "input.txt").read_text(encoding="utf-8")
                child = dashboard.read_json(clips_dir / retry_id / "job.json")

        self.assertEqual(copied_script, script)
        self.assertEqual(child["retried_from"], parent_id)
        self.assertEqual(child["retry"]["source"], "script")

    def test_retry_refuses_live_worker_and_active_retry(self):
        parent_id = "20260101-000000-abcd"
        child_id = "20260101-000001-bcde"
        with tempfile.TemporaryDirectory() as directory:
            clips_dir = Path(directory)
            parent_dir = clips_dir / parent_id
            child_dir = clips_dir / child_id
            parent_dir.mkdir()
            child_dir.mkdir()
            dashboard.write_json(parent_dir / "job.json", {
                "id": parent_id,
                "kind": "video",
                "state": "failed",
                "last_retry_id": child_id,
                "retry": {
                    "mode": "video",
                    "url": "https://example.com/video",
                    "permission": "Permission from the creator",
                },
            })
            dashboard.write_json(child_dir / "job.json", {
                "id": child_id,
                "kind": "video",
                "state": "running",
            })
            live_process = SimpleNamespace(poll=lambda: None)
            with (
                patch.object(dashboard, "CLIPS_DIR", clips_dir),
                patch.object(dashboard, "_spawn") as spawn,
                patch.dict(dashboard._processes, {child_id: live_process}, clear=True),
            ):
                with self.assertRaisesRegex(dashboard.BadRequest, "already running"):
                    dashboard.retry_job(parent_id)

        spawn.assert_not_called()

    def test_retry_refuses_original_job_while_worker_is_alive(self):
        job_id = "20260101-000000-abcd"
        with tempfile.TemporaryDirectory() as directory:
            job_dir = Path(directory) / job_id
            job_dir.mkdir()
            dashboard.write_json(job_dir / "job.json", {
                "id": job_id,
                "kind": "video",
                "state": "running",
                "retry": {
                    "mode": "video",
                    "url": "https://example.com/video",
                    "permission": "Permission from the creator",
                },
            })
            live_process = SimpleNamespace(poll=lambda: None)
            with (
                patch.object(dashboard, "CLIPS_DIR", Path(directory)),
                patch.dict(dashboard._processes, {job_id: live_process}, clear=True),
            ):
                with self.assertRaisesRegex(dashboard.BadRequest, "worker is still running"):
                    dashboard.retry_job(job_id)

    def test_retry_marks_orphaned_running_job_interrupted(self):
        parent_id = "20260101-000000-abcd"
        retry_id = "20260101-000001-bcde"
        with tempfile.TemporaryDirectory() as directory:
            clips_dir = Path(directory)
            parent_dir = clips_dir / parent_id
            parent_dir.mkdir()
            dashboard.write_json(parent_dir / "job.json", {
                "id": parent_id,
                "kind": "video",
                "state": "running",
                "retry": {
                    "mode": "video",
                    "url": "https://example.com/video",
                    "permission": "Permission from the creator",
                },
            })
            with (
                patch.object(dashboard, "CLIPS_DIR", clips_dir),
                patch.object(dashboard, "new_job_id", return_value=retry_id),
                patch.object(dashboard, "_spawn", return_value={"id": retry_id}),
                patch.dict(dashboard._processes, {}, clear=True),
            ):
                dashboard.retry_job(parent_id)
                parent = dashboard.read_json(parent_dir / "job.json")

        self.assertEqual(parent["state"], "interrupted")
        self.assertEqual(parent["last_retry_id"], retry_id)


if __name__ == "__main__":
    unittest.main()
