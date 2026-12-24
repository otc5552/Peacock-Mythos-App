# Swaps the laptop-bridge for a file already downloaded to C:\Users\Public,
# with the same checks the installer makes: pinned hash, compile, backup,
# stop only the pid the heartbeat names, restart, report.
$ErrorActionPreference = 'Stop'
$expected = '77bd9aa0cd75af15cd8caf785371856f8a19b589713101b9d51172ba4fb4db66'
$src = 'C:\Users\Public\b-new.py'
$dir = Join-Path $env:USERPROFILE 'LaptopBridge'
$target = Join-Path $dir 'bridge.py'
$sha = (Get-FileHash $src -Algorithm SHA256).Hash.ToLower()
if ($sha -ne $expected) { Write-Output ('REFUSED hash=' + $sha); exit 1 }
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if ($py) {
    & $py -c "import py_compile,sys;py_compile.compile(sys.argv[1],doraise=True)" $src
    if ($LASTEXITCODE -ne 0) { Write-Output 'REFUSED does not compile'; exit 1 }
}
Copy-Item $target ($target + '.bak') -Force
Copy-Item $src $target -Force
$hbPath = Join-Path $dir 'heartbeat.txt'
$targetPid = 0
if (Test-Path $hbPath) { try { $targetPid = [int]((Get-Content $hbPath -Raw | ConvertFrom-Json).pid) } catch { $targetPid = 0 } }
$stopped = 'none'
if ($targetPid -gt 0) {
    $proc = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $targetPid) -ErrorAction SilentlyContinue
    if ($proc -and $proc.Name -like 'python*' -and $proc.CommandLine -and
        -not $proc.CommandLine.ToLower().Contains('peacock_bridge')) {
        Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
        $stopped = [string]$targetPid
    }
}
Start-Sleep 3
Start-Process -FilePath (Join-Path $dir 'start.bat') -WindowStyle Hidden
Start-Sleep 12
$line = 'SWAP DONE sha=' + $sha.Substring(0,12) + ' stopped=' + $stopped
Write-Output $line
try { Add-Content -Path (Join-Path $dir 'update.log') -Value ((Get-Date -Format s) + ' ' + $line) } catch { }
