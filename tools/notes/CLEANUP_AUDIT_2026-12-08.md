# TibiaMaps cleanup audit — 2026-12-08

Measured on disk 2026-12-08. `du` total for `~/workspace/tibiamaps`: **16G**
(main-chat report said 15G; difference is rounding / hardlink accounting).
Reclaimable figures below account for hardlinks: a file only frees space
when every link to its inode is inside the deleted set.

## Answer in one line

No — most of it is not needed. About **7.6 GB** can go with no loss to the
archive, the site, or the Canary render pipeline. The 3.6 GB of baked
Canary tiles are a separate call (they are stale after the 2026-12-08
reader fix and can be re-baked in ~1 h).

## Tier 1 — delete freely, ~7.6 GB reclaimable

| Path | Reclaimable | Why it is safe |
|---|---:|---|
| `map-tools/datdump-test/build/` | ~4.48 GB | vcpkg buildtrees + object files. The patched binary (`otclient-src/otclient`, 184 MB), patched source, JSON dumps and `BUILD.md` are kept. Rebuilding datdump from scratch would take 1–3 h again. |
| `map-tools/datdump-test/vcpkg/` | ~0.73 GB | vcpkg checkout + download cache. Re-clonable; only needed for a datdump rebuild. |
| eval clones: `tibia-leaflet-map`, `Tibia-Satellite-Cyclopedia-Map-Export`, `Interactive-map`, `otbm-render`, `datparserjs`, `otclient_mapgen` | ~0.97 GB | Evaluation clones, verdicts recorded in `MAP_TOOLS_EVAL.md`. Re-clonable from GitHub. Keep `ot-otbm` (264K) and `otbm2json-check` (912K) — the independent parsers. |
| `map-tools/canary-render/client-15.25.0a00a0.zip` + `client-14.12.95abf3.zip` | ~0.77 GB | Re-downloadable from dudantas/tibia-client releases (versions + sizes recorded in `canary-render/RESULTS.md`). Extracted appearances, sheets, catalogs and JSON dumps are kept. |
| `map-tools/canary-render/1411.zip` | ~0.10 GB | Duplicate of the extracted `1411/` things, which are kept. |
| `map-tools/mapgen-build/` | ~0.09 GB | Small Town proof build; proof + screenshots kept in `mapgen-proof/`. (Apparent 0.89 GB, mostly hardlinks into the mapgen clone.) |
| `venv/` + `site/node_modules/` | ~0.32 GB | Rebuildable environments. |
| `run4/archive/incoming/` | ~0.10 GB | Staging duplicates: all 607 files hash-identical to files in `run4/archive/versions/` (verified 2026-12-08). Most are hardlinks, so deleting frees little — but it removes a confusing second copy. |

## Tier 2 — your call

| Path | Reclaimable | Trade-off |
|---|---:|---|
| `map-tools/canary-render/tiles/` (58,918 PNGs) | ~3.77 GB | The contested floor-7 bake. Stale after the reader fix below; re-bake ~1 h from kept inputs. Deleting kills the local viewer until re-baked. Before/after evidence stays in `bug_hunt/`. |
| `map-tools/canary-render/1411/` (extracted .dat/.spr) | ~0.44 GB | Source things. The baker actually reads `spr_blob.bin` (272 MB, derived), so one of the two is insurance. Keep `1411/` if sprite regeneration/verification matters; keep only `spr_blob.bin` for pure re-bakes. |
| `map-tools/canary-render/Canary Map/canary.otbm` | ~0.17 GB | Extracted map; source `Canary+Map.7z` is in the archive. Convenience copy for the baker. |
| `canary1411.json` + `canary1412.json` | ~0.20 GB | Derived item tables; `items_compact.pkl` (3.2 MB) is what the baker reads. Keep if deleting the datdump build tree, since regenerating needs that build. |

## Keep — the actual product / evidence

- `run4/archive/versions/` + `upload/` — the map archive and site tree
  (hardlinked together; already uploaded to MarketingPip/TibiaMaps).
- `site/src`, `site/docs`, `site-previews/` — site source + previews.
- `extracted/otdl`, run logs, `run2/archive/threads.json` — collector + dataset.
- `map-tools/canary-render/`: `bake.py`, `items_compact.pkl`,
  `spr_blob.bin` + index, `sheet_blob.bin` + index, `RESULTS.md`,
  `bug_hunt/` (tests, before/after, region dumps), appearances/catalogs.
- `map-tools/datdump-test/`: `otclient-src/` (patched source + binary),
  `workdir/` (dumps + things), `BUILD.md`, `RESULTS.md`,
  `otclient-datdump-local.patch` (7,630 B, saved 2026-12-08;
  base commit def57c1550d8c85379b147d20adfe52a5318db16,
  origin github.com/opentibiabr/otclient).

## Progress note (2026-12-08)

The whole-region ot-otbm diff promised 2026-11-14 never completed
(ot-otbm loads the whole 183 MB map into a JS object tree and dies;
no output file, no process). The narrower independent check DID
complete 2026-11-15: `bug_hunt/raw_tile_check.py` (streaming parser,
no shared code with bake.py) read the raw .otbm for two bush tiles
and two crate tiles — exactly one ITEM attr each (4608 / 405), no
ground, no children. So the bushes/crates on black are in the map
data itself. Auditing the reader directly found a separate real
bug instead: `bake.py._read_escaped_u16` dropped the high byte of child
item ids whose low byte is 0xFD/0xFE/0xFF (OTBM escapes those bytes).
Fixed with a failing test first (`bug_hunt/test_bake_fixes.py`, now
8 passed). Region1 diff: 27 of 16,261 tiles had corrupted child ids
(e.g. 255 -> 11775, 254 -> 12286). Map-wide estimate from
`canary_first_ids.json`: 23,260 child placements (223 distinct ids)
were rendered as blank ids 253/254/255. This does not explain the
4608 bushes / 405 crates (those are inline first items, read correctly);
it is a separate, sparse corruption. Current `tiles/` bake predates
the fix. Fixed-reader region re-bake done 2026-12-08
(`bug_hunt/retest_tiles_fixed_reader/`, 273 chunks, 14.9 MB):
fully-black tiles 17 and <30%-filled 143, unchanged from the previous
retest; 10 of 273 chunks changed, 5,435 pixels total — exactly the
sparse child-id correction, no other drift.
