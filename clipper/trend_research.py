"""Last-30-days trend research through the bundled last30days engine (MIT, integrations/last30days).

The engine searches public sources, ranks what people actually engaged with (upvotes, points, odds, stars)
and returns JSON. CLIPIT runs it headless: no browser cookies are read, its config and saved reports stay in
CLIPIT's data folder, and only the sources you pick are searched. Results are research leads, not verified facts.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from clipper.cli import CLIPS_DIR
from clipper.download import ROOT

ENGINE = ROOT / "integrations" / "last30days" / "scripts" / "last30days.py"
STATE_DIR = CLIPS_DIR / ".last30days"
# Keyless sources first; the rest work once their keys or tools are configured (see CONFIGURATION.md).
SOURCES = ("reddit", "hackernews", "polymarket", "github", "youtube", "x", "tiktok", "instagram",
           "bluesky", "devto", "arxiv", "techmeme", "news_rss")
DEFAULT_SOURCES = ("reddit", "hackernews", "polymarket", "github")
TIMEOUT_SECONDS = 300
AGENT_REACH_TIMEOUT_SECONDS = 90


class TrendResearchError(Exception):
    pass


def _engagement(value) -> int:
    if isinstance(value, dict):
        return int(sum(v for v in value.values() if isinstance(v, (int, float)) and not isinstance(v, bool)))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    return 0


def summarize(report: dict, limit: int = 25) -> dict:
    """Keep the fields CLIPIT shows: ranked results with links, and which sources answered."""
    results = []
    for item in report.get("results") or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "")
        results.append({
            "title": str(item.get("title") or "")[:300],
            "source": str(item.get("source") or ""),
            "url": url if url.startswith(("http://", "https://")) else "",
            "summary": str(item.get("summary") or "")[:600],
            "published_at": str(item.get("published_at") or ""),
            "engagement": _engagement(item.get("engagement")),
            "relevance": round(float(item.get("relevance_score") or 0), 3),
        })
    results.sort(key=lambda r: (r["relevance"], r["engagement"]), reverse=True)
    status = report.get("source_status") if isinstance(report.get("source_status"), dict) else {}
    return {
        "query": report.get("query") or "",
        "generated_at": report.get("generated_at") or "",
        "window_days": report.get("window_days") or 30,
        "results": results[:limit],
        "sources": {name: str(state) for name, state in status.items()},
    }


def research(topic: str, sources: list[str] | None = None, deep: bool = False, mock: bool = False) -> dict:
    topic = " ".join(str(topic or "").split())
    if not 3 <= len(topic) <= 200:
        raise TrendResearchError("Enter a topic between 3 and 200 characters.")
    chosen = [s for s in (sources or DEFAULT_SOURCES) if s in SOURCES]
    if not chosen:
        raise TrendResearchError(f"Choose at least one source: {', '.join(SOURCES)}.")
    if not ENGINE.is_file():
        raise TrendResearchError("The last30days engine is missing from integrations/last30days.")
    (STATE_DIR / "config").mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "reports").mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(ENGINE), topic, "--emit", "json", "--no-browser-cookies",
               "--search", ",".join(chosen), "--deep" if deep else "--quick"]
    if mock:
        command.append("--mock")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "LAST30DAYS_CONFIG_DIR": str(STATE_DIR / "config"),
           "LAST30DAYS_MEMORY_DIR": str(STATE_DIR / "reports"), "LAST30DAYS_STORE": "0"}
    try:
        proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=TIMEOUT_SECONDS, env=env, cwd=str(ENGINE.parent))
    except subprocess.TimeoutExpired as error:
        raise TrendResearchError("Trend research took longer than 5 minutes; try fewer sources.") from error
    start = proc.stdout.find("{")
    if proc.returncode != 0 or start < 0:
        detail = (proc.stderr or proc.stdout or "no output").strip().splitlines()
        raise TrendResearchError(f"Trend research failed: {detail[-1][:300] if detail else 'no output'}")
    try:
        report = json.loads(proc.stdout[start:])
    except json.JSONDecodeError as error:
        raise TrendResearchError("Trend research returned unreadable output.") from error
    return summarize(report)


def _agent_reach_executable() -> str:
    configured = os.environ.get("CLIPPER_AGENT_REACH_EXECUTABLE", "").strip()
    if configured:
        path = os.path.expandvars(os.path.expanduser(configured))
        if Path(path).is_file():
            return path
        resolved = shutil.which(path)
        if resolved:
            return resolved
        raise TrendResearchError("CLIPPER_AGENT_REACH_EXECUTABLE does not point to an executable.")

    executable = shutil.which("agent-reach")
    if executable:
        return executable
    windows_install = Path.home() / ".local" / "bin" / "agent-reach.exe"
    if windows_install.is_file():
        return str(windows_install)
    raise TrendResearchError(
        "Agent-Reach CLI not found. Install it with uv, then restart CLIPIT. "
        "YouTube search does not require an AI key."
    )


def _youtube_url(value: object) -> str:
    url = str(value or "").strip()
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in {"youtube.com", "www.youtube.com", "youtu.be"}:
        return ""
    return url


def _nonnegative_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number >= 0 else None


def agent_reach_youtube_search(topic: str, limit: int = 5) -> dict:
    topic = " ".join(str(topic or "").split())
    if not 3 <= len(topic) <= 200:
        raise TrendResearchError("Enter a YouTube search query between 3 and 200 characters.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
        raise TrendResearchError("Choose between 1 and 10 YouTube search results.")

    command = [_agent_reach_executable(), "youtube", "search", topic, "--limit", str(limit)]
    try:
        proc = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=AGENT_REACH_TIMEOUT_SECONDS, cwd=str(ROOT),
        )
    except subprocess.TimeoutExpired as error:
        raise TrendResearchError("Agent-Reach YouTube search timed out; try again later.") from error
    except OSError as error:
        raise TrendResearchError(f"Could not start Agent-Reach: {error}") from error

    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError as error:
        detail = (proc.stderr or "Agent-Reach returned unreadable output.").strip().splitlines()
        raise TrendResearchError(detail[-1][:300]) from error
    if not isinstance(report, dict):
        raise TrendResearchError("Agent-Reach returned an invalid response.")
    if report.get("ok") is not True:
        error = report.get("error") if isinstance(report.get("error"), dict) else {}
        code = str(error.get("code") or "ERROR")[:40]
        message = str(error.get("message") or "YouTube search failed.")[:300]
        raise TrendResearchError(f"Agent-Reach YouTube search failed ({code}): {message}")
    if report.get("channel") != "youtube" or report.get("action") != "search":
        raise TrendResearchError("Agent-Reach returned a response for an unexpected action.")

    items = []
    for item in report.get("items") or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url = _youtube_url(item.get("url"))
        if not title or not url:
            continue
        raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
        items.append({
            "title": title[:300],
            "url": url,
            "author": str(item.get("author") or "")[:160],
            "published_at": str(item.get("published_at") or "")[:40],
            "summary": str(item.get("text") or "")[:500],
            "duration": _nonnegative_int(raw.get("duration")),
            "view_count": _nonnegative_int(raw.get("view_count")),
        })
        if len(items) >= limit:
            break
    return {
        "query": topic,
        "provider": "Agent-Reach",
        "backend": str(report.get("backend") or ""),
        "results": items,
    }
