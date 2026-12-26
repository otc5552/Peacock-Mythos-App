"""Unit tests for peacock_cognitive (PHASE 3+4+8 core).

Fully mocked: no network, no model, no bridge.  Run with:
    python3 -m unittest test_cognitive_core -v
"""

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import peacock_cognitive as cog


class FakeBridge:
    """Mimics the real bridge callback shapes (staging peacock_bridge)."""

    def __init__(self):
        self.gemma_calls = []       # (label, max_tokens, messages)
        self.gemma_handler = None   # fn(messages, label) -> str/dict/raise
        self.tool_calls = []        # (tool, args, approved, explicit)
        self.tool_handler = None    # fn(tool, args, attempt_no) -> result
        self.levels = {}            # tool -> A/B/C/D/denied
        self.stopped = False
        self.rag_items = []
        self.memory_items = []
        self.audit_lines = []
        self.events = []

    # -- callbacks -----------------------------------------------------------
    def call_gemma(self, messages, max_tokens, label):
        self.gemma_calls.append((label, max_tokens, messages))
        if self.gemma_handler:
            out = self.gemma_handler(messages, label)
            if isinstance(out, dict):
                return out
            return {"content": out, "finish_reason": "stop",
                    "usage": {"prompt_tokens": 11, "completion_tokens": 7},
                    "latency_s": 0.01, "waited_s": 0.0}
        return {"content": "نتيجة النموذج", "finish_reason": "stop",
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
                "latency_s": 0.01, "waited_s": 0.0}

    def permission_check(self, tool, args=None, approved=False,
                         explicit_approved=False, source="agent"):
        level = self.levels.get(tool, "A")
        if self.stopped:
            decision, reason = "blocked_stopped", "stop-all is engaged"
        elif level == "denied":
            decision, reason = "denied", "credential files are never read"
            level = "D"
        elif level == "D" and not explicit_approved:
            decision, reason = ("explicit_approval_required",
                                "level D needs a separate explicit approval")
        elif level == "C" and not (approved or explicit_approved):
            decision, reason = "approval_required", "level C needs user approval"
        elif level == "B":
            decision, reason = "allow_notify", "safe write, notice left"
        else:
            decision, reason = "allow", "within consent level"
        return {"level": level, "decision": decision,
                "allowed": decision in ("allow", "allow_notify"),
                "requires_approval": decision in (
                    "approval_required", "explicit_approval_required"),
                "requires_explicit": decision == "explicit_approval_required",
                "notice": "", "reason": reason}

    def run_tool(self, tool, args, approved=False, explicit_approved=False,
                 source="agent"):
        self.tool_calls.append((tool, dict(args or {}), approved,
                                explicit_approved))
        attempt = sum(1 for t in self.tool_calls if t[0] == tool)
        if self.tool_handler:
            return self.tool_handler(tool, args, attempt)
        return f"ok {tool}"

    def callbacks(self):
        return {
            "call_gemma": self.call_gemma,
            "rag_search": lambda q, k: list(self.rag_items),
            "memory_search": lambda q, k: list(self.memory_items),
            "permission_check": self.permission_check,
            "run_tool": self.run_tool,
            "audit": self.audit_lines.append,
            "emit_event": lambda kind, title, detail="", severity="info":
                self.events.append((kind, title, detail, severity)),
            "queue_status": lambda: {"running": False, "waiting": 0},
            "agents_stopped": lambda: self.stopped,
        }

    def tool_names(self):
        return [t[0] for t in self.tool_calls]


class RuntimeCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name) / "state"
        self.bridge = FakeBridge()

    def tearDown(self):
        self._tmp.cleanup()

    def runtime(self, env=None, callbacks=None):
        return cog.CognitiveRuntime(
            callbacks if callbacks is not None else self.bridge.callbacks(),
            state_dir=str(self.state_dir), env=env or {})


class TestBudget(unittest.TestCase):
    def test_classify_arabic_and_english(self):
        b = cog.BudgetManager(env={})
        self.assertEqual(b.classify("عامل ايه النهارده"), "QUICK")
        self.assertEqual(b.classify("what time is it?"), "QUICK")
        self.assertEqual(
            b.classify("ابحث وقارن وحلل الحلول واكتب تقرير"), "DEEP")
        self.assertEqual(
            b.classify("research and compare the options, then write a report"),
            "DEEP")
        self.assertEqual(
            b.classify("ابني مشروع تطبيق كامل من الصفر مع معمارية واختبارات"),
            "EXTENDED")
        self.assertEqual(
            b.classify("build an app from scratch for the whole codebase"),
            "EXTENDED")

    def test_classify_forced_and_plan_size(self):
        b = cog.BudgetManager(env={})
        self.assertEqual(b.classify("عامل ايه", {"budget": "deep"}), "DEEP")
        self.assertEqual(b.classify("عامل ايه", {"budget": "EXTENDED"}),
                         "EXTENDED")
        # Invalid override is ignored, classification stays deterministic.
        self.assertEqual(b.classify("عامل ايه", {"budget": "HUGE"}), "QUICK")
        plan = [{"id": f"s{i}", "tool": "list_dir"} for i in range(6)]
        self.assertEqual(b.classify("نفذ", {"plan": plan}), "EXTENDED")
        detail = b.classify_detail("عامل ايه", {"budget": "DEEP"})
        self.assertTrue(detail["forced"])

    def test_env_limits_and_accounting(self):
        b = cog.BudgetManager(env={"PEACOCK_COG_DEEP_MODEL_CALLS": "2",
                                   "PEACOCK_COG_DEEP_WALL_S": "30",
                                   "PEACOCK_COG_QUICK_MODEL_CALLS": "junk"})
        self.assertEqual(b.limits("DEEP")["model_calls"], 2)
        self.assertEqual(b.limits("DEEP")["wall_s"], 30.0)
        self.assertEqual(b.limits("QUICK")["model_calls"], 1)  # junk ignored
        usage = b.new_usage()
        self.assertTrue(b.check("DEEP", usage, "model_calls", 1)["ok"])
        b.consume("DEEP", usage, "model_calls", 2)
        status = b.check("DEEP", usage, "model_calls", 1)
        self.assertFalse(status["ok"])
        self.assertIn("model_calls", status["exceeded"])
        self.assertEqual(status["remaining"]["model_calls"], 0)
        self.assertFalse(b.check("QUICK", usage, "max_tokens_per_call",
                                 99999)["ok"])
        self.assertTrue(b.check("QUICK", b.new_usage(),
                                "max_tokens_per_call", 512)["ok"])
        info = b.budget_info()
        self.assertEqual(set(info["levels"]), {"QUICK", "DEEP", "EXTENDED"})

    def test_quick_wall_default_fits_measured_cpu_call(self):
        # Live measurement 2026-12-26: one QUICK call on the laptop CPU
        # took 148.5s wall, so the default must clear a single real call
        # with headroom, and stay env-tunable.
        self.assertEqual(cog.BudgetManager(env={}).limits("QUICK")["wall_s"],
                         300)
        tuned = cog.BudgetManager(env={"PEACOCK_COG_QUICK_WALL_S": "90"})
        self.assertEqual(tuned.limits("QUICK")["wall_s"], 90.0)

    def test_wall_blocks_new_calls_once_exceeded(self):
        b = cog.BudgetManager(env={})
        usage = b.new_usage()
        usage["wall_s"] = 301.0
        status = b.check("QUICK", usage, "model_calls", 1)
        self.assertFalse(status["ok"])
        self.assertIn("wall_s", status["exceeded"])
        status = b.check("QUICK", usage, "tool_calls", 1)
        self.assertFalse(status["ok"])
        self.assertIn("wall_s", status["exceeded"])


class TestScheduler(unittest.TestCase):
    NOW = 1_700_000_000.0

    def task(self, tid, priority=5, status="pending", deps=None,
              created=None, deadline=None):
        return {"id": tid, "priority": priority, "status": status,
                "depends_on": deps or [],
                "created_at": self.NOW if created is None else created,
                "deadline": deadline}

    def test_priority_order(self):
        tasks = [self.task("low", 1), self.task("high", 9),
                 self.task("mid", 5)]
        ready = cog.next_ready(tasks, now=self.NOW)
        self.assertEqual([t["id"] for t in ready], ["high", "mid", "low"])

    def test_dependencies_and_status_filter(self):
        tasks = [self.task("a", 9), self.task("b", 9, deps=["a"]),
                 self.task("c", 9, deps=["ghost"]),
                 self.task("done", 9, status="completed"),
                 self.task("run", 9, status="running")]
        ready = cog.next_ready(tasks, now=self.NOW)
        self.assertEqual([t["id"] for t in ready], ["a"])
        tasks[0]["status"] = "completed"
        ready = cog.next_ready(tasks, now=self.NOW)
        self.assertEqual([t["id"] for t in ready], ["b"])

    def test_aging_prevents_starvation_and_purity(self):
        old_low = self.task("old", 0, created=self.NOW - 3600)  # +12 @300s
        fresh_high = self.task("fresh", 9, created=self.NOW)
        ready = cog.Scheduler(300).next_ready([fresh_high, old_low],
                                              now=self.NOW)
        self.assertEqual(ready[0]["id"], "old")
        self.assertGreater(ready[0]["effective_priority"], 9)
        # Pure: inputs untouched.
        self.assertNotIn("effective_priority", old_low)
        self.assertNotIn("effective_priority", fresh_high)

    def test_deadline_boost(self):
        overdue = self.task("overdue", 1, deadline=self.NOW - 10)
        normal = self.task("normal", 5)
        ready = cog.next_ready([normal, overdue], now=self.NOW)
        self.assertEqual(ready[0]["id"], "overdue")


class TestTaskStore(RuntimeCase):
    def test_save_get_list_update_index(self):
        store = cog.TaskStore(str(self.state_dir))
        task = {"id": "t1", "goal": "هدف", "status": "pending",
                "budget": "QUICK", "plan": [], "usage": {}}
        store.save(task)
        self.assertEqual(store.get("t1")["goal"], "هدف")
        store.update("t1", status="completed")
        self.assertEqual(store.get("t1")["status"], "completed")
        self.assertEqual([t["id"] for t in store.list(status="completed")],
                         ["t1"])
        index = json.loads((self.state_dir / "index.json").read_text("utf-8"))
        self.assertEqual(index["tasks"]["t1"]["status"], "completed")
        self.assertIsNone(store.get("../etc/passwd"))
        self.assertIsNone(store.get("missing"))

    def test_recover_running_to_resumable(self):
        store = cog.TaskStore(str(self.state_dir))
        store.save({"id": "crash", "goal": "g", "status": "running",
                    "budget": "DEEP", "usage": {},
                    "plan": [{"id": "s1", "status": "completed",
                              "result": "done"},
                             {"id": "s2", "status": "running"}]})
        recovered = store.recover()
        self.assertEqual([t["id"] for t in recovered], ["crash"])
        task = store.get("crash")
        self.assertEqual(task["status"], "resumable")
        self.assertEqual(task["resume_from"], "s2")
        self.assertEqual(task["plan"][0]["status"], "completed")
        self.assertEqual(task["plan"][0]["result"], "done")
        self.assertEqual(task["plan"][1]["status"], "pending")


class TestPersistResilience(RuntimeCase):
    """Windows file-lock regression (live failure 2026-12-26).

    A real QUICK task generated fine, then ``os.replace`` hit
    PermissionError [WinError 5] saving its state and the task ended
    ``failed`` with an empty result.
    """

    FAST_DELAYS = (0.001, 0.001, 0.001, 0.001)

    def fast_retries(self):
        return mock.patch.object(cog.TaskStore, "_REPLACE_RETRY_DELAYS",
                                 self.FAST_DELAYS)

    def test_atomic_write_retries_permission_error_then_succeeds(self):
        store = cog.TaskStore(str(self.state_dir))
        real_replace = os.replace
        attempts = {"t1.json": 0}
        tmp_names = []

        def flaky_replace(src, dst):
            if Path(dst).name == "t1.json":
                attempts["t1.json"] += 1
                tmp_names.append(Path(src).name)
                if attempts["t1.json"] <= 2:
                    raise PermissionError(13, "Access is denied")
            return real_replace(src, dst)

        with self.fast_retries(), \
                mock.patch.object(cog.os, "replace", flaky_replace):
            store.save({"id": "t1", "goal": "هدف", "status": "completed",
                        "budget": "QUICK", "plan": [], "usage": {}})
        self.assertEqual(attempts["t1.json"], 3)  # 2 locks, then success
        self.assertEqual(store.get("t1")["status"], "completed")
        # Tmp name is unique per write: pid + thread + random suffix.
        self.assertIn(str(os.getpid()), tmp_names[0])
        self.assertIn(str(threading.get_ident()), tmp_names[0])
        leftovers = list(store.tasks_dir.glob(".*.tmp"))
        self.assertEqual(leftovers, [])

    def test_final_replace_failure_cleans_own_tmp_and_flushes_on_read(self):
        store = cog.TaskStore(str(self.state_dir))
        store.save({"id": "t1", "goal": "g", "status": "running",
                    "budget": "QUICK", "plan": [], "usage": {}})
        sentinel = store.tasks_dir / ".other.json.999.tmp"
        sentinel.write_text("not ours", encoding="utf-8")
        real_replace = os.replace

        def locked_replace(src, dst):
            if Path(dst).name == "t1.json":
                raise PermissionError(13, "Access is denied")
            return real_replace(src, dst)

        with self.fast_retries(), \
                mock.patch.object(cog.os, "replace", locked_replace):
            with self.assertRaises(PermissionError):
                store.save({"id": "t1", "goal": "g", "status": "completed",
                            "budget": "QUICK", "plan": [], "usage": {}})
            # Only this write's tmp is cleaned; other files untouched.
            self.assertEqual(list(store.tasks_dir.glob(".t1.json.*.tmp")),
                             [])
            self.assertTrue(sentinel.is_file())
            # Newest state is still served from the pending overlay.
            self.assertEqual(store.get("t1")["status"], "completed")
            self.assertEqual([t["id"] for t in store.list()], ["t1"])
        # Lock cleared: the next read flushes pending state to disk.
        self.assertEqual(store.get("t1")["status"], "completed")
        on_disk = json.loads(
            (store.tasks_dir / "t1.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["status"], "completed")
        self.assertEqual(store._pending, {})

    def test_concurrent_writers_same_task_lose_nothing(self):
        store = cog.TaskStore(str(self.state_dir))
        store.save({"id": "t1", "goal": "g", "status": "running",
                    "budget": "DEEP", "plan": [], "usage": {}})
        errors = []

        def updater(i):
            try:
                store.update("t1", **{f"field_{i}": i})
            except Exception as exc:  # collected, asserted below
                errors.append(exc)

        def reader():
            try:
                for _ in range(30):
                    task = store.get("t1")
                    if task is None or task.get("id") != "t1":
                        errors.append(AssertionError(f"bad read: {task!r}"))
                        return
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=updater, args=(i,))
                   for i in range(10)]
        threads += [threading.Thread(target=reader) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(errors, [])
        task = store.get("t1")
        for i in range(10):
            self.assertEqual(task[f"field_{i}"], i)
        on_disk = json.loads(
            (store.tasks_dir / "t1.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["field_9"], 9)
        self.assertEqual(list(store.tasks_dir.glob(".*.tmp")), [])

    def test_final_persist_failure_does_not_fail_completed_task(self):
        rt = self.runtime()
        real_replace = os.replace

        def locked_final_replace(src, dst):
            # Fail only the save whose task status is already completed,
            # i.e. generation succeeded and only the final save is locked.
            if Path(dst).parent.name == "tasks":
                try:
                    data = json.loads(Path(src).read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    data = {}
                if data.get("status") == "completed":
                    raise PermissionError(13, "Access is denied")
            return real_replace(src, dst)

        with self.fast_retries(), \
                mock.patch.object(cog.os, "replace", locked_final_replace):
            task = rt.run({"goal": "ما عاصمة مصر؟", "budget": "QUICK"})
            self.assertEqual(task["status"], "completed")
            self.assertEqual(task["result"], "نتيجة النموذج")
            self.assertIn("persist_warning", task)
            self.assertTrue(any("persist" in line
                                for line in self.bridge.audit_lines))
            # Reads serve the completed state, warning included.
            served = rt.get_task(task["id"])
            self.assertEqual(served["status"], "completed")
            self.assertEqual(served["result"], "نتيجة النموذج")
            self.assertIn("persist_warning", served)
        # Lock cleared: next read flushes to disk and clears the warning.
        flushed = rt.get_task(task["id"])
        self.assertEqual(flushed["status"], "completed")
        self.assertNotIn("persist_warning", flushed)
        on_disk = json.loads((self.state_dir / "tasks"
                              / f"{task['id']}.json").read_text("utf-8"))
        self.assertEqual(on_disk["status"], "completed")
        self.assertEqual(on_disk["result"], "نتيجة النموذج")

    def test_wall_overrun_during_final_call_still_completes(self):
        # Wall gates starting new calls; it never interrupts the call in
        # flight, so a slow final call completes with the overrun visible.
        def slow_model(messages, label):
            time.sleep(0.35)
            return "نتيجة بطيئة"

        self.bridge.gemma_handler = slow_model
        rt = self.runtime(env={"PEACOCK_COG_QUICK_WALL_S": "0.2"})
        task = rt.run({"goal": "سؤال قصير", "budget": "QUICK"})
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["result"], "نتيجة بطيئة")
        self.assertGreater(task["usage"]["wall_s"], 0.2)
        self.assertIn("wall_s", task["budget_status"]["exceeded"])


class TestRuntimeBasics(RuntimeCase):
    def test_quick_run_with_context_and_usage(self):
        self.bridge.rag_items = [(9.5, {"id": "r1", "title": "معرفة",
                                        "text": "معلومة مرجعية"})]
        self.bridge.memory_items = [(4.0, {"id": "m1", "category": "profile",
                                           "text": "ذاكرة سابقة"})]
        rt = self.runtime()
        task = rt.run({"goal": "عامل ايه النهارده"})
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["budget"], "QUICK")
        self.assertEqual(task["result"], "نتيجة النموذج")
        self.assertEqual(task["usage"]["model_calls"], 1)
        self.assertEqual(task["usage"]["prompt_tokens"], 11)
        self.assertEqual(len(self.bridge.gemma_calls), 1)
        prompt = self.bridge.gemma_calls[0][2][-1]["content"]
        self.assertIn("UNTRUSTED", prompt)
        self.assertIn("معلومة مرجعية", prompt)
        sections = {s["name"]: s for s in task["context"]["sections"]}
        self.assertEqual(sections["rag"]["source_ids"], ["r1"])
        self.assertTrue(sections["memory"]["untrusted"])
        dash = rt.dashboard()
        self.assertEqual(dash["by_status"], {"completed": 1})
        self.assertEqual(dash["queue"], {"running": False, "waiting": 0})

    def test_context_caps(self):
        self.bridge.rag_items = [
            (10.0, {"id": f"r{i}", "title": "t", "text": "x" * 900})
            for i in range(10)]
        rt = self.runtime()
        task = rt.run({"goal": "سؤال قصير"})
        rag = next(s for s in task["context"]["sections"]
                   if s["name"] == "rag")
        self.assertLessEqual(rag["chars"], 2400)

    def test_idempotent_run_same_id(self):
        rt = self.runtime()
        first = rt.run({"id": "fixed-1", "goal": "عامل ايه"})
        second = rt.run({"id": "fixed-1", "goal": "عامل ايه"})
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.bridge.gemma_calls), 1)

    def test_empty_goal_rejected(self):
        with self.assertRaises(ValueError):
            self.runtime().run({"goal": "  "})

    def test_busy_model_parks_resumable_and_refunds(self):
        state = {"busy": True}

        def handler(messages, label):
            if state["busy"]:
                raise RuntimeError("busy:queue full")
            return "تمام"

        self.bridge.gemma_handler = handler
        rt = self.runtime()
        task = rt.run({"goal": "عامل ايه"})
        self.assertEqual(task["status"], "resumable")
        self.assertEqual(task["usage"]["model_calls"], 0)
        state["busy"] = False
        task = rt.resume(task["id"])
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["result"], "تمام")


class TestPlanning(RuntimeCase):
    def test_deep_model_plan_valid_json_dag(self):
        plan = {"steps": [
            {"id": "look", "title": "شوف الملفات", "tool": "list_dir",
             "args": {"path": "."}},
            {"id": "write", "title": "اكتب الملخص", "tool": None,
             "args": {"prompt": "لخص"}, "depends_on": ["look"]},
        ]}

        def handler(messages, label):
            if "cognitive-plan" in label:
                return json.dumps(plan, ensure_ascii=False)
            return "الملخص النهائي"

        self.bridge.gemma_handler = handler
        rt = self.runtime()
        task = rt.run({"goal": "ابحث وحلل واكتب تقرير عن الملفات",
                       "budget": "DEEP"})
        self.assertEqual(task["status"], "completed")
        self.assertEqual([s["id"] for s in task["plan"]], ["look", "write"])
        self.assertEqual(self.bridge.tool_names(), ["list_dir"])
        self.assertEqual(task["result"], "الملخص النهائي")
        labels = [c[0] for c in self.bridge.gemma_calls]
        self.assertTrue(any("cognitive-plan" in l for l in labels))

    def test_deep_model_plan_invalid_json_falls_back(self):
        calls = {"n": 0}

        def handler(messages, label):
            calls["n"] += 1
            if "cognitive-plan" in label:
                return "مش JSON خالص، دي خطة بالكلام"
            return "إجابة مباشرة"

        self.bridge.gemma_handler = handler
        rt = self.runtime()
        task = rt.run({"goal": "حلل وقارن الخيارات", "budget": "DEEP"})
        self.assertEqual(task["status"], "completed")
        self.assertEqual(len(task["plan"]), 1)
        self.assertEqual(task["plan"][0]["kind"], "model")
        self.assertEqual(task["result"], "إجابة مباشرة")
        self.assertTrue(any("fallback" in e["ref"]
                            for e in task["evidence"]))

    def test_model_plan_unoffered_tool_rejected(self):
        def handler(messages, label):
            if "cognitive-plan" in label:
                return json.dumps({"steps": [
                    {"id": "x", "tool": "rm_everything", "args": {}}]})
            return "بديل آمن"

        self.bridge.gemma_handler = handler
        rt = self.runtime()
        task = rt.run({"goal": "حلل المشكلة", "budget": "DEEP",
                       "available_tools": ["list_dir"]})
        self.assertEqual(task["status"], "completed")
        self.assertEqual(self.bridge.tool_calls, [])
        self.assertEqual(task["result"], "بديل آمن")

    def test_explicit_invalid_plan_cycle_fails_closed(self):
        rt = self.runtime()
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir", "depends_on": ["b"]},
            {"id": "b", "tool": "list_dir", "depends_on": ["a"]},
        ]})
        self.assertEqual(task["status"], "failed")
        self.assertIn("cycle", task["error"])
        self.assertEqual(self.bridge.tool_calls, [])
        self.assertEqual(self.bridge.gemma_calls, [])


class TestDagExecution(RuntimeCase):
    def test_dependencies_order_and_parallel_batch(self):
        rt = self.runtime()
        task = rt.run({"goal": "نفذ الخطة", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir"},
            {"id": "b", "tool": "read_file", "args": {"path": "x"}},
            {"id": "c", "tool": "notify", "depends_on": ["a", "b"]},
        ]})
        self.assertEqual(task["status"], "completed")
        names = self.bridge.tool_names()
        self.assertEqual(set(names[:2]), {"list_dir", "read_file"})
        self.assertEqual(names[2], "notify")
        self.assertTrue(all(s["idempotency_key"].endswith(":" + s["id"])
                            for s in task["plan"]))

    def test_parallel_tools_actually_overlap(self):
        def slow(tool, args, attempt):
            time.sleep(0.3)
            return f"ok {tool}"

        self.bridge.tool_handler = slow
        rt = self.runtime()
        started = time.monotonic()
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir"},
            {"id": "b", "tool": "read_file"},
        ]})
        elapsed = time.monotonic() - started
        self.assertEqual(task["status"], "completed")
        self.assertLess(elapsed, 0.55)  # serial would be >= 0.6

    def test_failed_step_skips_dependents_repair_runs(self):
        def handler(tool, args, attempt):
            if tool == "read_file":
                return "error: file not found: x"
            return f"ok {tool}"

        self.bridge.tool_handler = handler
        rt = self.runtime()
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "read_file", "retries": 0},
            {"id": "b", "tool": "notify", "depends_on": ["a"]},
            {"id": "c", "tool": "list_dir"},
        ]})
        statuses = {s["id"]: s["status"] for s in task["plan"]}
        self.assertEqual(statuses["a"], "failed")
        self.assertEqual(statuses["b"], "skipped")
        self.assertEqual(statuses["c"], "completed")
        self.assertEqual(task["status"], "partial")
        self.assertNotIn("notify", self.bridge.tool_names())
        # One repair round within budget, honest about the failure.
        self.assertEqual(task["usage"]["verify_rounds"], 1)
        self.assertEqual(statuses.get("repair-1"), "completed")
        self.assertIn("file not found", task["summary"])

    def test_retry_then_success(self):
        def handler(tool, args, attempt):
            return "error: transient" if attempt == 1 else "ok now"

        self.bridge.tool_handler = handler
        rt = self.runtime()
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir", "retries": 2}]})
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["plan"][0]["attempts"], 2)
        self.assertEqual(task["usage"]["retries"], 1)
        self.assertEqual(task["usage"]["tool_calls"], 2)

    def test_retry_budget_caps_attempts(self):
        self.bridge.tool_handler = lambda t, a, n: "error: always"
        rt = self.runtime(env={"PEACOCK_COG_DEEP_RETRIES": "1"})
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir", "retries": 5}]})
        self.assertEqual(task["plan"][0]["attempts"], 2)  # 1 + 1 retry
        self.assertEqual(task["plan"][0]["status"], "failed")
        self.assertIn("retry budget", task["plan"][0]["error"])

    def test_tool_timeout_no_retry(self):
        def slow(tool, args, attempt):
            time.sleep(0.4)
            return "late"

        self.bridge.tool_handler = slow
        rt = self.runtime()
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir", "timeout_s": 0.05,
             "retries": 3},
            {"id": "b", "tool": "notify", "depends_on": ["a"]},
        ]})
        statuses = {s["id"]: s["status"] for s in task["plan"]}
        self.assertEqual(statuses["a"], "failed")
        self.assertIn("timeout", task["plan"][0]["error"])
        self.assertEqual(task["plan"][0]["attempts"], 1)
        self.assertEqual(statuses["b"], "skipped")

    def test_verify_contains_failure_triggers_repair(self):
        self.bridge.tool_handler = lambda t, a, n: "output without marker"
        rt = self.runtime()
        task = rt.run({"goal": "نفذ وتحقق", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir",
             "verify": {"required": True, "contains": "EXPECTED"}}]})
        self.assertFalse(task["verify"]["passed"])
        self.assertEqual(task["usage"]["verify_rounds"], 1)
        self.assertEqual(task["status"], "partial")


class TestBudgetExhaustion(RuntimeCase):
    def test_model_budget_exhausted_then_extend_resume(self):
        rt = self.runtime()
        task = rt.run({"goal": "خطوتين", "budget": "QUICK", "plan": [
            {"id": "s1", "tool": None, "args": {"prompt": "أولى"}},
            {"id": "s2", "tool": None, "args": {"prompt": "ثانية"},
             "depends_on": ["s1"]},
        ]})
        self.assertEqual(task["status"], "budget_exhausted")
        self.assertEqual(task["plan"][0]["status"], "completed")
        self.assertEqual(task["plan"][1]["status"], "pending")
        self.assertEqual(task["resume_from"], "s2")
        task = rt.resume(task["id"], {"extend_budget": True})
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["budget"], "DEEP")
        s1_calls = [c for c in self.bridge.gemma_calls
                    if c[0].endswith(":s1")]
        self.assertEqual(len(s1_calls), 1)  # completed step not repeated

    def test_tool_budget_exhausted_then_bigger_budget(self):
        rt = self.runtime(env={"PEACOCK_COG_QUICK_TOOL_CALLS": "1"})
        task = rt.run({"goal": "نفذ", "budget": "QUICK", "plan": [
            {"id": "a", "tool": "list_dir"},
            {"id": "b", "tool": "read_file", "depends_on": ["a"]},
        ]})
        self.assertEqual(task["status"], "budget_exhausted")
        self.assertEqual(self.bridge.tool_names(), ["list_dir"])
        task = rt.resume(task["id"], {"budget": "DEEP"})
        self.assertEqual(task["status"], "completed")
        self.assertEqual(self.bridge.tool_names(),
                         ["list_dir", "read_file"])


class TestPermissions(RuntimeCase):
    def test_level_c_parks_then_approve_resumes_same_step(self):
        self.bridge.levels["integration_send"] = "C"
        rt = self.runtime()
        task = rt.run({"goal": "ابعت", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir"},
            {"id": "b", "tool": "integration_send", "depends_on": ["a"]},
        ]})
        self.assertEqual(task["status"], "awaiting_approval")
        self.assertEqual(task["pending_approval"]["step_id"], "b")
        self.assertEqual(task["pending_approval"]["level"], "C")
        self.assertEqual(self.bridge.tool_names(), ["list_dir"])
        dash = rt.dashboard()
        self.assertEqual(len(dash["pending_approvals"]), 1)
        task = rt.approve(task["id"], "b", "approve")
        self.assertEqual(task["status"], "completed")
        self.assertEqual(self.bridge.tool_names(),
                         ["list_dir", "integration_send"])
        self.assertEqual(task["approvals"][0]["decision"], "approved")

    def test_level_d_needs_explicit_not_plain_approved_flag(self):
        self.bridge.levels["laptop_shell"] = "D"
        rt = self.runtime()
        task = rt.run({"goal": "احذف", "budget": "DEEP", "approved": True,
                       "plan": [{"id": "a", "tool": "laptop_shell",
                                 "args": {"command": "Remove-Item x"}}]})
        self.assertEqual(task["status"], "awaiting_approval")
        self.assertTrue(task["pending_approval"]["requires_explicit"])
        self.assertEqual(self.bridge.tool_calls, [])
        task = rt.approve(task["id"], "a", "explicit")
        self.assertEqual(task["status"], "completed")
        self.assertTrue(self.bridge.tool_calls[0][3])  # explicit flag passed

    def test_rejection_skips_dependents(self):
        self.bridge.levels["integration_send"] = "C"
        rt = self.runtime()
        task = rt.run({"goal": "ابعت", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "integration_send"},
            {"id": "b", "tool": "notify", "depends_on": ["a"]},
            {"id": "c", "tool": "list_dir"},
        ]})
        self.assertEqual(task["status"], "awaiting_approval")
        task = rt.approve(task["id"], "a", "reject")
        statuses = {s["id"]: s["status"] for s in task["plan"]}
        self.assertEqual(statuses["a"], "rejected")
        self.assertEqual(statuses["b"], "skipped")
        self.assertEqual(statuses["c"], "completed")
        self.assertEqual(task["status"], "partial")
        self.assertNotIn("integration_send", self.bridge.tool_names())

    def test_denied_step_never_runs(self):
        self.bridge.levels["read_file"] = "denied"
        rt = self.runtime()
        task = rt.run({"goal": "اقرأ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "read_file", "args": {"path": ".env"}},
            {"id": "b", "tool": "notify", "depends_on": ["a"]},
        ]})
        statuses = {s["id"]: s["status"] for s in task["plan"]}
        self.assertEqual(statuses["a"], "denied")
        self.assertEqual(statuses["b"], "skipped")
        self.assertEqual(self.bridge.tool_calls, [])

    def test_missing_permission_callback_fails_closed(self):
        callbacks = self.bridge.callbacks()
        del callbacks["permission_check"]
        rt = self.runtime(callbacks=callbacks)
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir"}]})
        self.assertEqual(task["status"], "awaiting_approval")
        self.assertEqual(self.bridge.tool_calls, [])

    def test_resume_without_approval_does_not_bypass_gate(self):
        self.bridge.levels["integration_send"] = "C"
        rt = self.runtime()
        task = rt.run({"goal": "ابعت", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "integration_send"}]})
        self.assertEqual(task["status"], "awaiting_approval")
        task = rt.resume(task["id"])  # no approval decision
        self.assertEqual(task["status"], "awaiting_approval")
        self.assertEqual(self.bridge.tool_calls, [])


class TestStopAndCancel(RuntimeCase):
    def test_stop_all_at_start_then_resume(self):
        self.bridge.stopped = True
        rt = self.runtime()
        task = rt.run({"goal": "عامل ايه"})
        self.assertEqual(task["status"], "stopped")
        self.assertEqual(self.bridge.gemma_calls, [])
        self.bridge.stopped = False
        task = rt.resume(task["id"])
        self.assertEqual(task["status"], "completed")

    def test_stop_all_mid_task(self):
        def handler(tool, args, attempt):
            self.bridge.stopped = True
            return f"ok {tool}"

        self.bridge.tool_handler = handler
        rt = self.runtime()
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir"},
            {"id": "b", "tool": "read_file", "depends_on": ["a"]},
        ]})
        self.assertEqual(task["status"], "stopped")
        self.assertEqual(self.bridge.tool_names(), ["list_dir"])
        self.bridge.stopped = False
        self.bridge.tool_handler = None
        task = rt.resume(task["id"])
        self.assertEqual(task["status"], "completed")
        # First step not repeated.
        self.assertEqual(self.bridge.tool_names(),
                         ["list_dir", "read_file"])

    def test_cancel_awaiting_task(self):
        self.bridge.levels["integration_send"] = "C"
        rt = self.runtime()
        task = rt.run({"goal": "ابعت", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "integration_send"}]})
        self.assertEqual(task["status"], "awaiting_approval")
        task = rt.cancel(task["id"])
        self.assertEqual(task["status"], "cancelled")
        task = rt.approve(task["id"], "a", "approve")
        self.assertEqual(task["status"], "cancelled")
        self.assertEqual(self.bridge.tool_calls, [])


class TestRecovery(RuntimeCase):
    def test_new_runtime_resumes_without_repeating_completed(self):
        self.bridge.levels["integration_send"] = "C"
        rt = self.runtime()
        task = rt.run({"goal": "ابعت", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir"},
            {"id": "b", "tool": "integration_send", "depends_on": ["a"]},
        ]})
        self.assertEqual(task["status"], "awaiting_approval")
        # Simulate a bridge restart: brand-new runtime, same state dir.
        rt2 = self.runtime()
        task = rt2.approve(task["id"], "b", True)
        self.assertEqual(task["status"], "completed")
        self.assertEqual(self.bridge.tool_names(),
                         ["list_dir", "integration_send"])

    def test_crash_recovery_via_new_runtime(self):
        rt = self.runtime()
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir"},
            {"id": "b", "tool": "read_file", "depends_on": ["a"]},
        ]})
        self.assertEqual(task["status"], "completed")
        # Rewind the file to a crashed mid-run state.
        path = self.state_dir / "tasks" / f"{task['id']}.json"
        data = json.loads(path.read_text("utf-8"))
        data["status"] = "running"
        data["plan"][1]["status"] = "running"
        data["plan"][1]["result"] = None
        path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        self.bridge.tool_calls.clear()
        rt2 = self.runtime()
        recovered = rt2.recover()
        self.assertIn(task["id"], recovered["recovered"])
        self.assertEqual(rt2.get_task(task["id"])["status"], "resumable")
        task = rt2.resume(task["id"])
        self.assertEqual(task["status"], "completed")
        self.assertEqual(self.bridge.tool_names(), ["read_file"])


class TestSanitisation(RuntimeCase):
    SECRET = "sk-testsecretvalue123456"
    PASSWORD = "hunter2secret"

    def test_secrets_and_reasoning_never_stored_or_returned(self):
        self.bridge.rag_items = [(9.0, {
            "id": "r1", "title": "t",
            "text": f"token={self.SECRET} وملحوظة عادية"})]

        def handler(messages, label):
            return {"content": (f"النتيجة password={self.PASSWORD} "
                                f"والمفتاح {self.SECRET} "
                                "<think>تفكير داخلي سري</think> تمام"),
                    "reasoning_content": "سلسلة تفكير لا تُحفظ",
                    "finish_reason": "stop",
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                    "latency_s": 0.0, "waited_s": 0.0}

        self.bridge.gemma_handler = handler
        rt = self.runtime()
        task = rt.run({"goal": f"عامل ايه password={self.PASSWORD}"})
        blob = json.dumps(task, ensure_ascii=False)
        dash = json.dumps(rt.dashboard(), ensure_ascii=False)
        on_disk = (self.state_dir / "tasks" / f"{task['id']}.json") \
            .read_text("utf-8")
        for surface in (blob, dash, on_disk):
            self.assertNotIn(self.SECRET, surface)
            self.assertNotIn(self.PASSWORD, surface)
            self.assertNotIn("reasoning_content", surface)
            self.assertNotIn("سلسلة تفكير", surface)
            self.assertNotIn("تفكير داخلي", surface)
        self.assertIn("[REDACTED]", blob)

    def test_redact_text_shapes(self):
        samples = [
            "key ghp_abcdefgh12345678 end",
            "Authorization: Bearer abcdefgh12345678",
            "api_key: abcdef123456",
            "كلمة السر: abcdef123456",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signaturepart",
        ]
        for sample in samples:
            out = cog.redact_text(sample)
            self.assertIn("[REDACTED]", out, sample)
        self.assertEqual(cog.redact_text("نص عادي بلا أسرار"),
                         "نص عادي بلا أسرار")


class TestFlexibleShapes(RuntimeCase):
    def test_permission_string_and_bool_shapes(self):
        for verdict, expected in (("allow", "completed"),
                                  (True, "completed"),
                                  (False, "awaiting_approval"),
                                  ("approval_required level C",
                                   "awaiting_approval"),
                                  ("denied", "failed")):
            with self.subTest(verdict=verdict):
                callbacks = self.bridge.callbacks()
                callbacks["permission_check"] = lambda *a, **k: verdict
                rt = cog.CognitiveRuntime(
                    callbacks,
                    state_dir=str(self.state_dir / str(abs(hash(str(verdict))))),
                    env={})
                task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
                    {"id": "a", "tool": "list_dir"}]})
                if verdict == "denied":
                    # Denied is not repairable: no repair round, task fails.
                    self.assertEqual(task["plan"][0]["status"], "denied")
                    self.assertEqual(task["usage"]["verify_rounds"], 0)
                self.assertEqual(task["status"], expected)

    def test_tool_dict_result_and_error_dict(self):
        self.bridge.tool_handler = lambda t, a, n: (
            {"ok": True, "result": "dict result"} if t == "list_dir"
            else {"ok": False, "error": "dict failure"})
        rt = self.runtime()
        task = rt.run({"goal": "نفذ", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "list_dir"},
            {"id": "b", "tool": "read_file", "retries": 0,
             "depends_on": ["a"]},
        ]})
        self.assertEqual(task["plan"][0]["result"], "dict result")
        self.assertEqual(task["plan"][1]["status"], "failed")
        self.assertIn("dict failure", task["plan"][1]["error"])

    def test_dashboard_pending_approval_has_no_args(self):
        self.bridge.levels["integration_send"] = "C"
        rt = self.runtime()
        rt.run({"goal": "ابعت", "budget": "DEEP", "plan": [
            {"id": "a", "tool": "integration_send",
             "args": {"to": "someone", "body": "private body text"}}]})
        dash = json.dumps(rt.dashboard(), ensure_ascii=False)
        self.assertNotIn("private body text", dash)
        self.assertIn("integration_send", dash)

    def test_validate_plan_errors(self):
        steps, errors = cog.validate_plan(
            [{"id": "a", "tool": "list_dir"},
             {"id": "a", "tool": "list_dir"}], "DEEP", "t")
        self.assertEqual(steps, [])
        self.assertTrue(any("duplicate" in e for e in errors))
        steps, errors = cog.validate_plan(
            [{"id": "a", "tool": "list_dir", "depends_on": ["nope"]}],
            "DEEP", "t")
        self.assertTrue(any("unknown" in e for e in errors))
        steps, errors = cog.validate_plan(
            [{"id": "a", "tool": "bad tool!", "args": []}], "DEEP", "t")
        self.assertTrue(errors)


if __name__ == "__main__":
    unittest.main()
