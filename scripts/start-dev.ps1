[CmdletBinding()]
param(
  [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
  [string]$LogDirectory,
  [string]$BackendHost = "127.0.0.1",
  [int]$BackendPort = 8000,
  [int]$FrontendPort = 3000,
  [string]$ApiBaseUrl = "http://127.0.0.1:8000",
  [ValidateSet("Windowed", "Background")]
  [string]$LaunchMode = "Windowed",
  [switch]$ReuseBackend,
  [switch]$ReuseFrontend,
  [switch]$SkipModule2LlmPreflight
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $LogDirectory) {
  $timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
  $LogDirectory = Join-Path $RepoRoot "data\logs\launcher\$timestamp"
}

if (-not (Test-Path $LogDirectory)) {
  New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
}

$backendScript = (Resolve-Path (Join-Path $PSScriptRoot "run-backend.ps1")).Path
$frontendScript = (Resolve-Path (Join-Path $PSScriptRoot "run-frontend.ps1")).Path
$backendLogPath = Join-Path $LogDirectory "backend.log"
$frontendLogPath = Join-Path $LogDirectory "frontend.log"
$backendErrorLogPath = Join-Path $LogDirectory "backend.stderr.log"
$frontendErrorLogPath = Join-Path $LogDirectory "frontend.stderr.log"

$backendProcess = $null
$frontendProcess = $null
$backendPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
$npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue

function Add-LaunchLogLine {
  param(
    [string]$Path,
    [string]$Message,
    [string]$Level = "INFO"
  )

  Add-Content -Path $Path -Value ("[{0}] [{1}] {2}" -f (Get-Date -Format "HH:mm:ss"), $Level, $Message) -Encoding utf8
}

. (Join-Path $PSScriptRoot "module2-llm-preflight.ps1")

function Set-ScopedProcessEnvValue {
  param(
    [string]$Name,
    [string]$Value
  )

  if ([string]::IsNullOrWhiteSpace($Value)) {
    Remove-Item ("Env:{0}" -f $Name) -ErrorAction SilentlyContinue
    return
  }

  Set-Item ("Env:{0}" -f $Name) $Value
}

function Get-ResolvedEnvValue {
  param([string]$Name)

  $value = [Environment]::GetEnvironmentVariable($Name, "Process")
  if ([string]::IsNullOrWhiteSpace($value)) {
    $value = [Environment]::GetEnvironmentVariable($Name, "User")
  }
  if ([string]::IsNullOrWhiteSpace($value)) {
    $value = [Environment]::GetEnvironmentVariable($Name, "Machine")
  }
  return $value
}

function Sync-Module2EnvForChildProcesses {
  param([object]$PreflightResult = $null)

  $provider = if ($PreflightResult -and -not [string]::IsNullOrWhiteSpace([string]$PreflightResult.provider)) {
    [string]$PreflightResult.provider
  } else {
    Get-ResolvedEnvValue -Name "MODULE2_LLM_PROVIDER"
  }
  if ([string]::IsNullOrWhiteSpace($provider)) {
    $provider = "openai"
  }

  $provider = $provider.Trim().ToLowerInvariant()
  Set-ScopedProcessEnvValue -Name "MODULE2_LLM_PROVIDER" -Value $provider

  if ($provider -eq "ollama") {
    Set-ScopedProcessEnvValue -Name "OLLAMA_BASE_URL" -Value (Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL")
    $ollamaModel = if ($PreflightResult -and -not [string]::IsNullOrWhiteSpace([string]$PreflightResult.model)) {
      [string]$PreflightResult.model
    } else {
      Get-ResolvedEnvValue -Name "OLLAMA_MODEL"
    }
    Set-ScopedProcessEnvValue -Name "OLLAMA_MODEL" -Value $ollamaModel
    Set-ScopedProcessEnvValue -Name "OPENAI_API_KEY" -Value (Get-ResolvedEnvValue -Name "OPENAI_API_KEY")
    return
  }

  Set-ScopedProcessEnvValue -Name "OPENAI_API_KEY" -Value (Get-ResolvedEnvValue -Name "OPENAI_API_KEY")
  $openAiModel = if ($PreflightResult -and -not [string]::IsNullOrWhiteSpace([string]$PreflightResult.model)) {
    [string]$PreflightResult.model
  } else {
    Get-ResolvedEnvValue -Name "OPENAI_MODEL"
  }
  Set-ScopedProcessEnvValue -Name "OPENAI_MODEL" -Value $openAiModel
}

function Sync-Module3EnvForChildProcesses {
  $provider = (Get-ResolvedEnvValue -Name "MODULE3_LLM_PROVIDER")
  if ([string]::IsNullOrWhiteSpace($provider)) {
    return
  }

  $provider = $provider.Trim().ToLowerInvariant()
  Set-ScopedProcessEnvValue -Name "MODULE3_LLM_PROVIDER" -Value $provider
  Set-ScopedProcessEnvValue -Name "OPENAI_API_KEY" -Value (Get-ResolvedEnvValue -Name "OPENAI_API_KEY")

  if ($provider -eq "openai") {
    Set-ScopedProcessEnvValue -Name "MODULE3_OPENAI_MODEL" -Value (Get-ResolvedEnvValue -Name "MODULE3_OPENAI_MODEL")
    return
  }

  $module3BaseUrl = Get-ResolvedEnvValue -Name "MODULE3_OLLAMA_BASE_URL"
  if ([string]::IsNullOrWhiteSpace($module3BaseUrl)) {
    $module3BaseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
  }
  $module3Model = Get-ResolvedEnvValue -Name "MODULE3_OLLAMA_MODEL"
  if ([string]::IsNullOrWhiteSpace($module3Model)) {
    $module3Model = Get-ResolvedEnvValue -Name "OLLAMA_MODEL"
  }
  Set-ScopedProcessEnvValue -Name "MODULE3_OLLAMA_BASE_URL" -Value $module3BaseUrl
  Set-ScopedProcessEnvValue -Name "MODULE3_OLLAMA_MODEL" -Value $module3Model
}

function Sync-Module4EnvForChildProcesses {
  $provider = (Get-ResolvedEnvValue -Name "MODULE4_LLM_PROVIDER")
  if ([string]::IsNullOrWhiteSpace($provider)) {
    return
  }

  $provider = $provider.Trim().ToLowerInvariant()
  Set-ScopedProcessEnvValue -Name "MODULE4_LLM_PROVIDER" -Value $provider
  Set-ScopedProcessEnvValue -Name "OPENAI_API_KEY" -Value (Get-ResolvedEnvValue -Name "OPENAI_API_KEY")

  if ($provider -eq "openai") {
    Set-ScopedProcessEnvValue -Name "MODULE4_OPENAI_MODEL" -Value (Get-ResolvedEnvValue -Name "MODULE4_OPENAI_MODEL")
    return
  }

  $module4BaseUrl = Get-ResolvedEnvValue -Name "MODULE4_OLLAMA_BASE_URL"
  if ([string]::IsNullOrWhiteSpace($module4BaseUrl)) {
    $module4BaseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
  }
  $module4Model = Get-ResolvedEnvValue -Name "MODULE4_OLLAMA_MODEL"
  if ([string]::IsNullOrWhiteSpace($module4Model)) {
    $module4Model = Get-ResolvedEnvValue -Name "OLLAMA_MODEL"
  }
  Set-ScopedProcessEnvValue -Name "MODULE4_OLLAMA_BASE_URL" -Value $module4BaseUrl
  Set-ScopedProcessEnvValue -Name "MODULE4_OLLAMA_MODEL" -Value $module4Model
}

function Invoke-LauncherModule2Preflight {
  if ($SkipModule2LlmPreflight) {
    return $null
  }

  Add-LaunchLogLine -Path $backendLogPath -Message "Running Module 2 strategist preflight."
  $result = Invoke-Module2LlmPreflight -RepoRoot $RepoRoot -FailureMode HardFail -WriteLog {
    param([string]$Message, [string]$Level = "INFO")
    Add-LaunchLogLine -Path $backendLogPath -Message $Message -Level $Level
  }
  Add-LaunchLogLine -Path $backendLogPath -Message ("Module 2 strategist preflight succeeded: provider={0}, model={1}, endpoint={2}" -f $result.provider, $result.model, $result.endpoint)
  return $result
}

$module2Preflight = Invoke-LauncherModule2Preflight
Sync-Module2EnvForChildProcesses -PreflightResult $module2Preflight
Sync-Module3EnvForChildProcesses
Sync-Module4EnvForChildProcesses

function Start-BackgroundBackendProcess {
  if (-not (Test-Path $backendPython)) {
    throw "Backend virtual environment not found. Run scripts/bootstrap.ps1 first."
  }

  return Start-Process $backendPython `
    -WorkingDirectory $RepoRoot `
    -ArgumentList @(
      "-m",
      "uvicorn",
      "app.main:app",
      "--app-dir",
      "backend",
      "--host",
      $BackendHost,
      "--port",
      "$BackendPort"
    ) `
    -RedirectStandardOutput $backendLogPath `
    -RedirectStandardError $backendErrorLogPath `
    -PassThru
}

function Start-BackgroundFrontendProcess {
  if (-not $npmCommand) {
    throw "npm.cmd was not found on PATH. Install Node.js and re-run."
  }

  $previousApiBaseUrl = $env:NEXT_PUBLIC_API_BASE_URL
  $previousServerApiBaseUrl = $env:API_BASE_URL
  $previousPort = $env:PORT
  $env:NEXT_PUBLIC_API_BASE_URL = $ApiBaseUrl
  $env:API_BASE_URL = $ApiBaseUrl
  $env:PORT = [string]$FrontendPort

  try {
    return Start-Process $npmCommand.Source `
      -WorkingDirectory $RepoRoot `
      -ArgumentList @(
        "--prefix",
        "frontend",
        "run",
        "dev",
        "--",
        "--hostname",
        "127.0.0.1",
        "--port",
        "$FrontendPort"
      ) `
      -RedirectStandardOutput $frontendLogPath `
      -RedirectStandardError $frontendErrorLogPath `
      -PassThru
  } finally {
    if ($null -eq $previousApiBaseUrl) {
      Remove-Item Env:NEXT_PUBLIC_API_BASE_URL -ErrorAction SilentlyContinue
    } else {
      $env:NEXT_PUBLIC_API_BASE_URL = $previousApiBaseUrl
    }

    if ($null -eq $previousServerApiBaseUrl) {
      Remove-Item Env:API_BASE_URL -ErrorAction SilentlyContinue
    } else {
      $env:API_BASE_URL = $previousServerApiBaseUrl
    }

    if ($null -eq $previousPort) {
      Remove-Item Env:PORT -ErrorAction SilentlyContinue
    } else {
      $env:PORT = $previousPort
    }
  }
}

if (-not $ReuseBackend) {
  if (-not (Test-Path $backendLogPath)) {
    New-Item -ItemType File -Path $backendLogPath -Force | Out-Null
  }
  if ($LaunchMode -eq "Windowed") {
    Add-LaunchLogLine -Path $backendLogPath -Message "Backend window launch requested by start-dev.ps1"
    $backendProcess = Start-Process powershell.exe `
      -WorkingDirectory $RepoRoot `
      -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy", "Bypass",
        "-File", $backendScript,
        "-RepoRoot", $RepoRoot,
        "-BindHost", $BackendHost,
        "-Port", $BackendPort,
        "-LogPath", $backendLogPath
      ) `
      -PassThru
  } else {
    Add-LaunchLogLine -Path $backendLogPath -Message "Backend background launch requested by start-dev.ps1"
    $backendProcess = Start-BackgroundBackendProcess
  }
}

if (-not $ReuseFrontend) {
  if (-not (Test-Path $frontendLogPath)) {
    New-Item -ItemType File -Path $frontendLogPath -Force | Out-Null
  }
  if ($LaunchMode -eq "Windowed") {
    Add-LaunchLogLine -Path $frontendLogPath -Message "Frontend window launch requested by start-dev.ps1"
    $frontendProcess = Start-Process powershell.exe `
      -WorkingDirectory $RepoRoot `
      -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy", "Bypass",
        "-File", $frontendScript,
        "-RepoRoot", $RepoRoot,
        "-ApiBaseUrl", $ApiBaseUrl,
        "-Port", $FrontendPort,
        "-LogPath", $frontendLogPath
      ) `
      -PassThru
  } else {
    Add-LaunchLogLine -Path $frontendLogPath -Message "Frontend background launch requested by start-dev.ps1"
    $frontendProcess = Start-BackgroundFrontendProcess
  }
}

[pscustomobject]@{
  log_directory = $LogDirectory
  launch_mode = $LaunchMode
  backend_log_path = $backendLogPath
  frontend_log_path = $frontendLogPath
  backend_error_log_path = $backendErrorLogPath
  frontend_error_log_path = $frontendErrorLogPath
  backend_started = -not $ReuseBackend
  frontend_started = -not $ReuseFrontend
  backend_pid = if ($backendProcess) { $backendProcess.Id } else { $null }
  frontend_pid = if ($frontendProcess) { $frontendProcess.Id } else { $null }
} | ConvertTo-Json -Compress
