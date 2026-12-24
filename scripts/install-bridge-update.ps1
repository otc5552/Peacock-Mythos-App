# Updates the laptop-bridge on this machine from the public mirror in this repo.
#
# No token, no GitHub API: the file is served from jsDelivr, which needs no
# authentication, so there is no 401 to hit. The sha256 below is the one this
# mirror was published with; anything else is refused untouched.
$ErrorActionPreference = 'Stop'
$expected = 'c81c408ec8a576183cc6190e92932bf1f09f5c7fa0749eaa233a3d7d9021714c'
$url = 'https://cdn.jsdelivr.net/gh/otc5552/Peacock-Mythos-App@main/scripts/bridge-latest.txt'
$dir = Join-Path $env:USERPROFILE 'LaptopBridge'
$target = Join-Path $dir 'bridge.py'
if (-not (Test-Path $dir)) { Write-Output 'REFUSED no LaptopBridge folder'; exit 1 }
$tmp = Join-Path $env:TEMP 'bridge-new.py'
Invoke-WebRequest -UseBasicParsing $url -OutFile $tmp
$sha = (Get-FileHash $tmp -Algorithm SHA256).Hash.ToLower()
if ($sha -ne $expected) { Write-Output ('REFUSED hash=' + $sha); exit 1 }
# compile check before anything is replaced
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { $py = (Get-Command py -ErrorAction SilentlyContinue).Source }
if ($py) {
    & $py -c "import py_compile,sys;py_compile.compile(sys.argv[1],doraise=True)" $tmp
    if ($LASTEXITCODE -ne 0) { Write-Output 'REFUSED does not compile'; exit 1 }
}
Copy-Item $target ($target + '.bak') -Force
Copy-Item $tmp $target -Force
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
