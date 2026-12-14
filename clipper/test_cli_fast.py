import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from clipper.cli import run_video
from clipper.jobs import write_json


def _args():
    return Namespace(
        source="https://example.com/video",
        creator=None,
        permission="Permission from the creator",
        fast=True,
        max_height=720,
        language=None,
        model="small",
        shorts=10,
        long=1,
        niche="",
        captions=True,
        caption_style="karaoke",
    )


def _transcript():
    return {
        "language": "en",
        "segments": [{"start": 0.0, "end": 600.0, "text": "A complete source transcript."}],
        "words": [],
    }


def _plan():
    return {
        "selector": "loudness",
        "shorts": [
            {"start": index * 30.0, "end": index * 30.0 + 20.0, "title": f"Short {index}"}
            for index in range(5)
        ],
        "long": [{"start": 300.0, "end": 600.0, "title": "Long highlight"}],
    }


class FastVideoPipelineTests(unittest.TestCase):
    def test_uses_youtube_captions_and_downloads_only_selected_video_ranges(self):
        with tempfile.TemporaryDirectory() as directory:
            job_dir = Path(directory)
            write_json(job_dir / "job.json", {"id": "test-job"})
            with (
                patch("clipper.cli.extract", return_value={
                    "id": "video-id", "title": "Source video", "uploader": "Creator",
                    "duration": 600,
                }),
                patch("clipper.cli.fetch_captions", return_value=_transcript()),
                patch("clipper.cli.fetch_audio", return_value="audio.m4a"),
                patch("clipper.cli.transcribe") as transcribe,
                patch("clipper.cli.select_moments", return_value=_plan()) as select,
                patch("clipper.cli.fetch_section",
                      side_effect=lambda _url, _dir, _start, _end, _height, number:
                      str(job_dir / f"section_{number:03d}.mp4")) as fetch_section,
                patch("clipper.cli.render_clip") as render,
            ):
                run_video(_args(), job_dir)

        transcribe.assert_not_called()
        self.assertEqual(select.call_args.args[0], "audio.m4a")
        self.assertFalse(select.call_args.kwargs["use_ai"])
        self.assertEqual(fetch_section.call_count, 6)
        self.assertEqual(render.call_count, 6)
        self.assertEqual(render.call_args.kwargs["source_offset"], 300.0)
        self.assertEqual(Path(render.call_args.args[3]).name, "section_006.mp4")
        self.assertEqual(render.call_args.args[5]["source_file"], "section_006.mp4")

    def test_uses_local_whisper_when_youtube_captions_are_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            job_dir = Path(directory)
            write_json(job_dir / "job.json", {"id": "test-job"})
            with (
                patch("clipper.cli.extract", return_value={
                    "id": "video-id", "title": "Source video", "uploader": "Creator",
                    "duration": 600,
                }),
                patch("clipper.cli.fetch_captions", return_value=None),
                patch("clipper.cli.fetch_audio", return_value="audio.m4a"),
                patch("clipper.cli.transcribe", return_value=_transcript()) as transcribe,
                patch("clipper.cli.select_moments", return_value=_plan()),
                patch("clipper.cli.fetch_section",
                      side_effect=lambda _url, _dir, _start, _end, _height, number:
                      str(job_dir / f"section_{number:03d}.mp4")),
                patch("clipper.cli.render_clip"),
            ):
                run_video(_args(), job_dir)

        transcribe.assert_called_once_with("audio.m4a", "small", None)


if __name__ == "__main__":
    unittest.main()
