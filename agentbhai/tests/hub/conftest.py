import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTBHAI_HUB_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setenv("AGENTBHAI_HUB_SCHEDULER", "0")
    monkeypatch.delenv("AGENTBHAI_HUB_API_KEY", raising=False)
    monkeypatch.delenv("AGENTBHAI_HUB_MODEL", raising=False)
    return tmp_path / "ws"


SEO = {"youtube": {"title": "Morning routine without 5 AM", "description": "desc", "tags": ["a"]},
       "instagram": {"caption": "Stop waking at 5.", "hashtags": ["one", "two", "three", "four", "five", "six"]},
       "facebook": {"caption": "fb caption"}}


@pytest.fixture
def ready_episode():
    """An episode whose stages 01-06 passed and that is waiting for approval (no model or ffmpeg needed)."""
    from agentbhai import studio as cf
    from agentbhai.hub import studio

    ep = cf.new_episode(studio.workspace(), "Plan a productive morning", voice="sapi")
    for stage in cf.STAGES[:-1]:
        (ep.stage(stage)).mkdir(parents=True, exist_ok=True)
        (ep.stage(stage) / "check.md").write_text("pass\n", encoding="utf-8")
    (ep.stage("02_script") / "script.json").write_text(json.dumps({"hook": "You wake at 5 for nothing"}), encoding="utf-8")
    (ep.stage("05_video") / "video.mp4").write_bytes(b"fake")
    (ep.stage("06_seo") / "seo.json").write_text(json.dumps(SEO), encoding="utf-8")
    ep.stage("07_approval").mkdir(exist_ok=True)
    (ep.stage("07_approval") / "check.md").write_text("pending: human approval\n", encoding="utf-8")
    return ep.slug
