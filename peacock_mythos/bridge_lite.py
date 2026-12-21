"""The laptop bridge on its own: a small tray app that lets the phone reach the runtime here.

The desktop app (the Codex-style UI) is a separate product. This is the part a phone actually
needs: it answers on the local network, proxies the runtime's account routes, and does nothing
else. It starts with the session, shows a tray icon with the address to pair with, and quits from
that menu.

Rules, unchanged from the desktop bridge:

* bound to the local network only - a request whose peer is not on a private range or the tailnet
  is refused, so a public interface can never reach it;
* every request carries the pairing token, compared in constant time;
* request bodies on the account routes are never logged. A secret in a log is the same as a
  secret in the repo;
* the phone learns nothing it does not need: `/info` and the account routes, nothing else.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

APP = "peacock-mythos-bridge"
CAPABILITIES = ["accounts"]
MAX_BODY = 64 * 1024


def new_token() -> str:
    return secrets.token_urlsafe(32)


def lan_address() -> str:
    """The address a phone on the same Wi-Fi can reach."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))  # no packet is sent for UDP
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        try:
            sock.close()
        except Exception:  # noqa: BLE001
            pass


def is_private_peer(host: str) -> bool:
    """Local network, loopback, or the tailnet. Anything else is not the user's own device."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.is_loopback or address.is_private:
        return True
    # CGNAT 100.64.0.0/10 is what Tailscale hands out; Python counts it as not private.
    return address in ipaddress.ip_network("100.64.0.0/10")


@dataclass
class BridgeLite:
    runtime_url: str = "http://127.0.0.1:8765"
    port: int = 0
    token: str = field(default_factory=new_token)
    version: str = "0.1.0"
    log: Callable[[str], None] = print

    _server: ThreadingHTTPServer | None = None
    _thread: threading.Thread | None = None
    started_at: str = ""

    @property
    def address(self) -> str:
        host = lan_address()
        port = self._server.server_address[1] if self._server else self.port
        return f"http://{host}:{port}"

    @property
    def pairing(self) -> str:
        return f"peacock://pair?url={self.address}&token={self.token}"

    # ------------------------------------------------------------------ proxy
    def _proxy(self, method: str, rest: str, body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
        url = self.runtime_url.rstrip("/") + "/api/accounts" + rest
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            url,
            method=method,
            data=data,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(raw or "{}")
            except json.JSONDecodeError:
                return exc.code, {"error": raw[:400]}
        except Exception as exc:  # noqa: BLE001
            return 503, {
                "error": f"the Peacock runtime is not answering at {self.runtime_url} "
                f"({type(exc).__name__})"
            }

    # ------------------------------------------------------------------ serving
    def handler(self) -> type[BaseHTTPRequestHandler]:
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "PeacockBridge/" + bridge.version

            def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
                # Only the method and the path: never a body, never a header.
                bridge.log(f"{self.command} {self.path.split('?')[0]}")

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _authorized(self) -> bool:
                header = self.headers.get("Authorization", "")
                if not header.startswith("Bearer "):
                    return False
                given = header[7:].strip()
                return hmac.compare_digest(given, bridge.token)

            def _peer_ok(self) -> bool:
                return is_private_peer(self.client_address[0])

            def do_GET(self) -> None:  # noqa: N802
                self._route("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._route("POST")

            def do_DELETE(self) -> None:  # noqa: N802
                self._route("DELETE")

            def _route(self, method: str) -> None:
                if not self._peer_ok():
                    self._send(403, {"error": "only a device on the same network may use this"})
                    return
                if not self._authorized():
                    self._send(401, {"error": "pairing token missing or wrong"})
                    return
                path = self.path.split("?")[0]
                if method == "GET" and path == "/info":
                    self._send(
                        200,
                        {
                            "app": APP,
                            "version": bridge.version,
                            "host": socket.gethostname(),
                            "platform": sys.platform,
                            "capabilities": CAPABILITIES,
                            "started_at": bridge.started_at,
                        },
                    )
                    return
                if path == "/accounts" or path.startswith("/accounts/"):
                    rest = path[len("/accounts"):]
                    import re

                    allowed = (
                        (method == "GET" and rest == "")
                        or (method == "DELETE" and re.fullmatch(r"/[a-z]+", rest) is not None)
                        or (
                            method == "POST"
                            and re.fullmatch(r"/[a-z]+/(secrets|test|client-id)", rest) is not None
                        )
                        or (method == "POST" and rest in ("/github/device", "/github/device/poll"))
                    )
                    if not allowed:
                        self._send(404, {"error": f"no accounts route {method} {path}"})
                        return
                    body = None
                    if method == "POST":
                        length = int(self.headers.get("Content-Length") or 0)
                        if length > MAX_BODY:
                            self._send(413, {"error": "body too large"})
                            return
                        raw = self.rfile.read(length) if length else b"{}"
                        try:
                            body = json.loads(raw or b"{}")
                        except json.JSONDecodeError:
                            self._send(400, {"error": "body is not JSON"})
                            return
                    status, payload = bridge._proxy(method, rest, body)
                    self._send(status, payload)
                    return
                self._send(404, {"error": f"no route {method} {path}"})

        return Handler

    def start(self) -> BridgeLite:
        self.started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._server = ThreadingHTTPServer(("0.0.0.0", self.port), self.handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self.log(f"listening on {self.address}")
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    # ------------------------------------------------------------------ tray
    def run_with_tray(self) -> None:
        """A tray icon with the address and a Quit. Falls back to a quiet console loop."""
        try:
            import pystray  # type: ignore
            from PIL import Image, ImageDraw  # type: ignore
        except Exception:  # noqa: BLE001 - no tray here: keep serving
            self.log("no tray available; serving until stopped")
            try:
                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                self.stop()
            return

        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((6, 6, 58, 58), fill=(212, 175, 55, 255))
        draw.ellipse((22, 22, 42, 42), fill=(20, 20, 20, 255))

        def copy_address(icon, item) -> None:  # noqa: ANN001, ARG001
            try:
                import tkinter  # type: ignore

                root = tkinter.Tk()
                root.withdraw()
                root.clipboard_clear()
                root.clipboard_append(self.address)
                root.destroy()
            except Exception:  # noqa: BLE001
                self.log("copy: " + self.address)

        menu = pystray.Menu(
            pystray.MenuItem(lambda item: f"Listening: {self.address}", None, enabled=False),
            pystray.MenuItem("Copy address", copy_address),
            pystray.MenuItem("Quit", lambda icon, item: (self.stop(), icon.stop())),  # noqa: ARG005
        )
        icon = pystray.Icon(APP, image, "Peacock Mythos bridge", menu)
        icon.run()


def pairing_file() -> Path:
    return Path(os.environ.get("PEACOCK_BRIDGE_FILE", Path.home() / ".peacock-mythos" / "bridge.json"))


def load_or_create_token(path: Path | None = None) -> str:
    """A token that survives a restart, so the phone does not have to pair again every boot."""
    path = path or pairing_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text("utf-8"))
        token = str(data.get("token") or "")
        if token:
            return token
    except (OSError, json.JSONDecodeError):
        pass
    token = new_token()
    try:
        path.touch(mode=0o600, exist_ok=True)
        path.write_text(json.dumps({"token": token}), "utf-8")
    except OSError:
        pass
    return token


def main() -> int:
    token = load_or_create_token()
    port = int(os.environ.get("PEACOCK_BRIDGE_PORT", "49321"))
    runtime = os.environ.get("PEACOCK_RUNTIME_URL", "http://127.0.0.1:8765")
    bridge = BridgeLite(runtime_url=runtime, port=port, token=token)
    bridge.start()
    print("pairing:", bridge.pairing, flush=True)
    bridge.run_with_tray()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
