# Put the tunnel supervisor on autostart, hidden, with a log and a removal line.
#
# Same shape as the model shortcut: a launcher in the Startup folder, and the
# supervisor itself keeps cloudflared alive, checks that the public URL really
# serves, and publishes the address. ASCII only.
$ErrorActionPreference = 'Continue'
$cmdPath = 'C:\Users\Public\peacock-tunnel.cmd'
$vbsPath = 'C:\Users\Public\peacock-tunnel.vbs'
$sup = 'C:\Users\Public\tunnel-supervisor.ps1'
$log = 'C:\Users\Public\tunnel-autostart.log'

$cmdBody = @'
@echo off
:loop
powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File C:\Users\Public\tunnel-supervisor.ps1 >> C:\Users\Public\tunnel-autostart.log 2>&1
timeout /t 60 /nobreak >nul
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

if (Test-Path $sup) {
    Start-Process -FilePath 'powershell' -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', $sup -WindowStyle Hidden
    Write-Output 'supervisor started now'
}

Write-Output ('launcher: ' + $cmdPath)
Write-Output ('startup entry: ' + $target)
Write-Output 'remove with: Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\peacock-tunnel.vbs"'
