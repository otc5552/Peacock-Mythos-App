@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
title Peacock Tunnel
cd /d "%~dp0"

set "TOKFILE=%~dp0token.txt"
set "CF=%~dp0cloudflared.exe"
set "OUT=%TEMP%\peacock-tunnel-url.txt"

set "TOK="
if exist "%TOKFILE%" set /p TOK=<"%TOKFILE%"
if not "%TOK%"=="" goto HAVETOK
:ASKTOKEN
echo.
echo No password saved yet. Type the password you want for the tunnel URL.
echo It is saved in token.txt next to this file, and never sent anywhere.
set "T1="
set /p T1=Password: 
if "%T1%"=="" goto ASKTOKEN
> "%TOKFILE%" echo !T1!
set "TOK=!T1!"
echo Saved.
:HAVETOK

if not exist "%CF%" (
  echo First run: downloading cloudflared, about 50 MB...
  curl.exe -L -s -o "%CF%" https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
)
if not exist "%CF%" goto NOCF

mkdir "%USERPROFILE%\.peacock-mythos" 2>nul
> "%USERPROFILE%\.peacock-mythos\bridge-token" echo %TOK%

echo.
echo Starting the tunnel to http://127.0.0.1:8080 ...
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
echo    Password: the contents of token.txt in this folder.
echo    Open the URL from anywhere and type it when asked.
echo.
echo    Close this window to stop the tunnel.
echo ==========================================================
title !URL!
pause
exit /b 0

:NOTOKEN
echo.
echo token.txt is missing or empty.
echo Put your password in token.txt next to this file, one line, then run again.
echo.
pause
exit /b 1

:NOCF
echo.
echo cloudflared could not be downloaded. Check the connection and run again.
echo.
pause
exit /b 1

:NOURL
echo.
echo No public URL appeared after 80 seconds. Last lines:
powershell -NoProfile -Command "Get-Content '%OUT%' -Tail 12"
echo.
pause
exit /b 1
