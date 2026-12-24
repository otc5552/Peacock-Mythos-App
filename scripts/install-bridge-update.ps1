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
# Stop only the process that runs THIS file. Matched by its script path, never
# by a substring another program can also match: peacock_bridge.py is a
# different program (the backend the app talks to) and must keep running.
# start.bat launches "python bridge.py" from this folder, so a bare file name
# is the normal case; when the command line does carry a path, it has to be
# this folder's copy.
$dirLc = $dir.ToLower()
$killed = 0
$skippedPeacock = 0
Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and $_.CommandLine
} | ForEach-Object {
    $cl = $_.CommandLine.ToLower()
    if ($cl.Contains('peacock_bridge')) { $skippedPeacock = $skippedPeacock + 1; return }
    if ($cl -match '(^|[\\/"\s])bridge\.py("|\s|$)') {
        $ours = $true
        if ($cl -match '([a-z]:\\[^"]*)\\bridge\.py') { $ours = ($matches[1] -eq $dirLc) }
        if ($ours) {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
            $killed = $killed + 1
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
$ragSha = '03ff31d5f302234a283d39c6494c823a3fc199807ffcdb1945dab06b03bbba0b'
$ragUrl = 'https://cdn.jsdelivr.net/gh/otc5552/Peacock-Mythos-App@main/scripts/rag_chunks.jsonl.txt'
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

Write-Output ('DONE sha=' + $sha.Substring(0, 12) + ' killed=' + $killed + ' peacock_alive=' + $peacockAlive + ' peacock_untouched=' + $skippedPeacock + ' heartbeat=' + $after)
