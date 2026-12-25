# After a reboot, check the whole stack without touching anything: the bridge
# version from its own heartbeat, the model from /health and one real chat, the
# tunnel address the supervisor published, and one command through the tunnel
# with the time it took. ASCII only.
$ErrorActionPreference = 'Continue'
$dir = 'C:\Users\SMarTech\LaptopBridge'
$out = 'C:\Users\Public\reboot-check.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }
function Get-Tok {
    $cfg = Get-Content -Raw -Path 'C:\Users\SMarTech\.peacock-mythos\bridge-token' -ErrorAction SilentlyContinue
    if ($cfg) { return $cfg.Trim() }
    return $null
}

Say '=== reboot check ==='
$hb = Join-Path $dir 'heartbeat.txt'
if (Test-Path $hb) { Say ('heartbeat: ' + ((Get-Content -Raw -Path $hb).Trim())) } else { Say 'no heartbeat file' }

$urlFile = 'C:\Users\Public\tunnel-url.txt'
$base = $null
if (Test-Path $urlFile) { $base = (Get-Content -Raw -Path $urlFile).Trim(); Say ('tunnel url file: ' + $base) } else { Say 'no tunnel url file' }

$sw = [Diagnostics.Stopwatch]::StartNew()
try {
    $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/health' -TimeoutSec 20
    $sw.Stop()
    Say ('health local: ' + $sw.ElapsedMilliseconds + ' ms gemma_loaded=' + $h.gemma_loaded + ' mythos=' + $h.mythos)
} catch {
    $sw.Stop(); Say ('health FAILED after ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message)
}

$tok = Get-Tok
if (-not $tok) { Say 'no backend token; skipping the calls that need it'; Say '=== done ==='; exit 0 }

# The cold-start number: the first real chat since the reboot.
$body = @{ message = 'say ok in one word' } | ConvertTo-Json -Compress
$sw = [Diagnostics.Stopwatch]::StartNew()
try {
    $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/agent/chat' -Method Post -Headers @{ Authorization = 'Bearer ' + $tok } -ContentType 'application/json' -Body $body -TimeoutSec 400
    $sw.Stop(); Say ('first chat after reboot: ' + $sw.ElapsedMilliseconds + ' ms -> ' + $r.reply)
} catch {
    $sw.Stop(); Say ('first chat FAILED after ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message)
}

if ($base) {
    $u = $base + '/run?cmd=' + [uri]::EscapeDataString('echo reboot-ok')
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        $r = Invoke-WebRequest -Uri $u -Headers @{ Authorization = 'Bearer ' + $tok } -UseBasicParsing -TimeoutSec 60
        $sw.Stop(); Say ('run through tunnel: ' + $r.StatusCode + ' in ' + $sw.ElapsedMilliseconds + ' ms -> ' + $r.Content)
    } catch {
        $sw.Stop(); Say ('run through tunnel FAILED after ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message)
    }
}
Say '=== done ==='
