"""Plain data model: threads, download candidates, version parsing.

Deliberately dependency-free and (de)serialisable so the crawler, downloader
workers and archive each only need dicts/JSON.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Iterable
from urllib.parse import urlparse

VERSION_UNKNOWN = "Unknown"

# "[10.98]", "[12.x]", "[8.6 - 10.98]", "[10.98 - 12.x]"
_NUM = r"\d+(?:\.(?:\d+|x))*"
_BRACKET_VERSION = re.compile(
    rf"\[({_NUM}(?:\s*-\s*{_NUM})?(?:\s+x)?)\]", re.I
)
# "10.98 corrupted heaven" / "RealOTS 7.72"
_BARE_VERSION = re.compile(
    rf"(?:^|\s)({_NUM}(?:\s*-\s*{_NUM})?)(?=\s|$)"
)
_BARE_VERSION = re.compile(r"(?:^|\s)(\d+(?:\.(?:\d+|x))+(?:\s*-\s*\d+(?:\.(?:\d+|x))*)?)(?=\s|$)")


@dataclass(frozen=True)
class VersionInfo:
    """A parsed Tibia client version, e.g. ``10.98`` or ``8.6 - 10.98``."""

    value: str = VERSION_UNKNOWN

    def sort_key(self) -> tuple[int, int]:
        m = re.search(r"(\d+)(?:\.(\d+))?", self.value or "")
        if not m:
            return (-1, -1)
        return (int(m.group(1)), int(m.group(2) or 0))

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


def parse_version(title: str) -> VersionInfo:
    """Extract the client version from a thread title.

    Mirrors the JS we were handed: brackets win, bare ``N.N`` is the fallback.
    Bare integers (``OTServ 8``, ``2024``) are *not* versions.
    """
    if not title:
        return VersionInfo()
    m = _BRACKET_VERSION.search(title)
    if not m:
        m = _BARE_VERSION.search(title)
    if not m:
        return VersionInfo()
    return VersionInfo(re.sub(r"\s+", " ", m.group(1)).strip())


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def thread_id_from_url(url: str) -> str:
    m = re.search(r"/threads/(?:[^/]*?\.)?(\d+)/?", url or "")
    return m.group(1) if m else ""


@dataclass
class Thread:
    url: str
    title: str = ""
    id: str = ""
    author: str = ""
    author_url: str = ""
    forum: str = ""
    forum_slug: str = ""
    version: str = VERSION_UNKNOWN
    reply_count: int = 0
    view_count: int = 0
    last_post: str = ""
    sticky: bool = False
    locked: bool = False
    posts: int = 0
    error: str = ""
    discovered_at: str = field(default_factory=_now)
    crawled_at: str = ""
    # Website archive fields: the opening post is the thread's description,
    # used later to summarise it for the GitHub Pages site + map previewer.
    description: str = ""
    description_html: str = ""
    tags: list[str] = field(default_factory=list)
    created_at: str = ""

    def __post_init__(self) -> None:
        if not self.id:
            self.id = thread_id_from_url(self.url)
        if not self.version:
            self.version = VERSION_UNKNOWN
        if not self.version or self.version == "":
            self.version = parse_version(self.title).value

    @property
    def slug(self) -> str:
        from .util import slugify

        m = re.search(r"/threads/([^/]+)\.\d+/?", self.url)
        if m:
            return m.group(1)
        return slugify(self.title)

    @property
    def vid(self) -> VersionInfo:
        return VersionInfo(self.version or VERSION_UNKNOWN)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Thread":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})


# candidate states
PENDING = "pending"
DONE = "done"
DEAD = "dead"
NEEDS_LOGIN = "needs_login"
BLOCKED = "blocked"
FAILED = "failed"
SKIPPED = "skipped"


@dataclass
class Candidate:
    url: str
    thread_url: str = ""
    thread_id: str = ""
    thread_title: str = ""
    thread_version: str = VERSION_UNKNOWN
    thread_author: str = ""
    host: str = ""
    kind: str = "direct"
    label: str = ""
    in_code_block: bool = False
    state: str = PENDING
    error: str = ""
    path: str = ""
    bytes_total: int = 0
    sha256: str = ""
    content_type: str = ""
    filename: str = ""
    tried: int = 0
    discovered_at: str = field(default_factory=_now)
    finished_at: str = ""

    def __post_init__(self) -> None:
        if not self.host and self.url:
            self.host = urlparse(self.url).netloc.lower()
        if not self.thread_id and self.thread_url:
            self.thread_id = thread_id_from_url(self.thread_url)

    @property
    def key(self) -> str:
        """Stable identity: url + owning thread (same file may appear in 2 threads)."""
        return f"{self.thread_id}|{self.url}"

    @property
    def short_url(self) -> str:
        u = self.url
        return u if len(u) <= 70 else u[:67] + "..."

    def mark(self, state: str, **kw: Any) -> "Candidate":
        self.state = state
        self.tried += 1
        for k, v in kw.items():
            if hasattr(self, k):
                setattr(self, k, v)
        self.finished_at = _now()
        return self

    @classmethod
    def fingerprint(cls, url: str, thread_id: str) -> str:
        return hashlib.sha1(f"{thread_id}|{url}".encode()).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Candidate":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class Source:
    url: str
    label: str = ""
    max_pages: int | None = None
    note: str = ""

    def __post_init__(self) -> None:
        if not self.label:
            m = re.search(r"/forums/([^/]+?)/?(?:page-\d+)?/?$", self.url)
            self.label = (m.group(1) if m else urlparse(self.url).path) or self.url

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Source":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})


def thread_groups(cands: Iterable[Candidate]) -> dict[str, list[Candidate]]:
    out: dict[str, list[Candidate]] = {}
    for c in cands:
        out.setdefault(c.thread_id or c.thread_url, []).append(c)
    return out
