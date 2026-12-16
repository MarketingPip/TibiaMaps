#!/usr/bin/env python3
"""Bulk-upload ~/workspace/tibiamaps/upload/ to MarketingPip/TibiaMaps.

Uses the GitHub Git Data API via the same surrogate auth as
github_api.py (allowed host api.github.com only). Resumable: progress
is saved to upload-progress.json after every blob, and files already
in the repo with the same git blob sha are skipped. One commit at the
end, so the repo never sees a half-uploaded tree.

Prints progress lines; never prints credential values.
"""
import base64, hashlib, json, sys, time, urllib.request, urllib.error
from pathlib import Path

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request

OWNER, REPO, BRANCH = "MarketingPip", "TibiaMaps", "main"
ROOT = Path("/home/hatch/workspace/tibiamaps/upload")
PROGRESS = Path("/home/hatch/workspace/tibiamaps/upload-progress.json")
BASE = f"https://api.github.com/repos/{OWNER}/{REPO}"


def api(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(6):
        # Build the request fresh on every attempt: reusing a request
        # object across retries risked a stale/duplicated Authorization
        # header, which matches the 401-then-404 pattern seen at blobs
        # 51, 750 and 1400.
        req = urllib.request.Request(BASE + path, data=data, method=method)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if data:
            req.add_header("Content-Type", "application/json")
        add_surrogate_to_request(req, "custom.github-api", allowed_hosts=["api.github.com"])
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:300]
            # 401/404s from the credential surrogate have proven
            # transient (runs died at blobs 51, 750, 1400, then auth
            # worked again immediately); retry with a fresh surrogate
            # and backoff.
            if e.code in (401, 403, 404, 429, 502, 503) and attempt < 5:
                wait = 10 * (attempt + 1)
                print(f"  retry {method} {path}: HTTP {e.code}, waiting {wait}s", flush=True)
                time.sleep(wait)
                continue
            raise RuntimeError(f"{method} {path} -> HTTP {e.code}: {msg}")
        except (TimeoutError, urllib.error.URLError) as e:
            if attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            raise


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def main():
    files = sorted(p for p in ROOT.rglob("*") if p.is_file())
    print(f"{len(files)} files under upload/", flush=True)

    # Existing repo tree (one call, recursive) to skip unchanged files.
    ref = api("GET", f"/git/ref/heads/{BRANCH}")
    head_sha = ref["object"]["sha"]
    tree = api("GET", f"/git/trees/{head_sha}?recursive=1")
    existing = {t["path"]: t["sha"] for t in tree.get("tree", []) if t["type"] == "blob"}
    print(f"repo already has {len(existing)} blobs at HEAD {head_sha[:8]}", flush=True)

    progress = json.loads(PROGRESS.read_text()) if PROGRESS.exists() else {}
    blobs = progress.get("blobs", {})
    done = 0
    for i, p in enumerate(files):
        rel = str(p.relative_to(ROOT))
        data = p.read_bytes()
        want = git_blob_sha(data)
        if existing.get(rel) == want:
            blobs[rel] = want
            done += 1
            continue
        if blobs.get(rel) == want:
            done += 1
            continue
        b64 = base64.b64encode(data).decode()
        res = api("POST", "/git/blobs", {"content": b64, "encoding": "base64"})
        blobs[rel] = res["sha"]
        # Pace the blob POSTs: the runs that died (blobs 51, 750, 1400)
        # all followed sustained rapid-fire POSTs.
        time.sleep(0.3)
        done += 1
        if done % 25 == 0:
            PROGRESS.write_text(json.dumps({"blobs": blobs}))
            print(f"[{done}/{len(files)}] blobs uploaded ({rel})", flush=True)
    PROGRESS.write_text(json.dumps({"blobs": blobs}))
    print(f"all blobs ready: {len(blobs)}", flush=True)

    # Build nested trees bottom-up.
    def build(dirpath: str) -> str:
        entries = []
        for child in sorted(ROOT.joinpath(dirpath).iterdir()) if dirpath else sorted(ROOT.iterdir()):
            rel = f"{dirpath}/{child.name}" if dirpath else child.name
            if child.is_dir():
                entries.append({"path": child.name, "mode": "040000", "type": "tree",
                                "sha": build(rel)})
            else:
                entries.append({"path": child.name, "mode": "100644", "type": "blob",
                                "sha": blobs[rel]})
        res = api("POST", "/git/trees", {"tree": entries})
        return res["sha"]

    root_tree = build("")
    commit = api("POST", "/git/commits", {
        "message": "Add GitHub Pages archive site: browse/search 514 maps with 510 rendered previews",
        "tree": root_tree,
        "parents": [head_sha],
    })
    api("PATCH", f"/git/refs/heads/{BRANCH}", {"sha": commit["sha"]})
    print(f"committed {commit['sha'][:12]} -> {BRANCH}", flush=True)
    PROGRESS.write_text(json.dumps({"blobs": blobs, "commit": commit["sha"]}))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
