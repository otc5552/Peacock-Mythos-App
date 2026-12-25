# Deploy the backend on his laptop without the bind race that took the bridge
# down on Dec 25 at 00:51: the old process was killed, the new one started six
# seconds later, the port was still held, the new process exited, and the queue
# went silent with nobody watching.
#
# This script waits for the port to be free before it starts anything, and it
# does not call the deploy done until /health says the model is loaded and
# answering. Run it only when the queue is quiet and a human is around to see
# the log if it fails.
#
# ASCII only, on purpose: PowerShell 5.1 reads a .ps1 with no BOM as ANSI, and
# one Arabic string literal was enough to stop the whole script from parsing.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy-backend.ps1
#
# Log: C:\Users\Public\deploy-backend.log
$ErrorActionPreference = 'Continue'
$log = 'C:\Users\Public\deploy-backend.log'
$bridge = 'C:\Users\SMarTech\PeacockBridge\peacock_bridge.py'
$pythonw = 'C:\Users\SMarTech\AppData\Roaming\uv\python\cpython-3.13.17-windows-x86_64-none\pythonw.exe'

function Log($m) {
    $line = (Get-Date -Format s) + ' ' + $m
    Add-Content -Path $log -Value $line
    Write-Output $line
}

function Listener {
    Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

Log ('--- deploy start; bridge bytes=' + (Get-Item $bridge).Length + ' sha=' + (Get-FileHash $bridge -Algorithm SHA256).Hash.Substring(0, 16))

$old = Listener
if ($old) {
    $owner = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $old.OwningProcess)
    $who = Invoke-CimMethod -InputObject $owner -MethodName GetOwner
    Log ('killing listener pid=' + $old.OwningProcess + ' name=' + $owner.Name +
         ' account=' + $who.Domain + '\' + $who.User)
    try {
        Stop-Process -Id $old.OwningProcess -Force -ErrorAction Stop
        Log 'killed'
    } catch {
        # A process running as SYSTEM cannot be ended from this account. Say so
        # plainly: the fix is a human ending it in Task Manager, or a reboot.
        Log ('COULD NOT KILL: ' + $_.Exception.Message)
        Log 'that process runs as another account; end it in Task Manager (as administrator) or reboot, then run this again'
        exit 4
    }
} else {
    Log 'no listener on 8080; starting fresh'
}

$free = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    if (-not (Listener)) { $free = $true; break }
}
if (-not $free) {
    $still = Listener
    if ($still) {
        $held = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $still.OwningProcess)
        Log ('PORT STILL HELD after 30s by pid=' + $still.OwningProcess +
             ' name=' + $held.Name)
    } else {
        Log 'PORT STILL HELD after 30s, but no listener reports it (TIME_WAIT); reboot is the clean fix'
    }
    Log 'not starting a second process into it'
    exit 1
}
Log ('port free after ' + $i + 's')

$proc = Start-Process -FilePath $pythonw -ArgumentList ('"' + $bridge + '"') `
    -WorkingDirectory 'C:\Users\SMarTech\PeacockBridge' -WindowStyle Hidden -PassThru
Log ('started pid=' + $proc.Id)

$healthy = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Seconds 3
    try {
        $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/health' -TimeoutSec 10
        if ($h.gemma_loaded -eq $true) {
            Log ('healthy after ' + (3 * ($i + 1)) + 's: gemma_loaded=' + $h.gemma_loaded + ' mythos=' + $h.mythos)
            $healthy = $true
            break
        }
        if ($i % 5 -eq 0) { Log ('waiting: gemma_loaded=' + $h.gemma_loaded + ' mythos=' + $h.mythos) }
    } catch {
        if ($i % 5 -eq 0) { Log ('waiting: ' + $_.Exception.Message) }
    }
}

if (-not $healthy) {
    Log 'NOT HEALTHY: the process is up but the model does not answer. Leaving it running; check the model server.'
    exit 2
}

try {
    $body = @{ message = 'say ok' } | ConvertTo-Json
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/agent/chat' -Method Post `
        -ContentType 'application/json' -Body $body -TimeoutSec 240
    $sw.Stop()
    Log ('chat ok in ' + $sw.ElapsedMilliseconds + ' ms: ' + $r.reply)
} catch {
    Log ('chat failed: ' + $_.Exception.Message)
    exit 3
}
Log '--- deploy done'
exit 0
