"""The runtime as a model backend: the app keeps its loop, the calls get constrained.

``ToolRuntimeLLM`` wraps whatever local client the app already builds (an
OpenAI-compatible slot pointed at llama-server) and changes one thing: when the agent
loop offers tools, the call does not come from the model's own function-calling. It
comes from one schema-constrained request for the choice and one for the arguments,
validated here, retried here, and handed back as an ordinary ``ToolCall``.

That keeps the boundary clean. The app still runs the tool through the Sentinel and
still decides what to show; the runtime only decides what the model is allowed to
produce. If the server cannot constrain output, the adapter falls back to the prompt
protocol the app already ships rather than failing the turn.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from peacock_mythos.llm.base import BaseLLM, DeltaCallback
from peacock_mythos.llm.prompt_tools import PromptToolAdapter
from peacock_mythos.logger import logger
from peacock_mythos.schema import Function, LLMResponse, Message, ToolCall
from peacock_mythos.toolrt.client import ChatClient, LlamaServerClient, SchemaUnsupported
from peacock_mythos.toolrt.config import ToolRuntimeConfig, load_config
from peacock_mythos.toolrt.loop import ToolRuntime
from peacock_mythos.toolrt.registry import from_openai

#: ``(what the runtime is doing, the tool it is doing it to)``
Progress = Callable[[str, str], None]


class ToolRuntimeLLM(BaseLLM):
    """Constrained tool calls around a local model, for the app's own agent loop."""

    name = "tool_runtime"

    def __init__(
        self,
        inner: BaseLLM,
        config: ToolRuntimeConfig | None = None,
        *,
        client: ChatClient | None = None,
    ):
        self.inner = inner
        self.config = config or load_config()
        self._client = client
        self._fallback: PromptToolAdapter | None = None
        #: set by the agent loop so the phone can see what the model is doing
        self.progress: Progress | None = None

    # ------------------------------------------------------------------ BaseLLM surface

    @property
    def supports_native_tools(self) -> bool:  # type: ignore[override]
        return True

    @property
    def settings(self) -> Any:
        return getattr(self.inner, "settings", None)

    @property
    def vision_available(self) -> bool | None:  # type: ignore[override]
        return self.inner.vision_available

    @vision_available.setter
    def vision_available(self, value: bool | None) -> None:
        self.inner.vision_available = value

    def chat_client(self) -> ChatClient:
        if self._client is None:
            self._client = LlamaServerClient(self.config)
        return self._client

    async def ask(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        on_delta: DeltaCallback | None = None,
        on_reasoning_delta: DeltaCallback | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        if not tools or tool_choice == "none":
            return await self.inner.ask(
                messages,
                None,
                on_delta=on_delta,
                on_reasoning_delta=on_reasoning_delta,
                max_tokens=max_tokens,
            )
        if self._fallback is not None:
            return await self._fallback.ask(
                messages,
                tools,
                tool_choice,
                on_delta=on_delta,
                on_reasoning_delta=on_reasoning_delta,
                max_tokens=max_tokens,
            )
        registry = from_openai(tools)
        runtime = ToolRuntime(self.config, self.chat_client())
        try:
            step = await runtime.next_call(_as_dicts(messages), registry, emit=self._emit)
        except SchemaUnsupported as e:
            logger.warning(
                "the model server will not constrain output ({}); "
                "describing tools in the prompt instead",
                str(e).splitlines()[0][:200],
            )
            self._fallback = PromptToolAdapter(self.inner)
            return await self._fallback.ask(
                messages,
                tools,
                tool_choice,
                on_delta=on_delta,
                on_reasoning_delta=on_reasoning_delta,
                max_tokens=max_tokens,
            )
        except ConnectionError as e:
            # the server is down: say so once, then let the loop answer without tools
            logger.warning("the tool runtime could not reach the model: {}", e)
            self._note("the model server is not answering")
            return await self.inner.ask(
                messages,
                None,
                on_delta=on_delta,
                on_reasoning_delta=on_reasoning_delta,
                max_tokens=max_tokens,
            )
        if step is None:
            self._note("answering without a tool")
            return await self.inner.ask(
                messages,
                None,
                on_delta=on_delta,
                on_reasoning_delta=on_reasoning_delta,
                max_tokens=max_tokens,
            )
        self._note(f"calling {step.tool}", step.tool)
        return LLMResponse(
            content=None,
            tool_calls=[
                ToolCall(
                    function=Function(
                        name=step.tool,
                        arguments=json.dumps(step.arguments, ensure_ascii=False),
                    )
                )
            ],
            finish_reason="tool_calls",
            model=self.config.model_name,
        )

    async def close(self) -> None:
        client = self._client
        if client is not None:
            await client.aclose()
        await self.inner.close()

    # ------------------------------------------------------------------ progress

    def _emit(self, stage: str, data: dict[str, Any]) -> None:
        """Turn one runtime stage into one short line for the app and the phone."""
        self._note(_describe(stage, data), str(data.get("tool") or ""))

    def _note(self, text: str, tool: str = "") -> None:
        if not text:
            return
        hook = self.progress
        if hook is None:
            return
        try:
            hook(text, tool)
        except Exception:  # a UI that has gone away must not end the turn
            logger.debug("the tool runtime's progress listener failed", exc_info=True)


def _describe(stage: str, data: dict[str, Any]) -> str:
    """One short line in the language the person reads, for what is happening now.

    These are the only words a turn puts in front of him while it works, so they are
    Arabic and they never name a model: there is one model as far as he is concerned,
    and it is Peacock Mythos.
    """
    tool = str(data.get("tool") or "")
    if stage == "choosing":
        attempt = int(data.get("attempt") or 1)
        return "بختار أداة" if attempt == 1 else f"بختار أداة تاني ({attempt})"
    if stage == "selected":
        return f"اخترت {tool}" if tool else "مش محتاج أداة"
    if stage == "filling":
        attempt = int(data.get("attempt") or 1)
        return f"بكتب مدخلات {tool}" if attempt == 1 else f"بصحح مدخلات {tool} ({attempt})"
    if stage == "executing":
        return "بشغل الأداة"
    if stage == "answering":
        return "بكتب الرد"
    if stage == "invalid":
        return f"الاستدعاء مش سليم: {data.get('error', '')}"[:160]
    if stage == "gave_up":
        return f"مش قادر أكوّن استدعاء صحيح لـ {tool}"
    return ""


def _as_dicts(messages: list[Message]) -> list[dict[str, Any]]:
    """The app's messages as the plain dicts the runtime sends on."""
    out: list[dict[str, Any]] = []
    for message in messages:
        role = getattr(message.role, "value", message.role)
        content = message.content or ""
        if message.tool_calls:
            calls = [
                {"name": call.function.name, "arguments": call.function.arguments}
                for call in message.tool_calls
            ]
            content = f"{content}\n{json.dumps(calls, ensure_ascii=False)}".strip()
        if message.role.value == "tool":
            out.append(
                {
                    "role": "user",
                    "content": f'<tool_result name="{message.name or ""}">\n{content}\n</tool_result>',
                }
            )
        else:
            out.append({"role": str(role), "content": content})
    return out


__all__ = ["Progress", "ToolRuntimeLLM"]
