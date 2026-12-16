"""Orchestration: sources → threads → candidates → downloads → archive.

The download phase is the multi-threaded one: every candidate is a blocking
``fetch()`` dispatched onto a :class:`ThreadPoolExecutor`, so N links are in
flight at once and a hung/dead host only ever costs its own worker slot.
"""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .archive import Archive
from .browser import BrowserConfig, BrowserFetcher
from .catalog import Entry, entries_from_archive, write_entry_folder, write_indexes
from .downloaders import (BLOCKED, DONE, DownloadContext, DirectDownloader,
                          DownloadOutcome, NEEDS_LOGIN, get_downloader)
from .hosts import available_backends
from .http import DEFAULT_UA, build_client
from .ledger import Ledger
from .models import Candidate, Source, Thread, thread_groups
from .pipeline import CandidateHarvester, ThreadCollector
from .state import StateDB
from .threadpool import run_blocking_in_threads
from .util import human_bytes

Log = Callable[[str], None]


def _print(msg: str) -> None:  # pragma: no cover
    print(msg, flush=True)


@dataclass
class RunConfig:
    archive_dir: Path = Path("archive")
    sources: list[Source] = field(default_factory=list)
    max_pages: int | None = None
    max_threads: int | None = None
    max_links: int | None = None
    workers: int = 6
    harvest_concurrency: int = 4
    retries: int = 1
    dry_run: bool = False
    resume: bool = True
    retry_states: tuple[str, ...] = ("failed", "blocked")
    require_version: bool = False
    kinds: set[str] | None = None
    max_bytes: int = 0
    cookies: dict[str, str] = field(default_factory=dict)
    user_agent: str = DEFAULT_UA
    proxy: str | None = None
    browser: BrowserConfig | None = None
    include_quotes: bool = False
    bundle: bool = True
    group_by: str = "version"          # version | forum | flat
    force: bool = False
    prefer_libraries: bool = True
    ytdlp_cookies: str | None = None
    events_file: Path | None = None
    max_runtime_minutes: int = 0        # 0 = unlimited (CI uses ~330 to stay under 6h)
    log: Log = _print


@dataclass
class RunSummary:
    threads: int = 0
    candidates: int = 0
    downloaded: int = 0
    bytes: int = 0
    states: dict[str, int] = field(default_factory=dict)
    by_kind: dict[str, int] = field(default_factory=dict)
    archives: list[str] = field(default_factory=list)
    backends: dict[str, int] = field(default_factory=dict)
    ledger_skipped: int = 0
    interrupted: bool = False
    entries: int = 0
    elapsed: float = 0.0

    def line(self) -> str:
        st = ", ".join(f"{k}={v}" for k, v in sorted(self.states.items()))
        return (
            f"{self.threads} threads · {self.candidates} links · {self.downloaded} files "
            f"({human_bytes(self.bytes)}) · {self.elapsed:.1f}s · {st}"
        )


class Runner:
    def __init__(self, cfg: RunConfig, fetcher=None, fetch_one=None):
        self.cfg = cfg
        self._injected_fetcher = fetcher
        self._fetch_one_override = fetch_one
        self._cached_threads: list[Thread] = []
        self._harvested_threads: list[Thread] = []
        self.ledger = Ledger(Path(cfg.archive_dir) / ".state" / "ledger.jsonl")
        self._deadline = (
            time.time() + cfg.max_runtime_minutes * 60 if cfg.max_runtime_minutes else 0.0
        )
        self._stop = threading.Event()
        self.archive = Archive(cfg.archive_dir)
        self.state = StateDB(Path(cfg.archive_dir) / "state.db")
        self._browser_fetch_sync: Callable[[str, Path], str | None] | None = None

    # ------------------------------------------------------------------ public
    async def run(self) -> RunSummary:
        t0 = time.time()
        cfg = self.cfg
        cfg.log(f"[run] archive → {Path(cfg.archive_dir).resolve()}")
        client = build_client(user_agent=cfg.user_agent, cookies=cfg.cookies, proxy=cfg.proxy)
        fetcher = self._injected_fetcher or BrowserFetcher(
            client=client,
            user_agent=cfg.user_agent,
            config=cfg.browser or BrowserConfig(),
            log=cfg.log,
        )
        try:
            threads = await self.collect_threads(fetcher)
            cfg.log(f"[run] {len(threads)} threads queued")
            candidates = await self.harvest(fetcher, threads)
            cfg.log(f"[run] {len(candidates)} download targets found")

            summary = RunSummary(threads=len(threads), candidates=len(candidates))
            cfg.log("[libs] " + ", ".join(sorted(available_backends())))
            for c in candidates:
                summary.by_kind[c.kind] = summary.by_kind.get(c.kind, 0) + 1

            if cfg.dry_run:
                for t in threads:
                    cfg.log(
                        f"[thread] {t.title[:70]} | by {t.author or 'unknown'} "
                        f"| {t.url} | desc {len(t.description or '')} chars"
                    )
                for c in candidates:
                    cfg.log(
                        f"  [{c.kind:>9}] {c.thread_version:>8}  {c.url}"
                        f"  <- {c.thread_url}"
                    )
                summary.elapsed = time.time() - t0
                self._persist(threads, candidates, summary)
                return summary

            if cfg.browser is not None:
                try:
                    await fetcher._ensure_browser()  # warm the browser for fallbacks
                    self._browser_fetch_sync = self._make_browser_fetch(fetcher)
                except Exception as exc:  # noqa: BLE001 - browser is optional
                    cfg.log(f"[browser] unavailable, continuing without it: {exc}")

            self.download_all(candidates)
            summary.elapsed = time.time() - t0
            summary.states = {}
            for c in candidates:
                summary.states[c.state] = summary.states.get(c.state, 0) + 1
            summary.downloaded = sum(1 for c in candidates if c.state == DONE)
            summary.bytes = sum(c.bytes_total for c in candidates if c.state == DONE)
            self._persist(threads, candidates, summary)
            cfg.log(f"[run] done: {summary.line()}")
            return summary
        finally:
            await fetcher.close()
            client.close()
            self.state.close()

    # ------------------------------------------------------------------ phases
    async def collect_threads(self, fetcher: BrowserFetcher) -> list[Thread]:
        cfg = self.cfg
        collected: list[Thread] = []
        seen: set[str] = set()
        for src in cfg.sources:
            collector = ThreadCollector(
                fetcher,
                max_pages=cfg.max_pages,
                max_threads=cfg.max_threads,
                log=cfg.log,
            )
            try:
                threads = await collector.collect(src)
            except Exception as exc:  # noqa: BLE001
                cfg.log(f"[forum] FAILED {src.url}: {type(exc).__name__}: {exc}")
                continue
            for t in threads:
                if t.id in seen:
                    continue
                seen.add(t.id)
                collected.append(t)
        if cfg.require_version:
            before = len(collected)
            collected = [t for t in collected if t.version != "Unknown"]
            cfg.log(f"[forum] version filter: {before} → {len(collected)} threads")
        if cfg.resume:
            fresh = [t for t in collected if not self.state.was_thread_crawled(t.url)]
            if len(fresh) != len(collected):
                cfg.log(f"[resume] skipping {len(collected) - len(fresh)} already-crawled threads")
            # keep cached threads so their archived candidates can be retried
            cached = [t for t in collected if self.state.was_thread_crawled(t.url)]
            self._cached_threads = cached
            collected = fresh
        else:
            self._cached_threads = []
        if cfg.max_threads:
            collected = collected[: cfg.max_threads]
        return collected

    async def harvest(self, fetcher: BrowserFetcher, threads: list[Thread]) -> list[Candidate]:
        cfg = self.cfg
        harvester = CandidateHarvester(
            fetcher,
            concurrency=cfg.harvest_concurrency,
            log=cfg.log,
            include_quotes=cfg.include_quotes,
        )
        candidates = await harvester.harvest(threads)
        self._harvested_threads = threads

        # resume: pull back candidates of threads we skipped this run — but
        # re-validate them against today's classification rules first, since a
        # link that was a candidate last week may be noise now (and vice versa).
        from .classify import classify_url

        for t in getattr(self, "_cached_threads", []):
            cached = self.state.candidates_for_thread(t.id, t.url)
            if cached and cfg.retry_states:
                requeued = []
                for c in cached:
                    if c.state not in cfg.retry_states:
                        continue
                    kind = classify_url(c.url)
                    if kind == "skip":
                        continue
                    c.kind = kind
                    requeued.append(c)
                cfg.log(f"[resume] {t.id}: {len(requeued)} link(s) to retry from state")
                candidates.extend(requeued)

        if cfg.kinds:
            candidates = [c for c in candidates if c.kind in cfg.kinds]
        if cfg.max_links:
            candidates = candidates[: cfg.max_links]
        for c in candidates:
            if not c.thread_title:
                c.thread_title = next(
                    (t.title for t in getattr(self, "_harvested_threads", []) if t.id == c.thread_id),
                    "",
                )
        return candidates

    def download_all(self, candidates: list[Candidate]) -> list[DownloadOutcome]:
        cfg = self.cfg
        total = len(candidates)
        if not total:
            return []

        ctx = DownloadContext(
            dest_dir=Path(cfg.archive_dir) / "incoming",
            user_agent=cfg.user_agent,
            cookies=cfg.cookies,
            max_bytes=cfg.max_bytes or 0,
            proxy=cfg.proxy,
            playwright_fetch=self._browser_fetch_sync,
            retries=cfg.retries,
            prefer_libraries=cfg.prefer_libraries,
            ytdlp_cookies=cfg.ytdlp_cookies or self._cookie_file_for_libraries(),
        )
        ctx.http = build_client(user_agent=cfg.user_agent, cookies=cfg.cookies, proxy=cfg.proxy)

        # The ledger is the rerun guard: links already handled are skipped before
        # any worker starts. `--force` re-checks them anyway.
        todo: list[Candidate] = []
        for c in candidates:
            if self.ledger.should_fetch(c.key, force=cfg.force, retry_states=cfg.retry_states):
                todo.append(c)
            else:
                prior = self.ledger.entry(c.key)
                c.mark(
                    prior.state if prior else "skipped",
                    bytes_total=prior.bytes_total if prior else 0,
                    sha256=prior.sha256 if prior else "",
                    path=prior.path if prior else "",
                    filename=Path(prior.path).name if prior and prior.path else "",
                    error="already handled in a previous run (ledger)",
                )
        skipped = total - len(todo)
        if skipped:
            cfg.log(f"[ledger] {skipped} of {total} links already handled — skipped "
                    f"(use --force to re-check)")
        total = len(todo)

        def work(c: Candidate) -> DownloadOutcome:
            if self._stop.is_set():
                return DownloadOutcome("skipped", error="stopped (time budget/cancel)")
            claim = self.ledger.claim(c.key, url=c.url, thread_id=c.thread_id,
                                      host=c.host, kind=c.kind, force=cfg.force)
            if claim is None:
                prior = self.ledger.entry(c.key)
                return DownloadOutcome(
                    prior.state if prior else "skipped",
                    bytes_total=prior.bytes_total if prior else 0,
                    sha256=prior.sha256 if prior else "",
                    path=prior.path if prior else "",
                    error="claimed by another run",
                )
            attempts = max(1, 1 + cfg.retries)
            last: DownloadOutcome | None = None
            try:
                for attempt in range(1, attempts + 1):
                    if self._stop.is_set():
                        break
                    last = self._fetch_one(c, ctx)
                    if last.state in (DONE, NEEDS_LOGIN, "dead", "skipped", "duplicate"):
                        break
                    if attempt < attempts:
                        cfg.log(f"[retry {attempt}/{attempts - 1}] {c.url} ({last.error[:80]})")
                        time.sleep(1.5 * attempt)
            except BaseException as exc:  # noqa: BLE001 - never leave a claim dangling
                self.ledger.release(c.key, error=f"{type(exc).__name__}: {exc}")
                raise
            outcome = last or DownloadOutcome("failed", error="no attempt made")
            self.ledger.finish(
                c.key,
                outcome.state,
                bytes_total=outcome.bytes_total,
                sha256=outcome.sha256,
                path=outcome.path,
                host=c.host,
                kind=c.kind,
                backend=str(outcome.extra.get("backend", "")) if outcome.extra else "",
                error=outcome.error,
            )
            return outcome

        def progress(done: int, total_: int, cand: Candidate, outcome) -> None:
            o: DownloadOutcome = outcome  # type: ignore[assignment]
            icon = {
                DONE: "ok  ", "dead": "DEAD", BLOCKED: "blkd",
                NEEDS_LOGIN: "auth", "failed": "FAIL", "skipped": "skip",
                "duplicate": "dupe", "pending": "wait",
            }.get(o.state if o else "failed", "??")
            cfg.log(
                f"[{done:>{len(str(total_))}}/{total_}] {icon} {cand.kind:<9} "
                f"{cand.host[:24]:<24} "
                f"{human_bytes(o.bytes_total) if o else '-':>9}"
                + (f"  {o.extra.get('backend', '')}" if o and o.extra else "")
            )
            if self._deadline and time.time() > self._deadline and not self._stop.is_set():
                self._stop.set()
                cfg.log("[run] time budget reached — finishing in-flight downloads only")

        outcomes = run_blocking_in_threads(
            work, todo, max_workers=cfg.workers, on_error="none", on_progress=progress
        ) if todo else []

        seen_hashes: dict[str, str] = {}
        for c, o in zip(todo, outcomes):
            if o is None:
                c.mark("failed", error="worker crashed")
                self.ledger.finish(c.key, "failed", error="worker crashed")
                continue
            if o.state == DONE and o.sha256:
                dup = seen_hashes.get(o.sha256)
                if dup and Path(dup).exists() and Path(o.path or "").exists():
                    if Path(o.path).resolve() != Path(dup).resolve():
                        Path(o.path).unlink(missing_ok=True)
                    # the duplicate link still points at the real asset so its
                    # entry folder can reference it (assets are never copied twice)
                    o = DownloadOutcome("duplicate", bytes_total=0, path=dup, sha256=o.sha256,
                                        filename=Path(dup).name,
                                        error="identical payload already fetched in this run")
            if o.state == DONE and o.sha256:
                seen_hashes.setdefault(o.sha256, o.path)
            c.mark(
                o.state,
                bytes_total=o.bytes_total,
                sha256=o.sha256,
                path=o.path,
                content_type=o.content_type,
                filename=o.filename,
                error=o.error,
            )
            self.state.upsert_candidate(c)

        if self._stop.is_set():
            cfg.log("[run] stopped early — everything finished was recorded in the ledger")
            ctx.http.close()
            raise KeyboardInterrupt("time budget reached")
        ctx.http.close()
        return [o for o in outcomes if o is not None]

    def _cookie_file_for_libraries(self) -> str | None:
        path = Path(self.cfg.archive_dir) / ".state" / "cookies.txt"
        return str(path) if path.exists() else None

    def _should_try_browser(self, c: Candidate, outcome: DownloadOutcome) -> bool:
        """The browser tier costs ~2s and a Chromium page load: only use it where
        it can actually help. A guest login wall on the forum itself will not
        open just because we switched HTTP clients — that needs cookies."""
        if not self._browser_fetch_sync:
            return False
        if outcome.state == BLOCKED:
            return True
        if outcome.state == NEEDS_LOGIN:
            return bool(self.cfg.cookies) and c.kind != "attachment" or bool(
                self.cfg.browser and self.cfg.browser.user_data_dir
            )
        return False

    def _fetch_one(self, c: Candidate, ctx: DownloadContext) -> DownloadOutcome:
        if self._fetch_one_override is not None:
            return self._fetch_one_override(c, ctx)
        cached = self.state.get_candidate(c.key) if self.cfg.resume else None
        if cached and cached.state == DONE and cached.path and Path(cached.path).exists():
            return DownloadOutcome(
                DONE, bytes_total=cached.bytes_total, sha256=cached.sha256,
                path=cached.path, filename=cached.filename,
                content_type=cached.content_type, error="already archived",
            )
        dl = get_downloader(c.kind, ctx)
        outcome = dl.fetch(c.url)
        # browser tier: JS gates / Cloudflare on file hosts or login walls
        if self._should_try_browser(c, outcome):
            self.cfg.log(f"[browser] retrying {c.url} ({outcome.error[:60]})")
            from .downloaders import BrowserDownloader

            retry = BrowserDownloader(ctx).fetch(c.url)
            if retry.state == DONE:
                return retry
        return outcome

    # ------------------------------------------------------------------ output
    def _write_threads_json(
        self, root: Path, threads: list[Thread], candidates: list[Candidate]
    ) -> Path:
        """Website dataset: every harvested thread with its description,
        author, thread link and download links. Written on dry-run and
        real runs alike, so the GitHub Pages site can be built from it
        without waiting for downloads to finish."""
        import json as _json
        from datetime import datetime as _dt, timezone as _tz

        by_thread = thread_groups(candidates)
        threads_by_key = {t.id or t.url: t for t in threads}
        for t in getattr(self, "_harvested_threads", []):
            threads_by_key.setdefault(t.id or t.url, t)
        out_threads: list[dict] = []
        seen: set[str] = set()
        for key, cands in by_thread.items():
            thread = threads_by_key.get(key) or Thread(
                url=cands[0].thread_url, title=cands[0].thread_title,
                version=cands[0].thread_version,
            )
            if thread.url in seen:
                continue
            seen.add(thread.url)
            d = thread.to_dict()
            d["thread_url"] = thread.url
            d["links"] = [
                {
                    "url": c.url, "kind": c.kind, "host": c.host,
                    "label": c.label, "state": c.state,
                }
                for c in cands
            ]
            out_threads.append(d)
        for t in threads:
            if t.url in seen:
                continue
            seen.add(t.url)
            d = t.to_dict()
            d["thread_url"] = t.url
            d["links"] = []
            out_threads.append(d)
        root.mkdir(parents=True, exist_ok=True)
        payload = {
            "generated_at": _dt.now(_tz.utc).isoformat(timespec="seconds"),
            "totals": {
                "threads": len(out_threads),
                "links": sum(len(t["links"]) for t in out_threads),
            },
            "threads": out_threads,
        }
        path = root / "threads.json"
        path.write_text(_json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    def _persist(self, threads: list[Thread], candidates: list[Candidate], summary: RunSummary) -> None:
        """Write per-entry folders (assets + README + bundle) and rebuild indexes."""
        cfg = self.cfg
        root = Path(cfg.archive_dir)
        by_thread = thread_groups(candidates)
        threads_by_key = {t.id or t.url: t for t in threads}
        for t in getattr(self, "_harvested_threads", []):
            threads_by_key.setdefault(t.id or t.url, t)
        threads_path = self._write_threads_json(root, threads, candidates)
        cfg.log(f"[threads] {threads_path}")

        for key, cands in by_thread.items():
            thread = threads_by_key.get(key) or Thread(
                url=cands[0].thread_url, title=cands[0].thread_title,
                version=cands[0].thread_version,
            )
            if not cfg.dry_run:
                self.state.record_thread_crawl(thread.url, thread.to_dict())
                summary.archives.append(thread.url)
            files = [
                {
                    "name": c.filename or Path(c.path).name,
                    "path": c.path,
                    "bytes": c.bytes_total,
                    "sha256": c.sha256,
                    "source_url": c.url,
                    "host": c.host,
                    "kind": c.kind,
                    "backend": (self.ledger.entry(c.key).backend if self.ledger.entry(c.key) else ""),
                    "content_type": c.content_type,
                }
                for c in cands
                if c.state in ("done", "duplicate") and c.path and Path(c.path).exists()
            ]
            failed = [
                {"url": c.url, "state": c.state, "error": c.error, "host": c.host, "kind": c.kind}
                for c in cands
                if c.state not in ("done", "duplicate")
            ]
            if cfg.dry_run:
                continue
            write_entry_folder(
                root, thread, files, failed,
                bundle=cfg.bundle, group_by=cfg.group_by,
            )

        for t in threads:
            if not cfg.dry_run and t.id not in by_thread and t.url not in by_thread:
                self.state.record_thread_crawl(t.url, t.to_dict())

        if not cfg.dry_run:
            entries = entries_from_archive(root)
            catalog = write_indexes(root, entries, cfg.group_by)
            summary.entries = catalog["totals"]["entries"]
            summary.backends = {}
            for e in entries:
                for f in e.files:
                    b = (f.get("backend") or "").strip() or "http"
                    summary.backends[b] = summary.backends.get(b, 0) + 1
            self.ledger.write_json()
            self.ledger.compact()
            cfg.log(
                f"[catalog] {catalog['totals']['entries']} entries · "
                f"{catalog['totals']['files']} files · {catalog['totals']['bytes_human']} "
                f"→ {root / 'CATALOG.md'}"
            )
            led = self.ledger.summary()
            cfg.log(f"[ledger] {led['links']} links tracked: " +
                    ", ".join(f"{k}={v}" for k, v in sorted(led['counts'].items())))
        self._exit_code = 0

    # --------------------------------------------------------------- browser
    def _make_browser_fetch(self, fetcher: BrowserFetcher) -> Callable[[str, Path], str | None]:
        def _fetch(url: str, dest: Path) -> str | None:
            if not fetcher._browser or not fetcher._browser_thread:
                return None
            fut = asyncio.run_coroutine_threadsafe(
                fetcher._browser.download(url, dest), fetcher._browser_thread
            )
            try:
                return fut.result(timeout=900)
            except Exception:  # noqa: BLE001
                return None

        return _fetch


async def run(cfg: RunConfig) -> RunSummary:
    return await Runner(cfg).run()
