"""Khamsat: the Arabic freelance marketplace, read the way a visitor reads it.

Search is a plain page fetch and a parse of the listing links. Bidding is a write
that commits him to a price and a deadline, so it always needs an approval, and the
page's own price is the only price that counts.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

from peacock_mythos.toolrt.registry import ToolSpec
from peacock_mythos.toolrt.tools.base import ToolContext

#: the paths the marketplace keeps its listings under; both are read, neither is guessed
LISTING_HINTS = ("/community/requests/", "/projects/", "/requests/")


def parse_listings(html: str, base: str, limit: int) -> list[dict[str, str]]:
    """The listings on one page, as title, address and the price the page shows."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    seen: set[str] = set()
    rows: list[dict[str, str]] = []
    for link in soup.find_all("a", href=True):
        href = str(link["href"])
        if not any(hint in href for hint in LISTING_HINTS):
            continue
        url = urljoin(base, href)
        if url in seen:
            continue
        seen.add(url)
        title = " ".join(link.get_text(" ", strip=True).split())
        if not title:
            continue
        container = link.find_parent(["li", "div", "article"]) or link
        text = " ".join(container.get_text(" ", strip=True).split())
        rows.append({"title": title[:200], "url": url, "detail": text[:300]})
        if len(rows) >= limit:
            break
    return rows


async def _search(ctx: ToolContext, args: dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("query is required")
    limit = max(1, min(int(args.get("limit") or 10), 20))
    base = ctx.config.khamsat_base_url.rstrip("/") + "/"
    async with ctx.client() as client:
        response = await client.get(
            urljoin(base, "search"),
            params={"q": query},
            headers={"User-Agent": ctx.config.khamsat_user_agent},
        )
    if response.status_code >= 400:
        return f"Khamsat answered HTTP {response.status_code} for {query!r}"
    rows = parse_listings(response.text, base, limit)
    if not rows:
        return (
            f"no listing matched {query!r}. The page layout may have changed, or the "
            "search words are too narrow; say so instead of inventing a listing."
        )
    return "\n\n".join(f"{row['title']}\n{row['url']}\n{row['detail']}" for row in rows)


async def _bid(ctx: ToolContext, args: dict[str, Any]) -> str:
    """A bid is a commitment, so this refuses without every field the page needs."""
    job = str(args.get("job_id") or "").strip()
    message = str(args.get("message") or "").strip()
    amount = args.get("amount")
    days = args.get("days")
    if not job or not message:
        raise ValueError("job_id and message are required")
    if not isinstance(amount, (int, float)) or amount <= 0:
        raise ValueError("amount must be the price in dollars, as a number")
    if not isinstance(days, int) or days <= 0:
        raise ValueError("days must be a whole number of days")
    base = ctx.config.khamsat_base_url.rstrip("/")
    url = f"{base}/community/requests/{job}"
    return (
        f"bid not sent: the runtime has no signed-in Khamsat session, so it cannot post "
        f"for you. Draft for {url}: {amount} dollars, {days} days, message: {message}. "
        "Open the page and send it, or connect the account first."
    )


def tools(ctx: ToolContext) -> list[ToolSpec]:
    return [
        ToolSpec(
            name="khamsat_search",
            description="Search Khamsat listings and read titles, addresses and the price shown.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 2},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=lambda args: _search(ctx, args),
            risk="read",
            examples=[{"query": "تطبيق اندرويد", "limit": 5}],
        ),
        ToolSpec(
            name="khamsat_bid",
            description="Prepare a bid on a Khamsat job. Needs an approval, and a signed-in session.",
            parameters={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string", "minLength": 1},
                    "amount": {"type": "number", "minimum": 1},
                    "days": {"type": "integer", "minimum": 1},
                    "message": {"type": "string", "minLength": 10},
                },
                "required": ["job_id", "amount", "days", "message"],
                "additionalProperties": False,
            },
            handler=lambda args: _bid(ctx, args),
            risk="danger",
            examples=[
                {
                    "job_id": "123456",
                    "amount": 80,
                    "days": 5,
                    "message": "أسلمك التطبيق كامل مع الكود.",
                }
            ],
        ),
    ]


__all__ = ["parse_listings", "tools"]
