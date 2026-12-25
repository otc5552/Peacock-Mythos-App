# Prove the async /run path through the public tunnel: start a job, then fetch
# its result by id. The token is read from the backend token file and never
# printed. ASCII only.
$ErrorActionPreference = 'Continue'
$out = 'C:\Users\Public\check-async-run.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }
$tok = (Get-Content -Raw -Path 'C:\Users\SMarTech\.peacock-mythos\bridge-token').Trim()
$base = (Get-Content -Raw -Path 'C:\Users\Public\tunnel-url.txt').Trim()
$hdr = @{ Authorization = 'Bearer ' + $tok }

$cmd = 'echo async-ok'
$start = $base + '/run?async=1&cmd=' + [uri]::EscapeDataString($cmd)
$sw = [Diagnostics.Stopwatch]::StartNew()
try {
    $r = Invoke-RestMethod -Uri $start -Headers $hdr -TimeoutSec 30
    $sw.Stop()
    Say ('start: ' + $sw.ElapsedMilliseconds + ' ms -> ' + ($r | ConvertTo-Json -Compress))
} catch {
    $sw.Stop(); Say ('start FAILED after ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message); exit 1
}
if (-not $r.job) { Say 'no job id in the answer: async mode is not on this build'; exit 2 }
Start-Sleep -Seconds 3
$poll = $base + '/run?id=' + [uri]::EscapeDataString($r.job)
$sw2 = [Diagnostics.Stopwatch]::StartNew()
try {
    $p = Invoke-RestMethod -Uri $poll -Headers $hdr -TimeoutSec 30
    $sw2.Stop()
    Say ('poll: ' + $sw2.ElapsedMilliseconds + ' ms -> ' + ($p | ConvertTo-Json -Compress))
} catch {
    $sw2.Stop(); Say ('poll FAILED after ' + $sw2.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message); exit 3
}
Say '=== done ==='
