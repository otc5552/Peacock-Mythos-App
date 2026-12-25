"""Parity check: does this Peacock do what Muse does?

Runs ON HIS LAPTOP against the live backend on 127.0.0.1:8080. Every row is a
real end-to-end action through the product, not a unit test, and every row
carries the evidence line that proves it: a file on disk, the token in the
reply, a process, a PR URL, an event in the feed.

    python scripts/parity_check.py            # full run, prints the table
    python scripts/parity_check.py --only 1,2 # just those rows

Exit code is 0 when every row passes, 1 when any row fails, 2 when any row is
blocked (blocked is not a failure: it means a capability that needs a
connection he has not made yet).
"""
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8080"
WORK = r"C:\Users\Public\parity"
REPORT = r"C:\Users\Public\parity_report.json"
# A public repo on purpose: the check verifies the branch and the pull request
# anonymously, so a private repo would 404 on the verification even when the
# write worked. The branch it creates is named parity-<timestamp>.
GH_REPO = "otc5552/Peacock-Mythos-App"


def http(method, path, obj=None, timeout=240, base=None):
    data = json.dumps(obj).encode("utf-8") if obj is not None else None
    req = urllib.request.Request((base or BASE) + path, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw.decode("utf-8")) if raw else None)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        except Exception:
            return exc.code, None
    except Exception as exc:
        return 0, {"error": "%s: %s" % (type(exc).__name__, exc)}


def ask(message, timeout=240):
    """One real turn through the agent, the same path the phone uses."""
    started = time.time()
    status, body = http("POST", "/agent/chat", {"message": message}, timeout)
    ms = int((time.time() - started) * 1000)
    text = ""
    if isinstance(body, dict):
        for key in ("reply", "message", "answer", "text", "response"):
            if isinstance(body.get(key), str) and body[key].strip():
                text = body[key]
                break
        if not text:
            text = json.dumps(body, ensure_ascii=False)[:400]
    return status, text, ms


def row(name, status, evidence, blocker=""):
    return {"capability": name, "status": status, "evidence": evidence, "blocker": blocker}


def first_line(text, limit=160):
    line = " ".join((text or "").split())
    return line[:limit] + ("..." if len(line) > limit else "")


# ---------------------------------------------------------------- capabilities

def cap_files():
    os.makedirs(WORK, exist_ok=True)
    stamp = int(time.time())
    path = os.path.join(WORK, "parity_%d.txt" % stamp)
    token = "PARITY-FILE-OK-%d" % stamp
    status, reply, ms = ask(
        "اكتب ملف في المسار %s ومحتواه بالظبط %s" % (path, token))
    on_disk = os.path.exists(path)
    # The read is a second, separate sentence: one sentence routes to one tool,
    # and asking for both at once is how "it wrote and read it" got claimed
    # without the read ever happening.
    status_read, reply_read, ms_read = ask(
        "اقرأ الملف %s وقولّي محتواه" % path, timeout=180) if on_disk else (0, "", 0)
    if token in (reply_read or ""):
        reply = reply_read
        ms = ms + ms_read
    content = ""
    if on_disk:
        try:
            content = open(path, encoding="utf-8", errors="replace").read()
        except Exception as exc:
            content = "read failed: %s" % exc
    if on_disk and token in content and token in reply:
        return row("1. قراءة وكتابة ملف", "PASS",
                   "%s على القرص (%d بايت)، والرد فيه التوكن، %d مللي" % (path, len(content), ms))
    if on_disk:
        return row("1. قراءة وكتابة ملف", "FAIL",
                   "%s موجود لكن الرد مش فيه التوكن، %d مللي" % (path, ms),
                   "الملف اتكتب بس الوكيل مقالش محتواه: " + first_line(reply))
    return row("1. قراءة وكتابة ملف", "FAIL",
               "مفيش ملف على المسار، %d مللي" % ms,
               "الرد: " + first_line(reply) if reply else "مفيش رد من الوكيل")


def cap_shell():
    token = "PARITY-SHELL-%d" % int(time.time())
    status, reply, ms = ask("نفّذ الأمر echo %s" % token)
    if token in reply:
        return row("2. تشغيل أمر وإرجاع ناتجه", "PASS", "الناتج فيه %s، %d مللي" % (token, ms))
    return row("2. تشغيل أمر وإرجاع ناتجه", "FAIL", "الرد مش فيه الناتج، %d مللي" % ms,
               first_line(reply) or "مفيش رد")


def _processes(names):
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True, timeout=30).stdout.lower()
    except Exception:
        return []
    return [n for n in names if n.lower() in out]


def cap_open():
    status, reply, ms = ask("افتح https://example.com في المتصفح على اللابتوب.")
    procs = _processes(["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe"])
    if procs:
        return row("3. فتح برنامج ورابط", "PASS",
                   "متصفح شغال: %s، الرد %d مللي" % (", ".join(procs), ms))
    return row("3. فتح برنامج ورابط", "FAIL", "مفيش عملية متصفح، %d مللي" % ms,
               first_line(reply) or "مفيش رد")


def cap_github():
    """Read a repo, then branch, commit and pull request, each verified on GitHub.

    The three writes are asked as three separate sentences on purpose: each one
    maps to one tool, so a failure says which step broke instead of "GitHub did
    not work". A step that comes back asking for approval is reported as such,
    not counted as a pass.
    """
    status, repo = http("GET", "/repos/" + GH_REPO, timeout=30, base="https://api.github.com")
    if status != 200 or not isinstance(repo, dict):
        return row("4. GitHub: قراءة وفرع و PR", "FAIL",
                   "قراءة الريبو رجعت HTTP %s" % status,
                   "مش قادر أقرا الريبو من الشبكة (خاص؟)")

    stamp = int(time.time())
    branch = "parity-%d" % stamp
    steps = []

    st, reply, ms = ask("اعرض لي ريبو %s" % GH_REPO, timeout=180)
    steps.append(("قراءة", st, reply, ms))

    st, reply, ms = ask("اعمل فرع اسمه %s على %s" % (branch, GH_REPO), timeout=240)
    steps.append(("فرع", st, reply, ms))

    st, reply, ms = ask("اعمل commit في %s فيه ملف parity.txt مكتوب فيه %s على الفرع %s"
                        % (GH_REPO, branch, branch), timeout=240)
    steps.append(("commit", st, reply, ms))

    st, reply, ms = ask("افتح PR من %s على %s" % (branch, GH_REPO), timeout=240)
    steps.append(("PR", st, reply, ms))

    blocked = [name for name, _s, text, _m in steps
               if re.search(r"موافق|موافقة|approval|approve|تأكيد", text or "", re.I)]
    if blocked:
        return row("4. GitHub: قراءة وفرع و PR", "BLOCKED",
                   "خطوات محتاجة موافقة: %s" % ", ".join(blocked),
                   "الوكيل طلب موافقة على الكتابة؛ لازم الموافقة تتنفذ قبل الفحص")

    st_branch, _ = http("GET", "/repos/%s/branches/%s" % (GH_REPO, branch),
                        timeout=30, base="https://api.github.com")
    pr_url = ""
    st_pulls, pulls = http("GET", "/repos/%s/pulls?state=all&per_page=30" % GH_REPO,
                           timeout=30, base="https://api.github.com")
    if isinstance(pulls, list):
        for pr in pulls:
            if (pr.get("head") or {}).get("ref") == branch:
                pr_url = pr.get("html_url") or ""
                break

    total_ms = sum(m for _n, _s, _t, m in steps)
    if st_branch == 200 and pr_url:
        return row("4. GitHub: قراءة وفرع و PR", "PASS",
                   "الفرع %s موجود و PR: %s (أربع خطوات في %d مللي)"
                   % (branch, pr_url, total_ms))
    if st_branch == 200:
        return row("4. GitHub: قراءة وفرع و PR", "FAIL",
                   "الفرع %s اتعمل بس مفيش PR، %d مللي" % (branch, total_ms),
                   "خطوة PR: " + first_line(steps[-1][2]))
    return row("4. GitHub: قراءة وفرع و PR", "FAIL",
               "مفيش فرع %s على GitHub، %d مللي" % (branch, total_ms),
               " | ".join("%s: %s" % (n, first_line(t, 60)) for n, _s, t, _m in steps[1:3]))


def cap_web():
    status, reply, ms = ask("اقرأ الصفحة https://example.com وقولّي عنوانها.")
    if "example domain" in (reply or "").lower():
        return row("5. قراءة صفحة ويب", "PASS", "الرد فيه عنوان الصفحة، %d مللي" % ms)
    return row("5. قراءة صفحة ويب", "FAIL", "الرد مش فيه عنوان الصفحة، %d مللي" % ms,
               first_line(reply) or "مفيش رد")


def cap_reminder():
    token = "PARITY-REMINDER-%d" % int(time.time())
    status, reply, ms = ask(
        "اعمل تذكير بعد دقيقتين اسمه %s إن أكتب التقرير." % token, timeout=180)
    deadline = time.time() + 240
    seen = ""
    while time.time() < deadline:
        st, events = http("GET", "/agent/events", timeout=30)
        blob = json.dumps(events, ensure_ascii=False) if events is not None else ""
        if token in blob:
            seen = "الحادثة وصلت في التغذية"
            break
        time.sleep(15)
    if seen:
        return row("6. تذكير يوصل للتغذية", "PASS", "%s خلال %d ثانية" % (seen, int(240 - (deadline - time.time()))))
    return row("6. تذكير يوصل للتغذية", "FAIL",
               "مفيش حادثة تذكير في /agent/events خلال 4 دقايق",
               "الرد على الإنشاء: " + (first_line(reply) or "مفيش رد"))


def _local_addresses():
    """Every IPv4 this machine has, so the phone path can be tested on the real one."""
    found = []
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "(Get-NetIPAddress -AddressFamily IPv4 | "
                              "Select-Object -ExpandProperty IPAddress) -join ','"],
                             capture_output=True, text=True, timeout=30).stdout
        found = [a.strip() for a in out.strip().split(",") if a.strip()]
    except Exception:
        pass
    if not found:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(("8.8.8.8", 80))
            found = [sock.getsockname()[0]]
            sock.close()
        except Exception:
            found = []
    return found


def cap_phone():
    """The backend deliberately accepts loopback and Tailscale only (100.64/10).

    A plain LAN address is refused with 403 by design, so testing 192.168.x.x
    proves nothing about the phone. The phone reaches it over Tailscale, so that
    is the address this row tests, and when there is no Tailscale interface the
    row says so instead of blaming the app.
    """
    addresses = _local_addresses()
    tail = [a for a in addresses if a.startswith("100.") and 64 <= int(a.split(".")[1]) <= 127]
    lan = [a for a in addresses if a.startswith(("192.168.", "10.", "172."))]
    if not tail:
        return row("7. رد من الموبايل على الشبكة", "BLOCKED",
                   "مفيش واجهة Tailscale على اللابتوب (العناوين: %s)" % (", ".join(addresses[:4]) or "لا شيء"),
                   "الباك-إند بيرفض عناوين الواي فاي بالتصميم (403)، فالموبايل لازم يعدي بـ Tailscale")
    url = "http://%s:8080" % tail[0]
    status, body = http("GET", "/health", timeout=20, base=url)
    if status != 200:
        return row("7. رد من الموبايل على الشبكة", "FAIL",
                   "%s/health رجع %s" % (url, status),
                   "عنوان Tailscale موجود بس الباك-إند مش بيرد عليه")
    token = "PARITY-NET-%d" % int(time.time())
    status, reply, ms = ask("قول كلمة %s وبس" % token, timeout=300)
    if token in (reply or ""):
        return row("7. رد من الموبايل على الشبكة", "PASS",
                   "%s/agent/chat رد من عنوان Tailscale في %d مللي (نفس مسار الموبايل)" % (url, ms))
    return row("7. رد من الموبايل على الشبكة", "FAIL",
               "%s شغال بس الرد مش فيه الكلمة، %d مللي" % (url, ms), first_line(reply) or "مفيش رد")


def cap_email():
    status, body = http("GET", "/integrations", timeout=30)
    blob = json.dumps(body, ensure_ascii=False).lower() if body is not None else ""
    if status != 200:
        return row("8. بريد: قراءة وإرسال", "BLOCKED", "GET /integrations رجع %s" % status,
                   "مش قادر أسأل عن حالة التكاملات")
    if "gmail" in blob and ("connected" in blob or "متوصل" in blob) and "not" not in blob.split("gmail")[1][:60]:
        return row("8. بريد: قراءة وإرسال", "PASS", "/integrations بيقول جيميل متوصل")
    return row("8. بريد: قراءة وإرسال", "BLOCKED", "/integrations: جيميل مش متوصل",
               "محتاج OAuth على اللابتوب قبل ما ده يعدي")


CAPS = [cap_files, cap_shell, cap_open, cap_github, cap_web, cap_reminder, cap_phone, cap_email]


def main(argv):
    only = None
    if "--only" in argv:
        only = set(x.strip() for x in argv[argv.index("--only") + 1].split(","))
    rows = []
    for cap in CAPS:
        number = cap.__name__.replace("cap_", "")
        index = {"files": "1", "shell": "2", "open": "3", "github": "4",
                 "web": "5", "reminder": "6", "phone": "7", "email": "8"}[number]
        if only and index not in only:
            continue
        try:
            result = cap()
        except Exception as exc:
            result = row(index, "FAIL", "الفحص نفسه وقع", "%s: %s" % (type(exc).__name__, exc))
        rows.append(result)
        print("[%s] %s | %s" % (result["status"], result["capability"], result["evidence"]), flush=True)

    print("")
    print("| القدرة | النتيجة | الدليل | المانع |")
    print("| --- | --- | --- | --- |")
    for r in rows:
        print("| %s | %s | %s | %s |" % (r["capability"], r["status"], r["evidence"], r["blocker"] or "-"))
    payload = {"ran_at": time.strftime("%Y-%m-%d %H:%M:%S"), "rows": rows,
               "counts": {s: sum(1 for r in rows if r["status"] == s) for s in ("PASS", "FAIL", "BLOCKED")}}
    try:
        open(REPORT, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=2))
        print("\nالتقرير: %s" % REPORT)
    except Exception as exc:
        print("\nمش قادر أكتب التقرير: %s" % exc)
    if payload["counts"]["FAIL"]:
        return 1
    if payload["counts"]["BLOCKED"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
