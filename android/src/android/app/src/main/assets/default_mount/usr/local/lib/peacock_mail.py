#!/usr/bin/env python3
"""Peacock email (IMAP read + SMTP send) for the Android sandbox. Stdlib only.

Config lives ONLY on the phone, never in the repo:
    /var/minis/shared/peacock-mail.json
    {"email": "you@gmail.com", "password": "<app password>",
     "imap": "imap.gmail.com", "smtp": "smtp.gmail.com",
     "imap_port": 993, "smtp_port": 465}

For Gmail use an App Password (Google account > Security > App passwords),
not the account password. The agent must never print the config or password.

    peacock-mail status
    peacock-mail list [--max 10] [--folder INBOX]
    peacock-mail search "query" [--max 10]
    peacock-mail read <uid> [--folder INBOX]
    peacock-mail send --to a@b.c --subject "..." --body "..." --confirm

Sending is a sensitive action: without --confirm it only prints a draft.
The agent adds --confirm only after the user approves the exact draft.
"""
from __future__ import annotations

import argparse
import email
import email.header
import email.utils
import imaplib
import json
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path

CONFIG_PATHS = [
    Path("/var/minis/shared/peacock-mail.json"),
    Path.home() / ".peacock-mail.json",
]


def load_config() -> dict:
    for path in CONFIG_PATHS:
        if path.is_file():
            cfg = json.loads(path.read_text(encoding="utf-8"))
            cfg.setdefault("imap", "imap.gmail.com")
            cfg.setdefault("smtp", "smtp.gmail.com")
            cfg.setdefault("imap_port", 993)
            cfg.setdefault("smtp_port", 465)
            return cfg
    raise SystemExit(
        "البريد غير مهيأ بعد. أنشئ /var/minis/shared/peacock-mail.json "
        'بمحتوى {"email": "...", "password": "<app password>"} '
        "(لجيميل: كلمة سر تطبيق من إعدادات أمان جوجل، لا كلمة سر الحساب)."
    )


def _decode(value: str | None) -> str:
    if not value:
        return ""
    parts = email.header.decode_header(value)
    out = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            out.append(chunk)
    return "".join(out)


def _connect_imap(cfg: dict) -> imaplib.IMAP4_SSL:
    conn = imaplib.IMAP4_SSL(cfg["imap"], int(cfg["imap_port"]))
    conn.login(cfg["email"], cfg["password"])
    return conn


def _summaries(conn: imaplib.IMAP4_SSL, uids: list[bytes]) -> None:
    for uid in uids:
        status, data = conn.uid(
            "FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
        if status != "OK" or not data or not data[0]:
            continue
        msg = email.message_from_bytes(data[0][1])
        print(f"[{uid.decode()}] {_decode(msg.get('Date'))}")
        print(f"  من: {_decode(msg.get('From'))}")
        print(f"  الموضوع: {_decode(msg.get('Subject'))}")


def cmd_list(cfg: dict, folder: str, max_n: int, query: str | None) -> int:
    conn = _connect_imap(cfg)
    try:
        conn.select(folder, readonly=True)
        if query:
            status, data = conn.uid("SEARCH", None, "TEXT", f'"{query}"')
        else:
            status, data = conn.uid("SEARCH", None, "ALL")
        if status != "OK":
            print("تعذر البحث في البريد.", file=sys.stderr)
            return 1
        uids = data[0].split()[-max_n:][::-1]
        if not uids:
            print("لا رسائل.")
            return 0
        _summaries(conn, uids)
        return 0
    finally:
        conn.logout()


def cmd_read(cfg: dict, folder: str, uid: str) -> int:
    conn = _connect_imap(cfg)
    try:
        conn.select(folder, readonly=True)
        status, data = conn.uid("FETCH", uid.encode(), "(BODY.PEEK[])")
        if status != "OK" or not data or not data[0]:
            print("الرسالة غير موجودة.", file=sys.stderr)
            return 1
        msg = email.message_from_bytes(data[0][1])
        print(f"من: {_decode(msg.get('From'))}")
        print(f"إلى: {_decode(msg.get('To'))}")
        print(f"الموضوع: {_decode(msg.get('Subject'))}")
        print(f"التاريخ: {_decode(msg.get('Date'))}\n")
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain" and \
                        "attachment" not in str(part.get("Content-Disposition")):
                    payload = part.get_payload(decode=True) or b""
                    body = payload.decode(
                        part.get_content_charset() or "utf-8", errors="replace")
                    break
        else:
            payload = msg.get_payload(decode=True) or b""
            body = payload.decode(
                msg.get_content_charset() or "utf-8", errors="replace")
        print(body[:20000] if body else "(لا نص في الرسالة)")
        attachments = [p.get_filename() for p in msg.walk()
                       if p.get_filename()]
        if attachments:
            print("\nمرفقات:", ", ".join(_decode(a) for a in attachments))
        return 0
    finally:
        conn.logout()


def cmd_send(cfg: dict, to: str, subject: str, body: str, confirm: bool) -> int:
    if not confirm:
        print("مسودة فقط — لم تُرسل. راجعها مع المستخدم ثم أعد الأمر مع --confirm:")
        print(f"إلى: {to}\nالموضوع: {subject}\n\n{body}")
        return 0
    msg = EmailMessage()
    msg["From"] = cfg["email"]
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg.set_content(body)
    with smtplib.SMTP_SSL(cfg["smtp"], int(cfg["smtp_port"]), timeout=30) as smtp:
        smtp.login(cfg["email"], cfg["password"])
        smtp.send_message(msg)
    print(f"أُرسلت إلى {to}: {subject}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="peacock-mail")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("list"); p.add_argument("--max", type=int, default=10)
    p.add_argument("--folder", default="INBOX")
    p = sub.add_parser("search"); p.add_argument("query")
    p.add_argument("--max", type=int, default=10); p.add_argument("--folder", default="INBOX")
    p = sub.add_parser("read"); p.add_argument("uid"); p.add_argument("--folder", default="INBOX")
    p = sub.add_parser("send"); p.add_argument("--to", required=True)
    p.add_argument("--subject", required=True); p.add_argument("--body", required=True)
    p.add_argument("--confirm", action="store_true",
                   help="actually send (only after the user approves the draft)")
    args = ap.parse_args()
    cfg = load_config()
    try:
        if args.cmd == "status":
            conn = _connect_imap(cfg)
            conn.logout()
            print(f"البريد مهيأ ويعمل: {cfg['email']} (IMAP {cfg['imap']})")
            return 0
        if args.cmd == "list":
            return cmd_list(cfg, args.folder, args.max, None)
        if args.cmd == "search":
            return cmd_list(cfg, args.folder, args.max, args.query)
        if args.cmd == "read":
            return cmd_read(cfg, args.folder, args.uid)
        if args.cmd == "send":
            return cmd_send(cfg, args.to, args.subject, args.body, args.confirm)
    except (imaplib.IMAP4.error, smtplib.SMTPException, OSError) as exc:
        print(f"خطأ بريد: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
