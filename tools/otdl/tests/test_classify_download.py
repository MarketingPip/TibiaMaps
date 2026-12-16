"""TDD spec: link classification + per-host downloaders (all network mocked)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from otdl import downloaders
from otdl.classify import classify_url
from otdl.downloaders import (BaseDownloader, DownloadContext, DirectDownloader,
                             DownloadOutcome, GitHubReleaseDownloader, MediaFireDownloader,
                             MegaDownloader, get_downloader)
from otdl.models import Candidate

FIX = Path(__file__).parent / "fixtures"


def test_classify_mega_links_all_shapes():
    for url in [
        "https://mega.nz/file/abc123#key",
        "https://mega.nz/#!1okUTa6T!bYb0u5cT",
        "https://mega.co.nz/#!QtQ0SQ6J!5Uyg",
        "https://mega.nz/folder/xyz#k",
    ]:
        kind = classify_url(url)
        assert kind == "mega", url


def test_classify_direct_file_hosts():
    assert classify_url("https://ci.appveyor.com/api/projects/o/t/artifacts/t.zip?branch=master") == "direct"
    assert classify_url("https://nightlies.otland.net/tfs-win-x64.zip") == "direct"
    assert classify_url("https://otland.net/attachments/canary-global.67608/") == "attachment"
    assert classify_url("https://example.com/files/server.rar") == "direct"


def test_classify_mediafire_and_github():
    assert classify_url("https://www.mediafire.com/file/abc/server.rar/file") == "mediafire"
    assert classify_url("https://www.mediafire.com/folder/bzt6skb6b2qg1/files") == "mediafire"
    assert classify_url("https://github.com/opentibiabr/otservbr-global/releases/latest") == "github"
    assert classify_url("https://github.com/opentibiabr/canary") == "github"


def test_classify_rejects_noise():
    assert classify_url("https://discord.gg/3NxYnyV") == "skip"
    assert classify_url("https://www.virustotal.com/gui/search/1198") == "skip"
    assert classify_url("https://i.imgur.com/abc.png") == "skip"
    assert classify_url("https://otland.net/members/don-daniello.7563/") == "skip"
    assert classify_url("https://majestyotbr.gitbook.io/opentibiabr") == "skip"
    assert classify_url("https://github.com/opentibiabr/canary/issues") == "skip"
    assert classify_url("mailto:someone@example.com") == "skip"
    assert classify_url("#") == "skip"


def test_classify_unknown_host_is_candidate_direct():
    assert classify_url("https://swelia.elack.net/downloads/x.zip") == "direct"
    assert classify_url("https://www.badongo.com/file/1234") == "direct"


def test_get_downloader_returns_specialised_classes():
    assert isinstance(get_downloader("mega"), MegaDownloader)
    assert isinstance(get_downloader("mediafire"), MediaFireDownloader)
    assert isinstance(get_downloader("github"), GitHubReleaseDownloader)
    assert isinstance(get_downloader("direct"), DirectDownloader)
    assert isinstance(get_downloader("attachment"), DirectDownloader)
    assert isinstance(get_downloader("nonsense"), DirectDownloader)


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None, url="https://x/y"):
        self.status_code = status
        self.content = body
        self.headers = headers or {"content-type": "application/octet-stream"}
        self.url = url

    def iter_bytes(self, chunk_size=65536):
        for i in range(0, len(self.content), chunk_size):
            yield self.content[i:i + chunk_size]

    @property
    def text(self):
        return self.content.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.content.decode("utf-8"))

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeHTTP:
    """Records requests and replays canned responses keyed by URL substring."""

    def __init__(self, routes: dict[str, FakeResponse] | None = None):
        self.routes = routes or {}
        self.calls: list[tuple[str, str]] = []

    def _match(self, url: str) -> FakeResponse:
        for needle, resp in self.routes.items():
            if needle in url:
                return resp
        return FakeResponse(404, b"not found")

    def _stream_ctx(self, url):
        class Ctx:
            def __enter__(self_inner):
                return self_inner.resp

            def __exit__(self_inner, *a):
                return False

            def raise_for_status(self_inner):
                r = self_inner.resp
                if r.status_code >= 400:
                    raise RuntimeError(f"HTTP {r.status_code}")

            def close(self_inner):
                pass

            def iter_bytes(self_inner, chunk_size=65536):
                yield from self_inner.resp.iter_bytes(chunk_size)

            @property
            def headers(self_inner):
                return self_inner.resp.headers

            @property
            def url(self_inner):
                return self_inner.resp.url

        Ctx.resp = self._match(url)
        return Ctx()

    def request(self, method, url, **kw):
        self.calls.append((method.upper(), url))
        return self._match(url)

    def get(self, url, **kw):
        self.calls.append(("GET", url))
        return self._match(url)

    def stream(self, method, url, **kw):  # httpx-compatible entry point
        return self._stream_ctx(url)

    def post(self, url, **kw):
        self.calls.append(("POST", url))
        return self._match(url)


def ctx(tmp_path: Path, http) -> DownloadContext:
    return DownloadContext(
        dest_dir=tmp_path / "dl",
        http=http,
        user_agent="UA/1.0",
        max_bytes=10 * 1024 * 1024,
        timeout=5.0,
        cookies={"xf_session": "abc"},
    )


def test_direct_downloader_streams_to_disk_with_hash(tmp_path):
    payload = b"PK\x03\x04" + b"x" * 5000
    http = FakeHTTP({
        "/artifacts/t.zip": FakeResponse(
            200, payload,
            {"content-type": "application/zip",
             "content-disposition": 'attachment; filename="server-pack.zip"'},
        )
    })
    d = DirectDownloader(ctx(tmp_path, http))
    outcome = d.fetch("https://ci.appveyor.com/api/projects/o/t/artifacts/t.zip?branch=master")
    assert outcome.state == "done"
    assert outcome.bytes_total == len(payload)
    p = Path(outcome.path)
    assert p.exists() and p.read_bytes() == payload
    assert p.name == "server-pack.zip"
    assert len(outcome.sha256) == 64
    assert outcome.content_type == "application/zip"


def test_direct_downloader_404_is_marked_dead(tmp_path):
    http = FakeHTTP({})
    d = DirectDownloader(ctx(tmp_path, http))
    outcome = d.fetch("https://dead-host.example/x.zip")
    assert outcome.state == "dead"
    assert "404" in outcome.error


def test_direct_downloader_html_landing_page_is_blocked(tmp_path):
    http = FakeHTTP({
        "/download": FakeResponse(200, b"<html>click here</html>", {"content-type": "text/html"})
    })
    outcome = DirectDownloader(ctx(tmp_path, http)).fetch("https://host.example/download")
    assert outcome.state == "blocked"
    assert "html" in outcome.error.lower()


def test_direct_downloader_respects_size_cap(tmp_path):
    http = FakeHTTP({"/big.zip": FakeResponse(200, b"y" * 4096, {"content-type": "application/zip"})})
    c = ctx(tmp_path, http)
    c.max_bytes = 1024
    outcome = DirectDownloader(c).fetch("https://host.example/big.zip")
    assert outcome.state == "failed"
    assert "size" in outcome.error.lower()
    # partial file must not be left behind
    assert not list((tmp_path / "dl").glob("*.part"))


def test_attachment_without_login_is_flagged_needs_login(tmp_path):
    http = FakeHTTP({
        "/attachments/": FakeResponse(403, b"<html>You must be logged in to download</html>",
                                      {"content-type": "text/html"})
    })
    outcome = DirectDownloader(ctx(tmp_path, http)).fetch(
        "https://otland.net/attachments/canary-global.67608/"
    )
    assert outcome.state == "needs_login"


def test_mega_folder_url_is_reported_not_downloaded(tmp_path):
    http = FakeHTTP({})
    outcome = MegaDownloader(ctx(tmp_path, http)).fetch("https://mega.nz/folder/xyz#k")
    assert outcome.state == "skipped"  # folders need manual expansion, not a failure
    assert "folder" in outcome.error.lower()


def test_mediafire_scraper_link_is_used(tmp_path):
    html = (b'<html><body><a class="inputpops" href="https://download2398.mediafire.com/'
            b'abc/server.rar">Download</a></body></html>')
    http = FakeHTTP({
        "mediafire.com/file/": FakeResponse(200, html, {"content-type": "text/html"}),
        "download2398.mediafire.com": FakeResponse(
            200, b"Rar!" + b"z" * 100, {"content-type": "application/octet-stream"})
    })
    outcome = MediaFireDownloader(ctx(tmp_path, http)).fetch(
        "https://www.mediafire.com/file/abc/server.rar/file")
    assert outcome.state == "done"
    assert Path(outcome.path).read_bytes().startswith(b"Rar!")


def test_mediafire_dead_link(tmp_path):
    http = FakeHTTP({
        "mediafire.com/file/": FakeResponse(
            200, b"<html>File Removed for Violation</html>", {"content-type": "text/html"})
    })
    outcome = MediaFireDownloader(ctx(tmp_path, http)).fetch(
        "https://www.mediafire.com/file/gone/x.rar/file")
    assert outcome.state == "dead"


def test_github_release_downloads_newest_asset(tmp_path):
    release = {
        "tag_name": "v4.0",
        "assets": [
            {"name": "tfs-win64.zip", "browser_download_url": "https://github.com/o/r/releases/download/v4.0/tfs-win64.zip",
             "size": 10},
        ],
    }
    http = FakeHTTP({
        "api.github.com/repos/o/r/releases/latest": FakeResponse(
            200, json.dumps(release).encode(), {"content-type": "application/json"}),
        "releases/download/v4.0/tfs-win64.zip": FakeResponse(
            200, b"PK" + b"a" * 64, {"content-type": "application/zip"}),
    })
    outcome = GitHubReleaseDownloader(ctx(tmp_path, http)).fetch(
        "https://github.com/o/r/releases/latest")
    assert outcome.state == "done"
    assert Path(outcome.path).name == "tfs-win64.zip"
    # api call happened for the right repo
    assert any("api.github.com/repos/o/r/releases" in u for _, u in http.calls)


def test_github_repo_without_assets_is_skipped(tmp_path):
    http = FakeHTTP({
        "api.github.com/repos/o/r/releases/latest": FakeResponse(404, b'{"message":"Not Found"}',
                                                                 {"content-type": "application/json"}),
    })
    outcome = GitHubReleaseDownloader(ctx(tmp_path, http)).fetch("https://github.com/o/r")
    assert outcome.state == "skipped"
    assert "no release" in outcome.error.lower()


def test_download_outcome_is_serialisable():
    o = DownloadOutcome("done", bytes_total=5, sha256="a" * 64, path="/tmp/x", content_type="x/y")
    assert json.loads(json.dumps(o.to_dict()))["state"] == "done"


def test_sanitize_filename_strips_unsafe_chars():
    from otdl.util import safe_filename

    assert safe_filename('../../etc/passwd') == "passwd"
    assert safe_filename("weird:name*?.zip") == "weird_name_.zip"
    assert safe_filename("") == "download"
    long = safe_filename("a" * 300 + ".zip")
    assert len(long) <= 150 and long.endswith(".zip")


# --------------------------------------------------------------------- mega crypto
def test_mega_key_derivation_folds_key_halves():
    """MEGA: aes_key = k ^ n, nonce_hi = n[:8] (k/n are the two 16-byte halves)."""
    import base64

    from otdl.downloaders import MegaDownloader

    k = bytes(range(16))
    n = bytes(range(16, 32))
    key_b64 = base64.urlsafe_b64encode(k + n).decode().rstrip("=")
    aes_key, nonce_hi = MegaDownloader._keys(key_b64)
    assert aes_key == bytes(a ^ b for a, b in zip(k, n))
    assert nonce_hi == n[:8]


def test_mega_aes_ctr_matches_reference_implementation():
    """Counter block layout must be nonce[:8] || counter (16 bytes total)."""
    import base64
    import hashlib
    import struct

    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    from otdl.downloaders import MegaDownloader

    key = bytes.fromhex("00112233445566778899aabbccddeeff")
    nonce_hi = b"\x11" * 8
    ciphertext = b"\x00" * 32
    got = MegaDownloader._aes_ctr(ciphertext, key, nonce_hi, 2)
    iv = nonce_hi + struct.pack(">Q", 2)
    ref = Cipher(algorithms.AES(key), modes.CTR(iv)).decryptor().update(ciphertext)
    assert got == ref
    assert len(got) == 32
    assert hashlib.sha256(got).hexdigest() != hashlib.sha256(ciphertext).hexdigest()


def test_mega_attributes_decrypt_to_filename():
    import base64
    import json as _json
    import struct

    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    from otdl.downloaders import MegaDownloader

    k = bytes(range(16))
    n = bytes(range(100, 116))
    key_b64 = base64.urlsafe_b64encode(k + n).decode().rstrip("=")
    aes_key = bytes(a ^ b for a, b in zip(k, n))
    plain = b"MEGA" + _json.dumps({"n": "Server Pack 10.98.rar"}).encode()
    enc = Cipher(algorithms.AES(aes_key), modes.CTR(n[:8] + struct.pack(">Q", 0))).encryptor()
    at_b64 = base64.urlsafe_b64encode(enc.update(plain) + enc.finalize()).decode().rstrip("=")
    assert MegaDownloader._decrypt_attrs(at_b64, key_b64) == "Server Pack 10.98.rar"


def test_mega_error_codes_map_to_dead(tmp_path):
    from otdl.downloaders import MegaDownloader

    class ApiDown(FakeHTTP):
        def request(self, method, url, **kw):
            self.calls.append((method, url))

            class R:
                status_code = 200

                @staticmethod
                def json():
                    return [-9]

            return R()

    outcome = MegaDownloader(ctx(tmp_path, ApiDown({}))).fetch(
        "https://mega.nz/file/abcDEF12#0123456789abcdefghijklmnopqrstuv")
    assert outcome.state == "dead"
    assert "-9" in outcome.error or "removed" in outcome.error


def test_mega_legacy_hash_bang_link_is_parsed(tmp_path):
    from otdl.downloaders import MegaDownloader

    parser = MegaDownloader(ctx(tmp_path, FakeHTTP({})))
    assert parser._parse(
        "https://mega.co.nz/#!QtQ0SQ6J!5UygYGF2xfUBNn13ww6ilWdIJEEG6n24O81iEyEbRdU"
    ) == ("QtQ0SQ6J", "5UygYGF2xfUBNn13ww6ilWdIJEEG6n24O81iEyEbRdU")
    assert parser._parse(
        "https://mega.nz/file/1okUTa6T#bYb0u5cT_A1AndiB-9KcVbqYmW_PPl5QrE1t50cYmk8"
    ) == ("1okUTa6T", "bYb0u5cT_A1AndiB-9KcVbqYmW_PPl5QrE1t50cYmk8")
    assert parser._parse("https://mega.nz/folder/abc#key") is None


def test_mega_full_download_roundtrip_with_mocked_api(tmp_path):
    """End-to-end: metadata → URL → encrypted chunks → decrypted file on disk."""
    import base64
    import json as _json
    import struct

    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    from otdl.downloaders import MegaDownloader

    k = bytes(range(16))
    n = bytes(range(100, 116))
    key_b64 = base64.urlsafe_b64encode(k + n).decode().rstrip("=")
    aes_key = bytes(a ^ b for a, b in zip(k, n))

    payload = b"PK\x03\x04" + b"TFS 10.98 datapack" * 40  # 800-ish bytes
    enc = Cipher(algorithms.AES(aes_key), modes.CTR(n[:8] + struct.pack(">Q", 0))).encryptor()
    enc_chunks = []
    for i in range(0, len(payload), 128):  # 128-byte chunks simulate MEGA offsets
        block = payload[i:i + 128]
        counter = i // 16
        enc2 = Cipher(algorithms.AES(aes_key), modes.CTR(n[:8] + struct.pack(">Q", counter))).encryptor()
        enc_chunks.append(base64.urlsafe_b64encode(enc2.update(block) + enc2.finalize()).decode().rstrip("="))

    attrs_plain = b"MEGA" + _json.dumps({"n": "server-10.98.rar"}).encode()
    at = base64.urlsafe_b64encode(
        Cipher(algorithms.AES(aes_key), modes.CTR(n[:8] + struct.pack(">Q", 0)))
        .encryptor().update(attrs_plain)
    ).decode().rstrip("=")

    class MegaApi(FakeHTTP):
        def request(self, method, url, **kw):
            body = (kw.get("json") or [{}])[0]
            if body.get("a") == "g" and body.get("g") == 1:
                data = enc_chunks[int(body["p"]) // 128]
            elif body.get("ad"):
                data = "https://dl.example/enc"
            elif body.get("p"):
                data = {"s": len(payload), "at": at}
            else:
                data = -2

            class R:
                status_code = 200

            R.json = lambda self=None, _d=data: [_d]
            return R()

    out = MegaDownloader(ctx(tmp_path, MegaApi({}))).fetch(
        "https://mega.nz/file/abcDEF12#" + key_b64)
    assert out.state == "done", out.error
    assert out.filename == "server-10.98.rar"
    assert Path(out.path).read_bytes() == payload
    assert out.bytes_total == len(payload)
    assert len(out.sha256) == 64
