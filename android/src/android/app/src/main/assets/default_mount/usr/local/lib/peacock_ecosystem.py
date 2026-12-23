#!/usr/bin/env python3
"""Peacock ecosystem client: complex tasks on the laptop via Tailscale.

    peacock-ecosystem run "<task>"
    peacock-ecosystem status
    peacock-ecosystem resume <task-id>
    peacock-ecosystem memory "<query>"
    peacock-ecosystem remember "<fact>"

The bridge on the laptop (default http://100.111.86.87:8080) only accepts
localhost/Tailscale clients. Override with PEACOCK_BRIDGE.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request

BRIDGE = os.environ.get("PEACOCK_BRIDGE", "http://100.111.86.87:8080").rstrip("/")


def _request(path, payload=None, timeout=120):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BRIDGE + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _show(result):
    task = result.get("task") or {}
    if task:
        print(f"task: {task.get('id')} route={task.get('route')} "
              f"status={task.get('status')}")
        progress = task.get("progress") or {}
        if progress:
            print(f"progress: {json.dumps(progress, ensure_ascii=False)}")
        for event in task.get("timeline") or []:
            print(f"- {event.get('role')}: {event.get('note')}")
        if task.get("summary"):
            print("\n" + task["summary"])
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if task.get("status") in ("done", None) else 1


def main():
    ap = argparse.ArgumentParser(prog="peacock-ecosystem")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run"); p.add_argument("goal")
    p.add_argument("--max-slices", type=int, default=6)
    sub.add_parser("status")
    p = sub.add_parser("resume"); p.add_argument("task_id")
    p = sub.add_parser("memory"); p.add_argument("query")
    p = sub.add_parser("remember"); p.add_argument("text")
    args = ap.parse_args()
    try:
        if args.cmd == "run":
            return _show(_request("/eco/run",
                                  {"goal": args.goal,
                                   "max_slices": args.max_slices},
                                  timeout=7200))
        if args.cmd == "resume":
            return _show(_request("/eco/resume", {"id": args.task_id},
                                  timeout=7200))
        if args.cmd == "status":
            print(json.dumps(_request("/eco/status", timeout=15),
                             ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "memory":
            q = urllib.parse.quote(args.query)
            print(json.dumps(_request(f"/eco/memory?q={q}", timeout=30),
                             ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "remember":
            print(json.dumps(_request("/eco/memory",
                                      {"text": args.text, "kind": "fact"},
                                      timeout=30),
                             ensure_ascii=False, indent=2))
            return 0
    except Exception as exc:
        print(f"تعذر الوصول لمنظومة اللاب عبر {BRIDGE}: {exc}\n"
              "تأكد أن اللاب شغال وTailscale متصل على الهاتف واللاب. "
              "لو المهمة بدأت قبل انقطاع الاتصال، افحصها بـ "
              "peacock-ecosystem status بدل إعادة التشغيل.",
              file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
