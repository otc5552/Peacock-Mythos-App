# Deploy the backend build that carries the per-address rate limit and the
# async /run. Same discipline as before: back up, verify, compile check, then
# let deploy-backend.ps1 do the port-safe restart and the health + chat gate.
# ASCII only.
$ErrorActionPreference = 'Continue'
$sha = 'ccac948393318404f1c6e45511a8250c2231bf55'
$root = 'C:\Users\SMarTech\PeacockBridge'
$target = Join-Path $root 'peacock_bridge.py'
$log = 'C:\Users\Public\deploy-limiter.log'
$base = "https://raw.githubusercontent.com/otc5552/Peacock-Mythos-App/$sha"

function Say($m) {
    $line = (Get-Date -Format 'HH:mm:ss') + ' ' + $m
    Add-Content -Path $log -Value $line -Encoding UTF8
    Write-Output $line
}

Say '=== deploy backend with the rate limit ==='
if (-not (Test-Path $target)) { Say ('FAIL no backend at ' + $target); exit 1 }
Say ('old bytes=' + (Get-Item $target).Length + ' sha=' + (Get-FileHash $target -Algorithm SHA256).Hash.Substring(0,16))

$tmp = Join-Path $env:TEMP 'peacock_bridge.new.py'
try {
    Invoke-WebRequest -UseBasicParsing -Uri "$base/bridge/peacock_bridge.py" -OutFile $tmp -TimeoutSec 90
    Say ('downloaded ' + (Get-Item $tmp).Length + ' bytes')
} catch {
    Say ('FAIL download: ' + $_.Exception.Message)
    exit 2
}
$py = 'C:\Users\SMarTech\AppData\Roaming\uv\python\cpython-3.13-windows-x86_64-none\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
& $py -c "import py_compile,sys; py_compile.compile(sys.argv[1], doraise=True)" $tmp
if ($LASTEXITCODE -ne 0) { Say 'FAIL compile check, nothing changed'; exit 3 }
Say 'compile check passed'

Copy-Item -Path $target -Destination ($target + '.bak-pre-limiter') -Force
Copy-Item -Path $tmp -Destination $target -Force
Say ('new sha=' + (Get-FileHash $target -Algorithm SHA256).Hash.Substring(0,16) + ' (backup: peacock_bridge.py.bak-pre-limiter)')

$dep = 'C:\Users\Public\deploy-backend.ps1'
try {
    Invoke-WebRequest -UseBasicParsing -Uri "$base/scripts/deploy-backend.ps1" -OutFile $dep -TimeoutSec 60
} catch {
    Say ('FAIL could not refresh deploy-backend.ps1: ' + $_.Exception.Message)
}
& powershell -NoProfile -ExecutionPolicy Bypass -File $dep 2>&1 | ForEach-Object { Say $_ }
Say '--- deploy-backend.log tail ---'
Get-Content -Path 'C:\Users\Public\deploy-backend.log' -Tail 12 -ErrorAction SilentlyContinue | ForEach-Object { Say $_ }
Say '=== done ==='
