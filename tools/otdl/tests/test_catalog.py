"""TDD spec: catalog + per-entry folders + markdown indexes ("markdown of maps").

Every archived entry (thread) becomes its own self-contained folder:

    <version>/<entry-slug>/
        README.md          <- what it is, files, sizes, hashes, dead links
        assets/…           <- the files themselves
        bundle.zip         <- optional single-archive of the assets
        assets.sha256

…and the archive root gets indexes: CATALOG.md (+ catalog.json), one per
version, one per forum, all sorted newest-version-first.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from otdl.catalog import Entry, build_catalog, guess_kind
from otdl.models import Candidate, Thread


def _thread(**kw) -> Thread:
    base = dict(
        id="1001",
        url="https://otland.net/threads/8-60-my-map.1001/",
        title="[8.60] My Custom Map",
        version="8.60",
        author="Mapper",
        forum="Maps",
        forum_slug="maps.50",
    )
    base.update(kw)
    return Thread(**base)


def _file(tmp_path: Path, name: str, data: bytes = b"PK\x03\x04data") -> Path:
    p = tmp_path / "in" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_entry_keeps_description_author_thread_link_and_tags():
    t = _thread(
        author="Mapper", author_url="https://otland.net/members/mapper.1/",
        description="A custom 8.60 map with hunting areas.",
        tags=["custom", "8.60"], created_at="2020-05-07T19:19:18+0200",
    )
    d = Entry(thread=t).to_dict()
    assert d["author"] == "Mapper"
    assert d["author_url"] == "https://otland.net/members/mapper.1/"
    assert d["description"] == "A custom 8.60 map with hunting areas."
    assert d["thread_url"] == "https://otland.net/threads/8-60-my-map.1001/"
    assert d["tags"] == ["custom", "8.60"]
    assert d["created_at"] == "2020-05-07T19:19:18+0200"


def test_guess_kind_from_title_and_files():
    assert guess_kind("[8.60] My Custom Map", ["map.otbm"]) == "map"
    assert guess_kind("[10.98] Datapack for TFS", ["data.rar"]) == "datapack"
    assert guess_kind("[12.x] OTServBR-Global", ["server.zip"]) == "datapack"
    assert guess_kind("[8.6] OTClient nekiro build", ["client.zip"]) == "client"
    assert guess_kind("[7.72] Server + Source", ["src.7z"]) == "distribution"
    assert guess_kind("Random thread", ["thing.bin"]) == "other"


def test_catalog_groups_entries_and_dedupes_by_hash(tmp_path):
    t1, t2 = _thread(), _thread(id="1002", url="https://otland.net/threads/8-60-my-map.1002/",
                                title="[8.60] My Custom Map (mirror)")
    f1 = _file(tmp_path, "map.otbm", b"OTBM" * 100)
    f2 = _file(tmp_path, "mirror.otbm", b"OTBM" * 100)  # identical bytes
    entries = [
        Entry(thread=t1, files=[{"name": "map.otbm", "path": str(f1), "bytes": 400,
                                 "sha256": "h1", "source_url": "https://a/1"}]),
        Entry(thread=t2, files=[{"name": "mirror.otbm", "path": str(f2), "bytes": 400,
                                 "sha256": "h1", "source_url": "https://a/2"}]),
    ]
    cat = build_catalog(entries)
    assert cat["totals"]["entries"] == 2
    assert cat["totals"]["unique_files"] == 1
    assert len(cat["duplicates"]) == 1
    assert cat["entries"][0]["kind"] == "map"


def test_entry_folder_layout_readme_and_bundle(tmp_path):
    from otdl.catalog import write_entry_folder

    thread = _thread()
    good = _file(tmp_path, "thais.otbm")
    out = write_entry_folder(
        tmp_path / "archive", thread,
        files=[{"name": "thais.otbm", "path": str(good), "bytes": good.stat().st_size,
                "sha256": "abc123", "source_url": "https://otland.net/attachments/x.1/",
                "content_type": "application/octet-stream"}],
        failed=[{"url": "https://rapidshare.com/x", "state": "dead", "error": "HTTP 404"}],
        bundle=True,
    )
    assert (out / "README.md").exists()
    assert (out / "assets" / "thais.otbm").exists()
    assert (out / "bundle.zip").exists()
    assert (out / "assets.sha256").exists()
    readme = (out / "README.md").read_text()
    assert "[8.60] My Custom Map" in readme
    assert "thais.otbm" in readme
    assert "rapidshare.com" in readme and "dead" in readme
    with zipfile.ZipFile(out / "bundle.zip") as zf:
        assert "thais.otbm" in zf.namelist()
    # idempotent: second call must not duplicate or lose files
    out2 = write_entry_folder(
        tmp_path / "archive", thread,
        files=[{"name": "thais.otbm", "path": str(good), "bytes": good.stat().st_size,
                "sha256": "abc123", "source_url": "https://otland.net/attachments/x.1/"}],
        failed=[], bundle=True,
    )
    assert out2 == out
    assert len(list((out / "assets").iterdir())) == 1


def test_write_indexes_creates_catalog_and_group_pages(tmp_path):
    from otdl.catalog import write_indexes

    thread = _thread()
    f = _file(tmp_path, "a.otbm")
    entries = [
        Entry(thread=thread, files=[{"name": "a.otbm", "path": str(f), "bytes": f.stat().st_size,
                                     "sha256": "h", "source_url": "u"}]),
        Entry(thread=_thread(id="1003", url="https://otland.net/threads/10-98-pack.1003/",
                             title="[10.98] Big datapack", version="10.98",
                             forum="Data Packs", forum_slug="data-packs.464"), files=[]),
    ]
    index = write_indexes(tmp_path / "archive", entries)
    root = tmp_path / "archive"
    assert (root / "CATALOG.md").exists() and (root / "catalog.json").exists()
    assert (root / "versions" / "8.60" / "README.md").exists()
    assert (root / "versions" / "10.98" / "README.md").exists()
    assert (root / "forums" / "maps-50.md").exists()
    catalog_md = (root / "CATALOG.md").read_text()
    assert "My Custom Map" in catalog_md and "Big datapack" in catalog_md
    assert catalog_md.index("10.98") < catalog_md.index("8.60"), "newest version first"
    assert index["totals"]["entries"] == 2
    # every relative markdown link resolves to a real file
    for target in __import__("re").findall(r"\]\(([^)]+)\)", catalog_md):
        if target.startswith(("http", "#")):
            continue
        assert (root / target.split("#")[0]).exists(), target


def test_catalog_handles_unknown_version_and_empty_archive(tmp_path):
    from otdl.catalog import write_indexes

    assert write_indexes(tmp_path / "empty", [])["totals"]["entries"] == 0
    assert "no entries" in (tmp_path / "empty" / "CATALOG.md").read_text().lower()

    thread = _thread(id="9", url="https://otland.net/threads/x.9/", title="Mystery", version="Unknown")
    write_indexes(tmp_path / "a2", [Entry(thread=thread, files=[])])
    assert (tmp_path / "a2" / "versions" / "unknown" / "README.md").exists()
