"""TDD spec: crawler pipelines (page -> threads -> candidates), threaded runner, archive."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from otdl import archive
from otdl.models import Candidate, Source, Thread
from otdl.pipeline import CandidateHarvester, ThreadCollector
from otdl.threadpool import run_blocking_in_threads

FIX = Path(__file__).parent / "fixtures"


class FakeFetcher:
    """Async fetcher stub that replays fixture pages keyed by URL substring."""

    def __init__(self, routes: dict[str, str]):
        self.routes = routes
        self.calls: list[str] = []

    async def get(self, url: str) -> str:
        self.calls.append(url)
        for needle, body in self.routes.items():
            if needle in url:
                return body
        raise LookupError(f"no route for {url}")


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8", errors="replace")


def test_thread_collector_walks_pages_up_to_max_pages():
    fetcher = FakeFetcher({
        "distributions.18/page-2": read("forum_page8.html"),
        "distributions.18": read("forum_page1.html"),
    })
    src = Source.from_dict({"url": "https://otland.net/forums/distributions.18/", "max_pages": 2})
    collector = ThreadCollector(fetcher, max_pages=2)
    threads = asyncio.run(collector.collect(src))
    assert len(threads) >= 20
    assert any("/page-2" in u for u in fetcher.calls)
    assert not any("/page-3" in u for u in fetcher.calls)
    # dedupe across pages (page-2 fixture overlaps page-1)
    assert len({t.id for t in threads}) == len(threads)


def test_thread_collector_respects_max_threads():
    fetcher = FakeFetcher({"distributions.18": read("forum_page1.html")})
    src = Source.from_dict({"url": "https://otland.net/forums/distributions.18/"})
    threads = asyncio.run(ThreadCollector(fetcher, max_threads=3).collect(src))
    assert len(threads) == 3


def test_candidate_harvester_maps_links_to_threads():
    threads = [Thread(
        id="264701",
        url="https://otland.net/threads/12-x-otservbr-global.264701/",
        title="[12.x] OTServBR-Global",
        version="12.x",
    )]
    fetcher = FakeFetcher({"otservbr-global.264701": read("thread_otservbr.html")})
    cands = asyncio.run(CandidateHarvester(fetcher).harvest(threads))
    assert cands
    assert {c.thread_id for c in cands} == {"264701"}
    assert {c.thread_version for c in cands} == {"12.x"}
    by_kind = {c.kind for c in cands}
    assert "github" in by_kind and "attachment" in by_kind
    assert len({c.url for c in cands}) == len(cands), "candidates must be deduped"


def test_candidate_harvester_survives_dead_threads():
    threads = [
        Thread(id="1", url="https://otland.net/threads/dead.1/", title="x"),
        Thread(id="264701", url="https://otland.net/threads/12-x-otservbr-global.264701/",
               title="[12.x] OTServBR-Global"),
    ]
    fetcher = FakeFetcher({"otservbr-global.264701": read("thread_otservbr.html")})
    cands = asyncio.run(CandidateHarvester(fetcher).harvest(threads))
    assert cands


def test_run_blocking_in_threads_is_bounded_and_ordered():
    import threading
    import time

    active = {"now": 0, "peak": 0}
    lock = threading.Lock()

    def work(i):
        with lock:
            active["now"] += 1
            active["peak"] = max(active["peak"], active["now"])
        time.sleep(0.05)
        with lock:
            active["now"] -= 1
        return i * 2

    results = run_blocking_in_threads(work, list(range(12)), max_workers=4)
    assert results == [i * 2 for i in range(12)]
    assert 1 < active["peak"] <= 4


def test_run_blocking_in_threads_reports_errors_without_aborting():
    def work(i):
        if i == 3:
            raise ValueError("boom")
        return i

    results = run_blocking_in_threads(work, list(range(5)), max_workers=2, on_error="none")
    assert results[0] == 0
    assert results[3] is None
    assert results[4] == 4


def test_archive_layout_and_manifest(tmp_path):
    store = archive.Archive(tmp_path)
    thread = Thread(
        id="270332",
        url="https://otland.net/threads/nightly.270332/",
        title="[10.98] Nightly packages",
        version="10.98",
        author="Don Daniello",
        forum="Distributions",
        forum_slug="distributions.18",
    )
    cand = Candidate(url="https://example.com/x.zip", thread_url=thread.url,
                     thread_id=thread.id, thread_version=thread.version,
                     host="example.com", kind="direct")
    src = tmp_path / "src.bin"
    src.write_bytes(b"payload")
    cand.mark("done", bytes_total=7, sha256="b" * 64, path=str(src))

    item_dir = store.record(thread, [cand], source_file=src)
    assert item_dir.exists()
    manifest = json.loads((item_dir / "manifest.json").read_text())
    assert manifest["thread"]["id"] == "270332"
    assert manifest["files"][0]["sha256"] == "b" * 64
    assert (item_dir / "files" / "x.zip").exists()

    # idempotent: recording twice must not duplicate the file
    store.record(thread, [cand], source_file=src)
    assert len(list((item_dir / "files").iterdir())) == 1

    index = store.rebuild_index()
    assert index["threads"][0]["id"] == "270332"


def test_archive_keeps_failed_targets_in_manifest(tmp_path):
    store = archive.Archive(tmp_path)
    thread = Thread(id="9", url="https://otland.net/threads/t.9/", title="[8.6] t", version="8.6")
    dead = Candidate(url="https://rapidshare.com/files/123", thread_url=thread.url,
                     thread_id="9", host="rapidshare.com", kind="direct")
    dead.mark("dead", error="HTTP 404")
    item_dir = store.record(thread, [dead])
    m = json.loads((item_dir / "manifest.json").read_text())
    assert m["failed"][0]["state"] == "dead"
    assert not (item_dir / "files").exists() or not list((item_dir / "files").iterdir())


def test_state_db_roundtrip(tmp_path):
    from otdl.state import StateDB

    db = StateDB(tmp_path / "state.db")
    c = Candidate(url="https://example.com/a.zip", thread_url="t", host="example.com", kind="direct")
    db.upsert_candidate(c)
    assert db.get_candidate(c.url).state == "pending"
    c.mark("dead", error="404")
    db.upsert_candidate(c)
    assert db.get_candidate(c.url).state == "dead"
    db.record_thread_crawl("https://otland.net/threads/x.1/", {"title": "x"})
    assert db.was_thread_crawled("https://otland.net/threads/x.1/")
    assert db.counts()["candidates"] == 1


def test_verify_archive_detects_corruption_and_missing(tmp_path):
    from otdl.archive import verify_archive

    store = archive.Archive(tmp_path)
    thread = Thread(id="1", url="https://otland.net/threads/a.1/", title="[8.6] a", version="8.6")
    src = tmp_path / "good.zip"
    src.write_bytes(b"good")
    import hashlib

    cand = Candidate(url="https://example.com/good.zip", thread_url=thread.url,
                     thread_id="1", host="example.com", kind="direct")
    cand.filename = "good.zip"
    cand.mark("done", bytes_total=4, sha256=hashlib.sha256(b"good").hexdigest(), path=str(src))
    item = store.record(thread, [cand])

    assert verify_archive(tmp_path)["clean"] is True

    archived = item / "files" / "good.zip"
    archived.write_bytes(b"tampered")
    report = verify_archive(tmp_path)
    assert report["corrupt"] == 1 and report["clean"] is False

    archived.unlink()
    assert verify_archive(tmp_path)["missing"] == 1


def test_replayed_candidates_are_revalidated_against_todays_rules(tmp_path):
    """Rules change: a link that is 'skip' today must not be re-attempted from state."""
    import asyncio

    from otdl.runner import RunConfig, Runner

    class Fetcher:
        async def get(self, url):
            return read("forum_page1.html") if "forums/" in url else read("thread_nightly.html")

        async def close(self):
            pass

    cfg = RunConfig(
        archive_dir=tmp_path / "archive",
        sources=[Source(url="https://otland.net/forums/distributions.18/")],
        max_pages=1, max_threads=1, workers=2, log=lambda m: None,
    )
    runner = Runner(cfg, fetcher=Fetcher())
    # seed state.db with a candidate that is invalid under current rules
    from otdl.models import Candidate

    bad = Candidate(url="http://https://blackfun.eu/?subtopic=download",
                    thread_url="https://otland.net/threads/10-98-nightly.270332/",
                    thread_id="270332", kind="direct", state="failed")
    runner.state.upsert_candidate(bad)
    runner.state.record_thread_crawl(bad.thread_url, {})

    cands = asyncio.run(runner.harvest(runner._injected_fetcher, []))
    assert all("blackfun" not in c.url for c in cands), "invalid link replayed from state"
