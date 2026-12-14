"""Bridge to a CLIPIT install (Node UI + Python `clipper` backend): read its jobs, clips and scheduled posts,
diagnose failures, and learn from them RD-Agent style.

RD-Agent keeps a Trace: a history of (experiment, feedback) nodes, each pointing at its parent, and treats the
latest experiment whose feedback was positive as the state of the art (SOTA). Here every CLIPIT job is an
experiment (its settings are the hypothesis), its outcome is the feedback, `retried_from` is the parent link, and
the fix for a failure is the next hypothesis. `learn` turns that feedback into LESSONS.md entries so the agent,
the studio and CLIPIT-through-AgentBhai all reuse it.

Read-only towards CLIPIT: nothing here writes into the CLIPIT folder. Secrets in CLIPIT's .env are never read
out; only whether they are set."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from .lessons import add_lessons

CONFIG_KEY = "clipit_dir"
ENV_DIR = "AGENTBHAI_CLIPIT_DIR"
CLIPIT_URL = "http://127.0.0.1:4173"
# CLIPIT/agentbhai/src/agentbhai/clipit.py -> CLIPIT
BUNDLED_CLIPIT = Path(__file__).resolve().parents[3]
# CLIPIT's own Clip Studio backend already listens on 8765, AgentBhai's usual `serve` port.
SERVE_PORT = 8790
LEARNED_FILE = Path(".agentbhai") / "clipit_learned.json"
_JOB_ID = re.compile(r"[\w-]+")
_FILE = re.compile(r"[\w.-]+")
# Non-secret settings we may display; secret keys are only reported as set / not set.
_SHOWN = ("CLIPPER_LLM_PROVIDER", "CLIPPER_FREELLMAPI_BASE_URL", "CLIPPER_FREELLMAPI_MODEL", "CLIPPER_AI_PROVIDER",
          "CLIPPER_OPENAI_BASE_URL", "CLIPPER_OPENAI_MODEL", "CLIPPER_OLLAMA_MODEL", "CLIPPER_TRANSCRIPTION_MODEL",
          "CLIPPER_VIDEO_RENDERER", "CLIPPER_DATA_DIR")
_SECRETS = ("GEMINI_API_KEY", "CLIPPER_FREELLMAPI_API_KEY", "CLIPPER_OPENAI_API_KEY", "CLIPPER_META_ACCESS_TOKEN",
            "CLIPPER_X_USER_ACCESS_TOKEN", "CLIPIT_ADMIN_PASSWORD")

# (category, pattern, fix). First match wins; patterns are matched against the job's error text.
DIAGNOSES = (
    ("network blocked", r"WinError 10013|forbidden by its access permissions",
     "Windows Firewall, antivirus or a corporate proxy blocked CLIPIT's Python from connecting. Allow "
     ".venv-clipper\\Scripts\\python.exe through the firewall, or set HTTPS_PROXY/HTTP_PROXY in CLIPIT's .env."),
    ("offline / DNS", r"getaddrinfo failed|Failed to resolve|Name or service not known|Temporary failure in name",
     "The computer could not look up the site name. Check the internet connection, VPN or proxy, then retry."),
    ("YouTube bot check", r"Sign in to confirm|not a bot|cookies",
     "YouTube wants a signed-in session. Export cookies from your browser and give them to yt-dlp, or upload "
     "the video file instead of a link."),
    ("rate limited", r"HTTP Error 429|Too Many Requests|RESOURCE_EXHAUSTED|quota",
     "A service rate-limited the job. Wait, lower the number of clips, or route AI calls through AgentBhai, "
     "which fails over to another free provider."),
    ("AI provider busy", r"\b50[234]\b|UNAVAILABLE|overloaded",
     "The AI provider was busy. Retry later or route AI calls through AgentBhai for automatic failover."),
    ("video unavailable", r"Private video|Video unavailable|members-only|This live event",
     "The source video is private, removed or not finished. Pick another source or wait for the stream to end."),
    ("access denied", r"HTTP Error 403|403 Forbidden",
     "The site refused the download. Update yt-dlp in .venv-clipper or upload the file directly."),
    ("ffmpeg missing", r"ffmpeg.*not (found|recognized)|No such file.*ffmpeg",
     "Install ffmpeg (winget install Gyan.FFmpeg) and restart CLIPIT."),
    ("out of memory", r"out of memory|MemoryError|CUDA error",
     "Not enough memory. Use a smaller transcription model (CLIPPER_TRANSCRIPTION_MODEL=base) or fast mode."),
    ("missing API key", r"API_KEY|api key|Set [A-Z_]+ in",
     "A required key is not set. Add it to CLIPIT's .env (or point CLIPIT at AgentBhai, which holds your keys)."),
)


@dataclass
class Diagnosis:
    category: str
    fix: str


@dataclass
class Job:
    id: str
    dir: Path
    data: dict
    clips: list[dict] = field(default_factory=list)

    @property
    def state(self) -> str:
        return str(self.data.get("state", "unknown"))

    @property
    def title(self) -> str:
        return str(self.data.get("title") or self.data.get("source_url") or self.id)

    @property
    def parent(self) -> str | None:
        parent = self.data.get("retried_from")
        return parent if isinstance(parent, str) and _JOB_ID.fullmatch(parent) else None

    @property
    def succeeded(self) -> bool:
        return self.state == "finished" and (self.data.get("kind") != "video" or bool(self.clips))

    def hypothesis(self) -> str:
        """The settings this job tried: RD-Agent's hypothesis for the experiment."""
        options, retry = self.data.get("options") or {}, self.data.get("retry") or {}
        template = (self.data.get("template") or {}).get("name") or "default template"
        parts = [str(self.data.get("kind", "job")), template,
                 f"{options.get('processing_mode') or retry.get('processing_mode') or 'default'} mode",
                 f"{options.get('shorts', '?')} shorts", f"whisper {options.get('model') or 'default'}",
                 f"AI {retry.get('ai_provider') or 'auto'}"]
        return ", ".join(parts)

    def diagnosis(self) -> Diagnosis | None:
        return diagnose(str(self.data.get("error") or "")) if self.state == "failed" else None

    def best_score(self) -> float:
        best = 0.0
        for clip in self.clips:
            scores = clip.get("scores") or {}
            values = [v for v in scores.values() if isinstance(v, (int, float))] if isinstance(scores, dict) else []
            if values:
                best = max(best, sum(values) / len(values))
        return round(best, 1)


def diagnose(error: str) -> Diagnosis | None:
    if not error.strip():
        return None
    for category, pattern, fix in DIAGNOSES:
        if re.search(pattern, error, re.I):
            return Diagnosis(category, fix)
    return Diagnosis("other", "Open the job log in CLIPIT for details.")


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def find_clipit(root: Path, explicit: str | Path | None = None) -> Path | None:
    """--dir, then $AGENTBHAI_CLIPIT_DIR, then "clipit_dir" in agentbhai.json, then the CLIPIT project this
    package ships inside. Must look like CLIPIT."""
    config = _read_json(root / "agentbhai.json", {})
    candidates = [explicit, os.environ.get(ENV_DIR), config.get(CONFIG_KEY) if isinstance(config, dict) else None,
                  BUNDLED_CLIPIT]
    for candidate in candidates:
        if candidate:
            path = Path(str(candidate)).expanduser()
            if not path.is_absolute():
                path = root / path
            if (path / "clipper").is_dir() and (path / "server.js").is_file():
                return path.resolve()
    return None


def read_env(clipit: Path) -> tuple[dict[str, str], dict[str, bool]]:
    """(shown settings, which secrets are set) from CLIPIT's .env. Secret values never leave this function."""
    shown, secrets = {}, {key: False for key in _SECRETS}
    env = clipit / ".env"
    lines = env.read_text(encoding="utf-8", errors="replace").splitlines() if env.is_file() else []
    for line in lines:
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip().strip("'\"")
        if key in _SHOWN:
            shown[key] = value
        elif key in secrets:
            secrets[key] = bool(value)
    return shown, secrets


def data_dir(clipit: Path) -> Path:
    configured = read_env(clipit)[0].get("CLIPPER_DATA_DIR")
    path = Path(configured).expanduser() if configured else clipit / "data" / "clips"
    return (path if path.is_absolute() else clipit / path).resolve()


def load_jobs(clipit: Path) -> list[Job]:
    base = data_dir(clipit)
    jobs = []
    for job_file in base.glob("*/job.json") if base.is_dir() else []:
        if not _JOB_ID.fullmatch(job_file.parent.name):
            continue
        data = _read_json(job_file, None)
        if not isinstance(data, dict):
            continue
        manifest = _read_json(job_file.parent / "manifest.json", {}) or {}
        clips = [c for c in manifest.get("clips", []) if isinstance(c, dict)] if isinstance(manifest, dict) else []
        jobs.append(Job(job_file.parent.name, job_file.parent, data, clips))
    return sorted(jobs, key=lambda j: str(j.data.get("created_at") or j.id))


def scheduled_posts(clipit: Path) -> list[dict]:
    posts = _read_json(data_dir(clipit) / "scheduled-posts.json", [])
    return [p for p in posts if isinstance(p, dict)] if isinstance(posts, list) else []


def is_running(url: str = CLIPIT_URL) -> bool:
    try:
        with urlopen(url, timeout=1.5):
            return True
    except HTTPError:
        return True  # it answered (for example 401 or a login redirect)
    except (URLError, OSError, ValueError):
        return False


def uses_agentbhai(shown: dict[str, str]) -> list[str]:
    """Which CLIPIT AI paths call a local AgentBhai server (a loopback URL and a agentbhai model)."""
    paths = []
    local = re.compile(r"^http://(127\.0\.0\.1|localhost):\d+/v1/?$")

    def ours(url_key: str, model_key: str) -> bool:
        return bool(local.match(shown.get(url_key, ""))) and shown.get(model_key, "").startswith("agentbhai")

    if shown.get("CLIPPER_LLM_PROVIDER") == "freellmapi" and ours("CLIPPER_FREELLMAPI_BASE_URL",
                                                                   "CLIPPER_FREELLMAPI_MODEL"):
        paths.append("ViralClone scripts")
    if shown.get("CLIPPER_AI_PROVIDER") in ("openai", "openai-compatible") and \
            ours("CLIPPER_OPENAI_BASE_URL", "CLIPPER_OPENAI_MODEL"):
        paths.append("moment picking")
    return paths


def trace(jobs: list[Job]) -> tuple[list[dict], Job | None]:
    """RD-Agent Trace: one node per job with its parent, hypothesis and feedback, plus the SOTA job."""
    nodes = []
    by_id = {j.id: j for j in jobs}
    for job in jobs:
        diag = job.diagnosis()
        parent = by_id.get(job.parent) if job.parent else None
        parent_diag = parent.diagnosis() if parent else None
        repeated = bool(diag and parent_diag and parent_diag.category == diag.category)
        if job.succeeded:
            feedback = f"{len(job.clips)} clip(s), best score {job.best_score()}" if job.clips else "finished"
        elif diag:
            feedback = diag.category + (" again (retry did not change the cause)" if repeated else "")
        else:
            feedback = job.state
        nodes.append({"job": job, "parent": job.parent, "hypothesis": job.hypothesis(), "decision": job.succeeded,
                      "feedback": feedback, "next": diag.fix if diag else "", "repeated": repeated})
    sota = next((j for j in reversed(jobs) if j.succeeded), None)
    return nodes, sota


def lessons_from(jobs: list[Job]) -> list[tuple[str, str]]:
    """(job id, lesson) pairs: one per distinct failure cause, one for repeated blind retries, one for SOTA."""
    nodes, sota = trace(jobs)
    out, seen = [], set()
    for node in nodes:
        job, diag = node["job"], node["job"].diagnosis()
        if diag and diag.category != "other" and diag.category not in seen:
            seen.add(diag.category)
            out.append((job.id, f"CLIPIT jobs fail with '{diag.category}': {diag.fix}"))
        if node["repeated"] and "repeat" not in seen:
            seen.add("repeat")
            out.append((job.id, "CLIPIT: a retry with the same settings failed for the same reason; "
                                "fix the cause before retrying instead of retrying blindly."))
    if sota is not None:
        out.append((sota.id, f"CLIPIT best working settings so far: {sota.hypothesis()} "
                             f"({len(sota.clips)} clips, best score {sota.best_score()})."))
    return out


def learn(root: Path, clipit: Path) -> tuple[int, int]:
    """Save new lessons from CLIPIT jobs. Returns (jobs read, lessons added)."""
    jobs = load_jobs(clipit)
    added = 0
    for job_id, lesson in lessons_from(jobs):
        added += add_lessons(root, f"clipit-{job_id}", [lesson])
    record = root / LEARNED_FILE
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"jobs": [j.id for j in jobs], "lessons_added": added}, indent=2), encoding="utf-8")
    return len(jobs), added


def media_path(clipit: Path, job_id: str, name: str, allowed: set[str]) -> Path | None:
    """A rendered file directly inside one CLIPIT job folder, or None."""
    if not _JOB_ID.fullmatch(job_id) or not _FILE.fullmatch(name) or Path(name).suffix.lower() not in allowed:
        return None
    base = data_dir(clipit)
    path = (base / job_id / name).resolve()
    return path if path.parent == (base / job_id).resolve() and path.is_file() else None


def env_snippet(port: int = SERVE_PORT) -> str:
    return (f"# Route CLIPIT's AI through AgentBhai (run: agentbhai serve --port {port})\n"
            "CLIPPER_LLM_PROVIDER=freellmapi\n"
            f"CLIPPER_FREELLMAPI_BASE_URL=http://127.0.0.1:{port}/v1\n"
            "CLIPPER_FREELLMAPI_MODEL=agentbhai\n"
            "CLIPPER_FREELLMAPI_API_KEY=<same value as AGENTBHAI_SERVER_KEY>\n"
            "CLIPPER_AI_PROVIDER=openai-compatible\n"
            f"CLIPPER_OPENAI_BASE_URL=http://127.0.0.1:{port}/v1\n"
            "CLIPPER_OPENAI_MODEL=agentbhai\n"
            "CLIPPER_OPENAI_API_KEY=<same value as AGENTBHAI_SERVER_KEY>\n")
