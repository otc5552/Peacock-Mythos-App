# Peacock Agent Test Report

2026-12-23, backend and emulator checks:
- Agent command returned date/time and device state with a successful tool step.
- Memory saved a preference and recalled it correctly; secret-looking input refused.
- Created `peacock-test-report.md`; it appeared in the library with download.
- Delete command stopped at the approval card; refusal stopped execution.
- Browser opened a public page and returned its title.
- Goals endpoint accepted a new goal; brief returned 12 real items;
  ideas returned 3 executable ideas.
- Ecosystem planner generated 5 slices by itself for a complex task.
- App v1.0.176 installed over the previous version on the emulator and opened.
- UI text audit: no laptop/server wording remains in the shipped frontend
  strings after the cleanup release (grep count 0 in MainActivity.kt).

Not proven: real-phone install of the latest release, visual screenshot
comparison (emulator connection dropped during capture), Arabic deep-search
quality, full restart recovery of every background worker.

## Platform phase (2026-12-23)
- Backend: 93 agent-core checks + 126 platform checks + ecosystem/bridge/project suites, all passing.
- Live backend check after deploy: health ok, model loaded, 10 integrations listed, events endpoint responding, deep search returned official Meta/App Store sources for a Muse query.
- Android: 28/28 static checks + 5 new JVM tests in CI; emulator install not claimed unless verified in the release run.

## Google OAuth (2026-12-23)
- Backend platform suite: 163 checks passing, including OAuth
  setup_required without a client, consent URL scopes/PKCE/state,
  bad/replayed state refusal, code exchange with encrypted storage,
  no code/token/secret leakage in replies or logs, C/D gates while
  linked, refresh and refresh-failure honesty, DPAPI path simulated.
- Live backend after deploy: health ok, model loaded, Google start
  returns 409 setup_required (no OAuth client on the laptop yet).
- Not proven: real Google consent/exchange and live Gmail/Calendar/
  Drive reads; both wait for the owner's OAuth client + consent.

## Google live verification (2026-12-23)
- Owner consent approved 23:23 Cairo; token file present on laptop;
  integrations endpoint: gmail/calendar/drive `ready`, connected.
- First reads: 403 SERVICE_DISABLED for all three (APIs not enabled
  in project PeacockAI 1040772315042). After enabling Gmail,
  Calendar and Drive APIs: Gmail list 10 messages, Calendar list
  20 events, Drive list 12 files — all `done`.
- Note: calendar list has no timeMin filter yet, so it returns old
  events first; add upcoming-only filtering next.

## 2026-12-24 document/tools/memory fix
- Word/Excel/PowerPoint/PDF create, edit, read and verify with stdlib generators; deterministic routing, no model-written tool commands.
- Tool-call leak parser, chat memory save/recall, Gmail subject/from/date/snippet, Calendar upcoming only, GitHub account via logged-in gh CLI when authorized (otherwise setup_required), RustXNG deep search, tool RAG (20 chunks), quiet proactive defaults.
- Tests: documents/tools 76, platform 167, agent core 93, all passing. Live on the laptop: identity and memory instant, four documents created and verified, Gmail/Calendar real reads, deep search official sources. GitHub account read pending user re-authorization of gh on the laptop.
- Android: settings scroll, approval card single-decision, notifications, visible-text sanitization. Unit tests added; CI build is the compile proof.
