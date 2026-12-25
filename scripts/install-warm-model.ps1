# Put the model warm-up on logon, 30 seconds late so the backend and the model
# server have started, and run it once now. ASCII only.
$ErrorActionPreference = 'Continue'
$log = 'C:\Users\Public\warm-model.log'
$sup = 'C:\Users\Public\warm-model.ps1'
$tr = 'powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ' + $sup
& schtasks /create /tn PeacockWarmModel /tr $tr /sc onlogon /delay 0000:30 /rl highest /f | Out-String | Write-Output
& schtasks /run /tn PeacockWarmModel | Out-String | Write-Output
Add-Content -Path $log -Value ((Get-Date -Format 'HH:mm:ss') + ' warm-up task installed (PeacockWarmModel, at logon +30s)') -Encoding UTF8
