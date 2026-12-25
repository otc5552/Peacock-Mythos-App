# Tunnel autostart

The public tunnel starts with the machine and keeps itself alive, with no window
to keep open.

- `C:\Users\Public\peacock-tunnel.vbs` runs the loop hidden at login.
- `C:\Users\Public\peacock-tunnel.cmd` checks every two minutes whether
  `cloudflared` is running and starts it through
  `C:\Users\Public\start-tunnel-bg.ps1` if it is not.
- The current public URL is written to `C:\Users\Public\tunnel-url.txt`, and
  `C:\Users\Public\cloudflared.log` holds its output.
- Autostart log: `C:\Users\Public\tunnel-autostart.log`.
- The token still gates every request: nothing about autostart relaxes it.

Install it again, or after a change:

    powershell -NoProfile -ExecutionPolicy Bypass -File C:\Users\Public\install-tunnel-autostart.ps1

Remove it:

    Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\peacock-tunnel.vbs"

A quick tunnel gets a new URL every time it starts, so `tunnel-url.txt` is the
address to read, not a fixed one.

## The address is public, the token is the lock

The supervisor publishes the current quick-tunnel address to `tunnel-url.txt`
in the public app repo, because the phone has to find it without anyone typing
it. That makes the address discoverable: it is unguessable, but it is not a
secret. The only thing behind it is the access token, which every request from
outside this machine must carry; without it the answer is 401.

The backend also keeps a per-address budget (60 requests a minute by default,
`PEACOCK_RATE_BUDGET` to change it) and answers 429 with `Retry-After` when it
is spent. Refusals are logged as counts, never as a list of addresses. Do not
treat the address as a secret in any later change: if it ever has to be
private, the phone needs another way to learn it first.

Where the address lives: the supervisor posts it to the public ntfy topic
`peacock-tunnel-9f3c1a7b2e5d4c60` (`POST https://ntfy.sh/<topic>` to write,
`GET https://ntfy.sh/<topic>/raw?poll=1` to read the newest line). The app reads
that topic; nothing else does. The repo file `tunnel-url.txt` is attempted first
but the bridge token is scoped to the private repo and cannot write it, so ntfy
is the path that actually works.
