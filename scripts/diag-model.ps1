# Read-only diagnostic for the model + backend key mismatch.
# Prints status codes and process lines only; never prints the key itself.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File C:\Users\Public\diag-model.ps1
$ErrorActionPreference = 'Continue'

$keyFile = 'C:\Users\SMarTech\AppData\Local\GemmaAutostart\secrets\opencode-api-key.txt'
Write-Output ('KEYFILE exists=' + (Test-Path $keyFile))
if (Test-Path $keyFile) {
    $fi = Get-Item $keyFile
    Write-Output ('KEYFILE mtime=' + $fi.LastWriteTime.ToString('s') + ' bytes=' + $fi.Length)
    $k = ([IO.File]::ReadAllText($keyFile)).Trim()
    Write-Output ('KEY len=' + $k.Length)
    try {
        $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8888/v1/models' -Headers @{ Authorization = ('Bearer ' + $k) } -TimeoutSec 20 -UseBasicParsing
        Write-Output ('MODEL with-file-key HTTP=' + $r.StatusCode)
    } catch {
        Write-Output ('MODEL with-file-key ERR=' + $_.Exception.Message)
    }
    try {
        $r2 = Invoke-WebRequest -Uri 'http://127.0.0.1:8888/v1/models' -TimeoutSec 20 -UseBasicParsing
        Write-Output ('MODEL no-key HTTP=' + $r2.StatusCode)
    } catch {
        Write-Output ('MODEL no-key ERR=' + $_.Exception.Message)
    }
}

$ps = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'llama-server.exe' })
Write-Output ('LLAMA count=' + $ps.Count)
foreach ($p in $ps) { Write-Output ('LLAMA pid=' + $p.ProcessId + ' started=' + $p.CreationDate + ' cmd=' + $p.CommandLine) }

$pb = @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*peacock_bridge.py*' })
Write-Output ('BRIDGE count=' + $pb.Count)
foreach ($p in $pb) { Write-Output ('BRIDGE pid=' + $p.ProcessId + ' started=' + $p.CreationDate) }

try {
    $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/health' -TimeoutSec 25
    Write-Output ('HEALTH ' + ($h | ConvertTo-Json -Compress -Depth 4))
} catch {
    Write-Output ('HEALTH ERR ' + $_.Exception.Message)
}
