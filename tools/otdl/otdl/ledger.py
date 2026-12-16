"""Crash-safe download ledger (append-only JSONL).

Why append-only: the runner gets SIGKILLed, the box reboots, Actions times out.
A line that was half-written is simply ignored on load, and a *claim* written
before the bytes start flowing means a killed run never re-downloads something
a later run already has — and never treats an interrupted download as finished.

Entry states
------------
``claimed``      in flight right now (or the process died — becomes stale)
``done``         downloaded + verified
``duplicate``    same bytes as something already archived
``dead``         host says gone (404/410/removed) — terminal
``needs_login``  forum wall (retryable with cookies)
``blocked``      JS/Cloudflare gate that the browser tier could not clear
``failed``       network/parse error (retryable)
``skipped``      unsupported by design (folders, oversize)
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

TERMINAL = frozenset({"done", "duplicate", "dead", "skipped"})
RETRYABLE = frozenset({"failed", "blocked", "needs_login"})
ALL_STATES = TERMINAL | RETRYABLE | {"claimed", "pending"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class LedgerEntry:
    key: str
    url: str = ""
    thread_id: str = ""
    state: str = "pending"
    attempts: int = 0
    bytes_total: int = 0
    sha256: str = ""
    path: str = ""
    host: str = ""
    kind: str = ""
    error: str = ""
    backend: str = ""
    first_seen: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)
    claimed_at: float = 0.0  # epoch seconds, for staleness

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "LedgerEntry":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})


class Ledger:
    """Thread-safe, multi-process-tolerant record of every link ever attempted."""

    def __init__(self, path: str | Path, claim_ttl: float = 6 * 3600.0, max_attempts: int = 3):
        self.path = Path(path)
        self.max_attempts = max_attempts
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.claim_ttl = claim_ttl
        self.corrupt_lines = 0
        self._lock = threading.RLock()
        self._entries: dict[str, LedgerEntry] = {}
        self._load()

    # ------------------------------------------------------------------ load
    def _load(self) -> None:
        if not self.path.exists():
            return
        with open(self.path, "r", encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    rec = json.loads(raw)
                except json.JSONDecodeError:
                    self.corrupt_lines += 1  # killed mid-write: ignore the tail
                    continue
                key = rec.get("key")
                if not key:
                    continue
                self._entries[key] = LedgerEntry.from_dict(rec)

    # ----------------------------------------------------------------- write
    def _append(self, entry: LedgerEntry) -> None:
        line = json.dumps(entry.to_dict(), ensure_ascii=False)
        with self._lock, open(self.path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())  # survive SIGKILL right after the write

    def claim(
        self,
        key: str,
        url: str = "",
        thread_id: str = "",
        host: str = "",
        kind: str = "",
        force: bool = False,
    ) -> LedgerEntry | None:
        """Reserve a link. Returns None if it must not be fetched (already handled)."""
        with self._lock:
            entry = self._entries.get(key)
            if entry and not force and not self._is_available(entry):
                return None
            entry = entry or LedgerEntry(key=key, first_seen=_now_iso())
            entry.url = url or entry.url
            entry.thread_id = thread_id or entry.thread_id
            entry.host = host or entry.host
            entry.kind = kind or entry.kind
            entry.state = "claimed"
            entry.attempts += 1
            entry.claimed_at = time.time()
            entry.updated_at = _now_iso()
            entry.error = ""
            self._entries[key] = entry
            self._append(entry)
            return entry

    def finish(self, key: str, state: str, **kw: Any) -> LedgerEntry:
        with self._lock:
            entry = self._entries.get(key) or LedgerEntry(key=key, first_seen=_now_iso())
            entry.state = state
            entry.updated_at = _now_iso()
            entry.claimed_at = 0.0
            for name, value in kw.items():
                if hasattr(entry, name) and value is not None:
                    setattr(entry, name, value)
            self._entries[key] = entry
            self._append(entry)
            return entry

    def release(self, key: str, error: str = "interrupted") -> None:
        """Give a claim back after a caught error so the next run retries it."""
        self.finish(key, "failed", error=error, claimed_at=0.0)

    # ------------------------------------------------------------------ read
    def _is_stale(self, entry: LedgerEntry) -> bool:
        return (time.time() - (entry.claimed_at or 0.0)) > self.claim_ttl

    def _is_available(self, entry: LedgerEntry) -> bool:
        """Default policy: retry transient failures, never repeat finished work."""
        if entry.state == "claimed":
            return self._is_stale(entry)  # crashed run → retry
        if entry.state in ("failed", "blocked") and entry.attempts < self.max_attempts:
            return True  # transient — but only max_attempts times, then we stop
        return False

    def should_fetch(
        self,
        key: str,
        force: bool = False,
        retry_states: Iterable[str] = (),
    ) -> bool:
        if force:
            return True
        entry = self._entries.get(key)
        if entry is None:
            return True
        if entry.state in set(retry_states):
            return True
        return self._is_available(entry)

    def entry(self, key: str) -> LedgerEntry | None:
        return self._entries.get(key)

    def entries(self) -> list[LedgerEntry]:
        return list(self._entries.values())

    def stale_claims(self) -> list[LedgerEntry]:
        return [e for e in self._entries.values()
                if e.state == "claimed" and self._is_stale(e)]

    # --------------------------------------------------------------- exports
    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        total_bytes = 0
        for e in self._entries.values():
            counts[e.state] = counts.get(e.state, 0) + 1
            if e.state in ("done", "duplicate"):
                total_bytes += int(e.bytes_total or 0)
        return {
            "links": len(self._entries),
            "counts": counts,
            "bytes": total_bytes,
            "corrupt_lines": self.corrupt_lines,
            **{k: counts.get(k, 0) for k in ALL_STATES},
        }

    def write_json(self, path: str | Path | None = None) -> Path:
        out = Path(path) if path else self.path.with_suffix(".json")
        data = {
            "generated_at": _now_iso(),
            "counts": self.summary(),
            "entries": [e.to_dict() for e in sorted(self._entries.values(), key=lambda x: x.key)],
        }
        out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return out

    def compact(self, keep_history: int = 1) -> dict[str, LedgerEntry]:
        """Rewrite the log with one line per entry (crash-safe via tmp+rename)."""
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            attempts: dict[str, int] = {}
            with open(tmp, "w", encoding="utf-8") as fh:
                for key, entry in self._entries.items():
                    payload = entry.to_dict()
                    payload["attempts"] = entry.attempts
                    attempts[key] = entry.attempts
                    fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            _ = keep_history
            return dict(self._entries)
