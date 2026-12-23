"""GitHub: read the code freely, write to his repository only with an approval.

The token comes from the config as a ``{{vault:...}}`` placeholder and is resolved at
call time. It is never logged, never put in the prompt, and a missing token is an
answer the model can act on rather than a crash.
"""

from __future__ import annotations

import base64
from typing import Any

from peacock_mythos.toolrt.registry import ToolSpec
from peacock_mythos.toolrt.tools.base import ToolContext

API = "https://api.github.com"
MAX_FILE_BYTES = 200_000


def _headers(ctx: ToolContext) -> dict[str, str]:
    token = ctx.secret_value(ctx.config.github_token)
    if not token:
        raise ValueError(
            "the GitHub token is not configured: set github_token in toolrt.json to "
            "{{vault:GitHub token}} and make sure the vault has that entry"
        )
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "PeacockMythos-ToolRuntime",
    }


async def _search(ctx: ToolContext, args: dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("query is required")
    limit = max(1, min(int(args.get("limit") or 10), 30))
    async with ctx.client() as client:
        response = await client.get(
            f"{API}/search/code", params={"q": query, "per_page": limit}, headers=_headers(ctx)
        )
    if response.status_code == 401:
        raise ValueError("GitHub refused the token (401). It is missing, expired or revoked.")
    if response.status_code == 403:
        raise ValueError("GitHub rate limit reached (403). Wait, or search the local clone.")
    response.raise_for_status()
    items = response.json().get("items", [])
    if not items:
        return f"no code matches {query!r}"
    return "\n".join(
        f"- {item['repository']['full_name']}/{item['path']}" for item in items[:limit]
    )


async def _file(ctx: ToolContext, args: dict[str, Any]) -> str:
    repo = str(args.get("repo") or "").strip()
    path = str(args.get("path") or "").strip().lstrip("/")
    if "/" not in repo or not path:
        raise ValueError("repo must be owner/name and path must name a file")
    ref = str(args.get("ref") or "").strip()
    params = {"ref": ref} if ref else {}
    async with ctx.client() as client:
        response = await client.get(
            f"{API}/repos/{repo}/contents/{path}", params=params, headers=_headers(ctx)
        )
    if response.status_code == 404:
        return f"{repo}/{path} is not there (404). Check the path, or the token cannot see it."
    response.raise_for_status()
    data = response.json()
    if isinstance(data, list):
        return "that path is a directory: " + ", ".join(entry["name"] for entry in data[:50])
    size = int(data.get("size") or 0)
    if size > MAX_FILE_BYTES:
        return f"{path} is {size} bytes, too large to read here; ask for a smaller file"
    raw = base64.b64decode(data.get("content") or "")
    return raw.decode("utf-8", "replace")


async def _issue(ctx: ToolContext, args: dict[str, Any]) -> str:
    repo = str(args.get("repo") or "").strip()
    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    if "/" not in repo or not title:
        raise ValueError("repo must be owner/name and title must be given")
    async with ctx.client() as client:
        response = await client.post(
            f"{API}/repos/{repo}/issues",
            json={"title": title, "body": body},
            headers=_headers(ctx),
        )
    if response.status_code == 410:
        raise ValueError("issues are disabled on that repository (410)")
    response.raise_for_status()
    data = response.json()
    return f"opened {data.get('html_url')} (issue #{data.get('number')})"


def tools(ctx: ToolContext) -> list[ToolSpec]:
    return [
        ToolSpec(
            name="github_search",
            description="Search code on GitHub with the usual qualifiers, for example repo:owner/name.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 2},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 30},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=lambda args: _search(ctx, args),
            risk="read",
            examples=[{"query": "repo:otc5552/Peacock-Mythos-App tool_mode"}],
        ),
        ToolSpec(
            name="github_file",
            description="Read one file from a GitHub repository before you propose a change.",
            parameters={
                "type": "object",
                "properties": {
                    "repo": {"type": "string", "minLength": 3},
                    "path": {"type": "string", "minLength": 1},
                    "ref": {"type": "string"},
                },
                "required": ["repo", "path"],
                "additionalProperties": False,
            },
            handler=lambda args: _file(ctx, args),
            risk="read",
            examples=[{"repo": "otc5552/Peacock-Mythos-App", "path": "README.md"}],
        ),
        ToolSpec(
            name="github_issue",
            description="Open an issue on his repository. Needs an approval every time.",
            parameters={
                "type": "object",
                "properties": {
                    "repo": {"type": "string", "minLength": 3},
                    "title": {"type": "string", "minLength": 4},
                    "body": {"type": "string"},
                },
                "required": ["repo", "title", "body"],
                "additionalProperties": False,
            },
            handler=lambda args: _issue(ctx, args),
            risk="write",
            examples=[
                {
                    "repo": "otc5552/Peacock-Mythos-App",
                    "title": "toolrt check fails with an empty model_path",
                    "body": "Steps to reproduce ...",
                }
            ],
        ),
    ]


__all__ = ["tools"]
