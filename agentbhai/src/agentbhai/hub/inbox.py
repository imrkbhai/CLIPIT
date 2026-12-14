"""One approval inbox across every module.

- studio: hub episodes (AgentBhai engine) waiting for approval
- clipit: ClipStudio / ViralClone / VideoStudio clips marked pending_review
- agenttube: Automation Agent productions with a rendered video awaiting review

Modules that are not running are reported as offline instead of failing the inbox.
"""
from __future__ import annotations

import os

import httpx

from . import config, studio

TIMEOUT = httpx.Timeout(4.0)


def _get(service: str, path: str, client: httpx.Client) -> object:
    response = client.get(config.service(service).url + path)
    response.raise_for_status()
    return response.json()


def _post(service: str, path: str, client: httpx.Client, body: dict | None = None,
          headers: dict | None = None) -> object:
    response = client.post(config.service(service).url + path, json=body or {}, headers=headers or {})
    response.raise_for_status()
    return response.json() if response.content else {}


def studio_items() -> list[dict]:
    return [{"source": "studio", "id": ep["slug"], "title": ep["topic"], "kind": "video",
             "detail": ep["stages"].get("02_script", ""), "open": f"#/episode/{ep['slug']}"}
            for ep in studio.list_episodes() if ep["state"] == "awaiting_approval"]


def clipit_items(client: httpx.Client) -> list[dict]:
    items = []
    for job in _get("clipit-engine", "/api/jobs", client) or []:
        if not (job.get("counts") or {}).get("pending_review"):
            continue
        detail = _get("clipit-engine", f"/api/jobs/{job['id']}", client)
        for clip in detail.get("clips", []):
            if clip.get("status") == "pending_review":
                items.append({"source": "clipit", "id": f"{job['id']}::{clip['file']}",
                              "title": clip.get("title") or job.get("title") or clip["file"], "kind": "clip",
                              "detail": job.get("title") or "",
                              "media": f"{config.service('clipit-engine').url}/media/{job['id']}/{clip['file']}",
                              "open": config.service("clipit").url})
    return items


def agenttube_items(client: httpx.Client) -> list[dict]:
    data = _get("agenttube", "/api/dashboard", client) or {}
    items = []
    for row in data.get("pipeline", []):
        if row.get("hasVideo") and row.get("review_status") not in ("approved", "rejected") \
                and not row.get("schedule_status"):
            items.append({"source": "agenttube", "id": row["id"], "title": row.get("title") or row["id"],
                          "kind": "video", "detail": row.get("topic", ""), "open": config.service("agenttube").url})
    return items


SOURCES = {"clipit": clipit_items, "agenttube": agenttube_items}


def collect() -> dict:
    items = studio_items()
    offline = {}
    with httpx.Client(timeout=TIMEOUT) as client:
        for name, fn in SOURCES.items():
            try:
                items.extend(fn(client))
            except Exception as error:
                offline[name] = str(error)[:200]
    return {"items": items, "offline": offline}


def decide(source: str, item_id: str, approve: bool, reason: str = "") -> dict:
    if source == "studio":
        return studio.approve(item_id) if approve else studio.reject(item_id, reason)
    with httpx.Client(timeout=httpx.Timeout(30.0)) as client:
        if source == "clipit":
            job_id, _, file = item_id.partition("::")
            # CLIPIT's engine only accepts POSTs that carry a loopback Origin.
            return _post("clipit-engine", f"/api/jobs/{job_id}/review", client,
                         {"file": file, "status": "approved" if approve else "rejected"},
                         {"Origin": config.service("clipit-engine").url})
        if source == "agenttube":
            action = "approve" if approve else "reject"
            headers = {"x-api-key": os.environ.get("AGENTTUBE_API_KEY", os.environ.get("API_KEY", ""))}
            return _post("agenttube", f"/api/content/{item_id}/{action}", client,
                         {} if approve else {"notes": reason}, headers)
    raise ValueError(f"unknown source: {source}")
