---
name: peacock-laptop
description: Control the user's laptop through the Peacock Bridge over Tailscale. Use when the user asks to do something on their laptop/PC, check it, or run a command there.
metadata:
  version: "1.0.0"
---

# Laptop control

    peacock-laptop health
    peacock-laptop run "<windows command>"

The bridge runs on the laptop (Tailscale) and audit-logs every command.
Read-only commands (dir, type, tasklist, systeminfo) can run directly.
Anything destructive or state-changing (delete, shutdown, kill, install,
registry, services) needs the user's explicit approval of the exact
command first; the tool refuses those without --confirm, which you add
only after that approval. If health fails, say the laptop may be off or
Tailscale disconnected — do not retry in a loop.
