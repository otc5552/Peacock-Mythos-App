"""One turn through the built-in tools: the local search works, a paid action does not."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.service import turn


class Scripted:
    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.seen: list[list[dict[str, Any]]] = []

    async def complete(self, messages, *, schema=None, max_tokens=None) -> str:
        self.seen.append(messages)
        return self.replies.pop(0)

    async def aclose(self) -> None:
        return None


def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("def handler(request):\n    return 'ok'\n")
    return root


def test_a_turn_finds_a_local_symbol_and_answers(tmp_path: Path):
    root = project(tmp_path)
    config = ToolRuntimeConfig(
        log_dir=str(tmp_path / "logs"), project_roots=[str(root)], knowledge=True
    )
    client = Scripted(
        [
            '{"tool": "project_search"}',
            '{"tool": "project_search", "arguments": {"query": "def handler"}}',
            '{"tool": ""}',
            "It is defined in app.py.",
        ]
    )
    result = turn(config, "where is handler defined?", client=client)
    assert result["reply"] == "It is defined in app.py."
    assert result["steps"][0]["tool"] == "project_search"
    # the knowledge pack for the local search reached the prompt
    system = client.seen[0][0]["content"]
    assert "project_search" in system and "app.py" not in system


def test_a_tool_that_needs_an_approval_is_refused_with_a_reason(tmp_path: Path):
    config = ToolRuntimeConfig(log_dir=str(tmp_path / "logs"))
    client = Scripted(
        [
            '{"tool": "gmail_send"}',
            '{"tool": "gmail_send", "arguments": {"to": "a@b.com", "subject": "hi", "body": "x"}}',
            '{"tool": ""}',
            "I cannot send that without your approval.",
        ]
    )
    result = turn(config, "send an email", client=client)
    assert result["steps"][0]["tool"] == "gmail_send"
    # the refusal is in the conversation the model answered from
    fed_back = [
        message for message in client.seen[-1] if "tool_result" in str(message.get("content"))
    ]
    assert fed_back and "needs an approval" in str(fed_back[-1]["content"])
