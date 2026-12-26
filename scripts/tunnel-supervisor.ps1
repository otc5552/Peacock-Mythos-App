# Keep the public tunnel alive and publish its current address.
#
# A quick tunnel gets a new URL every start, so the address has to be discoverable
# rather than typed. This supervisor:
#   - starts cloudflared if it is not running,
#   - reads the URL it was given,
#   - checks that the URL actually serves (a tunnel can register and still 530),
#   - restarts cloudflared when it does not,
#   - writes the URL to C:\Users\Public\tunnel-url.txt and publishes it to
#     tunnel-url.txt in the repo, so the app can read it at launch.
# The token is never written anywhere: it is the backend's, and it gates every
# request on the public URL.
#
# ASCII only: PowerShell 5.1 reads a .ps1 without a BOM as ANSI.
$ErrorActionPreference = 'Continue'
$root = 'C:\Users\Public'
$log = Join-Path $root 'cloudflared.log'
$urlFile = Join-Path $root 'tunnel-url.txt'
$stateLog = Join-Path $root 'tunnel-supervisor.log'
$repoFile = 'tunnel-url.txt'
$owner = 'otc5552'
$repo = 'Peacock-Mythos-App'

function Log($m) {
    $line = (Get-Date -Format 'HH:mm:ss') + ' ' + $m
    Add-Content -Path $stateLog -Value $line -Encoding UTF8
    Write-Output $line
}

function FindCloudflared {
    foreach ($c in @((Join-Path $root 'cloudflared.exe'),
                     'C:\Users\SMarTech\OneDrive\Desktop\cloudflared.exe',
                     'C:\Users\SMarTech\cloudflared.exe')) {
        if (Test-Path $c) { return $c }
    }
    return $null
}

function StartTunnel($cf) {
    Remove-Item $log -ErrorAction SilentlyContinue
    Start-Process -FilePath $cf -ArgumentList 'tunnel', '--url', 'http://127.0.0.1:8080', '--no-autoupdate' `
        -RedirectStandardError $log -RedirectStandardOutput ($log + '.out') -WindowStyle Hidden
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Seconds 2
        if (Test-Path $log) {
            $m = Select-String -Path $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches
            if ($m -and $m.Matches.Count -gt 0) { return $m.Matches[0].Value }
        }
    }
    return $null
}

function Serves($url) {
    try {
        $r = Invoke-WebRequest -Uri ($url + '/health') -UseBasicParsing -TimeoutSec 20
        return $r.StatusCode -eq 200
    } catch { return $false }
}

function Get-Token {
    # The bridge keeps the token DPAPI-encrypted as token_dpapi, so the plain
    # 'token' field is usually absent. Decrypt the same way the bridge does.
    $cfgPath = 'C:\Users\SMarTech\LaptopBridge\config.json'
    if (-not (Test-Path $cfgPath)) { return $null }
    try { $cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json } catch { return $null }
    if ($cfg.token) { return [string]$cfg.token }
    $enc = [string]$cfg.token_dpapi
    if (-not $enc) { return $null }
    try {
        Add-Type -AssemblyName System.Security
        $blob = [Convert]::FromBase64String($enc)
        $plain = [System.Security.Cryptography.ProtectedData]::Unprotect($blob, $null, [System.Security.Cryptography.DataProtectionScope]::CurrentUser)
        return [System.Text.Encoding]::UTF8.GetString($plain)
    } catch { return $null }
}

$NtfyTopic = 'peacock-tunnel-9f3c1a7b2e5d4c60'

function PublishNtfy($url) {
    # The bridge's GitHub token is scoped to the private repo, so it cannot
    # write to the public one (403 on both contents and issues). The phone has
    # to read the address without any account, so it goes to a public topic on
    # ntfy.sh: a plain POST to write, a plain GET to read, no account at all.
    # The topic name is unguessable and fixed; the address behind it is still
    # gated by the token and the rate limit.
    try {
        Invoke-RestMethod -Uri ('https://ntfy.sh/' + $NtfyTopic) -Method Post -Body $url -TimeoutSec 25 | Out-Null
        Log ('published url to ntfy: ' + $url)
        return $true
    } catch {
        Log ('ntfy publish failed: ' + $_.Exception.Message)
        return $false
    }
}

function Publish($url) {
    try {
        $token = Get-Token
        if (-not $token) { Log 'no usable token for the repo; using ntfy only'; PublishNtfy $url | Out-Null; return }
        $api = 'https://api.github.com/repos/' + $owner + '/' + $repo + '/contents/' + $repoFile
        $headers = @{ Authorization = 'Bearer ' + $token; 'User-Agent' = 'peacock-tunnel' }
        $sha = $null
        try {
            $cur = Invoke-RestMethod -Uri $api -Headers $headers -TimeoutSec 20
            $sha = $cur.sha
        } catch { }
        $body = @{
            message = 'tunnel: publish the current public url'
            content = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($url + "`n"))
            branch  = 'main'
        }
        if ($sha) { $body.sha = $sha }
        $json = $body | ConvertTo-Json -Compress
        Invoke-RestMethod -Uri $api -Method Put -Headers $headers -Body $json -ContentType 'application/json' -TimeoutSec 25 | Out-Null
        Log ('published url to the repo: ' + $url)
    } catch {
        Log ('repo publish failed: ' + $_.Exception.Message)
    }
    PublishNtfy $url | Out-Null
}

$cf = FindCloudflared
if (-not $cf) { Log 'cloudflared not found'; exit 2 }
Log 'supervisor started'

$fails = 0
$published = $false
# ntfy drops a topic's messages after a few hours, and a topic with no message
# is a phone that cannot find the laptop (measured 26 Dec 02:38: the topic
# answered 200 with zero bytes while the tunnel itself was healthy). So the
# address is re-published on a clock, not only when it changes.
$lastPublish = Get-Date
while ($true) {
    $proc = Get-Process cloudflared -ErrorAction SilentlyContinue
    if (-not $proc) {
        Log 'cloudflared not running; starting'
        $url = StartTunnel $cf
        if ($url) { Set-Content -Path $urlFile -Value $url -Encoding ASCII; Publish $url }
        else { Log 'no url appeared' }
        $fails = 0
    } else {
        $url = $null
        if (Test-Path $urlFile) { $url = (Get-Content $urlFile -Raw).Trim() }
        if (-not $url -and (Test-Path $log)) {
            $m = Select-String -Path $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches
            if ($m -and $m.Matches.Count -gt 0) { $url = $m.Matches[0].Value; Set-Content -Path $urlFile -Value $url -Encoding ASCII }
        }
        if ($url) {
            if (Serves $url) {
                $fails = 0
                # Publish the address even when the tunnel was already healthy
                # when the supervisor started, otherwise a restart of this
                # script alone would leave the repo pointing at an old address.
                if (-not $published) { Publish $url; $published = $true; $lastPublish = Get-Date }
                elseif (((Get-Date) - $lastPublish).TotalHours -ge 3) {
                    Publish $url
                    $lastPublish = Get-Date
                    Log 're-published the address (keep-alive)'
                }
            }
            else {
                $fails++
                Log ('url not serving (' + $fails + '): ' + $url)
                if ($fails -ge 2) {
                    Log 'restarting cloudflared'
                    try { $proc | Stop-Process -Force } catch { }
                    Start-Sleep -Seconds 3
                    $newUrl = StartTunnel $cf
                    if ($newUrl) {
                        Set-Content -Path $urlFile -Value $newUrl -Encoding ASCII
                        Publish $newUrl
                        $published = $true
                        Log ('new url: ' + $newUrl)
                    }
                    $fails = 0
                }
            }
        }
    }
    Start-Sleep -Seconds 60
}
