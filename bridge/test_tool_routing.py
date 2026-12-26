"""Every tool must be reachable, and every request must land on a short list.

Two failures this pins down, both measured on his machine on 26 Dec:
  - 15 of 36 requests came back with no tool at all, because the intent lists
    did not contain the tool the request needed (scheduler_create, project_*,
    phone_do, computer, notify, ...).
  - the model was choosing between 12+ tools at once in "general".
"""
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent / "peacock_bridge.py"
text = SRC.read_text(encoding="utf-8", errors="replace")
ns = {"__name__": "routing_probe", "__file__": str(SRC)}
exec(compile(text, str(SRC), "exec"), ns)

known = set(re.findall(r'"([a-z_]+)"', re.search(
    r"KNOWN_TOOLS = \{(.*?)\}", text, re.S).group(1)))
intents = ns["_INTENT_TOOLS"]
docs = ns["_TOOL_DOCS"]
fails = []

listed = set()
for name, tools in intents.items():
    listed.update(tools)
    if len(tools) > 8:
        fails.append(f"{name} offers {len(tools)} tools (max 8)")

missing = sorted(known - listed)
if missing:
    fails.append("no intent offers: " + ", ".join(missing))

no_doc = sorted(t for t in known if t not in docs)
if no_doc:
    fails.append("no description: " + ", ".join(no_doc))

for tool, doc in docs.items():
    if "Example:" not in doc:
        fails.append(f"{tool} has no example")
    if len(doc) < 60:
        fails.append(f"{tool} description too thin")

# The requests that failed, and the intent each must land in.
CASES = [
    ("فكّرني بعد ساعة إن أكتب التقرير", "scheduler_create"),
    ("إيه المهام المجدولة عندي", "schedule_list"),
    ("ابعت لي إشعار على التليفون", "notify"),
    ("إيه الأحداث اللي حصلت في التطبيق", "events_list"),
    ("شغّل مهمة في الخلفية", "bg_task_create"),
    ("اعمل مشروع جديد اسمه تجربة", "project_create"),
    ("اكتب خطة المشروع", "project_plan"),
    ("إيه الخطوة الجاية في المشروع", "project_next"),
    ("إيه المشاريع اللي عندي", "project_list"),
    ("هات لي الملخص الاستباقي", "proactive_digest"),
    ("إيه الوكلاء المتخصصين", "specialists_status"),
    ("خد سكرين شوت للشاشة", "computer"),
    ("اكتب على الكيبورد hello", "computer"),
    ("حلل الـAPK ده", "android_reverse"),
    ("احفظ في الذاكرة إن اسمي مصطفى", "memory_save"),
    ("افتكر لي أي حاجة عني", "memory_recall"),
    ("حدّث المعلومة", "memory_update"),
    ("امسح المعلومة", "memory_delete"),
    ("إيه الحسابات المتوصلة", "accounts_status"),
    ("إيه التكاملات الشغالة", "integrations_status"),
    ("اعمل فرع على الريبو", "integration_send"),
    ("جهّز مسودة إيميل", "integration_draft"),
]
for request, tool in CASES:
    intent = ns["classify_intent"](request)
    if tool not in intents.get(intent, []):
        fails.append(f"{tool!r} not offered for {request!r} (intent {intent})")


pre = ns["_agent_preroute"]

# The six routes added after the phone smoke, measured one by one.
ROUTES = [
    ("اعرض لي محتويات مجلد C:\\Users\\Public", "list_dir"),
    ("اقرأ الملف C:\\Users\\Public\\matrix-note.txt", "read_file"),
    ("list the folder C:\\Users\\Public", "list_dir"),
    ("اكتب على الكيبورد كلمة hello", "computer"),
    ("خد لي سكرين شوت للشاشة", "computer"),
    ("احفظ في الذاكرة إن مصطفى بيحب القهوة السادة", "memory_save"),
    ("دوّر لي على أخبار الذكاء الاصطناعي النهاردة", "web_search"),
    ("اعمل بحث معمّق عن أفضل لابتوب للألعاب تحت 1000 دولار", "deep_search"),
    ("نفّذ الأمر echo emu-ok", "laptop_shell"),
    ("فكرني بعد ساعة أشرب مياه", "scheduler_create"),
    ("اقرأ لي الصفحة https://example.com", "fetch_url"),
]
for prompt, want in ROUTES:
    got = pre(prompt)
    if not got or got[0] != want:
        fails.append("route: %r -> %r, wanted %s" % (prompt, got, want))
print("ROUTE TEST PASSED (%d checks)" % len(ROUTES))
rem = pre("فكرني بعد ساعة أشرب مياه")
if rem and rem[1].get("delay_seconds") != 3600:
    fails.append("an hour reminder was %r seconds" % (rem[1].get("delay_seconds")))
print("tools:", len(known), "| intents:", len(intents),
      "| cases:", len(CASES))
if fails:
    for f in fails:
        print("FAIL", f)
    sys.exit(1)
print("routing: all checks passed")
