"""SQLite resume/retry store. Survives restarts and makes reruns cheap."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .models import Candidate, Thread

SCHEMA = """
CREATE TABLE IF NOT EXISTS threads (
    url TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    crawled_at TEXT
);
CREATE TABLE IF NOT EXISTS candidates (
    key TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    thread_id TEXT,
    thread_url TEXT,
    state TEXT NOT NULL,
    tried INTEGER DEFAULT 0,
    data TEXT NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_candidates_state ON candidates(state);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT DEFAULT CURRENT_TIMESTAMP,
    level TEXT,
    message TEXT
);
"""


class StateDB:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # ------------------------------------------------------------------ threads
    def record_thread_crawl(self, url: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO threads(url, data, crawled_at) VALUES(?,?,CURRENT_TIMESTAMP) "
                "ON CONFLICT(url) DO UPDATE SET data=excluded.data, crawled_at=CURRENT_TIMESTAMP",
                (url, json.dumps(data)),
            )
            self._conn.commit()

    def was_thread_crawled(self, url: str) -> bool:
        row = self._conn.execute("SELECT 1 FROM threads WHERE url=?", (url,)).fetchone()
        return bool(row)

    # --------------------------------------------------------------- candidates
    def upsert_candidate(self, c: Candidate) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO candidates(key, url, thread_id, thread_url, state, tried, data) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                "state=excluded.state, tried=excluded.tried, data=excluded.data, "
                "updated_at=CURRENT_TIMESTAMP",
                (c.key, c.url, c.thread_id, c.thread_url, c.state, c.tried, json.dumps(c.to_dict())),
            )
            self._conn.commit()

    def get_candidate(self, key: str) -> Candidate | None:
        row = self._conn.execute(
            "SELECT data FROM candidates WHERE key=? OR url=? LIMIT 1", (key, key)
        ).fetchone()
        return Candidate.from_dict(json.loads(row[0])) if row else None

    def candidates_for_thread(self, thread_id: str, thread_url: str = "") -> list[Candidate]:
        rows = self._conn.execute(
            "SELECT data FROM candidates WHERE thread_id=? OR thread_url=?",
            (thread_id, thread_url),
        ).fetchall()
        return [Candidate.from_dict(json.loads(r[0])) for r in rows]

    def has_hash(self, sha256: str) -> bool:
        if not sha256:
            return False
        row = self._conn.execute(
            "SELECT 1 FROM candidates WHERE state='done' AND data LIKE ? LIMIT 1",
            (f'%"sha256": "{sha256}"%',),
        ).fetchone()
        return bool(row)

    def known_states(self) -> dict[str, str]:
        return {
            url: state
            for url, state in self._conn.execute("SELECT key, state FROM candidates").fetchall()
        }

    def requeue(self, states: tuple[str, ...] = ("failed", "blocked")) -> int:
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE candidates SET state='pending' WHERE state IN ({','.join('?' * len(states))})",
                states,
            )
            self._conn.commit()
            return cur.rowcount

    # ------------------------------------------------------------------- misc
    def log(self, level: str, message: str) -> None:
        with self._lock:
            self._conn.execute("INSERT INTO events(level, message) VALUES(?,?)", (level, message))
            self._conn.commit()

    def counts(self) -> dict[str, Any]:
        c = self._conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        t = self._conn.execute("SELECT COUNT(*) FROM threads").fetchone()[0]
        by_state = dict(self._conn.execute(
            "SELECT state, COUNT(*) FROM candidates GROUP BY state").fetchall())
        return {"candidates": c, "threads": t, "by_state": by_state}

    def close(self) -> None:
        self._conn.close()
