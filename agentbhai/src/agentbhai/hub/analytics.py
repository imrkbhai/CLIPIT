"""Collect 24-hour and 7-day performance snapshots for published episodes.

Missing data is stored as NULL and shown as unavailable, never as zero (Agenttube's outcome rule).
"""
from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import httpx

from . import config, db

SPANS = {"24h": timedelta(hours=24), "7d": timedelta(days=7)}
FIELDS = ("views", "likes", "comments", "shares", "saves", "watch_minutes")


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def youtube_stats(video_id: str, client: httpx.Client) -> dict:
    key = os.environ.get("YOUTUBE_API_KEY", "")
    if not key:
        raise RuntimeError("Set YOUTUBE_API_KEY (YouTube Data API v3) to collect YouTube metrics")
    response = client.get("https://www.googleapis.com/youtube/v3/videos",
                          params={"part": "statistics", "id": video_id, "key": key})
    response.raise_for_status()
    items = response.json().get("items") or []
    if not items:
        raise RuntimeError(f"YouTube returned no statistics for {video_id}")
    stats = items[0].get("statistics", {})
    return {"views": _int(stats.get("viewCount")), "likes": _int(stats.get("likeCount")),
            "comments": _int(stats.get("commentCount"))}


def _instagram_token() -> str:
    token = os.environ.get("AGENTBHAI_HUB_INSTAGRAM_TOKEN", "")
    if token:
        return token
    stored = config.CLIPIT_DIR / "data" / "clips" / ".publishing" / "instagram-token.json"
    if stored.is_file():
        return json.loads(stored.read_text(encoding="utf-8")).get("access_token", "")
    return os.environ.get("CLIPPER_META_ACCESS_TOKEN", "")


def instagram_stats(media_id: str, client: httpx.Client) -> dict:
    token = _instagram_token()
    if not token:
        raise RuntimeError("Connect Instagram in CLIPIT or set AGENTBHAI_HUB_INSTAGRAM_TOKEN to collect Instagram metrics")
    version = os.environ.get("CLIPPER_META_GRAPH_VERSION", "v27.0")
    response = client.get(f"https://graph.facebook.com/{version}/{media_id}/insights",
                          params={"metric": "views,likes,comments,shares,saved"},
                          headers={"Authorization": f"Bearer {token}"})
    response.raise_for_status()
    values = {}
    for item in response.json().get("data", []):
        series = item.get("values") or [{}]
        values[item.get("name")] = item.get("total_value", {}).get("value", series[0].get("value"))
    return {"views": _int(values.get("views")), "likes": _int(values.get("likes")),
            "comments": _int(values.get("comments")), "shares": _int(values.get("shares")),
            "saves": _int(values.get("saved"))}


Collector = Callable[[str, httpx.Client], dict]
COLLECTORS: dict[str, Collector] = {"youtube": youtube_stats, "instagram": instagram_stats}


def due_snapshots(now: datetime | None = None) -> list[tuple[dict, str]]:
    moment = now or datetime.now(timezone.utc)
    published = db.rows("SELECT * FROM publications WHERE status='published' AND remote_id IS NOT NULL "
                        "AND remote_id != ''")
    taken = {(r["publication_id"], r["span"]) for r in db.rows("SELECT publication_id, span FROM metrics")}
    due = []
    for pub in published:
        if pub["platform"] not in COLLECTORS:
            continue
        at = datetime.fromisoformat(pub["published_at"])
        for span, delta in SPANS.items():
            if (pub["id"], span) not in taken and moment >= at + delta:
                due.append((pub, span))
    return due


def collect(now: datetime | None = None, client: httpx.Client | None = None) -> list[dict]:
    own = client is None
    client = client or httpx.Client(timeout=30)
    results = []
    try:
        for pub, span in due_snapshots(now):
            try:
                stats = COLLECTORS[pub["platform"]](pub["remote_id"], client)
            except Exception as error:
                db.log("analytics", f"{pub['episode']} {pub['platform']} {span}: {error}")
                results.append({"publication": pub["id"], "span": span, "error": str(error)})
                continue
            db.execute(
                "INSERT OR REPLACE INTO metrics (publication_id, span, views, likes, comments, shares, saves, "
                "watch_minutes, collected_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (pub["id"], span, *(stats.get(f) for f in FIELDS), db.now()))
            results.append({"publication": pub["id"], "span": span, **stats})
            db.log("analytics", f"{pub['episode']} {pub['platform']} {span}: views={stats.get('views')}")
    finally:
        if own:
            client.close()
    return results


def performance() -> list[dict]:
    return db.rows(
        "SELECT p.id AS publication_id, p.episode, p.platform, p.title, p.url, p.published_at, m.span, "
        "m.views, m.likes, m.comments, m.shares, m.saves, m.watch_minutes, m.collected_at "
        "FROM metrics m JOIN publications p ON p.id = m.publication_id ORDER BY m.collected_at DESC")
