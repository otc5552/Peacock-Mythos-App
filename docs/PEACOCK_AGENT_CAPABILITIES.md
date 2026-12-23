# Peacock Agent Capabilities

Tested working: Arabic chat with the local model; command execution with
visible steps; approval card and refusal; long-term memory save/recall with
secret refusal; file creation and library download; browser navigation and
page reading; goals add/complete; brief/ideas/activity from real state;
complex-project ecosystem (plan, execute slices, real tests, self-review,
resume); phone permissions for notifications/microphone/camera/files/
location/contacts/calendar from the composer.

Partial: deep web search runs with sources but Arabic result quality is
weak; multi-agent roles run sequentially on one local model, so complex
tasks take minutes; integrations depend on the owner signing in once.

Not claimed: any other platform's accounts, permissions, social network,
or cloud spaces. Sections without real content are removed from the UI.

## Platform phase (2026-12-23)
- Tested: deep search with ranked verifiable sources, integrations registry with honest setup_required states, proactive events/rules, specialists/background tasks with resume, D approval, notifications, tasks/integrations sections.
- Setup required before use: Gmail/Calendar/Drive OAuth, messaging tokens, custom APIs, GitHub/GitLab write tokens. Notifications arrive while the app is alive (no FCM).

## Google linking (2026-12-23)
- Official OAuth Authorization Code + PKCE flow for Gmail, Calendar
  and Drive with least scopes (read + drafts/events/app files).
  The app's integrations section has a "connect Google" button that
  opens Google's consent page in the laptop browser; the owner
  approves personally. Send/edit stays level C, delete level D.
- Status stays setup_required until the owner creates a Desktop-app
  OAuth client in Google Cloud, places its file on the laptop, and
  approves consent once. No password/code/token in chat, ever.

## Google linked (2026-12-23 23:23 Cairo)
- Owner approved consent personally; token stored encrypted on the
  laptop; gmail/calendar/drive report `ready`/connected.
- Gmail, Calendar and Drive APIs enabled in Google Cloud project
  PeacockAI (1040772315042) after initial 403 SERVICE_DISABLED.
- Live limited reads verified: Gmail list returned 10 messages,
  Calendar list returned 20 events, Drive list returned 12 files.
- Full non-secret configuration and restore steps:
  `docs/PEACOCK_RECOVERY.md`.
