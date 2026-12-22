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
CAPABILITIES = ["accounts", "chat"]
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
    version: str = "0.1.4"
    # the runtime's own token, when it uses one. It stays here; the phone never sees it.
    runtime_token: str = ""
    log: Callable[[str], None] = print

    supervisor: RuntimeSupervisor | None = None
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
    def _proxy(
        self, method: str, rest: str, body: dict[str, Any] | None, *, api: str = "accounts"
    ) -> tuple[int, dict[str, Any]]:
        url = self.runtime_url.rstrip("/") + f"/api/{api}" + rest
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.runtime_token:
            headers["Authorization"] = f"Bearer {self.runtime_token}"
        request = urllib.request.Request(url, method=method, data=data, headers=headers)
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

            def _chat(self, method: str, path: str) -> None:
                """The phone's chat, answered by the laptop's runtime.

                `POST /chat` with {text, thread_id?} starts or continues a conversation there;
                `GET /chat/{thread_id}/events` reads its timeline. The runtime's own token stays
                in the bridge: the phone only ever holds the pairing token.
                """
                if method == "POST" and path == "/chat":
                    length = int(self.headers.get("Content-Length") or 0)
                    raw = self.rfile.read(length) if length else b"{}"
                    try:
                        body = json.loads(raw or b"{}")
                    except json.JSONDecodeError:
                        self._send(400, {"error": "body is not JSON"})
                        return
                    text = str(body.get("text") or "").strip()
                    if not text:
                        self._send(400, {"error": "text is required"})
                        return
                    thread_id = str(body.get("thread_id") or "")
                    if not thread_id:
                        status, created = bridge._proxy(
                            "POST", "", {"title": "phone"}, api="threads"
                        )
                        if status not in (200, 201):
                            self._send(status, created)
                            return
                        thread_id = str(created.get("id") or "")
                        if not thread_id:
                            self._send(502, {"error": "the runtime created no thread"})
                            return
                    status, sent = bridge._proxy(
                        "POST", f"/{thread_id}/send", {"text": text}, api="threads"
                    )
                    self._send(status, {"thread_id": thread_id, **sent})
                    return
                if method == "GET" and path.startswith("/chat/") and path.endswith("/events"):
                    thread_id = path[len("/chat/") : -len("/events")].strip("/")
                    if not thread_id:
                        self._send(400, {"error": "thread id is required"})
                        return
                    status, events = bridge._proxy(
                        "GET", f"/{thread_id}/events?limit=200", None, api="threads"
                    )
                    self._send(status, events)
                    return
                self._send(404, {"error": f"no chat route {method} {path}"})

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
                            "runtime": bridge.supervisor.state() if bridge.supervisor else None,
                        },
                    )
                    return
                if path == "/accounts" or path.startswith("/accounts/"):
                    rest = path[len("/accounts") :]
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
                if path.startswith("/chat"):
                    self._chat(method, path)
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

        def runtime_line(item) -> str:  # noqa: ANN001, ARG001
            sup = self.supervisor
            if sup is None:
                return "الـ runtime: مش متظبط"
            state = sup.state()
            if state["up"]:
                return "الـ runtime: شغال"
            return "الـ runtime: واقف" + (f" ({state['error']})" if state["error"] else "")

        def restart_runtime(icon, item) -> None:  # noqa: ANN001, ARG001
            if self.supervisor is not None:
                self.supervisor.restart()

        def quit_all(icon, item) -> None:  # noqa: ANN001, ARG001
            if self.supervisor is not None:
                self.supervisor.stop()
            self.stop()
            icon.stop()

        menu = pystray.Menu(
            pystray.MenuItem(lambda item: f"بيسمع على: {self.address}", None, enabled=False),
            pystray.MenuItem(runtime_line, None, enabled=False),
            pystray.MenuItem("انسخ العنوان", copy_address),
            pystray.MenuItem("Restart runtime", restart_runtime),
            pystray.MenuItem("Quit", quit_all),
        )
        icon = pystray.Icon(APP, image, "Peacock Mythos bridge", menu)
        icon.run()


class RuntimeSupervisor:
    """Keeps the local runtime alive, so the person does not have to start it by hand.

    On launch it asks the runtime whether it is up; if not, it starts it, waits for it to answer,
    and restarts it if it dies - with a growing delay and a cap, so a broken install cannot spin.
    When the runtime refuses to start because the model endpoint is not configured, that reason is
    what the tray and the account screen say, not a generic failure.
    """

    MAX_RESTARTS = 5
    BACKOFF_S = (5, 10, 20, 40, 60)

    STARTUP_WAIT_S = 150

    def __init__(
        self,
        runtime_url: str,
        command: list[str] | None = None,
        log: Callable[[str], None] = print,
        log_file: Path | None = None,
    ) -> None:
        self.runtime_url = runtime_url.rstrip("/")
        self.command = command
        self.log = log
        self.process: Any = None
        self.restarts = 0
        self.last_error = ""
        self.starting = False
        self.log_file = log_file or (pairing_file().parent / "runtime.log")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ probing
    def healthy(self, timeout: float = 3.0) -> bool:
        try:
            with urllib.request.urlopen(self.runtime_url + "/api/health", timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace") or "{}")
                return bool(data.get("ok"))
        except Exception:  # noqa: BLE001
            return False

    def state(self) -> dict[str, Any]:
        up = self.healthy()
        if up:
            return {"up": True, "starting": False, "restarts": self.restarts, "error": ""}
        return {
            "up": False,
            "starting": self.starting,
            "restarts": self.restarts,
            # a state, not a failure: the tray says "starting" while it boots
            "error": self.last_error or ("بيبدأ…" if self.starting else "واقف"),
            "log_tail": self._log_tail(),
        }

    def _log_tail(self, limit: int = 300) -> str:
        try:
            text = self.log_file.read_text("utf-8", "replace")
        except OSError:
            return ""
        return text.strip()[-limit:]

    # ------------------------------------------------------------------ starting
    def _default_command(self) -> list[str]:
        port = "8765"
        if ":" in self.runtime_url.rsplit("/", 1)[-1]:
            port = self.runtime_url.rsplit(":", 1)[-1].split("/")[0]
        # Loopback only, and no token: the bridge is the only client, and it is the thing that
        # authenticates the phone. Without --no-auth the runtime demands a token the bridge does
        # not have, and every account route comes back 401 - which is exactly how the first 0.1.1
        # smoke run failed while /api/health answered happily.
        return [sys.executable, "--runtime", "--port", port, "--host", "127.0.0.1", "--no-auth"]

    def start_once(self) -> bool:
        if self.command is None:
            self.command = self._default_command()
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        self.starting = True
        try:
            with open(self.log_file, "ab") as sink:  # noqa: SIM115
                self.process = __import__("subprocess").Popen(  # noqa: S603
                    self.command,
                    stdout=sink,
                    stderr=__import__("subprocess").STDOUT,
                    stdin=__import__("subprocess").DEVNULL,
                )
        except Exception as exc:  # noqa: BLE001
            self.starting = False
            self.last_error = f"مش قادر أشغّل الـ runtime: {exc}"
            return False
        # wait for it to answer. A packaged runtime has to unpack and import first; on a slow
        # laptop that is over a minute, so this waits rather than declaring a failure.
        waited = 0
        while waited < self.STARTUP_WAIT_S:
            if self.healthy(timeout=2.0):
                self.starting = False
                self.last_error = ""
                return True
            if self.process.poll() is not None:
                break  # it exited: no point waiting
            time.sleep(2)
            waited += 2
        self.starting = False
        tail = self._log_tail()
        low = tail.lower()
        if "provider" in low or "api key" in low or "model" in low:
            self.last_error = "الـ runtime اشتغل بس الموديل مش متظبط: " + tail.strip()[-160:]
        elif tail.strip():
            self.last_error = "الـ runtime ما ردّش: " + tail.strip()[-160:]
        else:
            self.last_error = "الـ runtime ما ردّش (مفيش سجل)"
        return False

    def ensure(self) -> bool:
        """Bring it up if it is not up. Returns whether it is answering now."""
        if self.healthy():
            return True
        if self.restarts >= self.MAX_RESTARTS:
            self.last_error = "الـ runtime وقع كتير، وقفت المحاولة. من القائمة: Restart runtime."
            return False
        delay = self.BACKOFF_S[min(self.restarts, len(self.BACKOFF_S) - 1)]
        if self.restarts:
            self.log(f"runtime down; restart {self.restarts} after {delay}s")
            time.sleep(delay)
        self.restarts += 1
        return self.start_once()

    def watch(self, every_s: float = 10.0) -> None:
        """The background loop: keep it up while the bridge is running."""
        while not self._stop.wait(every_s):
            if self._stop.is_set():
                return
            if self.healthy():
                continue
            if self.process is not None and self.process.poll() is None:
                # still booting: leave it alone, the tray says "starting"
                continue
            self.ensure()

    def start(self) -> None:
        self.ensure()
        self._thread = threading.Thread(target=self.watch, daemon=True)
        self._thread.start()

    def start_async(self) -> None:
        """Bring the runtime up without holding the bridge's own port hostage.

        The phone must be able to reach /info the moment the bridge starts, even while the
        runtime is still cold - so the wait happens on its own thread.
        """

        def run() -> None:
            self.ensure()
            self.watch()

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    def restart(self) -> bool:
        self.stop_runtime()
        self.restarts = 0
        return self.ensure()

    def stop_runtime(self) -> None:
        if self.process is not None:
            try:
                self.process.terminate()
                self.process.wait(timeout=10)
            except Exception:  # noqa: BLE001
                try:
                    self.process.kill()
                except Exception:  # noqa: BLE001
                    pass
            self.process = None

    def stop(self) -> None:
        self._stop.set()
        self.stop_runtime()


def pairing_file() -> Path:
    return Path(
        os.environ.get("PEACOCK_BRIDGE_FILE", Path.home() / ".peacock-mythos" / "bridge.json")
    )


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
    if "--runtime" in sys.argv:
        # The bridge starts the runtime from the same installed executable.
        argv = [arg for arg in sys.argv[1:] if arg != "--runtime"]
        from peacock_mythos.cli import app as cli_app

        cli_app(["serve", "--no-qr", *argv])
        return 0
    token = load_or_create_token()
    port = int(os.environ.get("PEACOCK_BRIDGE_PORT", "49321"))
    runtime = os.environ.get("PEACOCK_RUNTIME_URL", "http://127.0.0.1:8765")
    bridge = BridgeLite(runtime_url=runtime, port=port, token=token)
    bridge.supervisor = RuntimeSupervisor(runtime, log=print)
    # the listener first: the phone can ask /info immediately, and the tray says the runtime is
    # still coming up instead of the whole app looking dead
    bridge.start()
    bridge.supervisor.start_async()
    print("pairing:", bridge.pairing, flush=True)
    bridge.run_with_tray()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
