param(
    [string]$Workbook = "C:\Users\Owner\Downloads\synthetic_ehr_sql_extract_messy_5000.xlsx",
    [int]$Runs = 1,
    [string]$Prompt = "Show encounter volume, financial exposure, and payer mix trends for leadership review.",
    [string]$BaseUrl = "http://127.0.0.1:11434",
    [double]$TimeoutSeconds = 180,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Models = @("phi4:14b", "gpt-oss:20b", "qwen3:30b")
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repoRoot "backend\.venv\Scripts\python.exe"
$script = Join-Path $repoRoot "scripts\benchmark-module3-ollama.py"

if (-not (Test-Path $python)) {
    throw "Benchmark Python interpreter not found: $python"
}
if (-not (Test-Path $script)) {
    throw "Benchmark script not found: $script"
}

$env:PYTHONPATH = "backend"
$resolvedModels = @()
foreach ($model in $Models) {
    foreach ($entry in ($model -split ",")) {
        $trimmed = $entry.Trim()
        if ($trimmed) {
            $resolvedModels += $trimmed
        }
    }
}
if ($resolvedModels.Count -eq 0) {
    $resolvedModels = @("phi4:14b", "gpt-oss:20b", "qwen3:30b")
}

& $python -u $script `
    --workbook $Workbook `
    --models $resolvedModels `
    --runs $Runs `
    --prompt $Prompt `
    --base-url $BaseUrl `
    --timeout-seconds $TimeoutSeconds
