"""TEMPORARY, removed before the merge: put a failing test run into an issue.

The Actions log is only readable from a signed-in session, and the API reports the
failing step but not its output. This reads a pytest log and writes its tail into a
new issue, which anyone can read. Delete this file and its workflow step before the
merge.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

LIMIT = 55_000


def main(argv: list[str]) -> int:
    path = Path(argv[1] if len(argv) > 1 else "/tmp/failing.txt")
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else "no output"
    repo = os.environ["GITHUB_REPOSITORY"]
    run_url = "{}/{}/actions/runs/{}".format(
        os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
        repo,
        os.environ.get("GITHUB_RUN_ID", ""),
    )
    payload = json.dumps(
        {
            "title": "CI diagnostic: the failing test on feat/tool-runtime",
            "body": f"Run: {run_url}\n\n```\n{text[-LIMIT:]}\n```\n",
        }
    ).encode()
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/issues",
        data=payload,
        headers={
            "Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request) as response:
        print("the diagnostic issue:", response.status)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
