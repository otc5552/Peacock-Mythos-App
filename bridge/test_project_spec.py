"""The spec on disk has to describe the plan, not sit empty.

Before this, project_create wrote a one-page spec with empty "Screens / Flow /
Data" headings and project_plan never touched it again, so a project folder said
nothing about what it was going to build.
"""
import importlib.util
import json
import os
import pathlib
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load():
    os.environ.setdefault("PEACOCK_PROJECTS_DIR", tempfile.mkdtemp())
    spec = importlib.util.spec_from_file_location(
        "peacock_bridge_spec", ROOT / "bridge" / "peacock_bridge.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(detail)))
    return cond


def main():
    m = load()
    ok = True
    state = {
        "id": "clinic-abc12345",
        "title": "عيادة",
        "goal": "تطبيق حجز عيادة بسيط",
        "slices": [
            {"n": 1, "title": "الجدول", "task": "اعرض المواعيد", "acceptance": "المواعيد ظاهرة",
             "file": "app.py", "test_command": "python app.py", "status": "done"},
            {"n": 2, "title": "الحجز", "task": "احجز ميعاد", "acceptance": "الحجز بيتسجل",
             "file": "book.py", "test_command": None, "status": "pending"},
        ],
    }
    text = m.project_spec_render(state)
    ok &= check("keeps the job", "تطبيق حجز عيادة بسيط" in text, text[:200])
    ok &= check("lists the slices", "**الجدول**" in text and "**الحجز**" in text)
    ok &= check("keeps acceptance", "المواعيد ظاهرة" in text)
    ok &= check("keeps the file", "app.py" in text)
    ok &= check("keeps the test command", "python app.py" in text)
    ok &= check("says where it stands", "1 of 2 slices done" in text, text[-400:])
    ok &= check("carries the clean-room rule", "never its code" in text)
    ok &= check("no empty placeholder survives", "(each screen, one line" not in text)

    empty = dict(state, slices=[])
    t2 = m.project_spec_render(empty)
    ok &= check("an unplanned project says so", "not planned yet" in t2)

    # project_plan writes the file, with a stubbed model so no GPU is needed.
    m.call_gemma = lambda *a, **k: {"content": json.dumps([
        {"title": "one", "task": "do a thing", "acceptance": "it works", "file": "a.py"}]),
        "finish_reason": "stop"}
    st = m.project_create({"goal": "make a thing", "title": "thing", "auto_plan": True})[1]
    pid = st["project"]["id"]
    spec_path = pathlib.Path(m._proj_dir(pid)) / "spec.md"
    ok &= check("spec.md written after planning", spec_path.is_file())
    if spec_path.is_file():
        body = spec_path.read_text(encoding="utf-8")
        ok &= check("spec.md carries the slice", "**one**" in body, body[:300])
        ok &= check("state keeps the rendered spec", "**one**" in (m._proj_load(pid).get("spec") or ""))
    print("\n%d checks, %s" % (8 + 1 + 3, "all passed" if ok else "FAILURES"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
