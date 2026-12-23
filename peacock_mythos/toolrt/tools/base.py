"""What a tool needs to run, and how the built-in set is assembled.

A tool gets a context, not the world: the config, an HTTP client (or a transport a
test can stand in for), a way to read a secret, and a browser if this machine has
one. Nothing here reads a global, so a test builds the same registry the app does
and answers from fixtures.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.permissions import PermissionModel
from peacock_mythos.toolrt.registry import ToolRegistry, ToolSpec

#: a value in the config may be ``{{vault:NAME}}``; this resolves it, and the fallback
#: reads the environment so a headless install can work without the app's vault.
SecretGetter = Callable[[str], str]


def _env_secret(name: str) -> str:
    return os.environ.get(name, "")


def resolve_secret(value: str, getter: SecretGetter | None = None) -> str:
    """The real secret behind ``{{vault:NAME}}``, or the plain value."""
    text = (value or "").strip()
    if text.startswith("{{vault:") and text.endswith("}}"):
        name = text[len("{{vault:") : -2].strip()
        return (getter or _env_secret)(name)
    return text


@dataclass
class ToolContext:
    """Everything a tool may touch."""

    config: ToolRuntimeConfig
    transport: httpx.AsyncBaseTransport | None = None
    secret: SecretGetter = _env_secret
    browser: Any = None
    permissions: PermissionModel = field(default_factory=PermissionModel)
    #: per-turn scratch space, such as the project index built on first use
    cache: dict[str, Any] = field(default_factory=dict)

    def client(self, timeout: float = 30.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout, transport=self.transport)

    def secret_value(self, value: str) -> str:
        return resolve_secret(value, self.secret)


def build_registry(
    config: ToolRuntimeConfig,
    permissions: PermissionModel | None = None,
    *,
    context: ToolContext | None = None,
) -> ToolRegistry:
    """Every built-in tool this configuration allows, with its policy.

    A tool whose service has no credential is still registered: it answers with what
    is missing, which is more useful to the model than a tool that silently is not
    there, and it keeps the permission table honest.
    """
    from peacock_mythos.toolrt.tools import booking, browser, github, gmail, khamsat, project, web

    ctx = context or ToolContext(config=config, permissions=permissions or PermissionModel())
    specs: list[ToolSpec] = []
    for module in (web, project, github, gmail, khamsat, booking, browser):
        specs.extend(module.tools(ctx))
    registry = ToolRegistry(specs)
    return registry


__all__ = ["SecretGetter", "ToolContext", "build_registry", "resolve_secret"]
