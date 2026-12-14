import json
import os
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np

from clipper import clone, create


class FakeCapture:
    def __init__(self):
        self.frames = [
            np.full((72, 128, 3), (0, 0, 255), dtype=np.uint8),
            np.full((72, 128, 3), (0, 0, 255), dtype=np.uint8),
            np.full((72, 128, 3), (255, 0, 0), dtype=np.uint8),
            np.full((72, 128, 3), (255, 0, 0), dtype=np.uint8),
        ]
        self.frame_index = 0
        self.released = False

    def get(self, prop):
        return {
            clone.cv2.CAP_PROP_FPS: 2,
            clone.cv2.CAP_PROP_FRAME_COUNT: len(self.frames),
            clone.cv2.CAP_PROP_FRAME_WIDTH: 128,
            clone.cv2.CAP_PROP_FRAME_HEIGHT: 72,
        }.get(prop, 0)

    def set(self, _prop, value):
        self.frame_index = int(value)

    def read(self):
        if self.frame_index >= len(self.frames):
            return False, None
        return True, self.frames[self.frame_index]

    def release(self):
        self.released = True


class CloneStyleAnalysisTests(unittest.TestCase):
    def test_measures_reference_format_pacing_and_releases_video(self):
        capture = FakeCapture()
        with patch.object(clone.cv2, "VideoCapture", return_value=capture):
            profile = clone.analyze_visual_style("reference.mp4")

        self.assertEqual(profile["duration_s"], 2.0)
        self.assertEqual(profile["aspect"], "landscape")
        self.assertEqual(profile["estimated_shot_count"], 2)
        self.assertEqual(profile["average_color"], "#800080")
        self.assertEqual(profile["sampled_frames"], 4)
        self.assertTrue(capture.released)

    def test_rejects_video_with_unavailable_metadata(self):
        capture = FakeCapture()
        capture.get = lambda _prop: 0
        with patch.object(clone.cv2, "VideoCapture", return_value=capture):
            with self.assertRaisesRegex(RuntimeError, "dimensions or duration"):
                clone.analyze_visual_style("broken.mp4")

        self.assertTrue(capture.released)


class HookTestVariantTests(unittest.TestCase):
    def test_prompt_includes_user_adaptation_direction(self):
        prompt = clone._prompt(
            {"segments": [{"start": 0, "end": 1, "text": "A reference line."}]},
            10, "A new topic", "education", 2, {}, "full",
            "Replace the product with my app and keep the fast list format.",
        )

        self.assertIn("Replace the product with my app and keep the fast list format.", prompt)
        self.assertIn("Do not copy or closely paraphrase its dialogue", prompt)

    def test_prompt_requires_distinct_original_variants_without_template_values(self):
        prompt = clone._prompt(
            {"segments": [{"start": 0, "end": 1, "text": "A reference line."}]},
            10, "A new topic", "education", 3, {}, "full",
        )

        self.assertIn("different title, hook, story angle, and narration", prompt)
        self.assertIn("Do not copy or closely paraphrase its dialogue", prompt)
        self.assertNotIn('"title": "under 70 chars"', prompt)

    def test_rejects_placeholder_title_and_hook_values(self):
        result = {
            "blueprint": {"summary": "A useful format"},
            "variants": [{
                "title": "under 70 chars", "hook": "first line, under 15 words",
                "script": [{"narration": "A real original line."}],
            }],
        }

        with self.assertRaisesRegex(RuntimeError, "placeholder"):
            clone._validate_clone_result(result, 1)

    def test_rejects_identical_script_variants(self):
        result = {
            "blueprint": {"summary": "A useful format"},
            "variants": [
                {"title": "First angle", "hook": "Start with a question",
                 "script": [{"narration": "A fresh story with a useful idea."}]},
                {"title": "Second angle", "hook": "Start with a surprising fact",
                 "script": [{"narration": "A fresh story with a useful idea."}]},
            ],
        }

        with self.assertRaisesRegex(RuntimeError, "duplicate variants"):
            clone._validate_clone_result(result, 2)

    def test_accepts_distinct_variants_with_real_content(self):
        result = {
            "blueprint": {"summary": "A useful format"},
            "variants": [
                {"title": "A simpler morning routine", "hook": "Want a routine you can keep?",
                 "script": [{"narration": "Try one small change before breakfast."}]},
                {"title": "The habit that finally stuck", "hook": "Here is what changed for me",
                 "script": [{"narration": "I made the first step easy to repeat."}]},
            ],
        }

        self.assertIsNone(clone._validate_clone_result(result, 2))

    def test_expands_hook_candidates_with_the_same_body_and_cta(self):
        shared_script = [{
            "beat": "setup", "seconds": 5, "narration": "The common explanation.",
            "on_screen_text": "The fact", "visual": "A simple chart",
        }]
        result = {
            "shared_script": shared_script,
            "shared_cta": "Follow for more.",
            "variants": [
                {"title": "First", "hook": "A surprising question"},
                {"title": "Second", "hook": "A bold claim"},
            ],
        }

        normalized = clone._expand_hook_test_result(result)

        self.assertEqual(normalized["variants"][0]["script"][1:], shared_script)
        self.assertEqual(normalized["variants"][1]["script"][1:], shared_script)
        self.assertEqual(normalized["variants"][0]["cta"], normalized["variants"][1]["cta"])
        self.assertNotEqual(normalized["variants"][0]["script"][0]["narration"],
                            normalized["variants"][1]["script"][0]["narration"])

    def test_rejects_hook_variants_without_a_shared_body(self):
        with self.assertRaisesRegex(RuntimeError, "shared hook-test script body"):
            clone._expand_hook_test_result({"shared_script": [], "variants": []})


class LocalReferenceTests(unittest.TestCase):
    def test_local_reference_does_not_use_youtube_downloader(self):
        with tempfile.TemporaryDirectory() as directory:
            reference = Path(directory) / "reference.mp4"
            reference.touch()

            with patch.object(clone, "check_url", side_effect=AssertionError("URL validation was called")):
                result = clone._fetch_reference(str(reference), Path(directory))

        self.assertEqual(result["path"], str(reference.resolve()))
        self.assertEqual(result["title"], "reference")
        self.assertEqual(result["url"], "Uploaded: reference.mp4")


class ReferenceRenderProfileTests(unittest.TestCase):
    def test_builds_render_settings_from_reference_style(self):
        profile = create.reference_render_profile({
            "aspect": "landscape", "average_color": "#204060",
            "motion_level": "low", "edit_pace": "slow",
        })

        self.assertEqual(profile["format"], "long")
        self.assertEqual(profile["look"]["box"], "&H00604020")
        self.assertEqual(profile["average_color"], "#204060")
        self.assertAlmostEqual(profile["camera_strength"], 0.045)

    def test_uses_safe_defaults_for_incomplete_style_data(self):
        profile = create.reference_render_profile({})

        self.assertEqual(profile["format"], "short")
        self.assertEqual(profile["average_color"], "#808080")
        self.assertGreater(profile["camera_strength"], 0)


class LocalCloneModelTests(unittest.TestCase):
    def test_ollama_provider_uses_loopback_and_parses_json(self):
        expected = {"blueprint": {"summary": "A concise format"}, "variants": []}
        with (
            patch.dict(os.environ, {
                "CLIPPER_LLM_PROVIDER": "ollama",
                "CLIPPER_OLLAMA_MODEL": "qwen3:1.7b",
            }),
            patch("clipper.clone.requests.post") as post,
        ):
            post.return_value.json.return_value = {"response": json.dumps(expected)}

            result = clone._ask_model("Write a local clone blueprint.")

        self.assertEqual(result, expected)
        url, = post.call_args.args
        self.assertEqual(url, "http://127.0.0.1:11434/api/generate")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "qwen3:1.7b")
        self.assertEqual(post.call_args.kwargs["json"]["format"], "json")
        self.assertFalse(post.call_args.kwargs["json"]["stream"])

    def test_ollama_connection_error_is_actionable(self):
        with (
            patch.dict(os.environ, {
                "CLIPPER_LLM_PROVIDER": "ollama",
                "CLIPPER_OLLAMA_MODEL": "qwen3:1.7b",
            }),
            patch("clipper.clone.requests.post", side_effect=clone.requests.ConnectionError("refused")),
        ):
            with self.assertRaisesRegex(RuntimeError, "Start Ollama and pull the model"):
                clone._ask_model("Write a local clone blueprint.")


class FreeLLMAPIModelTests(unittest.TestCase):
    def test_freellmapi_uses_openai_chat_completions_and_parses_json(self):
        expected = {"blueprint": {"summary": "A routed clone"}, "variants": []}
        with (
            patch.dict(os.environ, {
                "CLIPPER_LLM_PROVIDER": "freellmapi",
                "CLIPPER_FREELLMAPI_BASE_URL": "http://127.0.0.1:3001/v1",
                "CLIPPER_FREELLMAPI_API_KEY": "test-unified-key",
                "CLIPPER_FREELLMAPI_MODEL": "auto",
            }),
            patch("clipper.clone.requests.post") as post,
        ):
            post.return_value.json.return_value = {
                "choices": [{"message": {"content": json.dumps(expected)}}]
            }

            result = clone._ask_model("Write a clone blueprint.")

        self.assertEqual(result, expected)
        url, = post.call_args.args
        self.assertEqual(url, "http://127.0.0.1:3001/v1/chat/completions")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-unified-key")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "auto")
        self.assertEqual(post.call_args.kwargs["json"]["response_format"], {"type": "json_object"})

    def test_freellmapi_connection_error_does_not_expose_key(self):
        secret = "test-unified-key"
        with (
            patch.dict(os.environ, {
                "CLIPPER_LLM_PROVIDER": "freellmapi",
                "CLIPPER_FREELLMAPI_API_KEY": secret,
            }),
            patch(
                "clipper.clone.requests.post",
                side_effect=clone.requests.ConnectionError(f"request failed with {secret}"),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "FreeLLMAPI request failed") as raised:
                clone._ask_model("Write a clone blueprint.")

        self.assertNotIn(secret, str(raised.exception))


class LocalVoiceTests(unittest.TestCase):
    def test_local_voice_skips_edge_tts(self):
        scenes = [{"narration": "A new and original line."}]
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch("clipper.create._offline") as offline,
                patch("clipper.create.asyncio.run") as edge,
                patch("clipper.create.subprocess.run"),
                patch("clipper.create._duration", return_value=1.0),
            ):
                engine = create.make_voice(scenes, Path(directory), "offline")

        self.assertEqual(engine, "offline")
        offline.assert_called_once()
        edge.assert_not_called()
        self.assertEqual(scenes[0]["duration"], 1.0)


if __name__ == "__main__":
    unittest.main()