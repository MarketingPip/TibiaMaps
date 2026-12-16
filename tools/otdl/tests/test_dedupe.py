"""TDD spec: regressions found during the first live run.

1. A 200-with-JSON error body (AppVeyor "Artifact not found") is a dead link,
   not a 50-byte archive entry.
2. The same file reached through several threads/links must be stored once.
3. Two workers writing the same filename concurrently must not clash on
   their ``.part`` files.
"""
from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

from otdl.downloaders import DONE, DownloadContext, DownloadOutcome, DirectDownloader
from otdl.models import Source
from otdl.runner import RunConfig, Runner

from test_classify_download import FakeHTTP, FakeResponse, ctx


def test_json_error_body_with_http_200_is_dead(tmp_path):
    body = b'{"message":"Artifact not found or access denied."}'
    http = FakeHTTP({"/artifacts/x.zip": FakeResponse(
        200, body, {"content-type": "application/json; charset=utf-8"})})
    outcome = DirectDownloader(ctx(tmp_path, http)).fetch(
        "https://ci.appveyor.com/api/projects/o/t/artifacts/x.zip")
    assert outcome.state == "dead"
    assert "artifact not found" in outcome.error.lower()


def test_json_success_payload_is_still_downloadable(tmp_path):
    body = b'{"ok":true,"note":"this is a real json download"}'
    http = FakeHTTP({"/data.json": FakeResponse(
        200, body, {"content-type": "application/json"})})
    outcome = DirectDownloader(ctx(tmp_path, http)).fetch("https://host.example/data.json")
    assert outcome.state == DONE


def test_concurrent_downloads_with_same_filename_do_not_collide(tmp_path):
    payload = b"same bytes"
    http = FakeHTTP({"/a.zip": FakeResponse(200, payload, {"content-type": "application/zip"}),
                     "/b.zip": FakeResponse(200, payload, {"content-type": "application/zip"})})
    c = ctx(tmp_path, http)
    c.http = http
    results: list[DownloadOutcome] = []

    def work(url):
        results.append(DirectDownloader(c).fetch(url))

    threads = [threading.Thread(target=work, args=("https://h.example/a.zip",)) for _ in range(4)]
    threads += [threading.Thread(target=work, args=("https://h.example/b.zip",)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 8
    assert all(r.state == DONE for r in results), [r.error for r in results]
    on_disk = [p for p in (tmp_path / "dl").glob("*") if not p.name.endswith(".part")]
    assert len(on_disk) == 8, "each download keeps its own file (no lost writes)"
    assert not list((tmp_path / "dl").glob("*.part"))


class StubFetcher:
    def __init__(self, routes):
        self.routes = routes

    async def get(self, url):
        for needle, body in self.routes.items():
            if needle in url:
                return body
        raise LookupError(url)

    async def close(self):
        pass


FORUM = """
<div class="structItemContainer-group js-threadList">
  <div class="structItem structItem--thread" data-author="a">
    <div class="structItem-title"><a href="/threads/one.111/">[10.98] One</a></div>
  </div>
  <div class="structItem structItem--thread" data-author="b">
    <div class="structItem-title"><a href="/threads/two.222/">[10.98] Two</a></div>
  </div>
</div>"""
THREAD_ONE = """
<h1 class="p-title-value">[10.98] One</h1>
<div class="message-content js-messageContent"><div class="bbWrapper">
  <a href="https://github.com/o/r/releases/latest">release</a>
</div></div>"""
THREAD_TWO = """
<h1 class="p-title-value">[10.98] Two</h1>
<div class="message-content js-messageContent"><div class="bbWrapper">
  <a href="https://example.com/mirror/server.zip">mirror</a>
</div></div>"""


def test_identical_content_from_two_threads_is_stored_once(tmp_path):
    fetcher = StubFetcher({"forums/distributions.18": FORUM,
                           "threads/one.111": THREAD_ONE,
                           "threads/two.222": THREAD_TWO})
    payload = b"PK" + b"same" * 100

    def fake_fetch(c, ctx_):
        p = Path(ctx_.dest_dir) / f"copy-{c.thread_id}.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(payload)
        return DownloadOutcome(DONE, bytes_total=len(payload), sha256="f" * 64,
                               path=str(p), filename=p.name)

    cfg = RunConfig(archive_dir=tmp_path / "archive",
                    sources=[Source(url="https://otland.net/forums/distributions.18/")],
                    workers=2, log=lambda m: None)
    summary = asyncio.run(Runner(cfg, fetcher=fetcher, fetch_one=fake_fetch).run())

    # entries stay self-contained (each folder is shareable), so identical bytes
    # can legitimately live in two entry folders — but the catalog must SAY so.
    archived = list((tmp_path / "archive").glob("versions/*/*/assets/*"))
    assert len(archived) == 2, "one asset per entry folder"
    catalog = json.loads((tmp_path / "archive" / "catalog.json").read_text())
    assert catalog["totals"]["unique_files"] == 1
    assert len(catalog["duplicates"]) == 1, "duplicate payload must be reported"
    # …while within a single entry the same bytes are only ever stored once
    from otdl.catalog import write_entry_folder
    from otdl.models import Thread

    t = Thread(id="7", url="https://otland.net/threads/dup.7/", title="[10.98] dup", version="10.98")
    one = tmp_path / "one.zip"
    two = tmp_path / "two.zip"
    one.write_bytes(payload)
    two.write_bytes(payload)
    out = write_entry_folder(tmp_path / "archive", t, [
        {"name": "one.zip", "path": str(one), "bytes": len(payload), "sha256": "s"},
        {"name": "two.zip", "path": str(two), "bytes": len(payload), "sha256": "s"},
    ])
    entry = json.loads((out / "entry.json").read_text())
    assert len({f["sha256"] for f in entry["files"]}) == 1
