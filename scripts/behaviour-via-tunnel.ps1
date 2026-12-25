# Run the behaviour table in batches THROUGH the tunnel.
#
# Every batch is a real command over the public URL: it leaves this laptop,
# crosses Cloudflare and comes back through the tunnel, so the channel is doing
# the work rather than being tested. The token is read from the machine's file
# and masked in everything written.
#
# ASCII only: PowerShell 5.1 reads a .ps1 without a BOM as ANSI.
$ErrorActionPreference = 'Continue'
$host_ = 'freebsd-gods-riverside-submission.trycloudflare.com'
$out = 'C:\Users\Public\behaviour-tunnel.txt'
$py = 'C:\Users\SMarTech\AppData\Roaming\uv\python\cpython-3.13.17-windows-x86_64-none\python.exe'
$script = 'C:\Users\Public\model_behavior.py'
$tok = (Get-Content "$env:USERPROFILE\.peacock-mythos\bridge-token" -Raw).Trim()

function Log($m) {
    $line = (Get-Date -Format 'HH:mm:ss') + ' ' + $m
    Add-Content -Path $out -Value $line -Encoding UTF8
    Write-Output $line
}

Set-Content -Path $out -Value ('behaviour through the tunnel, token chars ' + $tok.Length) -Encoding UTF8
$batches = @('file,open_url', 'program,shell', 'web_read,reminder', 'github_read,github_branch')
foreach ($b in $batches) {
    # No quotes: the paths have no spaces, and the backend wraps this in
    # powershell -Command, where a quoted path parses as a bare string.
    $cmd = $py + ' ' + $script + ' --only ' + $b
    $url = 'https://' + $host_ + '/run?token=' + $tok + '&cmd=' + [uri]::EscapeDataString($cmd) + '&timeout=300'
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 330
        $sw.Stop()
        $body = $r.Content | ConvertFrom-Json
        Log ('batch ' + $b + ' HTTP ' + $r.StatusCode + ' in ' + $sw.ElapsedMilliseconds + ' ms exit=' + $body.exit_code)
        foreach ($line in ([string]$body.stdout -split "`n")) {
            if ($line.Trim()) { Log ('  ' + $line.Trim()) }
        }
        if ($body.stderr) { Log ('  stderr: ' + ([string]$body.stderr).Trim()) }
    } catch {
        $sw.Stop()
        Log ('batch ' + $b + ' FAILED after ' + $sw.ElapsedMilliseconds + ' ms: ' + $_.Exception.Message)
    }
}
Log 'done'
