"""The repair loop: what it reads, what it changes, and when it refuses to guess."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from peacock_mythos.repair import RepairLoop
from peacock_mythos.repair.signals import (
    KIND_AAPT2,
    KIND_KOTLIN,
    KIND_RUFF,
    KIND_UNIT_TEST,
    parse_failure,
)
from peacock_mythos.repair.strategies import Change
from peacock_mythos.repair.verify import CommandResult, Verifier

# The exact lines tonight's builds produced, kept as the fixtures the loop must keep reading.
AAPT2_LOG = """\
/home/runner/work/app/app/android/src/android/app/src/main/res/values-fr/nm_strings.xml:1241:4: \
Failed to flatten XML for resource 'nm_context_trimmed_tools' with error: \
Invalid unicode escape sequence in string
Execution failed for task ':app:mergeDebugResources'.
"""

KOTLIN_LOG = """\
e: file:///home/runner/work/app/android/src/android/app/src/main/java/com/example/Foo.kt:42:9 \
Unresolved reference: bar
"""

UNIT_TEST_LOG = """\
ContextTrimmerTest > when no tool results are left the oldest whole round goes FAILED
    java.lang.AssertionError at ContextTrimmerTest.kt:58
1334 tests completed, 1 failed, 1 skipped
"""

RUFF_LOG = """\
Would reformat: peacock_mythos/agent/report.py
1 file would be reformatted, 334 files already formatted
"""


def test_aapt2_line_is_read_with_its_resource_and_position():
    failure = parse_failure(AAPT2_LOG)
    assert failure.kind == KIND_AAPT2
    assert failure.file.endswith("values-fr/nm_strings.xml")
    assert failure.line == 1241
    assert failure.resource == "nm_context_trimmed_tools"
    assert "Invalid unicode escape" in failure.message


def test_kotlin_diagnostic_is_read_with_file_and_line():
    failure = parse_failure(KOTLIN_LOG)
    assert failure.kind == KIND_KOTLIN
    assert failure.file.endswith("Foo.kt")
    assert failure.line == 42
    assert failure.message.strip() == "Unresolved reference: bar"


def test_unit_test_failure_is_read_with_its_assertion_line():
    failure = parse_failure(UNIT_TEST_LOG)
    assert failure.kind == KIND_UNIT_TEST
    assert (
        failure.test
        == "ContextTrimmerTest > when no tool results are left the oldest whole round goes"
    )
    assert failure.file == "ContextTrimmerTest.kt"
    assert failure.line == 58
    assert failure.exception.endswith("AssertionError")


def test_ruff_format_output_is_read():
    failure = parse_failure(RUFF_LOG)
    assert failure.kind == KIND_RUFF
    assert failure.file == "peacock_mythos/agent/report.py"


class FakeRunner:
    """Git and gh run for real; the build commands answer from a script."""

    def __init__(self, handler):
        self.handler = handler
        self.commands: list[list[str]] = []

    def run(self, command, cwd):
        self.commands.append(command)
        if command[0] in ("git", "gh"):
            done = subprocess.run(
                command, cwd=str(cwd), capture_output=True, text=True, check=False
            )
            return CommandResult(done.returncode, (done.stdout or "") + (done.stderr or ""))
        return self.handler(command, cwd)


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    res = repo / "android/src/android/app/src/main/res/values-fr"
    res.mkdir(parents=True)
    (res / "nm_strings.xml").write_text(
        "<resources>\n"
        '    <string name="nm_context_trimmed_tools">Rien n\'a été supprimé.</string>\n'
        '    <string name="nm_other">Une autre chaîne n\'a pas changé.</string>\n'
        "</resources>\n",
        encoding="utf-8",
    )
    (repo / "android/src/android/gradlew").write_text("#!/bin/sh\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "repair@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Repair Loop"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "seed"], cwd=repo, check=True)
    return repo


def test_loop_fixes_the_aapt2_apostrophe_and_verifies_it(tmp_path):
    repo = make_repo(tmp_path)

    def handler(command, cwd):
        # answer from the file itself: the build passes only once the apostrophe is escaped
        text = (Path(cwd) / "app/src/main/res/values-fr/nm_strings.xml").read_text(encoding="utf-8")
        return (
            CommandResult(0, "BUILD SUCCESSFUL") if "\\'" in text else CommandResult(1, AAPT2_LOG)
        )

    loop = RepairLoop(repo=repo, runner=FakeRunner(handler), verifier=Verifier(), publish=False)
    report = loop.run(AAPT2_LOG)

    assert report.fixed, report.render()
    assert report.failure.kind == KIND_AAPT2
    assert len(report.attempts) == 1
    assert "apostrophe" in report.attempts[0].change.summary
    # the file was escaped, and only in the resource aapt2 named
    fixed = report.scratch + "/android/src/android/app/src/main/res/values-fr/nm_strings.xml"
    text = Path(fixed).read_text(encoding="utf-8")
    assert "Rien n\\'a été supprimé." in text
    assert "Une autre chaîne n'a pas changé." in text
    # the attempt is on the record, diff included
    log = Path(report.log_path).read_text(encoding="utf-8")
    assert "apostrophe" in log
    assert "diff" in log


def test_loop_stops_on_a_kotlin_error_instead_of_guessing(tmp_path):
    repo = make_repo(tmp_path)

    def handler(command, cwd):
        return CommandResult(1, KOTLIN_LOG)

    loop = RepairLoop(repo=repo, runner=FakeRunner(handler), verifier=Verifier(), publish=False)
    report = loop.run(KOTLIN_LOG)

    assert not report.fixed
    assert "needs a person" in report.render()
    assert report.pushed is False


def test_loop_refuses_a_change_under_a_protected_path(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(
        "peacock_mythos.repair.loop.apply_strategy",
        lambda failure, workdir, runner: Change(
            summary="edit CI", files=(".github/workflows/ci.yml",)
        ),
    )

    def handler(command, cwd):
        return CommandResult(0, "ok")

    loop = RepairLoop(repo=repo, runner=FakeRunner(handler), verifier=Verifier(), publish=False)
    report = loop.run(AAPT2_LOG)

    assert not report.fixed
    assert any("protected path" in note for note in report.notes)


def test_loop_stops_at_the_attempt_cap(tmp_path):
    repo = make_repo(tmp_path)

    def handler(command, cwd):
        # every verification fails on the same failure: the loop must stop, not loop forever
        return CommandResult(1, AAPT2_LOG)

    loop = RepairLoop(
        repo=repo, runner=FakeRunner(handler), verifier=Verifier(), max_attempts=2, publish=False
    )
    report = loop.run(AAPT2_LOG)

    assert not report.fixed
    assert len(report.attempts) == 2


def test_repair_settings_default_to_preparing_a_branch_only():
    from peacock_mythos.config import RepairSettings

    settings = RepairSettings()
    assert settings.allow_pr is False
    assert settings.max_attempts == 3


def test_a_path_from_another_platform_is_resolved_by_its_suffix(tmp_path):
    # Windows never sees a leading "/" as absolute, so a Linux runner path in a log used to
    # resolve to nothing and the aapt2 repair quietly did nothing.
    from peacock_mythos.repair.strategies import resolve_path

    workdir = tmp_path / "checkout"
    target = workdir / "android/src/android/app/src/main/res/values-fr/nm_strings.xml"
    target.parent.mkdir(parents=True)
    target.write_text("<resources/>", encoding="utf-8")

    for reported in (
        "/home/runner/work/app/app/android/src/android/app/src/main/res/values-fr/nm_strings.xml",
        "D:\\a\\app\\app\\android\\src\\android\\app\\src\\main\\res\\values-fr\\nm_strings.xml",
        "android/src/android/app/src/main/res/values-fr/nm_strings.xml",
    ):
        assert resolve_path(workdir, reported) == target, reported


@pytest.mark.parametrize("text", [AAPT2_LOG, KOTLIN_LOG, UNIT_TEST_LOG, RUFF_LOG])
def test_every_supported_failure_has_a_kind(text):
    assert parse_failure(text).kind != "unknown"
