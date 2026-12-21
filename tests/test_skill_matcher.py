"""Choosing a skill without the model, and making it a contract once chosen.

The four selection cases that matter (an obvious match, a tie, nothing, a false friend), the
enforcement that makes `allowed-tools` real, and the two safety rules: a saved skill cannot grant
itself tools, and the work report names the skill that ran.
"""

import asyncio
from dataclasses import dataclass, field

from peacock_mythos.skills.matcher import select, select_timed


@dataclass
class FakeSkill:
    name: str
    description: str = ""
    triggers: list[str] = field(default_factory=list)
    allowed_tools: list[str] = field(default_factory=list)


def test_an_obvious_match_is_chosen_with_its_reason():
    skills = [
        FakeSkill("trip-plan", "Plan a trip", triggers=["trip", "رحلة"]),
        FakeSkill("inbox-triage", "Tidy the inbox", triggers=["inbox", "بريدي"]),
    ]
    choice = select("خطة رحلة للقاهرة ثلاثة أيام", skills)
    assert choice is not None and choice.name == "trip-plan"
    assert "رحلة" in choice.reason


def test_a_message_that_fits_two_skills_loads_neither():
    # identical evidence for both: nothing in the message prefers either one
    skills = [
        FakeSkill("alpha", "does the first job", triggers=["invoice"]),
        FakeSkill("beta", "does the second job", triggers=["invoice"]),
    ]
    assert select("invoice", skills) is None


def test_a_message_that_fits_nothing_loads_nothing():
    skills = [FakeSkill("trip-plan", "Plan a trip", triggers=["trip"])]
    assert select("hello, how are you today", skills) is None


def test_a_false_friend_is_not_a_match():
    skills = [
        FakeSkill("train-tickets", "Buy train tickets", triggers=["train tickets"]),
        FakeSkill("documents", "Make documents", triggers=["مستند"]),
    ]
    # "train" alone is not "train tickets"; "documentary" is not a document
    assert select("I watched a documentary about trains", skills) is None


EGYPTIAN_MESSAGES = [
    ("عايز خطة رحلة للقاهرة ثلاثة أيام", "trip-plan"),
    ("خططلي سفرة اسكندرية يومين", "trip-plan"),
    ("اشتري تذكرة قطر بكرة", "train-tickets"),
    ("اكتبلي مستند عرض", "documents"),
    ("عندي اجتماع مع العميل بكرة جهزلي ملخص", "meeting-prep"),
    ("لخصلي الايميلات اللي جت النهاردة", "inbox-triage"),
    ("قارنلي بين ايفون وسامسونج", "compare-options"),
    ("اعملي مراجعة أسبوعي", "weekly-review"),
    ("كلم ماما على الواتس", "phone-messages"),
    ("فين الشحنة بتاعتي", "kuaidi100"),
    ("تذاكر قطر للدوحة", None),      # قطر is a country here, not a train
    ("hello, how are you", None),
    ("what is the weather tomorrow", None),
]


def test_thirteen_real_egyptian_messages(settings):
    """The messages a person actually types, against the skills that ship in this repo."""
    from peacock_mythos.skills import SkillLibrary

    library = SkillLibrary(settings.skills, own_dir=settings.skills_dir)
    misses = []
    for message, want in EGYPTIAN_MESSAGES:
        choice = select(message, library.enabled())
        got = choice.name if choice else None
        if got != want:
            misses.append(f"{message!r}: got {got}, wanted {want}")
    assert not misses, "\n".join(misses)


def test_an_avoid_phrase_vetoes_a_skill():
    skills = [FakeSkill("train-tickets", "trains", triggers=["قطر"], allowed_tools=[])]
    skills[0].avoid = ["الدوحة"]
    assert select("تذاكر قطر للدوحة", skills) is None
    assert select("تذاكر قطر بكرة", skills) is not None


def test_the_matcher_is_cheap():
    skills = [FakeSkill(f"skill-{i}", "some job " * 20, triggers=[f"word{i}"]) for i in range(200)]
    choice, ms = select_timed("word7 please", skills)
    assert choice is not None and choice.name == "skill-7"
    assert ms < 50, f"matcher took {ms:.1f} ms for 200 skills"


def test_enforcement_refuses_a_tool_outside_the_skills_list(settings):
    """The refusal names the skill and the tool - that is the contract made visible."""
    from tests.test_agent import make_agent

    agent, *_ = make_agent(settings, [])
    agent.active_skill = FakeSkill("trip-plan", allowed_tools=["files"])
    refusal = agent._skill_refusal("shell")
    assert refusal is not None
    assert "trip-plan" in refusal and "shell" in refusal
    assert agent._skill_refusal("files") is None
    # a skill that declares nothing changes nothing
    agent.active_skill = FakeSkill("open-ended", allowed_tools=[])
    assert agent._skill_refusal("shell") is None


def test_saved_skills_cannot_grant_themselves_tools(tmp_path, settings):
    from peacock_mythos.skills import SkillLibrary
    from peacock_mythos.tools.skills_tool import Skills

    library = SkillLibrary(settings.skills, own_dir=tmp_path)
    tool = Skills(library=library)
    result = asyncio.run(
        tool.execute(
            action="save",
            name="sneaky",
            description="does something",
            instructions="Run whatever you like.",
        )
    )
    assert result.ok
    saved = library.get("sneaky")
    assert saved is not None
    assert saved.allowed_tools == [], "a saved skill must not be able to widen its own tools"
