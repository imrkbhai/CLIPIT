from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

from .providers import ProviderError
from .router import Completion

LESSONS_FILE = "LESSONS.md"
_HEADER = "# Lessons\n\nLearned from agent and loop runs. Relevant lines are added to future prompts.\n\n"


class Completer(Protocol):
    def complete(self, messages: list[dict[str, str]]) -> Completion: ...


def add_lessons(root: Path, run_id: str, lessons: list[str]) -> int:
    path = root / LESSONS_FILE
    existing = path.read_text(encoding="utf-8") if path.is_file() else _HEADER
    known = {line.split("] ", 1)[-1].casefold() for line in existing.splitlines() if line.startswith("- [")}
    fresh = [" ".join(l.split()) for l in lessons if l.strip() and " ".join(l.split()).casefold() not in known]
    if fresh:
        if not existing.endswith("\n"):
            existing += "\n"
        path.write_text(existing + "".join(f"- [{run_id}] {l}\n" for l in fresh), encoding="utf-8")
    return len(fresh)


def all_lessons(root: Path) -> list[str]:
    path = root / LESSONS_FILE
    if not path.is_file():
        return []
    return [line[2:] for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("- [")]


def relevant_lessons(root: Path, query: str, limit: int = 5) -> list[str]:
    terms = {t for t in re.findall(r"\w+", query.casefold()) if len(t) > 2}
    scored = []
    for index, lesson in enumerate(all_lessons(root)):
        words = set(re.findall(r"\w+", lesson.split("] ", 1)[-1].casefold()))
        score = len(terms & words)
        if score:
            scored.append((-score, -index, lesson))
    return [lesson for *_, lesson in sorted(scored)[:limit]]


def extract_lessons(router: Completer, goal: str, transcript: str, outcome: str) -> list[str]:
    """Ask the model for reusable lessons; learning is best-effort and never fails a run."""
    messages = [
        {"role": "system", "content": "You distill reusable engineering lessons from agent runs."},
        {"role": "user", "content": (
            f"Goal: {goal}\nOutcome: {outcome}\n\nRun transcript:\n{transcript[-6000:]}\n\n"
            "Write up to 3 short, specific lessons that would help a future run on a similar goal "
            "succeed faster (what worked, what failed and why). One per line, each starting with '- '. "
            "If nothing reusable was learned, reply with '- none'."
        )},
    ]
    try:
        text = router.complete(messages).text
    except ProviderError:
        return []
    lines = [line.strip() for line in text.splitlines()]
    lessons = [line[2:].strip() for line in lines if line.startswith("- ")]
    return [l for l in lessons if l and l.casefold() != "none"][:3]
