# Create a project through the running backend and show the spec it wrote, to
# prove the deployed build fills the spec from the plan. ASCII only.
$ErrorActionPreference = 'Continue'
$out = 'C:\Users\Public\check-spec-live.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }
$tok = (Get-Content -Raw -Path 'C:\Users\SMarTech\.peacock-mythos\bridge-token').Trim()
$hdr = @{ Authorization = 'Bearer ' + $tok; 'Content-Type' = 'application/json' }

$body = @{ goal = 'A tiny app that records daily expenses and shows the total for the month'; title = 'expenses' } | ConvertTo-Json -Compress
$sw = [Diagnostics.Stopwatch]::StartNew()
try {
    $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/project/create' -Method Post -Headers $hdr -Body $body -TimeoutSec 420
    $sw.Stop()
    $id = $r.project.id
    Say ('created ' + $id + ' in ' + $sw.ElapsedMilliseconds + ' ms, slices=' + $r.project.slices.Count + ' source=' + $r.project.plan_source)
} catch {
    $sw.Stop(); Say ('create FAILED after ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message); exit 1
}
$spec = 'C:\Users\SMarTech\PeacockBridge\projects\' + $id + '\spec.md'
if (Test-Path $spec) {
    Say ('spec.md bytes=' + (Get-Item $spec).Length)
    Get-Content -Path $spec -TotalCount 30 | ForEach-Object { Say ('| ' + $_) }
} else {
    Say ('no spec.md at ' + $spec)
}
Say '=== done ==='
