"""On-disk archive: one folder per thread, files + manifest.json + a global index.

Layout::

    archive/
      index.json / index.md           # roll-up of everything (browsable)
      state.db                        # sqlite (resume/retry bookkeeping)
      incoming/                       # scratch space for in-flight downloads
      threads/
        distributions.18/             # forum slug
          270332-10-98-nightly-packages-of-the-forgotten-server/
            thread.json
            manifest.json
            notes.md                   # readable summary incl. failures
            files/<downloaded files>
            skipped/targets.json       # dead / login-walled / unsupported links
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import Candidate, Thread, thread_groups
from .util import human_bytes, safe_filename, slugify

INDEX_VERSION = 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Archive:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.threads_dir = self.root / "threads"
        self.files_root = self.root / "files"
        self.threads_dir.mkdir(parents=True, exist_ok=True)
        self.files_root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ paths
    def item_dir(self, thread: Thread) -> Path:
        forum = slugify(thread.forum_slug or thread.forum or "unknown", 40)
        name = f"{thread.id or slugify(thread.slug)}-{slugify(thread.slug or thread.title, 60)}"
        return self.threads_dir / forum / name

    # ------------------------------------------------------------------ write
    def record(
        self,
        thread: Thread,
        candidates: Iterable[Candidate],
        source_file: str | Path | None = None,
    ) -> Path:
        """Persist a thread + everything we know about its links. Idempotent."""
        cands = list(candidates)
        item = self.item_dir(thread)
        files_dir = item / "files"
        skipped_dir = item / "skipped"
        item.mkdir(parents=True, exist_ok=True)

        moved: list[dict[str, Any]] = []
        archived_hashes: dict[str, str] = {}
        for c in cands:
            if c.state not in ("done", "duplicate") or not c.path:
                continue
            src = Path(c.path)
            if not src.exists():
                continue
            if c.sha256 and c.sha256 in archived_hashes:
                c.state = "duplicate"
                c.path = archived_hashes[c.sha256]
                c.error = c.error or "identical to an earlier file in this thread"
                continue
            files_dir.mkdir(parents=True, exist_ok=True)
            from .util import filename_from_url

            name = safe_filename(
                c.filename or filename_from_url(c.url) or src.name, fallback="download"
            )
            dest = files_dir / name
            if dest.exists() and dest.stat().st_size == src.stat().st_size:
                if src.resolve() != dest.resolve():
                    src.unlink(missing_ok=True)
            elif src.resolve() != dest.resolve():
                if dest.exists():
                    dest.unlink()
                shutil.move(str(src), dest)
            c.path = str(dest)
            c.filename = dest.name
            if c.sha256:
                archived_hashes[c.sha256] = str(dest)
            moved.append(self._file_entry(c, dest))

        failed = [c for c in cands if c.state not in ("done", "duplicate")]
        if failed:
            skipped_dir.mkdir(parents=True, exist_ok=True)
            (skipped_dir / "targets.json").write_text(
                json.dumps([self._failed_entry(c) for c in failed], indent=2), encoding="utf-8"
            )

        manifest = {
            "archived_at": _now(),
            "thread": thread.to_dict(),
            "files": moved,
            "failed": [self._failed_entry(c) for c in failed],
            "candidates": [c.to_dict() for c in cands],
            "totals": {
                "candidates": len(cands),
                "downloaded": len(moved),
                "failed": len(failed),
                "bytes": sum(m.get("bytes", 0) for m in moved),
            },
        }
        (item / "thread.json").write_text(json.dumps(thread.to_dict(), indent=2), encoding="utf-8")
        (item / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        (item / "notes.md").write_text(self._notes(thread, cands, moved), encoding="utf-8")

        if source_file:
            sf = Path(source_file)
            if sf.exists() and sf.is_file():
                (item / "sources").mkdir(exist_ok=True)
                shutil.copy2(sf, item / "sources" / safe_filename(sf.name))
        return item

    @staticmethod
    def _file_entry(c: Candidate, path: Path) -> dict[str, Any]:
        return {
            "name": path.name,
            "path": str(path),
            "bytes": c.bytes_total or path.stat().st_size,
            "sha256": c.sha256,
            "content_type": c.content_type,
            "source_url": c.url,
            "host": c.host,
            "kind": c.kind,
            "version": c.thread_version,
            "thread_id": c.thread_id,
        }

    @staticmethod
    def _failed_entry(c: Candidate) -> dict[str, Any]:
        return {
            "url": c.url,
            "host": c.host,
            "kind": c.kind,
            "state": c.state,
            "error": c.error,
            "tried": c.tried,
            "label": c.label,
        }

    @staticmethod
    def _notes(thread: Thread, cands: list[Candidate], files: list[dict]) -> str:
        lines = [
            f"# {thread.title or '(untitled)'}",
            "",
            f"- Thread: {thread.url}",
            f"- Version: `{thread.version}`",
            f"- Author: {thread.author or 'unknown'}",
            f"- Forum: {thread.forum or thread.forum_slug or 'unknown'}",
            f"- Archived: {_now()}",
            "",
            "## Files",
            "",
        ]
        if files:
            for f in files:
                lines.append(f"- `{f['name']}` — {human_bytes(f['bytes'])} (sha256 `{f['sha256'][:16]}…`)")
                lines.append(f"  - from {f['source_url']}")
        else:
            lines.append("_No files could be downloaded._")
        dead = [c for c in cands if c.state != "done"]
        if dead:
            lines += ["", "## Links not downloaded", ""]
            for c in dead:
                lines.append(f"- [{c.state}] {c.url} — {c.error[:160]}")
            lines += [
                "",
                "> Dead / login-walled links are recorded on purpose: `needs_login`",
                "> targets can be retried with `--cookies` (a logged-in OTLand session).",
            ]
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------- index
    def rebuild_index(self) -> dict[str, Any]:
        threads: list[dict[str, Any]] = []
        totals = {"files": 0, "bytes": 0, "failed": 0}
        for manifest_path in sorted(self.threads_dir.glob("*/*/manifest.json")):
            try:
                m = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            t = m.get("thread", {})
            threads.append({
                "id": t.get("id"),
                "title": t.get("title"),
                "version": t.get("version"),
                "author": t.get("author"),
                "forum": t.get("forum"),
                "forum_slug": t.get("forum_slug"),
                "url": t.get("url"),
                "path": str(manifest_path.parent.relative_to(self.root)),
                "files": m.get("files", []),
                "totals": m.get("totals", {}),
            })
            totals["files"] += len(m.get("files", []))
            totals["bytes"] += int((m.get("totals") or {}).get("bytes", 0))
            totals["failed"] += len(m.get("failed", []))
        index = {
            "index_version": INDEX_VERSION,
            "generated_at": _now(),
            "totals": {**totals, "threads": len(threads), "bytes_human": human_bytes(totals["bytes"])},
            "threads": threads,
        }
        (self.root / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
        (self.root / "index.md").write_text(self._index_md(index), encoding="utf-8")
        return index

    @staticmethod
    def _index_md(index: dict[str, Any]) -> str:
        t = index["totals"]
        lines = [
            "# OTLand download archive",
            "",
            f"_{t['threads']} threads · {t['files']} files · {t['bytes_human']} · "
            f"{t['failed']} dead/login-walled links recorded_",
            "",
            "| Version | Thread | Files | Size |",
            "|---|---|---|--:|",
        ]
        for th in sorted(index["threads"], key=lambda x: (x.get("version") or "")):
            n = len(th.get("files") or [])
            size = human_bytes(int((th.get("totals") or {}).get("bytes", 0)))
            title = (th.get("title") or "").replace("|", "\\|")
            lines.append(f"| `{th.get('version')}` | [{title}]({th.get('url')}) | {n} | {size} |")
        return "\n".join(lines) + "\n"


def verify_archive(root: str | Path) -> dict[str, Any]:
    """Re-hash every archived file; report missing/corrupt entries."""
    import hashlib

    root = Path(root)
    checked = missing = corrupt = 0
    problems: list[dict[str, str]] = []
    manifests: list[Path] = sorted(root.glob("threads/*/*/manifest.json"))
    manifests += sorted(root.glob("**/entry.json"))  # current layout
    for manifest_path in manifests:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            problems.append({"manifest": str(manifest_path), "problem": "unreadable"})
            continue
        for entry in manifest.get("files", []):
            checked += 1
            path = Path(entry.get("path") or "")
            if not path.exists():
                missing += 1
                problems.append({"file": str(path), "problem": "missing"})
                continue
            sha = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    sha.update(chunk)
            if entry.get("sha256") and sha.hexdigest() != entry["sha256"]:
                corrupt += 1
                problems.append({"file": str(path), "problem": "sha256 mismatch"})
    report = {
        "checked": checked,
        "missing": missing,
        "corrupt": corrupt,
        "problems": problems,
        "clean": not problems,
    }
    (root / "verify.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
