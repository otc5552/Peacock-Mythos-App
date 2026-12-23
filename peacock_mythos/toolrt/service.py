"""One turn, from a phone or a script, through the runtime with its built-in tools.

This is the function the LAN endpoint calls and the one a script can call: it picks
the model the turn needs, makes sure that one is the model that is loaded, builds the
registry the config describes, runs the constrained loop, and returns the answer with
the trace of the calls.

The person never sees the choice. One name comes back ("Peacock Mythos"); which of the
two models produced the words is in the trace and in the ``debug`` field, for a
diagnostic, not for the conversation.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Any

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.client import ChatClient, LlamaServerClient
from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.loop import ToolRuntime
from peacock_mythos.toolrt.permissions import Decision, PermissionModel
from peacock_mythos.toolrt.registry import ToolOutcome, ToolRegistry
from peacock_mythos.toolrt.router import Route, decide
from peacock_mythos.toolrt.supervisor import ModelHost
from peacock_mythos.toolrt.tools import ToolContext, build_registry

Progress = Callable[[str, str], None]

_HOSTS: dict[int, ModelHost] = {}
_HOSTS_LOCK = threading.Lock()


def host_for(config: ToolRuntimeConfig) -> ModelHost:
    """The one host for this config, so two turns do not start two servers."""
    key = id(config)
    with _HOSTS_LOCK:
        host = _HOSTS.get(key)
        if host is None:
            host = ModelHost(config)
            _HOSTS[key] = host
        return host


def forget_hosts() -> None:
    """Stop every model this process started. The tests use it; serve calls it on exit."""
    with _HOSTS_LOCK:
        for host in _HOSTS.values():
            host.stop_all()
        _HOSTS.clear()


def turn(
    config: ToolRuntimeConfig,
    text: str,
    *,
    context: ToolContext | None = None,
    permissions: PermissionModel | None = None,
    history: list[dict[str, Any]] | None = None,
    client: ChatClient | None = None,
    host: ModelHost | None = None,
    forced_model: str = "",
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Run one request to a final answer, with the tool calls it took.

    The route is decided before anything is loaded, so a coding request starts the
    coding model and a general one does not pay for the swap. ``client`` is the seam
    the tests use: pass one and nothing is started.
    """
    policy = permissions or PermissionModel(
        deny=tuple(config.deny_tools), approve=tuple(config.approve_tools)
    )
    ctx = context or ToolContext(config=config, permissions=policy)
    registry = build_registry(config, policy, context=ctx)
    messages = list(history or []) + [{"role": "user", "content": text}]

    created = False
    if client is not None:
        route = Route("general", "the caller brought its own client")
    else:
        route = decide(config, text, forced=forced_model)
        logger.debug("[toolrt] routing to {} because {}", route.model, route.rule)
        if progress is not None and host is not None and host.resident not in (None, route.model):
            # The other model is loaded; this turn waits for the swap. The line says
            # what is happening, never which model it is.
            progress("بجهز الموديل", "")
        if host is None:
            host = host_for(config)
        server = host.ensure(route.model)
        client = LlamaServerClient(config, model_key=route.model, base_url=server.base_url)
        created = True

    try:
        result = asyncio.run(_run(config, registry, policy, messages, client))
    finally:
        if created:
            asyncio.run(client.aclose())
    result["debug"] = route.as_dict()
    return result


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


__all__ = ["forget_hosts", "handler", "host_for", "turn"]
