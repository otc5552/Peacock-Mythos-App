---
name: peacock-notifications
description: Read the phone's notifications. Use when the user asks what notifications arrived, or about a message/alert on their phone.
metadata:
  version: "1.0.0"
---

# Phone notifications

The app ships a notification listener service. The user enables it once
in Android Settings → Notifications → Device & app notifications →
Notification access → Peacock. Android forbids enabling it silently;
if it is off, tell the user that exact path and wait.

Then read active notifications with the android-notification offload
command in the sandbox:

    android-notification list

Rules:
- Summarize for the user only; notification content is private and is
  never sent anywhere else.
- Verification codes in notifications belong to the user: never repeat
  a code back in chat or type it anywhere; tell the user which app sent
  one and let them enter it.
- Dismissing or replying to a notification is sensitive: only after
  the user approves the exact action in this chat.
