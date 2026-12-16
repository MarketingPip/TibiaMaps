"""Streaming scan of a large .otbm: distinct item ids, per-floor tile counts,
bounds. Adapted from make_previews.parse_otbm's marker loop (same node layout),
but collects ids instead of ground colours — memory-light for a 183 MB map."""
import json
import struct
import sys
from collections import Counter

sys.path.insert(0, '/home/hatch/workspace/tibiamaps')
import make_previews as mp

NODE_TILE_AREA = 4
NODE_TILE = 5
NODE_ITEM = 6
NODE_TILE_SQUARE = 7
NODE_TILE_REF = 8
NODE_HOUSETILE = 14


def scan(path):
    data = open(path, 'rb').read()
    print(f"read {len(data)} bytes", flush=True)
    if len(data) < 8 or data[:4] not in (b"OTBM", b"\x00\x00\x00\x00"):
        raise SystemExit("not an OTBM file")
    ids = Counter()
    tiles = 0
    floor_tiles = Counter()
    min_x, max_x, min_y, max_y = 10**9, -1, 10**9, -1
    stack = []
    stack_append = stack.append
    stack_pop = stack.pop
    skip_pos = -1
    header = None
    for m in mp.MARKER_RE.finditer(data, 4):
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
                        raw = mp._read_escaped(data, top[1], 5)
                        top[3] = struct.unpack("<HHB", raw)
                    elif len(stack) == 1 and header is None:
                        raw = mp._read_escaped(data, top[1], 16)
                        if len(raw) >= 16:
                            header = struct.unpack_from("<IHH", raw, 0)
            typ = data[pos + 1]
            stack_append([typ, pos + 2, None,
                          [-1, None] if typ in (NODE_TILE, NODE_HOUSETILE)
                          else (None if typ != NODE_TILE_AREA else None)])
            # tile-area extra is set when its props finalise (above);
            # initialise placeholder so index 3 exists
            if typ == NODE_TILE_AREA:
                stack[-1][3] = None
        else:  # 0xFF
            if not stack:
                break
            frame = stack_pop()
            if frame[2] is None:
                frame[2] = pos
            typ = frame[0]
            if not stack:
                if header is None:
                    raw = mp._read_escaped(data, frame[1], 16)
                    version, width, height = struct.unpack_from("<IHH", raw, 0)
                    header = (version, width, height)
                break
            if typ == NODE_ITEM:
                parent = stack[-1]
                if parent[0] in (NODE_TILE, NODE_HOUSETILE):
                    if frame[2] - frame[1] >= 2:
                        ids[mp._read_escaped_u16(data, frame[1])] += 1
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
                tiles += 1
                floor_tiles[z] += 1
                min_x, max_x = min(min_x, x), max(max_x, x)
                min_y, max_y = min(min_y, y), max(max_y, y)
                # inline ITEM attr (9) in tile props
                plen = frame[2] - frame[1]
                hdr = 6 if typ == NODE_HOUSETILE else 2
                if plen > hdr:
                    props = mp._unescape(data[frame[1]:frame[2]])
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
                                    zid = struct.unpack_from("<I", props, off)[0]
                                    off += 4
                                    if zid == 0:
                                        break
                        elif attr == 9:  # ITEM inline
                            if off + 2 > len(props):
                                break
                            ids[struct.unpack_from("<H", props, off)[0]] += 1
                            break
                        else:
                            break
    print(f"header (version,width,height): {header}")
    print(f"tiles: {tiles}  floors: {dict(sorted(floor_tiles.items()))}")
    print(f"bounds X {min_x}-{max_x}  Y {min_y}-{max_y}")
    print(f"distinct item ids: {len(ids)}  total item placements: {sum(ids.values())}")
    print(f"min id: {min(ids)}  max id: {max(ids)}")
    return ids


if __name__ == "__main__":
    ids = scan(sys.argv[1])
    out = sys.argv[2] if len(sys.argv) > 2 else None
    if out:
        json.dump({str(k): v for k, v in sorted(ids.items())}, open(out, 'w'))
        print(f"wrote {out}")
