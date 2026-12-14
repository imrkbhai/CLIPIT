"""Local speech-to-text with word timestamps (audio never leaves this machine)."""
import importlib.util
import os
import subprocess
from typing import Any

import numpy as np

DEFAULT_BACKEND = "faster-whisper"
DEFAULT_MODEL = "small"
BACKENDS = ("openai-whisper", "faster-whisper")
MODELS = ("tiny", "tiny.en", "base", "base.en", "small", "small.en",
          "medium", "medium.en", "large", "turbo")
REPOSITORY_URL = "https://github.com/openai/whisper"
_models: dict[tuple[str, str], Any] = {}


def transcription_settings() -> dict[str, str]:
    return {
        "backend": os.getenv("CLIPPER_TRANSCRIPTION_BACKEND", DEFAULT_BACKEND).strip().lower(),
        "model": os.getenv("CLIPPER_TRANSCRIPTION_MODEL", DEFAULT_MODEL).strip(),
    }


def backend_available(backend: str) -> bool:
    module = {"openai-whisper": "whisper", "faster-whisper": "faster_whisper"}.get(backend)
    if module is None:
        return False
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def status() -> dict[str, str | bool]:
    settings = transcription_settings()
    return {
        **settings,
        "available": backend_available(settings["backend"]),
        "repository_url": REPOSITORY_URL,
    }


def _model(size: str, backend: str) -> Any:
    # Loading takes seconds; live jobs transcribe every few minutes, so keep it.
    key = (backend, size)
    if key not in _models:
        if backend == "openai-whisper":
            if not backend_available(backend):
                raise RuntimeError(
                    "OpenAI Whisper is not installed in this Python environment. "
                    "It is optional (it pulls in PyTorch, about 700 MB): install it with "
                    "`pip install openai-whisper`, or select faster-whisper."
                )
            import whisper

            _models[key] = whisper.load_model(size, device="cpu")
        elif backend == "faster-whisper":
            from faster_whisper import WhisperModel

            model_name = "large-v3-turbo" if size == "turbo" else size
            _models[key] = WhisperModel(model_name, device="cpu", compute_type="int8")
        else:
            raise ValueError(f"Unsupported transcription backend: {backend}")
    return _models[key]


def _load_audio(path: str, start: float | None = None, duration: float | None = None) -> np.ndarray:
    command = ["ffmpeg", "-v", "error"]
    if start:
        command += ["-ss", f"{start:.2f}"]
    command += ["-i", path]
    if duration:
        command += ["-t", f"{duration:.2f}"]
    command += ["-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
    raw = subprocess.run(command, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(path: str, model_size: str | None = None, language: str | None = None,
               start: float | None = None, duration: float | None = None) -> dict:
    """Transcribe a file (or a time range of it). Returned times are positions in the file."""
    offset = start or 0.0
    settings = transcription_settings()
    model_size = model_size or settings["model"]
    backend = settings["backend"]
    model = _model(model_size, backend)
    audio = _load_audio(path, start, duration)

    if backend == "openai-whisper":
        result = model.transcribe(
            audio, word_timestamps=True, language=language, fp16=False, verbose=False,
        )
        language = result["language"]
        result_segments, words = [], []
        for segment in result["segments"]:
            result_segments.append({
                "start": round(segment["start"] + offset, 2),
                "end": round(segment["end"] + offset, 2),
                "text": segment["text"].strip(),
            })
            for word in segment.get("words", []):
                words.append({
                    "start": round(word["start"] + offset, 2),
                    "end": round(word["end"] + offset, 2),
                    "word": word["word"].strip(),
                })
        return {"language": language, "segments": result_segments, "words": words}

    # model_size may also be a local folder, for networks that block model downloads.
    segments, info = model.transcribe(
        audio, word_timestamps=True, vad_filter=True, language=language
    )

    result_segments, words = [], []
    for segment in segments:
        result_segments.append({
            "start": round(segment.start + offset, 2),
            "end": round(segment.end + offset, 2),
            "text": segment.text.strip(),
        })
        for word in segment.words or []:
            words.append({
                "start": round(word.start + offset, 2),
                "end": round(word.end + offset, 2),
                "word": word.word.strip(),
            })

    return {"language": info.language, "segments": result_segments, "words": words}
