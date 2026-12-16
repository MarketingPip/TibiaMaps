"""TDD spec: the download ledger — the thing that makes reruns safe.

Requirements from the brief: "make sure we never go over same links if we run
again / get sig kill / error etc". So:

* every link attempt is recorded *before* the download starts (claim), so a
  SIGKILL mid-download still leaves evidence;
* a claimed-but-never-finished link is retried only after its claim goes stale;
* finished links (any terminal state) are never fetched again unless forced;
* the ledger is append-only JSONL, crash-truncated lines are ignored, and it
  compacts into a snapshot without losing information.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from otdl.ledger import Ledger, LedgerEntry


def test_claim_then_finish_blocks_refetch(tmp_path):
    led = Ledger(tmp_path / "ledger.jsonl")
    assert led.should_fetch("t1|https://x/a.zip") is True

    claim = led.claim("t1|https://x/a.zip", url="https://x/a.zip", thread_id="t1")
    assert claim.state == "claimed"
    assert led.should_fetch("t1|https://x/a.zip") is False, "in-flight claim blocks a second worker"

    led.finish("t1|https://x/a.zip", state="done", bytes_total=10, sha256="a" * 64)
    assert led.should_fetch("t1|https://x/a.zip") is False
    assert led.entry("t1|https://x/a.zip").state == "done"


def test_sigkill_leaves_stale_claim_that_can_be_retried(tmp_path):
    path = tmp_path / "ledger.jsonl"
    led = Ledger(path, claim_ttl=0.05)
    led.claim("k", url="https://x/a.zip")
    assert led.should_fetch("k") is False
    time.sleep(0.08)
    assert led.should_fetch("k") is True, "stale claim (crashed run) must be retryable"
    led.claim("k", url="https://x/a.zip")
    led.finish("k", state="dead", error="404")
    assert led.should_fetch("k") is False


def test_force_ignores_history_but_still_records(tmp_path):
    led = Ledger(tmp_path / "ledger.jsonl")
    led.claim("k", url="https://x/a.zip")
    led.finish("k", state="done")
    assert led.should_fetch("k", force=True) is True
    led.claim("k", url="https://x/a.zip", force=True)
    assert led.entry("k").attempts == 2


def test_retryable_states_can_be_reopened(tmp_path):
    led = Ledger(tmp_path / "ledger.jsonl")
    for key, state in [("a", "failed"), ("b", "dead"), ("c", "needs_login"), ("d", "done")]:
        led.claim(key, url=f"https://x/{key}")
        led.finish(key, state=state)
    assert led.should_fetch("a") is True, "failed is retryable"
    assert led.should_fetch("b") is False, "dead is terminal"
    assert led.should_fetch("c", retry_states=("needs_login",)) is True
    assert led.should_fetch("d") is False


def test_corrupt_tail_from_a_kill_is_tolerated(tmp_path):
    path = tmp_path / "ledger.jsonl"
    led = Ledger(path)
    led.claim("k1", url="https://x/1")
    led.finish("k1", state="done")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write('{"key": "k2", "url": "https://x/2", "state": "cla')  # truncated by SIGKILL
    led2 = Ledger(path)
    assert led2.entry("k1").state == "done"
    assert led2.should_fetch("k2") is True
    assert led2.corrupt_lines == 1


def test_compaction_preserves_state_and_shrinks_file(tmp_path):
    path = tmp_path / "ledger.jsonl"
    led = Ledger(path)
    for i in range(50):
        key = f"k{i % 5}"
        led.claim(key, url=f"https://x/{key}")
        led.finish(key, state="done", bytes_total=i)
    size_before = path.stat().st_size
    entries = led.compact(keep_history=1)
    assert len(entries) == 5
    assert path.stat().st_size < size_before
    assert all(led.entry(f"k{i}").state == "done" for i in range(5))
    # history of attempts is kept for auditing
    assert led.entry("k0").attempts >= 1


def test_summary_counts_and_exports(tmp_path):
    led = Ledger(tmp_path / "ledger.jsonl")
    for key, state in [("a", "done"), ("b", "done"), ("c", "dead"), ("d", "needs_login")]:
        led.claim(key, url=f"https://x/{key}")
        led.finish(key, state=state, bytes_total=5)
    s = led.summary()
    assert s["done"] == 2 and s["dead"] == 1 and s["needs_login"] == 1
    assert s["bytes"] == 10
    led.write_json()
    dump = json.loads((tmp_path / "ledger.json").read_text())
    assert dump["counts"]["done"] == 2


def test_ledger_is_safe_under_threads(tmp_path):
    import threading

    led = Ledger(tmp_path / "ledger.jsonl")
    def work(i):
        key = f"k{i}"
        assert led.claim(key, url=f"https://x/{i}") is not None
        led.finish(key, state="done")

    threads = [threading.Thread(target=work, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert led.summary()["done"] == 40
    # a second process view sees everything (no lost writes)
    assert Ledger(tmp_path / "ledger.jsonl").summary()["done"] == 40


def test_entry_roundtrip():
    e = LedgerEntry(key="k", url="u", thread_id="t", state="done", attempts=2,
                    bytes_total=3, sha256="s", path="p", host="h", kind="mega")
    assert LedgerEntry.from_dict(e.to_dict()).to_dict() == e.to_dict()


def test_retry_pass_reopens_previous_failures(tmp_path):
    """`--retry-failed` must actually retry failed/blocked from earlier runs."""
    led = Ledger(tmp_path / "ledger.jsonl")
    for key, state in [("a", "failed"), ("b", "blocked"), ("c", "done")]:
        led.claim(key, url=f"https://x/{key}")
        led.finish(key, state=state)
    assert led.should_fetch("a", retry_states=("failed", "blocked")) is True
    assert led.should_fetch("b", retry_states=("failed", "blocked")) is True
    assert led.should_fetch("c", retry_states=("failed", "blocked")) is False


def test_gives_up_after_max_attempts(tmp_path):
    """A host that always fails must stop being retried every single run."""
    led = Ledger(tmp_path / "ledger.jsonl", max_attempts=3)
    for _ in range(3):
        assert led.should_fetch("k") is True
        led.claim("k", url="https://dead.example/x.zip")
        led.finish("k", state="failed", error="ConnectError")
    assert led.should_fetch("k") is False, "3 attempts is enough"
    assert led.summary()["failed"] == 1
    # explicit force still re-checks
    assert led.should_fetch("k", force=True) is True
