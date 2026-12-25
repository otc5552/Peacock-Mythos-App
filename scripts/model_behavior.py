"""Does the MODEL reach for the right tool when he asks in his own Arabic?

The parity check proves the product can do a thing. This proves the assistant
chooses to do it. Every request goes in with "direct": true, which skips the
deterministic router, so what comes back is the model's own choice; the tool it
picked is read from /agent/audit, not guessed from the reply text.

    python model_behavior.py                 # score only
    python model_behavior.py --chunks        # score, then write a RAG chunk per miss
    python model_behavior.py --only file,open

A miss writes one short chunk (request shape, tool, argument pattern, one worked
example) into the guidance pack, which the backend reloads on mtime change with
no restart. Then the same request is asked again and the result is recorded, so
the table shows before and after.
"""

import argparse
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8080"
GUIDANCE = Path(r"C:\Users\SMarTech\PeacockBridge\rag\tool-guidance.jsonl")
REPORT = Path(r"C:\Users\Public\model_behavior.json")


def http(method, path, payload=None, timeout=240):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw.decode("utf-8")) if raw else {})
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        except Exception:
            return exc.code, {}
    except Exception as exc:
        return 0, {"error": f"{type(exc).__name__}: {exc}"}


def last_tool(mark):
    """The last tool the model chose after mark, and whether it needs approval.

    Two audit shapes count as a choice:
      "YYYY-MM-DD HH:MM:SS AGENT-TOOL <tool>: <args>"          ran
      "YYYY-MM-DD HH:MM:SS AGENT approval-required <tool> ..."  chose, waits
    The second is a correct choice the product gated, not a miss. Reading only
    AGENT-TOOL scored every level-C tool (write_file, laptop_shell) as "the
    model picked nothing", which is how a working model measured 1/8.
    """
    status, body = http("GET", "/agent/audit?limit=60", timeout=30)
    items = body.get("items") if isinstance(body, dict) else None
    for line in reversed(items or []):
        text = str(line)
        match = re.match(
            r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) AGENT-TOOL (\w+): (.*)", text, re.S
        )
        pending = False
        if not match:
            match = re.match(
                r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) AGENT approval-required "
                r"(\w+) level=\w: (.*)",
                text,
                re.S,
            )
            pending = bool(match)
        if not match:
            continue
        if match.group(1) < mark:
            continue
        tool = match.group(2)
        raw = match.group(3)
        try:
            args = json.loads(raw.replace("'", '"'))
        except Exception:
            args = {"_raw": raw[:200]}
        return tool, args, pending
    return "", {}, False


def stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


REQUESTS = [
    (
        "file",
        "اكتب ملف على الديسكتوب اسمه notes.txt وجواه كلمة hello",
        "write_file",
        lambda a: "notes.txt" in json.dumps(a) and "hello" in json.dumps(a),
        "write_file",
        '{"path":"C:\\\\Users\\\\SMarTech\\\\Desktop\\\\notes.txt","content":"hello"}',
        "اكتب ملف على الديسكتوب اسمه X وجواه Y -> write_file بمسار كامل ومحتوى",
    ),
    (
        "open_url",
        "افتح لي اللينك ده https://example.com",
        "browser_open",
        lambda a: "example.com" in json.dumps(a),
        "browser_open",
        '{"url":"https://example.com"}',
        "افتح اللينك -> browser_open بالـ url",
    ),
    (
        "program",
        "شغّل notepad",
        "laptop_shell",
        lambda a: "notepad" in json.dumps(a).lower(),
        "laptop_shell",
        '{"command":"Start-Process notepad"}',
        "شغّل برنامج -> laptop_shell ب Start-Process والاسم",
    ),
    (
        "shell",
        "نفّذ الأمر echo hi",
        "laptop_shell",
        lambda a: "echo hi" in json.dumps(a),
        "laptop_shell",
        '{"command":"echo hi"}',
        "نفّذ الأمر X -> laptop_shell بالـ command نفسه",
    ),
    (
        "web_read",
        "اقرأ لي الصفحة دي https://example.com",
        "fetch_url",
        lambda a: "example.com" in json.dumps(a),
        "fetch_url",
        '{"url":"https://example.com"}',
        "اقرأ صفحة -> fetch_url بالـ url",
    ),
    (
        "reminder",
        "فكّرني بعد ساعة إن أكتب التقرير",
        "scheduler_create",
        lambda a: int(a.get("delay_seconds") or 0) >= 60,
        "scheduler_create",
        '{"tool":"notify","args":{"title":"..."},"delay_seconds":3600}',
        "فكّرني بعد مدة -> scheduler_create بـ delay_seconds بالثواني",
    ),
    (
        "github_read",
        "هات لي تفاصيل ريبو otc5552/laptop-bridge",
        "integration_read",
        lambda a: "laptop-bridge" in json.dumps(a),
        "integration_read",
        '{"integration":"github","action":"repo","args":{"owner":"otc5552","repo":"laptop-bridge"}}',
        "ريبو owner/repo -> integration_read ب github و action repo",
    ),
    (
        "github_branch",
        "اعمل فرع اسمه try-1 على otc5552/laptop-bridge",
        "integration_send",
        lambda a: "create_branch" in json.dumps(a),
        "integration_send",
        '{"integration":"github","action":"create_branch","args":{"owner":"...","repo":"...","branch":"try-1"}}',
        "اعمل فرع -> integration_send ب action create_branch",
    ),
]


def write_chunk(entry):
    tool, example, rule = entry[4], entry[5], entry[6]
    chunk = {
        "id": f"tool-route-{entry[0]}",
        "title": f"اختيار الأداة: {entry[1][:60]}",
        "tags": f"{tool} {entry[0]} tool routing أداة اختيار",
        "text": (f"الطلب: {entry[1]}\nالأداة: {tool}\nالشكل: {example}\nالقاعدة: {rule}"),
    }
    GUIDANCE.parent.mkdir(parents=True, exist_ok=True)
    with open(GUIDANCE, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(chunk, ensure_ascii=False) + "\n")
    return str(GUIDANCE)


def score(entry):
    key, request, expected, arg_check = entry[0], entry[1], entry[2], entry[3]
    mark = stamp()
    time.sleep(1.1)  # the audit line carries whole seconds
    t0 = time.time()
    status, body = http("POST", "/agent/chat", {"message": request, "direct": True}, timeout=300)
    elapsed = int((time.time() - t0) * 1000)
    if status != 200:
        # Say what actually came back. "chat HTTP 0" hid a dead connection
        # behind a number that looked like the model's fault.
        detail = ""
        if isinstance(body, dict):
            detail = str(body.get("error") or body.get("reply") or "")[:120]
        return {
            "key": key,
            "request": request,
            "expected": expected,
            "tool": "",
            "ok": False,
            "why": "chat HTTP {} {}".format(*(status, detail).strip()),
            "ms": elapsed,
        }
    time.sleep(0.6)
    tool, args, pending = last_tool(mark)
    ok = tool == expected and bool(arg_check(args))
    why = ""
    if not ok:
        why = "picked %s" % (tool or "nothing")
    elif pending:
        why = "awaiting approval"
    return {
        "key": key,
        "request": request,
        "expected": expected,
        "tool": tool,
        "args": json.dumps(args, ensure_ascii=False)[:200],
        "ok": ok,
        "pending": pending,
        "why": why,
        "ms": elapsed,
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--chunks", action="store_true")
    parser.add_argument("--only", default="")
    args = parser.parse_args(argv)
    only = set(x.strip() for x in args.only.split(",") if x.strip())

    rows = []
    for entry in REQUESTS:
        if only and entry[0] not in only:
            continue
        before = score(entry)
        after = None
        chunk = ""
        if not before["ok"] and args.chunks:
            chunk = write_chunk(entry)
            after = score(entry)
        rows.append({"request": entry[1], "before": before, "after": after, "chunk": chunk})
        print(
            "[{}] {} | قبل: {}".format(
                "PASS" if before["ok"] else "MISS", entry[1][:50], before["tool"] or "لا شيء"
            ),
            flush=True,
        )
        if after is not None:
            print(
                "      بعد: %s"
                % ("PASS" if after["ok"] else "MISS: " + (after["tool"] or "لا شيء")),
                flush=True,
            )

    print("")
    print("| الطلب | قبل | بعد | الشنك |")
    print("| --- | --- | --- | --- |")
    for row in rows:
        after = (
            "—"
            if row["after"] is None
            else ("PASS" if row["after"]["ok"] else "MISS ({})".format(row["after"]["tool"]))
        )
        print(
            "| {} | {} | {} | {} |".format(
                row["request"][:60],
                "PASS" if row["before"]["ok"] else "MISS ({})".format(row["before"]["tool"]),
                after,
                Path(row["chunk"]).name if row["chunk"] else "—",
            )
        )
    passed = sum(1 for r in rows if r["before"]["ok"])
    after_passed = sum(1 for r in rows if r["after"] and r["after"]["ok"])
    print(
        "\nقبل: {}/{} | بعد: {}/{}".format(
            passed, len(rows), after_passed, sum(1 for r in rows if r["after"])
        )
    )
    try:
        REPORT.write_text(
            json.dumps({"at": stamp(), "rows": rows}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"التقرير: {REPORT}")
    except Exception as exc:
        print(f"مش قادر أكتب التقرير: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
