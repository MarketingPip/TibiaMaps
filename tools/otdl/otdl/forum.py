"""XenForo (OTLand) parsing — pure functions over HTML strings.

The selectors mirror the JS snippets this tool was built from
(``.structItem--thread``, ``.structItem-title a``, ``.structItem-parts .username``…)
but run over server-rendered HTML so no browser is needed on the happy path.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable
from urllib.parse import parse_qs, unquote, urljoin, urlparse

from bs4 import BeautifulSoup

from .classify import classify_url, host_of
from .models import Candidate, Thread, parse_version

# guest-only / error walls
LOGIN_MARKERS = (
    "you must be logged in",
    "log in or sign up",
    "you do not have permission to view",
    "you must log in to view",
    "please login to download",
)

CF_MARKERS = (
    "just a moment",
    "_cf_chl_opt",
    "cf-challenge",
    "challenge-platform",
    "attention required! | cloudflare",
    "checking your browser before accessing",
    "cf-please-wait",
    "enable javascript and cookies to continue",
)


def is_cloudflare_challenge(html: str, status: int | None = None) -> bool:
    """True when the response is a Cloudflare interstitial rather than the page."""
    if not html:
        return False
    low = html[:20000].lower()
    if any(m in low for m in CF_MARKERS):
        # a normal page can embed the cf beacon; require the challenge shape
        return "window._cf_chl_opt" in low or "just a moment" in low or (
            "challenge-platform" in low and "cf_chl" in low
        ) or "attention required! | cloudflare" in low
    return bool(status in (403, 503) and "cloudflare" in low)


def needs_login(html: str) -> bool:
    low = (html or "").lower()
    return any(m in low for m in LOGIN_MARKERS)


def unwrap_proxy_link(href: str) -> str:
    """OTLand routes off-site links through /proxy.php?link=<urlencoded>."""
    if not href:
        return href
    if "/proxy.php" in href and "link=" in href:
        q = parse_qs(urlparse(href).query)
        if q.get("link"):
            return unquote(q["link"][0])
    return href


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html or "", "lxml")


def _abs(base: str, href: str | None) -> str:
    if not href:
        return ""
    return urljoin(base, href.strip())


def _int(text: str) -> int:
    m = re.search(r"([\d.,]+)\s*([KMB])?", (text or "").replace(",", ""))
    if not m:
        return 0
    value = float(m.group(1))
    mult = {"K": 1e3, "M": 1e6, "B": 1e9}.get((m.group(2) or "").upper(), 1)
    return int(value * mult)


# --------------------------------------------------------------------------- forum


def parse_forum_page(html: str, base_url: str) -> list[Thread]:
    """Threads listed on a forum page, in DOM order, deduped by thread id."""
    soup = _soup(html)
    forum, forum_slug = _forum_from_breadcrumbs(soup, base_url)

    items = soup.select(
        ".structItemContainer-group.js-threadList .structItem--thread, "
        "div.structItem--thread"
    )
    seen: set[str] = set()
    out: list[Thread] = []
    for item in items:
        link = item.select_one(".structItem-title a")
        if link is None:
            continue
        url = _abs(base_url, link.get("href"))
        if "/threads/" not in url:
            continue  # redirect stubs etc.
        title = link.get_text(" ", strip=True)
        author_el = item.select_one(".structItem-parts .username")
        author = (
            author_el.get_text(" ", strip=True) if author_el
            else (item.get("data-author") or "")
        )
        author_url = _abs(base_url, author_el.get("href")) if author_el else ""
        t = Thread(
            url=url,
            title=title,
            author=author,
            author_url=author_url,
            forum=forum,
            forum_slug=forum_slug,
            version=parse_version(title).value,
        )
        if t.id in seen:
            continue
        seen.add(t.id)

        meta = item.select_one(".structItem-cell--meta")
        if meta:
            dds = meta.select("dd")
            if dds:
                t.reply_count = _int(dds[0].get_text())
            if len(dds) > 1:
                t.view_count = _int(dds[1].get_text())
        time_el = item.select_one("time[datetime]")
        if time_el:
            t.last_post = time_el.get("datetime", "")
        statuses = " ".join(i.get("title", "") for i in item.select(".structItem-status"))
        t.sticky = "sticky" in statuses.lower()
        t.locked = "locked" in statuses.lower()
        out.append(t)
    return out


def _forum_from_breadcrumbs(soup: BeautifulSoup, base_url: str) -> tuple[str, str]:
    crumb = soup.select("ul.p-breadcrumbs li")
    forum, slug = "", ""
    for li in crumb:
        href = li.select_one("a[href*='/forums/']")
        if not href:
            continue
        m = re.search(r"/forums/([^/]+?)/?$", href.get("href", ""))
        if m:
            slug = m.group(1)
            forum = li.get_text(" ", strip=True)
    return forum, slug


def forum_from_url(url: str) -> tuple[str, str]:
    m = re.search(r"/forums/([^/]+?)/?(?:page-\d+)?/?$", url or "")
    slug = m.group(1) if m else ""
    name = re.sub(r"[.\-]\d+$", "", slug).replace("-", " ").title()
    return name, slug


def pagination_links(html: str, base_url: str) -> list[str]:
    """All page URLs advertised by XenForo's pageNav (page 1 is implicit)."""
    soup = _soup(html)
    base = base_url.split("/page-")[0].rstrip("/") + "/"
    pages: list[str] = []
    for a in soup.select(".pageNav a[href], .pageNavWrapper a[href]"):
        href = a.get("href", "")
        if re.search(r"/page-\d+", href):
            u = _abs(base_url, href)
            if u not in pages:
                pages.append(u)
    if base not in pages:
        pages.insert(0, base)
    return pages


# -------------------------------------------------------------------------- thread


@dataclass
class ThreadPage:
    title: str = ""
    version: str = "Unknown"
    author: str = ""
    author_url: str = ""
    forum: str = ""
    forum_slug: str = ""
    posts: int = 0
    candidates: list[Candidate] = field(default_factory=list)
    links_total: int = 0
    needs_login: bool = False
    # Opening post, for the website archive: full description text + HTML,
    # thread tags, and the thread start date.
    description: str = ""
    description_html: str = ""
    tags: list[str] = field(default_factory=list)
    created_at: str = ""


def parse_thread_page(
    html: str, base_url: str, page_url: str = "", include_quotes: bool = False
) -> ThreadPage:
    """Parse a thread: metadata + every downloadable link in its posts."""
    soup = _soup(html)
    page = ThreadPage()
    page.needs_login = needs_login(html)

    h1 = soup.select_one("h1.p-title-value")
    page.title = h1.get_text(" ", strip=True) if h1 else (
        (soup.title.get_text(strip=True).split("|")[0].strip() if soup.title else "")
    )
    page.version = parse_version(page.title).value

    author_el = soup.select_one(".p-description a.username")
    if author_el:
        page.author = author_el.get_text(" ", strip=True)
        page.author_url = _abs(base_url, author_el.get("href"))
    created_el = soup.select_one(".p-description time[datetime]")
    if created_el:
        page.created_at = created_el.get("datetime", "")
    page.tags = [
        a.get_text(" ", strip=True)
        for a in soup.select(".tagList a.tagItem")
        if a.get_text(" ", strip=True)
    ]
    page.forum, page.forum_slug = _forum_from_breadcrumbs(soup, base_url)
    if not page.forum_slug:
        page.forum, page.forum_slug = forum_from_url(page_url)

    posts = soup.select(".message-content.js-messageContent")
    if not posts:
        posts = soup.select("article.message-body")
    page.posts = len(posts)
    # Opening post = the thread description. Capture it before the link
    # loop below decomposes quote/code blocks inside the posts.
    if posts:
        first = posts[0]
        page.description = first.get_text(" ", strip=True)[:20000]
        page.description_html = first.decode_contents()[:50000]

    thread_id = ""
    m = re.search(r"/threads/(?:[^/]*?\.)?(\d+)", page_url or base_url)
    if m:
        thread_id = m.group(1)

    seen: set[str] = set()
    for post in posts:
        for block in post.select(".bbCodeBlock--quote, .bbCodeBlock--code, blockquote, pre"):
            if not include_quotes:
                block.decompose()
        for block in post.select("script, style"):
            block.decompose()
        for anchor in post.select("a[href]"):
            href = unwrap_proxy_link(anchor.get("href", ""))
            if not href or href.startswith(("#", "javascript:", "mailto:")):
                continue
            url = _abs(base_url, href)
            page.links_total += 1
            kind = classify_url(url)
            if kind == "skip" or url in seen:
                continue
            seen.add(url)
            in_code = bool(anchor.find_parent(class_=re.compile("bbCodeBlock--code|bbCode")))
            page.candidates.append(
                Candidate(
                    url=url,
                    thread_url=page_url or base_url,
                    thread_id=thread_id,
                    thread_title=page.title,
                    thread_version=page.version,
                    thread_author=page.author,
                    host=host_of(url),
                    kind=kind,
                    label=anchor.get_text(" ", strip=True)[:120],
                    in_code_block=in_code,
                )
            )
    return page
