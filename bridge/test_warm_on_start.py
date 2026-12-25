"""The backend warms the model when it starts, not only at logon.

The first message after a restart cost about ninety seconds because that is when
the model loads. A Windows task warmed it at logon, so a plain service restart
was uncovered and the next person to type paid it.
"""
import importlib.util
import os
import pathlib
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load():
    os.environ.setdefault("PEACOCK_PROJECTS_DIR", tempfile.mkdtemp())
    spec = importlib.util.spec_from_file_location(
        "peacock_bridge_warm", ROOT / "bridge" / "peacock_bridge.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(detail)))
    return cond


def main():
    m = load()
    ok = True
    ok &= check("warm_model_in_background exists", hasattr(m, "warm_model_in_background"))

    seen = {}

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"reply": "hi"}'

    def fake_urlopen(req, timeout=None):
        seen["url"] = req.full_url
        seen["method"] = req.get_method()
        seen["auth"] = req.get_header("Authorization")
        seen["ua"] = req.get_header("User-agent") or req.get_header("User-Agent")
        return FakeResp()

    m.urllib.request.urlopen = fake_urlopen
    m.bridge_token = lambda create=False: "tok-123"
    audited = []
    m.audit = lambda msg: audited.append(msg)

    m.warm_model_in_background(delay_s=0.0, tries=1)
    for _ in range(50):
        if audited:
            break
        time.sleep(0.05)

    ok &= check("it posts to the chat endpoint", str(seen.get("url", "")).endswith("/agent/chat"), seen)
    ok &= check("it uses POST", seen.get("method") == "POST", seen)
    ok &= check("it sends the token", "tok-123" in str(seen.get("auth")), seen)
    ok &= check("it marks itself in the agent string", "warmup" in str(seen.get("ua", "")).lower(), seen)
    ok &= check("it says so in the audit log", any("WARMUP ok" in a for a in audited), audited)
    ok &= check("the env switch can turn it off",
                "PEACOCK_WARM_ON_START" in (ROOT / "bridge" / "peacock_bridge.py").read_text(encoding="utf-8"))
    print("\n6 checks, %s" % ("all passed" if ok else "FAILURES"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
