# The last chat lines in the backend audit log, with the file's own timestamp,
# so "when did the last real message happen" is answered from the record.
$ErrorActionPreference = 'Continue'
$f = 'C:\Users\SMarTech\PeacockBridge\bridge-audit.log'
$out = 'C:\Users\Public\read-audit-chats.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }
if (-not (Test-Path $f)) { Say 'no audit log'; exit 1 }
Say ('file last write: ' + (Get-Item $f).LastWriteTime)
$lines = Get-Content -Path $f
Say ('total lines: ' + $lines.Count)
$chats = $lines | Select-String -Pattern 'CHAT' -SimpleMatch
Say ('chat lines total: ' + $chats.Count)
$chats | Select-Object -Last 12 | ForEach-Object { Say ('  ' + $_.Line) }
Say '--- last 5 lines of any kind ---'
$lines | Select-Object -Last 5 | ForEach-Object { Say ('  ' + $_) }
