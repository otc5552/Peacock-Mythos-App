"""android_reverse reads an APK; it never rewrites one.

Builds a tiny zip that looks like an APK (a fake dex with a URL and a
key-shaped string, a native lib, a manifest) and checks what the tool reports,
plus the two switches he asked for: the minimal-restrictions profile and the
three gates that must survive it.
"""
import json
import sys
import tempfile
import zipfile
from pathlib import Path

SRC = Path(__file__).resolve().parent / "peacock_bridge.py"
ns = {"__name__": "apk_probe", "__file__": str(SRC)}
exec(compile(SRC.read_text(encoding="utf-8", errors="replace"), str(SRC), "exec"), ns)

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (" " + detail if detail and not ok else ""))
    if not ok:
        fails.append(name)


tmp = Path(tempfile.mkdtemp())
apk = tmp / "sample.apk"
with zipfile.ZipFile(apk, "w") as z:
    z.writestr("AndroidManifest.xml", "<manifest/>")
    z.writestr("classes.dex", b"http://api.example.com/v1\x00"
                              b'api_key="abcdef1234567890"\x00'
                              b"com/google/android/gms/analytics\x00")
    z.writestr("lib/arm64-v8a/libnative.so", b"\x7fELF")

info = json.loads(ns["android_reverse"]({"action": "info", "path": str(apk)}))
check("info reports the urls", any("api.example.com" in u for u in info["urls_sample"]))
check("info finds a key-shaped string", bool(info["secret_like"]))
check("info finds the tracker", any("gms/analytics" in t for t in info["trackers"]))
check("info lists native libs", any("libnative.so" in n for n in info["native_libs"]))
check("info writes a report file", Path(info["report"]).exists())

hits = json.loads(ns["android_reverse"]({"action": "search", "path": str(apk),
                                         "query": "api.example.com"}))
check("search finds the dex", "classes.dex" in hits["hits"])

apk2 = tmp / "sample2.apk"
with zipfile.ZipFile(apk2, "w") as z:
    z.writestr("AndroidManifest.xml", "<manifest/>")
    z.writestr("classes.dex", b"http://api.example.com/v2\x00")
    z.writestr("res/new.xml", "<x/>")
diff = json.loads(ns["android_reverse"]({"action": "diff", "path": str(apk2),
                                         "other": str(apk)}))
check("diff names the new entry", "res/new.xml" in diff["entries_added"])

check("decompile says what is missing instead of pretending",
      ns["android_reverse"]({"action": "decompile", "path": str(apk)}).startswith("error: apktool"))

# --- the profile and the gates it must not remove --------------------------
check("minimal restrictions defaults on", ns["minimal_restrictions"]() is True)
check("owner mode follows it", ns["owner_active"]() is True)
ns["settings_set"]("minimal_restrictions", False)
check("one switch turns it off", ns["minimal_restrictions"]() is False)
check("owner mode follows the switch", ns["owner_active"]() is False)
gate = ns["permission_check"]("laptop_shell", {"command": "Remove-Item C:\\x.txt"},
                              source="test")
check("deletes still stop with the profile off", not gate["allowed"])
ns["settings_set"]("minimal_restrictions", True)
gate = ns["permission_check"]("laptop_shell", {"command": "Start-Process https://pay.example/x"},
                              source="test")
check("money still stops with the profile on", not gate["allowed"])
gate = ns["permission_check"]("read_file",
                              {"path": str(Path.home() / ".peacock-mythos" / "bridge-token")},
                              source="test")
check("token files still stop with the profile on", not gate["allowed"])
check("the profile reaches the prompt",
      "MINIMAL RESTRICTIONS" in ns["_agent_system_for"]("افتح لي المتصفح"))

print("\n%d checks failed" % len(fails) if fails else "\nandroid_reverse: all checks passed")
sys.exit(1 if fails else 0)
