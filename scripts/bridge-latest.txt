#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Laptop Bridge - ينفذ أوامر مكتوبة في مستودع خاص على جيت هب، على اللاب بتاعك.

إزاي بيشتغل:
  1) المستودع فيه فولدر queue/ وكل ملف .json فيه أمر.
  2) البرنامج بيسأل جيت هب كل كام ثانية: في أمر جديد؟
  3) لو في: بينفذه على اللاب، بياخد المخرجات، بيرفعها في results/<id>.json،
     وبيمسح ملف الأمر من الطابور.
  4) كل أمر بيتنفذ مرة واحدة بس (فيه سجل محلي في state/processed.json).
  5) ملف اسمه STOP في root المستودع بيوقف البرنامج.

مفيش أي مكتبة خارجية. بايثون 3.8+ وبس.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

VERSION = "1.2.0"
API_BASE = "https://api.github.com"  # ثابت، مش من config
ALLOWED_OWNER = "otc5552"  # صاحب الأوامر الوحيد
MAX_TIMEOUT = 300
MAX_STDOUT = 20000
MAX_STDERR = 8000

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
LOG_DIR = BASE_DIR / "logs"
LOG_PATH = LOG_DIR / "bridge.log"
STATE_DIR = BASE_DIR / "state"
STATE_PATH = STATE_DIR / "processed.json"
WORK_DIR = BASE_DIR / "work"
HEARTBEAT_PATH = BASE_DIR / "heartbeat.txt"
# The always-on watchdog on the laptop reads state/heartbeat.txt. Write both so
# neither a watchdog nor a human has to know which build is running.
HEARTBEAT_STATE_PATH = BASE_DIR / "state" / "heartbeat.txt"
# Self-update: the file below is the only thing that gets replaced, and the
# .bak next to it is the way back if the new one does not come up.
UPDATE_STATE_PATH = BASE_DIR / "state" / "update.json"
DEPLOYED_PATH = BASE_DIR / "state" / "deployed.json"
STARTED_PATH = BASE_DIR / "state" / "started.json"
UPDATE_EXIT_CODE = 75      # start.bat's loop restarts on the new file
ROLLBACK_EXIT_CODE = 76    # start.bat's loop restarts on the restored file
MAX_START_TRIES = 2        # two failed starts, then the backup comes back

# الملفات اللي بيترفعوا للمستودع أول مرة (لو المستودع لسه جديد)
UPLOAD_FILES = [
    "bridge.py", "setup.bat", "start.bat", "README.md", ".gitignore",
    "queue/.gitkeep", "results/.gitkeep",
]

MAX_PRINT_LINES = 400      # قد إيه نعرض في الكونسول (الملف بياخد كل حاجة)
LOG_TEXT_LIMIT = 20000     # قد إيه نحفظ من المخرجات في اللوج المحلي

DEFAULT_CONFIG = {
    "repo": "otc5552/laptop-bridge",
    "branch": "main",
    "token": "",
    "interval": 5,
    "transport": "issues",
    "repo_dir": "",
    "command_timeout": 120,
    "confirm_destructive": True,
}


# --------------------------------------------------------------------------
# طباعة ولوج
# --------------------------------------------------------------------------

def fix_console():
    """يخلي الويندوز يطبع عربي صح."""
    if os.name == "nt":
        os.system("chcp 65001 >nul 2>&1")
        os.system("title Laptop Bridge")
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if os.name == "nt":
        # QuickEdit: selecting text in the console freezes the process until a key
        # is pressed, which looks exactly like a dead bridge. Turn it off.
        try:
            import ctypes
            k = ctypes.windll.kernel32
            handle = k.GetStdHandle(-10)  # STD_INPUT_HANDLE
            mode = ctypes.c_uint()
            if k.GetConsoleMode(handle, ctypes.byref(mode)):
                ENABLE_QUICK_EDIT, ENABLE_EXTENDED_FLAGS = 0x0040, 0x0080
                k.SetConsoleMode(handle, (mode.value | ENABLE_EXTENDED_FLAGS) & ~ENABLE_QUICK_EDIT)
        except Exception:
            pass


def say(msg=""):
    try:
        print(msg, flush=True)
    except Exception:
        try:
            print(msg.encode("ascii", "replace").decode("ascii"), flush=True)
        except Exception:
            pass


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def heartbeat(**fields):
    """نبضة على القرص: آخر لحظة كان البريدج فيها حي. ملف صغير بيتقرا بـ type."""
    try:
        info = deployed_info()
        data = {"at": now_str(), "pid": os.getpid(), "version": VERSION,
                "commit": info.get("commit") or "unknown",
                "file_sha256": running_sha256()[:16],
                "bytes": file_size(BASE_DIR / SELF_PATH)}
        data.update(fields)
        text = json.dumps(data, ensure_ascii=False)
        HEARTBEAT_PATH.write_text(text, encoding="utf-8")
        try:
            HEARTBEAT_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            HEARTBEAT_STATE_PATH.write_text(text, encoding="utf-8")
        except Exception:
            pass
    except Exception:
        pass


def redact(text, cfg):
    """يمنع أي توكن إنه يظهر في أي رسالة."""
    token = (cfg or {}).get("token") or ""
    text = str(text)
    if token and token in text:
        text = text.replace(token, "***")
    return text


def log_event(kind, payload):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"ts": datetime.now(timezone.utc).isoformat(), "kind": kind}
    rec.update(payload or {})
    try:
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as exc:
        say("[!] ماقدرتش أكتب اللوج المحلي: %s" % exc)


# --------------------------------------------------------------------------
# إعدادات وحالة
# --------------------------------------------------------------------------

def _dpapi(data: bytes, protect: bool) -> bytes:
    """تشفير/فك DPAPI على ويندوز (مربوط بحساب المستخدم الحالي)."""
    if os.name != "nt":
        raise RuntimeError("DPAPI متاح على ويندوز بس")
    import ctypes
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]
    inp = Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_byte)))
    out = Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise RuntimeError("DPAPI فشل")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _restrict_acl(path):
    """قصر ملف الإعدادات على المستخدم الحالي وSYSTEM على ويندوز."""
    if os.name != "nt":
        try: os.chmod(str(path), 0o600)
        except Exception: pass
        return
    user = os.environ.get("USERNAME") or ""
    if user:
        subprocess.run(["icacls", str(path), "/inheritance:r",
                        "/grant:r", "%s:F" % user, "/grant:r", "SYSTEM:F"],
                       capture_output=True, timeout=30)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception as exc:
            raise SystemExit("[!] config.json فيه مشكلة: %s" % exc)
    cfg.pop("api_base", None)  # ثابت في الكود، أي قيمة قديمة بتتجاهل
    enc = cfg.pop("token_dpapi", "")
    if enc and not cfg.get("token"):
        try:
            cfg["token"] = _dpapi(base64.b64decode(enc), False).decode("utf-8")
        except Exception as exc:
            raise SystemExit("[!] مش قادر أفك التوكن المحفوظ (DPAPI): %s" % exc)
    return cfg


def save_config(cfg):
    out = {k: v for k, v in cfg.items() if k not in ("token", "api_base", "token_dpapi")}
    token = cfg.get("token") or ""
    if token:
        if os.name == "nt":
            out["token_dpapi"] = base64.b64encode(_dpapi(token.encode("utf-8"), True)).decode("ascii")
        else:
            raise RuntimeError("حفظ التوكن مدعوم على ويندوز بـDPAPI بس")
    CONFIG_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    _restrict_acl(CONFIG_PATH)


def load_state():
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("ids"), list):
            raise ValueError("bad state")
        return data
    except Exception:
        return {"ids": []}


def save_state(state):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state["ids"] = state["ids"][-2000:]
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def mark_done(state, cid):
    if cid and cid not in state["ids"]:
        state["ids"].append(cid)
    save_state(state)


# --------------------------------------------------------------------------
# النقل: جيت هب أو فولدر محلي
# --------------------------------------------------------------------------

class TransportError(Exception):
    pass


def api_call(cfg, method, url, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + (cfg.get("token") or ""))
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "laptop-bridge/" + VERSION)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw.decode("utf-8")) if raw else None)
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = None
        return exc.code, payload
    except urllib.error.URLError as exc:
        raise TransportError("مش قادر أوصل لجيت هب: %s" % exc.reason)
    except Exception as exc:
        raise TransportError("%s: %s" % (type(exc).__name__, exc))


class GitHubTransport(object):
    """المستودع على جيت هب عن طريق Contents API."""

    def __init__(self, cfg):
        self.repo = (cfg.get("repo") or "").strip()
        self.branch = (cfg.get("branch") or "main").strip()
        self.token = cfg.get("token") or ""
        self.api = API_BASE
        if "/" not in self.repo:
            raise TransportError("اسم المستودع لازم يكون بالشكل owner/name")
        if not self.token:
            raise TransportError("مفيش توكن. شغل setup.bat الأول.")

    def _url(self, path):
        return "%s/repos/%s/contents/%s" % (self.api, self.repo, urllib.parse.quote(path))

    def _request(self, method, path, body=None):
        url = self._url(path)
        if method == "GET" and self.branch:
            url += "?ref=" + urllib.parse.quote(self.branch)
        status, payload = api_call(self.cfg_like(), method, url, body)
        if status >= 400:
            msg = (payload or {}).get("message") if isinstance(payload, dict) else ""
            raise TransportError("HTTP %s %s %s: %s" % (status, method, path, msg or ""))
        return payload

    def cfg_like(self):
        return {"token": self.token}

    def list_queue(self):
        try:
            data = self._request("GET", "queue")
        except TransportError as exc:
            if "HTTP 404" in str(exc):
                return []
            raise
        if not isinstance(data, list):
            return []
        out = []
        for item in data:
            name = str(item.get("name") or "")
            if item.get("type") == "file" and name.lower().endswith(".json"):
                out.append({"name": name, "path": item.get("path") or ("queue/" + name),
                            "sha": item.get("sha")})
        return sorted(out, key=lambda x: x["name"])

    def read_json(self, path):
        data = self._request("GET", path)
        content = (data or {}).get("content") or ""
        raw = base64.b64decode(content)
        return json.loads(raw.decode("utf-8")), (data or {}).get("sha")

    def write_json(self, path, obj, message):
        body = {
            "message": message,
            "content": base64.b64encode(
                json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
            ).decode("ascii"),
            "branch": self.branch,
        }
        try:
            existing = self._request("GET", path)
            sha = (existing or {}).get("sha")
            if sha:
                body["sha"] = sha
        except TransportError:
            pass
        return self._request("PUT", path, body)

    def delete(self, path, sha, message):
        body = {"message": message, "branch": self.branch}
        if sha:
            body["sha"] = sha
        return self._request("DELETE", path, body)

    def stop_requested(self):
        try:
            self._request("GET", "STOP")
            return True
        except TransportError as exc:
            if "HTTP 404" in str(exc):
                return False
            raise

    def pending(self):
        items = []
        for item in self.list_queue():
            path = item["path"]
            try:
                spec, _ = self.read_json(path)
            except TransportError as exc:
                say("[!] مش قادر أقرا %s: %s" % (path, exc))
                continue
            except ValueError as exc:
                say("[!] الملف %s مش JSON صحيح: %s" % (path, exc))
                continue
            if not isinstance(spec, dict):
                say("[!] %s مش فيه أمر. سايبه." % path)
                continue
            items.append({"ref": path,
                          "id": safe_id(spec.get("id"), Path(item["name"]).stem),
                          "spec": spec, "meta": item})
        return items

    def finish(self, item, result):
        cid = result["id"]
        uploaded = False
        last = None
        for attempt in range(3):
            try:
                self.write_json("results/%s.json" % cid, result, "bridge: result %s" % cid)
                uploaded = True
                break
            except TransportError as exc:
                last = exc
                say("[!] محاولة %d لرفع النتيجة فشلت: %s" % (attempt + 1, exc))
                time.sleep(2 + attempt * 3)
        if not uploaded:
            say("[!] النتيجة محفوظة محليًا في logs/bridge.log. مش هينفذ الأمر تاني.")
            log_event("error", {"where": "upload_result", "id": cid, "error": str(last)})
            return
        try:
            self.delete(item["ref"], item["meta"].get("sha"), "bridge: done %s" % cid)
        except TransportError as exc:
            say("[!] النتيجة اترفعت بس ماقدرتش أمسح الأمر من الطابور: %s" % exc)

    def discard(self, item, note):
        try:
            self.delete(item["ref"], item["meta"].get("sha"), "bridge: drop %s" % item["id"])
        except TransportError as exc:
            say("[!] مش قادر أمسح الأمر: %s" % exc)


class LocalTransport(object):
    """نفس الواجهة بالظبط، بس على فولدر محلي. للاختبار من غير نت."""

    def __init__(self, cfg):
        root = cfg.get("repo_dir") or ""
        if not root:
            raise TransportError("--repo-dir مطلوب مع النقل المحلي")
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise TransportError("الفولدر مش موجود: %s" % self.root)

    def list_queue(self):
        q = self.root / "queue"
        if not q.is_dir():
            return []
        out = []
        for p in sorted(q.iterdir()):
            if p.is_file() and p.suffix.lower() == ".json":
                out.append({"name": p.name, "path": "queue/" + p.name, "sha": None})
        return out

    def read_json(self, path):
        p = self.root / path
        return json.loads(p.read_text(encoding="utf-8")), None

    def write_json(self, path, obj, message):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"path": path}

    def delete(self, path, sha, message):
        p = self.root / path
        if p.exists():
            p.unlink()
        return {"deleted": path}

    def stop_requested(self):
        return (self.root / "STOP").exists() or (self.root / "stop").exists()

    def pending(self):
        items = []
        for item in self.list_queue():
            path = item["path"]
            try:
                spec, _ = self.read_json(path)
            except ValueError as exc:
                say("[!] الملف %s مش JSON صحيح: %s" % (path, exc))
                continue
            if not isinstance(spec, dict):
                continue
            items.append({"ref": path,
                          "id": safe_id(spec.get("id"), Path(item["name"]).stem),
                          "spec": spec, "meta": item})
        return items

    def finish(self, item, result):
        self.write_json("results/%s.json" % result["id"], result, "bridge: result %s" % result["id"])
        self.delete(item["ref"], None, "bridge: done %s" % result["id"])

    def discard(self, item, note):
        self.delete(item["ref"], None, "bridge: drop %s" % item["id"])


class IssuesTransport(object):
    """الطابور في Issues: كل أمر issue عليه label bridge-cmd، والنتيجة بترجع في نفس الـ issue.

    ليه؟ لأن اللي بيكتب الأوامر عنده صلاحية issues، مش كتابة ملفات.
    """

    CMD_LABEL = "bridge-cmd"
    DONE_LABEL = "bridge-done"
    STOP_LABEL = "bridge-stop"

    def __init__(self, cfg):
        self.repo = (cfg.get("repo") or "").strip()
        self.token = cfg.get("token") or ""
        self.api = API_BASE
        if "/" not in self.repo:
            raise TransportError("اسم المستودع لازم يكون بالشكل owner/name")
        if not self.token:
            raise TransportError("مفيش توكن. شغل setup.bat الأول.")

    def _call(self, method, path, body=None):
        status, payload = api_call({"token": self.token}, method,
                                   "%s/repos/%s%s" % (self.api, self.repo, path), body)
        if status >= 400:
            msg = payload.get("message") if isinstance(payload, dict) else ""
            raise TransportError("HTTP %s %s: %s" % (status, path.split("?")[0], msg or ""))
        return payload

    @staticmethod
    def _labels(issue):
        return [str(l.get("name") if isinstance(l, dict) else l) for l in (issue.get("labels") or [])]

    @staticmethod
    def _is_owner(issue):
        login = ((issue.get("user") or {}).get("login") or "")
        assoc = issue.get("author_association") or ""
        return login == ALLOWED_OWNER and assoc in ("OWNER", "")

    def pending(self):
        data = self._call("GET", "/issues?state=open&labels=%s&per_page=50" % self.CMD_LABEL)
        items = []
        for issue in data or []:
            labels = self._labels(issue)
            if self.CMD_LABEL not in labels or self.DONE_LABEL in labels:
                continue
            if not self._is_owner(issue):
                say("[!] رفضت أمر من غير المالك: issue #%s" % issue.get("number"))
                log_event("rejected", {"issue": issue.get("number"),
                                       "login": (issue.get("user") or {}).get("login")})
                continue
            number = issue.get("number")
            body = issue.get("body") or ""
            try:
                parsed = json.loads(body.strip())
                spec = parsed if isinstance(parsed, dict) else {
                    "parse_error": "الـ body لازم يكون JSON object"}
            except Exception:
                spec = {"parse_error": 'الـ body مش JSON. اكتب الأمر كده: {"cmd": "dir"}'}
            spec.setdefault("id", "issue-%s" % number)
            items.append({
                "ref": "issue-%s" % number,
                "id": safe_id(spec.get("id"), "issue-%s" % number),
                "spec": spec,
                "meta": {"number": number, "body": body, "labels": labels,
                         "title": issue.get("title") or ""},
            })
        items.sort(key=lambda x: x["meta"]["number"])
        return items

    def finish(self, item, result):
        number = item["meta"]["number"]
        labels = list(item["meta"]["labels"])
        if self.DONE_LABEL not in labels:
            labels.append(self.DONE_LABEL)
        text = (item["meta"]["body"] or "") + "\n\n---\n\n### النتيجة\n\n" + result_markdown(result)
        self._call("PATCH", "/issues/%s" % number,
                   {"body": text[:60000], "labels": labels, "state": "closed"})

    def discard(self, item, note):
        labels = list(item["meta"]["labels"])
        if self.DONE_LABEL not in labels:
            labels.append(self.DONE_LABEL)
        text = (item["meta"]["body"] or "") + "\n\n---\n\n_%s_\n" % note
        try:
            self._call("PATCH", "/issues/%s" % item["meta"]["number"],
                       {"body": text[:60000], "labels": labels, "state": "closed"})
        except TransportError as exc:
            say("[!] مش قادر أقفل الأمر: %s" % exc)

    def stop_requested(self):
        data = self._call("GET", "/issues?state=open&labels=%s&per_page=5" % self.STOP_LABEL)
        return any(self._is_owner(i) for i in (data or []))


def clip(text, limit):
    text = str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... (اتقطع، %d حرف كمان)" % (len(text) - limit)


def result_markdown(result):
    parts = [
        "**الحالة:** %s | **كود الخروج:** %s | **المدة:** %s مللي ثانية" % (
            result["status"], result["exit_code"], result["duration_ms"]),
        "**الأمر:** `%s`" % str(result["command"]).replace("`", "'"),
        "**في:** `%s`" % result["cwd"],
        "**الجهاز:** %s | **الوقت:** %s" % (result["host"], result["started_at"]),
    ]
    if result["stdout"].strip():
        parts.append("**المخرجات:**\n```\n%s\n```" % clip(result["stdout"], 20000))
    if result["stderr"].strip():
        parts.append("**الأخطاء:**\n```\n%s\n```" % clip(result["stderr"], 8000))
    return "\n\n".join(parts)


def build_transport(cfg):
    kind = (cfg.get("transport") or "issues").lower()
    if kind == "local":
        return LocalTransport(cfg)
    if kind in ("files", "contents", "github"):
        raise TransportError("وضع ملفات queue مقفول أمنيًا: مفيش تحقق من صاحب الأمر. استخدم issues.")
    return IssuesTransport(cfg)


# --------------------------------------------------------------------------
# الحماية: الأوامر الخطيرة
# --------------------------------------------------------------------------

PROTECTED_HINTS = (
    "documents", "desktop", "pictures", "c:\\windows", "%userprofile%", "c:\\users",
)

DANGER_RULES = (
    (r"\bformat\s+[a-z]:", "تهيئة قرص"),
    (r"\bformat\.com\b", "تهيئة قرص"),
    (r"\bdiskpart\b", "تقسيم أقراص"),
    (r"\bmkfs(\.\w+)?\b", "تهيئة قرص"),
    (r"\breg\s+delete\b", "حذف من الريجستري"),
    (r"\bregedit\b", "فتح الريجستري"),
    (r"\bbcdedit\b", "إعدادات الإقلاع"),
    (r"\bcipher\s+/w", "مسح آمن للقرص"),
    (r"\bvssadmin\b[^\n]*\bdelete\b", "حذف نسخ الظل"),
    (r"\bshutdown\b", "إطفاء أو إعادة تشغيل"),
    (r"\brestart-computer\b", "إعادة تشغيل"),
    (r"\bstop-computer\b", "إطفاء"),
    (r"\blogoff\b", "تسجيل خروج"),
    (r"\btakeown\b", "تغيير ملكية ملفات"),
    (r"\bicacls\b", "تغيير صلاحيات ملفات"),
    (r"\brm\s+-\w*[rf]", "حذف متكرر"),
    (r"\brm\b[^\n]*\s-\w*[rf]\b", "حذف متكرر"),
    (r"\b(rmdir|rd)\b[^\n]*/[sq]", "حذف فولدر كامل"),
    (r"\bdel\b[^\n]*/[sqf]", "حذف بالجملة"),
    (r"\bremove-item\b[^\n]*-recurse", "حذف فولدر كامل"),
    (r"\b(del|erase|rm)\b[^\n]*\*", "حذف بالجملة"),
    (r"\bgit\s+clean\b[^\n]*-[a-z]*[fdx]", "حذف ملفات مش متتبعة"),
    (r"--no-preserve-root", "حذف الجذر"),
    (r"\b(shred|wipe)\b", "مسح ملفات نهائي"),
)


def classify(cmd_text):
    """يرجع أسباب الخطورة. فاضي = آمن."""
    low = " ".join(str(cmd_text or "").lower().split())
    reasons = []
    for pattern, reason in DANGER_RULES:
        if re.search(pattern, low) and reason not in reasons:
            reasons.append(reason)
    for hint in PROTECTED_HINTS:
        if hint in low:
            reasons.append("بيلمس مجلد محمي (%s)" % hint)
            break
    return reasons


def confirm_destructive(cmd_text, reasons, cfg, auto_deny=False):
    say("")
    say("!" * 62)
    say("[!] الأمر ده ممكن يضر الجهاز:")
    for reason in reasons:
        say("      - " + reason)
    say("    الأمر: " + cmd_text)
    say("!" * 62)
    if auto_deny or not cfg.get("confirm_destructive", True):
        say("[x] مرفوض. مش هينفذ.")
        return False
    try:
        answer = input("اكتب yes عشان تنفذه، أو أي حاجة تانية عشان تلغيه: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        say("")
        say("[x] مرفوض.")
        return False
    ok = answer in ("yes", "y", "نعم", "ايوه", "أيوه")
    say("[OK] موافق، بنفذ." if ok else "[x] ملغي.")
    return ok


# --------------------------------------------------------------------------
# تنفيذ الأمر
# --------------------------------------------------------------------------

def decode_output(raw):
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    encodings = ["utf-8"]
    try:
        import locale
        pref = locale.getpreferredencoding(False)
        if pref:
            encodings.append(pref)
    except Exception:
        pass
    encodings += ["cp1256", "cp437", "latin-1"]
    for enc in encodings:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


def safe_id(cid, fallback):
    cid = str(cid or fallback or "").strip()
    cid = re.sub(r"[^A-Za-z0-9._-]", "-", cid)
    return cid.strip(".-") or "cmd"



SAFE_READONLY = {"ver", "dir", "echo", "whoami", "hostname", "date", "time",
                 "ipconfig", "systeminfo", "tasklist", "where", "type"}
SENSITIVE_HINTS = ("config.json", "token_dpapi", ".ssh", "credential",
                   "appdata\\roaming\\microsoft\\credentials")

def is_readonly_safe(cmd_text):
    """أمر قراءة فقط من قائمة بيضاء، كل مقطع && لازم يكون آمن."""
    text = str(cmd_text or "").strip()
    if not text or any(ch in text for ch in "|><`$\n\r"):
        return False
    for seg in re.split(r"&&|;", text):
        seg = seg.strip()
        if not seg:
            return False
        first = re.split(r"\s+", seg)[0].strip('"').lower()
        first = first.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
        if first.endswith(".exe"):
            first = first[:-4]
        if first == "git":
            parts = re.split(r"\s+", seg.lower())
            if len(parts) < 2 or parts[1] not in ("status", "log", "diff", "branch"):
                return False
            continue
        if first not in SAFE_READONLY:
            return False
        if first == "type" and any(h in seg.lower() for h in SENSITIVE_HINTS):
            return False
    return True


UNATTENDED_FIRST = {"adb", "emulator"}


def is_unattended(cmd_text):
    """أوامر الموبايل: adb و emulator. دي الأدوات اللي الشغل اليومي بيمشي بيها،
    فبتشتغل من غير سؤال — لكن كل أمر بيتكتب في logs/bridge.log، ولسه ممنوع
    أي metacharacter يقدر يهرّب أمر تاني، ولسه ممنوع أي أمر بيلمس فولدر البرنامج."""
    text = str(cmd_text or "").strip()
    if not text or any(ch in text for ch in "|><`$\n\r"):
        return False
    for seg in re.split(r"&&|;", text):
        seg = seg.strip()
        if not seg:
            return False
        first = re.split(r"\s+", seg)[0].strip('"').lower()
        first = first.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
        if first.endswith(".exe"):
            first = first[:-4]
        if first not in UNATTENDED_FIRST:
            return False
    return True


def _path_tokens(cmd_text):
    """كل كلمة في الأمر ممكن تكون مسار. بيتشال منها علامات التنصيص."""
    out = []
    for m in re.finditer(r'"([^"]+)"|\'([^\']+)\'|([^\s;&|<>()]+)', str(cmd_text or "")):
        tok = (m.group(1) or m.group(2) or m.group(3) or "").strip()
        if tok:
            out.append(tok)
    return out


def _is_program_dir_path(resolved):
    try:
        Path(resolved).resolve().relative_to(BASE_DIR.resolve())
        return True
    except (ValueError, OSError):
        return False


# الملفات الوحيدة اللي ينفع تتقري من جوه فولدر البرنامج بأمر قراءة.
PROGRAM_DIR_READS = {"heartbeat.txt", "bridge.log",
                     "state\\heartbeat.txt", "logs\\bridge.log"}


def _allowed_program_read(resolved):
    try:
        rel = Path(resolved).resolve().relative_to(BASE_DIR.resolve())
    except (ValueError, OSError):
        return False
    return str(rel).replace("/", "\\").lower() in PROGRAM_DIR_READS


def _touches_program_dir(cmd_text, cwd_path):
    """بيمسك الفولدر البرنامج بالمسار الحقيقي، مش بنص الأمر.

    قبل كده كان المقارنة على النص، فـ `dir ..` أو `type ..\\config.json`
    كانوا بيعدوا لأن اسم الفولدر مش مكتوب في الأمر.
    """
    import glob as _glob
    read_only = is_readonly_safe(cmd_text)
    for token in _path_tokens(cmd_text):
        if token.startswith("-"):
            continue
        m_kv = re.match(r"^[A-Za-z_]{1,8}=(.*)$", token)
        if m_kv:
            token = m_kv.group(1)
        # نفس المسار بيتكتب بـ \ أو / حسب المكان، فبيتوحد قبل أي حل.
        token = token.replace("/", os.sep).replace("\\", os.sep)
        token = os.path.expandvars(token)
        if os.name != "nt" and ("%" in token or re.match(r"^[A-Za-z]:", token)):
            # Windows paths have no meaning off Windows. On Windows itself
            # they expand and resolve, and a program-folder path is caught.
            continue
        looks_like_path = ("/" in token or "\\" in token
                           or token in (".", "..")
                           or token.lower() in ("config.json", "bridge.py",
                                                "token_dpapi"))
        if not looks_like_path:
            continue
        if any(ch in token for ch in "*?"):
            pattern = token if os.path.isabs(token) else \
                os.path.join(str(cwd_path), token)
            for hit in _glob.glob(pattern):
                resolved = Path(hit).resolve()
                if _is_program_dir_path(resolved):
                    if read_only and _allowed_program_read(resolved):
                        continue
                    return True
            continue
        try:
            p = Path(token).expanduser()
            if not p.is_absolute():
                p = Path(cwd_path) / p
            resolved = p.resolve()
        except (OSError, RuntimeError):
            continue
        if _is_program_dir_path(resolved):
            if not resolved.exists() and ".." not in Path(token).parts:
                # مسار نسبي مش موجود على اللاب (زي مسارات الموبايل) مش خطر.
                continue
            if read_only and _allowed_program_read(resolved):
                continue
            return True
    return False


def touches_sensitive(cmd_text, cwd_path):
    low = str(cmd_text or "").lower().replace("/", "\\")
    if "config.json" in low or "token_dpapi" in low:
        return True
    if _touches_program_dir(cmd_text, cwd_path):
        return True
    base = str(BASE_DIR).lower()
    if base and base in low:
        return True
    if any(h in low for h in SENSITIVE_HINTS):
        return True
    try:
        Path(cwd_path).resolve().relative_to(BASE_DIR.resolve())
        return Path(cwd_path).resolve() != WORK_DIR.resolve() and WORK_DIR.resolve() not in Path(cwd_path).resolve().parents
    except Exception:
        return False


def confirm_every_command(cmd_text, cfg, auto_deny=False):
    say("")
    say("!" * 62)
    say("[!] أمر جديد محتاج تأكيدك المحلي قبل التنفيذ:")
    say("    " + cmd_text)
    say("!" * 62)
    if auto_deny:
        say("[x] مرفوض تلقائيًا.")
        return False
    try:
        interactive = sys.stdin is not None and sys.stdin.isatty()
    except Exception:
        interactive = False
    if not interactive:
        say("[x] مرفوض: مفيش نافذة أقدر أطلب فيها موافقتك، والأمر مش قراءة آمنة.")
        return False
    # Wait at most 300s for local yes, heartbeat while waiting so the
    # watchdog does not kill a healthy bridge awaiting confirmation.
    import msvcrt
    say("Type yes and press Enter (auto-refuse after 300s): ")
    buf = ""
    deadline = time.time() + 300
    last_hb = 0
    while time.time() < deadline:
        if time.time() - last_hb > 30:
            heartbeat(state="awaiting-confirmation")
            last_hb = time.time()
        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in ("\r", "\n"):
                print()
                break
            if ch == "\x03":
                say("[x] refused.")
                return False
            if ch == "\x08":
                buf = buf[:-1]
            elif ch.isprintable():
                buf += ch
                print(ch, end="", flush=True)
        else:
            time.sleep(0.1)
    else:
        say("[x] no local yes within 300s; refused, queue continues.")
        return False
    answer = buf.strip().lower()
    ok = answer in ("yes", "y", "نعم", "ايوه", "أيوه")
    say("[OK] موافق، بنفذ." if ok else "[x] ملغي.")
    return ok


def run_command(spec, cfg, auto_deny=False):
    """غلاف: أي استثناء من تنفيذ أمر بيتحول لنتيجة خطأ، مش لموت الدورة."""
    try:
        return _run_command_inner(spec, cfg, auto_deny=auto_deny)
    except Exception as exc:
        spec = spec or {}
        return {
            "id": str(spec.get("id") or ""),
            "command": str(spec.get("cmd") or ""),
            "cwd": "", "status": "error", "exit_code": None, "duration_ms": 0,
            "started_at": now_str(), "finished_at": now_str(),
            "stdout": "",
            "stderr": "المنفذ وقع: %s: %s" % (type(exc).__name__, exc),
            "host": os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "",
            "user": os.environ.get("USERNAME") or os.environ.get("USER") or "",
            "bridge_version": VERSION,
        }


def _run_command_inner(spec, cfg, auto_deny=False):
    started = time.time()
    raw_cmd = spec.get("cmd")
    if isinstance(raw_cmd, list):
        argv = [str(x) for x in raw_cmd]
        cmd_text = subprocess.list2cmdline(argv) if os.name == "nt" else " ".join(argv)
        use_shell = False
    else:
        cmd_text = str(raw_cmd or "").strip()
        argv = cmd_text
        use_shell = True

    result = {
        "id": spec.get("id") or "",
        "command": cmd_text,
        "cwd": "",
        "status": "error",
        "exit_code": None,
        "duration_ms": 0,
        "started_at": now_str(),
        "finished_at": "",
        "stdout": "",
        "stderr": "",
        "host": os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "",
        "user": os.environ.get("USERNAME") or os.environ.get("USER") or "",
        "bridge_version": VERSION,
    }

    if spec.get("parse_error"):
        result["status"] = "error"
        result["stderr"] = str(spec.get("parse_error"))
        result["finished_at"] = now_str()
        return result

    if not cmd_text:
        result["stderr"] = "الأمر فاضي."
        result["finished_at"] = now_str()
        return result

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    cwd = str(spec.get("cwd") or "").strip()
    if cwd:
        p = (WORK_DIR / cwd).resolve() if not Path(cwd).is_absolute() else Path(cwd).expanduser().resolve()
        try:
            p.relative_to(WORK_DIR.resolve())
        except ValueError:
            result["status"] = "refused"
            result["stderr"] = "مرفوض: cwd لازم يكون جوه فولدر العمل work بس."
            result["finished_at"] = now_str()
            return result
        if not p.is_dir():
            result["stderr"] = "المسار مش موجود جوه work: %s" % cwd
            result["finished_at"] = now_str()
            return result
        cwd_path = str(p)
    else:
        cwd_path = str(WORK_DIR)
    result["cwd"] = cwd_path

    if touches_sensitive(cmd_text, cwd_path):
        result["status"] = "refused"
        result["stderr"] = "مرفوض: الأمر بيلمس فولدر البرنامج أو ملف الإعدادات/التوكن."
        result["finished_at"] = now_str()
        return result

    if not is_readonly_safe(cmd_text) and not is_unattended(cmd_text):
        reasons = classify(cmd_text)
        if reasons:
            say("[!] أسباب خطورة إضافية: " + " / ".join(reasons))
        if not confirm_every_command(cmd_text, cfg, auto_deny):
            result["status"] = "refused"
            result["stderr"] = "مرفوض: من غير تأكيد محلي yes."
            result["finished_at"] = now_str()
            result["duration_ms"] = int((time.time() - started) * 1000)
            return result

    try:
        timeout = int(spec.get("timeout") or cfg.get("command_timeout") or 120)
    except (TypeError, ValueError):
        timeout = 120
    timeout = max(1, min(timeout, MAX_TIMEOUT))

    env = {k: v for k, v in os.environ.items()
           if not any(t in k.upper() for t in ("TOKEN", "SECRET", "PASSWORD", "API_KEY"))}
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    try:
        proc = subprocess.run(argv, shell=use_shell, cwd=cwd_path,
                              capture_output=True, timeout=timeout, env=env,
                              stdin=subprocess.DEVNULL)
        result["exit_code"] = proc.returncode
        result["stdout"] = redact(decode_output(proc.stdout), cfg)[:MAX_STDOUT]
        result["stderr"] = redact(decode_output(proc.stderr), cfg)[:MAX_STDERR]
        result["status"] = "ok" if proc.returncode == 0 else "failed"
    except subprocess.TimeoutExpired as exc:
        result["status"] = "timeout"
        result["stdout"] = redact(decode_output(exc.stdout), cfg)[:MAX_STDOUT]
        result["stderr"] = (decode_output(exc.stderr) + "\n[timeout] عدى %s ثانية واتقطع." % timeout).strip()
    except Exception as exc:
        result["status"] = "error"
        result["stderr"] = "%s: %s" % (type(exc).__name__, exc)

    result["finished_at"] = now_str()
    result["duration_ms"] = int((time.time() - started) * 1000)
    return result


def print_result(result):
    say("")
    say("=" * 62)
    say("[CMD] %s   %s" % (result["id"], result["started_at"]))
    say("      %s" % result["command"])
    say("      في: %s" % result["cwd"])
    if result["stdout"].strip():
        say("--- المخرجات ---")
        lines = result["stdout"].rstrip().splitlines()
        for line in lines[:MAX_PRINT_LINES]:
            say("  " + line)
        if len(lines) > MAX_PRINT_LINES:
            say("  ... (%d سطر كمان في results/%s.json)" % (len(lines) - MAX_PRINT_LINES, result["id"]))
    if result["stderr"].strip():
        say("--- الأخطاء ---")
        lines = result["stderr"].rstrip().splitlines()
        for line in lines[:MAX_PRINT_LINES]:
            say("  " + line)
        if len(lines) > MAX_PRINT_LINES:
            say("  ... (%d سطر كمان في results/%s.json)" % (len(lines) - MAX_PRINT_LINES, result["id"]))
    say("[%s] كود الخروج: %s | %s مللي ثانية" % (result["status"].upper(),
                                                 result["exit_code"], result["duration_ms"]))
    say("=" * 62)


# --------------------------------------------------------------------------
# تحديث البريدج نفسه
# --------------------------------------------------------------------------
SELF_PATH = "bridge.py"
SELF_REPO_DEFAULT = "otc5552/laptop-bridge"
_DEPLOYED_CACHE = {}


def file_size(path):
    try:
        return Path(path).stat().st_size
    except OSError:
        return 0


def file_sha256(path):
    import hashlib
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def running_sha256():
    return file_sha256(BASE_DIR / SELF_PATH)


def _read_json(path, default):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else default
    except Exception:
        return default


def _write_json(path, obj):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        return True
    except OSError:
        return False


def _clear(path):
    try:
        Path(path).unlink()
    except OSError:
        pass


def deployed_info():
    """الكوميت اللي الملف الحالي اتنزل منه، لو التحديث الذاتي نزّله."""
    if not _DEPLOYED_CACHE:
        _DEPLOYED_CACHE.update(_read_json(DEPLOYED_PATH, {}))
    return _DEPLOYED_CACHE


def fetch_remote_bridge(cfg):
    """(content_sha256, text, commit) لآخر bridge.py على main."""
    repo = (cfg or {}).get("self_repo") or SELF_REPO_DEFAULT
    branch = (cfg or {}).get("branch") or "main"
    token = (cfg or {}).get("token") or ""
    url = "%s/repos/%s/contents/%s?ref=%s" % (API_BASE, repo, SELF_PATH, branch)
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Accept", "application/vnd.github+json")
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw = base64.b64decode(data.get("content") or "")
    text = raw.decode("utf-8")
    import hashlib
    content_sha = hashlib.sha256(raw).hexdigest()
    commit = ""
    try:
        creq = urllib.request.Request(
            "%s/repos/%s/commits/%s" % (API_BASE, repo, branch), method="GET")
        creq.add_header("Authorization", "Bearer " + token)
        with urllib.request.urlopen(creq, timeout=20) as cresp:
            commit = (json.loads(cresp.read().decode("utf-8")).get("sha") or "")[:12]
    except Exception:
        pass
    return content_sha, text, commit


def _compiles(path):
    import py_compile, tempfile
    try:
        py_compile.compile(str(path),
                           cfile=str(Path(tempfile.gettempdir()) / "bridge-check.pyc"),
                           doraise=True)
        return True
    except Exception as exc:
        log_event("update", {"where": "compile",
                             "error": "%s: %s" % (type(exc).__name__, exc)})
        return False


def _restore_backup():
    bak = BASE_DIR / (SELF_PATH + ".bak")
    if not bak.exists():
        return False
    try:
        os.replace(str(bak), str(BASE_DIR / SELF_PATH))
        return True
    except OSError:
        return False


def self_update(cfg):
    """ينزّل bridge.py من main لو اتغير. بيرجع حالة نصية للوج والطبع."""
    if not (cfg or {}).get("token"):
        return "skipped"
    target = BASE_DIR / SELF_PATH
    pending = _read_json(UPDATE_STATE_PATH, {})
    if pending.get("phase") == "swapped":
        started = _read_json(STARTED_PATH, {})
        if started.get("sha") and started.get("sha") == pending.get("new_sha"):
            _clear(UPDATE_STATE_PATH)
            _clear(STARTED_PATH)
            log_event("update", {"result": "ok", "sha": pending.get("new_sha")})
            return "up-to-date"
        tries = int(pending.get("tries") or 0) + 1
        if tries > MAX_START_TRIES:
            ok = _restore_backup()
            _clear(UPDATE_STATE_PATH)
            _clear(STARTED_PATH)
            log_event("update", {"result": "rollback" if ok else "rollback-failed",
                                 "sha": pending.get("new_sha")})
            return "rolled-back" if ok else "error"
        pending["tries"] = tries
        _write_json(UPDATE_STATE_PATH, pending)
    try:
        content_sha, text, commit = fetch_remote_bridge(cfg)
    except Exception as exc:
        log_event("update", {"result": "fetch-failed",
                             "error": "%s: %s" % (type(exc).__name__, exc)})
        return "error"
    if not text.strip():
        return "bad-remote"
    if content_sha and content_sha == running_sha256():
        # The file on disk is byte-identical to main, so this is the commit it
        # came from - record it even when nobody deployed it through here (the
        # one manual install). Without this the heartbeat says "unknown".
        info = deployed_info()
        if info.get("sha") != content_sha[:12]:
            _DEPLOYED_CACHE.clear()
            _write_json(DEPLOYED_PATH, {"sha": content_sha[:12],
                                        "commit": commit, "at": now_str(),
                                        "source": "matched-remote"})
        return "up-to-date"
    new_path = BASE_DIR / (SELF_PATH + ".new")
    try:
        new_path.write_text(text, encoding="utf-8")
    except OSError as exc:
        log_event("update", {"result": "write-failed", "error": str(exc)})
        return "error"
    if not _compiles(new_path):
        _clear(new_path)
        return "bad-remote"
    try:
        (BASE_DIR / (SELF_PATH + ".bak")).write_bytes(target.read_bytes())
        os.replace(str(new_path), str(target))
    except OSError as exc:
        _clear(new_path)
        log_event("update", {"result": "swap-failed", "error": str(exc)})
        return "error"
    _DEPLOYED_CACHE.clear()
    _write_json(DEPLOYED_PATH, {"sha": content_sha[:12], "commit": commit,
                                "at": now_str()})
    _write_json(UPDATE_STATE_PATH, {"phase": "swapped",
                                    "new_sha": content_sha,
                                    "tries": 0, "at": now_str()})
    log_event("update", {"result": "swapped", "commit": commit})
    return "swapped"


# --- the second file: Peacock's own backend -------------------------------
# There is one updater, not two. This one already knows how to fetch, check
# and roll back; the Peacock backend is the same job with a different path
# and a service to restart afterwards.

PEACOCK_REPO_DEFAULT = "otc5552/Peacock-Mythos-App"
PEACOCK_PATH = "bridge/peacock_bridge.py"
PEACOCK_FILE = "peacock_bridge.py"
PEACOCK_HEALTH = "http://127.0.0.1:8080/health"
PEACOCK_STATE_PATH = BASE_DIR / "state" / "peacock_update.json"
PEACOCK_RESTART = "restart-bridge.ps1"
HEALTH_WAIT_SECONDS = 25
UPDATE_CHECK_EVERY = 120   # polls between update checks (~10 min at 5s)


def peacock_dir(cfg):
    given = str((cfg or {}).get("peacock_dir") or "").strip()
    if given:
        return Path(given)
    return BASE_DIR.parent / "PeacockBridge"


def fetch_remote_file(cfg, repo, path, branch="main"):
    """(content_sha256, text, commit) لأي ملف في أي مستودع."""
    token = (cfg or {}).get("token") or ""
    url = "%s/repos/%s/contents/%s?ref=%s" % (API_BASE, repo, path, branch)
    req = urllib.request.Request(url, method="GET")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    req.add_header("Accept", "application/vnd.github+json")
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw = base64.b64decode(data.get("content") or "")
    import hashlib
    return hashlib.sha256(raw).hexdigest(), raw.decode("utf-8"), \
        str(data.get("sha") or "")[:12]


def probe_health(url=PEACOCK_HEALTH, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 200 <= int(getattr(resp, "status", 200)) < 300
    except Exception:
        return False


def wait_health(seconds=HEALTH_WAIT_SECONDS, url=PEACOCK_HEALTH):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if probe_health(url):
            return True
        time.sleep(2)
    return False


def restart_peacock(directory):
    script = Path(directory) / PEACOCK_RESTART
    if not script.exists():
        return False
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                          "-File", str(script)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as exc:
        log_event("update", {"result": "peacock-restart-failed", "error": str(exc)})
        return False


def self_update_peacock(cfg):
    """نفس فكرة تحديث البريدج، للملف الخلفي بتاع بيكوك."""
    directory = peacock_dir(cfg)
    target = directory / PEACOCK_FILE
    if not target.exists():
        return "skipped"
    # Never touch a service that is already down: a failed health check then
    # would look like our fault and would trigger a pointless rollback.
    if not probe_health():
        log_event("update", {"result": "peacock-down"})
        return "skipped"
    repo = (cfg or {}).get("peacock_repo") or PEACOCK_REPO_DEFAULT
    try:
        content_sha, text, commit = fetch_remote_file(cfg, repo, PEACOCK_PATH)
    except Exception as exc:
        log_event("update", {"result": "peacock-fetch-failed", "error": str(exc)})
        return "error"
    if not text.strip():
        return "bad-remote"
    if content_sha == file_sha256(target):
        return "up-to-date"
    # A version that already failed its health check is not tried again on
    # every start: that would restart the service in a loop forever.
    last = _read_json(PEACOCK_STATE_PATH, {})
    if last.get("phase") == "rolled-back" and last.get("sha") == content_sha[:12]:
        return "already-tried"
    new_path = directory / (PEACOCK_FILE + ".new")
    try:
        new_path.write_text(text, encoding="utf-8")
    except OSError as exc:
        log_event("update", {"result": "peacock-write-failed", "error": str(exc)})
        return "error"
    if not _compiles(new_path):
        _clear(new_path)
        return "bad-remote"
    backup = directory / (PEACOCK_FILE + ".bak")
    try:
        backup.write_bytes(target.read_bytes())
        os.replace(str(new_path), str(target))
    except OSError as exc:
        _clear(new_path)
        log_event("update", {"result": "peacock-swap-failed", "error": str(exc)})
        return "error"
    _write_json(PEACOCK_STATE_PATH, {"sha": content_sha[:12], "commit": commit,
                                     "at": now_str(), "phase": "swapped"})
    if not restart_peacock(directory):
        # No restart script: the file is updated, the running process is not.
        log_event("update", {"result": "peacock-no-restart-script"})
        return "swapped-no-restart"
    if wait_health():
        _write_json(PEACOCK_STATE_PATH, {"sha": content_sha[:12], "commit": commit,
                                         "at": now_str(), "phase": "healthy"})
        log_event("update", {"result": "peacock-ok", "commit": commit})
        return "peacock-ok"
    # The new file did not answer. Put the working one back and restart it.
    try:
        os.replace(str(backup), str(target))
    except OSError:
        pass
    restart_peacock(directory)
    _write_json(PEACOCK_STATE_PATH, {"sha": content_sha[:12], "commit": commit,
                                     "at": now_str(), "phase": "rolled-back"})
    log_event("update", {"result": "peacock-rolled-back", "commit": commit})
    return "peacock-rolled-back"


def mark_started():
    """علامة إن النسخة الحالية قامت واشتغلت، فالتحديث مش محتاج رجوع."""
    _write_json(STARTED_PATH, {"sha": running_sha256(), "at": now_str(),
                               "pid": os.getpid()})


# --------------------------------------------------------------------------
# الدورة الأساسية
# --------------------------------------------------------------------------

def poll_once(transport, cfg, state, auto_deny=False):
    try:
        items = transport.pending()
    except TransportError as exc:
        say("[!] مش قادر أقرا الطابور: " + redact(exc, cfg))
        log_event("error", {"where": "pending", "error": redact(exc, cfg)})
        return 0
    except Exception as exc:
        # A malformed issue or an unexpected payload must not end the loop.
        say("[!] الطابور جابه حاجة غريبة (%s: %s). بعدي الدورة دي."
            % (type(exc).__name__, exc))
        log_event("error", {"where": "pending", "error": "%s: %s" % (type(exc).__name__, exc)})
        return 0

    ran = 0
    for item in items:
        cid = item["id"]
        try:
            ran += _handle_item(transport, cfg, state, item, cid, auto_deny)
        except Exception as exc:
            say("[!] الأمر %s وقع (%s: %s). بكمل اللي بعده." % (cid, type(exc).__name__, exc))
            log_event("error", {"where": "item", "id": cid,
                                "error": "%s: %s" % (type(exc).__name__, exc)})
            try:
                mark_done(state, cid)
            except Exception:
                pass
    return ran


def _handle_item(transport, cfg, state, item, cid, auto_deny):
    if True:
        if cid in state["ids"]:
            say("[=] %s اتنفذ قبل كده، مش هينفذه تاني." % cid)
            transport.discard(item, "الأمر ده اتنفذ قبل كده، مش هيتنفذ تاني.")
            return 0

        say("")
        say("[+] أمر جديد: %s" % cid)
        result = run_command(item["spec"], cfg, auto_deny=auto_deny)
        print_result(result)

        log_event("result", {
            "id": cid,
            "command": result["command"],
            "cwd": result["cwd"],
            "status": result["status"],
            "exit_code": result["exit_code"],
            "duration_ms": result["duration_ms"],
            "stdout": result["stdout"][:LOG_TEXT_LIMIT],
            "stderr": result["stderr"][:LOG_TEXT_LIMIT],
        })

        # نسجله الأول عشان لو الرفع فشل ميتنفذش تاني
        mark_done(state, cid)

        try:
            transport.finish(item, result)
        except TransportError as exc:
            say("[!] مش قادر أرفع النتيجة: " + redact(exc, cfg))
            log_event("error", {"where": "finish", "id": cid, "error": redact(exc, cfg)})
        return 1


def banner(cfg, transport_name):
    say("=" * 62)
    say("  Laptop Bridge v%s" % VERSION)
    say("  المستودع: %s" % cfg.get("repo"))
    say("  الفرع: %s | كل %s ثانية" % (cfg.get("branch"), cfg.get("interval")))
    say("  النقل: %s" % transport_name)
    say("  كل أمر بيتطبع هنا. مفيش حاجة مخفية.")
    say("  للخروج: اقفل النافذة أو Ctrl+C، أو حط ملف STOP في المستودع.")
    say("=" * 62)


def transport_name(transport):
    if isinstance(transport, LocalTransport):
        return "فولدر محلي: %s" % transport.root
    if isinstance(transport, IssuesTransport):
        return "جيت هب - طابور في Issues (label: %s)" % IssuesTransport.CMD_LABEL
    return "جيت هب - ملفات في queue/"


def loop(transport, cfg, args):
    state = load_state()
    banner(cfg, transport_name(transport))
    interval = max(3, int(cfg.get("interval") or 5))
    polls = 0
    heartbeat(state="starting", polls=0)
    while True:
        try:
            if transport.stop_requested():
                say("")
                say("[STOP] لقيت ملف STOP في المستودع. بوقف.")
                log_event("stop", {"reason": "stop file"})
                return 0
        except TransportError as exc:
            say("[!] مش قادر أشوف STOP: " + redact(exc, cfg))
        except Exception as exc:
            say("[!] حاجة غريبة في فحص STOP (%s). بكمل." % type(exc).__name__)

        try:
            ran = poll_once(transport, cfg, state, auto_deny=args.deny_destructive)
        except Exception as exc:
            say("[!] الدورة وقعت (%s: %s). بكتب اللوج وبكمل." % (type(exc).__name__, exc))
            log_event("error", {"where": "poll", "error": "%s: %s" % (type(exc).__name__, exc)})
            ran = 0

        polls += 1
        if polls == 1:
            mark_started()
        # A change on main reaches this machine without anyone touching it:
        # one API call every ten minutes, and a restart only when it differs.
        every = int(cfg.get("update_check_every") or UPDATE_CHECK_EVERY)
        if every > 0 and polls % every == 0:
            try:
                if self_update(cfg) == "swapped":
                    say("[=] نزلت نسخة جديدة من البريدج، هعيد التشغيل عليها.")
                    return UPDATE_EXIT_CODE
                self_update_peacock(cfg)
            except Exception as exc:
                log_event("update", {"result": "periodic-failed",
                                     "error": "%s: %s" % (type(exc).__name__, exc)})
        if ran:
            state["ran_total"] = int(state.get("ran_total") or 0) + ran
            save_state(state)
        heartbeat(polls=polls, ran=ran,
                  ran_total=int(state.get("ran_total") or 0),
                  last_ok=now_str())
        if polls % 12 == 0:
            say("[=] نبضة: الدورة %d شغالة، آخر أمر نُفذ: %d." % (polls, ran))
        if args.once or (args.max_polls and polls >= args.max_polls):
            return 0
        time.sleep(interval)


# --------------------------------------------------------------------------
# الإعداد
# --------------------------------------------------------------------------

def do_setup(cfg):
    say("=" * 62)
    say("  إعداد Laptop Bridge")
    say("=" * 62)
    say("")
    say("التوكن المطلوب: Fine-grained على مستودع laptop-bridge بس،")
    say("صلاحية Issues: Read and write فقط. مش محتاج Contents.")
    default_repo = cfg.get("repo") or "otc5552/laptop-bridge"
    repo = input("المستودع [owner/name] (%s): " % default_repo).strip() or default_repo
    if repo != "otc5552/laptop-bridge":
        say("[!] المستودع لازم يكون otc5552/laptop-bridge.")
        return 2
    token = getpass.getpass("الصق التوكن هنا (مش هيظهر على الشاشة) وبعدين Enter: ").strip()
    if not token:
        say("[!] مفيش توكن، مافيش إعداد.")
        return 2
    if not token.startswith("github_pat_"):
        say("[!] لازم Fine-grained token بيبدأ بـ github_pat_ ومقيد بالمستودع ده.")
        return 2
    interval_raw = input("كل كام ثانية أسأل جيت هب؟ [%s]: " % cfg.get("interval", 5)).strip()
    try:
        interval = max(3, int(interval_raw)) if interval_raw else int(cfg.get("interval", 5))
    except ValueError:
        interval = 5
    cfg.update({"repo": repo, "token": token, "interval": interval,
                "transport": "issues", "branch": "main"})
    say("")
    say("[1/2] بشوف المستودع وصلاحية Issues...")
    status, payload = api_call(cfg, "GET", "%s/repos/%s" % (API_BASE, repo))
    if status != 200:
        say("[!] جيت هب رفض (%s). التوكن غلط أو مش واصل للمستودع." % status)
        return 2
    status, payload = api_call(cfg, "GET", "%s/repos/%s/issues?state=open&labels=bridge-cmd&per_page=1" % (API_BASE, repo))
    if status != 200:
        say("[!] التوكن مش واصل لـIssues (%s). اديله Issues: Read and write." % status)
        return 2
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    save_config(cfg)
    say("[2/2] اتحفظ التوكن مشفرًا بـDPAPI في config.json (مش نص صريح).")
    say("")
    say("[OK] خلص. الأوامر من otc5552 بس، وغير القراءة فقط محتاج yes محلي.")
    say("")
    return 0


# --------------------------------------------------------------------------

def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Laptop Bridge - ينفذ أوامر من مستودع خاص")
    p.add_argument("--setup", action="store_true", help="إعداد أول مرة: التوكن + المستودع")
    p.add_argument("--transport", choices=["issues", "files", "github", "local"],
                   help="طابور Issues (الافتراضي)، ملفات في queue/، أو فولدر محلي للاختبار")
    p.add_argument("--repo-dir", help="فولدر محلي بدل جيت هب (للاختبار)")
    p.add_argument("--interval", type=int, help="كل كام ثانية يسأل")
    p.add_argument("--once", action="store_true", help="دورة واحدة وبس")
    p.add_argument("--max-polls", type=int, default=0, help="عدد الدورات")
    p.add_argument("--no-self-update", action="store_true",
                   help="ماتحدثش البريدج نفسه المرة دي")
    p.add_argument("--deny-destructive", action="store_true", help="ارفض الأوامر الخطيرة من غير سؤال")
    p.add_argument("--version", action="store_true")
    return p.parse_args(argv)


def supervised_loop(transport, cfg, args):
    """لو الدورة نفسها وقعت لأي سبب، نعيد تشغيلها بدل ما العملية تموت."""
    restarts = 0
    while True:
        try:
            return loop(transport, cfg, args)
        except KeyboardInterrupt:
            raise
        except SystemExit:
            raise
        except Exception as exc:
            restarts += 1
            say("[!] الدورة وقعت (%s: %s). هعيد التشغيل بعد 10 ثواني (مرة %d)."
                % (type(exc).__name__, exc, restarts))
            log_event("crash", {"error": "%s: %s" % (type(exc).__name__, exc),
                                "restarts": restarts})
            heartbeat(state="restarting", restarts=restarts)
            if restarts > 50:
                say("[x] وقفت بعد 50 إعادة تشغيل متتالية. راجع logs/bridge.log.")
                return 1
            time.sleep(10)


def main(argv=None):
    args = parse_args(argv)
    fix_console()
    cfg = load_config()

    if args.version:
        say("laptop-bridge %s" % VERSION)
        return 0
    if args.transport:
        cfg["transport"] = args.transport
    if args.repo_dir:
        cfg["repo_dir"] = args.repo_dir
    if args.interval:
        cfg["interval"] = max(3, args.interval)

    if args.setup:
        return do_setup(cfg)

    if not args.no_self_update and cfg.get("self_update", True):
        try:
            status = self_update(cfg)
        except Exception as exc:
            status = "error"
            log_event("update", {"result": "exception",
                                 "error": "%s: %s" % (type(exc).__name__, exc)})
        say("[=] تحديث البريدج: %s" % status)
        try:
            pstatus = self_update_peacock(cfg)
            if pstatus != "skipped":
                say("[=] تحديث بيكوك: %s" % pstatus)
        except Exception as exc:
            log_event("update", {"result": "peacock-exception",
                                 "error": "%s: %s" % (type(exc).__name__, exc)})
        if status == "swapped":
            say("[=] نزلت نسخة جديدة، هعيد التشغيل عليها دلوقتي.")
            return UPDATE_EXIT_CODE
        if status == "rolled-back":
            say("[!] النسخة الجديدة ما قامتش، رجعت للنسخة القديمة.")
            return ROLLBACK_EXIT_CODE

    try:
        transport = build_transport(cfg)
    except TransportError as exc:
        say("[!] " + redact(exc, cfg))
        say("    شغل setup.bat الأول.")
        return 2

    try:
        return supervised_loop(transport, cfg, args)
    except KeyboardInterrupt:
        say("")
        say("[STOP] اتوقف بـ Ctrl+C.")
        log_event("stop", {"reason": "ctrl+c"})
        return 0


if __name__ == "__main__":
    sys.exit(main())
