"""The adapter: the app's own loop, with the call coming from the constrained runtime."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from peacock_mythos.llm.base import BaseLLM
from peacock_mythos.schema import LLMResponse, Message
from peacock_mythos.toolrt.adapter import ToolRuntimeLLM
from peacock_mythos.toolrt.client import SchemaUnsupported
from peacock_mythos.toolrt.config import ToolRuntimeConfig

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "files",
            "description": "Read a file from the workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    }
]


class Inner(BaseLLM):
    """The app's ordinary client, replaced by a fixed answer in these tests."""

    name = "inner"

    def __init__(self, text: str = "the answer"):
        self.text = text
        self.asked: list[list[Message]] = []

    async def ask(self, messages, tools=None, tool_choice="auto", **kwargs: Any) -> LLMResponse:
        self.asked.append(list(messages))
        return LLMResponse(content=self.text, finish_reason="stop")


class Scripted:
    def __init__(self, replies: list[Any]):
        self.replies = list(replies)
        self.schemas: list[Any] = []

    async def complete(self, messages, *, schema=None, max_tokens=None) -> str:
        self.schemas.append(schema)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def aclose(self) -> None:
        return None


def adapter(script: Scripted, inner: Inner | None = None, tmp_path: Path | None = None):
    config = ToolRuntimeConfig(log_dir=str(tmp_path or Path("/tmp") / "toolrt-adapter-test"))
    return ToolRuntimeLLM(inner or Inner(), config, client=script)


async def test_a_valid_call_comes_back_as_a_tool_call_and_nothing_else(tmp_path: Path):
    script = Scripted(['{"tool": "files"}', '{"tool": "files", "arguments": {"path": "a.md"}}'])
    inner = Inner()
    llm = adapter(script, inner, tmp_path)
    response = await llm.ask([Message.user("read a.md")], TOOLS)
    assert response.content is None
    assert response.finish_reason == "tool_calls"
    assert [call.name for call in response.tool_calls] == ["files"]
    assert response.tool_calls[0].arguments == {"path": "a.md"}
    assert inner.asked == []  # the inner client was not asked to guess a call


async def test_no_tool_means_the_ordinary_answer(tmp_path: Path):
    script = Scripted(['{"tool": ""}'])
    inner = Inner("nothing to do")
    llm = adapter(script, inner, tmp_path)
    response = await llm.ask([Message.user("hello")], TOOLS)
    assert response.content == "nothing to do"
    assert response.tool_calls == []
    assert len(inner.asked) == 1


async def test_a_server_that_cannot_constrain_output_falls_back_to_the_prompt(tmp_path: Path):
    script = Scripted([SchemaUnsupported("response_format is not supported")])
    inner = Inner('<tool_call>\n{"name": "files", "arguments": {"path": "a.md"}}\n</tool_call>')
    llm = adapter(script, inner, tmp_path)
    response = await llm.ask([Message.user("read a.md")], TOOLS)
    assert [call.name for call in response.tool_calls] == ["files"]
    assert response.tool_calls[0].arguments == {"path": "a.md"}
    # and the next turn goes straight to the fallback, not back to the schema
    script.replies.append("done")
    await llm.ask([Message.user("again")], TOOLS)
    assert len(script.schemas) == 1


async def test_progress_reaches_the_listener_with_the_tool_name(tmp_path: Path):
    seen: list[tuple[str, str]] = []
    script = Scripted(['{"tool": "files"}', '{"tool": "files", "arguments": {"path": "a.md"}}'])
    llm = adapter(script, Inner(), tmp_path)
    llm.progress = lambda text, tool: seen.append((text, tool))
    await llm.ask([Message.user("read a.md")], TOOLS)
    assert seen[0] == ("choosing a tool", "")
    assert ("calling files", "files") in seen
