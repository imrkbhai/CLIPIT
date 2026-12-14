"""Wrappers around the bundled instagram-agent-skill tools (MIT, library/igskill): humanizer, AI-tell
detector, hook scorer, caption lint and beat sheet. All run locally on text; nothing is uploaded."""
from __future__ import annotations

import importlib.util
from functools import lru_cache
from pathlib import Path
from types import ModuleType

from .personas import LIBRARY

IG_SKILLS = LIBRARY / "igskill" / "skills"


@lru_cache(maxsize=None)
def _module(relative: str) -> ModuleType:
    path = IG_SKILLS / relative
    spec = importlib.util.spec_from_file_location(f"agentbhai_ig_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


@lru_cache(maxsize=None)
def _lexicon() -> dict:
    return _module("ig-human/humanize.py").load_lexicon()


def humanize(text: str) -> tuple[str, dict]:
    """Strip invisible characters, typographic tells and stock 'AI' vocabulary."""
    cleaned, report = _module("ig-human/humanize.py").humanize(text, _lexicon())
    return cleaned.strip(), report


def ai_tell_score(text: str) -> tuple[float, str, dict]:
    """(overall 0-100 where higher reads more human, verdict, per-check results)."""
    results, overall, verdict = _module("ig-human/detect.py").run(text, _lexicon())[:3]
    return round(float(overall), 1), str(verdict), results


def hook_score(text: str) -> tuple[float, str, list]:
    """(overall 0-100, verdict, flags) for a spoken opening line."""
    _, overall, verdict, flags = _module("ig-reel/hookscore.py").run(text)
    return round(float(overall), 1), str(verdict), list(flags)


def lint_caption(text: str, keywords: list[str] | None = None) -> dict:
    return _module("ig-caption/caption.py").analyse(text, keywords=keywords or None)


def beat_sheet(script: str, target_seconds: float, wpm: float = 165) -> dict:
    return _module("ig-reel/beats.py").analyse(script, wpm, target_seconds)
