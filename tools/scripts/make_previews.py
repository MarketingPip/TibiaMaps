#!/usr/bin/env python3
"""Generate top-down minimap preview PNGs for the TibiaMaps archive.

Reads .otbm maps from ~/workspace/tibiamaps/run4/archive (514 entries),
renders one PNG per entry into ~/workspace/tibiamaps/site-previews/.

OTBM format, verified against the Forgotten Server source on disk
(~/workspace/forgottenserver-audit/forgottenserver-downgrade-1.8-8.60):
  - src/fileloader.h / fileloader.cpp: node tree, 0xFE START / 0xFF END /
    0xFD ESCAPE (next byte is literal). File starts with the 4-byte
    identifier "OTBM".
  - src/iomap.h: node types ROOTV1=1, MAP_DATA=2, TILE_AREA=4, TILE=5,
    ITEM=6, TILE_SQUARE=7, TILE_REF=8, HOUSETILE=14; root header
    {version u32, width u16, height u16, major u32, minor u32};
    TILE_AREA props {base_x u16, base_y u16, z u8};
    TILE props {x u8, y u8, ...attrs}; HOUSETILE adds u32 houseId after
    the coords; ITEM props start with the item id (u16).
  - src/mapcache.cpp parseBasicTile / parseBasicItemFromStream: the
    ground item of a tile is the item whose type isGroundTile(); the
    ground flag comes from items.otb (node type == ITEM_GROUP_GROUND).
  - src/items.cpp loadFromOtb + src/itemloader.h: in items.otb each
    item-def node's TYPE byte is its group (1 = GROUND), props are
    u32 flags then attributes (u8 id, u16 len, data); attr 0x10 server
    id, 0x11 client id, 0x21 minimap color (u16 index into the
    6x6x6 colour cube: idx = 36*r + 6*g + b, levels 0,51,102,153,204,255).

Ground colours therefore use the items.otb minimap colours (authentic
Tibia minimap palette). Items unknown to the bundled 8.60 items.otb
(post-8.60 items) are rendered in a distinct grey so newer maps still
get a usable preview.
"""

import hashlib
import io
import json
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageOps

ARCHIVE_DIR = Path("/home/hatch/workspace/tibiamaps/run4/archive")
OUT_DIR = Path("/home/hatch/workspace/tibiamaps/site-previews")
CATALOG = Path("/home/hatch/workspace/tibiamaps/upload/catalog.json")
ITEMS_OTB = Path(
    "/home/hatch/workspace/forgottenserver-audit/forgottenserver-downgrade-1.8-8.60"
    "/data/items/items.otb"
)

MAX_SIDE = 598          # content; +1px border each side -> max 600 total
BORDER = (16, 16, 16)
UNKNOWN_GROUND = (96, 96, 96)   # post-8.60 item, ground status unknown
NO_COLOR_GROUND = (128, 128, 128)  # ground with no minimap colour in items.otb
MAX_ARCHIVE_DEPTH = 3

# ---------------------------------------------------------------- items.otb

LEVELS = (0, 51, 102, 153, 204, 255)


def cube_rgb(idx: int):
    r, rem = divmod(idx, 36)
    g, b = divmod(rem, 6)
    if r > 5 or g > 5 or b > 5:
        return None
    return (LEVELS[r], LEVELS[g], LEVELS[b])


def _unescape(b: bytes) -> bytes:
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


def _parse_otb_tree(data: bytes):
    """Minimal OTB/OTBM node parser returning nested (type, props, children)."""
    marker = re.compile(rb"[\xfd\xfe\xff]")
    stack = []  # frames: [type, props_start, props_end, children]
    root = None
    skip_pos = -1
    for m in marker.finditer(data, 4):
        pos = m.start()
        if pos == skip_pos:
            continue
        byte = data[pos]
        if byte == 0xFD:
            skip_pos = pos + 1
            continue
        if byte == 0xFE:
            if stack and stack[-1][2] is None:
                stack[-1][2] = pos
            frame = [data[pos + 1], pos + 2, None, []]
            if stack:
                stack[-1][3].append(frame)
            else:
                root = frame
            stack.append(frame)
        else:  # 0xFF
            if not stack:
                break
            frame = stack.pop()
            if frame[2] is None:
                frame[2] = pos
            if not stack:
                root = frame
                break
    if root is None:
        raise ValueError("no root node")
    return root


def load_items_otb(path: Path):
    """Return (ground_color_by_id, known_non_ground_ids)."""
    data = path.read_bytes()
    if data[:4] not in (b"OTBI", b"\x00\x00\x00\x00"):
        raise ValueError(f"unexpected items.otb identifier {data[:4]!r}")
    root = _parse_otb_tree(data)
    ground = {}
    known = set()
    for node in root[3]:
        group = node[0]
        props = _unescape(data[node[1]:node[2]])
        i = 4  # skip u32 flags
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
        for ident in (server_id, client_id):
            if ident is None:
                continue
            known.add(ident)
            if group == 1:  # ITEM_GROUP_GROUND
                rgb = cube_rgb(minimap) if minimap is not None else None
                ground[ident] = rgb if rgb is not None else NO_COLOR_GROUND
    return ground, known


GROUND_COLOR, KNOWN_IDS = {}, set()

# ---------------------------------------------------------------- OTBM parse

MARKER_RE = re.compile(rb"[\xfd\xfe\xff]")
NODE_ROOT = 1
NODE_MAP_DATA = 2
NODE_TILE_AREA = 4
NODE_TILE = 5
NODE_ITEM = 6
NODE_TILE_SQUARE = 7
NODE_TILE_REF = 8
NODE_HOUSETILE = 14


class OtbmError(Exception):
    pass


def _read_escaped_u16(data: bytes, pos: int) -> int:
    """Read one little-endian u16 from props at pos, honouring 0xFD escapes."""
    b0 = data[pos]
    if b0 == 0xFD:
        b0 = data[pos + 1]
        pos += 1
    b1 = data[pos + 1]
    if b1 == 0xFD:
        b1 = data[pos + 2]
    return b0 | (b1 << 8)


def _read_escaped(data: bytes, pos: int, n: int) -> bytes:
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


def parse_otbm(data: bytes, rec_file):
    """Parse an .otbm file, streaming ground tiles to rec_file.

    Ground tiles are written as 8-byte records (z u8, x u16 LE,
    y u16 LE, r u8, g u8, b u8) instead of being kept in Python dicts:
    the biggest maps hold ~18M ground tiles, which as dict entries
    exhausts VM memory (the first full run was OOM-killed).
    Returns (header, floor_counts, stats) where header is
    (version, width, height) and floor_counts maps z -> ground tiles.
    Stats: {'tiles': int, 'ground': int, 'unknown': int,
            'tile_ref': int, 'tile_square': int}
    """
    if len(data) < 8 or data[:4] not in (b"OTBM", b"\x00\x00\x00\x00"):
        # the TFS loader (fileloader.cpp) accepts the "OTBM" identifier
        # and the all-NUL wildcard identifier used by RME/Canary saves
        raise OtbmError("not an OTBM file (bad identifier)")
    stats = {"tiles": 0, "ground": 0, "unknown": 0,
             "tile_ref": 0, "tile_square": 0, "truncated": False}
    header = None
    from collections import Counter
    floor_counts = Counter()
    ground_color = GROUND_COLOR
    known_ids = KNOWN_IDS
    rec_buf = bytearray()
    rec_write = rec_file.write

    # Frame: [type, props_start, props_end, extra]
    # extra: TILE_AREA -> (base_x, base_y, z) once props finalised
    #        TILE/HOUSETILE -> [first_item_id, ground_rgb_or_None]
    stack = []
    stack_append = stack.append
    stack_pop = stack.pop
    skip_pos = -1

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
                    elif len(stack) == 1 and header is None:
                        # root props are finalised when its first child
                        # starts: read the header here, not at root pop,
                        # so a file truncated mid-tree still yields the
                        # tiles parsed before the cut (entry 173864 is
                        # a 64 KB file cut off mid-tree)
                        raw = _read_escaped(data, top[1], 16)
                        if len(raw) >= 16:
                            header = struct.unpack_from("<IHH", raw, 0)
            typ = data[pos + 1]
            if typ == NODE_TILE_REF:
                stats["tile_ref"] += 1
            elif typ == NODE_TILE_SQUARE:
                stats["tile_square"] += 1
            if typ in (NODE_TILE, NODE_HOUSETILE):
                extra = [-1, None]
            else:
                extra = None
            stack_append([typ, pos + 2, None, extra])
        else:  # 0xFF
            if not stack:
                break
            frame = stack_pop()
            if frame[2] is None:
                frame[2] = pos
            typ = frame[0]
            if not stack:
                # root node: TFS does not check its type; RME/Canary
                # saves use type 0, older files type 1 (ROOTV1).
                # (The header is usually already read when the root's
                # props were finalised; this is the fallback.)
                if header is None:
                    raw = _read_escaped(data, frame[1], 16)
                    version, width, height = struct.unpack_from(
                        "<IHH", raw, 0)
                    header = (version, width, height)
                break
            if typ == NODE_ITEM:
                parent = stack[-1]
                if parent[0] in (NODE_TILE, NODE_HOUSETILE):
                    extra = parent[3]
                    if frame[2] - frame[1] >= 2:
                        iid = _read_escaped_u16(data, frame[1])
                        if extra[0] < 0:
                            extra[0] = iid
                        if extra[1] is None:
                            rgb = ground_color.get(iid)
                            if rgb is not None:
                                extra[1] = rgb
            elif typ in (NODE_TILE, NODE_HOUSETILE):
                parent = stack[-1]
                if parent[0] != NODE_TILE_AREA or parent[3] is None:
                    continue
                if frame[2] - frame[1] < 2:
                    continue
                bx, by, z = parent[3]
                # tile coords are 2 single bytes (x offset, y offset),
                # escape-aware: a 0xFD byte means the next byte is literal
                ps = frame[1]
                ox = data[ps]
                if ox == 0xFD:
                    ox = data[ps + 1]
                    ps += 1
                oy = data[ps + 1]
                if oy == 0xFD:
                    oy = data[ps + 2]
                x = bx + ox
                y = by + oy
                stats["tiles"] += 1
                first_id, ground_rgb = frame[3]
                # inline ITEM attributes in the tile props (rare):
                # props longer than the 2 coord bytes (6 for housetiles)
                inline_rgb = None
                inline_first = -1
                plen = frame[2] - frame[1]
                hdr = 6 if typ == NODE_HOUSETILE else 2
                if plen > hdr:
                    props = _unescape(data[frame[1]:frame[2]])
                    off = hdr
                    while off < len(props):
                        attr = props[off]
                        off += 1
                        if attr == 3:  # TILE_FLAGS
                            if off + 4 > len(props):
                                break
                            flags = struct.unpack_from("<I", props, off)[0]
                            off += 4
                            if flags & 0x40:
                                while off + 4 <= len(props):
                                    zid = struct.unpack_from(
                                        "<I", props, off)[0]
                                    off += 4
                                    if zid == 0:
                                        break
                        elif attr == 9:  # ITEM inline
                            if off + 2 > len(props):
                                break
                            iid = struct.unpack_from("<H", props, off)[0]
                            if inline_first < 0:
                                inline_first = iid
                            if inline_rgb is None:
                                inline_rgb = ground_color.get(iid)
                            break  # item attrs are opaque; stop here
                        else:
                            break
                if inline_first >= 0:
                    first_id = inline_first
                    if inline_rgb is not None:
                        ground_rgb = inline_rgb
                unknown = False
                if ground_rgb is None and first_id >= 0:
                    if first_id not in known_ids:
                        ground_rgb = UNKNOWN_GROUND
                        unknown = True
                if ground_rgb is not None:
                    r, g, b = ground_rgb
                    rec_buf += bytes((z, x & 0xFF, x >> 8,
                                      y & 0xFF, y >> 8, r, g, b))
                    if len(rec_buf) >= 1 << 22:
                        rec_write(bytes(rec_buf))
                        rec_buf.clear()
                    floor_counts[z] += 1
                    stats["ground"] += 1
                    if unknown:
                        stats["unknown"] += 1

    if rec_buf:
        rec_write(bytes(rec_buf))
    if stack:
        # file ended mid-tree (truncated .otbm): keep the tiles parsed
        # so far instead of failing outright
        stats["truncated"] = True
    if header is None:
        raise OtbmError("no root node / header found")
    version, width, height = header
    if version not in (0, 1, 2, 3, 4, 1337):
        # TFS 1.8 itself rejects >2, but the node layout (root header,
        # tile areas, tiles, items) is unchanged in the newer RME /
        # Canary / OTServBR saves that use versions 3-4, so parse
        # them. Version 0 is what old (7.x/8.x) RME saves wrote;
        # 1337 is the odd marker on one BudexOT map (its header
        # otherwise parses normally: 5000x5000, major 3, minor 19).
        raise OtbmError(f"unsupported OTBM version {version}")
    if not floor_counts:
        raise OtbmError("no ground tiles found")
    return header, floor_counts, stats


# ---------------------------------------------------------------- archives

def _list_zip(data: bytes):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return [(i.filename, i.file_size)
                for i in zf.infolist() if not i.is_dir()]


def _read_zip(data: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(name)


def _list_7z(data: bytes):
    import py7zr
    with py7zr.SevenZipFile(io.BytesIO(data), "r") as zf:
        return [(i.filename, i.uncompressed)
                for i in zf.list() if not i.is_directory]


def _read_7z(data: bytes, name: str) -> bytes:
    import py7zr
    with tempfile.TemporaryDirectory() as td:
        with py7zr.SevenZipFile(io.BytesIO(data), "r") as zf:
            zf.extract(targets=[name], path=td)
        p = Path(td) / name
        return p.read_bytes()


SEVENZZ = Path("/home/hatch/workspace/tools/7zz")


def _list_rar(path: Path):
    """List a RAR via 7-Zip (the apt-installed unrar was wiped by a VM
    restart; the workspace 7zz binary survives). Returns [(name, size)]."""
    r = subprocess.run([str(SEVENZZ), "l", str(path)],
                       capture_output=True, text=True, timeout=120,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise OtbmError(f"7zz l failed: {r.stderr.strip()[:200]}")
    out = []
    for ln in r.stdout.splitlines():
        parts = ln.split(None, 5)
        # listing rows: DATE TIME ATTR SIZE COMPRESSED NAME
        if len(parts) == 6 and parts[0][:4].isdigit() \
                and parts[3].isdigit():
            out.append((parts[5], int(parts[3])))
    if not out:
        raise OtbmError("7zz l found no files")
    return out


def _read_rar(path: Path, name: str) -> bytes:
    # stdin=DEVNULL: a password-protected entry makes 7zz wait for a
    # password on stdin forever; with stdin closed it fails fast
    # instead of hanging until the timeout (entries 281965, 132500)
    r = subprocess.run([str(SEVENZZ), "e", "-so", "-y", str(path), name],
                       capture_output=True, timeout=600,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise OtbmError(f"7zz e failed for {name!r}: "
                        f"{r.stderr[:200]!r}")
    return r.stdout


def _archive_kind(data: bytes):
    if data[:4] == b"PK\x03\x04":
        return "zip"
    if data[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if data[:4] == b"Rar!":
        return "rar"
    return None


def _list_archive_bytes(data: bytes):
    kind = _archive_kind(data)
    if kind == "zip":
        return "zip", _list_zip(data)
    if kind == "7z":
        return "7z", _list_7z(data)
    if kind == "rar":
        with tempfile.NamedTemporaryFile(suffix=".rar", delete=False) as tf:
            tf.write(data)
            tmp = Path(tf.name)
        try:
            return "rar", _list_rar(tmp)
        finally:
            tmp.unlink(missing_ok=True)
    return None, []


def _read_archive_bytes(data: bytes, kind: str, name: str) -> bytes:
    if kind == "zip":
        return _read_zip(data, name)
    if kind == "7z":
        return _read_7z(data, name)
    if kind == "rar":
        with tempfile.NamedTemporaryFile(suffix=".rar", delete=False) as tf:
            tf.write(data)
            tmp = Path(tf.name)
        try:
            return _read_rar(tmp, name)
        finally:
            tmp.unlink(missing_ok=True)
    raise OtbmError(f"unknown archive kind {kind!r}")


def find_otbm(data: bytes, depth=0):
    """Given archive bytes (or raw .otbm bytes), return (otbm_bytes, label).

    Recurses into nested archives up to MAX_ARCHIVE_DEPTH. Picks the
    largest .otbm by uncompressed size.
    """
    if data[:4] == b"OTBM":
        return data, None
    if depth > MAX_ARCHIVE_DEPTH:
        raise OtbmError("archive nesting too deep")
    kind, entries = _list_archive_bytes(data)
    if kind is None:
        raise OtbmError("not an OTBM file or a recognised archive")
    otbms = [(n, s) for n, s in entries if n.lower().endswith(".otbm")]
    if otbms:
        # largest by size; rar listings have no size -> extract all
        if all(s is not None for _, s in otbms):
            name = max(otbms, key=lambda t: t[1])[0]
            raw = _read_archive_bytes(data, kind, name)
            return raw, name
        best = None
        for name, _ in otbms:
            raw = _read_archive_bytes(data, kind, name)
            if best is None or len(raw) > len(best[0]):
                best = (raw, name)
        return best
    # no .otbm: look for a nested archive and recurse
    nested = [(n, s) for n, s in entries
              if n.lower().endswith((".zip", ".7z", ".rar"))]
    if not nested:
        raise OtbmError("archive contains no .otbm file")
    best = None
    for name, _ in nested:
        try:
            raw = _read_archive_bytes(data, kind, name)
            out = find_otbm(raw, depth + 1)
        except Exception:
            continue
        if best is None or len(out[0]) > len(best[0]):
            best = (out[0], f"{name} -> {out[1]}")
    if best is None:
        raise OtbmError("nested archives contain no .otbm file")
    return best


def entry_otbm(assets_dir: Path):
    """Find the map for one entry. Returns (otbm_bytes, label)."""
    candidates = []  # (size, label, path)
    for p in assets_dir.iterdir():
        if not p.is_file():
            continue
        low = p.name.lower()
        if low.endswith(".otbm"):
            candidates.append((p.stat().st_size, p.name, p))
    if candidates:
        size, label, path = max(candidates, key=lambda t: t[0])
        return path.read_bytes(), label
    archives = [p for p in assets_dir.iterdir()
                if p.is_file() and p.name.lower().endswith(
                    (".zip", ".7z", ".rar"))]
    if not archives:
        raise OtbmError("no .otbm file and no archive in assets/")
    best = None
    for ap in archives:
        try:
            raw, inner = find_otbm(ap.read_bytes())
        except Exception as e:
            last_err = e
            continue
        label = f"{ap.name} -> {inner}" if inner else ap.name
        if best is None or len(raw) > len(best[0]):
            best = (raw, label)
    if best is None:
        raise OtbmError(f"archives unreadable: {last_err}")
    return best


# ---------------------------------------------------------------- render

def render_from_records(rec_file, header, floor_counts):
    """Render the best floor to a PIL image from a record file object.

    Two sequential passes: first counts rows/columns on the chosen
    floor (for the mass trim), then fills the pixel buffer.
    Returns (img, info).
    """
    # prefer z=7 (Tibia surface), else the floor with most ground tiles
    if 7 in floor_counts and floor_counts[7]:
        z = 7
    else:
        z = max(floor_counts, key=lambda k: floor_counts[k])
    total = floor_counts[z]
    from collections import Counter
    row_counts = Counter()
    col_counts = Counter()
    rec_file.seek(0)
    while True:
        chunk = rec_file.read(1 << 22)
        if not chunk:
            break
        n = len(chunk) // 8 * 8
        for off in range(0, n, 8):
            if chunk[off] != z:
                continue
            x = chunk[off + 1] | (chunk[off + 2] << 8)
            y = chunk[off + 3] | (chunk[off + 4] << 8)
            row_counts[y] += 1
            col_counts[x] += 1
    # Component crop: world maps can carry a tiny remote patch (a test
    # area, a small island) or sparse specks thousands of tiles from
    # the main content, which stretches the bounding box into
    # mostly-empty space (Canary's raw bbox is 16979x16151 but ~99%
    # empty; entry 302704 spans 32627x31930 with the real world in
    # one corner). A plain mass trim cannot fix that: the specks can
    # hold more than the trim fraction in aggregate. Instead, grid the
    # floor, mark cells holding >=3 ground tiles, find 8-connected
    # components of marked cells, and keep the components holding >=1%
    # of the floor's tiles (always keeping the largest). Separate
    # substantial areas (two continents, several towns) are all kept;
    # remote specks drop out.
    full_min_x, full_max_x = min(col_counts), max(col_counts)
    full_min_y, full_max_y = min(row_counts), max(row_counts)
    full_w = full_max_x - full_min_x + 1
    full_h = full_max_y - full_min_y + 1
    cell = max(1, max(full_w, full_h) // 200)
    cell_counts = Counter()
    rec_file.seek(0)
    while True:
        chunk = rec_file.read(1 << 22)
        if not chunk:
            break
        n = len(chunk) // 8 * 8
        for off in range(0, n, 8):
            if chunk[off] != z:
                continue
            x = chunk[off + 1] | (chunk[off + 2] << 8)
            y = chunk[off + 3] | (chunk[off + 4] << 8)
            cell_counts[((x - full_min_x) // cell,
                         (y - full_min_y) // cell)] += 1
    marked = {c for c, n in cell_counts.items() if n >= 3}
    keep_cells = set()
    if marked:
        # 8-connected components of marked cells
        seen = set()
        comps = []
        for start in marked:
            if start in seen:
                continue
            stack = [start]
            seen.add(start)
            comp = []
            mass = 0
            while stack:
                cx, cy = stack.pop()
                comp.append((cx, cy))
                mass += cell_counts[(cx, cy)]
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        nb = (cx + dx, cy + dy)
                        if nb in marked and nb not in seen:
                            seen.add(nb)
                            stack.append(nb)
            comps.append((mass, comp))
        comps.sort(key=lambda t: t[0], reverse=True)
        thresh = max(1, int(0.01 * total))
        kept_comps = [(mass, comp) for mass, comp in comps
                      if mass >= thresh or comp is comps[0][1]]
        for mass, comp in kept_comps:
            keep_cells.update(comp)
        # Dominant-component rule: if one component holds >=80% of the
        # floor's tiles but the kept areas together span >4x its area
        # (a small faraway patch wrecking the framing, e.g. entry
        # 302704: a 7.5% sparse area 25000 tiles from the main world),
        # crop to that component alone. Two substantial separated
        # areas are unaffected (largest <80%).
        if kept_comps:
            m1, c1 = kept_comps[0]
            if m1 >= 0.80 * total:
                def _cell_bbox(cells):
                    cx0 = min(c[0] for c in cells)
                    cx1 = max(c[0] for c in cells)
                    cy0 = min(c[1] for c in cells)
                    cy1 = max(c[1] for c in cells)
                    return (cx0, cy0, cx1, cy1)
                kx0, ky0, kx1, ky1 = _cell_bbox(keep_cells)
                ax0, ay0, ax1, ay1 = _cell_bbox(c1)
                area_k = (kx1 - kx0 + 1) * (ky1 - ky0 + 1)
                area_1 = (ax1 - ax0 + 1) * (ay1 - ay0 + 1)
                if area_k > 4 * area_1:
                    keep_cells = set(c1)
    if keep_cells:
        min_cx = min(c[0] for c in keep_cells)
        max_cx = max(c[0] for c in keep_cells)
        min_cy = min(c[1] for c in keep_cells)
        max_cy = max(c[1] for c in keep_cells)
        # expand by one cell so kept areas are not clipped at the edge
        min_x = max(full_min_x, full_min_x + (min_cx - 1) * cell)
        max_x = min(full_max_x, full_min_x + (max_cx + 2) * cell - 1)
        min_y = max(full_min_y, full_min_y + (min_cy - 1) * cell)
        max_y = min(full_max_y, full_min_y + (max_cy + 2) * cell - 1)
    else:
        min_x, max_x = full_min_x, full_max_x
        min_y, max_y = full_min_y, full_max_y
    w = max_x - min_x + 1
    h = max_y - min_y + 1
    # Downsample DIRECTLY into the output-sized buffer. Rendering at
    # 1 px/tile first and resizing afterwards needs a w*h*3 buffer,
    # which for a world map spanning ~30000x30000 tiles is ~3 GB and
    # OOM-killed the run on entry 302704. Binning bounds the buffer
    # to ~600x600x3 no matter how large the map is.
    scale = min(1.0, MAX_SIDE / max(w, h))
    out_w = max(1, round(w * scale))
    out_h = max(1, round(h * scale))
    buf = bytearray(out_w * out_h * 3)
    kept = 0
    rec_file.seek(0)
    while True:
        chunk = rec_file.read(1 << 22)
        if not chunk:
            break
        n = len(chunk) // 8 * 8
        for off in range(0, n, 8):
            if chunk[off] != z:
                continue
            x = chunk[off + 1] | (chunk[off + 2] << 8)
            y = chunk[off + 3] | (chunk[off + 4] << 8)
            if not (min_x <= x <= max_x and min_y <= y <= max_y):
                continue
            # first ground tile wins the output pixel (ground colours
            # are never pure black, so black means "unset")
            ox = (x - min_x) * out_w // w
            oy = (y - min_y) * out_h // h
            o = (oy * out_w + ox) * 3
            if buf[o] == 0 and buf[o + 1] == 0 and buf[o + 2] == 0:
                buf[o] = chunk[off + 5]
                buf[o + 1] = chunk[off + 6]
                buf[o + 2] = chunk[off + 7]
            kept += 1
    img = Image.frombytes("RGB", (out_w, out_h), bytes(buf))
    img = ImageOps.expand(img, border=1, fill=BORDER)
    img = img.convert("P", palette=Image.ADAPTIVE, colors=32)
    info = {"map_width": header[1], "map_height": header[2],
            "floor": z, "tiles": kept,
            "bbox": [min_x, min_y, max_x, max_y],
            "content_size": [w, h]}
    return img, info


# ---------------------------------------------------------------- main

def entry_folder(entry):
    slug = entry["slug"]
    for vdir in (ARCHIVE_DIR / "versions").iterdir():
        cand = vdir / slug
        if cand.is_dir():
            return cand
    return None


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true",
                    help="re-render even if the preview PNG already exists")
    args = ap.parse_args()
    global GROUND_COLOR, KNOWN_IDS
    GROUND_COLOR, KNOWN_IDS = load_items_otb(ITEMS_OTB)
    print(f"items.otb: {len(GROUND_COLOR)} ground ids, "
          f"{len(KNOWN_IDS)} known ids", flush=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    catalog = json.loads(CATALOG.read_text())
    # resume: reuse the previous manifest so an interrupted run keeps
    # its results (manifest entries are re-verified against the PNGs)
    prev = {}
    prev_manifest = OUT_DIR / "manifest.json"
    if prev_manifest.exists() and not args.force:
        try:
            old = json.loads(prev_manifest.read_text())
            for e in old.get("entries", []):
                if (OUT_DIR / e["preview"]).exists():
                    prev[str(e["id"])] = e
            print(f"resuming: {len(prev)} existing previews kept", flush=True)
        except Exception:
            prev = {}
    manifest = []
    failures = []
    for i, entry in enumerate(catalog["entries"], 1):
        eid = str(entry["id"])
        if eid in prev:
            manifest.append(prev[eid])
            continue
        try:
            folder = entry_folder(entry)
            if folder is None:
                raise OtbmError(f"entry folder not found for slug "
                                f"{entry['slug']!r}")
            assets = folder / "assets"
            if not assets.is_dir():
                raise OtbmError("no assets/ folder")
            raw, label = entry_otbm(assets)
            # stream ground tiles to a temp record file (never hold
            # the whole map in Python objects: the biggest maps have
            # ~18M ground tiles and OOM the VM as dicts)
            with tempfile.TemporaryFile() as rec_file:
                header, floor_counts, stats = parse_otbm(raw, rec_file)
                del raw
                rec_file.flush()
                img, info = render_from_records(
                    rec_file, header, floor_counts)
            out_path = OUT_DIR / f"{eid}.png"
            img.save(out_path, optimize=True)
            manifest.append({
                "id": int(entry["id"]),
                "preview": f"{eid}.png",
                "width": img.width,
                "height": img.height,
                "map_file": label,
                "map_width": info["map_width"],
                "map_height": info["map_height"],
                "floor": info["floor"],
                "ground_tiles": info["tiles"],
                "unknown_ground_tiles": stats["unknown"],
                "total_tiles": stats["tiles"],
                "truncated_source": stats.get("truncated", False),
            })
        except Exception as e:
            failures.append({"id": entry["id"], "title": entry.get("title"),
                             "error": f"{type(e).__name__}: {e}"})
        if i % 25 == 0 or i == len(catalog["entries"]):
            print(f"[{i}/{len(catalog['entries'])}] ok={len(manifest)} "
                  f"fail={len(failures)}", flush=True)
    result = {
        "generated_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(),
        "total_entries": len(catalog["entries"]),
        "previews": len(manifest),
        "no_preview": len(failures),
        "entries": manifest,
        "failures": failures,
    }
    (OUT_DIR / "manifest.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False))
    print(f"DONE: {len(manifest)} previews, {len(failures)} failures", flush=True)
    for f in failures:
        print(f"  FAIL {f['id']}: {f['error']}", flush=True)


if __name__ == "__main__":
    main()
