# Load the model before anyone asks it a question.
#
# After a reboot the first real message costs 131 seconds, because that is when
# the 12B model is loaded into memory on a CPU. Nobody should pay that at the
# keyboard. This waits for the backend to be up, sends one tiny request so the
# load happens in the background, and logs how long it took.
# ASCII only.
$ErrorActionPreference = 'Continue'
$log = 'C:\Users\Public\warm-model.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $log -Value $l -Encoding UTF8; Write-Output $l }

Say '=== warm-up start ==='
$tok = $null
$tokFile = 'C:\Users\SMarTech\.peacock-mythos\bridge-token'
if (Test-Path $tokFile) { $tok = (Get-Content -Raw -Path $tokFile).Trim() }
if (-not $tok) { Say 'no backend token; nothing to warm'; exit 1 }

# The backend and the model server come up on their own schedule after a boot.
$up = $false
for ($i = 1; $i -le 40; $i++) {
    try {
        $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/health' -TimeoutSec 5
        if ($h.ok -eq $true) { $up = $true; Say ('backend up after ' + ($i * 5) + 's (gemma_loaded=' + $h.gemma_loaded + ')'); break }
    } catch { }
    Start-Sleep -Seconds 5
}
if (-not $up) { Say 'backend did not come up in 200s; giving up, the first message will pay the load'; exit 2 }

$body = @{ message = 'hi' } | ConvertTo-Json -Compress
for ($try = 1; $try -le 3; $try++) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/agent/chat' -Method Post -Headers @{ Authorization = 'Bearer ' + $tok } -ContentType 'application/json' -Body $body -TimeoutSec 400
        $sw.Stop()
        Say ('warm-up try ' + $try + ': ' + $sw.ElapsedMilliseconds + ' ms -> ' + $r.reply)
        Say '=== warm-up done ==='
        exit 0
    } catch {
        $sw.Stop()
        Say ('warm-up try ' + $try + ' failed after ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message)
        Start-Sleep -Seconds 10
    }
}
Say '=== warm-up gave up ==='
exit 3
