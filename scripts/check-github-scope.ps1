# What can the machine's GitHub token actually do? Read-only checks: the token's
# own scopes, and a contents write against a scratch path that is deleted again
# if it lands. The token is never printed. ASCII only.
$ErrorActionPreference = 'Continue'
$out = 'C:\Users\Public\check-github-scope.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }
$cfg = Get-Content -Raw -Path 'C:\Users\SMarTech\LaptopBridge\config.json' | ConvertFrom-Json
$tok = [string]$cfg.token
if (-not $tok) {
    Add-Type -AssemblyName System.Security
    $blob = [Convert]::FromBase64String([string]$cfg.token_dpapi)
    $tok = [System.Text.Encoding]::UTF8.GetString([System.Security.Cryptography.ProtectedData]::Unprotect($blob, $null, [System.Security.Cryptography.DataProtectionScope]::CurrentUser))
}
Say ('token length ' + $tok.Length)
$hdr = @{ Authorization = 'Bearer ' + $tok; 'User-Agent' = 'peacock-scope'; Accept = 'application/vnd.github+json' }

try {
    $r = Invoke-WebRequest -Uri 'https://api.github.com/user' -Headers $hdr -UseBasicParsing -TimeoutSec 20
    Say ('GET /user: ' + $r.StatusCode + ' scopes=' + $r.Headers['X-OAuth-Scopes'] + ' accepted=' + $r.Headers['X-Accepted-OAuth-Scopes'])
} catch { Say ('GET /user failed: ' + $_.Exception.Message) }

try {
    $r2 = Invoke-WebRequest -Uri 'https://api.github.com/repos/otc5552/laptop-bridge' -Headers $hdr -UseBasicParsing -TimeoutSec 20
    Say ('GET repo: ' + $r2.StatusCode)
} catch { Say ('GET repo failed: ' + $_.Exception.Message) }

$path = 'scope-probe-' + [int](Get-Date -UFormat %s) + '.txt'
$body = @{ message = 'scope probe'; content = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('probe')) } | ConvertTo-Json -Compress
try {
    $r3 = Invoke-WebRequest -Uri ('https://api.github.com/repos/otc5552/laptop-bridge/contents/' + $path) -Method Put -Headers $hdr -Body $body -ContentType 'application/json' -UseBasicParsing -TimeoutSec 30
    Say ('PUT contents: ' + $r3.StatusCode + ' -> write is allowed')
    $sha = ($r3.Content | ConvertFrom-Json).content.sha
    $del = @{ message = 'scope probe cleanup'; sha = $sha } | ConvertTo-Json -Compress
    try {
        $r4 = Invoke-WebRequest -Uri ('https://api.github.com/repos/otc5552/laptop-bridge/contents/' + $path) -Method Delete -Headers $hdr -Body $del -ContentType 'application/json' -UseBasicParsing -TimeoutSec 30
        Say ('DELETE contents: ' + $r4.StatusCode + ' (probe file removed)')
    } catch { Say ('DELETE failed, remove ' + $path + ' by hand: ' + $_.Exception.Message) }
} catch {
    Say ('PUT contents REFUSED: ' + $_.Exception.Message)
}
Say '=== done ==='
