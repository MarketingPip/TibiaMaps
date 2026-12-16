# Canary 14.12 render — RESULTS

Started 2026-11-12. Workdir: `~/workspace/tibiamaps/map-tools/canary-render/`
Goal: (1) obtain Canary 14.12 things (Tibia.dat + Tibia.spr + items.otb),
(2) render the Canary map (entry 290897, `Canary+Map.7z`, 29,297,892 B,
`Canary Map/canary.otbm` 182,790,305 B uncompressed) with a mapgen-style
tile baker fed by the dumped JSON.

Prerequisites verified 2026-11-12:
- Patched binary `datdump-test/otclient-src/otclient` exists (192 MB).
- Canary 7z present at `run4/archive/versions/14.12/290897-14-12-canary-map-converted-to-tfs/assets/Canary+Map.7z`.
- Disk: 113 GB free.
- Olympic dump `datdump-test/workdir/olympic1041.json` (77.5 MB, 37,855 items)
  proves the parser; Olympic things are NOT a substitute for Canary's.

## Part 1 — obtain Canary 14.12 things

Leads, in order: (a) mehah/otclient releases/docs, (b) dudantas/tibia-client
releases, (c) downloads.ots.me, (d) Canary docs, (e) OTLand threads,
(f) opentibiabr/canary repo (items.otb only).

### (a) mehah/otclient releases/docs
- Releases (4.2 etc.) ship client binaries only — no things bundles.
- README points to `docs/client-assets-auto-install.md`: modern (>=1281)
  assets are auto-installed from a configured repository into
  `data/things/<version>/`. The module
  `modules/client_assets/client_assets.lua` hardcodes
  `repository = 'dudantas/tibia-client'` — i.e. the assets source IS the
  dudantas repo. Its root `assets.json` (2.2 MB, 6,848 files) is the
  CURRENT (15.x) manifest: protobuf `appearances-*.dat.lzma`,
  `sprites-*.bmp.lzma`, map/minimap files — **zero Tibia.dat/.spr entries**.
  No 14.12 versioning in it (only 3 entries whose hashes merely contain
  the substring "1412"). So (a) gives no 14.12 binary things.
- `otclient-src/data/things/` contains only a README — no bundled things.

### (b) dudantas/tibia-client releases — HIT (genuine 14.12 client)
- Release `14.12.95abf3` (2025-06-08): `client-14.12.95abf3.zip`
  (356,432,955 B) downloaded, size exact. Contents: 7,049 files,
  531 MB uncompressed — the genuine 14.12 client with protobuf assets:
  `assets/appearances-eb398f6272e1a0bf9e09c8a5754dbdb28017ef303fc3a0859a6b230640d91c9b.dat`
  (4,508,122 B), `catalog-content.json`, map/minimap files.
  **No binary Tibia.dat/Tibia.spr** — the genuine 14.12 client doesn't
  ship them (11+ is protobuf appearances + sprite sheets).
- Canary repo `data/items/` (lead f, checked early): `appearances.dat`
  (4,862,287 B), `items.xml` (3,637,698 B), `proficiencies.json` —
  **no items.otb** in Canary main (the server now reads items.xml +
  appearances.dat). The Canary appearances.dat differs in size from the
  dudantas 14.12 one (4.86 MB vs 4.51 MB) — different content/version,
  not yet compared.

### (c) downloads.ots.me — HIT (converted things)
- `data/tibia-clients/dat_and_spr/` hosts converted binary .dat/.spr
  zips per protocol version. **No `1412.zip`** — closest is **`1411.zip`**
  (14.11). Also `15.10.2daede.zip`, `1501.zip`, `1340.zip`, etc.
- `data/otb_files/` has `1332_canary_items.otb` and `1340_canary_items.otb`
  (newest 13.40) — no 14.11/14.12 .otb. Downloaded `1340_canary_items.otb`
  (2,071,717 B) as a fallback.
- Downloaded `1411.zip`: first attempt died at 95,522,517 B (curl gone);
  resume got HTTP 416 — because 95,522,517 B **is** the complete file.
  `unzip -t`: OK, no errors. Contents: `1411/Tibia.dat` (4,889,209 B),
  `1411/Tibia.spr` (439,382,356 B). Header: sig `0x4a10`, counts
  (items 50288, outfits 1815, effects 271, missiles 62).

### Validation — 1411 .dat dump: PASS
- Copied to `datdump-test/workdir/data/things/1411/Tibia.dat`, ran the
  patched binary `--dump-dat-to-json=1411` under Xvfb: **EXIT=0**,
  `canary1411.json` (102,550,122 B).
- Signature `0x4a10` matches the .dat header; contentRevision 18960;
  clientVersion 1411. Items **50,189** (ids 100–50288), creatures 1,815,
  effects 271, missiles 62 — all exactly the header counts. Ground:
  2,658 nonzero speed, **2,794 with int speed+minimapColor** (e.g. id 103:
  speed 110, color 129; id 104: 160, 129; id 106: 140, 24). Opacity/wire150
  items: 0. Names empty (expected).
- Still to check: .spr loads + sprite count; whether the 14.11 .dat covers
  the Canary 14.12 map's item ids (scan of canary.otbm running — see below).

### Canary .otbm scan (streaming, `scan_otbm.py`) — DONE
- Extracted `Canary Map/canary.otbm` (182,790,305 B) from the 7z into
  `canary-render/` (run4/archive untouched).
- Scan (`canary_item_ids.json`, 4m29s): header version 2, map 34143×33812;
  **tiles 17,788,115** (floors 0–15; floor 7 = 3,731,056, the surface);
  bounds X 1340–34143, Y 1643–33812. **Distinct item ids 23,079**;
  total placements 23,105,080; id range 100–54152.
- **Coverage vs 14.11 .dat (max id 50288): 617 distinct ids over range,
  88,156 placements = 0.38% of placements.** Top over-range ids are
  heavily used: 50462 (6,190), 50464 (6,050), 50461 (6,005), 50463
  (5,922), 50579 (4,856), 50578 (4,761), 50580 (4,747), 50481 (4,674),
  50582 (4,667), 50581 (4,618).
- Second pass (`scan_first.py` → `canary_first_ids.json`, 5m09s):
  counts each id as the tile's FIRST item vs a later child item.
  **Decisive: the top over-range ids are 100% first-item** (50461–50464,
  50578–50582, 53218, 50308, 53219, 50307 all 100% first). Overall
  69,008 of the 88,156 over-range placements are first-items (78%).
  First-item == the tile's base item, i.e. these are **ground items**.
  Every one of the 17,788,115 tiles has a first item.
- **Verdict: the 14.11 pack is NOT sufficient for a correct render.**
  It would leave ~69k tiles with no ground at all (black/void),
  concentrated in the 14.12-new area(s). Genuine 14.12 item defs are
  required. (Canary items.xml, main branch, does NOT name these ids —
  4,465 of the map's 23,079 ids have no items.xml entry; that file only
  defines scripted items, so it is not evidence either way.)

### .spr load test — PASS (with a test-script bug)
- open-tibia-library `SpriteManager.loadSpr` on `1411/Tibia.spr`:
  **loadSpr: true, 645,530 sprites**, 230 s to load. The command exited
  1 only because my probe called `sm.getSprite(1)`, which returned
  `undefined` (API misuse in the probe, not a file problem — the load
  itself succeeded and the count is sane). The .spr is valid and
  readable; the baker must use the correct `getSprite` call.

### (b2) Genuine 14.12 things — the appearances route (in progress)
- No 1412 converted .dat/.spr exists on ots.me, and the converter that
  made 1411.zip is gone: `otbr/ClientConverter-2` (named in a 2020
  tibiaqa answer) now 404s on GitHub, and the answer itself said
  "I don't know if it works for tibia 12+". The other converter,
  `slavidodo/opentibiaunity-datspr-converter`, is .NET Framework /
  Windows-only. Leads (d) Canary docs and (e) OTLand threads not yet
  tried — they are now a fallback, not the plan.
- **The plan instead: decode the genuine 14.12 appearances directly.**
  The dudantas 14.12 client (already on disk) ships
  `assets/appearances-eb39….dat` (4,508,122 B) + `catalog-content.json`
  (4,532 entries: 1 appearances, 1 staticdata, 1 staticmapdata, 1 map,
  **4,528 sprite sheets**, each 144 sprites, spritetype 0, max
  lastspriteid 267,906). The mehah otclient's own
  `src/protobuf/appearances.proto` (proto2) is the schema, and its
  `ThingType::unserializeAppearance` / `applyAppearanceFlags` are the
  reference mapping (bank→ground+speed, automap→minimapColor,
  sprite_id list→m_spritesIndex, shift→displacement, height→elevation,
  etc.). Rebuilding otclient WITH protobuf is NOT the route: BUILD.md
  records protobuf's vcpkg install was multi-hour and was dropped
  (TOGGLE_FRAMEWORK_PROTOBUF=OFF). Instead the decode uses the
  standard Python protobuf library + the otclient's own .proto
  (grpcio-tools + protobuf installed in the venv 2026-11-12).
- Sprite pixels for 14.12-only items come from the sheets:
  `sprites-<hash>.bmp.lzma` — CIP 32-byte header + raw LZMA1 stream
  (properties/dict in the header) → BMP; 32-bit BGRA, B↔R swap,
  magenta 0xFF00FF → transparent, vertical flip; sheet is 384×384
  (`SpriteSheet::SIZE`), sprite id → sheet via catalog
  firstspriteid/lastspriteid, offset → row/col (12 cols of 32×32).
  All of that is the client's own `loadSpriteSheet`/`getSpriteImage`
  logic, mirrored in Python with stdlib `lzma` + PIL — no new .spr
  parser, no new renderer.
- `decode_appearances.py` (next): compile the .proto, decode the
  14.12 appearances into `canary1412.json` in the same schema as
  `canary1411.json`, plus a `spriteIndices` list per item. Validate:
  max item id ≥ 54152, the 617 over-range ids present with bank/ground,
  ground samples vs 14.11 (id 103 etc.).

### (b3) The 14.12 appearances are NOT what they seem — findings
- **dudantas 14.12 appearances (appearances-eb39….dat) is TRIMMED:**
  39,164 objects, max id 50,342, 11,079 gaps in 100–50342. Only **1/617**
  over-range map ids present; only 18,909/23,079 map ids present.
  It is byte-identical in object count/max to **Canary v3.3.0**
  (2026-02-08) appearances — i.e. the "14.12" client ships Canary
  v3.3.0-era appearances, not the official 14.12 set.
- **Canary main appearances.dat is the fuller set:** 42,107 objects,
  max id 54,266, outfits 1,443, effects 242, missiles 62. Covers
  **422/617 over-range ids (75,649 placements)** and 19,555/23,079 map
  ids. SHA-256 `aa44a154…` — exactly the appearances in the CURRENT
  dudantas manifest (assets.json) and in the 15.25 client zip, so the
  dudantas client ships Canary's appearances, not the official client's.
- **Canary tag sweep** (appearances.dat at each tag): v3.2.0 (2025-05-13)
  max 49,278, 0/617 over-range; v3.2.1 max 49,697, 0/617; v3.3.0 max
  50,342, 1/617; v3.4.0/v3.5.0 max 51,294, 9/617; v3.6.0 max 51,950,
  360/617; main (v3.6.1+, 2026-07-01) max 54,266, 422/617. **No tag
  contains the key missing ids** (53218, 53465, 53219, 53220, 53562,
  50300, 50622, 50837).
- **Residual gap: 195 over-range ids, 12,507 placements (0.054% of all
  placements), not in ANY Canary/dudantas appearances.** Top: 53218
  (2,298, 100% first-item), 53465 (1,412), 53219 (1,171), 53220 (648),
  53562 (448), 53222 (432), 53561 (432), 53563 (411)… — runs of
  consecutive 53xxx ids, i.e. a coherent item set (likely TFS-conversion
  items or official-client-only items; the map is "Canary Map converted
  to TFS" and the 7z has no items.otb). Per the task's failure handling
  this hunt stops here: the gap is bounded, quantified, and listed
  (195 ids) for a future step (official 14.12 client or the TFS .otb).
- **Sprite-id numbering is per-version, not the official 0-based
  numbering.** Canary appearances sprite ids: v3.2.0 171,541–261,021;
  14.12/v3.3.0 176,693–267,906; main 192,615–289,767. The 14.12
  catalog's 4,528 sheets cover 200,097 sprite ids (0–267,906, 67,810
  gaps; mostly spritetype 3 = 64×64) and only 107/796 of the
  over-range items' sprite ids. **The 15.25 client is the matching
  source:** `client-15.25.0a00a0.zip` (414,550,749 B, downloaded,
  size exact) ships appearances-aa44a154….dat (the Canary main file)
  + `catalog-content.json` (4,933 entries, 4,927 sprite sheets, max
  lastspriteid 289,767) which covers **796/796** of the over-range
  items' sprite ids. The 48 sheets those sprites live on were
  extracted to `sheets1525/assets/` (1.9 MB).

### Validation — Canary main appearances decode: PASS
- `decode_appearances.py` (protobuf + the otclient's own
  appearances.proto; mirrors `ThingType::unserializeAppearance` /
  `applyAppearanceFlags`, incl. the multi-frame-group sprite remap)
  → `canary1412.json` (93,263,230 B): items 42,107 (100–54266),
  creatures 1,443, effects 242, missiles 62. Two descriptions carry
  invalid UTF-8 (Latin-1 `ma\xeetre`, ids 9093/11541) — decoded with
  errors='replace'. (The .proto was compiled with grpcio-tools +
  protobuf 7.36.2, installed in the venv 2026-11-12.)
- Top over-range ground ids 50461–50464: **ground=True, speed 150,
  color 207, 1 sprite each, 1×1** — confirmed ground. 50578–50582 /
  50481 are present but ground=none (100% first-item yet no bank flag;
  consecutive sprite ids 234166/234190–234196 — a related set the
  baker draws as the tile base). 50308 is 2×2, color 129.
  53218/53219 are ABSENT (in the 195-id gap).
- **Cross-validation vs the independent 14.11 .dat:** ground samples
  identical (id 103: 110/129, 104: 160/129, 106: 140/24, 100: speed 0).
  On the 39,550 overlapping ids, groundSpeed agrees 99.8% and
  minimapColor 99.5% (remainder = 14.11-vs-15.x version drift).
  Ground items: 3,203 in 1412 vs 2,922 in 1411.
- **Final Part 1 coverage (hybrid):** 14.11 .dat+.spr for ids ≤ 50288
  (22,462 distinct ids, 99.62% of placements) + Canary main
  appearances + 15.25 sheets for 422 over-range ids (75,649
  placements, 0.33%). **Covered: 22,884/23,079 distinct ids (99.16%),
  23,092,573/23,105,080 placements (99.95%).** Missing: 195 ids,
  12,507 placements (0.054%).
- The 1340 `.otb` is NOT needed for rendering: the .otbm ids are used
  directly as client ids (proven on Small Town — render matched the
  .otbm with .dat client ids), and the Canary map's ids align with the
  appearances id space (max 54,266 vs map max 54,152).

### datdump sprite-indices patch — DONE
- `datdump.cpp` `thingTypeToJson` gained one line:
  `entry["spriteIndices"] = type->getSprites();` (the client's
  `m_spritesIndex`, populated by both the .dat and appearances
  loaders).
- **First rebuild FAILED at the LTO link:** `lto-wrapper: fatal error:
  write: No space left on device` — the linker's temp files go to /tmp,
  a 512M tmpfs (only ~309M free), while /home has 112G free. **Fix:**
  `TMPDIR=$PWD/tmp-lto cmake --build build -j2` — relinked cleanly
  (binary 192,640,184 B, md5 d8e6b7403dd973ee9a6e01735b03e6ea, 05:47).
  Lesson recorded: set TMPDIR to the big disk for LTO links here.
- Re-dump 14.11 → `canary1411.json` (120,456,468 B, EXIT=0):
  **50,189 items, same counts/signature as before (no regression).**
  Validation: **0 sprite-count mismatches** (every item's
  `spriteIndices` length == phases×px×py×pz×layers×sizeW×sizeH) and
  **0 out-of-range sprite ids** (all < 645,530). Samples: id 103
  (grass) 12 sprites (4×3 patterns), id 451 sprite [0] (the empty
  sprite). Distinct .spr sprite ids referenced by all 14.11 items:
  147,726.
- **Part 1 is COMPLETE.** Hybrid things, validated:
  14.11 .dat+.spr (ids ≤ 50288, 99.62% of placements, sprite indices
  now in the JSON) + Canary main appearances + 15.25 sheets (422
  over-range ids, 0.33%). Covered 99.95% of placements; the 195-id
  / 0.054% gap is documented above.

## Part 2 — render Canary (in progress)

### Baker design (from the otclient source, not invented)
- **Draw order** (`tile.cpp`): ground (0) → ground borders (1) →
  onBottom/walls (2) → onTop/doors (3) → common items (5, drawn in
  reverse stack order). The .otbm file order is re-sorted by this
  stack priority (`Thing::getStackPriority`).
- **Pattern selection** (`Item::updatePatterns`, item.cpp): the default
  rule is **position-based** — patternX = tile.x % numPatternX,
  patternY = tile.y % numPatternY, patternZ = tile.z % numPatternZ.
  (Stackable 4×2 items use the count; hangable uses the tile's hook;
  fluids use the fluid color — the baker defaults those to pattern 0
  and documents it.) There is NO neighbor-based autotiling in the
  client: border shapes are distinct item ids, and the within-id
  variation is positional. This is why the (4,4,1) ground items
  (1.12M placements) vary by position.
- **Sprite index** (`ThingType::getSpriteIndex`): for the .dat/.spr
  path, index = (((((phase%phases)*pz+z)*py+y)*px+x)*layers+l)
  *sizeH+h)*sizeW+w (w/h = sub-sprite within a multi-tile item);
  for appearances, w=h=-1, so the sprite is the whole (sw×sh) image.
  Phase 0 for the static render.
- **Displacement/elevation** (`ThingType::draw`): the sprite is drawn
  at the tile origin minus displacement, minus (size−1)*32px (so a
  multi-tile item extends up/left from its anchor tile); elevation
  accumulates per tile and shifts later items up.
- **Pattern coverage in the map:** 13.66% of placements have patterns
  != 1×1×1; groundBorder items are 2,905 ids / 2,954,569 placements
  (12.79%). Animated items: phases up to 14 (water/lava); phase 0
  is used for the static render.

### Part 2 — restart (2026-11-13, user approved "Restart the bake")
- **Inhabited region found from the floor-7 minimap** (minimap_floor7_s4.png,
  215,617 non-black px): 99.8% of content sits in 9 dense blocks
  (bottom-right corner). Tile bbox **X 31036-34107, Y 30759-33770**,
  chunk-aligned to **X 31032-34111, Y 30752-33775**. The rest of the
  34,143x33,812 map is void.
- **Throughput measured** (timed test, region X 32000-33023/Y 32000-33023,
  1,013,064 tiles, 97% filled): 15m48s total — 166s walk+draw, ~13 min
  writing 15,905 PNGs (1,008 MB, PIL optimize=True dominates). Full
  floor-7 core is ~3.73M tiles, est. ~1 hour total.
- **Restart-resilient split:** bake.py writes PNGs only at the end of a
  run, so one big run would lose everything to a VM restart. Split into
  9 sub-regions (3x3 grid, ~1024x1024 tiles each) driven by
  `run_bake_driver.sh` (idempotent; marker per piece in `bake_state/`;
  re-running skips finished pieces). Center piece B2 (32000-33023 /
  32000-33023) already done from the timing test: 15,885 PNGs, 1.1 GB
  in `tiles/`. Remaining 8 pieces ~10-16 min each.
- **Watchdog:** hook `canary-bake-watchdog` (polls every 300s, script
  `~/hooks/scripts/canary-bake-watchdog.sh`) wakes a worker if the
  driver dies with pieces unfinished (resume: re-run the driver) or
  when all 9 are done (report completion; Leaflet viewer is next).
- Driver started 2026-11-13 13:19 UTC (pid 243597), A1 first.
  Log: `bake_driver.log`. Resume: `bash run_bake_driver.sh`.
- **Duplicate-baker incident (2026-11-13 ~13:36 UTC):** B1 died 3x and
  each watchdog resume spawned a new driver while the old bake.py
  survived as an orphan — up to 3 concurrent bake.py processes
  (~2.4 GB RSS each) thrashing memory and OOM-killing each other.
  Root cause: the watchdog only checked for the driver, not the baker.
  Fix: killed all drivers/bakers, restarted ONE clean driver
  (13:39 UTC, pid 27581, B1 re-baking); watchdog script now also
  checks for a live bake.py and stays silent while a baker runs.
  Lesson: bake.py holds all chunks in memory (RSS grows to ~1-2.4 GB
  per dense piece); never run two concurrently on this 8 GB box.

### Part 2 — COMPLETE + Leaflet viewer (2026-11-13)
- **Bake complete 14:38:38 UTC:** all 9 pieces done, **58,577 PNGs,
  3.5 GB** in `tiles/`. A3/C3 baked 0 tiles (uninhabited edges, expected).
- **Leaflet viewer built** (`index.html`, same pattern as the Small Town
  proof: CRS.Simple, pan-only at 1:1, tiles `<chunkX>_<chunkY>_7.png`,
  chunkX 3985-4251, chunkY 3872-4128, 68352x65792 px). Floor 7 only.
  Leaflet assets vendored in `leaflet/` (copied from mapgen-proof).
- **Browser-verified 2026-11-13 ~10:12 EST:** page loads with no JS
  errors; real tiles render (blue water, green vegetation, wooden
  dock/pier with crates and buildings); panning works, tiles load on
  drag (11 -> 15 -> 40 decoded, no gaps). Served on :8124 + Pinggy
  tunnel (free tier, 60-min expiry).
- Watchdog hook `canary-bake-watchdog` auto-disabled on completion
  (disable_after_run); no longer polling.

### Bug hunt (2026-11-14, user screenshot of Venore harbor X 32938-32966, Y 32014-32027, floor 7)
- **B1 — .dat multi-tile sub-sprite mirroring** (the herringbone planks + misaligned white walls): bake.py drew sub-sprite (w,h) at the 180°-rotated position. otclient thingtype.cpp (loadTexture blit at cell (sizeW-w-1, sizeH-h-1); draw at dest - displacement - (size-1)*32) puts (w,h) on tile (anchor-w, anchor-h). Every multi-tile .dat item was mirrored.
- **B2 — onTop draw order**: otclient Tile::draw draws onTop (prio 3) LAST via drawTop, after commons; bake.py drew it before commons.
- **B3 — onTop elevation**: drawTop resets drawElevation to 0; bake.py let onTop inherit accumulated elevation.
- **A — blank water ground (data repair, not a baker bug)**: .otbm genuinely uses blank ids 4615-4620 (sprite [0], no flags) as water ground, salt-and-peppered through real water (23.2% of water-set tiles in region1; 439,284 first placements map-wide). The six phase-0 water sprites are visually identical (mean abs diff 0.00-1.68), so rendering them as 4609 is exact. Verified at raw-byte level.
- **Faithful, not bugs**: groundless crates (405 weapons crate, inline, on a pier/ship in water) and bushes 4885/4886 (2x2 diagonal leaves) on groundless tiles. The 17 remaining black tiles after the fix are all faithful.
- Fix in bake.py: draw_tile() with otclient order (ground/border/onBottom -> commons reversed -> onTop last, fresh elevation 0), BLANK_WATER mapping 4615-4620 -> 4609. TDD: 7 tests in bug_hunt/test_bake_fixes.py, 6 failed before / 7 passed after. Separate reviewer: APPROVE WITH NITS. Full notes: bug_hunt/BUG_HUNT_NOTES.md.
- Test region re-baked (region1, 16,261 tiles, 273 chunks) to bug_hunt/retest_tiles/ — live tiles/ untouched. Before -> after: fully-black tiles 2,198 -> 17; <30%-filled 222 -> 143; bush black/transparent 18.73% -> 1.16%; screenshot bbox fill 89.8% -> 94.4%.
- **Full re-bake IN PROGRESS** from 2026-11-14 ~15:58 UTC (driver pid 193027, A1 first; all 9 done_* markers cleared). Mirror bug is map-wide so all 9 pieces re-bake via run_bake_driver.sh, ~1 h. Watchdog hook re-enabled 2026-11-14 to resume across VM restarts. After it finishes: re-run compare_region.py on region1 against live tiles/ and re-screenshot the harbor.
- **Resume livelock 2026-11-14 ~16:16-16:40 UTC, FIXED**: VM restarted ~16:16 UTC killing the driver mid-C1 (A1+B1 done). Three watchdog resumes via plain `nohup bash run_bake_driver.sh &` (16:20, 16:25, 16:30) each died within ~1-4 min — C1 restarted from scratch each time, never finishing. Fix: run the driver as a transient systemd unit so it survives the hook worker's session ending: `systemctl reset-failed canary-bake-driver.service; systemd-run --unit=canary-bake-driver /bin/bash /home/hatch/workspace/tibiamaps/map-tools/canary-render/run_bake_driver.sh` (use the absolute script path — a relative path fails with exit 127 under systemd-run). Relaunched 16:40:33 UTC, C1 progressing (400k tiles / 84 s, bake.py RSS ~2 GB and growing — bake.py holds all chunk images in RAM, ~256 KB × up to ~16k chunks). Future watchdog resumes should use systemd-run, NOT nohup.
- Still open: 1.16M blank-first placements map-wide (other families, no 14.12 items.otb to test a server->client mapping); 195-id gap; chunk-boundary clipping (pre-existing, multi-tile sub-sprites landing in a neighbouring chunk are clipped).
