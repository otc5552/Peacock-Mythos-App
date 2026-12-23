"""The runtime as an OpenAI-compatible chat endpoint: the one thing the phone talks to.

The phone should not know that two models exist, which tool ran, or what the routing
decided. It has one connection, it looks like any other chat API, and everything behind
that connection - the router, the model swap, the tool loop, the permissions - happens
on the laptop.

So this module speaks the shape the app already speaks:

* ``GET  /v1/models`` returns one entry, named after ``model_name``: Peacock Mythos.
* ``POST /v1/chat/completions`` takes the messages the app sends and returns an answer.
  With ``stream: true`` it answers in server-sent events, the way every chat client
  expects, and the runtime's own status lines ride along in the same stream instead of
  a second channel.
* ``GET  /v1/files/{name}`` hands back a file a turn produced, for the phone to open or
  download. The listing is per turn, so the app shows what that answer actually made.

Nothing here names a model, and nothing here is a second API for the phone to learn.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.config import ToolRuntimeConfig

Turn = Callable[..., dict[str, Any]]


class ChatMessage(BaseModel):
    role: str = "user"
    content: str | None = None


class ChatRequest(BaseModel):
    model: str = ""
    messages: list[ChatMessage] = Field(default_factory=list)
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = None


def _history(messages: list[ChatMessage]) -> tuple[list[dict[str, Any]], str]:
    """The app's messages as the runtime's history, plus the text of the last turn."""
    pairs = [
        {"role": message.role, "content": message.content or ""}
        for message in messages
        if message.content
    ]
    text = ""
    for message in reversed(pairs):
        if message["role"] == "user":
            text = message["content"]
            break
    history = pairs[: max(0, len(pairs) - 1)] if text else pairs
    return history, text


def _completion(model: str, content: str, *, prompt_tokens: int = 0) -> dict[str, Any]:
    return {
        "id": "chatcmpl-" + uuid.uuid4().hex,
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": len(content.split()),
            "total_tokens": prompt_tokens + len(content.split()),
        },
    }


def _chunk(model: str, *, content: str = "", finish: str | None = None, status: str = "") -> str:
    """One server-sent event in the shape a chat client reads.

    A status line is a chunk with no content and a ``peacock_status`` field: a client
    that does not know the field ignores it, and ours shows it while the turn works.
    """
    body: dict[str, Any] = {
        "id": "chatcmpl-stream",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "delta": {"content": content} if content else {},
                "finish_reason": finish,
            }
        ],
    }
    if status:
        body["peacock_status"] = status
    return "data: " + json.dumps(body, ensure_ascii=False) + "\n\n"


def create_app(
    config: ToolRuntimeConfig,
    *,
    turn: Turn | None = None,
) -> FastAPI:
    """The runtime's own HTTP surface. ``turn`` is the seam the tests use."""
    from peacock_mythos.toolrt import service as service_module

    runner: Turn = turn or service_module.turn
    app = FastAPI(title=config.model_name, docs_url=None, redoc_url=None, openapi_url=None)

    def authorised(authorization: str = Header(default="")) -> None:
        expected = config.runtime_token
        if not expected:
            return
        if authorization != f"Bearer {expected}":
            raise HTTPException(status_code=401, detail="that is not the runtime's token")

    @app.get("/healthz", dependencies=[Depends(authorised)])
    def healthz() -> dict[str, str]:
        return {"status": "ok", "model": config.model_name}

    @app.get("/v1/models", dependencies=[Depends(authorised)])
    def models() -> dict[str, Any]:
        # one model, because that is what there is as far as the app is concerned
        return {
            "object": "list",
            "data": [
                {
                    "id": config.model_name,
                    "object": "model",
                    "created": 0,
                    "owned_by": "peacock-mythos",
                }
            ],
        }

    @app.post("/v1/chat/completions", dependencies=[Depends(authorised)])
    def completions(body: ChatRequest) -> Any:
        history, text = _history(body.messages)
        if not text:
            raise HTTPException(status_code=400, detail="no user message to answer")

        if not body.stream:
            result = runner(config, text, history=history)
            reply = str(result.get("reply") or "")
            return _completion(config.model_name, reply, prompt_tokens=len(text.split()))

        return StreamingResponse(
            _stream(runner, config, text, history),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/v1/files/{name}", dependencies=[Depends(authorised)])
    def file(name: str) -> FileResponse:
        from peacock_mythos.toolrt.files import resolve

        path = resolve(config, name)
        if path is None:
            raise HTTPException(status_code=404, detail="no such file from this runtime")
        return FileResponse(path, filename=path.name)

    @app.get("/v1/files", dependencies=[Depends(authorised)])
    def files() -> dict[str, Any]:
        from peacock_mythos.toolrt.files import listing

        return {"object": "list", "data": listing(config)}

    return app


def _stream(
    runner: Turn,
    config: ToolRuntimeConfig,
    text: str,
    history: list[dict[str, Any]],
) -> Iterator[str]:
    """One answer as server-sent events, with the runtime's status in the same stream."""
    statuses: list[str] = []

    def progress(message: str, tool: str = "") -> None:
        # the turn runs in a worker thread; a plain list is enough for one turn
        statuses.append(message)

    yield _chunk(config.model_name, content="")
    for status in statuses:
        yield _chunk(config.model_name, status=status)
        statuses.remove(status)

    try:
        result = runner(config, text, history=history, progress=progress)
    except Exception as e:  # a turn that fails says so in the stream, never a hang
        logger.warning("[toolrt] a turn failed on the runtime endpoint: {}", e)
        yield _chunk(config.model_name, content=f"the turn failed: {e}", finish="stop")
        yield "data: [DONE]\n\n"
        return

    reply = str(result.get("reply") or "")
    for status in statuses:
        yield _chunk(config.model_name, status=status)
    for piece in _pieces(reply):
        yield _chunk(config.model_name, content=piece)
    yield _chunk(config.model_name, finish="stop")
    yield "data: [DONE]\n\n"


def _pieces(text: str) -> list[str]:
    """The reply in pieces, so a long answer starts arriving before it is finished."""
    words = text.split(" ")
    out: list[str] = []
    current: list[str] = []
    for word in words:
        current.append(word)
        if len(current) >= 12:
            out.append(" ".join(current) + " ")
            current = []
    if current:
        out.append(" ".join(current))
    return out or [""]


__all__ = ["ChatRequest", "create_app"]
