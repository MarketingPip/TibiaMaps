"""TDD spec: XenForo parsing, mirroring the JS snippets we were given.

Fixtures are real OTLand pages captured on 2026-11-07.
"""
from __future__ import annotations

from pathlib import Path

from otdl.forum import (
    is_cloudflare_challenge,
    needs_login,
    parse_forum_page,
    parse_thread_page,
    pagination_links,
    unwrap_proxy_link,
)

FIX = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8", errors="replace")


def test_parse_forum_page_matches_js_snippet():
    threads = parse_forum_page(read("forum_page1.html"), "https://otland.net")
    assert len(threads) >= 20
    first = threads[0]
    assert first.title.startswith("[10.98] Nightly packages")
    assert first.url == (
        "https://otland.net/threads/"
        "10-98-nightly-packages-of-the-forgotten-server-official-master.270332/"
    )
    assert first.author == "Don Daniello"
    assert first.author_url.endswith("/members/don-daniello.7563/")
    ids = [t.id for t in threads]
    assert "270332" in ids
    assert all(t.id.isdigit() for t in threads)
    assert all(t.version for t in threads)


def test_parse_forum_page_skips_redirect_stubs_and_duplicates():
    html = """
    <div class="structItemContainer-group js-threadList">
      <div class="structItem structItem--thread" data-author="A">
        <div class="structItem-title"><a href="/threads/good-thread.42/">[8.6] Good</a></div>
      </div>
      <div class="structItem structItem--thread" data-author="A">
        <div class="structItem-title"><a href="/threads/good-thread.42/">[8.6] Good dup</a></div>
      </div>
    </div>"""
    threads = parse_forum_page(html, "https://otland.net")
    assert len(threads) == 1
    assert threads[0].id == "42"


def test_pagination_links_and_last_page():
    html = read("forum_page1.html")
    pages = pagination_links(html, "https://otland.net/forums/distributions.18/")
    assert "https://otland.net/forums/distributions.18/page-8" in pages
    numbered = [p for p in pages if "/page-" in p]
    assert max(numbered, key=lambda u: int(u.rsplit("page-", 1)[1])).endswith("page-8")


def test_parse_thread_page_extracts_description_author_tags_and_date():
    info = parse_thread_page(read("thread_otservbr.html"), "https://otland.net")
    assert info.author, "poster/author name must be captured"
    assert info.author_url, "author profile link must be captured"
    assert info.description, "opening post must be captured as the description"
    assert len(info.description) > 50
    assert info.description_html, "opening post HTML must be kept for the site"
    assert info.created_at, "thread start date must be captured"
    assert isinstance(info.tags, list)  # this fixture thread is untagged


def test_parse_thread_page_extracts_tags_when_present():
    html = """
    <html><body>
    <h1 class="p-title-value"><span>[7.4] Real Map</span></h1>
    <div class="p-description">
      <a class="username" href="/members/222222.884/">222222</a>
      <time datetime="2020-05-07T19:19:18+0200">May 7, 2020</time>
      <dl class="tagList"><dd><span class="js-tagList">
        <a class="tagItem" href="/tags/74/">7.4</a>
        <a class="tagItem" href="/tags/real-map/">real map</a>
      </span></dd></dl>
    </div>
    <div class="message-content js-messageContent"><div class="bbWrapper">An authentic 7.4 map.</div></div>
    </body></html>"""
    info = parse_thread_page(html, "https://otland.net")
    assert info.tags == ["7.4", "real map"]
    assert info.description == "An authentic 7.4 map."
    assert info.author == "222222"


def test_parse_thread_page_extracts_version_author_and_links():
    info = parse_thread_page(read("thread_otservbr.html"), "https://otland.net")
    assert info.title.startswith("[12.x] OTServBR-Global")
    assert info.version == "12.x"
    assert info.author
    assert info.forum_slug
    assert info.forum
    assert info.posts >= 1
    urls = [c.url for c in info.candidates]
    assert "https://github.com/opentibiabr/otservbr-global/releases/latest" in urls
    assert any("attachments/canary-global-windows-x64-full-rar" in u for u in urls)
    # github issue trackers / discords are not downloads
    assert not any("discord.gg" in u for u in urls)


def test_screenshot_attachments_are_skipped_but_archives_are_kept():
    from otdl.classify import classify_url

    assert classify_url("https://otland.net/attachments/1588476434512-png.45115/") == "skip"
    assert classify_url("https://otland.net/attachments/1791562273880-webp.104332/") == "skip"
    assert classify_url("https://otland.net/attachments/bronsonserver86-rar.95496/") == "attachment"
    assert classify_url("https://otland.net/attachments/canary-global-windows-x64-full-rar.67608/") == "attachment"


def test_attachment_filename_recovery():
    from otdl.util import attachment_filename

    assert attachment_filename(
        "https://otland.net/attachments/bronsonserver86-rar.95496/") == "bronsonserver86-rar.rar"
    assert attachment_filename(
        "https://otland.net/attachments/html-rar.95495/") == "html-rar.rar"


def test_parse_thread_page_handles_appveyor_artifact_links():
    info = parse_thread_page(read("thread_nightly.html"), "https://otland.net")
    appveyor = [c for c in info.candidates if "appveyor" in c.host]
    assert appveyor, "expected appveyor artifact links"
    assert all(c.kind == "direct" for c in appveyor)


def test_parse_thread_page_of_pure_chat_thread_has_no_candidates():
    html = """
    <html><body>
    <h1 class="p-title-value"><span>[8.6] Just a chat thread</span></h1>
    <article class="message-body"><div class="bbWrapper">hello world</div></article>
    </body></html>"""
    info = parse_thread_page(html, "https://otland.net")
    assert info.title == "[8.6] Just a chat thread"
    assert info.candidates == []


def test_parse_legacy_thread_with_dead_hosts_and_old_mega_links():
    info = parse_thread_page(read("thread_legacy_dead.html"), "https://otland.net")
    assert info.version == "7.60"
    kinds = {c.host: c.kind for c in info.candidates}
    assert kinds.get("rapidshare.com") == "direct"
    assert kinds.get("hostuje.net") == "direct"
    mega = [c for c in info.candidates if c.kind == "mega"]
    assert mega and mega[0].url.startswith("https://mega.co.nz/#!")


def test_unwrap_proxy_link():
    href = "/proxy.php?link=https%3A%2F%2Fgithub.com%2Fotland%2Fforgottenserver&hash=e33d"
    assert unwrap_proxy_link(href) == "https://github.com/otland/forgottenserver"
    plain = "https://otland.net/threads/x.1/"
    assert unwrap_proxy_link(plain) == plain


def test_is_cloudflare_challenge_detects_markers():
    assert is_cloudflare_challenge(
        "<html><head><title>Just a moment...</title></head>"
        "<body><script>window._cf_chl_opt = {}</script></body></html>",
        status=403,
    )
    assert is_cloudflare_challenge(
        "<title>Attention Required! | Cloudflare</title>", status=403
    )
    assert not is_cloudflare_challenge(read("forum_page1.html"), status=200)


def test_needs_login_detects_guest_block():
    guest = (
        "<html><body><div class='blockMessage'>You must be logged in to view "
        "the full content. Log in or Sign up now.</div></body></html>"
    )
    assert needs_login(guest)
    assert not needs_login(read("forum_page1.html"))
