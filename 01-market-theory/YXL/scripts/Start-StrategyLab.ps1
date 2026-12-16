param(
    [int]$Port = 8786,
    [string]$DatabasePath
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Run uv sync from the YXL directory before starting the strategy lab.'
}
foreach ($setting in @('YXL_LLM_KEY', 'YXL_LLM_URL', 'YXL_LLM_MODEL')) {
    if (-not [Environment]::GetEnvironmentVariable($setting, 'Process')) {
        $value = [Environment]::GetEnvironmentVariable($setting, 'User')
        if ($value) { [Environment]::SetEnvironmentVariable($setting, $value, 'Process') }
    }
}
if ($DatabasePath) { $env:YXL_STRATEGY_LAB_DB = [IO.Path]::GetFullPath($DatabasePath) }
Push-Location -LiteralPath $root
try {
    & $python -m uvicorn yxl.strategy_lab:create_lab --factory --host 127.0.0.1 --port $Port --workers 1 --no-proxy-headers
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
