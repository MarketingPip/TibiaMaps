# Map preview/render tools — evaluation (2026-11-10)

Four repos the user linked, cloned to `map-tools/`. Question: can any of them
give the TibiaMaps site a better previewer than the shipped PNG minimaps
(510/514, rendered from real .otbm data, 5.6 MB total)?

## 1. gesior/otclient_mapgen — THE ONE THAT MATTERS

Fork of OTClient that renders an `.otbm` map into 8x8-tile PNGs **with the real
Tibia sprites** (needs the map's protocol `.spr`/`.dat` + `items.otb`), as a
Google-Maps-style tile pyramid for a website. This is the "real data" previewer:
sprite-accurate, zoomable, per-floor.

- Input: one `.otbm` + things for its protocol version. Output: thousands of
  small PNG tiles per map (plus house images).
- Costs: (a) C++ build (OTClient: CMake, SDL2/GLEW/PhysFS dev libs — Boost and
  cmake/g++ are already here from the TFS build; SDL2 runtime is present but
  `-dev` packages are not; apt worked before, so installable); (b) it runs
  inside the OTClient GUI and needs a GL context — headless under Xvfb + Mesa
  is plausible (X11 apps already proven under Xvfb in this VM), but unproven
  for OTClient; (c) per-version things: we have items.otb for 8.60 (TFS audit)
  and things in the Olympic client, but NOT things for all 514 maps' versions;
  (d) tile volume: a full pyramid per map is far too much to host for all 514
  maps in the repo — realistic scope is flagship maps only.
- Proof to attempt first: build it, render the Canary 14.12 map
  (`run4/.../290897/.../Canary+Map.7z` -> `canary.otbm`, 182 MB uncompressed)
  and check the tiles + a Leaflet page.

## 2. gcpatton/tibia-leaflet-map — viewer only, no renderer

A Leaflet.js demo page that displays pre-rendered tiles (the 424 MB clone is
almost all tile images). No code that makes tiles from .otbm. Value: it shows
the standard wiring (Leaflet + tile pyramid) we would reuse *with* mapgen
output. Not a renderer itself.

## 3. Open-Games-Community/Interactive-map — viewer only, single map

JS/CSS interactive map for one server's website: hand-placed markers on top of
a single big static map image (`map/*.png`). Designed for one map + custom
markers, not for browsing 514 maps. Not a renderer. Could inspire marker
overlays later, but nothing to use now.

## 4. elkolorado/Tibia-Satellite-Cyclopedia-Map-Export — dead end for custom maps

Python script that stitches CipSoft's official satellite `.bmp.lzma` chunks
(from the real Tibia client's Cyclopedia assets) into a per-floor satellite
view. Only works for the **official real map** — it needs Tibia client assets,
and it cannot process arbitrary `.otbm` custom maps at all. Nothing in our
archive is its input. (The repo also bundles 365 MB of Tibia 13.33/15.10/15.23
assets.)

## Recommendation

- Keep the shipped PNG previews as the v1 previewer: complete (510/514),
  tiny (5.6 MB), already live in the repo.
- If we want the upgrade, it is **otclient_mapgen tiles + a Leaflet viewer**,
  rolled out for flagship maps first (Canary, the big real maps), not all 514.
  The two Leaflet repos confirm that pattern; the satellite exporter is
  irrelevant to custom maps.
- Next step (needs a go-ahead): attempt the mapgen proof build + Canary render
  in this VM and measure build time, headless run, tile count/size.

## 5. User follow-up (2026-11-11): the proof render looks wrong, use existing tools

The user is right about the proof screenshot: it has black tiles and misplaced
items (black 8x8 blocks scattered in the town, e.g. flower garden on black).
The worker's "verified visually" was too generous — the render has holes
(tiles the renderer skipped/failed, shown as black on the Leaflet page's black
background). Two more repos the user linked, both tested:

- **TibiaJS/datparserjs** — parses Tibia 11's **protobuf** `.dat` (dat.proto).
  Tested against the Olympic `Tibia.dat`: FAILS with
  `Illegal wire type for unknown field 261500`. Reason: our files are NOT
  protobuf. The Olympic `.dat` is the OLD **binary** container (signature
  `e6d77f46`, counts 37954 items / 1572 outfits / 165 effects / 86 missiles)
  with a modern item count. datparserjs would only help if we had a genuine
  CipSoft 11+ protobuf `.dat`, which we don't. Not the fix for Canary.
- **V0RT4C/ot-dat** — TypeScript read/write library for binary `.dat`, but
  **versions 7.40–7.72 only**. Its flag mapping doesn't cover 8.60 (mapgen
  already handles that) and definitely not modern 14.x. Not the fix either.
  (Side finding: the Oasis `things/1098/Tibia.dat` isn't a .dat at all — its
  first bytes are `OAS2`, i.e. it's OAS2-encrypted, consistent with the Oasis
  findings.)

The actual gap is a **modern binary `.dat` parser** (attribute flags as of
13.x/14.x). Neither linked repo provides one. The existing wheel for that is
a newer OTClient fork's parser (e.g. OTCv8 / otclientv8, which handles 12.x/
13.x `.dat`) — that is the candidate to try next for the Canary render, not
a hand-rolled parser and not gesior's old 0.6.6 fork.

## 6. Decision (2026-11-11, user: "reason and choose")

Reasoning: none of the six tools given renders a modern map correctly.
mapgen renders, but with an old parser (wrong items + black tiles on modern
data, and black holes even on 8.60 — cause undiagnosed). datparserjs is
protobuf-only, ot-dat is 7.40–7.72 only, the Leaflet repos are viewers, the
satellite exporter is official-map-only. A web search then found the missing
piece as an existing tool: **mehah/otclient** — the fork Canary itself
recommends, full support for Canary 13.21–14.12 — ships a `--dump-dat-to-json`
CLI that parses a `.dat` and dumps it as JSON. Also noted:
**Sleqqus/tibia-reader** (PHP, .dat/.spr 7.10–11.00, reads files converted
from 12.x–15.x back to `.dat`/`.spr` in 11.00 format) — a fallback if the
datdump route fails, and the source of the "converted things" idea.
OTCv8 was checked too: it's a game client with a map/tile system, but there
is no evidence it ships an offline tile renderer — porting gesior's mapgen
into it would be wheel-rebuilding, so it's out.

**Chosen path:** (1) diagnose the black tiles in the existing 8.60 proof
from its own artifacts (cheap, decides whether mapgen is salvageable);
(2) test mehah/otclient `--dump-dat-to-json` on the Olympic 14.x `.dat`
(release binary first, build only if needed) to prove/disprove the modern
parser. Both tests are delegated to one worker (results in
`map-tools/datdump-test/RESULTS.md`). No new renderer gets built until
those two tests report. The PNG previews stay the shipped v1 throughout.

## 7. Two more tools from the user (2026-11-11)

- **edceds/otbm-render** — renders a Remere's `.otbm` **in the browser**
  with pixi.js and real sprites. Reads `.otbm` + `.dat` + `.spr` + `.otb`
  (via gesior's `open-tibia-library`: DatManager / OtbManager /
  SpriteManager), converts the `.otbm` to JSON at build time with
  `otbm2json`, renders the whole map in one PIXI canvas. Demo pins client
  version 1041. This is the right *architecture* for a site v2 previewer
  (no tile baking — render in the visitor's browser), but it inherits
  open-tibia-library's `.dat` parser, so the modern-`.dat` question is the
  same as mapgen's and untested. Also a whole-map single canvas (no tile
  pyramid) — fine for small maps, questionable for a 183 MB Canary.
  Worker asked to test whether open-tibia-library parses the Olympic
  modern `.dat`.
- **V0RT4C/ot-otbm** — dependency-free TypeScript library that
  parses/reads/writes binary `.otbm` (up to v3, RME-made; claims ~65 MB in
  ~3.5 s). A parser, NOT a renderer. The `.otbm`-parsing wheel: could
  replace our hand-rolled Python OTBM parser in `make_previews.py`, and is
  the natural parser to feed an otbm-render-style viewer. Worker asked to
  assess it (quick parse of the Small Town `.otbm` if cheap).

## 8. Test results (2026-11-11, `map-tools/datdump-test/RESULTS.md`)

- **Black tiles: NOT a renderer failure.** The Small Town `.otbm` holds
  1,395 tiles (932 ground); run8.log is clean, 81 chunks attempted, 79 PNGs
  saved, 2 empty chunks skipped, 9 empty chunks never attempted. The black
  is 645 void cells on floor 7 (no tile at all in the `.otbm`), rendered
  transparent and showing as black on the Leaflet page's `#000` background;
  97 touch a ground tile (ragged town edge), 0 interior holes. The
  flower-garden tile (1005,1033,7) has items `[9067]` but no ground — faithful
  to the map. "Misplaced items" = items on groundless tiles + tall-sprite
  top-down offsets; the 8.60 sprite lookup is correct (wrong sprites were
  only in the 1010 run). Parsing gotcha: 1,227/1,395 tiles carry their item
  inline in tile props (attr 9); only 522 have child ITEM nodes — a ground
  check reading only child nodes counts 34 ground tiles instead of 932.
  Consequence: the *look* is fixable with a non-black void background, not
  a new renderer.
- **mehah datdump: FAILED (release binary), parser unproven.** Release 4.2
  Linux binary runs, but `--dump-dat-to-json` is silently ignored: `main.cpp`
  calls the dump only inside `#ifdef FRAMEWORK_EDITOR`, and the
  `linux-release` preset leaves `TOGGLE_FRAMEWORK_EDITOR` OFF (default).
  The binary contains all datdump strings, `--help` advertises the flag,
  but the code is unreachable (bare flag should throw "requires an argument"
  — instead the client booted normally). Build from source stopped per the
  30-min bound: no vcpkg/ninja/docker, ~30 vcpkg ports from source, 1–3 h
  predicted. Fix is one CMake flag: `-DTOGGLE_FRAMEWORK_EDITOR=ON`.
- **open-tibia-library / otbm-render: FAILED, same ceiling.** `DatManager`
  on the Olympic `.dat` fails at every version 860–1412 (655 "corrupt data"
  lines, desync at item 102, exactly like gesior); 8.60 control parses
  cleanly (12,186 things). otbm-render also can't do Canary: single-canvas
  whole-map design, and it would need the 361 MB Olympic `.spr` served per
  client version.
- **ot-otbm: WORKS.** Parsed Small Town in Node (~30 ms): exact match with
  the Python parser — 1,395 tiles, 0 per-tile ground diffs (932 ground).
  Verified drop-in replacement for the `.otbm`-parsing half of
  `make_previews.py` and the right parser for a JS viewer. It doesn't do
  ground classification (still needs `.otb`/`.dat`).
- **Recommendation (worker's, adopted):** keep PNG previews (v1); don't
  adopt otbm-render for v2 yet. Fastest credible path to Canary 14.12
  renders is a mehah editor build (`TOGGLE_FRAMEWORK_EDITOR=ON`) — long
  vcpkg build here or where a cache exists. If the dump validates (37,954
  items with ground speed + minimap colour), rendering stays mapgen-style
  tile baking fed by the dumped JSON, with ot-otbm replacing the Python
  `.otbm` parser when the pipeline moves to JS. Until the dump exists, no
  viewer can render Canary correctly. Workdir trimmed 617 → 192 MB (dead
  release zip + binary deleted; source checkout + workdir kept for a future
  editor build).
- **Decision (2026-11-11, user: "reason and choose" on the long build):**
  RUN IT in the background. Reasoning: the Canary render is the goal the
  user has driven at through eight tools, and the blocker is one CMake flag
  away from being testable — stopping with PNGs abandons it for a problem
  with a known fix. Cost is background compute only (119 GB disk free;
  memory/CPU are the constraint — build capped at -j2, -j1 if OOM pressure).
  Worker dispatched to bootstrap vcpkg, build with
  `-DTOGGLE_FRAMEWORK_EDITOR=ON`, run the dump on the Olympic `.dat`, and
  validate; progress logged to `datdump-test/BUILD.md`.

## 9. BUILD + DATDUMP: SUCCESS (2026-11-12, verified by the assistant)

- **Build:** mehah/otclient 4.2 from source with
  `-DTOGGLE_FRAMEWORK_EDITOR=ON` (protobuf OFF — dropped after a VM restart
  killed a port; the dump uses no protobuf, but the binary lacks the
  appearances-protobuf game feature). 66/66 targets, `BUILD_EXIT=0`,
  binary `datdump-test/otclient-src/otclient` (192 MB).
- **Dump:** `datdump-test/workdir/olympic1041.json` (77,451,492 bytes),
  exit 0, parses cleanly. Signature `0x467fd7e6` matches the `.dat`
  header; contentRevision 55270; clientVersion 1041. Items **37,855**
  (ids 100–37954), creatures 1,572, effects 165, missiles 86 — total
  39,678, exactly the header counts. Ground: 1,598 items carry int
  groundSpeed + int minimapColor (e.g. id 103: speed 100, color 129).
  Names are empty strings — the `.dat` carries no names.
- **The patch (local, uncommitted, in `otclient-src/`):** the Olympic
  `.dat` carries two modern wire attributes the parser didn't implement —
  wire **100** (12 things) and wire **150** (1 thing, id 37622), each a
  1-byte payload always 0x00. The ≥1000 attribute mapping wrongly shifted
  them (`attr > 16 → attr − 1`), so the parser consumed 0 payload bytes
  and desynced. Fix exempts wire ≥ 100 from the shift; both consume 1 byte
  and are exposed in JSON as `opacity`/`wire150`. Correct invocation is
  version **1041**. The 8.60 control re-dumped with the patched binary is
  identical to the pre-patch control (11,604 items, 895 ground) — no
  regression. (Assistant verified all of the above from the JSON on disk:
  counts, signature, id 102/103 samples, the 12 opacity ids, wire150 =
  [37622].)
- **What remains for a Canary render:** the `.dat` half is SOLVED. The
  remaining piece is the sprites: mapping thing IDs to sprite images
  needs the Canary 14.12 `.spr` (Tibia.dat + Tibia.spr + items.otb for
  14.12 — the Olympic things prove the parser, but Canary's map needs
  Canary's things). Then a mapgen-style tile baker fed by this JSON.
  Until the 14.12 things exist, no viewer can render Canary — but no
  `.dat` parsing work remains.
- **Decision (2026-11-11, user tapped "Go get Canary 14.12 things, then
  render Canary"):** worker dispatched for both parts. **COMPLETE
  2026-11-13** (full record: `map-tools/canary-render/RESULTS.md`).
  Part 1: no 1412 converted .dat/.spr exists anywhere; solved with a
  hybrid — 14.11 .dat+.spr from downloads.ots.me (dumped clean, 50,189
  items; sprite indices added via one-line datdump.cpp patch +
  rebuild, TMPDIR fix for the LTO link) + Canary main appearances
  (decoded from protobuf with otclient's own .proto, 42,107 objects,
  max id 54,266) + 15.25 client sprite sheets for over-range ids.
  Coverage 22,884/23,079 distinct ids (99.16%), 99.95% of placements;
  residual gap 195 ids / 12,507 placements (0.054%), mostly 53xxx
  runs. Part 2: custom baker following otclient's draw order / pattern
  / sprite-index rules; 17,788,115 tiles scanned, inhabited floor-7
  region X 31032–34111, Y 30752–33775; 9-piece restart-resilient bake
  (one duplicate-baker/OOM incident, watchdog fixed to check for a
  live bake.py), **58,577 PNGs, 3.5 GB, floor 7 only**; Leaflet viewer
  built and browser-verified 2026-11-13 (water, vegetation, dock/pier
  render, panning works). Fresh Pinggy link sent 2026-11-14 (60-min
  free-tier cap; server on :8124, dies on VM restart).
- **Bug hunt (2026-11-14, user screenshot of Venore harbor
  X 32938–32966, Y 32014–32027):** real baker bugs, proven vs otclient
  source + .otbm. B1: multi-tile sub-sprites drawn mirrored
  (herringbone planks + misaligned white walls). B2/B3: onTop drawn
  before commons and inheriting elevation (otclient: onTop last,
  elevation reset to 0). A (data repair): .otbm genuinely uses blank
  ids 4615–4620 as water ground (439,284 first placements map-wide);
  the six phase-0 water sprites are visually identical, so rendering
  as 4609 is exact. Faithful, not bugs: groundless crates (405 on a
  pier/ship) and 4885/4886 2×2 diagonal leaves on groundless tiles.
  Fix in bake.py (draw_tile() with otclient order, BLANK_WATER),
  TDD 7/7 (6 failed before), reviewer APPROVE WITH NITS. Test region
  re-baked: fully-black tiles 2,198 → 17, bbox fill 89.8% → 94.4%.
  Full 9-piece re-bake running from ~15:58 UTC (~1 h); watchdog hook
  re-enabled to resume it across restarts. Live tiles/ still hold the
  old bake until it finishes. Remaining gaps: 1.16M blank-first
  placements map-wide (other families), 195-id gap, chunk-boundary
  clipping. Notes: `canary-render/bug_hunt/BUG_HUNT_NOTES.md`.
