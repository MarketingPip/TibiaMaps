# otdl

Multi-threaded collector/archiver for OTLand (XenForo) download threads — with a
crash-safe ledger, library-backed downloaders, a browsable **markdown catalog**
and a GitHub Actions workflow that resumes where the last run stopped.

```
forum pages → threads → candidate links → classify → parallel download → per-entry folder + catalog
```

Point it at forum URLs; it walks the (paginated) thread list, opens every
thread, extracts every download link (`mega.nz`, MediaFire, Google Drive,
GitHub releases, AppVeyor artifacts, forum attachments, plain mirrors, …),
downloads them in parallel on real OS threads, hash-verifies them, and files
each thread into its own self-contained folder with a README and optional
`bundle.zip`. Dead or login-walled links are recorded with a reason.

## Install

```bash
pip install -r requirements.txt      # httpx, bs4, lxml, cryptography, pydoll, yt-dlp, gdown
sudo apt-get install -y chromium     # only for the Cloudflare/JS tier
python -m otdl.cli --selftest        # capability report
```

`--selftest` tells you which backends are live:

```
python 3.12.4 · chromium /usr/bin/chromium
backends: cloudscraper, gdown, github, http, yt-dlp
missing : mega.py
```

## Run it

```bash
# 1. see what it would grab, download nothing
python -m otdl.cli https://otland.net/forums/maps.50/ --dry-run

# 2. collect with a config file (what CI uses)
python -m otdl.cli --config otdl.toml --max-runtime 330

# 3. attachments need a logged-in session (guests get HTTP 403)
python -m otdl.cli --config otdl.toml --cookies-file cookies.txt

# 4. inspect / audit
python -m otdl.cli -o archive --list-only
python -m otdl.cli -o archive --verify            # re-hash every archived file
```

### Reruns are cheap and safe

Every link attempt goes through `archive/.state/ledger.jsonl` (append-only JSONL,
`fsync`ed per line):

* a **claim** line is written *before* bytes start flowing, so a `SIGKILL`,
  reboot or Actions timeout leaves evidence;
* terminal states (`done`, `duplicate`, `dead`, `skipped`) are **never retried**;
* `failed` / `blocked` are retried, up to 3 attempts, then parked;
* `needs_login` is retried when you supply cookies (`--retry-failed`);
* a claim with no finish line (killed run) goes **stale after 6 h** and is retried;
* a truncated last line from a kill is ignored on load (`corrupt_lines` counter);
* `--force` re-checks everything anyway;
* `--max-runtime MIN` stops cleanly before CI kills the job — in-flight downloads
  finish, the ledger and catalog are written, the next run continues.

## Archive layout

```
archive/
  CATALOG.md                     # master index, newest version first (browse this)
  catalog.json                   # machine-readable twin (+ duplicate report)
  index.md / index.json          # flat roll-up
  versions/
    10.98/
      README.md                  # index for that client version
      270332-10-98-nightly-packages-…/
        README.md                # what it is, file table, hashes, dead links
        entry.json               # metadata for the catalog
        assets/tfs-1.6-windows-vcpkg.zip
        assets.sha256            # sha256sum -c assets.sha256
        bundle.zip               # the whole entry as one zip (shareable)
  forums/maps-50.md              # per-forum index
  .state/
    ledger.jsonl                 # crash-safe download ledger
    ledger.json                  # snapshot for humans/CI summaries
    cookies.txt                  # optional session (gitignored)
```

`--group-by version|forum|flat` changes where entry folders live. Each entry
folder is the unit of sharing: zip it, upload it, link it — it contains its own
README, checksums and assets.

## What it handles

| Kind | Backend |
|---|---|
| Forum attachments, private mirrors, AppVeyor artifacts | built-in streaming HTTP (retries, size caps, `200 OK` + JSON error detection) |
| GitHub / GitLab / Bitbucket releases | my API client (newest asset, prefers archives) |
| Mega (`/file/id#key`, legacy `/#!id!key`) | built-in AES-CTR client; `mega.py` used when it imports (it does not on Python ≥3.12) |
| Google Drive files & folders | [gdown](https://github.com/wkentaro/gdown) |
| MediaFire, pixeldrain, 1fichier, gofile, dropbox, bunkr, archive.org, … | [yt-dlp](https://github.com/yt-dlp/yt-dlp) — hundreds of extractors |
| Cloudflare / JS gates on any of the above | pydoll + Chromium (Turnstile click, `cf_clearance` reuse), then capture |

Missing optional libraries degrade gracefully: the link is reported as
`skipped`, never as a crash.

## Cloudflare / login walls

A plain HTTP request is tried first; if the response is an interstitial, the
pydoll/Chromium tier takes over (page-event wait → Turnstile shadow-DOM click →
poll until the challenge clears) and the page or download is captured. A guest
`403` on OTLand attachments **cannot** be solved by any client — that needs a
session, so those links are marked `needs_login` and retried once you pass
`--cookies "xf_session=…"`, `--cookies-file cookies.txt`, or a
`--user-data-dir` profile with `cf_clearance` + login.

## GitHub Actions

`.github/workflows/collect.yml` runs on `workflow_dispatch`, a weekly `cron`,
and pushes to `otdl.toml`:

* `concurrency: group: otdl-collect` — never two runs on one ledger;
* `timeout-minutes: 350` plus `--max-runtime 330` — clean stop, always under the cap;
* ledger + catalog + archived files restored/saved through `actions/cache`
  (`restore-keys: otdl-archive-`), so a cancelled run resumes;
* `actions/upload-artifact` publishes `CATALOG.md`, `catalog.json`, the entry
  folders and `ledger.json`;
* `$GITHUB_STEP_SUMMARY` gets a per-state link table;
* optional commit of the catalog back to the repo;
* `secrets.OTLAND_COOKIES` ( Netscape `cookies.txt` or `name=value` lines) unlocks
  attachments; `--verify` runs even when collection fails.

Manual run inputs: `sources`, `max_pages`, `max_threads`, `dry_run`, `force`.

Local equivalent:

```bash
OTDL_WORKERS=8 OTDL_MAX_SIZE_MB=100 python -m otdl.cli --config otdl.toml
```

Env overrides: `OTDL_WORKERS`, `OTDL_MAX_SIZE_MB`, `OTDL_MAX_PAGES`,
`OTDL_MAX_THREADS`, `OTDL_OUT`, `OTDL_SOURCES`, `OTDL_COOKIES`, `OTDL_BUNDLE`.

## Options

| Flag | Meaning |
|---|---|
| `--config FILE` | TOML/JSON settings + sources (CLI flags win) |
| `-o, --out` | archive root (default `archive`) |
| `--max-pages`, `--max-threads`, `--max-links` | crawl caps (CLI or per-source in config) |
| `-w, --workers` | parallel downloads (default 6) |
| `--retries` | retries per link per run |
| `--force` | ignore the ledger |
| `--retry-failed` | also retry `needs_login` from earlier runs |
| `--max-size MB` | per-file cap |
| `--kind mega --kind github` | only these link kinds |
| `--group-by version\|forum\|flat` | entry folder layout |
| `--bundle` / `--no-bundle` | write `bundle.zip` per entry |
| `--max-runtime MIN` | stop cleanly (CI) |
| `--cookies`, `--cookies-file`, `--user-data-dir`, `--headed`, `--no-browser` | session + browser control |
| `--dry-run`, `--list-only`, `--verify`, `--rebuild-index`, `--selftest`, `--fail-on-empty` | inspect/maintenance |

## Tests (TDD)

```bash
python -m pytest          # 108 tests, no network; real OTLand fixtures in tests/fixtures
```

Specs were written first, then implemented. Coverage: parsing/versions,
classification, per-host downloaders (HTTP mocked, incl. a full encrypted Mega
roundtrip), library backends (yt-dlp/gdown pinned via fake modules), the ledger
(claims, SIGKILL tails, staleness, compaction, threads), catalog/folders/indexes,
runner (parallel fan-out, resume, crash isolation), Cloudflare tier escalation,
CI contract (config resolution, workflow shape), CLI. Regressions found by live
runs are pinned as tests (`test_dedupe.py`, gdown arg introspection, double-scheme
URLs, retry policy).

## Limits / notes

* Attachments are guest-`403` on OTLand by design — supply cookies; the `needs_login`
  links are stored so you can retry exactly those.
* Mega folders are recorded as `skipped` (no folder walker); Mega files are handled.
* Entries stay self-contained, so identical bytes may exist in two entry folders —
  `catalog.json` reports those duplicates so you can prune.
* The demo `archive/` in this repo holds a real catalog with **pruned binaries**
  (see `archive/.state/NOTE.md`); the ledger still knows them, so a `--force` rerun
  restores the files without re-crawling.
* Crawl politely: `--workers`, `--max-pages` and retries are your knobs.
