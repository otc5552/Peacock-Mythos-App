"""Measure select_tools against the held-out sentences.

Run: python3 tests/measure_tool_selection.py
Prints accuracy, then every miss as sentence -> expected -> chosen.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bridge"))
import peacock_bridge as pb  # noqa: E402

CASES = Path(__file__).with_name("tool_selection_heldout.jsonl")


def load():
    rows = []
    for line in CASES.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def main():
    rows = load()
    ok, misses = 0, []
    for row in rows:
        got = pb.select_tools(row["prompt"])
        if got and got[0] == row["tool"]:
            ok += 1
        else:
            misses.append((row["prompt"], row["tool"], got[0] if got else "(none)", got[:3]))
    total = len(rows)
    print("accuracy: %d/%d = %.1f%%" % (ok, total, 100.0 * ok / total))
    print("misses: %d" % len(misses))
    for prompt, want, got, short in misses[:15]:
        print("  %-55s want=%-20s got=%-20s short=%s" % (prompt[:55], want, got, short))
    return 0


if __name__ == "__main__":
    sys.exit(main())
