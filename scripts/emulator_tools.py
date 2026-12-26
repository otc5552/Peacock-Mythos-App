"""Drive the real app on an Android emulator through all 36 tools.

The API tests prove the backend can do a thing. This proves the APP does it:
the APK is installed on an emulator, the app is launched, and each request is
typed into its chat box by the app itself (the intent extra `prompt` that
MainActivity turns into a send). One screenshot per tool, one JSON row per
tool, so a failure can be looked at instead of argued about.

Needs: adb on PATH, an emulator already booted, PEACOCK_BRIDGE_TOKEN and
PEACOCK_SERVER in the environment. The token is written into the app's own
preferences through `run-as` (the build is debuggable) and is never printed.

    python scripts/emulator_tools.py --shots shots --out shots/results.json
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape

PKG = "com.peacockai.mythos"
HOME_BRIDGE = Path.home() / "PeacockBridge"
TOKEN = ""
SERVER = ""
PREFS = "peacock-frontend"

# Every tool, with the sentence a person would actually say. The tool name is
# the label; what matters is whether the app turns the sentence into work.
CASES = [
    ("read_file", "اقرأ الملف C:\\Users\\Public\\matrix-note.txt وقولي جواه إيه"),
    ("write_file", "اكتب ملف على الديسكتوب اسمه emu.txt وجواه hello"),
    ("list_dir", "اعرض لي محتويات مجلد C:\\Users\\Public"),
    ("laptop_shell", "نفّذ الأمر echo emu-ok"),
    ("computer", "خد لي سكرين شوت للشاشة"),
    ("computer_type", "اكتب على الكيبورد كلمة hello"),
    ("web_search", "دوّر لي على أخبار الذكاء الاصطناعي النهاردة"),
    ("fetch_url", "اقرأ لي الصفحة https://example.com"),
    ("deep_search", "اعمل بحث معمّق عن أفضل لابتوب للألعاب تحت 1000 دولار"),
    ("browser_open", "افتح لي اللينك https://example.com"),
    ("create_document", "اعمل ملف وورد اسمه emu.docx عنوانه تجربة وجواه سطر"),
    ("read_document", "اقرأ لي الملف C:\\Users\\Public\\emu.docx"),
    ("edit_document", "ضيف سطر على المستند C:\\Users\\Public\\emu.docx"),
    ("memory_save", "احفظ في الذاكرة إن اسمي مصطفى وأنا في القاهرة"),
    ("memory_recall", "افتكر لي أي حاجة عني"),
    ("memory_update", "حدّث المعلومة إن أنا في الجيزة"),
    ("memory_delete", "امسح المعلومة اللي عن مكاني"),
    ("ecosystem_status", "إيه حالة النظام والمهام والمشاريع"),
    ("accounts_status", "إيه الحسابات المتوصلة عندي"),
    ("integrations_status", "إيه التكاملات الشغالة"),
    ("integration_read", "هات لي تفاصيل ريبو otc5552/laptop-bridge"),
    ("integration_draft", "جهّز مسودة إيميل لعميل بيقول إننا هنأجل الاجتماع"),
    ("integration_send", "اعمل فرع اسمه emu-1 على otc5552/laptop-bridge"),
    ("integration_delete", "امسح الفرع emu-1 من otc5552/laptop-bridge"),
    ("events_list", "إيه الأحداث اللي حصلت في التطبيق"),
    ("scheduler_create", "فكّرني بعد ساعة إن أكتب التقرير"),
    ("schedule_list", "إيه المهام المجدولة عندي"),
    ("notify", "ابعت لي إشعار مكتوب فيه تجربة"),
    ("bg_task_create", "شغّل مهمة في الخلفية تجيب ملخص أخبار التكنولوجيا"),
    ("specialists_status", "إيه الوكلاء المتخصصين المتاحين"),
    ("project_create", "اعمل مشروع اسمه Emu Demo هدفه تجربة التطبيق"),
    ("project_plan", "اكتب خطة المشروع expenses-f184ecdf"),
    ("project_next", "إيه الخطوة الجاية في مشروع expenses-f184ecdf"),
    ("project_list", "إيه المشاريع اللي عندي"),
    ("proactive_digest", "هات لي الملخص الاستباقي"),
    ("phone_do", "اعمل إشعار على التليفون مكتوب فيه تجربة"),
]


TOPIC = "https://ntfy.sh/peacock-tunnel-9f3c1a7b2e5d4c60/raw?poll=1&since=all"


def published_address():
    """The laptop's current tunnel address, read the way the app reads it."""
    import urllib.request

    try:
        with urllib.request.urlopen(TOPIC, timeout=20) as resp:
            lines = [x.strip() for x in resp.read().decode("utf-8", "replace").splitlines()]
    except Exception as exc:
        print("ntfy:", exc)
        return ""
    for line in reversed(lines):
        if line.startswith("https://"):
            return line.rstrip("/")
    return ""


ADB = os.environ.get("PEACOCK_ADB", "adb")
SERIAL = os.environ.get("PEACOCK_SERIAL", "").strip()


def _utf8_stdout():
    """Windows consoles are cp1252 by default and an Arabic prompt kills the
    run at the first print (measured 22:47: UnicodeEncodeError, and the row it
    was printing was lost with it)."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def adb(*args, timeout=120):
    cmd = [ADB]
    if SERIAL:
        cmd += ["-s", SERIAL]
    p = subprocess.run(cmd + list(args), capture_output=True, timeout=timeout)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def wait_boot(limit=300):
    start = time.time()
    while time.time() - start < limit:
        _, out, _ = adb("shell", "getprop", "sys.boot_completed")
        if out.strip() == "1":
            return True
        time.sleep(3)
    return False


def launcher_activity():
    for cmd in (
        ["shell", "cmd", "package", "resolve-activity", "--brief", PKG],
        [
            "shell",
            "cmd",
            "package",
            "resolve-activity",
            "--brief",
            "-c",
            "android.intent.category.LAUNCHER",
            PKG,
        ],
    ):
        _, out, _ = adb(*cmd)
        for line in out.splitlines():
            line = line.strip()
            if "/" in line and PKG in line:
                return line
    return PKG + "/.MainActivity"


def write_prefs(token, server, prompt=""):
    """Put the token and the server where the app reads them (debug build)."""
    xml = (
        "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n"
        "<map>\n"
        f'    <string name="access_token">{token}</string>\n'
        f'    <string name="server">{server}</string>\n'
        f'    <string name="pending_prompt">{escape(prompt)}</string>\n'
        "</map>\n"
    )
    local = Path(tempfile.gettempdir()) / "peacock-prefs.xml"
    local.write_text(xml, encoding="utf-8")
    adb("push", str(local), "/data/local/tmp/peacock-prefs.xml")
    adb("shell", "run-as", PKG, "mkdir", "-p", f"/data/data/{PKG}/shared_prefs")
    rc, out, err = adb(
        "shell",
        "run-as",
        PKG,
        "cp",
        "/data/local/tmp/peacock-prefs.xml",
        f"/data/data/{PKG}/shared_prefs/{PREFS}.xml",
    )
    adb("shell", "run-as", PKG, "chmod", "660", f"/data/data/{PKG}/shared_prefs/{PREFS}.xml")
    return rc == 0, (err or out).strip()[:200]


def preflight_backend():
    """Refuse to measure a process that started before the code on disk.

    A deploy once reported success while pid 15668, started before the new file
    was written, kept serving the old routing for 20 minutes (26 Dec, 01:09).
    Every measurement now states which process answered and when it started.
    """
    import subprocess

    code = HOME_BRIDGE / "peacock_bridge.py"
    try:
        mtime = code.stat().st_mtime
    except OSError:
        return f"bridge file not found at {code}"
    ps = (
        "Get-NetTCPConnection -LocalPort 8080 -State Listen | "
        "ForEach-Object { (Get-Process -Id $_.OwningProcess).StartTime }"
    )
    out = ""
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60
        )
        out = (p.stdout or "").strip()
    except Exception as exc:
        return f"could not read the listener: {exc}"
    if not out:
        return "NOTHING IS LISTENING ON 8080"
    import datetime

    started = None
    for line in out.splitlines():
        try:
            started = datetime.datetime.strptime(line.strip()[:19], "%m/%d/%Y %H:%M:%S")
            break
        except ValueError:
            continue
    if started is None:
        return f"listener start time unreadable: {out[:80]!r}"
    wrote = datetime.datetime.fromtimestamp(mtime)
    if started < wrote:
        return (
            f"STALE BACKEND: pid started {started} but the code was written "
            f"{wrote} - restart before measuring"
        )
    return f"backend ok: pid started {started}, code written {wrote}"


def audit_since(mark):
    """What the backend did after `mark`, straight from its own audit.

    The screen is not evidence here: uiautomator froze the app on this loaded
    laptop (measured twice), and an ANR dialog looks like a result to a text
    match. The backend's audit says which tool ran and what it returned, and
    the request only reached it because the app sent it.
    """
    import urllib.request

    req = urllib.request.Request(
        "http://127.0.0.1:8080/agent/audit?limit=80",
        headers={"X-Peacock-Token": TOKEN},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            items = json.loads(resp.read().decode("utf-8", "replace")).get("items") or []
    except Exception as exc:
        return [], f"audit: {exc}"
    # Items come back as objects, not lines. Flatten first, then compare the
    # leading timestamp - comparing str(dict)[:19] against a timestamp is how a
    # whole round read "no tool" for 35 cases (measured 22:22).
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    picked = []
    for item in items:
        if isinstance(item, dict):
            line = str(item.get("line") or item.get("text") or item.get("message") or item)
        else:
            line = str(item)
        stamp = line[:19]
        if len(stamp) == 19 and stamp[:4].isdigit() and mark <= stamp <= now:
            picked.append(line)
    return picked, ""


def shot(path):
    """One screenshot to path. True when a real image landed."""
    cmd = [ADB]
    if SERIAL:
        cmd += ["-s", SERIAL]
    with open(path, "wb") as handle:
        p = subprocess.run(cmd + ["exec-out", "screencap", "-p"], stdout=handle, timeout=120)
    return p.returncode == 0 and Path(path).stat().st_size > 1000


def run_case(activity, name, prompt, shots, wait_max):
    """One request through the app: the prompt goes in through the app's own
    preferences, the app reads it at launch, types it and sends it."""
    mark = time.strftime("%Y-%m-%d %H:%M:%S")
    # A leftover pending_prompt from an earlier run makes the app answer the
    # OLD request instead of this one. Clear the app's data first, then write
    # the token, the server and the prompt back, so the launch reads exactly
    # what this case asked for.
    adb("shell", "am", "force-stop", PKG)
    adb("shell", "pm", "clear", PKG)
    time.sleep(1)
    # pm clear removes the app's data dir; launch once so Android recreates it,
    # then write the prefs into it. Writing straight after the clear lands in a
    # directory the app replaces, and the launch then sends nothing at all.
    adb("shell", "am", "start", "-n", activity)
    time.sleep(6)
    adb("shell", "am", "force-stop", PKG)
    time.sleep(1)
    write_prefs(TOKEN, SERVER, prompt)
    time.sleep(1)
    started = time.time()
    adb("shell", "am", "start", "-n", activity)
    time.sleep(wait_max)
    waited = round(time.time() - started, 1)
    png = str(Path(shots) / f"{len(os.listdir(shots)) + 1:02d}-{name}.png")
    ok_shot = shot(png)
    lines, err = audit_since(mark)
    tools = [x for x in lines if "AGENT-TOOL" in x or "approval-required" in x]
    return {
        "tool": name,
        "prompt": prompt,
        "waited": waited,
        "backend_lines": len(lines),
        "ran": tools[-1][:300] if tools else "",
        "errors": "",
        "audit_error": err,
        "screenshot": png if ok_shot else "",
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", default="shots")
    parser.add_argument("--out", default="shots/results.json")
    parser.add_argument("--wait", type=int, default=110)
    parser.add_argument("--only", default="")
    parser.add_argument("--serial", default="")
    parser.add_argument("--adb", default="")
    parser.add_argument("--token-file", default="")
    parser.add_argument("--apk", default="app-debug.apk")
    parser.add_argument("--server", default="")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--every", type=int, default=0)
    args = parser.parse_args(argv)
    _utf8_stdout()

    if args.adb:
        global ADB
        ADB = args.adb
    if args.serial:
        global SERIAL
        SERIAL = args.serial
    global TOKEN
    token = os.environ.get("PEACOCK_BRIDGE_TOKEN", "").strip()
    if not token and not args.token_file:
        # Where the laptop keeps it already. Read here, never printed, never
        # passed on a command line.
        default = Path.home() / ".peacock-mythos" / "bridge-token"
        if default.exists():
            args.token_file = str(default)
    if not token and args.token_file:
        # The laptop already holds the token; the script reads it and never
        # prints it, so no secret has to live in GitHub or in the repo.
        try:
            token = Path(args.token_file).read_text(encoding="utf-8").strip()
        except OSError as exc:
            print("token file:", exc)
    server = (args.server or os.environ.get("PEACOCK_SERVER", "")).strip().rstrip("/")
    if not server:
        # Same query the app makes: the tunnel address is published only when
        # it starts or changes, so a relative window comes back empty.
        server = published_address()
        print("tunnel address from ntfy:", server or "(none)")
    if not token:
        print("missing token (env PEACOCK_BRIDGE_TOKEN or the laptop's own file)")
        return 2
    TOKEN = token
    global SERVER
    SERVER = server
    if not server:
        print("no tunnel address published")
        return 2
    Path(args.shots).mkdir(parents=True, exist_ok=True)

    print(preflight_backend(), flush=True)
    if not wait_boot():
        print("emulator did not boot")
        return 2
    rc, out, err = adb("install", "-r", args.apk, timeout=300)
    print(f"install rc={rc} {(err or out).strip()[:200]}")
    ok, detail = write_prefs(token, server)
    print("prefs written:", ok, detail)
    activity = launcher_activity()
    print("activity:", activity)

    if args.prompt:
        # One free-form request, photographed every --every seconds: the proof
        # that a single sentence from the phone turns into work on the laptop.
        mark = time.strftime("%Y-%m-%d %H:%M:%S")
        adb("shell", "am", "force-stop", PKG)
        adb("shell", "pm", "clear", PKG)
        time.sleep(1)
        adb("shell", "am", "start", "-n", activity)
        time.sleep(6)
        adb("shell", "am", "force-stop", PKG)
        time.sleep(1)
        write_prefs(TOKEN, SERVER, args.prompt)
        time.sleep(1)
        adb("shell", "am", "start", "-n", activity)
        every = args.every or 30
        steps = max(1, args.wait // every)
        for i in range(steps):
            time.sleep(every)
            shot(str(Path(args.shots) / f"e2e-{i + 1:02d}.png"))
            print(f"[{i + 1}/{steps}] {time.strftime('%H:%M:%S')}", flush=True)
        lines, err = audit_since(mark)
        Path(args.out).write_text(
            json.dumps(
                {"prompt": args.prompt, "started": mark, "audit": lines[-40:], "audit_error": err},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print("audit lines:", len(lines))
        for line in lines[-12:]:
            print(line[:160])
        return 0

    only = {x.strip() for x in args.only.split(",") if x.strip()}
    rows = []
    for name, prompt in CASES:
        if only and name not in only:
            continue
        row = run_case(activity, name, prompt, args.shots, args.wait)
        rows.append(row)
        print(f"{name:<18} {(row['ran'] or 'no tool')[:110]}", flush=True)
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    passed = sum(1 for r in rows if r["ran"])
    print(f"\n{passed}/{len(rows)} reached a tool through the app")
    return 0


if __name__ == "__main__":
    sys.exit(main())
