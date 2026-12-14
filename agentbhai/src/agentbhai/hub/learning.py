"""Learning loop: compare each video with the channel's own history and propose lessons for approval.

Approved lessons are written to the workspace LESSONS.md, which every research, script and SEO stage
reads, so the next episodes change. Nothing is learned without your approval.
"""
from __future__ import annotations

import json
import statistics

from . import config, db, studio


def _hook(slug: str) -> str:
    try:
        path = studio.workspace() / "studio" / slug / "02_script" / "script.json"
        return json.loads(path.read_text(encoding="utf-8")).get("hook", "") if path.is_file() else ""
    except (OSError, ValueError):
        return ""


def _kpi_value(row: dict, kpi: str) -> float | None:
    if kpi == "engagement":
        parts = [row.get(k) for k in ("likes", "comments", "shares", "saves")]
        known = [p for p in parts if p is not None]
        return float(sum(known)) if known else None
    value = row.get(kpi)
    return float(value) if value is not None else None


def evaluate() -> list[dict]:
    """Score every snapshot against the median of the other videos on the same platform and span."""
    settings = config.load_settings()["learning"]
    kpi = settings["kpi"]
    rows = db.rows("SELECT p.id, p.episode, p.platform, p.title, m.span, m.views, m.likes, m.comments, m.shares, "
                   "m.saves FROM metrics m JOIN publications p ON p.id = m.publication_id")
    scored = []
    for row in rows:
        value = _kpi_value(row, kpi)
        peers = [_kpi_value(r, kpi) for r in rows
                 if r["platform"] == row["platform"] and r["span"] == row["span"] and r["id"] != row["id"]]
        peers = [p for p in peers if p is not None]
        if value is None or len(peers) < settings["min_history"]:
            scored.append({**row, "kpi": kpi, "value": value, "ratio": None, "verdict": "insufficient history"})
            continue
        median = statistics.median(peers) or 1.0
        ratio = round(value / median, 2)
        verdict = ("winner" if ratio >= settings["winner_ratio"]
                   else "underperformer" if ratio <= settings["loser_ratio"] else "typical")
        scored.append({**row, "kpi": kpi, "value": value, "median": median, "ratio": ratio, "verdict": verdict})
    return scored


def _lesson_for(item: dict) -> str | None:
    hook = _hook(item["episode"])
    hook_part = f' Hook: "{hook}".' if hook else ""
    if item["verdict"] == "winner":
        return (f'On {item["platform"]}, "{item["title"]}" reached {item["ratio"]}x the channel median '
                f'{item["kpi"]} after {item["span"]}.{hook_part} Reuse this topic angle and hook style.')
    if item["verdict"] == "underperformer":
        return (f'On {item["platform"]}, "{item["title"]}" reached only {item["ratio"]}x the channel median '
                f'{item["kpi"]} after {item["span"]}.{hook_part} Avoid repeating this angle or hook style.')
    return None


def propose() -> list[dict]:
    created = []
    for item in evaluate():
        text = _lesson_for(item)
        if not text:
            continue
        evidence = json.dumps({k: item.get(k) for k in ("episode", "platform", "span", "kpi", "value", "median",
                                                         "ratio", "verdict")})
        with db.connect() as conn:
            cur = conn.execute("INSERT OR IGNORE INTO proposed_lessons (text, evidence, created_at) VALUES (?, ?, ?)",
                               (text, evidence, db.now()))
            if cur.rowcount:
                created.append({"id": cur.lastrowid, "text": text})
    if created:
        db.log("learning", f"proposed {len(created)} lesson(s)")
    return created


def list_proposals(status: str | None = None) -> list[dict]:
    if status:
        return db.rows("SELECT * FROM proposed_lessons WHERE status=? ORDER BY id DESC", (status,))
    return db.rows("SELECT * FROM proposed_lessons ORDER BY id DESC")


def decide(lesson_id: int, approve: bool) -> dict:
    from agentbhai.lessons import add_lessons

    found = db.rows("SELECT * FROM proposed_lessons WHERE id=?", (lesson_id,))
    if not found:
        raise KeyError("unknown lesson")
    lesson = found[0]
    if lesson["status"] != "pending":
        raise ValueError(f"lesson already {lesson['status']}")
    status = "approved" if approve else "rejected"
    db.execute("UPDATE proposed_lessons SET status=?, decided_at=? WHERE id=?", (status, db.now(), lesson_id))
    if approve:
        add_lessons(studio.workspace(), f"analytics-{lesson_id}", [f"Analytics: {lesson['text']}"])
    db.log("learning", f"{status} lesson {lesson_id}")
    return {**lesson, "status": status}
