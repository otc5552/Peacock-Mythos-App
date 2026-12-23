"""The tool runtime's config: one file, read at startup, and it comes back the same."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from peacock_mythos.toolrt.config import (
    ENV_CONFIG_PATH,
    ToolRuntimeConfig,
    default_path,
    load_config,
    save_config,
)


def test_defaults_are_the_design_and_carry_the_attribution():
    config = ToolRuntimeConfig()
    assert config.model_name == "Mythos Peacock 4.5"
    assert config.base_model == "Gemma 4 12B"
    assert config.license == "Apache-2.0"
    # llama.cpp degrades tool calling on heavy KV quantization, so the default is f16
    assert config.kv_cache_type == "f16"
    assert config.max_retries == 2
    assert config.tool_limit == 12


def test_a_missing_file_is_the_defaults_not_an_error(tmp_path: Path):
    config = load_config(tmp_path / "absent.json")
    assert config == ToolRuntimeConfig()


def test_the_file_round_trips_exactly(tmp_path: Path):
    path = tmp_path / "toolrt.json"
    config = ToolRuntimeConfig(model_path="C:/models/gemma-4-12b-it-Q4_K_M.gguf", ctx_size=65536)
    save_config(config, path)
    assert load_config(path) == config
    # and the file is plain JSON a person can edit by hand
    assert json.loads(path.read_text(encoding="utf-8"))["model_name"] == "Mythos Peacock 4.5"


def test_the_server_command_is_built_from_the_file(tmp_path: Path):
    config = ToolRuntimeConfig(model_path="model.gguf", api_key="k", port=9940, ctx_size=16384)
    argv = config.server_argv()
    assert argv[0] == "llama-server"
    assert "--jinja" in argv
    assert argv[argv.index("--ctx-size") + 1] == "16384"
    assert argv[argv.index("--cache-type-k") + 1] == "f16"
    assert argv[argv.index("--cache-type-v") + 1] == "f16"
    assert argv[argv.index("--api-key") + 1] == "k"
    assert config.health_url() == "http://127.0.0.1:9931/health"
    assert config.chat_url() == "http://127.0.0.1:9931/v1/chat/completions"


def test_a_kv_quantization_the_design_rules_out_is_refused():
    with pytest.raises(ValueError):
        ToolRuntimeConfig(kv_cache_type="q4_k")


def test_the_env_override_names_the_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    target = tmp_path / "custom.json"
    monkeypatch.setenv(ENV_CONFIG_PATH, str(target))
    assert default_path() == target
