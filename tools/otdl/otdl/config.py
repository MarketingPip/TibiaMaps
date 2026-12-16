"""Config file (TOML or JSON) → RunConfig kwargs, for CI and repeatable runs.

Precedence: CLI flag > environment variable > config file > built-in default.

Env overrides (handy in GitHub Actions):
    OTDL_WORKERS, OTDL_MAX_SIZE_MB, OTDL_MAX_PAGES, OTDL_MAX_THREADS,
    OTDL_OUT, OTDL_SOURCES (comma separated), OTDL_COOKIES, OTDL_BUNDLE
"""
from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any

from .models import Source

DEFAULTS: dict[str, Any] = {
    "archive": {"dir": "archive", "bundle": True, "group_by": "version", "keep_index_history": True},
    "downloads": {
        "workers": 6,
        "retries": 1,
        "max_size_mb": 0,
        "retry_failed": True,
        "retry_states": ["failed", "blocked"],
        "force": False,
    },
    "crawl": {"max_pages": None, "max_threads": None, "max_links": 0, "require_version": False,
              "include_quotes": False, "kinds": []},
    "browser": {"enabled": True, "headless": True, "user_data_dir": None, "chrome": None},
    "libraries": {"prefer": True},
    "sources": [],
}


def _deep_merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | Path) -> dict[str, Any]:
    """Read TOML/JSON config and apply environment overrides."""
    path = Path(path)
    raw: dict[str, Any]
    if path.suffix.lower() in (".json",):
        raw = json.loads(path.read_text(encoding="utf-8"))
    else:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    cfg = _deep_merge(DEFAULTS, raw)

    env = os.environ
    if env.get("OTDL_WORKERS"):
        cfg["downloads"]["workers"] = int(env["OTDL_WORKERS"])
    if env.get("OTDL_MAX_SIZE_MB"):
        cfg["downloads"]["max_size_mb"] = int(env["OTDL_MAX_SIZE_MB"])
    if env.get("OTDL_MAX_PAGES"):
        cfg["crawl"]["max_pages"] = int(env["OTDL_MAX_PAGES"])
    if env.get("OTDL_MAX_THREADS"):
        cfg["crawl"]["max_threads"] = int(env["OTDL_MAX_THREADS"])
    if env.get("OTDL_OUT"):
        cfg["archive"]["dir"] = env["OTDL_OUT"]
    if env.get("OTDL_COOKIES"):
        cfg["cookies_file"] = env["OTDL_COOKIES"]
    if env.get("OTDL_BUNDLE"):
        cfg["archive"]["bundle"] = env["OTDL_BUNDLE"].lower() in ("1", "true", "yes")
    if env.get("OTDL_SOURCES"):
        cfg["sources"] = [{"url": u.strip()} for u in env["OTDL_SOURCES"].split(",") if u.strip()]
    return cfg


def _flag_given(args: Any, name: str) -> bool:
    """True when the user actually typed the flag (argparse stores defaults blindly)."""
    if args is None:
        return False
    raw = getattr(args, "_given", None)
    if raw is not None:
        return name in raw
    return False


def _pick(cli_value: Any, default: Any) -> Any:
    """CLI wins only when it was actually provided (argparse defaults are None)."""
    return default if cli_value is None or cli_value == [] else cli_value


def config_to_kwargs(path: str | Path | None, cli_args: Any = None) -> dict[str, Any]:
    """Turn a config file (+ optional argparse namespace) into RunConfig kwargs."""
    cfg = load_config(path) if path else _deep_merge(DEFAULTS, {})
    a = cli_args
    dl = cfg.get("downloads", {})
    crawl = cfg.get("crawl", {})
    arch = cfg.get("archive", {})
    browser = cfg.get("browser", {})

    sources_raw = cfg.get("sources", [])
    if a is not None and getattr(a, "sources", None):
        sources_raw = [{"url": u} for u in a.sources]
    sources = []
    for s in sources_raw:
        if isinstance(s, str):
            s = {"url": s}
        if not s.get("url"):
            continue
        sources.append(Source(
            url=s["url"],
            label=s.get("label", ""),
            max_pages=s.get("max_pages"),
            note=s.get("note", ""),
        ))

    max_links = int(crawl.get("max_links") or 0)
    if a is not None:
        max_links = int(_pick(getattr(a, "max_links", None), max_links) or 0)

    # argparse fills in help-defaults for -o/-w/--retries; use SUPPRESS-based
    # detection via the explicit "was this flag on the command line?" attribute.
    def cli(name: str) -> Any:
        return getattr(a, name, None) if a is not None else None

    workers_cli = cli("workers")
    if workers_cli == 6 and not _flag_given(a, "workers"):
        workers_cli = None
    retries_cli = cli("retries")
    if retries_cli == 1 and not _flag_given(a, "retries"):
        retries_cli = None
    out_cli = cli("out")
    if out_cli == "archive" and not _flag_given(a, "out"):
        out_cli = None

    return {
        "sources": sources,
        "archive_dir": Path(_pick(out_cli, arch.get("dir", "archive"))),
        "workers": int(_pick(workers_cli, dl.get("workers", 6))),
        "retries": int(_pick(retries_cli, dl.get("retries", 1))),
        "max_bytes": int(dl.get("max_size_mb") or 0) * 1024 * 1024,
        "retry_states": (
            tuple(dl.get("retry_states") or ("failed", "blocked", "needs_login"))
            if dl.get("retry_failed", True) else ()
        ),
        "force": bool(dl.get("force", False)),
        "max_pages": _pick(getattr(a, "max_pages", None) if a else None, crawl.get("max_pages")),
        "max_threads": _pick(getattr(a, "max_threads", None) if a else None, crawl.get("max_threads")),
        "max_links": max_links or None,
        "require_version": bool(crawl.get("require_version", False)),
        "include_quotes": bool(crawl.get("include_quotes", False)),
        "kinds": set(crawl.get("kinds") or []) or (set(a.kind) if a and a.kind else None),
        "bundle": bool(arch.get("bundle", True)),
        "group_by": arch.get("group_by", "version"),
        "browser_enabled": bool(browser.get("enabled", True)) and not (
            getattr(a, "no_browser", False) if a else False
        ),
        "headless": not (getattr(a, "headed", False) if a else False) and bool(
            browser.get("headless", True)
        ),
        "user_data_dir": _pick(getattr(a, "user_data_dir", None) if a else None,
                               browser.get("user_data_dir")),
        "chrome": _pick(getattr(a, "chrome", None) if a else None, browser.get("chrome")),
        "prefer_libraries": bool(cfg.get("libraries", {}).get("prefer", True)),
        "cookies_file": _pick(getattr(a, "cookies_file", None) if a else None,
                              cfg.get("cookies_file")),
        "cookies": list(getattr(a, "cookies", None) or []) if a else [],
        "proxy": getattr(a, "proxy", None) if a else None,
        "ua": getattr(a, "ua", None) if a else None,
        "dry_run": bool(getattr(a, "dry_run", False)) if a else False,
        "resume": not (getattr(a, "no_resume", False) if a else False),
    }
