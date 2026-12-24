# Updates the laptop-bridge on this machine from main of otc5552/laptop-bridge.
#
# It exists so nobody has to paste a long command: Peacock can run this one
# line itself. It reads the token the bridge already has, downloads bridge.py,
# refuses to touch anything unless the sha256 matches the published build,
# keeps the old file as bridge.py.bak, and restarts only the bridge process.
$ErrorActionPreference = 'Stop'
$expected = 'c81c408ec8a576183cc6190e92932bf1f09f5c7fa0749eaa233a3d7d9021714c'
$dir = Join-Path $env:USERPROFILE 'LaptopBridge'
$target = Join-Path $dir 'bridge.py'
$cfgPath = Join-Path $dir 'config.json'
if (-not (Test-Path $cfgPath)) { Write-Output 'REFUSED no config.json'; exit 1 }
$raw = Get-Content $cfgPath -Raw | ConvertFrom-Json
$token = $raw.token
if (-not $token -and $raw.token_dpapi) {
    # The bridge never stores the token in the clear: it keeps it DPAPI-encrypted
    # for the current Windows user. Reading .token alone gave an empty string and
    # the API answered 401.
    Add-Type -AssemblyName System.Security
    $enc = [Convert]::FromBase64String($raw.token_dpapi)
    $plain = [Security.Cryptography.ProtectedData]::Unprotect(
        $enc, $null,
        [Security.Cryptography.DataProtectionScope]::CurrentUser)
    $token = [Text.Encoding]::UTF8.GetString($plain)
}
if (-not $token) { Write-Output 'REFUSED no usable token in config.json'; exit 1 }
$headers = @{ Authorization = "Bearer $token"; Accept = 'application/vnd.github+json' }
$r = Invoke-RestMethod 'https://api.github.com/repos/otc5552/laptop-bridge/contents/bridge.py?ref=main' -Headers $headers
$bytes = [Convert]::FromBase64String($r.content)
$sha = ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($bytes))).Replace('-', '').ToLower()
if ($sha -ne $expected) { Write-Output ("REFUSED hash=" + $sha); exit 1 }
Copy-Item $target ($target + '.bak') -Force
[IO.File]::WriteAllBytes($target, $bytes)
$killed = 0
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*\bridge.py*' -and $_.ProcessId -ne $PID } | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    $killed = $killed + 1
}
Start-Sleep 3
Start-Process -FilePath (Join-Path $dir 'start.bat')
Start-Sleep 12
$hb = Join-Path $dir 'heartbeat.txt'
$after = if (Test-Path $hb) { Get-Content $hb -Raw } else { 'no heartbeat yet' }
Write-Output ('DONE sha=' + $sha.Substring(0, 12) + ' killed=' + $killed + ' heartbeat=' + $after)
