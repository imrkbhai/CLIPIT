import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clipper.jobs import render_clip


class RenderSelectedSectionTests(unittest.TestCase):
    def test_render_uses_section_local_times_and_keeps_source_timeline(self):
        with tempfile.TemporaryDirectory() as directory:
            job_dir = Path(directory)
            manifest = {"clips": [], "permission": "Permission from the creator"}
            clip = {
                "start": 120.0,
                "end": 150.0,
                "title": "Selected moment",
                "hook": "A strong hook",
            }
            words = [
                {"start": 119.5, "end": 120.5, "word": "Before"},
                {"start": 120.5, "end": 121.0, "word": "Moment"},
                {"start": 150.0, "end": 150.3, "word": "After"},
            ]
            rendered_path = job_dir / "short_01.mp4"

            with patch("clipper.jobs.render", return_value=rendered_path) as render:
                entry = render_clip(
                    job_dir, manifest, {"creator": "Creator"}, str(job_dir / "section_001.mp4"),
                    words, clip, True, "loudness", source_offset=120,
                    source_file="section_001.mp4",
                )

        render_args = render.call_args.args
        self.assertEqual(render_args[3:5], (0.0, 30.0))
        self.assertEqual(render_args[5][0]["start"], 0.0)
        self.assertEqual(render_args[5][0]["end"], 0.5)
        self.assertEqual(render_args[5][1]["start"], 0.5)
        self.assertEqual(entry["start"], 120.0)
        self.assertEqual(entry["end"], 150.0)
        self.assertEqual(entry["source_file"], "section_001.mp4")
        self.assertEqual(entry["source_offset"], 120)


if __name__ == "__main__":
    unittest.main()
