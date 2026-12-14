"""AgentBhai Hub: one API and dashboard over the studio pipeline and every module."""
from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import analytics, autopilot, config, db, inbox, learning, publisher, scheduler, services, studio
from agentbhai.workspace import WorkspaceError

WEB = Path(__file__).parent / "web"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    studio.workspace()
    scheduler.start()
    yield
    scheduler.shutdown()


app = FastAPI(title="AgentHub", version="0.2.0", lifespan=lifespan)

from .agent_api import router as agent_router  # noqa: E402

app.include_router(agent_router)


@app.middleware("http")
async def api_key_guard(request: Request, call_next):
    key = os.environ.get("AGENTBHAI_HUB_API_KEY", "")
    if key and request.url.path.startswith("/api/"):
        supplied = request.headers.get("x-api-key", "")
        if not hmac.compare_digest(supplied, key):
            return JSONResponse({"detail": "missing or invalid x-api-key"}, status_code=401)
    return await call_next(request)


@app.exception_handler(WorkspaceError)
@app.exception_handler(publisher.PublishError)
@app.exception_handler(ValueError)
async def bad_request(_request: Request, error: Exception):
    return JSONResponse({"detail": str(error)}, status_code=400)


@app.exception_handler(KeyError)
async def not_found(_request: Request, error: KeyError):
    return JSONResponse({"detail": f"not found: {error}"}, status_code=404)


# ---- overview

@app.get("/api/overview")
def overview():
    episodes = studio.list_episodes()
    states: dict[str, int] = {}
    for ep in episodes:
        states[ep["state"]] = states.get(ep["state"], 0) + 1
    pubs = publisher.list_publications()
    return {"episodes": states, "publications": {s: sum(1 for p in pubs if p["status"] == s)
                                                 for s in {p["status"] for p in pubs}},
            "pending_lessons": len(learning.list_proposals("pending")), "scheduler": scheduler.jobs(),
            "model_configured": studio.router() is not None, "activity": db.recent_activity(30)}


# ---- episodes (pipeline)

@app.get("/api/episodes")
def episodes():
    return studio.list_episodes()


@app.post("/api/episodes")
def create_episode(body: dict = Body(...)):
    topic = str(body.get("topic", "")).strip()
    if not topic:
        raise ValueError("Enter a topic.")
    return studio.create(topic, fmt=body.get("format", "shorts"), duration=int(body.get("duration", 45)),
                         platforms=body.get("platforms") or None, voice=body.get("voice", ""),
                         notes=body.get("notes", ""), run=bool(body.get("run", True)))


@app.get("/api/episodes/{slug}")
def episode(slug: str):
    info = studio.get_episode(slug)
    info["script_md"] = studio.script_text(slug)
    info["publications"] = [p for p in publisher.list_publications() if p["episode"] == slug]
    return info


@app.post("/api/episodes/{slug}/run")
def run_episode(slug: str, body: dict = Body(default={})):
    return studio.start(slug, body.get("from", ""))


@app.post("/api/episodes/{slug}/approve")
def approve_episode(slug: str):
    return studio.approve(slug)


@app.post("/api/episodes/{slug}/reject")
def reject_episode(slug: str, body: dict = Body(...)):
    return studio.reject(slug, str(body.get("reason", "")))


@app.put("/api/episodes/{slug}/seo")
def update_seo(slug: str, body: dict = Body(...)):
    return studio.update_seo(slug, body)


@app.get("/api/episodes/{slug}/video")
def episode_video(slug: str):
    path = studio.video_path(slug)
    if not path.is_file():
        raise HTTPException(404, "no video yet")
    return FileResponse(path, media_type="video/mp4")


@app.get("/api/episodes/{slug}/files/{stage}/{name}")
def episode_file(slug: str, stage: str, name: str):
    return FileResponse(studio.read_stage_file(slug, stage, name))


# ---- unified inbox

@app.get("/api/inbox")
def get_inbox():
    return inbox.collect()


@app.post("/api/inbox/decide")
def decide_inbox(body: dict = Body(...)):
    approve = bool(body.get("approve"))
    reason = str(body.get("reason", "")).strip()
    if not approve and not reason:
        raise ValueError("Give a reason when rejecting; it becomes a lesson.")
    return inbox.decide(str(body.get("source")), str(body.get("id")), approve, reason)


# ---- publishing

@app.get("/api/publications")
def publications():
    return publisher.list_publications()


@app.post("/api/publications")
def schedule_publication(body: dict = Body(...)):
    platforms = body.get("platforms") or config.load_settings()["publishing"]["default_platforms"]
    return publisher.schedule(str(body.get("episode")), platforms, body.get("at"), bool(body.get("next_slot")))


@app.post("/api/publications/{publication_id}/cancel")
def cancel_publication(publication_id: int):
    publisher.cancel(publication_id)
    return {"ok": True}


@app.post("/api/publications/run-due")
def run_due_publications():
    return publisher.run_due()


# ---- analytics and learning

@app.get("/api/analytics")
def get_analytics():
    return {"snapshots": analytics.performance(), "evaluation": learning.evaluate()}


@app.post("/api/analytics/collect")
def collect_analytics():
    results = analytics.collect()
    return {"collected": results, "proposed": learning.propose()}


@app.get("/api/lessons")
def get_lessons():
    return {"proposals": learning.list_proposals(), "active": studio.lessons()}


@app.post("/api/lessons/{lesson_id}/decide")
def decide_lesson(lesson_id: int, body: dict = Body(...)):
    return learning.decide(lesson_id, bool(body.get("approve")))


# ---- settings, channel profile, autopilot, trends

@app.get("/api/settings")
def get_settings():
    return config.load_settings()


@app.put("/api/settings")
def put_settings(body: dict = Body(...)):
    saved = config.save_settings(body)
    scheduler.reschedule_autopilot()
    return saved


@app.get("/api/channel", response_class=PlainTextResponse)
def get_channel():
    return studio.channel_profile()


@app.put("/api/channel")
def put_channel(body: dict = Body(...)):
    studio.save_channel_profile(str(body.get("text", "")))
    return {"ok": True}


@app.post("/api/autopilot/run")
def run_autopilot():
    return autopilot.run_once()


@app.get("/api/trends")
def trends(topic: str):
    from agentbhai.trends import research_trends

    report = research_trends(topic)
    return {"topic": topic, "items": [vars(i) for i in sorted(report.items, key=lambda i: -i.score)[:30]],
            "unavailable": report.unavailable}


# ---- module services

@app.get("/api/services")
def get_services():
    return services.health()


@app.post("/api/services/{name}/{action}")
def service_action(name: str, action: str):
    if action == "start":
        return services.start(name)
    if action == "stop":
        return services.stop(name)
    raise ValueError("action must be start or stop")


app.mount("/", StaticFiles(directory=WEB, html=True), name="web")


def main() -> None:
    import uvicorn

    host = os.environ.get("AGENTBHAI_HUB_HOST", "127.0.0.1")
    if host not in LOOPBACK and not os.environ.get("AGENTBHAI_HUB_API_KEY"):
        raise SystemExit("Refusing to bind to a non-loopback address without AGENTBHAI_HUB_API_KEY.")
    uvicorn.run(app, host=host, port=int(os.environ.get("AGENTBHAI_HUB_PORT", "9000")))
