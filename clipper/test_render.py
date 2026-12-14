import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clipper.render import HIGHLIGHT, render, write_captions


class CaptionRenderingTests(unittest.TestCase):
    def test_disabling_captions_keeps_hook_and_credit(self):
        words = [{"start": 0.0, "end": 1.0, "word": "spoken"}]
        with tempfile.TemporaryDirectory() as directory:
            captions = Path(directory) / "clip.ass"
            write_captions(captions, words, 0.0, 10.0, (1080, 1920), "HOOK", "CREATOR",
                           karaoke=True, captions=False)

            content = captions.read_text(encoding="utf-8")

        self.assertNotIn("SPOKEN", content)
        self.assertIn("HOOK", content)
        self.assertIn("CREATOR", content)

    def test_clean_caption_style_writes_words_without_karaoke_highlights(self):
        words = [{"start": 0.0, "end": 1.0, "word": "spoken"}]
        with tempfile.TemporaryDirectory() as directory:
            captions = Path(directory) / "clip.ass"
            write_captions(captions, words, 0.0, 10.0, (1080, 1920), "", "",
                           karaoke=False)

            content = captions.read_text(encoding="utf-8")

        self.assertIn("SPOKEN", content)
        self.assertNotIn(HIGHLIGHT, content)

    def test_render_uses_caption_file_when_captions_are_disabled(self):
        words = [{"start": 0.0, "end": 1.0, "word": "spoken"}]
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch("clipper.render._probe", return_value=(0.0, True)),
                patch("clipper.render.face_center_x", return_value=0.5),
                patch("clipper.render.subprocess.run") as ffmpeg,
            ):
                render("source.mp4", Path(directory), "short_01", 0.0, 10.0, words, True,
                       "hook", "credit", captions=False)

            content = (Path(directory) / "short_01.ass").read_text(encoding="utf-8")

        self.assertNotIn("SPOKEN", content)
        self.assertTrue(any("ass=short_01.ass" in part for part in ffmpeg.call_args.args[0]))


if __name__ == "__main__":
    unittest.main()
