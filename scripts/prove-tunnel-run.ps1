# Prove one command through the public tunnel, from this machine to Cloudflare
# and back to the backend. The token is read from the bridge config (DPAPI) and
# is never printed.
$ErrorActionPreference = 'Continue'
$dir = 'C:\Users\SMarTech\LaptopBridge'
$out = 'C:\Users\Public\prove-tunnel-run.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }
# The backend gates on its own token file, not on the bridge's GitHub token.
$tok = $null
foreach ($cand in @('C:\Users\SMarTech\.peacock-mythos\bridge-token', 'C:\Users\Public\bridge-token')) {
    if (Test-Path $cand) { $tok = (Get-Content -Raw -Path $cand).Trim(); Say ('token from ' + $cand + ', length ' + $tok.Length); break }
}
if (-not $tok) {
    $cfg = Get-Content -Raw -Path (Join-Path $dir 'config.json') | ConvertFrom-Json
    $tok = [string]$cfg.token
    if (-not $tok) {
        Add-Type -AssemblyName System.Security
        $blob = [Convert]::FromBase64String([string]$cfg.token_dpapi)
        $tok = [System.Text.Encoding]::UTF8.GetString([System.Security.Cryptography.ProtectedData]::Unprotect($blob, $null, [System.Security.Cryptography.DataProtectionScope]::CurrentUser))
    }
}
$url = (Get-Content -Raw -Path 'C:\Users\Public\tunnel-url.txt').Trim() + '/run'
Say ('target: ' + $url)
$body = @{ cmd = 'echo tunnel-ok'; timeout = 30 } | ConvertTo-Json -Compress
$sw = [Diagnostics.Stopwatch]::StartNew()
try {
    $r = Invoke-WebRequest -Uri $url -Method Post -Headers @{ Authorization = 'Bearer ' + $tok } -ContentType 'application/json' -Body $body -UseBasicParsing -TimeoutSec 60
    $sw.Stop()
    Say ('status ' + $r.StatusCode + ' in ' + $sw.ElapsedMilliseconds + ' ms')
    Say ('answer: ' + $r.Content)
} catch {
    $sw.Stop()
    Say ('FAILED after ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message)
}
