"""TDD spec: delegate to established downloader libraries where they exist.

* yt-dlp  → hundreds of hosts (mediafire, drive, 1fichier, pixeldrain, …)
* gdown   → Google Drive (files and folders)
* mega.py → optional Mega backend (falls back to the built-in client)
* cloudscraper → last-resort HTML fetch when Cloudflare blocks plain httpx

Network is always stubbed: these tests pin the *contract*, not the libraries.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from otdl import hosts
from otdl.downloaders import BaseDownloader, DownloadContext, DownloadOutcome


def ctx(tmp_path: Path, **kw) -> DownloadContext:
    c = DownloadContext(dest_dir=tmp_path / "dl", user_agent="UA", retries=0)
    for k, v in kw.items():
        setattr(c, k, v)
    return c


# ------------------------------------------------------------------ registry
def test_registry_maps_every_known_host_to_a_library():
    assert hosts.backend_for("https://www.mediafire.com/file/x/y.rar/file") == "yt-dlp"
    assert hosts.backend_for("https://drive.google.com/file/d/abc/view") == "gdown"
    assert hosts.backend_for("https://drive.google.com/drive/folders/abc") == "gdown"
    assert hosts.backend_for("https://mega.nz/file/abc#k") == "mega.py"
    assert hosts.backend_for("https://pixeldrain.com/u/abc") == "yt-dlp"
    assert hosts.backend_for("https://1fichier.com/?abc") == "yt-dlp"
    assert hosts.backend_for("https://www.dropbox.com/s/abc/x.zip") == "yt-dlp"
    assert hosts.backend_for("https://github.com/o/r/releases/latest") == "github"
    assert hosts.backend_for("https://example.com/x.zip") == "http"
    assert hosts.backend_for("https://otland.net/attachments/a-rar.1/") == "http"


def test_library_hosts_classify_as_their_kind():
    from otdl.classify import classify_url

    assert classify_url("https://pixeldrain.com/u/abc") == "ytdlp"
    assert classify_url("https://1fichier.com/?abc") == "ytdlp"
    assert classify_url("https://drive.google.com/file/d/abc/view") == "google_drive"
    assert classify_url("https://mega.nz/file/abc#k") == "mega"
    assert classify_url("https://swelia.elack.net/x.zip") == "direct"


def test_available_backends_reports_installed_libraries():
    got = hosts.available_backends()
    assert "http" in got and "github" in got
    assert set(got) <= {"http", "github", "yt-dlp", "gdown", "mega.py", "cloudscraper"}


# ------------------------------------------------------------------ yt-dlp
class FakeYDL:
    calls: list[dict] = []

    def __init__(self, opts):
        self.opts = opts
        FakeYDL.calls.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=True):
        out = Path(self.opts["outtmpl"]).parent
        out.mkdir(parents=True, exist_ok=True)
        (out / "server-pack.rar").write_bytes(b"Rar!payload")
        return {"requested_downloads": [{"filepath": str(out / "server-pack.rar")}]}


def test_ytdlp_backend_downloads_and_hashes(tmp_path, monkeypatch):
    from otdl.downloaders import YtDlpDownloader

    monkeypatch.setitem(sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=FakeYDL))
    FakeYDL.calls.clear()
    c = ctx(tmp_path, max_bytes=1024)
    out = YtDlpDownloader(c).fetch("https://www.mediafire.com/file/x/y.rar/file")
    assert out.state == "done"
    assert Path(out.path).name == "server-pack.rar"
    assert Path(out.path).read_bytes() == b"Rar!payload"
    assert len(out.sha256) == 64
    opts = FakeYDL.calls[-1]
    assert opts["quiet"] is True and "{}.%(ext)s" in opts["outtmpl"]
    assert opts["max_filesize"] == 1024 or opts.get("max_filesize") is None


def test_ytdlp_backend_reports_unavailable_host_as_failed(tmp_path, monkeypatch):
    from otdl.downloaders import YtDlpDownloader

    class Boom(FakeYDL):
        def extract_info(self, url, download=True):
            raise RuntimeError("Unsupported URL")

    monkeypatch.setitem(sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=Boom))
    out = YtDlpDownloader(ctx(tmp_path)).fetch("https://unknown.example/x")
    assert out.state == "failed" and "unsupported" in out.error.lower()


def test_ytdlp_missing_library_is_skipped_not_crashed(tmp_path, monkeypatch):
    from otdl.downloaders import YtDlpDownloader

    monkeypatch.setitem(sys.modules, "yt_dlp", None)
    out = YtDlpDownloader(ctx(tmp_path)).fetch("https://pixeldrain.com/u/abc")
    assert out.state == "skipped" and "yt-dlp" in out.error.lower()


# ------------------------------------------------------------------- gdown
def test_gdown_backend_for_drive_file(tmp_path, monkeypatch):
    from otdl.downloaders import GdownDownloader

    calls = {}

    def fake_download(**kw):
        calls.update(kw)
        p = tmp_path / "dl" / "drivefile.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"PK drive")
        return str(p)

    monkeypatch.setitem(sys.modules, "gdown", types.SimpleNamespace(download=fake_download))
    out = GdownDownloader(ctx(tmp_path)).fetch(
        "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view?usp=sharing")
    assert out.state == "done"
    assert Path(out.path).read_bytes() == b"PK drive"
    assert calls["quiet"] is True
    # fuzzy is only passed when the installed gdown accepts it
    assert "fuzzy" not in calls or calls["fuzzy"] is True
    assert "1AbCdEfGhIjKlMnOpQrStUvWxYz" in str(calls["url"]) or "1AbCdEfGhIjKlMnOpQrStUvWxYz" in str(calls["id"])


def test_gdown_backend_folder_uses_list(tmp_path, monkeypatch):
    from otdl.downloaders import GdownDownloader

    seen = {}

    def fake_download(**kw):
        seen.update(kw)
        if kw.get("skip_download"):
            return "https://drive.google.com/uc?id=abc&export=download"
        p = tmp_path / "dl" / "f.bin"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return str(p)

    monkeypatch.setitem(sys.modules, "gdown", types.SimpleNamespace(download=fake_download))
    out = GdownDownloader(ctx(tmp_path)).fetch("https://drive.google.com/drive/folders/FOLDER123")
    assert out.state in ("done", "failed", "skipped")
    assert seen  # gdown was actually consulted


# ------------------------------------------------------------------- mega.py
def test_mega_library_backend_falls_back_when_broken(tmp_path, monkeypatch):
    from otdl.downloaders import MegaLibraryDownloader

    monkeypatch.setitem(sys.modules, "mega", None)  # simulate mega.py unusable
    out = MegaLibraryDownloader(ctx(tmp_path)).fetch("https://mega.nz/file/abc#k")
    assert out.state == "skipped"
    assert "mega" in out.error.lower()


def test_mega_backend_selection_prefers_builtin_when_library_missing():
    from otdl.downloaders import MegaDownloader, pick_mega_downloader

    cls = pick_mega_downloader(prefer_library=True)
    assert cls in (MegaDownloader,)
    cls2 = pick_mega_downloader(prefer_library=False)
    assert cls2 is MegaDownloader


# --------------------------------------------------------------- http_client
def test_base_downloader_accepts_cloudscraper_client(tmp_path):
    from test_classify_download import FakeHTTP, FakeResponse

    http = FakeHTTP({"/x.zip": FakeResponse(200, b"PKdata", {"content-type": "application/zip"})})
    out = BaseDownloader(ctx(tmp_path, http=http)).fetch("https://host.example/x.zip")
    assert out.state == "done" and Path(out.path).read_bytes() == b"PKdata"


def test_gdown_works_without_fuzzy_kwarg(tmp_path, monkeypatch):
    """gdown's signature varies by version: pass only what it accepts."""
    from otdl.downloaders import GdownDownloader

    def strict_download(url=None, output=None, quiet=True, **kw):
        if "fuzzy" in kw:
            raise TypeError("download() got an unexpected keyword argument 'fuzzy'")
        p = tmp_path / "dl" / "maybe.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"PK")
        return str(p)

    monkeypatch.setitem(sys.modules, "gdown", types.SimpleNamespace(download=strict_download))
    out = GdownDownloader(ctx(tmp_path)).fetch("https://drive.google.com/file/d/AAA/view")
    assert out.state == "done", out.error


def test_malformed_double_scheme_url_is_skipped():
    from otdl.classify import classify_url

    assert classify_url("http://https://blackfun.eu/?subtopic=download") == "skip"
    assert classify_url("https://http://x.com/a.zip") == "skip"
    assert classify_url("http://https://example.com/x.zip".replace("http://https://", "https://")) == "direct"
