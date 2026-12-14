"""One server-rendered dashboard for the whole project: inbox, studio episodes, clip projects, agent runs,
provider usage, lessons, snapshots, recipes, schedules, personas, and a CLIPIT page. No JavaScript; every value
is escaped.

The only write actions are approve/reject for studio items and "learn" on the CLIPIT page. They are HTML form
POSTs that must carry the per-process ACTION_TOKEN embedded in the page, so another site cannot submit them for
you (CSRF)."""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
from collections import Counter
from datetime import date, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote

from . import studio as studiomod
from .lessons import all_lessons
from .workspace import WorkspaceError

ACTION_TOKEN = secrets.token_urlsafe(24)
MEDIA_TYPES = {".mp4": "video/mp4", ".webm": "video/webm", ".wav": "audio/wav", ".mp3": "audio/mpeg",
               ".m4a": "audio/mp4", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".srt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8"}
_NAME = re.compile(r"[\w.-]+")

CSS = """
*{box-sizing:border-box}body{font-family:Segoe UI,system-ui,sans-serif;margin:0;background:#0f1419;color:#d8dee4}
header{background:#161b22;padding:14px 28px;border-bottom:1px solid #30363d;display:flex;gap:24px;align-items:center}
header h1{font-size:20px;margin:0}header nav a{margin-right:14px}
main{padding:20px 28px;max-width:1400px}a{color:#58a6ff;text-decoration:none}a:hover{text-decoration:underline}
h2{font-size:17px;border-bottom:1px solid #30363d;padding-bottom:6px;margin-top:30px}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #21262d;vertical-align:top}
th{color:#8b949e;font-weight:600}.cards{display:flex;flex-wrap:wrap;gap:12px}
.card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:12px 18px;min-width:130px}
.card b{display:block;font-size:24px}.card span{color:#8b949e;font-size:12px}
.pass{color:#3fb950}.fail{color:#f85149}.pending{color:#d29922}.muted{color:#8b949e}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:3px;background:#30363d}
.dot.pass{background:#3fb950}.dot.fail{background:#f85149}.dot.pending{background:#d29922}
pre{background:#161b22;border:1px solid #30363d;padding:12px;white-space:pre-wrap;font-size:12px;max-height:480px;overflow:auto}
video{max-width:100%;max-height:560px;background:#000;border-radius:6px}.grid{display:flex;flex-wrap:wrap;gap:18px}
.grid>div{flex:1 1 300px}form.inline{display:inline-flex;gap:6px;margin:4px 0}
input[type=text]{background:#0d1117;color:#d8dee4;border:1px solid #30363d;padding:5px;border-radius:4px;width:320px}
button{background:#238636;color:#fff;border:0;padding:6px 12px;border-radius:4px;cursor:pointer}
button.reject{background:#da3633}.bar{background:#1f6feb;height:9px;border-radius:3px;display:inline-block}
"""


def _page(title: str, body: str, qs: str = "") -> str:
    nav = "".join(f"<a href='/dashboard{qs}#{a}'>{t}</a>" for a, t in (
        ("inbox", "Inbox"), ("studio", "Studio"), ("runs", "Runs"),
        ("providers", "Providers"), ("learning", "Learning"), ("ops", "Ops")))
    nav += f"<a href='/dashboard/clipit{qs}'>CLIPIT</a>"
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{escape(title)}</title>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'><style>{CSS}</style></head>"
            f"<body><header><h1><a href='/dashboard{qs}'>AgentBhai</a></h1><nav>{nav}</nav></header>"
            f"<main>{body}</main></body></html>")


def _table(headers: list[str], rows: list[list[str]], empty: str = "Nothing yet.") -> str:
    """Cells are pre-escaped HTML; callers escape plain values with escape()."""
    if not rows:
        return f"<p class='muted'>{escape(empty)}</p>"
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def _cls(status: str) -> str:
    status = status.lower()
    if status.startswith("pass"):
        return "pass"
    if status.startswith("fail"):
        return "fail"
    return "pending" if status.startswith("pending") else "muted"


def _status(status: str) -> str:
    return f"<span class='{_cls(status)}'>{escape(status)}</span>"


def _dots(stage_dirs: list[Path], status_fn) -> str:
    out = []
    for stage in stage_dirs:
        status = status_fn(stage)
        out.append(f"<span class='dot {_cls(status)}' title='{escape(stage.name)}: {escape(status)}'></span>")
    return "".join(out)


def _read(path: Path, limit: int = 20000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def _media_url(root: Path, path: Path, qs: str) -> str:
    rel = path.resolve().relative_to((root / studiomod.STUDIO_DIR).resolve()).as_posix()
    return f"/dashboard/media/{quote(rel)}{qs}"


# Data collection

def _episodes(root: Path) -> list[studiomod.Episode]:
    try:
        return studiomod.list_episodes(root)
    except (WorkspaceError, ValueError, OSError):
        return []


def _run_status(run_dir: Path) -> str:
    check = run_dir / "check.md"
    if check.is_file():
        return studiomod.stage_status(run_dir)
    for name in ("trace.md", "result.md", "log.md"):
        match = re.search(r"Check:\s*\**\s*(pass|fail\w*)", _read(run_dir / name), re.I)
        if match:
            return match.group(1).lower()
    return "unknown"


def _runs(root: Path, limit: int = 25) -> list[Path]:
    base = root / "runs"
    if not base.is_dir():
        return []
    return sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)[:limit]


def _usage(root: Path, days: int = 7) -> list[list[str]]:
    try:
        data = json.loads((root / ".agentbhai" / "usage.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    totals = {}
    for provider, by_day in data.items():
        if not isinstance(by_day, dict):
            continue
        requests = sum(int(v.get("requests", 0)) for d, v in by_day.items() if d >= since and isinstance(v, dict))
        failures = sum(int(v.get("failures", 0)) for d, v in by_day.items() if d >= since and isinstance(v, dict))
        today = by_day.get(date.today().isoformat(), {}).get("requests", 0)
        totals[provider] = (requests, failures, today)
    peak = max((t[0] for t in totals.values()), default=0) or 1
    return [[escape(name), str(req), f"<span class='{'fail' if fail else 'muted'}'>{fail}</span>", str(today),
             f"<span class='bar' style='width:{int(200 * req / peak)}px'></span>"]
            for name, (req, fail, today) in sorted(totals.items(), key=lambda kv: -kv[1][0])]


def _providers(root: Path) -> list[list[str]]:
    try:
        from .router import load_providers
        providers = load_providers(root)
    except Exception:  # noqa: BLE001 - a broken config should not take the dashboard down
        return []
    try:
        from .keystore import list_keys
        stored = set(list_keys())
    except Exception:  # noqa: BLE001
        stored = set()
    rows = []
    for p in providers:
        if not p.api_key_env:
            key = "<span class='muted'>not needed</span>"
        elif os.environ.get(p.api_key_env):
            key = f"<span class='pass'>{escape(p.api_key_env)} (env)</span>"
        elif p.api_key_env in stored:
            key = f"<span class='pass'>{escape(p.api_key_env)} (keystore)</span>"
        else:
            key = f"<span class='fail'>{escape(p.api_key_env)} missing</span>"
        rows.append([escape(p.name), escape(p.kind), escape(p.model), key,
                     escape(str(p.daily_request_limit or "-"))])
    return rows


def _personas(root: Path) -> tuple[list[str], Counter]:
    try:
        from .personas import load_personas
        installed = sorted(load_personas(root))
    except Exception:  # noqa: BLE001
        installed = []
    try:
        from .catalog import catalog
        bundled = Counter(getattr(e, "source", "?") for e in catalog())
    except Exception:  # noqa: BLE001
        bundled = Counter()
    return installed, bundled


def inbox(root: Path) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str, str]]]:
    """(pending approvals, failed stages) across studio episodes, as (kind, slug, title[, why])."""
    pending, failed = [], []
    for ep in _episodes(root):
        for stage in studiomod.STAGES:
            status = studiomod.stage_status(ep.stage(stage))
            if status == "pending: human approval":
                pending.append(("episode", ep.slug, ep.config.get("topic", ep.slug)))
            elif status.startswith("fail") and not status.startswith("fail: rejected"):
                failed.append(("episode", ep.slug, stage, status))
    return pending, failed


# Pages

def _link(kind: str, slug: str, text: str, qs: str) -> str:
    return f"<a href='/dashboard/{kind}/{quote(slug)}{qs}'>{escape(text)}</a>"


def render_dashboard(root: Path, qs: str = "") -> str:
    episodes, runs = _episodes(root), _runs(root)
    pending, failed = inbox(root)
    lessons = all_lessons(root)
    from .runner import list_recipes
    from .schedule import list_jobs
    from .snapshots import list_snapshots
    try:
        snapshots = list_snapshots(root)
    except Exception:  # noqa: BLE001
        snapshots = []
    try:
        jobs = list_jobs(root)
    except Exception:  # noqa: BLE001
        jobs = []
    recipes = list_recipes(root)
    installed, bundled = _personas(root)
    run_statuses = Counter(_cls(_run_status(r)) for r in runs)

    cards = [("Awaiting approval", len(pending)), ("Failed stages", len(failed)), ("Episodes", len(episodes)),
             ("Recent runs", len(runs)),
             ("Runs passed", run_statuses.get("pass", 0)), ("Lessons", len(lessons)),
             ("Snapshots", len(snapshots)), ("Recipes", len(recipes)), ("Schedules", len(jobs))]
    parts = ["<div class='cards'>" + "".join(
        f"<div class='card'><b>{n}</b><span>{escape(label)}</span></div>" for label, n in cards) + "</div>"]

    parts.append("<h2 id='inbox'>Inbox</h2>")
    parts.append(_table(["Waiting for you", "Kind", "Item"],
                        [[_status("pending: human approval"), escape(k), _link(k, s, t, qs)] for k, s, t in pending],
                        "Nothing awaits approval."))
    if failed:
        parts.append(_table(["Failed", "Kind", "Item", "Stage"],
                            [[_status(why), escape(k), _link(k, s, s, qs), escape(st)] for k, s, st, why in failed]))

    parts.append("<h2 id='studio'>Studio episodes</h2>")
    rows = []
    for ep in reversed(episodes):
        cfg = ep.config
        final = studiomod.stage_status(ep.stage(studiomod.STAGES[-1]))
        rows.append([_link("episode", ep.slug, cfg.get("topic", ep.slug), qs), escape(cfg.get("format", "")),
                     escape(", ".join(cfg.get("platforms", []))), escape(str(cfg.get("voice", ""))),
                     _dots([ep.stage(s) for s in studiomod.STAGES], studiomod.stage_status), _status(final),
                     escape(str(cfg.get("created", ""))[:16])])
    parts.append(_table(["Topic", "Format", "Platforms", "Voice", "Stages", "Approval", "Created"], rows,
                        "No episodes. Start one with `agentbhai studio new \"topic\"`."))

    parts.append("<h2 id='runs'>Agent runs</h2>")
    parts.append(_table(["Run", "Result"], [[f"<a href='/dashboard/runs/{quote(r.name)}{qs}'>{escape(r.name)}</a>",
                                             _status(_run_status(r))] for r in runs]))

    parts.append("<h2 id='providers'>Providers</h2>")
    parts.append(_table(["Name", "Kind", "Model", "Key", "Daily limit"], _providers(root),
                        "No providers configured (agentbhai.json)."))
    parts.append("<h3>Provider requests, last 7 days</h3>")
    parts.append(_table(["Provider", "Requests", "Failures", "Today", ""], _usage(root), "No usage recorded."))

    parts.append("<h2 id='learning'>Learning</h2><div class='grid'><div>")
    parts.append(f"<h3>Lessons ({len(lessons)})</h3>")
    parts.append(_table(["Lesson"], [[escape(l)] for l in lessons[-30:][::-1]], "No lessons yet."))
    parts.append("</div><div><h3>Personas</h3>")
    parts.append(f"<p>{len(installed)} installed: {escape(', '.join(installed[:40]) or 'none')}</p>")
    parts.append(_table(["Bundled source", "Personas / skills"],
                        [[escape(s), str(n)] for s, n in sorted(bundled.items())], "Catalog unavailable."))
    parts.append("</div></div>")

    parts.append("<h2 id='ops'>Snapshots, recipes and schedules</h2><div class='grid'><div>")
    parts.append(_table(["Snapshot", "Label", "Files", "Restored"],
                        [[escape(str(s.get("id", ""))), escape(str(s.get("label", ""))),
                          str(len(s.get("files", []))), "yes" if s.get("restored") else "no"]
                         for s in snapshots[:15]], "No snapshots."))
    parts.append("</div><div>")
    parts.append(_table(["Recipe", "Task", "Steps"], [[escape(n), escape(t), str(c)] for n, t, c in recipes],
                        "No recipes."))
    parts.append("</div></div>")
    parts.append(_table(["Job", "Every", "Command", "Enabled", "Last run", "Last status"],
                        [[escape(str(j.get("name", ""))), escape(str(j.get("every", ""))),
                          escape(" ".join(map(str, j.get("args", [])))), "yes" if j.get("enabled", True) else "no",
                          escape(str(j.get("last_run") or "-")), _status(str(j.get("last_status") or "-"))]
                         for j in jobs], "No scheduled jobs."))
    return _page("AgentBhai dashboard", "".join(parts), qs)


def _actions(kind: str, slug: str, qs: str) -> str:
    target = f"/dashboard/{kind}/{quote(slug)}/action{qs}"
    token = f"<input type='hidden' name='token' value='{ACTION_TOKEN}'>"
    return (f"<h2>Decision</h2><form class='inline' method='post' action='{target}'>{token}"
            f"<input type='hidden' name='action' value='approve'><button>Approve</button></form> "
            f"<form class='inline' method='post' action='{target}'>{token}"
            f"<input type='hidden' name='action' value='reject'>"
            f"<input type='text' name='reason' required placeholder='Why? (becomes a lesson)'>"
            f"<button class='reject'>Reject</button></form>")


def _stage_notes(stage_dirs: list[Path], status_fn) -> str:
    rows = []
    for stage in stage_dirs:
        status = status_fn(stage)
        note = "\n".join(_read(stage / "check.md", 2000).splitlines()[1:]).strip()
        rows.append([escape(stage.name), _status(status), f"<span class='muted'>{escape(note[:400])}</span>"])
    return _table(["Stage", "Status", "Notes"], rows)


def render_episode(root: Path, slug: str, qs: str = "", flash: str = "") -> str | None:
    try:
        ep = studiomod.Episode(root, slug)
    except WorkspaceError:
        return None
    parts = [f"<p class='pending'>{escape(flash)}</p>" if flash else "",
             f"<h2>{escape(ep.config.get('topic', slug))}</h2>",
             f"<p class='muted'>{escape(slug)} - {escape(ep.config.get('format', ''))} - "
             f"{escape(', '.join(ep.config.get('platforms', [])))}</p><div class='grid'><div>"]
    video = ep.stage("05_video") / "video.mp4"
    parts.append(f"<video controls preload='metadata' src='{_media_url(root, video, qs)}'></video>"
                 if video.is_file() else "<p class='muted'>No video rendered yet.</p>")
    parts.append("</div><div>")
    seo = _read(ep.stage("06_seo") / "seo.json")
    if seo:
        parts.append(f"<h3>SEO</h3><pre>{escape(seo)}</pre>")
    parts.append("</div></div>")
    if studiomod.stage_status(ep.stage("07_approval")) == "pending: human approval":
        parts.append(_actions("episode", slug, qs))
    approval = _read(ep.stage("07_approval") / "APPROVAL.md")
    if approval:
        parts.append(f"<h2>Approval checklist</h2><pre>{escape(approval)}</pre>")
    parts.append("<h2>Stages</h2>" + _stage_notes([ep.stage(s) for s in studiomod.STAGES], studiomod.stage_status))
    script = _read(ep.stage("02_script") / "script.md")
    if script:
        parts.append(f"<h2>Script</h2><pre>{escape(script)}</pre>")
    research = _read(ep.stage("01_research") / "research.md", 8000)
    if research:
        parts.append(f"<h2>Research</h2><pre>{escape(research)}</pre>")
    return _page(ep.config.get("topic", slug), "".join(parts), qs)


def render_run(root: Path, name: str, qs: str = "") -> str | None:
    if not _NAME.fullmatch(name) or name in (".", ".."):
        return None
    run_dir = (root / "runs" / name).resolve()
    if run_dir.parent != (root / "runs").resolve() or not run_dir.is_dir():
        return None
    parts = [f"<h2>{escape(name)}</h2><p>{_status(_run_status(run_dir))}</p>"]
    for path in sorted(run_dir.rglob("*")):
        if path.is_file() and path.suffix in (".md", ".txt", ".json", ".log"):
            parts.append(f"<h3>{escape(path.relative_to(run_dir).as_posix())}</h3><pre>{escape(_read(path))}</pre>")
    return _page(name, "".join(parts), qs)


# CLIPIT page

def _clipit_state(state: str) -> str:
    return {"finished": "pass", "failed": "fail: failed", "running": "pending: running",
            "queued": "pending: queued"}.get(state, state)


def render_clipit(root: Path, qs: str = "", flash: str = "") -> str:
    """The CLIPIT page: install status, AI wiring, jobs with diagnoses, the R&D trace, clips and posts."""
    from . import clipit as cm
    parts = [f"<p class='pending'>{escape(flash)}</p>" if flash else "", "<h2>CLIPIT</h2>"]
    home = cm.find_clipit(root)
    if home is None:
        parts.append("<p>No CLIPIT install is linked. Add <code>\"clipit_dir\": \"C:/path/to/CLIPIT\"</code> to "
                     "agentbhai.json (or set AGENTBHAI_CLIPIT_DIR) and reload.</p>")
        return _page("CLIPIT", "".join(parts), qs)

    jobs, posts = cm.load_jobs(home), cm.scheduled_posts(home)
    shown, secrets_set = cm.read_env(home)
    nodes, sota = cm.trace(jobs)
    running = cm.is_running()
    states = Counter(j.state for j in jobs)
    clip_total = sum(len(j.clips) for j in jobs)
    cards = [("CLIPIT app", "running" if running else "stopped"), ("Jobs", len(jobs)),
             ("Finished", states.get("finished", 0)), ("Failed", states.get("failed", 0)),
             ("Active", sum(states.get(s, 0) for s in ("queued", "running", "stopping"))),
             ("Clips made", clip_total), ("Scheduled posts", sum(p.get("status") == "scheduled" for p in posts))]
    parts.append("<div class='cards'>" + "".join(
        f"<div class='card'><b>{escape(str(n))}</b><span>{escape(label)}</span></div>" for label, n in cards)
        + "</div>")
    parts.append(f"<p class='muted'>Folder: {escape(str(home))} - "
                 + (f"<a href='{cm.CLIPIT_URL}'>open CLIPIT</a>" if running
                    else "start it with <code>npm start</code> in that folder") + "</p>")

    wired = cm.uses_agentbhai(shown)
    parts.append("<h2>AI wiring</h2>")
    parts.append(_table(["Setting", "Value"], [[escape(k), escape(v)] for k, v in sorted(shown.items())]
                        + [[escape(k), _status("pass: set") if v else "<span class='muted'>not set</span>"]
                           for k, v in sorted(secrets_set.items())], "CLIPIT has no .env yet."))
    if wired:
        parts.append(f"<p class='pass'>CLIPIT sends {escape(' and '.join(wired))} through AgentBhai.</p>")
    else:
        parts.append("<p>CLIPIT is not using AgentBhai yet. Add this to CLIPIT's <code>.env</code> to give it "
                     "AgentBhai's provider failover, your workspace knowledge and lessons:</p>"
                     f"<pre>{escape(cm.env_snippet())}</pre>")

    parts.append("<h2>Learning (RD-Agent loop)</h2>")
    parts.append("<p class='muted'>Each job is an experiment: its settings are the hypothesis, its outcome is the "
                 "feedback, a retry points at its parent, and a failure's fix is the next hypothesis.</p>")
    parts.append(f"<p>Best working settings so far: <b>{escape(sota.hypothesis())}</b> ({escape(sota.id)})</p>"
                 if sota else "<p class='muted'>No successful job yet, so there is no best-so-far.</p>")
    parts.append(f"<form class='inline' method='post' action='/dashboard/clipit/action{qs}'>"
                 f"<input type='hidden' name='token' value='{ACTION_TOKEN}'>"
                 "<input type='hidden' name='action' value='learn'><button>Learn from CLIPIT jobs</button></form>"
                 " <span class='muted'>Saves new lessons to LESSONS.md; never changes CLIPIT.</span>")
    rows = []
    for node in reversed(nodes):
        job = node["job"]
        rows.append([escape(job.id), escape(job.title[:70]), _status(_clipit_state(job.state)),
                     escape(str(job.data.get("stage", ""))[:60]), escape(node["parent"] or "-"),
                     escape(node["hypothesis"]),
                     f"<span class='{'pass' if node['decision'] else 'fail'}'>{escape(node['feedback'])}</span>",
                     f"<span class='muted'>{escape(node['next'])}</span>"])
    parts.append(_table(["Job", "Title", "State", "Stage", "Retry of", "Hypothesis (settings)", "Feedback",
                         "Next step"], rows, "No CLIPIT jobs yet."))

    parts.append("<h2>Clips</h2>")
    cards_html = []
    for job in reversed(jobs):
        for clip in job.clips[:12]:
            name = str(clip.get("file", ""))
            path = cm.media_path(home, job.id, name, set(MEDIA_TYPES))
            media = (f"<video controls preload='metadata' src='/dashboard/clipit-media/{quote(job.id)}/"
                     f"{quote(name)}{qs}'></video>" if path else "<p class='muted'>File missing.</p>")
            scores = clip.get("scores") if isinstance(clip.get("scores"), dict) else {}
            cards_html.append(
                f"<div><h3>{escape(str(clip.get('title') or name))}</h3>{media}<p class='muted'>"
                f"{escape(str(clip.get('format', '')))}, {escape(str(clip.get('duration', '')))}s, "
                f"{escape(str(clip.get('status', '')))}; "
                f"{escape(', '.join(f'{k} {v}' for k, v in scores.items()))}<br>"
                f"{escape(str(clip.get('reason') or ''))}</p></div>")
    parts.append("<div class='grid'>" + ("".join(cards_html) or "<p class='muted'>No clips rendered yet.</p>")
                 + "</div>")

    parts.append("<h2>Scheduled posts</h2>")
    parts.append(_table(["When", "Title", "Platforms", "Status"],
                        [[escape(str(p.get("scheduled_at", ""))), escape(str(p.get("title", ""))),
                          escape(", ".join(map(str, p.get("platforms", [])))), _status(str(p.get("status", "")))]
                         for p in sorted(posts, key=lambda p: str(p.get("scheduled_at", "")), reverse=True)[:30]],
                        "Nothing scheduled."))
    lessons = [l for l in all_lessons(root) if "CLIPIT" in l]
    parts.append(f"<h2>CLIPIT lessons ({len(lessons)})</h2>")
    parts.append(_table(["Lesson"], [[escape(l)] for l in lessons[::-1]], "None yet. Press Learn above."))
    return _page("CLIPIT", "".join(parts), qs)


def clipit_media(root: Path, job_id: str, name: str) -> Path | None:
    from . import clipit as cm
    home = cm.find_clipit(root)
    return cm.media_path(home, job_id, name, set(MEDIA_TYPES)) if home else None


def clipit_action(root: Path, form: dict[str, str]) -> str:
    if not hmac.compare_digest(form.get("token", "").encode(), ACTION_TOKEN.encode()):
        raise WorkspaceError("This page is stale or the request did not come from the dashboard. Reload it.")
    if form.get("action") != "learn":
        raise WorkspaceError("Unknown action.")
    from . import clipit as cm
    home = cm.find_clipit(root)
    if home is None:
        raise WorkspaceError("No CLIPIT install is linked.")
    count, added = cm.learn(root, home)
    return f"Read {count} CLIPIT job(s); saved {added} new lesson(s)."


# Media and actions

def media_path(root: Path, rel: str) -> Path | None:
    """A file under studio/ with an allowed media type, or None. Blocks traversal and other folders."""
    base = (root / studiomod.STUDIO_DIR).resolve()
    try:
        path = (base / rel).resolve()
    except (OSError, ValueError):
        return None
    if not path.is_relative_to(base) or not path.is_file() or path.suffix.lower() not in MEDIA_TYPES:
        return None
    return path


def apply_action(root: Path, kind: str, slug: str, form: dict[str, str]) -> str:
    """Approve or reject a studio episode. Raises WorkspaceError on a bad token or request."""
    if not hmac.compare_digest(form.get("token", "").encode(), ACTION_TOKEN.encode()):
        raise WorkspaceError("This page is stale or the request did not come from the dashboard. Reload it.")
    action, reason = form.get("action", ""), form.get("reason", "")
    if kind == "episode":
        ep = studiomod.Episode(root, slug)
        if action == "approve":
            studiomod.approve(ep)
            return "Approved. It can now be published."
        if action == "reject":
            studiomod.reject(ep, reason)
            return "Rejected. The reason was saved as a lesson."
    raise WorkspaceError("Unknown action.")
