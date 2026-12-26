"""HTTP integration tests for the merged bridge (PHASE 10-A).

Runs the real merged peacock_bridge.py as a subprocess on a free loopback
port, with the three cognitive modules copied beside it (the deployment
layout), all state dirs in a temp folder, and a local mock model upstream
via MYTHOS_URL. No laptop, no real model, no real settings are touched.

    python3 -m unittest test_cognitive_integration -v
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BUILD = Path(__file__).resolve().parent
FAKE_SECRET = "FAKESECRET123"
FAKE_REPO_PASSWORD = "Tr0ub4dorXyzzy9"
HIDDEN_THOUGHT = "hidden-thought-value"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class MockUpstream:
    """Minimal OpenAI-shaped model upstream. Records every chat request."""

    def __init__(self):
        self.requests = []
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _json(self, code, payload):
                body = json.dumps(payload, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path.startswith("/v1/models"):
                    self._json(200, {"data": [{
                        "id": "unsloth/gemma-4-12b-it-GGUF", "loaded": True}]})
                else:
                    self._json(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    payload = json.loads(raw or b"{}")
                except json.JSONDecodeError:
                    payload = {}
                with outer.lock:
                    outer.requests.append(payload)
                blob = json.dumps(payload, ensure_ascii=False)
                if "ASSEMBLED CONTEXT PACK" in blob:
                    content = "نتيجة الإثراء جاهزة"
                else:
                    content = ("إجابة النموذج التجريبية "
                               f"password={FAKE_SECRET} "
                               f"reasoning_content={HIDDEN_THOUGHT}")
                self._json(200, {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion",
                    "model": "mock",
                    "choices": [{
                        "index": 0,
                        "message": {"role": "assistant", "content": content,
                                    "reasoning_content": HIDDEN_THOUGHT},
                        "finish_reason": "stop",
                    }],
                    "usage": {"prompt_tokens": 21, "completion_tokens": 9,
                              "total_tokens": 30},
                })

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def chat_count(self):
        with self.lock:
            return len(self.requests)

    def last_request_blob(self):
        with self.lock:
            return json.dumps(self.requests[-1], ensure_ascii=False)


class BridgeProcess:
    """The merged bridge in a temp runtime dir with isolated state."""

    def __init__(self, mock, cognitive="1", modules=True, seed=None):
        self.mock = mock
        self.cognitive = cognitive
        self.modules = modules
        self.seed = seed
        self.tmp = Path(tempfile.mkdtemp(prefix="peacock-cog-it-"))
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc = None
        self.log_path = self.tmp / "bridge-process.log"

    def __enter__(self):
        runtime = self.tmp / "runtime"
        runtime.mkdir(parents=True)
        shutil.copy2(BUILD / "peacock_bridge.py", runtime / "peacock_bridge.py")
        if self.modules:
            for name in ("peacock_cognitive.py", "peacock_cognitive_rag.py",
                         "peacock_cognitive_security.py"):
                shutil.copy2(BUILD / name, runtime / name)
        for sub in ("home", "cog_state", "memory", "eco", "projects",
                    "agent", "rag", "work"):
            (self.tmp / sub).mkdir(parents=True, exist_ok=True)
        (self.tmp / "rag" / "rag_chunks.jsonl").write_text(json.dumps({
            "id": "test-booking", "source": "test",
            "title": "منع الحجز المزدوج booking",
            "tags": "booking حجز idempotency",
            "text": "منع الحجز المزدوج يكون بمفتاح idempotency وقفل على "
                    "الموعد قبل تأكيد الحجز.",
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        (self.tmp / "memory" / "memory.jsonl").write_text(json.dumps({
            "id": "mem-test-1", "text": "المستخدم يفضّل منع الحجز المزدوج "
                                       "في أنظمة الحجز",
            "category": "long", "kind": "fact", "tags": "حجز booking",
            "ts": "2026-12-26T00:00:00",
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        if self.seed:
            self.seed(self.tmp)

        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("PEACOCK_", "MYTHOS_"))
               and k not in ("PYTHONPATH", "GITHUB_TOKEN", "GH_TOKEN")}
        env.update({
            "HOME": str(self.tmp / "home"),
            "PEACOCK_BRIDGE_PORT": str(self.port),
            "PEACOCK_USER_HOME": str(self.tmp / "home"),
            "PEACOCK_COGNITIVE": self.cognitive,
            "PEACOCK_COG_STATE_DIR": str(self.tmp / "cog_state"),
            "PEACOCK_MEMORY_DIR": str(self.tmp / "memory"),
            "PEACOCK_ECO_DIR": str(self.tmp / "eco"),
            "PEACOCK_PROJECTS_DIR": str(self.tmp / "projects"),
            "PEACOCK_AGENT_DIR": str(self.tmp / "agent"),
            "PEACOCK_RAG_DIR": str(self.tmp / "rag"),
            "PEACOCK_BRIDGE_TOKEN_FILE": str(self.tmp / "home" / "bridge-token"),
            "PEACOCK_WARM_ON_START": "0",
            "PEACOCK_SCHEDULER_POLL": "3600",
            "PEACOCK_BG_WORKERS": "1",
            "MYTHOS_URL": f"http://127.0.0.1:{self.mock.port}",
            "MYTHOS_API_KEY": "",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        self._log = open(self.log_path, "ab")
        log = self._log
        self.proc = subprocess.Popen(
            [sys.executable, str(runtime / "peacock_bridge.py")],
            cwd=str(runtime), env=env, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(
                    "bridge exited early:\n"
                    + self.log_path.read_text(encoding="utf-8",
                                              errors="replace")[-3000:])
            try:
                status, _headers, _raw, _data = self.request("GET", "/health")
                if status == 200:
                    return self
            except OSError:
                pass
            time.sleep(0.1)
        raise RuntimeError("bridge did not answer /health in 20s:\n"
                           + self.log_path.read_text(
                               encoding="utf-8", errors="replace")[-3000:])

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if getattr(self, "_log", None):
            self._log.close()
        shutil.rmtree(self.tmp, ignore_errors=True)
        return False

    def request(self, method, path, payload=None, headers=None, raw_body=None):
        data = raw_body
        hdrs = dict(headers or {})
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode()
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + path, data=data,
                                     method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, dict(resp.headers), raw, _maybe_json(raw)
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", errors="replace")
            return err.code, dict(err.headers), raw, _maybe_json(raw)


def _maybe_json(raw):
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


class TestCognitiveIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mock = MockUpstream().start()
        cls.bridge = BridgeProcess(cls.mock).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.bridge.__exit__()
        cls.mock.stop()

    def assert_clean(self, raw):
        self.assertNotIn(FAKE_SECRET, raw)
        self.assertNotIn(FAKE_REPO_PASSWORD, raw)
        self.assertNotIn(HIDDEN_THOUGHT, raw)
        self.assertNotIn("reasoning_content", raw)

    def test_01_health_has_cognitive_and_endpoints(self):
        status, _h, raw, data = self.bridge.request("GET", "/health")
        self.assertEqual(status, 200)
        cog = data["cognitive"]
        self.assertTrue(cog["available"])
        self.assertEqual(cog["version"], "1.0.0")
        self.assertIsInstance(cog["active_tasks"], int)
        for endpoint in ("/cognitive/run", "/cognitive/resume",
                         "/cognitive/approve", "/cognitive/cancel",
                         "/cognitive/task?id=", "/cognitive/tasks",
                         "/cognitive/dashboard", "/cognitive/budget"):
            self.assertIn(endpoint, data["endpoints"])
        self.assert_clean(raw)

    def test_02_quick_model_run_sanitized(self):
        status, _h, raw, data = self.bridge.request("POST", "/cognitive/run", {
            "goal": f"عامل ايه password={FAKE_SECRET}",
            "budget": "QUICK",
        })
        self.assertEqual(status, 200, raw)
        task = data["task"]
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["budget"], "QUICK")
        self.assertIn("إجابة النموذج التجريبية", task["result"])
        self.assertEqual(task["usage"]["model_calls"], 1)
        self.assert_clean(raw)
        status, _h, raw, data = self.bridge.request(
            "GET", f"/cognitive/task?id={task['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(data["task"]["id"], task["id"])
        self.assert_clean(raw)
        state_blob = "".join(
            p.read_text(encoding="utf-8", errors="replace")
            for p in (self.bridge.tmp / "cog_state").rglob("*")
            if p.is_file())
        self.assert_clean(state_blob)

    def test_03_read_tool_plan_no_model_call(self):
        note = self.bridge.tmp / "work" / "note.txt"
        note.write_text("محتوى الملف التجريبي", encoding="utf-8")
        before = self.mock.chat_count()
        status, _h, raw, data = self.bridge.request("POST", "/cognitive/run", {
            "goal": "اقرأ الملف",
            "budget": "QUICK",
            "plan": [{"id": "s1", "title": "read", "tool": "read_file",
                      "args": {"path": str(note)}}],
        })
        self.assertEqual(status, 200, raw)
        task = data["task"]
        self.assertEqual(task["status"], "completed")
        self.assertIn("محتوى الملف التجريبي", task["result"])
        self.assertEqual(self.mock.chat_count(), before)

    def test_04_level_c_parks_then_approve_completes(self):
        target = self.bridge.tmp / "work" / "existing.txt"
        target.write_text("old", encoding="utf-8")
        status, _h, raw, data = self.bridge.request("POST", "/cognitive/run", {
            "goal": "عدّل الملف الموجود",
            "budget": "QUICK",
            "approved": True,  # must be stripped: no self-approval
            "plan": [{"id": "s1", "title": "write", "tool": "write_file",
                      "approved": True, "explicit_approved": True,
                      "args": {"path": str(target), "content": "new"}}],
        })
        self.assertEqual(status, 200, raw)
        task = data["task"]
        self.assertEqual(task["status"], "awaiting_approval")
        self.assertEqual(task["pending_approval"]["level"], "C")
        self.assertEqual(target.read_text(encoding="utf-8"), "old")
        # Resume without an approval decision must not bypass the gate.
        status, _h, raw, data = self.bridge.request(
            "POST", "/cognitive/resume", {"id": task["id"], "approved": True})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["task"]["status"], "awaiting_approval")
        self.assertEqual(target.read_text(encoding="utf-8"), "old")
        # The explicit approve endpoint completes the same step.
        status, _h, raw, data = self.bridge.request(
            "POST", "/cognitive/approve",
            {"id": task["id"], "step_id": "s1", "decision": True})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["task"]["status"], "completed")
        self.assertEqual(target.read_text(encoding="utf-8"), "new")

    def test_05_cancel_then_resume_stays_cancelled(self):
        target = self.bridge.tmp / "work" / "cancel-me.txt"
        target.write_text("old", encoding="utf-8")
        status, _h, raw, data = self.bridge.request("POST", "/cognitive/run", {
            "goal": "عدّل ثم ألغِ",
            "budget": "QUICK",
            "plan": [{"id": "s1", "title": "write", "tool": "write_file",
                      "args": {"path": str(target), "content": "new"}}],
        })
        self.assertEqual(status, 200, raw)
        task_id = data["task"]["id"]
        self.assertEqual(data["task"]["status"], "awaiting_approval")
        status, _h, raw, data = self.bridge.request(
            "POST", "/cognitive/cancel", {"id": task_id})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["task"]["status"], "cancelled")
        status, _h, raw, data = self.bridge.request(
            "POST", "/cognitive/resume", {"id": task_id})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["task"]["status"], "cancelled")
        self.assertEqual(target.read_text(encoding="utf-8"), "old")

    def test_06_dashboard_budget_tasks_clean(self):
        status, _h, raw, data = self.bridge.request("GET", "/cognitive/budget")
        self.assertEqual(status, 200, raw)
        self.assertIn("QUICK", data["budget"]["levels"])
        status, _h, raw, data = self.bridge.request(
            "GET", "/cognitive/budget?level=QUICK")
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["budget"]["limits"]["model_calls"], 1)
        status, _h, raw, data = self.bridge.request(
            "GET", "/cognitive/tasks?limit=50")
        self.assertEqual(status, 200, raw)
        self.assertGreaterEqual(data["count"], 1)
        self.assert_clean(raw)
        status, _h, raw, data = self.bridge.request(
            "GET", "/cognitive/dashboard")
        self.assertEqual(status, 200, raw)
        dash = data["dashboard"]
        self.assertEqual(dash["modules"],
                         {"core": True, "rag": True, "security": True})
        self.assertIn("by_status", dash)
        self.assert_clean(raw)
        status, headers, raw, _data = self.bridge.request(
            "GET", "/cognitive/dashboard?format=html")
        self.assertEqual(status, 200, raw)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("لوحة Peacock Cognitive Runtime", raw)
        self.assert_clean(raw)

    def test_07_enrichment_context_repo_security(self):
        repo = self.bridge.tmp / "work" / "repo"
        repo.mkdir(parents=True)
        (repo / "booking.py").write_text(
            "def book_room(room_id):\n"
            "    return {'booked': room_id}\n"
            f"password = \"{FAKE_REPO_PASSWORD}\"\n"
            "value = eval('1+1')\n",
            encoding="utf-8")
        (repo / "test_booking.py").write_text(
            "from booking import book_room\n\n"
            "def test_book_room():\n"
            "    assert book_room(1)['booked'] == 1\n",
            encoding="utf-8")
        status, _h, raw, data = self.bridge.request("POST", "/cognitive/run", {
            "goal": "راجع حجز booking في المستودع",
            "budget": "QUICK",
            "enrich_context": True,
            "repo_path": str(repo),
            "security_review": True,
        })
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["task"]["status"], "completed")
        enrichment = data["enrichment"]
        self.assertTrue(enrichment["context_pack"]["available"])
        self.assertIn("sections", enrichment["context_pack"])
        self.assertGreaterEqual(enrichment["repo"]["summary"]["files"], 2)
        relevant = [f["path"] for f in enrichment["repo"]["relevant_files"]]
        self.assertIn("booking.py", relevant)
        self.assertGreaterEqual(enrichment["security_review"]["total"], 1)
        self.assert_clean(raw)
        blob = self.mock.last_request_blob()
        self.assertIn("ASSEMBLED CONTEXT PACK", blob)
        self.assertIn("SECURITY REVIEW", blob)
        self.assertNotIn(FAKE_REPO_PASSWORD, blob)

    def test_08_validation_unknown_and_size(self):
        cases = [
            ("POST", "/cognitive/run", {}, 400),
            ("POST", "/cognitive/run",
             {"goal": "x", "budget": "HUGE"}, 400),
            ("POST", "/cognitive/run",
             {"goal": "x", "plan": [{"tool": "no_such_tool", "args": {}}]},
             400),
            ("GET", "/cognitive/task", None, 400),
            ("GET", "/cognitive/task?id=cog-missing", None, 404),
            ("GET", "/cognitive/nope", None, 404),
            ("POST", "/cognitive/approve", {"id": "cog-missing"}, 404),
            ("POST", "/cognitive/cancel", {}, 400),
        ]
        for method, path, payload, expected in cases:
            status, _h, raw, _data = self.bridge.request(method, path, payload)
            self.assertEqual(status, expected, f"{method} {path}: {raw}")
        big = json.dumps({"goal": "x" * 600_000}).encode()
        status, _h, raw, _data = self.bridge.request(
            "POST", "/cognitive/run", raw_body=big,
            headers={"Content-Type": "application/json"})
        self.assertEqual(status, 413, raw)

    def test_09_guard_not_exempt_for_cognitive(self):
        # A Cloudflare-tunnel-shaped request must present the bridge token
        # on /cognitive/* exactly like every other guarded route.
        headers = {"Cf-Connecting-Ip": "203.0.113.7", "Cf-Ray": "test"}
        status, _h, raw, _data = self.bridge.request(
            "GET", "/cognitive/dashboard", headers=headers)
        self.assertEqual(status, 401, raw)
        status, _h, raw, _data = self.bridge.request(
            "POST", "/cognitive/run", {"goal": "x", "budget": "QUICK"},
            headers=headers)
        self.assertEqual(status, 401, raw)


class TestCognitiveDisabledAndRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mock = MockUpstream().start()

    @classmethod
    def tearDownClass(cls):
        cls.mock.stop()

    def test_disabled_env_503_and_health_and_chat_ok(self):
        with BridgeProcess(self.mock, cognitive="0") as bridge:
            status, _h, raw, data = bridge.request("GET", "/health")
            self.assertEqual(status, 200, raw)
            self.assertFalse(data["cognitive"]["available"])
            self.assertIsNone(data["cognitive"]["version"])
            self.assertEqual(data["cognitive"]["active_tasks"], 0)
            for method, path, payload in (
                    ("POST", "/cognitive/run", {"goal": "x"}),
                    ("GET", "/cognitive/dashboard", None),
                    ("GET", "/cognitive/budget", None),
                    ("GET", "/cognitive/tasks", None)):
                status, _h, raw, _data = bridge.request(method, path, payload)
                self.assertEqual(status, 503, f"{method} {path}: {raw}")
            # The existing chat path is untouched when cognitive is off.
            status, _h, raw, data = bridge.request(
                "POST", "/v1/chat/completions", {
                    "model": "peacock-mythos-4.4",
                    "messages": [{"role": "user", "content": "hello mock"}],
                    "max_tokens": 64,
                })
            self.assertEqual(status, 200, raw)
            self.assertIn("choices", data)

    def test_missing_module_503_and_health_ok(self):
        with BridgeProcess(self.mock, modules=False) as bridge:
            status, _h, raw, data = bridge.request("GET", "/health")
            self.assertEqual(status, 200, raw)
            self.assertFalse(data["cognitive"]["available"])
            status, _h, raw, _data = bridge.request(
                "POST", "/cognitive/run", {"goal": "x", "budget": "QUICK"})
            self.assertEqual(status, 503, raw)

    def test_recovery_at_boot_then_resume(self):
        def seed(tmp):
            tasks = tmp / "cog_state" / "tasks"
            tasks.mkdir(parents=True, exist_ok=True)
            step = {
                "id": "s1", "title": "answer", "kind": "model", "tool": None,
                "args": {}, "depends_on": [], "timeout_s": 180, "retries": 1,
                "verify": {"required": False}, "status": "running",
                "attempts": 1, "idempotency_key": "cog-recover1:s1",
                "approved": False, "explicit_approved": False,
                "result": None, "error": None,
                "started_at": time.time(), "finished_at": None,
            }
            task = {
                "id": "cog-recover1", "version": "1.0.0",
                "goal": "سؤال مسترد بعد إعادة التشغيل", "budget": "QUICK",
                "budget_forced": True,
                "limits": {"model_calls": 1, "max_tokens_per_call": 512,
                           "tool_calls": 2, "wall_s": 60, "retries": 1,
                           "verify_rounds": 1},
                "status": "running", "phase": "executing", "priority": 5,
                "depends_on": [], "deadline": None, "source": "cognitive",
                "refs": {}, "available_tools": [],
                "created_at": time.time(), "updated_at": time.time(),
                "started_at": time.time(), "finished_at": None,
                "context": {"items": [], "sections": [], "errors": []},
                "plan": [step], "steps": [step], "evidence": [],
                "approvals": [], "pending_approval": None,
                "usage": {"model_calls": 0, "tool_calls": 0, "retries": 0,
                          "verify_rounds": 0, "wall_s": 0.0,
                          "queue_wait_s": 0.0, "prompt_tokens": 0,
                          "completion_tokens": 0},
                "verify": None, "summary": "", "result": "", "error": None,
                "resume_from": None,
            }
            (tasks / "cog-recover1.json").write_text(
                json.dumps(task, ensure_ascii=False), encoding="utf-8")

        with BridgeProcess(self.mock, seed=seed) as bridge:
            deadline = time.time() + 10
            status_value = None
            while time.time() < deadline:
                status, _h, raw, data = bridge.request(
                    "GET", "/cognitive/task?id=cog-recover1")
                if status == 200:
                    status_value = data["task"]["status"]
                    if status_value == "resumable":
                        break
                time.sleep(0.1)
            self.assertEqual(status_value, "resumable")
            status, _h, raw, data = bridge.request(
                "POST", "/cognitive/resume", {"id": "cog-recover1"})
            self.assertEqual(status, 200, raw)
            self.assertEqual(data["task"]["status"], "completed")


if __name__ == "__main__":
    unittest.main()
