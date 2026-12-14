"""Episode pipeline: research -> script -> narration -> visuals -> video -> SEO -> approval.

Wraps AgentBhai's studio engine (stage folders with check.md contracts, hook scoring, humanizer,
-14 LUFS mastering, word-by-word captions, lessons) and runs episodes in background threads.
"""
from __future__ import annotations

import json
import os
import threading
import traceback
from pathlib import Path

from . import config, db

from agentbhai import studio as cf_studio  # noqa: E402  (path set up by config)
from agentbhai.workspace import WorkspaceError, initialize

_running: dict[str, threading.Thread] = {}
_events: dict[str, list[str]] = {}
_guard = threading.Lock()


def workspace() -> Path:
    root = config.workspace_root()
    if not (root / "AGENTS.md").is_file():
        initialize(root)
    cf_studio.ensure_studio(root)
    return root


def router():
    """Model router from workspace agentbhai.json, or a single Ollama model from AGENTBHAI_HUB_MODEL."""
    import dataclasses

    from agentbhai.providers import ProviderError
    from agentbhai.router import Router, load_providers

    root = workspace()
    model = os.environ.get("AGENTBHAI_HUB_MODEL", "")
    ollama = os.environ.get("OLLAMA_URL", "http://localhost:11434")
    try:
        providers = load_providers(root, model, ollama)
    except ProviderError:
        return None
    # Local models on CPU can need minutes per reply; AgentBhai's default is 120 s.
    timeout = int(os.environ.get("AGENTBHAI_HUB_MODEL_TIMEOUT", "600"))
    providers = [dataclasses.replace(p, timeout=max(p.timeout, timeout)) for p in providers]
    return Router(providers, root / ".agentbhai" / "usage.json")


def embedder():
    from agentbhai.providers import ProviderError
    from agentbhai.router import load_embedder

    try:
        return load_embedder(workspace(), os.environ.get("AGENTBHAI_HUB_EMBED_MODEL", ""),
                             os.environ.get("OLLAMA_URL", "http://localhost:11434"))
    except ProviderError:
        return None


def _episode(slug: str) -> cf_studio.Episode:
    return cf_studio.Episode(workspace(), slug)


def episode_info(ep: cf_studio.Episode) -> dict:
    stages = {name: cf_studio.stage_status(ep.stage(name)) for name in cf_studio.STAGES}
    approval = stages["07_approval"]
    if ep.slug in _running and _running[ep.slug].is_alive():
        state = "running"
    elif approval == "pass":
        state = "approved"
    elif approval.startswith("fail: rejected"):
        state = "rejected"
    elif approval == "pending: human approval":
        state = "awaiting_approval"
    elif any(s.startswith("fail") for s in stages.values()) or \
            (_events.get(ep.slug) and _events[ep.slug][-1].startswith("error:")):
        state = "failed"
    else:
        state = "draft"
    seo_file = ep.stage("06_seo") / "seo.json"
    return {
        "slug": ep.slug,
        "topic": ep.config.get("topic"),
        "format": ep.config.get("format"),
        "duration": ep.config.get("duration"),
        "platforms": ep.config.get("platforms", []),
        "created": ep.config.get("created"),
        "state": state,
        "stages": stages,
        "has_video": (ep.stage("05_video") / "video.mp4").is_file(),
        "seo": json.loads(seo_file.read_text(encoding="utf-8")) if seo_file.is_file() else None,
        "events": _events.get(ep.slug, [])[-30:],
    }


def list_episodes() -> list[dict]:
    return [episode_info(ep) for ep in reversed(cf_studio.list_episodes(workspace()))]


def get_episode(slug: str) -> dict:
    return episode_info(_episode(slug))


def read_stage_file(slug: str, stage: str, name: str) -> Path:
    ep = _episode(slug)
    if stage not in cf_studio.STAGES or "/" in name or "\\" in name or name.startswith("."):
        raise WorkspaceError("invalid file")
    path = ep.stage(stage) / name
    if not path.is_file():
        raise WorkspaceError("file not found")
    return path


def _run(slug: str, start_from: str) -> None:
    def on_event(message: str) -> None:
        _events.setdefault(slug, []).append(message)

    try:
        ep = _episode(slug)
        results = cf_studio.run_episode(ep, router(), embedder(), start_from=start_from, on_event=on_event)
        last = results[-1] if results else None
        db.log("pipeline", f"{slug}: {last.stage + ' ' + last.message.splitlines()[0] if last else 'nothing to run'}")
    except Exception as error:  # surfaced in the UI; the thread must not die silently
        on_event(f"error: {error}")
        db.log("pipeline", f"{slug}: error {error}")
        traceback.print_exc()
    finally:
        with _guard:
            _running.pop(slug, None)


def start(slug: str, start_from: str = "") -> dict:
    with _guard:
        if slug in _running and _running[slug].is_alive():
            raise WorkspaceError("This episode is already running.")
        _episode(slug)
        _events[slug] = []
        thread = threading.Thread(target=_run, args=(slug, start_from), daemon=True, name=f"episode-{slug}")
        _running[slug] = thread
        thread.start()
    return {"slug": slug, "state": "running"}


def create(topic: str, fmt: str = "shorts", duration: int = 45, platforms: list[str] | None = None,
           voice: str = "", notes: str = "", run: bool = True) -> dict:
    ep = cf_studio.new_episode(workspace(), topic, fmt=fmt, duration=duration, platforms=platforms,
                               voice=voice, notes=notes)
    db.log("pipeline", f"created episode {ep.slug}: {topic}")
    if run:
        start(ep.slug)
    return episode_info(ep)


def approve(slug: str) -> dict:
    ep = _episode(slug)
    cf_studio.approve(ep)
    db.log("approval", f"approved {slug}")
    return episode_info(ep)


def reject(slug: str, reason: str) -> dict:
    ep = _episode(slug)
    cf_studio.reject(ep, reason)
    db.log("approval", f"rejected {slug}: {reason}")
    return episode_info(ep)


def is_approved(slug: str) -> bool:
    return cf_studio.stage_status(_episode(slug).stage("07_approval")) == "pass"


def video_path(slug: str) -> Path:
    return _episode(slug).stage("05_video") / "video.mp4"


def seo(slug: str) -> dict:
    path = _episode(slug).stage("06_seo") / "seo.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def update_seo(slug: str, seo_data: dict) -> dict:
    """Edit metadata before approval; editing after approval voids it (InstaPilot rule)."""
    ep = _episode(slug)
    path = ep.stage("06_seo") / "seo.json"
    if not path.is_file():
        raise WorkspaceError("SEO stage has not run yet.")
    path.write_text(json.dumps(seo_data, indent=2, ensure_ascii=False), encoding="utf-8")
    approval = ep.stage("07_approval")
    if cf_studio.stage_status(approval) == "pass":
        (approval / "check.md").write_text("pending: human approval\n\nMetadata edited after approval.\n",
                                           encoding="utf-8")
        db.log("approval", f"{slug}: metadata edited after approval; approval voided")
    return episode_info(ep)


def script_text(slug: str) -> str:
    path = _episode(slug).stage("02_script") / "script.md"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def channel_profile() -> str:
    return (workspace() / cf_studio.STUDIO_DIR / "CHANNEL.md").read_text(encoding="utf-8")


def save_channel_profile(text: str) -> None:
    (workspace() / cf_studio.STUDIO_DIR / "CHANNEL.md").write_text(text, encoding="utf-8")


def lessons() -> list[str]:
    from agentbhai.lessons import all_lessons

    return all_lessons(workspace())
