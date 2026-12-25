# Put the tunnel on autostart, hidden, with a log and a one-line removal.
#
# Same shape as the model shortcut: a launcher in the Startup folder, a loop
# that restarts the tunnel if it dies, and a log. ASCII only.
$ErrorActionPreference = 'Continue'
$cmdPath = 'C:\Users\Public\peacock-tunnel.cmd'
$vbsPath = 'C:\Users\Public\peacock-tunnel.vbs'
$log = 'C:\Users\Public\tunnel-autostart.log'

$cmdBody = @'
@echo off
:loop
powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File C:\Users\Public\start-tunnel-bg.ps1 >> C:\Users\Public\tunnel-autostart.log 2>&1
timeout /t 120 /nobreak >nul
goto loop
'@
Set-Content -Path $cmdPath -Value $cmdBody -Encoding ASCII

$vbsBody = @"
Set s = CreateObject("WScript.Shell")
s.Run "cmd /c ""$cmdPath""", 0, False
"@
Set-Content -Path $vbsPath -Value $vbsBody -Encoding ASCII

$startup = [Environment]::GetFolderPath('Startup')
$target = Join-Path $startup 'peacock-tunnel.vbs'
Copy-Item -Path $vbsPath -Destination $target -Force
Add-Content -Path $log -Value ((Get-Date -Format s) + ' autostart installed at ' + $target) -Encoding UTF8

Write-Output ('launcher: ' + $cmdPath)
Write-Output ('startup entry: ' + $target)
Write-Output 'remove with: Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\peacock-tunnel.vbs"'
