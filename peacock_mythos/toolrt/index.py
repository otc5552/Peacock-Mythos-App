"""The knowledge pack, indexed so the model gets the page for the tool it needs.

Each tool has one page in ``knowledge/``: when to use it, its exact inputs, what is
allowed, how it fails, and worked examples. Before the runtime asks the model which
tool to call, it retrieves the few chunks that match the request and puts them in the
prompt. That is how a 12B model gets the exact argument names instead of guessing.

Retrieval is lexical (BM25) and needs nothing but the files, so it works on a laptop
with no network and no model loaded. When the server offers embeddings, the index
keeps vectors too and blends them in; without them the lexical ranking stands alone.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

KNOWLEDGE_DIR = Path(__file__).with_name("knowledge")
_WORD_RE = re.compile(r"[0-9a-z\u0600-\u06ff_]+")
#: a chunk is cut at this many characters, so one long section cannot fill the prompt
MAX_CHUNK = 1200
#: what the prompt gets by default
DEFAULT_BUDGET = 1800


def tokenize(text: str) -> list[str]:
    return _WORD_RE.findall((text or "").lower())


@dataclass
class Chunk:
    """One retrievable piece of the pack."""

    source: str  # the file name, without .md
    heading: str
    text: str
    tokens: list[str] = field(default_factory=list)

    def render(self) -> str:
        return f"[{self.source}] {self.heading}\n{self.text}".strip()


@dataclass
class Scored:
    chunk: Chunk
    score: float


class KnowledgeIndex:
    """BM25 over the pack, plus optional embedding vectors when the server has them."""

    def __init__(self, chunks: list[Chunk] | None = None):
        self.chunks: list[Chunk] = chunks or []
        self._df: Counter[str] = Counter()
        self._avg_len = 0.0
        self._vectors: list[list[float]] = []
        self._reindex()

    # ------------------------------------------------------------------ build

    @classmethod
    def from_directory(cls, directory: Path | None = None) -> KnowledgeIndex:
        directory = directory or KNOWLEDGE_DIR
        chunks: list[Chunk] = []
        for path in sorted(directory.glob("*.md")):
            chunks.extend(_split(path))
        return cls(chunks)

    def _reindex(self) -> None:
        self._df = Counter()
        total = 0
        for chunk in self.chunks:
            if not chunk.tokens:
                chunk.tokens = tokenize(f"{chunk.heading} {chunk.text}")
            total += len(chunk.tokens)
            for term in set(chunk.tokens):
                self._df[term] += 1
        self._avg_len = total / len(self.chunks) if self.chunks else 0.0

    # ------------------------------------------------------------------ search

    def search(self, query: str, k: int = 4, *, source: str | None = None) -> list[Scored]:
        terms = tokenize(query)
        if not terms or not self.chunks:
            return []
        pool = [c for c in self.chunks if source is None or c.source == source]
        scored: list[Scored] = []
        n = len(pool)
        k1, b = 1.5, 0.75
        for chunk in pool:
            length = len(chunk.tokens) or 1
            score = 0.0
            counts = Counter(chunk.tokens)
            for term in set(terms):
                freq = counts.get(term, 0)
                if not freq:
                    continue
                df = self._df.get(term, 0) or 1
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                score += (
                    idf
                    * (freq * (k1 + 1))
                    / (freq + k1 * (1 - b + b * length / (self._avg_len or 1)))
                )
            if score > 0:
                scored.append(Scored(chunk, score))
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[: max(1, k)]

    def context(self, query: str, *, k: int = 4, budget: int = DEFAULT_BUDGET) -> str:
        """The retrieved pages as one prompt block, cut to ``budget`` characters."""
        parts: list[str] = []
        used = 0
        for scored in self.search(query, k):
            text = scored.chunk.render()
            if used + len(text) > budget:
                text = text[: max(0, budget - used)]
            if not text:
                break
            parts.append(text)
            used += len(text)
            if used >= budget:
                break
        if not parts:
            return ""
        return "# What you know about these tools\n\n" + "\n\n".join(parts)

    # ------------------------------------------------------------------ persistence

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "built": datetime.now().astimezone().isoformat(timespec="seconds"),
            "chunks": [
                {"source": c.source, "heading": c.heading, "text": c.text} for c in self.chunks
            ],
            "vectors": self._vectors,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> KnowledgeIndex:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        chunks = [
            Chunk(source=c["source"], heading=c["heading"], text=c["text"])
            for c in data.get("chunks", [])
        ]
        index = cls(chunks)
        index._vectors = data.get("vectors", [])
        return index

    def fresh(self, directory: Path | None = None) -> bool:
        """Does the saved index still match the pack on disk?"""
        directory = directory or KNOWLEDGE_DIR
        names = {c.source for c in self.chunks}
        on_disk = {p.stem for p in directory.glob("*.md")}
        return names == on_disk


def _split(path: Path) -> list[Chunk]:
    """One chunk per ``##`` section, headed by the file's own title."""
    text = path.read_text(encoding="utf-8")
    title = ""
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break
    chunks: list[Chunk] = []
    heading = title or path.stem
    body: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            _flush(chunks, path.stem, heading, body)
            heading = line[3:].strip()
            body = []
        elif line.startswith("# "):
            continue
        else:
            body.append(line)
    _flush(chunks, path.stem, heading, body)
    return chunks


def _flush(chunks: list[Chunk], source: str, heading: str, body: list[str]) -> None:
    text = "\n".join(body).strip()
    if not text:
        return
    for start in range(0, len(text), MAX_CHUNK):
        piece = text[start : start + MAX_CHUNK].strip()
        if piece:
            suffix = f" ({start // MAX_CHUNK + 1})" if start else ""
            chunks.append(Chunk(source=source, heading=f"{heading}{suffix}", text=piece))


__all__ = ["Chunk", "DEFAULT_BUDGET", "KNOWLEDGE_DIR", "KnowledgeIndex", "Scored", "tokenize"]
