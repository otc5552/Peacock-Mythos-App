# One job only: if the model came back on the slow launch line, put back the
# fast one. Logs every time it acts, and does nothing when the line is not the
# one it expects. Remove with:
#   schtasks /delete /tn Peacock-KeepModelFast /f
#   del C:\Users\SmarTech\PeacockBridge\keep-model-fast.ps1
$ErrorActionPreference = 'Continue'
$log = 'C:\Users\SmarTech\PeacockBridge\keep-model-fast.log'
function Log($m) { try { Add-Content -Path $log -Value ((Get-Date -Format s) + ' ' + $m) } catch { } }

$exe = 'C:\Users\SmarTech\.unsloth\llama.cpp\build\bin\Release\llama-server.exe'
$mdl = 'C:\Users\SmarTech\.cache\huggingface\hub\models--unsloth--gemma-4-12b-it-GGUF\snapshots\fc034cfff751157913579611efad8462ac1be606\gemma-4-12b-it-IQ4_XS.gguf'
$key = 'C:\Users\SmarTech\AppData\Local\GemmaAutostart\secrets\opencode-api-key.txt'
$args12 = '--host 127.0.0.1 --port 8888 -m "' + $mdl + '" --alias unsloth/gemma-4-12b-it-GGUF -c 16384 --parallel 1 --flash-attn on --no-context-shift --cache-type-k q8_0 --cache-type-v q8_0 --fit on --fit-ctx 16384 --fit-target 512 -t 12 -tb 12 -b 2048 -ub 1024 --load-mode mmap --jinja --reasoning off --cache-prompt --cache-ram 512 --metrics --prio 2 --api-key-file "' + $key + '"'

$deadline = (Get-Date).AddMinutes(5)
$proc = $null
while ((Get-Date) -lt $deadline) {
    $proc = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'llama-server.exe' } | Select-Object -First 1
    if ($proc) { break }
    Start-Sleep -Seconds 10
}
if (-not $proc) { Log 'no llama-server within 5 minutes; nothing done'; exit 0 }

$cmd = [string]$proc.CommandLine
if ($cmd -notmatch 'gemma-4-12b-it') { Log ('unexpected launch line, left alone: ' + $cmd); exit 0 }
if ($cmd -match '-t\s+12' -and $cmd -notmatch 'model-draft') {
    Log ('already fast (pid ' + $proc.ProcessId + '); nothing done')
    exit 0
}
Log ('slow launch line found (pid ' + $proc.ProcessId + '); restarting with -t 12 and no draft')
Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3
Start-Process -FilePath $exe -ArgumentList $args12 -WindowStyle Hidden
Start-Sleep -Seconds 25
$new = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'llama-server.exe' } | Select-Object -First 1
if ($new -and ([string]$new.CommandLine) -match '-t\s+12') {
    Log ('restarted with -t 12 (pid ' + $new.ProcessId + ')')
} else {
    Log 'restart did not take; the old line is still in place, check by hand'
}
