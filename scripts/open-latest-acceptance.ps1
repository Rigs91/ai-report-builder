Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$acceptanceRoot = Join-Path $repoRoot "output/acceptance"

if (-not (Test-Path $acceptanceRoot)) {
  throw "No acceptance output exists yet under $acceptanceRoot."
}

$latest = Get-ChildItem -Path $acceptanceRoot -Directory | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $latest) {
  throw "No acceptance bundles were found under $acceptanceRoot."
}

$indexPath = Join-Path $latest.FullName "index.html"
if (-not (Test-Path $indexPath)) {
  throw "Latest acceptance bundle does not contain index.html: $($latest.FullName)"
}

Start-Process $indexPath | Out-Null
Write-Host "Opened $indexPath"
