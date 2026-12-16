"""Command line entry point: ``otdl <forum-url> [more urls]``."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .browser import BrowserConfig, find_chrome
from .config import config_to_kwargs, load_config
from .hosts import available_backends
from .http import DEFAULT_UA
from .models import Source
from .runner import RunConfig, Runner


def parse_cookies(values: list[str] | None, cookie_file: str | None, domain: str) -> dict[str, str]:
    """Accept ``name=value`` strings, a Netscape cookies.txt, or a JSON dump."""
    out: dict[str, str] = {}
    for v in values or []:
        if "=" in v:
            k, _, val = v.partition("=")
            out[k.strip()] = val.strip()
    if cookie_file:
        path = Path(cookie_file)
        if not path.exists():
            raise SystemExit(f"cookie file not found: {path}")
        text = path.read_text(encoding="utf-8", errors="replace")
        if cookie_file.endswith(".json"):
            data = json.loads(text)
            if isinstance(data, list):  # devtools export
                for c in data:
                    if c.get("name"):
                        out[c["name"]] = c.get("value", "")
            else:
                out.update({str(k): str(v) for k, v in data.items()})
        else:
            for line in text.splitlines():
                if not line or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) >= 7:
                    out[parts[5]] = parts[6]
    return out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="otdl",
        description="Multi-threaded OTLand (XenForo) download collector: "
                    "forum → threads → download links → archived files.",
    )
    p.add_argument("sources", nargs="*", help="forum URLs (e.g. https://otland.net/forums/distributions.18/)")
    p.add_argument("--out", "-o", default="archive", help="archive root (default: archive)")
    p.add_argument("--max-pages", type=int, default=None, help="pages per forum")
    p.add_argument("--max-threads", type=int, default=None, help="threads per forum (newest first)")
    p.add_argument("--max-links", type=int, default=None, help="stop after N download links")
    p.add_argument("--workers", "-w", type=int, default=6, help="parallel downloads (default 6)")
    p.add_argument("--harvest-concurrency", type=int, default=4, help="parallel thread fetches")
    p.add_argument("--retries", type=int, default=1, help="retries per failed link")
    p.add_argument("--dry-run", action="store_true", help="collect + report only, no downloads")
    p.add_argument("--no-resume", action="store_true", help="re-crawl threads already in state.db")
    p.add_argument("--retry-failed", action="store_true", help="re-attempt previously failed links")
    p.add_argument("--require-version", action="store_true", help="only threads with [x.y] version")
    p.add_argument("--kind", action="append", default=None,
                   help="only these link kinds (mega/mediafire/github/attachment/direct)")
    p.add_argument("--max-size", type=int, default=0, help="per-file cap in MB (0 = no cap)")
    p.add_argument("--cookies", action="append", default=None, metavar="NAME=VALUE",
                   help="session cookie(s), e.g. xf_session=… (needed for attachments)")
    p.add_argument("--cookies-file", default=None, help="cookies.txt / cookies.json / devtools JSON")
    p.add_argument("--ua", default=DEFAULT_UA, help="User-Agent override")
    p.add_argument("--proxy", default=None, help="http(s):// or socks5:// proxy for all requests")
    p.add_argument("--no-browser", action="store_true", help="disable the pydoll/Chromium tier")
    p.add_argument("--headed", action="store_true", help="show the browser window (cloudflare/hCaptcha)")
    p.add_argument("--user-data-dir", default=None, help="persistent Chrome profile (keeps cf_clearance)")
    p.add_argument("--chrome", default=None, help="path to chromium/chrome binary")
    p.add_argument("--include-quotes", action="store_true", help="also scan quoted posts for links")
    p.add_argument("--list-only", action="store_true", help="print the index of --out and exit")
    p.add_argument("--config", "-c", default=None, help="otdl.toml / config.json to read settings from")
    p.add_argument("--selftest", action="store_true", help="print capability report and exit")
    p.add_argument("--max-runtime", type=int, default=0, metavar="MIN",
                   help="stop cleanly after N minutes (CI uses ~330 to beat the job timeout)")
    p.add_argument("--bundle", dest="bundle", action="store_true", default=None,
                   help="write <entry>/bundle.zip (default from config)")
    p.add_argument("--no-bundle", dest="bundle", action="store_false", help="skip bundle.zip")
    p.add_argument("--force", action="store_true", help="re-check links already in the ledger")
    p.add_argument("--group-by", choices=["version", "forum", "flat"], default=None,
                   help="folder layout for entries (default: version)")
    p.add_argument("--verify", action="store_true", help="re-hash archived files and exit")
    p.add_argument("--rebuild-index", action="store_true", help="rebuild index.json/index.md and exit")
    p.add_argument("--fail-on-empty", action="store_true",
                   help="exit 3 when a run finishes without downloading anything (CI guard)")
    p.add_argument("--quiet", "-q", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(raw_argv)
    # remember which flags were really passed, so config-file values survive
    args._given = {
        tok.split("=")[0].lstrip("-") for tok in raw_argv if tok.startswith("-")
    }
    for flag, dest in (("-o", "out"), ("--out", "out"), ("-w", "workers"), ("--workers", "workers")):
        if flag in raw_argv:
            args._given.add(dest)

    if args.list_only:
        cat = Path(args.out) / "catalog.json"
        idx = Path(args.out) / "index.json"
        if cat.exists():
            data = json.loads(cat.read_text())
            t = data["totals"]
            print(f"{t['entries']} entries · {t['files']} files · {t['bytes_human']} "
                  f"({t['unique_files']} unique, {t['duplicates']} duplicate payloads)")
            for e in data["entries"]:
                print(f"  {e['version']:>10}  {len(e['files'])} file(s)  [{e['kind']}] "
                      f"{e['title'][:64]}")
            print(f"\nindex: {Path(args.out) / 'CATALOG.md'}")
            return 0
        if not idx.exists():
            print(f"no catalog at {cat} — run a collection first", file=sys.stderr)
            return 1
        data = json.loads(idx.read_text())
        print(data["totals"])
        for th in data["threads"]:
            print(f"  {th['version']:>10}  {len(th['files'])} file(s)  {th['title'][:70]}")
        return 0

    if args.selftest:
        import platform

        have = sorted(available_backends())
        print(f"python {platform.python_version()} · chromium {find_chrome() or 'not found'}")
        print("backends:", ", ".join(have))
        print("missing :", ", ".join(
            b for b in ("yt-dlp", "gdown", "mega.py", "cloudscraper") if b not in have) or "none")
        return 0

    if args.verify:
        from .archive import verify_archive

        report = verify_archive(args.out)
        print(json.dumps({k: v for k, v in report.items() if k != "problems"}, indent=2))
        for p_ in report["problems"][:50]:
            print("  !", p_)
        return 0 if report["clean"] else 1

    if args.rebuild_index:
        from .archive import Archive

        idx = Archive(args.out).rebuild_index()
        print(json.dumps(idx["totals"], indent=2))
        return 0

    config_path = args.config  # explicit only: no surprise network runs

    def log(msg: str) -> None:
        if not args.quiet:
            print(msg, flush=True)

    kw = config_to_kwargs(config_path, cli_args=args)
    if not kw["sources"]:
        print("no sources given (pass forum URLs or use --config)", file=sys.stderr)
        return 2

    chrome = kw["chrome"] or find_chrome()
    browser_cfg = None
    if kw["browser_enabled"]:
        browser_cfg = BrowserConfig(
            headless=kw["headless"],
            binary=chrome,
            user_data_dir=kw["user_data_dir"],
            proxy=kw["proxy"],
            download_dir=Path(kw["archive_dir"]) / "incoming",
            user_agent=kw["ua"] or None,
        )
        if not chrome:
            log("[warn] no Chromium found — cloudflare fallback disabled (install chromium or --chrome)")

    cfg = RunConfig(
        archive_dir=kw["archive_dir"],
        sources=kw["sources"],
        max_pages=kw["max_pages"],
        max_threads=kw["max_threads"],
        max_links=kw["max_links"],
        workers=kw["workers"],
        harvest_concurrency=max(2, min(8, kw["workers"])),
        retries=kw["retries"],
        dry_run=kw["dry_run"],
        resume=kw["resume"],
        retry_states=kw["retry_states"],
        require_version=kw["require_version"],
        kinds=kw["kinds"],
        max_bytes=kw["max_bytes"],
        cookies=parse_cookies(kw["cookies"], kw["cookies_file"], "otland.net"),
        user_agent=kw["ua"] or DEFAULT_UA,
        proxy=kw["proxy"],
        browser=browser_cfg,
        include_quotes=kw["include_quotes"],
        bundle=args.bundle if args.bundle is not None else kw["bundle"],
        group_by=args.group_by or kw["group_by"],
        force=args.force or kw["force"],
        prefer_libraries=kw["prefer_libraries"],
        ytdlp_cookies=kw["cookies_file"],
        max_runtime_minutes=args.max_runtime,
        log=log,
    )
    try:
        summary = asyncio.run(Runner(cfg).run())
    except KeyboardInterrupt:
        print("interrupted — progress saved; rerun to continue where it stopped", file=sys.stderr)
        return 130
    print(summary.line(), file=sys.stderr)
    if summary.elapsed and not summary.downloaded and summary.candidates and args.fail_on_empty:
        print("nothing downloaded (--fail-on-empty)", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
