from datetime import datetime, timedelta, timezone


def _published(slug, platform, title, views, span="7d"):
    from agentbhai.hub import db

    pub_id = db.execute(
        "INSERT INTO publications (episode, platform, status, scheduled_at, published_at, remote_id, title, created_at) "
        "VALUES (?, ?, 'published', ?, ?, ?, ?, ?)", (slug, platform, db.now(), db.now(), f"r-{title}", title, db.now()))
    if views is not None or span:
        db.execute("INSERT INTO metrics (publication_id, span, views, collected_at) VALUES (?, ?, ?, ?)",
                   (pub_id, span, views, db.now()))
    return pub_id


def test_winner_lesson_is_proposed_and_only_written_after_approval(ready_episode):
    from agentbhai.hub import learning, studio

    for n, views in enumerate([100, 120, 80]):
        _published(f"old-{n}", "youtube", f"old {n}", views)
    _published(ready_episode, "youtube", "Morning routine", 400)

    created = learning.propose()
    assert len(created) == 1 and "4.0x" in created[0]["text"] and "You wake at 5" in created[0]["text"]
    assert learning.propose() == []  # no duplicates
    assert not any("Morning routine" in l for l in studio.lessons())

    learning.decide(created[0]["id"], approve=True)
    assert any("Morning routine" in l for l in studio.lessons())


def test_missing_metrics_are_not_treated_as_zero():
    from agentbhai.hub import learning

    for n in range(3):
        _published(f"e{n}", "instagram", f"t{n}", 50)
    _published("e-missing", "instagram", "missing", None)
    row = next(r for r in learning.evaluate() if r["title"] == "missing")
    assert row["value"] is None and row["verdict"] == "insufficient history"


def test_analytics_snapshots_are_due_after_each_window():
    from agentbhai.hub import analytics, db

    pub_id = db.execute(
        "INSERT INTO publications (episode, platform, status, scheduled_at, published_at, remote_id, title, created_at) "
        "VALUES ('e', 'youtube', 'published', ?, ?, 'vid1', 't', ?)", (db.now(), db.now(), db.now()))
    now = datetime.now(timezone.utc)
    assert analytics.due_snapshots(now) == []
    assert [s for _, s in analytics.due_snapshots(now + timedelta(hours=25))] == ["24h"]

    analytics.COLLECTORS["youtube"], original = (lambda vid, client: {"views": 42, "likes": 3}), analytics.COLLECTORS["youtube"]
    try:
        analytics.collect(now + timedelta(days=8))
    finally:
        analytics.COLLECTORS["youtube"] = original
    spans = {r["span"]: r["views"] for r in analytics.performance() if r["publication_id"] == pub_id}
    assert spans == {"24h": 42, "7d": 42}
    assert analytics.due_snapshots(now + timedelta(days=9)) == []
