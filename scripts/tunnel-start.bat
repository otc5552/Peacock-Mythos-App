@echo off
setlocal
chcp 65001 >nul
title Peacock Tunnel
cd /d "%~dp0"

set "PY=C:\Users\SMarTech\AppData\Roaming\uv\python\cpython-3.13.17-windows-x86_64-none\python.exe"
set "TUN=C:\Users\SMarTech\LaptopBridge\tunnel_up.py"

if not exist "%PY%" (
  echo Python not found at %PY%
  pause
  exit /b 1
)
if not exist "%TUN%" (
  echo tunnel_up.py not found at %TUN%
  pause
  exit /b 1
)

rem The tunnel refuses to open a public URL unless the backend requires the
rem token for anything that is not this machine. This is that switch.
set PEACOCK_REQUIRE_TOKEN=1

echo.
echo Starting the Peacock tunnel. Leave this window open.
echo The window will show the public URL and the password once.
echo.
"%PY%" "%TUN%"

echo.
echo The tunnel stopped.
pause
