"""Cloning: the request, the spec gate, the clean-room rule.

"اعمللي تطبيق زي ده" has to land on a real project tool, the one-page spec has
to exist before any code slice is planned, and the tool itself has to refuse a
request to copy the original app's code, name, logo or content.

Runs with plain python3:  python3 test_clone.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import peacock_bridge as pb  # noqa: E402

CHECKS = 0


def ok(cond, what):
    global CHECKS
    assert cond, what
    CHECKS += 1


def check_routing():
    for text in ("اعمللي تطبيق زي ده لعميل",
                 "عايز تطبيق حجز مواعيد",
                 "اعمللي أبلكيشن للمخزن",
                 "clone this app for my shop"):
        got = pb._agent_preroute(text)
        ok(got and got[0] == "project_create", "did not route: %s" % text)
    # A file request is still a file, not a project.
    got = pb._agent_preroute("اعمللي ملف تقرير")
    ok(got and got[0] == "create_document", "a document request got rerouted")


def check_levels():
    ok(pb.permission_classify("project_create", {"goal": "x"}) == "B",
       "project_create should run without a card")
    ok(pb.permission_classify("project_list", {}) == "A", "project_list should be read-only")


def check_clean_room():
    ok(pb.clean_room_violation("انسخ الكود بتاع التطبيق ده") is True,
       "copying the original code was allowed")
    ok(pb.clean_room_violation("copy the source code of this app") is True,
       "english copy request was allowed")
    ok(pb.clean_room_violation("اعمللي تطبيق زي ده لعميل") is False,
       "a clean-room rebuild was refused")


def check_spec_gate():
    """project_create writes spec.md before anything is planned."""
    tmp = tempfile.mkdtemp()
    old = pb.PROJECTS_DIR
    pb.PROJECTS_DIR = Path(tmp)
    try:
        status, body = pb.project_create({"goal": "تطبيق حجز مواعيد لعيادة",
                                          "title": "مواعيد"})
        ok(status == 201, "project_create refused a clean goal: %s" % body)
        pid = body["project"]["id"]
        spec = Path(tmp) / pid / "spec.md"
        ok(spec.exists(), "no spec.md was written before planning")
        text = spec.read_text(encoding="utf-8")
        ok("## The job" in text and "## Screens" in text and "## Flow" in text,
           "the spec is missing a section")
        ok("never its code" in text, "the spec does not carry the clean-room rule")
        state = json.loads((Path(tmp) / pid / "state.json").read_text(encoding="utf-8"))
        ok(state.get("clean_room") is True, "state does not mark the project clean-room")
        ok(bool(state.get("spec")), "state does not keep the spec")

        status, body = pb.project_create({"goal": "انسخ الكود بتاع التطبيق ده"})
        ok(status == 403, "a copy-the-code goal was not refused: %s" % body)
    finally:
        pb.PROJECTS_DIR = old


if __name__ == "__main__":
    check_routing()
    check_levels()
    check_clean_room()
    check_spec_gate()
    print("clone tests: %d checks passed" % CHECKS)
