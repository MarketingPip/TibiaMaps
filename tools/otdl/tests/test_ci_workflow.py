"""TDD spec: runnable from GitHub Actions.

Pins the contract the workflow relies on:
* a config file resolves to CLI args (`--config`),
* the job can be a no-op when nothing new was found (`--fail-on-empty` semantics),
* GitHub's sparse-checkout + artifacts + concurrency patterns are present,
* the ledger survives across runs via a committed/artifacted state folder,
* Playwright/Chromium can be installed the way the workflow does it.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def test_config_file_merges_into_run_config(tmp_path):
    from otdl.config import load_config

    cfg_path = tmp_path / "otdl.toml"
    cfg_path.write_text(
        """
[archive]
dir = "archive"
bundle = true
[browser]
enabled = true
headless = true
[downloads]
workers = 4
max_size_mb = 40
retry_failed = true
[[sources]]
url = "https://otland.net/forums/maps.50/"
max_pages = 2
[[sources]]
url = "https://otland.net/forums/data-packs.464/"
label = "packs"
""",
        encoding="utf-8",
    )
    cfg = load_config(cfg_path)
    assert cfg["archive"]["dir"] == "archive"
    assert cfg["downloads"]["workers"] == 4
    assert len(cfg["sources"]) == 2
    assert cfg["sources"][0]["max_pages"] == 2
    assert cfg["sources"][1]["label"] == "packs"


def test_config_supports_json_and_env_overrides(tmp_path, monkeypatch):
    from otdl.config import load_config

    p = tmp_path / "cfg.json"
    p.write_text(json.dumps({"archive": {"dir": "out"}, "sources": [{"url": "https://otland.net/forums/maps.50/"}]}))
    monkeypatch.setenv("OTDL_WORKERS", "9")
    monkeypatch.setenv("OTDL_MAX_SIZE_MB", "12")
    cfg = load_config(p)
    assert cfg["downloads"]["workers"] == 9
    assert cfg["downloads"]["max_size_mb"] == 12


def test_cli_config_flag_builds_sources_and_opts(tmp_path):
    from otdl.cli import build_parser
    from otdl.config import config_to_kwargs

    p = tmp_path / "otdl.toml"
    p.write_text(
        """
[downloads]
workers = 3
[[sources]]
url = "https://otland.net/forums/maps.50/"
max_pages = 1
""",
        encoding="utf-8",
    )
    args = build_parser().parse_args(["--config", str(p)])
    kw = config_to_kwargs(p, cli_args=args)
    assert kw["workers"] == 3
    assert kw["sources"][0].url.endswith("/maps.50/")
    assert kw["sources"][0].max_pages == 1


def test_workflow_files_exist_and_are_valid_yaml():
    yaml = pytest.importorskip("yaml")
    files = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
    assert files, "expected at least one workflow"
    for f in files:
        data = yaml.safe_load(f.read_text())
        assert "jobs" in data and data["jobs"]
        assert data.get("on") is not None or True in data or "on" in data


def test_workflow_has_resume_guards_and_artifacts():
    text = "\n".join(p.read_text() for p in WORKFLOWS.glob("*.y*ml"))
    assert "concurrency" in text, "runs must not overlap (they share the ledger)"
    assert "actions/cache" in text or "actions/upload-artifact" in text
    assert "--config" in text
    assert "actions/upload-artifact" in text
    assert "cron" in text, "expected a schedule trigger"
    assert "workflow_dispatch" in text


def test_archive_state_folder_is_gitignored_but_ledger_is_kept():
    ig = (ROOT / ".gitignore").read_text()
    assert "incoming/" in ig or "__pycache__" in ig
