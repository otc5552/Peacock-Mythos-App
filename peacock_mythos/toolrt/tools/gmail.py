"""His Gmail: read through IMAP, send through SMTP, never with a password in the prompt.

The account and its app password come from the config as ``{{vault:...}}``
placeholders. One-time codes and password-reset links are removed from what the
model reads, the same way the app's own email connector does it.
"""

from __future__ import annotations

import asyncio
import email
import imaplib
import smtplib
from email.header import decode_header, make_header
from email.message import EmailMessage
from typing import Any

from peacock_mythos.toolrt.registry import ToolSpec
from peacock_mythos.toolrt.tools.base import ToolContext


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:  # noqa: BLE001
        return value


class GmailClient:
    """The three calls the tools make, over IMAP and SMTP.

    A test passes its own ``imap_factory`` and ``smtp_factory``; the tool does not
    care which object answers as long as it speaks the same few methods.
    """

    def __init__(
        self,
        user: str,
        password: str,
        *,
        imap_host: str = "imap.gmail.com",
        smtp_host: str = "smtp.gmail.com",
        imap_factory: Any = imaplib.IMAP4_SSL,
        smtp_factory: Any = smtplib.SMTP_SSL,
    ):
        if not user or not password:
            raise ValueError(
                "Gmail is not configured: set gmail_user and gmail_app_password "
                "(the app password lives in the vault) in toolrt.json"
            )
        self.user = user
        self.password = password
        self.imap_host = imap_host
        self.smtp_host = smtp_host
        self.imap_factory = imap_factory
        self.smtp_factory = smtp_factory

    def _imap(self) -> Any:
        client = self.imap_factory(self.imap_host)
        client.login(self.user, self.password)
        return client

    def search(self, query: str, limit: int) -> list[dict[str, str]]:
        from peacock_mythos.tools.email_tool import scrub_email_secrets

        client = self._imap()
        try:
            client.select("INBOX", readonly=True)
            status, data = client.search(None, query)
            if status != "OK":
                return []
            ids = (data[0] or b"").split()
            chosen = ids[-limit:][::-1]
            out: list[dict[str, str]] = []
            for uid in chosen:
                status, parts = client.fetch(uid, "(RFC822.HEADER)")
                if status != "OK" or not parts:
                    continue
                raw = b""
                for part in parts:
                    if isinstance(part, tuple):
                        raw = part[1]
                        break
                message = email.message_from_bytes(raw)
                out.append(
                    {
                        "uid": uid.decode(),
                        "from": _decode(message.get("From")),
                        "subject": scrub_email_secrets(_decode(message.get("Subject"))),
                        "date": _decode(message.get("Date")),
                    }
                )
            return out
        finally:
            try:
                client.logout()
            except Exception:  # noqa: BLE001 - a closed socket is not a tool failure
                pass

    def read(self, uid: str) -> str:
        from peacock_mythos.tools.email_tool import scrub_email_secrets

        client = self._imap()
        try:
            client.select("INBOX", readonly=True)
            status, parts = client.fetch(uid.encode(), "(RFC822)")
            if status != "OK" or not parts:
                return f"no message with uid {uid}"
            raw = b""
            for part in parts:
                if isinstance(part, tuple):
                    raw = part[1]
                    break
            message = email.message_from_bytes(raw)
            body = ""
            if message.is_multipart():
                for part in message.walk():
                    if part.get_content_type() == "text/plain":
                        raw_part = part.get_payload(decode=True)
                        if isinstance(raw_part, bytes):
                            body = raw_part.decode(part.get_content_charset() or "utf-8", "replace")
                        break
            else:
                raw_body = message.get_payload(decode=True)
                if isinstance(raw_body, bytes):
                    body = raw_body.decode(message.get_content_charset() or "utf-8", "replace")
            header = (
                f"From: {_decode(message.get('From'))}\n"
                f"To: {_decode(message.get('To'))}\n"
                f"Subject: {_decode(message.get('Subject'))}\n"
                f"Date: {_decode(message.get('Date'))}"
            )
            return scrub_email_secrets(f"{header}\n\n{body.strip()[:8000]}")
        finally:
            try:
                client.logout()
            except Exception:  # noqa: BLE001
                pass

    def send(self, to: str, subject: str, body: str) -> str:
        message = EmailMessage()
        message["From"] = self.user
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        client = self.smtp_factory(self.smtp_host, 465)
        try:
            client.login(self.user, self.password)
            client.send_message(message)
        finally:
            try:
                client.quit()
            except Exception:  # noqa: BLE001
                pass
        return f"sent to {to}"


def client_for(ctx: ToolContext) -> GmailClient:
    return GmailClient(
        ctx.secret_value(ctx.config.gmail_user),
        ctx.secret_value(ctx.config.gmail_app_password),
        imap_host=ctx.config.gmail_imap_host,
        smtp_host=ctx.config.gmail_smtp_host,
        imap_factory=getattr(ctx, "imap_factory", imaplib.IMAP4_SSL),
        smtp_factory=getattr(ctx, "smtp_factory", smtplib.SMTP_SSL),
    )


async def _search(ctx: ToolContext, args: dict[str, Any]) -> str:
    query = str(args.get("query") or "ALL").strip() or "ALL"
    limit = max(1, min(int(args.get("limit") or 10), 25))
    rows = await asyncio.to_thread(client_for(ctx).search, query, limit)
    if not rows:
        return f"no message matches {query!r}"
    return "\n".join(
        f"- {row['uid']} | {row['date']} | {row['from']} | {row['subject']}" for row in rows
    )


async def _read(ctx: ToolContext, args: dict[str, Any]) -> str:
    uid = str(args.get("uid") or "").strip()
    if not uid.isdigit():
        raise ValueError("uid must be the number gmail_search returned")
    return await asyncio.to_thread(client_for(ctx).read, uid)


async def _send(ctx: ToolContext, args: dict[str, Any]) -> str:
    to = str(args.get("to") or "").strip()
    subject = str(args.get("subject") or "").strip()
    body = str(args.get("body") or "")
    if "@" not in to or not subject:
        raise ValueError("to and subject are required")
    return await asyncio.to_thread(client_for(ctx).send, to, subject, body)


def tools(ctx: ToolContext) -> list[ToolSpec]:
    return [
        ToolSpec(
            name="gmail_search",
            description="Search his Gmail with IMAP search words and list the matches.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 1},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 25},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=lambda args: _search(ctx, args),
            risk="read",
            examples=[{"query": 'FROM "payoneer"', "limit": 5}],
        ),
        ToolSpec(
            name="gmail_read",
            description="Read one message by the uid gmail_search returned.",
            parameters={
                "type": "object",
                "properties": {"uid": {"type": "string", "minLength": 1}},
                "required": ["uid"],
                "additionalProperties": False,
            },
            handler=lambda args: _read(ctx, args),
            risk="read",
            examples=[{"uid": "4821"}],
        ),
        ToolSpec(
            name="gmail_send",
            description="Send a message as him. Needs an approval that shows the exact words.",
            parameters={
                "type": "object",
                "properties": {
                    "to": {"type": "string", "minLength": 5},
                    "subject": {"type": "string", "minLength": 2},
                    "body": {"type": "string", "minLength": 1},
                },
                "required": ["to", "subject", "body"],
                "additionalProperties": False,
            },
            handler=lambda args: _send(ctx, args),
            risk="danger",
            examples=[
                {"to": "support@payoneer.com", "subject": "Application status", "body": "..."}
            ],
        ),
    ]


__all__ = ["GmailClient", "client_for", "tools"]
