---
name: peacock-social
description: Sign in to and use Facebook and WhatsApp on the user's phone: read, draft, post and reply. Use when the user asks about Facebook, Messenger, WhatsApp, or signing in to them.
metadata:
  version: "2.0.0"
---

# Facebook & WhatsApp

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

Facebook sign-in page: https://www.facebook.com/login
WhatsApp Web sign-in: https://web.whatsapp.com (he scans the QR or
enters the code himself during hand_over). The phone's own Facebook /
WhatsApp apps via Hands (accessibility) are also fine when enabled.

Rules:
- Reading notifications, posts and chats the user points you at is fine.
- Sending is sensitive: messages, comments, posts, reactions, friend
  requests, group actions. Draft the exact text, show it, and only
  send after the user approves in this chat.
- Never message strangers, spam groups, or change account settings,
  profile, privacy or security options without explicit approval.
- WhatsApp personal chats are private: summarize only for the user,
  never forward their content anywhere else.
