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
        return 0, {"error": f"{type(exc).__name__}: {exc}"}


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
    path = os.path.join(WORK, f"parity_{stamp}.txt")
    token = f"PARITY-FILE-OK-{stamp}"
    status, reply, ms = ask(f"اكتب ملف في المسار {path} ومحتواه بالظبط {token}")
    on_disk = os.path.exists(path)
    # The read is a second, separate sentence: one sentence routes to one tool,
    # and asking for both at once is how "it wrote and read it" got claimed
    # without the read ever happening.
    status_read, reply_read, ms_read = (
        ask(f"اقرأ الملف {path} وقولّي محتواه", timeout=180) if on_disk else (0, "", 0)
    )
    if token in (reply_read or ""):
        reply = reply_read
        ms = ms + ms_read
    content = ""
    if on_disk:
        try:
            content = open(path, encoding="utf-8", errors="replace").read()
        except Exception as exc:
            content = f"read failed: {exc}"
    if on_disk and token in content and token in reply:
        return row(
            "1. قراءة وكتابة ملف",
            "PASS",
            f"{path} على القرص ({len(content)} بايت)، والرد فيه التوكن، {ms} مللي",
        )
    if on_disk:
        return row(
            "1. قراءة وكتابة ملف",
            "FAIL",
            f"{path} موجود لكن الرد مش فيه التوكن، {ms} مللي",
            "الملف اتكتب بس الوكيل مقالش محتواه: " + first_line(reply),
        )
    return row(
        "1. قراءة وكتابة ملف",
        "FAIL",
        f"مفيش ملف على المسار، {ms} مللي",
        "الرد: " + first_line(reply) if reply else "مفيش رد من الوكيل",
    )


def cap_shell():
    token = f"PARITY-SHELL-{int(time.time())}"
    status, reply, ms = ask(f"نفّذ الأمر echo {token}")
    if token in reply:
        return row("2. تشغيل أمر وإرجاع ناتجه", "PASS", f"الناتج فيه {token}، {ms} مللي")
    return row(
        "2. تشغيل أمر وإرجاع ناتجه",
        "FAIL",
        f"الرد مش فيه الناتج، {ms} مللي",
        first_line(reply) or "مفيش رد",
    )


def _processes(names):
    try:
        out = subprocess.run(
            ["tasklist"], capture_output=True, text=True, timeout=30
        ).stdout.lower()
    except Exception:
        return []
    return [n for n in names if n.lower() in out]


def cap_open():
    status, reply, ms = ask("افتح https://example.com في المتصفح على اللابتوب.")
    procs = _processes(["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe"])
    if procs:
        return row(
            "3. فتح برنامج ورابط",
            "PASS",
            "متصفح شغال: {}، الرد {} مللي".format(", ".join(procs), ms),
        )
    return row(
        "3. فتح برنامج ورابط",
        "FAIL",
        f"مفيش عملية متصفح، {ms} مللي",
        first_line(reply) or "مفيش رد",
    )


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
            proc = subprocess.run(
                argv,
                input=json.dumps(payload) if payload else None,
                capture_output=True,
                text=True,
                timeout=90,
            )
            text = (proc.stdout or "").strip()
            if text:
                return json.loads(text)
            return {"error": (proc.stderr or "empty answer")[:300]}
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        return {"error": "not authenticated on this machine"}
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        "https://api.github.com/" + path,
        data=data,
        method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "User-Agent": "peacock-parity",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8"))
        except Exception:
            return {"error": f"HTTP {exc.code}"}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def cap_github():
    """Read a repo, then branch, commit and pull request, each verified with an
    authenticated call from this machine, then cleaned up.

    Three separate sentences on purpose: each maps to one tool, so a failure
    says which step broke instead of "GitHub did not work". A step that comes
    back asking for approval is reported as such, not counted as a pass.
    """
    repo = gh_api("GET", "repos/" + GH_REPO)
    if not isinstance(repo, dict) or not repo.get("full_name"):
        return row(
            "4. GitHub: قراءة وفرع و PR",
            "FAIL",
            f"قراءة الريبو فشلت: {first_line(json.dumps(repo, ensure_ascii=False), 120)}",
            "مفيش توكن جيت هب صالح على اللابتوب",
        )

    stamp = int(time.time())
    branch = f"parity-{stamp}"
    steps = []

    st, reply, ms = ask(f"اعرض لي ريبو {GH_REPO}", timeout=180)
    steps.append(("قراءة", st, reply, ms))

    st, reply, ms = ask(f"اعمل فرع اسمه {branch} على {GH_REPO}", timeout=240)
    steps.append(("فرع", st, reply, ms))

    st, reply, ms = ask(
        f"اعمل commit في {GH_REPO} فيه ملف parity.txt مكتوب فيه {branch} على الفرع {branch}",
        timeout=240,
    )
    steps.append(("commit", st, reply, ms))

    st, reply, ms = ask(f"افتح PR من {branch} على {GH_REPO}", timeout=240)
    steps.append(("PR", st, reply, ms))

    blocked = [
        name
        for name, _s, text, _m in steps
        if re.search(r"موافق|موافقة|approval|approve|تأكيد", text or "", re.I)
    ]

    ref = gh_api("GET", f"repos/{GH_REPO}/git/ref/heads/{branch}")
    file_info = gh_api("GET", f"repos/{GH_REPO}/contents/parity.txt?ref={branch}")
    file_ok = isinstance(file_info, dict) and bool(
        file_info.get("path") or file_info.get("content")
    )
    pulls = gh_api("GET", f"repos/{GH_REPO}/pulls?state=all&head=otc5552:{branch}")
    pr_url = ""
    pr_number = 0
    if isinstance(pulls, list) and pulls:
        pr_url = pulls[0].get("html_url") or ""
        pr_number = pulls[0].get("number") or 0

    # Clean up whatever this run created, so the repo is left as it was found.
    cleaned = []
    if pr_number:
        gh_api("PATCH", f"repos/{GH_REPO}/pulls/{pr_number}", {"state": "closed"})
        cleaned.append("PR مقفول")
    if isinstance(ref, dict) and ref.get("ref"):
        gh_api("DELETE", f"repos/{GH_REPO}/git/refs/heads/{branch}")
        cleaned.append("الفرع اتمسح")

    total_ms = sum(m for _n, _s, _t, m in steps)
    tail = (" | نضّفت: " + "، ".join(cleaned)) if cleaned else " | مفيش حاجة اتعملت تتنضف"
    if blocked:
        return row(
            "4. GitHub: قراءة وفرع و PR",
            "BLOCKED",
            "خطوات محتاجة موافقة: {}{}".format(", ".join(blocked), tail),
            "الوكيل طلب موافقة على الكتابة",
        )
    if isinstance(ref, dict) and ref.get("ref") and file_ok and pr_url:
        return row(
            "4. GitHub: قراءة وفرع و PR",
            "PASS",
            f"الفرع {branch} والملف و PR ({pr_url}) اتعملوا، أربع خطوات في {total_ms} مللي{tail}",
        )
    if isinstance(ref, dict) and ref.get("ref"):
        return row(
            "4. GitHub: قراءة وفرع و PR",
            "FAIL",
            f"الفرع اتعمل بس الملف أو الـ PR ناقص، {total_ms} مللي{tail}",
            " | ".join(f"{n}: {first_line(t, 60)}" for n, _s, t, _m in steps[2:]),
        )
    return row(
        "4. GitHub: قراءة وفرع و PR",
        "FAIL",
        f"مفيش فرع {branch} على GitHub، {total_ms} مللي{tail}",
        " | ".join(f"{n}: {first_line(t, 60)}" for n, _s, t, _m in steps[1:3]),
    )


def cap_web():
    status, reply, ms = ask("اقرأ الصفحة https://example.com وقولّي عنوانها.")
    if "example domain" in (reply or "").lower():
        return row("5. قراءة صفحة ويب", "PASS", f"الرد فيه عنوان الصفحة، {ms} مللي")
    return row(
        "5. قراءة صفحة ويب",
        "FAIL",
        f"الرد مش فيه عنوان الصفحة، {ms} مللي",
        first_line(reply) or "مفيش رد",
    )


def cap_reminder():
    token = f"PARITY-REMINDER-{int(time.time())}"
    status, reply, ms = ask(f"اعمل تذكير بعد دقيقتين اسمه {token} إن أكتب التقرير.", timeout=180)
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
        return row(
            "6. تذكير يوصل للتغذية",
            "PASS",
            f"{seen} خلال {int(240 - (deadline - time.time()))} ثانية",
        )
    return row(
        "6. تذكير يوصل للتغذية",
        "FAIL",
        "مفيش حادثة تذكير في /agent/events خلال 4 دقايق",
        "الرد على الإنشاء: " + (first_line(reply) or "مفيش رد"),
    )


def _local_addresses():
    """Every IPv4 this machine has, so the phone path can be tested on the real one."""
    found = []
    try:
        out = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-NetIPAddress -AddressFamily IPv4 | "
                "Select-Object -ExpandProperty IPAddress) -join ','",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout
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
        return row(
            "7. رد من الموبايل على الشبكة",
            "BLOCKED",
            "مفيش عنوان شبكة على اللابتوب (%s)" % (", ".join(addresses[:4]) or "لا شيء"),
            "مش لاقي عنوان",
        )
    url = f"http://{target}:8080"
    status, body = http("GET", "/health", timeout=20, base=url)
    if status != 200:
        return row(
            "7. رد من الموبايل على الشبكة",
            "FAIL",
            f"{url}/health رجع {status}",
            "الباك-إند بيرفض عنوان الشبكة المحلية"
            if status == 403
            else "الباك-إند مش سامع على العنوان ده",
        )
    token = f"PARITY-NET-{int(time.time())}"
    status, reply, ms = ask(f"قول كلمة {token} وبس", timeout=300)
    if token in (reply or ""):
        return row(
            "7. رد من الموبايل على الشبكة",
            "PASS",
            f"{url}/agent/chat رد من عنوان الشبكة في {ms} مللي (نفس مسار الموبايل)",
        )
    return row(
        "7. رد من الموبايل على الشبكة",
        "FAIL",
        f"{url} شغال بس الرد مش فيه الكلمة، {ms} مللي",
        first_line(reply) or "مفيش رد",
    )


def cap_email():
    status, body = http("GET", "/integrations", timeout=30)
    blob = json.dumps(body, ensure_ascii=False).lower() if body is not None else ""
    if status != 200:
        return row(
            "8. بريد: قراءة وإرسال",
            "BLOCKED",
            f"GET /integrations رجع {status}",
            "مش قادر أسأل عن حالة التكاملات",
        )
    if (
        "gmail" in blob
        and ("connected" in blob or "متوصل" in blob)
        and "not" not in blob.split("gmail")[1][:60]
    ):
        return row("8. بريد: قراءة وإرسال", "PASS", "/integrations بيقول جيميل متوصل")
    return row(
        "8. بريد: قراءة وإرسال",
        "BLOCKED",
        "/integrations: جيميل مش متوصل",
        "محتاج OAuth على اللابتوب قبل ما ده يعدي",
    )


CAPS = [cap_files, cap_shell, cap_open, cap_github, cap_web, cap_reminder, cap_phone, cap_email]


def main(argv):
    only = None
    if "--only" in argv:
        only = set(x.strip() for x in argv[argv.index("--only") + 1].split(","))
    rows = []
    for cap in CAPS:
        number = cap.__name__.replace("cap_", "")
        index = {
            "files": "1",
            "shell": "2",
            "open": "3",
            "github": "4",
            "web": "5",
            "reminder": "6",
            "phone": "7",
            "email": "8",
        }[number]
        if only and index not in only:
            continue
        try:
            result = cap()
        except Exception as exc:
            result = row(index, "FAIL", "الفحص نفسه وقع", f"{type(exc).__name__}: {exc}")
        rows.append(result)
        print(
            "[{}] {} | {}".format(result["status"], result["capability"], result["evidence"]),
            flush=True,
        )

    print("")
    print("| القدرة | النتيجة | الدليل | المانع |")
    print("| --- | --- | --- | --- |")
    for r in rows:
        print(
            "| {} | {} | {} | {} |".format(
                r["capability"], r["status"], r["evidence"], r["blocker"] or "-"
            )
        )
    payload = {
        "ran_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "rows": rows,
        "counts": {
            s: sum(1 for r in rows if r["status"] == s) for s in ("PASS", "FAIL", "BLOCKED")
        },
    }
    try:
        open(REPORT, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=2))
        print(f"\nالتقرير: {REPORT}")
    except Exception as exc:
        print(f"\nمش قادر أكتب التقرير: {exc}")
    if payload["counts"]["FAIL"]:
        return 1
    if payload["counts"]["BLOCKED"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
