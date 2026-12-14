"""Long video -> vertical captioned clips, made by CLIPIT's ClipStudio engine.

AgentBhai used to carry its own clipping pipeline; CLIPIT's ClipStudio does the same job with more options
(gaming layouts, caption styles, live clipping, split layouts), so AgentBhai hands sources to it instead.
Clips then appear in CLIPIT's All Videos and Review queue and on AgentBhai's CLIPIT page.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .workspace import WorkspaceError

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
PERMISSION = "I own this video or have permission to clip it (submitted from AgentBhai)."


def engine_url() -> str:
    return os.environ.get("CLIPIT_ENGINE_URL", "http://127.0.0.1:4174").rstrip("/")


def is_url(source: str) -> bool:
    return bool(re.match(r"https?://", source.strip(), re.IGNORECASE))


def _request(path: str, data: bytes | None = None, headers: dict | None = None, timeout: float = 60) -> dict:
    base = engine_url()
    request = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET",
                                     headers={"Origin": base, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read()).get("error", "")
        except (ValueError, AttributeError):
            detail = ""
        raise WorkspaceError(f"CLIPIT engine refused the request: {detail or error}") from error
    except (urllib.error.URLError, OSError) as error:
        raise WorkspaceError(f"CLIPIT's engine is not reachable at {base}. Start CLIPIT (npm start) and retry.") from error


def submit(source: str, shorts: int = 5, notes: str = "", fast: bool = True,
           permission: str = PERMISSION) -> dict:
    """Start a ClipStudio job for a link or a local video file; returns the engine's job record."""
    options = {"mode": "video", "permission": permission, "shorts": max(5, min(10, int(shorts))),
               "processing_mode": "fast" if fast else "full", "direction": notes[:1000]}
    if is_url(source):
        body = json.dumps({**options, "url": source.strip()}).encode()
        return _request("/api/jobs", body, {"Content-Type": "application/json"})
    path = Path(source).expanduser()
    if not path.is_file():
        raise WorkspaceError(f"No such video file: {source}")
    if path.suffix.lower() not in VIDEO_SUFFIXES:
        raise WorkspaceError(f"Unsupported video type {path.suffix}; use {', '.join(sorted(VIDEO_SUFFIXES))}.")
    query = urllib.parse.urlencode({**options, "filename": path.name})
    with path.open("rb") as video:
        return _request(f"/api/upload?{query}", video,
                        {"Content-Type": "application/octet-stream", "Content-Length": str(path.stat().st_size)},
                        timeout=3600)
