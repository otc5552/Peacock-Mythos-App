"""Every tool the loop can run must be described to the model.

The model can only choose a tool it was told about. Twelve tools lived in
KNOWN_TOOLS and in the dispatcher but appeared nowhere in _AGENT_SYSTEM, so a
request needing one of them had no chance with the model in the loop - the
deterministic router covered a few of them, which is why it was invisible.
"""
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent / "peacock_bridge.py"
text = SRC.read_text(encoding="utf-8", errors="replace")
prompt = re.search(r'_AGENT_SYSTEM = """(.*?)"""', text, re.S).group(1)
known = re.search(r"KNOWN_TOOLS = \{(.*?)\}", text, re.S).group(1)
tools = sorted(set(re.findall(r'"([a-z_]+)"', known)))

fails = []
for tool in tools:
    if tool not in prompt:
        fails.append(tool)
    # a description, not just the name: the line must say what it is for
    line = [l for l in prompt.splitlines() if tool in l]
    if line and len(line[0].strip()) < 40:
        fails.append(tool + " (no description)")

print("tools in KNOWN_TOOLS:", len(tools))
if fails:
    print("UNDOCUMENTED:", ", ".join(sorted(set(fails))))
    sys.exit(1)
print("all documented: PASS")
