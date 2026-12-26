#!/usr/bin/env python3
"""Minis ANDROID debug server client (stdlib only).

Usage:
    python3 minis_rpc_android.py [--host HOST:PORT] [--token TOKEN] <method> [params-json]

Examples:
    adb forward tcp:5321 tcp:5321
    python3 minis_rpc_android.py debug.appInfo '{}'

Android differs from iOS: port 5321, plaintext JSON-RPC 2.0, no envelope and
no /pair step. Loopback needs no token; a LAN client sends the per-install
token from `adb shell run-as com.openminis.app cat files/debug_server_token`
as X-Minis-Token (Authorization: Bearer also accepted), or MINIS_DEBUG_TOKEN.
"""

import json
import os
import sys
import urllib.error
import urllib.request


def call(host, method, params, token):
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": method, "params": params,
    }).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Minis-Token"] = token
    req = urllib.request.Request("http://%s/" % host, data=body,
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        payload = e.read().decode(errors="replace")
        if e.code == 401:
            raise SystemExit(
                "401 Unauthorized - this is a non-loopback (LAN) connection, so a token is\n"
                "required. Read it with:\n"
                "  adb shell run-as com.openminis.app cat files/debug_server_token\n"
                "then pass --token / MINIS_DEBUG_TOKEN. (Over `adb forward` no token is needed.)\n"
                "server said: %s" % payload
            )
        raise SystemExit("HTTP %s: %s" % (e.code, payload))


def main():
    args = sys.argv[1:]
    host = "localhost:5321"
    token = os.environ.get("MINIS_DEBUG_TOKEN")
    while args and args[0].startswith("--"):
        if args[0] == "--host":
            host = args[1]; args = args[2:]
        elif args[0] == "--token":
            token = args[1]; args = args[2:]
        else:
            raise SystemExit("unknown flag %s" % args[0])
    if not args:
        raise SystemExit(__doc__)
    method = args[0]
    params = json.loads(args[1]) if len(args) > 1 else {}
    print(json.dumps(call(host, method, params, token), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
