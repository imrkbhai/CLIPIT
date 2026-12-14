import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dotenv import dotenv_values

from clipper import dashboard, transcribe


class TranscriptionBackendTests(unittest.TestCase):
    def test_openai_whisper_output_is_normalized_with_source_offsets(self):
        model = Mock()
        model.transcribe.return_value = {
            "language": "en",
            "segments": [{
                "start": 0.1,
                "end": 1.4,
                "text": " Hello there ",
                "words": [
                    {"start": 0.1, "end": 0.5, "word": " Hello"},
                    {"start": 0.6, "end": 1.4, "word": " there! "},
                ],
            }],
        }
        with (
            patch.dict(os.environ, {
                "CLIPPER_TRANSCRIPTION_BACKEND": "openai-whisper",
                "CLIPPER_TRANSCRIPTION_MODEL": "base",
            }),
            patch("clipper.transcribe._model", return_value=model) as load_model,
            patch("clipper.transcribe._load_audio", return_value=object()) as load_audio,
        ):
            result = transcribe.transcribe("source.wav", language="en", start=10)

        load_model.assert_called_once_with("base", "openai-whisper")
        load_audio.assert_called_once_with("source.wav", 10, None)
        model.transcribe.assert_called_once_with(
            load_audio.return_value, word_timestamps=True, language="en", fp16=False, verbose=False,
        )
        self.assertEqual(result, {
            "language": "en",
            "segments": [{"start": 10.1, "end": 11.4, "text": "Hello there"}],
            "words": [
                {"start": 10.1, "end": 10.5, "word": "Hello"},
                {"start": 10.6, "end": 11.4, "word": "there!"},
            ],
        })

    def test_faster_whisper_remains_a_supported_backend(self):
        model = Mock()
        model.transcribe.return_value = (
            [SimpleNamespace(
                start=0.25,
                end=1.5,
                text=" A test ",
                words=[SimpleNamespace(start=0.25, end=0.7, word=" A")],
            )],
            SimpleNamespace(language="en"),
        )
        with (
            patch.dict(os.environ, {"CLIPPER_TRANSCRIPTION_BACKEND": "faster-whisper"}),
            patch("clipper.transcribe._model", return_value=model),
            patch("clipper.transcribe._load_audio", return_value=object()),
        ):
            result = transcribe.transcribe("source.wav", start=2)

        self.assertEqual(result, {
            "language": "en",
            "segments": [{"start": 2.25, "end": 3.5, "text": "A test"}],
            "words": [{"start": 2.25, "end": 2.7, "word": "A"}],
        })


class WhisperSettingsTests(unittest.TestCase):
    def test_settings_are_saved_to_env_and_process_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(dashboard, "ROOT", Path(directory)),
                patch.dict(os.environ, {}, clear=False),
            ):
                status = dashboard.save_whisper_settings({
                    "backend": "openai-whisper",
                    "model": "base.en",
                })
                saved = dotenv_values(Path(directory) / ".env")

        self.assertEqual(status["backend"], "openai-whisper")
        self.assertEqual(status["model"], "base.en")
        self.assertEqual(saved["CLIPPER_TRANSCRIPTION_BACKEND"], "openai-whisper")
        self.assertEqual(saved["CLIPPER_TRANSCRIPTION_MODEL"], "base.en")

    def test_rejects_unknown_backend_without_saving(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(dashboard, "ROOT", Path(directory)):
                with self.assertRaisesRegex(dashboard.BadRequest, "backend"):
                    dashboard.save_whisper_settings({"backend": "remote-api", "model": "small"})

            self.assertFalse((Path(directory) / ".env").exists())


if __name__ == "__main__":
    unittest.main()
