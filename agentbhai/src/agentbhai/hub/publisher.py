"""Approval-gated, idempotent publishing queue for studio episodes.

Every publish re-checks that the episode's 07_approval stage says `pass`; nothing unapproved is ever sent.
Uploads go through CLIPIT's official-API publishers (YouTube, Instagram, Facebook, X, TikTok).
"""
from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, db, studio

PLATFORMS = ("youtube", "instagram", "facebook", "x", "tiktok")
BRIDGE = Path(__file__).resolve().parent / "clipit_publish.py"


class PublishError(Exception):
    pass


def metadata_for(platform: str, seo: dict, topic: str) -> tuple[str, str]:
    """Title and caption for one platform from the episode's seo.json."""
    yt = seo.get("youtube") or {}
    ig = seo.get("instagram") or {}
    fb = seo.get("facebook") or {}
    if platform == "youtube":
        return (yt.get("title") or topic)[:100], yt.get("description", "")
    if platform == "instagram":
        tags = " ".join(f"#{t.lstrip('#')}" for t in (ig.get("hashtags") or [])[:5])
        return yt.get("title") or topic, f"{ig.get('caption', '')}\n\n{tags}".strip()
    if platform == "facebook":
        return yt.get("title") or topic, fb.get("caption") or ig.get("caption", "")
    if platform == "x":
        text = ig.get("caption") or yt.get("title") or topic
        return yt.get("title") or topic, text[:270]
    if platform == "tiktok":
        tags = " ".join(f"#{t.lstrip('#')}" for t in (ig.get("hashtags") or [])[:5])
        return yt.get("title") or topic, f"{ig.get('caption') or yt.get('title') or topic} {tags}".strip()[:2200]
    raise PublishError(f"unsupported platform: {platform}")


def bridge_publish(request: dict) -> dict:
    python = config.clipit_python()
    if not python.is_file():
        raise PublishError(f"CLIPIT environment not found at {python}; run setup.ps1 or set AGENTBHAI_HUB_CLIPIT_PYTHON")
    proc = subprocess.run([str(python), str(BRIDGE)], input=json.dumps(request), capture_output=True,
                          text=True, timeout=60 * 30)
    lines = [l for l in proc.stdout.strip().splitlines() if l.startswith("{")]
    if not lines:
        raise PublishError((proc.stderr or proc.stdout or "publisher produced no output").strip()[-800:])
    reply = json.loads(lines[-1])
    if not reply.get("ok"):
        raise PublishError(reply.get("error", "publish failed"))
    return reply["result"]


Publisher = Callable[[dict], dict]
_publisher: Publisher = bridge_publish


def set_publisher(fn: Publisher) -> None:
    """Swap the uploader (tests, dry runs)."""
    global _publisher
    _publisher = fn


def _parse_time(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.astimezone()


def next_slot(after: datetime | None = None) -> datetime:
    """Next configured daily slot (local time), InstaPilot-style."""
    slots = config.load_settings()["publishing"]["slots"] or ["18:00"]
    now = (after or datetime.now().astimezone())
    candidates = []
    for day in range(0, 3):
        for slot in slots:
            hour, minute = (int(x) for x in slot.split(":"))
            at = (now + timedelta(days=day)).replace(hour=hour, minute=minute, second=0, microsecond=0)
            if at > now:
                candidates.append(at)
    return min(candidates)


def schedule(slug: str, platforms: list[str], at: str | None = None, use_next_slot: bool = False) -> list[dict]:
    if not studio.is_approved(slug):
        raise PublishError("Episode is not approved. Approve it in the inbox first.")
    if not studio.video_path(slug).is_file():
        raise PublishError("Episode has no rendered video.")
    unknown = set(platforms) - set(PLATFORMS)
    if unknown or not platforms:
        raise PublishError(f"Choose platforms from: {', '.join(PLATFORMS)}")
    when = next_slot() if use_next_slot else _parse_time(at)
    seo = studio.seo(slug)
    topic = studio.get_episode(slug)["topic"]
    created = []
    with db.connect() as conn:
        for platform in platforms:
            existing = conn.execute("SELECT * FROM publications WHERE episode=? AND platform=?",
                                    (slug, platform)).fetchone()
            if existing and existing["status"] in ("published", "publishing"):
                continue
            title, _ = metadata_for(platform, seo, topic)
            if existing:
                conn.execute("UPDATE publications SET status='scheduled', scheduled_at=?, error=NULL, title=? "
                             "WHERE id=?", (when.astimezone(timezone.utc).isoformat(), title, existing["id"]))
            else:
                conn.execute("INSERT INTO publications (episode, platform, status, scheduled_at, title, created_at) "
                             "VALUES (?, ?, 'scheduled', ?, ?, ?)",
                             (slug, platform, when.astimezone(timezone.utc).isoformat(), title, db.now()))
            created.append({"episode": slug, "platform": platform, "scheduled_at": when.isoformat()})
    db.log("publish", f"scheduled {slug} for {', '.join(p['platform'] for p in created) or 'nothing new'}")
    return created


def cancel(publication_id: int) -> None:
    with db.connect() as conn:
        row = conn.execute("SELECT status FROM publications WHERE id=?", (publication_id,)).fetchone()
        if not row:
            raise PublishError("unknown publication")
        if row["status"] != "scheduled" and row["status"] != "failed":
            raise PublishError(f"cannot cancel a {row['status']} publication")
        conn.execute("UPDATE publications SET status='cancelled' WHERE id=?", (publication_id,))


def publish_one(publication: dict) -> dict:
    slug, platform = publication["episode"], publication["platform"]
    with db.connect() as conn:
        claimed = conn.execute("UPDATE publications SET status='publishing' WHERE id=? AND status='scheduled'",
                               (publication["id"],)).rowcount
    if not claimed:
        return {"id": publication["id"], "skipped": True}
    try:
        if not studio.is_approved(slug):
            raise PublishError("approval was withdrawn or metadata changed after approval")
        title, caption = metadata_for(platform, studio.seo(slug), studio.get_episode(slug)["topic"])
        privacy = config.load_settings()["publishing"]["youtube_privacy"]
        result = _publisher({"platform": platform, "video": str(studio.video_path(slug)), "title": title,
                             "caption": caption, "privacy": privacy, "scheduled_at": None})
        db.execute("UPDATE publications SET status='published', published_at=?, remote_id=?, url=?, error=NULL "
                   "WHERE id=?", (db.now(), str(result.get("id", "")), result.get("url", ""), publication["id"]))
        db.log("publish", f"published {slug} to {platform}: {result.get('url', '')}")
        return {"id": publication["id"], "ok": True, **result}
    except Exception as error:
        db.execute("UPDATE publications SET status='failed', error=? WHERE id=?", (str(error)[:1000], publication["id"]))
        db.log("publish", f"failed {slug} to {platform}: {error}")
        return {"id": publication["id"], "ok": False, "error": str(error)}


def run_due(now: datetime | None = None) -> list[dict]:
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    due = db.rows("SELECT * FROM publications WHERE status='scheduled' AND scheduled_at<=? ORDER BY scheduled_at",
                  (moment,))
    return [publish_one(p) for p in due]


def list_publications() -> list[dict]:
    return db.rows("SELECT * FROM publications ORDER BY scheduled_at DESC")
