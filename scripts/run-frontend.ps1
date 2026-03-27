[CmdletBinding()]
param(
  [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
  [string]$ApiBaseUrl = "http://127.0.0.1:8000",
  [int]$Port = 3000,
  [string]$LogPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
  $PSNativeCommandUseErrorActionPreference = $false
}

if (-not $LogPath) {
  $timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
  $LogPath = Join-Path $RepoRoot "data\logs\frontend-$timestamp.log"
}

$logDirectory = Split-Path -Parent $LogPath
if (-not (Test-Path $logDirectory)) {
  New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
}

function Write-FrontendLog {
  param(
    [string]$Message,
    [string]$Level = "INFO"
  )

  $line = "[{0}] [{1}] {2}" -f (Get-Date -Format "HH:mm:ss"), $Level, $Message
  Write-Host $line
  Add-Content -Path $LogPath -Value $line
}

$npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npmCommand) {
  throw "npm.cmd was not found on PATH. Install Node.js and re-run."
}

Push-Location $RepoRoot
try {
  $env:NEXT_PUBLIC_API_BASE_URL = $ApiBaseUrl
  $env:API_BASE_URL = $ApiBaseUrl
  $env:PORT = [string]$Port

  Write-FrontendLog ("Repo root: {0}" -f $RepoRoot)
  Write-FrontendLog ("Log path: {0}" -f $LogPath)
  Write-FrontendLog ("Starting frontend on http://127.0.0.1:{0} with API {1}" -f $Port, $ApiBaseUrl)

  & $npmCommand.Source --prefix frontend run dev -- --hostname 127.0.0.1 --port $Port 2>&1 | Tee-Object -FilePath $LogPath -Append
  if ($LASTEXITCODE -ne 0) {
    throw "Frontend dev server exited with code $LASTEXITCODE. See $LogPath"
  }
} finally {
  Pop-Location
}
