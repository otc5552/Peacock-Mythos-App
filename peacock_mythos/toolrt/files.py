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
        guessed, _ = mimetypes.guess_type(path.name)
        out.append(
            {
                "id": path.name,
                "name": path.name,
                "bytes": size,
                "content_type": guessed or "application/octet-stream",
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


__all__ = ["LARGE_BYTES", "listing", "publish", "resolve", "store_dir"]
