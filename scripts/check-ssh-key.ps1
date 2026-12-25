# Does the key on this machine authenticate to GitHub? Then: can it push?
# No secret is printed. ASCII only.
$ErrorActionPreference = 'Continue'
$out = 'C:\Users\Public\check-ssh-key.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }
$key = Join-Path $env:USERPROFILE '.ssh\id_ed25519_phone'
$ssh = 'C:\Windows\System32\OpenSSH\ssh.exe'
if (-not (Test-Path $ssh)) { $ssh = 'ssh' }
Say ('key exists: ' + (Test-Path $key))
$r = & $ssh -T -i $key -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 git@github.com 2>&1 | Out-String
Say ('ssh -T exit=' + $LASTEXITCODE + ' :: ' + (($r -replace "`r?`n", ' | ').Trim()))
if ($LASTEXITCODE -ne 1) { Say 'not authenticated with this key'; Say '=== done ==='; exit 0 }

$work = 'C:\Users\Public\ssh-probe'
Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
$env:GIT_SSH_COMMAND = '"' + $ssh + '" -i "' + $key + '" -o IdentitiesOnly=yes -o BatchMode=yes'
try {
    & git clone --depth 1 git@github.com:otc5552/laptop-bridge.git $work 2>&1 | Out-String | ForEach-Object { Say ('clone: ' + (($_ -replace "`r?`n", ' | ').Trim())) }
    if (-not (Test-Path (Join-Path $work '.git'))) { Say 'clone failed'; Say '=== done ==='; exit 0 }
    Push-Location $work
    $branch = 'ssh-probe-' + [int](Get-Date -UFormat %s)
    & git checkout -b $branch 2>&1 | Out-Null
    Set-Content -Path (Join-Path $work 'ssh-probe.txt') -Value ('probe ' + (Get-Date -Format s)) -Encoding ASCII
    & git add ssh-probe.txt 2>&1 | Out-Null
    & git -c user.email=agent@localhost -c user.name=peacock-probe commit -m 'ssh probe: can this machine push' 2>&1 | Out-String | ForEach-Object { Say ('commit: ' + (($_ -replace "`r?`n", ' | ').Trim())) }
    & git push -u origin $branch 2>&1 | Out-String | ForEach-Object { Say ('push: ' + (($_ -replace "`r?`n", ' | ').Trim())) }
    Say ('push exit=' + $LASTEXITCODE + ' branch=' + $branch)
    Pop-Location
} catch { Say ('probe failed: ' + $_.Exception.Message) }
Say '=== done ==='
