"""Crawl pipeline: forum pages → threads → download candidates.

Fetching is async (pydoll/httpx are async-friendly) but parsing stays sync and
pure, so it is trivially testable and can also run on worker threads.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Iterable, Protocol

from .forum import pagination_links, parse_forum_page, parse_thread_page
from .models import Candidate, Source, Thread
from .threadpool import run_blocking_in_threads


class PageFetcher(Protocol):
    async def get(self, url: str) -> str: ...


Log = Callable[[str], None]


def _noop(msg: str) -> None:  # pragma: no cover
    return None


class ThreadCollector:
    """Walk a forum's pages and collect threads (deduped, capped)."""

    def __init__(
        self,
        fetcher: PageFetcher,
        max_pages: int | None = None,
        max_threads: int | None = None,
        concurrency: int = 3,
        log: Log = _noop,
        sleep_between: float = 0.0,
    ):
        self.fetcher = fetcher
        self.max_pages = max_pages
        self.max_threads = max_threads
        self.concurrency = max(1, concurrency)
        self.log = log
        self.sleep_between = sleep_between

    async def collect(self, source: Source) -> list[Thread]:
        limit = source.max_pages or self.max_pages
        first = await self.fetcher.get(source.url)
        threads = parse_forum_page(first, source.url)
        self.log(f"[forum] {source.label}: {len(threads)} threads on page 1")
        pages = pagination_links(first, source.url)[1:]  # page 1 already fetched
        if limit:
            pages = pages[: max(0, limit - 1)]

        sem = asyncio.Semaphore(self.concurrency)

        async def one(page_url: str) -> list[Thread]:
            async with sem:
                try:
                    html = await self.fetcher.get(page_url)
                except Exception as exc:  # noqa: BLE001
                    self.log(f"[forum] page failed {page_url}: {exc}")
                    return []
                if self.sleep_between:
                    await asyncio.sleep(self.sleep_between)
                got = parse_forum_page(html, page_url)
                self.log(f"[forum] {page_url.rsplit('/', 1)[-1]}: {len(got)} threads")
                return got

        if pages:
            batches = await asyncio.gather(*(one(p) for p in pages))
            for got in batches:
                threads.extend(got)

        seen: set[str] = set()
        unique: list[Thread] = []
        for t in threads:
            if t.id in seen:
                continue
            seen.add(t.id)
            t.forum = t.forum or source.label
            t.forum_slug = t.forum_slug or source.label
            unique.append(t)
        if self.max_threads:
            unique = unique[: self.max_threads]
        return unique


class CandidateHarvester:
    """Fetch each thread and pull out its download links."""

    def __init__(
        self,
        fetcher: PageFetcher,
        concurrency: int = 4,
        log: Log = _noop,
        include_quotes: bool = False,
        skip: Callable[[Thread], bool] | None = None,
    ):
        self.fetcher = fetcher
        self.concurrency = max(1, concurrency)
        self.log = log
        self.include_quotes = include_quotes
        self.skip = skip

    async def harvest(self, threads: Iterable[Thread]) -> list[Candidate]:
        sem = asyncio.Semaphore(self.concurrency)
        todos = [t for t in threads if not (self.skip and self.skip(t))]
        out: list[Candidate] = []
        seen: set[str] = set()
        lock = asyncio.Lock()

        async def one(thread: Thread) -> None:
            async with sem:
                try:
                    html = await self.fetcher.get(thread.url)
                except Exception as exc:  # noqa: BLE001
                    thread.error = f"{type(exc).__name__}: {exc}"
                    self.log(f"[thread] FAILED {thread.url}: {thread.error}")
                    return
                try:
                    info = parse_thread_page(html, thread.url, thread.url, self.include_quotes)
                except Exception as exc:  # noqa: BLE001
                    thread.error = f"parse: {type(exc).__name__}: {exc}"
                    self.log(f"[thread] PARSE FAIL {thread.url}: {thread.error}")
                    return
                thread.posts = info.posts
                thread.title = info.title or thread.title
                thread.version = info.version
                thread.author = info.author or thread.author
                thread.author_url = info.author_url or thread.author_url
                thread.forum = info.forum or thread.forum
                thread.forum_slug = info.forum_slug or thread.forum_slug
                thread.description = info.description or thread.description
                thread.description_html = info.description_html or thread.description_html
                thread.tags = info.tags or thread.tags
                thread.created_at = info.created_at or thread.created_at
                if info.needs_login:
                    thread.error = "login required to see content"
                    self.log(f"[thread] needs login: {thread.url}")
                async with lock:
                    for c in info.candidates:
                        if c.key in seen:
                            continue
                        seen.add(c.key)
                        out.append(c)
                self.log(
                    f"[thread] {thread.version:>8} {len(info.candidates):>2} links  {thread.title[:60]}"
                )

        await asyncio.gather(*(one(t) for t in todos))
        return out


def harvest_threads_blocking(
    threads: list[Thread], fetch_sync: Callable[[str], str], workers: int = 6, log: Log = _noop
) -> list[Candidate]:
    """Threaded variant used when threads come from SQLite and we want max speed."""

    def work(t: Thread) -> list[Candidate]:
        try:
            html = fetch_sync(t.url)
        except Exception as exc:  # noqa: BLE001
            t.error = str(exc)
            return []
        info = parse_thread_page(html, t.url, t.url)
        t.title = info.title or t.title
        t.version = info.version
        t.posts = info.posts
        return info.candidates

    batches = run_blocking_in_threads(work, threads, max_workers=workers)
    out: list[Candidate] = []
    seen: set[str] = set()
    for batch in batches:
        for c in batch or []:
            if c.key not in seen:
                seen.add(c.key)
                out.append(c)
    log(f"[threads] harvested {len(out)} candidate links from {len(threads)} threads")
    return out
