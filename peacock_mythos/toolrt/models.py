"""The model files: what is on disk, what is missing, and the pull that fixes it.

A person should never run a download by hand. ``models pull`` fetches the file from the
publisher's own repository, resumes where it stopped, shows how far along it is, and
checks the file before it puts it in place. The rename is the last step, so a pull that
dies halfway leaves a ``.part`` beside a file that is still known-good rather than a
truncated model the runtime would happily load.

Everything here is about files. Which model is *loaded* is the supervisor's business,
and which model *answers* is the router's.
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.config import ModelSpec, ToolRuntimeConfig

HF_BASE = "https://huggingface.co"
#: one chunk per read; small enough to report progress often, large enough to be fast
CHUNK = 1 << 20

Progress = Callable[[int, int], None]


class PullError(Exception):
    """The file did not arrive, or arrived wrong."""


@dataclass(frozen=True)
class ModelStatus:
    """One model as the machine sees it right now."""

    key: str
    base_model: str
    license: str
    path: str
    present: bool
    bytes_on_disk: int
    expected_bytes: int
    port: int
    purpose: str
    source: str

    def as_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "base_model": self.base_model,
            "license": self.license,
            "path": self.path,
            "present": self.present,
            "bytes_on_disk": self.bytes_on_disk,
            "expected_bytes": self.expected_bytes,
            "port": self.port,
            "purpose": self.purpose,
            "source": self.source,
        }


def human_bytes(count: int) -> str:
    """A size a person can read in one glance: 8.1 GB, not 8100000000.

    Decimal units, because that is how the publishers quote a model file: the coding
    model's Q4_K_M is 8.1 GB on its card, and the runtime should say the same number.
    """
    if count <= 0:
        return "0 B"
    value = float(count)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000
    return f"{value:.1f} TB"


class ModelStore:
    """The two model files, and the one operation that changes them."""

    def __init__(
        self,
        config: ToolRuntimeConfig,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.config = config
        self._transport = transport
        self._clock = clock

    # ---------------------------------------------------------------- reading

    def specs(self) -> dict[str, ModelSpec]:
        return self.config.model_specs()

    def status(self, key: str) -> ModelStatus:
        spec = self.config.spec(key)
        path = Path(spec.model_path).expanduser()
        present = path.is_file() and path.stat().st_size > 0
        size = path.stat().st_size if path.exists() else 0
        source = f"{HF_BASE}/{spec.source_repo}" if spec.source_repo else "a local file"
        return ModelStatus(
            key=spec.key,
            base_model=spec.base_model,
            license=spec.license,
            path=str(path),
            present=present,
            bytes_on_disk=size,
            expected_bytes=spec.size_bytes,
            port=spec.port,
            purpose=spec.purpose,
            source=source,
        )

    def statuses(self) -> list[ModelStatus]:
        return [self.status(key) for key in self.specs()]

    def verify(self, key: str) -> tuple[bool, str]:
        """Is the file there and the right size (and hash, when one is known)?"""
        spec = self.config.spec(key)
        path = Path(spec.model_path).expanduser()
        if not path.is_file():
            return False, f"{path} is not there"
        size = path.stat().st_size
        if spec.size_bytes and size != spec.size_bytes:
            return False, f"{path} is {human_bytes(size)}, expected {human_bytes(spec.size_bytes)}"
        if spec.sha256:
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for block in iter(lambda: handle.read(CHUNK), b""):
                    digest.update(block)
            if digest.hexdigest().lower() != spec.sha256.lower():
                return False, f"{path} does not match its recorded sha256"
        return True, f"{path} is {human_bytes(size)}"

    # ---------------------------------------------------------------- pulling

    def url(self, key: str) -> str:
        spec = self.config.spec(key)
        if not spec.source_repo or not spec.source_file:
            raise PullError(f"{key} has no download source in the config")
        return f"{HF_BASE}/{spec.source_repo}/resolve/main/{spec.source_file}"

    def pull(self, key: str, *, progress: Progress | None = None) -> Path:
        """Fetch the model file, resuming a stopped pull, and put it in place.

        The download goes to ``<file>.part`` and is renamed only after it passes the
        size check, so an interrupted pull can never leave a model that loads but
        answers badly.
        """
        spec = self.config.spec(key)
        target = Path(spec.model_path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        url = self.url(key)

        done = part.stat().st_size if part.exists() else 0
        headers = {"Range": f"bytes={done}-"} if done else {}
        logger.info("[toolrt] pulling {} from {}", key, url)

        with httpx.Client(
            transport=self._transport,
            follow_redirects=True,
            timeout=httpx.Timeout(60.0, read=120.0),
        ) as client:
            with client.stream("GET", url, headers=headers) as response:
                if response.status_code == 416:
                    # Nothing left to send: the part file is already the whole thing.
                    logger.info("[toolrt] {} is already complete in {}", key, part)
                elif response.status_code == 200 and done:
                    # The server ignored the range and started over; keep the truth.
                    logger.info("[toolrt] the server sent the whole file; starting again")
                    done = 0
                    part.unlink(missing_ok=True)
                elif response.status_code not in (200, 206):
                    raise PullError(f"{url} answered {response.status_code}")
                if response.status_code != 416:
                    total = _total_bytes(response, done)
                    mode = "ab" if done else "wb"
                    with part.open(mode) as handle:
                        for chunk in response.iter_bytes(CHUNK):
                            handle.write(chunk)
                            done += len(chunk)
                            if progress is not None:
                                progress(done, total)

        size = part.stat().st_size if part.exists() else 0
        if spec.size_bytes and size and size != spec.size_bytes:
            raise PullError(
                f"{part} came to {human_bytes(size)}, the config expects "
                f"{human_bytes(spec.size_bytes)}: not renaming a file that is the wrong size"
            )
        if size == 0:
            raise PullError(f"{url} sent nothing")
        os.replace(part, target)
        logger.info("[toolrt] {} is in place at {} ({})", key, target, human_bytes(size))
        return target


def _total_bytes(response: httpx.Response, already: int) -> int:
    """How big the whole file is, from the headers the server actually sent."""
    content_range = response.headers.get("content-range", "")
    if "/" in content_range:
        _, _, total = content_range.partition("/")
        if total.isdigit():
            return int(total)
    length = response.headers.get("content-length", "")
    if length.isdigit():
        return already + int(length)
    return 0


__all__ = ["ModelStatus", "ModelStore", "PullError", "human_bytes"]
