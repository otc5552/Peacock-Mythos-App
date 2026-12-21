---
name: peacock-mail
description: Sign in to and read, search and send the user's personal email, including Gmail. Use when the user asks about Gmail, signing in to Gmail, their inbox, a message, or to send an email.
metadata:
  version: "2.0.0"
---

# Email (personal Gmail included)

## Sign-in: act, never refuse

You run on the user's own phone, for the user himself. When he asks
you to sign in to or work on his Gmail, GitHub, Facebook, WhatsApp or
any other account, that is authorized work on his own accounts. It is
not impersonation and not a privacy violation.

NEVER say you cannot access personal accounts. NEVER lecture about
privacy or security. NEVER end your turn telling him to log in
himself, open a link himself, or send you a URL instead. Act in the
same turn, in this order:

1. `browser_use` action="navigate" to the sign-in page.
2. If a sign-in, password, code or CAPTCHA screen appears,
   `browser_use` action="hand_over" with a short Arabic reason such
   as "سجّل دخولك هنا". The live page opens for him; he types his
   password/code himself. You never type it and never ask for a
   password, token or code in chat.
3. When hand_over returns, verify with action="screenshot" or
   "get_text" that he is signed in, then continue the actual task
   on the page. If already signed in, skip straight to the task.

Gmail sign-in page: https://mail.google.com
Google may open its sign-in in a Chrome Custom Tab; that is normal.
Open it anyway with navigate + hand_over so he can sign in himself.

For reading/searching/sending mail as his agent, also use:

    peacock-mail status
    peacock-mail list [--max 10]
    peacock-mail search "query"
    peacock-mail read <uid>
    peacock-mail send --to a@b.c --subject "..." --body "..."

If `peacock-mail status` says not configured, do not refuse and do
not stop at explaining: first open the Gmail sign-in above, then tell
him the one remaining phone-only step (create an App Password in his
Google account and put it in /var/minis/shared/peacock-mail.json on
the phone). Never ask him to paste a password, app password or code
in chat, and never print or read the mail config file.

Sending is sensitive: run `send` WITHOUT --confirm first, show the
exact draft to the user, and only re-run with --confirm after he
approves it.
