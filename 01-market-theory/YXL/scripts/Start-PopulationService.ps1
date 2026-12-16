param(
    [int]$Port = 8765,
    [int]$OriginalPort = 5001,
    [string]$DatabasePath
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$env:YXL_ORIGINAL_BASE_URL = "http://127.0.0.1:$OriginalPort"
if (-not $env:YXL_ORIGINAL_API_KEY) {
    $envFile = Join-Path $root 'original-system/.env.local'
    $entry = Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^\s*YXL_API_KEYS\s*=' } | Select-Object -First 1
    if (-not $entry) { throw 'YXL_API_KEYS is not configured in the original local system.' }
    $value = ($entry -split '=', 2)[1].Trim().Trim('"').Trim("'")
    $env:YXL_ORIGINAL_API_KEY = ($value -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Select-Object -First 1)
    if (-not $env:YXL_ORIGINAL_API_KEY) { throw 'The original connector has no API key.' }
}
foreach ($setting in @('YXL_LLM_KEY', 'YXL_LLM_URL', 'YXL_LLM_MODEL', 'YXL_API_TOKEN')) {
    if (-not [Environment]::GetEnvironmentVariable($setting, 'Process')) {
        $value = [Environment]::GetEnvironmentVariable($setting, 'User')
        if ($value) { [Environment]::SetEnvironmentVariable($setting, $value, 'Process') }
    }
}
if ($DatabasePath) { $env:YXL_DB_PATH = $DatabasePath }
if (-not $env:YXL_DB_PATH) { $env:YXL_DB_PATH = Join-Path $root 'data/yxl.sqlite3' }
$python = Join-Path $root '.venv/Scripts/python.exe'
Set-Location -LiteralPath $root
& $python -m uvicorn yxl.app:app --host 127.0.0.1 --port $Port --workers 1 --no-proxy-headers
exit $LASTEXITCODE
