# Publish the current tunnel address where the phone can read it without a
# GitHub account: an issue in the public repo. Issues in a public repo are
# readable with a plain GET and no token, which is exactly what the app needs,
# and the bridge's token can write issues even though it cannot write contents.
# ASCII only.
$ErrorActionPreference = 'Continue'
$dir = 'C:\Users\SMarTech\LaptopBridge'
$out = 'C:\Users\Public\publish-url-issue.log'
$owner = 'otc5552'
$repo = 'Peacock-Mythos-App'
$title = 'machine-state: tunnel-url (written by the tunnel supervisor, do not edit)'

function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }

$cfg = Get-Content -Raw -Path (Join-Path $dir 'config.json') | ConvertFrom-Json
$tok = [string]$cfg.token
if (-not $tok) {
    Add-Type -AssemblyName System.Security
    $blob = [Convert]::FromBase64String([string]$cfg.token_dpapi)
    $tok = [System.Text.Encoding]::UTF8.GetString([System.Security.Cryptography.ProtectedData]::Unprotect($blob, $null, [System.Security.Cryptography.DataProtectionScope]::CurrentUser))
}
$hdr = @{ Authorization = 'Bearer ' + $tok; 'User-Agent' = 'peacock-tunnel'; Accept = 'application/vnd.github+json' }
$url = (Get-Content -Raw -Path 'C:\Users\Public\tunnel-url.txt').Trim()
Say ('url: ' + $url)

$listApi = "https://api.github.com/repos/$owner/$repo/issues?state=open&per_page=100"
try {
    $issues = Invoke-RestMethod -Uri $listApi -Headers $hdr -TimeoutSec 30
} catch {
    Say ('FAIL list issues: ' + $_.Exception.Message)
    exit 1
}
$mine = $issues | Where-Object { $_.title -eq $title } | Select-Object -First 1
$body = @{ body = $url } | ConvertTo-Json -Compress
try {
    if ($mine) {
        $r = Invoke-RestMethod -Uri ("https://api.github.com/repos/$owner/$repo/issues/" + $mine.number) -Method Patch -Headers $hdr -Body $body -ContentType 'application/json' -TimeoutSec 30
        Say ('updated issue #' + $r.number)
    } else {
        $full = @{ title = $title; body = $url } | ConvertTo-Json -Compress
        $r = Invoke-RestMethod -Uri "https://api.github.com/repos/$owner/$repo/issues" -Method Post -Headers $hdr -Body $full -ContentType 'application/json' -TimeoutSec 30
        Say ('created issue #' + $r.number)
    }
    Say ('issue url: ' + $r.html_url)
} catch {
    Say ('FAIL write issue: ' + $_.Exception.Message)
    exit 2
}
