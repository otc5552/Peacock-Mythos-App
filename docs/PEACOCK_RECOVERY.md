# Peacock Recovery & Configuration Record

Last updated: 2026-12-23 (Africa/Cairo). This file records every
non-secret setting and decision so the setup never has to be rebuilt
from scratch. **No tokens, passwords, codes, or client secrets are
stored here or anywhere in GitHub.** Secrets live only on the owner's
laptop, encrypted where applicable.

## Product decisions (owner-approved)
- Update the existing Peacock Mythos App only; never build a separate
  replacement app.
- The Android app is a lightweight frontend only. Model/backend
  settings live on the laptop; the UI never shows laptop/server
  internals, addresses, or work secrets. UI states are only:
  متصل / يفكر… / بينفّذ… / جاهز.
- No fake UI: every visible button/section/setting must really work
  and be tested, otherwise it is removed.
- Muse-class experience, original independent implementation: no
  copied code, assets, branding, or platform permissions.
- Permission levels: A read (auto), B safe write/draft (auto +
  mobile notification), C send/edit (approval), D delete/pay/publish
  (explicit two-step approval in the app). Audit log + emergency
  stop/resume in the backend.
- Identity: Peacock Mythos 4.5, developed under Dr. Mostafa Ahmed
  Farghaly Ibrahim. The model answers in its own words, identity is
  context only, never parroted; backend model name is never claimed
  to customers or in the app.
- Never ask for or accept tokens/passwords/codes in chat. The owner
  approves logins/consent personally; everything else is automated.

## Backend (laptop)
- Peacock Bridge on port 8080, localhost/Tailscale only; dedicated
  local model runtime on 8888; routing model `peacock-mythos-4.4`,
  display name Peacock Mythos 4.5.
- Personality file loaded as first system message, auto-reloaded.
- RAG: 172 chunks, coding/architecture only. Ecosystem: long-term
  classified memory (secret refusal), complexity router, sequential
  specialists (researcher/planner/executor/tester/self-review/final
  reviewer), saved/resumable tasks, background scheduler, proactive
  events/rules, tool gate for delete/send/publish/pay.
- Auto-start: stack starts at logon (+30s), watchdog every minute,
  wake handling; sleep/hibernate Never; lid close does nothing.
  Verified returning by itself after power loss (2026-12-22).
- Deep search v2: Arabic/English query expansion, official sources
  ranked first, dedupe, weak-source rejection with reason, dated
  snippets, numbered verifiable links, prompt-injection stripping.
- Browser protection: page content is untrusted data, imperative
  instruction sentences stripped, SSRF refused (DNS-rebinding not
  yet checked — documented gap).

## Google integration (Gmail / Calendar / Drive)
- Google Cloud project: **PeacockAI** (project number 1040772315042).
- OAuth consent screen: app name **Peacock**, audience External,
  testing mode. Owner account is added as a test user — this is
  required, otherwise Google returns `access_denied` 403
  ("app not verified"). Verified saved 2026-12-23: audience page
  shows 1 test user.
- OAuth client: type **Desktop app**, name Peacock. Its JSON file
  lives only on the laptop at `~/.peacock-mythos/google-client.json`
  (never in GitHub/chat).
- Flow: Authorization Code + PKCE, least scopes:
  `gmail.readonly`, `gmail.compose` (drafts; send stays level C),
  `calendar.readonly`, `calendar.events` (approval-gated),
  `drive.readonly`, `drive.file` (approval-gated).
- Start: `POST /integrations/google/start` (app button
  «اربط Google» in Integrations opens Google consent in the laptop
  browser). Callback is loopback-only:
  `/integrations/google/callback`.
- Token: stored encrypted on the laptop only
  (`~/.peacock-mythos/google-token.json`), auto-refresh, never shown
  in app/logs/chat.
- APIs that must be enabled in the project (separate from OAuth):
  Gmail API, Google Calendar API, Google Drive API. If reads return
  403 `SERVICE_DISABLED`, enable them at:
  - https://console.developers.google.com/apis/api/gmail.googleapis.com/overview?project=1040772315042
  - https://console.developers.google.com/apis/api/calendar-json.googleapis.com/overview?project=1040772315042
  - https://console.developers.google.com/apis/api/drive.googleapis.com/overview?project=1040772315042
- Owner approved consent personally on 2026-12-23 23:23 Cairo;
  integrations reported `ready`/connected and token file present.

### OAuth state fix (2026-12-23, do not regress)
Root cause of repeated "link invalid/expired": the callback consumed
the pending state before checking Google's error, state lived only in
memory (bridge restart wiped it), each new start wiped previous
links, and validity was 10 minutes. Fix, tested (167 platform checks
incl. 4 regression tests + live restart test):
- Pending state persisted on disk (`google-pending.json`), survives
  bridge restart.
- Starting a new link does not invalidate the link in front of the
  owner (up to 10 pending kept).
- Returning from Google's warning screen does not consume the link;
  callback page has a «حاول الربط تاني» retry button straight back
  to consent.
- Validity: 1 hour. Callback logs Google's error name for diagnosis.
- Callback query (authorization code) never reaches the audit log.

## Other integrations status (2026-12-23)
- GitHub: real read proven (18 repos); write needs a token in the
  laptop environment (never chat).
- GitLab: public read (rate-limited once in live check); write needs
  `GITLAB_TOKEN` in laptop environment.
- Search/files/tasks: ready. Messaging (WhatsApp official/Telegram)
  and custom APIs: setup_required until tokens are placed in the
  laptop environment.
- Read/draft first everywhere; send/edit level C; delete level D.

## App releases
- v1.0.186: UI internal wording removed; agent docs added.
- v1.0.194: level-D two-step approval, mobile notifications (safe
  write, task done/failed; while app alive, no FCM), real
  tasks/integrations sections.
- v1.0.195: «اربط Google» button + linking docs (commit `5e80ffe`).

## Restore checklist (new laptop / lost setup)
1. Install bridge + model stack; confirm `/health` ok and model
   loaded; enable auto-start/watchdog; sleep Never.
2. Recreate `~/.peacock-mythos/`; in Google Cloud project PeacockAI
   confirm consent screen (External/testing), owner as test user,
   Desktop-app client; download client JSON to
   `~/.peacock-mythos/google-client.json` locally only.
3. Enable Gmail/Calendar/Drive APIs in the project (links above).
4. Start linking from the app (Integrations → اربط Google); owner
   approves on Google's official screen (account → Advanced →
   Continue to Peacock if warned → Continue/Allow).
5. Verify: `GET /integrations` shows gmail/calendar/drive `ready`;
   run limited reads via `POST /integrations/action`
   (gmail/list_messages, calendar/list_events, drive/list_files).
6. Re-place any environment tokens (GitHub/GitLab/messaging) in the
   laptop environment only. Never paste secrets into chat/GitHub.

## 24/7 laptop connection + emulator (2026-12-24)
- sshd and Tailscale services: Automatic + Running.
- Power: sleep/hibernate timeouts 0 (Never) on AC and DC; lid close
  does nothing. LaptopBridge/Mythos stack scheduled tasks enabled
  with restart-on-failure.
- Android emulator AVD `HessaTest` lives at `D:\Android\AVD`;
  SDK root is `D:\Android\Sdk`. User env vars ANDROID_AVD_HOME,
  ANDROID_SDK_ROOT, ANDROID_HOME point there (emulator fails with
  "Cannot find AVD system path" otherwise).
- Emulator app testing: `adb reverse tcp:8080 tcp:8080` and set the
  app server pref to `http://127.0.0.1:8080` inside the emulator
  only (bridge accepts localhost/Tailscale sources only).
- v1.0.197: drawer is scrollable (Integrations/Settings reachable
  on small screens); verified on emulator with chat reply, tasks,
  integrations (Gmail/Calendar ready), settings persistence, and
  level-D two-step approval card.
