# Peacock Agent Roadmap

1. Permission engine A-D, stop-all, memory categories with correction and
   deletion, persistent scheduler (in progress, backend tests first).
2. Better Arabic deep search with source ranking and citations.
3. Official integrations with least-privilege OAuth where the owner signs in.
4. Parallel specialist agents when hardware allows; today sequential.
5. Proactive rules with explicit consent and quiet hours.
6. Real-phone verification of install, update, approvals, and notifications.

## Platform phase (2026-12-23)
- Done: D approval, notifications, deep-search v2, integrations registry, proactive rules, specialists/background tasks, injection guard.
- Next: OAuth setup flows for Google services with the owner, FCM or equivalent for closed-app notifications, Arabic source-quality tuning with live samples, emulator/device visual verification.

## Google linking (2026-12-23)
- Done in code: OAuth start/callback, encrypted token storage,
  refresh, app connect button, honest setup_required state.
- Next with the owner: create the Desktop OAuth client, enable
  Gmail/Calendar/Drive APIs, approve consent once, then live
  read-only verification of the three services.

## Google linking done (2026-12-23)
- Desktop OAuth client created, owner added as test user, consent
  approved, APIs enabled, live reads verified for all three.
- Next: calendar upcoming-only filter (timeMin), Gmail subject
  metadata in list results, FCM notifications, real-phone proof.

## Parity with Muse (2025-12-25)
The bar he set: Peacock Mythos must work like Muse. That is now a testable list,
run on his machine by `scripts/parity_check.py`, one row per capability, each
one a real end-to-end action with its own evidence line:

1. read and write a file at an explicit path — `read_file` / `write_file`
2. run a shell command and return its output — `laptop_shell`
3. open a named program and open a URL — `laptop_shell Start-Process` (level B,
   no card, allowlisted programs only) / `browser_open`
4. GitHub: read a repo, create a branch and a commit, open a pull request —
   `integration_send` with `create_branch`, `put_file`, `create_pull`
5. read a web page and return its content — `fetch_url`
6. schedule a reminder and see the event in the app feed — `scheduler_create`
   with a `notify` step, then `/agent/events`
7. answer from the phone over the network with the laptop unattended — the same
   `/agent/chat` path on the LAN address
8. email read and send — reports `BLOCKED: not connected` until the Google
   connection is live on his machine, rather than pretending

Done in code while the bridge was down, each with tests:
- GitHub writes (branch, file commit, pull request) and their Arabic routing,
  `bridge/test_github_write.py` 9/9.
- Deterministic routing for reminders, shell commands, page reads, opening a
  named program, and explicit file paths (an explicit path used to become a
  document whose content was the path), `bridge/test_agent_capabilities.py` 10/10.
- The parity check asks for the write and the read as two sentences, and for the
  branch, commit and PR as three, so each step is proved on its own.

Still open: FCM or equivalent for notifications when the app is closed, and
real-device visual verification of install, update and approvals.
