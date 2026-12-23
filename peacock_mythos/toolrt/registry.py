"""The tools the runtime may call: name, schema, handler, risk.

The app already has tools (``peacock_mythos.tools``). The runtime does not replace
them and does not execute them itself when it runs inside the app: it is handed the
same OpenAI-style schemas the agent loop would send, plus a way to run one. The
registry keeps the allowlist and the risk of each step, so a call the model invents
or a tool the config denies never reaches an executor.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

Handler = Callable[[dict[str, Any]], Awaitable[str] | str]

#: Tools whose work can change the world outside the workspace.
DANGEROUS_RISK = "danger"


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    handler: Handler | None = None
    risk: str = "read"
    examples: list[dict[str, Any]] = field(default_factory=list)

    def to_openai(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ToolOutcome:
    ok: bool
    output: str = ""
    error: str = ""
    code: str = ""

    def for_model(self, limit: int = 1500) -> str:
        """What the model sees: the result, or a short error it can act on."""
        if self.ok:
            return self.output[:limit]
        return f"error [{self.code or 'failed'}]: {self.error[:limit]}"


class ToolRegistry:
    """The catalogue for one turn, in the order the app supplied it."""

    def __init__(self, specs: list[ToolSpec] | None = None):
        self._specs: dict[str, ToolSpec] = {}
        for spec in specs or []:
            self.add(spec)

    def add(self, spec: ToolSpec) -> None:
        self._specs[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def names(self) -> list[str]:
        return list(self._specs)

    def __len__(self) -> int:
        return len(self._specs)

    def __contains__(self, name: object) -> bool:
        return name in self._specs

    def to_openai(self) -> list[dict[str, Any]]:
        return [spec.to_openai() for spec in self._specs.values()]

    def limited(self, limit: int) -> ToolRegistry:
        """The first ``limit`` tools, for the selection step.

        A long catalogue is where a small model starts guessing; the design caps it and
        the caller passes the tools that matter for this turn first.
        """
        if limit <= 0 or len(self) <= limit:
            return self
        return ToolRegistry(list(self._specs.values())[:limit])

    def examples(self, limit: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for spec in self._specs.values():
            for example in spec.examples[: max(0, limit)]:
                out.append({"tool": spec.name, "arguments": example})
        return out

    async def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout: float = 30.0,
        deny: set[str] | None = None,
    ) -> ToolOutcome:
        """Run one call: allowlist, then handler, then a timeout that always ends.

        ``deny`` is the config's list plus whatever the app's own policy adds; a denied
        tool comes back as a normal error the model reads, not an exception that ends
        the turn.
        """
        if deny and name in deny:
            return ToolOutcome(ok=False, error=f"{name} needs an approval", code="denied")
        spec = self.get(name)
        if spec is None or spec.handler is None:
            return ToolOutcome(
                ok=False, error=f"there is no tool named {name}", code="unknown_tool"
            )
        try:
            result = spec.handler(arguments)
            if inspect.isawaitable(result):
                output = await asyncio.wait_for(result, timeout=timeout)
            else:
                output = result
        except TimeoutError:
            return ToolOutcome(
                ok=False, error=f"{name} took longer than {timeout:.0f}s", code="timeout"
            )
        except Exception as e:  # a tool's failure is data for the model, not a crash
            return ToolOutcome(ok=False, error=f"{type(e).__name__}: {e}", code="tool_error")
        return ToolOutcome(ok=True, output=str(output))


def from_openai(tools: list[dict[str, Any]]) -> ToolRegistry:
    """The agent loop's own tool schemas, as a registry with no handlers.

    Inside the app the loop runs the tool through the Sentinel; the runtime only
    needed the names and the schemas to constrain and validate the call.
    """
    specs: list[ToolSpec] = []
    for entry in tools:
        fn = entry.get("function", entry)
        name = fn.get("name")
        if not name:
            continue
        specs.append(
            ToolSpec(
                name=str(name),
                description=str(fn.get("description") or ""),
                parameters=fn.get("parameters") or {"type": "object", "properties": {}},
            )
        )
    return ToolRegistry(specs)


__all__ = [
    "DANGEROUS_RISK",
    "ToolOutcome",
    "ToolRegistry",
    "ToolSpec",
    "from_openai",
]
