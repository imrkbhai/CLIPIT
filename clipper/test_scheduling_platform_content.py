import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from clipper import dashboard


class PlatformContentSchedulingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.job_dir = Path(self.temp.name)
        (self.job_dir / "short_01.mp4").write_bytes(b"video")
        self.job = {
            "state": "finished",
            "title": "Source video",
            "creator": "",
        }
        self.clips = [{"file": "short_01.mp4", "status": "approved", "duration": 30}]
        self.configured = {
            platform: {"configured": True}
            for platform in ("youtube", "instagram", "facebook", "tiktok", "x")
        }

    def tearDown(self):
        self.temp.cleanup()

    def _body(self, **changes):
        body = {
            "file": "short_01.mp4",
            "platforms": ["instagram"],
            "title": "Shared title",
            "caption": "Shared caption",
            "privacy": "public",
            "scheduled_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            "platform_content": {
                "instagram": {
                    "title": "Instagram-specific title",
                    "caption": "Instagram-specific caption",
                },
            },
        }
        body.update(changes)
        return body

    def _schedule_with_mocks(self, body):
        with (
            patch.object(dashboard, "_job_dir", return_value=self.job_dir),
            patch.object(dashboard, "_job_summary", return_value=(self.job, {}, self.clips)),
            patch.object(dashboard, "load_creators", return_value=[]),
            patch.object(dashboard.publishing, "publishing_status", return_value=self.configured),
            patch.object(dashboard.post_scheduler, "schedule_post", return_value={"id": "scheduled"}) as schedule,
        ):
            result = dashboard.schedule_clip("job-1", body)
        return result, schedule

    def test_schedule_passes_valid_platform_overrides(self):
        result, schedule = self._schedule_with_mocks(self._body())

        self.assertEqual(result["id"], "scheduled")
        self.assertEqual(
            schedule.call_args.kwargs["platform_content"],
            {"instagram": {
                "title": "Instagram-specific title",
                "caption": "Instagram-specific caption",
            }},
        )

    def test_schedule_rejects_overrides_for_unselected_platforms(self):
        body = self._body(platform_content={"youtube": {"caption": "Not selected"}})

        with self.assertRaisesRegex(dashboard.BadRequest, "must match a selected platform"):
            self._schedule_with_mocks(body)

    def test_schedule_rejects_oversized_platform_caption(self):
        body = self._body(platform_content={"instagram": {"caption": "x" * 5001}})

        with self.assertRaisesRegex(dashboard.BadRequest, "Per-platform caption must be 5000 characters or fewer"):
            self._schedule_with_mocks(body)


if __name__ == "__main__":
    unittest.main()
