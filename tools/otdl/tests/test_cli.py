"""TDD spec: CLI surface (cookie parsing, flags, exit codes)."""
from __future__ import annotations

import json
from pathlib import Path

from otdl.cli import build_parser, parse_cookies


def test_parse_cookies_from_pairs_and_netscape_file(tmp_path):
    assert parse_cookies(["xf_session=abc", "xf_user=42"], None, "otland.net") == {
        "xf_session": "abc", "xf_user": "42"
    }
    netscape = tmp_path / "cookies.txt"
    netscape.write_text(
        "# Netscape HTTP Cookie File\n"
        ".otland.net\tTRUE\t/\tTRUE\t0\txf_session\tabc123\n"
    )
    assert parse_cookies(None, str(netscape), "otland.net") == {"xf_session": "abc123"}


def test_parse_cookies_from_devtools_json(tmp_path):
    dev = tmp_path / "cookies.json"
    dev.write_text(json.dumps([{"name": "xf_user", "value": "4242"}]))
    assert parse_cookies(None, str(dev), "otland.net") == {"xf_user": "4242"}


def test_parser_defaults_are_sane():
    args = build_parser().parse_args(["https://otland.net/forums/distributions.18/"])
    assert args.workers == 6
    assert args.out == "archive"
    assert args.dry_run is False
    assert args.max_pages is None


def test_list_only_and_verify_commands(tmp_path, capsys):
    from otdl.archive import Archive
    from otdl.cli import main
    from otdl.models import Thread

    Archive(tmp_path).rebuild_index()
    assert main(["--out", str(tmp_path), "--list-only"]) == 0
    assert "threads" in capsys.readouterr().out
    assert main(["--out", str(tmp_path), "--verify"]) == 0
    assert main(["--out", str(tmp_path), "--rebuild-index"]) == 0


def test_no_sources_exits_with_usage_error():
    from otdl.cli import main

    assert main([]) == 2
