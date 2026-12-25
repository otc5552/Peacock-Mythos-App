"""Which of the two models answers, decided the same way every time.

Two models sit under one name, and nobody is asked to choose between them. The rule
here is deliberately simple and ordered: first match wins, the matched rule is part of
the decision, and the decision is written to the trace. A person who wonders why an
answer came from the coding model can read one line instead of guessing.

The order matters and is the whole design:

1. ``force`` in the config, or a caller's override. An explicit choice beats a guess.
2. A fenced block tagged with a programming language: someone pasted code.
3. A file name with a code extension: someone named a file to work on.
4. A compiler or runtime error dump: the request is about a failure in code.
5. A coding word in English or Arabic ("refactor", "صلح", "برمج").
6. Otherwise the general model, which is the one that is good at tool calls.

Nothing here is clever on purpose. A router that guesses well and cannot explain
itself is worse than one that is occasionally wrong and says why.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from peacock_mythos.toolrt.config import ToolRuntimeConfig

GENERAL = "general"
CODE = "code"

_FENCE = re.compile(r"```([A-Za-z0-9+#._-]*)")


@dataclass(frozen=True)
class Route:
    """One decision: which model, and the rule that produced it."""

    model: str
    rule: str

    def as_dict(self) -> dict[str, str]:
        return {"model": self.model, "rule": self.rule}

    def __str__(self) -> str:
        return f"{self.model} ({self.rule})"


def _has_word(text: str, word: str) -> bool:
    """Whole-word match, in either alphabet.

    ``\\w`` in Python's ``re`` covers Arabic letters, so the same pattern keeps
    "صلح" from matching inside "مصلحة" and "code" from matching inside "encode".
    """
    if not word:
        return False
    pattern = r"(?<!\w)" + re.escape(word) + r"(?!\w)"
    return re.search(pattern, text, re.IGNORECASE) is not None


def _has_extension(text: str, extension: str) -> bool:
    pattern = re.escape(extension) + r"(?![\w.])"
    return re.search(pattern, text, re.IGNORECASE) is not None


def decide(
    config: ToolRuntimeConfig,
    text: str,
    *,
    forced: str = "",
) -> Route:
    """The model that answers ``text``, with the reason in the same object.

    ``forced`` is the per-request override (an internal knob, not a user setting);
    ``config.router.force`` is the standing one. Both accept only a real model key,
    so a typo fails loudly instead of silently answering with the wrong model.
    """
    router = config.router
    for candidate in (forced, router.force):
        if not candidate:
            continue
        if candidate not in (GENERAL, CODE):
            raise ValueError(f"router.force must be {GENERAL!r} or {CODE!r}, not {candidate!r}")
        return Route(candidate, f"forced to {candidate}")
    if not router.enabled:
        return Route(GENERAL, "the router is off")

    body = text or ""

    for tag in _FENCE.findall(body):
        if tag and tag.lower() in router.code_languages:
            return Route(CODE, f"a fenced {tag.lower()} block")

    for extension in router.code_extensions:
        if _has_extension(body, extension):
            return Route(CODE, f"a code file name ({extension})")

    lowered = body.lower()
    for marker in router.error_markers:
        if marker in lowered:
            return Route(CODE, f"an error dump ({marker})")

    for word in router.code_words:
        if _has_word(body, word):
            return Route(CODE, f"a coding word ({word})")

    return Route(GENERAL, "no code signal")


__all__ = ["CODE", "GENERAL", "Route", "decide"]
