"""Decode the genuine Tibia 14.12 appearances.dat (protobuf) into the same
JSON schema as the datdump .dat dumps (canary1411.json), plus spriteIndices.

Uses the otclient's OWN schema (src/protobuf/appearances.proto) via the
standard Python protobuf library, and mirrors the otclient's own mapping
in ThingType::unserializeAppearance / applyAppearanceFlags (thingtype.cpp):
  bank -> ground + groundSpeed=waypoints; automap -> minimapColor;
  sprite_info.sprite_id list -> m_spritesIndex (with the multi-frame-group
  remap the client does); shift -> displacement; height -> elevation;
  light, lenshelp, and the flag set from applyAppearanceFlags.
Sprite pixel size per sprite id comes from catalog-content.json
(spritetype -> SpriteLayout table in spriteappearances.cpp).

Usage:
  python decode_appearances.py <appearances.dat> <catalog-content.json> <out.json>
The .proto must first be compiled into this dir:
  python -m grpc_tools.protoc -I<otclient-src/src/protobuf> \
      --python_out=. appearances.proto
"""
import json
import sys

# SpriteLayout -> (pixel width, pixel height); spriteappearances.cpp
LAYOUT_SIZES = [
    (32, 32), (32, 64), (64, 32), (64, 64),
    (32, 96), (32, 128), (32, 192), (32, 384),
    (64, 96), (64, 128), (64, 192), (64, 384),
    (96, 32), (96, 64), (96, 96), (96, 128), (96, 192), (96, 384),
    (128, 32), (128, 64), (128, 96), (128, 128), (128, 192), (128, 384),
    (192, 32), (192, 64), (192, 96), (192, 128), (192, 192), (192, 384),
    (384, 32), (384, 64), (384, 96), (384, 128), (384, 192), (384, 384),
]


def sheet_size_for_sprite(sprite_id, sheets):
    """sheets: list of (first, last, spritetype) sorted by first. Returns (w, h) px."""
    for first, last, layout in sheets:
        if first <= sprite_id <= last:
            return LAYOUT_SIZES[layout] if layout < len(LAYOUT_SIZES) else (32, 32)
    return (32, 32)


def s(v):
    """Protobuf string field: str normally, but bytes when the source has
    invalid UTF-8 (e.g. Latin-1 'ma\xeetre' in two descriptions)."""
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    return v


def flag(has, value=True):
    """Mirror datdump's setFlag: present -> bool value, absent -> 'none'."""
    return value if has else "none"


def appearance_to_entry(ap, category, sheets):
    f = ap.flags if ap.HasField("flags") else None
    has = lambda name: f is not None and f.HasField(name)
    entry = {"id": ap.id, "category": category}
    if ap.HasField("name"):
        entry["name"] = s(ap.name)
    else:
        entry["name"] = ""
    if ap.HasField("description"):
        entry["description"] = s(ap.description)

    # Frame groups: mirror unserializeAppearance (patterns = max across
    # groups after the client's remap; phases = sum of max(1, phases)).
    groups = []
    total_phases = 0
    for fg in ap.frame_group:
        si = fg.sprite_info
        phases = max(1, len(si.animation.sprite_phase)) if si.HasField("animation") else 1
        total_phases += phases
        groups.append({
            "px": si.pattern_width, "py": si.pattern_height,
            "pz": si.pattern_depth, "layers": si.layers,
            "phases": phases, "sprites": list(si.sprite_id),
        })
    if groups:
        px = max(g["px"] for g in groups)
        py = max(g["py"] for g in groups)
        pz = max(g["pz"] for g in groups)
        layers = max(g["layers"] for g in groups)
    else:
        px = py = pz = layers = 1

    # Sprite indices: client's m_spritesIndex, with the multi-frame-group
    # remap (smaller groups repeat their sprites, clamped per axis).
    # Flat layout inside a group (from the C++ remap formula):
    #   idx = (((a * pz + z) * py + y) * px + x) * layers + l
    if len(groups) == 1:
        sprite_indices = list(groups[0]["sprites"])
    else:
        sprite_indices = []
        for g in groups:
            per = g["px"] * g["py"] * g["pz"] * g["layers"]
            assert len(g["sprites"]) == g["phases"] * per, \
                f"id {ap.id}: sprite list {len(g['sprites'])} != {g['phases'] * per}"
            for a in range(g["phases"]):
                for z in range(pz):
                    for y in range(py):
                        for x in range(px):
                            for l in range(layers):
                                sx = min(x, g["px"] - 1)
                                sy = min(y, g["py"] - 1)
                                sz = min(z, g["pz"] - 1)
                                sl = min(l, g["layers"] - 1)
                                src = (((a * g["pz"] + sz) * g["py"] + sy)
                                       * g["px"] + sx) * g["layers"] + sl
                                sprite_indices.append(g["sprites"][src])

    # Size in 32px tiles, from the first sprite's sheet layout (client:
    # m_size = sheet->getSpriteSize() / spriteSize).
    if groups and groups[0]["sprites"]:
        sw, sh = sheet_size_for_sprite(groups[0]["sprites"][0], sheets)
    else:
        sw, sh = 32, 32
    entry["size"] = {"width": sw // 32, "height": sh // 32, "layers": layers}
    entry["patterns"] = {"x": px, "y": py, "z": pz}
    entry["animationPhases"] = total_phases
    entry["spriteIndices"] = sprite_indices

    if f is not None and f.HasField("shift"):
        entry["displacement"] = {"x": f.shift.x, "y": f.shift.y}
    else:
        entry["displacement"] = "none"

    if category == "items":
        entry["groundSpeed"] = f.bank.waypoints if has("bank") else "none"
        entry["elevation"] = f.height.elevation if has("height") else "none"
        if has("light"):
            entry["light"] = {"intensity": f.light.brightness, "color": f.light.color}
        else:
            entry["light"] = "none"
        entry["minimapColor"] = f.automap.color if has("automap") else "none"
        entry["lensHelp"] = f.lenshelp.id if has("lenshelp") else "none"

        fl = {}
        fl["floorChange"] = "none"  # .dat-only attr; appearances have none
        fl["ground"] = flag(has("bank"))
        fl["groundBorder"] = flag(has("clip") and f.clip)
        fl["onTop"] = flag(has("top"))
        fl["onBottom"] = flag(has("bottom"))
        fl["fullGround"] = flag(has("fullbank") and f.fullbank)
        fl["notWalkable"] = flag(has("unpass") and f.unpass)
        fl["notPathable"] = flag(has("avoid") and f.avoid)
        fl["blockProjectile"] = flag(has("unsight") and f.unsight)
        fl["container"] = flag(has("container") and f.container)
        fl["stackable"] = flag(has("cumulative") and f.cumulative)
        fl["forceUse"] = flag(has("forceuse") and f.forceuse)
        fl["multiUse"] = flag(has("multiuse") and f.multiuse)
        fl["writable"] = flag(has("write"))
        fl["writableOnce"] = flag(has("write_once"))
        fl["chargeable"] = "none"  # .dat-only attr
        fl["fluidContainer"] = flag(has("liquidcontainer") and f.liquidcontainer)
        fl["splash"] = flag(has("liquidpool") and f.liquidpool)
        fl["hasElevation"] = flag(has("height"))
        fl["hasDisplacement"] = flag(has("shift"))
        fl["hasLight"] = flag(has("light"))
        fl["notMoveable"] = flag(has("unmove") and f.unmove)
        fl["pickupable"] = flag(has("take") and f.take)
        fl["hangable"] = flag(has("hang") and f.hang)
        hook_s = hook_e = False
        if has("hook"):
            if f.hook.HasField("south"):
                hook_s = f.hook.south == 1  # HOOK_TYPE_SOUTH
                hook_e = f.hook.south == 2
            if f.hook.HasField("east"):
                hook_e = hook_e or f.hook.east == 2
                hook_s = hook_s or f.hook.east == 1
        fl["hookSouth"] = flag(has("hook") and hook_s)
        fl["hookEast"] = flag(has("hook") and hook_e)
        fl["rotateable"] = flag(has("rotate") and f.rotate)
        fl["dontHide"] = flag(has("dont_hide") and f.dont_hide)
        fl["translucent"] = flag(has("translucent") and f.translucent)
        fl["lyingCorpse"] = flag(has("lying_object") and f.lying_object)
        fl["animateAlways"] = flag(has("animate_always") and f.animate_always)
        fl["ignoreLook"] = flag(has("ignore_look") and f.ignore_look)
        fl["cloth"] = flag(has("clothes"))
        fl["market"] = flag(has("market"))
        fl["usable"] = flag(has("usable") and f.usable)
        fl["wrapable"] = flag(has("wrap") and f.wrap)
        fl["unwrapable"] = flag(has("unwrap") and f.unwrap)
        fl["wearOut"] = flag(has("wearout") and f.wearout)
        fl["clockExpire"] = flag(has("clockexpire") and f.clockexpire)
        fl["expire"] = flag(has("expire") and f.expire)
        fl["expireStop"] = flag(has("expirestop") and f.expirestop)
        fl["podium"] = flag(has("show_off_socket") and f.show_off_socket)
        fl["topEffect"] = flag(has("topeffect") and f.topeffect)
        fl["defaultAction"] = flag(has("default_action"))
        fl["decoKit"] = flag(has("deco_kit") and f.deco_kit)
        fl["opacity"] = "none"  # .dat-only wire attrs
        fl["wire150"] = "none"
        entry["flags"] = fl
        entry["opacityByte"] = "none"
        entry["wire150"] = "none"
    return entry


def main():
    import appearances_pb2

    dat_path, catalog_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    catalog = json.load(open(catalog_path))
    sheets = sorted(
        (s["firstspriteid"], s["lastspriteid"], s["spritetype"])
        for s in catalog if s.get("type") == "sprite")
    print(f"sheets: {len(sheets)}, max sprite id: {max(s[1] for s in sheets)}")

    apps = appearances_pb2.Appearances()
    with open(dat_path, "rb") as fh:
        apps.ParseFromString(fh.read())

    root = {
        "source": "appearances",
        "datSignature": 0,
        "contentRevision": 0,
        "clientVersion": 1412,
        "categories": {},
    }
    for attr, name in (("object", "items"), ("outfit", "creatures"),
                       ("effect", "effects"), ("missile", "missiles")):
        entries = []
        for ap in getattr(apps, attr):
            entries.append(appearance_to_entry(ap, name, sheets))
        entries.sort(key=lambda e: e["id"])
        root["categories"][name] = entries
        ids = [e["id"] for e in entries]
        print(f"{name}: {len(entries)} (id {min(ids) if ids else '-'}"
              f"-{max(ids) if ids else '-'})")
    with open(out_path, "w") as fh:
        json.dump(root, fh, indent=2)
    print("wrote", out_path)


if __name__ == "__main__":
    main()
