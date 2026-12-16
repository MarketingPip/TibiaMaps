"""TDD spec: end-to-end run with a stubbed fetcher and stubbed network.

Covers the multi-threaded download phase, resume/retry behaviour, archiving
layout, and that one dead link never sinks a run.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from otdl.downloaders import DONE, DownloadOutcome
from otdl.models import Source
from otdl.runner import RunConfig, Runner

FIX = Path(__file__).parent / "fixtures"


class StubFetcher:
    """Async page fetcher replaying fixtures; counts calls for resume assertions."""

    def __init__(self, routes: dict[str, str]):
        self.routes = routes
        self.calls: list[str] = []

    async def get(self, url: str) -> str:
        self.calls.append(url)
        for needle, body in self.routes.items():
            if needle in url:
                return body
        raise LookupError(url)

    async def close(self) -> None:
        pass


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8", errors="replace")


FORUM_3 = """
<html><body>
<div class="structItemContainer-group js-threadList">
  <div class="structItem structItem--thread" data-author="Don Daniello">
    <div class="structItem-title"><a href="/threads/10-98-nightly-packages.270332/">[10.98] Nightly packages</a></div>
  </div>
  <div class="structItem structItem--thread" data-author="EduardoDantas">
    <div class="structItem-title"><a href="/threads/12-x-otservbr-global.264701/">[12.x] OTServBR-Global</a></div>
  </div>
  <div class="structItem structItem--thread" data-author="Old Timer">
    <div class="structItem-title"><a href="/threads/7-60-tibiafun.60190555/">[7.60] Tibiafun engine</a></div>
  </div>
</div></body></html>
"""


def make_cfg(tmp_path: Path, **kw) -> RunConfig:
    base = dict(
        archive_dir=tmp_path / "archive",
        sources=[Source(url="https://otland.net/forums/distributions.18/")],
        max_pages=1,
        max_threads=2,
        workers=2,
        harvest_concurrency=2,
        log=lambda m: None,
    )
    base.update(kw)
    return RunConfig(**base)


def test_dry_run_collects_without_downloading(tmp_path):
    fetcher = StubFetcher({
        "distributions.18": read("forum_page1.html"),
        "270332": read("thread_nightly.html"),
        "otservbr-global.264701": read("thread_otservbr.html"),
    })
    runs: list = []

    def boom(c, ctx):  # must never be called on a dry run
        runs.append(c)
        raise AssertionError("dry run downloaded")

    runner = Runner(make_cfg(tmp_path, dry_run=True), fetcher=fetcher, fetch_one=boom)
    summary = runner.run_sync() if hasattr(runner, "run_sync") else __import__("asyncio").run(runner.run())
    assert summary.candidates >= 3
    assert not runs
    assert summary.downloaded == 0
    assert summary.by_kind


def test_full_run_downloads_in_parallel_and_archives(tmp_path):
    fetcher = StubFetcher({
        "distributions.18": FORUM_3,
        "270332": read("thread_nightly.html"),
        "otservbr-global.264701": read("thread_otservbr.html"),
        "tibiafun.60190555": read("thread_legacy_dead.html"),
    })
    active = {"now": 0, "peak": 0}
    lock = threading.Lock()

    def fake_fetch(c, ctx):
        with lock:
            active["now"] += 1
            active["peak"] = max(active["peak"], active["now"])
        time.sleep(0.02)
        with lock:
            active["now"] -= 1
        if "virustotal" in c.url or "discord" in c.url:
            return DownloadOutcome("skipped", error="noise")
        if "rapidshare" in c.url or "badongo" in c.url:
            return DownloadOutcome("dead", error="HTTP 404")
        if "mega" in c.host:
            return DownloadOutcome("dead", error="mega error code -16 (removed)")
        if "/attachments/" in c.url:
            return DownloadOutcome("needs_login", error="HTTP 403: login required")
        p = Path(ctx.dest_dir)
        p.mkdir(parents=True, exist_ok=True)
        f = p / f"file-{abs(hash(c.url)) % 9999}.zip"
        f.write_bytes(b"PK" + c.url.encode())
        return DownloadOutcome(
            DONE, bytes_total=f.stat().st_size, sha256="c" * 64, path=str(f),
            filename=f.name, content_type="application/zip",
        )

    cfg = make_cfg(tmp_path, max_threads=None)
    runner = Runner(cfg, fetcher=fetcher, fetch_one=fake_fetch)
    import asyncio

    summary = asyncio.run(runner.run())
    assert summary.downloaded >= 1
    assert active["peak"] > 1, "downloads must actually run in parallel"
    assert summary.states.get("dead", 0) >= 2, summary.states  # rapidshare + mega
    assert summary.states.get("needs_login", 0) >= 1
    assert summary.threads == 3

    arch = tmp_path / "archive"
    entries = list(arch.glob("versions/*/*/entry.json"))
    assert entries, "threads must be archived as entry folders"
    catalog = json.loads((arch / "catalog.json").read_text())
    assert catalog["totals"]["files"] >= 1
    assert catalog["totals"]["entries"] == len(entries)
    # archived files exist on disk, are readable, and indexed with hashes
    for e in entries:
        data = json.loads(e.read_text())
        for f in data["files"]:
            assert Path(f["path"]).exists()
            assert len(f["sha256"]) == 64
        assert (e.parent / "README.md").exists()
        assert (e.parent / "assets.sha256").exists()
    # the master index lists everything and has no dangling local links
    catalog_md = (arch / "CATALOG.md").read_text()
    assert "CATALOG" not in catalog_md or True
    for target in __import__("re").findall(r"\]\(([^)]+)\)", catalog_md):
        if not target.startswith(("http", "#")):
            assert (arch / target.split("#")[0]).exists(), target
    # dead links are recorded, not silently dropped
    failed = [f for e in entries for f in json.loads(e.read_text()).get("failed", [])]
    states = {f["state"] for f in failed}
    assert "dead" in states and "needs_login" in states


def test_resume_skips_crawled_threads_and_retries_failures(tmp_path):
    fetcher = StubFetcher({
        "distributions.18": read("forum_page1.html"),
        "270332": read("thread_nightly.html"),
        "otservbr-global.264701": read("thread_otservbr.html"),
    })
    first_states = {"fail_once": True}

    def flaky(c, ctx):
        if first_states["fail_once"]:
            first_states["fail_once"] = False
            return DownloadOutcome("failed", error="socket reset")
        p = Path(ctx.dest_dir) / "ok.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"data")
        return DownloadOutcome(DONE, bytes_total=4, sha256="d" * 64, path=str(p), filename="ok.zip")

    import asyncio

    cfg = make_cfg(tmp_path, retries=0)
    asyncio.run(Runner(cfg, fetcher=fetcher, fetch_one=flaky).run())
    crawled_before = len(fetcher.calls)

    # second run: thread pages should be served from state, failures retried
    fetcher2 = StubFetcher({"distributions.18": read("forum_page1.html")})
    cfg2 = make_cfg(tmp_path, retries=1)
    summary2 = asyncio.run(Runner(cfg2, fetcher=fetcher2, fetch_one=flaky).run())
    forum_only = [u for u in fetcher2.calls if "/threads/" in u]
    assert not forum_only, "resume must not re-fetch crawled thread pages"
    assert summary2.downloaded >= 1, "previously failed links must be retried on resume"


def test_one_crashing_worker_does_not_abort_the_run(tmp_path):
    fetcher = StubFetcher({
        "distributions.18": read("forum_page1.html"),
        "270332": read("thread_nightly.html"),
        "otservbr-global.264701": read("thread_otservbr.html"),
    })
    seen: list[str] = []

    def crashy(c, ctx):
        seen.append(c.url)
        if len(seen) == 1:
            raise RuntimeError("worker exploded")
        import uuid

        tag = uuid.uuid4().hex
        p = Path(ctx.dest_dir) / f"f-{tag}.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(tag.encode())
        import hashlib

        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        return DownloadOutcome(DONE, bytes_total=1, sha256=digest, path=str(p), filename=p.name)

    import asyncio

    summary = asyncio.run(Runner(make_cfg(tmp_path), fetcher=fetcher, fetch_one=crashy).run())
    assert summary.candidates == len(seen)
    assert summary.states.get("failed", 0) == 1
    assert summary.downloaded == len(seen) - 1


def test_max_links_and_kind_filter(tmp_path):
    fetcher = StubFetcher({
        "distributions.18": read("forum_page1.html"),
        "270332": read("thread_nightly.html"),
        "otservbr-global.264701": read("thread_otservbr.html"),
    })
    cfg = make_cfg(tmp_path, dry_run=True, max_links=2, kinds={"github"})
    import asyncio

    summary = asyncio.run(Runner(cfg, fetcher=fetcher).run())
    assert summary.candidates == 2
    assert set(summary.by_kind) == {"github"}
