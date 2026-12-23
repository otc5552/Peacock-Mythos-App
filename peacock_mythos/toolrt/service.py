"""One turn, from a phone or a script, through the runtime with its built-in tools.

This is the function the LAN endpoint calls and the one a script can call: it builds
the registry the config describes, runs the constrained loop, and returns the answer
with the trace of the calls. Nothing here holds state between turns, so the same
process can serve the phone, the app and a check command.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from peacock_mythos.toolrt.client import ChatClient, LlamaServerClient
from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.loop import ToolRuntime
from peacock_mythos.toolrt.permissions import Decision, PermissionModel
from peacock_mythos.toolrt.registry import ToolOutcome, ToolRegistry
from peacock_mythos.toolrt.tools import ToolContext, build_registry


def turn(
    config: ToolRuntimeConfig,
    text: str,
    *,
    context: ToolContext | None = None,
    permissions: PermissionModel | None = None,
    history: list[dict[str, Any]] | None = None,
    client: ChatClient | None = None,
) -> dict[str, Any]:
    """Run one request to a final answer, with the tool calls it took."""
    policy = permissions or PermissionModel(
        deny=tuple(config.deny_tools), approve=tuple(config.approve_tools)
    )
    ctx = context or ToolContext(config=config, permissions=policy)
    registry = build_registry(config, policy, context=ctx)
    messages = list(history or []) + [{"role": "user", "content": text}]
    return asyncio.run(_run(config, registry, policy, messages, client))


async def _run(
    config: ToolRuntimeConfig,
    registry: ToolRegistry,
    policy: PermissionModel,
    messages: list[dict[str, Any]],
    client: ChatClient | None = None,
) -> dict[str, Any]:
    owned = client is None
    client = client or LlamaServerClient(config)
    runtime = ToolRuntime(config, client, session_id="lan")

    async def execute(name: str, arguments: dict[str, Any]) -> ToolOutcome:
        decision = policy.decision(name)
        if decision is Decision.deny:
            return ToolOutcome(ok=False, error=policy.refusal(name), code="denied")
        if decision is Decision.approve:
            # The LAN path has no approval card in front of it yet, so it refuses rather
            # than doing something the person never saw.
            return ToolOutcome(
                ok=False,
                error=f"{name} needs an approval, and this path has no way to ask for one yet",
                code="needs_approval",
            )
        return await registry.execute(name, arguments, timeout=config.tool_timeout)

    try:
        result = await runtime.run(messages, registry, execute)
    finally:
        if owned:
            await client.aclose()
    return {
        "reply": result.reply,
        "steps": [
            {"tool": step.tool, "arguments": step.arguments, "attempts": step.attempts}
            for step in result.steps
        ],
    }


def handler(config: ToolRuntimeConfig) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """The LAN endpoint's function: a body with ``text`` in, an answer out."""

    def run(body: dict[str, Any]) -> dict[str, Any]:
        text = str(body.get("text") or "").strip()
        if not text:
            raise ValueError("text is required")
        history = body.get("history")
        return turn(config, text, history=history if isinstance(history, list) else None)

    return run


__all__ = ["handler", "turn"]
