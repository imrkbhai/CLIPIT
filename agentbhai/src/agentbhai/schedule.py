"""Run AgentBhai commands on an interval. Jobs live in schedules.json; `schedule run` executes due
jobs (once, or continuously with --forever). Jobs run without a terminal, so agent writes and commands
need `auto_approve_writes` / `allowed_commands`; anything else is denied."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .loop import new_run_dir
from .workspace import WorkspaceError

SCHEDULE_FILE = "schedules.json"
ALLOWED_COMMANDS = {"ask", "agent", "team", "loop", "review", "audit", "graph", "recipe", "embed", "index", "icm",
                    "studio"}
STUDIO_JOB_ACTIONS = {"make", "run", "clip", "trends", "status"}
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
MIN_INTERVAL = 60


@dataclass(frozen=True)
class JobRun:
    name: str
    exit_code: int
    log: Path


def parse_interval(text: str) -> int:
    match = re.fullmatch(r"\s*(\d+)\s*([smhd])\s*", text.casefold())
    if not match:
        raise WorkspaceError("Interval looks like 30m, 2h, 1d or 90s.")
    seconds = int(match.group(1)) * _UNITS[match.group(2)]
    if seconds < MIN_INTERVAL:
        raise WorkspaceError(f"Interval must be at least {MIN_INTERVAL} seconds.")
    return seconds


def _load(root: Path) -> list[dict]:
    path = root / SCHEDULE_FILE
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise WorkspaceError(f"Invalid {SCHEDULE_FILE}: {error}") from error
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        raise WorkspaceError(f'{SCHEDULE_FILE} must contain a "jobs" list.')
    return jobs


def _save(root: Path, jobs: list[dict]) -> None:
    path = root / SCHEDULE_FILE
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"jobs": jobs}, indent=2), encoding="utf-8")
    os.replace(temp, path)


def add_job(root: Path, name: str, every: str, args: list[str]) -> dict:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", name):
        raise WorkspaceError("Job names use lowercase letters, digits and hyphens.")
    if not args or args[0] not in ALLOWED_COMMANDS:
        raise WorkspaceError(f"A job runs one AgentBhai command: {', '.join(sorted(ALLOWED_COMMANDS))}.")
    if args[0] == "studio" and (len(args) < 2 or args[1] not in STUDIO_JOB_ACTIONS):
        raise WorkspaceError(f"Scheduled studio jobs can only {', '.join(sorted(STUDIO_JOB_ACTIONS))}; "
                             "approving stays a human decision.")
    if "--workspace" in args:
        raise WorkspaceError("Leave out --workspace; jobs always run in this workspace.")
    jobs = _load(root)
    if any(job.get("name") == name for job in jobs):
        raise WorkspaceError(f"A job named '{name}' already exists.")
    job = {"name": name, "every": every.strip(), "seconds": parse_interval(every), "args": args,
           "enabled": True, "last_run": None, "last_status": None}
    jobs.append(job)
    _save(root, jobs)
    return job


def remove_job(root: Path, name: str) -> None:
    jobs = _load(root)
    kept = [job for job in jobs if job.get("name") != name]
    if len(kept) == len(jobs):
        raise WorkspaceError(f"No job named '{name}'.")
    _save(root, kept)


def list_jobs(root: Path) -> list[dict]:
    return _load(root)


def _is_due(job: dict, now: datetime) -> bool:
    if not job.get("enabled", True):
        return False
    last = job.get("last_run")
    if not last:
        return True
    try:
        return now - datetime.fromisoformat(last) >= timedelta(seconds=int(job["seconds"]))
    except (ValueError, KeyError, TypeError):
        return True


def run_job(root: Path, job: dict, timeout: int = 3600) -> JobRun:
    args = [str(a) for a in job.get("args", [])]
    if not args or args[0] not in ALLOWED_COMMANDS or (
            args[0] == "studio" and (len(args) < 2 or args[1] not in STUDIO_JOB_ACTIONS)):
        raise WorkspaceError(f"Job '{job.get('name')}' has a command that is not allowed.")
    run_dir = new_run_dir(root, "schedule", str(job["name"]))
    command = [sys.executable, "-m", "agentbhai.cli", *args, "--workspace", str(root)]
    started = datetime.now()
    try:
        result = subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout,
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        code, output = result.returncode, (result.stdout + "\n" + result.stderr).strip()
    except subprocess.TimeoutExpired:
        code, output = 124, f"timed out after {timeout}s"
    log = run_dir / "log.md"
    log.write_text(f"# Scheduled job: {job['name']}\n\nCommand: `agentbhai {' '.join(args)}`\n"
                   f"Started: {started.isoformat(timespec='seconds')}\nCheck: {'pass' if code == 0 else 'fail'}\n"
                   f"Exit code: {code}\n\n```text\n{output}\n```\n", encoding="utf-8")
    return JobRun(str(job["name"]), code, log)


def run_due(root: Path, now: datetime | None = None, timeout: int = 3600) -> list[JobRun]:
    now = now or datetime.now()
    runs = []
    for job in _load(root):
        if not _is_due(job, now):
            continue
        run = run_job(root, job, timeout)
        runs.append(run)
        jobs = _load(root)  # reload so edits made while the job ran are kept
        for stored in jobs:
            if stored.get("name") == job["name"]:
                stored["last_run"] = now.isoformat(timespec="seconds")
                stored["last_status"] = "pass" if run.exit_code == 0 else f"fail ({run.exit_code})"
        _save(root, jobs)
    return runs


def run_forever(root: Path, poll_seconds: int = 30, timeout: int = 3600, log=print) -> None:
    log(f"Scheduler running for {root}. Ctrl+C to stop.")
    while True:
        for run in run_due(root, timeout=timeout):
            log(f"{datetime.now():%H:%M:%S} {run.name}: exit {run.exit_code} -> {run.log.relative_to(root)}")
        time.sleep(poll_seconds)
