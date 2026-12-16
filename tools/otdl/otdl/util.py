from __future__ import annotations

import re
import unicodedata

_UNSAFE = re.compile(r"[^\w\s.\-()\[\]+]", re.UNICODE)
_SPACES = re.compile(r"\s+")
_DUP_UNDERSCORE = re.compile(r"_{2,}")


def safe_filename(name: str, fallback: str = "download", max_len: int = 150) -> str:
    """Turn anything (URL path, content-disposition, thread title) into a safe filename."""
    if not name:
        return fallback
    name = unicodedata.normalize("NFKC", str(name)).strip()
    # keep only the last path component, defeat traversal
    name = name.replace("\\", "/").split("/")[-1]
    if name in {"", ".", ".."}:
        return fallback
    if "%" in name:  # still urlencoded -> make it readable
        from urllib.parse import unquote

        name = unquote(name)
    name = _UNSAFE.sub("_", name)
    name = _DUP_UNDERSCORE.sub("_", name)
    name = _SPACES.sub(" ", name).strip(" .")
    if not name:
        return fallback
    if len(name) > max_len:
        stem, dot, ext = name.rpartition(".")
        if dot and len(ext) <= 8:
            keep = max_len - len(ext) - 1
            name = stem[:keep].rstrip(" .") + "." + ext
        else:
            name = name[:max_len].rstrip(" .")
    return name or fallback


def slugify(text: str, max_len: int = 80) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return (text[:max_len].strip("-") or "thread")


def human_bytes(n: int | None) -> str:
    if not n:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(n)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{n} B"


IMAGE_EXT = {"png", "jpg", "jpeg", "gif", "webp", "bmp", "svg", "avif", "ico"}


def attachment_extension(url: str) -> str:
    """XenForo attachment URLs end with ``<slug>-<ext>.<id>``, e.g. ``...-rar.95496``."""
    from urllib.parse import urlparse

    last = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    stem = last.rsplit(".", 1)[0]  # drop the numeric id
    if "-" not in stem:
        return ""
    return stem.rsplit("-", 1)[-1].lower()


def attachment_filename(url: str) -> str:
    """Recover a usable filename from an attachment URL (``...-rar.95496`` → ``….rar``)."""
    from urllib.parse import urlparse

    last = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    stem = last.rsplit(".", 1)[0]
    ext = attachment_extension(url)
    if ext and ext not in IMAGE_EXT:
        return safe_filename(f"{stem}.{ext}", fallback="")
    return safe_filename(last, fallback="")


def filename_from_url(url: str) -> str:
    from urllib.parse import unquote, urlparse

    path = urlparse(url).path
    return safe_filename(unquote(path.rsplit("/", 1)[-1]), fallback="")


def filename_from_disposition(header: str | None) -> str | None:
    if not header:
        return None
    # RFC 5987 filename*
    m = re.search(r"filename\*\s*=\s*([^']*)'[^']*'([^;]+)", header, re.I)
    if m:
        from urllib.parse import unquote

        return safe_filename(unquote(m.group(2).strip().strip('"')), fallback="") or None
    m = re.search(r'filename\s*=\s*"([^"]+)"', header, re.I) or re.search(
        r"filename\s*=\s*([^;]+)", header, re.I
    )
    if m:
        return safe_filename(m.group(1).strip(), fallback="") or None
    return None
