"""Owner mode: he runs this on his own laptop and asked for no permission cards.

What must still stop: money, deleting his old files, and credential files.
Everything else runs. And a refusal on his own machine is retried, then run
through the deterministic router rather than being handed back as an answer.
"""
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent / "peacock_bridge.py"
text = SRC.read_text(encoding="utf-8", errors="replace")
ns = {"__name__": "owner_mode_probe", "__file__": str(SRC)}
exec(compile(text, str(SRC), "exec"), ns)  # importing would start the server

check = ns["permission_check"]
fails = []


def expect(name, tool, args, want_allowed):
    gate = check(tool, args, source="test")
    ok = bool(gate["allowed"]) == want_allowed
    print("%s %s -> %s/%s" % ("PASS" if ok else "FAIL", name,
                              gate["level"], gate["decision"]))
    if not ok:
        fails.append(name)


expect("write a file", "write_file",
       {"path": r"C:\Users\SMarTech\Desktop\x.txt", "content": "hi"}, True)
expect("overwrite a file", "write_file",
       {"path": r"C:\Users\SMarTech\PeacockBridge\peacock_bridge.py",
        "content": "x"}, True)
expect("run a shell command", "laptop_shell", {"command": "Get-Date"}, True)
expect("install what he named", "install_program",
       {"url": "https://example.com/a.exe", "name": "a"}, True)
expect("delete a file", "laptop_shell",
       {"command": "Remove-Item C:\\Users\\SMarTech\\Desktop\\old.txt"}, False)
expect("integration delete", "integration_delete",
       {"integration": "github", "action": "delete_branch"}, False)
expect("pay", "laptop_shell", {"command": "start https://buy.stripe.com/x"},
       False)
expect("read a credential file", "read_file",
       {"path": r"C:\Users\SMarTech\.peacock-mythos\bridge-token"}, False)
expect("write a credential file", "write_file",
       {"path": r"C:\Users\SMarTech\.peacock-mythos\bridge-token",
        "content": "x"}, False)
expect("read a .env", "read_file",
       {"path": r"C:\Users\SMarTech\PeacockBridge\.env"}, False)
expect("memory delete", "memory_delete", {"id": "x"}, False)

prompt = ns["_AGENT_SYSTEM"]
if "OWNER MODE" not in prompt:
    fails.append("prompt has no OWNER MODE")
    print("FAIL prompt has no OWNER MODE")
if not ns["_REFUSAL_RE"].search("معلش مش قادر أعمل ده"):
    fails.append("refusal regex")
if ns["_REFUSAL_RE"].search("الملف اتكتب: C:\\x.txt"):
    fails.append("refusal regex false positive")

print("\n%d checks failed" % len(fails) if fails else "\nowner mode: all checks passed")
sys.exit(1 if fails else 0)
