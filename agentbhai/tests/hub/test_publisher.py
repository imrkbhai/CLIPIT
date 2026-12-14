from datetime import datetime, timedelta, timezone

import pytest


def test_unapproved_episode_cannot_be_scheduled(ready_episode):
    from agentbhai.hub import publisher

    with pytest.raises(publisher.PublishError, match="not approved"):
        publisher.schedule(ready_episode, ["youtube"])


def test_approved_episode_publishes_once_per_platform(ready_episode):
    from agentbhai.hub import publisher, studio

    sent = []
    publisher.set_publisher(lambda req: sent.append(req) or {"id": f"id-{req['platform']}", "url": "https://x/1"})
    try:
        studio.approve(ready_episode)
        publisher.schedule(ready_episode, ["youtube", "instagram"])
        results = publisher.run_due(datetime.now(timezone.utc) + timedelta(seconds=5))
        assert [r["ok"] for r in results] == [True, True]
        assert {r["platform"] for r in sent} == {"youtube", "instagram"}
        ig = next(r for r in sent if r["platform"] == "instagram")
        assert ig["caption"].count("#") == 5  # Instagram API limit of 5 hashtags

        assert publisher.schedule(ready_episode, ["youtube"]) == []
        assert publisher.run_due(datetime.now(timezone.utc) + timedelta(minutes=1)) == []
        assert len(sent) == 2
    finally:
        publisher.set_publisher(publisher.bridge_publish)


def test_editing_metadata_after_approval_blocks_queued_publish(ready_episode):
    from agentbhai.hub import publisher, studio

    publisher.set_publisher(lambda req: pytest.fail("must not publish"))
    try:
        studio.approve(ready_episode)
        publisher.schedule(ready_episode, ["youtube"])
        studio.update_seo(ready_episode, {**studio.seo(ready_episode), "youtube": {"title": "changed"}})
        assert studio.get_episode(ready_episode)["state"] == "awaiting_approval"
        [result] = publisher.run_due(datetime.now(timezone.utc) + timedelta(seconds=5))
        assert result["ok"] is False and "approval" in result["error"]
    finally:
        publisher.set_publisher(publisher.bridge_publish)


def test_publish_failure_is_recorded_and_can_be_rescheduled(ready_episode):
    from agentbhai.hub import publisher, studio

    def boom(_req):
        raise RuntimeError("token expired")

    publisher.set_publisher(boom)
    try:
        studio.approve(ready_episode)
        publisher.schedule(ready_episode, ["facebook"])
        publisher.run_due(datetime.now(timezone.utc) + timedelta(seconds=5))
        [pub] = publisher.list_publications()
        assert pub["status"] == "failed" and "token expired" in pub["error"]
        assert publisher.schedule(ready_episode, ["facebook"])[0]["platform"] == "facebook"
    finally:
        publisher.set_publisher(publisher.bridge_publish)
