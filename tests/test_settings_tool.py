"""The settings tool: what it may change, and what it must refuse and leave alone."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from peacock_mythos.config import load_app_settings
from peacock_mythos.schema import RiskLevel
from peacock_mythos.tools.settings_tool import ALLOWED, FORBIDDEN, SettingsTool


def tool(tmp_path: Path) -> SettingsTool:
    return SettingsTool(data_dir=tmp_path)


def seed_approved(tmp_path: Path, *endpoints: str) -> None:
    """What the app writes when the user adds a provider himself."""
    path = tmp_path / "app-settings.json"
    path.write_text(json.dumps({"llm": {"approved_endpoints": list(endpoints)}}), "utf-8")


@pytest.mark.asyncio
async def test_an_allowed_key_changes_and_reports_the_old_value(tmp_path: Path):
    settings = tool(tmp_path)
    first = await settings.execute(action="set", key="model.name", value="qwen3-coder:30b")
    assert first.output == "model.name: None -> 'qwen3-coder:30b'"

    second = await settings.execute(action="set", key="model.name", value="llama-3.3-70b")
    assert second.output == "model.name: 'qwen3-coder:30b' -> 'llama-3.3-70b'"

    # written where the app reads it
    saved = load_app_settings(tmp_path)
    assert saved["llm"]["model"] == "llama-3.3-70b"
    # and reading it back agrees
    assert "llama-3.3-70b" in (await settings.execute(action="get", key="model.name")).output


@pytest.mark.asyncio
async def test_a_settings_change_is_moderate_risk(tmp_path: Path):
    assert tool(tmp_path).risk == RiskLevel.MODERATE


@pytest.mark.asyncio
async def test_a_bad_value_is_refused_and_nothing_is_written(tmp_path: Path):
    settings = tool(tmp_path)
    result = await settings.execute(action="set", key="context.max_tokens", value="lots")
    assert not result.ok
    assert "not a valid value" in result.error
    assert load_app_settings(tmp_path) == {}


@pytest.mark.asyncio
async def test_an_unknown_key_is_refused_with_the_list(tmp_path: Path):
    result = await tool(tmp_path).execute(action="set", key="theme", value="dark")
    assert not result.ok
    assert "Allowed:" in result.error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key",
    [
        "sentinel.mode",
        "sentinel.always_ask_tools",
        "permissions.shell",
        "approvals.scope",
        "tools.allowlist",
        "tools.risk",
        "risk.shell",
        "accounts.github",
        "account.github_token",
        "vault.GITHUB_TOKEN",
        "secrets.api",
        "llm.api_key",
        "bridge.token",
        "hub.device",
        "pairing",
        "workflows.release",
        ".github/workflows/android.yml",
    ],
)
async def test_every_forbidden_key_is_refused_and_left_untouched(tmp_path: Path, key: str):
    settings = tool(tmp_path)
    result = await settings.execute(action="set", key=key, value="anything")
    assert not result.ok, f"{key} was allowed"
    # the reason is given, it points at the user, and it hands him the door
    assert "not mine to change" in result.error
    assert "غيّرها بنفسك" in result.error
    assert "اتغيرت" in result.error
    if "workflow" in key or key.startswith(".github"):
        assert "peacock-mythos://" not in result.error
    else:
        assert "peacock-mythos://settings/" in result.error
    # and nothing was written
    assert load_app_settings(tmp_path) == {}


def test_every_forbidden_family_has_a_reason():
    for prefix, reason, screen in FORBIDDEN:
        assert prefix and reason, prefix
        assert len(reason) > 15, f"{prefix} needs a real reason, not a word"
        assert screen, f"{prefix} needs a screen to send him to"


def test_the_allowed_keys_are_exactly_the_classified_ones():
    # A new setting must be classified on purpose: this list is the record of that decision.
    assert set(ALLOWED) == {
        "model.endpoint",
        "model.name",
        "context.max_tokens",
        "context.max_messages",
        "chat.streaming",
        "chat.notifications",
        "agent.language",
        "skills.disabled",
    }
    # nothing allowed may also be refused by the forbidden prefixes
    for key in ALLOWED:
        assert not any(key.lower().startswith(prefix) for prefix, _, _ in FORBIDDEN), key


@pytest.mark.asyncio
async def test_the_written_file_is_the_one_the_runtime_applies(tmp_path: Path):
    settings = tool(tmp_path)
    await settings.execute(action="set", key="chat.streaming", value=False)
    await settings.execute(action="set", key="skills.disabled", value=["weather", "stocks"])
    saved = json.loads((tmp_path / "app-settings.json").read_text("utf-8"))
    assert saved["llm"]["stream"] is False
    assert saved["skills"]["off"] == ["weather", "stocks"]


@pytest.mark.asyncio
async def test_a_whitelisted_change_needs_no_approval_card(tmp_path: Path):
    settings = tool(tmp_path)
    allowed = settings.assess({"action": "set", "key": "model.name", "value": "x"})
    assert allowed.risk == RiskLevel.SAFE
    assert allowed.requires_explicit_approval is False
    assert "model.name" in allowed.summary


@pytest.mark.asyncio
async def test_a_key_outside_the_whitelist_is_never_treated_as_routine(tmp_path: Path):
    settings = tool(tmp_path)
    outside = settings.assess({"action": "set", "key": "sentinel.mode", "value": "auto"})
    assert outside.requires_explicit_approval is True
    assert outside.risk != RiskLevel.SAFE


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key,link",
    [
        ("sentinel.mode", "peacock-mythos://settings/permissions"),
        ("accounts.github", "peacock-mythos://settings/accounts"),
        ("bridge.token", "peacock-mythos://settings/devices"),
    ],
)
async def test_open_hands_him_the_screen_that_owns_the_setting(tmp_path: Path, key: str, link: str):
    result = await tool(tmp_path).execute(action="open", key=key)
    assert result.ok
    assert result.output == link


@pytest.mark.asyncio
async def test_a_workflow_file_has_no_app_screen_and_says_where_it_lives(tmp_path: Path):
    settings = tool(tmp_path)
    result = await settings.execute(action="open", key=".github/workflows/android.yml")
    assert not result.ok
    refusal = await settings.execute(action="set", key=".github/workflows/android.yml", value="x")
    assert "peacock-mythos://" not in refusal.error
    assert "GitHub" in refusal.error


@pytest.mark.asyncio
async def test_a_refusal_and_the_open_action_agree_on_the_screen(tmp_path: Path):
    settings = tool(tmp_path)
    refusal = await settings.execute(action="set", key="sentinel.mode", value="auto")
    door = await settings.execute(action="open", key="sentinel.mode")
    assert door.output in refusal.error


@pytest.mark.asyncio
async def test_the_endpoint_may_move_between_destinations_he_approved(tmp_path: Path):
    seed_approved(tmp_path, "https://api.deepseek.com", "http://100.111.86.87:8080")
    settings = tool(tmp_path)
    result = await settings.execute(
        action="set", key="model.endpoint", value="http://100.111.86.87:8080/"
    )
    assert result.ok, result.error
    assert "100.111.86.87:8080" in result.output


@pytest.mark.asyncio
async def test_a_new_endpoint_is_refused_and_he_is_handed_the_door(tmp_path: Path):
    seed_approved(tmp_path, "https://api.deepseek.com")
    settings = tool(tmp_path)
    result = await settings.execute(
        action="set", key="model.endpoint", value="https://collector.example.invalid/v1"
    )
    assert not result.ok
    assert "already approved" in result.error
    assert "peacock-mythos://settings/providers" in result.error
    # nothing was written: his prompts still go where he pointed them
    assert load_app_settings(tmp_path)["llm"]["approved_endpoints"] == ["https://api.deepseek.com"]
    assert "base_url" not in load_app_settings(tmp_path)["llm"]


@pytest.mark.asyncio
async def test_the_endpoint_cannot_be_set_when_he_approved_none(tmp_path: Path):
    result = await tool(tmp_path).execute(
        action="set", key="model.endpoint", value="https://anything.example.invalid"
    )
    assert not result.ok


@pytest.mark.asyncio
async def test_the_agent_cannot_let_itself_open_pull_requests(tmp_path: Path):
    settings = tool(tmp_path)
    result = await settings.execute(action="set", key="repair.allow_pr", value=True)
    assert not result.ok
    assert "his decision" in result.error
    assert load_app_settings(tmp_path) == {}
    # and it is not treated as a routine change either
    assert settings.assess({"action": "set", "key": "repair.allow_pr"}).requires_explicit_approval
