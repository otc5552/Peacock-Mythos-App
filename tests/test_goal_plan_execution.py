"""A plan is walked step by step, and a step closes on its check - not on a claim.

These tests pin the two rules the agent loop depends on:

- a step can carry a check (the command that proves it), and only a recorded passing check
  closes it;
- the agent cannot declare a step done through `update_step`; the user still can, from the app,
  because that path goes through the API and not through the tool.
"""

from pathlib import Path

import pytest

from peacock_mythos.goals import GoalStore
from peacock_mythos.tools.goal_tools import Goals


def _store(tmp_path: Path) -> GoalStore:
    return GoalStore(tmp_path / "g.db")


def test_a_step_closes_on_its_check(tmp_path: Path):
    store = _store(tmp_path)
    goal = store.create("Ship the fix", steps=["Change the code", "Run the suite"])
    assert goal.progress == "0/2"

    goal = store.set_step_check(goal.id, 1, "pytest tests/test_memory_goals.py -q")
    assert goal.steps[0].check == "pytest tests/test_memory_goals.py -q"
    assert goal.steps[0].status == "pending"

    # a failure keeps the step open and says why
    goal = store.record_check(goal.id, 1, False, "2 failed")
    assert goal.steps[0].status == "in_progress"
    assert goal.steps[0].check_result == "failed: 2 failed"
    assert goal.progress == "0/2"

    # a pass closes it
    goal = store.record_check(goal.id, 1, True, "0 failed")
    assert goal.steps[0].status == "done"
    assert goal.steps[0].check_result == "passed"
    assert goal.progress == "1/2"


def test_a_step_with_no_check_cannot_pass(tmp_path: Path):
    store = _store(tmp_path)
    goal = store.create("Ship the fix", steps=["Change the code"])
    with pytest.raises(ValueError, match="no check"):
        store.record_check(goal.id, 1, True, "looks right")


def test_the_agent_cannot_declare_a_step_done(tmp_path: Path):
    store = _store(tmp_path)
    goal = store.create("Ship the fix", steps=["Change the code"])
    tool = Goals(store=store)

    import asyncio

    refused = asyncio.run(
        tool.execute(action="update_step", goal_id=goal.id, step_index=1, status="done")
    )
    assert "not done" in refused.output or "not done" in (refused.error or "")
    assert store.get(goal.id).steps[0].status != "done"

    # give it a check and record a pass: now the step is done
    asyncio.run(
        tool.execute(
            action="set_check",
            goal_id=goal.id,
            step_index=1,
            check="pytest -q",
        )
    )
    asyncio.run(
        tool.execute(
            action="record_check",
            goal_id=goal.id,
            step_index=1,
            passed=True,
            detail="0 failed",
        )
    )
    assert store.get(goal.id).steps[0].status == "done"


def test_the_user_can_still_tick_a_step_by_hand(tmp_path: Path):
    # The app's own "done" tap goes through the API, which calls the store directly; a person
    # may close their own step without a command, the agent may not.
    store = _store(tmp_path)
    goal = store.create("Ship the fix", steps=["Change the code"])
    goal = store.update_step(goal.id, 1, status="done", note="done by hand")
    assert goal.steps[0].status == "done"
    assert goal.status == "done"
