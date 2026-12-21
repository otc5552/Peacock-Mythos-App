"""The user's own accounts, connected by them, used by the runtime on their machine.

Two rules shape this module:

* a credential is written once, by the person, into the encrypted vault, and never comes back
  out through an API, a log or a work report - the only thing that leaves is "present" and
  whether a real read worked;
* a connection is proven by that read, not by the shape of the string. The test returns the
  provider's own message when it fails, because that is what tells the person what to fix.

Gmail goes through the existing email connector (IMAP/SMTP with an app password), GitHub through
its REST API with a token. Both read their secret from the vault at the moment of use.
"""

from __future__ import annotations

import base64
import imaplib
import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from peacock_mythos.vault.vault import CredentialVault

GMAIL_ADDRESS = "GMAIL_ADDRESS"
GMAIL_PASSWORD = "GMAIL_PASSWORD"
GITHUB_TOKEN = "GITHUB_TOKEN"

# What each connection needs before it can be tested, and where its secret lives.
CONNECTIONS: dict[str, dict[str, Any]] = {
    "gmail": {
        "title": "Gmail",
        "secrets": (GMAIL_ADDRESS, GMAIL_PASSWORD),
        "hint": "عنوان الجيميل، وباسورد التطبيق (مش باسورد الحساب)",
    },
    "github": {
        "title": "GitHub",
        "secrets": (GITHUB_TOKEN,),
        "hint": "توكن GitHub بصلاحية repo",
    },
}


def _mask(value: str) -> str:
    """Enough to recognise which account it is, never enough to use."""
    value = value.strip()
    if not value:
        return ""
    if "@" in value:
        name, _, domain = value.partition("@")
        return (name[:2] + "***@" + domain) if len(name) > 2 else ("***@" + domain)
    return value[:4] + "…" if len(value) > 8 else "…"


@dataclass
class ConnectionState:
    name: str
    present: bool
    label: str = ""
    detail: str = ""
    working: bool | None = None

    def view(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": CONNECTIONS[self.name]["title"],
            "present": self.present,
            "label": self.label,
            "detail": self.detail,
            "working": self.working,
        }


class AccountConnections:
    """Set, forget and test the accounts. Nothing here returns a secret."""

    def __init__(
        self,
        settings: Any,
        vault: CredentialVault,
        *,
        imap_factory: Callable[..., Any] | None = None,
        http: Callable[[str, str, dict[str, str]], tuple[int, str]] | None = None,
    ) -> None:
        self.settings = settings
        self.vault = vault
        self._imap_factory = imap_factory or (
            lambda host, port: imaplib.IMAP4_SSL(host, port, timeout=20)
        )
        self._http = http or _http_json

    # ------------------------------------------------------------------ reading state
    def status(self) -> dict[str, Any]:
        out = []
        for name in CONNECTIONS:
            present = all(self.vault.get(secret) for secret in CONNECTIONS[name]["secrets"])
            label = ""
            if name == "gmail":
                label = _mask(self.vault.get(GMAIL_ADDRESS) or "")
            elif name == "github":
                label = self.vault.get("GITHUB_LOGIN") or ""
            out.append(
                ConnectionState(name=name, present=present, label=label).view()
            )
        return {"connections": out, "browser": self.browser_profile()}

    def browser_profile(self) -> dict[str, Any]:
        """The browser keeps its own profile, so a login done by hand survives a restart."""
        from pathlib import Path

        workspace = getattr(getattr(self.settings, "agent", None), "workspace", None)
        if workspace is None:
            return {"present": False, "detail": "no workspace configured"}
        p = Path(workspace) / "browser-profile"
        cookies = p / "Default" / "Cookies"
        return {
            "present": p.exists(),
            "path": str(p),
            "signed_in": cookies.exists(),
            "detail": "البروفايل بيتحفظ على اللابتوب، وتسجيل الدخول بيفضل بعد ما تقفل التطبيق"
            if p.exists()
            else "لسه ما اتفتحش. أول مرة تفتح البراوزر، سجّل دخولك بإيدك وهو هيحفظه",
        }

    # ------------------------------------------------------------------ writing
    def set_secret(self, name: str, values: dict[str, str]) -> dict[str, Any]:
        """Store what the person typed. The values never leave this method."""
        spec = CONNECTIONS.get(name)
        if spec is None:
            raise ValueError(f"unknown connection '{name}'")
        for key, value in values.items():
            if key not in spec["secrets"]:
                raise ValueError(f"{name} does not take '{key}'")
            value = (value or "").strip()
            if value:
                self.vault.set(key, value)
            else:
                self.vault.delete(key)
        if name == "gmail":
            self._apply_gmail_settings()
        return self.status()

    def forget(self, name: str) -> dict[str, Any]:
        spec = CONNECTIONS.get(name)
        if spec is None:
            raise ValueError(f"unknown connection '{name}'")
        for key in spec["secrets"]:
            self.vault.delete(key)
        if name == "github":
            self.vault.delete("GITHUB_LOGIN")
        return self.status()

    def _apply_gmail_settings(self) -> None:
        """Point the existing email connector at Gmail, with the vault placeholders it expects."""
        email = getattr(self.settings, "connectors", None)
        email = getattr(email, "email", None) if email is not None else None
        if email is None:
            return
        email.enabled = True
        email.imap_host = "imap.gmail.com"
        email.imap_port = 993
        email.smtp_host = "smtp.gmail.com"
        email.smtp_port = 587
        email.smtp_starttls = True
        email.address = "{{vault:" + GMAIL_ADDRESS + "}}"
        email.password = "{{vault:" + GMAIL_PASSWORD + "}}"

    # ------------------------------------------------------------------ proving it works
    async def test(self, name: str) -> dict[str, Any]:
        if name == "gmail":
            return await self._test_gmail()
        if name == "github":
            return await self._test_github()
        if name == "browser":
            return {"ok": True, **self.browser_profile()}
        raise ValueError(f"unknown connection '{name}'")

    async def _test_gmail(self) -> dict[str, Any]:
        address = self.vault.get(GMAIL_ADDRESS) or ""
        password = self.vault.get(GMAIL_PASSWORD) or ""
        if not address or not password:
            return {"ok": False, "error": "مفيش بيانات محفوظة لسه"}
        try:
            box = self._imap_factory("imap.gmail.com", 993)
        except (imaplib.IMAP4.error, OSError, socket.error) as exc:
            return {"ok": False, "error": f"مش قادر أوصل لجيميل: {exc}"}
        try:
            box.login(address, password)
            status, data = box.select("INBOX", readonly=True)
            if status != "OK":
                return {"ok": False, "error": f"السيرفر رفض فتح الصندوق: {data!r}"}
            unseen = 0
            try:
                status, found = box.search(None, "UNSEEN")
                if status == "OK" and found and found[0]:
                    unseen = len(found[0].split())
            except imaplib.IMAP4.error:
                unseen = 0
            return {
                "ok": True,
                "label": _mask(address),
                "detail": f"قرأ الصندوق فعلًا: {unseen} رسالة غير مقروءة",
            }
        except imaplib.IMAP4.error as exc:
            # Gmail's own words: "Application-specific password required", "Invalid credentials"
            return {"ok": False, "error": str(exc)}
        finally:
            try:
                box.logout()
            except Exception:  # noqa: BLE001
                pass

    async def _test_github(self) -> dict[str, Any]:
        token = self.vault.get(GITHUB_TOKEN) or ""
        if not token:
            return {"ok": False, "error": "مفيش توكن محفوظ لسه"}
        code, body = self._http(
            "GET", "https://api.github.com/user", {"Authorization": f"Bearer {token}"}
        )
        if code != 200:
            return {"ok": False, "error": f"GitHub رد {code}: {body[:200]}"}
        try:
            login = json.loads(body).get("login") or ""
        except json.JSONDecodeError:
            return {"ok": False, "error": f"رد غير متوقع من GitHub: {body[:200]}"}
        if login:
            self.vault.set("GITHUB_LOGIN", login)
        return {"ok": True, "label": login, "detail": "التوكن شغال: قرأ الحساب فعلًا"}


def _http_json(method: str, url: str, headers: dict[str, str]) -> tuple[int, str]:
    request = urllib.request.Request(url, method=method, headers={**headers, "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return 0, f"{type(exc).__name__}: {exc}"


__all__ = [
    "GITHUB_TOKEN",
    "GMAIL_ADDRESS",
    "GMAIL_PASSWORD",
    "CONNECTIONS",
    "AccountConnections",
    "ConnectionState",
]
