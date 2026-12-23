"""The tools and the policy around them, all of it without his machine."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.index import KnowledgeIndex
from peacock_mythos.toolrt.permissions import Decision, PermissionModel
from peacock_mythos.toolrt.registry import ToolRegistry
from peacock_mythos.toolrt.tools import build_registry
from peacock_mythos.toolrt.tools.base import ToolContext, resolve_secret
from peacock_mythos.toolrt.tools.browser import tools as browser_tools
from peacock_mythos.toolrt.tools.github import tools as github_tools
from peacock_mythos.toolrt.tools.gmail import GmailClient
from peacock_mythos.toolrt.tools.khamsat import parse_listings
from peacock_mythos.toolrt.tools.khamsat import tools as khamsat_tools
from peacock_mythos.toolrt.tools.project import ProjectIndex
from peacock_mythos.toolrt.tools.project import tools as project_tools
from peacock_mythos.toolrt.tools.web import tools as web_tools


def context(tmp_path: Path, **kwargs: Any) -> ToolContext:
    config = ToolRuntimeConfig(log_dir=str(tmp_path / "logs"), **kwargs)
    return ToolContext(config=config)


def registry_of(specs) -> ToolRegistry:
    return ToolRegistry(list(specs))


# --------------------------------------------------------------------- permissions


def test_deny_wins_over_everything_and_an_unknown_tool_is_denied():
    model = PermissionModel(allow=("github_search",), deny=("github_search",))
    assert model.decision("github_search") is Decision.deny
    assert model.decision("something_else") is Decision.deny


def test_an_allowlist_narrows_the_catalogue_and_approvals_ask_first():
    model = PermissionModel(allow=("github_search", "gmail_send"))
    assert model.decision("github_search") is Decision.allow
    assert model.decision("gmail_send") is Decision.approve
    assert model.decision("web_fetch") is Decision.deny
    assert "approval" in model.summary()[0] or model.summary()


def test_the_refusal_is_final_so_a_small_model_stops_retrying():
    model = PermissionModel(deny=("gmail_send",))
    assert "Do not try it again" in model.refusal("gmail_send")


def test_a_secret_placeholder_is_resolved_and_a_plain_value_is_kept():
    assert resolve_secret("{{vault:GitHub token}}", lambda name: "abc") == "abc"
    assert resolve_secret("plain-value") == "plain-value"


# --------------------------------------------------------------------- knowledge pack


def test_the_pack_answers_in_english_and_in_arabic():
    index = KnowledgeIndex.from_directory()
    assert index.search("read a page in the browser and click", 3)[0].chunk.source == "browser"
    assert index.search("ابحث في ملفات المشروع", 2)[0].chunk.source == "project-files"
    assert index.search("اقرأ الإيميل", 2)[0].chunk.source in ("gmail", "web-fetch")


def test_the_context_respects_its_budget():
    index = KnowledgeIndex.from_directory()
    text = index.context("browser click type", k=6, budget=400)
    assert text.startswith("# What you know about these tools")
    assert len(text) < 520


def test_the_index_survives_a_save_and_a_reload(tmp_path: Path):
    index = KnowledgeIndex.from_directory()
    path = tmp_path / "index.json"
    index.save(path)
    again = KnowledgeIndex.load(path)
    assert len(again.chunks) == len(index.chunks)
    assert again.search("khamsat bid", 1)[0].chunk.source == "khamsat"


# --------------------------------------------------------------------- web


def test_web_fetch_reads_a_public_page(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html><body><h1>Hello</h1><p>The page body.</p></body></html>",
        )

    ctx = ToolContext(config=ToolRuntimeConfig(), transport=httpx.MockTransport(handler))
    registry = registry_of(web_tools(ctx))
    out = _run(registry, "web_fetch", {"url": "https://example.com/page"})
    assert "Hello" in out and "The page body." in out


def test_web_fetch_refuses_an_internal_address(tmp_path: Path):
    ctx = ToolContext(
        config=ToolRuntimeConfig(), transport=httpx.MockTransport(lambda r: httpx.Response(200))
    )
    registry = registry_of(web_tools(ctx))
    with pytest.raises(ValueError):
        _run(registry, "web_fetch", {"url": "http://127.0.0.1:9931/props"})


# --------------------------------------------------------------------- github


def test_github_reads_a_file_and_refuses_without_a_token(tmp_path: Path):
    payload = base64.b64encode(b"print('hi')\n").decode()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tok"
        return httpx.Response(
            200,
            json={"size": 12, "content": payload, "type": "file"},
            request=request,
        )

    ctx = ToolContext(
        config=ToolRuntimeConfig(github_token="tok"), transport=httpx.MockTransport(handler)
    )
    out = _run(registry_of(github_tools(ctx)), "github_file", {"repo": "a/b", "path": "x.py"})
    assert "print('hi')" in out

    broke = ToolContext(config=ToolRuntimeConfig(github_token=""))
    with pytest.raises(ValueError, match="token is not configured"):
        _run(registry_of(github_tools(broke)), "github_file", {"repo": "a/b", "path": "x.py"})


def test_github_opens_an_issue_and_returns_its_address(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["title"] == "A bug"
        return httpx.Response(
            201, json={"html_url": "https://github.com/a/b/issues/7", "number": 7}, request=request
        )

    ctx = ToolContext(
        config=ToolRuntimeConfig(github_token="tok"), transport=httpx.MockTransport(handler)
    )
    out = _run(
        registry_of(github_tools(ctx)),
        "github_issue",
        {"repo": "a/b", "title": "A bug", "body": "steps"},
    )
    assert "issues/7" in out


# --------------------------------------------------------------------- gmail


class FakeIMAP:
    def __init__(self, host: str):
        self.host = host
        self.selected: list[str] = []

    def login(self, user: str, password: str) -> None:
        assert password == "app-password"

    def select(self, mailbox: str, readonly: bool = False) -> tuple[str, list[bytes]]:
        self.selected.append(mailbox)
        return "OK", [b"1"]

    def search(self, charset: str, query: str) -> tuple[str, list[bytes]]:
        assert query == 'FROM "payoneer"'
        return "OK", [b"10 11"]

    def fetch(self, uid: bytes, what: str) -> tuple[str, list[Any]]:
        header = (
            b"From: Payoneer <no-reply@payoneer.com>\r\n"
            b"Subject: Your verification code is 123456\r\n"
            b"Date: Mon, 22 Dec 2026 10:00:00 +0200\r\n\r\n"
        )
        body = header + b"Your verification code is 123456"
        return "OK", [(b"1 (RFC822)", body if "RFC822)" in what else header)]

    def logout(self) -> None:
        return None


class FakeSMTP:
    def __init__(self, host: str, port: int):
        self.sent: list[Any] = []

    def login(self, user: str, password: str) -> None:
        assert password == "app-password"

    def send_message(self, message: Any) -> None:
        self.sent.append(message)

    def quit(self) -> None:
        return None


def test_gmail_search_hides_a_one_time_code_and_send_uses_the_factory(tmp_path: Path):
    client = GmailClient(
        "me@example.com", "app-password", imap_factory=FakeIMAP, smtp_factory=FakeSMTP
    )
    rows = client.search('FROM "payoneer"', 5)
    assert rows and rows[0]["uid"] == "11"
    assert "123456" not in rows[0]["subject"]
    assert "REDACTED" in rows[0]["subject"]
    assert client.send("a@b.com", "hi", "body") == "sent to a@b.com"


def test_gmail_without_credentials_says_what_is_missing():
    with pytest.raises(ValueError, match="not configured"):
        GmailClient("", "")


# --------------------------------------------------------------------- khamsat


LISTINGS = """
<html><body>
  <div class="row"><a href="/community/requests/123-app">تطبيق اندرويد</a>
    <span>80 دولار</span></div>
  <div class="row"><a href="/community/requests/124-web">موقع ويب</a>
    <span>120 دولار</span></div>
</body></html>
"""


def test_khamsat_parses_the_listings_it_can_see():
    rows = parse_listings(LISTINGS, "https://khamsat.com/", 5)
    assert [row["title"] for row in rows] == ["تطبيق اندرويد", "موقع ويب"]
    assert rows[0]["url"].startswith("https://khamsat.com/community/requests/123")


def test_khamsat_search_returns_a_listing_and_a_bid_says_what_it_cannot_do():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=LISTINGS, request=request)

    ctx = ToolContext(config=ToolRuntimeConfig(), transport=httpx.MockTransport(handler))
    registry = registry_of(khamsat_tools(ctx))
    out = _run(registry, "khamsat_search", {"query": "تطبيق"})
    assert "تطبيق اندرويد" in out
    bid = _run(
        registry,
        "khamsat_bid",
        {"job_id": "123", "amount": 80, "days": 5, "message": "أسلمك التطبيق كامل مع الكود."},
    )
    assert "bid not sent" in bid and "80" in bid


# --------------------------------------------------------------------- browser


class FakeBrowser:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)

        class Result:
            output = "the page text"
            error = ""

        return Result()


def test_the_browser_tool_uses_the_apps_own_browser_and_says_when_there_is_none(tmp_path: Path):
    fake = FakeBrowser()
    ctx = ToolContext(config=ToolRuntimeConfig(), browser=fake)
    out = _run(registry_of(browser_tools(ctx)), "browser_read", {"url": "https://example.com"})
    assert out == "the page text"
    assert fake.calls[0]["action"] == "open"

    empty = ToolContext(config=ToolRuntimeConfig())
    with pytest.raises(ValueError, match="no browser"):
        _run(registry_of(browser_tools(empty)), "browser_read", {"url": "https://example.com"})


# --------------------------------------------------------------------- project files


def test_project_search_finds_a_symbol_and_says_what_is_missing(tmp_path: Path):
    project = tmp_path / "proj"
    (project / "pkg").mkdir(parents=True)
    (project / "pkg" / "mod.py").write_text("def create_llm(settings):\n    return None\n")
    (project / "node_modules").mkdir()
    (project / "node_modules" / "junk.py").write_text("def create_llm(): pass\n")

    index = ProjectIndex([project]).build()
    assert len(index.docs) == 1  # the build directory is skipped
    hits = index.search("create_llm", 3)
    assert hits and hits[0][0].path.name == "mod.py"

    ctx = ToolContext(config=ToolRuntimeConfig(project_roots=[str(project)]))
    out = _run(registry_of(project_tools(ctx)), "project_search", {"query": "create_llm"})
    assert "mod.py" in out and "create_llm" in out

    empty = ToolContext(config=ToolRuntimeConfig())
    with pytest.raises(ValueError, match="project_roots"):
        _run(registry_of(project_tools(empty)), "project_search", {"query": "x"})


# --------------------------------------------------------------------- the whole set


def test_every_built_in_tool_has_a_policy():
    registry = build_registry(ToolRuntimeConfig())
    model = PermissionModel()
    for name in registry.names():
        assert model.policy(name) is not None, name
    assert {"web_fetch", "github_issue", "gmail_send", "khamsat_bid", "project_search"} <= set(
        registry.names()
    )


def _run(registry: ToolRegistry, name: str, args: dict[str, Any]) -> str:
    import asyncio

    outcome = asyncio.run(registry.execute(name, args, timeout=10))
    if not outcome.ok:
        raise ValueError(outcome.error)
    return outcome.output
