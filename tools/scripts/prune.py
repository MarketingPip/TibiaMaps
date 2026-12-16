"""Prune run4/archive to maps only, per the maps-only rule.

Keep: .otbm/.otmm directly, archives containing .otbm/.otmm or .MAP
(old-format map files), and nested archives (a .rar of .rars — can't
prove no map inside without extracting; the nested names are maps).
Drop: .xml/.otb files, and archives with no map content (editors,
DAT/SPR, items, scripts, pictures, monster xmls).
Then rebuild bundle.zip for touched entries, drop empty entries,
rebuild the catalog and verify.
"""
import json, shutil, subprocess, sys, zipfile
from pathlib import Path

sys.path.insert(0, "/home/hatch/workspace/tibiamaps/run1/otdl")
from otdl.catalog import entries_from_archive, write_indexes

root = Path("/home/hatch/workspace/tibiamaps/run4/archive")
report = json.load(open("/home/hatch/workspace/tibiamaps/run4/prune-report.json"))
KEEP_OVERRIDES = {
    "Hell+Viper.zip",          # 436 old-format .MAP files — a map
    "Maps.rar",                # nested .rar files, map names
    "Kilmaresh+Issavi.rar",    # nested issavi.rar (map) + items.rar
}
for r in report:
    if r["name"] in KEEP_OVERRIDES:
        r["verdict"] = "keep"
        r["reason"] = "kept on review: " + ("old-format .MAP files" if "Viper" in r["name"] else "nested archives, map names inside")

dropped, kept = [], []
for r in report:
    if r["verdict"] == "keep":
        kept.append(r)
    else:
        dropped.append(r)
print(f"keep {len(kept)} files ({sum(x['bytes'] for x in kept)/1e6:.0f} MB), "
      f"drop {len(dropped)} files ({sum(x['bytes'] for x in dropped)/1e6:.0f} MB)")

versions = root / "versions"
touched_entries = set()
for r in dropped:
    asset = versions / r["file"]
    asset.unlink(missing_ok=True)
    touched_entries.add(r["entry"])
    # incoming copy, if any
    for inc in (root / "incoming").glob("*"):
        if inc.name == r["name"] or inc.name.replace(" ", "+") == r["name"]:
            inc.unlink(missing_ok=True)
print("dropped files removed from", len(touched_entries), "entries")

# For touched entries: update entry.json, rebuild bundle.zip, or drop the entry
for rel in sorted(touched_entries):
    entry = versions / rel
    ej = entry / "entry.json"
    if not ej.exists():
        continue
    d = json.loads(ej.read_text())
    d["files"] = [f for f in d["files"] if (entry / "assets" / f["name"]).exists()]
    if not d["files"]:
        shutil.rmtree(entry, ignore_errors=True)
        print("removed empty entry:", rel)
        continue
    ej.write_text(json.dumps(d, indent=2))
    # rebuild bundle.zip from remaining assets
    bundle = entry / "bundle.zip"
    bundle.unlink(missing_ok=True)
    assets = sorted((entry / "assets").iterdir())
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
        for a in assets:
            z.write(a, arcname=a.name)
        if (entry / "README.md").exists():
            z.write(entry / "README.md", arcname="README.md")
    # refresh assets.sha256
    import hashlib
    sums = []
    for a in assets:
        h = hashlib.sha256()
        with open(a, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        sums.append(f"{h.hexdigest()}  {a.name}")
    (entry / "assets.sha256").write_text("\n".join(sums) + "\n")

entries = entries_from_archive(root)
cat = write_indexes(root, entries, "version")
print("catalog after prune:", cat["totals"])
json.dump({"kept": kept, "dropped": dropped},
          open("/home/hatch/workspace/tibiamaps/run4/prune-result.json", "w"), indent=2)
