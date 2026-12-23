"""One tool call at a time: choose, constrain, check, run, retry with the real error.

The loop here is the whole point of the package. A small local model does three
things badly on its own: choosing from a long catalogue, filling arguments exactly,
and recovering after a tool refuses. Each one gets a mechanism:

* choosing: a constrained selection call whose only field is an enum of tool names
* filling: a constrained call whose schema is that one tool's arguments
* recovering: the real error goes back to the model, and it gets ``max_retries`` more
  goes before the turn reports what failed

Everything the loop decides is written to one JSONL line per step, because the trace
is also the training data a later LoRA would use.
"""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from peacock_mythos.logger import logger
from peacock_mythos.toolrt import schema as schemas
from peacock_mythos.toolrt.client import ChatClient
from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.registry import ToolOutcome, ToolRegistry

#: What the runtime tells the app it is doing. The app shows it; the phone gets it.
Emit = Callable[[str, dict[str, Any]], None]
Executor = Callable[[str, dict[str, Any]], Awaitable[ToolOutcome]]


@dataclass
class Step:
    """One validated tool call the model produced."""

    tool: str
    arguments: dict[str, Any]
    raw: str = ""
    attempts: int = 1
    index: int = 0

    def envelope(self) -> str:
        return json.dumps({"tool": self.tool, "arguments": self.arguments}, ensure_ascii=False)


@dataclass
class RuntimeTurn:
    """A finished turn: the answer, the calls that led to it, and the trace."""

    reply: str = ""
    steps: list[Step] = field(default_factory=list)
    trace: list[dict[str, Any]] = field(default_factory=list)
    failed: bool = False


class ToolRuntime:
    """The constrained call loop around one model server."""

    def __init__(
        self,
        config: ToolRuntimeConfig,
        client: ChatClient,
        *,
        session_id: str = "",
        log_dir: Path | None = None,
    ):
        self.config = config
        self.client = client
        self.session_id = session_id
        self._log_dir = log_dir

    # ------------------------------------------------------------------ the one call

    async def next_call(
        self,
        messages: list[dict[str, Any]],
        registry: ToolRegistry,
        *,
        emit: Emit | None = None,
    ) -> Step | None:
        """Ask for the next call, or None when the model would rather answer.

        Raises :class:`~peacock_mythos.toolrt.client.SchemaUnsupported` when the server
        cannot constrain output at all; the caller decides what to do about that.
        """
        catalogue = registry.limited(self.config.tool_limit)
        if not len(catalogue):
            return None
        system = schemas.system_prompt(
            model_name=self.config.model_name,
            tools=catalogue.to_openai(),
            examples=catalogue.examples(self.config.few_shot_per_tool),
            example_limit=self.config.few_shot_per_tool,
        )
        knowledge = self._knowledge(messages)
        if knowledge:
            system = f"{system}\n\n{knowledge}"
        conversation = _with_system(messages, system)

        name = await self._choose(conversation, catalogue, emit=emit)
        if not name:
            return None
        return await self._arguments(conversation, name, catalogue, emit=emit)

    def _knowledge(self, messages: list[dict[str, Any]]) -> str:
        """The pack pages for this request: what the tool is and how it is called.

        Retrieval happens here, before the choice, so the model reads the exact argument
        names for the tools that fit the request instead of the whole catalogue.
        """
        if not self.config.knowledge:
            return ""
        if getattr(self, "_index", None) is None:
            from peacock_mythos.toolrt.index import KnowledgeIndex

            directory = (
                Path(self.config.knowledge_dir).expanduser() if self.config.knowledge_dir else None
            )
            self._index = KnowledgeIndex.from_directory(directory)
        query = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                query = str(message.get("content") or "")
                break
        if not query.strip():
            return ""
        return self._index.context(
            query, k=self.config.knowledge_k, budget=self.config.knowledge_budget
        )

    async def _choose(
        self, messages: list[dict[str, Any]], registry: ToolRegistry, *, emit: Emit | None
    ) -> str:
        schema = schemas.selection_schema(registry.names())
        note = ""
        last_error = ""
        for attempt in range(1, self.config.max_retries + 2):
            _emit(emit, "choosing", attempt=attempt)
            started = time.monotonic()
            raw = await self.client.complete(_plus(messages, note), schema=schema, max_tokens=64)
            duration = int((time.monotonic() - started) * 1000)
            try:
                data = schemas.parse_object(raw)
                errors = schemas.validate(schema, data)
                if errors:
                    raise ValueError("; ".join(errors))
            except ValueError as e:
                last_error = str(e)
                self._log(
                    "selection_invalid",
                    attempt=attempt,
                    ok=False,
                    code="invalid_shape",
                    error=last_error,
                    duration_ms=duration,
                    raw=raw,
                )
                _emit(emit, "invalid", attempt=attempt, error=last_error)
                note = (
                    f"\n\nYour last reply was not usable: {last_error}. "
                    "Reply with one JSON object matching the schema."
                )
                continue
            name = str(data.get("tool") or "")
            self._log(
                "selected",
                attempt=attempt,
                ok=True,
                tool=name,
                duration_ms=duration,
            )
            _emit(emit, "selected", tool=name, attempt=attempt)
            return name
        logger.warning("the tool runtime could not get a valid selection: {}", last_error)
        return schemas.NO_TOOL

    async def _arguments(
        self,
        messages: list[dict[str, Any]],
        name: str,
        registry: ToolRegistry,
        *,
        emit: Emit | None,
    ) -> Step | None:
        spec = registry.get(name)
        if spec is None:
            return None
        schema = schemas.call_schema(name, spec.parameters)
        note = ""
        for attempt in range(1, self.config.max_retries + 2):
            _emit(emit, "filling", tool=name, attempt=attempt)
            started = time.monotonic()
            raw = await self.client.complete(
                messages if not note else _plus(messages, note), schema=schema
            )
            duration = int((time.monotonic() - started) * 1000)
            try:
                data = schemas.parse_object(raw)
                errors = schemas.validate(schema, data)
                if errors:
                    raise ValueError("; ".join(errors))
            except ValueError as e:
                self._log(
                    "arguments_invalid",
                    attempt=attempt,
                    ok=False,
                    tool=name,
                    code="invalid_arguments",
                    error=str(e),
                    duration_ms=duration,
                    raw=raw,
                )
                _emit(emit, "invalid", tool=name, attempt=attempt, error=str(e))
                note = (
                    f"\n\nThe arguments for {name} were not usable: {e}. "
                    "Reply with the same envelope and valid arguments."
                )
                continue
            arguments = data.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {}
            self._log(
                "called",
                attempt=attempt,
                ok=True,
                tool=name,
                duration_ms=duration,
                arguments=arguments,
            )
            return Step(tool=name, arguments=arguments, raw=raw, attempts=attempt)
        _emit(emit, "gave_up", tool=name)
        return None

    # ------------------------------------------------------------------ the whole turn

    async def run(
        self,
        messages: list[dict[str, Any]],
        registry: ToolRegistry,
        execute: Executor,
        *,
        emit: Emit | None = None,
        max_steps: int | None = None,
    ) -> RuntimeTurn:
        """Drive a whole turn: call, run, feed the result back, until the model answers.

        ``execute`` is the app's own executor (the Sentinel inside the app, a plain
        function in the standalone check). Its error text is what the model gets on the
        next round, which is what makes a failed call recoverable.
        """
        turn = RuntimeTurn()
        conversation = list(messages)
        budget = self.config.max_steps if max_steps is None else max_steps
        for index in range(max(0, budget)):
            step = await self.next_call(conversation, registry, emit=emit)
            if step is None:
                break
            step.index = index
            turn.steps.append(step)
            _emit(emit, "executing", tool=step.tool, step=index)
            started = time.monotonic()
            outcome = await execute(step.tool, step.arguments)
            duration = int((time.monotonic() - started) * 1000)
            self._log(
                "executed",
                step=index,
                ok=outcome.ok,
                tool=step.tool,
                code=outcome.code,
                error=outcome.error,
                duration_ms=duration,
            )
            _emit(
                emit,
                "executed",
                tool=step.tool,
                ok=outcome.ok,
                summary=outcome.for_model(200),
                step=index,
            )
            conversation = conversation + [
                {"role": "assistant", "content": step.envelope()},
                {
                    "role": "user",
                    "content": (
                        f'<tool_result name="{step.tool}">\n{outcome.for_model()}\n</tool_result>'
                    ),
                },
            ]
        _emit(emit, "answering")
        turn.reply = await self.client.complete(conversation, max_tokens=self.config.max_tokens)
        turn.trace = self._trace()
        return turn

    # ------------------------------------------------------------------ the record

    def _log(self, event: str, **fields: Any) -> None:
        record = {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "session": self.session_id,
            "model": self.config.model_name,
            "event": event,
            **fields,
        }
        if not self.config.log_prompts:
            record.pop("raw", None)
        try:
            directory = self._log_dir or Path(self.config.log_dir).expanduser()
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"{datetime.now():%Y-%m-%d}.jsonl"
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as e:  # a full disk must not take a turn down with it
            logger.warning("could not write the tool runtime log: {}", e)
        self._records.append(record)

    @property
    def _records(self) -> list[dict[str, Any]]:
        records = getattr(self, "_trace_records", None)
        if records is None:
            records = []
            self._trace_records = records
        return records

    def _trace(self) -> list[dict[str, Any]]:
        return list(self._records)


def _with_system(messages: list[dict[str, Any]], system: str) -> list[dict[str, Any]]:
    """Put the runtime's instructions in front of the conversation's own."""
    existing = [m for m in messages if m.get("role") == "system"]
    rest = [m for m in messages if m.get("role") != "system"]
    if existing:
        first = dict(existing[0])
        first["content"] = f"{first.get('content') or ''}\n\n{system}".strip()
        return [first, *rest]
    return [{"role": "system", "content": system}, *rest]


def _plus(messages: list[dict[str, Any]], note: str) -> list[dict[str, Any]]:
    if not note:
        return messages
    return [*messages, {"role": "user", "content": note.strip()}]


def _emit(emit: Emit | None, stage: str, **data: Any) -> None:
    if emit is None:
        return
    try:
        emit(stage, data)
    except Exception:  # a UI that is gone must not end the turn
        logger.debug("the tool runtime's progress listener failed", exc_info=True)


__all__ = ["Executor", "Emit", "RuntimeTurn", "Step", "ToolRuntime"]
