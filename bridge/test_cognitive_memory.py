"""اختبارات LongTermMemory: استمرارية، بحث عربي، dedupe/key، أسرار، compaction، عزل scope."""

import json
import tempfile
import unittest
from pathlib import Path

from peacock_cognitive_memory import LongTermMemory, contains_secret


class LongTermMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "memory.jsonl"
        self.mem = LongTermMemory(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_persistence_across_restart(self):
        added = self.mem.add(
            "المشروع يستخدم قاعدة بيانات محلية للذاكرة",
            scope="project", kind="fact", tags=["ذاكرة"], source="test",
        )
        self.mem.add("قرار: النشر يوم الخميس", scope="project", kind="decision")
        self.assertIsNotNone(added)

        # محاكاة restart: كائن جديد على نفس الملف
        reopened = LongTermMemory(self.path)
        self.assertEqual(len(reopened), 2)
        results = reopened.search("قاعدة بيانات", k=5, scope="project")
        self.assertTrue(results)
        score, entry = results[0]
        self.assertGreater(score, 0)
        self.assertEqual(entry["id"], added["id"])
        self.assertEqual(
            set(entry.keys()),
            {"id", "ts", "scope", "kind", "text", "tags", "source", "key"},
        )
        # الملف JSONL صالح سطرًا سطرًا، ولا ملفات مؤقتة متبقية
        lines = self.path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            json.loads(line)
        leftovers = [p.name for p in Path(self.tmp.name).iterdir() if ".tmp." in p.name]
        self.assertEqual(leftovers, [])

    def test_arabic_search_normalization_and_ranking(self):
        self.mem.add("المَشْرُوع يستخدم قاعدة بيانات سريعة للبحث الدلالي",
                     scope="project", kind="fact")
        self.mem.add("وصفة طبخ: أرز وخضار وبهارات", scope="global", kind="fact")
        self.mem.add("database migration notes for the server", scope="project", kind="fact")

        # بحث بلا تشكيل وبـه بدل ة وبدون «ال» يجب أن يجد الأولى أولًا
        results = self.mem.search("مشروع قاعده بيانات", k=3)
        self.assertTrue(results)
        self.assertIn("قاعدة بيانات", results[0][1]["text"])

        # بحث إنجليزي
        results = self.mem.search("database migration", k=3)
        self.assertTrue(results)
        self.assertIn("migration", results[0][1]["text"])

    def test_dedupe_and_key_update(self):
        first = self.mem.add("حقيقة ثابتة عن المشروع", scope="project", tags=["أ"])
        again = self.mem.add("حقيقة ثابتة عن المشروع", scope="project", tags=["ب"])
        self.assertEqual(len(self.mem), 1)
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(set(again["tags"]), {"أ", "ب"})

        v1 = self.mem.add("حالة البناء: فاشل", scope="project", key="build-status")
        v2 = self.mem.add("حالة البناء: ناجح تماما", scope="project", key="build-status")
        self.assertEqual(len(self.mem), 2)
        self.assertEqual(v1["id"], v2["id"])
        self.assertIn("ناجح", v2["text"])
        self.assertEqual(self.mem.search("فاشل", k=5), [])
        self.assertTrue(self.mem.search("ناجح", k=5))

    def test_secret_rejection_never_saved(self):
        secrets = [
            "password: hunter2secret",
            "كلمة المرور هي abc12345xyz",
            "التوكن: zzz999888777",
            "api_key=sk-live-1234567890abcdef",
            "MY_API_KEY=abcdef1234567890",
            "Authorization: Bearer abcdef1234567890",
            "token ghp_1234567890abcdefghij1234567890",
            "رمز التحقق: 445566",
        ]
        for text in secrets:
            self.assertTrue(contains_secret(text), text)
            self.assertIsNone(self.mem.add(text, scope="global"), text)
        self.assertEqual(len(self.mem), 0)
        if self.path.exists():
            content = self.path.read_text(encoding="utf-8")
            for fragment in ("hunter2secret", "abc12345xyz", "zzz999888777",
                             "abcdef1234567890", "445566"):
                self.assertNotIn(fragment, content)

        # كلام بريء عن كلمات المرور لا يُرفض
        self.assertIsNotNone(self.mem.add(
            "password policy requires rotation every 90 days", scope="global"))
        self.assertIsNotNone(self.mem.add(
            "عدد التوكنات token_count=42 في آخر مهمة", scope="task", kind="task_result"))

    def test_compaction_reduces_and_keeps_searchable(self):
        self.mem.add("معلومة قديمة نادرة عن الزعفران الأزرق في الأرشيف",
                     scope="project", kind="fact")
        for i in range(58):
            self.mem.add(f"ملاحظة روتينية رقم {i} عن اجتماعات الفريق الأسبوعية",
                         scope="project", kind="fact")
        recent_texts = []
        for i in range(5):
            text = f"أحدث قرار مهم رقم {i} بخصوص الإطلاق"
            recent_texts.append(text)
            self.mem.add(text, scope="project", kind="decision")
        self.assertEqual(len(self.mem), 64)

        info = self.mem.compact(max_entries=20, keep_recent=5)
        self.assertEqual(info["before"], 64)
        self.assertLessEqual(info["after"], 20)
        self.assertLess(info["after"], info["before"])
        self.assertGreaterEqual(info["summaries"], 1)
        self.assertEqual(info["kept_recent"], 5)

        # الأحدث لم تُمس
        current_texts = [e["text"] for e in self.mem.entries()]
        for text in recent_texts:
            self.assertIn(text, current_texts)

        # المعلومة القديمة ما زالت قابلة للبحث داخل summary
        results = self.mem.search("الزعفران الأزرق", k=5, scope="project")
        self.assertTrue(results)
        self.assertEqual(results[0][1]["kind"], "summary")
        self.assertIn("scope=project", results[0][1]["text"])

        # استمرارية بعد compaction + إعادة طي متراكم يبقى محدودًا
        reopened = LongTermMemory(self.path)
        self.assertEqual(len(reopened), info["after"])
        for i in range(40):
            reopened.add(f"دفعة جديدة رقم {i} من الملاحظات اليومية", scope="project")
        info2 = reopened.compact(max_entries=20, keep_recent=5)
        self.assertLessEqual(info2["after"], 20)
        self.assertTrue(reopened.search("الزعفران", k=5, scope="project"))

    def test_scope_isolation(self):
        self.mem.add("معلومة مشتركة النص عن الخادم", scope="project")
        self.mem.add("معلومة مشتركة النص عن الخادم", scope="conversation")
        self.assertEqual(len(self.mem), 2)  # dedupe داخل scope فقط

        project_hits = self.mem.search("الخادم", k=10, scope="project")
        self.assertEqual(len(project_hits), 1)
        self.assertEqual(project_hits[0][1]["scope"], "project")

        conv_hits = self.mem.search("الخادم", k=10, scope="conversation")
        self.assertEqual(len(conv_hits), 1)
        self.assertEqual(conv_hits[0][1]["scope"], "conversation")

        self.assertEqual(self.mem.search("الخادم", k=10, scope="task"), [])
        stats = self.mem.stats()
        self.assertEqual(stats["by_scope"]["project"], 1)
        self.assertEqual(stats["by_scope"]["conversation"], 1)
        self.assertEqual(stats["entries"], 2)

    def test_record_task(self):
        entry = self.mem.record_task({
            "task_id": "t-1",
            "goal": "إصلاح بحث الذاكرة العربية",
            "status": "done",
            "result": "البحث يعمل بالتطبيع العربي",
            "errors": ["خطأ مؤقت في الفهرس ثم أُصلح"],
        })
        self.assertIsNotNone(entry)
        self.assertEqual(entry["scope"], "task")
        self.assertEqual(entry["kind"], "task_result")
        self.assertEqual(entry["key"], "task:t-1")
        self.assertTrue(self.mem.search("الفهرس", k=5, scope="task"))

        updated = self.mem.record_task({
            "task_id": "t-1", "goal": "إصلاح بحث الذاكرة العربية",
            "status": "done", "result": "اكتمل مع اختبارات",
        })
        self.assertEqual(updated["id"], entry["id"])
        self.assertEqual(len(self.mem), 1)

        # مهمة تحمل سرًا تُرفض كاملة
        self.assertIsNone(self.mem.record_task({
            "goal": "نشر", "status": "failed",
            "result": "password: should-not-save-123",
        }))
        self.assertEqual(len(self.mem), 1)

    def test_limits_and_validation(self):
        long_entry = self.mem.add("أ" * 5000, scope="global")
        self.assertEqual(len(long_entry["text"]), 2000)
        self.assertIsNone(self.mem.add("   ", scope="global"))
        with self.assertRaises(ValueError):
            self.mem.add("نص", scope="nowhere")
        with self.assertRaises(ValueError):
            self.mem.add("نص", scope="global", kind="weird")
        with self.assertRaises(ValueError):
            self.mem.compact(max_entries=0)
        self.assertEqual(self.mem.search("", k=5), [])
        self.assertEqual(self.mem.search("أي شيء", k=0), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
