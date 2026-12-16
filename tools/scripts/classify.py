import json, subprocess, sys, zipfile
from pathlib import Path
sys.path.insert(0, "/home/hatch/workspace/tibiamaps/run1/otdl")

def list_zip(p):
    try:
        with zipfile.ZipFile(p) as z:
            return [n for n in z.namelist()], None
    except Exception as e:
        return [], str(e)

def list_7z(p):
    import py7zr
    try:
        with py7zr.SevenZipFile(p, "r") as z:
            return [i.filename for i in z.list()], None
    except Exception as e:
        return [], str(e)

def list_rar(p):
    try:
        r = subprocess.run(["unrar", "lb", str(p)], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return [], r.stderr.strip()[:200] or f"unrar rc={r.returncode}"
        return [l for l in r.stdout.splitlines() if l.strip()], None
    except Exception as e:
        return [], str(e)

def has_map(names):
    return any(n.lower().endswith((".otbm", ".otmm")) for n in names)

root = Path("/home/hatch/workspace/tibiamaps/run4/archive/versions")
results = []
for f in sorted(root.rglob("assets/*")):
    if not f.is_file():
        continue
    ext = f.suffix.lower()
    entry = f.parent.parent
    rec = {"file": str(f.relative_to(root)), "name": f.name, "ext": ext,
           "bytes": f.stat().st_size, "entry": str(entry.relative_to(root))}
    if ext in (".otbm", ".otmm"):
        rec["verdict"] = "keep"; rec["reason"] = "direct map file"
    elif ext == ".zip":
        names, err = list_zip(f)
        rec["names"] = names[:10]
        rec["verdict"] = "keep" if has_map(names) else ("error" if err else "drop")
        rec["reason"] = err or ("contains .otbm" if has_map(names) else f"no .otbm in {len(names)} entries")
    elif ext == ".7z":
        names, err = list_7z(f)
        rec["names"] = names[:10]
        rec["verdict"] = "keep" if has_map(names) else ("error" if err else "drop")
        rec["reason"] = err or ("contains .otbm" if has_map(names) else f"no .otbm in {len(names)} entries")
    elif ext == ".rar":
        names, err = list_rar(f)
        rec["names"] = names[:10]
        rec["verdict"] = "keep" if has_map(names) else ("error" if err else "drop")
        rec["reason"] = err or ("contains .otbm" if has_map(names) else f"no .otbm in {len(names)} entries")
    else:
        rec["verdict"] = "drop"; rec["reason"] = f"not a map file ({ext})"
    results.append(rec)

from collections import Counter
print("verdicts:", Counter(r["verdict"] for r in results))
print("kept bytes:", sum(r["bytes"] for r in results if r["verdict"]=="keep"))
print("dropped bytes:", sum(r["bytes"] for r in results if r["verdict"]=="drop"))
print("error bytes:", sum(r["bytes"] for r in results if r["verdict"]=="error"))
print("drop by ext:", Counter(r["ext"] for r in results if r["verdict"]=="drop"))
print("error files:")
for r in results:
    if r["verdict"]=="error":
        print("  ", r["file"], "|", r["reason"])
print("dropped archive samples (no .otbm inside):")
n=0
for r in results:
    if r["verdict"]=="drop" and r["ext"] in (".zip",".rar",".7z") and n<15:
        print("  ", r["file"], "|", r["reason"], "| contents:", r.get("names"))
        n+=1
json.dump(results, open("/home/hatch/workspace/tibiamaps/run4/prune-report.json","w"), indent=2)
print("wrote run4/prune-report.json with", len(results), "files")
