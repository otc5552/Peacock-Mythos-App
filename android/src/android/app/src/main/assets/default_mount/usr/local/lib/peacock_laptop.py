#!/usr/bin/env python3
"""Peacock laptop control via the Peacock Bridge on the user's laptop.

The bridge listens on the laptop's Tailscale address (default
http://100.111.86.87:8080) and only accepts localhost/Tailscale clients;
every command is audit-logged on the laptop. Override with PEACOCK_BRIDGE.

    peacock-laptop health
    peacock-laptop run "dir C:\\Users\\smartech"
    peacock-laptop run "shutdown /s" --confirm

Destructive-looking commands (delete, shutdown, format, kill, registry...)
are refused without --confirm; the agent adds it only after the user
approves the exact command in chat.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request

BRIDGE = os.environ.get("PEACOCK_BRIDGE", "http://100.111.86.87:8080").rstrip("/")

DESTRUCTIVE = re.compile(
    r"(?i)\b(del|erase|rmdir|rd\s+/s|remove-item|shutdown|restart-computer|"
    r"stop-computer|format|diskpart|reg\s+(add|delete)|taskkill|stop-process|"
    r"net\s+user|netsh|sc\s+(stop|delete|config)|bcdedit|takeown|icacls)\b")


def _request(path: str, payload: dict | None = None, timeout: int = 120) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BRIDGE + path, data=data,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def main() -> int:
    ap = argparse.ArgumentParser(prog="peacock-laptop")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health")
    p = sub.add_parser("run")
    p.add_argument("command")
    p.add_argument("--confirm", action="store_true",
                   help="run a destructive-looking command (user approved it)")
    p.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args()

    try:
        if args.cmd == "health":
            info = _request("/health", timeout=15)
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0 if info.get("ok") else 1
        if DESTRUCTIVE.search(args.command) and not args.confirm:
            print("أمر حسّاس على اللاب — لم يُنفذ. اعرضه على المستخدم، "
                  "وبعد موافقته الصريحة أعد الأمر مع --confirm:")
            print(args.command)
            return 3
        result = _request("/agent/command", {"command": args.command},
                          timeout=args.timeout)
        for key in ("stdout", "output", "result"):
            if result.get(key):
                print(result[key])
        if result.get("stderr"):
            print(result["stderr"], file=sys.stderr)
        code = result.get("exit_code", result.get("returncode", 0))
        if not any(result.get(k) for k in ("stdout", "output", "result", "stderr")):
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(code or 0)
    except Exception as exc:
        print(f"تعذر الوصول للاب عبر {BRIDGE}: {exc}\n"
              "تأكد أن اللاب شغال وTailscale متصل على الهاتف واللاب.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
