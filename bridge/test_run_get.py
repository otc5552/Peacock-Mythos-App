"""GET /run: one command, one answer, behind the same door.

The browser needs a way to run a command through the tunnel, and a browser
cannot POST. This route exists so one URL serves the app and a browser, without
being a softer door than the queue: it sits behind the same _guard (token for
anything not loopback, and for every Cloudflare request), it uses the same deny
list, it takes one command and one timeout, and it writes every call to the
audit with its outcome.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import peacock_bridge as pb  # noqa: E402

CHECKS = 0


def ok(cond, what):
    global CHECKS
    assert cond, what
    CHECKS += 1


def check_spec():
    ok(pb.run_get_spec("/run?token=x&cmd=echo+hi&timeout=30") == ("echo hi", 30),
       "the command and timeout were not read")
    ok(pb.run_get_spec("/run?cmd=") == ("", 120), "an empty command did not come back empty")
    ok(pb.run_get_spec("/run?cmd=echo+hi&timeout=9999")[1] == 300, "the timeout was not capped")
    ok(pb.run_get_spec("/run?cmd=echo+hi&timeout=abc")[1] == 120, "a bad timeout was not defaulted")
    ok(len(pb.run_get_spec("/run?cmd=" + "a" * 9000)[0]) <= 4000, "the command was not capped")


def check_deny_list_applies():
    denied = pb.hard_deny("laptop_shell", {"command": "del /q /s C:\\"}, source="run-get")
    ok(bool(denied), "a destructive command passed the deny list on this path")


def check_async_jobs():
    """A slow command hands back an id at once and the result is fetched after."""
    import time as _t
    jid = pb.run_job_start("echo async-hi", 20)
    ok(jid.startswith("run-"), "the job id does not look like one")
    first = pb.run_job_get(jid)
    ok(first is not None, "the job was not stored")
    deadline = _t.time() + 15
    while first["status"] == "running" and _t.time() < deadline:
        _t.sleep(0.2)
        first = pb.run_job_get(jid)
    ok(first["status"] == "done", "the job never finished: %s" % first["status"])
    ok("async-hi" in first["stdout"], "the output was not kept")
    ok(pb.run_job_get("run-doesnotexist") is None, "an unknown job returned a record")


def check_route_is_wired_and_guarded():
    src = (Path(__file__).resolve().parent / "peacock_bridge.py").read_text(encoding="utf-8")
    ok('elif _route == "/run":' in src, "the /run route is not registered")
    ok("def _run_get(self):" in src, "the handler is missing")
    ok("RUN-GET" in src, "the calls are not audited")
    ok('hard_deny("laptop_shell", {"command": cmd}, source="run-get")' in src,
       "the handler does not use the same deny list as the queue")
    ok("if not self._guard(exempt=_route in" in src, "do_GET does not guard before routing")


if __name__ == "__main__":
    failed = 0
    for check in (check_spec, check_deny_list_applies, check_async_jobs,
                  check_route_is_wired_and_guarded):
        try:
            check()
            print("PASS %s" % check.__name__)
        except Exception as exc:
            failed += 1
            print("FAIL %s: %s: %s" % (check.__name__, type(exc).__name__, exc))
    print("%d/%d passed" % (4 - failed, 4))
    sys.exit(1 if failed else 0)
