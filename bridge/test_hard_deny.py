#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The four things that never run unattended, whatever the payload says.

Every case here passes approved=True and explicit_approved=True - exactly what
a caller who reached the port would send - and must still be refused.
"""
import importlib.util, os, tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("b", "peacock_bridge.py")
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
b.HOME = Path(tempfile.mkdtemp())
(b.HOME / "PeacockBridge").mkdir(parents=True, exist_ok=True)

CHECKS = 0
def check(cond, label):
    global CHECKS
    CHECKS += 1
    assert cond, label

def refused(tool, args):
    out = b._agent_run_tool(tool, args, approved=True, explicit_approved=True,
                            gate_checked=True, source="test-caller")
    return out.startswith("error: refused"), out

# 1) money
ok, out = refused("laptop_shell", {"command": "start https://shop.example/checkout"})
check(ok and "money" in out, "checkout is refused: " + out)
ok, out = refused("laptop_shell", {"command": "powershell -Command pay-invoice 250"})
check(ok and "money" in out, "pay is refused: " + out)
ok, out = refused("laptop_shell", {"command": "echo card number 4111 1111 1111 1111"})
check(ok and "money" in out, "card details are refused: " + out)

# 2) sending as him
ok, out = refused("integration_send", {"integration": "gmail", "action": "send_email",
                                       "args": {"to": "client@example.com", "body": "hi"}})
check(ok and "send:" in out, "sending as him is refused: " + out)

# 3) deleting outside the work folder
ok, out = refused("laptop_shell", {"command": "del C:\\Users\\SMarTech\\Documents\\tax.pdf"})
check(ok and "delete" in out, "delete outside work is refused: " + out)
ok, out = refused("laptop_shell", {"command": "rm -rf /home/anything"})
check(ok and "delete" in out, "rm outside work is refused: " + out)
ok, out = refused("integration_delete", {"integration": "gmail", "action": "delete_message"})
check(ok and "delete" in out, "integration delete is refused: " + out)

# 4) credentials
ok, out = refused("laptop_shell", {"command": "net user SMarTech NewPass123"})
check(ok and "credentials" in out, "changing a password is refused: " + out)
ok, out = refused("laptop_shell", {"command": "setx GITHUB_TOKEN abc123"})
check(ok and "credentials" in out, "setting a token is refused: " + out)

# and the things that must still run
out = b._agent_run_tool("laptop_shell", {"command": "echo hello"},
                        approved=True, gate_checked=True, source="test-caller")
check(not out.startswith("error: refused"), "a plain command still runs: " + out[:60])
out = b._agent_run_tool("write_file", {"path": "notes.txt", "content": "x"},
                        approved=True, gate_checked=True, source="test-caller")
check(not out.startswith("error: refused"), "a write still runs: " + out[:60])

# a human tapping the card in the app is the one way through
check(b.hard_deny("integration_send", {"integration": "gmail"}, "agent-approve") is None,
      "the app's own approval path is not blocked")

print("ALL HARD-DENY TESTS PASSED (%d checks)" % CHECKS)

# the integration entry point has its own action names, so it is checked there
# too - this is the hole the first version left: a gmail send went through it
for iid, act in (("gmail", "send_email"), ("github", "create_issue"),
                 ("gmail", "delete_message"), ("github", "delete_repo")):
    code, out = b.integration_action({"integration": iid, "action": act,
                                      "approved": True, "explicit_approved": True,
                                      "args": {}})
    check(code == 403 and out["status"] == "refused",
          "%s/%s refused at the integration entry point: %s" % (iid, act, code))
code, out = b.integration_action({"integration": "tasks", "action": "list_tasks",
                                  "args": {}})
check(code != 403, "a read action still goes through")
print("INTEGRATION ENTRY-POINT CHECKS PASSED")
