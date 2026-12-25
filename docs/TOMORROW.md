# Where last night stopped, and the one next action

Written at the end of Dec 24 / start of Dec 25, 2025 (Cairo). Read this before
touching anything; it exists so the restart does not depend on remembering.

## The state of his machine

- **The laptop bridge is down** since 00:51. Its process was killed while
  swapping the backend and the replacement could not bind port 8080 (the old
  socket was still held). It needs one human action to start it again. Nothing
  else on his machine can move until then.
- **The model server is healthy.** `llama-server.exe` is loaded and
  `GET http://127.0.0.1:8888/v1/models` with the key file returns HTTP 200.
- **The 401 was not caused by the model restart.** The backend process running
  on his machine had been started at 23:47:02, before the current
  `peacock_bridge.py` was written at 23:51:34, so it was running older code that
  could not read the key. Proof: the current file started on port 8081 reported
  `loaded=True, mythos=ok (HTTP 200, gemma loaded=True)`.
- **APK v1.0.240 is published** and is the build he installs:
  <https://github.com/otc5552/Peacock-Mythos-App/releases/download/v1.0.240/app-debug.apk>

## The one next action

Start the bridge on his laptop, once. Then, in this order and nothing else:

1. Let the bridge self-update from `main` (it checks on its own). Confirm the
   deployed `bridge.py` matches `main`.
2. Run `scripts/deploy-backend.ps1` **once**. It waits for port 8080 to be free,
   starts the backend, and refuses to call the deploy done until `/health` says
   `gemma_loaded: true` and one real `/agent/chat` message returns.
3. Run `scripts/parity_check.py` and send the eight-row table to the parent,
   including every FAIL and BLOCKED row.
4. Then the 4B benchmark (download one ~4B Gemma Q4_K_M, measure greeting,
   32-token and 60-token turns with prefill and generation tok/s, one table).
   **Do not change his default model.**

## Rules that came out of last night

- **Never restart something on his machine to improve it** without the parent's
  explicit go-ahead. Two restarts took the bridge down; both cost him.
- **A backend deploy is not done until `/health` proves the model answers.**
  Deploying a file without restarting the process is what produced the 401.
- **Poll the issue queue sparsely.** One `list-issues` per poll, `limit 3`, at
  least 12 seconds apart. The 4-second loop exhausted the hourly quota and cost
  an hour of access. The bridge now uses conditional requests (`If-None-Match`),
  so a poll with nothing new costs no quota at all, and it waits for
  `X-RateLimit-Reset` instead of retrying into a 403.
- **Push credentials:** the fine-grained token is materialised at
  `~/.vault/github-token-2ddc96/password` in the workspace box. Use it as basic
  auth through `http.extraheader`; never print it, never commit it.

## What is already built and pushed

- `laptop-bridge` main `4b11de9`: conditional polling, per-minute call budget,
  reset-header backoff, and two guard fixes (program-folder path normalization;
  the read-only allowlist now refuses parent traversal). Tests: security 12/12,
  resilience 30/30, etag 5/5.
- `Peacock-Mythos-App` main `cdedd9b`: `scripts/parity_check.py`,
  `scripts/diag-model.ps1`, `scripts/deploy-backend.ps1`.

## Known gaps, unchanged

- Real replies take 35-50s on his hardware.
- Gmail and Calendar need OAuth on his laptop; the parity table will report
  email as `BLOCKED: not connected` rather than pretend.
- The reminder notification has not been seen on his phone.
