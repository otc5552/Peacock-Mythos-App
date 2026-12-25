# Peacock Agent Architecture

Original, independent implementation inspired functionally by personal-agent
products. No third-party code, assets, branding, or platform permissions.

## Layers
- Android app (Arabic RTL, Peacock identity): chat, brief, ideas, goals,
  library, activity, settings, permissions, approval cards. Frontend only;
  no model settings, server addresses, or internal details are shown.
- Secure API over the owner's private network (Tailscale): chat/agent,
  approvals, ecosystem tasks, goals, feed/ideas/library/activity, files,
  health. Clients outside localhost/private network are refused.
- Backend: local Peacock Mythos model, personality, RAG knowledge,
  long-term memory, complexity router, sequential specialist roles
  (researcher/planner/executor/tester/reviewer), project slices with real
  tests and self-review, tool loop with approval gate, browser assistant
  with a persistent profile, background ecosystem tasks with saved state.

## Audit baseline (2026-12-23)
- Repository already contains a large Python platform (`peacock_mythos`,
  212 modules) and 141 test files; the shipped Android entry point is the
  lightweight frontend in `MainActivity.kt`. Stable functions are kept;
  nothing stable is deleted without a documented reason.
- Verified before this phase: agent tool execution, approval refusal,
  memory save/recall, file creation into the library, browser page read,
  goals/brief/library endpoints, ecosystem planner generating slices.
- Known weak point: Arabic deep-search source quality.

## Principles
Local model first, no paid cloud model required, approval before sensitive
actions, honest tested/partial/remaining reporting, no fake UI sections.

## Platform phase (2026-12-23)
- Integrations registry (10 services, least privilege, setup_required is explicit), proactive events/rules, specialist roles with resource scheduling, background tasks with idempotency/project isolation/resume, deep-search v2, browser prompt-injection guard.
- Android: explicit level-D approval card (two steps), event notifications while the app is alive, real tasks/integrations sections.

## Google integration (2026-12-23)
- Official OAuth (Authorization Code + PKCE) to Gmail/Calendar/Drive,
  least scopes, read/draft first, send/edit level C, delete level D.
  Configuration record and restore checklist: `docs/PEACOCK_RECOVERY.md`.
