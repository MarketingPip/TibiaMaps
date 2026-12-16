# TibiaMaps / otdl — review (draft, Run 1 in progress)

Source: `MarketingPip/TibiaMaps` (private, created 2026-11-09), single file
`workspace-01a1bade-5c1d-7383-8198-8864ffcdd23e (1).zip`, 23,613,440 bytes,
sha256 `b686fc44e5a450f75e5bf9894713ff02387b7b3d2d202f25db976d4f2ed177da`.
Downloaded via custom.github-api (fine-grained PAT, MarketingPip).
Extracted to `workspace/tibiamaps/extracted/`, 101 files, 23 MB on disk.

## What it is

`otdl` — multi-threaded collector/archiver for OTLand (XenForo) download threads.
Pipeline: forum pages → threads → candidate links → classify → parallel
download → per-entry folder + catalog.

- Entry: `otdl/otdl/cli.py`, `python -m otdl.cli`
- Config: `otdl/otdl.toml` — sources maps.50 (2 pages), data-packs.464 (2),
  distributions.18 (2), otclient.494 (1); workers 6, retries 1, bundle on,
  group_by version, browser tier on.
- CI: `otdl/.github/workflows/collect.yml` — workflow_dispatch + weekly cron
  Mon 04:17 UTC + push on otdl.toml, concurrency `otdl-collect`, timeout 350 min,
  `--max-runtime 330`, cache restore/save of archive/.state + versions/forums/
  CATALOG.md/catalog.json, upload-artifact, optional commit of catalog.
- Code: `otdl/otdl/` — cli, runner, pipeline, forum, classify, catalog,
  archive, ledger, state, downloaders (incl. Mega AES-CTR, GitHub, HTTP),
  browser (pydoll/Chromium, Cloudflare/Turnstile), hosts, http, util.
  Tests: `otdl/tests/` — 13 test files, README claims 108 tests, no network,
  fixtures in tests/fixtures.
- Deps: httpx, bs4, lxml, cryptography, pydoll, yt-dlp, gdown, cloudscraper,
  mega.py (optional, does not import on py3.12+). Python >=3.11, tested 3.12.

## Archive already in the zip (demo / real prior run)

- 12 entries, 4 files (3 unique), 54.7 MB, generated 2026-11-08T11:26:11Z
- Ledger `.state/ledger.json`: 26 links — done 5, needs_login 15, dead 5, failed 1
- Versions covered: 10.98, 10.98-13.x, 8.60, 8.6, 7.72, 7.4, Unknown
- Note in `archive/.state/NOTE.md`: binaries pruned to ~3 files / 55 MB,
  entries marked `pruned: true`, ledger still knows them as done, so
  `--force` rerun restores files without re-crawling.
- Also in the zip, unrelated to otdl: `.config/chromium/Crash Reports/settings.dat`
  and `.sudo_as_admin_successful` — stray files from the machine that zipped
  a home/workspace directory. Harmless, but should be excluded from future zips.

## Risks / limits noted in README and code

- OTLand attachments are guest-403 by design — needs an OTLand session
  (`--cookies-file`, `OTLAND_COOKIES` secret). 15/26 ledger links are
  needs_login, so a no-cookie run will mostly record, not download.
- Mega folders recorded as skipped, no folder walker; Mega files handled.
- Missing optional libs degrade gracefully to `skipped`, never a crash.
- Browser tier needs Chromium; GitHub ubuntu images ship Chrome, this VM
  has none found yet (checked in selftest step).
- Entries are self-contained, so identical bytes can exist in two entry
  folders; catalog.json reports duplicates (1 duplicate in the demo).

## Run 1 (done 2026-11-09)

- Tests: 108/108 pass, but only with proxy env cleared — the VM's NO_PROXY
  contains `[::1]` etc, which httpx 0.28 chokes on (`InvalidURL: Invalid port:
  ':1]'`, 6 failures before clearing). Live runs need
  `NO_PROXY=localhost,127.0.0.1`.
- Selftest: python 3.12.3, chromium not found, backends cloudscraper, gdown,
  github, http, yt-dlp; missing mega.py (expected on py3.12, built-in Mega
  client covers it). No Chromium in this VM, so the browser/Cloudflare tier
  is unavailable here.
- Live bug found: reusing one httpx Client stalls — forum page 0.6 s, then
  thread pages ReadTimeout, then every later request stalls. Fresh client
  per request works (1-2 s), and `max_keepalive_connections=0` fixes it.
  Patched only in the Run 1 copy at `run1/otdl/otdl/http.py`; the pristine
  extracted copy is untouched.
- Run 1a (maps.50, 3 threads): workflow runs end to end in 12 s, catalog +
  ledger + entry folder written, but 0 files — attachment needs_login
  (guest 403), tibia.com news link failed 403 (noise).
- Run 1b (maps.50, 10 threads, mega+gdrive only): Mega + Drive links both
  dead after ~145 s.
- Run 1c (distributions.18, 5 threads, direct+github): **download proof** —
  3 GitHub links done, 2 unique files, 8.8 MB downloaded in 12 s, `--verify`
  checked 3, missing 0, corrupt 0, clean. AppVeyor direct links dead
  (artifact not found).
- Link map: `run1/MAP_RUN1.md` + `MAP_RUN1.json` — 23 unique links from
  maps.50 page 1 (10 threads) + distributions.18 page 1 (5 threads):
  done 3, dead 4, failed 1, needs_login 1, captured (dry-run only) 14.
  Kinds: attachment 13, direct 3, github 3, mediafire 2, google_drive 1, mega 1.
- Run 2 (next, user-directed): full link capture across all sources/pages
  in otdl.toml (maps, data-packs, distributions, otclient), reusing the
  keepalive fix and sanitised NO_PROXY. Attachments will still need an
  OTLand session cookie to download.

## Run 2 — maps only (done 2026-11-09)

- Scope narrowed by the user: maps only, not the other three forums.
- Full maps forum is 27 pages, 525 threads (page 1: 22, pages 2-26: 20 each,
  page 27: 3). otdl's pagination only advertises pages 1, 2, 3 and 27, so
  a plain config run would crawl only 4 pages — Run 2 used 27 explicit
  page sources in `run2/maps-only.toml`.
- Dry-run, 78.2 s: 525 threads, 979 links (975 unique), 0 files downloaded.
- Map: `run2/MAP_RUN2.md` + `MAP_RUN2.json`.
- By kind: attachment 676, mediafire 113, direct 94, mega 68, github 17,
  google_drive 5, ytdlp 2. By host: otland.net 676, mediafire 113,
  mega 68, github 16. Top versions: Unknown 358, 8.6 115, 8.60 81, 10.98 56.
- Next step is downloading from this map; attachments still need an OTLand
  session cookie, and old threads contain many dead hosts (hotfile,
  rapidshare, megaupload, etc).

## Link-extraction check — thread 290897 (done 2026-11-09)

- User asked to verify the script fetches download links properly on
  https://otland.net/threads/14-12-canary-map-converted-to-tfs.290897/
- Verdict: extraction is complete and correct. otdl found 3 candidates,
  and an independent BeautifulSoup pass over the live page found the
  same 3 as the only real download links: the Canary Map.7z attachment
  (27.9 MB, the map), github.com/nottinghster/1098extended (SPR/DAT,
  source-only repo, correctly skipped — no release), and
  github.com/gesior/forgottenserver-gesior (a server, not a map).
  Correctly ignored: 2 screenshot .webp attachments, internal
  /goto/post links, and a VirusTotal link. Thread is single-page
  (10 posts), so no later-page links to miss. Metadata also correct:
  author Nottinghster, version 14.12, tags canary/global/nottinghster/
  opentibiabr, created 2025-01-16.
- The map itself was already downloaded by Phase 3 (run4):
  `Canary+Map.7z`, 29,297,892 bytes, sha256
  4874685b63164f3b58ced1209f19bac8b1c91b1a43702c21744108256c0a75ee.
  Contents verified with py7zr: `Canary Map/canary.otbm` (182,790,305
  bytes uncompressed) + canary-house.xml + canary-spawn.xml. Real map,
  passes the maps-only rule.

## Run 2b — website fields (done 2026-11-09)

- User's goal: a GitHub Pages archive website with a map previewer, so the
  script now captures per thread: full opening-post description (text +
  HTML), poster/author name + profile link, thread tags, thread start date,
  and the thread link itself.
- Changes (in `extracted/otdl`, synced to the `run1/otdl` working copy):
  `models.py` Thread gained `description`, `description_html`, `tags`,
  `created_at`; `forum.py` `parse_thread_page` extracts them from the
  first `.message-content` post, `.p-description a.username`,
  `.p-description time[datetime]` and `.tagList a.tagItem`;
  `pipeline.py` copies them onto the harvested Thread; `catalog.py`
  `Entry.to_dict` / README / `entries_from_archive` keep them, so they
  survive in `entry.json` and rebuilt catalogs; `runner.py` logs thread
  metadata + `thread_url` per link in dry-run, and always writes
  `archive/threads.json` (the website dataset) on dry-run and real runs.
  The keepalive fix (`max_keepalive_connections=0`) was also folded into
  the extracted copy, so both copies are now identical.
- Tests: 3 new (description/author/tags/date in `test_forum.py`, tags when
  present, entry persistence in `test_catalog.py`); full suite 111 passed.
  One fix during testing: the OTServBR fixture thread is untagged, so the
  test asserts tags as a list, with a separate inline-HTML test for tags.
- Re-run (Run 2b, same 27-page maps config, 129.2 s): 525 threads, 979
  links, `run2/archive/threads.json` 3.2 MB. Coverage: description,
  author, created_at, thread_url 525/525; tags 417/525. Average
  description 600 chars, longest 10,542.
