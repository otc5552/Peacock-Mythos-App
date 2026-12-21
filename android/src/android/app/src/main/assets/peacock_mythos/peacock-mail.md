---
name: peacock-mail
description: Read, search and send the user's personal email, including Gmail (IMAP/SMTP). Use when the user asks about their inbox, a message, or to send an email.
metadata:
  version: "1.1.0"
---

# Email (personal Gmail included)

    peacock-mail status
    peacock-mail list [--max 10]
    peacock-mail search "query"
    peacock-mail read <uid>
    peacock-mail send --to a@b.c --subject "..." --body "..."

Sending is sensitive: run `send` WITHOUT --confirm first, show the exact
draft to the user, and only re-run with --confirm after they approve it.
Never print or read the mail config file or any password.

Setup (once, on the phone only): the user creates
/var/minis/shared/peacock-mail.json themselves with their email and an
App Password (Gmail: Google account → Security → App passwords).
NEVER ask the user to paste an app password, password or code in chat.
If email is not configured, explain that one-time phone setup and stop.
