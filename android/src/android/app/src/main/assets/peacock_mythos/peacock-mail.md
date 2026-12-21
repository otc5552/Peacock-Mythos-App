---
name: peacock-mail
description: Read, search and send the user's email (IMAP/SMTP). Use when the user asks about their inbox, a message, or to send an email.
metadata:
  version: "1.0.0"
---

# Email

    peacock-mail status
    peacock-mail list [--max 10]
    peacock-mail search "query"
    peacock-mail read <uid>
    peacock-mail send --to a@b.c --subject "..." --body "..."

Sending is sensitive: run `send` WITHOUT --confirm first, show the exact
draft to the user, and only re-run with --confirm after they approve it.
Never print or read the mail config file or any password.

If it says email is not configured, tell the user to create
/var/minis/shared/peacock-mail.json with their email and an App Password
(Gmail: Google account > Security > App passwords), or ask them to paste
the app password in chat so you can write that file for them — then never
repeat it back.
