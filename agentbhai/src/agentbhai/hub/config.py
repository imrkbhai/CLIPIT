"""Paths, environment and module-service registry for the AgentBhai Hub."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

# CLIPIT/agentbhai/src/agentbhai/hub/config.py -> CLIPIT
PROJECT_ROOT = Path(__file__).resolve().parents[4]
CLIPIT_DIR = PROJECT_ROOT


def _module_dir(env: str, sibling: str) -> Path:
    """Modules live inside CLIPIT unless an env var points elsewhere."""
    return Path(os.environ.get(env) or PROJECT_ROOT / sibling).resolve()


def agenttube_dir() -> Path:
    return _module_dir("AGENTBHAI_HUB_AGENTTUBE_DIR", "automation")


def load_dotenv(path: Path) -> None:
    """Minimal .env reader; variables already set in the process win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_dotenv(PROJECT_ROOT / ".env")


def workspace_root() -> Path:
    root = Path(os.environ.get("AGENTBHAI_HUB_WORKSPACE") or os.environ.get("AGENTBHAI_WORKSPACE")
                or PROJECT_ROOT / "data" / "agentbhai").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def db_path() -> Path:
    return Path(os.environ.get("AGENTBHAI_HUB_DB", workspace_root() / ".agentbhai-hub" / "hub.db"))


def settings_path() -> Path:
    return workspace_root() / ".agentbhai-hub" / "settings.json"


DEFAULT_SETTINGS = {
    "autopilot": {
        "enabled": False,
        "pillars": [],
        "videos_per_day": 1,
        "run_at": "06:00",
        "format": "shorts",
        "duration": 45,
        "platforms": ["youtube", "instagram", "facebook"],
    },
    "publishing": {
        "default_platforms": ["youtube", "instagram"],
        "youtube_privacy": "private",
        "slots": ["12:00", "18:00"],
    },
    "learning": {"kpi": "views", "winner_ratio": 1.5, "loser_ratio": 0.5, "min_history": 3},
}


def load_settings() -> dict:
    path = settings_path()
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    merged = {}
    for section, defaults in DEFAULT_SETTINGS.items():
        merged[section] = {**defaults, **(data.get(section) or {})}
    return merged


def save_settings(settings: dict) -> dict:
    current = load_settings()
    for section, values in settings.items():
        if section in DEFAULT_SETTINGS and isinstance(values, dict):
            current[section].update({k: v for k, v in values.items() if k in DEFAULT_SETTINGS[section]})
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current


@dataclass(frozen=True)
class Service:
    name: str
    label: str
    url: str
    health: str
    description: str


def _url(env: str, default: str) -> str:
    return os.environ.get(env, default).rstrip("/")


def services() -> list[Service]:
    return [
        Service("clipit", "CLIPIT", _url("CLIPIT_URL", "http://127.0.0.1:4173"), "/",
                "ClipStudio, ViralClone, Trend Scout, VideoStudio, live clipping, downloads, social publishing"),
        Service("clipit-engine", "CLIPIT engine", _url("CLIPIT_ENGINE_URL", "http://127.0.0.1:4174"), "/api/jobs",
                "Python clip/render/publish backend used by CLIPIT and the hub inbox"),
        Service("agenttube", "Automation Agent", _url("AGENTTUBE_URL", "http://127.0.0.1:3456"), "/health",
                "Autonomous channel operator, scene repair, experiments, retention, comment engagement, outcomes "
                "(CLIPIT's automation module, also at /automation/)"),
        Service("agentbhai", "AgentBhai dashboard", _url("AGENTBHAI_URL", "http://127.0.0.1:4175"), "/dashboard",
                "Knowledge workspace, agent teams, review/audit, MCP, OpenAI-compatible API"),
    ]


def service(name: str) -> Service:
    for item in services():
        if item.name == name:
            return item
    raise KeyError(name)


def clipit_python() -> Path:
    configured = os.environ.get("AGENTBHAI_HUB_CLIPIT_PYTHON")
    if configured:
        return Path(configured)
    venv = CLIPIT_DIR / ".venv-clipper"
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
