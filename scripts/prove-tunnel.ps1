# Prove the tunnel from outside without ever printing the token.
#
# The request leaves this laptop, goes to Cloudflare's edge and comes back to
# the backend through the tunnel, so it is a real round trip over the internet,
# and the token is read from the machine's own file and never written out.
#
# ASCII only: PowerShell 5.1 reads a .ps1 without a BOM as ANSI.
$ErrorActionPreference = 'Continue'
$host_ = 'freebsd-gods-riverside-submission.trycloudflare.com'
$tok = (Get-Content "$env:USERPROFILE\.peacock-mythos\bridge-token" -Raw).Trim()
Write-Output ('token chars: ' + $tok.Length)

$stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
$cmd = 'echo tunnel-ok ' + $stamp
$url = 'https://' + $host_ + '/run?token=' + $tok + '&cmd=' + [uri]::EscapeDataString($cmd) + '&timeout=60'
$masked = $url.Replace($tok, '***')
Write-Output ('url shape: ' + $masked)

$sw = [System.Diagnostics.Stopwatch]::StartNew()
try {
    $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 90
    $sw.Stop()
    Write-Output ('HTTP ' + $r.StatusCode + ' in ' + $sw.ElapsedMilliseconds + ' ms')
    Write-Output ('body: ' + $r.Content)
} catch {
    $sw.Stop()
    $code = $_.Exception.Response.StatusCode.value__
    Write-Output ('FAILED HTTP ' + $code + ' in ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message)
}

# And the locked door: the same call with no token.
try {
    $r2 = Invoke-WebRequest -Uri ('https://' + $host_ + '/run?cmd=echo+hi') -UseBasicParsing -TimeoutSec 60
    Write-Output ('no token: HTTP ' + $r2.StatusCode + ' body=' + $r2.Content)
} catch {
    Write-Output ('no token: HTTP ' + $_.Exception.Response.StatusCode.value__ + ' body=' + $_.Exception.Message)
}
