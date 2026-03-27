[CmdletBinding()]
param(
  [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
  [string]$BindHost = "127.0.0.1",
  [int]$Port = 8000,
  [string]$LogPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
  $PSNativeCommandUseErrorActionPreference = $false
}

if (-not $LogPath) {
  $timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
  $LogPath = Join-Path $RepoRoot "data\logs\backend-$timestamp.log"
}

$logDirectory = Split-Path -Parent $LogPath
if (-not (Test-Path $logDirectory)) {
  New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
}

function Write-BackendLog {
  param(
    [string]$Message,
    [string]$Level = "INFO"
  )

  $line = "[{0}] [{1}] {2}" -f (Get-Date -Format "HH:mm:ss"), $Level, $Message
  Write-Host $line
  Add-Content -Path $LogPath -Value $line
}

$backendPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $backendPython)) {
  throw "Backend virtual environment not found. Run scripts/bootstrap.ps1 first."
}

Push-Location $RepoRoot
try {
  Write-BackendLog ("Repo root: {0}" -f $RepoRoot)
  Write-BackendLog ("Log path: {0}" -f $LogPath)
  Write-BackendLog ("Starting backend on http://{0}:{1}" -f $BindHost, $Port)

  $importCheck = & $backendPython -c "import sys; sys.path.insert(0, 'backend'); from app.main import app; print(getattr(app, 'title', 'app'))" 2>&1
  if ($LASTEXITCODE -ne 0) {
    throw "Backend import sanity failed.`n$($importCheck | Out-String)"
  }

  Write-BackendLog ("Backend import sanity passed: {0}" -f (($importCheck | Out-String).Trim()))
  & $backendPython -m uvicorn app.main:app --reload --app-dir backend --host $BindHost --port $Port 2>&1 | Tee-Object -FilePath $LogPath -Append
  if ($LASTEXITCODE -ne 0) {
    throw "Uvicorn exited with code $LASTEXITCODE. See $LogPath"
  }
} finally {
  Pop-Location
}
