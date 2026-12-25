"""The smallest change for each cause the loop can read - and nothing when it cannot."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from peacock_mythos.repair.signals import (
    KIND_AAPT2,
    KIND_KOTLIN,
    KIND_PYTEST,
    KIND_RUFF,
    KIND_UNIT_TEST,
    Failure,
)
from peacock_mythos.repair.verify import Runner


def resolve_path(workdir: Path, reported: str | None) -> Path | None:
    """Find a file a log named by its path inside the scratch copy.

    Build logs carry the runner's own absolute path - `/home/runner/work/app/...` on Linux and
    `D:\\a\\app\\app\\...` on Windows - and the scratch copy is somewhere else, often on a
    different platform than the log was written on. So: try the path as given, then the longest
    suffix of it that exists in the worktree. On Windows a leading "/" is not absolute at all, and
    that is exactly the case that used to make the aapt2 repair silently do nothing.
    """
    if not reported:
        return None
    text = reported.strip().replace("\\", "/")
    candidate = Path(text)
    if candidate.is_absolute() and candidate.exists():
        return candidate
    parts = [part for part in text.split("/") if part and part != "."]
    if parts:
        local = workdir.joinpath(*parts)
        if local.exists():
            return local
    for start in range(1, len(parts)):
        local = workdir.joinpath(*parts[start:])
        if local.exists():
            return local
    return None


@dataclass(frozen=True)
class Change:
    """What one attempt did. An empty [files] with a [note] is a deliberate non-change."""

    summary: str
    files: tuple[str, ...] = ()
    note: str = ""
    refuted: bool = False

    @property
    def made_a_change(self) -> bool:
        return bool(self.files)


def fix_aapt2(failure: Failure, workdir: Path, runner: Runner) -> Change | None:
    """aapt2 words an unescaped apostrophe as "Invalid unicode escape sequence in string"."""
    if not failure.file or not failure.resource:
        return None
    path = resolve_path(workdir, failure.file)
    if path is None:
        return Change(
            summary="", note=f"{failure.file} is not in the checkout, so there is nothing to fix"
        )
    text = path.read_text(encoding="utf-8")
    name = re.escape(failure.resource)
    pattern = re.compile(rf'(<string name="{name}"[^>]*>)(.*?)(</string>)', re.S)
    match = pattern.search(text)
    if not match:
        return None
    body = match.group(2)
    if "'" not in body:
        return Change(
            summary="",
            note=f"'{failure.resource}' has no apostrophe to escape, so the resource error has another cause",
        )
    escaped = body.replace("'", "\\'")
    path.write_text(text[: match.start(2)] + escaped + text[match.end(2) :], encoding="utf-8")
    return Change(
        summary=f"escape the apostrophe in '{failure.resource}' so aapt2 accepts the string",
        files=(failure.file,),
    )


def fix_ruff(failure: Failure, workdir: Path, runner: Runner) -> Change | None:
    """The formatter names the files it would rewrite; rewriting them is the whole fix."""
    targets = []
    if failure.file:
        found = resolve_path(workdir, failure.file)
        if found is not None:
            targets = [str(found.relative_to(workdir))]
    if not targets:
        paths = [p for p in ("peacock_mythos", "tests", "scripts") if (workdir / p).is_dir()]
        if not paths:
            return Change(summary="", note="no Python tree found to format")
        targets = paths
    formatted = runner.run([runner_python(runner), "-m", "ruff", "format", *targets], workdir)
    checked = runner.run([runner_python(runner), "-m", "ruff", "check", "--fix", *targets], workdir)
    if not formatted.ok or not checked.ok:
        return Change(
            summary="",
            note=f"ruff could not fix {', '.join(targets)}: {(formatted.output or checked.output).strip()[:400]}",
        )
    return Change(
        summary=f"apply ruff's own formatting and safe fixes to {', '.join(targets)}",
        files=tuple(targets),
    )


def runner_python(runner: Runner) -> str:
    """The interpreter the verifier uses; kept in one place so tests can swap it."""
    return getattr(runner, "python", "python3")


def fix_kotlin(failure: Failure, workdir: Path, runner: Runner) -> Change | None:
    """A Kotlin diagnostic is not mechanically fixable; say so instead of guessing."""
    return Change(
        summary="",
        note=(
            "Kotlin compile error needs a person: "
            f"{failure.where()} {failure.message.strip()} - the loop does not edit Kotlin to guess at a type error"
        ),
    )


def _rerun_test(failure: Failure, workdir: Path, runner: Runner, kind: str) -> Change | None:
    if not failure.test:
        return None
    name = failure.test.split(" > ")[0]
    if kind == KIND_UNIT_TEST:
        result = runner.run(
            [
                "./gradlew",
                ":app:testDebugUnitTest",
                "--tests",
                name,
                "--console=plain",
                "--no-daemon",
            ],
            workdir / "android/src/android",
        )
    else:
        result = runner.run(
            [runner_python(runner), "-m", "pytest", "-q", failure.file or "."], workdir
        )
    if result.ok:
        return Change(
            summary="",
            note=f"{name} passes on a re-run: flaky, not a defect in this change",
            refuted=True,
        )
    return Change(
        summary="",
        note=f"{name} fails again on a re-run: the cause is real and not mechanical ({failure.message.strip()[:200]})",
    )


_STRATEGIES = {
    KIND_AAPT2: fix_aapt2,
    KIND_RUFF: fix_ruff,
    KIND_KOTLIN: fix_kotlin,
    KIND_UNIT_TEST: lambda f, w, r: _rerun_test(f, w, r, KIND_UNIT_TEST),
    KIND_PYTEST: lambda f, w, r: _rerun_test(f, w, r, KIND_PYTEST),
}


def apply_strategy(failure: Failure, workdir: Path, runner: Runner) -> Change | None:
    strategy = _STRATEGIES.get(failure.kind)
    if strategy is None:
        return Change(summary="", note=f"no strategy for a {failure.kind} failure")
    return strategy(failure, workdir, runner)
