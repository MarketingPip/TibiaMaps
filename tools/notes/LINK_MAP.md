# TibiaMaps / otdl — link map

**Source:** the archive shipped inside the uploaded zip (`MarketingPip/TibiaMaps`,
`extracted/otdl/archive/`), generated **2026-11-08T11:26:11Z** — ledger
`archive/.state/ledger.json`, catalog `archive/catalog.json` / `CATALOG.md`.
**This is NOT Run 1.** Run 1 (`workspace/tibiamaps/run1/archive/`, fresh out dir)
was still empty at 2026-11-09 19:42 UTC — `state.db` created 19:27 UTC with
0 threads / 0 candidates, no `otdl` process running — so no fresh download
has happened yet. This map is the only completed run available so far, and
is what Run 2 (full link capture) should be measured against.

## Totals

- **12 entries (threads), 26 links:** done **5**, needs_login **15**, dead **5**, failed **1**
- Ledger bytes_total: 61,688,032 across the 5 done links (2 pairs are duplicate
  GitHub links to the same payload, so unique payload is less); catalog reports
  4 files (3 unique) / 54.7 MB actually on disk in the shipped archive.
- Versions: 10.98, 10.98–13.x, 8.60, 8.6, 7.72, 7.4, Unknown.

## What actually downloads with no login (5 done)

| Thread | Link |
|---|---|
| 270332 — [10.98] Nightly packages of The Forgotten Server (official / master) | github.com/otland/forgottenserver (repo + releases, 4.3 MB each, same payload counted twice) |
| 305682 — [7.72] CipSoft Server Windows Port & Unified Standalone | github.com/rodrigopaixaorj/tibia-gameserver-unified (4.9 MB) |
| 305865 — [7.72] Tibia 7.4 - A classic rpg version | github.com/djowww/tibia-7.4-a-classic-rpg-version (repo + releases tag local-test-v1, 24.0 MB each, same payload counted twice) |

## Needs login — 15 links, all OTLand attachments (guest HTTP 403)

These are the bulk of the map content and the reason a no-cookie run mostly
records rather than downloads. All need an OTLand session (`--cookies-file` /
`OTLAND_COOKIES`):

- **279282** — [10.98–13.x] Leo9393's Public Maps? (5): snow-concept, swamp-thingy,
  tiny-cave, tiny-desert-maze, underwater-city `.otbm` attachments
- **290855** — [8.6] Custom island Tomashow (3): kalindor-house.xml, kalindor.otbm,
  kalindor-spawn.xml
- **301649** — [8.6] [TFS1.5] Bronson Project + MyAAC template (2): bronsonserver86.rar, html.rar
- **270466** — [7.4] Authentic Real Map - Extracted from TibiCAM files (1): tibia-7-4-real-map-by-222222.zip
- **233220** — Shape 01 (1): 2026-08-08-mapka.otbm
- **305905** — Custom Island | City, Hunting Areas & Expansion (1): blazera-ryukage-finalizado.otbm
- **305909** — Custom City + 3 Big Hunt Zones (1): city_custom_blazera.otbm
- **305911** — Custom City + 3 Medium Hunting Areas (1): mapa-blazera.otbm

Full attachment URLs are in the ledger (`archive/.state/ledger.json`, key
`<thread_id>|<url>`); every one is `https://otland.net/attachments/<name>.<id>/`.

## Dead — 5 links

- **233220** Shape 01: Google Drive file `1pGs1bHrAH64BMxknd1GF5QmFEba16IFV`
  (gdown: cannot retrieve public link — permission / too many accesses);
  Mega `mega.co.nz/#!Tc0RSJ4Q!…` (account blocked / link removed, -16)
- **270332** TFS nightly: both AppVeyor artifacts (Debug + Release zip) — artifact not found
- **305334** [8.60] Eclesia: MediaFire `Eclesia_RPG.rar` — file removed / blocked

## Failed — 1 link

- **270466** Authentic Real Map: `https://www.tibia.com/news/?subtopic=newsarchive&id=288`
  — HTTP 403 (a news link, not a download; likely mis-classified / not recoverable as a file)

## What this means for Run 2 (full capture)

1. **Without OTLand cookies, expect ~19% download success** (5/26 here) — the
   15 attachments are the map itself. Cookies are the single biggest unlock.
2. **Dead links (5) are not worth retrying as-is** — AppVeyor artifacts are gone,
   MediaFire/Mega removed, Drive permission-blocked.
3. **Dedupe before counting:** the 5 "done" links are 3 unique payloads; the
   catalog already flags 1 duplicate sha256.
4. Run 1's job is to prove the pipeline downloads on a live crawl and to
   produce a fresh map in this same format; compare its counts against the
   table above — a fresh maps-only page should add threads beyond these 12.
