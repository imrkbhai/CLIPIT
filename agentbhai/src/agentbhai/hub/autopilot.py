"""Autopilot channel operator: picks topics from your content pillars and current trends, then produces
episodes up to the daily cadence. It never approves or publishes; every episode stops at the inbox."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime

from . import config, db, studio

STATE = "autopilot-state.json"


def _state_path():
    return studio.workspace() / ".agentbhai-hub" / STATE


def _load_state() -> dict:
    path = _state_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"next_pillar": 0, "days": {}}


def _save_state(state: dict) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _trending_titles(pillar: str) -> list[str]:
    from agentbhai.trends import research_trends

    report = research_trends(pillar)
    return [i.title for i in sorted(report.items, key=lambda i: -i.score)][:10]


def _used_topics() -> set[str]:
    return {(ep["topic"] or "").casefold() for ep in studio.list_episodes()}


def pick_topic(pillar: str, trends: Callable[[str], list[str]] = _trending_titles, router=None) -> str:
    try:
        titles = trends(pillar)
    except Exception as error:
        db.log("autopilot", f"trend research failed for '{pillar}': {error}")
        titles = []
    used = _used_topics()
    router = router if router is not None else studio.router()
    if router and titles:
        prompt = ("Suggest ONE specific, original short-video topic for this content pillar, inspired by (not "
                  "copying) the trending titles. Reply with the topic only, at most 12 words.\n\n"
                  f"Pillar: {pillar}\nTrending:\n" + "\n".join(f"- {t}" for t in titles) +
                  "\nAlready covered:\n" + "\n".join(f"- {t}" for t in sorted(used)[:30]))
        try:
            topic = router.complete([{"role": "user", "content": prompt}]).text.strip().strip('"').splitlines()[0]
            if topic and topic.casefold() not in used:
                return topic[:120]
        except Exception as error:
            db.log("autopilot", f"model topic pick failed: {error}")
    for title in titles:
        cleaned = re.sub(r"\s+", " ", title).strip()
        if cleaned and cleaned.casefold() not in used:
            return cleaned[:120]
    return f"{pillar} ({datetime.now():%b %d})"


def run_once(create: Callable[..., dict] = studio.create, **pick_kwargs) -> list[dict]:
    settings = config.load_settings()["autopilot"]
    pillars = [p for p in settings["pillars"] if p.strip()]
    if not settings["enabled"] or not pillars:
        return []
    state = _load_state()
    today = datetime.now().strftime("%Y-%m-%d")
    done = state["days"].get(today, 0)
    made = []
    while done < int(settings["videos_per_day"]):
        pillar = pillars[state["next_pillar"] % len(pillars)]
        state["next_pillar"] = (state["next_pillar"] + 1) % len(pillars)
        topic = pick_topic(pillar, **pick_kwargs)
        try:
            made.append(create(topic, fmt=settings["format"], duration=int(settings["duration"]),
                               platforms=[p for p in settings["platforms"] if p in ("youtube", "instagram", "facebook")],
                               notes=f"Autopilot pillar: {pillar}"))
        except Exception as error:
            db.log("autopilot", f"could not create '{topic}': {error}")
            break
        done += 1
        state["days"] = {today: done}
        _save_state(state)
    if made:
        db.log("autopilot", f"started {len(made)} episode(s)")
    return made
