"""Decide what a link is: something to download, or noise to skip."""
from __future__ import annotations

import re
from urllib.parse import urlparse

# host -> kind
_HOST_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(^|\.)mega\.(nz|co\.nz)$|(^|\.)mega\.io$"), "mega"),
    (re.compile(r"(^|\.)mediafire\.com$"), "mediafire"),
    (re.compile(r"(^|\.)github\.com$|(^|\.)githubusercontent\.com$"), "github"),
    (re.compile(r"(^|\.)gitlab\.com$"), "github"),
    (re.compile(r"(^|\.)drive\.google\.com$|(^|\.)docs\.google\.com$"), "google_drive"),
    (re.compile(r"(^|\.)dropbox\.com$|(^|\.)dropboxusercontent\.com$"), "direct"),
    (re.compile(r"(^|\.)1drv\.ms$|(^|\.)onedrive\.live\.com$"), "direct"),
    (re.compile(r"(^|\.)zippyshare\.com$"), "direct"),
    (re.compile(r"(^|\.)anonfiles\.com$|(^|\.)anonfile\.com$"), "direct"),
    (re.compile(r"(^|\.)appveyor\.com$"), "direct"),
    (re.compile(r"(^|\.)azurewebsites\.net$|(^|\.)blob\.core\.windows\.net$"), "direct"),
    (re.compile(r"(^|\.)bitbucket\.org$"), "github"),
    (re.compile(r"(^|\.)archive\.org$"), "direct"),
    # long tail of file hosts: hand to yt-dlp (hundreds of extractors)
    (re.compile(
        r"(^|\.)("
        r"pixeldrain\.com|1fichier\.com|anonfiles\.com|anonfile\.com|gofile\.io|"
        r"zippyshare\.com|krakenfiles\.com|sendspace\.com|bowfile\.com|"
        r"uploadhaven\.com|uploaded\.(net|to)|rapidgator\.net|ddownload\.com|"
        r"katfile\.com|bunkr\.(is|si|to)|cyberdrop\.(me|cc)|workupload\.com|"
        r"4shared\.com|filefactory\.com|solidfiles\.com|nitroflare\.com|"
        r"transfer\.sh|file\.io|uguu\.se|catbox\.moe|sourceforge\.net|files\.fm"
        r")$"
    ), "ytdlp"),
]

# images / social / docs / forum-internal noise
_SKIP_HOSTS = re.compile(
    r"(^|\.)("
    r"imgur\.com|i\.imgur\.com|ibb\.co|imageshack\.us|postimg\.(org|cc)|tinypic\.com|"
    r"prnt\.sc|gyazo\.com|discord\.gg|discord\.com|discordapp\.com|"
    r"virustotal\.com|reddit\.com|x\.com|twitter\.com|facebook\.com|instagram\.com|"
    r"bsky\.app|linkedin\.com|youtube\.com|youtu\.be|streamable\.com|twitch\.tv|"
    r"googletagmanager\.com|google-analytics\.com|gravatar\.com|jsdelivr\.net|"
    r"google\.com|schema\.org|w3\.org|xenforo\.com|cloudflare\.com|"
    r"gitbook\.io|docs\.otland\.net|my-aac\.org|otserverlist\.me|otservlist\.org|"
    r"whatsapp\.com|telegram\.(me|org)|t\.me|"
    r"teddit\.net|web\.archive\.org\.notreal"
    r")$"
)

_SKIP_PATH = re.compile(
    r"/(issues|pulls?|discussions|wiki|commit|commits|blob|tree|actions|"
    r"search|login|register|members?|online|whats-new|account|help|"
    r"styles|js|css|data/local)(/|$)"
)

FILE_EXT = re.compile(
    r"\.(zip|rar|7z|tar|gz|tgz|bz2|xz|exe|msi|apk|deb|rpm|dmg|iso|"
    r"pdf|txt|sql|otbm|otb|spr|dat|otui|lua|xml|json|csv|map|sln|vcxproj)$",
    re.I,
)

# links that *are* release pages rather than files but worth following
RELEASE_HINT = re.compile(r"/releases(/latest|/tag/|/?$)|/download/?$", re.I)


def host_of(url: str) -> str:
    try:
        return (urlparse(url).netloc or "").lower().split("@")[-1].split(":")[0]
    except ValueError:  # pragma: no cover
        return ""


_OTLAND_HOSTS = {"otland.net", "www.otland.net", "otland.com", "www.otland.com"}


def _is_otland(host: str) -> bool:
    """The forum itself. Subdomains (nightlies.otland.net…) are file hosts."""
    return host in _OTLAND_HOSTS


def classify_url(url: str) -> str:
    """Return one of: mega | mediafire | github | google_drive | attachment | direct | skip."""
    if not url or url.startswith(("#", "javascript:", "mailto:", "tel:")):
        return "skip"
    try:
        p = urlparse(url)
    except ValueError:
        return "skip"
    if p.scheme not in ("http", "https"):
        return "skip"
    # "http://https://host/x" — a mangled link that would resolve to nowhere
    if re.match(r"^https?://", (p.netloc or "").lower()) or "://" in (p.netloc or ""):
        return "skip"
    if not p.netloc or "." not in p.netloc:
        return "skip"
    host = host_of(url)
    if not host:
        return "skip"

    path = p.path or "/"

    # --- OTLand internal
    if _is_otland(host):
        if path.startswith("/attachments/"):
            from .util import IMAGE_EXT, attachment_extension

            if attachment_extension(url) in IMAGE_EXT:
                return "skip"  # screenshots/first-post preview images
            return "attachment"
        if path.startswith("/threads/") and path.rstrip("/").count("/") == 2:
            # another thread -> not a download, but the crawler may follow it
            return "skip"
        return "skip"

    for pattern, kind in _HOST_RULES:
        if pattern.search(host):
            if kind == "github":
                if "/releases" in path or RELEASE_HINT.search(path) or path.count("/") <= 2:
                    return "github"
                return "skip"
            return kind

    if _SKIP_HOSTS.search(host):
        return "skip"
    if _SKIP_PATH.search(path) and not FILE_EXT.search(path):
        return "skip"

    if FILE_EXT.search(path):
        return "direct"
    if path.rstrip("/").lower().endswith(("/download", "/downloads", "/dl")):
        return "direct"
    # unknown host, no file extension: still worth probing (many private mirrors)
    return "direct"


def looks_like_release_asset(url: str) -> bool:
    return bool(FILE_EXT.search(urlparse(url).path or ""))
