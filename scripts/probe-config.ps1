# Names only. No values, no token, nothing secret leaves the machine.
$out = 'C:\Users\Public\probe-config.txt'
$dir = 'C:\Users\SMarTech\LaptopBridge'
"=== files in the bridge dir ===" | Out-File -FilePath $out -Encoding UTF8
Get-ChildItem -Path $dir -Name -ErrorAction SilentlyContinue | Out-File -FilePath $out -Append -Encoding UTF8
"=== config.json keys ===" | Out-File -FilePath $out -Append -Encoding UTF8
$cfgPath = Join-Path $dir 'config.json'
if (Test-Path $cfgPath) {
    try {
        $cfg = Get-Content -Raw -Path $cfgPath | ConvertFrom-Json
        foreach ($p in $cfg.PSObject.Properties) {
            $v = $p.Value
            if ($v -is [string]) {
                $shape = 'string, length ' + $v.Length
            } elseif ($null -eq $v) {
                $shape = 'null'
            } else {
                $shape = $v.GetType().Name
            }
            ('{0} = {1}' -f $p.Name, $shape) | Out-File -FilePath $out -Append -Encoding UTF8
        }
    } catch {
        ('config.json did not parse: ' + $_.Exception.Message) | Out-File -FilePath $out -Append -Encoding UTF8
    }
} else {
    'no config.json' | Out-File -FilePath $out -Append -Encoding UTF8
}
"=== heartbeat ===" | Out-File -FilePath $out -Append -Encoding UTF8
$hb = Join-Path $dir 'heartbeat.txt'
if (Test-Path $hb) { (Get-Content -Raw -Path $hb) | Out-File -FilePath $out -Append -Encoding UTF8 }
"=== done ===" | Out-File -FilePath $out -Append -Encoding UTF8
