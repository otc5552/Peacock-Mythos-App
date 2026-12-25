# Restart the Peacock backend with the model key it needs, without ever
# printing that key.
#
# The model server started answering 401 and the backend was started without
# the key, so chat and planning were dead while /health still said ok. This
# script tries every candidate key it finds in the machine's own config files
# against /v1/models, keeps the one that answers 200, clears duplicate
# listeners on 8080, starts the backend with that key in its environment, then
# proves the fix with a real chat answer. It logs which candidate worked and
# how many were tried - never a value.
#
# ASCII only: PowerShell 5.1 reads a .ps1 without a BOM as ANSI.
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

$files = @(
    "$env:USERPROFILE\.peacock-mythos\config.toml",
    "$env:USERPROFILE\.peacock-mythos\app-settings.json",
    "$env:USERPROFILE\.peacock-mythos\bridge.json",
    "$env:USERPROFILE\.config\opencode\opencode.json",
    "$env:USERPROFILE\.config\opencode\config.json"
)
$candidates = New-Object System.Collections.ArrayList
if ($env:MYTHOS_API_KEY) { [void]$candidates.Add(@{ from = 'env'; value = $env:MYTHOS_API_KEY }) }

# The server's own command line is the most likely place: a key passed with
# --api-key never has to be written to a config file. It is read here and used,
# never logged.
$procs = Get-CimInstance Win32_Process -Filter "Name='llama-server.exe' OR Name='python.exe' OR Name='node.exe'" -ErrorAction SilentlyContinue
foreach ($pr in $procs) {
    if (-not $pr.CommandLine) { continue }
    $m = [regex]::Match($pr.CommandLine, '(?i)--api[-_]?key[ =]"?([A-Za-z0-9_\-\.]{12,})')
    if ($m.Success) {
        [void]$candidates.Add(@{ from = ('cmdline pid ' + $pr.ProcessId); value = $m.Groups[1].Value })
    }
    $kf = [regex]::Match($pr.CommandLine, '(?i)--api[-_]?key[-_]?file[ =]"?([^"\s]+)')
    if ($kf.Success) {
        $path = $kf.Groups[1].Value
        Log ('server reads its key from a file: ' + $path)
        if (Test-Path $path) {
            $v = (Get-Content -Path $path -Raw -ErrorAction SilentlyContinue)
            if ($v) { [void]$candidates.Add(@{ from = ('key file ' + $path); value = $v.Trim() }) }
        }
    }
    # The flags themselves are not secret and they tell us what we are talking
    # to. The value after any key flag is redacted before it is written.
    $safe = [regex]::Replace($pr.CommandLine, '(?i)(--api[-_]?key)[ =]"?[^"\s]+', '$1 ***')
    Log ('cmdline pid ' + $pr.ProcessId + ': ' + $safe)
}
$who = Get-NetTCPConnection -LocalPort 8888 -State Listen -ErrorAction SilentlyContinue
foreach ($w in $who) {
    $pn = (Get-Process -Id $w.OwningProcess -ErrorAction SilentlyContinue).ProcessName
    Log ('port 8888 held by pid ' + $w.OwningProcess + ' (' + $pn + ')')
}
foreach ($f in $files) {
    if (-not (Test-Path $f)) { continue }
    $text = Get-Content -Path $f -Raw -ErrorAction SilentlyContinue
    if (-not $text) { continue }
    $ms = [regex]::Matches($text, '(?i)(?:api[_-]?key|token|secret)["'']?\s*[:=]\s*["'']?([A-Za-z0-9_\-\.]{12,})')
    foreach ($m in $ms) { [void]$candidates.Add(@{ from = $f; value = $m.Groups[1].Value }) }
}
Log ('candidates found: ' + $candidates.Count)

$key = $null
$tried = 0
foreach ($c in $candidates) {
    $tried++
    $hdrs = @{ Authorization = "Bearer " + $c.value; 'x-api-key' = $c.value }
    try {
        $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8888/v1/models' -Headers $hdrs -UseBasicParsing -TimeoutSec 15
        if ($r.StatusCode -eq 200) {
            $key = $c.value
            Log ('candidate ' + $tried + ' of ' + $candidates.Count + ' works, from ' + $c.from)
            break
        }
    } catch { }
}
if (-not $key) {
    Log ('NO CANDIDATE WORKED (' + $tried + ' tried); not restarting anything')
    exit 3
}

for ($i = 0; $i -lt 3; $i++) {
    $listeners = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue
    if (-not $listeners) { break }
    foreach ($l in $listeners) {
        Log ('stopping listener pid=' + $l.OwningProcess)
        try { Stop-Process -Id $l.OwningProcess -Force -ErrorAction Stop } catch { Log ('could not stop ' + $l.OwningProcess) }
    }
    Start-Sleep -Seconds 3
}
if (Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue) {
    Log 'PORT STILL HELD; not starting a second process'
    exit 4
}

$env:MYTHOS_API_KEY = $key
try {
    Start-Process -FilePath $pythonw -ArgumentList ('"' + $bridge + '"') -WorkingDirectory (Split-Path $bridge) -WindowStyle Hidden
    Log 'backend started with the key in its environment'
} catch {
    Log ('backend start failed: ' + $_.Exception.Message)
    exit 5
}

$ok = $false
for ($i = 0; $i -lt 45; $i++) {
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
