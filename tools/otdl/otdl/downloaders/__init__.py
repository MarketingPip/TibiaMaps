"""Downloaders. One class per "shape" of link; all synchronous so they can be
fanned out over real OS threads (``ThreadPoolExecutor``) by the runner.

Every downloader returns a :class:`DownloadOutcome`; nothing raises.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ..http import HttpDownloaderMixin, request_with_retry
from ..models import BLOCKED, DEAD, DONE, FAILED, NEEDS_LOGIN, SKIPPED

DUPLICATE = "duplicate"
from ..util import safe_filename


@dataclass
class DownloadContext:
    """Everything a downloader needs: where to write, how to talk, what to avoid."""

    dest_dir: Path
    http: Any = None  # injected httpx.Client-like object (tests use a fake)
    user_agent: str = ""
    cookies: dict[str, str] = field(default_factory=dict)
    max_bytes: int = 0
    timeout: float = 60.0
    proxy: str | None = None
    playwright_fetch: Any = None  # Callable[[url, referer, dest], str|None]
    github_token: str | None = None
    retries: int = 0
    prefer_libraries: bool = True
    ytdlp_cookies: str | None = None  # path to cookies.txt for the libraries
    ytdlp_extra_args: tuple[str, ...] = ()

    def client(self):
        return self.http


@dataclass
class DownloadOutcome:
    state: str
    bytes_total: int = 0
    sha256: str = ""
    path: str = ""
    content_type: str = ""
    filename: str = ""
    error: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        return d


class Downloader(Protocol):
    def fetch(self, url: str) -> DownloadOutcome: ...


# --------------------------------------------------------------------------- helpers

HTML_CT = ("text/html", "application/xhtml")
ERROR_BODY_MARKERS = (
    "artifact not found",
    "not found or access denied",
    "file not found",
    "no such file",
    "does not exist",
    "link not found",
    "file removed",
    "access denied",
    "unauthorized",
    "rate limit",
)


def looks_like_error_payload(sample: bytes) -> str | None:
    """Some hosts answer 200 with a JSON/text error body instead of a file."""
    text = (sample or b"")[:4096].decode("utf-8", "replace")
    low = text.lower()
    for marker in ERROR_BODY_MARKERS:
        if marker in low:
            return marker
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")) and len(stripped) < 4096:
        try:
            obj = json.loads(stripped)
        except Exception:  # noqa: BLE001
            return None
        if isinstance(obj, dict):
            for key in ("message", "error", "errors", "detail"):
                if key in obj:
                    value = obj[key]
                    return f"{key}: {str(value)[:120]}"
    return None


def _is_html(resp) -> bool:
    ct = (resp.headers.get("content-type") or "").lower()
    return any(ct.startswith(x) for x in HTML_CT)


def _is_login_wall(resp, body_sample: bytes = b"") -> bool:
    if resp.status_code not in (401, 403):
        return False
    low = (body_sample or b"").lower()
    return any(
        m in low
        for m in (b"logged in", b"sign up", b"log in", b"permission", b"upgrade")
    ) or b"attachment" in low


class BaseDownloader(HttpDownloaderMixin):
    """Direct GET → file, with retries, size caps and dead-link detection."""

    def __init__(self, ctx: DownloadContext):
        super().__init__(ctx)

    # -- public
    def fetch(self, url: str) -> DownloadOutcome:
        try:
            client = self.ctx.client()
            with client.stream("GET", url, follow_redirects=True) as resp:
                if resp.status_code in (401, 403, 404, 410, 451) or resp.status_code >= 500:
                    sample = self._peek(resp)
                    if _is_login_wall(resp, sample):
                        return DownloadOutcome(NEEDS_LOGIN, error=f"HTTP {resp.status_code}: login required")
                    state = DEAD if resp.status_code in (404, 410, 451) else FAILED
                    return DownloadOutcome(state, error=f"HTTP {resp.status_code}")
                if resp.status_code >= 400:
                    return DownloadOutcome(FAILED, error=f"HTTP {resp.status_code}")
                if _is_html(resp):
                    sample = self._peek(resp, 8192)
                    if _is_login_wall(resp, sample) or b"logged in" in sample.lower():
                        return DownloadOutcome(NEEDS_LOGIN, error="login required")
                    return DownloadOutcome(
                        BLOCKED,
                        error=f"landing page (text/html) instead of a file ({resp.status_code})",
                    )
                res = self._stream_to_file(
                    resp, name_hint=self._name_hint(url), source_url=url
                )
                if res.bytes_total <= 4096:
                    sample = Path(res.path).read_bytes()
                    marker = looks_like_error_payload(sample)
                    if marker:
                        Path(res.path).unlink(missing_ok=True)
                        return DownloadOutcome(DEAD, error=f"error payload: {marker}")
                return DownloadOutcome(
                    DONE,
                    bytes_total=res.bytes_total,
                    sha256=res.sha256,
                    path=res.path,
                    content_type=res.content_type,
                    filename=res.filename,
                )
        except ValueError as exc:  # size caps, disk guards
            return DownloadOutcome(FAILED, error=str(exc))
        except Exception as exc:  # noqa: BLE001 - a dead link must never kill a worker
            return DownloadOutcome(FAILED, error=f"{type(exc).__name__}: {exc}")

    # -- hooks
    def _name_hint(self, url: str) -> str:
        return ""

    @staticmethod
    def _peek(resp, limit: int = 2048) -> bytes:
        try:
            it = resp.iter_bytes(limit)
            return next(it, b"")
        except Exception:  # noqa: BLE001
            return b""


# ------------------------------------------------------------------------ mega.nz

_MEGA_KEY_RE = re.compile(r"[A-Za-z0-9_-]{22}")


class MegaDownloader(BaseDownloader):
    """mega.nz / mega.co.nz file links: API handshake + AES-CTR download.

    Supports modern ``/file/<id>#<key>`` and legacy ``/#!<id>!<key>`` links.
    Removed files (API error ``-9``/``-16``) are reported as ``dead``, folders
    as ``skipped`` (they need manual expansion / a folder walker).
    """

    API = "https://g.api.mega.co.nz/cs"
    ERRORS = {
        -2: "invalid request",
        -3: "rate limited / try again",
        -9: "file not found (removed)",
        -16: "account blocked / link removed",
        -17: "over quota",
    }

    def _parse(self, url: str) -> tuple[str, str] | None:
        if not url or "/folder/" in url:
            return None
        m = re.search(r"/file/([A-Za-z0-9_-]{6,})#([A-Za-z0-9_-]{20,})", url)
        if m:
            return m.group(1), m.group(2)
        m = re.search(r"#!([A-Za-z0-9_-]{6,})!([A-Za-z0-9_-]{20,})", url)
        if m:
            return m.group(1), m.group(2)
        return None

    def _request(self, payload: list[dict], host: str | None = None) -> Any:
        client = self.ctx.client()
        api = host or self.API
        seq = payload[0].get("n")
        query = f"id=0&n={seq}" if seq else "id=0"
        resp = request_with_retry(
            client, "POST", f"{api}?{query}", json=payload, timeout=90,
        )
        data = resp.json()
        return data[0] if isinstance(data, list) and data else data

    def _download_url(self, file_id: str) -> Any:
        """Ask for a download URL; retry on the EU endpoint before calling it dead."""
        for host in (self.API, "https://eu.api.mega.co.nz/cs"):
            for extra in ({"ad": 1, "ssl": 2}, {"ad": 1}):
                got = self._request([{"a": "g", "n": file_id, **extra}], host=host)
                if isinstance(got, str) and got:
                    return got
        return got

    def fetch(self, url: str) -> DownloadOutcome:
        if "/folder/" in url:
            return DownloadOutcome(SKIPPED, error="mega folder link (expand manually)")
        parsed = self._parse(url)
        if not parsed:
            return DownloadOutcome(FAILED, error="unrecognised mega link (id#key required)")
        file_id, key_b64 = parsed
        try:
            meta = self._request([{"a": "g", "p": file_id, "ssl": 2}])
            if isinstance(meta, int):
                return DownloadOutcome(DEAD, error=f"mega: {self.ERRORS.get(meta, meta)} ({meta})")
            if not isinstance(meta, dict) or "s" not in meta:
                return DownloadOutcome(DEAD, error="mega: no metadata (dead link)")
            size = int(meta.get("s") or 0)
            if size <= 0:
                return DownloadOutcome(SKIPPED, error="mega: empty file")
            if self.ctx.max_bytes and size > self.ctx.max_bytes:
                return DownloadOutcome(
                    SKIPPED, error=f"mega file is {size} bytes (over cap)",
                    extra={"size": size},
                )
            name = safe_filename(self._decrypt_attrs(meta.get("at", ""), key_b64) or f"{file_id}.bin")
            aes_key, nonce_hi = self._keys(key_b64)

            dest = Path(self.ctx.dest_dir)
            dest.mkdir(parents=True, exist_ok=True)
            target = dest / name
            import hashlib

            sha = hashlib.sha256()
            total = 0
            dl_url = self._download_url(file_id)
            if isinstance(dl_url, int):
                return DownloadOutcome(
                    DEAD,
                    error=f"mega: download link refused ({self.ERRORS.get(dl_url, dl_url)})",
                    extra={"size_reported": size},
                )
            with open(target, "wb") as fh:
                offset = 0
                while offset < size:
                    chunk_b64 = self._request(
                        [{"a": "g", "g": 1, "n": file_id, "p": str(offset), "ssl": 2}]
                    )
                    if isinstance(chunk_b64, int):
                        return DownloadOutcome(
                            DEAD, error=f"mega chunk: {self.ERRORS.get(chunk_b64, chunk_b64)}")
                    if not isinstance(chunk_b64, str) or not chunk_b64:
                        break
                    plain = self._aes_ctr(self._b64(chunk_b64), aes_key, nonce_hi,
                                          offset // 16)
                    take = min(len(plain), size - offset)
                    fh.write(plain[:take])
                    sha.update(plain[:take])
                    total += take
                    offset += take
            if total == 0:
                target.unlink(missing_ok=True)
                return DownloadOutcome(DEAD, error="mega: no data returned")
            return DownloadOutcome(
                DONE, bytes_total=total, sha256=sha.hexdigest(), path=str(target),
                filename=name, content_type="application/octet-stream",
                extra={"size_reported": size},
            )
        except Exception as exc:  # noqa: BLE001
            return DownloadOutcome(FAILED, error=f"mega: {type(exc).__name__}: {exc}")

    # -- mega crypto -------------------------------------------------------
    @staticmethod
    def _b64(s: str) -> bytes:
        import base64
        import binascii

        s = (s or "").strip().replace("-", "+").replace("_", "/").replace(",", "")
        try:
            return base64.b64decode(s + "=" * (-len(s) % 4))
        except (binascii.Error, ValueError):
            return b""

    @staticmethod
    def _keys(key_b64: str) -> tuple[bytes, bytes]:
        """MEGA file key → (AES key, nonce high 8 bytes)."""
        raw = MegaDownloader._b64(key_b64)
        if len(raw) < 32:
            raise ValueError("mega key too short")
        k, n = raw[:16], raw[16:32]
        aes_key = bytes(a ^ b for a, b in zip(k, n))
        return aes_key, n[:8]

    @staticmethod
    def _aes_ctr(data: bytes, key: bytes, nonce_hi: bytes, counter: int) -> bytes:
        import struct

        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        iv = nonce_hi[:8] + struct.pack(">Q", counter)
        dec = Cipher(algorithms.AES(key), modes.CTR(iv)).decryptor()
        return dec.update(data) + dec.finalize()

    @classmethod
    def _decrypt_attrs(cls, at_b64: str, key_b64: str) -> str:
        """Attributes are AES-CTR encrypted ``MEGA{"n":"filename"}``."""
        if not at_b64:
            return ""
        raw = cls._b64(at_b64)
        aes_key, nonce_hi = cls._keys(key_b64)
        plain = cls._aes_ctr(raw, aes_key, nonce_hi, 0)
        if b"MEGA" not in plain:
            return ""
        payload = plain[plain.find(b"MEGA") + 4:]
        payload = payload.split(b"\x00")[0]
        try:
            return json.loads(payload.decode("utf-8", "replace")).get("n", "")
        except Exception:  # noqa: BLE001
            return ""


# --------------------------------------------------------------------- mediafire


_MF_SCRAPE = re.compile(r'href="(https://download[^"]+\.mediafire\.com/[^"]+)"')


class MediaFireDownloader(BaseDownloader):
    """Resolve mediafire's scraper link, then stream the real file."""

    DEAD_MARKERS = (
        "file removed", "no longer available", "deleted", "violation",
        "dangerous", "access denied", "not found",
    )

    def fetch(self, url: str) -> DownloadOutcome:
        try:
            client = self.ctx.client()
            resp = request_with_retry(client, "GET", url, timeout=60)
            if resp.status_code in (404, 410):
                return DownloadOutcome(DEAD, error=f"HTTP {resp.status_code}")
            body = resp.text or ""
            low = body.lower()
            if any(m in low for m in self.DEAD_MARKERS):
                return DownloadOutcome(DEAD, error="mediafire: file removed / blocked")
            links = _MF_SCRAPE.findall(body)
            if not links:
                m = re.search(r'"(https://download[^"]+)"', body)
                if m:
                    links = [m.group(1)]
            if not links:
                return DownloadOutcome(FAILED, error="mediafire: no scraper link found")
            direct = links[0]
            with client.stream("GET", direct, follow_redirects=True) as r2:
                if r2.status_code >= 400:
                    return DownloadOutcome(FAILED, error=f"mediafire CDN HTTP {r2.status_code}")
                res = self._stream_to_file(r2, name_hint=self._name_hint(url), source_url=url)
            return DownloadOutcome(
                DONE, bytes_total=res.bytes_total, sha256=res.sha256, path=res.path,
                content_type=res.content_type, filename=res.filename,
                extra={"resolved": direct},
            )
        except Exception as exc:  # noqa: BLE001
            return DownloadOutcome(FAILED, error=f"mediafire: {type(exc).__name__}: {exc}")

    def _name_hint(self, url: str) -> str:
        m = re.search(r"/file/[^/]+/([^/]+)/", url)
        return m.group(1) if m else ""


# ------------------------------------------------------------------------ github

_GH_RE = re.compile(r"github\.com/([^/]+)/([^/]+)")


class GitHubReleaseDownloader(BaseDownloader):
    """github.com/<o>/<r>[/releases/latest] → newest release asset(s).

    Asset-less repos are ``skipped`` (they're source repos, not downloads).
    """

    def fetch(self, url: str) -> DownloadOutcome:
        m = _GH_RE.search(url)
        if not m:
            return DownloadOutcome(SKIPPED, error="not a repo url")
        owner, repo = m.group(1), re.sub(r"\.git$", "", m.group(2))
        api = f"https://api.github.com/repos/{owner}/{repo}/releases"
        headers = {"Accept": "application/vnd.github+json"}
        if self.ctx.github_token:
            headers["Authorization"] = f"Bearer {self.ctx.github_token}"
        try:
            client = self.ctx.client()
            resp = request_with_retry(client, "GET", f"{api}/latest", headers=headers, timeout=45)
            if resp.status_code == 404:
                return DownloadOutcome(SKIPPED, error="no release (source-only repo)")
            resp.raise_for_status()
            release = resp.json()
        except Exception as exc:  # noqa: BLE001
            return DownloadOutcome(FAILED, error=f"github: {type(exc).__name__}: {exc}")

        assets = release.get("assets") or []
        if not assets:
            return DownloadOutcome(
                SKIPPED, error="no release assets", extra={"tag": release.get("tag_name")}
            )
        # prefer archives / binaries, smallest usable first
        def score(a: dict) -> tuple:
            name = (a.get("name") or "").lower()
            good = any(name.endswith(e) for e in (".zip", ".rar", ".7z", ".tar.gz", ".exe", ".msi"))
            return (0 if good else 1, int(a.get("size") or 0))

        picked = sorted(assets, key=score)[0]
        asset_url = picked.get("browser_download_url")
        try:
            with self.ctx.client().stream("GET", asset_url, follow_redirects=True,
                                          headers=headers) as r:
                if r.status_code >= 400:
                    return DownloadOutcome(FAILED, error=f"github asset HTTP {r.status_code}")
                res = self._stream_to_file(r, name_hint=picked.get("name", ""))
            return DownloadOutcome(
                DONE, bytes_total=res.bytes_total, sha256=res.sha256, path=res.path,
                content_type=res.content_type, filename=res.filename,
                extra={"tag": release.get("tag_name"), "asset": picked.get("name")},
            )
        except Exception as exc:  # noqa: BLE001
            return DownloadOutcome(FAILED, error=f"github asset: {type(exc).__name__}: {exc}")


# ------------------------------------------------------------------ browser tier


class BrowserDownloader(BaseDownloader):
    """Last resort: let Chromium (via pydoll) load the page, handle Cloudflare /
    JS gates, and capture the actual download from the browser's download dir."""

    def fetch(self, url: str) -> DownloadOutcome:
        if not self.ctx.playwright_fetch:
            return DownloadOutcome(BLOCKED, error="no browser available for this link")
        try:
            path = self.ctx.playwright_fetch(url, self.ctx.dest_dir)
        except Exception as exc:  # noqa: BLE001
            return DownloadOutcome(FAILED, error=f"browser: {type(exc).__name__}: {exc}")
        if not path:
            return DownloadOutcome(BLOCKED, error="browser could not capture a download")
        p = Path(path)
        import hashlib

        sha = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                sha.update(chunk)
        return DownloadOutcome(
            DONE, bytes_total=p.stat().st_size, sha256=sha.hexdigest(), path=str(p),
            filename=p.name,
        )


# ------------------------------------------------------------------ yt-dlp


class YtDlpDownloader(BaseDownloader):
    """Delegate to yt-dlp: it has extractors for hundreds of file hosts."""

    def fetch(self, url: str) -> DownloadOutcome:  # type: ignore[override]
        try:
            import yt_dlp  # noqa: PLC0415
        except BaseException as exc:  # noqa: BLE001 - broken/missing install
            return DownloadOutcome(SKIPPED, error=f"yt-dlp unavailable ({type(exc).__name__})")
        if yt_dlp is None:
            return DownloadOutcome(SKIPPED, error="yt-dlp unavailable (not installed)")

        dest = Path(self.ctx.dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "outtmpl": str(dest / "{}.%(ext)s"),
            "paths": {"home": str(dest)},
            "restrictfilenames": False,
            "overwrites": False,
            "retries": max(1, int(getattr(self.ctx, "retries", 1) or 1)),
            "socket_timeout": 60,
            "noplaylist": True,
            "nocheckcertificate": True,
            "http_headers": {"User-Agent": self.ctx.user_agent or ""},
        }
        if self.ctx.max_bytes:
            opts["max_filesize"] = int(self.ctx.max_bytes)
        if self.ctx.ytdlp_cookies and Path(self.ctx.ytdlp_cookies).exists():
            opts["cookiefile"] = str(self.ctx.ytdlp_cookies)
        for extra in getattr(self.ctx, "ytdlp_extra_args", ()) or ():
            opts[extra.lstrip("-")] = True
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True) or {}
            paths = [
                Path(d["filepath"])
                for d in (info.get("requested_downloads") or [])
                if d.get("filepath")
            ]
            if not paths:
                candidate = info.get("_filename") or info.get("filepath")
                paths = [Path(candidate)] if candidate else []
            paths = [p for p in paths if p.exists()]
            if not paths:
                return DownloadOutcome(FAILED, error="yt-dlp: no file produced")
            target = paths[0]
            if self.ctx.max_bytes and target.stat().st_size > self.ctx.max_bytes:
                target.unlink(missing_ok=True)
                return DownloadOutcome(SKIPPED, error="yt-dlp: file over size cap")
            return DownloadOutcome(
                DONE,
                bytes_total=target.stat().st_size,
                sha256=self._sha256(target),
                path=str(target),
                filename=target.name,
                content_type="application/octet-stream",
                extra={"backend": "yt-dlp", "title": info.get("title")},
            )
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"
            state = DEAD if any(k in message.lower() for k in (
                "404", "not found", "removed", "deleted", "unavailable")) else FAILED
            return DownloadOutcome(state, error=f"yt-dlp: {message}")

    @staticmethod
    def _sha256(path: Path) -> str:
        import hashlib

        sha = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                sha.update(chunk)
        return sha.hexdigest()


# -------------------------------------------------------------------- gdown


class GdownDownloader(BaseDownloader):
    """Google Drive files *and* folders via gdown (the maintained Drive tool)."""

    def fetch(self, url: str) -> DownloadOutcome:  # type: ignore[override]
        try:
            import gdown  # noqa: PLC0415
        except BaseException as exc:  # noqa: BLE001
            return DownloadOutcome(SKIPPED, error=f"gdown unavailable ({type(exc).__name__})")
        if gdown is None:
            return DownloadOutcome(SKIPPED, error="gdown unavailable (not installed)")
        dest = Path(self.ctx.dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        kwargs = self._supported_kwargs(gdown)
        try:
            produced = gdown.download(
                url=url,
                output=str(dest) + "/",
                quiet=True,
                **kwargs,
            )
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"
            state = DEAD if "permission" in message.lower() or "404" in message else FAILED
            return DownloadOutcome(state, error=f"gdown: {message}")
        files = [Path(p) for p in self._files(dest)]
        if not files:
            return DownloadOutcome(FAILED, error="gdown: no file produced")
        # gdown writes the biggest artifact last; report the newest file
        target = max(files, key=lambda p: p.stat().st_mtime)
        if self.ctx.max_bytes and target.stat().st_size > self.ctx.max_bytes:
            return DownloadOutcome(SKIPPED, error="gdown: file over size cap")
        _ = produced
        return DownloadOutcome(
            DONE,
            bytes_total=target.stat().st_size,
            sha256=YtDlpDownloader._sha256(target),
            path=str(target),
            filename=target.name,
            extra={"backend": "gdown"},
        )

    def _supported_kwargs(self, gdown_mod) -> dict[str, Any]:
        """gdown's download() signature changes between versions: only pass
        arguments the installed version actually accepts."""
        import inspect

        wanted = {
            "fuzzy": True,
            "use_cookies": True,
            "retries": max(0, int(getattr(self.ctx, "retries", 0) or 0)),
            "user_agent": self.ctx.user_agent or None,
            "verify": True,
        }
        try:
            accepted = set(inspect.signature(gdown_mod.download).parameters)
        except (TypeError, ValueError):  # builtins/C functions
            return {"fuzzy": True}
        return {k: v for k, v in wanted.items() if k in accepted and v is not None}

    @staticmethod
    def _files(dest: Path) -> list[str]:
        return [str(p) for p in dest.glob("*") if p.is_file() and not p.name.endswith(".part")]


# ------------------------------------------------------------- mega.py (opt)


class MegaLibraryDownloader(BaseDownloader):
    """Optional Mega backend backed by ``mega.py`` (falls back if unusable)."""

    def fetch(self, url: str) -> DownloadOutcome:  # type: ignore[override]
        try:
            from mega import Mega  # noqa: PLC0415
        except BaseException as exc:  # noqa: BLE001 - mega.py breaks on py3.12+
            return DownloadOutcome(SKIPPED, error=f"mega.py unavailable ({type(exc).__name__})")
        if Mega is None:
            return DownloadOutcome(SKIPPED, error="mega.py unavailable (not installed)")
        dest = Path(self.ctx.dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        try:
            mega = Mega()
            m = mega.login()
            got = m.download_url(url, dest_path=str(dest))
            target = Path(got) if got else None
            if not target or not target.exists():
                return DownloadOutcome(FAILED, error="mega.py: no file produced")
            if self.ctx.max_bytes and target.stat().st_size > self.ctx.max_bytes:
                target.unlink(missing_ok=True)
                return DownloadOutcome(SKIPPED, error="mega.py: file over size cap")
            return DownloadOutcome(
                DONE,
                bytes_total=target.stat().st_size,
                sha256=YtDlpDownloader._sha256(target),
                path=str(target),
                filename=target.name,
                extra={"backend": "mega.py"},
            )
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"
            state = DEAD if "not found" in message.lower() or "-9" in message else FAILED
            return DownloadOutcome(state, error=f"mega.py: {message}")


def pick_mega_downloader(prefer_library: bool = True) -> type:
    """Prefer mega.py only when it actually imports (it does not on py3.13)."""
    if prefer_library:
        try:
            from mega import Mega  # noqa: F401,PLC0415

            return MegaLibraryDownloader
        except BaseException:  # noqa: BLE001
            return MegaDownloader
    return MegaDownloader


# ------------------------------------------------------------------------ factory

class DirectDownloader(BaseDownloader):
    """Plain HTTP(S) file, including OTLand attachments (needs a session cookie)."""

    def fetch(self, url: str) -> DownloadOutcome:  # type: ignore[override]
        outcome = super().fetch(url)
        if outcome.state == DONE and not outcome.filename:
            outcome.filename = self._name_hint(url) or outcome.filename
        return outcome

    def _name_hint(self, url: str) -> str:
        from ..util import attachment_extension, IMAGE_EXT

        if "/attachments/" in url:
            from ..util import attachment_filename

            ext = attachment_extension(url)
            if ext and ext not in IMAGE_EXT:
                return attachment_filename(url)
        return ""


_REGISTRY: dict[str, type] = {
    "mega": MegaDownloader,
    "mediafire": MediaFireDownloader,
    "github": GitHubReleaseDownloader,
    "google_drive": GdownDownloader,
    "ytdlp": YtDlpDownloader,
    "attachment": DirectDownloader,
    "direct": DirectDownloader,
}


def get_downloader(kind: str, ctx: DownloadContext | None = None):
    """Return a downloader instance; unknown kinds fall back to direct HTTP."""
    cls = _REGISTRY.get((kind or "").lower(), DirectDownloader)
    return cls(ctx)


def register(kind: str, cls: type) -> None:
    _REGISTRY[kind.lower()] = cls
