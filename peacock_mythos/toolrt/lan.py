"""The laptop on the same WiFi, with the internet off.

Tailscale needs the internet: it is how the phone reaches the laptop from anywhere.
On the sofa, with the router's uplink down, that path is gone, so there is a second
one. The laptop announces itself on the local network, and the phone that heard the
announcement can send a turn straight to it over plain HTTP with a shared token.

What this does not do: it never opens the runtime to the whole network without the
token, it never leaves the local subnet, and it is a fallback, not a replacement.
"""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from peacock_mythos.logger import logger

#: the port the laptop announces on, and the phone listens to
DISCOVERY_PORT = 8790
#: the port the turn endpoint answers on
DEFAULT_PORT = 8791
SERVICE = "peacock-mythos"


@dataclass(frozen=True)
class LanPeer:
    """A laptop that said hello on this network."""

    name: str
    host: str
    port: int
    fingerprint: str = ""

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/turn"

    def as_json(self) -> dict[str, Any]:
        return {
            "service": SERVICE,
            "name": self.name,
            "port": self.port,
            "fingerprint": self.fingerprint,
        }


def beacon_payload(peer: LanPeer) -> bytes:
    return json.dumps(peer.as_json(), ensure_ascii=False).encode()


def peer_from_payload(data: bytes, host: str) -> LanPeer | None:
    try:
        body = json.loads(data.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return None
    if body.get("service") != SERVICE:
        return None
    try:
        port = int(body.get("port") or 0)
    except (TypeError, ValueError):
        return None
    if not port:
        return None
    return LanPeer(
        name=str(body.get("name") or "computer"),
        host=host,
        port=port,
        fingerprint=str(body.get("fingerprint") or ""),
    )


class LanBeacon:
    """Announces this machine on the local network, once every few seconds."""

    def __init__(self, peer: LanPeer, *, interval: float = 5.0, port: int = DISCOVERY_PORT):
        self.peer = peer
        self.interval = interval
        self.port = port
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def send_once(self, target: str = "255.255.255.255") -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.sendto(beacon_payload(self.peer), (target, self.port))

    def start(self) -> None:
        if self._thread is not None:
            return

        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.send_once()
                except OSError as e:  # no network, no broadcast: try again next tick
                    logger.debug("lan beacon: {}", e)
                self._stop.wait(self.interval)

        self._thread = threading.Thread(target=loop, name="toolrt-lan-beacon", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None


def discover(*, timeout: float = 2.0, port: int = DISCOVERY_PORT) -> list[LanPeer]:
    """Listen for announcements for a moment and return the laptops that spoke.

    The phone does this on the same WiFi; a test does it against a beacon pointed at
    the loopback address.
    """
    peers: dict[str, LanPeer] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", port))
        sock.settimeout(0.5)
        deadline = timeout
        while deadline > 0:
            try:
                data, address = sock.recvfrom(4096)
            except TimeoutError:
                deadline -= 0.5
                continue
            peer = peer_from_payload(data, address[0])
            if peer is not None:
                peers[peer.fingerprint or f"{peer.host}:{peer.port}"] = peer
            deadline -= 0.1
    return list(peers.values())


class LanServer:
    """The laptop's direct endpoint: one turn, one token, no relay in between."""

    def __init__(
        self,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
        token: str,
        *,
        host: str = "0.0.0.0",
        port: int = DEFAULT_PORT,
    ):
        if not token:
            raise ValueError(
                "the LAN endpoint needs a token; an open port on a shared WiFi is not one"
            )
        self.handler = handler
        self.token = token
        self._server: ThreadingHTTPServer | None = None
        self._host = host
        self._port = port
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._server is not None:
            return int(self._server.server_address[1])
        return self._port

    def start(self) -> int:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args: Any) -> None:  # keep the log ours
                logger.debug("lan: " + fmt, *args)

            def _reply(self, status: int, body: dict[str, Any]) -> None:
                data = json.dumps(body, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:  # noqa: N802 - the http.server name
                if self.path.rstrip("/") not in ("/turn", ""):
                    self._reply(404, {"error": "not found"})
                    return
                if self.headers.get("Authorization", "") != f"Bearer {outer.token}":
                    self._reply(401, {"error": "unauthorized"})
                    return
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > 1_000_000:
                    self._reply(400, {"error": "bad body"})
                    return
                try:
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                except json.JSONDecodeError:
                    self._reply(400, {"error": "not json"})
                    return
                try:
                    result = outer.handler(body)
                except Exception as e:  # the caller gets the reason, not a stack trace
                    logger.warning("lan turn failed: {}", e)
                    self._reply(500, {"error": str(e)[:300]})
                    return
                self._reply(200, result)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/") == "/health":
                    self._reply(200, {"service": SERVICE, "ok": True})
                    return
                self._reply(404, {"error": "not found"})

        self._server = ThreadingHTTPServer((self._host, self._port), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="toolrt-lan-server", daemon=True
        )
        self._thread.start()
        logger.info("the LAN endpoint is on port {}", self.port)
        return self.port

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None


__all__ = [
    "DEFAULT_PORT",
    "DISCOVERY_PORT",
    "LanBeacon",
    "LanPeer",
    "LanServer",
    "SERVICE",
    "beacon_payload",
    "discover",
    "peer_from_payload",
]
