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

PKG = "com.peacockai.mythos"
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


def write_prefs(token, server):
    """Put the token and the server where the app reads them (debug build)."""
    xml = (
        "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n"
        "<map>\n"
        f'    <string name="access_token">{token}</string>\n'
        f'    <string name="server">{server}</string>\n'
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


def screen_text():
    """Everything the screen says right now, as one line."""
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    _, out, _ = adb("shell", "cat", "/sdcard/ui.xml")
    texts = []
    for chunk in out.split('text="')[1:]:
        value = chunk.split('"', 1)[0].strip()
        if value:
            texts.append(value)
    return " | ".join(texts)


def shot(path):
    cmd = [ADB]
    if SERIAL:
        cmd += ["-s", SERIAL]
    with open(path, "wb") as handle:
        p = subprocess.run(cmd + ["exec-out", "screencap", "-p"], stdout=handle, timeout=120)
    return p.returncode == 0 and Path(path).stat().st_size > 1000


def busy(text):
    return "بينفّذ دلوقتي" in text or "بيجهّز" in text


def run_case(activity, name, prompt, shots, wait_max):
    """One request through the app, one screenshot, one row.

    No polling loop. `uiautomator dump` every few seconds froze the app hard
    enough to raise its own "isn't responding" dialog (measured 20:39 on
    emulator-5554), so the harness waits once and reads the screen once.
    """
    adb("shell", "am", "start", "-n", activity, "--es", "prompt", prompt)
    time.sleep(wait_max)
    after = screen_text()
    if "isn't responding" in after or "Not Responding" in after:
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(2)
        after = screen_text()
        anr = True
    else:
        anr = False
    png = str(Path(shots) / ("%02d-%s.png" % (len(os.listdir(shots)) + 1, name)))
    ok_shot = shot(png)
    failed = any(w in after for w in ("مش قادر", "مش هقدر", "فشل", "خطأ",
                                      "error", "HTTP 4", "HTTP 5", "setup_required"))
    return {
        "tool": name,
        "prompt": prompt,
        "anr": anr,
        "screen": after[-700:],
        "failed_words": failed,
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
    args = parser.parse_args(argv)

    if args.adb:
        global ADB
        ADB = args.adb
    if args.serial:
        global SERIAL
        SERIAL = args.serial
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
        print("missing secret PEACOCK_BRIDGE_TOKEN - add it in the repo settings")
        return 2
    if not server:
        print("no tunnel address published")
        return 2
    Path(args.shots).mkdir(parents=True, exist_ok=True)

    if not wait_boot():
        print("emulator did not boot")
        return 2
    rc, out, err = adb("install", "-r", args.apk, timeout=300)
    print(f"install rc={rc} {(err or out).strip()[:200]}")
    ok, detail = write_prefs(token, server)
    print("prefs written:", ok, detail)
    activity = launcher_activity()
    print("activity:", activity)

    only = {x.strip() for x in args.only.split(",") if x.strip()}
    rows = []
    for name, prompt in CASES:
        if only and name not in only:
            continue
        row = run_case(activity, name, prompt, args.shots, args.wait)
        rows.append(row)
        verdict = "FAILWORDS" if row["failed_words"] else "ok"
        print(f"{name:<18} {row['seconds']:>6}s {verdict}", flush=True)
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    passed = sum(1 for r in rows if not r["failed_words"])
    print(f"\n{passed}/{len(rows)} without failure words")
    return 0


if __name__ == "__main__":
    sys.exit(main())
