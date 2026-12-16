# Download plan — every map, stored in GitHub

Goal (user, 2026-11-09): truly download **every** map file from the maps
map and store them in GitHub — not just capture links. That means going
through the actual download sites (click / wait where needed), using the
tools that exist for those hosts.

Source list: `run2/archive/threads.json` — 525 threads, 979 links
(975 unique). Website dataset with descriptions/authors/thread links.

## The 979 links, by how they download

| Kind | Links | How it downloads | Needs |
|---|---|---|---|
| attachment (OTLand) | 676 | otdl http downloader, guest 403 without login | **OTLand session cookie** |
| mediafire | 113 | built-in MediaFireDownloader (scrapes the real CDN link) | nothing — http only |
| direct | 94 | plain http downloader | nothing, but many dead/noise hosts (hotfile, rapidshare, megaupload, zippyshare, foxytunes, imgland pngs) |
| mega | 68 | built-in MegaDownloader (API handshake + AES-CTR, no browser) | nothing — http only |
| github | 21 | GitHub release downloader | nothing |
| google_drive | 5 | gdown | nothing |
| ytdlp | 2 | yt-dlp (video links, not maps — likely noise) | nothing |

## Phases

### Phase 1 — free wins, no cookie, no browser (start here)
Run otdl for real (not dry-run) with `--kind github --kind direct
--kind google_drive`. Proves the full download → verify → archive →
threads.json pipeline end to end. Expect a high dead rate on old direct
hosts; dead links are recorded in the ledger, not retried forever.

### Phase 2 — Mega + MediaFire (still no browser)
Run with `--kind mega --kind mediafire`. Both have built-in downloaders
in `otdl/downloaders/__init__.py` — Mega does its own API + AES-CTR
decrypt, MediaFire scrapes the download link. No clicking needed unless
a host puts up a JS gate, in which case that link falls to Phase 4.
Run 1 already showed the risk: the 2 Mega/Drive links tried there were
both dead, so expect many dead here too.

### Phase 3 — OTLand attachments (676 links, 69% of the map)
Needs an OTLand session cookie (`--cookies-file` / `OTLAND_COOKIES`).
Without it every attachment comes back `needs_login` (guest 403 by
design). This is the bulk of the archive, so it is the phase that
decides whether "every map" is actually achievable.
**Blocker: user must supply the cookie.**

### Phase 4 — browser tier (JS gates / Cloudflare / wait timers)
otdl has a browser tier (pydoll + Chromium) for hosts that need a click
or a wait. The VM currently has **no Chromium installed**, so this phase
needs a Chromium install first, then per-host retries for whatever
Phases 1–3 left as `blocked`/`failed`. Expect this to be slow — one
browser page per link, with wait timers.

### Phase 5 — store in GitHub + update the site data
Upload downloaded files to GitHub in batches (per version, per
`threads.json` entry), verify with sha256, and record the stored
location back into `threads.json` so the Pages site + map previewer can
link to the real file.
**GitHub storage limits to decide before this phase:**
- A single file over 100 MB cannot be pushed to a repo (hard block).
- Repos are recommended under 1 GB; very large repos get slow / flagged.
- Git LFS free tier is 1 GB storage + 1 GB/month bandwidth.
- GitHub Release assets allow up to 2 GB per file and are the usual way
  to host big binaries — but they are per-release, not per-file browsable.
- Total size is unknown until downloads run; old maps are typically
  1–50 MB each, so 525 threads could be several GB if most links live.
**Blocker: user must pick the destination repo and the storage method
(repo files vs LFS vs Releases, one repo vs one per version).**

## Maps-only rule (user, 2026-11-09)
Only map files go in the archive. Map threads also link to editors
(RME, Canary map editor), servers (TFS, OTX) and screenshots — those are
NOT collected, even though otdl downloads whatever a thread links to.
A download counts as a map if it is a `.otbm` file directly, or an
archive containing `.otbm`/`.otmm` files, or map data (e.g. the Automap
zip). After every run, prune non-maps by inspecting archive contents
and rebuild the catalog. Run 3 was pruned this way on 2026-11-09: 8
files → 1 map file (Automap, 3.2 MB), `--verify` clean.

## What is NOT needed
- No new tooling for Mega/MediaFire/Drive/GitHub/direct — otdl already
  has downloaders for all of them, tested in Run 1 (GitHub: 3 links,
  2 files, 8.8 MB, `--verify` clean).
- Browser clicking is the fallback, not the default — only for hosts
  that actually gate on JS.

## Open decisions (needed before Phase 3 / Phase 5)
1. OTLand session cookie — **done 2026-11-09**: login succeeded, session
   cookie at `workspace/tibiamaps/cookies.txt` (otdl `--cookies-file`).
   Password was used once transiently, not stored.
2. GitHub destination repo + storage method — **decided 2026-11-09**:
   directly in a repo, zipped, separated into folders the way otdl lays
   it out (per-thread entry folders + `bundle.zip`), then the GitHub Pages
   site + map previewer on top. User doubts any file is over 100 MB; if
   one is, split it or use a Release asset. Destination repo:
   **MarketingPip/TibiaMaps** (existing private repo).
3. Start Phase 1 now, or wait until both decisions are made — **started
   2026-11-09**: Phase 1+2 run in `run3/archive` (github/direct/drive/
   mega/mediafire, no browser); Phase 3 attachments (676) follow with
   the cookie.

## Why this archive exists
These maps get lost and are important for the future — the point of the
archive is preservation, not just a link list.
