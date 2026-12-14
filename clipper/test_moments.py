import os
import unittest
from unittest.mock import patch

import numpy as np

from clipper.moments import _clean, _fallback_title, select_moments


class TitleSuggestionTests(unittest.TestCase):
    source_title = "Kai Cenat's First Time Playing GTA 6!"

    def test_profanity_fallback_uses_clip_context(self):
        title = _fallback_title(
            "ass the fuck out of here come here bitch all right let me pick you up",
            source_title=self.source_title,
            creator="KaiCenatGaming",
        )

        self.assertEqual(title, "Kai Cenat's GTA 6: Rescue Mission Goes Wrong")

    def test_short_transcript_uses_source_context(self):
        title = _fallback_title("Jump.", source_title=self.source_title, creator="KaiCenatGaming")

        self.assertNotEqual(title, "Jump.")
        self.assertIn("GTA 6", title)

    def test_clean_model_title_is_preserved_and_profanity_is_replaced(self):
        segments = [{"start": 0.0, "end": 30.0, "text": "let me pick you up and take you and your friend"}]
        clips = _clean([{
            "start": 0.0, "end": 30.0,
            "title": "ass the fuck out of here bitch",
        }], segments, 20.0, 58.0, 1, [], self.source_title, "KaiCenatGaming")

        self.assertEqual(clips[0]["title"], "Kai Cenat's GTA 6: Rescue Mission Goes Wrong")
        self.assertEqual(len(clips[0]["title_variants"]), 2)

    def test_empty_gemini_shortlist_falls_back_to_loudness(self):
        segments = [{"start": 0.0, "end": 60.0, "text": "A useful story with a clear payoff."}]
        fallback = [{"start": 0.0, "end": 45.0, "title": "A useful story"}]
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "configured"}),
            patch("clipper.moments._ask_gemini", return_value={"shorts": [], "long": []}),
            patch("clipper.moments._loudness_pick", return_value=fallback) as loudness_pick,
        ):
            result = select_moments("video.mp4", {"segments": segments}, 1, 0)

        self.assertEqual(result["selector"], "gemini+loudness")
        self.assertEqual(result["shorts"], fallback)
        self.assertEqual(loudness_pick.call_args.args[2:6], (45.0, 20.0, 58.0, 1))

    def test_local_only_selection_does_not_call_gemini_when_configured(self):
        segments = [{"start": 0.0, "end": 60.0, "text": "A useful story with a clear payoff."}]
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "configured"}),
            patch("clipper.moments._ask_gemini") as ask_gemini,
            patch("clipper.moments._loudness_pick", return_value=[]),
        ):
            result = select_moments(
                "audio.m4a", {"segments": segments}, 1, 0, use_ai=False,
            )

        ask_gemini.assert_not_called()
        self.assertEqual(result["selector"], "loudness")

    def test_partial_gemini_shortlist_is_filled_to_five(self):
        segments = [{"start": 0.0, "end": 600.0, "text": "A complete story."}]
        selected = [{"start": index * 30.0, "end": index * 30.0 + 20.0} for index in range(3)]
        selected_before_fallback = [clip.copy() for clip in selected]
        fallback = [{"start": 100.0, "end": 120.0}, {"start": 130.0, "end": 150.0}]
        calls = []

        def pick(_path, _segments, _window, _low, _high, limit, _offset, _duration, avoid, *_args):
            calls.append((limit, list(avoid)))
            return fallback.copy()

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "configured"}),
            patch("clipper.moments._ask_gemini", return_value={"shorts": [], "long": []}),
            patch("clipper.moments._clean", side_effect=[selected, []]),
            patch("clipper.moments._loudness_pick", side_effect=pick),
        ):
            result = select_moments(
                "video.mp4", {"segments": segments}, 10, 0, minimum_shorts=5,
            )

        self.assertEqual(len(result["shorts"]), 5)
        self.assertEqual(result["selector"], "gemini+loudness")
        self.assertEqual(calls, [(2, selected_before_fallback)])

    def test_local_fallback_uses_shorter_windows_to_reach_minimum(self):
        segments = [{"start": 0.0, "end": 600.0, "text": "A complete story."}]
        initial = [{"start": index * 50.0, "end": index * 50.0 + 45.0} for index in range(3)]
        extra = [{"start": 200.0, "end": 220.0}, {"start": 230.0, "end": 250.0}]
        calls = []

        def pick(_path, _segments, window, low, high, limit, _offset, _duration, avoid, *_args):
            calls.append((window, low, high, limit, list(avoid or [])))
            return initial.copy() if limit == 10 else extra.copy() if limit == 2 else []

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("clipper.moments._loudness_pick", side_effect=pick),
        ):
            result = select_moments(
                "video.mp4", {"segments": segments}, 10, 0, minimum_shorts=5,
            )

        self.assertEqual(len(result["shorts"]), 5)
        self.assertEqual(calls[1], (20.0, 20.0, 58.0, 2, initial))

    def test_long_clip_requires_five_minutes_of_usable_source(self):
        long_clip = [{"start": 0.0, "end": 300.0}]
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("clipper.moments._loudness_pick",
                  side_effect=lambda *args: long_clip if args[5] == 1 else []),
        ):
            too_short = select_moments(
                "video.mp4", {"segments": [{"start": 0.0, "end": 299.0, "text": "Story."}]}, 0, 1,
            )
            enough = select_moments(
                "video.mp4", {"segments": [{"start": 0.0, "end": 300.0, "text": "Story."}]}, 0, 1,
            )

        self.assertEqual(too_short["long"], [])
        self.assertEqual(enough["long"], long_clip)

    def test_landscape_clip_is_capped_at_eight_minutes(self):
        segments = [{"start": 0.0, "end": 600.0, "text": "A complete story."}]
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "configured"}),
            patch("clipper.moments._ask_gemini", return_value={
                "shorts": [], "long": [{"start": 0.0, "end": 600.0, "title": "A complete story"}],
            }),
        ):
            result = select_moments("video.mp4", {"segments": segments}, 0, 1)

        duration = result["long"][0]["end"] - result["long"][0]["start"]
        self.assertGreaterEqual(duration, 300.0)
        self.assertLessEqual(duration, 480.0)

    def test_loudness_fallback_handles_video_shorter_than_default_window(self):
        segments = [{"start": 0.0, "end": 15.0, "text": "A complete short thought."}]
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("clipper.moments._loudness_per_second", return_value=np.ones(15)),
        ):
            result = select_moments("video.mp4", {"segments": segments}, 1, 0)

        self.assertEqual(len(result["shorts"]), 1)
        self.assertEqual(result["shorts"][0]["end"] - result["shorts"][0]["start"], 15.0)


if __name__ == "__main__":
    unittest.main()