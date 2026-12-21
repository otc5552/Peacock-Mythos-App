"""GitHub, with the token the person put in the vault.

Reads are safe; anything that writes to their account is a decision, so it is a MODERATE risk
tool and the Sentinel puts a card in front of it naming the account and the repository. The token
is read at the moment of use and never appears in an argument, a result or a log.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from peacock_mythos.schema import RiskLevel, ToolResult
from peacock_mythos.tools.base import BaseTool, CallAssessment
from peacock_mythos.vault.vault import CredentialVault

API = "https://api.github.com"
TOKEN_NAME = "GITHUB_TOKEN"


class GitHub(BaseTool):
    name: str = "github"
    description: str = (
        "The user's GitHub, through the token they saved in Connections. Actions: "
        "`list_repos` (what they can see, newest first), `list_issues` (owner, repo, state), "
        "`get_issue` (owner, repo, number), `create_issue` (owner, repo, title, body), "
        "`list_prs` (owner, repo, state), `get_pr` (owner, repo, number), "
        "`pr_files` (owner, repo, number: what a pull request changes), "
        "`list_runs` (owner, repo: recent workflow runs and their conclusions). "
        "Reading is free; creating an issue asks the user first. Use it for anything about their "
        "repositories, issues, pull requests or CI - do not guess an answer about their code."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "list_repos",
                    "list_issues",
                    "get_issue",
                    "create_issue",
                    "list_prs",
                    "get_pr",
                    "pr_files",
                    "list_runs",
                ],
            },
            "owner": {"type": "string"},
            "repo": {"type": "string"},
            "number": {"type": "integer"},
            "title": {"type": "string"},
            "body": {"type": "string"},
            "state": {"type": "string", "enum": ["open", "closed", "all"]},
            "limit": {"type": "integer"},
        },
        "required": ["action"],
    }
    risk: RiskLevel = RiskLevel.SAFE
    vault: CredentialVault

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        a = super().assess(args)
        action = str(args.get("action") or "?")
        where = f"{args.get('owner') or '?'}/{args.get('repo') or '?'}"
        if action == "create_issue":
            a.risk = RiskLevel.MODERATE
            a.summary = f"github create_issue: {where} - {str(args.get('title') or '')[:60]}"
        else:
            a.summary = f"github {action}" + (f": {where}" if args.get("repo") else "")
        return a

    def _call(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> tuple[int, Any]:
        token = self.vault.get(TOKEN_NAME) or ""
        if not token:
            return 0, "no GitHub token saved (Connections → GitHub)"
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(
            API + path,
            method=method,
            data=data,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            return exc.code, body[:400]
        except Exception as exc:  # noqa: BLE001
            return 0, f"{type(exc).__name__}: {exc}"

    async def execute(
        self,
        action: str = "",
        owner: str | None = None,
        repo: str | None = None,
        number: int | None = None,
        title: str | None = None,
        body: str | None = None,
        state: str | None = None,
        limit: int | None = None,
        **_: Any,
    ) -> ToolResult:
        def need(*values: Any) -> str | None:
            for value, label in values:
                if not value:
                    return f"`{label}` is required"
            return None

        missing = need((action, "action"))
        if missing:
            return ToolResult.fail(missing)

        if action == "list_repos":
            per_page = min(limit or 20, 50)
            code, data = self._call("GET", f"/user/repos?sort=updated&per_page={per_page}")
            if code != 200:
                return ToolResult.fail(f"GitHub answered {code}: {data}")
            lines = [
                f"- {r['full_name']} ({'private' if r.get('private') else 'public'}, "
                f"updated {str(r.get('updated_at'))[:10]})"
                for r in data
            ]
            return ToolResult(output="\n".join(lines) or "no repositories")

        if action in (
            "list_issues",
            "list_prs",
            "get_pr",
            "pr_files",
            "get_issue",
            "create_issue",
            "list_runs",
        ):
            missing = need((owner, "owner"), (repo, "repo"))
            if missing:
                return ToolResult.fail(missing)

        if action == "list_issues":
            state = state or "open"
            code, data = self._call(
                "GET", f"/repos/{owner}/{repo}/issues?state={state}&per_page={min(limit or 20, 50)}"
            )
            if code != 200:
                return ToolResult.fail(f"GitHub answered {code}: {data}")
            lines = [
                f"- #{i['number']} {i['title']} [{i['state']}]"
                for i in data
                if "pull_request" not in i
            ]
            return ToolResult(output="\n".join(lines) or f"no {state} issues")

        if action == "get_issue":
            if number is None:
                return ToolResult.fail("`number` is required")
            code, data = self._call("GET", f"/repos/{owner}/{repo}/issues/{number}")
            if code != 200:
                return ToolResult.fail(f"GitHub answered {code}: {data}")
            return ToolResult(
                output=f"#{data['number']} {data['title']} [{data['state']}]\n\n{data.get('body') or ''}"
            )

        if action == "create_issue":
            if not title:
                return ToolResult.fail("`title` is required")
            code, data = self._call(
                "POST",
                f"/repos/{owner}/{repo}/issues",
                {"title": title, "body": body or ""},
            )
            if code not in (200, 201):
                return ToolResult.fail(f"GitHub answered {code}: {data}")
            return ToolResult(
                output=f"created #{data['number']}: {data['title']}\n{data['html_url']}"
            )

        if action == "list_prs":
            state = state or "open"
            code, data = self._call(
                "GET", f"/repos/{owner}/{repo}/pulls?state={state}&per_page={min(limit or 20, 50)}"
            )
            if code != 200:
                return ToolResult.fail(f"GitHub answered {code}: {data}")
            lines = [
                f"- #{p['number']} {p['title']} [{p['state']}] {p['head']['ref']} → {p['base']['ref']}"
                for p in data
            ]
            return ToolResult(output="\n".join(lines) or f"no {state} pull requests")

        if action == "get_pr":
            if number is None:
                return ToolResult.fail("`number` is required")
            code, data = self._call("GET", f"/repos/{owner}/{repo}/pulls/{number}")
            if code != 200:
                return ToolResult.fail(f"GitHub answered {code}: {data}")
            return ToolResult(
                output=(
                    f"#{data['number']} {data['title']} [{data['state']}] "
                    f"{data['head']['ref']} → {data['base']['ref']}\n"
                    f"mergeable: {data.get('mergeable')}, checks: {data.get('mergeable_state')}\n\n"
                    f"{data.get('body') or ''}"
                )
            )

        if action == "pr_files":
            if number is None:
                return ToolResult.fail("`number` is required")
            code, data = self._call(
                "GET", f"/repos/{owner}/{repo}/pulls/{number}/files?per_page=100"
            )
            if code != 200:
                return ToolResult.fail(f"GitHub answered {code}: {data}")
            lines = [
                f"- {f['filename']} (+{f['additions']}/-{f['deletions']}, {f['status']})"
                for f in data
            ]
            return ToolResult(output="\n".join(lines) or "the pull request changes no files")

        if action == "list_runs":
            code, data = self._call(
                "GET", f"/repos/{owner}/{repo}/actions/runs?per_page={min(limit or 10, 30)}"
            )
            if code != 200:
                return ToolResult.fail(f"GitHub answered {code}: {data}")
            runs = data.get("workflow_runs", []) if isinstance(data, dict) else []
            lines = [
                f"- {r['name']} #{r['run_number']} {r['status']}/{r.get('conclusion')} "
                f"{r['head_branch']} {str(r.get('created_at'))[:16]}"
                for r in runs
            ]
            return ToolResult(output="\n".join(lines) or "no workflow runs")

        return ToolResult.fail(f"unknown action '{action}'")


__all__ = ["GitHub"]
