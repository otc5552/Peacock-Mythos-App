param([switch]$restart)

# Bootstrap the bridge to 1.3.x on a machine that runs 1.2.0, which has no
# updater. The private repo cannot be read with the machine's token (403 on
# contents), so the file travels through this private repo's own issue: the
# body and its comments carry base64 chunks, and nothing is published anywhere.
# Verified by sha256 and a compile check before anything is replaced, with a
# backup that is put back if 1.3 does not answer.

$ErrorActionPreference = 'Continue'
$dir    = 'C:\Users\SMarTech\LaptopBridge'
$log    = 'C:\Users\Public\bootstrap-1.3.log'
$expect = 'e1638a2ef130aa2c39152a5561643b9bab71238c60833a1e9ffc661f897eeaa8'
$issue  = 684

function Say($m) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m
    Add-Content -Path $log -Value $line -Encoding UTF8
}

function Get-Token {
    $cfgPath = Join-Path $dir 'config.json'
    if (-not (Test-Path $cfgPath)) { return $null }
    try { $cfg = Get-Content -Raw -Path $cfgPath | ConvertFrom-Json } catch { return $null }
    if ($cfg.token) { return [string]$cfg.token }
    $enc = [string]$cfg.token_dpapi
    if (-not $enc) { return $null }
    try {
        Add-Type -AssemblyName System.Security
        $blob = [Convert]::FromBase64String($enc)
        $plain = [System.Security.Cryptography.ProtectedData]::Unprotect($blob, $null, [System.Security.Cryptography.DataProtectionScope]::CurrentUser)
        return [System.Text.Encoding]::UTF8.GetString($plain)
    } catch { return $null }
}

function Get-Py {
    $uv = Join-Path $env:USERPROFILE 'AppData\Roaming\uv\python'
    if (Test-Path $uv) {
        foreach ($pat in @('cpython-3.13*', 'cpython-3.11*', 'cpython-3.12*')) {
            $d = Get-ChildItem -Path $uv -Directory -Filter $pat -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($d) { $p = Join-Path $d.FullName 'python.exe'; if (Test-Path $p) { return $p } }
        }
    }
    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Read-Heartbeat {
    $hb = Join-Path $dir 'heartbeat.txt'
    if (-not (Test-Path $hb)) { return $null }
    try { return (Get-Content -Raw -Path $hb) } catch { return $null }
}

$target = Join-Path $dir 'bridge.py'
if (-not (Test-Path $target)) { $target = Join-Path $dir 'peacock_bridge.py' }

if ($restart) {
    Say 'restart phase: waiting for the queue command to finish'
    Start-Sleep -Seconds 6
    $killed = 0
    foreach ($p in (Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction SilentlyContinue)) {
        $cl = [string]$p.CommandLine
        if ($cl -match 'bridge\.py') {
            try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop; $killed++ } catch { }
        }
    }
    Say ("stopped {0} bridge process(es)" -f $killed)
    Start-Sleep -Seconds 12
    $hb = Read-Heartbeat
    Say ('heartbeat after stop: ' + $hb)
    if ($hb -and $hb -match '1\.3\.') { Say 'RESULT ok: 1.3 answered on its own'; exit 0 }
    $bat = Join-Path $dir 'start.bat'
    if (Test-Path $bat) {
        Say 'start.bat was not looping, starting it detached'
        Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', $bat -WindowStyle Hidden
        Start-Sleep -Seconds 20
        $hb = Read-Heartbeat
        Say ('heartbeat after start.bat: ' + $hb)
        if ($hb -and $hb -match '1\.3\.') { Say 'RESULT ok: 1.3 answered after start.bat'; exit 0 }
    }
    Say 'RESULT failed: bridge did not come back as 1.3 - restoring the backup'
    $bak = $target + '.bak-pre-bootstrap'
    if (Test-Path $bak) {
        Copy-Item -Path $bak -Destination $target -Force
        Say 'backup restored over the new file'
        if (Test-Path $bat) {
            Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', $bat -WindowStyle Hidden
            Start-Sleep -Seconds 20
            Say ('heartbeat after restore: ' + (Read-Heartbeat))
        }
    }
    exit 9
}

Say '=== bootstrap 1.3 start (payload from issue) ==='
Say ('old heartbeat: ' + (Read-Heartbeat))

if (-not (Test-Path $target)) { Say "FAIL no bridge file in $dir"; exit 1 }
Say ('target: ' + $target)

$py = Get-Py
if (-not $py) { Say 'FAIL no python found, nothing changed'; exit 2 }
Say ('python: ' + $py)

$tok = Get-Token
if (-not $tok) { Say 'FAIL no token from config.json'; exit 3 }
Say ('token ready, length ' + $tok.Length)

$hdr = @{ Authorization = 'Bearer ' + $tok; Accept = 'application/vnd.github+json'; 'User-Agent' = 'bootstrap-1.3' }
$base = "https://api.github.com/repos/otc5552/laptop-bridge/issues/$issue"
try {
    $top = Invoke-RestMethod -Uri $base -Headers $hdr -TimeoutSec 60
    $parts = @([string]$top.body)
    $comments = Invoke-RestMethod -Uri "$base/comments?per_page=100" -Headers $hdr -TimeoutSec 60
    foreach ($c in ($comments | Sort-Object id)) { $parts += [string]$c.body }
    Say ('collected ' + $parts.Count + ' part(s) from issue ' + $issue)
} catch {
    Say ('FAIL could not read the payload issue: ' + $_.Exception.Message)
    exit 3
}
$b64 = (($parts -join '') -replace '\s', '')
$tmp = Join-Path $env:TEMP 'bridge-1.3.new'
try {
    $bytes = [Convert]::FromBase64String($b64)
    [System.IO.File]::WriteAllBytes($tmp, $bytes)
    Say ('assembled ' + $bytes.Length + ' bytes')
} catch {
    Say ('FAIL could not decode the payload: ' + $_.Exception.Message)
    exit 3
}
$got = (Get-FileHash -Algorithm SHA256 -Path $tmp).Hash.ToLower()
Say ('assembled sha256: ' + $got)
if ($got -ne $expect) { Say 'FAIL sha256 mismatch, nothing changed'; exit 4 }

& $py -c "import py_compile,sys; py_compile.compile(sys.argv[1], doraise=True)" $tmp
if ($LASTEXITCODE -ne 0) { Say 'FAIL compile check, nothing changed'; exit 5 }
Say 'compile check passed'

try {
    Copy-Item -Path $target -Destination ($target + '.bak-pre-bootstrap') -Force
    Move-Item -Path $tmp -Destination $target -Force
} catch {
    Say ('FAIL swap: ' + $_.Exception.Message)
    exit 6
}
$now = (Get-FileHash -Algorithm SHA256 -Path $target).Hash.ToLower()
Say ('file on disk now: ' + $now)
if ($now -ne $expect) {
    Say 'FAIL swapped file does not match, restoring backup'
    Copy-Item -Path ($target + '.bak-pre-bootstrap') -Destination $target -Force
    exit 7
}
Say ('swap done, backup at ' + $target + '.bak-pre-bootstrap')

$self = $MyInvocation.MyCommand.Path
Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $self, '-restart' -WindowStyle Hidden
Say 'restart helper launched, this command is done'
exit 0
