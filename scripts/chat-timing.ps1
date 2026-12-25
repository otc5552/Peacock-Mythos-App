# Time two real chats in a row through the public tunnel, so a slow first answer
# can be told apart from a slow every answer. ASCII only.
$ErrorActionPreference = 'Continue'
$out = 'C:\Users\Public\chat-timing.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }
$tok = (Get-Content -Raw -Path 'C:\Users\SMarTech\.peacock-mythos\bridge-token').Trim()
$base = (Get-Content -Raw -Path 'C:\Users\Public\tunnel-url.txt').Trim()
Say ('base: ' + $base)
for ($i = 1; $i -le 2; $i++) {
    $body = @{ message = 'قول تمام في كلمة واحدة' } | ConvertTo-Json -Compress
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        $r = Invoke-RestMethod -Uri ($base + '/agent/chat') -Method Post -Headers @{ Authorization = 'Bearer ' + $tok } -ContentType 'application/json' -Body $body -TimeoutSec 240
        $sw.Stop()
        Say ('chat ' + $i + ': ' + $sw.ElapsedMilliseconds + ' ms -> ' + $r.reply)
    } catch {
        $sw.Stop()
        Say ('chat ' + $i + ' FAILED after ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message)
    }
    Start-Sleep -Seconds 3
}
