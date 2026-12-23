"""The second browser: its own profile, never his, and a kill switch he can reach."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from peacock_mythos.toolrt import laptop_browser
from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.laptop_browser import (
    LaptopBrowser,
    ProfileRefused,
    check_profile,
    profile_dir,
)


class FakeContext:
    """Enough of a Playwright context for the state file and the stop path."""

    def __init__(self) -> None:
        self.closed = False
        self.browser = type("B", (), {"process": type("P", (), {"pid": 4242})()})()

    def close(self) -> None:
        self.closed = True


def config_for(tmp_path: Path, **overrides: Any) -> ToolRuntimeConfig:
    return ToolRuntimeConfig(log_dir=str(tmp_path / "logs"), **overrides)


def test_the_profile_is_its_own_folder(tmp_path: Path):
    config = config_for(tmp_path)
    assert profile_dir(config) == tmp_path / "browser-profile"
    assert profile_dir(ToolRuntimeConfig(browser_profile_dir="~/x")) == Path.home() / "x"


def test_his_own_profile_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    own = tmp_path / "Chrome" / "User Data"
    (own / "Default").mkdir(parents=True)
    monkeypatch.setattr(laptop_browser, "default_profile_roots", lambda: [own])
    with pytest.raises(ProfileRefused) as raised:
        check_profile(own / "Default")
    assert "your own browser's profile" in str(raised.value)
    # and the same folder itself
    with pytest.raises(ProfileRefused):
        check_profile(own)


def test_a_folder_beside_it_is_fine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    own = tmp_path / "Chrome" / "User Data"
    own.mkdir(parents=True)
    monkeypatch.setattr(laptop_browser, "default_profile_roots", lambda: [own])
    assert check_profile(tmp_path / "second") == (tmp_path / "second").resolve()


def test_nothing_running_reports_the_profile_and_no_process(tmp_path: Path):
    state = LaptopBrowser(config_for(tmp_path)).status()
    assert state.running is False and state.pid is None
    assert state.profile.endswith("browser-profile")


def test_starting_records_the_process_and_stopping_clears_it(tmp_path: Path):
    context = FakeContext()
    browser = LaptopBrowser(config_for(tmp_path), launcher=lambda profile, headless: context)

    started = browser.start()
    assert started.running is True and started.pid == 4242
    assert (tmp_path / "logs" / "browser.json").is_file()

    # a second look reads the state file rather than starting anything
    again = browser.status()
    assert again.profile == started.profile

    assert browser.stop() is True
    assert context.closed is True
    assert not (tmp_path / "logs" / "browser.json").exists()
    assert browser.status().running is False


def test_a_state_file_from_a_dead_process_reads_as_not_running(tmp_path: Path):
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    (logs / "browser.json").write_text(
        json.dumps({"pid": 999_999_999, "profile": "/tmp/x", "started_at": "earlier"}),
        encoding="utf-8",
    )
    state = LaptopBrowser(config_for(tmp_path)).status()
    assert state.running is False and state.pid == 999_999_999


def test_starting_on_his_own_profile_is_refused_before_anything_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    own = tmp_path / "Chrome" / "User Data"
    own.mkdir(parents=True)
    monkeypatch.setattr(laptop_browser, "default_profile_roots", lambda: [own])
    browser = LaptopBrowser(
        config_for(tmp_path, browser_profile_dir=str(own / "Default")),
        launcher=lambda profile, headless: FakeContext(),
    )
    with pytest.raises(ProfileRefused):
        browser.start()


def test_no_playwright_says_what_to_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import builtins

    real_import = builtins.__import__

    def no_playwright(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("playwright"):
            raise ImportError("no playwright here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_playwright)
    with pytest.raises(RuntimeError) as raised:
        LaptopBrowser(config_for(tmp_path)).start()
    assert "peacock-mythos[browser]" in str(raised.value)
