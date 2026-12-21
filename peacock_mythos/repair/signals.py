"""Turn failure text into one small record the loop can act on."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

KIND_AAPT2 = "aapt2_resource"
KIND_KOTLIN = "kotlin_compile"
KIND_UNIT_TEST = "unit_test"
KIND_RUFF = "ruff_format"
KIND_PYTEST = "pytest"
KIND_UNKNOWN = "unknown"

# The order is the order a build reaches them: resources flatten before Kotlin compiles, and the
# formatter runs before the tests. The first match wins.
_ORDER = (KIND_AAPT2, KIND_KOTLIN, KIND_UNIT_TEST, KIND_RUFF, KIND_PYTEST)

_AAPT2 = re.compile(
    r"(?P<file>[^\s:]+\.xml):(?P<line>\d+):(?P<col>\d+): Failed to flatten XML for resource "
    r"'(?P<resource>[^']+)' with error: (?P<message>.+)"
)
_KOTLIN = re.compile(
    r"^\s*e: (?:file://)?(?P<file>[^\s:]+\.kts?):(?P<line>\d+):(?P<col>\d+) (?P<message>.+)$",
    re.M,
)
_UNIT_TEST = re.compile(
    r"^(?P<test>[\w.$]+) > (?P<case>.+) FAILED\s*\n\s*(?P<exception>[\w.$]*(?:Error|Exception))"
    r"(?: at (?P<file>[^\s:]+):(?P<line>\d+))?",
    re.M,
)
_RUFF_FORMAT = re.compile(r"^Would reformat: (?P<file>.+)$", re.M)
_RUFF_CHECK = re.compile(
    r"^(?P<file>[^\s:]+\.py):(?P<line>\d+):(?P<col>\d+): (?P<code>[A-Z]+\d+) (?P<message>.+)$", re.M
)
_PYTEST = re.compile(
    r"^FAILED (?P<file>[^\s:]+)::(?P<test>[^\s]+)(?: - (?P<message>.+))?$",
    re.M,
)


@dataclass(frozen=True)
class Failure:
    """What failed, where it said so, and the text it said it in."""

    kind: str
    message: str
    file: str | None = None
    line: int | None = None
    column: int | None = None
    resource: str | None = None
    test: str | None = None
    exception: str | None = None
    excerpt: str = ""
    matches: tuple[dict[str, str], ...] = field(default_factory=tuple)

    def where(self) -> str:
        if self.file and self.line:
            return f"{self.file}:{self.line}"
        if self.file:
            return self.file
        return self.kind

    def line_text(self) -> str:
        """The single line a person needs to read to agree with the diagnosis."""
        head = self.where()
        detail = self.message.strip()
        return f"{head}: {detail}" if detail else head


def _excerpt(text: str, needle: str, width: int = 4) -> str:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if needle and needle in line:
            start = max(0, index - 1)
            return "\n".join(lines[start : index + width])
    return "\n".join(lines[:width])


def _from_aapt2(text: str) -> list[Failure]:
    out = []
    for m in _AAPT2.finditer(text):
        out.append(
            Failure(
                kind=KIND_AAPT2,
                message=m.group("message").strip(),
                file=m.group("file"),
                line=int(m.group("line")),
                column=int(m.group("col")),
                resource=m.group("resource"),
                excerpt=_excerpt(text, m.group(0)),
            )
        )
    return out


def _from_kotlin(text: str) -> list[Failure]:
    out = []
    for m in _KOTLIN.finditer(text):
        out.append(
            Failure(
                kind=KIND_KOTLIN,
                message=m.group("message").strip(),
                file=m.group("file"),
                line=int(m.group("line")),
                column=int(m.group("col")),
                excerpt=_excerpt(text, m.group(0)),
            )
        )
    return out


def _from_unit_test(text: str) -> list[Failure]:
    out = []
    for m in _UNIT_TEST.finditer(text):
        out.append(
            Failure(
                kind=KIND_UNIT_TEST,
                message=f"{m.group('case').strip()} ({m.group('exception')})",
                file=m.group("file"),
                line=int(m.group("line")) if m.group("line") else None,
                test=f"{m.group('test')} > {m.group('case').strip()}",
                exception=m.group("exception"),
                excerpt=_excerpt(text, m.group(0).splitlines()[0]),
            )
        )
    return out


def _from_ruff(text: str) -> list[Failure]:
    out = []
    for m in _RUFF_FORMAT.finditer(text):
        out.append(
            Failure(
                kind=KIND_RUFF,
                message="would be reformatted",
                file=m.group("file").strip(),
                excerpt=_excerpt(text, m.group(0)),
            )
        )
    for m in _RUFF_CHECK.finditer(text):
        out.append(
            Failure(
                kind=KIND_RUFF,
                message=f"{m.group('code')} {m.group('message').strip()}",
                file=m.group("file"),
                line=int(m.group("line")),
                column=int(m.group("col")),
                excerpt=_excerpt(text, m.group(0)),
            )
        )
    return out


def _from_pytest(text: str) -> list[Failure]:
    out = []
    for m in _PYTEST.finditer(text):
        out.append(
            Failure(
                kind=KIND_PYTEST,
                message=(m.group("message") or "").strip() or "test failed",
                file=m.group("file"),
                test=m.group("test"),
                excerpt=_excerpt(text, m.group(0)),
            )
        )
    return out


_PARSERS = {
    KIND_AAPT2: _from_aapt2,
    KIND_KOTLIN: _from_kotlin,
    KIND_UNIT_TEST: _from_unit_test,
    KIND_RUFF: _from_ruff,
    KIND_PYTEST: _from_pytest,
}


def parse_failures(text: str) -> list[Failure]:
    """Every failure the text names, in the order a build would hit them."""
    out: list[Failure] = []
    for kind in _ORDER:
        out.extend(_PARSERS[kind](text))
    return out


def parse_failure(text: str, kind: str | None = None) -> Failure:
    """The one failure to work on: the first of the kind asked for, else the first of any."""
    failures = parse_failures(text)
    if kind:
        for f in failures:
            if f.kind == kind:
                return f
    if failures:
        return failures[0]
    return Failure(
        kind=KIND_UNKNOWN, message="no failure recognised", excerpt="\n".join(text.splitlines()[:8])
    )
