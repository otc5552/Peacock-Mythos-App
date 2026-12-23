# Install the tool runtime as a Windows service (Peacock Mythos).
#
#   .\install-toolrt-service.ps1                     install as a service (starts before login)
#   .\install-toolrt-service.ps1 -Mode fallback      run it at logon instead, in your session
#   .\install-toolrt-service.ps1 -Mode uninstall     remove it
#
# The service is the recommended path: it starts with Windows before anyone signs in, and
# NSSM restarts it if it dies. The fallback exists for a laptop whose GPU is not reachable
# from session 0: the same supervisor, started at logon, inside your own session.
#
# Needs NSSM (nssm.cc) on PATH or beside this script, and the runtime installed
# (`pip install -e .` from the repository root).

[CmdletBinding()]
param(
    [ValidateSet("install", "fallback", "uninstall")]
    [string]$Mode = "install",
    [string]$Python = "python",
    [string]$Config = "",
    [string]$ServiceName = "MythosPeacock45"
)

$ErrorActionPreference = "Stop"
$nssm = (Get-Command nssm -ErrorAction SilentlyContinue).Source
if (-not $nssm -and (Test-Path (Join-Path $PSScriptRoot "nssm.exe"))) {
    $nssm = Join-Path $PSScriptRoot "nssm.exe"
}

if ($Config) { $env:PEACOCK_MYTHOS_TOOLRT_CONFIG = $Config }
$logDir = Join-Path $env:ProgramData "Mythos\logs"

function Stop-Existing {
    if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
        & $nssm stop $ServiceName | Out-Null
        & $nssm remove $ServiceName confirm | Out-Null
        Write-Host "removed the existing service $ServiceName"
    }
    schtasks /Query /TN $ServiceName *> $null
    if ($LASTEXITCODE -eq 0) {
        schtasks /Delete /TN $ServiceName /F | Out-Null
        Write-Host "removed the existing logon task $ServiceName"
    }
}

switch ($Mode) {
    "uninstall" {
        Stop-Existing
        Write-Host "done"
    }
    "fallback" {
        Stop-Existing
        # The same supervisor, in your session, where the GPU always is.
        $action = "`"$Python`" -m peacock_mythos.toolrt serve"
        schtasks /Create /TN $ServiceName /SC ONLOGON /RL HIGHEST /TR $action /F | Out-Null
        Write-Host "installed the logon task $ServiceName (runs when you sign in)"
        Write-Host "start it now with: schtasks /Run /TN $ServiceName"
    }
    "install" {
        if (-not $nssm) { throw "nssm.exe was not found. Put it on PATH or beside this script." }
        Stop-Existing
        & $nssm install $ServiceName $Python "-m" "peacock_mythos.toolrt" "serve"
        & $nssm set $ServiceName Start SERVICE_AUTO_START
        & $nssm set $ServiceName AppExit Default Restart
        & $nssm set $ServiceName AppRestartDelay 3000
        & $nssm set $ServiceName AppStdout (Join-Path $logDir "service.log")
        & $nssm set $ServiceName AppStderr (Join-Path $logDir "service.log")
        if ($Config) { & $nssm set $ServiceName AppEnvironmentExtra "PEACOCK_MYTHOS_TOOLRT_CONFIG=$Config" }
        & $nssm start $ServiceName
        Write-Host "installed the service $ServiceName: it starts with Windows, before login"
        Write-Host "logs: $logDir"
        Write-Host "if the model cannot see the GPU, run this script with -Mode fallback"
    }
}
