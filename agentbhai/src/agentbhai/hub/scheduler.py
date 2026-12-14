"""Background jobs: publishing queue, analytics windows, lesson proposals and the autopilot cadence.

Mirrors Agenttube's schedule. No job can approve content; approval only happens through the inbox.
"""
from __future__ import annotations

import os

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import analytics, autopilot, config, db, learning, publisher

_scheduler: BackgroundScheduler | None = None


def _safe(name: str, fn) -> None:
    try:
        fn()
    except Exception as error:
        db.log("scheduler", f"{name} failed: {error}")


def _learn() -> None:
    analytics.collect()
    learning.propose()


def _autopilot_trigger() -> CronTrigger:
    hour, minute = (int(x) for x in config.load_settings()["autopilot"]["run_at"].split(":"))
    return CronTrigger(hour=hour, minute=minute)


def start() -> BackgroundScheduler | None:
    global _scheduler
    if os.environ.get("AGENTBHAI_HUB_SCHEDULER", "1") == "0" or _scheduler:
        return _scheduler
    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(lambda: _safe("publish", publisher.run_due), "interval", minutes=1, id="publish",
                       max_instances=1, coalesce=True)
    _scheduler.add_job(lambda: _safe("analytics", _learn), "interval", minutes=30, id="analytics",
                       max_instances=1, coalesce=True)
    _scheduler.add_job(lambda: _safe("autopilot", autopilot.run_once), _autopilot_trigger(), id="autopilot",
                       max_instances=1, coalesce=True)
    _scheduler.start()
    return _scheduler


def reschedule_autopilot() -> None:
    if _scheduler:
        _scheduler.reschedule_job("autopilot", trigger=_autopilot_trigger())


def jobs() -> list[dict]:
    if not _scheduler:
        return []
    return [{"id": j.id, "next_run": j.next_run_time.isoformat() if j.next_run_time else None}
            for j in _scheduler.get_jobs()]


def shutdown() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None
