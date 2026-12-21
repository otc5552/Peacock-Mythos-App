"""The work report: what happened, written by the runtime, not by the model.

These pin the three promises the report makes to the person reading an answer:

- a claim with no command behind it is counted and shown as unbacked;
- a plan with an open step is never presented as finished;
- the report is written in the conversation's language.
"""

from peacock_mythos.agent.report import WorkReport, count_claims
from peacock_mythos.goals import GoalStore


def test_claims_without_commands_are_shown_as_unbacked():
    report = WorkReport.build(
        [{"tool": "files", "ok": True, "blocked": False, "command": ""}],
        final_text="I fixed the bug. The tests pass. Done.",
    )
    assert report.claims == 3
    assert report.commands == []
    assert report.backed == 0
    text = report.render("en")
    assert "commands run: none" in text
    assert "0" in text and "with none" in text


def test_a_command_backs_a_claim():
    report = WorkReport.build(
        [{"tool": "shell", "ok": True, "blocked": False, "command": "pytest -q"}],
        final_text="I fixed it and the tests pass.",
    )
    assert report.backed == 1
    assert "1 succeeded" in report.render("en")


def test_a_blocked_step_is_named(tmp_path):
    store = GoalStore(tmp_path / "g.db")
    goal = store.create("Ship it", steps=["Change the code", "Run the suite"])
    store.set_step_check(goal.id, 1, "pytest -q")
    store.record_check(goal.id, 1, True, "0 failed")
    goal = store.get(goal.id)

    report = WorkReport.build([], final_text="Done, everything works.", goal=goal)
    assert report.steps_done == 1 and report.steps_total == 2
    assert report.plan_unfinished
    text = report.render("en")
    assert "plan still open: 1 of 2" in text
    assert "2. Run the suite" in text
    assert "not finished" in text


def test_a_finished_plan_says_so(tmp_path):
    store = GoalStore(tmp_path / "g.db")
    goal = store.create("Ship it", steps=["Change the code"])
    store.set_step_check(goal.id, 1, "pytest -q")
    store.record_check(goal.id, 1, True, "0 failed")
    goal = store.get(goal.id)

    report = WorkReport.build([], final_text="Done.", goal=goal)
    assert not report.plan_unfinished
    assert "plan complete: 1 of 1" in report.render("en")


def test_arabic_report():
    report = WorkReport.build(
        [{"tool": "shell", "ok": False, "blocked": False, "command": "pytest -q"}],
        final_text="صلّحت الغلطة.",
    )
    text = report.render("ar")
    assert "تقرير الشغل" in text
    assert "✗ pytest -q" in text
    assert "ادّعاءات" in text


def test_count_claims_ignores_short_fragments():
    assert count_claims("ok.") == 0
    assert count_claims("I ran the suite and it passed.") >= 1
