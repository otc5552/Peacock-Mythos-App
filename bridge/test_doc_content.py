"""A document request writes a document about the topic - not the request itself.

The bug this pins: "اعمل لي ملف وورد فيه فقرة عن فوائد القراءة، وسمّيه reading.docx"
produced reading.docx whose body was that same sentence.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import peacock_bridge as B


class DocContentTests(unittest.TestCase):
    def setUp(self):
        # The model is optional here: these tests pin the fallback body, which is
        # what a busy or slow model leaves behind.
        self._real = B.call_gemma
        B.call_gemma = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("busy"))

    def tearDown(self):
        B.call_gemma = self._real

    def _args(self, prompt):
        tool, args, _why = B._agent_preroute(prompt)
        self.assertEqual(tool, "create_document", prompt)
        return args

    def test_word_body_is_not_the_request(self):
        prompt = "اعمل لي ملف وورد فيه فقرة عربية عن فوائد القراءة، وسمّيه reading.docx"
        args = self._args(prompt)
        body = args.get("content") or ""
        self.assertEqual(args["filename"], "reading.docx")
        self.assertNotIn("وسمّيه", body)
        self.assertNotIn("reading.docx", body)
        self.assertNotIn("اعمل لي", body)
        self.assertIn("فوائد القراءة", body)
        self.assertGreater(len(body), len("فوائد القراءة") + 40)

    def test_excel_gets_rows_not_a_paragraph(self):
        prompt = "اعمل ملف اكسل فيه جدول أسماء وأرقام تليفونات 5 أشخاص، اسمه contacts.xlsx"
        args = self._args(prompt)
        self.assertEqual(args["filename"], "contacts.xlsx")
        rows = args.get("rows") or []
        self.assertGreaterEqual(len(rows), 2)
        for row in rows:
            self.assertGreaterEqual(len(row), 2)
            self.assertNotIn("contacts.xlsx", " ".join(row))

    def test_powerpoint_gets_slides(self):
        prompt = "اعمل عرض بوربوينت 5 شرائح عن الطاقة الشمسية في مصر، وسمّيه solar.pptx"
        args = self._args(prompt)
        self.assertEqual(args["filename"], "solar.pptx")
        slides = args.get("slides") or []
        self.assertGreaterEqual(len(slides), 3)
        for slide in slides:
            self.assertNotIn("solar.pptx", slide.get("title", ""))
            self.assertTrue(slide.get("bullets"))

    def test_topic_is_the_phrase_after_an(self):
        self.assertEqual(B._doc_topic("اعمل ملف عن فوائد القراءة", ""), "فوائد القراءة")
        self.assertEqual(B._strip_doc_request("اكتب مستند وورد عن الطاقة الشمسية"), "عن الطاقة الشمسية")


if __name__ == "__main__":
    unittest.main()
