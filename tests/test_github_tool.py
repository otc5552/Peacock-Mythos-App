"""The GitHub tool: reads are safe, a write is a card, and the token never leaks.

The HTTP layer is replaced here, so what is tested is the tool's own behaviour: what it asks
GitHub for, how it renders an answer, when it refuses, and what the Sentinel sees before a write.
"""

import pytest

from peacock_mythos.schema import RiskLevel
from peacock_mythos.tools.github_tool import GitHub
from peacock_mythos.vault.vault import CredentialVault


def _tool(tmp_path, responses):
    vault = CredentialVault(tmp_path / "v.json", tmp_path / "v.key")
    tool = GitHub(vault=vault)
    calls = []

    def fake_call(method, path, payload=None):
        calls.append((method, path, payload))
        return responses.pop(0) if responses else (200, {})

    tool._call = fake_call  # type: ignore[method-assign]
    return tool, vault, calls


@pytest.mark.asyncio
async def test_no_token_says_what_to_do(tmp_path):
    # the real _call, so the token check runs: it returns before any request is made
    vault = CredentialVault(tmp_path / "v.json", tmp_path / "v.key")
    tool = GitHub(vault=vault)
    result = await tool.execute(action="list_repos")
    assert not result.ok
    assert "no GitHub token saved" in (result.error or "")


@pytest.mark.asyncio
async def test_list_repos_renders_what_github_returned(tmp_path):
    tool, vault, calls = _tool(
        tmp_path,
        [
            (
                200,
                [
                    {
                        "full_name": "otc5552/Peacock-Mythos-App",
                        "private": False,
                        "updated_at": "2026-12-21T10:00:00Z",
                    }
                ],
            )
        ],
    )
    vault.set("GITHUB_TOKEN", "ghp_x")
    result = await tool.execute(action="list_repos")
    assert "otc5552/Peacock-Mythos-App" in result.output
    assert calls[0][1].startswith("/user/repos")


@pytest.mark.asyncio
async def test_a_failed_call_keeps_githubs_own_words(tmp_path):
    tool, vault, _ = _tool(tmp_path, [(404, "Not Found")])
    vault.set("GITHUB_TOKEN", "ghp_x")
    result = await tool.execute(action="list_issues", owner="o", repo="r")
    assert not result.ok and "404" in (result.error or "")


def test_create_issue_is_moderate_and_names_the_target(tmp_path):
    tool, _, _ = _tool(tmp_path, [])
    assessment = tool.assess(
        {"action": "create_issue", "owner": "o", "repo": "r", "title": "Fix the icon"}
    )
    assert assessment.risk is RiskLevel.MODERATE
    assert "o/r" in assessment.summary and "Fix the icon" in assessment.summary


def test_reads_are_safe(tmp_path):
    tool, _, _ = _tool(tmp_path, [])
    assert tool.assess({"action": "list_runs", "owner": "o", "repo": "r"}).risk is RiskLevel.SAFE


@pytest.mark.asyncio
async def test_missing_owner_is_refused_before_any_call(tmp_path):
    tool, vault, calls = _tool(tmp_path, [])
    vault.set("GITHUB_TOKEN", "ghp_x")
    result = await tool.execute(action="list_prs", owner="o")
    assert not result.ok and "repo" in (result.error or "")
    assert calls == []


@pytest.mark.asyncio
async def test_pr_files_lists_the_diff_shape(tmp_path):
    tool, vault, _ = _tool(
        tmp_path,
        [
            (
                200,
                [
                    {
                        "filename": "app/Main.kt",
                        "additions": 12,
                        "deletions": 3,
                        "status": "modified",
                    }
                ],
            )
        ],
    )
    vault.set("GITHUB_TOKEN", "ghp_x")
    result = await tool.execute(action="pr_files", owner="o", repo="r", number=7)
    assert "app/Main.kt" in result.output and "+12/-3" in result.output
