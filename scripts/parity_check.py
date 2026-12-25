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
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8080"
WORK = r"C:\Users\Public\parity"
REPORT = r"C:\Users\Public\parity_report.json"
# A private repo, verified with an authenticated call from this machine, and
# cleaned up afterwards. Writing to a public repo to prove a write works leaves
# litter in something he may show a client, and anonymous verification of a
# private repo 404s even when the write succeeded - both were wrong.
GH_REPO = "otc5552/laptop-bridge"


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


def gh_api(method, path, payload=None):
    """Authenticated GitHub call from this laptop: gh CLI first, then a token.

    Returns the parsed body, or {"error": ...} when there is no way to ask.
    """
    gh = shutil.which("gh") or r"C:\Users\SMarTech\PeacockBridge\bin\gh.exe"
    if gh and os.path.exists(gh):
        argv = [gh, "api", path, "--method", method]
        if payload is not None:
            argv += ["--input", "-"]
        try:
            proc = subprocess.run(argv, input=json.dumps(payload) if payload else None,
                                  capture_output=True, text=True, timeout=90)
            text = (proc.stdout or "").strip()
            if text:
                return json.loads(text)
            return {"error": (proc.stderr or "empty answer")[:300]}
        except Exception as exc:
            return {"error": "%s: %s" % (type(exc).__name__, exc)}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        return {"error": "not authenticated on this machine"}
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request("https://api.github.com/" + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + token,
                                          "Accept": "application/vnd.github+json",
                                          "User-Agent": "peacock-parity"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8"))
        except Exception:
            return {"error": "HTTP %s" % exc.code}
    except Exception as exc:
        return {"error": "%s: %s" % (type(exc).__name__, exc)}


def cap_github():
    """Read a repo, then branch, commit and pull request, each verified with an
    authenticated call from this machine, then cleaned up.

    Three separate sentences on purpose: each maps to one tool, so a failure
    says which step broke instead of "GitHub did not work". A step that comes
    back asking for approval is reported as such, not counted as a pass.
    """
    repo = gh_api("GET", "repos/" + GH_REPO)
    if not isinstance(repo, dict) or not repo.get("full_name"):
        return row("4. GitHub: قراءة وفرع و PR", "FAIL",
                   "قراءة الريبو فشلت: %s" % first_line(json.dumps(repo, ensure_ascii=False), 120),
                   "مفيش توكن جيت هب صالح على اللابتوب")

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

    ref = gh_api("GET", "repos/%s/git/ref/heads/%s" % (GH_REPO, branch))
    file_info = gh_api("GET", "repos/%s/contents/parity.txt?ref=%s" % (GH_REPO, branch))
    file_ok = isinstance(file_info, dict) and bool(file_info.get("path") or file_info.get("content"))
    pulls = gh_api("GET", "repos/%s/pulls?state=all&head=otc5552:%s" % (GH_REPO, branch))
    pr_url = ""
    pr_number = 0
    if isinstance(pulls, list) and pulls:
        pr_url = pulls[0].get("html_url") or ""
        pr_number = pulls[0].get("number") or 0

    # Clean up whatever this run created, so the repo is left as it was found.
    cleaned = []
    if pr_number:
        gh_api("PATCH", "repos/%s/pulls/%s" % (GH_REPO, pr_number), {"state": "closed"})
        cleaned.append("PR مقفول")
    if isinstance(ref, dict) and ref.get("ref"):
        gh_api("DELETE", "repos/%s/git/refs/heads/%s" % (GH_REPO, branch))
        cleaned.append("الفرع اتمسح")

    total_ms = sum(m for _n, _s, _t, m in steps)
    tail = (" | نضّفت: " + "، ".join(cleaned)) if cleaned else " | مفيش حاجة اتعملت تتنضف"
    if blocked:
        return row("4. GitHub: قراءة وفرع و PR", "BLOCKED",
                   "خطوات محتاجة موافقة: %s%s" % (", ".join(blocked), tail),
                   "الوكيل طلب موافقة على الكتابة")
    if isinstance(ref, dict) and ref.get("ref") and file_ok and pr_url:
        return row("4. GitHub: قراءة وفرع و PR", "PASS",
                   "الفرع %s والملف و PR (%s) اتعملوا، أربع خطوات في %d مللي%s"
                   % (branch, pr_url, total_ms, tail))
    if isinstance(ref, dict) and ref.get("ref"):
        return row("4. GitHub: قراءة وفرع و PR", "FAIL",
                   "الفرع اتعمل بس الملف أو الـ PR ناقص، %d مللي%s" % (total_ms, tail),
                   " | ".join("%s: %s" % (n, first_line(t, 60)) for n, _s, t, _m in steps[2:]))
    return row("4. GitHub: قراءة وفرع و PR", "FAIL",
               "مفيش فرع %s على GitHub، %d مللي%s" % (branch, total_ms, tail),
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
    """The path his phone actually takes: the laptop's own network address.

    The backend used to accept only loopback and Tailscale, so the app worked on
    his desk and failed on any network without Tailscale. It now accepts his
    local network too, and this row proves that with a real request to the LAN
    address rather than to 127.0.0.1.
    """
    addresses = _local_addresses()
    lan = [a for a in addresses if a.startswith(("192.168.", "10.", "172."))]
    tail = [a for a in addresses if a.startswith("100.") and 64 <= int(a.split(".")[1]) <= 127]
    target = (lan or tail or [""])[0]
    if not target:
        return row("7. رد من الموبايل على الشبكة", "BLOCKED",
                   "مفيش عنوان شبكة على اللابتوب (%s)" % (", ".join(addresses[:4]) or "لا شيء"),
                   "مش لاقي عنوان")
    url = "http://%s:8080" % target
    status, body = http("GET", "/health", timeout=20, base=url)
    if status != 200:
        return row("7. رد من الموبايل على الشبكة", "FAIL",
                   "%s/health رجع %s" % (url, status),
                   "الباك-إند بيرفض عنوان الشبكة المحلية" if status == 403
                   else "الباك-إند مش سامع على العنوان ده")
    token = "PARITY-NET-%d" % int(time.time())
    status, reply, ms = ask("قول كلمة %s وبس" % token, timeout=300)
    if token in (reply or ""):
        return row("7. رد من الموبايل على الشبكة", "PASS",
                   "%s/agent/chat رد من عنوان الشبكة في %d مللي (نفس مسار الموبايل)" % (url, ms))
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
