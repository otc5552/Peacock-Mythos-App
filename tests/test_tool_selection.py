"""Pin the tool selector: it must stay above 90% on the held-out sentences.

Run: python3 tests/test_tool_selection.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bridge"))
import peacock_bridge as pb  # noqa: E402


def accuracy(name):
    path = Path(__file__).with_name(name)
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    ok = 0
    misses = []
    for row in rows:
        got = pb.select_tools(row["prompt"])
        if got and got[0] == row["tool"]:
            ok += 1
        else:
            misses.append((row["prompt"], row["tool"], got[0] if got else "(none)"))
    return ok, len(rows), misses


def main():
    failed = 0
    for name in ("tool_selection_heldout.jsonl", "tool_selection_fresh.jsonl",
                 "tool_selection_unseen.jsonl"):
        ok, total, misses = accuracy(name)
        pct = 100.0 * ok / total if total else 0.0
        print("%-32s %d/%d = %.1f%%" % (name, ok, total, pct))
        for prompt, want, got in misses[:5]:
            print("   miss: %-45s want=%-18s got=%s" % (prompt[:45], want, got))
        if pct < 90.0:
            failed += 1
    # a sentence with no tool at all must not invent one
    assert pb.select_tools("") == []
    print("PASS" if not failed else "FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
