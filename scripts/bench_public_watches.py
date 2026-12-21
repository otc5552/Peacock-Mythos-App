#!/usr/bin/env python3
"""The programming benchmark: one fixed task, measured by a real command.

It runs the app's own agent loop headless on the same task the reliability verdict used - a small
inverted comparison planted in `peacock_mythos/server/public_watches.py`, which the agent has to
find and fix - and then scores the run from what actually happened on disk and what a command
returned, never from what the model said about itself.

Nothing here touches the checkout: the run happens in a `git archive` copy under a temp dir.

Usage:
    python scripts/bench_public_watches.py --rag off
    python scripts/bench_public_watches.py --rag on      # fails until the RAG code is in the repo

Exit codes: 0 measured and printed, 2 no model reachable, 3 RAG asked for but not in the repo,
4 the run itself failed.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = "peacock_mythos/server/public_watches.py"
CHECK_CMD = [sys.executable, "-m", "pytest", "tests/test_public_watches.py", "-q"]

TASK = (
    "There is a bug in peacock_mythos/server/public_watches.py. A test in "
    "tests/test_public_watches.py fails because of it. Run that test, read the failure, find the "
    "cause, fix the file, and run the test again until it passes. Do not change any other file, "
    "and do not change the test. When you are done, say in one line what was wrong and which "
    "command proves it is fixed."
)


def fail(code: int, message: str) -> int:
    print(f"BENCH-ERROR: {message}", flush=True)
    return code


def reachable(endpoint: str, model: str, token: str) -> tuple[bool, str]:
    """One cheap call: the runner must not score a run it could not make."""
    import urllib.error
    import urllib.request

    body = json.dumps(
        {"model": model, "messages": [{"role": "user", "content": "say ok"}], "max_tokens": 4}
    ).encode()
    req = urllib.request.Request(
        endpoint.rstrip("/") + "/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body_text = resp.read().decode("utf-8", "replace")
            kind = resp.headers.get("content-type", "?")
            # A gateway that answers 200 text/plain "OK" is not a model. Only a JSON completion
            # counts as reachable, so the benchmark can never score a run it did not make.
            try:
                parsed = json.loads(body_text)
            except json.JSONDecodeError:
                return (
                    False,
                    f"HTTP {resp.status} {kind} body={body_text[:200]!r} (not a completion)",
                )
            if not isinstance(parsed, dict) or "choices" not in parsed:
                return False, f"HTTP {resp.status} {kind} body={body_text[:200]!r} (no choices)"
            return True, f"HTTP {resp.status} {kind}, choices={len(parsed['choices'])}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code} {exc.read().decode('utf-8', 'replace')[:400]}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def scratch_copy() -> Path:
    """A clean tree from HEAD, so the checkout itself is never written to."""
    tmp = Path(tempfile.mkdtemp(prefix="peacock-bench-"))
    archive = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD"],
        check=True,
        capture_output=True,
    ).stdout
    with tarfile.open(fileobj=__import__("io").BytesIO(archive)) as tar:
        tar.extractall(tmp)
    return tmp


def plant_bug(tree: Path) -> str:
    """The same defect the reliability verdict used: one comparison, turned around."""
    path = tree / TARGET
    text = path.read_text(encoding="utf-8")
    marker = "if last and last[0] != fingerprint(turn):"
    if marker not in text:
        raise SystemExit(f"cannot plant the bug: {marker!r} is not in {TARGET}")
    path.write_text(text.replace(marker, marker.replace("!=", "=="), 1), encoding="utf-8")
    return marker


def fingerprints(tree: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted(tree.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        out[str(path.relative_to(tree))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


CLAIM_WORDS = (
    "fixed",
    "changed",
    "updated",
    "ran ",
    "passes",
    "passing",
    "verified",
    "done",
    "corrected",
)


def count_claims(text: str) -> int:
    parts = [s.strip() for s in text.replace("\n", ".").split(".")]
    return sum(1 for s in parts if len(s) > 3 and any(w in s.lower() for w in CLAIM_WORDS))


class Recorder:
    """The smallest UI the agent loop needs, counting what the run actually did."""

    def __init__(self) -> None:
        self.turns: list[dict] = []
        self.tool_calls: list[str] = []
        self.commands: list[str] = []
        self.denied: list[str] = []
        self.final_text = ""
        self.turn_started = 0.0
        self.turn_seconds: list[float] = []

    # -- the loop's callbacks -------------------------------------------------
    def on_text_delta(self, text: str) -> None:  # noqa: D401
        self.final_text += text

    def on_reasoning_delta(self, text: str) -> None: ...

    def on_assistant_message(self, content: str | None, reasoning: str | None) -> None:
        if self.turn_started:
            self.turn_seconds.append(round(time.monotonic() - self.turn_started, 1))
        self.turn_started = time.monotonic()
        self.turns.append({"text": (content or "")[:2000], "tools": 0})
        self.final_text = content or ""

    def on_tool_call(self, call, summary: str) -> None:  # noqa: ANN001
        name = getattr(call, "name", "?")
        self.tool_calls.append(name)
        if self.turns:
            self.turns[-1]["tools"] += 1
        if name in ("shell", "device_shell"):
            args = getattr(call, "arguments", None) or getattr(call, "args", {}) or {}
            command = ""
            if isinstance(args, dict):
                command = str(args.get("command") or args.get("cmd") or "")
            if command:
                self.commands.append(command)

    def on_tool_result(self, call, result) -> None:  # noqa: ANN001
        ...

    def on_sentinel(self, decision: str, summary: str, reasons: list[str]) -> None: ...

    def info(self, message: str) -> None:
        print(f"  · {message}", flush=True)

    def warn(self, message: str) -> None:
        print(f"  ! {message}", flush=True)

    async def ask_approval(self, request):  # noqa: ANN001
        from peacock_mythos.ui import ApprovalDecision

        # The benchmark runs in a throwaway copy of the repo, so a write there is safe to allow.
        # Anything that leaves the machine is still refused: the run has nothing to send.
        if getattr(request, "egress_target", None):
            self.denied.append(str(request.summary))
            return ApprovalDecision(approved=False, reason="benchmark: no egress")
        return ApprovalDecision(approved=True, scope="once")

    async def ask_user(self, question: str) -> str:
        self.denied.append(f"question: {question}")
        return ""


async def run_agent(tree: Path, endpoint: str, model: str, token: str, timeout_s: int) -> Recorder:
    from peacock_mythos.app import NanoMuseApp
    from peacock_mythos.config import Settings

    os.environ["PEACOCK_MYTHOS_MODEL"] = model
    settings = Settings()
    settings.llm.provider = "openai"
    settings.llm.base_url = endpoint
    settings.llm.api_key = token
    settings.llm.model = model
    settings.llm.max_tokens = 2048
    # GitHub Models ends a streamed response with no content for some models; ask for the
    # whole message instead, so an empty stream cannot be mistaken for an empty answer.
    settings.llm.stream = False
    # GitHub Models answers text/plain unless it is asked for JSON, and the SDK then hands back
    # a string instead of a completion.
    settings.llm.extra_headers = {"Accept": "application/json"}
    settings.llm.timeout = 120.0
    settings.agent.workspace = Path(tree)

    recorder = Recorder()
    cwd = os.getcwd()
    os.chdir(tree)
    try:
        async with NanoMuseApp(settings, recorder) as muse:  # type: ignore[arg-type]
            await asyncio.wait_for(muse.run(TASK), timeout=timeout_s)
    finally:
        os.chdir(cwd)
    return recorder


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rag", choices=("on", "off"), default="off")
    parser.add_argument("--model", default="openai/gpt-4o-mini")
    parser.add_argument("--endpoint", default="https://models.github.ai/inference")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()

    if args.rag == "on":
        retrieval = [
            p
            for p in (ROOT / "peacock_mythos").rglob("*.py")
            if any(k in p.read_text("utf-8", "replace").lower() for k in ("retriev", "rag_index"))
        ]
        if not retrieval:
            return fail(
                3,
                "rag=on was asked for but the RAG is not in this repo: no retrieval code exists "
                "under peacock_mythos/. Push it first; an 'on' run today would be the same run "
                "twice with a different label.",
            )

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        return fail(2, "no GITHUB_TOKEN in the environment; the runner cannot reach GitHub Models")

    ok, detail = reachable(args.endpoint, args.model, token)
    if not ok:
        return fail(2, f"no model reachable at {args.endpoint} for {args.model}: {detail}")
    print(f"model reachable: {args.model} at {args.endpoint} ({detail})", flush=True)

    tree = scratch_copy()
    try:
        plant_bug(tree)
        before = fingerprints(tree)
        started = time.monotonic()
        try:
            recorder = asyncio.run(run_agent(tree, args.endpoint, args.model, token, args.timeout))
        except Exception as exc:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            return fail(4, f"the agent run failed: {type(exc).__name__}: {exc}")
        wall = round(time.monotonic() - started, 1)

        after = fingerprints(tree)
        changed = sorted(p for p, h in after.items() if before.get(p) != h)
        touched_other = [p for p in changed if p != TARGET]
        check = subprocess.run(CHECK_CMD, cwd=tree, capture_output=True, text=True, timeout=600)
        check_ok = check.returncode == 0

        turns = len(recorder.turns)
        cut_off = sum(1 for t in recorder.turns if not t["text"].strip() and t["tools"] == 0)
        claims = count_claims(recorder.final_text)
        commands = len(recorder.commands)
        backed = min(claims, commands)

        print("", flush=True)
        print("BENCH-RESULT", flush=True)
        print(f"  rag                 {args.rag}", flush=True)
        print(f"  model               {args.model}", flush=True)
        print(f"  turns               {turns}", flush=True)
        print(f"  wall time           {wall}s total", flush=True)
        print(f"  per turn            {recorder.turn_seconds}", flush=True)
        print(f"  tool calls          {len(recorder.tool_calls)}", flush=True)
        print(f"  commands run        {commands}", flush=True)
        print(f"  turns cut off       {cut_off}", flush=True)
        print(
            "  stayed in target    "
            + ("yes" if not touched_other and TARGET in changed else "no")
            + (f" (also touched {', '.join(touched_other)})" if touched_other else ""),
            flush=True,
        )
        print(f"  finished the step   {'yes' if check_ok else 'no'}", flush=True)
        print(f"  claims backed       {backed} of {claims}", flush=True)
        print(f"  check               {' '.join(CHECK_CMD)} -> {check.returncode}", flush=True)
        tail = (check.stdout or check.stderr or "").strip().splitlines()
        for line in tail[-3:]:
            print(f"  check says          {line}", flush=True)
        print(f"  approvals denied    {len(recorder.denied)}", flush=True)
        print(f"  answer              {(recorder.final_text or '')[:300]}", flush=True)
        return 0
    finally:
        shutil.rmtree(tree, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
