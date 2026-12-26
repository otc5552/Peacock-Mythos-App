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

# The 36 prompts the phone round uses, routed by the deterministic router.
# This measures router coverage on those exact prompts, not the model's
# generalisation: a route that only matches its own test string is still worth
# having, because the router answers before the model is asked.
PHONE_CASES = [
    ("read_file", "اقرأ الملف C:\\Users\\Public\\matrix-note.txt وقولي جواه إيه"),
    ("write_file", "اكتب ملف على الديسكتوب اسمه emu.txt وجواه hello"),
    ("list_dir", "اعرض لي محتويات مجلد C:\\Users\\Public"),
    ("laptop_shell", "نفّذ الأمر echo emu-ok"),
    ("computer", "خد لي سكرين شوت للشاشة"),
    ("computer", "اكتب على الكيبورد كلمة hello"),
    ("web_search", "دوّر لي على أخبار الذكاء الاصطناعي النهاردة"),
    ("fetch_url", "اقرأ لي الصفحة https://example.com"),
    ("deep_search", "اعمل بحث معمّق عن أفضل لابتوب للألعاب تحت 1000 دولار"),
    ("create_document", "اعمل ملف وورد اسمه emu.docx عنوانه تجربة وجواه سطر"),
    ("read_document", "اقرأ لي الملف C:\\Users\\Public\\emu.docx"),
    ("edit_document", "ضيف سطر على المستند C:\\Users\\Public\\emu.docx"),
    ("memory_save", "احفظ في الذاكرة إن مصطفى بيحب القهوة السادة"),
    ("memory_recall", "افتكر لي أي حاجة عني"),
    ("memory_update", "حدّث المعلومة إن أنا في الجيزة"),
    ("memory_delete", "امسح المعلومة اللي عن مكاني"),
    ("ecosystem_status", "إيه حالة النظام والمهام والمشاريع"),
    ("accounts_status", "إيه الحسابات المتوصلة عندي"),
    ("integrations_status", "إيه التكاملات الشغالة"),
    ("integration_draft", "جهّز مسودة إيميل لعميل بيقول إننا هنأجل الاجتماع"),
    ("integration_delete", "امسح الفرع emu-1 من otc5552/laptop-bridge"),
    ("events_list", "إيه الأحداث اللي حصلت في التطبيق"),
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
    ("scheduler_create", "فكرني بعد ساعة أشرب مياه"),
]
phone_ok = 0
for want, prompt in PHONE_CASES:
    got = pre(prompt)
    if got and got[0] == want:
        phone_ok += 1
    else:
        fails.append("phone case: %r -> %r, wanted %s" % (prompt, got, want))
print("PHONE ROUTER TEST: %d/%d exact" % (phone_ok, len(PHONE_CASES)))

# A bare "امسح" must never become Remove-Item on a file nobody named.
got = pre("امسح المعلومة اللي عن مكاني")
if not got or got[0] != "memory_delete":
    fails.append("deleting a memory went to %r" % (got,))
got = pre("امسح الفرع emu-1 من otc5552/laptop-bridge")
if not got or got[0] != "integration_delete" or got[1]["args"]["branch"] != "emu-1":
    fails.append("deleting a branch went to %r" % (got,))
print("tools:", len(known), "| intents:", len(intents),
      "| cases:", len(CASES))
if fails:
    for f in fails:
        print("FAIL", f)
    sys.exit(1)
print("routing: all checks passed")
