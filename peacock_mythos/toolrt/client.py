"""Talking to the local llama-server: one request, one JSON object back.

The server is the only thing on this machine that holds the model, and the runtime is
the only thing that talks to it. ``response_format`` with a JSON schema is what makes
the shape certain; a server that will not take it raises :class:`SchemaUnsupported`
so the caller can fall back to the prompt protocol instead of failing the turn.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

import httpx

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.config import ToolRuntimeConfig


class SchemaUnsupported(Exception):
    """The endpoint refused ``response_format``: it cannot constrain the output."""


class ChatClient(Protocol):
    """What the runtime needs from a model server. Tests implement this, not HTTP."""

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> str: ...

    async def aclose(self) -> None: ...


class LlamaServerClient:
    """llama-server's OpenAI-compatible chat endpoint, with the schema attached.

    ``model_key`` picks which of the two servers this client talks to and which
    sampling it asks for. It defaults to the general model, so nothing that existed
    before this had to change.
    """

    def __init__(
        self,
        config: ToolRuntimeConfig,
        *,
        http: httpx.AsyncClient | None = None,
        model_key: str = "general",
        base_url: str | None = None,
    ):
        self.config = config
        self.model_key = model_key
        self._base_url = (base_url or config.base_url_for(model_key)).rstrip("/")
        self._http = http
        self._owns_http = http is None

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self.config.request_timeout)
            self._owns_http = True
        return self._http

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> str:
        sampling = self.config.sampling_for(self.model_key)
        ceiling = (
            self.config.max_tokens if self.model_key == "general" else self.config.code.max_tokens
        )
        body: dict[str, Any] = {
            # one name for the app; the server does not care what it is called
            "model": self.config.model_name,
            "messages": messages,
            "temperature": sampling["temperature"],
            "top_p": sampling["top_p"],
            "top_k": sampling["top_k"],
            "max_tokens": max_tokens or ceiling,
            "stream": False,
        }
        if schema is not None:
            # llama.cpp takes the OpenAI wrapper and the plain form; send the wrapper.
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "tool_call", "strict": True, "schema": schema},
            }
        client = self._client()
        try:
            response = await client.post(
                self._base_url + "/v1/chat/completions", headers=self._headers(), json=body
            )
        except httpx.HTTPError as e:
            raise ConnectionError(f"the model server is not reachable: {e}") from e
        if response.status_code == 400 and _says_no_schema(response.text):
            raise SchemaUnsupported(response.text[:400])
        if response.status_code >= 400:
            raise ConnectionError(
                f"the model server answered {response.status_code}: {response.text[:400]}"
            )
        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise ValueError("the model server returned no choices")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if content is None:
            raise ValueError("the model server returned an empty message")
        return str(content)

    async def health(self) -> bool:
        """True when the server answers its health check. Public, no key needed."""
        try:
            response = await self._client().get(
                self._base_url + self.config.health_path, timeout=self.config.health_timeout
            )
        except httpx.HTTPError:
            return False
        if response.status_code != 200:
            return False
        try:
            body = response.json()
        except json.JSONDecodeError:
            return True
        return str(body.get("status", "ok")).lower() in (
            "ok",
            "ready",
            "healthy",
            "no slot available",
        )

    async def aclose(self) -> None:
        if self._http is not None and self._owns_http:
            await self._http.aclose()
            self._http = None


def _says_no_schema(text: str) -> bool:
    """Did the server refuse the schema, rather than the request in general?"""
    lowered = (text or "").lower()
    markers = ("response_format", "json_schema", "json schema", "grammar", "schema")
    return any(marker in lowered for marker in markers)


def parse_json_reply(raw: str) -> Any:
    """The model's JSON, tolerating the fences a small model adds anyway."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1] if "\n" in text else text
        if text.endswith("```"):
            text = text[:-3]
    try:
        return json.loads(text, strict=False)
    except json.JSONDecodeError:
        logger.debug("a constrained reply was not JSON: {!r}", text[:200])
        raise


__all__ = ["ChatClient", "LlamaServerClient", "SchemaUnsupported", "parse_json_reply"]
