# Turn on the stable public address for the backend, and say exactly what is
# missing if it cannot be turned on.
#
# Tailscale Funnel gives one https address that never changes:
#   https://<machine>.<tailnet>.ts.net/
# It needs two things enabled in the tailnet once (HTTPS certificates and the
# funnel node attribute); this script reports which one is missing instead of
# waiting for input forever, which is what froze the queue on Dec 25.
#
# ASCII only: PowerShell 5.1 reads a .ps1 without a BOM as ANSI.
$ErrorActionPreference = 'Continue'
$ts = 'C:\Program Files\Tailscale\tailscale.exe'

function Run($args, $seconds) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $ts
    $psi.Arguments = $args
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.RedirectStandardInput = $true
    $psi.UseShellExecute = $false
    $p = [System.Diagnostics.Process]::Start($psi)
    $p.StandardInput.Close()
    if (-not $p.WaitForExit($seconds * 1000)) {
        try { $p.Kill() } catch { }
        return @{ code = -1; out = 'TIMEOUT after ' + $seconds + 's'; err = '' }
    }
    return @{ code = $p.ExitCode; out = $p.StandardOutput.ReadToEnd(); err = $p.StandardError.ReadToEnd() }
}

$status = Run 'status --json' 20
$dns = ''
if ($status.out -match '"DNSName":\s*"([^"]+)"') { $dns = $matches[1].TrimEnd('.') }
Write-Output ('machine dns name: ' + $dns)

$before = Run 'funnel status' 20
Write-Output ('funnel before: ' + ($before.out + $before.err).Trim())

$on = Run 'funnel --bg 8080' 45
Write-Output ('funnel --bg 8080 exit=' + $on.code)
Write-Output ('out: ' + ($on.out + $on.err).Trim())

$after = Run 'funnel status' 20
Write-Output ('funnel after: ' + ($after.out + $after.err).Trim())

if ($dns) {
    $url = 'https://' + $dns + '/health'
    Write-Output ('checking ' + $url)
    try {
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 25
        Write-Output ('public health: HTTP ' + $r.StatusCode + ' ' + $r.Content.Substring(0, [Math]::Min(120, $r.Content.Length)))
    } catch {
        Write-Output ('public health failed: ' + $_.Exception.Message)
    }
}
