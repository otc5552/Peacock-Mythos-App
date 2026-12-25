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
