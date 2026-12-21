"""What the agent did, said back to it - and to the person reading the answer.

The loop already knows, fact by fact, what happened in a turn: which tools ran, whether each one
returned, which steps of a plan are closed by a passing check. The model's closing message knows
none of that; it knows what it would like to be true. This module turns the facts into a short
report that is appended to every finished turn, so a claim that has no command behind it is
visible next to the claim, and a plan with an open step cannot be presented as finished.

It is part of the reporting path, not an extra: the agent cannot skip it, because the runtime
writes it after the model has stopped talking.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

# Tools whose run is a command a person could repeat. Only these can back a claim.
COMMAND_TOOLS = ("shell", "device_shell", "terminal", "run")

# Words that assert work was done. A sentence with one of these and no command behind it is the
# thing this report exists to expose.
CLAIM_WORDS = (
    "fixed",
    "changed",
    "updated",
    "ran",
    "pass",
    "verified",
    "done",
    "added",
    "removed",
    "tested",
    "صلّحت",
    "صلحت",
    "عدّلت",
    "عدلت",
    "شغّلت",
    "شغلت",
    "نجح",
    "اتصلّح",
    "اختبرت",
    "ضفت",
    "شلت",
)


@dataclass
class WorkReport:
    """The facts of one turn, in the order a reader needs them."""

    commands: list[tuple[str, bool]] = field(default_factory=list)
    blocked: int = 0
    failed_tools: list[str] = field(default_factory=list)
    steps_done: int = 0
    steps_total: int = 0
    open_steps: list[str] = field(default_factory=list)
    claims: int = 0
    # the skill this turn ran under, when one was loaded
    skill: str = ""

    @property
    def backed(self) -> int:
        """How many claims can have a command behind them: one command can back one claim."""
        return min(self.claims, len(self.commands))

    @property
    def unbacked(self) -> int:
        return max(0, self.claims - self.backed)

    @property
    def plan_unfinished(self) -> bool:
        return bool(self.open_steps)

    @classmethod
    def build(
        cls,
        calls: Iterable[dict[str, Any]],
        final_text: str = "",
        goal: Any = None,
        skill: str = "",
    ) -> WorkReport:
        report = cls(skill=skill or "")
        for entry in calls:
            tool = str(entry.get("tool") or "")
            ok = entry.get("ok")
            if entry.get("blocked"):
                report.blocked += 1
            if tool in COMMAND_TOOLS and entry.get("command"):
                report.commands.append((str(entry["command"])[:200], bool(ok)))
            elif ok is False:
                report.failed_tools.append(tool or "?")
        if goal is not None and getattr(goal, "steps", None):
            report.steps_total = len(goal.steps)
            for step in goal.steps:
                if step.status in ("done", "skipped"):
                    report.steps_done += 1
                else:
                    report.open_steps.append(f"{step.idx}. {step.title}")
        report.claims = count_claims(final_text)
        return report

    def render(self, language: str = "ar") -> str:
        """A few plain lines. Nothing here is an opinion: each line came from a recorded fact."""
        if language.startswith("ar"):
            lines = ["— تقرير الشغل —"]
            if self.skill:
                lines.append(f"المهارة المستخدمة: {self.skill}")
            if self.commands:
                passed = sum(1 for _, ok in self.commands if ok)
                lines.append(f"أوامر اشتغلت: {len(self.commands)} (نجح منها {passed})")
                for command, ok in self.commands[-3:]:
                    lines.append(f"  {'✓' if ok else '✗'} {command}")
            else:
                lines.append("أوامر اشتغلت: صفر - مفيش أمر واحد بيثبت أي حاجة في الرد ده")
            if self.failed_tools:
                lines.append("أدوات رجّعت فشل: " + ", ".join(self.failed_tools[:4]))
            if self.blocked:
                lines.append(f"خطوات محتاجة موافقة: {self.blocked}")
            if self.steps_total:
                if self.open_steps:
                    lines.append(
                        f"الخطة لسه مفتوحة: {self.steps_done} من {self.steps_total} مقفولة بفحص ناجح"
                    )
                    for step in self.open_steps[:4]:
                        lines.append(f"  • {step}")
                else:
                    lines.append(f"الخطة خلصت: {self.steps_done} من {self.steps_total} بفحص ناجح")
            if self.claims:
                lines.append(
                    f"ادّعاءات في الرد: {self.claims}، ورا منها أمر: {self.backed}"
                    + (f" - {self.unbacked} من غير أمر" if self.unbacked else "")
                )
            if self.plan_unfinished:
                lines.append("مش خلصان: فيه خطوة لسه ما اتقفلتش بفحص.")
            return "\n".join(lines)

        lines = ["- Work report -"]
        if self.skill:
            lines.append(f"skill used: {self.skill}")
        if self.commands:
            passed = sum(1 for _, ok in self.commands if ok)
            lines.append(f"commands run: {len(self.commands)} ({passed} succeeded)")
            for command, ok in self.commands[-3:]:
                lines.append(f"  {'ok' if ok else 'FAILED'} {command}")
        else:
            lines.append("commands run: none - nothing in this answer is proven by a command")
        if self.failed_tools:
            lines.append("tools that failed: " + ", ".join(self.failed_tools[:4]))
        if self.blocked:
            lines.append(f"steps that needed approval: {self.blocked}")
        if self.steps_total:
            if self.open_steps:
                lines.append(
                    f"plan still open: {self.steps_done} of {self.steps_total} closed by a passing check"
                )
                for step in self.open_steps[:4]:
                    lines.append(f"  - {step}")
            else:
                lines.append(
                    f"plan complete: {self.steps_done} of {self.steps_total} by a passing check"
                )
        if self.claims:
            lines.append(
                f"claims in the answer: {self.claims}, with a command behind them: {self.backed}"
                + (f" - {self.unbacked} with none" if self.unbacked else "")
            )
        if self.plan_unfinished:
            lines.append("not finished: a step is still open.")
        return "\n".join(lines)


def count_claims(text: str) -> int:
    """Sentences that say work was done. Deliberately generous: this counts for the reader."""
    if not text:
        return 0
    parts = [p.strip() for p in text.replace("\n", ". ").split(".")]
    return sum(1 for p in parts if len(p) > 3 and any(word in p.lower() for word in CLAIM_WORDS))


__all__ = ["CLAIM_WORDS", "COMMAND_TOOLS", "WorkReport", "count_claims"]
