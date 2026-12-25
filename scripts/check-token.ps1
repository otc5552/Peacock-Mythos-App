# Prove the token path without ever printing the token.
# 1. the LAN address with a WRONG token must be refused
# 2. the LAN address with the machine's own token must be accepted
# Only status codes and a short prefix of the body are written.
$ErrorActionPreference = 'Continue'
$tok = (Get-Content "$env:USERPROFILE\.peacock-mythos\bridge-token" -Raw).Trim()
Write-Output ('token length on disk: ' + $tok.Length)
foreach ($case in @('wrong', 'real')) {
    $t = if ($case -eq 'wrong') { 'wrong-token-value' } else { $tok }
    $url = 'http://172.23.144.1:8080/project/list?token=' + $t
    try {
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 20
        Write-Output ($case + ': HTTP ' + $r.StatusCode + ' body=' + $r.Content.Substring(0, [Math]::Min(90, $r.Content.Length)))
    } catch {
        $code = $_.Exception.Response.StatusCode.value__
        Write-Output ($case + ': HTTP ' + $code)
    }
}
