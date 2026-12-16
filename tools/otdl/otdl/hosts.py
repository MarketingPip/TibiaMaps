"""Which tool should handle which host.

``backend_for`` is advisory metadata (what the *best available* tool is);
``available_backends`` is what is actually importable right now, so a missing
optional library degrades to the built-in HTTP path instead of crashing.
"""
from __future__ import annotations

import importlib
import re
from typing import Iterable
from urllib.parse import urlparse

KNOWN_BACKENDS = ("http", "github", "yt-dlp", "gdown", "mega.py", "cloudscraper")

# hosts where yt-dlp has a dedicated extractor (the long tail of file hosts)
_YTDLP_HOSTS = re.compile(
    r"(^|\.)("
    r"mediafire\.com|pixeldrain\.com|1fichier\.com|dropbox\.com|dropboxusercontent\.com|"
    r"anonfiles\.com|anonfile\.com|zippyshare\.com|gofile\.io|krakenfiles\.com|"
    r"sendspace\.com|bowfile\.com|filefactory\.com|4shared\.com|workupload\.com|"
    r"uploadhaven\.com|uploaded\.(net|to)|rapidgator\.net|ddownload\.com|katfile\.com|"
    r"bunkr\.(is|si|to)|cyberdrop\.(me|cc)|archive\.org|sourceforge\.net|"
    r"uguu\.se|catbox\.moe|litterbox\.catbox\.moe|file\.io|transfer\.sh|"
    r"onedrive\.live\.com|1drv\.ms|files\.fm|nitroflare\.com|solidfiles\.com|"
    r"mixdrop\.[a-z]+|streamtape\.[a-z]+|dood\.[a-z]+"
    r")$"
)
_GDRIVE = re.compile(r"(^|\.)(drive|docs)\.google\.com$")
_MEGA = re.compile(r"(^|\.)mega\.(nz|co\.nz|io)$")
_GITHUB = re.compile(r"(^|\.)(github|gitlab|bitbucket)\.com$")


def host_of(url: str) -> str:
    try:
        return (urlparse(url).netloc or "").lower().split(":")[0]
    except ValueError:  # pragma: no cover
        return ""


def backend_for(url: str) -> str:
    host = host_of(url)
    if not host:
        return "http"
    if _MEGA.search(host):
        return "mega.py"
    if _GDRIVE.search(host):
        return "gdown"
    if _GITHUB.search(host):
        return "github"
    if _YTDLP_HOSTS.search(host):
        return "yt-dlp"
    return "http"


def _importable(module: str) -> bool:
    try:
        mod = importlib.import_module(module)
        return mod is not None
    except BaseException:  # noqa: BLE001 - some libs explode on import (py3.13…)
        return False


def available_backends() -> set[str]:
    found = {"http", "github"}
    if _importable("yt_dlp"):
        found.add("yt-dlp")
    if _importable("gdown"):
        found.add("gdown")
    if _importable("mega"):
        found.add("mega.py")
    if _importable("cloudscraper"):
        found.add("cloudscraper")
    return found


def ytdlp_supports(url: str) -> bool:
    return bool(_YTDLP_HOSTS.search(host_of(url)))


def describe() -> list[str]:
    """Human-readable capability line for logs/CI summaries."""
    have = available_backends()
    return [
        f"{name}: {'yes' if name in have else 'missing'}"
        for name in KNOWN_BACKENDS
    ]


def hosts() -> Iterable[str]:
    return (m for m in _YTDLP_HOSTS.pattern.split("|") if "." in m)
