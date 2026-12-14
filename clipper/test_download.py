import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from yt_dlp.downloader import external as ydl_external

from clipper.download import (
    SECTION_DOWNLOAD_TIMEOUT_SECONDS,
    _TimedSectionPopen,
    fetch,
    fetch_audio,
    fetch_captions,
    fetch_section,
    parse_captions,
)


class DownloadTests(unittest.TestCase):
    @patch("clipper.download.YoutubeDL")
    def test_fetch_respects_maximum_source_height(self, youtube_dl):
        downloader = Mock()
        downloader.extract_info.return_value = {
            "requested_downloads": [{"filepath": "source.mp4"}],
            "id": "video-id",
            "title": "Video title",
        }
        youtube_dl.return_value.__enter__.return_value = downloader

        with tempfile.TemporaryDirectory() as directory:
            result = fetch("https://example.com/video", Path(directory), max_height=720)

        options = youtube_dl.call_args.args[0]
        self.assertEqual(options["format"], "bv*[height<=720]+ba/b[height<=720]/b")
        self.assertEqual(result["path"], "source.mp4")

    @patch("clipper.download.YoutubeDL")
    def test_fetch_rejects_unreasonable_maximum_source_height(self, youtube_dl):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "between 144 and 4320"):
                fetch("https://example.com/video", Path(directory), max_height=10000)

        youtube_dl.assert_not_called()

    @patch("clipper.download.YoutubeDL")
    def test_audio_download_requests_audio_only(self, youtube_dl):
        downloader = Mock()
        downloader.extract_info.return_value = {"filepath": "audio.webm"}
        youtube_dl.return_value.__enter__.return_value = downloader

        with tempfile.TemporaryDirectory() as directory:
            path = fetch_audio("https://example.com/video", Path(directory))

        self.assertEqual(path, "audio.webm")
        self.assertEqual(youtube_dl.call_args.args[0]["format"], "bestaudio/best")

    @patch("clipper.download.YoutubeDL")
    def test_section_download_requests_only_the_selected_range(self, youtube_dl):
        downloader = Mock()

        def extract_info(*args, **kwargs):
            self.assertIs(ydl_external.Popen, _TimedSectionPopen)
            return {"filepath": "section_001.mp4"}

        downloader.extract_info.side_effect = extract_info
        youtube_dl.return_value.__enter__.return_value = downloader
        original_popen = ydl_external.Popen

        with tempfile.TemporaryDirectory() as directory:
            path = fetch_section("https://example.com/video", Path(directory), 12.5, 42, 720)

        self.assertIs(ydl_external.Popen, original_popen)
        options = youtube_dl.call_args.args[0]
        self.assertEqual(path, "section_001.mp4")
        self.assertEqual(options["format"], "bv*[height<=720]+ba/b[height<=720]/b")
        self.assertEqual(list(options["download_ranges"]({"duration": 100}, downloader)), [
            {"start_time": 12.5, "end_time": 42},
        ])
        self.assertTrue(options["force_keyframes_at_cuts"])
        self.assertEqual(options["socket_timeout"], 60)
        self.assertEqual(options["external_downloader_args"]["ffmpeg_i"], [
            "-rw_timeout", "60000000",
        ])

    def test_section_download_uses_a_hard_ffmpeg_timeout(self):
        downloader = object.__new__(_TimedSectionPopen)

        with patch(
            "clipper.download.Popen.wait",
            autospec=True,
            side_effect=subprocess.TimeoutExpired("ffmpeg", SECTION_DOWNLOAD_TIMEOUT_SECONDS),
        ) as run:
            with patch.object(_TimedSectionPopen, "kill") as kill:
                with self.assertRaisesRegex(TimeoutError, "selected-section download limit"):
                    downloader.wait()

        run.assert_called_once_with(downloader, timeout=SECTION_DOWNLOAD_TIMEOUT_SECONDS)
        kill.assert_called_once_with(timeout=None)

    def test_json3_captions_produce_segments_and_timed_words(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "captions.json3"
            path.write_text(json.dumps({"events": [{
                "tStartMs": 1000,
                "dDurationMs": 2000,
                "segs": [
                    {"utf8": "Hello", "tOffsetMs": 0},
                    {"utf8": " world!", "tOffsetMs": 800},
                ],
            }]}), encoding="utf-8")

            transcript = parse_captions(path, "en")

        self.assertEqual(transcript["segments"], [{
            "start": 1.0, "end": 3.0, "text": "Hello world!",
        }])
        self.assertEqual([word["word"] for word in transcript["words"]], ["Hello", "world!"])
        self.assertEqual(transcript["words"][0]["start"], 1.0)
        self.assertEqual(transcript["words"][1]["start"], 1.8)

    def test_webvtt_captions_produce_timed_words(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "captions.vtt"
            path.write_text(
                "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nA useful caption\n",
                encoding="utf-8",
            )

            transcript = parse_captions(path, "en")

        self.assertEqual(transcript["segments"][0]["start"], 1.0)
        self.assertEqual(transcript["segments"][0]["end"], 3.0)
        self.assertEqual([word["word"] for word in transcript["words"]], ["A", "useful", "caption"])

    @patch("clipper.download.YoutubeDL")
    def test_caption_download_uses_available_automatic_captions(self, youtube_dl):
        downloader = Mock()
        youtube_dl.return_value.__enter__.return_value = downloader

        with tempfile.TemporaryDirectory() as directory:
            caption_file = Path(directory) / "captions.en.vtt"

            def save_caption(*_args, **_kwargs):
                caption_file.write_text(
                    "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nA useful caption\n",
                    encoding="utf-8",
                )
                return {}

            downloader.extract_info.side_effect = save_caption
            transcript = fetch_captions(
                "https://example.com/video",
                Path(directory),
                {"automatic_captions": {"en": [{"ext": "vtt"}]}},
            )

        options = youtube_dl.call_args.args[0]
        self.assertTrue(options["skip_download"])
        self.assertTrue(options["writeautomaticsub"])
        self.assertEqual(options["subtitleslangs"], ["en"])
        self.assertEqual(transcript["segments"][0]["text"], "A useful caption")


if __name__ == "__main__":
    unittest.main()
