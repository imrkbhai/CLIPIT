import pytest


def test_inbox_lists_studio_items_and_reports_offline_modules(ready_episode, monkeypatch):
    from agentbhai.hub import inbox

    for name in ("CLIPIT_ENGINE_URL", "AGENTTUBE_URL"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")  # nothing listens here
    data = inbox.collect()
    assert [i["id"] for i in data["items"]] == [ready_episode]
    assert set(data["offline"]) == {"clipit", "agenttube"}


def test_inbox_reject_records_lesson(ready_episode):
    from agentbhai.hub import inbox, studio

    inbox.decide("studio", ready_episode, approve=False, reason="Hook took six seconds")
    assert studio.get_episode(ready_episode)["state"] == "rejected"
    assert any("Hook took six seconds" in l for l in studio.lessons())


def test_autopilot_respects_daily_cadence_and_never_approves():
    from agentbhai.hub import autopilot, config

    config.save_settings({"autopilot": {"enabled": True, "pillars": ["AI tools", "Productivity"], "videos_per_day": 2}})
    made = []

    def fake_create(topic, **kwargs):
        made.append((topic, kwargs["notes"]))
        return {"slug": topic}

    trends = lambda pillar: [f"{pillar} trend"]
    autopilot.run_once(create=fake_create, trends=trends, router=False)
    autopilot.run_once(create=fake_create, trends=trends, router=False)
    assert made == [("AI tools trend", "Autopilot pillar: AI tools"),
                    ("Productivity trend", "Autopilot pillar: Productivity")]


def test_api_requires_reason_to_reject_and_guards_with_key(ready_episode, monkeypatch):
    from fastapi.testclient import TestClient

    from agentbhai.hub.server import app

    with TestClient(app) as client:
        r = client.post("/api/inbox/decide", json={"source": "studio", "id": ready_episode, "approve": False})
        assert r.status_code == 400
        assert client.post("/api/publications", json={"episode": ready_episode, "platforms": ["youtube"]}).status_code == 400
        assert client.post(f"/api/episodes/{ready_episode}/approve").json()["state"] == "approved"
        assert client.get("/").status_code == 200

        monkeypatch.setenv("AGENTBHAI_HUB_API_KEY", "secret")
        assert client.get("/api/episodes").status_code == 401
        assert client.get("/api/episodes", headers={"x-api-key": "secret"}).status_code == 200


def test_non_loopback_bind_requires_api_key(monkeypatch):
    from agentbhai.hub import server

    monkeypatch.setenv("AGENTBHAI_HUB_HOST", "0.0.0.0")
    with pytest.raises(SystemExit):
        server.main()


def test_agenthub_serves_agent_workspace_and_clipit_job_doctor(tmp_path, monkeypatch):
    import json as _json

    from fastapi.testclient import TestClient

    from agentbhai.hub.server import app

    clipit = tmp_path / "clipit"
    (clipit / "clipper").mkdir(parents=True)
    (clipit / "server.js").write_text("", encoding="utf-8")
    jobs = clipit / "data" / "clips"
    for job_id, job in {"job-a": {"state": "failed", "kind": "video", "error": "WinError 10013 socket forbidden"},
                        "job-b": {"state": "finished", "kind": "video"}}.items():
        (jobs / job_id).mkdir(parents=True)
        (jobs / job_id / "job.json").write_text(_json.dumps(job), encoding="utf-8")
    (jobs / "job-b" / "manifest.json").write_text(_json.dumps({"clips": [{"file": "short_01.mp4"}]}), encoding="utf-8")
    monkeypatch.setenv("AGENTBHAI_CLIPIT_DIR", str(clipit))

    with TestClient(app) as client:
        agent = client.get("/api/agent").json()
        assert {"runs", "providers", "usage", "lessons", "recipes", "schedules", "snapshots", "personas"} <= set(agent)
        assert client.get("/api/agent/runs/no-such-run").status_code == 404

        doctor = client.get("/api/jobdoctor").json()
        assert doctor["linked"] and doctor["counts"]["failed"] == 1 and doctor["counts"]["finished"] == 1
        failed = next(j for j in doctor["jobs"] if j["id"] == "job-a")
        assert not failed["ok"] and failed["next"]
        assert doctor["best"]["id"] == "job-b"

        learned = client.post("/api/jobdoctor/learn").json()
        assert learned["added"] >= 1
        assert client.get("/api/jobdoctor").json()["lessons"]
