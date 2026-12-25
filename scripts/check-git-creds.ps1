# Is there any credential on this machine that can write to GitHub other than
# the token in the bridge config? Names and outcomes only: no key, no token, no
# secret is ever printed. ASCII only.
$ErrorActionPreference = 'Continue'
$out = 'C:\Users\Public\check-git-creds.log'
function Say($m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Add-Content -Path $out -Value $l -Encoding UTF8; Write-Output $l }

Say '=== ssh keys ==='
$ssh = Join-Path $env:USERPROFILE '.ssh'
if (Test-Path $ssh) {
    Get-ChildItem -Path $ssh -Name | ForEach-Object { Say ('  file: ' + $_) }
} else { Say '  no .ssh folder' }

$sshExe = 'C:\Windows\System32\OpenSSH\ssh.exe'
if (-not (Test-Path $sshExe)) { $sshExe = 'ssh' }
Say ('=== ssh -T git@github.com (batch mode, no prompt) ===')
try {
    $r = & $sshExe -T -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 git@github.com 2>&1 | Out-String
    Say ('  exit=' + $LASTEXITCODE + ' says: ' + ($r.Trim() -replace "`r?`n", ' | '))
} catch { Say ('  ssh failed: ' + $_.Exception.Message) }

Say '=== git credential helper ==='
try {
    $h = & git config --global --get credential.helper 2>&1 | Out-String
    Say ('  helper: ' + $h.Trim())
} catch { Say '  git not available' }

Say '=== windows credential manager (names only) ==='
try {
    $c = & cmdkey /list 2>&1 | Out-String
    ($c -split "`r?`n" | Where-Object { $_ -match 'git|github' }) | ForEach-Object { Say ('  ' + $_.Trim()) }
} catch { Say '  cmdkey failed' }

Say '=== env tokens ==='
foreach ($n in @('GITHUB_TOKEN','GH_TOKEN')) {
    $v = [Environment]::GetEnvironmentVariable($n)
    if ($v) { Say ('  ' + $n + ' present, length ' + $v.Length) } else { Say ('  ' + $n + ' not set') }
}
Say '=== done ==='
