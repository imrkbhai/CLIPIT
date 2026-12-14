"""Clip Studio engine: the local JSON API behind CLIPIT (jobs, review, publishing, research).

CLIPIT starts it with `python -m clipper.dashboard` and proxies /api/clipper/* to it.
"""
import json
import mimetypes
import os
import re
import signal
import shutil
import subprocess
import sys
from html import escape as html_escape
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

from dotenv import load_dotenv, set_key

from clipper.cli import CLIPS_DIR
from clipper.clone import load_blueprint
from clipper.create import LOOKS
from clipper.download import ROOT
from clipper import creator_workflows, download_queue
from clipper.jobs import JOB_ID, new_job_id, now, read_json, update_job, write_json
from clipper.live import STOP_FILE
from clipper import editing, instagram_content, moments, post_scheduler, publishing
from clipper import trend_research
from clipper import transcribe as transcription
from clipper.moments import SHORTS_MAX_COUNT, SHORTS_MIN_COUNT
from clipper.styles import BUILTIN_TEMPLATES
from clipper.workspace_store import (
    BadRequest, _caption_settings, _int, _lock, _template, _text, _url, delete_campaign, delete_creator,
    delete_template, discover_campaigns, list_templates, load_campaigns, load_creators, paperclip_health_status,
    save_campaign, save_creator, save_template,
)

HOST = "127.0.0.1"
PORT = int(os.getenv("CLIPPER_DASHBOARD_PORT", "8765"))
CLIPIT_URL = os.getenv("CLIPIT_URL", "http://127.0.0.1:4173")
CLIP_FILE = re.compile(r"^(short|long)_\d{2,3}(?:_edit_\d{2})?\.mp4$")
SOURCE_ENTRY = "__source__"
SOURCE_MEDIA_FILE = re.compile(r"^(?:source\.[a-z0-9]{2,5}|recording\.ts)$", re.IGNORECASE)
UPLOAD_EXTENSIONS = {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}
MAX_UPLOAD_BYTES = 4 * 1024 * 1024 * 1024
REVIEW_STATES = {"pending_review", "approved", "rejected"}
ALLOWED_HOSTS = {f"{HOST}:{PORT}", f"localhost:{PORT}"}
_processes: dict[str, subprocess.Popen] = {}
_retrying: set[str] = set()
ACTIVE = ("queued", "running", "stopping")
RECOVERABLE = {"failed", "interrupted", "stopped"}
DEFAULT_STALL_TIMEOUT_SECONDS = 15 * 60
SELECTED_DOWNLOAD_STALL_TIMEOUT_SECONDS = 5 * 60


def _pid_alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    # os.kill(pid, 0) would terminate the process on Windows, so ask the kernel instead.
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return code.value == 259  # STILL_ACTIVE


def last30days_research(body: dict) -> dict:
    sources = body.get("sources")
    if sources is not None and (not isinstance(sources, list) or not all(isinstance(s, str) for s in sources)):
        raise BadRequest("sources must be a list of source names")
    try:
        return trend_research.research(str(body.get("topic") or ""), sources, deep=body.get("deep") is True)
    except trend_research.TrendResearchError as error:
        raise BadRequest(str(error)) from error


def agent_reach_youtube_research(body: dict) -> dict:
    topic = _text(body, "topic", 200, required=True)
    if len(topic) < 3:
        raise BadRequest("Enter a YouTube search query with at least 3 characters.")
    limit = body.get("limit", 5)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
        raise BadRequest("limit must be a whole number from 1 to 10.")
    try:
        return trend_research.agent_reach_youtube_search(topic, limit)
    except trend_research.TrendResearchError as error:
        raise BadRequest(str(error)) from error


def instagram_content_check(body: dict) -> dict:
    limits = {"hook": 500, "script": 8000, "caption": 5000}
    text = {}
    for key, limit in limits.items():
        value = body.get(key, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise BadRequest(f"{key} must be text")
        value = value.strip()
        if len(value) > limit:
            raise BadRequest(f"{key} must be {limit} characters or fewer")
        text[key] = value

    raw_target = body.get("target_seconds")
    target_seconds = None
    if raw_target not in (None, ""):
        try:
            target_seconds = int(raw_target)
        except (TypeError, ValueError) as error:
            raise BadRequest("target_seconds must be a whole number from 5 to 180") from error
        if not 5 <= target_seconds <= 180:
            raise BadRequest("target_seconds must be between 5 and 180")

    raw_keywords = body.get("keywords", "")
    if not isinstance(raw_keywords, str):
        raise BadRequest("keywords must be text")
    if len(raw_keywords) > 500:
        raise BadRequest("keywords must be 500 characters or fewer")
    keywords = [item.strip() for item in raw_keywords.split(",") if item.strip()]
    if len(keywords) > 12 or any(len(item) > 50 for item in keywords):
        raise BadRequest("Use at most 12 search terms, each no longer than 50 characters")

    try:
        return instagram_content.analyze(
            hook=text["hook"],
            script=text["script"],
            caption_text=text["caption"],
            target_seconds=target_seconds,
            keywords=keywords,
        )
    except ValueError as error:
        raise BadRequest(str(error)) from error


def save_whisper_settings(body: dict) -> dict:
    backend = _text(body, "backend", 30, required=True).lower()
    model = _text(body, "model", 20, required=True).lower()
    if backend not in transcription.BACKENDS:
        raise BadRequest("backend must be openai-whisper or faster-whisper")
    if model not in transcription.MODELS:
        raise BadRequest("model must be a supported Whisper model size")

    env_path = ROOT / ".env"
    try:
        for key, value in (
            ("CLIPPER_TRANSCRIPTION_BACKEND", backend),
            ("CLIPPER_TRANSCRIPTION_MODEL", model),
        ):
            success, _, _ = set_key(str(env_path), key, value)
            if not success:
                raise OSError(f"Could not save {key}")
    except OSError as error:
        raise BadRequest(f"Could not save Open Whisper settings: {error}") from error

    os.environ["CLIPPER_TRANSCRIPTION_BACKEND"] = backend
    os.environ["CLIPPER_TRANSCRIPTION_MODEL"] = model
    return transcription.status()


def _retry_parent(body: dict) -> str | None:
    parent = _text(body, "retry_of", 40)
    if parent and not JOB_ID.match(parent):
        raise BadRequest("retry_of is invalid")
    return parent or None


def _job_id_for_start(reserved_job_id: str | None = None) -> str:
    if reserved_job_id is None:
        return new_job_id()
    if not isinstance(reserved_job_id, str) or not JOB_ID.fullmatch(reserved_job_id):
        raise BadRequest("reserved job ID is invalid")
    return reserved_job_id


def _retry_spec(job_dir: Path, job: dict) -> dict | None:
    spec = job.get("retry")
    if not isinstance(spec, dict):
        if job.get("kind") != "video" or not job.get("permission"):
            return None
        url = str(job.get("source_url") or "")
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        options = job.get("options") or {}
        spec = {
            "mode": "video",
            "url": url,
            "permission": job["permission"],
            "creator": str(job.get("creator") or ""),
            "niche": str(job.get("niche") or ""),
            "model": str(options.get("model") or ""),
            "shorts": options.get("shorts", SHORTS_MAX_COUNT),
            "long": options.get("long", 1),
            "processing_mode": options.get("processing_mode", "full"),
            "max_height": options.get("max_height", 1080),
            "captions": options.get("captions", True),
            "caption_style": options.get("caption_style", "karaoke"),
            "template_id": str((job.get("template") or {}).get("id") or "classic"),
            "ai_provider": "auto",
        }

    mode = spec.get("mode")
    if mode in ("video", "clone"):
        source_file = spec.get("source_file")
        if source_file:
            if (not isinstance(source_file, str)
                    or not re.fullmatch(r"(?:source|reference)\.[A-Za-z0-9]{2,5}", source_file)
                    or not (job_dir / source_file).is_file()):
                return None
            expected_prefix = "source" if mode == "video" else "reference"
            if not source_file.startswith(f"{expected_prefix}."):
                return None
            if Path(source_file).suffix.lower() not in UPLOAD_EXTENSIONS:
                return None
            return spec
        url = str(spec.get("url") or "")
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        if mode == "video" and not spec.get("permission"):
            return None
        if mode == "clone" and not spec.get("topic"):
            return None
        return spec
    if mode == "create":
        source = spec.get("source")
        if source in ("script", "idea"):
            input_file = spec.get("input_file")
            return spec if input_file == "input.txt" and (job_dir / input_file).is_file() else None
        if source == "clone":
            clone_id = str(spec.get("clone_job") or "")
            blueprint_path = CLIPS_DIR / clone_id / "blueprint.json"
            if not JOB_ID.match(clone_id) or not blueprint_path.is_file():
                return None
            return spec
    return None


def _progress_age_seconds(job: dict) -> float | None:
    value = job.get("updated_at")
    if not isinstance(value, str):
        return None
    try:
        updated = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - updated.astimezone(timezone.utc)).total_seconds())


def _stall_timeout_seconds(job: dict) -> int:
    stage = str(job.get("stage") or "").casefold()
    if "downloading only the selected video sections" in stage:
        return SELECTED_DOWNLOAD_STALL_TIMEOUT_SECONDS
    return DEFAULT_STALL_TIMEOUT_SECONDS


def _worker_alive(job: dict) -> bool:
    process = _processes.get(job.get("id"))
    return process.poll() is None if process is not None else _pid_alive(job.get("pid"))


def _has_active_retry(job: dict) -> bool:
    retry_ids = {str(job.get(key) or "") for key in ("last_retry_id", "pending_retry_id")}
    for retry_id in retry_ids:
        if not JOB_ID.match(retry_id):
            continue
        retry = read_json(CLIPS_DIR / retry_id / "job.json", {}) or {}
        if retry.get("state") in ACTIVE and _worker_alive(retry):
            return True
    return False


def _clone_model_environment(body: dict) -> dict:
    provider = (_text(body, "llm_provider", 20) or os.getenv("CLIPPER_LLM_PROVIDER", "gemini")).lower()
    if provider == "gemini":
        return {"CLIPPER_LLM_PROVIDER": "gemini"}
    if provider == "freellmapi":
        base_url = os.getenv("CLIPPER_FREELLMAPI_BASE_URL", "http://127.0.0.1:3001/v1").strip().rstrip("/")
        parsed = urlparse(base_url)
        if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise BadRequest("FreeLLMAPI must use a local HTTP URL such as http://127.0.0.1:3001/v1")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise BadRequest("FreeLLMAPI URL must not contain credentials or query parameters")
        if not os.getenv("CLIPPER_FREELLMAPI_API_KEY", "").strip():
            raise BadRequest("Set CLIPPER_FREELLMAPI_API_KEY in the local .env file")
        model = _text(body, "llm_model", 100) or os.getenv("CLIPPER_FREELLMAPI_MODEL", "auto")
        if not re.fullmatch(r"[A-Za-z0-9._:/-]+", model):
            raise BadRequest("Set llm_model to a valid FreeLLMAPI model or auto")
        return {
            "CLIPPER_LLM_PROVIDER": "freellmapi",
            "CLIPPER_FREELLMAPI_BASE_URL": base_url,
            "CLIPPER_FREELLMAPI_MODEL": model,
        }
    if provider != "ollama":
        raise BadRequest("llm_provider must be gemini, ollama or freellmapi")
    model = _text(body, "llm_model", 100) or os.getenv("CLIPPER_OLLAMA_MODEL", "")
    if not re.fullmatch(r"[A-Za-z0-9._:-]+", model):
        raise BadRequest("Set llm_model to an installed local Ollama model")
    return {"CLIPPER_LLM_PROVIDER": "ollama", "CLIPPER_OLLAMA_MODEL": model}


def _ai_environment(body: dict) -> dict:
    provider = _text(body, "ai_provider", 30).lower()
    if not provider:
        return {}
    if provider not in {"auto", "local", "gemini", "ollama", "openai-compatible"}:
        raise BadRequest("ai_provider must be auto, local, gemini, ollama or openai-compatible")
    return {"CLIPPER_AI_PROVIDER": provider}


def campaign_schedule(body: dict) -> dict:
    campaign_id = _text(body, "campaign_id", 20, required=True)
    campaign = next((item for item in load_campaigns() if item.get("id") == campaign_id), None)
    if campaign is None:
        raise BadRequest("Campaign not found")
    if campaign.get("status") != "active":
        raise BadRequest("Resume this campaign before scheduling posts")
    if not campaign.get("auto_post"):
        raise BadRequest("Enable campaign auto-posting before scheduling")
    entries = body.get("clips")
    if not isinstance(entries, list) or not entries or len(entries) > 50:
        raise BadRequest("Select between 1 and 50 approved clips")
    start_text = _text(body, "scheduled_at", 50, required=True)
    try:
        start = datetime.fromisoformat(start_text.replace("Z", "+00:00"))
    except ValueError as error:
        raise BadRequest("Choose a valid campaign start time") from error
    if start.tzinfo is None or start <= datetime.now(timezone.utc):
        raise BadRequest("Choose a future campaign start time with a timezone")
    platforms = campaign.get("platforms") or []
    if not platforms:
        raise BadRequest("Add at least one platform to the campaign")
    spacing = int(campaign.get("spacing_minutes") or 0)
    results, errors = [], []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append({"index": index, "error": "Invalid clip entry"})
            continue
        scheduled = start + timedelta(minutes=spacing * index)
        job_id = str(entry.get("job_id") or "")
        try:
            job_dir = _job_dir(job_id)
            job = read_json(job_dir / "job.json", {}) or {}
            creator_name = str(job.get("creator") or "")
            profile = next((item for item in load_creators()
                            if str(item.get("name", "")).casefold() == creator_name.casefold()), None)
            assigned_creators = campaign.get("creator_ids") or []
            if assigned_creators and (not profile or profile.get("id") not in assigned_creators):
                raise BadRequest("This clip's creator is not assigned to the campaign")
            creator_platforms = (profile or {}).get("platforms") or []
            if creator_platforms and set(platforms) - set(creator_platforms):
                raise BadRequest("Campaign platforms exceed this creator's allowed platforms")
            campaign_cap = int(campaign.get("daily_cap") or 0)
            creator_cap = int((profile or {}).get("daily_cap") or 0)
            daily_cap = min(value for value in (campaign_cap, creator_cap) if value) \
                if campaign_cap and creator_cap else campaign_cap or creator_cap
            creator_spacing = int((profile or {}).get("spacing_minutes") or 0)
            effective_spacing = max(spacing, creator_spacing)
            scheduled = start + timedelta(minutes=effective_spacing * index)
        except BadRequest as error:
            errors.append({"index": index, "error": str(error)})
            continue
        try:
            result = schedule_clip(job_id, {
                "file": entry.get("file"),
                "platforms": platforms,
                "title": entry.get("title"),
                "caption": entry.get("caption") or campaign.get("description", ""),
                "privacy": "public",
                "scheduled_at": scheduled.isoformat(),
                "daily_cap": daily_cap,
                "spacing_minutes": effective_spacing,
            })
            results.append(result)
        except BadRequest as error:
            errors.append({"index": index, "error": str(error)})
    return {"scheduled": results, "errors": errors}


# ── jobs ────────────────────────────────────────────────────────────────────

def _job_dir(job_id: str) -> Path:
    if not JOB_ID.match(job_id or ""):
        raise BadRequest("unknown job")
    path = CLIPS_DIR / job_id
    if not (path / "job.json").exists():
        raise BadRequest("unknown job")
    return path


def _job_summary(job_dir: Path) -> tuple:
    job = read_json(job_dir / "job.json", {})
    manifest = read_json(job_dir / "manifest.json", {}) or {}
    review = read_json(job_dir / "review.json", {}) or {}
    clips = [{**c, "status": review.get(c["file"], c.get("status", "pending_review"))}
             for c in manifest.get("clips", [])]
    editor_clips = read_json(job_dir / "editor_clips.json", []) or []
    clips.extend({**c, "status": review.get(c["file"], c.get("status", "pending_review"))}
                 for c in editor_clips)
    process = _processes.get(job.get("id"))
    worker_alive = _worker_alive(job)
    starting = process is not None and worker_alive and job.get("state") == "queued"
    if job.get("state") in ACTIVE and not starting and not worker_alive:
        job["state"], job["stage"] = "interrupted", "The worker stopped unexpectedly; see the log"
    elif job.get("state") == "running" and worker_alive:
        progress_age = _progress_age_seconds(job)
        timeout = _stall_timeout_seconds(job)
        if progress_age is not None and progress_age >= timeout:
            job["stalled"] = True
            job["stalled_for_seconds"] = int(progress_age)
            job["stall_timeout_seconds"] = timeout
    job["worker_alive"] = worker_alive
    retry_spec = _retry_spec(job_dir, job)
    job["retryable"] = (
        job.get("state") in RECOVERABLE and not worker_alive and retry_spec is not None
        and not _has_active_retry(job) and job.get("id") not in _retrying
    )
    job["counts"] = {s: sum(1 for c in clips if c["status"] == s) for s in REVIEW_STATES}
    job["counts"]["total"] = len(clips)
    job["title"] = job.get("title") or (manifest.get("source") or {}).get("title")
    job["source_file"] = _source_file(job_dir, job)
    return job, manifest, clips


def list_jobs() -> list:
    if not CLIPS_DIR.exists():
        return []
    jobs = [_job_summary(p)[0] for p in CLIPS_DIR.iterdir() if p.is_dir() and JOB_ID.match(p.name)
            and (p / "job.json").exists()]
    return sorted(jobs, key=lambda j: j.get("id", ""), reverse=True)


def delete_job(job_id: str) -> None:
    with _lock:
        job_dir = _job_dir(job_id)
        job, _, _ = _job_summary(job_dir)
        if job.get("state") not in {"failed", "interrupted", "stopped"}:
            raise BadRequest("Only failed, interrupted, or stopped jobs can be deleted")
        process = _processes.get(job_id)
        worker_alive = process.poll() is None if process is not None else _pid_alive(job.get("pid"))
        if worker_alive:
            raise BadRequest("Wait for the job worker to stop before deleting it")
        try:
            shutil.rmtree(job_dir)
        except OSError as error:
            raise BadRequest(f"Could not delete job files: {error}") from error
        _processes.pop(job_id, None)


def job_detail(job_id: str) -> dict:
    job_dir = _job_dir(job_id)
    job, manifest, clips = _job_summary(job_dir)
    published = read_json(job_dir / "publications.json", {}) or {}
    clips = [{**clip, "publications": published.get(clip["file"], [])} for clip in clips]
    source_file = job.get("source_file")
    source_duration = _source_duration(job_dir, job, manifest) if source_file else None
    log = job_dir / "log.txt"
    tail = log.read_text(encoding="utf-8", errors="replace")[-4000:] if log.exists() else ""
    return {"job": job, "source": manifest.get("source"), "permission": manifest.get("permission"),
            "source_file": source_file, "source_duration": source_duration,
            "clips": clips, "blueprint": load_blueprint(job_dir), "log": tail}


def creator_workflow_data() -> dict:
    root = CLIPS_DIR / "creator-workflows"
    jobs = []
    if root.is_dir():
        for job_dir in root.iterdir():
            if not job_dir.is_dir() or not (job_dir / "job.json").is_file():
                continue
            summary, _, _ = _job_summary(job_dir)
            summary["result"] = read_json(job_dir / "workflow_result.json")
            jobs.append(summary)
    jobs.sort(key=lambda job: job.get("created_at", ""), reverse=True)
    return {"workflows": creator_workflows.list_workflows(), "jobs": jobs[:30]}


def start_creator_workflow(body: dict) -> dict:
    workflow_id = _text(body, "workflow_id", 40, required=True)
    workflow = next((item for item in creator_workflows.WORKFLOWS if item["id"] == workflow_id), None)
    if workflow is None:
        raise BadRequest("Choose a supported creator workflow.")
    brief = _text(body, "brief", 8000, required=True)
    if len(brief) < 20:
        raise BadRequest("The workflow brief must contain at least 20 characters.")
    audience = _text(body, "audience", 200)
    platform = _text(body, "platform", 30) or "general"
    if platform not in {"general", "youtube", "tiktok", "instagram", "facebook", "x"}:
        raise BadRequest("Choose a supported publishing platform.")
    tone = _text(body, "tone", 100)
    provider_body = {
        "llm_provider": _text(body, "llm_provider", 20),
        "llm_model": _text(body, "llm_model", 100),
    }
    environment = _clone_model_environment(provider_body)
    job_id = new_job_id()
    job_dir = CLIPS_DIR / "creator-workflows" / job_id
    job_dir.mkdir(parents=True)
    write_json(job_dir / "job.json", {
        "id": job_id,
        "created_at": now(),
        "kind": "creator_workflow",
        "workflow_id": workflow_id,
        "workflow_name": workflow["name"],
        "source_url": f"Creator workflow: {workflow['name']}",
        "inputs": {"brief": brief, "audience": audience, "platform": platform, "tone": tone},
        "state": "queued",
        "stage": "Starting",
    })
    command = [sys.executable, "-m", "clipper.creator_workflow_cli", str(job_dir)]
    return _spawn(job_id, job_dir, command, env_overrides=environment)


def automation_agent_data() -> dict:
    root = CLIPS_DIR / "automation-agent"
    jobs = []
    if root.is_dir():
        for job_dir in root.iterdir():
            if not job_dir.is_dir() or not (job_dir / "job.json").is_file():
                continue
            summary, _, _ = _job_summary(job_dir)
            summary["result"] = read_json(job_dir / "automation_result.json")
            jobs.append(summary)
    jobs.sort(key=lambda job: job.get("created_at", ""), reverse=True)
    return {"jobs": jobs[:30]}


def start_automation_agent(body: dict) -> dict:
    topic = _text(body, "topic", 1000, required=True)
    if len(topic) < 3:
        raise BadRequest("Enter a topic with at least 3 characters.")
    workflow = _text(body, "workflow", 20) or "automation"
    if workflow not in {"automation", "trend_scout"}:
        raise BadRequest("Choose a supported Automation Agent workflow.")
    workflow_name = "Trend Scout" if workflow == "trend_scout" else "Automation Agent"
    platform = _text(body, "platform", 30) or "youtube"
    if platform not in {"general", "youtube", "tiktok", "instagram", "facebook", "x"}:
        raise BadRequest("Choose a supported publishing platform.")
    video_format = _text(body, "format", 10) or "short"
    if video_format not in {"short", "long"}:
        raise BadRequest("format must be short or long")
    inputs = {
        "topic": topic,
        "audience": _text(body, "audience", 200),
        "platform": platform,
        "tone": _text(body, "tone", 100),
        "trend_notes": _text(body, "trend_notes", 2000),
        "format": video_format,
    }
    environment = _clone_model_environment({
        "llm_provider": _text(body, "llm_provider", 20),
        "llm_model": _text(body, "llm_model", 100),
    })
    job_id = new_job_id()
    job_dir = CLIPS_DIR / "automation-agent" / job_id
    job_dir.mkdir(parents=True)
    write_json(job_dir / "job.json", {
        "id": job_id,
        "created_at": now(),
        "kind": "automation_agent",
        "workflow_name": workflow_name,
        "source_url": f"{workflow_name}: {topic}",
        "inputs": inputs,
        "state": "queued",
        "stage": "Starting",
    })
    command = [sys.executable, "-m", "clipper.automation_agent_cli", str(job_dir)]
    return _spawn(job_id, job_dir, command, env_overrides=environment)


def storage_usage() -> dict:
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        for path in CLIPS_DIR.rglob("*"):
            if path.is_file():
                size += path.stat().st_size
        disk = shutil.disk_usage(CLIPS_DIR)
    except OSError as error:
        raise BadRequest(f"Could not inspect local media storage: {error}") from error
    jobs = list_jobs()
    return {
        "directory": str(CLIPS_DIR),
        "used_bytes": size,
        "free_bytes": disk.free,
        "total_bytes": disk.total,
        "job_count": len(jobs),
        "finished_jobs": sum(job.get("state") == "finished" for job in jobs),
        "recoverable_jobs": sum(job.get("state") in {"failed", "interrupted", "stopped"} for job in jobs),
    }


def cleanup_jobs(body: dict) -> dict:
    job_ids = body.get("job_ids")
    if not isinstance(job_ids, list) or not job_ids or len(job_ids) > 100:
        raise BadRequest("Select between 1 and 100 stopped or failed jobs to remove")
    removed, errors = [], []
    for job_id in job_ids:
        if not isinstance(job_id, str):
            errors.append({"id": "", "error": "Invalid job ID"})
            continue
        try:
            delete_job(job_id)
            removed.append(job_id)
        except BadRequest as error:
            errors.append({"id": job_id, "error": str(error)})
    return {"removed": removed, "errors": errors}


def _source_candidates(job_dir: Path, job: dict) -> list[Path]:
    return ([job_dir / "recording.ts"] if job.get("kind") == "live"
            else sorted(job_dir.glob("source.*")))


def _source_file(job_dir: Path, job: dict) -> str | None:
    if not job.get("source_ready") and not (job_dir / "manifest.json").is_file():
        return None
    return next((path.name for path in _source_candidates(job_dir, job) if path.is_file()), None)


def _source_duration(job_dir: Path, job: dict, manifest: dict) -> float | None:
    source = manifest.get("source") or {}
    duration = source.get("duration") or job.get("source_duration")
    try:
        value = float(duration)
        if value > 0:
            return value
    except (TypeError, ValueError):
        pass
    filename = _source_file(job_dir, job)
    if not filename:
        return None
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json",
             str(job_dir / filename)],
            capture_output=True, text=True, check=True, timeout=15,
        )
        value = float(json.loads(result.stdout)["format"]["duration"])
        return value if value > 0 else None
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None

def source_frame(job_id: str, filename: str, offset_text: str) -> bytes:
    job_dir = _job_dir(job_id)
    job = read_json(job_dir / "job.json", {}) or {}
    manifest = read_json(job_dir / "manifest.json", {}) or {}
    try:
        offset = float(offset_text)
    except (TypeError, ValueError):
        raise BadRequest("Choose a valid preview time")
    if not (offset >= 0 and offset < float("inf")):
        raise BadRequest("Choose a valid preview time")
    if filename == SOURCE_ENTRY:
        clip = None
        source_time = offset
        duration = _source_duration(job_dir, job, manifest)
        if duration is not None and offset > duration:
            raise BadRequest("Preview time must be inside the source video")
    else:
        if not editing.SOURCE_FILE.fullmatch(filename):
            raise BadRequest("Choose an original clip for layout preview")
        clip = next((item for item in manifest.get("clips", []) if item.get("file") == filename), None)
        if clip is None:
            raise BadRequest("unknown clip")
        try:
            clip_duration = float(clip.get("duration", float(clip.get("end", 0)) - float(clip.get("start", 0))))
        except (TypeError, ValueError):
            raise BadRequest("Choose a valid preview time")
        if offset > clip_duration:
            raise BadRequest("Preview time must be inside the selected clip")
        try:
            source_time = float(clip.get("start", 0)) + offset - float(clip.get("source_offset", 0))
        except (TypeError, ValueError):
            raise BadRequest("Choose a valid preview time")

    source_name = clip.get("source_file") if clip else None
    if source_name and (not isinstance(source_name, str) or Path(source_name).name != source_name):
        raise BadRequest("The selected source section is unavailable")
    source_name = source_name or _source_file(job_dir, job)
    source = (job_dir / source_name).resolve() if source_name else None
    if source is None or source.parent != job_dir.resolve():
        raise BadRequest("The original source video is unavailable")
    try:
        result = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", f"{source_time:.3f}", "-i", str(source),
             "-frames:v", "1", "-vf", "scale=960:-2:force_original_aspect_ratio=decrease",
             "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
            capture_output=True, check=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise BadRequest("FFmpeg could not extract a source preview frame") from error
    if not result.stdout:
        raise BadRequest("No source frame was available at that time")
    return result.stdout


def start_job(body: dict, reserved_job_id: str | None = None) -> dict:
    mode = body.get("mode")
    if mode not in ("video", "live", "clone", "create"):
        raise BadRequest("mode must be video, live, clone or create")
    retried_from = _retry_parent(body)
    if mode == "create":
        return start_create(body, reserved_job_id)
    clone_environment = _clone_model_environment(body) if mode == "clone" else None
    ai_environment = _ai_environment(body) if mode in {"video", "live"} else {}
    url = _url(body)
    creator_id = _text(body, "creator_id", 20)
    creator_profile = next((item for item in load_creators() if item.get("id") == creator_id), None)
    permission = _text(body, "permission", 300)
    if mode != "clone" and not permission and creator_profile:
        permission = str(creator_profile.get("permission") or "")
    if mode != "clone" and not permission:
        raise BadRequest("permission is required")
    topic = _text(body, "topic", 300, required=mode == "clone")
    direction = _text(body, "direction", 1000)
    creator = _text(body, "creator", 100) or str((creator_profile or {}).get("name") or "")
    niche = _text(body, "niche", 100) or str((creator_profile or {}).get("niche") or "")
    model = _text(body, "model", 40)
    captions, caption_style = _caption_settings(body) if mode in ("video", "live") else (True, "karaoke")
    requested_template = _text(body, "template_id", 40) or str((creator_profile or {}).get("template_id") or "classic")
    template = _template(requested_template) if mode in {"video", "live"} else {}
    variant_mode = _text(body, "variant_mode", 20) or "full"
    if mode == "clone" and variant_mode not in ("full", "hook_test"):
        raise BadRequest("variant_mode must be full or hook_test")
    if model and not re.fullmatch(r"[a-z0-9.\-]+", model):
        raise BadRequest("model must be a whisper size like base or small")

    if mode == "video":
        shorts = _int(body, "shorts", SHORTS_MAX_COUNT, SHORTS_MIN_COUNT, SHORTS_MAX_COUNT)
        long = _int(body, "long", 1, 1, 1)
        processing_mode = _text(body, "processing_mode", 10) or "full"
        if processing_mode not in ("fast", "full"):
            raise BadRequest("processing_mode must be fast or full")
        max_height = _int(body, "max_height", 1080, 144, 4320)
    else:
        shorts = _int(body, "shorts", 5, 0, 20)
        long = _int(body, "long", 1, 0, 5)
        processing_mode = "full"
        max_height = 1080

    retry_spec = None
    if mode == "video":
        retry_spec = {
            "mode": "video", "url": url, "permission": permission, "creator": creator, "niche": niche,
            "model": model, "shorts": shorts, "long": long, "processing_mode": processing_mode,
            "max_height": max_height, "captions": captions, "caption_style": caption_style,
            "template_id": requested_template,
            "ai_provider": ai_environment.get("CLIPPER_AI_PROVIDER", "auto"),
        }
    elif mode == "clone":
        minimum, maximum = (2, 100) if variant_mode == "hook_test" else (1, 10)
        variants = _int(body, "variants", 3, minimum, maximum)
        retry_spec = {
            "mode": "clone", "url": url, "topic": topic, "direction": direction,
            "variant_mode": variant_mode, "variants": variants,
            "niche": niche, "model": model,
            "llm_provider": (clone_environment or {}).get("CLIPPER_LLM_PROVIDER", "gemini"),
            "llm_model": _text(body, "llm_model", 100)
            or (clone_environment or {}).get("CLIPPER_OLLAMA_MODEL")
            or (clone_environment or {}).get("CLIPPER_FREELLMAPI_MODEL", "auto"),
        }

    job_id = _job_id_for_start(reserved_job_id)
    job_dir = CLIPS_DIR / job_id
    job_dir.mkdir(parents=True)
    write_json(job_dir / "job.json", {"id": job_id, "created_at": now(), "kind": mode, "source_url": url,
                                       "creator": creator, "niche": niche, "permission": permission,
                                       "template": template,
                                       "retry": retry_spec, "retried_from": retried_from,
                                       "options": {"captions": captions, "caption_style": caption_style,
                                                   "shorts": shorts, "long": long,
                                                   "live_shorts": _int(body, "live_shorts", 1, 0, 5)
                                                   if mode == "live" else 0},
                                       "state": "queued", "stage": "Starting"})

    command = [sys.executable, "-m", "clipper", url, f"--job-id={job_id}", f"--out={CLIPS_DIR}",
               f"--shorts={shorts}", f"--long={long}"]
    if mode == "video":
        command.append(f"--max-height={max_height}")
        if processing_mode == "fast":
            command.append("--fast")
    if mode in ("video", "live"):
        command.extend(["--captions" if captions else "--no-captions", f"--caption-style={caption_style}"])
        command.append(f"--ai-provider={ai_environment.get('CLIPPER_AI_PROVIDER', 'auto')}")
    if permission:
        command.append(f"--permission={permission}")
    if creator:
        command.append(f"--creator={creator}")
    if niche:
        command.append(f"--niche={niche}")
    if model:
        command.append(f"--model={model}")
    if mode == "live":
        command += ["--live", f"--live-shorts={_int(body, 'live_shorts', 1, 0, 5)}"]
    if mode == "clone":
        command += [f"--clone-topic={topic}", f"--variant-mode={variant_mode}",
                    f"--clone-direction={direction}",
                    f"--variants={variants}"]

    return _spawn(job_id, job_dir, command, env_overrides={**(clone_environment or {}), **ai_environment})


def start_upload(handler, reserved_job_id: str | None = None) -> dict:
    params = parse_qs(urlparse(handler.path).query, keep_blank_values=True)
    body = {key: values[0] for key, values in params.items()}
    mode = body.get("mode", "video")
    if mode not in ("video", "clone"):
        raise BadRequest("Upload is available for finished videos and clone references")
    retried_from = _retry_parent(body)
    is_clone = mode == "clone"
    clone_environment = _clone_model_environment(body) if is_clone else None
    ai_environment = _ai_environment(body) if not is_clone else {}
    if not is_clone:
        shorts = _int(body, "shorts", SHORTS_MAX_COUNT, SHORTS_MIN_COUNT, SHORTS_MAX_COUNT)
        long = _int(body, "long", 1, 1, 1)
        processing_mode = _text(body, "processing_mode", 10) or "full"
        if processing_mode not in ("fast", "full"):
            raise BadRequest("processing_mode must be fast or full")
    else:
        processing_mode = "full"
    captions, caption_style = _caption_settings(body) if not is_clone else (True, "karaoke")
    creator_id = _text(body, "creator_id", 20)
    creator_profile = next((item for item in load_creators() if item.get("id") == creator_id), None)
    template_id = _text(body, "template_id", 40) or str((creator_profile or {}).get("template_id") or "classic")
    template = _template(template_id) if not is_clone else {}
    permission = _text(body, "permission", 300)
    if not is_clone and not permission and creator_profile:
        permission = str(creator_profile.get("permission") or "")
    if not is_clone and not permission:
        raise BadRequest("permission is required")
    creator = _text(body, "creator", 100) or str((creator_profile or {}).get("name") or "")
    niche = _text(body, "niche", 100) or str((creator_profile or {}).get("niche") or "")
    model = _text(body, "model", 40)
    if model and not re.fullmatch(r"[a-z0-9.\-]+", model):
        raise BadRequest("model must be a whisper size like base or small")
    topic = _text(body, "topic", 300, required=is_clone)
    direction = _text(body, "direction", 1000)
    variant_mode = _text(body, "variant_mode", 20) or "full"
    if is_clone and variant_mode not in ("full", "hook_test"):
        raise BadRequest("variant_mode must be full or hook_test")

    filename = _text(body, "filename", 240, required=True)
    filename = Path(filename.replace("\\", "/")).name
    extension = Path(filename).suffix.lower()
    if extension not in UPLOAD_EXTENSIONS:
        raise BadRequest("Choose an MP4, MOV, MKV, WebM, M4V or AVI video")
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        raise BadRequest("The video upload size is invalid")
    if length <= 0:
        raise BadRequest("The selected video is empty")
    if length > MAX_UPLOAD_BYTES:
        raise BadRequest("Videos must be 4 GB or smaller")

    job_id = _job_id_for_start(reserved_job_id)
    job_dir = CLIPS_DIR / job_id
    destination = job_dir / f"{'reference' if is_clone else 'source'}{extension}"
    try:
        CLIPS_DIR.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(CLIPS_DIR).free < length:
            raise BadRequest("There is not enough free disk space for this video")
        job_dir.mkdir()
        remaining = length
        with destination.open("wb") as video:
            while remaining:
                chunk = handler.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise BadRequest("The video upload ended before the file was complete")
                video.write(chunk)
                remaining -= len(chunk)

        if is_clone:
            minimum, maximum = (2, 100) if variant_mode == "hook_test" else (1, 10)
            variants = _int(body, "variants", 3, minimum, maximum)
            retry_spec = {
                "mode": "clone", "source_file": destination.name, "filename": filename,
                "topic": topic, "direction": direction, "variant_mode": variant_mode, "variants": variants,
                "niche": niche, "model": model,
                "llm_provider": (clone_environment or {}).get("CLIPPER_LLM_PROVIDER", "gemini"),
                "llm_model": _text(body, "llm_model", 100)
                or (clone_environment or {}).get("CLIPPER_OLLAMA_MODEL")
                or (clone_environment or {}).get("CLIPPER_FREELLMAPI_MODEL", "auto"),
            }
            job = {"id": job_id, "created_at": now(), "kind": "clone",
                   "source_url": f"Uploaded: {filename}", "title": Path(filename).stem,
                   "retry": retry_spec, "retried_from": retried_from,
                   "state": "queued", "stage": "Starting"}
        else:
            retry_spec = {
                "mode": "video", "source_file": destination.name, "filename": filename,
                "permission": permission, "creator": creator, "niche": niche, "model": model,
                "shorts": shorts, "long": long, "processing_mode": processing_mode,
                "captions": captions, "caption_style": caption_style, "template_id": template_id,
                "ai_provider": ai_environment.get("CLIPPER_AI_PROVIDER", "auto"),
            }
            job = {"id": job_id, "created_at": now(), "kind": "video", "source_url": f"Uploaded: {filename}",
                   "title": Path(filename).stem, "creator": creator, "niche": niche, "permission": permission,
                   "source_ready": True,
                   "template": template,
                   "options": {"captions": captions, "caption_style": caption_style},
                   "retry": retry_spec, "retried_from": retried_from,
                   "state": "queued", "stage": "Starting"}
        write_json(job_dir / "job.json", job)
        command = [sys.executable, "-m", "clipper", str(destination), f"--job-id={job_id}", f"--out={CLIPS_DIR}"]
        if is_clone:
            command += [f"--clone-topic={topic}", f"--clone-direction={direction}",
                        f"--variant-mode={variant_mode}", f"--variants={variants}"]
        else:
            command += [f"--shorts={shorts}", f"--long={long}", f"--permission={permission}"]
            command += ["--captions" if captions else "--no-captions", f"--caption-style={caption_style}"]
            command.append(f"--ai-provider={ai_environment.get('CLIPPER_AI_PROVIDER', 'auto')}")
            if processing_mode == "fast":
                command.append("--fast")
        if creator:
            command.append(f"--creator={creator}")
        if niche:
            command.append(f"--niche={niche}")
        if model:
            command.append(f"--model={model}")
        return _spawn(job_id, job_dir, command, env_overrides={**(clone_environment or {}), **ai_environment})
    except OSError as error:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise BadRequest("Could not save the uploaded video. Check free disk space and try again.") from error
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise


def recover_live_job(job_id: str) -> dict:
    source_dir = _job_dir(job_id)
    original = read_json(source_dir / "job.json", {}) or {}
    if original.get("kind") != "live":
        raise BadRequest("Only live recordings can be recovered")
    if original.get("state") in ACTIVE and _pid_alive(original.get("pid")):
        raise BadRequest("Stop the live worker before recovering its recording")
    recording = source_dir / "recording.ts"
    if not recording.is_file() or recording.stat().st_size == 0:
        raise BadRequest("No recoverable live recording was found")
    if _pid_alive(original.get("recorder_pid")):
        raise BadRequest("The recorder is still writing; stop the live job and retry recovery")
    manifest = read_json(source_dir / "manifest.json", {}) or {}
    permission = str(manifest.get("permission") or original.get("permission") or "")
    if not permission:
        raise BadRequest("The original permission record is missing; recovery cannot proceed")
    new_id = new_job_id()
    job_dir = CLIPS_DIR / new_id
    job_dir.mkdir()
    title = f"Recovered recording · {original.get('title') or original.get('creator') or job_id}"
    template = manifest.get("template") or original.get("template") or BUILTIN_TEMPLATES[0]
    job = {
        "id": new_id,
        "created_at": now(),
        "kind": "video",
        "source_url": f"Recovered live recording: {job_id}",
        "title": title,
        "creator": original.get("creator", ""),
        "permission": permission,
        "template": template,
        "state": "queued",
        "stage": "Recovering recorded footage",
        "recovered_from": job_id,
    }
    write_json(job_dir / "job.json", job)
    command = [
        sys.executable, "-m", "clipper", str(recording), f"--job-id={new_id}",
        f"--out={CLIPS_DIR}", f"--shorts={SHORTS_MAX_COUNT}", "--long=1", "--fast",
        f"--permission={permission}", "--ai-provider=local",
        "--max-height=1080",
    ]
    if original.get("creator"):
        command.append(f"--creator={original['creator']}")
    if original.get("niche"):
        command.append(f"--niche={original['niche']}")
    options = original.get("options") or {}
    command.append("--captions" if options.get("captions", True) else "--no-captions")
    command.append(f"--caption-style={options.get('caption_style') or 'karaoke'}")
    return _spawn(new_id, job_dir, command)


def _spawn(job_id: str, job_dir: Path, command: list, env_overrides: dict | None = None) -> dict:
    log = open(job_dir / "log.txt", "ab")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
           "HF_HUB_DISABLE_SYMLINKS_WARNING": "1"}
    if env_overrides:
        env.update(env_overrides)
    process = subprocess.Popen(
        command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=env,
        start_new_session=os.name != "nt",
    )
    log.close()
    _processes[job_id] = process
    return {"id": job_id}


def start_create(body: dict, reserved_job_id: str | None = None) -> dict:
    source = body.get("source")
    if source not in ("script", "idea", "clone"):
        raise BadRequest("source must be script, idea or clone")
    retried_from = _retry_parent(body)
    fmt = body.get("format") if body.get("format") in ("short", "long") else "short"
    look = body.get("look") if body.get("look") in LOOKS else "documentary"
    voice = _text(body, "voice", 60) or "en-US-AndrewNeural"
    if not re.fullmatch(r"[\w .-]+", voice):
        raise BadRequest("invalid voice name")
    niche = _text(body, "niche", 100)

    job_id = _job_id_for_start(reserved_job_id)
    job_dir = CLIPS_DIR / job_id
    variant = 1
    if source == "clone":
        clone_id = _text(body, "clone_job", 40, required=True)
        blueprint_path = CLIPS_DIR / clone_id / "blueprint.json"
        if not JOB_ID.match(clone_id) or not blueprint_path.exists():
            raise BadRequest("unknown clone job")
        blueprint = read_json(blueprint_path) or {}
        variant_count = len(blueprint.get("variants") or [])
        variant = _int(body, "variant", 1, 1, max(variant_count, 1))
        target = clone_id
        label = f"Clone {clone_id} variant {variant}"
        retry_spec = {
            "mode": "create", "source": "clone", "clone_job": clone_id, "variant": variant,
            "format": fmt, "look": look, "voice": voice, "niche": niche,
            "match_reference": str(body.get("match_reference") or "").lower() in ("true", "1", "on"),
        }
    else:
        text = str(body.get("text") or "").strip()[:60_000]
        if len(text) < 20:
            raise BadRequest("write a script or idea of at least a sentence")
        job_dir.mkdir(parents=True)
        (job_dir / "input.txt").write_text(text, encoding="utf-8")
        target = str(job_dir / "input.txt")
        label = text[:80]
        retry_spec = {
            "mode": "create", "source": source, "input_file": "input.txt",
            "format": fmt, "look": look, "voice": voice, "niche": niche,
        }
    job_dir.mkdir(parents=True, exist_ok=True)
    write_json(job_dir / "job.json", {"id": job_id, "created_at": now(), "kind": "create", "source_url": label,
                                       "retry": retry_spec, "retried_from": retried_from,
                                       "state": "queued", "stage": "Starting"})
    command = [sys.executable, "-m", "clipper", target, f"--create={source}", f"--job-id={job_id}",
               f"--out={CLIPS_DIR}", f"--format={fmt}", f"--look={look}", f"--voice={voice}",
               f"--variant={variant}"]
    if source == "clone" and str(body.get("match_reference") or "").lower() in ("true", "1", "on"):
        command.append("--match-reference-style")
    if niche:
        command.append(f"--niche={niche}")
    return _spawn(job_id, job_dir, command)


def _launch_retry(source_dir: Path, spec: dict, parent_id: str, retry_id: str) -> dict:
    mode = spec["mode"]
    body = {key: value for key, value in spec.items() if key not in {"mode", "source_file", "filename"}}
    body["retry_of"] = parent_id
    if spec.get("source_file"):
        source_file = spec["source_file"]
        source_path = source_dir / source_file
        if not source_path.is_file():
            raise BadRequest("The original uploaded source is missing; this job cannot be retried")
        query = {"mode": mode, "filename": spec.get("filename") or source_file, **body}
        content_length = source_path.stat().st_size
        with source_path.open("rb") as video:
            handler = SimpleNamespace(
                path=f"/api/upload?{urlencode(query)}",
                headers={"Content-Length": str(content_length)},
                rfile=video,
            )
            return start_upload(handler, retry_id)
    if mode == "create":
        source = body.get("source")
        if source in ("script", "idea"):
            input_file = spec.get("input_file")
            try:
                body["text"] = (source_dir / input_file).read_text(encoding="utf-8")
            except OSError as error:
                raise BadRequest("The original script is missing; this job cannot be retried") from error
        return start_create(body, retry_id)
    body["mode"] = mode
    return start_job(body, retry_id)


def retry_job(job_id: str) -> dict:
    with _lock:
        source_dir = _job_dir(job_id)
        original = read_json(source_dir / "job.json", {}) or {}
        if original.get("kind") == "live":
            raise BadRequest("Live recordings use Recover recording; they cannot be retried as clipping jobs")
        if original.get("state") in ACTIVE:
            if _worker_alive(original):
                raise BadRequest("The worker is still running; retry is disabled to prevent duplicate work")
            update_job(source_dir, state="interrupted",
                       stage="The worker stopped unexpectedly; ready to retry")
            original = read_json(source_dir / "job.json", {}) or {}
        if original.get("state") not in RECOVERABLE:
            raise BadRequest("Only failed, interrupted, or stopped jobs can be retried")
        if _worker_alive(original):
            raise BadRequest("The worker is still running; retry is disabled to prevent duplicate work")

        spec = _retry_spec(source_dir, original)
        if spec is None:
            raise BadRequest("This job is missing retry information or its original source")
        if _has_active_retry(original):
            raise BadRequest("A retry of this job is already running")

        try:
            retry_count = int(original.get("retry_count") or 0) + 1
        except (TypeError, ValueError) as error:
            raise BadRequest("The stored retry count is invalid; this job cannot be retried") from error
        retry_id = new_job_id()
        if not isinstance(retry_id, str) or not JOB_ID.fullmatch(retry_id):
            raise RuntimeError("The retry could not reserve a valid job ID")
        update_job(source_dir, pending_retry_id=retry_id)
        _retrying.add(job_id)
        try:
            result = _launch_retry(source_dir, spec, job_id, retry_id)
            if result.get("id") != retry_id:
                raise RuntimeError("The retry did not return a valid job ID")
            update_job(source_dir, pending_retry_id=None, last_retry_id=retry_id, retry_count=retry_count)
            return {"id": retry_id, "retried_from": job_id}
        finally:
            if not (CLIPS_DIR / retry_id / "job.json").is_file():
                update_job(source_dir, pending_retry_id=None)
            _retrying.discard(job_id)


def stop_job(job_id: str) -> None:
    job_dir = _job_dir(job_id)
    job = read_json(job_dir / "job.json", {})
    if job.get("kind") == "live":
        # The live worker finishes the recording and still makes the long clips.
        (job_dir / STOP_FILE).write_text(now(), encoding="utf-8")
        update_job(job_dir, state="stopping", stage="Stopping after the current step")
        return
    process = _processes.get(job_id)
    pid = job.get("pid") or (process.pid if process is not None else None)
    if _pid_alive(pid):
        if os.name == "nt":
            result = subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                check=False, capture_output=True, text=True, timeout=15,
            )
            if result.returncode and _pid_alive(pid):
                raise RuntimeError(result.stderr.strip() or f"Could not stop worker process {pid}.")
        else:
            try:
                os.killpg(int(pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
    update_job(job_dir, state="stopped", stage="Stopped")


def review_clip(job_id: str, body: dict) -> None:
    job_dir = _job_dir(job_id)
    file, status = _text(body, "file", 40), _text(body, "status", 20)
    if not CLIP_FILE.match(file) or status not in REVIEW_STATES:
        raise BadRequest("invalid review")
    with _lock:
        review = read_json(job_dir / "review.json", {})
        review[file] = status
        write_json(job_dir / "review.json", review)


def publish_clip(job_id: str, body: dict) -> dict:
    job_dir = _job_dir(job_id)
    job, _, clips = _job_summary(job_dir)
    if job.get("state") != "finished":
        raise BadRequest("Wait for clipping to finish before publishing")
    filename = _text(body, "file", 40, required=True)
    if not CLIP_FILE.fullmatch(filename):
        raise BadRequest("unknown clip")
    clip = next((item for item in clips if item.get("file") == filename), None)
    if clip is None:
        raise BadRequest("unknown clip")
    if clip.get("status") != "approved":
        raise BadRequest("Approve this clip before publishing")

    platforms = body.get("platforms")
    allowed = {"youtube", "instagram", "facebook", "x", "tiktok"}
    if not isinstance(platforms, list):
        raise BadRequest("Select at least one platform")
    platforms = list(dict.fromkeys(platform for platform in platforms if platform in allowed))
    if not platforms:
        raise BadRequest("Select at least one supported platform")
    title = _text(body, "title", 100, required=True)
    caption = _text(body, "caption", 5000)
    privacy = _text(body, "privacy", 20) or "private"
    if privacy not in {"private", "unlisted", "public"}:
        raise BadRequest("YouTube privacy must be private, unlisted, or public")

    configured = publishing.publishing_status()
    video = (job_dir / filename).resolve()
    if job_dir.resolve() not in video.parents or not video.is_file():
        raise BadRequest("The selected clip file is missing")

    results = []
    for platform in platforms:
        if not configured[platform]["configured"]:
            results.append({"platform": platform, "ok": False,
                            "error": configured[platform]["message"]})
            continue
        if platform == "facebook" and clip.get("duration", 0) > 90:
            results.append({"platform": platform, "ok": False,
                            "error": "Facebook Reels must be 90 seconds or shorter"})
            continue
        try:
            published = publishing.publish_video(platform, video, title, caption, privacy)
            results.append({"platform": platform, "ok": True, **published})
        except Exception as error:
            results.append({"platform": platform, "ok": False, "error": str(error)[:500]})

    successful = [result for result in results if result["ok"]]
    if successful:
        with _lock:
            history = read_json(job_dir / "publications.json", {}) or {}
            entries = history.setdefault(filename, [])
            entries.extend({"platform": result["platform"], "url": result["url"],
                            "title": title, "created_at": now()} for result in successful)
            write_json(job_dir / "publications.json", history)
    return {"results": results}


def schedule_clip(job_id: str, body: dict) -> dict:
    job_dir = _job_dir(job_id)
    job, _, clips = _job_summary(job_dir)
    if job.get("state") != "finished":
        raise BadRequest("Wait for clipping to finish before scheduling")
    filename = _text(body, "file", 40, required=True)
    if not CLIP_FILE.fullmatch(filename):
        raise BadRequest("unknown clip")
    clip = next((item for item in clips if item.get("file") == filename), None)
    if clip is None:
        raise BadRequest("unknown clip")
    if clip.get("status") != "approved":
        raise BadRequest("Approve this clip before scheduling")
    platforms = body.get("platforms")
    allowed = {"youtube", "instagram", "facebook", "x", "tiktok"}
    if not isinstance(platforms, list) or not platforms:
        raise BadRequest("Select at least one platform")
    if any(not isinstance(platform, str) or platform not in allowed for platform in platforms):
        raise BadRequest("Select supported publishing platforms")
    platforms = list(dict.fromkeys(platforms))
    creator_name = str(job.get("creator") or "")
    creator_profile = next((item for item in load_creators()
                            if str(item.get("name", "")).casefold() == creator_name.casefold()), None)
    creator_platforms = (creator_profile or {}).get("platforms") or []
    if creator_platforms and set(platforms) - set(creator_platforms):
        raise BadRequest("Selected platforms are not enabled for this creator")
    configured = publishing.publishing_status()
    unavailable = [platform for platform in platforms if not configured[platform]["configured"]]
    if unavailable:
        raise BadRequest("Configure these platforms in Agenttube first: " + ", ".join(unavailable))
    if "facebook" in platforms and clip.get("duration", 0) > 90:
        raise BadRequest("Facebook Reels must be 90 seconds or shorter")
    title = _text(body, "title", 100, required=True)
    caption = _text(body, "caption", 5000)
    raw_platform_content = body.get("platform_content", {})
    if not isinstance(raw_platform_content, dict):
        raise BadRequest("platform_content must be an object")
    platform_content = {}
    for platform, content in raw_platform_content.items():
        if platform not in platforms:
            raise BadRequest("Per-platform copy must match a selected platform")
        if not isinstance(content, dict) or set(content) - {"title", "caption"}:
            raise BadRequest("Per-platform copy must contain only title and caption text")
        normalized = {}
        for key, limit in (("title", 100), ("caption", 5000)):
            value = content.get(key, "")
            if not isinstance(value, str):
                raise BadRequest(f"Per-platform {key} must be text")
            value = value.strip()
            if len(value) > limit:
                raise BadRequest(f"Per-platform {key} must be {limit} characters or fewer")
            if value:
                normalized[key] = value
        if normalized:
            platform_content[platform] = normalized
    privacy = _text(body, "privacy", 20) or "public"
    if privacy not in {"private", "unlisted", "public"}:
        raise BadRequest("YouTube privacy must be private, unlisted, or public")
    scheduled_text = _text(body, "scheduled_at", 50, required=True)
    try:
        scheduled_at = datetime.fromisoformat(scheduled_text.replace("Z", "+00:00"))
    except ValueError as error:
        raise BadRequest("Choose a valid publication date and time") from error
    if scheduled_at.tzinfo is None or scheduled_at <= datetime.now(timezone.utc):
        raise BadRequest("Choose a future publication time with a timezone")
    video = (job_dir / filename).resolve()
    if job_dir.resolve() not in video.parents or not video.is_file():
        raise BadRequest("The selected clip file is missing")
    daily_cap = _int(body, "daily_cap", 0, 0, 100) if "daily_cap" in body else (
        _int(creator_profile, "daily_cap", 0, 0, 100) if creator_profile else None
    )
    spacing_minutes = _int(body, "spacing_minutes", 0, 0, 10080) if "spacing_minutes" in body else (
        _int(creator_profile, "spacing_minutes", 0, 0, 10080) if creator_profile else None
    )
    try:
        return post_scheduler.schedule_post(
            job_id, job.get("title") or filename, filename, platforms, title, caption, privacy,
            scheduled_at, daily_cap=daily_cap, spacing_minutes=spacing_minutes,
            platform_content=platform_content,
        )
    except ValueError as error:
        raise BadRequest(str(error)) from error


def trypost_post(job_id: str, body: dict) -> dict:
    job_dir = _job_dir(job_id)
    job, _, clips = _job_summary(job_dir)
    if job.get("state") != "finished":
        raise BadRequest("Wait for clipping to finish before sending to TryPost")
    filename = _text(body, "file", 40, required=True)
    if not CLIP_FILE.fullmatch(filename):
        raise BadRequest("unknown clip")
    clip = next((item for item in clips if item.get("file") == filename), None)
    if clip is None:
        raise BadRequest("unknown clip")
    if clip.get("status") != "approved":
        raise BadRequest("Approve this clip before sending it to TryPost")
    media_format = clip.get("format")
    if media_format not in {"short", "long"}:
        raise BadRequest("Unsupported video format")

    account_ids = body.get("social_account_ids")
    if not isinstance(account_ids, list) or not account_ids:
        raise BadRequest("Select at least one TryPost account")
    content_types = body.get("content_types")
    if content_types is not None and not isinstance(content_types, dict):
        raise BadRequest("Invalid TryPost content formats")
    title = _text(body, "title", 100, required=True)
    caption = _text(body, "caption", 5000)
    status = _text(body, "status", 20) or "draft"
    if status not in {"draft", "scheduled", "publishing"}:
        raise BadRequest("Choose draft, scheduled, or publish now")
    scheduled_at = _text(body, "scheduled_at", 50)
    scheduled_times = body.get("scheduled_times")
    if status == "scheduled":
        if isinstance(scheduled_times, dict):
            schedule_by_account = {str(account_id): scheduled_times.get(str(account_id)) for account_id in account_ids}
        elif scheduled_at:
            schedule_by_account = {str(account_id): scheduled_at for account_id in account_ids}
        else:
            raise BadRequest("Choose a publication time for every selected account")
        for value in schedule_by_account.values():
            if not isinstance(value, str):
                raise BadRequest("Choose a publication time for every selected account")
            try:
                scheduled = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as error:
                raise BadRequest("Choose a valid publication date and time") from error
            if scheduled.tzinfo is None or scheduled <= datetime.now(timezone.utc):
                raise BadRequest("Choose a future publication time with a timezone")
        scheduled_times = schedule_by_account
    privacy = _text(body, "privacy", 20) or "public"
    video = (job_dir / filename).resolve()
    if job_dir.resolve() not in video.parents or not video.is_file():
        raise BadRequest("The selected clip file is missing")

    try:
        created = publishing.handoff_to_trypost(
            video, title, caption, account_ids, status=status,
            scheduled_at=scheduled_at or None, privacy=privacy, media_format=media_format,
            scheduled_times=scheduled_times, content_types=content_types,
        )
    except Exception as error:
        raise BadRequest(str(error)[:500]) from error
    with _lock:
        history = read_json(job_dir / "publications.json", {}) or {}
        entries = history.setdefault(filename, [])
        entries.extend({"platform": destination["platform"], "service": "TryPost",
                "url": created["url"], "id": destination["id"],
                        "title": f"{destination['platform'].title()} {status}: {title}",
                        "status": status, "created_at": now()}
                   for destination in created["destinations"])
        write_json(job_dir / "publications.json", history)
    return {"ok": True, **created}


def youtube_post(job_id: str, body: dict) -> dict:
    job_dir = _job_dir(job_id)
    job, _, clips = _job_summary(job_dir)
    if job.get("state") != "finished":
        raise BadRequest("Wait for clipping to finish before sending to YouTube")
    filename = _text(body, "file", 40, required=True)
    if not CLIP_FILE.fullmatch(filename):
        raise BadRequest("unknown clip")
    clip = next((item for item in clips if item.get("file") == filename), None)
    if clip is None:
        raise BadRequest("unknown clip")
    if clip.get("status") != "approved":
        raise BadRequest("Approve this video before sending it to YouTube")
    if clip.get("format") != "long":
        raise BadRequest("Use TryPost for YouTube Shorts")
    configured = publishing.publishing_status()["youtube"]
    if not configured["configured"]:
        raise BadRequest(configured["message"])

    title = _text(body, "title", 100, required=True)
    caption = _text(body, "caption", 5000)
    status = _text(body, "status", 20) or "draft"
    if status not in {"draft", "scheduled", "publishing"}:
        raise BadRequest("Choose draft, scheduled, or publish now")
    scheduled_at = _text(body, "scheduled_at", 50)
    if status == "scheduled":
        try:
            scheduled = datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
        except ValueError as error:
            raise BadRequest("Choose a valid publication date and time") from error
        if scheduled.tzinfo is None or scheduled <= datetime.now(timezone.utc):
            raise BadRequest("Choose a future publication time with a timezone")
    privacy = _text(body, "privacy", 20) or "private"
    if privacy not in {"private", "unlisted", "public"}:
        raise BadRequest("YouTube privacy must be private, unlisted, or public")
    video = (job_dir / filename).resolve()
    if job_dir.resolve() not in video.parents or not video.is_file():
        raise BadRequest("The selected video file is missing")

    upload_privacy = "private" if status in {"draft", "scheduled"} else privacy
    publish_at = scheduled_at if status == "scheduled" else None
    try:
        uploaded = publishing.publish_video(
            "youtube", video, title, caption, upload_privacy, scheduled_at=publish_at,
        )
    except Exception as error:
        raise BadRequest(str(error)[:500]) from error
    result_status = "uploaded privately (draft)" if status == "draft" else "scheduled" if status == "scheduled" else (
        "published" if privacy == "public" else f"uploaded {privacy}"
    )
    with _lock:
        history = read_json(job_dir / "publications.json", {}) or {}
        entries = history.setdefault(filename, [])
        entries.append({"platform": "youtube", "url": uploaded["url"], "id": uploaded.get("id"),
                       "title": f"{result_status}: {title}", "status": result_status, "created_at": now()})
        write_json(job_dir / "publications.json", history)
    return {"ok": True, **uploaded, "status": result_status}


# ── HTTP ────────────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    server_version = "ClipStudio"

    def log_message(self, *args):
        pass

    def _trusted(self) -> bool:
        # Blocks DNS-rebinding and cross-site requests to this local server.
        if self.headers.get("Host") not in ALLOWED_HOSTS:
            return False
        origin = self.headers.get("Origin")
        return origin is None or urlparse(origin).netloc in ALLOWED_HOSTS

    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data, status: int = 200) -> None:
        self._send(status, json.dumps(data).encode(), "application/json")

    def _body(self) -> dict:
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            raise BadRequest("expected JSON")
        length = int(self.headers.get("Content-Length") or 0)
        if length > 200_000:
            raise BadRequest("request too large")
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise BadRequest("expected a JSON object")
        return data

    def do_GET(self):
        if not self._trusted():
            return self._send(403, b"Forbidden", "text/plain")
        path = urlparse(self.path).path
        try:
            if path == "/":
                return self._send(302, b"", "text/plain", {"Location": CLIPIT_URL})
            if path == "/api/whisper/status":
                return self._json(transcription.status())
            if path == "/api/agent-hub/paperclip-status":
                params = parse_qs(urlparse(self.path).query, keep_blank_values=True)
                return self._json(paperclip_health_status(params.get("url", [""])[0]))
            if path == "/api/creators":
                return self._json(load_creators())
            if path == "/api/templates":
                return self._json(list_templates())
            if path == "/api/campaigns":
                return self._json(load_campaigns())
            if path == "/api/campaigns/discovery":
                refresh = parse_qs(urlparse(self.path).query).get("refresh") == ["1"]
                return self._json(discover_campaigns(force_refresh=refresh))
            if path == "/api/storage":
                return self._json(storage_usage())
            if path == "/api/ai/status":
                return self._json(moments.ai_status())
            if path == "/api/publishing/instagram/callback":
                params = parse_qs(urlparse(self.path).query, keep_blank_values=True)
                try:
                    publishing.finish_instagram_oauth(
                        params.get("code", [""])[0],
                        params.get("state", [""])[0],
                        params.get("error", [""])[0],
                    )
                    return self._send(302, b"", "text/plain; charset=utf-8",
                                      {"Location": f"{CLIPIT_URL}/?publishing=instagram-connected"})
                except (RuntimeError, publishing.requests.RequestException) as error:
                    message = str(error)
                    status = 400
                    heading = "Could not connect account"
                    heading = "Could not connect account"
                page = (
                    "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\">"
                    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                    f"<title>{heading} · CLIPIT</title><body style=\"font:16px system-ui;max-width:640px;margin:12vh auto;padding:24px\">"
                    f"<h1>{heading}</h1><p>{html_escape(message)}</p>"
                    "<p>You can close this tab and return to CLIPIT.</p>"
                    "<p><a href=\"/\">Return to CLIPIT</a></p></body></html>"
                ).encode("utf-8")
                return self._send(status, page, "text/html; charset=utf-8")
            if path == "/api/publishing/status":
                return self._json(publishing.publishing_status())
            if path == "/api/scheduled-posts":
                return self._json(post_scheduler.list_posts())
            if path == "/api/jobs":
                return self._json(list_jobs())
            if path == "/api/creator-workflows":
                return self._json(creator_workflow_data())
            if path == "/api/automation-agent":
                return self._json(automation_agent_data())
            if path == "/api/downloads":
                return self._json(download_queue.list_downloads())
            match = re.fullmatch(r"/api/downloads/([\w-]+)/file", path)
            if match:
                return self._download_media(match.group(1))
            match = re.fullmatch(r"/api/jobs/([\w-]+)/frame", path)
            if match:
                params = parse_qs(urlparse(self.path).query)
                filename = params.get("file", [""])[0]
                offset = params.get("time", ["0"])[0]
                return self._send(200, source_frame(match.group(1), filename, offset), "image/jpeg",
                                  {"Cache-Control": "no-store"})
            match = re.fullmatch(r"/api/jobs/([\w-]+)", path)
            if match:
                return self._json(job_detail(match.group(1)))
            match = re.fullmatch(r"/media/([\w-]+)/([\w.]+)", path)
            if match:
                return self._media(match.group(1), match.group(2))
            self._send(404, b"Not found", "text/plain")
        except BadRequest as error:
            self._json({"error": str(error)}, 400)
        except download_queue.DownloadQueueError as error:
            self._json({"error": str(error)}, 400)

    do_HEAD = do_GET

    def do_POST(self):
        if not self._trusted() or self.headers.get("Origin") is None:
            return self._send(403, b"Forbidden", "text/plain")
        path = urlparse(self.path).path
        try:
            if path == "/api/upload":
                return self._json(start_upload(self))
            body = self._body()
            if path == "/api/whisper/settings":
                return self._json(save_whisper_settings(body))
            if path == "/api/creators":
                return self._json(save_creator(body))
            if path == "/api/creators/delete":
                delete_creator(_text(body, "id", 20, required=True))
                return self._json({"ok": True})
            if path == "/api/templates":
                return self._json(save_template(body))
            if path == "/api/templates/delete":
                delete_template(body)
                return self._json({"ok": True})
            if path == "/api/campaigns":
                return self._json(save_campaign(body))
            if path == "/api/campaigns/delete":
                delete_campaign(_text(body, "id", 20, required=True))
                return self._json({"ok": True})
            if path == "/api/campaigns/schedule":
                return self._json(campaign_schedule(body))
            if path == "/api/publishing/connect/youtube":
                return self._json(publishing.start_youtube_oauth())
            if path == "/api/publishing/connect/instagram":
                return self._json(publishing.start_instagram_oauth())
            if path == "/api/instagram/content-check":
                return self._json(instagram_content_check(body))
            if path == "/api/trends/last30days":
                return self._json(last30days_research(body))
            if path == "/api/trends/agent-reach-youtube":
                return self._json(agent_reach_youtube_research(body))
            if path == "/api/storage/cleanup":
                return self._json(cleanup_jobs(body))
            if path == "/api/jobs":
                return self._json(start_job(body))
            if path == "/api/creator-workflows":
                return self._json(start_creator_workflow(body))
            if path == "/api/automation-agent":
                return self._json(start_automation_agent(body))
            if path == "/api/downloads":
                return self._json(download_queue.enqueue_download(body))
            match = re.fullmatch(r"/api/downloads/([\w-]+)/cancel", path)
            if match:
                return self._json(download_queue.cancel_download(match.group(1)))
            match = re.fullmatch(r"/api/jobs/([\w-]+)/retry", path)
            if match:
                return self._json(retry_job(match.group(1)))
            match = re.fullmatch(r"/api/jobs/([\w-]+)/schedule", path)
            if match:
                return self._json(schedule_clip(match.group(1), body))
            match = re.fullmatch(r"/api/jobs/([\w-]+)/recover", path)
            if match:
                return self._json(recover_live_job(match.group(1)))
            match = re.fullmatch(r"/api/scheduled-posts/([0-9a-f]{16})/cancel", path)
            if match:
                try:
                    return self._json(post_scheduler.cancel_post(match.group(1)))
                except ValueError as error:
                    raise BadRequest(str(error)) from error
            match = re.fullmatch(r"/api/jobs/([\w-]+)/edit", path)
            if match:
                try:
                    return self._json(editing.create_edit(_job_dir(match.group(1)), body))
                except editing.EditingError as error:
                    raise BadRequest(str(error)) from error
            match = re.fullmatch(r"/api/jobs/([\w-]+)/delete", path)
            if match:
                delete_job(match.group(1))
                return self._json({"ok": True})
            match = re.fullmatch(r"/api/jobs/([\w-]+)/publish", path)
            if match:
                return self._json(publish_clip(match.group(1), body))
            match = re.fullmatch(r"/api/jobs/([\w-]+)/(stop|review)", path)
            if match and match.group(2) == "stop":
                stop_job(match.group(1))
                return self._json({"ok": True})
            if match:
                review_clip(match.group(1), body)
                return self._json({"ok": True})
            self._send(404, b"Not found", "text/plain")
        except (BadRequest, json.JSONDecodeError) as error:
            self._json({"error": str(error)}, 400)
        except download_queue.DownloadQueueError as error:
            self._json({"error": str(error)}, 400)

    def _media(self, job_id: str, name: str) -> None:
        if not CLIP_FILE.match(name):
            raise BadRequest("unknown file")
        path = (_job_dir(job_id) / name).resolve()
        if CLIPS_DIR.resolve() not in path.parents or not path.is_file():
            raise BadRequest("unknown file")
        size = path.stat().st_size
        start, end = 0, size - 1
        # Range support lets the browser's video player seek.
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if match and (match.group(1) or match.group(2)):
            if match.group(1):
                start = int(match.group(1))
                end = int(match.group(2)) if match.group(2) else end
            else:
                start = max(0, size - int(match.group(2)))
            end = min(end, size - 1)
            if start > end:
                return self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
        length = end - start + 1
        self.send_response(206 if match else 200)
        self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if match:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as file:
            file.seek(start)
            remaining = length
            try:
                while remaining > 0:
                    chunk = file.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except ConnectionError:  # the browser stopped loading the video
                pass

    def _download_media(self, download_id: str) -> None:
        path = download_queue.download_file(download_id)
        size = path.stat().st_size
        start, end = 0, size - 1
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if match and (match.group(1) or match.group(2)):
            if match.group(1):
                start = int(match.group(1))
                end = int(match.group(2)) if match.group(2) else end
            else:
                start = max(0, size - int(match.group(2)))
            end = min(end, size - 1)
            if start > end or start < 0:
                return self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
        length = end - start + 1
        self.send_response(206 if match else 200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        fallback_name = path.name.encode("ascii", "ignore").decode("ascii") or "media"
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{fallback_name}"; filename*=UTF-8\'\'{quote(path.name)}',
        )
        if match:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as media_file:
            media_file.seek(start)
            remaining = length
            try:
                while remaining > 0:
                    chunk = media_file.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except ConnectionError:
                pass


def main() -> None:
    load_dotenv(ROOT / ".env")
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    post_scheduler.start_worker()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Clip Studio dashboard: http://{HOST}:{PORT}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        post_scheduler.stop_worker()


if __name__ == "__main__":
    main()
