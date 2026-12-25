# Start the tunnel supervisor now and keep it on logon.
#
# A scheduled task is used instead of Start-Process because the queue kills the
# process tree of a command when it finishes; a task runs outside that tree, and
# it also brings the tunnel back after a reboot. ASCII only.
$ErrorActionPreference = 'Continue'
$sha = '2f2e33399426a3041a4f7ef865e43c3985db404d'
$out = 'C:\Users\Public\start-tunnel-now.log'
$sup = 'C:\Users\Public\tunnel-supervisor.ps1'

function Say($m) {
    $line = (Get-Date -Format 'HH:mm:ss') + ' ' + $m
    Add-Content -Path $out -Value $line -Encoding UTF8
    Write-Output $line
}

Say '=== start tunnel now ==='
$url = "https://raw.githubusercontent.com/otc5552/Peacock-Mythos-App/$sha/scripts/tunnel-supervisor.ps1"
try {
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $sup -TimeoutSec 60
    Say ('supervisor downloaded, ' + (Get-Item $sup).Length + ' bytes')
} catch {
    Say ('FAIL download: ' + $_.Exception.Message)
    exit 1
}

$tr = 'powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ' + $sup
& schtasks /create /tn PeacockTunnel /tr $tr /sc onlogon /rl highest /f | Out-String | ForEach-Object { Say ('schtasks create: ' + $_.Trim()) }
& schtasks /run /tn PeacockTunnel | Out-String | ForEach-Object { Say ('schtasks run: ' + $_.Trim()) }

# Give the supervisor time to start cloudflared and read the URL it was given.
Start-Sleep -Seconds 35

$urlFile = 'C:\Users\Public\tunnel-url.txt'
if (Test-Path $urlFile) {
    Say ('URL: ' + ((Get-Content -Raw -Path $urlFile).Trim()))
} else {
    Say 'no tunnel-url.txt yet'
}
$supLog = 'C:\Users\Public\tunnel-supervisor.log'
if (Test-Path $supLog) {
    Say '--- supervisor log (tail) ---'
    Get-Content -Path $supLog -Tail 12 | ForEach-Object { Say $_ }
} else {
    Say 'no tunnel-supervisor.log yet'
}
Say '=== done ==='
