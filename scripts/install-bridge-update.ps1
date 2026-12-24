# Updates the laptop-bridge on this machine from the public mirror in this repo.
#
# No token, no GitHub API: the file is served from jsDelivr, which needs no
# authentication, so there is no 401 to hit. The sha256 below is the one this
# mirror was published with; anything else is refused untouched.
$ErrorActionPreference = 'Stop'
$expected = '906f767873d8b3cf03d37ae8225142e78402a140fba3e136fb8a6b96209c6606'
$url = 'https://cdn.jsdelivr.net/gh/otc5552/Peacock-Mythos-App@440346c/scripts/bridge-latest.txt'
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
# Stop exactly one process: the pid the bridge published in its own heartbeat.
# No search over processes and no name patterns - the pid comes from the
# bridge's own claim about itself, and it is stopped only if it is still a
# python process and its command line is not peacock_bridge (the backend the
# app talks to, which must keep running). start.bat launches
#   cd /d "%~dp0"  then  "%PY%" bridge.py
# so its command line carries no folder path; requiring one would mean never
# stopping it and starting a second copy on top.
$hbPath = Join-Path $dir 'heartbeat.txt'
$targetPid = 0
if (Test-Path $hbPath) {
    try { $targetPid = [int]((Get-Content $hbPath -Raw | ConvertFrom-Json).pid) } catch { $targetPid = 0 }
}
$stoppedPid = 'none'
$stopWhy = 'no pid in heartbeat'
if ($targetPid -gt 0) {
    $proc = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $targetPid) -ErrorAction SilentlyContinue
    $cl = ''
    if ($proc -and $proc.CommandLine) { $cl = $proc.CommandLine.ToLower() }
    if (-not $proc) { $stopWhy = 'pid ' + $targetPid + ' is not running' }
    elseif ($proc.Name -notlike 'python*') { $stopWhy = 'pid ' + $targetPid + ' image is ' + $proc.Name }
    elseif ($cl.Contains('peacock_bridge')) { $stopWhy = 'pid ' + $targetPid + ' is the peacock backend' }
    else {
        Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
        Start-Sleep 2
        if (Get-CimInstance Win32_Process -Filter ('ProcessId=' + $targetPid) -ErrorAction SilentlyContinue) {
            $stopWhy = 'pid ' + $targetPid + ' refused to stop'
        } else {
            $stoppedPid = [string]$targetPid
            $stopWhy = 'stopped pid ' + $targetPid + ' (' + $proc.Name + ')'
        }
    }
}
Start-Sleep 3
Start-Process -FilePath (Join-Path $dir 'start.bat')
Start-Sleep 12
$hb = Join-Path $dir 'heartbeat.txt'
$after = if (Test-Path $hb) { Get-Content $hb -Raw } else { 'no heartbeat yet' }
$peacockAlive = @(Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -and $_.CommandLine.ToLower().Contains('peacock_bridge') }).Count

# --- the knowledge pack the model reads for client work --------------------
$ragSha = '2a77b6ac4fb383b2ceb2f0915498653a824b3fb168b95a1a6895f00c6e6c354e'
$ragUrl = 'https://cdn.jsdelivr.net/gh/otc5552/Peacock-Mythos-App@440346c/scripts/rag_chunks.jsonl.txt'
$ragDir = Join-Path $env:USERPROFILE 'PeacockBridge\rag'
New-Item -ItemType Directory -Force -Path $ragDir | Out-Null
$ragTmp = Join-Path $env:TEMP 'rag_chunks.jsonl'
try {
    Invoke-WebRequest -UseBasicParsing $ragUrl -OutFile $ragTmp
    if ((Get-FileHash $ragTmp -Algorithm SHA256).Hash.ToLower() -eq $ragSha) {
        Copy-Item $ragTmp (Join-Path $ragDir 'rag_chunks.jsonl') -Force
        Write-Output 'RAG pack deployed'
    } else { Write-Output 'RAG pack hash mismatch, left alone' }
} catch { Write-Output ('RAG pack download failed: ' + $_.Exception.Message) }

$line = 'DONE sha=' + $sha.Substring(0, 12) + ' stopped_pid=' + $stoppedPid + ' why=' + $stopWhy + ' peacock_alive=' + $peacockAlive + ' heartbeat=' + $after
Write-Output $line
# This run stops the process that would otherwise carry its output back, so the
# result is also written next to the bridge: read it with  type ..\update.log
try { Add-Content -Path (Join-Path $dir 'update.log') -Value ((Get-Date -Format s) + ' ' + $line) } catch { }
