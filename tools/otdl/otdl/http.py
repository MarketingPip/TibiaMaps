"""HTTP plumbing: one session, retries, streaming with size caps."""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable
from urllib.parse import urlparse

import httpx

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
RETRY_STATUS = {408, 425, 429, 461, 500, 502, 503, 504, 520, 521, 522, 524, 525}


@dataclass
class RetryPolicy:
    attempts: int = 3
    base_delay: float = 0.8
    max_delay: float = 15.0

    def delay(self, attempt: int) -> float:
        return min(self.max_delay, self.base_delay * (2 ** (attempt - 1))) * (
            0.6 + random.random() * 0.8
        )


def build_client(
    user_agent: str = DEFAULT_UA,
    cookies: dict[str, str] | None = None,
    proxy: str | None = None,
    headers: dict[str, str] | None = None,
    http2: bool | None = None,
) -> httpx.Client:
    h = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if headers:
        h.update(headers)
    if http2 is None:
        try:
            import h2  # noqa: F401
            http2 = True
        except ImportError:
            http2 = False
    return httpx.Client(
        headers=h,
        cookies=cookies or {},
        follow_redirects=True,
        timeout=httpx.Timeout(30.0, connect=15.0, read=120.0),
        proxy=proxy,
        http2=http2,
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=0),  # keepalive reuse stalls via egress proxy, 2nd request ReadTimeout (Run 1)
    )


def request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    policy: RetryPolicy | None = None,
    log: Callable[[str], None] | None = None,
    **kwargs,
) -> httpx.Response:
    policy = policy or RetryPolicy()
    last: Exception | None = None
    for attempt in range(1, policy.attempts + 1):
        try:
            resp = client.request(method, url, **kwargs)
            if resp.status_code in RETRY_STATUS and attempt < policy.attempts:
                wait = policy.delay(attempt)
                if log:
                    log(f"HTTP {resp.status_code} retry {attempt}/{policy.attempts} in {wait:.1f}s: {url}")
                time.sleep(wait)
                continue
            return resp
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            last = exc
            if attempt < policy.attempts:
                wait = policy.delay(attempt)
                if log:
                    log(f"{type(exc).__name__} retry {attempt}/{policy.attempts} in {wait:.1f}s: {url}")
                time.sleep(wait)
    raise last or RuntimeError(f"request failed: {url}")


@dataclass
class StreamResult:
    path: str
    bytes_total: int
    sha256: str
    content_type: str
    filename: str
    url: str


class HttpDownloaderMixin:  # pragma: no cover - thin wrapper around httpx
    """Shared helpers for the httpx-based downloaders."""

    def __init__(self, ctx):
        self.ctx = ctx

    def _client(self) -> httpx.Client:
        return build_client(
            user_agent=self.ctx.user_agent,
            cookies=self.ctx.cookies,
            proxy=self.ctx.proxy,
        )

    def _stream_to_file(
        self, resp: httpx.Response, name_hint: str, source_url: str = ""
    ) -> StreamResult:
        import hashlib
        from pathlib import Path  # noqa: F401

        from .util import filename_from_disposition, filename_from_url, safe_filename

        dest = Path(self.ctx.dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        name = (
            filename_from_disposition(resp.headers.get("content-disposition"))
            or (name_hint and safe_filename(name_hint, fallback=""))
            or filename_from_url(str(resp.url))
            or filename_from_url(source_url)
            or "download"
        )
        import os
        import uuid

        part = dest / f".{uuid.uuid4().hex[:12]}-{name}.part"
        sha = hashlib.sha256()
        total = 0
        try:
            with open(part, "wb") as fh:
                for chunk in resp.iter_bytes(65536):
                    total += len(chunk)
                    if self.ctx.max_bytes and total > self.ctx.max_bytes:
                        raise ValueError(
                            f"size cap exceeded (> {self.ctx.max_bytes} bytes)"
                        )
                    fh.write(chunk)
                    sha.update(chunk)
            target, n = dest / name, 2
            while True:
                try:
                    # atomic claim: never overwrite another worker's file
                    with open(target, "xb") as claim, open(part, "rb") as src:
                        while True:
                            block = src.read(1 << 20)
                            if not block:
                                break
                            claim.write(block)
                    break
                except FileExistsError:
                    stem, suffix = Path(name).stem, Path(name).suffix
                    target = dest / f"{stem} ({n}){suffix}"
                    n += 1
            part.unlink(missing_ok=True)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return StreamResult(
            path=str(target),
            bytes_total=total,
            sha256=sha.hexdigest(),
            content_type=(resp.headers.get("content-type") or "").split(";")[0].strip(),
            filename=target.name,
            url=str(resp.url),
        )
