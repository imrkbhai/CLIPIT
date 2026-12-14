"""AgentHub tabs that used to be separate pages: the agent workspace (AgentBhai dashboard) and the CLIPIT
job doctor ("Watching CLIPIT"). Read-only JSON, plus one write action: learning lessons from CLIPIT jobs."""
from __future__ import annotations

import json
import os
import re
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException

from agentbhai import clipit as cm
from agentbhai import dashboard as dash
from agentbhai.lessons import all_lessons

from . import studio

router = APIRouter()
_RUN_NAME = re.compile(r"[\w.-]+")


def _usage(root, days: int = 7) -> list[dict]:
    try:
        data = json.loads((root / ".agentbhai" / "usage.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    rows = []
    for provider, by_day in data.items():
        if not isinstance(by_day, dict):
            continue
        recent = [v for d, v in by_day.items() if d >= since and isinstance(v, dict)]
        rows.append({"provider": provider,
                     "requests": sum(int(v.get("requests", 0)) for v in recent),
                     "failures": sum(int(v.get("failures", 0)) for v in recent),
                     "today": int((by_day.get(date.today().isoformat()) or {}).get("requests", 0))})
    return sorted(rows, key=lambda r: -r["requests"])


def _providers(root) -> list[dict]:
    try:
        from agentbhai.router import load_providers
        providers = load_providers(root)
    except Exception:  # noqa: BLE001 - a broken config should not take the page down
        return []
    try:
        from agentbhai.keystore import list_keys
        stored = set(list_keys())
    except Exception:  # noqa: BLE001
        stored = set()
    rows = []
    for p in providers:
        if not p.api_key_env:
            key = "not needed"
        elif os.environ.get(p.api_key_env):
            key = "set (env)"
        elif p.api_key_env in stored:
            key = "set (keystore)"
        else:
            key = "missing"
        rows.append({"name": p.name, "kind": p.kind, "model": p.model, "key_env": p.api_key_env or "",
                     "key": key, "daily_limit": p.daily_request_limit or None})
    return rows


@router.get("/api/agent")
def agent_workspace():
    root = studio.workspace()
    from agentbhai.runner import list_recipes
    from agentbhai.schedule import list_jobs
    from agentbhai.snapshots import list_snapshots
    try:
        snapshots = list_snapshots(root)
    except Exception:  # noqa: BLE001
        snapshots = []
    try:
        schedules = list_jobs(root)
    except Exception:  # noqa: BLE001
        schedules = []
    installed, bundled = dash._personas(root)
    return {
        "workspace": str(root),
        "runs": [{"name": r.name, "status": dash._run_status(r)} for r in dash._runs(root)],
        "providers": _providers(root),
        "usage": _usage(root),
        "lessons": all_lessons(root)[::-1],
        "personas": {"installed": installed, "bundled": dict(sorted(bundled.items()))},
        "recipes": [{"name": n, "task": t, "steps": c} for n, t, c in list_recipes(root)],
        "schedules": [{"name": j.get("name", ""), "every": j.get("every", ""), "args": " ".join(map(str, j.get("args", []))),
                       "enabled": j.get("enabled", True), "last_run": j.get("last_run"),
                       "last_status": j.get("last_status")} for j in schedules],
        "snapshots": [{"id": s.get("id", ""), "label": s.get("label", ""), "files": len(s.get("files", [])),
                       "restored": bool(s.get("restored"))} for s in snapshots[:15]],
    }


@router.get("/api/agent/runs/{name}")
def agent_run(name: str):
    root = studio.workspace()
    base = (root / "runs").resolve()
    run_dir = (base / name).resolve()
    if not _RUN_NAME.fullmatch(name) or name in (".", "..") or run_dir.parent != base or not run_dir.is_dir():
        raise HTTPException(404, "run not found")
    files = [{"path": p.relative_to(run_dir).as_posix(), "text": dash._read(p)}
             for p in sorted(run_dir.rglob("*")) if p.is_file() and p.suffix in (".md", ".txt", ".json", ".log")]
    return {"name": name, "status": dash._run_status(run_dir), "files": files}


@router.get("/api/jobdoctor")
def job_doctor():
    root = studio.workspace()
    home = cm.find_clipit(root)
    if home is None:
        return {"linked": False}
    jobs, posts = cm.load_jobs(home), cm.scheduled_posts(home)
    shown, secrets_set = cm.read_env(home)
    nodes, sota = cm.trace(jobs)
    states: dict[str, int] = {}
    for job in jobs:
        states[job.state] = states.get(job.state, 0) + 1
    return {
        "linked": True,
        "folder": str(home),
        "running": cm.is_running(),
        "counts": {"jobs": len(jobs), "finished": states.get("finished", 0), "failed": states.get("failed", 0),
                   "active": sum(states.get(s, 0) for s in ("queued", "running", "stopping")),
                   "clips": sum(len(j.clips) for j in jobs),
                   "scheduled": sum(p.get("status") == "scheduled" for p in posts)},
        "wiring": {"settings": dict(sorted(shown.items())), "secrets": dict(sorted(secrets_set.items())),
                   "through_agentbhai": cm.uses_agentbhai(shown), "snippet": cm.env_snippet()},
        "best": {"id": sota.id, "settings": sota.hypothesis()} if sota else None,
        "jobs": [{"id": n["job"].id, "title": n["job"].title[:80], "state": n["job"].state,
                  "stage": str(n["job"].data.get("stage", ""))[:80], "retry_of": n["parent"],
                  "settings": n["hypothesis"], "ok": n["decision"], "feedback": n["feedback"], "next": n["next"]}
                 for n in reversed(nodes)],
        "lessons": [l for l in all_lessons(root) if "CLIPIT" in l][::-1],
    }


@router.post("/api/jobdoctor/learn")
def job_doctor_learn():
    root = studio.workspace()
    home = cm.find_clipit(root)
    if home is None:
        raise HTTPException(400, "No CLIPIT install is linked.")
    count, added = cm.learn(root, home)
    return {"jobs": count, "added": added, "message": f"Read {count} CLIPIT job(s); saved {added} new lesson(s)."}
