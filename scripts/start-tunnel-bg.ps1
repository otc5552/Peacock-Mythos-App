# Start the public tunnel as a background process and write its URL where it
# can be read. Nothing here needs a window kept open.
#
# The token still gates everything: this only opens the door that the backend
# already locks. ASCII only.
$ErrorActionPreference = 'Continue'
$out = 'C:\Users\Public\tunnel-url.txt'
$log = 'C:\Users\Public\cloudflared.log'
$candidates = @(
    'C:\Users\SMarTech\OneDrive\Desktop\cloudflared.exe',
    'C:\Users\SMarTech\cloudflared.exe',
    'C:\Users\SMarTech\cloudflared'
)
$cf = $null
foreach ($c in $candidates) { if (Test-Path $c) { $cf = $c; break } }
if (-not $cf) { Write-Output 'cloudflared not found'; exit 2 }

$running = Get-Process cloudflared -ErrorAction SilentlyContinue
if ($running) {
    Write-Output ('cloudflared already running, pid ' + ($running | Select-Object -First 1).Id)
    if (Test-Path $out) { Write-Output ('url file: ' + (Get-Content $out -Raw).Trim()) }
    exit 0
}

Remove-Item $log -ErrorAction SilentlyContinue
Start-Process -FilePath $cf `
    -ArgumentList 'tunnel', '--url', 'http://127.0.0.1:8080', '--no-autoupdate' `
    -RedirectStandardError $log -RedirectStandardOutput ($log + '.out') `
    -WindowStyle Hidden
Write-Output ('started ' + $cf)

$url = $null
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Seconds 2
    if (Test-Path $log) {
        $m = Select-String -Path $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches
        if ($m -and $m.Matches.Count -gt 0) { $url = $m.Matches[0].Value; break }
    }
}
if (-not $url) { Write-Output 'no url appeared'; exit 3 }
Set-Content -Path $out -Value $url -Encoding ASCII
Write-Output ('url: ' + $url)
