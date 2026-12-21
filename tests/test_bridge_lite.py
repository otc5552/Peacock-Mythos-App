"""The standalone bridge: it answers the phone, and only the phone's own network.

What these tests hold it to:

- no token, no answer; the same answer for a missing token and a wrong one;
- a peer outside the local network or the tailnet is refused before anything else;
- the account routes proxy to the runtime, and a typed secret never appears in the log;
- when the runtime is down the bridge says so and echoes nothing.
"""

import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from peacock_mythos.bridge_lite import BridgeLite, is_private_peer, load_or_create_token


@pytest.fixture()
def fake_runtime():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: A003
            pass

        def _reply(self, payload, status=200):
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):  # noqa: N802
            seen.append(("GET", self.path))
            self._reply({"connections": [{"name": "gmail", "present": False}]})

        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b"{}"
            seen.append(("POST", self.path, body.decode()))
            self._reply({"ok": True})

        def do_DELETE(self):  # noqa: N802
            seen.append(("DELETE", self.path))
            self._reply({"ok": True})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", seen
    server.shutdown()


def _call(bridge, method, path, body=None, token=None):
    url = f"http://127.0.0.1:{bridge._server.server_address[1]}{path}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url,
        method=method,
        data=data,
        headers={
            "Authorization": f"Bearer {token if token is not None else bridge.token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode() or "{}")


def test_peer_must_be_on_the_users_own_network():
    assert is_private_peer("127.0.0.1")
    assert is_private_peer("192.168.1.20")
    assert is_private_peer("10.0.0.5")
    assert is_private_peer("100.101.102.103")  # tailnet
    assert not is_private_peer("8.8.8.8")
    assert not is_private_peer("93.184.216.34")  # a real public address


def test_no_token_no_answer(fake_runtime):
    runtime_url, _ = fake_runtime
    bridge = BridgeLite(runtime_url=runtime_url, port=0, token="right", log=lambda _: None).start()
    try:
        missing, _ = _call(bridge, "GET", "/info", token="")
        wrong, _ = _call(bridge, "GET", "/info", token="nope")
        assert missing == 401 and wrong == 401
        ok, body = _call(bridge, "GET", "/info")
        assert ok == 200 and body["app"] == "peacock-mythos-bridge"
    finally:
        bridge.stop()


def test_accounts_proxy_and_no_secret_in_the_log(fake_runtime):
    runtime_url, seen = fake_runtime
    logged = []
    bridge = BridgeLite(runtime_url=runtime_url, port=0, token="t", log=logged.append).start()
    try:
        status, body = _call(bridge, "GET", "/accounts")
        assert status == 200 and body["connections"][0]["name"] == "gmail"

        secret = "abcd efgh ijkl mnop"
        status, body = _call(
            bridge,
            "POST",
            "/accounts/gmail/secrets",
            {"GMAIL_ADDRESS": "someone@gmail.com", "GMAIL_PASSWORD": secret},
        )
        assert status == 200 and body["ok"] is True
        # the runtime got it, the log did not
        assert any(call[1] == "/api/accounts/gmail/secrets" for call in seen)
        assert not any(secret in line for line in logged)
        assert not any("someone@gmail.com" in line for line in logged)

        status, _ = _call(bridge, "DELETE", "/accounts/github")
        assert status == 200
    finally:
        bridge.stop()


def test_unknown_route_is_refused(fake_runtime):
    runtime_url, _ = fake_runtime
    bridge = BridgeLite(runtime_url=runtime_url, port=0, token="t", log=lambda _: None).start()
    try:
        status, _ = _call(bridge, "POST", "/accounts/gmail/nonsense", {})
        assert status == 404
        status, _ = _call(bridge, "GET", "/shell")
        assert status == 404  # this build serves the phone's account screen, nothing more
    finally:
        bridge.stop()


def test_runtime_down_says_so_without_echoing(fake_runtime):
    bridge = BridgeLite(
        runtime_url="http://127.0.0.1:9", port=0, token="t", log=lambda _: None
    ).start()
    try:
        status, body = _call(
            bridge, "POST", "/accounts/github/secrets", {"GITHUB_TOKEN": "ghp_secret"}
        )
        assert status == 503
        assert "not answering" in body["error"]
        assert "ghp_secret" not in json.dumps(body)
    finally:
        bridge.stop()


def test_token_survives_a_restart(tmp_path):
    path = tmp_path / "bridge.json"
    first = load_or_create_token(path)
    assert first and load_or_create_token(path) == first


# ---- the supervisor: he should not have to start anything ---------------------------------


def test_supervisor_starts_the_runtime_when_it_is_not_up(tmp_path):
    """A fake runtime that only answers after it is started by the supervisor."""
    import sys
    import time

    from peacock_mythos.bridge_lite import RuntimeSupervisor

    port = 4899
    script = (
        "import json, http.server\n"
        f"class H(http.server.BaseHTTPRequestHandler):\n"
        "    def log_message(self,*a): pass\n"
        "    def do_GET(self):\n"
        "        b=json.dumps({'ok':True}).encode()\n"
        "        self.send_response(200); self.send_header('Content-Length',str(len(b))); self.end_headers()\n"
        "        self.wfile.write(b)\n"
        f"http.server.HTTPServer(('127.0.0.1',{port}),H).serve_forever()\n"
    )
    sup = RuntimeSupervisor(
        f"http://127.0.0.1:{port}",
        command=[sys.executable, "-c", script],
        log=lambda _: None,
    )
    try:
        assert sup.healthy() is False
        assert sup.ensure() is True
        assert sup.healthy() is True
        assert sup.state()["up"] is True
        # kill it: the supervisor brings it back
        sup.stop_runtime()
        time.sleep(0.5)
        assert sup.healthy() is False
        assert sup.ensure() is True
        assert sup.restarts >= 1
    finally:
        sup.stop()


def test_supervisor_gives_up_after_the_cap():
    from peacock_mythos.bridge_lite import RuntimeSupervisor

    sup = RuntimeSupervisor(
        "http://127.0.0.1:9", command=["definitely-not-a-command"], log=lambda _: None
    )
    sup.restarts = sup.MAX_RESTARTS
    assert sup.ensure() is False
    assert "وقفت المحاولة" in sup.last_error


def test_supervisor_reports_an_unconfigured_model_in_its_own_words(tmp_path):
    import sys

    from peacock_mythos.bridge_lite import RuntimeSupervisor

    # a process that prints a provider error and exits: the message must reach the tray
    script = "import sys; print('provider error: no api key configured'); sys.exit(1)"
    sup = RuntimeSupervisor(
        "http://127.0.0.1:9",
        command=[sys.executable, "-c", script],
        log=lambda _: None,
    )
    assert sup.start_once() is False
    assert "الموديل مش متظبط" in sup.last_error


def test_the_runtime_it_starts_is_loopback_only_and_needs_no_token():
    """The bridge is the only client of its own runtime, and it is the one authenticating the
    phone. A runtime that demands its own token makes every account route a 401."""
    from peacock_mythos.bridge_lite import RuntimeSupervisor

    sup = RuntimeSupervisor("http://127.0.0.1:8765", log=lambda _: None)
    command = sup._default_command()
    assert "--no-auth" in command
    assert "127.0.0.1" in command
    assert "--port" in command


# ---- chat: the phone's message runs in the laptop's runtime --------------------------------


def test_chat_creates_a_thread_then_sends_and_reads_events():
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from peacock_mythos.bridge_lite import BridgeLite

    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: A003
            pass

        def _reply(self, payload, status=200):
            raw = _json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b"{}"
            seen.append(("POST", self.path, body.decode(), self.headers.get("Authorization")))
            if self.path == "/api/threads":
                self._reply({"id": "t_1", "title": "phone"})
            else:
                self._reply({"event": {"type": "user", "text": _json.loads(body).get("text")}})

        def do_GET(self):  # noqa: N802
            seen.append(("GET", self.path, "", self.headers.get("Authorization")))
            self._reply({"events": [{"type": "assistant", "text": "done: 3 repos"}]})

    runtime = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=runtime.serve_forever, daemon=True).start()
    logged = []
    bridge = BridgeLite(
        runtime_url=f"http://127.0.0.1:{runtime.server_address[1]}",
        port=0,
        token="pair-token",
        runtime_token="runtime-secret",
        log=logged.append,
    ).start()
    try:
        status, body = _call(bridge, "POST", "/chat", {"text": "scan my repo"})
        assert status == 200 and body["thread_id"] == "t_1"
        # the runtime's own token travelled with the request, the phone's did not
        posts = [c for c in seen if c[0] == "POST"]
        assert posts[0][1] == "/api/threads"
        assert posts[1][1] == "/api/threads/t_1/send"
        assert posts[1][3] == "Bearer runtime-secret"
        # and the phone's message is nowhere in the bridge's log
        assert not any("scan my repo" in line for line in logged)

        status, events = _call(bridge, "GET", "/chat/t_1/events")
        assert status == 200 and events["events"][0]["type"] == "assistant"
    finally:
        bridge.stop()
        runtime.shutdown()


def test_chat_refuses_an_empty_message(fake_runtime):
    runtime_url, _ = fake_runtime
    bridge = BridgeLite(runtime_url=runtime_url, port=0, token="t", log=lambda _: None).start()
    try:
        status, body = _call(bridge, "POST", "/chat", {"text": "   "})
        assert status == 400 and "text is required" in body["error"]
    finally:
        bridge.stop()
