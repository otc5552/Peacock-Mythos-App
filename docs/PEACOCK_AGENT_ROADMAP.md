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
