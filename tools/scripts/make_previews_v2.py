#!/usr/bin/env python3
"""Minimap preview renderer v2 for the TibiaMaps archive.

Fixes v1 (make_previews.py), which plotted ground tiles only on floor
z=7 with black void and first-tile-wins downsampling (median preview
65% black). v2 renders a proper Tibia-style minimap for EVERY floor:

  - Tile colour follows the client (OTClient Tile::getMinimapColorByte:
    topmost thing with a minimap colour wins), approximated from the
    8.60 items.otb: tier 2 = non-ground item with minimap colour and
    FLAG_ALWAYSONTOP (walls, trees, mountains, roofs, stairs), tier 1
    = ground, tier 3 = any other item with a minimap colour (holes,
    borders). Last item in the tile wins within a tier. Tiles whose
    items are all unknown to the 8.60 otb (newer maps) render grey.
  - Void is filled, never black: deep-water blue on z<=7 (surface and
    above), dark underground tone on z>7.
  - Dominant-colour (majority) downsampling to max 800px, via numpy
    bincount per output pixel, instead of first-tile-wins speckle.
  - One consistent framing bbox per map across all floors, so floors
    align when switching levels in the site modal. The bbox is the v1
    connected-component crop computed on cell counts summed over ALL
    floors: substantial underground areas outside the surface bbox are
    kept, remote specks/test patches are still dropped.

Output: site-previews-v2/<entry_id>/z<floor>.png plus manifest.json.
Resumable: entries already in the manifest with files on disk are
skipped unless --force; progress is checkpointed to
~/workspace/checkpoints/tibiamaps-previews-v2/state.jsonl.
"""

import argparse
import io
import subprocess
import json
import struct
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent))
import make_previews as v1  # archive handling, otb tree parser, constants

ARCHIVE_DIR = v1.ARCHIVE_DIR

# py7zr is not always installed (VM restarts wipe pip packages);
# route 7z through the workspace 7zz binary like v1 does for RAR.
def _list_7z_7zz(data: bytes):
    with tempfile.NamedTemporaryFile(suffix=".7z", delete=False) as tf:
        tf.write(data)
        tmp = Path(tf.name)
    try:
        return v1._list_rar(tmp)
    finally:
        tmp.unlink(missing_ok=True)


def _read_7z_7zz(data: bytes, name: str) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".7z", delete=False) as tf:
        tf.write(data)
        tmp = Path(tf.name)
    try:
        return v1._read_rar(tmp, name)
    finally:
        tmp.unlink(missing_ok=True)


try:
    import py7zr  # noqa: F401
except ImportError:
    v1._list_7z = _list_7z_7zz
    v1._read_7z = _read_7z_7zz

CATALOG = v1.CATALOG
ITEMS_OTB = v1.ITEMS_OTB
OUT_DIR = Path("/home/hatch/workspace/tibiamaps/site-previews-v2")
OLD_DIR = Path("/home/hatch/workspace/tibiamaps/site-previews")
CHECKPOINT_DIR = Path(
    "/home/hatch/workspace/checkpoints/tibiamaps-previews-v2")

MAX_SIDE = 800
WATER_FILL = (51, 102, 153)      # minimap colour 51, deep water
UNDERGROUND_FILL = (24, 20, 18)  # dark warm rock, not pure black
UNKNOWN_GREY = (96, 96, 96)
NO_COLOR_GREY = (128, 128, 128)
FLAG_ALWAYSONTOP = 1 << 13

# ------------------------------------------------------------ items.otb

# Per-id lookup tables (item ids are u16): packed rgb or -1, and tier.
COLOR = np.full(65536, -1, dtype=np.int32)
TIER = np.zeros(65536, dtype=np.int8)
KNOWN = np.zeros(65536, dtype=bool)
FLAGS = np.zeros(65536, dtype=np.int32)
FALLBACK_JSON = Path(__file__).parent / "minimap_fallback.json"


def _pack(rgb):
    return (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]


def load_items_otb(path: Path):
    data = path.read_bytes()
    root = v1._parse_otb_tree(data)
    for node in root[3]:
        group = node[0]
        props = v1._unescape(data[node[1]:node[2]])
        flags = struct.unpack_from("<I", props, 0)[0]
        i = 4
        server_id = client_id = None
        minimap = None
        while i + 3 <= len(props):
            attr = props[i]
            dlen = struct.unpack_from("<H", props, i + 1)[0]
            i += 3
            val = props[i:i + dlen]
            i += dlen
            if attr == 0x10 and dlen == 2:
                server_id = struct.unpack("<H", val)[0]
            elif attr == 0x11 and dlen == 2:
                client_id = struct.unpack("<H", val)[0]
            elif attr == 0x21 and dlen == 2:
                minimap = struct.unpack("<H", val)[0]
        rgb = v1.cube_rgb(minimap) if minimap is not None else None
        if group == 1:  # ground
            tier, col = 1, _pack(rgb or NO_COLOR_GREY)
        elif rgb is not None and flags & FLAG_ALWAYSONTOP:
            tier, col = 2, _pack(rgb)   # walls/trees/mountains/roofs
        elif rgb is not None:
            tier, col = 3, _pack(rgb)   # holes, borders, misc
        else:
            tier, col = 0, -1
        # Server id is authoritative (OTBM stores server ids). Client
        # id is only a fallback alias for old maps, and must never
        # overwrite a server-id entry: client ids collide with other
        # items' server ids, which greyed out most land in testing.
        rank = (0, 2, 3, 1)[tier]
        if server_id is not None:
            KNOWN[server_id] = True
            FLAGS[server_id] = flags
            if rank >= (0, 2, 3, 1)[TIER[server_id]]:
                TIER[server_id] = tier
                COLOR[server_id] = col
        if client_id is not None and not KNOWN[client_id]:
            KNOWN[client_id] = True
            TIER[client_id] = tier
            COLOR[client_id] = col
    # Fallback colours for items with no minimap colour in the otb/dat
    # (earth, blank water, many grounds/borders): sprite-average colour
    # quantized to the minimap cube, precomputed into
    # minimap_fallback.json from the Canary item/sprite tables.
    # Common items (loot/food) stay colourless so they don't speckle
    # the map; ground/always-on-top/blocking items get a colour.
    if FALLBACK_JSON.exists():
        fallback = json.loads(FALLBACK_JSON.read_text())
        for sid_s, mm in fallback.items():
            sid = int(sid_s)
            if sid >= 65536:
                continue
            rgb = v1.cube_rgb(mm)
            if rgb is None:
                continue
            if TIER[sid] == 1 and COLOR[sid] == _pack(NO_COLOR_GREY):
                COLOR[sid] = _pack(rgb)  # ground with no otb colour
            elif TIER[sid] == 0:
                if FLAGS[sid] & FLAG_ALWAYSONTOP:
                    TIER[sid] = 2
                    COLOR[sid] = _pack(rgb)
                elif FLAGS[sid] & 1:  # BLOCK_SOLID
                    TIER[sid] = 3
                    COLOR[sid] = _pack(rgb)
                else:
                    # colourless common item: keep colour available
                    # for the inline-ground case (C parser floors
                    # inline rank at ground level) via tier 3, but
                    # rank mapping puts tier 3 below ground, so it
                    # only shows when nothing coloured is present
                    TIER[sid] = 3
                    COLOR[sid] = _pack(rgb)
            KNOWN[sid] = True
    # Ground ids with no minimap colour and no sprite (blank
    # placeholders RME fills map area with, e.g. 490/491 around
    # continents) are void: leave them unrecorded so the water /
    # underground fill shows instead of a grey halo.
    grey = (TIER == 1) & (COLOR == _pack(NO_COLOR_GREY))
    TIER[grey] = 0
    COLOR[grey] = -1
    return int(KNOWN.sum())


# ------------------------------------------------------------ OTBM parse
# Parsing 431M tiles in Python takes hours, so tile extraction is a
# small C helper (otbm_minimap.c, compiled into the checkpoint dir).

HELPER_SRC = Path(__file__).parent / "otbm_minimap.c"
HELPER_BIN = CHECKPOINT_DIR / "otbm_minimap"
LOOKUP_BIN = CHECKPOINT_DIR / "lookup.bin"


def build_helper():
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    rank = np.zeros(65536, dtype=np.uint8)
    rank[TIER == 2] = 3
    rank[TIER == 1] = 2
    rank[TIER == 3] = 1
    with open(LOOKUP_BIN, "wb") as f:
        f.write(COLOR.astype("<i4").tobytes())
        f.write(rank.tobytes())
        f.write(KNOWN.astype(np.uint8).tobytes())
    if not HELPER_BIN.exists() or \
            HELPER_BIN.stat().st_mtime < HELPER_SRC.stat().st_mtime:
        subprocess.run(
            ["gcc", "-O2", "-o", str(HELPER_BIN), str(HELPER_SRC)],
            check=True)
    return HELPER_BIN


def parse_otbm(raw: bytes):
    """Run the C extractor. Returns (records_bytes, stats_dict)."""
    r = subprocess.run(
        [str(HELPER_BIN), str(LOOKUP_BIN), "-", "-"],
        input=raw, capture_output=True, timeout=1800)
    try:
        stats = json.loads(r.stderr.decode().strip().splitlines()[-1])
    except Exception:
        raise v1.OtbmError(
            f"extractor failed rc={r.returncode}: "
            f"{r.stderr[:200]!r}")
    if "error" in stats:
        raise v1.OtbmError(stats["error"])
    return r.stdout, stats


# ------------------------------------------------------------ render

def _crop_from_cells(cell_counts, total, full_min_x, full_min_y, cell,
                     full_max_x, full_max_y):
    """Connected-component crop given {(cx, cy): tile_count}."""
    marked = set(cell_counts)
    keep = set()
    if marked:
        seen, comps = set(), []
        for start in marked:
            if start in seen:
                continue
            stack = [start]
            seen.add(start)
            comp, mass = [], 0
            while stack:
                a, b = stack.pop()
                comp.append((a, b))
                mass += cell_counts[(a, b)]
                for da in (-1, 0, 1):
                    for db in (-1, 0, 1):
                        nb = (a + da, b + db)
                        if nb in marked and nb not in seen:
                            seen.add(nb)
                            stack.append(nb)
            comps.append((mass, comp))
        comps.sort(key=lambda t: t[0], reverse=True)
        thresh = max(1, int(0.01 * total))
        kept = [(m, c) for m, c in comps
                if m >= thresh or c is comps[0][1]]
        for _, comp in kept:
            keep.update(comp)
        if kept and kept[0][0] >= 0.80 * total:
            def bbox(cells_):
                return (min(c[0] for c in cells_), min(c[1] for c in cells_),
                        max(c[0] for c in cells_), max(c[1] for c in cells_))
            kx0, ky0, kx1, ky1 = bbox(keep)
            ax0, ay0, ax1, ay1 = bbox(kept[0][1])
            if (kx1 - kx0 + 1) * (ky1 - ky0 + 1) > \
                    4 * (ax1 - ax0 + 1) * (ay1 - ay0 + 1):
                keep = set(kept[0][1])
    if not keep:
        return full_min_x, full_min_y, full_max_x, full_max_y
    min_x = max(full_min_x, full_min_x + (min(c[0] for c in keep) - 1) * cell)
    max_x = min(full_max_x,
                full_min_x + (max(c[0] for c in keep) + 2) * cell - 1)
    min_y = max(full_min_y, full_min_y + (min(c[1] for c in keep) - 1) * cell)
    max_y = min(full_max_y,
                full_min_y + (max(c[1] for c in keep) + 2) * cell - 1)
    return min_x, min_y, max_x, max_y


def _component_bbox(xs, ys):
    """v1 connected-component crop on one floor's coordinates."""
    full_min_x, full_max_x = int(xs.min()), int(xs.max())
    full_min_y, full_max_y = int(ys.min()), int(ys.max())
    span = max(full_max_x - full_min_x, full_max_y - full_min_y) + 1
    cell = max(1, span // 200)
    cx = ((xs - full_min_x) // cell).astype(np.int64)
    cy = ((ys - full_min_y) // cell).astype(np.int64)
    cells, counts = np.unique(cx * 100000 + cy, return_counts=True)
    cell_counts = {(int(c) // 100000, int(c) % 100000): int(n)
                   for c, n in zip(cells, counts) if n >= 3}
    return _crop_from_cells(cell_counts, len(xs), full_min_x, full_min_y,
                            cell, full_max_x, full_max_y)


def render_floors(raw: bytes):
    """Return {z: (PIL image, tile_count)}, bbox. All floors share the
    same bbox and output size so level switching aligns."""
    a = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 8)
    z_all = a[:, 0].astype(np.int32)
    xs = a[:, 1].astype(np.int32) | (a[:, 2].astype(np.int32) << 8)
    ys = a[:, 3].astype(np.int32) | (a[:, 4].astype(np.int32) << 8)
    packed = (a[:, 5].astype(np.int32) << 16) | \
             (a[:, 6].astype(np.int32) << 8) | a[:, 7].astype(np.int32)
    # Framing: component crop of the default floor, unioned with the
    # crops of other floors carrying >=5% of its tiles (so substantial
    # underground areas stay in frame), unless that union balloons
    # past 4x the default crop area (remote test areas on other
    # floors), in which case the default floor framing wins. All
    # floors share the resulting bbox, so level switching aligns.
    floor_n = Counter(z_all.tolist())
    default_z = 7 if 7 in floor_n else max(floor_n, key=floor_n.get)
    sel_d = z_all == default_z
    min_x, min_y, max_x, max_y = _component_bbox(xs[sel_d], ys[sel_d])
    # per-floor crops from one shared cell-count pass
    full_min_x, full_min_y = int(xs.min()), int(ys.min())
    span = max(int(xs.max()) - full_min_x, int(ys.max()) - full_min_y) + 1
    cell = max(1, span // 200)
    cx = ((xs - full_min_x) // cell).astype(np.int64)
    cy = ((ys - full_min_y) // cell).astype(np.int64)
    keys, counts = np.unique(
        (z_all.astype(np.int64) * 100000 + cx) * 100000 + cy,
        return_counts=True)
    per_floor_cells = {}
    for key, n in zip(keys.tolist(), counts.tolist()):
        if n < 3:
            continue
        z = key // 10000000000
        c = key % 10000000000
        per_floor_cells.setdefault(z, {})[(c // 100000, c % 100000)] = n
    ux0, uy0, ux1, uy1 = min_x, min_y, max_x, max_y
    for z, n in floor_n.items():
        if z == default_z or n < 0.05 * floor_n[default_z]:
            continue
        cells = per_floor_cells.get(z, {})
        if not cells:
            continue
        a, b, c, d = _crop_from_cells(cells, n, full_min_x, full_min_y,
                                      cell, int(xs.max()), int(ys.max()))
        ux0, uy0 = min(ux0, a), min(uy0, b)
        ux1, uy1 = max(ux1, c), max(uy1, d)
    if (ux1 - ux0 + 1) * (uy1 - uy0 + 1) <= \
            4 * (max_x - min_x + 1) * (max_y - min_y + 1):
        min_x, min_y, max_x, max_y = ux0, uy0, ux1, uy1
    w, h = max_x - min_x + 1, max_y - min_y + 1
    scale = min(1.0, MAX_SIDE / max(w, h))
    out_w = max(1, round(w * scale))
    out_h = max(1, round(h * scale))
    inside = (xs >= min_x) & (xs <= max_x) & (ys >= min_y) & (ys <= max_y)
    ox = ((xs - min_x) * out_w // w).astype(np.int64)
    oy = ((ys - min_y) * out_h // h).astype(np.int64)
    # Palette-index colours: minimap cube colours encode directly as
    # r36+g6+b (0-215); the few non-cube colours (greys) get indices
    # from 216 up. Avoids a unique/sort over every record.
    r = (packed >> 16) & 255
    g = (packed >> 8) & 255
    b = packed & 255
    is_cube = (r % 51 == 0) & (g % 51 == 0) & (b % 51 == 0)
    color_idx = np.empty(len(packed), dtype=np.int64)
    color_idx[is_cube] = (r[is_cube] // 51) * 36 + \
        (g[is_cube] // 51) * 6 + (b[is_cube] // 51)
    palette = [v1.cube_rgb(i) for i in range(216)]
    if not is_cube.all():
        uniq, inv = np.unique(packed[~is_cube], return_inverse=True)
        color_idx[~is_cube] = 216 + inv
        palette += [(int(c) >> 16 & 255, int(c) >> 8 & 255,
                     int(c) & 255) for c in uniq]
    k = len(palette)
    images = {}
    for z in sorted(set(z_all.tolist())):
        sel = inside & (z_all == z)
        fill = WATER_FILL if z <= 7 else UNDERGROUND_FILL
        # index image: palette colours plus fill as extra index k
        idx_img = np.full(out_h * out_w, k, dtype=np.int32)
        if sel.any():
            pix = oy[sel] * out_w + ox[sel]
            if out_w * out_h * k <= 90_000_000:
                counts = np.bincount(pix * k + color_idx[sel],
                                     minlength=out_w * out_h * k)
                counts = counts.reshape(-1, k)
                best = counts.argmax(axis=1)
                has = counts.max(axis=1) > 0
                idx_img[has] = best[has]
            else:
                keys, cnts = np.unique(pix * k + color_idx[sel],
                                       return_counts=True)
                key_pix, key_col = keys // k, keys % k
                order = np.lexsort((-cnts, key_pix))
                first = np.ones(len(order), dtype=bool)
                first[1:] = key_pix[order][1:] != key_pix[order][:-1]
                win = order[first]
                idx_img[key_pix[win]] = key_col[win]
        idx_img = idx_img.reshape(out_h, out_w)
        if scale > 0.34 and out_w > 8 and out_h > 8:
            # Near-1:1 renders speckle (salt-and-pepper ground/water
            # variants, decor). A 3x3 majority filter gives the solid
            # land/water look of a real minimap; heavily downsampled
            # maps already majority-smooth in the binning above.
            padded = np.pad(idx_img, 1, mode="edge")
            neigh = np.stack([
                padded[dy:dy + out_h, dx:dx + out_w]
                for dy in range(3) for dx in range(3)])
            neigh.sort(axis=0)
            idx_img = neigh[4]  # median of 9 = majority for flat areas
        pal = palette + [fill]
        img = Image.fromarray(idx_img.astype(np.uint8), "P")
        flat = [c for rgb in pal for c in rgb]
        img.putpalette(flat + [0] * (768 - len(flat)))
        images[z] = (img, int(sel.sum()))
    return images, [min_x, min_y, max_x, max_y]


# ------------------------------------------------------------ driver

def render_entry(entry):
    folder = v1.entry_folder(entry)
    if folder is None:
        raise v1.OtbmError(f"entry folder not found: {entry['slug']!r}")
    assets = folder / "assets"
    if not assets.is_dir():
        raise v1.OtbmError("no assets/ folder")
    raw, label = v1.entry_otbm(assets)
    records, stats = parse_otbm(raw)
    del raw
    floor_counts = {int(z): n for z, n in stats["floors"].items()}
    images, bbox = render_floors(records)
    del records
    eid = int(entry["id"])
    out_dir = OUT_DIR / str(eid)
    out_dir.mkdir(parents=True, exist_ok=True)
    floors = []
    for z in sorted(images):
        img, tiles = images[z]
        rel = f"{eid}/z{z}.png"
        img.save(OUT_DIR / rel, optimize=True)
        floors.append({"z": z, "file": rel, "width": img.width,
                       "height": img.height, "tiles": tiles})
    default = 7 if 7 in images else max(
        floor_counts, key=lambda zz: floor_counts[zz])
    return {
        "id": eid,
        "default_floor": default,
        "floors": floors,
        "map_file": label,
        "map_width": stats["width"],
        "map_height": stats["height"],
        "bbox": bbox,
        "unknown_tiles": stats["unknown"],
        "total_tiles": stats["tiles"],
        "truncated_source": stats["truncated"],
    }


def contact_sheet(ids, path):
    """Old v1 preview vs new v2 default floor, side by side."""
    rows = []
    for eid in ids:
        old_p = OLD_DIR / f"{eid}.png"
        man = json.loads((OUT_DIR / "manifest.json").read_text())
        ent = next(e for e in man["entries"] if e["id"] == eid)
        new_p = OUT_DIR / next(f["file"] for f in ent["floors"]
                               if f["z"] == ent["default_floor"])
        cells = []
        for p, label in ((old_p, f"{eid} OLD"), (new_p, f"{eid} NEW z{ent['default_floor']}")):
            if p.exists():
                im = Image.open(p).convert("RGB")
                im.thumbnail((420, 420), Image.NEAREST)
            else:
                im = Image.new("RGB", (420, 200), (40, 40, 40))
            cell = Image.new("RGB", (420, 450), (24, 24, 24))
            cell.paste(im, ((420 - im.width) // 2, 24))
            ImageDraw.Draw(cell).text((8, 6), label, fill=(255, 255, 255))
            cells.append(cell)
        row = Image.new("RGB", (848, 450), (24, 24, 24))
        row.paste(cells[0], (0, 0))
        row.paste(cells[1], (428, 0))
        rows.append(row)
    sheet = Image.new("RGB", (848, 450 * len(rows)), (24, 24, 24))
    for i, row in enumerate(rows):
        sheet.paste(row, (0, 450 * i))
    sheet.save(path, optimize=True)
    return path


def _render_worker(entry):
    try:
        return render_entry(entry), None
    except Exception as e:
        return None, {"id": int(entry["id"]),
                      "title": entry.get("title"),
                      "error": f"{type(e).__name__}: {e}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", default="",
                    help="comma-separated entry ids")
    ap.add_argument("--contact", default="",
                    help="comma-separated ids for sample-contact.png")
    ap.add_argument("--jobs", type=int, default=1,
                    help="parallel worker processes (full run)")
    args = ap.parse_args()
    t0 = time.time()
    known = load_items_otb(ITEMS_OTB)
    print(f"items.otb: {known} known ids, "
          f"{int((TIER == 2).sum())} top-tier, "
          f"{int((TIER == 1).sum())} ground", flush=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    build_helper()
    state_path = CHECKPOINT_DIR / "state.jsonl"
    catalog = json.loads(CATALOG.read_text())
    entries = catalog["entries"]
    if args.only:
        want = {int(x) for x in args.only.split(",")}
        entries = [e for e in entries if int(e["id"]) in want]
    # resume from existing manifest
    prev, prev_fail = {}, {}
    man_path = OUT_DIR / "manifest.json"
    if man_path.exists() and not args.force:
        try:
            old = json.loads(man_path.read_text())
            for e in old.get("entries", []):
                if all((OUT_DIR / f["file"]).exists()
                       for f in e["floors"]):
                    prev[e["id"]] = e
            for f in old.get("failures", []):
                prev_fail[f["id"]] = f
            print(f"resuming: {len(prev)} entries kept", flush=True)
        except Exception:
            prev, prev_fail = {}, {}
    manifest, failures = [], []
    if args.jobs > 1 and not args.only:
        import multiprocessing as mp
        todo = [e for e in entries if int(e["id"]) not in prev]
        manifest = [prev[int(e["id"])] for e in entries
                    if int(e["id"]) in prev]
        done = len(manifest)
        with open(state_path, "a") as state, \
                mp.Pool(args.jobs) as pool:
            for result, failure in pool.imap_unordered(
                    _render_worker, todo, chunksize=1):
                done += 1
                if result is not None:
                    manifest.append(result)
                    state.write(json.dumps(
                        {"id": result["id"], "ok": True,
                         "floors": len(result["floors"])}) + "\n")
                else:
                    failures.append(failure)
                    state.write(json.dumps(
                        {"id": failure["id"], "ok": False,
                         "error": failure["error"]}) + "\n")
                state.flush()
                if done % 25 == 0 or done == len(entries):
                    print(f"[{done}/{len(entries)}] "
                          f"ok={len(manifest)} fail={len(failures)} "
                          f"{time.time() - t0:.0f}s", flush=True)
                    _write_manifest(man_path, manifest, failures,
                                    len(catalog["entries"]))
        manifest.sort(key=lambda e: e["id"])
        _write_manifest(man_path, manifest, failures,
                        len(catalog["entries"]))
        print(f"DONE: {len(manifest)} ok, {len(failures)} failures, "
              f"{time.time() - t0:.0f}s", flush=True)
        for f in failures:
            print(f"  FAIL {f['id']}: {f['error']}", flush=True)
        return
    with open(state_path, "a") as state:
        for i, entry in enumerate(entries, 1):
            eid = int(entry["id"])
            if eid in prev and not args.only:
                manifest.append(prev[eid])
                continue
            try:
                result = render_entry(entry)
                manifest.append(result)
                prev_fail.pop(eid, None)
                state.write(json.dumps(
                    {"id": eid, "ok": True,
                     "floors": len(result["floors"])}) + "\n")
            except Exception as e:
                failures.append({"id": eid, "title": entry.get("title"),
                                 "error": f"{type(e).__name__}: {e}"})
                state.write(json.dumps(
                    {"id": eid, "ok": False,
                     "error": failures[-1]["error"]}) + "\n")
            state.flush()
            if i % 25 == 0 or i == len(entries):
                print(f"[{i}/{len(entries)}] ok={len(manifest)} "
                      f"fail={len(failures)} "
                      f"{time.time() - t0:.0f}s", flush=True)
                # checkpoint manifest periodically (full runs only)
                if not args.only:
                    _write_manifest(man_path, manifest, failures,
                                    len(catalog["entries"]))
    if args.only:
        # merge sample results into the manifest without dropping others
        merged = {e["id"]: e for e in prev.values()}
        for e in manifest:
            merged[e["id"]] = e
        all_fail = [f for f in prev_fail.values()
                    if f["id"] not in merged]
        all_fail += failures
        _write_manifest(man_path, sorted(merged.values(),
                                         key=lambda e: e["id"]),
                        all_fail, len(catalog["entries"]))
    else:
        _write_manifest(man_path, manifest, failures,
                        len(catalog["entries"]))
    print(f"DONE: {len(manifest)} ok, {len(failures)} failures, "
          f"{time.time() - t0:.0f}s", flush=True)
    for f in failures:
        print(f"  FAIL {f['id']}: {f['error']}", flush=True)
    if args.contact:
        ids = [int(x) for x in args.contact.split(",")]
        p = contact_sheet(ids, OUT_DIR / "sample-contact.png")
        print(f"contact sheet: {p}", flush=True)


def _write_manifest(path, manifest, failures, total):
    # dedupe failures by id (retry runs re-report the same failure)
    seen = {}
    for f in failures:
        seen[f["id"]] = f
    failures = [seen[k] for k in sorted(seen)]
    import datetime
    path.write_text(json.dumps({
        "generated_at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(),
        "total_entries": total,
        "previews": len(manifest),
        "no_preview": len(failures),
        "entries": manifest,
        "failures": failures,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
