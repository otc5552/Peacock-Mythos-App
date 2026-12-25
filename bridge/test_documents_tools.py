#!/usr/bin/env python3
"""Documents/tools/memory/integrations/RAG/proactive tests (2026-12-24).

No model calls except mocked call_gemma, no external network (API and
gh backends faked), loopback HTTP only. State lives in temp dirs.
LibreOffice conversion is checked when soffice is available.
"""
import importlib.util, json, os, shutil, subprocess, sys, tempfile
import threading, time, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="peacock-docs-"))
os.environ["PEACOCK_MEMORY_DIR"] = str(TMP / "memory")
os.environ["PEACOCK_ECO_DIR"] = str(TMP / "eco")
os.environ["PEACOCK_AGENT_DIR"] = str(TMP / "agent")
os.environ["PEACOCK_SCHEDULER_FILE"] = str(TMP / "agent" / "scheduler.json")
os.environ["PEACOCK_PROJECTS_DIR"] = str(TMP / "projects")
# This suite pins the card on a document edit ("set_cell gated"), and owner mode answers
# level C without one. Owner mode's own behaviour is test_owner_mode.py's job.
os.environ["PEACOCK_OWNER_MODE"] = "0"
for k in list(os.environ):
    if k.lower() in ("http_proxy", "https_proxy") or k in (
            "GITHUB_TOKEN", "GH_TOKEN", "GITLAB_TOKEN"):
        del os.environ[k]
os.environ["no_proxy"] = "*"

spec = importlib.util.spec_from_file_location(
    "bridge", os.path.join(os.path.dirname(__file__), "peacock_bridge.py"))
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
b.LOG = TMP / "audit.log"
b.HOME = TMP / "home"; b.HOME.mkdir(parents=True, exist_ok=True)
b._gh_cli_authed = lambda: False

CHECKS = 0
def check(cond, label):
    global CHECKS
    CHECKS += 1
    assert cond, label

def no_model(messages, max_tokens, label):
    raise AssertionError("model must not be called on deterministic path")
b.call_gemma = no_model

# ---------- 1) Document generators: create/read/edit/verify ----------
out = b._agent_run_tool("create_document", {
    "filename": "sales.docx", "title": "تقرير المبيعات",
    "content": "## ملخص\nالمبيعات زادت هذا الشهر.\n- بند أول\n- بند ثانٍ"})
check(out.startswith("FILE:sales.docx") and "verified=true" in out
      and "تقرير المبيعات" in out and "path:" in out,
      f"docx created+verified: {out[:200]}")
docx = b._doc_exports_dir() / "sales.docx"
check(docx.is_file() and docx.stat().st_size > 1000, "docx on disk")
out = b._agent_run_tool("read_document", {"filename": "sales.docx"})
check("المبيعات زادت" in out and "بند أول" in out, "docx read back")
out = b._agent_run_tool("edit_document", {
    "filename": "sales.docx", "mode": "append",
    "content": "فقرة مضافة بعد التعديل"})
check("verified=true" in out
      and "فقرة مضافة" in b.read_document_data(docx)["text"],
      "docx append edit verified")
check(b.permission_classify("edit_document",
      {"filename": "sales.docx", "mode": "append"}) == "B"
      and b.permission_classify("edit_document",
      {"filename": "sales.docx", "mode": "replace"}) == "C"
      and b.permission_classify("read_document",
      {"filename": "sales.docx"}) == "A", "doc permission levels")

out = b._agent_run_tool("create_document", {
    "filename": "data.xlsx",
    "rows": [["الاسم", "العمر"], ["مصطفى", 35], ["سارة", 28]]})
check("verified=true" in out and "rows: 3" in out, "xlsx created")
xlsx = b._doc_exports_dir() / "data.xlsx"
data = b.read_document_data(xlsx)
check(data["rows"][1] == ["مصطفى", "35"], f"xlsx rows {data['rows']}")
out = b._agent_run_tool("edit_document", {
    "filename": "data.xlsx", "mode": "add_row",
    "content": "خالد,40"})
check("خالد" in out, "xlsx add_row")
# set_cell is C: direct tool call without approval is refused by gate
out = b._agent_run_tool("edit_document", {
    "filename": "data.xlsx", "mode": "set_cell", "cell": "B2",
    "value": 36})
check(out.startswith("error: permission"), f"set_cell gated: {out}")
out = b._agent_run_tool("edit_document", {
    "filename": "data.xlsx", "mode": "set_cell", "cell": "B2",
    "value": 36}, approved=True)
check("36" in b.read_document_data(xlsx)["text"], "xlsx set_cell")

out = b._agent_run_tool("create_document", {
    "filename": "plan.pptx",
    "slides": [{"title": "خطة العمل", "bullets": ["هدف أول", "هدف ثانٍ"]},
               {"title": "النتائج", "bullets": ["نتيجة جيدة"]}]})
check("verified=true" in out and "slide_count: 2" in out, "pptx created")
pptx = b._doc_exports_dir() / "plan.pptx"
out = b._agent_run_tool("edit_document", {
    "filename": "plan.pptx", "mode": "add_slide", "title": "شريحة أخيرة",
    "bullets": ["خاتمة"]})
check("slide_count: 3" in out
      and "خاتمة" in b.read_document_data(pptx)["text"], "pptx add_slide")

out = b._agent_run_tool("create_document", {
    "filename": "report.pdf", "title": "تقرير عربي",
    "content": "هذا تقرير باللغة العربية عن Peacock Mythos 4.5 "
               "والمبيعات 2026.\nسطر ثانٍ فيه كلمة الاختبار."})
check("verified=true" in out and "pages: 1" in out, f"pdf created {out[:160]}")
pdf = b._doc_exports_dir() / "report.pdf"
check(pdf.read_bytes()[:4] == b"%PDF", "pdf header")
check("تقرير عربي" in b.read_document_data(pdf)["text"],
      "pdf Arabic text extractable")
out = b._agent_run_tool("edit_document", {
    "filename": "report.pdf", "mode": "append",
    "content": "سطر مضاف إلى PDF"})
check("سطر مضاف" in b.read_document_data(pdf)["text"], "pdf append edit")

# External opener validation when LibreOffice exists here.
soffice = shutil.which("soffice") or shutil.which("libreoffice")
if soffice:
    lo = TMP / "lo"; lo.mkdir()
    for f in (docx, xlsx, pptx):
        proc = subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf",
             "--outdir", str(lo), str(f)],
            capture_output=True, text=True, timeout=120)
        made = lo / (f.stem + ".pdf")
        check(proc.returncode == 0 and made.is_file()
              and made.stat().st_size > 1000,
              f"LibreOffice opens {f.name}: {proc.stderr[-200:]}")
    print("LibreOffice external validation: docx/xlsx/pptx opened")
else:
    print("LibreOffice not available; external validation skipped")

# ---------- 2) Deterministic preroute via agent_chat (no model) ----------
for msg, ext in [
        ("اعمل ملف وورد بعنوان تقرير شهري المحتوى: مبيعات الشهر ممتازة",
         ".docx"),
        ("اعمل ملف اكسل بعنوان بيانات العملاء المحتوى: الاسم,العمر",
         ".xlsx"),
        ("اعمل عرض بوربوينت بعنوان خطة التسويق المحتوى: هدف أول",
         ".pptx"),
        ("اعمل ملف PDF بعنوان ملخص تنفيذي المحتوى: هذا ملخص مهم",
         ".pdf")]:
    code, out = b.agent_chat({"message": msg})
    check(out["status"] == "done" and out.get("deterministic")
          and "FILE:" in out["reply"] and "verified=true" in out["reply"]
          and ext in out["reply"], f"preroute {ext}: {out['reply'][:160]}")
code, out = b.agent_chat({"message": "اقرأ ملف sales.docx"})
check("المبيعات زادت" in out["reply"], "preroute read_document")
code, out = b.agent_chat(
    {"message": "ضيف في ملف sales.docx: سطر من الشات مباشرة"})
check("verified=true" in out["reply"]
      and "سطر من الشات" in b.read_document_data(docx)["text"],
      "preroute edit append")
# Replace needs approval; approving formats deterministically.
code, out = b.agent_chat(
    {"message": "استبدل بند أول بـ بند معدل في ملف sales.docx"})
check(out["status"] == "approval_required"
      and out["approval"]["level"] == "C", "replace asks approval C")
code, out = b.agent_approve(
    {"id": out["approval"]["id"], "approved": True})
check(out["status"] == "done" and "verified=true" in out["reply"]
      and "بند معدل" in b.read_document_data(docx)["text"],
      "approved replace executed+verified, no model")

# ---------- 3) Tool-text leak parser + retry + false claims ----------
check(b._agent_parse('```json\n{"type":"tool","tool":"web_search",'
      '"args":{"query":"ذهب"}}\n```')["tool"] == "web_search",
      "fenced tool parsed")
check(b._agent_parse('تمام هنفذ {"type":"tool","tool":"memory_recall",'
      '"args":{"query":"x"}} دلوقتي')["tool"] == "memory_recall",
      "prose+JSON tool parsed")
check(b._agent_parse('create_document({"filename":"a.docx",'
      '"title":"ت"})')["tool"] == "create_document",
      "tool_name({...}) parsed")
check(b._agent_parse('{"name":"web_search","arguments":'
      '{"query":"q"}}')["tool"] == "web_search",
      "name/arguments parsed")
check(b._agent_parse('{"type":"final","text":"هنفذ '
      '{\\"type\\":\\"tool\\",\\"tool\\":\\"web_search\\",'
      '\\"args\\":{\\"query\\":\\"q\\"}}"}')["tool"] == "web_search",
      "tool embedded in final executed, not leaked")
check(b._agent_parse('web_search({query: ذهب})')["type"] == "retry",
      "broken tool call -> retry")
clean = b.sanitize_final_text(
    'النتيجة كذا\n```json\n{"type":"tool","tool":"laptop_shell",'
    '"args":{"command":"rm x"}}\n```\nlaptop_shell({"command":"rm y"})')
check("laptop_shell" not in clean and "النتيجة" in clean,
      f"sanitize strips tool text: {clean!r}")

replies = ['web_search({query: broken})',
           json.dumps({"type": "final", "text": "تمام بعد التصحيح"},
                      ensure_ascii=False)]
b.call_gemma = lambda m, n, l: {"content": replies.pop(0)}
code, out = b.agent_chat({"message": "اشرح لي حاجة عامة"})
check(out["reply"] == "تمام بعد التصحيح", "leak retry recovers")
replies = [json.dumps({"type": "tool", "tool": "bogus_tool",
                       "args": {}}),
           json.dumps({"type": "final", "text": "رد نظيف"},
                      ensure_ascii=False)]
code, out = b.agent_chat({"message": "اشرح حاجة تانية"})
check(out["reply"] == "رد نظيف", "unknown tool retry, no approval card")
replies = [json.dumps({"type": "final",
                       "text": "عملت ملف report.docx بنجاح"},
                      ensure_ascii=False),
           json.dumps({"type": "final",
                       "text": "آسف، ما اتعملش ملف فعليًا"},
                      ensure_ascii=False)]
code, out = b.agent_chat({"message": "قول أي حاجة"})
check("ما اتعملش" in out["reply"], "false file claim corrected")
b.call_gemma = no_model

# ---------- 4) Chat memory: explicit, implicit, recall, secret ----------
code, out = b.agent_chat({"message": "كلمة الاختبار هي طاووس-42"})
check("حفظتها" in out["reply"], "test word saved")
code, out = b.agent_chat({"message": "ايه كلمة الاختبار؟"})
check("طاووس-42" in out["reply"], f"test word recalled: {out['reply']}")
check(b._memory_by_key("chat.test_word") is not None,
      "test word persisted on disk")
code, out = b.agent_chat({"message": "انت مين؟"})
check("Peacock Mythos 4.5" in out["reply"]
      and "مصطفى أحمد فرغلي" in out["reply"], "identity deterministic")
b.call_gemma = lambda m, n, l: {
    "content": json.dumps({"type": "final", "text": "تمام، ذوقك حلو"},
                          ensure_ascii=False)}
code, out = b.agent_chat({"message": "أنا بحب القهوة التركي"})
check(out["reply"] == "تمام، ذوقك حلو", "implicit statement chats on")
b.call_gemma = no_model
code, out = b.agent_chat({"message": "فاكر ايه عن القهوة؟"})
check("القهوة التركي" in out["reply"], f"implicit recalled: {out['reply']}")
code, out = b.agent_chat({"message": "احفظ إن مشروعي اسمه حصّة"})
check("حفظتها" in out["reply"], "explicit save")
code, out = b.agent_chat(
    {"message": "احفظ إن الباسورد هو example-value"})
check("مش هحفظ أسرار" in out["reply"]
      and not any("example-value" in m["text"] for m in b.memory_all()),
      "secret never stored")

# /v1 deterministic + implicit capture over loopback HTTP.
server = ThreadingHTTPServer(("127.0.0.1", 0), b.H)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"
def http(method, path, body=None):
    req = urllib.request.Request(
        base + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read().decode()
            return r.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
try:
    code, raw = http("POST", "/v1/chat/completions", {
        "model": "peacock-mythos-4.4",
        "messages": [{"role": "user", "content": "ايه كلمة الاختبار؟"}]})
    check(code == 200 and "طاووس-42" in raw,
          f"/v1 recall without upstream: {raw[:160]}")
    code, raw = http("POST", "/v1/chat/completions", {
        "model": "peacock-mythos-4.4", "stream": True,
        "messages": [{"role": "user", "content": "اسمك ايه؟"}]})
    check("Peacock Mythos 4.5" in raw and "[DONE]" in raw,
          "/v1 identity streaming")
finally:
    server.shutdown()

# ---------- 5) Gmail metadata / Calendar upcoming / GitHub gh ----------
b._google_token = lambda: "fake-token-for-test"
def fake_api(url, method="GET", payload=None, headers=None, timeout=25):
    assert "fake-token" in str(headers), "auth header sent"
    if "/messages?" in url:
        return 200, {"messages": [{"id": "m1"}, {"id": "m2"}]}
    if "/messages/m1" in url:
        return 200, {"snippet": "مقتطف الرسالة الأولى", "payload": {
            "headers": [{"name": "Subject", "value": "فاتورة الكهرباء"},
                        {"name": "From", "value": "WE <we@example.com>"},
                        {"name": "Date", "value": "Thu, 24 Dec 2026"}]}}
    if "/messages/m2" in url:
        return 200, {"snippet": "second snippet", "payload": {
            "headers": [{"name": "Subject", "value": "Hello"},
                        {"name": "From", "value": "a@example.com"},
                        {"name": "Date", "value": "Wed, 23 Dec 2026"}]}}
    if "/events?" in url:
        assert "timeMin=" in url and "orderBy=startTime" in url, url
        now = datetime.now(timezone.utc)
        def ev(name, hours):
            start = now + timedelta(hours=hours)
            return {"summary": name,
                    "start": {"dateTime": start.isoformat()},
                    "end": {"dateTime": (start + timedelta(hours=1))
                            .isoformat()}}
        return 200, {"items": [ev("اجتماع بعيد", 72), ev("حدث ماضي", -5),
                               ev("اجتماع قريب", 2)]}
    raise AssertionError(url)
b._api_json = fake_api
code, out = b.integration_action({
    "integration": "gmail", "action": "list_messages", "args": {}})
msgs = out["data"]["messages"]
check(code == 200 and msgs[0]["subject"] == "فاتورة الكهرباء"
      and msgs[0]["from"].startswith("WE") and msgs[0]["date"]
      and msgs[0]["snippet"], f"gmail metadata: {msgs}")
code, out = b.agent_chat({"message": "اعرض آخر ايميلات جيميل"})
check("فاتورة الكهرباء" in out["reply"] and "مقتطف" in out["reply"],
      "gmail preroute formatted")
code, out = b.integration_action({
    "integration": "calendar", "action": "list_events", "args": {}})
events = out["data"]["events"]
check([e["summary"] for e in events] == ["اجتماع قريب", "اجتماع بعيد"]
      and out["data"]["upcoming_only"],
      f"calendar upcoming sorted, past excluded: {events}")
code, out = b.agent_chat({"message": "اعرض مواعيدي القادمة في التقويم"})
check("اجتماع قريب" in out["reply"] and "حدث ماضي" not in out["reply"],
      "calendar preroute upcoming only")

# GitHub: no login -> account setup_required; gh login -> private read.
code, out = b.integration_action({
    "integration": "github", "action": "account", "args": {}})
check(code == 409 and out["status"] == "setup_required"
      and out["connected"] is False, f"github account honest: {out}")
st = b.integration_status("github")
check(st["account_status"] == "setup_required"
      and st["auth_method"] == "none"
      and st["status"] == "ready_readonly", "github status honest")
gh_calls = []
def fake_gh(method, path, payload=None):
    gh_calls.append((method, path, payload))
    if path == "user":
        return 200, {"login": "otc5552", "name": "Mostafa",
                     "public_repos": 10, "total_private_repos": 3}
    if path.startswith("user/repos"):
        return 200, [{"name": "secret-repo",
                      "full_name": "otc5552/secret-repo",
                      "private": True, "html_url": "https://x",
                      "updated_at": "2026-12-24"}]
    if method == "POST":
        return 201, {"html_url": "https://github.com/x/issues/1",
                     "number": 1}
    raise AssertionError(path)
b._GH_BACKEND = fake_gh
b._gh_cli_authed = lambda: True
code, out = b.integration_action({
    "integration": "github", "action": "account", "args": {}})
check(code == 200 and out["data"]["login"] == "otc5552"
      and out["auth_method"] == "gh_cli", "github account via gh")
code, out = b.agent_chat({"message": "اعرض مستودعاتي على جيت هب"})
check("secret-repo" in out["reply"] and "خاص" in out["reply"],
      "github my_repos private via gh")
code, out = b.integration_action({
    "integration": "github", "action": "create_issue",
    "args": {"repo": "peacock", "title": "t", "body": "b"}})
check(code == 403 and out["status"] == "approval_required"
      and not any(c[0] == "POST" for c in gh_calls),
      "github write gated C before gh")
code, out = b.integration_action({
    "integration": "github", "action": "create_issue", "approved": True,
    "args": {"repo": "peacock", "title": "t", "body": "b"}})
# Policy changed on Dec 24: writing to a repo as him is an outbound message,
# so a payload flag no longer authorises it - only a human card in the app.
check(code == 403 and out["status"] == "approval_required"
      and not any(c[0] == "POST" for c in gh_calls),
      "github write refused without a human card")
check(b.integration_status("github")["auth_method"] == "gh_cli",
      "github status gh_cli")
b._GH_BACKEND = None
b._gh_cli_authed = lambda: False

# ---------- 6) Speed: slim prompt + search cache ----------
full = b._AGENT_SYSTEM
slim = b._agent_system_for("اعمل ملف وورد")
check(len(slim) < len(full) and "create_document" in slim
      and "laptop_shell" not in slim, "slim files prompt")
check(b.classify_intent("اعرض ايميلات جيميل") == "integrations"
      and b.classify_intent("ابحث عن الذهب") == "search", "intent classify")
calls = {"n": 0}
def fake_search(q):
    calls["n"] += 1
    return [{"title": "t", "url": "https://example.com", "snippet": "s"}]
b._SEARCH_BACKEND = fake_search
b.web_search_results("سعر الذهب"); b.web_search_results("سعر الذهب")
check(calls["n"] == 1, "web search cached")
b._SEARCH_BACKEND = None

# ---------- 7) Tool RAG retrieval ----------
chunks = b.load_rag()
tool_chunks = [c for c in chunks if str(c.get("id", "")).startswith("tool-")]
check(len(tool_chunks) >= 18, f"tool rag chunks loaded {len(tool_chunks)}")
for query, want in [
        ("اعمل ملف وورد docx", "tool-create-document"),
        ("اعرض ايميلات جيميل", "tool-gmail"),
        ("الأحداث القادمة في التقويم", "tool-calendar"),
        ("حساب جيت هب مستودعات خاصة", "tool-github"),
        ("حذف نهائي موافقة مستوى", "tool-approval-levels")]:
    hits = b.rag_search(query, k=3)
    check(hits and hits[0][1]["id"] == want,
          f"rag top for {query!r}: {[h[1]['id'] for h in hits]}")

# ---------- 8) Proactive defaults: seeded once, quiet, disable-able --
defaults = b.ensure_default_proactive_rules()
check({r["default_key"] for r in defaults} ==
      {"daily_digest", "daily_task_followup"}, "defaults seeded")
check(all(r["enabled"] and r["next_run"] > time.time() + 3600
          for r in defaults), "defaults quiet (future first run)")
fired = b.proactive_tick()["fired"]
check(not any(f["rule_id"] in {r["id"] for r in defaults}
              for f in fired), "defaults do not fire immediately")
again = b.ensure_default_proactive_rules()
check(len(again) == 2, "defaults seeded once only")
digest = next(r for r in defaults if r["default_key"] == "daily_digest")
code, out = b.proactive_rule_set_enabled(digest["id"], False)
check(code == 200 and out["rule"]["enabled"] is False,
      "default disable-able")
code, out = b.proactive_rule_delete(digest["id"])
b.ensure_default_proactive_rules()
check(not any(r.get("default_key") == "daily_digest"
              for r in b.proactive_rules_list()),
      "deleted default not reseeded")
status = b.proactive_status()
check("daily_task_followup" in status["defaults"], "proactive status")

code, out = b.agent_chat(
    {"message": "احفظ ملف وورد بعنوان محفوظ المحتوى: نص الملف المحفوظ"})
check("FILE:" in out["reply"] and ".docx" in out["reply"],
      f"save-file is a file, not a memory: {out}")
code, out = b.agent_chat({"message": "افتكر ايه عن القهوة"})
check("القهوة التركي" in out["reply"],
      "recall without question mark is not saved as fact")

print(f"ALL DOCUMENTS/TOOLS TESTS PASSED ({CHECKS} checks)")
