"""The model files: status, a resumable pull, and a size check before the rename."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.models import ModelStore, PullError, human_bytes

BODY = b"x" * 5000


def config_for(tmp_path: Path, **overrides: object) -> ToolRuntimeConfig:
    config = ToolRuntimeConfig(models_dir=str(tmp_path), **overrides)
    config.code.size_bytes = len(BODY)
    config.code.model_path = str(tmp_path / "code.gguf")
    return config


def store_for(tmp_path: Path, handler) -> ModelStore:
    return ModelStore(config_for(tmp_path), transport=httpx.MockTransport(handler))


def test_both_models_are_listed_with_their_own_port_and_licence(tmp_path: Path):
    store = ModelStore(config_for(tmp_path))
    statuses = {status.key: status for status in store.statuses()}
    assert set(statuses) == {"general", "code"}
    assert statuses["general"].port == 9931
    assert statuses["code"].port == 9932
    assert statuses["code"].license == "Apache-2.0"
    assert "Mellum" in statuses["code"].base_model
    assert statuses["general"].present is False


def test_a_missing_file_is_not_ready(tmp_path: Path):
    ok, detail = ModelStore(config_for(tmp_path)).verify("code")
    assert ok is False
    assert "is not there" in detail


def test_a_file_of_the_wrong_size_is_not_ready(tmp_path: Path):
    path = tmp_path / "code.gguf"
    path.write_bytes(b"short")
    ok, detail = ModelStore(config_for(tmp_path)).verify("code")
    assert ok is False
    assert "expected" in detail


def test_pull_writes_the_file_and_reports_progress(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=BODY, headers={"content-length": str(len(BODY))})

    seen: list[tuple[int, int]] = []
    path = store_for(tmp_path, handler).pull("code", progress=lambda d, t: seen.append((d, t)))

    assert path.read_bytes() == BODY
    assert seen and seen[-1] == (len(BODY), len(BODY))
    assert not (tmp_path / "code.gguf.part").exists()


def test_a_stopped_pull_resumes_where_it_stopped(tmp_path: Path):
    half = len(BODY) // 2
    (tmp_path / "code.gguf.part").write_bytes(BODY[:half])
    asked: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        asked["range"] = request.headers.get("range", "")
        return httpx.Response(
            206,
            content=BODY[half:],
            headers={
                "content-range": f"bytes {half}-{len(BODY) - 1}/{len(BODY)}",
                "content-length": str(len(BODY) - half),
            },
        )

    path = store_for(tmp_path, handler).pull("code")

    assert asked["range"] == f"bytes={half}-"
    assert path.read_bytes() == BODY


def test_a_server_that_ignores_the_range_starts_over_cleanly(tmp_path: Path):
    (tmp_path / "code.gguf.part").write_bytes(b"junk")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=BODY, headers={"content-length": str(len(BODY))})

    path = store_for(tmp_path, handler).pull("code")
    assert path.read_bytes() == BODY


def test_a_short_file_is_never_renamed_into_place(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 10, headers={"content-length": "10"})

    with pytest.raises(PullError):
        store_for(tmp_path, handler).pull("code")
    assert not (tmp_path / "code.gguf").exists()


def test_an_error_from_the_host_is_a_pull_error(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(PullError):
        store_for(tmp_path, handler).pull("code")


def test_the_url_is_the_publishers_own_repository(tmp_path: Path):
    store = ModelStore(config_for(tmp_path))
    assert store.url("code") == (
        "https://huggingface.co/JetBrains/Mellum2.1-12B-A2.5B-Thinking-GGUF"
        "/resolve/main/Mellum2.1-12B-A2.5B-Thinking-Q4_K_M.gguf"
    )


def test_sizes_read_like_sizes():
    assert human_bytes(0) == "0 B"
    assert human_bytes(8_100_000_000) == "8.1 GB"
    assert human_bytes(7_500_000) == "7.5 MB"
