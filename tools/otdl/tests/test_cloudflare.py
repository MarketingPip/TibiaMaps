"""TDD spec: Cloudflare gate handling in front of the crawler."""
from __future__ import annotations

from pathlib import Path

import pytest

from otdl.browser import BrowserFetcher, find_chrome
from otdl.forum import is_cloudflare_challenge

FIX = Path(__file__).parent / "fixtures"
CHALLENGE = (
    "<html><head><title>Just a moment...</title></head><body>"
    "<script>window._cf_chl_opt = {cvId:'3'};</script>"
    "<noscript>Enable JavaScript and cookies to continue</noscript></body></html>"
)


async def _noop_ensure() -> None:
    return None


class FakeClient:
    def __init__(self, responses: dict[str, tuple[int, str]]):
        self.responses = responses
        self.calls: list[str] = []

    def get(self, url):
        self.calls.append(url)
        status, body = self.responses.get(url, (404, "not found"))

        class R:
            status_code = status
            text = body

        return R()


class FakeBrowser:
    """Stands in for PydollBrowser: returns a page after solving the challenge."""

    def __init__(self, html: str, fail: bool = False):
        self.html = html
        self.fail = fail
        self.calls: list[str] = []

    async def fetch(self, url, attempts=2):
        self.calls.append(url)
        if self.fail:
            raise RuntimeError("turnstile stuck")
        return self.html

    async def close(self):
        pass


def test_httpx_fast_path_used_when_no_challenge(tmp_path):
    good = (FIX / "forum_page1.html").read_text(encoding="utf-8", errors="replace")
    client = FakeClient({"https://otland.net/forums/distributions.18/": (200, good)})
    f = BrowserFetcher(client=client, log=lambda m: None)
    html = __import__("asyncio").run(f.get("https://otland.net/forums/distributions.18/"))
    assert "structItem--thread" in html
    assert f.tier_counts["http"] == 1
    assert f.tier_counts["browser"] == 0


def test_cloudflare_challenge_escalates_to_browser(tmp_path):
    good = (FIX / "forum_page1.html").read_text(encoding="utf-8", errors="replace")
    url = "https://otland.net/forums/distributions.18/"
    client = FakeClient({url: (403, CHALLENGE)})
    browser = FakeBrowser(good)
    f = BrowserFetcher(client=client, log=lambda m: None)
    f._browser = browser  # inject: skip real chromium
    f._ensure_browser = _noop_ensure  # type: ignore
    f._browser_get = browser.fetch  # type: ignore
    html = __import__("asyncio").run(f.get(url))
    assert "structItem--thread" in html
    assert browser.calls == [url]
    assert f.tier_counts["browser"] == 1


def test_fetch_raises_when_challenge_never_clears(tmp_path):
    url = "https://otland.net/forums/distributions.18/"
    client = FakeClient({url: (403, CHALLENGE)})
    f = BrowserFetcher(client=client, log=lambda m: None)
    f._browser = FakeBrowser("", fail=True)
    f._ensure_browser = _noop_ensure  # type: ignore
    f._browser_get = f._browser.fetch  # type: ignore
    with pytest.raises(RuntimeError, match="cloudflare"):
        __import__("asyncio").run(f.get(url, retries=1))
    assert f.tier_counts["failed"] == 1


def test_find_chrome_returns_existing_binary():
    binary = find_chrome()
    # on machines without chromium this is None, otherwise it must be a real path
    assert binary is None or Path(binary).exists()


def test_is_cloudflare_challenge_distinguishes_soft_cf_beacon():
    normal = "<html><head><title>OTLand</title><script src='/cdn-cgi/challenge-platform/x.js'></script></head></html>"
    assert not is_cloudflare_challenge(normal, status=200)
    assert is_cloudflare_challenge(CHALLENGE, status=403)
