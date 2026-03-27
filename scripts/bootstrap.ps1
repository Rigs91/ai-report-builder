[CmdletBinding()]
param(
  [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
  [string]$LogPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
  $PSNativeCommandUseErrorActionPreference = $false
}

if (-not $LogPath) {
  $timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
  $LogPath = Join-Path $RepoRoot "data\logs\bootstrap-$timestamp.log"
}

$logDirectory = Split-Path -Parent $LogPath
if (-not (Test-Path $logDirectory)) {
  New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
}

function Write-BootstrapLog {
  param(
    [string]$Message,
    [string]$Level = "INFO"
  )

  $line = "[{0}] [{1}] {2}" -f (Get-Date -Format "HH:mm:ss"), $Level, $Message
  Write-Host $line
  Add-Content -Path $LogPath -Value $line
}

function Invoke-LoggedCommand {
  param(
    [string]$Description,
    [string]$FilePath,
    [string[]]$Arguments = @()
  )

  Write-BootstrapLog $Description
  Write-BootstrapLog ("Command: {0} {1}" -f $FilePath, ($Arguments -join " "))
  & $FilePath @Arguments 2>&1 | Tee-Object -FilePath $LogPath -Append
  if ($LASTEXITCODE -ne 0) {
    throw "{0} failed with exit code {1}. See {2}" -f $Description, $LASTEXITCODE, $LogPath
  }
}

$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCommand) {
  throw "Python was not found on PATH. Install Python 3.11+ and re-run bootstrap."
}

$npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npmCommand) {
  throw "npm.cmd was not found on PATH. Install Node.js and re-run bootstrap."
}

Push-Location $RepoRoot
try {
  $backendPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
  if (-not (Test-Path $backendPython)) {
    Invoke-LoggedCommand -Description "Creating backend virtual environment" -FilePath $pythonCommand.Source -Arguments @("-m", "venv", "backend/.venv")
  } else {
    Write-BootstrapLog "Backend virtual environment already exists."
  }

  Invoke-LoggedCommand -Description "Upgrading backend pip" -FilePath $backendPython -Arguments @("-m", "pip", "install", "--upgrade", "pip")
  Invoke-LoggedCommand -Description "Installing backend dependencies" -FilePath $backendPython -Arguments @("-m", "pip", "install", "-e", "backend[dev]")
  Invoke-LoggedCommand -Description "Installing contracts workspace dependencies" -FilePath $npmCommand.Source -Arguments @("--prefix", "packages/contracts", "install")
  Invoke-LoggedCommand -Description "Installing frontend dependencies" -FilePath $npmCommand.Source -Arguments @("--prefix", "frontend", "install")

  $playwrightCli = Join-Path $RepoRoot "frontend\node_modules\.bin\playwright.cmd"
  if (-not (Test-Path $playwrightCli)) {
    throw "Playwright CLI was not found after frontend install. Expected at $playwrightCli"
  }
  Invoke-LoggedCommand -Description "Installing Playwright Chromium browser" -FilePath $playwrightCli -Arguments @("install", "chromium")
  Invoke-LoggedCommand -Description "Generating shared contracts" -FilePath $npmCommand.Source -Arguments @("run", "contracts:generate")

  Write-BootstrapLog "Bootstrap complete."
  Write-BootstrapLog ("Bootstrap log saved to {0}" -f $LogPath)
} finally {
  Pop-Location
}
