param([switch]$restart)

# One-time bootstrap. The machine runs bridge 1.2.0, which has no updater at
# all (the updater arrived in 1.3.0), so nothing on that side can ever pull a
# newer build. This puts 1.3.x in place once, by hand, safely:
#   download by commit sha -> sha256 check -> compile check -> backup -> swap
#   -> restart in a detached helper -> read the version the running process
#   wrote to heartbeat.txt.
# Nothing is deleted. On any failure before the swap the machine is untouched.

$ErrorActionPreference = 'Continue'
$dir    = 'C:\Users\SMarTech\LaptopBridge'
$log    = 'C:\Users\Public\bootstrap-1.3.log'
$sha    = '8d2e09b3ac2db2d2d5fc3929f7d0f6a0e16fa87d'
$expect = 'e1638a2ef130aa2c39152a5561643b9bab71238c60833a1e9ffc661f897eeaa8'
# The laptop-bridge repo is private, so the download goes through the API with
# the token the bridge already keeps in its own config.json.
$url    = "https://api.github.com/repos/otc5552/laptop-bridge/contents/bridge.py?ref=$sha"

function Say($m) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m
    Add-Content -Path $log -Value $line -Encoding UTF8
}

function Get-Py {
    $uv = Join-Path $env:USERPROFILE 'AppData\Roaming\uv\python'
    if (Test-Path $uv) {
        foreach ($pat in @('cpython-3.13*', 'cpython-3.11*', 'cpython-3.12*')) {
            $d = Get-ChildItem -Path $uv -Directory -Filter $pat -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($d) {
                $p = Join-Path $d.FullName 'python.exe'
                if (Test-Path $p) { return $p }
            }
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

if ($restart) {
    # Detached helper. The queue command that started us is a child of the old
    # bridge, so we wait for it to finish and close its issue before we touch
    # the process.
    Say 'restart phase: waiting for the queue command to finish'
    Start-Sleep -Seconds 6
    $killed = 0
    $procs = Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction SilentlyContinue
    foreach ($p in $procs) {
        $cl = [string]$p.CommandLine
        if ($cl -match 'peacock_bridge\.py' -or $cl -match 'bridge\.py') {
            try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop; $killed++ } catch { }
        }
    }
    Say ("stopped {0} bridge process(es)" -f $killed)
    Start-Sleep -Seconds 12
    $hb = Read-Heartbeat
    Say ('heartbeat after stop: ' + $hb)
    if ($hb -and $hb -match '1\.3\.') { Say 'RESULT ok: 1.3 answered on its own'; exit 0 }
    # start.bat was not looping, so start it ourselves, hidden.
    $bat = Join-Path $dir 'start.bat'
    if (Test-Path $bat) {
        Say 'start.bat was not looping, starting it detached'
        Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', $bat -WindowStyle Hidden
        Start-Sleep -Seconds 20
        $hb = Read-Heartbeat
        Say ('heartbeat after start.bat: ' + $hb)
        if ($hb -and $hb -match '1\.3\.') { Say 'RESULT ok: 1.3 answered after start.bat'; exit 0 }
    }
    Say 'RESULT failed: bridge did not come back as 1.3 - restoring the backup and starting it'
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

Say '=== bootstrap 1.3 start ==='
Say ('old heartbeat: ' + (Read-Heartbeat))

$target = Join-Path $dir 'peacock_bridge.py'
if (-not (Test-Path $target)) { $target = Join-Path $dir 'bridge.py' }
if (-not (Test-Path $target)) { Say "FAIL no bridge file in $dir"; exit 1 }
Say ('target: ' + $target)

$py = Get-Py
if (-not $py) { Say 'FAIL no python found, nothing changed'; exit 2 }
Say ('python: ' + $py)

$tmp = Join-Path $env:TEMP 'bridge-1.3.new'
$cfgPath = Join-Path $dir 'config.json'
if (-not (Test-Path $cfgPath)) { Say 'FAIL no config.json, cannot authenticate the download'; exit 3 }
try {
    $cfg = Get-Content -Raw -Path $cfgPath | ConvertFrom-Json
} catch {
    Say 'FAIL config.json does not parse'
    exit 3
}
# 1.2.0 keeps the token DPAPI-encrypted as token_dpapi (bound to this Windows
# user); 1.3.x decrypts it the same way at load. We need it in the clear only
# for this one authenticated download, and it never leaves the process.
$tok = [string]$cfg.token
if (-not $tok) {
    $enc = [string]$cfg.token_dpapi
    if (-not $enc) { Say 'FAIL config.json has neither token nor token_dpapi'; exit 3 }
    try {
        Add-Type -AssemblyName System.Security
        $blob = [Convert]::FromBase64String($enc)
        $plain = [System.Security.Cryptography.ProtectedData]::Unprotect($blob, $null, [System.Security.Cryptography.DataProtectionScope]::CurrentUser)
        $tok = [System.Text.Encoding]::UTF8.GetString($plain)
    } catch {
        Say ('FAIL could not decrypt token_dpapi: ' + $_.Exception.Message)
        exit 3
    }
}
if (-not $tok) { Say 'FAIL empty token after decrypt'; exit 3 }
Say ('token ready, length ' + $tok.Length)
$raw = "https://raw.githubusercontent.com/otc5552/laptop-bridge/$sha/bridge.py"
$got = $false
foreach ($attempt in @(
    @{ name = 'raw+token'; uri = $raw; hdr = @{ Authorization = 'token ' + $tok } },
    @{ name = 'api+raw';   uri = $url; hdr = @{ Authorization = 'Bearer ' + $tok; Accept = 'application/vnd.github.raw' } },
    @{ name = 'api+json';  uri = $url; hdr = @{ Authorization = 'Bearer ' + $tok; Accept = 'application/vnd.github+json' } }
)) {
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $attempt.uri -Headers $attempt.hdr -OutFile $tmp -TimeoutSec 90
        Say ('download ok via ' + $attempt.name + ', ' + (Get-Item $tmp).Length + ' bytes')
        $got = $true
        break
    } catch {
        Say ('download failed via ' + $attempt.name + ': ' + $_.Exception.Message)
    }
}
if (-not $got) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri 'https://api.github.com/repos/otc5552/laptop-bridge' -Headers @{ Authorization = 'Bearer ' + $tok } -TimeoutSec 30
        Say ('repo metadata ok, status ' + $r.StatusCode)
    } catch {
        Say ('repo metadata also failed: ' + $_.Exception.Message)
    }
    exit 3
}
$head = Get-Content -Raw -Path $tmp
if ($head -match '^\s*\{' -and $head -match '"content"') {
    try {
        $obj = $head | ConvertFrom-Json
        $bytes = [Convert]::FromBase64String(($obj.content -replace '\s', ''))
        [System.IO.File]::WriteAllBytes($tmp, $bytes)
        Say 'decoded base64 from the api+json answer'
    } catch {
        Say ('FAIL could not decode api+json answer: ' + $_.Exception.Message)
        exit 3
    }
}
$got = (Get-FileHash -Algorithm SHA256 -Path $tmp).Hash.ToLower()
Say ('downloaded sha256: ' + $got)
if ($got -ne $expect) { Say 'FAIL sha256 mismatch, nothing changed'; Remove-Item $tmp -Force -ErrorAction SilentlyContinue; exit 4 }

& $py -c "import py_compile,sys; py_compile.compile(sys.argv[1], doraise=True)" $tmp
if ($LASTEXITCODE -ne 0) { Say 'FAIL compile check, nothing changed'; Remove-Item $tmp -Force -ErrorAction SilentlyContinue; exit 5 }
Say 'compile check passed'

try {
    Copy-Item -Path $target -Destination ($target + '.bak-pre-bootstrap') -Force
    Move-Item -Path $tmp -Destination $target -Force
} catch {
    Say ('FAIL swap: ' + $_.Exception.Message + ' - backup is at ' + $target + '.bak-pre-bootstrap')
    exit 6
}
$now = (Get-FileHash -Algorithm SHA256 -Path $target).Hash.ToLower()
Say ('file on disk now: ' + $now)
if ($now -ne $expect) { Say 'FAIL swapped file does not match, restoring backup'; Copy-Item -Path ($target + '.bak-pre-bootstrap') -Destination $target -Force; exit 7 }
Say 'swap done, backup at ' + $target + '.bak-pre-bootstrap'

$self = $MyInvocation.MyCommand.Path
Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $self, '-restart' -WindowStyle Hidden
Say 'restart helper launched, this command is done'
exit 0
