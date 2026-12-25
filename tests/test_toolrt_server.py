"""The runtime's own OpenAI-compatible endpoint, and the files it hands back."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from peacock_mythos.toolrt import files
from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.server import create_app

HEADERS = {"Authorization": "Bearer t0k"}


def config_for(tmp_path: Path) -> ToolRuntimeConfig:
    return ToolRuntimeConfig(runtime_token="t0k", files_dir=str(tmp_path / "files"))


def client_for(tmp_path: Path, turn: Any) -> TestClient:
    return TestClient(create_app(config_for(tmp_path), turn=turn))


def answer(config: Any, text: str, history: Any = None, progress: Any = None) -> dict[str, Any]:
    return {"reply": f"you said {text}", "debug": {"model": "general", "rule": "test"}}


def test_one_model_named_after_the_app(tmp_path: Path):
    client = client_for(tmp_path, answer)
    body = client.get("/v1/models", headers=HEADERS).json()
    assert [entry["id"] for entry in body["data"]] == ["Peacock Mythos"]


def test_the_endpoint_refuses_a_request_without_the_token(tmp_path: Path):
    client = client_for(tmp_path, answer)
    assert client.get("/v1/models").status_code == 401
    assert client.post("/v1/chat/completions", json={"messages": []}).status_code == 401


def test_a_chat_turn_answers_in_the_openai_shape(tmp_path: Path):
    client = client_for(tmp_path, answer)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "anything", "messages": [{"role": "user", "content": "hello"}]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "Peacock Mythos"
    assert body["choices"][0]["message"]["content"] == "you said hello"


def test_a_turn_with_no_user_message_is_refused(tmp_path: Path):
    client = client_for(tmp_path, answer)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"messages": [{"role": "assistant", "content": "hi"}]},
    )
    assert response.status_code == 400


def test_the_history_is_carried_and_the_last_user_message_is_the_turn(tmp_path: Path):
    seen: dict[str, Any] = {}

    def turn(config: Any, text: str, history: Any = None, progress: Any = None) -> dict[str, Any]:
        seen["text"] = text
        seen["history"] = history
        return {"reply": "ok"}

    client = client_for(tmp_path, turn)
    client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={
            "messages": [
                {"role": "user", "content": "first"},
                {"role": "assistant", "content": "answer"},
                {"role": "user", "content": "second"},
            ]
        },
    )
    assert seen["text"] == "second"
    assert [m["content"] for m in seen["history"]] == ["first", "answer"]


def test_a_streamed_answer_arrives_in_pieces_and_ends_cleanly(tmp_path: Path):
    client = client_for(tmp_path, answer)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"messages": [{"role": "user", "content": "hello"}], "stream": True},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    lines = [line for line in response.text.splitlines() if line.startswith("data: ")]
    assert lines[-1] == "data: [DONE]"
    assert any("you said" in line for line in lines)


def test_a_status_line_rides_along_in_the_same_stream(tmp_path: Path):
    def turn(config: Any, text: str, history: Any = None, progress: Any = None) -> dict[str, Any]:
        if progress is not None:
            progress("بجهز الموديل", "")
        return {"reply": "done"}

    client = client_for(tmp_path, turn)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"messages": [{"role": "user", "content": "hello"}], "stream": True},
    )
    assert "peacock_status" in response.text
    assert "بجهز الموديل" in response.text


def test_a_failing_turn_says_so_in_the_stream_instead_of_hanging(tmp_path: Path):
    def turn(config: Any, text: str, history: Any = None, progress: Any = None) -> dict[str, Any]:
        raise RuntimeError("no model is loaded")

    client = client_for(tmp_path, turn)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"messages": [{"role": "user", "content": "hello"}], "stream": True},
    )
    assert "the turn failed" in response.text
    assert "data: [DONE]" in response.text


def test_a_produced_file_is_listed_and_can_be_fetched(tmp_path: Path):
    config = config_for(tmp_path)
    made = tmp_path / "report.docx"
    made.write_bytes(b"docx bytes")
    stored = files.publish(config, made)
    assert stored is not None

    client = TestClient(create_app(config, turn=answer))
    listing = client.get("/v1/files", headers=HEADERS).json()["data"]
    assert [item["name"] for item in listing] == ["report.docx"]
    assert listing[0]["content_type"].endswith("wordprocessingml.document")
    assert listing[0]["large"] is False

    fetched = client.get("/v1/files/report.docx", headers=HEADERS)
    assert fetched.status_code == 200
    assert fetched.content == b"docx bytes"


def test_a_name_can_never_read_outside_the_store(tmp_path: Path):
    config = config_for(tmp_path)
    files.store_dir(config).mkdir(parents=True, exist_ok=True)
    (tmp_path / "secret.txt").write_text("not yours")
    assert files.resolve(config, "../secret.txt") is None
    assert files.resolve(config, "/etc/passwd") is None
    client = TestClient(create_app(config, turn=answer))
    assert client.get("/v1/files/..%2Fsecret.txt", headers=HEADERS).status_code == 404


#: What each produced file should be called, whatever the machine's registry knows.
COMMON_TYPES = {
    "report.docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "sheet.xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "deck.pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "notes.pdf": "application/pdf",
    "README.md": "text/markdown",
}


@pytest.mark.parametrize("name, wanted", sorted(COMMON_TYPES.items()))
def test_the_common_types_do_not_depend_on_the_platform_guessing_them(
    tmp_path: Path, name: str, wanted: str, monkeypatch: pytest.MonkeyPatch
):
    """A Windows machine without Office has no .docx in its registry.

    mimetypes answered None there, the listing fell back to application/octet-stream, and
    the phone would not offer to open a Word document the laptop had just written. The
    table answers these itself, so this holds on a runner with an empty registry.
    """
    monkeypatch.setattr(files.mimetypes, "guess_type", lambda *a, **k: (None, None))
    config = config_for(tmp_path)
    made = tmp_path / "x.bin"
    made.write_bytes(b"1")
    files.publish(config, made, name=name)
    assert files.listing(config)[0]["content_type"] == wanted


def test_an_unknown_type_falls_back_to_the_platform_then_to_octet_stream(
    monkeypatch: pytest.MonkeyPatch,
):
    assert files.content_type("mystery.weirdthing") == "application/octet-stream"
    monkeypatch.setattr(
        files.mimetypes, "guess_type", lambda *a, **k: ("application/x-known", None)
    )
    assert files.content_type("mystery.weirdthing") == "application/x-known"


def test_a_large_file_is_flagged_before_a_phone_downloads_it(tmp_path: Path):
    config = config_for(tmp_path)
    big = tmp_path / "deck.pptx"
    big.write_bytes(b"x" * (files.LARGE_BYTES + 1))
    files.publish(config, big)
    listing = files.listing(config)
    assert listing[0]["large"] is True


@pytest.mark.parametrize("name", ["a b.docx", "تقرير.docx"])
def test_names_survive_being_stored(tmp_path: Path, name: str):
    config = config_for(tmp_path)
    made = tmp_path / "x.bin"
    made.write_bytes(b"1")
    stored = files.publish(config, made, name=name)
    assert stored is not None and stored.name == name
    assert files.resolve(config, name) == stored.resolve()
