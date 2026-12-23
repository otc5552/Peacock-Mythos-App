"""Reading the public web: one page, or a search that finds the page.

Both are read-only. The fetch reuses the app's own SSRF guard, so a URL that points
inside the network is refused before a byte leaves the machine, and every redirect
hop is checked again.
"""

from __future__ import annotations

from typing import Any

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.registry import ToolSpec
from peacock_mythos.toolrt.tools.base import ToolContext

MAX_CHARS = 12000


async def _web_fetch(ctx: ToolContext, args: dict[str, Any]) -> str:
    url = str(args.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("url must start with http:// or https://")
    limit = int(args.get("max_chars") or 8000)
    limit = max(500, min(limit, MAX_CHARS))
    from peacock_mythos.tools.web import fetch_public

    try:
        response = await fetch_public(url, timeout=30.0, transport=ctx.transport)
    except PermissionError as e:
        raise ValueError(str(e)) from e
    if response.status_code >= 400:
        return f"HTTP {response.status_code} from {url}"
    content_type = response.headers.get("content-type", "")
    text = response.text
    if "html" in content_type:
        text = _html_to_text(text)
    text = text.strip()
    if not text:
        return f"{url} returned an empty page (it may need JavaScript; try browser_read)"
    return f"{url}\n\n{text[:limit]}"


def _html_to_text(html: str) -> str:
    try:
        import html2text

        converter = html2text.HTML2Text()
        converter.ignore_images = True
        converter.body_width = 0
        return converter.handle(html)
    except Exception:  # html2text missing or unhappy: fall back to a crude strip
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return soup.get_text("\n", strip=True)


async def _web_search(ctx: ToolContext, args: dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("query is required")
    limit = max(1, min(int(args.get("limit") or 5), 10))
    from peacock_mythos.config import SearchSettings
    from peacock_mythos.search import WebSearchProvider

    provider = WebSearchProvider(SearchSettings())
    results, note = await provider.search(query, max_results=limit)
    if not results:
        return f"no results for {query!r}" + (f" ({note})" if note else "")
    lines = []
    for item in results:
        lines.append(f"- {item.title}\n  {item.url}\n  {item.snippet[:200]}")
    logger.debug("toolrt web_search: {} results", len(results))
    return "\n".join(lines)


def tools(ctx: ToolContext) -> list[ToolSpec]:
    return [
        ToolSpec(
            name="web_fetch",
            description="Read one public web page as text. Refuses private and internal addresses.",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "minLength": 8},
                    "max_chars": {"type": "integer", "minimum": 500, "maximum": MAX_CHARS},
                },
                "required": ["url"],
                "additionalProperties": False,
            },
            handler=lambda args: _web_fetch(ctx, args),
            risk="read",
            examples=[{"url": "https://example.com/page"}],
        ),
        ToolSpec(
            name="web_search",
            description="Search the web and get titles, addresses and short excerpts.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 2},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=lambda args: _web_search(ctx, args),
            risk="read",
            examples=[{"query": "llama.cpp json schema flag"}],
        ),
    ]


__all__ = ["tools"]
