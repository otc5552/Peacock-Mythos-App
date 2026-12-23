"""The memory plan: one model loaded, the other swapped out, and never both by accident."""

from __future__ import annotations

from pathlib import Path

import pytest

from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.supervisor import ModelHost, ModelServer


class FakeProcess:
    """A child that never really runs: enough of Popen for the host's bookkeeping."""

    def __init__(self, *args: object, **kwargs: object):
        self.args = args
        self.kwargs = kwargs
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = 0

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode or 0


def make_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, healthy: bool = True, **overrides: object
) -> ModelHost:
    config = ToolRuntimeConfig(
        models_dir=str(tmp_path),
        log_dir=str(tmp_path / "logs"),
        health_interval=0.01,
        load_timeout=0.5,
        restart_delay=0.0,
        **overrides,
    )
    config.model_path = str(tmp_path / "general.gguf")
    config.code.model_path = str(tmp_path / "code.gguf")
    Path(config.model_path).write_bytes(b"g")
    Path(config.code.model_path).write_bytes(b"c")
    monkeypatch.setattr(ModelServer, "healthy", lambda self: healthy)
    return ModelHost(
        config,
        log_dir=tmp_path / "logs",
        popen=FakeProcess,  # type: ignore[arg-type]
    )


def test_the_two_models_do_not_fit_the_budget_so_one_runs_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    host = make_host(tmp_path, monkeypatch, ram_budget_gb=16.0)
    assert host.budget_allows_both() is False
    assert host.exclusive() is True


def test_a_bigger_machine_may_keep_both_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    host = make_host(tmp_path, monkeypatch, one_model_at_a_time=False, ram_budget_gb=64.0)
    assert host.budget_allows_both() is True
    assert host.exclusive() is False


def test_the_flag_cannot_beat_the_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # asked for both, but the config's own numbers say they do not fit
    host = make_host(tmp_path, monkeypatch, one_model_at_a_time=False, ram_budget_gb=16.0)
    assert host.exclusive() is True


def test_asking_for_the_other_model_unloads_the_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    host = make_host(tmp_path, monkeypatch)
    code = host.ensure("code")
    assert host.resident == "code"
    assert code.alive()

    general = host.ensure("general")
    assert host.resident == "general"
    assert general.alive()
    assert code.alive() is False
    assert code.process is None


def test_the_same_model_twice_does_not_restart_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    host = make_host(tmp_path, monkeypatch)
    first = host.ensure("code")
    process = first.process
    second = host.ensure("code")
    assert second is first
    assert second.process is process


def test_a_model_that_never_answers_is_reported_with_its_own_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    host = make_host(tmp_path, monkeypatch, healthy=False)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs" / "server-code.log").write_text("error: failed to load model\n")
    with pytest.raises(RuntimeError) as raised:
        host.ensure("code")
    message = str(raised.value)
    assert "did not answer" in message
    assert "failed to load model" in message


def test_a_model_that_is_not_on_disk_says_how_to_get_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    host = make_host(tmp_path, monkeypatch)
    (tmp_path / "code.gguf").unlink()
    with pytest.raises(RuntimeError) as raised:
        host.ensure("code")
    assert "models pull code" in str(raised.value)


def test_stop_all_leaves_nothing_running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    host = make_host(tmp_path, monkeypatch)
    host.ensure("code")
    host.stop_all()
    assert host.resident is None


def test_the_two_servers_get_their_own_ports_and_flags(tmp_path: Path):
    config = ToolRuntimeConfig(models_dir=str(tmp_path))
    general = config.server_argv_for("general")
    code = config.server_argv_for("code")
    assert general[general.index("--port") + 1] == "9931"
    assert code[code.index("--port") + 1] == "9932"
    # the flag that makes a mixture-of-experts model fit a small card
    assert "-ncmoe" in code
    assert "-ncmoe" not in general


def test_each_model_keeps_the_sampling_its_card_asks_for(tmp_path: Path):
    config = ToolRuntimeConfig(models_dir=str(tmp_path))
    assert config.sampling_for("code")["temperature"] == 0.6
    assert config.sampling_for("general")["temperature"] == 1.0
