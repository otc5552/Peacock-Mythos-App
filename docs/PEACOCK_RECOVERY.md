# Peacock Recovery & Configuration Record

Last updated: 2026-12-26 (Africa/Cairo). This file records every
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

## Permanent always-on watchdog (2026-12-24)

Owner instruction: the whole laptop stack stays on for life. If the
laptop is shut down and started again, everything comes back by
itself. If it is never shut down, everything keeps running.

- `PeacockForeverWatchdog` scheduled task: runs at logon (+30s) and
  every minute with an indefinite repetition (no Duration and no
  EndBoundary in the task XML, verified). Script:
  `C:\Users\smartech\PeacockBridge\peacock-forever-watchdog.ps1`.
  Setup script beside it: `setup-peacock-forever.ps1`. Re-running
  the setup is safe and idempotent.
- The watchdog keeps alive: model runtime on 127.0.0.1:8888 and
  Peacock Bridge on 8080 (through `ensure-mythos-stack.ps1`),
  laptop-bridge, RustXNG on 127.0.0.1:29483, the Android emulators
  listed in `PeacockBridge\emulator-desired.txt` (ASCII, currently
  `HessaTest` and `hessa`, the ones running when this was set up),
  and the sshd and Tailscale services. It also re-asserts the
  never-sleep power settings on every run.
- Component tasks (`PeacockBridge`, `PeacockLaptopBridge`,
  `PeacockRuntime`, `PeacockRustXNG`, `PeacockMythosStack`,
  `PeacockMythosStackSystem`): enabled, restart on failure 999
  times at 1 minute intervals, no execution time limit, start when
  available, wake to run, allowed on battery. The stack tasks also
  repeat every minute indefinitely. `PeacockMythosStackSystem`
  triggers at boot, before logon; the GPU runtime itself starts at
  logon because the GPU is not visible in the SYSTEM session.
- sshd and Tailscale: Automatic startup plus service failure
  recovery (restart after 5s, 10s, then 30s, counter resets daily).
- laptop-bridge opens its console window at logon through
  `start.bat`, because the local yes confirmation is typed there.
  A windowless start would refuse every non-readonly command.
- laptop-bridge queue fixes (`bridge.py`, backup
  `bridge.py.bak-forever`, patch script
  `LaptopBridge\patch-laptop-bridge-forever.py`): long-running
  GUI and emulator commands launch detached and return immediately
  with the pid and a log path under `work\`, instead of blocking
  the queue until the 300s timeout. An unanswered local yes times
  out after 300s and the command is refused, so the queue keeps
  moving. Pending commands live in GitHub Issues and are not lost
  when the bridge restarts.
- Verified without shutting the laptop down: watchdog run started
  the missing RustXNG; kill test stopped RustXNG and the watchdog
  brought it back; bridge health on 8080 ok with the model loaded;
  both emulators running and visible to adb; laptop-bridge was
  restarted safely (old pid killed, new console process up) with
  the GitHub queue untouched.
- Still needs one real restart to prove end to end: full Windows
  reboot, sign-in, then model, bridges, RustXNG and emulators all
  back with no manual step. Auto-logon is not enabled, so after a
  reboot the owner signs in once and the rest is automatic.

## 2026-12-24 recovery additions
- Backend source of truth is now also in `bridge/peacock_bridge.py` with `bridge/rag_tools.jsonl` and tests; deploy by copying both beside the running bridge and restarting its scheduled task. No secrets in the repo.
- gh CLI portable lives in `PeacockBridge/bin/gh.exe` on the laptop; if its token expires, the user re-authorizes in the visible window (`gh auth login -h github.com -p https -w`) and account reads resume. Never paste tokens in chat.
- Deep search uses local RustXNG on 127.0.0.1:29483 first, then DDG/Bing fallback.

## GitHub account link — permanent (2026-12-24)
- Owner approved device authorization personally on 2026-12-24;
  GitHub reported the device connected.
- gh CLI portable: `C:\Users\smartech\PeacockBridge\bin\gh.exe`.
  Logged in to github.com as otc5552, token stored in the Windows
  keyring (never in GitHub/chat/logs), scopes gist/read:org/repo,
  git protocol https, non-expiring token requested.
- Portable Git for Windows 2.56.1.windows.2 (official signed
  PortableGit) lives in `C:\Users\smartech\PeacockBridge\git`;
  its `cmd` folder is on the user PATH.
- `gh auth setup-git` done: git credential helper for github.com
  and gist.github.com points at gh, so git operations reuse the
  saved login without asking again.
- Verified in a fresh interactive process after setup:
  `gh auth status` exit 0 (keyring), `gh api user` returns
  otc5552, repo list returns 30 repos including 12 private.
- Bridge integration status: github `ready`, connected true,
  auth_method `gh_cli`. Read/draft first; write level C; delete D.
- Note: gh keyring access works in the owner's interactive
  Windows session (where the bridge runs). A plain SSH session may
  report the token invalid because it cannot reach the same
  keyring context — do not re-login for that; verify through an
  interactive scheduled task instead.

## Laptop bridge always-on (2026-12-24)
- Root cause of repeated silence: the console could pause (QuickEdit
  text selection) or a poll could hang while the process stayed alive,
  so a process-existence watchdog saw nothing wrong.
- bridge.py now disables QuickEdit, guards every poll cycle with
  try/except so one bad item cannot kill the loop, and writes
  `state/heartbeat.txt` every cycle.
- PeacockForeverWatchdog (every minute, indefinitely) restarts
  laptop-bridge when the process is gone OR the heartbeat is stale
  for more than 420 seconds.
- Kill test verified 2026-12-24: process killed, watchdog revived it
  within about a minute and the heartbeat resumed.
- Backups on the laptop: bridge.py.bak-heartbeat and
  peacock-forever-watchdog.ps1.bak-heartbeat. No secrets here.

## Bridge lineage settled (2026-12-24 14:40)
Two fixes for the bridge's silence were built in parallel, and for about fifteen
minutes the laptop ran one while the repository held the other. They disagreed
about one thing that mattered: where the heartbeat lives. The watchdog reads
`state/heartbeat.txt`; one build wrote only `heartbeat.txt` at the root, so the
watchdog treated a live bridge as dead and restarted it on a one-minute cycle.

The one file is `otc5552/laptop-bridge` main (`bridge.py`, `start.bat`). It now:
- writes the heartbeat to **both** `state/heartbeat.txt` (watchdog) and
  `heartbeat.txt` (a human running a read-only `type`);
- disables console QuickEdit, so selecting text in the window cannot pause the
  process and look dead;
- guards every command and every poll cycle, so one bad item cannot end the loop;
- denies a command that needs a human when there is no interactive window,
  instead of blocking the queue on `input()`;
- restarts the loop in-process after an unexpected crash (`supervised_loop`),
  and `start.bat` restarts the process itself with a five-second pause;
- keeps `adb` and `emulator` unattended (every segment must start with them, no
  pipe or redirect), because the daily work depends on them.

Do not patch a second copy on the machine. Change the repository and replace the
file with it, or the two will drift again. The older variant survives only as
`bridge.py.bak` / `bridge.py.bak-heartbeat` on the laptop, as a rollback.

## 2026-12-24 bridge verification fix

- Root cause of the bridge going silent: the forever watchdog read
  `LaptopBridge\state\heartbeat.txt` while the bridge wrote
  `LaptopBridge\heartbeat.txt`, so it killed a healthy bridge every cycle and
  spawned duplicate `start.bat` consoles. The watchdog now reads the root
  heartbeat file (the bridge also writes the state copy), kills stale
  consoles before starting, and its file was de-duplicated to one copy.
- Local-yes confirmation now waits at most 300 seconds and heartbeats while
  waiting, so a pending confirmation cannot hang the queue or look dead.
- `start.bat` is ASCII-only and discovers the uv Python install instead of
  hard-coding one version. Replacement was verified before install: seven
  required functions present and size over 40000 bytes, with `.bak2` kept.
- Verified live: exactly one bridge instance, heartbeat advancing, pending
  test issue executed and closed, queue empty. Peacock v1.0.204 installed over
  v1.0.200 on the HessaTest emulator (versionCode 1204) and opened connected;
  the update dialog for a newer release can block taps until dismissed.
  No secrets in this document.

## 2026-12-26 autostart audit (whole stack)

- Audited every component for unattended return after shutdown/restart:
  Gemma runtime (:8888, `PeacockRuntime` logon task + ensure-stack),
  Peacock Bridge (:8080, `PeacockMythosStack` logon/every-minute and
  `PeacockMythosStackSystem` SYSTEM boot/every-minute), laptop-bridge
  (`PeacockLaptopBridge` logon, Highest, restart 999, watchdog heartbeat
  check), RustXNG (:29483, `PeacockRustXNG` logon + watchdog), emulators
  HessaTest/hessa (watchdog desired-list), sshd and Tailscale (Automatic
  services with restart-on-failure), and `PeacockForeverWatchdog`
  (logon + every minute, Highest, IgnoreNew).
- Gap found and fixed: the new owner bot task service
  (`PeacockBotService`, `C:\Users\smartech\PeacockBotService\service.py`,
  logon + every-5-minutes, restart 999, IgnoreNew) was not covered by the
  forever watchdog and its task lacked StartWhenAvailable. The watchdog now
  starts it when its process is missing (backup
  `peacock-forever-watchdog.ps1.bak-pre-botservice-20261226` kept), and the
  task now has StartWhenAvailable on. Verified by killing the service: the
  watchdog revived exactly one instance within a minute.
- Remaining owner step: Windows automatic sign-in is still off
  (AutoAdminLogon=0). Pre-logon, only the SYSTEM ensure-stack task and the
  Automatic services run; user-session components (model runtime on GPU,
  laptop-bridge, bot service, RustXNG, emulators, watchdog) start after the
  owner signs in. Enabling Autologon requires the owner to type his Windows
  password himself in Sysinternals Autologon; no password is stored in
  GitHub or chat. No secrets in this document.
