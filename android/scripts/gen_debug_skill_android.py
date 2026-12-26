#!/usr/bin/env python3
"""Stage the debug-server skill into the Android DEBUG-ONLY asset source set.

The bash twin (android/scripts/gen_debug_skill_android.sh) needs a real bash.
On a Windows machine without Git that name resolves to the WSL stub, which
exits 127 and fails the build, so the same work is done here with the Python
standard library and the Gradle task prefers this script when it is present.

Output: src/android/app/src/debug/assets/debug-skill/
  SKILL.md                        the manual (or a short placeholder)
  examples/minis_rpc_android.py   a stdlib JSON-RPC client for the debug server
  examples/curl.md                a curl quickstart

Nothing here is committed: src/debug/ is gitignored.
"""
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]  # <repo>/android, same base as the shell twin
SKILL_DIR = REPO_ROOT / ".claude" / "skills" / "debug-server"
OUT_DIR = REPO_ROOT / "src" / "android" / "app" / "src" / "debug" / "assets" / "debug-skill"

CLIENT = '''#!/usr/bin/env python3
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
                "401 Unauthorized - this is a non-loopback (LAN) connection, so a token is\\n"
                "required. Read it with:\\n"
                "  adb shell run-as com.openminis.app cat files/debug_server_token\\n"
                "then pass --token / MINIS_DEBUG_TOKEN. (Over `adb forward` no token is needed.)\\n"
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
'''

CURLDOC = """# Android debug server - curl quickstart

Port **5321** (iOS uses 8321). Plaintext JSON-RPC 2.0; no /pair, no envelope.

```bash
# Loopback via adb - no token needed
adb forward tcp:5321 tcp:5321
curl -s localhost:5321/ -d '{"jsonrpc":"2.0","id":1,"method":"debug.appInfo","params":{}}'

# LAN (non-loopback) - token required
TOK=$(adb shell run-as com.openminis.app cat files/debug_server_token)
curl -s http://<device-ip>:5321/ \\
     -H "X-Minis-Token: $TOK" \\
     -d '{"jsonrpc":"2.0","id":1,"method":"debug.appInfo","params":{}}'
```

Fetch this skill off the device (no auth on loopback):

```bash
curl -H 'Accept: text/markdown' localhost:5321/skill        # the manual
curl localhost:5321/skill                                   # JSON + inlined clients
curl localhost:5321/skill/examples/python > minis_rpc_android.py
```
"""


def main():
    examples = OUT_DIR / "examples"
    examples.mkdir(parents=True, exist_ok=True)
    manual = SKILL_DIR / "SKILL.md"
    if manual.is_file():
        shutil.copyfile(manual, OUT_DIR / "SKILL.md")
    else:
        (OUT_DIR / "SKILL.md").write_text(
            "# debug-server skill unavailable\n\nSKILL.md was not found at build time.\n",
            encoding="utf-8",
        )
    (examples / "minis_rpc_android.py").write_text(CLIENT, encoding="utf-8")
    (examples / "curl.md").write_text(CURLDOC, encoding="utf-8")
    print("[gen_debug_skill_android.py] staged skill assets -> %s" % OUT_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
