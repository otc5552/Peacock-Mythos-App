"""The loop: reproduce, change, verify, publish or stop - with every attempt on the record."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from peacock_mythos.repair.signals import Failure, parse_failure
from peacock_mythos.repair.strategies import Change, apply_strategy
from peacock_mythos.repair.verify import CommandResult, Runner, SubprocessRunner, Verifier

# Nothing here may be touched by an automatic change, whatever the failure says.
DENY_PATTERNS = (
    r"^\.github/workflows/",
    r"^\.github/actions/",
    r"(^|/)\.env",
    r"\.jks$",
    r"keystore\.properties$",
    r"(^|/)secrets?/",
    r"(^|/)credentials",
)

DEFAULT_ATTEMPTS = 3


@dataclass
class Attempt:
    number: int
    change: Change | None
    diff: str = ""
    verified: bool = False
    failure: Failure | None = None
    output: str = ""

    def to_json(self) -> dict:
        return {
            "attempt": self.number,
            "summary": self.change.summary if self.change else "",
            "files": list(self.change.files) if self.change else [],
            "note": self.change.note if self.change else "",
            "verified": self.verified,
            "diff": self.diff,
            "failure": self.failure.line_text() if self.failure else None,
        }


@dataclass
class RepairReport:
    failure: Failure
    attempts: list[Attempt] = field(default_factory=list)
    fixed: bool = False
    branch: str = ""
    scratch: str = ""
    pushed: bool = False
    pr_url: str | None = None
    log_path: str = ""
    notes: list[str] = field(default_factory=list)
    verify_output: str = ""

    @property
    def stopped_reason(self) -> str:
        if self.fixed:
            return "verified green"
        if self.notes:
            return self.notes[-1]
        return "no attempt produced a verified change"

    def render(self) -> str:
        lines = ["# Repair report", ""]
        lines.append(f"**Failure:** `{self.failure.kind}` at `{self.failure.where()}`")
        lines.append(f"**What it said:** {self.failure.message.strip() or '(nothing)'}")
        if self.failure.test:
            lines.append(f"**Test:** `{self.failure.test}`")
        lines.append("")
        lines.append(
            f"**Outcome:** {'fixed and verified' if self.fixed else 'stopped - ' + self.stopped_reason}"
        )
        if self.fixed:
            lines.append(
                f"**Branch:** `{self.branch}`" + (f" · PR {self.pr_url}" if self.pr_url else "")
            )
            if self.pushed:
                lines.append("**Pushed:** yes, branch only - nothing merged, nothing force-pushed")
        lines.append("")
        lines.append("## Attempts")
        if not self.attempts:
            lines.append("- none: the loop stopped before changing anything")
        for attempt in self.attempts:
            change = attempt.change
            headline = (
                change.summary
                if change and change.summary
                else (change.note if change else "no strategy")
            )
            lines.append(
                f"{attempt.number}. {headline} - {'verified' if attempt.verified else 'not verified'}"
            )
            if attempt.diff:
                lines.append("")
                lines.append("```diff")
                lines.append(attempt.diff.strip()[:4000])
                lines.append("```")
        if self.failure.excerpt:
            lines += [
                "",
                "## What the log said",
                "",
                "```",
                self.failure.excerpt.strip()[:2000],
                "```",
            ]
        if self.notes:
            lines += ["", "## Notes", ""] + [f"- {n}" for n in self.notes]
        lines += ["", f"_Attempt log: `{self.log_path}`_", ""]
        return "\n".join(lines)


def _denied(paths: tuple[str, ...]) -> str | None:
    for path in paths:
        for pattern in DENY_PATTERNS:
            if re.search(pattern, path):
                return path
    return None


class RepairLoop:
    """One command, one report. The loop never merges, never forces, never touches CI config."""

    def __init__(
        self,
        repo: Path,
        runner: Runner | None = None,
        verifier: Verifier | None = None,
        max_attempts: int = DEFAULT_ATTEMPTS,
        allow_pr: bool = False,
        scratch_root: Path | None = None,
        log_dir: Path | None = None,
        publish: bool = True,
    ) -> None:
        self.repo = Path(repo).resolve()
        self.runner = runner or SubprocessRunner()
        self.verifier = verifier or Verifier()
        self.max_attempts = max_attempts
        self.allow_pr = allow_pr
        self.scratch_root = Path(scratch_root) if scratch_root else self.repo.parent
        self.log_dir = Path(log_dir) if log_dir else self.repo / ".repair"
        self.publish = publish

    # -- git helpers -------------------------------------------------------------------------
    def _git(self, *args: str, cwd: Path | None = None) -> CommandResult:
        return self.runner.run(["git", *args], cwd or self.repo)

    def _clean_tree(self) -> str | None:
        status = self._git("status", "--porcelain")
        if not status.ok:
            return f"git status failed: {status.output.strip()[:200]}"
        if status.output.strip():
            return "the working tree has uncommitted changes; a repair needs a clean start"
        return None

    def _make_scratch(self, branch: str) -> tuple[Path | None, str | None]:
        scratch = self.scratch_root / f"repair-{branch.replace('/', '-')}"
        if scratch.exists():
            return None, f"{scratch} already exists; remove it or pick another name"
        result = self._git("worktree", "add", "-b", branch, str(scratch), "HEAD")
        if not result.ok:
            return None, f"could not create the scratch worktree: {result.output.strip()[:300]}"
        return scratch, None

    # -- the loop ----------------------------------------------------------------------------
    def run(self, signal_text: str, kind: str | None = None) -> RepairReport:
        failure = parse_failure(signal_text, kind=kind)
        report = RepairReport(failure=failure)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        report.branch = f"repair/{failure.kind}-{stamp}"

        blocked = self._clean_tree()
        if blocked:
            report.notes.append(blocked)
            return report

        scratch, error = self._make_scratch(report.branch)
        if scratch is None:
            report.notes.append(error or "no scratch copy")
            return report
        report.scratch = str(scratch)

        current = failure
        for number in range(1, self.max_attempts + 1):
            change = apply_strategy(current, scratch, self.runner)
            attempt = Attempt(number=number, change=change)
            report.attempts.append(attempt)
            if change is None:
                report.notes.append(f"attempt {number}: no strategy applies to {current.kind}")
                break
            if change.refuted:
                report.notes.append(f"attempt {number}: {change.note}")
                break
            if not change.made_a_change:
                report.notes.append(f"attempt {number}: {change.note or 'nothing changed'}")
                break
            denied = _denied(change.files)
            if denied:
                report.notes.append(
                    f"attempt {number}: refusing to change {denied} (protected path)"
                )
                break

            self._git("add", "-A", cwd=scratch)
            committed = self._git(
                "commit",
                "-m",
                f"repair: {change.summary}\n\nAttempt {number} of an automatic repair run.\n"
                f"Failure: {current.kind} at {current.where()}: {current.message.strip()[:300]}",
                cwd=scratch,
            )
            if not committed.ok:
                report.notes.append(
                    f"attempt {number}: commit failed: {committed.output.strip()[:300]}"
                )
                break
            attempt.diff = self._git("show", "--format=", "--patch", "HEAD", cwd=scratch).output

            verified = self.verifier.verify(scratch, self.runner, current.kind)
            attempt.verified = verified.ok
            attempt.output = verified.output
            report.verify_output = verified.output
            if verified.ok:
                report.fixed = True
                break
            attempt.failure = parse_failure(verified.output, kind=current.kind)
            current = attempt.failure
            if current.kind == "unknown":
                report.notes.append(
                    f"attempt {number}: the verification failed but named nothing the loop can read; stopping"
                )
                break

        if not report.fixed:
            if not report.notes:
                report.notes.append(
                    f"no verified fix within {self.max_attempts} attempt(s); the branch is left in the scratch copy "
                    "and nothing is pushed"
                )
            report.log_path = self._write_log(report)
            return report

        if self.publish:
            pushed = self._git("push", "-u", "origin", report.branch, cwd=scratch)
            report.pushed = pushed.ok
            if not pushed.ok:
                report.notes.append(f"push failed: {pushed.output.strip()[:300]}")
                report.fixed = False
        if report.pushed and self.allow_pr:
            report.pr_url = self._open_pr(scratch, report)
        report.log_path = self._write_log(report)
        return report

    def _open_pr(self, scratch: Path, report: RepairReport) -> str | None:
        body = report.render()
        created = self.runner.run(
            [
                "gh",
                "pr",
                "create",
                "--title",
                f"repair: {report.failure.kind} at {report.failure.where()}",
                "--body",
                body[:60000],
                "--head",
                report.branch,
            ],
            scratch,
        )
        if not created.ok:
            report.notes.append(f"gh pr create failed: {created.output.strip()[:300]}")
            return None
        match = re.search(r"https://\S+", created.output)
        return match.group(0) if match else None

    def _write_log(self, report: RepairReport) -> str:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        path = self.log_dir / f"{report.branch.replace('/', '-')}.jsonl"
        with path.open("w", encoding="utf-8") as handle:
            handle.write(
                json.dumps({"failure": report.failure.line_text(), "kind": report.failure.kind})
                + "\n"
            )
            for attempt in report.attempts:
                handle.write(json.dumps(attempt.to_json()) + "\n")
            handle.write(
                json.dumps(
                    {
                        "outcome": "fixed" if report.fixed else "stopped",
                        "branch": report.branch,
                        "pushed": report.pushed,
                        "notes": report.notes,
                    }
                )
                + "\n"
            )
        return str(path)
