param(
    [string]$Workbook = "C:\Users\Owner\Downloads\synthetic_ehr_sql_extract_messy_5000.xlsx",
    [string[]]$Models = @("phi4:14b", "gemma2:9b", "gpt-oss:20b"),
    [int]$Runs = 3,
    [string]$PreferredDomain = "healthcare",
    [string]$BaseUrl = "http://127.0.0.1:11434",
    [double]$TimeoutSeconds = 240
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repoRoot "backend\.venv\Scripts\python.exe"
$script = Join-Path $repoRoot "scripts\benchmark-module2-ollama.py"

if (-not (Test-Path $python)) {
    throw "Benchmark Python interpreter not found: $python"
}
if (-not (Test-Path $script)) {
    throw "Benchmark script not found: $script"
}

$env:PYTHONPATH = "backend"

& $python -u $script `
    --workbook $Workbook `
    --models @($Models) `
    --runs $Runs `
    --preferred-domain $PreferredDomain `
    --base-url $BaseUrl `
    --timeout-seconds $TimeoutSeconds
