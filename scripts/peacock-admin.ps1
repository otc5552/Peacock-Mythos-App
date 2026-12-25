# One double-click, one UAC prompt, and from then on the bridge runs elevated.
#
# What it does, in order:
#   1. reads the current heartbeat so it knows which poller to replace
#   2. creates a logon task that starts the bridge with highest privileges
#   3. runs that task (a new, elevated poller starts)
#   4. stops the old, non-elevated poller
#   5. frees port 8080 from whatever holds it, starts the current backend, and
#      waits until /health says gemma_loaded true
#   6. writes one line at the end saying what happened
#
# ASCII only: PowerShell 5.1 reads a .ps1 without a BOM as ANSI, and one Arabic
# literal was enough to stop a script from parsing earlier tonight.
$ErrorActionPreference = 'Continue'
$log = 'C:\Users\Public\peacock-admin.log'
function Log($m) {
    $line = (Get-Date -Format s) + ' ' + $m
    try { Add-Content -Path $log -Value $line } catch { }
    Write-Host $line
}
function Listener {
    Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

Log '--- admin setup start'
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
Log ('elevated=' + $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator))

$bridgeDir = 'C:\Users\SMarTech\LaptopBridge'
$startBat = Join-Path $bridgeDir 'start.bat'
$heartbeat = Join-Path $bridgeDir 'heartbeat.txt'
$py = 'C:\Users\SMarTech\AppData\Roaming\uv\python\cpython-3.13.17-windows-x86_64-none\pythonw.exe'

# 1) which poller is running right now
$oldPid = 0
try {
    $hb = Get-Content $heartbeat -Raw | ConvertFrom-Json
    $oldPid = [int]$hb.pid
    Log ('current poller pid=' + $oldPid + ' at ' + $hb.at)
} catch {
    Log 'could not read the heartbeat; will not try to replace a poller by pid'
}

# 2) a logon task with highest privileges
if (Test-Path $startBat) {
    $action = 'cmd /c ""' + $startBat + '""'
    $out = schtasks /create /tn "Peacock Bridge" /tr $action /sc onlogon /rl highest /f 2>&1
    Log ('schtasks create: ' + ($out -join ' '))
} else {
    Log ('start.bat not found at ' + $startBat + '; no logon task created')
}

# 3) start it now
if (Test-Path $startBat) {
    $out = schtasks /run /tn "Peacock Bridge" 2>&1
    Log ('schtasks run: ' + ($out -join ' '))
    Start-Sleep -Seconds 10
}

# 4) stop the old poller, but only after the new one had a chance
if ($oldPid -gt 0) {
    $still = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $oldPid) -ErrorAction SilentlyContinue
    if ($still) {
        try { Stop-Process -Id $oldPid -Force -ErrorAction Stop; Log ('stopped the old poller ' + $oldPid) }
        catch { Log ('could not stop the old poller ' + $oldPid + ': ' + $_.Exception.Message) }
    } else {
        Log 'the old poller is already gone'
    }
}

# 5) the port, then the backend
$held = Listener
if ($held) {
    $owner = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $held.OwningProcess) -ErrorAction SilentlyContinue
    Log ('8080 held by pid=' + $held.OwningProcess + ' name=' + $owner.Name)
    try { Stop-Process -Id $held.OwningProcess -Force -ErrorAction Stop; Log 'killed it' }
    catch { Log ('could not kill it: ' + $_.Exception.Message) }
    for ($i = 0; $i -lt 25; $i++) {
        Start-Sleep -Seconds 1
        if (-not (Listener)) { break }
    }
}

if (-not (Listener)) {
    Start-Process -FilePath $py -ArgumentList ('"C:\Users\SMarTech\PeacockBridge\peacock_bridge.py"') `
        -WorkingDirectory 'C:\Users\SMarTech\PeacockBridge' -WindowStyle Hidden
    $healthy = $false
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Seconds 3
        try {
            $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/health' -TimeoutSec 10
            if ($h.gemma_loaded -eq $true) { $healthy = $true; break }
        } catch { }
    }
    Log ('backend started; gemma_loaded=' + $healthy)
} else {
    Log 'port is still held; the backend was not started'
}

$finalHb = ''
try { $finalHb = Get-Content $heartbeat -Raw } catch { }
Log ('heartbeat now: ' + $finalHb)
Log '--- admin setup done'
