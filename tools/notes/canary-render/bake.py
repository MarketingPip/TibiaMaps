"""Tile baker for the Canary map (entry 290897, 14.12).

Renders .otbm tiles to PNG using the item tables (canary1411.json for
ids <= 50288, canary1412.json for ids > 50288) and the sprite blobs
(spr_blob.bin from the 1411 .spr, sheet_blob.bin from the 15.25 sheets).

Rendering rules are the otclient's own (see RESULTS.md Part 2, and
tile.cpp Tile::draw / drawTop):
  - draw order = ground(0) -> groundBorder(1) -> onBottom(2) ->
    common items(5, reverse stack order) -> onTop(3, LAST, with a
    FRESH elevation accumulator of 0 -- drawTop resets drawElevation).
  - .dat multi-tile sub-sprite (w,h) lands on map tile
    (anchor_x - w, anchor_y - h) (thingtype.cpp loadTexture blits (w,h)
    at texture cell (sizeW-w-1, sizeH-h-1); draw places the texture
    top-left at dest + textureOffset - displacement - (size-1)*32).
  - blank water ground: the .otbm uses ids 4615-4620 (blank in every
    things source, immediately after real water 4609-4614) as water
    ground; they are rendered as 4609 (the 6 water phase-0 sprites
    are visually identical).
  - pattern (default rule, Item::updatePatterns): patternX = x % px,
    patternY = y % py, patternZ = z % pz. (Stackable/fluid/hangable
    use count/hook/fluid -> defaulted to pattern 0 here.)
  - sprite index (ThingType::getSpriteIndex): .dat path splits a
    multi-tile item into 32x32 sub-sprites (w,h); appearances path
    uses the whole (sw*32 x sh*32) image.
  - draw origin = tile origin - displacement - (size-1)*32px, minus
    accumulated elevation (drawn items raise later items on the tile).
  - phase 0 (static render).

Modes:
  tiles   -- full-res 256x256 chunk PNGs (8x8 tiles) for a region+floors,
             named <chunkX>_<chunkY>_<floor>.png (mapgen-proof layout).
  minimap -- downscaled overview PNG per floor (1px per SCALE tiles),
             coloured by minimapColor (ground first, else topmost item
             with a colour). Uses the 6x6x6 Tibia colour cube.

Usage:
  python bake.py tiles --region X0 Y0 X1 Y1 --floors 7 [--out DIR]
  python bake.py minimap --floors 7 [--out DIR] [--scale 4]
"""
import argparse
import json
import os
import pickle
import struct
import sys
import time
from collections import defaultdict

import numpy as np
from PIL import Image

BASE = os.path.dirname(os.path.abspath(__file__))
OTBM = os.path.join(BASE, "Canary Map", "canary.otbm")
ITEMS_PKL = os.path.join(BASE, "items_compact.pkl")
SPR_BLOB = os.path.join(BASE, "spr_blob.bin")
SPR_INDEX = os.path.join(BASE, "spr_blob_index.json")
SHEET_BLOB = os.path.join(BASE, "sheet_blob.bin")
SHEET_INDEX = os.path.join(BASE, "sheet_blob_index.json")

import re
MARKER_RE = re.compile(rb"[\xfd\xfe\xff]")
NODE_TILE_AREA = 4
NODE_TILE = 5
NODE_ITEM = 6
NODE_HOUSETILE = 14

LEVELS = (0, 51, 102, 153, 204, 255)

# Blank placeholder ids the .otbm uses as water ground (sprite [0], no
# flags, in the 14.11 .dat, the 14.12 appearances AND 8.60; they sit
# immediately after the real water ids 4609-4614 and are salt-and-peppered
# through real water). Rendered as water 4609 -- the 6 water phase-0
# sprites are visually identical (mean abs diff 0.00-1.68).
BLANK_WATER = {4615: 4609, 4616: 4609, 4617: 4609,
               4618: 4609, 4619: 4609, 4620: 4609}


def cube_rgb(idx):
    r, rem = divmod(idx, 36)
    g, b = divmod(rem, 6)
    if r > 5 or g > 5 or b > 5:
        return None
    return (LEVELS[r], LEVELS[g], LEVELS[b])


def _unescape(b):
    if 0xFD not in b:
        return b
    out = bytearray()
    i = 0
    while i < len(b):
        if b[i] == 0xFD:
            i += 1
            if i < len(b):
                out.append(b[i])
                i += 1
        else:
            out.append(b[i])
            i += 1
    return bytes(out)


def _read_escaped(data, pos, n):
    """Read n logical bytes from pos, honouring 0xFD escapes."""
    out = bytearray()
    i = pos
    while len(out) < n:
        b = data[i]
        if b == 0xFD:
            i += 1
            out.append(data[i])
            i += 1
        else:
            out.append(b)
            i += 1
    return bytes(out)


def _read_escaped_u16(data, pos):
    raw = _read_escaped(data, pos, 2)
    return raw[0] | (raw[1] << 8)


def walk_otbm(path):
    """Yield (x, y, z, [item ids in file order]) per tile, streaming."""
    data = open(path, "rb").read()
    stack = []
    skip_pos = -1
    # tile frame extra: [items list, inline_id or -1]
    for m in MARKER_RE.finditer(data, 4):
        pos = m.start()
        if pos == skip_pos:
            continue
        byte = data[pos]
        if byte == 0xFD:
            skip_pos = pos + 1
            continue
        if byte == 0xFE:
            if stack:
                top = stack[-1]
                if top[2] is None:
                    top[2] = pos
                    if top[0] == NODE_TILE_AREA:
                        raw = _read_escaped(data, top[1], 5)
                        top[3] = struct.unpack("<HHB", raw)
            typ = data[pos + 1]
            extra = [[], -1] if typ in (NODE_TILE, NODE_HOUSETILE) else None
            stack.append([typ, pos + 2, None, extra])
        else:  # 0xFF
            if not stack:
                break
            frame = stack.pop()
            if frame[2] is None:
                frame[2] = pos
            typ = frame[0]
            if not stack:
                break
            if typ == NODE_ITEM:
                parent = stack[-1]
                if parent[0] in (NODE_TILE, NODE_HOUSETILE):
                    if frame[2] - frame[1] >= 2:
                        iid = _read_escaped_u16(data, frame[1])
                        parent[3][0].append(iid)
            elif typ in (NODE_TILE, NODE_HOUSETILE):
                parent = stack[-1]
                if parent[0] != NODE_TILE_AREA or parent[3] is None:
                    continue
                if frame[2] - frame[1] < 2:
                    continue
                bx, by, z = parent[3]
                ps = frame[1]
                ox = data[ps]
                if ox == 0xFD:
                    ox = data[ps + 1]
                    ps += 1
                oy = data[ps + 1]
                if oy == 0xFD:
                    oy = data[ps + 2]
                x, y = bx + ox, by + oy
                items, inline_id = frame[3]
                # inline ITEM attr (9) in the tile props is the first item
                plen = frame[2] - frame[1]
                hdr = 6 if typ == NODE_HOUSETILE else 2
                if plen > hdr:
                    props = _unescape(data[frame[1]:frame[2]])
                    off = hdr
                    while off < len(props):
                        attr = props[off]
                        off += 1
                        if attr == 3:
                            if off + 4 > len(props):
                                break
                            flags = struct.unpack_from("<I", props, off)[0]
                            off += 4
                            if flags & 0x40:
                                while off + 4 <= len(props):
                                    zid = struct.unpack_from("<I", props, off)[0]
                                    off += 4
                                    if zid == 0:
                                        break
                        elif attr == 9:
                            if off + 2 > len(props):
                                break
                            inline_id = struct.unpack_from("<H", props, off)[0]
                            break
                        else:
                            break
                if inline_id >= 0:
                    items = [inline_id] + items
                yield x, y, z, items


class Sprites:
    def __init__(self):
        self.spr = np.memmap(SPR_BLOB, dtype=np.uint8, mode="r")
        self.spr_ids = json.load(open(SPR_INDEX))
        self.spr_pos = {sid: k for k, sid in enumerate(self.spr_ids)}
        self.sheet = np.memmap(SHEET_BLOB, dtype=np.uint8, mode="r")
        self.sheet_idx = {int(k): v for k, v in json.load(open(SHEET_INDEX)).items()}
        self._cache = {}

    def dat_sprite(self, sprite_id):
        """32x32 RGBA view for a .spr sprite id (or None if empty/missing)."""
        k = self.spr_pos.get(sprite_id)
        if k is None:
            return None
        a = self.spr[k * 4096:(k + 1) * 4096].reshape(32, 32, 4)
        return a

    def sheet_sprite(self, sprite_id):
        """(h, w, 4) RGBA view for a sheet sprite id (or None)."""
        ent = self.sheet_idx.get(sprite_id)
        if ent is None:
            return None
        n = ent["w"] * ent["h"] * 4
        return self.sheet[ent["offset"]:ent["offset"] + n].reshape(ent["h"], ent["w"], 4)


def composite(dst, sprite, dx, dy):
    """Alpha-composite sprite (h,w,4) onto dst (H,W,4) at (dx, dy) (top-left).
    Clipped to dst. Fast path for fully opaque sprites."""
    H, W = dst.shape[0], dst.shape[1]
    h, w = sprite.shape[0], sprite.shape[1]
    x0, y0 = max(dx, 0), max(dy, 0)
    x1, y1 = min(dx + w, W), min(dy + h, H)
    if x1 <= x0 or y1 <= y0:
        return
    sx0, sy0 = x0 - dx, y0 - dy
    sx1, sy1 = sx0 + (x1 - x0), sy0 + (y1 - y0)
    s = sprite[sy0:sy1, sx0:sx1].astype(np.uint16)
    d = dst[y0:y1, x0:x1].astype(np.uint16)
    sa = s[:, :, 3:4]
    if np.all(sa == 255):
        dst[y0:y1, x0:x1] = sprite[sy0:sy1, sx0:sx1]
        return
    # out = src*sa + dst*(1-sa); alpha channel likewise
    out = (s * sa + d * (255 - sa)) // 255
    dst[y0:y1, x0:x1] = out.astype(np.uint8)


def draw_item(img, px, py, iid, table, sprites, x, y, z, elev_acc):
    """Draw one item onto chunk image img at tile pixel (px, py).
    elev_acc: [accumulated elevation px] (mutated). Returns nothing."""
    d = table.get(iid)
    if d is None:
        return
    (src, npx, npy, npz, layers, phases, sw, sh, dispx, dispy,
     elev, mcolor, gspeed, prio, spr) = d
    patx = x % npx if npx > 1 else 0
    paty = y % npy if npy > 1 else 0
    patz = z % npz if npz > 1 else 0
    ox = px - dispx - (sw - 1) * 32
    oy = py - dispy - (sh - 1) * 32 - elev_acc[0]
    if src == 0:
        # .dat: sub-sprites (w,h); index formula with phase 0, layer 0.
        # Sub-sprite (w,h) lands on map tile (anchor-w, anchor-h):
        # loadTexture blits it at texture cell (sw-1-w, sh-1-h) and draw
        # places the texture top-left at ox,oy, so its chunk position is
        # ox + (sw-1-w)*32, oy + (sh-1-h)*32.
        base = (((patz * npy + paty) * npx + patx) * layers)
        for h in range(sh):
            for w in range(sw):
                idx = (base * sh + h) * sw + w
                if idx >= len(spr):
                    continue
                s = sprites.dat_sprite(spr[idx])
                if s is None or not np.any(s[:, :, 3]):
                    continue
                composite(img, s, ox + (sw - 1 - w) * 32, oy + (sh - 1 - h) * 32)
    else:
        idx = ((patz * npy + paty) * npx + patx) * layers
        if idx >= len(spr):
            return
        s = sprites.sheet_sprite(spr[idx])
        if s is None or not np.any(s[:, :, 3]):
            return
        composite(img, s, ox, oy)
    if elev:
        elev_acc[0] += elev


def draw_tile(img, x, y, z, items, table, sprites):
    """Draw one map tile (x, y, z) onto chunk image img.

    Order follows otclient Tile::draw (tile.cpp): ground(0) ->
    groundBorder(1) -> onBottom(2) -> common items(5, REVERSE stack
    order), all sharing one accumulated-elevation counter; then
    onTop items(3) LAST, with a FRESH elevation counter of 0
    (drawTop resets drawElevation). Unknown ids (the 195 gap) default
    to common priority 5. Blank water placeholder ids are rendered
    as water 4609 (see BLANK_WATER)."""
    DEFAULT = (0, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, -1, -1, 5, [])
    items = [BLANK_WATER.get(i, i) for i in items]
    # sort by stack priority (stable: file order within a priority)
    ordered = sorted(items, key=lambda i: table.get(i, DEFAULT)[13])
    px, py = (x % 8) * 32, (y % 8) * 32
    commons = [i for i in ordered if table.get(i, DEFAULT)[13] == 5]
    ontop = [i for i in ordered if table.get(i, DEFAULT)[13] == 3]
    rest = [i for i in ordered
            if table.get(i, DEFAULT)[13] not in (5, 3)]
    elev_acc = [0]
    for iid in rest:
        draw_item(img, px, py, iid, table, sprites, x, y, z, elev_acc)
    for iid in reversed(commons):
        draw_item(img, px, py, iid, table, sprites, x, y, z, elev_acc)
    elev_top = [0]
    for iid in ontop:
        draw_item(img, px, py, iid, table, sprites, x, y, z, elev_top)


def cmd_tiles(args):
    x0, y0, x1, y1 = args.region
    floors = args.floors
    outdir = args.out
    os.makedirs(outdir, exist_ok=True)
    table = pickle.load(open(ITEMS_PKL, "rb"))
    sprites = Sprites()
    chunks = {}  # (floor, cx, cy) -> uint8 (256,256,4)
    n_tiles = 0
    n_drawn = 0
    t0 = time.time()
    for x, y, z, items in walk_otbm(OTBM):
        if z not in floors or not (x0 <= x <= x1 and y0 <= y <= y1):
            continue
        n_tiles += 1
        cx, cy = x // 8, y // 8
        key = (z, cx, cy)
        img = chunks.get(key)
        if img is None:
            img = np.zeros((256, 256, 4), dtype=np.uint8)
            chunks[key] = img
        draw_tile(img, x, y, z, items, table, sprites)
        n_drawn += 1
        if n_tiles % 200000 == 0:
            print(f"  ...{n_tiles} tiles, {len(chunks)} chunks, {time.time()-t0:.0f}s", flush=True)
    print(f"tiles in region: {n_tiles} ({time.time()-t0:.0f}s); chunks: {len(chunks)}")
    total_bytes = 0
    for (z, cx, cy), img in sorted(chunks.items()):
        if not np.any(img[:, :, 3]):
            continue
        path = os.path.join(outdir, f"{cx}_{cy}_{z}.png")
        Image.fromarray(img, "RGBA").save(path, optimize=True)
        total_bytes += os.path.getsize(path)
    print(f"wrote {len(chunks)} chunk PNGs, {total_bytes/1048576:.1f} MB -> {outdir}")


def cmd_minimap(args):
    floors = args.floors
    scale = args.scale
    outdir = args.out
    os.makedirs(outdir, exist_ok=True)
    table = pickle.load(open(ITEMS_PKL, "rb"))
    # map bounds from the scan: X 1340-34143, Y 1643-33812
    X0, Y0, X1, Y1 = 1340, 1643, 34143, 33812
    W = (X1 - X0 + 1 + scale - 1) // scale
    H = (Y1 - Y0 + 1 + scale - 1) // scale
    imgs = {z: np.zeros((H, W, 3), dtype=np.uint8) for z in floors}
    t0 = time.time()
    n_tiles = 0
    for x, y, z, items in walk_otbm(OTBM):
        if z not in floors:
            continue
        n_tiles += 1
        # colour: ground's minimapColor first, else topmost item with one
        color = None
        for iid in items:
            d = table.get(iid)
            if d is None:
                continue
            if d[13] == 0 and d[11] >= 0:  # ground with colour
                color = cube_rgb(d[11])
                break
        if color is None:
            for iid in items:
                d = table.get(iid)
                if d is not None and d[11] >= 0:
                    color = cube_rgb(d[11])
                    break
        if color is None:
            continue
        img = imgs[z]
        img[(y - Y0) // scale, (x - X0) // scale] = color
        if n_tiles % 2000000 == 0:
            print(f"  ...{n_tiles} tiles, {time.time()-t0:.0f}s", flush=True)
    print(f"minimap tiles: {n_tiles} ({time.time()-t0:.0f}s)")
    for z, img in imgs.items():
        path = os.path.join(outdir, f"minimap_floor{z}_s{scale}.png")
        Image.fromarray(img, "RGB").save(path, optimize=True)
        print(f"  wrote {path} {os.path.getsize(path)/1048576:.1f} MB")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    t = sub.add_parser("tiles")
    t.add_argument("--region", nargs=4, type=int, required=True, metavar=("X0", "Y0", "X1", "Y1"))
    t.add_argument("--floors", type=lambda s: {int(v) for v in s.split(",")}, default={7})
    t.add_argument("--out", required=True)
    m = sub.add_parser("minimap")
    m.add_argument("--floors", type=lambda s: {int(v) for v in s.split(",")}, default={7})
    m.add_argument("--scale", type=int, default=4)
    m.add_argument("--out", required=True)
    args = ap.parse_args()
    if args.mode == "tiles":
        cmd_tiles(args)
    else:
        cmd_minimap(args)


if __name__ == "__main__":
    main()
