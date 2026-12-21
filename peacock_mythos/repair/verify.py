"""Run the checks that decide whether a change is allowed to leave the scratch copy."""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from peacock_mythos.repair.signals import (
    KIND_AAPT2,
    KIND_KOTLIN,
    KIND_PYTEST,
    KIND_RUFF,
    KIND_UNIT_TEST,
)

ANDROID_RELATIVE = Path("android/src/android")


@dataclass(frozen=True)
class CommandResult:
    code: int
    output: str

    @property
    def ok(self) -> bool:
        return self.code == 0


class Runner(Protocol):
    def run(self, command: list[str], cwd: Path) -> CommandResult: ...


class SubprocessRunner:
    """The real thing: no shell, a bounded time, and the output kept for the report."""

    def __init__(self, timeout: int = 1800) -> None:
        self.timeout = timeout

    def run(self, command: list[str], cwd: Path) -> CommandResult:
        try:
            done = subprocess.run(  # noqa: S603 - fixed argv, no shell
                command,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            return CommandResult(127, f"{command[0]}: {exc}")
        except subprocess.TimeoutExpired:
            return CommandResult(124, f"{' '.join(command)}: timed out after {self.timeout}s")
        return CommandResult(done.returncode, (done.stdout or "") + (done.stderr or ""))


class Verifier:
    """Which commands prove a given kind of failure is gone."""

    def __init__(self, python: str | None = None) -> None:
        self.python = python or sys.executable

    def python_paths(self, workdir: Path) -> list[str]:
        return [p for p in ("peacock_mythos", "tests", "scripts") if (workdir / p).is_dir()]

    def check_python(self, workdir: Path, runner: Runner) -> CommandResult:
        paths = self.python_paths(workdir) or ["."]
        check = runner.run([self.python, "-m", "ruff", "check", *paths], workdir)
        if not check.ok:
            return check
        return runner.run([self.python, "-m", "ruff", "format", "--check", *paths], workdir)

    def android_available(self, workdir: Path) -> bool:
        return (workdir / ANDROID_RELATIVE / "gradlew").exists() and shutil.which(
            "java"
        ) is not None

    def check_android(self, workdir: Path, runner: Runner) -> CommandResult:
        gradlew = workdir / ANDROID_RELATIVE / "gradlew"
        if not gradlew.exists():
            return CommandResult(127, f"{gradlew} not found")
        return runner.run(
            ["./gradlew", ":app:assembleDebug", "--console=plain", "--no-daemon"],
            workdir / ANDROID_RELATIVE,
        )

    def check_tests(self, workdir: Path, runner: Runner, kind: str) -> CommandResult:
        if kind == KIND_UNIT_TEST:
            return self.check_android(workdir, runner)
        paths = self.python_paths(workdir) or ["."]
        return runner.run([self.python, "-m", "pytest", "-q", *paths], workdir)

    def verify(self, workdir: Path, runner: Runner, kind: str) -> CommandResult:
        if kind in (KIND_AAPT2, KIND_KOTLIN, KIND_UNIT_TEST):
            android = self.check_android(workdir, runner)
            if not android.ok:
                return android
            if kind == KIND_UNIT_TEST:
                return self.check_tests(workdir, runner, kind)
            return android
        if kind in (KIND_RUFF, KIND_PYTEST):
            ruff = self.check_python(workdir, runner)
            if not ruff.ok:
                return ruff
            if kind == KIND_PYTEST:
                return self.check_tests(workdir, runner, kind)
            return ruff
        return CommandResult(1, f"no verification command for {kind}")
