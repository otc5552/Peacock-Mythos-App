"""The same-WiFi path: a beacon, a direct endpoint, and a token that is not optional."""

from __future__ import annotations

import json
import socket
from typing import Any

import httpx
import pytest

from peacock_mythos.toolrt.lan import (
    DISCOVERY_PORT,
    LanBeacon,
    LanPeer,
    LanServer,
    beacon_payload,
    peer_from_payload,
)


def test_a_beacon_round_trips_and_ignores_other_services():
    peer = LanPeer(name="laptop", host="192.168.1.20", port=8791, fingerprint="abc")
    payload = beacon_payload(peer)
    back = peer_from_payload(payload, "192.168.1.20")
    assert back == peer
    assert back is not None and back.url == "http://192.168.1.20:8791/turn"
    assert peer_from_payload(b'{"service":"something-else"}', "1.2.3.4") is None
    assert peer_from_payload(b"not json", "1.2.3.4") is None


def test_a_beacon_reaches_a_listener_on_this_machine():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        port = receiver.getsockname()[1]
        receiver.settimeout(2)
        beacon = LanBeacon(LanPeer(name="laptop", host="127.0.0.1", port=8791), port=port)
        beacon.send_once("127.0.0.1")
        data, _ = receiver.recvfrom(4096)
    assert peer_from_payload(data, "127.0.0.1") is not None


def test_the_endpoint_needs_its_token_and_answers_a_turn():
    seen: list[dict[str, Any]] = []

    def handler(body: dict[str, Any]) -> dict[str, Any]:
        seen.append(body)
        return {"reply": "done", "steps": []}

    server = LanServer(handler, "s3cret", port=0)
    port = server.start()
    try:
        url = f"http://127.0.0.1:{port}/turn"
        ok = httpx.post(url, json={"text": "hello"}, headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 200 and ok.json()["reply"] == "done"
        assert seen == [{"text": "hello"}]

        refused = httpx.post(url, json={"text": "hello"})
        assert refused.status_code == 401
        assert httpx.get(f"http://127.0.0.1:{port}/health").json()["ok"] is True
    finally:
        server.stop()


def test_an_endpoint_without_a_token_is_refused_at_construction():
    with pytest.raises(ValueError, match="token"):
        LanServer(lambda body: {}, "")


def test_the_beacon_starts_and_stops_cleanly():
    beacon = LanBeacon(
        LanPeer(name="laptop", host="127.0.0.1", port=8791), interval=0.2, port=DISCOVERY_PORT
    )
    beacon.start()
    beacon.start()  # idempotent
    beacon.stop()
    beacon.stop()
    assert json.loads(beacon_payload(beacon.peer))["service"] == "peacock-mythos"
