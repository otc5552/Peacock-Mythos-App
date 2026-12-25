# Restart the Peacock backend with the model key it needs, without ever
# printing that key.
#
# The model server started requiring an API key (GET /v1/models answers 401),
# and the backend was started without MYTHOS_API_KEY, so chat and planning were
# dead while /health still said ok. This script reads the key from the machine's
# own config, proves it against the model server, clears any duplicate listener
# on 8080, starts the backend with the key in its environment, and then proves
# the fix with a real chat answer - not just a health flag.
#
# ASCII only: PowerShell 5.1 reads a .ps1 without a BOM as ANSI, and one Arabic
# literal stops the whole file from parsing.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File fix-model-key.ps1
$ErrorActionPreference = 'Continue'
$log = 'C:\Users\Public\model-key.log'
$bridge = 'C:\Users\SMarTech\PeacockBridge\peacock_bridge.py'
$pythonw = 'C:\Users\SMarTech\AppData\Roaming\uv\python\cpython-3.13.17-windows-x86_64-none\pythonw.exe'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function Log($m) {
    $line = (Get-Date -Format s) + ' ' + $m
    Add-Content -Path $log -Value $line -Encoding UTF8
    Write-Output $line
}

Log '--- model key fix start'

# 1. Find the key the model server expects.
$key = $env:MYTHOS_API_KEY
if (-not $key) {
    $candidates = @(
        "$env:USERPROFILE\.peacock-mythos\config.toml",
        "$env:USERPROFILE\.peacock-mythos\app-settings.json",
        "$env:USERPROFILE\.config\opencode\opencode.json",
        "$env:USERPROFILE\.config\opencode\config.json"
    )
    foreach ($f in $candidates) {
        if (-not (Test-Path $f)) { continue }
        $m = Select-String -Path $f -Pattern 'api[_-]?key\s*[:=]\s*.?([A-Za-z0-9_\-\.]{8,})' -AllMatches
        if ($m -and $m.Matches.Count -gt 0) {
            $key = $m.Matches[0].Groups[1].Value
            Log ('key read from ' + $f)
            break
        }
    }
}
if (-not $key) { Log 'NO KEY FOUND in config; stopping before any restart'; exit 2 }

# 2. Prove the key against the model server before touching the backend.
try {
    $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8888/v1/models' -Headers @{ Authorization = "Bearer $key" } -UseBasicParsing -TimeoutSec 25
    Log ('model server with key: HTTP ' + $r.StatusCode)
} catch {
    Log ('model server refused the key: ' + $_.Exception.Message)
    exit 3
}

# 3. Clear every listener on 8080. Two processes have held this port at once,
#    and the deploy script refuses to start a second one into it.
for ($i = 0; $i -lt 3; $i++) {
    $listeners = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue
    if (-not $listeners) { break }
    foreach ($l in $listeners) {
        Log ('stopping listener pid=' + $l.OwningProcess)
        try { Stop-Process -Id $l.OwningProcess -Force -ErrorAction Stop } catch { Log ('could not stop ' + $l.OwningProcess + ': ' + $_.Exception.Message) }
    }
    Start-Sleep -Seconds 3
}
$still = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue
if ($still) { Log 'PORT STILL HELD; not starting a second process'; exit 4 }

# 4. Start the backend with the key in its environment.
$env:MYTHOS_API_KEY = $key
try {
    Start-Process -FilePath $pythonw -ArgumentList ('"' + $bridge + '"') -WorkingDirectory (Split-Path $bridge) -WindowStyle Hidden
    Log 'backend started'
} catch {
    Log ('backend start failed: ' + $_.Exception.Message)
    exit 5
}

# 5. Health gate: the flag, then a real answer.
$ok = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Seconds 2
    try {
        $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/health' -TimeoutSec 10
        if ($h.ok -and $h.gemma_loaded) { $ok = $true; break }
    } catch { }
}
if (-not $ok) { Log 'HEALTH GATE FAILED: gemma_loaded never became true'; exit 6 }
Log 'health ok, gemma_loaded=true'

$body = @{ message = 'hello, answer in one short sentence'; direct = $false } | ConvertTo-Json
try {
    $c = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/agent/chat' -Method Post -Body $body -ContentType 'application/json' -TimeoutSec 300
    $reply = [string]$c.reply
    Log ('CHAT GATE: status=' + $c.status + ' chars=' + $reply.Length)
    Log ('CHAT REPLY: ' + $reply)
} catch {
    Log ('CHAT GATE FAILED: ' + $_.Exception.Message)
    exit 7
}

Log '--- model key fix done'
exit 0
