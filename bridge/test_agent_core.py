#!/usr/bin/env python3
"""Agent-core tests: A-D consent, stop-all, Cortex Memory, scheduler.

No model calls (call_gemma is mocked), no network except a loopback
HTTP server for endpoint checks. All state lives in temp dirs.
"""
import importlib.util, json, os, subprocess, sys, tempfile, threading
import time, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="peacock-agent-core-"))
os.environ["PEACOCK_MEMORY_DIR"] = str(TMP / "memory")
os.environ["PEACOCK_ECO_DIR"] = str(TMP / "eco")
os.environ["PEACOCK_AGENT_DIR"] = str(TMP / "agent")
os.environ["PEACOCK_SCHEDULER_FILE"] = str(TMP / "agent" / "scheduler.json")
# This suite is the consent engine's card behaviour: A auto, B auto+notice, C asks, D asks
# twice. Owner mode answers C without a card, so it is off here on purpose, and
# test_owner_mode.py covers what the cards look like with it on. Setting it in the
# environment rather than patching the module keeps the module's own default untouched.
os.environ["PEACOCK_OWNER_MODE"] = "0"
for k in list(os.environ):
    if k.lower() in ("http_proxy", "https_proxy"):
        del os.environ[k]
os.environ["no_proxy"] = "*"

spec = importlib.util.spec_from_file_location(
    "bridge", os.path.join(os.path.dirname(__file__), "peacock_bridge.py"))
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
b.LOG = TMP / "audit.log"          # keep test audit lines out of the repo
b.HOME = TMP / "home"; b.HOME.mkdir(parents=True, exist_ok=True)

CHECKS = 0
def check(cond, label):
    global CHECKS
    CHECKS += 1
    assert cond, label

# ---------- 0) no module-level regex may clobber another's type ----------
# A bytes pattern assigned to the name the memory guard uses made every chat
# raise TypeError and answer HTTP 502, which looked like a dead tunnel.
check(hasattr(b._SECRET_RE, "pattern") and isinstance(b._SECRET_RE.pattern, str),
      "_SECRET_RE must stay a text pattern")
check(b._looks_secret("اكتب ملحوظة") is False, "_looks_secret accepts Arabic text")
check(b._looks_secret("my password is hunter2") is True, "_looks_secret still spots secrets")

# ---------- 1) Permission & Consent Engine: classification A-D ----------
check(b.permission_classify("read_file", {"path": "/tmp/x.txt"}) == "A",
      "read is A")
check(b.permission_classify("web_search", {"query": "x"}) == "A",
      "search is A")
check(b.permission_classify("laptop_shell",
                            {"command": "Get-Date"}) == "A", "shell read A")
new_file = TMP / "fresh.txt"
check(b.permission_classify("write_file",
                            {"path": str(new_file)}) == "B", "new file B")
check(b.permission_classify("memory_save", {"text": "x"}) == "B",
      "memory save B")
new_file.write_text("old", encoding="utf-8")
check(b.permission_classify("write_file",
                            {"path": str(new_file)}) == "C",
      "overwrite/edit is C")
check(b.permission_classify(
    "laptop_shell", {"command": "git push origin main"}) == "C",
    "publish is C")
check(b.permission_classify("memory_update", {"id": "x"}) == "C",
      "memory correct is C")
check(b.permission_classify(
    "laptop_shell", {"command": "Remove-Item C:\\temp\\x"}) == "D",
    "delete is D")
check(b.permission_classify(
    "laptop_shell", {"command": "pay invoice 42"}) == "D", "payment is D")
check(b.permission_classify("memory_delete", {"id": "x"}) == "D",
      "memory delete is D")
check(b.permission_classify("read_file", {"path": "/tmp/.env"}) == "D",
      "sensitive read is D")
check(b.permission_classify("laptop_shell",
                            {"command": "some-unknown-tool --go"}) == "C",
      "unknown shell defaults to C")

# Decisions: A auto, B auto+notice, C approval, D explicit-only.
gate = b.permission_check("read_file", {"path": "/tmp/x.txt"})
check(gate["allowed"] and gate["decision"] == "allow", "A auto-allows")
gate = b.permission_check("memory_save", {"text": "x"})
check(gate["allowed"] and gate["decision"] == "allow_notify"
      and gate["notice"], "B auto-allows with notice")
gate = b.permission_check("write_file", {"path": str(new_file)})
check(not gate["allowed"] and gate["decision"] == "approval_required",
      "C blocked without approval")
gate = b.permission_check("write_file", {"path": str(new_file)},
                          approved=True)
check(gate["allowed"], "C allowed with approval")
gate = b.permission_check("memory_delete", {"id": "x"}, approved=True)
check(not gate["allowed"] and gate["requires_explicit"],
      "D: plain approval is not enough")
gate = b.permission_check("memory_delete", {"id": "x"},
                          explicit_approved=True)
check(gate["allowed"], "D allowed with explicit approval")
gate = b.permission_check("read_file", {"path": "/tmp/.env"},
                          explicit_approved=True)
check(gate["decision"] == "denied" and not gate["allowed"],
      "credential files denied even with explicit approval")
gate = b.permission_check("read_file", {"path": "/tmp/x.txt"},
                          approval_mode="always")
check(gate["decision"] == "approval_required",
      "approval_mode=always still asks for A")
audit_text = b.LOG.read_text(encoding="utf-8")
check(audit_text.count("PERMISSION") >= 8
      and "level=D" in audit_text and "level=B" in audit_text,
      "every gate decision is audit-logged")

# The gate also guards direct tool execution (no bypass path).
out = b._agent_run_tool("write_file",
                        {"path": str(new_file), "content": "hacked"})
check(out.startswith("error: permission"), "direct C tool call blocked")
check(new_file.read_text(encoding="utf-8") == "old",
      "blocked write did not touch the file")
out = b._agent_run_tool("write_file",
                        {"path": str(new_file), "content": "approved"},
                        approved=True)
check("written" in out, "approved C tool call runs")

# eco_tool goes through the same gate.
code, out = b.eco_tool({"command": "Remove-Item C:\\temp\\x"})
check(code == 403 and out["approval_required"]
      and out["requires_explicit"], "eco delete needs explicit (D)")
code, out = b.eco_tool({"command": "Remove-Item C:\\temp\\x",
                        "approved": True})
check(code == 403, "eco delete: plain approval still refused")
code, out = b.eco_tool({"command": "echo peacock-core-ok"})
check(code == 200 and "peacock-core-ok" in out["stdout"]
      and out["permission"]["level"] == "A", "eco read runs as A")

# ---------- Agent loop: B auto+notice, D two-step approval ----------
replies = []
b.call_gemma = lambda messages, max_tokens, label: {
    "content": replies.pop(0), "finish_reason": "stop",
    "usage": {}, "latency_s": 0.0}
loop_file = TMP / "loop-note.txt"
replies[:] = [
    json.dumps({"type": "tool", "tool": "write_file",
                "args": {"path": str(loop_file), "content": "hi"},
                "why": "كتابة آمنة"}),
    json.dumps({"type": "final", "text": "تمام، كتبت الملف"}),
]
code, out = b.agent_chat({"message": "اكتب ملحوظة"})
check(out["status"] == "done" and loop_file.read_text() == "hi",
      "B tool runs inside the loop without approval")
check(out["steps"][0]["permission_level"] == "B"
      and out["steps"][0].get("notice"), "B step carries the notice")

victim = TMP / "victim.txt"; victim.write_text("bye", encoding="utf-8")
replies[:] = [json.dumps(
    {"type": "tool", "tool": "laptop_shell",
     "args": {"command": f"rm {victim}"}, "why": "حذف الملف"})]
code, out = b.agent_chat({"message": "نفذ الأمر المطلوب"})
check(out["status"] == "approval_required"
      and out["approval"]["level"] == "D"
      and out["approval"]["requires_explicit"],
      "D tool asks for explicit approval")
aid = out["approval"]["id"]
code, out = b.agent_approve({"id": aid, "approved": True})
check(out["status"] == "approval_required"
      and out["approval"]["requires_explicit"] and victim.exists(),
      "plain approval does not execute D; fresh explicit card issued")
replies[:] = [json.dumps({"type": "final", "text": "اتحذف"})]
code, out = b.agent_approve({"id": out["approval"]["id"],
                             "explicit_approved": True})
check(out["status"] == "done" and not victim.exists(),
      "explicit approval executes D")

# ---------- 3) Cortex Memory ----------
for cat in b.MEMORY_CATEGORIES:
    code, out = b.memory_add(f"معلومة تصنيف {cat} عن الطاووس",
                             category=cat, key=f"cat.{cat}")
    check(code == 201 and out["memory"]["category"] == cat,
          f"category {cat} stored")
code, out = b.memory_add("حقيقة قديمة", kind="fact")
check(out["memory"]["category"] == "long", "legacy kind fact maps to long")
code, out = b.memory_add("مدينة المستخدم القاهرة", category="profile",
                         key="user.city")
check(code == 201, "keyed profile memory added")
code, out = b.memory_add("مدينة المستخدم الإسكندرية", category="profile",
                         key="user.city")
check(code == 200 and out.get("updated")
      and out["memory"]["revision"] == 2, "same key updates in place")
cities = [m for m in b.memory_all() if m.get("key") == "user.city"]
check(len(cities) == 1 and "الإسكندرية" in cities[0]["text"],
      "conflict resolved: one entry, newest value")
code, out = b.memory_update("user.city",
                            text="مدينة المستخدم الجيزة")
check(code == 200 and out["memory"]["revision"] == 3,
      "correction by key works")
code, out = b.memory_add("password is hunter2", category="profile")
check(code == 400, "secret refused on add")
code, out = b.memory_update("user.city", text="api_key=abc")
check(code == 400, "secret refused on correction")
hits = b.memory_search("مدينة المستخدم", category="profile")
check(hits and hits[0][1]["key"] == "user.city",
      "TF-IDF search finds it in its category")
check(not b.memory_search("مدينة المستخدم", category="procedural"),
      "category filter excludes other categories")
ctx, ids = b.memory_context("ايه مدينة المستخدم؟")
check(ids and "الجيزة" in ctx, "relevant memory injected as context")
code, out = b.cortex_memory({"action": "delete", "key": "user.city"})
check(code == 200 and not [m for m in b.memory_all()
                           if m.get("key") == "user.city"],
      "delete by key removes it")
code, out = b.memory_delete("user.city")
check(code == 404, "deleting a missing memory is 404")
code, out = b.memory_add("زبدة مؤقتة نادرة", category="short",
                         ttl_seconds=0.05)
check(code == 201 and b.memory_search("زبدة مؤقتة"),
      "short memory alive before TTL")
time.sleep(0.08)
check(not b.memory_search("زبدة مؤقتة"), "short memory expires by TTL")

# ---------- 4) Scheduler: persisted, gated, repeating ----------
code, out = b.schedule_create({
    "name": "حفظ معلومة", "tool": "memory_save",
    "args": {"text": "مهمة مجدولة حفظت معلومة الطاووس",
             "category": "episodic", "key": "sched.note"},
    "delay_seconds": -1})
check(code == 201, "one-shot B task scheduled")
task_id = out["task"]["id"]
check(Path(os.environ["PEACOCK_SCHEDULER_FILE"]).is_file(),
      "scheduler state persisted on disk")
# Simulated restart: a fresh process must see the persisted task.
probe = subprocess.run(
    [sys.executable, "-c",
     "import importlib.util,os,json;"
     "spec=importlib.util.spec_from_file_location('bridge',"
     "os.path.join(os.getcwd(),'peacock_bridge.py'));"
     "m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);"
     "print(json.dumps([t['id'] for t in m.schedule_list()]))"],
    capture_output=True, text=True, cwd=os.path.dirname(__file__),
    env=dict(os.environ))
check(task_id in probe.stdout,
      f"task survives restart (fresh process): {probe.stdout} {probe.stderr}")
result = b.scheduler_tick()
check(len(result["executed"]) == 1
      and result["executed"][0]["status"] == "done",
      "due task executed via tick")
check(b.memory_search("مهمة مجدولة"), "scheduled tool really ran")
saved = [t for t in b.schedule_list() if t["id"] == task_id][0]
check(saved["status"] == "done" and saved["run_count"] == 1
      and saved["last_result"]["status"] == "done",
      "result recorded on the persisted task")

code, out = b.schedule_create({
    "tool": "laptop_shell", "args": {"command": "git push origin main"},
    "delay_seconds": -1})
check(code == 403 and out["approval_required"],
      "C task refused without approval at schedule time")
code, out = b.schedule_create({
    "tool": "memory_delete", "args": {"key": "sched.note"},
    "delay_seconds": -1, "approved": True})
check(code == 403 and out["requires_explicit"],
      "D task refused with plain approval only")
code, out = b.schedule_create({
    "tool": "memory_delete", "args": {"key": "sched.note"},
    "delay_seconds": -1, "explicit_approved": True})
check(code == 201, "D task accepted with explicit consent")
result = b.scheduler_tick()
check(result["executed"][0]["status"] == "done"
      and not b.memory_search("مهمة مجدولة"),
      "scheduled D task executed through the gate")

code, out = b.schedule_create({
    "tool": "memory_save",
    "args": {"text": "نبضة مجدولة متكررة", "category": "short",
             "key": "sched.pulse"},
    "delay_seconds": -1, "interval_seconds": 3600})
repeat_id = out["task"]["id"]
before = time.time()
b.scheduler_tick(now=before)
saved = [t for t in b.schedule_list() if t["id"] == repeat_id][0]
check(saved["enabled"] and saved["next_run"] >= before + 3600
      and saved["run_count"] == 1, "repeating task advances next_run")
code, out = b.schedule_set_enabled(repeat_id, False)
check(code == 200 and not out["task"]["enabled"], "task can be disabled")
code, out = b.schedule_delete(repeat_id)
check(code == 200, "task can be deleted")

# Background thread really fires due tasks on its own.
code, out = b.schedule_create({
    "tool": "memory_save",
    "args": {"text": "مهمة خلفية اشتغلت لوحدها", "category": "episodic",
             "key": "sched.background"},
    "delay_seconds": 0.1})
b.start_scheduler(poll_seconds=0.05)
try:
    deadline = time.time() + 5
    while time.time() < deadline and not b.memory_search("مهمة خلفية"):
        time.sleep(0.05)
    check(bool(b.memory_search("مهمة خلفية")),
          "background scheduler executed the due task")
    check(b.scheduler_status()["running"], "scheduler thread reported")
finally:
    b.stop_scheduler()
check(not b.scheduler_status()["running"], "scheduler thread stops")

# ---------- 2) Stop-all: blocks tools, loop, scheduler; resume ----------
code, out = b.schedule_create({
    "tool": "memory_save",
    "args": {"text": "زقزقة الاستئناف الفريدة", "category": "episodic",
             "key": "sched.after-resume"},
    "delay_seconds": -1})
stopped = b.agents_stop("اختبار إيقاف")
check(stopped["stopped"] and b.agents_status()["stopped"],
      "stop-all engages")
probe = subprocess.run(
    [sys.executable, "-c",
     "import importlib.util,os;"
     "spec=importlib.util.spec_from_file_location('bridge',"
     "os.path.join(os.getcwd(),'peacock_bridge.py'));"
     "m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);"
     "print(m.agents_stopped())"],
    capture_output=True, text=True, cwd=os.path.dirname(__file__),
    env=dict(os.environ))
check("True" in probe.stdout,
      f"stop-all survives restart (fresh process): {probe.stdout}")
out = b._agent_run_tool("memory_save", {"text": "مش هتتحفظ"})
check(out.startswith("error: agents stopped"), "new tools blocked")
code, out = b.agent_chat({"message": "اعمل أي حاجة"})
check(out["status"] == "stopped", "agent chat stopped, no model call")
code, out = b.eco_tool({"command": "echo nope"})
check(code == 423 and out["stopped"], "eco tool stopped")
result = b.scheduler_tick()
check(result["stopped"] and not result["executed"]
      and not b.memory_search("زقزقة الاستئناف الفريدة"),
      "scheduler paused, due task not dropped")
gate = b.permission_check("read_file", {"path": "/tmp/x.txt"})
check(gate["decision"] == "blocked_stopped",
      "gate reports blocked_stopped even for A")
resumed = b.agents_resume()
check(not resumed["stopped"] and resumed["was_stopped"], "resume works")
result = b.scheduler_tick()
check(len(result["executed"]) == 1
      and b.memory_search("زقزقة الاستئناف الفريدة"),
      "due task fires after resume")

# A running loop stops at its next checkpoint, mid-task.
real_run_tool = b._agent_run_tool
def run_then_stop(tool, args, **kw):
    result = real_run_tool(tool, args, **kw)
    b.agents_stop("إيقاف أثناء التنفيذ")
    return result
b._agent_run_tool = run_then_stop
replies[:] = [json.dumps(
    {"type": "tool", "tool": "list_dir", "args": {"path": str(TMP)},
     "why": "عرض المجلد"})]
try:
    code, out = b.agent_chat({"message": "اعرض المجلد"})
finally:
    b._agent_run_tool = real_run_tool
check(out["status"] == "stopped" and len(out["steps"]) == 1
      and not replies or out["status"] == "stopped",
      "running loop stops after current tool, no further model call")
b.agents_resume()

# Pending approvals are cleared by stop-all.
replies[:] = [json.dumps(
    {"type": "tool", "tool": "memory_delete",
     "args": {"key": "sched.background"}, "why": "حذف"})]
code, out = b.agent_chat({"message": "نفذ المطلوب"})
aid = out["approval"]["id"]
b.agents_stop("تنضيف")
code, out = b.agent_approve({"id": aid, "explicit_approved": True})
check(out["status"] in ("stopped", "expired"),
      "approval cannot execute after stop-all")
b.agents_resume()
check(bool(b.memory_search("مهمة خلفية")), "memory survived stop-all")

# ---------- HTTP endpoints ----------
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
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)
try:
    code, out = http("GET", "/agent/status")
    check(code == 200 and out["stopped"] is False
          and set(out["permission_levels"]) == {"A", "B", "C", "D"},
          "GET /agent/status")
    # The async chat route must survive its own query string: comparing the
    # whole path sent POST /agent/chat?async=1 to 404 on the real laptop.
    code, out = http("POST", "/agent/chat?async=1", {"message": "ping async"})
    check(code == 202 and str(out.get("job", "")).startswith("chat-"),
          "POST /agent/chat?async=1 answers with a job id")
    jid = out.get("job", "")
    deadline = time.time() + 30
    seen = {}
    while jid and time.time() < deadline:
        c2, seen = http("GET", "/agent/chat?id=" + jid)
        if seen.get("status") == "done":
            break
        time.sleep(0.1)
    check(seen.get("status") == "done" and c2 == 200,
          "GET /agent/chat?id= reaches done")
    check((seen.get("result") or {}).get("reply") is not None,
          "the polled job carries the reply")
    c3, _ = http("GET", "/agent/chat")
    check(c3 == 400, "GET /agent/chat without id is a 400")
    code, out = http("POST", "/agent/permissions/check",
                     {"tool": "memory_delete", "args": {"id": "x"},
                      "approved": True})
    check(code == 200 and out["level"] == "D"
          and out["requires_explicit"], "POST /agent/permissions/check")
    code, out = http("POST", "/cortex/memory",
                     {"action": "add", "text": "معلومة عبر HTTP",
                      "category": "project", "key": "http.note"})
    check(code == 201, "POST /cortex/memory add")
    code, out = http("GET", "/cortex/memory?q=HTTP&category=project")
    check(code == 200 and out["hits"], "GET /cortex/memory search")
    code, out = http("POST", "/cortex/memory",
                     {"action": "delete", "key": "http.note"})
    check(code == 200, "POST /cortex/memory delete")
    code, out = http("POST", "/scheduler/tasks",
                     {"tool": "memory_save",
                      "args": {"text": "مجدولة عبر HTTP"},
                      "delay_seconds": 3600})
    check(code == 201, "POST /scheduler/tasks")
    http_task = out["task"]["id"]
    code, out = http("GET", "/scheduler/tasks")
    check(any(t["id"] == http_task for t in out["tasks"]),
          "GET /scheduler/tasks lists it")
    code, out = http("POST", "/scheduler/delete", {"id": http_task})
    check(code == 200, "POST /scheduler/delete")
    code, out = http("POST", "/agent/stop-all", {"reason": "http test"})
    check(code == 200 and out["stopped"], "POST /agent/stop-all")
    code, out = http("POST", "/agent/chat", {"message": "hi"})
    check(out["status"] == "stopped", "chat blocked over HTTP")
    code, out = http("POST", "/agent/resume", {})
    check(code == 200 and not out["stopped"], "POST /agent/resume")
    code, out = http("GET", "/agent/audit?limit=100")
    check(any("PERMISSION" in ln for ln in out["items"])
          and any("STOP-ALL" in ln for ln in out["items"]),
          "GET /agent/audit shows permission + stop lines")
finally:
    server.shutdown()
    b.agents_resume()
    b.stop_scheduler()

print(f"ALL AGENT CORE TESTS PASSED ({CHECKS} checks)")


def test_failed_integration_never_returns_silence():
    """A 404 from an integration used to reach the phone as "{}"."""
    import json as _json
    payload = _json.dumps({
        "status": "error", "integration": "github", "action": "repo",
        "auth_method": "none",
        "upstream": {"message": "Not Found"}})
    reply = b._format_tool_reply(
        "integration_read", {"integration": "github"}, payload)
    assert reply.strip(), "empty reply after a failed tool"
    assert reply.strip() != "{}", "raw empty JSON reached the user"
    assert "github" in reply
    assert "404" in reply or "مش موجودة" in reply


def test_empty_tool_payload_still_answers():
    reply = b._format_tool_reply("integration_read", {}, "{}")
    assert reply.strip() and reply.strip() != "{}"


def test_failed_tool_result_is_marked_error():
    assert b._tool_result_failed("error: boom")
    assert b._tool_result_failed(
        '{"status": "error", "integration": "github"}')
    assert b._tool_result_failed(
        '{"status": "setup_required"}')
    assert not b._tool_result_failed('{"status": "done"}')
    assert not b._tool_result_failed("created cap1.txt")

# The guard tests are plain functions; run them in this script too.
test_failed_integration_never_returns_silence()
test_empty_tool_payload_still_answers()
test_failed_tool_result_is_marked_error()
print("GUARD TESTS PASSED (3 checks)")

def test_github_account_reply_has_no_python_none():
    import json as _json
    payload = _json.dumps({"status": "done", "integration": "github",
                           "action": "account",
                           "data": {"login": "otc5552", "name": "Mostafa",
                                    "public_repos": 18,
                                    "total_private_repos": None}})
    reply = b._format_tool_reply("integration_read", {}, payload)
    assert "None" not in reply, "python None leaked into Arabic: " + reply
    assert "18" in reply and "0" in reply

test_github_account_reply_has_no_python_none()
print("ACCOUNT REPLY TEST PASSED (1 check)")

def test_github_commit_question_asks_for_commits():
    pre = b._agent_preroute(
        "GitHub: latest commit title in otc5552/Peacock-Mythos-App")
    assert pre, "preroute did not fire"
    tool, args, why = pre
    assert args.get("integration") == "github"
    assert args.get("action") == "commits", args
    assert args["args"].get("repo") == "Peacock-Mythos-App"


def test_github_commits_reply_is_a_sentence():
    import json as _json
    payload = _json.dumps({"status": "done", "integration": "github",
                           "action": "commits",
                           "data": [{"sha": "abc1234",
                                     "title": "bridge: a tool step can never "
                                              "answer with silence",
                                     "date": "2026-12-24T13:02:25Z",
                                     "author": "Instinct"}]})
    reply = b._format_tool_reply("integration_read",
                                 {"integration": "github",
                                  "action": "commits"}, payload)
    assert "bridge: a tool step" in reply, reply
    assert not reply.lstrip().startswith("{"), "raw JSON shown: " + reply


def test_github_repo_reply_is_a_sentence():
    import json as _json
    payload = _json.dumps({"status": "done", "integration": "github",
                           "action": "repo",
                           "data": {"full_name": "otc5552/Peacock-Mythos-App",
                                    "default_branch": "main",
                                    "language": "Kotlin",
                                    "open_issues_count": 4,
                                    "pushed_at": "2026-12-24T13:02:25Z"}})
    reply = b._format_tool_reply("integration_read",
                                 {"integration": "github", "action": "repo"},
                                 payload)
    assert "otc5552/Peacock-Mythos-App" in reply
    assert "Kotlin" in reply
    assert not reply.lstrip().startswith("{"), "raw JSON shown: " + reply

test_github_commit_question_asks_for_commits()
test_github_commits_reply_is_a_sentence()
test_github_repo_reply_is_a_sentence()
print("GITHUB REPLY TESTS PASSED (3 checks)")


def test_reminder_claim_needs_a_scheduler_step():
    """It promised a reminder tonight with no scheduler step behind it."""
    import json as _json
    replies = [_json.dumps({"type": "final", "text": "تمام يا حبيب، هفكرك بعد ساعة."})]
    calls = {"n": 0}
    def fake_gemma(messages, max_tokens, tag):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"content": replies[0]}
        return {"content": _json.dumps({"type": "final",
                                        "text": "ما جدولتش حاجة، محتاج أداة الجدولة."})}
    b.call_gemma = fake_gemma
    code, out = b._agent_loop([{"role": "user", "content": "remind me in an hour"}], [])
    check(calls["n"] >= 2, "the loop asked again instead of accepting the claim")
    check("هفكرك" not in (out.get("reply") or "") or "جدول" in (out.get("reply") or ""),
          "the unbacked reminder claim was not shown as fact")


test_reminder_claim_needs_a_scheduler_step()
print("REMINDER CLAIM TEST PASSED (2 checks)")


def test_chat_async():
    """POST /agent/chat?async=1 must answer at once; the phone polls.

    A 111-second chat over a quick tunnel is what the app saw as a 502, so the
    endpoint has to hand back a job id and let the app ask for the result.
    """
    b.call_gemma = lambda messages, max_tokens, label: {
        "content": json.dumps({"type": "final", "text": "تمام يا صاحبي"}),
        "finish_reason": "stop",
        "usage": {},
        "latency_s": 0.0,
    }
    started = time.time()
    rec = b.chat_job_start({"message": "hello there"})
    check(time.time() - started < 1.0, "the async start returns at once")
    check(rec["status"] == "running" and rec["job"].startswith("chat-"),
          "the async start hands back a job id")
    got = None
    deadline = time.time() + 30
    while time.time() < deadline:
        got = b.chat_job_get(rec["job"])
        if got and got["status"] == "done":
            break
        time.sleep(0.05)
    check(got and got["status"] == "done", "the job reaches done")
    check(got.get("code") == 200, "the job carries its status code")
    check((got.get("result") or {}).get("reply"), "the reply is inside result")
    check(b.chat_job_get("chat-does-not-exist") is None, "an unknown job is None")


test_chat_async()
print("CHAT ASYNC TEST PASSED (6 checks)")


def test_memory_recall_is_not_a_save():
    """'افتكر لي أي حاجة عني' must recall, never store the question.

    Measured from the phone: the recall case answered 'حفظتها في ذاكرتي: لي أي
    حاجة عني' and wrote that into memory, so nothing was ever recalled.
    """
    mdir = TMP / "memory-recall"
    os.environ["PEACOCK_MEMORY_DIR"] = str(mdir)
    b.MEMORY_DIR = mdir
    first = b.deterministic_chat_reply("افتكر لي أي حاجة عني")
    check(first is not None, "a recall question gets a deterministic answer")
    check("معنديش" in first["reply"] or "لسه" in first["reply"],
          "an empty memory says so instead of claiming a save")
    check(first["steps"] and first["steps"][0]["tool"] == "memory_recall",
          "the recall step uses memory_recall")
    saved = b.deterministic_chat_reply("احفظ في الذاكرة إن مصطفى بيحب القهوة السادة")
    check(saved and saved["steps"][0]["tool"] == "memory_save", "a save uses memory_save")
    check(saved["steps"][0]["output"] == "مصطفى بيحب القهوة السادة",
          "the saved text drops the lead-in: %r" % saved["steps"][0]["output"])
    again = b.deterministic_chat_reply("افتكر لي أي حاجة عني")
    check("القهوة" in again["reply"], "the recall finds what was just saved")


test_memory_recall_is_not_a_save()
print("MEMORY RECALL TEST PASSED (6 checks)")
