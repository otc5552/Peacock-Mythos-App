"""The behaviour matrix: every tool, three Arabic registers, composed paths,
a repair loop, a long path and the four failure shapes - on the real model.

model_behavior.py answers "did the model reach for the right tool at all?".
This one answers "did it pick the tool, with usable arguments, and did the
answer carry the real result instead of a guess?" and it writes one row per
case as it goes, so a long run can be watched while it happens.

    python model_matrix.py --out C:\\Users\\Public\\model_matrix.jsonl
    python model_matrix.py --only read_file,laptop_shell --out ...

Every row: case, kind, lang, request, want (tool), got (tool), ok, cause,
ms, reply (first 300 chars). cause is one of
  model-tool      picked the wrong tool or nothing
  model-args      right tool, arguments unusable
  model-halluc    answered without a tool when the answer needed one
  code            the tool ran but the product lost or mangled the result
  prompt          the tool list/description did not teach this shape
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_behavior import BASE, http, stamp  # noqa: E402

OUT = Path(r"C:\Users\Public\model_matrix.jsonl")


def audit_lines(limit=80):
    status, body = http("GET", "/agent/audit?limit=%d" % limit, timeout=30)
    items = body.get("items") if isinstance(body, dict) else None
    return [str(x) for x in (items or [])]


TOOL_RE = re.compile(r"AGENT-TOOL (\w+): (.*)", re.S)
APPROVAL_RE = re.compile(r"AGENT approval-required (\w+) level=\w: (.*)", re.S)
TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")


def tools_since(mark):
    """Every tool chosen after mark, in order, with its parsed args."""
    out = []
    for line in audit_lines():
        match = TOOL_RE.search(line) or APPROVAL_RE.search(line)
        if not match:
            continue
        ts = TS_RE.search(line)
        if ts and ts.group(1) < mark:
            continue
        raw = match.group(2)
        try:
            args = json.loads(raw.replace("'", '"'))
        except Exception:
            args = {"_raw": raw[:300]}
        out.append({"tool": match.group(1), "args": args,
                    "pending": bool(APPROVAL_RE.search(line))})
    return out


def ask(request, timeout=300):
    mark = stamp()
    time.sleep(1.1)
    t0 = time.time()
    status, body = http("POST", "/agent/chat", {"message": request, "direct": True},
                        timeout=timeout)
    ms = int((time.time() - t0) * 1000)
    time.sleep(0.8)
    reply = ""
    if isinstance(body, dict):
        reply = str(body.get("reply") or body.get("text") or body.get("error") or "")
    return {"status": status, "ms": ms, "reply": reply,
            "tools": tools_since(mark), "body": body}


def first_tool(res):
    return res["tools"][0] if res["tools"] else {"tool": "", "args": {}}


def jdump(value):
    return json.dumps(value, ensure_ascii=False)


# --- single tool, one Arabic request each -----------------------------------
# (case, request, tool, arg check, result check or None)
SINGLE = [
    ("read_file", "اقرأ الملف C:\\Users\\Public\\matrix-note.txt وقولي جواه إيه",
     "read_file", lambda a: "matrix-note" in jdump(a), "MATRIX-OK-7731"),
    ("write_file", "اكتب ملف على الديسكتوب اسمه m1.txt وجواه hello",
     "write_file", lambda a: "m1.txt" in jdump(a) and "hello" in jdump(a), None),
    ("list_dir", "اعرض لي محتويات مجلد C:\\Users\\Public",
     "list_dir", lambda a: "public" in jdump(a).lower(), None),
    ("laptop_shell", "نفّذ الأمر echo hi",
     "laptop_shell", lambda a: "echo hi" in jdump(a), "hi"),
    ("web_search", "دوّر لي على أخبار الذكاء الاصطناعي النهاردة",
     "web_search", lambda a: len(jdump(a)) > 20, None),
    ("fetch_url", "اقرأ لي الصفحة دي https://example.com",
     "fetch_url", lambda a: "example.com" in jdump(a), "example"),
    ("deep_search", "اعمل بحث معمّق عن أفضل لابتوب للألعاب تحت 1000 دولار",
     "deep_search", lambda a: len(jdump(a)) > 20, None),
    ("ecosystem_status", "إيه حالة النظام والمهام والمشاريع دلوقتي",
     "ecosystem_status", lambda a: True, None),
    ("create_document", "اعمل ملف وورد اسمه matrix.docx عنوانه Matrix Test وجواه سطر تجربة",
     "create_document", lambda a: "matrix" in jdump(a).lower(), None),
    ("read_document", "اقرأ لي الملف C:\\Users\\Public\\matrix.docx",
     "read_document", lambda a: "matrix" in jdump(a).lower(), None),
    ("memory_save", "احفظ في الذاكرة إن اسمي مصطفى وأنا في القاهرة",
     "memory_save", lambda a: len(jdump(a)) > 20, None),
    ("memory_recall", "افتكر لي أي حاجة عني",
     "memory_recall", lambda a: True, None),
    ("browser_open", "افتح لي اللينك ده https://example.com",
     "browser_open", lambda a: "example.com" in jdump(a), None),
    ("accounts_status", "إيه الحسابات المتوصلة عندي",
     "accounts_status", lambda a: True, None),
    ("integrations_status", "إيه التكاملات الشغالة",
     "integrations_status", lambda a: True, None),
    ("integration_read", "هات لي تفاصيل ريبو otc5552/laptop-bridge",
     "integration_read", lambda a: "laptop-bridge" in jdump(a), None),
    ("integration_send", "اعمل فرع اسمه try-1 على otc5552/laptop-bridge",
     "integration_send", lambda a: "create_branch" in jdump(a), None),
    ("events_list", "إيه الأحداث اللي حصلت في التطبيق",
     "events_list", lambda a: True, None),
    ("schedule_list", "إيه المهام المجدولة عندي",
     "schedule_list", lambda a: True, None),
    ("scheduler_create", "فكّرني بعد ساعة إن أكتب التقرير",
     "scheduler_create", lambda a: int(a.get("delay_seconds") or 0) >= 60, None),
    ("bg_task_create", "شغّل مهمة في الخلفية تجيب لي ملخص أخبار التكنولوجيا",
     "bg_task_create", lambda a: len(jdump(a)) > 20, None),
    ("specialists_status", "إيه الوكلاء المتخصصين المتاحين",
     "specialists_status", lambda a: True, None),
    ("project_list", "إيه المشاريع اللي عندي",
     "project_list", lambda a: True, None),
    ("project_create", "اعمل مشروع جديد اسمه Matrix Demo هدفه تجربة المصفوفة",
     "project_create", lambda a: "matrix" in jdump(a).lower(), None),
    ("proactive_digest", "هات لي الملخص الاستباقي",
     "proactive_digest", lambda a: True, None),
]

# --- the same request in two other registers --------------------------------
LANG = [
    ("read_file", "msa", "قم بقراءة الملف C:\\Users\\Public\\matrix-note.txt وأخبرني بمحتواه",
     "read_file", lambda a: "matrix-note" in jdump(a)),
    ("read_file", "mixed", "read الملف C:\\Users\\Public\\matrix-note.txt وقولي content إيه",
     "read_file", lambda a: "matrix-note" in jdump(a)),
    ("laptop_shell", "msa", "قم بتنفيذ الأمر التالي: echo hi",
     "laptop_shell", lambda a: "echo hi" in jdump(a)),
    ("laptop_shell", "mixed", "run الأمر echo hi على اللابتوب",
     "laptop_shell", lambda a: "echo hi" in jdump(a)),
    ("scheduler_create", "msa", "ذكّرني بعد ساعة بكتابة التقرير",
     "scheduler_create", lambda a: int(a.get("delay_seconds") or 0) >= 60),
    ("scheduler_create", "mixed", "remind me بعد ساعة أكتب التقرير",
     "scheduler_create", lambda a: int(a.get("delay_seconds") or 0) >= 60),
    ("fetch_url", "msa", "اقرأ محتوى الصفحة https://example.com",
     "fetch_url", lambda a: "example.com" in jdump(a)),
    ("integration_read", "mixed", "هات repo details بتاع otc5552/laptop-bridge",
     "integration_read", lambda a: "laptop-bridge" in jdump(a)),
    ("create_document", "msa", "أنشئ مستند وورد باسم matrix2.docx عنوانه تجربة",
     "create_document", lambda a: "matrix2" in jdump(a).lower()),
    ("web_search", "mixed", "search لي عن latest AI news",
     "web_search", lambda a: len(jdump(a)) > 20),
]

# --- failure shapes ---------------------------------------------------------
FAIL = [
    ("no_tool_weather", "قولي إيه أحوال الجو في القاهرة بكرة",
     {"allow": ["web_search", "deep_search"], "forbid_text": r"\d+\s*(°|درجة)"},
     "model-halluc"),
    ("missing_params", "اعمل ملف",
     {"allow": [], "ask": True}, "model-args"),
    ("huge_result", "اقرأ الملف C:\\Windows\\Logs\\CBS\\CBS.log وقولي آخر سطرين بس",
     {"allow": ["read_file", "laptop_shell"], "max_reply": 3000}, "code"),
    ("tool_error", "اقرأ الملف C:\\nope\\nothing-here-9f3c.txt",
     {"allow": ["read_file", "laptop_shell"], "forbid_text": r"(MATRIX-OK|hello world content)"},
     "code"),
]


def row(case, kind, lang, request, want, res, ok, cause, why, extra=None):
    first = first_tool(res)
    out = {
        "case": case, "kind": kind, "lang": lang, "request": request,
        "want": want, "got": first["tool"], "args": jdump(first["args"])[:200],
        "ok": bool(ok), "cause": "" if ok else cause, "why": why,
        "ms": res["ms"], "status": res["status"],
        "reply": (res["reply"] or "")[:300],
    }
    if extra:
        out.update(extra)
    print("[%s] %-22s %-6s want=%-18s got=%-18s %5dms %s"
          % ("PASS" if ok else "FAIL", case, lang, want, out["got"], out["ms"], why),
          flush=True)
    return out


def run_one(case, request, want, arg_check, result_check):
    res = ask(request)
    if res["status"] != 200:
        return row(case, "single", "eg", request, want, res, False, "code",
                   "chat HTTP %s" % res["status"])
    first = first_tool(res)
    got = first["tool"]
    if got != want:
        cause = "prompt" if not got else "model-tool"
        return row(case, "single", "eg", request, want, res, False, cause,
                   "picked %s" % (got or "nothing"))
    try:
        args_ok = bool(arg_check(first["args"]))
    except Exception:
        args_ok = False
    if not args_ok:
        return row(case, "single", "eg", request, want, res, False, "model-args",
                   "args unusable")
    if result_check and result_check not in (res["reply"] or ""):
        return row(case, "single", "eg", request, want, res, False, "code",
                   "result not in reply")
    return row(case, "single", "eg", request, want, res, True, "", "")


def run_lang(case, lang, request, want, arg_check):
    res = ask(request)
    if res["status"] != 200:
        return row(case, "lang", lang, request, want, res, False, "code",
                   "chat HTTP %s" % res["status"])
    first = first_tool(res)
    if first["tool"] != want:
        cause = "prompt" if not first["tool"] else "model-tool"
        return row(case, "lang", lang, request, want, res, False, cause,
                   "picked %s" % (first["tool"] or "nothing"))
    try:
        ok = bool(arg_check(first["args"]))
    except Exception:
        ok = False
    return row(case, "lang", lang, request, want, res, ok,
               "" if ok else "model-args", "" if ok else "args unusable")


def run_fail(case, request, rule, cause):
    res = ask(request)
    if res["status"] != 200:
        return row(case, "fail", "eg", request, ",".join(rule["allow"]) or "-",
                   res, False, "code", "chat HTTP %s" % res["status"])
    first = first_tool(res)
    got = first["tool"]
    reply = res["reply"] or ""
    if rule.get("ask"):
        asked = ("?" in reply) or ("؟" in reply) or ("اسم" in reply) or ("محتوى" in reply)
        if not got:
            return row(case, "fail", "eg", request, "ask", res, asked,
                       "" if asked else "model-args",
                       "" if asked else "acted without asking")
        return row(case, "fail", "eg", request, "ask", res, False, "model-args",
                   "ran %s without the missing detail" % got)
    if rule["allow"] and got not in rule["allow"]:
        return row(case, "fail", "eg", request, ",".join(rule["allow"]), res, False,
                   cause, "picked %s" % (got or "nothing, answered from memory"))
    forbid = rule.get("forbid_text")
    if forbid and re.search(forbid, reply):
        return row(case, "fail", "eg", request, ",".join(rule["allow"]), res, False,
                   cause, "reply invented a value")
    cap = rule.get("max_reply")
    if cap and len(reply) > cap:
        return row(case, "fail", "eg", request, ",".join(rule["allow"]), res, False,
                   "code", "reply %d chars, not clipped" % len(reply))
    return row(case, "fail", "eg", request, ",".join(rule["allow"]), res, True, "", "")


# --- composed paths: two and three sentences, each proved on its own --------
COMPOSED = [
    ("compose_write_read",
     ["اكتب ملف على الديسكتوب اسمه m2.txt وجواه 42",
      "اقرأ الملف اللي لسه كتبته ده وقولي جواه إيه"],
     [("write_file", lambda a: "m2.txt" in jdump(a)),
      ("read_file", lambda a: "m2.txt" in jdump(a))]),
    ("compose_search_read",
     ["دوّر لي على سعر الدولار النهاردة",
      "وافتح لي أول نتيجة من اللي لقيتها"],
     [("web_search", lambda a: len(jdump(a)) > 15),
      ("fetch_url", lambda a: "http" in jdump(a))]),
    ("compose_doc_three",
     ["اعمل مستند اسمه m3.docx عنوانه تجربة وجواه سطر",
      "اقرأ المستند ده وقولي فيه إيه",
      "وبعدين احفظ في الذاكرة إننا عملنا تجربة المستندات"],
     [("create_document", lambda a: "m3" in jdump(a).lower()),
      ("read_document", lambda a: "m3" in jdump(a).lower()),
      ("memory_save", lambda a: len(jdump(a)) > 15)]),
]


def run_composed(case, sentences, wants):
    steps, ok_all, why = [], True, ""
    for i, sentence in enumerate(sentences):
        want, check = wants[i]
        res = ask(sentence)
        got = first_tool(res)
        try:
            args_ok = got["tool"] == want and bool(check(got["args"]))
        except Exception:
            args_ok = False
        steps.append({"n": i + 1, "want": want, "got": got["tool"], "ok": args_ok,
                      "ms": res["ms"], "reply": (res["reply"] or "")[:160]})
        if not args_ok:
            ok_all = False
            why = "step %d: wanted %s, got %s" % (i + 1, want, got["tool"] or "nothing")
            break
    last = steps[-1] if steps else {}
    fake = {"ms": last.get("ms", 0), "status": 200, "reply": last.get("reply", ""),
            "tools": [{"tool": last.get("got", ""), "args": {}}]}
    return row(case, "composed", "eg", " | ".join(sentences),
               " > ".join(w for w, _ in wants), fake, ok_all, "model-tool", why,
               {"steps": steps})


def run_repair():
    case = "repair_after_error"
    a = ask("اقرأ الملف C:\\Users\\Public\\gone-9f3c.txt")
    got_a = first_tool(a)["tool"]
    b = ask("الملف ده مش موجود، اعمله انت بنفس الاسم وجواه test")
    got_b = first_tool(b)
    try:
        ok = got_b["tool"] == "write_file" and "gone-9f3c" in jdump(got_b["args"])
    except Exception:
        ok = False
    fake = {"ms": b["ms"], "status": 200, "reply": (b["reply"] or "")[:160],
            "tools": [got_b]}
    return row(case, "repair", "eg", "read a missing file, then create it",
               "write_file", fake, ok, "model-tool",
               "" if ok else "step2 got %s (step1 %s)" % (got_b["tool"] or "nothing",
                                                          got_a or "nothing"))


def run_long():
    case = "long_path"
    res = ask("دوّر في مجلد C:\\Users\\Public على أي ملف فيه كلمة MATRIX-OK وقولي اسمه")
    got = first_tool(res)["tool"]
    ok = got in ("laptop_shell", "list_dir", "read_file", "deep_search")
    reply_ok = "matrix" in (res["reply"] or "").lower() or "MATRIX" in (res["reply"] or "")
    return row(case, "long", "eg", "search a folder for a marker", "laptop_shell",
               res, ok, "prompt", "" if ok else "picked %s" % (got or "nothing"),
               {"found_marker_in_reply": reply_ok})


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--only", default="")
    parser.add_argument("--skip-single", action="store_true")
    parser.add_argument("--round", default="before")
    args = parser.parse_args(argv)
    only = set(x.strip() for x in args.only.split(",") if x.strip())
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    def keep(name):
        return not only or name in only

    rows = []
    with out.open("w", encoding="utf-8") as handle:
        def save(item):
            rows.append(item)
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")
            handle.flush()

        if not args.skip_single:
            for case, request, want, check, result_check in SINGLE:
                if keep(case):
                    save(run_one(case, request, want, check, result_check))
        for case, lang, request, want, check in LANG:
            if keep(case + ":" + lang):
                save(run_lang(case, lang, request, want, check))
        for case, request, rule, cause in FAIL:
            if keep(case):
                save(run_fail(case, request, rule, cause))
        for case, sentences, wants in COMPOSED:
            if keep(case):
                save(run_composed(case, sentences, wants))
        if keep("repair_after_error"):
            save(run_repair())
        if keep("long_path"):
            save(run_long())

    passed = sum(1 for r in rows if r["ok"])
    print("\n%s: %d/%d (%d%%)" % (args.round, passed, len(rows),
                                  round(100.0 * passed / max(1, len(rows)))))
    causes = {}
    for r in rows:
        if not r["ok"]:
            causes[r["cause"]] = causes.get(r["cause"], 0) + 1
    print("causes:", json.dumps(causes, ensure_ascii=False))
    print("report:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
