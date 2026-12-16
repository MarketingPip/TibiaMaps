"""Catalog: every thread becomes its own self-contained folder + markdown index.

Layout produced here::

    archive/
      CATALOG.md                     # master index (newest version first)
      catalog.json                   # machine-readable twin
      versions/8.60/README.md        # "markdown of maps" per client version
      forums/maps-50.md              # per-forum index
      versions/8.60/<entry-slug>/    # or forums/<slug>/<entry>/ (see plan())
        README.md
        assets/<files>
        bundle.zip                   # optional single-archive of assets
        assets.sha256

The entry folder is the unit of sharing: zip it, upload it, link it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import Thread, VersionInfo
from .util import human_bytes, safe_filename, slugify

KIND_ORDER = ("map", "datapack", "client", "distribution", "tool", "other")
KIND_LABEL = {
    "map": "Maps",
    "datapack": "Datapacks",
    "client": "Clients",
    "distribution": "Distributions",
    "tool": "Tools",
    "other": "Other",
}
KIND_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("map", ("map", "otbm", "rme", "remere", "mapping", "tracker")),
    ("client", ("client", "otclient", "nekiro", "mehah", "otcv", "otui")),
    ("datapack", ("datapack", "data pack", "otservbr", "canary", "global", "tfs", "distro")),
    ("distribution", ("server", "distro", "distribution", "source", "engine", "aac")),
    ("tool", ("tool", "editor", "assets", "script", "util")),
]


def version_slug(version: str, max_len: int = 24) -> str:
    """Folder-safe version name that keeps dots: ``8.60`` → ``8.60``."""
    text = (version or "unknown").strip().lower()
    text = re.sub(r"\s*[-–]\s*", "-", text)
    text = re.sub(r"[^a-z0-9.x\-]+", "-", text).strip("-")
    return (text[:max_len].strip("-") or "unknown")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def guess_kind(title: str, filenames: Iterable[str] = ()) -> str:
    """Best-effort category: what *is* this download? (maps get their own index)"""
    text = (title or "").lower()
    names = " ".join(f.lower() for f in filenames)
    for kind, hints in KIND_HINTS:
        if any(h in text for h in hints):
            return kind
    if ".otbm" in names or ".oTbm".lower() in names:
        return "map"
    for kind, hints in KIND_HINTS:
        if any(h in names for h in hints):
            return kind
    return "other"


@dataclass
class Entry:
    """One archived thread."""

    thread: Thread
    files: list[dict[str, Any]] = field(default_factory=list)
    failed: list[dict[str, Any]] = field(default_factory=list)
    kind: str = ""
    folder: str = ""

    def __post_init__(self) -> None:
        if not self.kind:
            self.kind = guess_kind(self.thread.title, [f.get("name", "") for f in self.files])

    @property
    def version_key(self) -> tuple[int, int]:
        return self.thread.vid.sort_key()

    @property
    def slug(self) -> str:
        tid = self.thread.id or "thread"
        return f"{tid}-{slugify(self.thread.slug or self.thread.title, 60)}"

    @property
    def bytes(self) -> int:
        return sum(int(f.get("bytes", 0) or 0) for f in self.files)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.thread.id,
            "title": self.thread.title,
            "url": self.thread.url,
            "thread_url": self.thread.url,
            "version": self.thread.version,
            "author": self.thread.author,
            "author_url": self.thread.author_url,
            "description": self.thread.description,
            "description_html": self.thread.description_html,
            "tags": list(self.thread.tags or []),
            "created_at": self.thread.created_at,
            "forum": self.thread.forum,
            "forum_slug": self.thread.forum_slug,
            "kind": self.kind,
            "slug": self.slug,
            "folder": self.folder,
            "files": self.files,
            "failed": self.failed,
            "bytes": self.bytes,
            "archived_at": _now(),
        }


# --------------------------------------------------------------------- layout
def entry_dir(root: str | Path, entry: Entry, group_by: str = "version") -> Path:
    root = Path(root)
    if group_by == "forum":
        parent = root / "forums" / slugify(entry.thread.forum_slug or entry.thread.forum or "unknown", 40)
    elif group_by == "flat":
        parent = root / "entries"
    else:
        parent = root / "versions" / version_slug(entry.thread.version)
    return parent / entry.slug


def _sha256(path: Path) -> str:
    sha = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            sha.update(chunk)
    return sha.hexdigest()


def write_entry_folder(
    root: str | Path,
    thread: Thread,
    files: list[dict[str, Any]],
    failed: list[dict[str, Any]] | None = None,
    bundle: bool = False,
    group_by: str = "version",
) -> Path:
    """Copy files into ``<entry>/assets``, write README + checksums (+ bundle.zip)."""
    section = Entry(thread=thread, files=files, failed=failed or [])
    out = entry_dir(root, section, group_by)
    assets = out / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    placed: list[dict[str, Any]] = []
    for f in section.files:
        src = Path(f.get("path") or "")
        if not src.exists():
            continue
        name = safe_filename(f.get("name") or src.name, fallback="download")
        dest = assets / name
        if dest.exists() and dest.stat().st_size == src.stat().st_size:
            if src.resolve() != dest.resolve():
                src.unlink(missing_ok=True)
        elif src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        sha = f.get("sha256") or _sha256(dest)
        placed.append({**f, "name": name, "path": str(dest), "bytes": dest.stat().st_size, "sha256": sha})

    section.files = placed
    sums = "\n".join(f"{f['sha256']}  {Path(f['path']).name}" for f in placed) + ("\n" if placed else "")
    (out / "assets.sha256").write_text(sums, encoding="utf-8")
    (out / "README.md").write_text(render_entry_readme(section, out), encoding="utf-8")
    (out / "entry.json").write_text(json.dumps(section.to_dict(), indent=2, ensure_ascii=False),
                                    encoding="utf-8")
    if bundle and placed:
        _write_bundle(out, placed)
    return out


def _write_bundle(out: Path, files: list[dict[str, Any]]) -> Path:
    target = out / "bundle.zip"
    tmp = out / ".bundle.zip.tmp"
    seen: set[str] = set()
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for f in files:
            path = Path(f["path"])
            if not path.exists():
                continue
            arc = path.name
            if arc in seen:  # same filename, different bytes → keep both
                stem, dot, ext = arc.rpartition(".")
                i = 2
                while arc in seen:
                    arc = f"{stem}-{i}.{ext}" if dot else f"{arc}-{i}"
                    i += 1
            seen.add(arc)
            zf.write(path, arcname=arc)
        readme = out / "README.md"
        if readme.exists():
            zf.write(readme, arcname="README.md")
        sums = out / "assets.sha256"
        if sums.exists():
            zf.write(sums, arcname="assets.sha256")
    os.replace(tmp, target)
    return target


def _rel(path: Path, start: Path) -> str:
    try:
        return Path(os.path.relpath(path, start)).as_posix()
    except ValueError:  # pragma: no cover - different drives
        return str(path)


def render_entry_readme(entry: Entry, folder: Path) -> str:
    t = entry.thread
    lines = [
        f"# {t.title or '(untitled)'}",
        "",
        f"**{t.version}** · {KIND_LABEL.get(entry.kind, entry.kind)} · "
        f"{len(entry.files)} file(s) · {human_bytes(entry.bytes)}",
        "",
        "| | |",
        "|---|---|",
        f"| Thread | {t.url} |",
        f"| Author | {t.author or '—'}{f' ({t.author_url})' if t.author_url else ''} |",
        f"| Forum | {t.forum or t.forum_slug or '—'} |",
        f"| Version | `{t.version}` |",
        f"| Started | {t.created_at or '—'} |",
        f"| Tags | {', '.join(t.tags) if t.tags else '—'} |",
        f"| Files | {len(entry.files)} ({human_bytes(entry.bytes)}) |",
        f"| Bundled | {'yes — `bundle.zip`' if (folder / 'bundle.zip').exists() else 'no'} |",
        "",
    ]
    if t.description:
        lines += ["## Description", "", t.description, ""]
    if entry.files:
        lines += ["## Files", "", "| File | Size | sha256 | Source |", "|---|--:|---|---|"]
        for f in entry.files:
            name = Path(f["path"]).name
            rel = _rel(Path(f["path"]), folder)
            lines.append(
                f"| [`{name}`]({rel}) | {human_bytes(int(f.get('bytes') or 0))} "
                f"| `{(f.get('sha256') or '')[:16]}…` | {f.get('source_url', '')} |"
            )
        lines += ["", "## Verify", "", "```bash", "sha256sum -c assets.sha256", "```", ""]
    else:
        lines += ["_No files were downloaded for this thread._", ""]

    if entry.failed:
        lines += ["## Links not collected", ""]
        by_state: dict[str, list[dict[str, Any]]] = {}
        for f in entry.failed:
            by_state.setdefault(f.get("state", "failed"), []).append(f)
        for state, items in sorted(by_state.items()):
            why = {
                "dead": "host says gone",
                "needs_login": "OTLand login required — rerun with cookies",
                "blocked": "JS/Cloudflare gate",
                "failed": "network/parse error",
                "skipped": "unsupported by design",
            }.get(state, state)
            lines.append(f"### {state} — _{why}_")
            lines.append("")
            for f in items:
                lines.append(f"- {f.get('url', '')} — {str(f.get('error', ''))[:160]}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------- catalog
def build_catalog(entries: Iterable[Entry]) -> dict[str, Any]:
    entries = list(entries)
    by_hash: dict[str, list[str]] = {}
    for e in entries:
        for f in e.files:
            if f.get("sha256"):
                by_hash.setdefault(f["sha256"], []).append(f"{e.slug}/{Path(f['path']).name}")
    duplicates = [
        {"sha256": sha, "copies": copies}
        for sha, copies in by_hash.items()
        if len(copies) > 1
    ]
    kinds: dict[str, int] = {}
    versions: dict[str, int] = {}
    for e in entries:
        kinds[e.kind] = kinds.get(e.kind, 0) + 1
        v = e.thread.version or "Unknown"
        versions[v] = versions.get(v, 0) + 1
    ordered = sorted(
        entries,
        key=lambda e: (e.version_key, e.thread.title.lower()),
        reverse=True,
    )
    total_bytes = sum(e.bytes for e in entries)
    return {
        "generated_at": _now(),
        "totals": {
            "entries": len(entries),
            "files": sum(len(e.files) for e in entries),
            "unique_files": len(by_hash),
            "bytes": total_bytes,
            "bytes_human": human_bytes(total_bytes),
            "duplicates": len(duplicates),
        },
        "kinds": kinds,
        "versions": versions,
        "duplicates": duplicates,
        "entries": [e.to_dict() for e in ordered],
    }


def _table_rows(entries: list[Entry], root: Path) -> list[str]:
    rows = ["| Version | Title | Kind | Files | Size | Download |", "|---|---|---|---|--:|---|"]
    for e in entries:
        folder = Path(e.folder) if e.folder else entry_dir(root, e)
        readme = folder / "README.md"
        # never emit a dangling relative link: fall back to the forum thread
        title_target = _rel(readme, root) if readme.exists() else (e.thread.url or "#")
        parts = []
        if readme.exists():
            parts.append(f"[folder]({_rel(folder, root)}/)")
        bundle = folder / "bundle.zip"
        if bundle.exists():
            parts.append(f"[zip]({_rel(bundle, root)})")
        if e.thread.url:
            parts.append(f"[thread]({e.thread.url})")
        title = (e.thread.title or "").replace("|", "\\|")
        rows.append(
            f"| `{e.thread.version}` | [{title}]({title_target}) "
            f"| {e.kind} | {len(e.files)} | {human_bytes(e.bytes)} | {' · '.join(parts)} |"
        )
    return rows


def write_indexes(root: str | Path, entries: Iterable[Entry], group_by: str = "version") -> dict[str, Any]:
    """Write CATALOG.md/catalog.json + per-version and per-forum markdown indexes."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    entries = list(entries)
    for e in entries:
        if not e.folder:
            e.folder = str(entry_dir(root, e, group_by))
    catalog = build_catalog(entries)
    catalog["group_by"] = group_by

    ordered = sorted(entries, key=lambda e: (e.version_key, e.thread.title.lower()), reverse=True)
    totals = catalog["totals"]
    lines = [
        "# OTLand download catalog",
        "",
        f"_{totals['entries']} entries · {totals['files']} files "
        f"({totals['unique_files']} unique) · {totals['bytes_human']} · generated {catalog['generated_at']}_",
        "",
    ]
    if not entries:
        lines += ["_No entries archived yet._", ""]
    else:
        lines += ["## Jump to", "", "| Version | Kind | Forum |", "|---|---|---|"]
        links = []
        for version, count in sorted(
            catalog["versions"].items(), key=lambda kv: VersionInfo(kv[0]).sort_key(), reverse=True
        ):
            links.append(f"[`{version}`](versions/{version_slug(version)}/README.md) ({count})")
        forum_links = [
            f"[{slug}](forums/{slugify(slug, 40)}.md)"
            for slug in sorted({e.thread.forum_slug or slugify(e.thread.forum or "unknown", 40)
                                for e in entries})
        ]
        kinds = ", ".join(
            f"{KIND_LABEL.get(k, k)} ({c})"
            for k, c in sorted(catalog["kinds"].items())
        )
        lines.append(f"| {' · '.join(links)} | {kinds} | {' · '.join(forum_links)} |")
        lines.append("")
        lines += ["", "## By version", ""]
        for version, count in sorted(
            catalog["versions"].items(), key=lambda kv: VersionInfo(kv[0]).sort_key(), reverse=True
        ):
            lines.append(
                f"- [`{version}`](versions/{version_slug(version)}/README.md) — {count} entries"
            )
        lines.append("")

        for kind in KIND_ORDER:
            group = [e for e in ordered if e.kind == kind]
            if not group:
                continue
            lines += [f"## {KIND_LABEL[kind]}", ""] + _table_rows(group, root) + [""]

        if catalog["duplicates"]:
            lines += [
                "## Duplicate payloads",
                "",
                "_Same sha256 on disk more than once — safe to prune the extras._",
                "",
            ]
            for dup in catalog["duplicates"]:
                lines.append(f"- `{dup['sha256'][:16]}…` → {', '.join(dup['copies'])}")
            lines.append("")

    (root / "CATALOG.md").write_text("\n".join(lines), encoding="utf-8")
    (root / "catalog.json").write_text(json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8")

    # per-version pages
    for version, _count in catalog["versions"].items():
        group = [e for e in ordered if (e.thread.version or "Unknown") == version]
        vdir = root / "versions" / version_slug(version)
        vdir.mkdir(parents=True, exist_ok=True)
        body = [
            f"# Version `{version}`",
            "",
            f"_{len(group)} entries · {human_bytes(sum(e.bytes for e in group))}_",
            "",
            "[← back to catalog](../../CATALOG.md)",
            "",
        ] + _table_rows(group, root) + [""]
        (vdir / "README.md").write_text("\n".join(body), encoding="utf-8")

    # per-forum pages
    forums: dict[str, list[Entry]] = {}
    for e in ordered:
        forums.setdefault(e.thread.forum_slug or slugify(e.thread.forum or "unknown", 40), []).append(e)
    fdir = root / "forums"
    if forums:
        fdir.mkdir(parents=True, exist_ok=True)
    for slug, group in forums.items():
        name = group[0].thread.forum or slug
        body = [
            f"# {name}",
            "",
            f"_{len(group)} entries · {human_bytes(sum(e.bytes for e in group))}_",
            "",
            "[← back to catalog](../CATALOG.md)",
            "",
        ] + _table_rows(group, root) + [""]
        (fdir / f"{slugify(slug, 40)}.md").write_text("\n".join(body), encoding="utf-8")

    return catalog


def entries_from_archive(root: str | Path) -> list[Entry]:
    """Rebuild catalog entries from existing per-entry ``entry.json`` files."""
    root = Path(root)
    out: list[Entry] = []
    for path in sorted(root.glob("**/entry.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        thread = Thread.from_dict({
            "id": data.get("id", ""), "url": data.get("url", ""), "title": data.get("title", ""),
            "version": data.get("version", "Unknown"), "author": data.get("author", ""),
            "author_url": data.get("author_url", ""),
            "description": data.get("description", ""),
            "description_html": data.get("description_html", ""),
            "tags": data.get("tags", []),
            "created_at": data.get("created_at", ""),
            "forum": data.get("forum", ""), "forum_slug": data.get("forum_slug", ""),
        })
        out.append(Entry(
            thread=thread,
            files=data.get("files", []),
            failed=data.get("failed", []),
            kind=data.get("kind", ""),
            folder=str(path.parent),
        ))
    return out
