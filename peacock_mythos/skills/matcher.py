"""Choosing a skill without asking the model, and without guessing.

A turn arrives as text. This module decides, deterministically and in microseconds, whether one
skill is a clear fit for it: it scores the message against each enabled skill's name, its trigger
phrases and its description, and it picks a skill only when the best score clears a floor *and*
stands clear of the runner-up. Everything else returns nothing, because a wrong skill silently
attached to a turn is worse than no skill at all - it changes what the agent is allowed to do.

No model call, no network, no randomness: the same message and the same skills always give the
same answer, which is what makes the choice something a person can argue with.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

# A skill has to be at least this good to be used at all.
FLOOR = 2.5
# ... and this much better than the next one, or the message fits two skills and we load neither.
MARGIN = 1.0

# Latin and Arabic letters: a matcher that only reads English is a matcher that never fires here.
_WORD = re.compile(r"[a-z0-9\u0600-\u06ff]+")
_STOP = frozenset(
    """a an the and or of for to in on at with my me i you your it this that is are be do does
    please can could would should will want need help make get give me some any about from
    في من على عن مع ان أن الى إلى اللي الذي اللي عايز عاوز محتاج ممكن لو كمان و او أو ده دي
    ازاي إزاي اعمل أعمل عايزة محتاجة""".split()
)


def _bare(word: str) -> str:
    """A word without the Arabic article or a leading preposition: للدوحة ~ الدوحة ~ دوحة."""
    w = word.strip().lower()
    for prefix in ("وال", "بال", "كال", "فال", "لل", "ال"):
        if w.startswith(prefix) and len(w) > len(prefix) + 2:
            return w[len(prefix):]
    return w


def _words(text: str) -> list[str]:
    return [w for w in _WORD.findall((text or "").lower()) if len(w) > 1 and w not in _STOP]


@dataclass
class Selection:
    name: str
    score: float
    reason: str
    runner_up: str = ""
    runner_up_score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "score": round(self.score, 2),
            "reason": self.reason,
            "runner_up": self.runner_up,
            "runner_up_score": round(self.runner_up_score, 2),
        }

    def line(self) -> str:
        return f"{self.name} (score {self.score:.1f}): {self.reason}"


def _triggers(skill: Any) -> list[str]:
    """Phrases a skill says it answers to: the `triggers` front matter, else its name words."""
    declared = getattr(skill, "triggers", None) or []
    if declared:
        return [str(t).strip().lower() for t in declared if str(t).strip()]
    return [skill.name.replace("-", " ")]


def score_skill(message: str, skill: Any) -> tuple[float, str]:
    """How well one skill fits one message, and the words that made it fit."""
    text = (message or "").lower()
    words = set(_words(message))
    for bad in getattr(skill, "avoid", None) or []:
        bad = str(bad).strip().lower()
        if not bad:
            continue
        if " " in bad:
            if bad in text:
                return 0.0, f'مستبعدة: فيها "{bad}"'
        else:
            target = _bare(bad)
            if any(_bare(w) == target or w.startswith(bad) for w in words):
                return 0.0, f'مستبعدة: فيها "{bad}"' 
    score = 0.0
    why: list[str] = []

    for trigger in _triggers(skill):
        if not trigger:
            continue
        if " " in trigger and trigger in text:
            score += 3.0
            why.append(f'عبارة "{trigger}"')
        elif trigger in words or (
            len(trigger) >= 4 and any(w.startswith(trigger) for w in words)
        ):
            # Arabic carries its article and its endings on the same word: "ايميل" has to find
            # "الايميلات", and "سفرة" has to find "سفرة" inside a longer phrase.
            score += 2.5
            why.append(f'كلمة "{trigger}"')

    name_words = set(_words(skill.name.replace("-", " ")))
    hit = name_words & words
    if hit:
        score += 1.5 * len(hit)
        why.append("اسم المهارة: " + ", ".join(sorted(hit)))

    # the description is the weakest signal: it is prose, and every skill has one
    desc_words = set(_words(getattr(skill, "description", "") or ""))
    overlap = desc_words & words
    if overlap:
        score += min(2.0, 0.5 * len(overlap))
        why.append("وصفها: " + ", ".join(sorted(overlap)[:4]))

    return score, "، ".join(why)


def select(message: str, skills: Iterable[Any]) -> Selection | None:
    """The one skill that clearly fits, or None. Deterministic: same input, same answer."""
    scored = []
    for skill in skills:
        score, why = score_skill(message, skill)
        if score > 0:
            scored.append((score, skill.name, why))
    if not scored:
        return None
    scored.sort(key=lambda row: (-row[0], row[1]))
    best_score, best_name, best_why = scored[0]
    runner = scored[1] if len(scored) > 1 else None
    if best_score < FLOOR:
        return None
    if runner is not None and best_score - runner[0] < MARGIN:
        # two skills fit about equally well: loading either would be a guess
        return None
    return Selection(
        name=best_name,
        score=best_score,
        reason=best_why or "no reason recorded",
        runner_up=runner[1] if runner else "",
        runner_up_score=runner[0] if runner else 0.0,
    )


def select_timed(message: str, skills: Iterable[Any]) -> tuple[Selection | None, float]:
    """`select`, plus how long it took in milliseconds - the cost it adds to every turn."""
    started = time.perf_counter()
    choice = select(message, skills)
    return choice, (time.perf_counter() - started) * 1000.0


__all__ = ["FLOOR", "MARGIN", "Selection", "score_skill", "select", "select_timed"]
