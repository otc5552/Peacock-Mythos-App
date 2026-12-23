"""The browser, when a page needs one: reading is free, acting asks first.

The runtime does not carry a second browser. It calls the one the app already has
(``peacock_mythos.tools.browser.Browser``), so the phone hand-over, the sandbox and
the screenshots behave the same whichever way a page is opened. A machine with no
Playwright says so in one sentence instead of pretending it read the page.
"""

from __future__ import annotations

from typing import Any

from peacock_mythos.toolrt.registry import ToolSpec
from peacock_mythos.toolrt.tools.base import ToolContext

ACTIONS = ("click", "type", "press", "scroll")


async def _call(ctx: ToolContext, **kwargs: Any) -> str:
    browser = ctx.browser
    if browser is None:
        raise ValueError(
            "no browser is available here: this machine has no Playwright and no phone "
            "hand-over, so the page cannot be opened. Say so instead of guessing."
        )
    result = await browser(**kwargs)
    output = getattr(result, "output", "") or ""
    error = getattr(result, "error", "") or ""
    if error:
        return f"browser error: {error}"
    return output or "the page produced no text"


async def _read(ctx: ToolContext, args: dict[str, Any]) -> str:
    url = str(args.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("url must start with http:// or https://")
    return await _call(ctx, action="open", url=url)


async def _act(ctx: ToolContext, args: dict[str, Any]) -> str:
    action = str(args.get("action") or "").strip()
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
    kwargs: dict[str, Any] = {"action": action}
    target = str(args.get("target") or "").strip()
    if target:
        kwargs["index"] = int(target.lstrip("n")) if target.lstrip("n").isdigit() else None
    text = args.get("text")
    if text:
        kwargs["text" if action == "type" else "key"] = str(text)
    return await _call(ctx, **kwargs)


def tools(ctx: ToolContext) -> list[ToolSpec]:
    return [
        ToolSpec(
            name="browser_read",
            description="Open a page in the real browser and read its text, for pages that need JavaScript.",
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string", "minLength": 8}},
                "required": ["url"],
                "additionalProperties": False,
            },
            handler=lambda args: _read(ctx, args),
            risk="read",
            examples=[{"url": "https://khamsat.com/community/requests"}],
        ),
        ToolSpec(
            name="browser_act",
            description="Click, type, press or scroll on the open page. Needs an approval.",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "target": {"type": "string"},
                    "text": {"type": "string"},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
            handler=lambda args: _act(ctx, args),
            risk="write",
            examples=[{"action": "click", "target": "3"}],
        ),
    ]


__all__ = ["ACTIONS", "tools"]
