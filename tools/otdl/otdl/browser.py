"""Cloudflare / JS-gated fetching via pydoll (real Chromium, CDP).

Two responsibilities:

* :class:`PydollBrowser` — a single browser process shared by a worker thread,
  used to fetch pages (drop-in ``get(url) -> html``) and to capture downloads.
* :class:`BrowserFetcher` — async page fetcher with three tiers:
  plain httpx → (on challenge) pydoll → give up and report.

Cloudflare handling follows pydoll's own recipe: enable the page-event stream,
wait for the ``loadEventFired``, auto-click the Turnstile shadow-DOM checkbox,
then wait until the challenge markers are gone.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .forum import CF_MARKERS, is_cloudflare_challenge

logger = logging.getLogger("otdl.browser")

CHROME_CANDIDATES = (
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)

CF_CLEARED_JS = """
(() => {
  const t = document.title || '';
  const bad = ['just a moment', 'attention required', 'checking your browser'];
  if (bad.some(b => t.toLowerCase().includes(b))) return false;
  if (document.querySelector('#challenge-form, #cf-challenge-running, .cf-browser-verification')) return false;
  return true;
})()
"""


def _add_arg(opts, arg: str) -> None:
    """pydoll raises on duplicate switches; skip the ones it already set."""
    with contextlib.suppress(Exception):
        opts.add_argument(arg)


def find_chrome() -> str | None:
    import os
    import shutil

    env = os.environ.get("OTDL_CHROME") or os.environ.get("CHROME_PATH")
    if env and Path(env).exists():
        return env
    for path in CHROME_CANDIDATES:
        if Path(path).exists():
            return path
    return shutil.which("chromium") or shutil.which("google-chrome") or shutil.which("chrome")


@dataclass
class BrowserConfig:
    headless: bool = True
    binary: str | None = None
    user_data_dir: str | None = None  # persistent profile → keeps cf_clearance
    proxy: str | None = None
    download_dir: Path | None = None
    page_timeout: float = 45.0
    cf_timeout: float = 40.0
    user_agent: str | None = None
    args: list[str] = field(default_factory=list)


class PydollBrowser:
    """Owns one Chromium process. Use as a context manager inside a thread."""

    def __init__(self, cfg: BrowserConfig | None = None):
        self.cfg = cfg or BrowserConfig()
        self._browser: Any = None
        self._tab: Any = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> "PydollBrowser":
        from pydoll.browser.chromium import Chrome
        from pydoll.browser.options import ChromiumOptions

        if self._browser:
            return self
        opts = ChromiumOptions()
        binary = self.cfg.binary or find_chrome()
        if binary:
            opts.binary_location = binary
        opts.headless = self.cfg.headless
        opts.start_timeout = 30
        for arg in (
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-blink-features=AutomationControlled",
            "--disable-features=IsolateOrigins,site-per-process",
        ):
            _add_arg(opts, arg)
        if self.cfg.user_data_dir:
            _add_arg(opts, f"--user-data-dir={self.cfg.user_data_dir}")
        if self.cfg.proxy:
            _add_arg(opts, f"--proxy-server={self.cfg.proxy}")
        if self.cfg.user_agent:
            _add_arg(opts, f"--user-agent={self.cfg.user_agent}")
        if self.cfg.download_dir:
            Path(self.cfg.download_dir).mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(Exception):
                opts.set_default_download_directory(str(self.cfg.download_dir))
                opts.allow_automatic_downloads = True
                opts.prompt_for_download = False
        for extra in self.cfg.args:
            _add_arg(opts, extra)
        self._browser = Chrome(options=opts)
        self._tab = await self._browser.start()
        return self

    async def close(self) -> None:
        if self._browser:
            with contextlib.suppress(Exception):
                await self._browser.stop()
        self._browser = None
        self._tab = None

    async def __aenter__(self) -> "PydollBrowser":
        return await self.start()

    async def __aexit__(self, *exc) -> None:
        await self.close()

    # ---------------------------------------------------------------- fetch
    @property
    def tab(self):
        return self._tab

    async def fetch(self, url: str, attempts: int = 2) -> str:
        """Navigate (handling Cloudflare) and return the final page HTML."""
        if self._tab is None:
            raise RuntimeError("browser not started")
        async with self._lock:
            for attempt in range(1, attempts + 1):
                await self._navigate(url)
                if await self._challenge_cleared():
                    return await self._page_source()
                cleared = await self._solve_cloudflare(url)
                if cleared:
                    return await self._page_source()
                if attempt == attempts:
                    break
                await asyncio.sleep(2.0)
            # give the page back anyway; caller decides what to do with it
            return await self._page_source()

    async def _navigate(self, url: str) -> None:
        with contextlib.suppress(Exception):
            await self._tab.go_to(url, timeout=self.cfg.page_timeout)

    async def _page_source(self) -> str:
        try:
            return await self._tab.page_source()
        except Exception:  # noqa: BLE001
            return ""

    async def _challenge_cleared(self) -> bool:
        try:
            return bool(await self._tab.wait_for_script(CF_CLEARED_JS, timeout=1))
        except Exception:  # noqa: BLE001
            html = await self._page_source()
            return bool(html) and not is_cloudflare_challenge(html)

    async def _solve_cloudflare(self, url: str) -> bool:
        """pydoll's documented dance, with polling fallback."""
        tab = self._tab
        deadline = time.monotonic() + self.cfg.cf_timeout
        with contextlib.suppress(Exception):
            await tab.enable_page_events()
        fired = asyncio.Event()

        async def on_load(_: dict) -> None:
            fired.set()

        cb = None
        with contextlib.suppress(Exception):
            from pydoll.protocol.page.events import PageEvent

            cb = await tab.on(PageEvent.LOAD_EVENT_FIRED, on_load)
        try:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(fired.wait(), timeout=min(10.0, self.cfg.cf_timeout))
            with contextlib.suppress(Exception):
                await tab._handle_cloudflare_turnstile({}, time_to_wait_captcha=5)
        except Exception:  # noqa: BLE001 - private API changed: fall back to polling
            pass
        finally:
            if cb is not None:
                with contextlib.suppress(Exception):
                    await tab.remove_callback(cb)

        while time.monotonic() < deadline:
            if await self._challenge_cleared():
                return True
            await self._click_turnstile()
            await asyncio.sleep(1.5)

        html = await self._page_source()
        return bool(html) and not is_cloudflare_challenge(html) and not any(
            m in html[:5000].lower() for m in CF_MARKERS
        )

    async def _click_turnstile(self) -> None:
        """Click the Turnstile checkbox inside its open shadow roots."""
        tab = self._tab
        try:
            roots = await tab.find_shadow_roots(deep=True)
        except Exception:  # noqa: BLE001
            return
        for root in roots or []:
            with contextlib.suppress(Exception):
                box = await root.query("input[type=checkbox]", timeout=1)
                if box:
                    await box.click()
                    await asyncio.sleep(1.0)
                    return

    # ------------------------------------------------------------- download
    async def download(self, url: str, dest_dir: str | Path) -> str | None:
        """Navigate to a URL and capture the resulting download; returns its path.

        A direct file URL aborts the navigation (``net::ERR_ABORTED``) the moment
        Chromium turns it into a download — that is expected, so navigation
        errors are swallowed and the CDP download events drive the flow.
        """
        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        if self._tab is None:
            raise RuntimeError("browser not started")
        before = {p.name for p in dest.glob("*")}
        try:
            async with self._tab.expect_download(
                keep_file_at=str(dest), timeout=self.cfg.page_timeout
            ) as handle:
                await self._navigate(url)
                started = await self._wait_started(handle, timeout=8.0)
                if not started and await self._page_has_challenge():
                    self.log_line(f"[browser] download gate detected on {url}")
                    await self._solve_cloudflare(url)
                    await self._navigate(url)
                    started = await self._wait_started(handle, timeout=15.0)
                if not started:
                    self.log_line(f"[browser] no download event for {url}")
                    return self._newest_file(dest, before)
                await handle.wait_finished(timeout=900)
            path = handle.file_path
            if path and Path(path).exists() and Path(path).stat().st_size > 0:
                return str(path)
        except Exception as exc:  # noqa: BLE001
            self.log_line(f"[browser] download failed {url}: {type(exc).__name__}: {exc}")
        return self._newest_file(dest, before)

    async def _wait_started(self, handle, timeout: float) -> bool:
        try:
            await handle.wait_started(timeout=timeout)
            return True
        except Exception:  # noqa: BLE001 - asyncio.TimeoutError and friends
            return False

    async def _page_has_challenge(self) -> bool:
        try:
            return bool(await self._tab.wait_for_script(CF_CLEARED_JS, timeout=2)) is False
        except Exception:  # noqa: BLE001
            html = await self._page_source()
            return is_cloudflare_challenge(html) or any(m in html[:5000].lower() for m in CF_MARKERS)

    def log_line(self, msg: str) -> None:
        logger.info(msg)

    @staticmethod
    def _newest_file(dest: Path, before: set[str] | None = None) -> str | None:
        files = [
            p for p in dest.glob("*")
            if p.is_file() and not p.name.endswith(".crdownload") and not p.name.endswith(".part")
        ]
        if before is not None:
            fresh = [p for p in files if p.name not in before]
            if fresh:
                files = fresh
        return str(max(files, key=lambda p: p.stat().st_mtime)) if files else None


# --------------------------------------------------------------------- fetchers


class BrowserFetcher:
    """Async fetch with an httpx fast path and a pydoll Cloudflare fallback.

    The pydoll browser is created lazily *inside a dedicated thread* so the
    Chromium process and its pipes never block the event loop.
    """

    def __init__(
        self,
        client: Any = None,
        user_agent: str = "",
        config: BrowserConfig | None = None,
        log=print,
        force_browser: bool = False,
    ):
        self.client = client
        self.user_agent = user_agent
        self.config = config or BrowserConfig()
        self.log = log
        self.force_browser = force_browser
        self._browser: PydollBrowser | None = None
        self._browser_thread: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self.tier_counts = {"http": 0, "browser": 0, "failed": 0}

    # ------------------------------------------------------------ public API
    async def get(self, url: str, retries: int = 2) -> str:
        if not self.force_browser and self.client is not None:
            try:
                html = await asyncio.to_thread(self._http_get, url)
                status = getattr(self, "_last_status", 200)
                if html and not is_cloudflare_challenge(html, status):
                    self.tier_counts["http"] += 1
                    return html
                self.log(f"[fetch] cloudflare challenge on {url} → switching to browser")
            except Exception as exc:  # noqa: BLE001
                self.log(f"[fetch] http error {url}: {type(exc).__name__}: {exc}")
        for attempt in range(1, retries + 1):
            try:
                html = await self._browser_get(url)
                if html and not is_cloudflare_challenge(html):
                    self.tier_counts["browser"] += 1
                    return html
                self.log(f"[fetch] still challenged ({attempt}/{retries}): {url}")
            except Exception as exc:  # noqa: BLE001
                self.log(f"[fetch] browser error {url}: {type(exc).__name__}: {exc}")
            await asyncio.sleep(2 * attempt)
        self.tier_counts["failed"] += 1
        raise RuntimeError(f"could not fetch {url} (cloudflare or network)")

    async def close(self) -> None:
        """Stop Chromium on its own loop, then stop that loop."""
        if self._browser and self._loop and self._browser_thread and self._browser_thread.is_alive():
            fut = asyncio.run_coroutine_threadsafe(self._browser.close(), self._loop)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.wrap_future(fut), timeout=25)
            with contextlib.suppress(Exception):
                self._loop.call_soon_threadsafe(self._loop.stop)
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self._browser_thread.join, 10)
        self._browser = None
        self._loop = None

    # --------------------------------------------------------------- internals
    def _http_get(self, url: str) -> str:
        resp = self.client.get(url)
        self._last_status = resp.status_code
        return resp.text

    async def _browser_get(self, url: str) -> str:
        await self._ensure_browser()
        assert self._browser is not None and self._browser_thread is not None
        fut = asyncio.run_coroutine_threadsafe(self._browser.fetch(url), self._browser_thread)
        return await asyncio.wrap_future(fut)

    async def _ensure_browser(self) -> None:
        if self._browser is not None and self._browser_thread and self._browser_thread.is_alive():
            return
        import threading

        ready = threading.Event()
        state: dict[str, Any] = {}

        def run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            state["loop"] = loop
            browser = PydollBrowser(self.config)
            try:
                loop.run_until_complete(browser.start())
                state["browser"] = browser
            except Exception as exc:  # noqa: BLE001
                state["error"] = exc
            ready.set()
            if "browser" in state:
                loop.run_forever()
                loop.run_until_complete(browser.close())
                loop.close()

        thread = threading.Thread(target=run, name="otdl-browser", daemon=True)
        thread.start()
        await asyncio.to_thread(ready.wait)
        if "error" in state:
            raise RuntimeError(f"browser failed to start: {state['error']}")
        self._browser = state["browser"]
        self._browser_thread = thread
        self._loop = state["loop"]
        self.log("[fetch] pydoll/chromium ready for cloudflare pages")
