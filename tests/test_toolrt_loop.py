"""The call loop: the constraint is in the request, and the retry carries the real error."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.loop import ToolRuntime
from peacock_mythos.toolrt.registry import ToolOutcome, ToolRegistry, ToolSpec


class FakeClient:
    """A model server that answers from a script and remembers what it was asked."""

    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    async def complete(self, messages, *, schema=None, max_tokens=None) -> str:
        self.calls.append({"messages": messages, "schema": schema, "max_tokens": max_tokens})
        if not self.replies:
            raise AssertionError("the runtime asked for more replies than the script has")
        return self.replies.pop(0)

    async def aclose(self) -> None:
        return None


def registry(handler=None) -> ToolRegistry:
    return ToolRegistry(
        [
            ToolSpec(
                name="files",
                description="Read a file from the workspace.",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string", "minLength": 1}},
                    "required": ["path"],
                    "additionalProperties": False,
                },
                handler=handler,
                examples=[{"path": "notes.md"}],
            ),
            ToolSpec(name="web_search", description="Search the web."),
        ]
    )


def runtime(client: FakeClient, tmp_path: Path, **overrides: Any) -> ToolRuntime:
    config = ToolRuntimeConfig(log_dir=str(tmp_path / "logs"), **overrides)
    return ToolRuntime(config, client, session_id="test")


async def test_the_request_carries_a_closed_schema_for_the_choice(tmp_path: Path):
    client = FakeClient(['{"tool": "files"}', '{"tool": "files", "arguments": {"path": "a.md"}}'])
    step = await runtime(client, tmp_path).next_call(
        [{"role": "user", "content": "read a.md"}], registry()
    )
    assert step is not None and step.tool == "files"
    assert step.arguments == {"path": "a.md"}
    # the first request can only name a tool from the catalogue
    selection = client.calls[0]["schema"]
    assert selection["properties"]["tool"]["enum"] == ["files", "web_search", ""]
    assert selection["additionalProperties"] is False
    # the second is pinned to that one tool's arguments
    call = client.calls[1]["schema"]
    assert call["properties"]["tool"]["const"] == "files"
    assert call["properties"]["arguments"]["required"] == ["path"]
    # the catalogue and the example reach the prompt
    system = client.calls[0]["messages"][0]["content"]
    assert "files" in system and "notes.md" in system


async def test_a_bad_argument_is_retried_with_the_error_the_model_can_use(tmp_path: Path):
    client = FakeClient(
        [
            '{"tool": "files"}',
            '{"tool": "files", "arguments": {}}',
            '{"tool": "files", "arguments": {"path": "notes.md"}}',
        ]
    )
    step = await runtime(client, tmp_path).next_call(
        [{"role": "user", "content": "read it"}], registry()
    )
    assert step is not None
    assert step.attempts == 2
    retry_note = client.calls[2]["messages"][-1]["content"]
    assert "path is required" in retry_note


async def test_the_retry_cap_ends_the_turn_instead_of_looping(tmp_path: Path):
    client = FakeClient(
        [
            '{"tool": "files"}',
            '{"tool": "files", "arguments": {}}',
            '{"tool": "files", "arguments": {}}',
            '{"tool": "files", "arguments": {}}',
        ]
    )
    step = await runtime(client, tmp_path, max_retries=2).next_call(
        [{"role": "user", "content": "read it"}], registry()
    )
    assert step is None
    assert len(client.calls) == 4  # one choice, then three attempts (1 + max_retries)


async def test_a_tool_name_outside_the_catalogue_never_becomes_a_call(tmp_path: Path):
    client = FakeClient(['{"tool": "rm_rf"}', '{"tool": ""}'])
    step = await runtime(client, tmp_path).next_call(
        [{"role": "user", "content": "hi"}], registry()
    )
    assert step is None


async def test_the_turn_runs_the_tool_feeds_the_error_back_and_answers(tmp_path: Path):
    seen: list[tuple[str, dict[str, Any]]] = []

    async def execute(name: str, arguments: dict[str, Any]) -> ToolOutcome:
        seen.append((name, arguments))
        if len(seen) == 1:
            return ToolOutcome(ok=False, error="no such file: notes.md", code="not_found")
        return ToolOutcome(ok=True, output="the notes")

    client = FakeClient(
        [
            '{"tool": "files"}',
            '{"tool": "files", "arguments": {"path": "notes.md"}}',
            '{"tool": "files"}',
            '{"tool": "files", "arguments": {"path": "notes.md"}}',
            '{"tool": ""}',
            "Here are your notes.",
        ]
    )
    turn = await runtime(client, tmp_path).run(
        [{"role": "user", "content": "read my notes"}], registry(), execute
    )
    assert turn.reply == "Here are your notes."
    assert [name for name, _ in seen] == ["files", "files"]
    # the model got the real error, not a generic one
    fed_back = [
        c
        for c in client.calls
        if any("tool_result" in str(m.get("content")) for m in c["messages"])
    ]
    assert fed_back and "no such file: notes.md" in json.dumps(fed_back[0]["messages"])


async def test_every_step_is_in_the_trace(tmp_path: Path):
    async def execute(name: str, arguments: dict[str, Any]) -> ToolOutcome:
        return ToolOutcome(ok=True, output="ok")

    client = FakeClient(
        [
            '{"tool": "files"}',
            '{"tool": "files", "arguments": {"path": "a.md"}}',
            '{"tool": ""}',
            "done",
        ]
    )
    await runtime(client, tmp_path).run([{"role": "user", "content": "go"}], registry(), execute)
    logs = list((tmp_path / "logs").glob("*.jsonl"))
    assert logs, "the runtime must write one JSONL file per day"
    events = [json.loads(line)["event"] for line in logs[0].read_text().splitlines()]
    assert events[:4] == ["selected", "called", "executed", "selected"]
    record = json.loads(logs[0].read_text().splitlines()[1])
    assert record["tool"] == "files" and record["ok"] is True


@pytest.mark.parametrize(
    "bad", ['{"tool": "files"}', '{"tool": "files", "arguments": {"path": 3}}']
)
async def test_invalid_arguments_never_reach_the_executor(tmp_path: Path, bad: str):
    calls: list[str] = []

    async def execute(name: str, arguments: dict[str, Any]) -> ToolOutcome:
        calls.append(name)
        return ToolOutcome(ok=True, output="")

    client = FakeClient(
        [
            '{"tool": "files"}',
            bad,
            '{"tool": "files", "arguments": {"path": "a.md"}}',
            '{"tool": ""}',
            "done",
        ]
    )
    turn = await runtime(client, tmp_path).run(
        [{"role": "user", "content": "go"}], registry(), execute
    )
    assert calls == ["files"]
    assert turn.steps[0].arguments == {"path": "a.md"}
