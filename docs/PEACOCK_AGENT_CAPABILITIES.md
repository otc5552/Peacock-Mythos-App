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
