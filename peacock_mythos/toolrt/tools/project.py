"""His own project files, searched on this machine with no network at all.

The index is built from the folders the config names, reads only text and code,
skips what a build or a virtual environment wrote, and is rebuilt when a file
changes. It is the retrieval half of programming work: the model asks where
something lives and gets the file and the lines.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.index import tokenize
from peacock_mythos.toolrt.registry import ToolSpec
from peacock_mythos.toolrt.tools.base import ToolContext

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "dist",
    "build",
    "target",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "site-packages",
}
TEXT_SUFFIXES = {
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".kt",
    ".java",
    ".swift",
    ".go",
    ".rs",
    ".c",
    ".h",
    ".cpp",
    ".cs",
    ".rb",
    ".php",
    ".sh",
    ".ps1",
    ".sql",
    ".md",
    ".txt",
    ".json",
    ".toml",
    ".yml",
    ".yaml",
    ".ini",
    ".cfg",
    ".html",
    ".css",
    ".xml",
}
MAX_BYTES = 400_000
#: how many lines around a hit are returned
CONTEXT_LINES = 2


@dataclass
class Doc:
    path: Path
    text: str
    tokens: list[str]


class ProjectIndex:
    """A tiny in-memory index over the configured roots."""

    def __init__(self, roots: list[Path], max_files: int = 4000):
        self.roots = [Path(root).expanduser() for root in roots]
        self.max_files = max_files
        self.docs: list[Doc] = []
        self._built = False

    def build(self) -> ProjectIndex:
        docs: list[Doc] = []
        for root in self.roots:
            if not root.exists():
                continue
            for path in _walk(root, self.max_files - len(docs)):
                text = _read(path)
                if text is None:
                    continue
                docs.append(Doc(path=path, text=text, tokens=tokenize(text)))
                if len(docs) >= self.max_files:
                    break
        self.docs = docs
        self._built = True
        logger.debug("toolrt project index: {} files under {}", len(docs), self.roots)
        return self

    def search(self, query: str, limit: int = 8, path_filter: str = "") -> list[tuple[Doc, float]]:
        if not self._built:
            self.build()
        terms = set(tokenize(query))
        if not terms:
            return []
        hits: list[tuple[Doc, float]] = []
        for doc in self.docs:
            if path_filter and path_filter not in str(doc.path):
                continue
            counts = doc.tokens
            if not counts:
                continue
            score = 0.0
            for term in terms:
                occurrences = counts.count(term)
                if occurrences:
                    # a symbol that appears once in a small file beats one that appears
                    # a hundred times in a log: weight by how rare the term is per file
                    score += occurrences / (1 + len(counts) / 2000)
            if score > 0:
                hits.append((doc, score))
        hits.sort(key=lambda item: item[1], reverse=True)
        return hits[: max(1, limit)]


def _walk(root: Path, budget: int) -> list[Path]:
    found: list[Path] = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            if Path(name).suffix.lower() not in TEXT_SUFFIXES:
                continue
            found.append(Path(base) / name)
            if len(found) >= budget:
                return found
    return found


def _read(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def _excerpt(doc: Doc, query: str) -> str:
    """The lines around the first term that matched, so the answer is readable."""
    terms = set(tokenize(query))
    lines = doc.text.splitlines()
    for index, line in enumerate(lines):
        if terms & set(tokenize(line)):
            start = max(0, index - CONTEXT_LINES)
            end = min(len(lines), index + CONTEXT_LINES + 1)
            numbered = [f"{n + 1}: {lines[n]}" for n in range(start, end)]
            return "\n".join(numbered)
    return "\n".join(lines[:5])


async def _project_search(ctx: ToolContext, args: dict[str, Any]) -> str:
    roots = [Path(p) for p in ctx.config.project_roots]
    if not roots:
        raise ValueError(
            "project_roots is empty in toolrt.json, so no project files are indexed yet"
        )
    index = ctx.cache.get("project_index")
    if not isinstance(index, ProjectIndex):
        index = ProjectIndex(roots, ctx.config.project_max_files).build()
        ctx.cache["project_index"] = index  # built once, reused for the turn
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("query is required")
    limit = max(1, min(int(args.get("limit") or 8), 20))
    path_filter = str(args.get("path") or "").strip()
    hits = index.search(query, limit=limit, path_filter=path_filter)
    if not hits:
        return f"nothing in the indexed projects matches {query!r}"
    blocks = []
    for doc, _score in hits:
        blocks.append(f"{doc.path}\n{_excerpt(doc, query)}")
    return "\n\n".join(blocks)


def tools(ctx: ToolContext) -> list[ToolSpec]:
    return [
        ToolSpec(
            name="project_search",
            description=(
                "Search his own project files on this machine, offline. Use it for "
                "programming questions: where a function lives, how a setting is read."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 1},
                    "path": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=lambda args: _project_search(ctx, args),
            risk="read",
            examples=[{"query": "def create_llm"}],
        )
    ]


__all__ = ["ProjectIndex", "tools"]
