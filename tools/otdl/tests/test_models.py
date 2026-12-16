"""TDD spec: data model + on-disk store.

These tests define the archive layout before any crawler exists.
"""
from __future__ import annotations

import json

from otdl.models import Candidate, Source, Thread, VersionInfo, parse_version


def test_parse_version_bracket_forms():
    assert parse_version("[10.98] Nightly packages of TFS").value == "10.98"
    assert parse_version("[12.x] OTServBR-Global").value == "12.x"
    assert parse_version("[8.6 - 10.98] Something").value == "8.6 - 10.98"
    assert parse_version("[1.4] TFS 1.4").value == "1.4"


def test_parse_version_fallback_without_brackets():
    assert parse_version("10.98 corrupted heaven").value == "10.98"
    assert parse_version("RealOTS 7.72").value == "7.72"


def test_parse_version_unknown_and_edge_cases():
    assert parse_version("Some server without numbers").value == "Unknown"
    # bare years and single integers must NOT be treated as client versions
    assert parse_version("Server 2024 edition").value == "Unknown"
    assert parse_version("OTServ 8").value == "Unknown"
    # bracket wins over fallback
    assert parse_version("[10.98] built on 7.72").value == "10.98"


def test_version_sort_key():
    assert VersionInfo("8.6").sort_key() == (8, 6)
    assert VersionInfo("10.98").sort_key() > VersionInfo("8.6").sort_key()
    assert VersionInfo("Unknown").sort_key() == (-1, -1)
    assert VersionInfo("8.6 - 10.98").sort_key() == (8, 6)


def test_thread_roundtrip_and_slug():
    t = Thread(
        id="270332",
        url="https://otland.net/threads/10-98-nightly-packages.270332/",
        title="[10.98] Nightly packages of The Forgotten Server (official / master)",
        author="Don Daniello",
        forum="Distributions",
        forum_slug="distributions.18",
        version="10.98",
        reply_count=12,
    )
    assert t.slug == "10-98-nightly-packages"
    assert Thread.from_dict(t.to_dict()) == t
    json.dumps(t.to_dict())


def test_candidate_classification_and_flags():
    c = Candidate(
        url="https://mega.nz/file/abc#key",
        thread_url="https://otland.net/threads/x.1/",
        host="mega.nz",
        kind="mega",
    )
    assert c.state == "pending"
    c.mark("done", bytes_total=1234, sha256="ab" * 32, path="x/y.rar")
    assert c.state == "done"
    assert c.finished_at is not None
    assert Candidate.from_dict(c.to_dict()).sha256 == "ab" * 32


def test_source_from_dict_defaults():
    s = Source.from_dict({"url": "https://otland.net/forums/distributions.18/"})
    assert s.max_pages is None
    assert s.label == "distributions.18"
