# What actually happened since the last restart: when it was, how long the first
# and second chats took, whether the calls came through the tunnel (127.0.0.1)
# or over the LAN (192.168.x), and whether the warm-up ran. Reads logs only.
# ASCII only.
$ErrorActionPreference = 'Continue'
$out = 'C:\Users\Public\measure-since-restart.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }

Say '=== backend restarts (deploy-backend.log) ==='
$dep = 'C:\Users\Public\deploy-backend.log'
if (Test-Path $dep) {
    Get-Content -Path $dep -Tail 400 | Where-Object { $_ -match 'deploy start|started pid=|healthy after|chat ok in' } | Select-Object -Last 8 | ForEach-Object { Say ('  ' + $_) }
} else { Say '  no deploy-backend.log' }

Say '=== bridge starts (bridge-console.log) ==='
$bc = 'C:\Users\SMarTech\LaptopBridge\logs\bridge-console.log'
if (Test-Path $bc) {
    Get-Content -Path $bc -Tail 300 | Where-Object { $_ -match 'start.bat: starting|Laptop Bridge v|exited with code' } | Select-Object -Last 6 | ForEach-Object { Say ('  ' + $_) }
} else { Say '  bridge console log not readable' }

Say '=== chats in the audit log (last 200 lines) ==='
$audit = 'C:\Users\SMarTech\PeacockBridge\bridge-audit.log'
if (Test-Path $audit) {
    $tail = Get-Content -Path $audit -Tail 200
    $chats = $tail | Where-Object { $_ -match 'CHAT' }
    Say ('  chat lines in the last 200: ' + $chats.Count)
    $chats | Select-Object -Last 10 | ForEach-Object { Say ('  ' + $_) }
    $loop = ($chats | Where-Object { $_ -match 'CHAT from 127\.0\.0\.1' }).Count
    $lan = ($chats | Where-Object { $_ -match 'CHAT from 192\.168\.' }).Count
    $other = $chats.Count - $loop - $lan
    Say ('  from 127.0.0.1 (tunnel or local): ' + $loop + ' | from 192.168.x (LAN): ' + $lan + ' | other: ' + $other)
    Say '  --- all lines newer than the last restart ---'
    $lastStart = Get-Content -Path $audit -Tail 400 | Where-Object { $_ -match 'backend|start' } | Select-Object -Last 1
} else { Say '  no bridge-audit.log at that path' }

Say '=== warm-up log ==='
$warm = 'C:\Users\Public\warm-model.log'
if (Test-Path $warm) {
    Get-Content -Path $warm -Tail 12 | ForEach-Object { Say ('  ' + $_) }
} else { Say '  no warm-model.log' }

Say '=== who is listening on 8080 ==='
$l = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($l) {
    $p = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $l.OwningProcess) -ErrorAction SilentlyContinue
    Say ('  pid=' + $l.OwningProcess + ' started=' + $p.CreationDate + ' name=' + $p.Name)
} else { Say '  nothing listening' }
Say '=== done ==='
