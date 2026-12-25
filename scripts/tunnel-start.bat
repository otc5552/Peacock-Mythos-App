@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
title Peacock Tunnel
cd /d "%~dp0"

set "TOKFILE=%USERPROFILE%\.peacock-mythos\bridge-token"
set "CF=%~dp0cloudflared.exe"
set "OUT=%TEMP%\peacock-tunnel-url.txt"

rem The token the app and this tunnel share. Created once on this machine,
rem never sent anywhere, never written to a log.
if not exist "%TOKFILE%" (
  powershell -NoProfile -Command "$p='%TOKFILE%'; New-Item -ItemType Directory -Force (Split-Path $p) | Out-Null; -join ((48..57)+(65..90)+(97..122) | Get-Random -Count 43 | ForEach-Object {[char]$_}) | Set-Content -NoNewline $p"
)
set "TOK="
set /p TOK=<"%TOKFILE%"
if "%TOK%"=="" (
  echo Could not create the token file at %TOKFILE%
  pause
  exit /b 1
)

if not exist "%CF%" (
  echo First run: downloading cloudflared, about 50 MB...
  curl.exe -L -s -o "%CF%" https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
)
if not exist "%CF%" (
  echo cloudflared could not be downloaded. Check the connection and run again.
  pause
  exit /b 1
)

echo.
echo Starting the tunnel to the Peacock backend on 127.0.0.1:8080 ...
del "%OUT%" 2>nul
start "" /b "%CF%" tunnel --url http://127.0.0.1:8080 --no-autoupdate > "%OUT%" 2>&1

set /a N=0
:WAIT
timeout /t 2 /nobreak >nul
set /a N+=1
set "URL="
for /f "usebackq tokens=*" %%U in (`powershell -NoProfile -Command "(Select-String -Path '%OUT%' -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches).Matches[0].Value"`) do set "URL=%%U"
if defined URL goto SHOW
if %N% GEQ 40 goto NOURL
goto WAIT

:SHOW
cls
echo ==========================================================
echo.
echo    YOUR PUBLIC URL:
echo.
echo    !URL!
echo.
echo    YOUR PASSWORD (paste this into the app too):
echo.
echo    !TOK!
echo.
echo    Open the URL from anywhere, on any network.
echo    Close this window to stop the tunnel.
echo ==========================================================
title !URL!
pause
exit /b 0

:NOURL
echo.
echo No public URL appeared after 80 seconds. Last lines:
powershell -NoProfile -Command "Get-Content '%OUT%' -Tail 12"
echo.
pause
exit /b 1
