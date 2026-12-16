# TibiaMaps previewer diagnostics — RESULTS

Date: 2026-11-11. Map: entry 213315 "Small Town" 8.60.
Workdir: `~/workspace/tibiamaps/map-tools/datdump-test/`
(617 MB total: release zip 64 MB + binary 190 MB + source checkout 92 MB + workdir 236 MB.)

## Test 1 — black tiles in the Small Town render: DONE

**Cause (one paragraph):** The black in the screenshot is genuinely empty map
data, not renderer failure. The Small Town `.otbm` (14,442 bytes) holds 1,395
tiles — floor 7: 1,083 tiles / 900 ground, floor 6: 182 / 15, floor 5: 130 / 17,
932 ground total — and the generator (run8.log, clean, zero errors/warnings)
attempted 81 chunk images (27 per floor) and saved 79 PNGs (3.1 MB); the 2
attempted-but-empty chunks, (123,129,5) and (124,126,5), were skipped by
savePNG's empty-image check, and the other 9 missing chunks of the 90-chunk
bounding-box grid were never attempted because they contain no tiles at all.
Zero render failures on ground tiles: all 932 ground cells render at 90–100%
visible pixels and no generated PNG is >1% black. The black areas are the 645
void cells on floor 7 — positions with no tile at all in the `.otbm` — which
render transparent and show as black on the Leaflet page's `#000` background;
97 of them directly touch a ground tile (the town oval's ragged edge), 0 are
interior holes, and 36 generated PNGs cover chunks with zero tiles (e.g.
`123_127_5.png`, fully transparent, 442 bytes). The flower-garden tile
(1005,1033,7) carries items `[9067]` and no ground, so its black patch is
faithful to the map data, and the "misplaced items" are items on groundless
tiles plus tall sprites offset by the top-down projection — the 8.60 run's
sprite lookup is correct (the wrong-sprite run was the 1010 run: wooden floors
as red carpet). Parsing gotcha: 1,227 of 1,395 tiles carry their item inline in
the tile props (attr 9) and only 522 have child ITEM nodes, so any ground check
reading only child ITEM nodes counts 34 ground tiles instead of 932.

## Test 2 — mehah/otclient `--dump-dat-to-json` on the modern .dat: FAILED

### What was tried

- **Release binary found.** `mehah/otclient` is now `opentibiabr/otclient`
  (GitHub redirects the old name). Release **4.2** (2026-11-02) ships
  `otclient-linux-release.zip`, 64,024,782 bytes:
  `https://github.com/opentibiabr/otclient/releases/download/4.2/otclient-linux-release.zip`
  Downloaded and extracted: single 190 MB `otclient` binary
  ("OTClient - Redemption 4.x rev 0.000 (desenv) built on Nov 2 2026 for arch x64").
- **Workdir.** The binary refuses to start without a work dir
  (`discoverWorkDir("init.lua")`). Built one from the 4.2 tag
  (`git clone --depth 1 --filter=blob:none --sparse`, `git checkout 4.2`,
  commit `def57c1`): `data/`, `modules/`, `mods/` (needed — `init.lua:173`
  loads `client_mods` from `mods/`), plus `init.lua`, `otclientrc.lua`,
  `config.ini`, `meta.lua`. Running needs Xvfb
  (`LIBGL_ALWAYS_SOFTWARE=1 ALSOFT_DRIVERS=null xvfb-run -a ...`) — without a
  display it dies with "Unable to open X11 display". (First attempt with
  latest-main modules failed with a Lua error,
  `invalidateEventCache` nil in `corelib/util.lua:54`; the 4.2 tag fixed it.)
- **The .dat argument is a version, not a path.** Source
  (`src/tools/datdump.cpp:166-170`): `--dump-dat-to-json=<ver>` sets
  `datPath = "data/things/<ver>/Tibia.dat"` and `clientVersion = stoi(<ver>)`.
  So the Olympic `.dat` was placed at `workdir/data/things/800/Tibia.dat`
  (2,077,095 bytes) and the 8.60 control at `workdir/data/things/860/Tibia.dat`
  (304,781 bytes).
- **Exact command:**
  `xvfb-run -a -s "-screen 0 1280x1024x24" ./otclient --dump-dat-to-json=800 --dump-dat-output=olympic800.json`
  (run from `workdir/`, `LIBGL_ALWAYS_SOFTWARE=1 ALSOFT_DRIVERS=null`).
  Exit: process ran the **normal client main loop** for 5+ min (117% CPU,
  17 threads, X socket open, no `.dat` open, no output file) until killed;
  log ends `Startup done :]` then `Exiting application..`. **No
  `olympic800.json` was ever created.**

### Why: the flag is compiled out of the release binary

- `src/main.cpp:166-168` calls `datdump::parseRequest` only inside
  `#ifdef FRAMEWORK_EDITOR`.
- `FRAMEWORK_EDITOR` is defined only when CMake option
  `TOGGLE_FRAMEWORK_EDITOR` is ON (`src/CMakeLists.txt:12,87-88`); it defaults
  to **OFF**, and the `linux-release` preset in `CMakePresets.json` does not
  turn it on.
- `tools/datdump.cpp` is compiled unconditionally (`src/CMakeLists.txt:454`),
  which is why the binary still contains all the datdump strings
  (`dump-dat-to-json` ×4, `unable to load DAT file: `, `unknown datdump
  argument: `) — the code is present but unreachable. `--help` also advertises
  the flag unconditionally.
- **Confirmation test:** bare `--dump-dat-to-json` (no value) should throw
  `requires an argument` if the editor code were live; instead the client
  booted normally and ran until the 25 s `timeout` killed it (exit 124,
  log ends `Startup done :]`). The flag is silently ignored.

### Build-from-source path: BLOCKED (stopped per the ~30 min bound)

- No `vcpkg`, no `ninja`, no `docker` on this VM. The build requires the
  vcpkg toolchain (`CMAKE_TOOLCHAIN_FILE=$VCPKG_ROOT/.../vcpkg.cmake`,
  all presets) and ~30 ports from `vcpkg.json` (asio, abseil, protobuf,
  openssl, luajit, physfs, freetype, openal-soft, …) compiled from source —
  the project's Dockerfile relies on a private vcpkg binary cache
  (`VCPKG_FEED_URL` build arg) this VM does not have. A from-scratch vcpkg
  build of those ports is predictably 1–3 h, far beyond the bound, so it was
  not started. The one-line fix is `-DTOGGLE_FRAMEWORK_EDITOR=ON`
  (or the equivalent preset cache variable) at configure time.

### Verdict: FAILED (release-binary path)

The 4.2 Linux release binary **cannot** run `--dump-dat-to-json`: the flag is
dead in that build. The mehah parser itself is **neither proven nor disproven**
— the dump never executed, so no JSON, no item counts, no ground-item samples
exist. Next step for this path is a `TOGGLE_FRAMEWORK_EDITOR=ON` build
(or asking upstream to publish an editor build), not another release-binary
attempt.

## Additional 1 — edceds/otbm-render + open-tibia-library DatManager: FAILED (same ceiling)

Test: `npm install open-tibia-library` (unscoped, v0.2.1 — same lineage as
otbm-render's pinned `^0.1.18`) and `@gesior/open-tibia-library` (scoped,
v0.2.1) in `scratch/`; `DatManager.loadDat` on the Olympic `.dat` at client
versions 860, 1041, 1098, 1200, 1412, plus the 8.60 `.dat` at 860 as control
(script `scratch/test_otl.js`, output `scratch/otl_out.txt`).

- **Olympic modern `.dat`: fails at every version.** `loadDat` returns false;
  655 `corrupt data` log lines across the 5 attempts; desync starts at
  **item id 102**, exactly like the gesior mapgen fork
  (`corrupt data (id: 102, category: 0, count: 255, lastAttr: 1)`, then
  `... (id: 103, ... lastAttr: NaN)` etc.). The library's feature table tops
  out at client 1094 — no 11.x/12.x/13.x/14.x attribute flags.
- **Control 8.60 `.dat`: parses cleanly.** 12,186 things total
  (items 11,704 / creatures 368 / effects 71 / missiles 43); sample ground
  items carry speed + minimap colour, e.g. id 103 speed 110 minimap 129,
  id 104 speed 160 minimap 129, id 106 speed 140 minimap 24. Identical result
  for both the unscoped and the scoped package.
- **otbm-render itself** (`map-tools/otbm-render/`): pins client 1041
  (`src/otbmrender.ts:12`), loads `game.dat` + `game.spr` + `items.otb` from
  URLs alongside the map, converts the `.otbm` to JSON at build time via
  `otbm2json`, and renders the **whole map in one PIXI canvas**
  (one `PIXI.Application`, one `cameraViewport` container, tiles + items +
  characters as sprites; `cameraViewport.scale.set(2)`). No tile pyramid, no
  lazy loading/culling. Its `.dat` parsing is `open-tibia-library`
  `DatManager`, so it inherits the exact ceiling proven above: it cannot read
  the Olympic modern `.dat`, and therefore cannot render Canary 14.12.
  Serving cost if it did work: the Olympic `.spr` alone is 361,454,279 bytes
  (plus the 2 MB `.dat` and an `.otb`) per client version, served to every
  viewer.

## Additional 2 — V0RT4C/ot-otbm (.otbm parser): WORKS

Test: bundled `OTBMReader.ts` with esbuild (`scratch/otbm-reader.cjs`) and
parsed the Small Town `.otbm` in Node (scripts `scratch/test_ototbm.js`,
`scratch/test_ototbm2.js`, `scratch/diff_ground.js`).

- **Exact match with the hand-rolled Python parser** (`make_previews.py`
  logic): 1,395 tiles, 69 `OTBMTileArea`, 569 `OTBMItem` nodes, floors
  5/6/7 = 130/182/1083, bounds X 988–1027 / Y 1010–1045 (via `realX`/`realY`/
  `z` getters), 1,227 tiles with inline item (`attributes.tileId`, attr 9),
  522 with child ITEM nodes, 1,395 unique coordinates. Per-tile ground
  diff vs the Python parser: **0 differences** (932 ground tiles with the
  first-ground-item rule; an early 926 count was a bug in my test script,
  which checked only the first item instead of the first ground item).
  Flower-garden tile (1005,1033,7): inline 9067, no children — matches.
  Parse time ~30 ms for the 14 KB file.
- **Assessment:** ot-otbm is a verified drop-in replacement for the `.otbm`
  parsing half of `make_previews.py` (tile enumeration, inline + child
  items, absolute coords, attributes incl. `tileId`). It does **not** do
  ground classification itself — that still needs the `.otb` (or `.dat`)
  lookup, which is the part that is broken for modern versions. It is also
  the right parser to feed an otbm-render-style viewer: dependency-free,
  runs in Node and the browser, parses **and writes** `.otbm` up to v3, and
  removes the build-time `otbm2json` conversion step (the viewer could parse
  the `.otbm` client-side). Caveats: it is a parser, not a renderer; it
  needs the `.otb` for stackable/splash/fluid `subType` details (README).

## Recommendation

Keep the shipped PNG previews (v1) as the site's map view, and do **not**
adopt otbm-render for a v2 viewer yet: its `.dat` parser (open-tibia-library)
provably cannot read the modern binary `.dat` — it desyncs at item 102 at
every client version 860–1412 while the 8.60 control parses cleanly — so it
renders 8.60-era maps only, and its single-canvas whole-map design plus the
need to serve a 361 MB `.spr` per client version make it a poor fit for the
183 MB Canary map in any case. The fastest credible path to real Canary 14.12
renders is the mehah datdump, but only from a build with
`TOGGLE_FRAMEWORK_EDITOR=ON` (one CMake flag; the 4.2 release binary silently
ignores the flag because the preset leaves it off, and a from-scratch vcpkg
build here is a multi-hour job, so run that build where a vcpkg binary cache
exists or let it run long). If that dump validates — 37,954 items with ground
speed + minimap colour — the rendering itself can stay with the proven
mapgen-style tile baking (79 tiles / 3.1 MB for Small Town, ~6 s render),
fed by the dumped JSON instead of the old parser, with ot-otbm (verified
exact: 1,395/1,395 tiles, 0 ground diffs) replacing the hand-rolled Python
`.otbm` parser when the preview pipeline moves to JS. Until the dump exists,
no viewer — mapgen tiles, otbm-render, or anything else — can render Canary
correctly, because every available `.dat` parser except mehah's tops out at
~10.10-era attribute flags.

## FINAL VERDICT — Olympic modern .dat dump: SUCCESS (2026-11-12 04:47 UTC)

The mehah/otclient build (4.2 tag, `TOGGLE_FRAMEWORK_EDITOR=ON`,
`TOGGLE_FRAMEWORK_PROTOBUF=OFF`) now dumps the Olympic modern `.dat`
correctly. The blocker was two modern wire attributes the mehah parser did
not implement; the fix was verified byte-exact in Python before patching C++.

### The blocker and the fix
- The Olympic `.dat` (sig 0xe6d77f46) carries two wire attributes the mehah
  `ThingType::unserialize` does not implement: **wire 100** (12 things) and
  **wire 150** (1 thing, id 37622), each with a **1-byte payload, always
  0x00**. The >=1000 attribute mapping (`attr > 16 → attr - 1`) wrongly
  shifted them, so the switch consumed 0 payload bytes and the stream
  desynced (C++ "corrupt data" at 1412, "read failed" EOF overrun at 1041).
- C++ patch (local, uncommitted, in `otclient-src/`; see BUILD.md 2026-11-12
  04:36 entry for the full diff): mapping exempts wire >= 100 from the -1
  shift; `ThingAttrWire150 = 150` added (meaning TBD) alongside the existing
  `ThingAttrOpacity = 100`; both consume 1 byte and store it raw
  (`m_opacityByte`, `m_wire150`) without touching rendering; JSON exposes
  them as flags `opacity`/`wire150` plus raw values `opacityByte`/`wire150`.
- Correct invocation is version **1041** (10.10+ attributes + u32 sprite
  indices, no animator blocks, no creature frame groups — matches this
  `.dat`'s layout). The Python diagnostic parser with that configuration
  lands exactly on EOF (offset 2,077,095 = file size, 0 trailing bytes).

### The dump — `workdir/olympic1041.json` (77,451,492 bytes)
- Parses cleanly. `datSignature` 0x467fd7e6 (matches header),
  `contentRevision` 55270, `clientVersion` 1041.
- Categories (all non-null): **items 37,855** (ids 100..37954), **creatures
  1,572**, **effects 165**, **missiles 86** — total 39,678, exactly the
  Python exact-EOF parse counts.
- **Ground items: 1,655**, of which **1,598 carry int groundSpeed + int
  minimapColor**. Sample: id 102 (speed 150, color 24), 103 (100, 129),
  104 (160, 129), 105 (150, 129), 106 (140, 129). (Item names are "" — the
  `.dat` carries no names; names come from items.otb / appearances.)
- Wire-100 items in the JSON: 12 (ids 5785, 5799, 5805, 5806, 5807, 8150,
  8151, 8152, 8155, 8156, 26897, 37234), all `opacityByte` 0. Wire-150: 1
  item (37622), value 0.
- 8.60 control re-dumped with the patched binary (`control860b.json`):
  items 11,604, creatures 367, effects 70, missiles 42; 895 ground items;
  datSignature 0x4c28b721 — identical to the pre-patch control. **No
  regression.**

### Build status
- Binary: `~/workspace/tibiamaps/map-tools/datdump-test/otclient-src/otclient`
  (192 MB, rebuilt 2026-11-12 04:46 UTC with the parser patch; 66/66,
  BUILD_EXIT=0). Rebuild command: `cmake --build build -j2` (same env as
  configure; see BUILD.md).
- Note: this binary was built with `TOGGLE_FRAMEWORK_PROTOBUF=OFF` (protobuf
  dropped 2026-11-12 03:54 UTC because a killed port restarts from scratch
  and would never finish both configs inside the ~45–75 min restart
  interval). The dump is unaffected — `datdump.cpp` uses no protobuf — but
  the binary lacks the appearances-protobuf game feature.

### Next step for the Canary 14.12 render
The `.dat` half of the render is now solved: `olympic1041.json` gives ground
speed + minimap colour for every thing in the modern client, and `ot-otbm`
already parses `.otbm` exactly (1,395/1,395 tiles, 0 ground diffs). The
remaining piece is mapping thing IDs to sprite images from the `.spr` —
the `.spr` for the modern client is the next thing to obtain (the Olympic
client's sprites are YOSH-encrypted; the Canary `.spr` is the one the render
actually needs), then a tile baker (mapgen-style, proven: 79 tiles / 3.1 MB
for Small Town in ~6 s) fed by this JSON instead of the old parser. Until
the `.spr` exists, no viewer can render Canary — but no `.dat` parsing
work remains.
