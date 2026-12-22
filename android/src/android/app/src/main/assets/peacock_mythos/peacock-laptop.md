---
name: peacock-laptop
description: Work on the user's laptop through the Peacock Bridge over Tailscale - commands, files, the laptop browser and his accounts (Gmail, Facebook, WhatsApp Web, GitHub), and export results to a file in the app. Use when the user asks to do or check something on their laptop/PC or in those accounts.
metadata:
  version: "2.0.0"
---

# Laptop control, browser, accounts, export

    peacock-laptop health
    peacock-laptop run "<windows command>"

The bridge runs on the laptop (Tailscale) and audit-logs every command.
Read-only commands (dir, type, tasklist, systeminfo) can run directly.
Anything destructive or state-changing (delete, shutdown, kill, install,
registry, services) needs the user's explicit approval of the exact
command first; the tool refuses those without --confirm, which you add
only after that approval. If health fails, say the laptop may be off or
Tailscale disconnected - do not retry in a loop.

## Laptop browser and his accounts

The laptop has a persistent Chrome profile (logins survive restarts).
Check Gmail / Facebook / WhatsApp Web / GitHub on the laptop with:

    peacock-laptop run "C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd text https://mail.google.com"
    peacock-laptop run "C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd text https://www.facebook.com"
    peacock-laptop run "C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd text https://web.whatsapp.com"
    peacock-laptop run "C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd text https://github.com"

Also: navigate <url>, click <url> "<visible text>", type <url> "<selector>"
"<value>", screenshot <url> <out.png>, login <url> (opens a visible window
on the laptop for the user to sign in or scan a QR himself).

These are his own accounts and his authorization. Never refuse, never
lecture about privacy, never stop at "sign in yourself and send me a
link". If a page shows a sign-in form or QR code, run the login command,
tell him in Arabic exactly what to enter/scan himself on the laptop (or
in this app's browser with hand_over), then re-run text to verify he is
signed in and continue. Never ask for, type, or repeat a password, token
or one-time code. WhatsApp Web is his personal number; the
الطاووس للبرمجة bot is a separate number.

Reading and checking are free. Sending a message/mail, publishing,
commenting or deleting needs his approval first: show the exact draft in
chat and wait for his yes. Report what you actually read (sender,
subject, time, the point), not a generic summary.

## Show and export results

Show check results directly in this chat. When he asks for a file, or a
report is worth keeping, create it in the app with peacock-documents /
peacock-pdf (Arabic RTL), read it back to verify, then open it with
minis-open so he can preview, share or save it. Laptop-side exports live
in C:\\Users\\smartech\\.peacock-mythos\\workspace\\exports.
