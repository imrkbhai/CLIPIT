"""SQLite store for publications, metrics snapshots, proposed lessons and the activity log."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS publications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode TEXT NOT NULL,
    platform TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled',      -- scheduled | publishing | published | failed | cancelled
    scheduled_at TEXT NOT NULL,
    published_at TEXT,
    remote_id TEXT,
    url TEXT,
    error TEXT,
    title TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(episode, platform)
);
CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    publication_id INTEGER NOT NULL REFERENCES publications(id) ON DELETE CASCADE,
    span TEXT NOT NULL,                             -- 24h | 7d
    views INTEGER, likes INTEGER, comments INTEGER, shares INTEGER, saves INTEGER,
    watch_minutes REAL,
    collected_at TEXT NOT NULL,
    UNIQUE(publication_id, span)
);
CREATE TABLE IF NOT EXISTS proposed_lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL UNIQUE,
    evidence TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',         -- pending | approved | rejected
    created_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    message TEXT NOT NULL
);
"""

_lock = threading.RLock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def connect():
    with _lock:
        conn = _connect(config.db_path())
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def rows(sql: str, params: tuple = ()) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def execute(sql: str, params: tuple = ()) -> int:
    with connect() as conn:
        return conn.execute(sql, params).lastrowid


def log(kind: str, message: str) -> None:
    execute("INSERT INTO activity (at, kind, message) VALUES (?, ?, ?)", (now(), kind, message[:2000]))


def recent_activity(limit: int = 50) -> list[dict]:
    return rows("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,))
