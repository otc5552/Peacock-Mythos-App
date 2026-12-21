"""The user's own accounts: a secret goes in, and nothing but a proof comes out.

What these tests hold the module to:

- a stored credential is never returned by the status view, only that it is present and a masked
  label;
- a connection is proven by a real read, and when it fails the provider's own words come back;
- forgetting a connection removes the secret from the vault.
"""

import imaplib
import json

import pytest

from peacock_mythos.connections import AccountConnections
from peacock_mythos.connections.accounts import GITHUB_TOKEN, GMAIL_ADDRESS, GMAIL_PASSWORD
from peacock_mythos.vault.vault import CredentialVault


class FakeIMAP:
    def __init__(self, ok: bool = True, error: str = ""):
        self.ok = ok
        self.error = error
        self.logged_in = False
        self.selected = False

    def login(self, address, password):
        if not self.ok:
            raise imaplib.IMAP4.error(self.error)
        self.logged_in = True

    def select(self, mailbox, readonly=False):
        self.selected = True
        return "OK", [b"3"]

    def search(self, charset, *criteria):
        return "OK", [b"1 2"]

    def logout(self):
        return "BYE", [b""]


def _conn(tmp_path, *, imap=None, http=None):
    from types import SimpleNamespace

    settings = SimpleNamespace(
        agent=SimpleNamespace(workspace=tmp_path),
        connectors=SimpleNamespace(
            email=SimpleNamespace(
                enabled=False,
                imap_host="",
                imap_port=0,
                smtp_host="",
                smtp_port=0,
                smtp_starttls=True,
                address="",
                password="",
            )
        ),
    )
    vault = CredentialVault(tmp_path / "vault.json", tmp_path / "vault.key")
    return AccountConnections(
        settings,
        vault,
        imap_factory=(lambda host, port: imap) if imap is not None else (lambda h, p: FakeIMAP()),
        http=http or (lambda method, url, headers: (200, json.dumps({"login": "octocat"}))),
    ), vault, settings


@pytest.mark.asyncio
async def test_gmail_secret_is_stored_and_never_returned(tmp_path):
    conn, vault, settings = _conn(tmp_path)
    view = conn.set_secret("gmail", {GMAIL_ADDRESS: "someone@gmail.com", GMAIL_PASSWORD: "abcd efgh ijkl mnop"})
    gmail = next(c for c in view["connections"] if c["name"] == "gmail")
    assert gmail["present"] is True
    assert gmail["label"] == "so***@gmail.com"
    # the secret itself is nowhere in the view
    assert "abcd efgh ijkl mnop" not in json.dumps(view)
    assert vault.get(GMAIL_PASSWORD) == "abcd efgh ijkl mnop"
    # and the existing email connector now points at Gmail with vault placeholders
    assert settings.connectors.email.imap_host == "imap.gmail.com"
    assert settings.connectors.email.password == "{{vault:GMAIL_PASSWORD}}"


@pytest.mark.asyncio
async def test_gmail_test_does_a_real_read(tmp_path):
    conn, _, _ = _conn(tmp_path, imap=FakeIMAP())
    conn.set_secret("gmail", {GMAIL_ADDRESS: "a@gmail.com", GMAIL_PASSWORD: "pw"})
    result = await conn.test("gmail")
    assert result["ok"] is True
    assert "2" in result["detail"]  # the two unseen messages the fake reported


@pytest.mark.asyncio
async def test_gmail_failure_returns_the_providers_words(tmp_path):
    conn, _, _ = _conn(
        tmp_path,
        imap=FakeIMAP(ok=False, error="[AUTHENTICATIONFAILED] Application-specific password required"),
    )
    conn.set_secret("gmail", {GMAIL_ADDRESS: "a@gmail.com", GMAIL_PASSWORD: "pw"})
    result = await conn.test("gmail")
    assert result["ok"] is False
    assert "Application-specific password required" in result["error"]


@pytest.mark.asyncio
async def test_github_test_reads_the_account_and_remembers_the_login(tmp_path):
    seen = {}

    def http(method, url, headers):
        seen["url"] = url
        seen["auth"] = headers.get("Authorization", "")
        return 200, json.dumps({"login": "octocat"})

    conn, vault, _ = _conn(tmp_path, http=http)
    conn.set_secret("github", {GITHUB_TOKEN: "ghp_secret_value"})
    result = await conn.test("github")
    assert result == {"ok": True, "label": "octocat", "detail": "التوكن شغال: قرأ الحساب فعلًا"}
    assert seen["url"].endswith("/user") and seen["auth"].startswith("Bearer ")
    assert vault.get("GITHUB_LOGIN") == "octocat"


@pytest.mark.asyncio
async def test_github_failure_keeps_the_providers_message(tmp_path):
    conn, _, _ = _conn(tmp_path, http=lambda m, u, h: (401, '{"message":"Bad credentials"}'))
    conn.set_secret("github", {GITHUB_TOKEN: "bad"})
    result = await conn.test("github")
    assert result["ok"] is False
    assert "Bad credentials" in result["error"]


def test_forget_removes_the_secret(tmp_path):
    conn, vault, _ = _conn(tmp_path)
    conn.set_secret("github", {GITHUB_TOKEN: "ghp_x"})
    assert vault.get(GITHUB_TOKEN) == "ghp_x"
    conn.forget("github")
    assert vault.get(GITHUB_TOKEN) is None


def test_unknown_connection_is_refused(tmp_path):
    conn, _, _ = _conn(tmp_path)
    with pytest.raises(ValueError):
        conn.set_secret("facebook", {"token": "x"})


def test_browser_profile_status(tmp_path):
    conn, _, _ = _conn(tmp_path)
    before = conn.browser_profile()
    assert before["present"] is False
    (tmp_path / "browser-profile" / "Default").mkdir(parents=True)
    (tmp_path / "browser-profile" / "Default" / "Cookies").write_bytes(b"")
    after = conn.browser_profile()
    assert after["present"] is True and after["signed_in"] is True
