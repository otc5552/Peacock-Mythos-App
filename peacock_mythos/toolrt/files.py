"""Files a turn produced, so the phone can list them and fetch one on demand.

The laptop makes the file - a Word document, a deck, a zip - and the phone only needs to
know it exists, what type it is and how big, before it decides to download. That is what
this store is: one folder of finished files with a listing and a resolver that refuses
to leave the folder, so a name from a request can never read something else.
"""

from __future__ import annotations

import mimetypes
import shutil
from pathlib import Path

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.config import ToolRuntimeConfig

#: bigger than this and the phone is told the size before anything is sent
LARGE_BYTES = 8 * 1024 * 1024

#: The types this runtime actually produces, answered before the platform is asked.
#: mimetypes guesses from the Windows registry, and a machine without Office installed has
#: no entry for a .docx, so a Word document was listed as application/octet-stream there and
#: the phone would not offer to open it. Anything this table has never heard of still goes
#: through mimetypes, so the table only decides the common cases.
KNOWN_TYPES = {
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".pdf": "application/pdf",
    ".zip": "application/zip",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".html": "text/html",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".apk": "application/vnd.android.package-archive",
}


def content_type(name: str) -> str:
    """What to call a file: the table first, then the platform, then the bare default."""
    known = KNOWN_TYPES.get(Path(name).suffix.lower())
    if known:
        return known
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


def store_dir(config: ToolRuntimeConfig) -> Path:
    if config.files_dir:
        return Path(config.files_dir).expanduser()
    return Path(config.log_dir).expanduser().parent / "files"


def _safe_name(name: str) -> str:
    """One flat name: no directories, no traversal, nothing that escapes the store."""
    return Path(name).name.replace("\x00", "").strip() or "file"


def publish(config: ToolRuntimeConfig, source: str | Path, *, name: str = "") -> Path | None:
    """Put a produced file in the store and return where it landed."""
    origin = Path(source).expanduser()
    if not origin.is_file():
        logger.debug("[toolrt] not publishing {}: it is not a file", origin)
        return None
    folder = store_dir(config)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / _safe_name(name or origin.name)
    if origin.resolve() != target.resolve():
        shutil.copy2(origin, target)
    return target


def listing(config: ToolRuntimeConfig) -> list[dict[str, object]]:
    """What the phone may show: name, type, size, and whether it is large."""
    folder = store_dir(config)
    if not folder.is_dir():
        return []
    out: list[dict[str, object]] = []
    for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file():
            continue
        size = path.stat().st_size
        out.append(
            {
                "id": path.name,
                "name": path.name,
                "bytes": size,
                "content_type": content_type(path.name),
                "large": size >= LARGE_BYTES,
            }
        )
    return out


def resolve(config: ToolRuntimeConfig, name: str) -> Path | None:
    """The file for a name, or None. A name can never point outside the store."""
    folder = store_dir(config).resolve()
    candidate = (folder / _safe_name(name)).resolve()
    if candidate.parent != folder or not candidate.is_file():
        return None
    return candidate


__all__ = [
    "KNOWN_TYPES",
    "LARGE_BYTES",
    "content_type",
    "listing",
    "publish",
    "resolve",
    "store_dir",
]
