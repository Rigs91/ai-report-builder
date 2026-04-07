Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
  $PSNativeCommandUseErrorActionPreference = $false
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$preferredBackendPort = 8000
$preferredFrontendPort = 3100
$nodeExe = (Get-Command "node" -ErrorAction Stop).Source
$nextCli = Join-Path $repoRoot "frontend/node_modules/next/dist/bin/next"

function Get-PortOwnerInfo {
  param([int]$Port)

  $connection = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue | Where-Object {
    $_.OwningProcess -gt 0
  } | Select-Object -First 1
  if (-not $connection) {
    return $null
  }

  $process = Get-CimInstance Win32_Process -Filter ("ProcessId = {0}" -f $connection.OwningProcess) -ErrorAction SilentlyContinue
  return [pscustomobject]@{
    port = $Port
    pid = $connection.OwningProcess
    process_name = if ($process) { $process.Name } else { "unknown" }
    command_line = if ($process) { $process.CommandLine } else { $null }
  }
}

function Test-IsRepoManagedFrontendCommandLine {
  param([AllowNull()][string]$CommandLine)

  if ([string]::IsNullOrWhiteSpace($CommandLine)) {
    return $false
  }

  $normalized = $CommandLine.ToLowerInvariant()
  $repoPrefix = $repoRoot.ToLowerInvariant()
  if (-not $normalized.Contains($repoPrefix)) {
    return $false
  }

  return (
    $normalized -match 'frontend[\\/]+node_modules(?:[\\/]+\.bin[\\/]+\.\.)?[\\/]+next[\\/]+dist[\\/]+bin[\\/]+next' -or
    $normalized -match 'frontend[\\/]+\.next[\\/]+dev' -or
    $normalized -match 'next(?:\.cmd)?\s+(build|dev|start)\b' -or
    $normalized -match 'start-server\.js' -or
    $normalized.Contains("run-frontend.ps1")
  )
}

function Format-PortOwner {
  param($PortOwner)

  if (-not $PortOwner) {
    return "nothing is listening on the port"
  }

  $base = "PID {0} ({1})" -f $PortOwner.pid, $PortOwner.process_name
  if ($PortOwner.command_line) {
    return "{0} | {1}" -f $base, $PortOwner.command_line
  }
  return $base
}

function Get-BackendHealthPayload {
  param([int]$Port)

  $backendHealthUrl = "http://127.0.0.1:$Port/api/health"
  try {
    return Invoke-RestMethod -Uri $backendHealthUrl -Method Get -TimeoutSec 3
  } catch {
    return $null
  }
}

function Test-FrontendReachable {
  param([int]$Port)

  try {
    $response = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/reference" -Method Get -TimeoutSec 3 -UseBasicParsing
    if ($response.StatusCode -lt 200 -or $response.StatusCode -ge 500) {
      return $false
    }
    return -not ([string]$response.Content).Contains("Internal Server Error")
  } catch {
    return $false
  }
}

function Test-BackendCompatible {
  param([int]$Port)

  $health = Get-BackendHealthPayload -Port $Port
  if (-not $health -or $health.status -ne "ok") {
    return $false
  }

  if ($health.PSObject.Properties.Name -notcontains "guided_flow") {
    return $false
  }
  if ($health.PSObject.Properties.Name -notcontains "demo_datasets") {
    return $false
  }

  $guidedFlow = @($health.guided_flow)
  if ($guidedFlow -notcontains "report" -or -not $health.demo_datasets) {
    return $false
  }

  $demoDatasetsUrl = "http://127.0.0.1:$Port/api/reference/demo-datasets"
  try {
    $datasets = Invoke-RestMethod -Uri $demoDatasetsUrl -Method Get -TimeoutSec 3
    return $null -ne $datasets
  } catch {
    return $false
  }
}

function Test-OllamaModelAvailable {
  param(
    [string]$BaseUrl,
    [string]$ModelName
  )

  if ([string]::IsNullOrWhiteSpace($BaseUrl) -or [string]::IsNullOrWhiteSpace($ModelName)) {
    return $false
  }

  $normalizedBaseUrl = $BaseUrl.TrimEnd("/")
  try {
    $payload = Invoke-RestMethod -Uri "$normalizedBaseUrl/api/tags" -Method Get -TimeoutSec 5
    foreach ($model in @($payload.models)) {
      if ([string]$model.name -eq $ModelName) {
        return $true
      }
    }
    return $false
  } catch {
    return $false
  }
}

function Stop-ManagedProcessOnPort {
  param([int]$Port)

  $portOwner = Get-PortOwnerInfo -Port $Port
  if (-not $portOwner) {
    return $false
  }

  $commandLine = [string]$portOwner.command_line
  $isRepoManaged = $commandLine -like "*$repoRoot*" -and (
    $commandLine -like "*run-backend.ps1*" -or
    $commandLine -like "*app.main:app*" -or
    $commandLine -like "*uvicorn*"
  )

  if (-not $isRepoManaged) {
    return $false
  }

  Write-Host "Stopping stale repo-managed backend on port $Port..."
  Stop-Process -Id $portOwner.pid -Force
  Start-Sleep -Seconds 2
  return $true
}

function Get-TestBackendSelection {
  if (Test-BackendCompatible -Port $preferredBackendPort) {
    return [pscustomobject]@{
      Port = $preferredBackendPort
      Reuse = $true
    }
  }

  $preferredOwner = Get-PortOwnerInfo -Port $preferredBackendPort
  if (-not $preferredOwner) {
    return [pscustomobject]@{
      Port = $preferredBackendPort
      Reuse = $false
    }
  }

  if (Stop-ManagedProcessOnPort -Port $preferredBackendPort) {
    return [pscustomobject]@{
      Port = $preferredBackendPort
      Reuse = $false
    }
  }

  foreach ($candidatePort in @(8010, 8011, 8020, 8030)) {
    if (-not (Get-PortOwnerInfo -Port $candidatePort)) {
      Write-Host "Preferred backend port 8000 is occupied by $(Format-PortOwner -PortOwner $preferredOwner). Using fallback port $candidatePort for verification."
      return [pscustomobject]@{
        Port = $candidatePort
        Reuse = $false
      }
    }
  }

  throw "No free backend port was available for verification. Preferred port owner: $(Format-PortOwner -PortOwner $preferredOwner)"
}

function Stop-StaleRepoFrontendProcesses {
  $candidateProcesses = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    Test-IsRepoManagedFrontendCommandLine -CommandLine ([string]$_.CommandLine)
  }

  $stopped = 0
  foreach ($process in $candidateProcesses) {
    if ($process.ProcessId -and $process.ProcessId -ne 0) {
      Write-Host "Stopping stale repo-managed frontend process $($process.ProcessId)..."
      taskkill.exe /PID $process.ProcessId /T /F | Out-Null
      Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
      $stopped++
    }
  }

  if ($stopped -gt 0) {
    Start-Sleep -Seconds 2
  }
}

function Cleanup-FrontendDevState {
  $paths = @(
    (Join-Path $repoRoot "frontend/.next/dev/lock"),
    (Join-Path $repoRoot "frontend/.next/dev/trace")
  )

  foreach ($path in $paths) {
    if (Test-Path $path) {
      Write-Host "Removing stale frontend dev artifact $path"
      Remove-Item -Path $path -Force -ErrorAction SilentlyContinue
    }
  }
}

function Cleanup-FrontendBuildState {
  $path = Join-Path $repoRoot "frontend/.next/lock"
  if (Test-Path $path) {
    Write-Host "Removing stale frontend build lock $path"
    Remove-Item -Path $path -Force -ErrorAction SilentlyContinue
  }
}

function Cleanup-FrontendTypecheckState {
  $path = Join-Path $repoRoot "frontend/tsconfig.tsbuildinfo"
  if (Test-Path $path) {
    Write-Host "Removing stale frontend typecheck cache $path"
    Remove-Item -Path $path -Force -ErrorAction SilentlyContinue
  }
}

function Stop-ManagedFrontendOnPort {
  param([int]$Port)

  $portOwner = Get-PortOwnerInfo -Port $Port
  if (-not $portOwner) {
    return $false
  }

  $commandLine = [string]$portOwner.command_line
  $isRepoManaged = Test-IsRepoManagedFrontendCommandLine -CommandLine $commandLine
  if (-not $isRepoManaged) {
    return $false
  }

  Write-Host "Stopping stale repo-managed frontend on port $Port..."
  taskkill.exe /PID $portOwner.pid /T /F | Out-Null
  Stop-Process -Id $portOwner.pid -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 2
  return $true
}

Push-Location $repoRoot
try {
  if (-not (Test-Path "backend/.venv/Scripts/python.exe")) {
    throw "Backend virtual environment not found. Run scripts/bootstrap.ps1 first."
  }
  if (-not (Test-Path $nextCli)) {
    throw "Next.js CLI not found. Run scripts/bootstrap.ps1 first."
  }
  $backendPython = (Resolve-Path "backend/.venv/Scripts/python.exe").Path
  $previousModule2TestMode = $env:MODULE2_LLM_TEST_MODE
  $previousModule3TestMode = $env:MODULE3_LLM_TEST_MODE
  $previousModule4Provider = $env:MODULE4_LLM_PROVIDER
  $previousWorkflowAcceptanceMode = $env:WORKFLOW_ACCEPTANCE_MODE
  $previousWorkflowAcceptanceSeed = $env:WORKFLOW_ACCEPTANCE_SEED
  $previousPlaywrightWorkflowAcceptance = $env:PLAYWRIGHT_WORKFLOW_ACCEPTANCE
  $previousRuntimeRoot = $env:AI_REPORT_BUILDER_RUNTIME_ROOT
  $usingFixtureStrategist = $false
  $usingFixtureReportContractPlanner = $false
  $usingFixtureReportWriter = $false
  $module2Provider = if ([string]::IsNullOrWhiteSpace($env:MODULE2_LLM_PROVIDER)) { "" } else { $env:MODULE2_LLM_PROVIDER.Trim().ToLowerInvariant() }
  $module4Provider = if ([string]::IsNullOrWhiteSpace($env:MODULE4_LLM_PROVIDER)) { "" } else { $env:MODULE4_LLM_PROVIDER.Trim().ToLowerInvariant() }
  if ([string]::IsNullOrWhiteSpace($env:MODULE2_LLM_TEST_MODE)) {
    if ([string]::IsNullOrWhiteSpace($module2Provider)) {
      Write-Host "Automated QC baseline uses the fixture strategist for Module 2."
    } else {
      Write-Host "Automated QC baseline uses the fixture strategist for Module 2 instead of the configured provider '$module2Provider'."
    }
    $env:MODULE2_LLM_TEST_MODE = "fixture"
    $usingFixtureStrategist = $true
  }
  if (
    [string]::IsNullOrWhiteSpace($env:MODULE3_LLM_TEST_MODE)
  ) {
    $configuredModule3 = @(
      @(
        $env:MODULE3_LLM_PROVIDER,
        $env:MODULE3_OPENAI_MODEL,
        $env:MODULE3_OLLAMA_MODEL
      ) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    )
    if ($configuredModule3.Count -eq 0) {
      Write-Host "Automated QC baseline uses the fixture report-contract planner for Module 3."
    } else {
      Write-Host "Automated QC baseline uses the fixture report-contract planner for Module 3 instead of the configured live planner settings."
    }
    $env:MODULE3_LLM_TEST_MODE = "fixture"
    $usingFixtureReportContractPlanner = $true
  }
  if ($module4Provider -ne "fixture") {
    if ([string]::IsNullOrWhiteSpace($module4Provider)) {
      Write-Host "Automated QC baseline uses the fixture report writer for Module 4."
    } else {
      Write-Host "Automated QC baseline uses the fixture report writer for Module 4 instead of the configured provider '$module4Provider'."
    }
    $env:MODULE4_LLM_PROVIDER = "fixture"
    $usingFixtureReportWriter = $true
  }

  Write-Host "Exporting JSON schemas and TypeScript types..."
  npm.cmd run contracts:generate
  if ($LASTEXITCODE -ne 0) {
    throw "Contract generation failed."
  }

  Write-Host "Running backend tests..."
  & "backend/.venv/Scripts/python.exe" -m pytest backend/tests -q
  if ($LASTEXITCODE -ne 0) {
    throw "Backend tests failed."
  }

  Write-Host "Running frontend lint..."
  npm.cmd --prefix frontend run lint
  if ($LASTEXITCODE -ne 0) {
    throw "Frontend lint failed."
  }

  Cleanup-FrontendTypecheckState

  Write-Host "Running frontend typecheck..."
  npm.cmd --prefix frontend run typecheck
  if ($LASTEXITCODE -ne 0) {
    throw "Frontend typecheck failed."
  }

  $selection = Get-TestBackendSelection
  $backendPort = [int]$selection.Port
  $reuseBackend = [bool]$selection.Reuse
  $forceFreshBackend = $usingFixtureStrategist -or $usingFixtureReportContractPlanner -or $usingFixtureReportWriter
  if ($forceFreshBackend -and $reuseBackend) {
    if (Stop-ManagedProcessOnPort -Port $backendPort) {
      Write-Host "Fixture-backed automated QC requires a fresh backend. Restarting the repo-managed backend on port $backendPort instead of reusing it."
      $reuseBackend = $false
    }
  }
  if ($forceFreshBackend -and $reuseBackend) {
    $isolatedPort = $null
    foreach ($candidatePort in @(8010, 8011, 8020, 8030)) {
      if (-not (Get-PortOwnerInfo -Port $candidatePort)) {
        $isolatedPort = $candidatePort
        break
      }
    }
    if ($null -eq $isolatedPort) {
      throw "Fixture-backed automated QC requires an isolated backend process, but no fallback port was available."
    }
    Write-Host "Fixture-backed automated QC requires an isolated backend process. Starting a fresh backend on port $isolatedPort instead of reusing port $backendPort."
    $backendPort = [int]$isolatedPort
    $reuseBackend = $false
  }
  $backendHealthUrl = "http://127.0.0.1:$backendPort/api/health"
  $apiBaseUrl = "http://127.0.0.1:$backendPort"
  $env:NEXT_PUBLIC_API_BASE_URL = $apiBaseUrl
  $env:API_BASE_URL = $apiBaseUrl

  Stop-StaleRepoFrontendProcesses
  Cleanup-FrontendBuildState

  Write-Host "Building frontend..."
  npm.cmd --prefix frontend run build
  if ($LASTEXITCODE -ne 0) {
    throw "Frontend build failed."
  }

  $backendProcess = $null
  $frontendProcess = $null
  $frontendPort = $preferredFrontendPort
  $frontendLogDir = Join-Path $repoRoot "tmp/run-tests"
  $isolatedRuntimeRoot = Join-Path $frontendLogDir "runtime"
  $backendStdoutLog = Join-Path $frontendLogDir "backend.stdout.log"
  $backendStderrLog = Join-Path $frontendLogDir "backend.stderr.log"
  $frontendStdoutLog = Join-Path $frontendLogDir "frontend.stdout.log"
  $frontendStderrLog = Join-Path $frontendLogDir "frontend.stderr.log"

  try {
    if ($reuseBackend) {
      Write-Host "Reusing existing compatible backend on $backendHealthUrl"
    } else {
      if (Test-Path $isolatedRuntimeRoot) {
        Remove-Item -LiteralPath $isolatedRuntimeRoot -Recurse -Force -ErrorAction SilentlyContinue
      }
      New-Item -ItemType Directory -Path $frontendLogDir -Force | Out-Null
      $env:AI_REPORT_BUILDER_RUNTIME_ROOT = $isolatedRuntimeRoot
      Write-Host "Starting backend for Playwright smoke tests on port $backendPort..."
      $backendProcess = Start-Process $backendPython -WorkingDirectory $repoRoot -ArgumentList @(
        "-m",
        "uvicorn",
        "app.main:app",
        "--app-dir",
        "backend",
        "--host",
        "127.0.0.1",
        "--port",
        "$backendPort"
      ) -RedirectStandardOutput $backendStdoutLog -RedirectStandardError $backendStderrLog -PassThru
    }

    $deadline = (Get-Date).AddSeconds(45)
    do {
      Start-Sleep -Milliseconds 750
      if (Test-BackendCompatible -Port $backendPort) {
        break
      }
    } while ((Get-Date) -lt $deadline)

    if (-not (Test-BackendCompatible -Port $backendPort)) {
      throw "Backend failed to become compatible with the report flow before Playwright execution on port $backendPort."
    }

    Stop-StaleRepoFrontendProcesses
    Stop-ManagedFrontendOnPort -Port $frontendPort | Out-Null
    Cleanup-FrontendDevState
    $frontendPortDeadline = (Get-Date).AddSeconds(10)
    do {
      $frontendPortOwner = Get-PortOwnerInfo -Port $frontendPort
      if (-not $frontendPortOwner) {
        break
      }

      if ($frontendPortOwner.pid -and $frontendPortOwner.pid -ne 0 -and (Test-IsRepoManagedFrontendCommandLine -CommandLine ([string]$frontendPortOwner.command_line))) {
        Stop-ManagedFrontendOnPort -Port $frontendPort | Out-Null
      }
      Start-Sleep -Milliseconds 750
    } while ((Get-Date) -lt $frontendPortDeadline)

    $frontendPortOwner = Get-PortOwnerInfo -Port $frontendPort
    if ($frontendPortOwner) {
      $fallbackFrontendPort = $null
      foreach ($candidatePort in @(3101, 3102, 3103, 3104, 3105, 3110)) {
        if (-not (Get-PortOwnerInfo -Port $candidatePort)) {
          $fallbackFrontendPort = $candidatePort
          break
        }
      }

      if ($null -eq $fallbackFrontendPort) {
        throw "Frontend port $frontendPort is occupied by $(Format-PortOwner -PortOwner $frontendPortOwner), and no fallback frontend port was available."
      }

      Write-Host "Frontend port $frontendPort is occupied by $(Format-PortOwner -PortOwner $frontendPortOwner). Using fallback frontend port $fallbackFrontendPort for verification."
      $frontendPort = $fallbackFrontendPort
    }

    New-Item -ItemType Directory -Path $frontendLogDir -Force | Out-Null
    Write-Host "Starting frontend for Playwright smoke tests on http://127.0.0.1:$frontendPort..."
    $frontendProcess = Start-Process $nodeExe -WorkingDirectory (Join-Path $repoRoot "frontend") -ArgumentList @(
      ('"{0}"' -f $nextCli),
      "start",
      "--hostname",
      "127.0.0.1",
      "--port",
      "$frontendPort"
    ) -RedirectStandardOutput $frontendStdoutLog -RedirectStandardError $frontendStderrLog -PassThru

    $frontendDeadline = (Get-Date).AddSeconds(60)
    do {
      Start-Sleep -Milliseconds 750
      if (Test-FrontendReachable -Port $frontendPort) {
        break
      }
    } while ((Get-Date) -lt $frontendDeadline)

    if (-not (Test-FrontendReachable -Port $frontendPort)) {
      throw "Frontend failed to become reachable on port $frontendPort. See $frontendStdoutLog and $frontendStderrLog."
    }

    try {
      Invoke-WebRequest -Uri "http://127.0.0.1:$frontendPort/reference" -Method Get -TimeoutSec 5 -UseBasicParsing | Out-Null
    } catch {
      throw "Frontend warmup failed after startup on port $frontendPort. See $frontendStdoutLog and $frontendStderrLog."
    }

    Write-Host "Running Playwright smoke tests against $apiBaseUrl..."
    $env:WORKFLOW_ACCEPTANCE_MODE = "true"
    if ([string]::IsNullOrWhiteSpace($env:WORKFLOW_ACCEPTANCE_SEED)) {
      $env:WORKFLOW_ACCEPTANCE_SEED = "20260405"
    }
    $env:PLAYWRIGHT_WORKFLOW_ACCEPTANCE = "true"
    $env:PLAYWRIGHT_API_BASE_URL = $apiBaseUrl
    $env:PLAYWRIGHT_FRONTEND_PORT = "$frontendPort"
    $env:PLAYWRIGHT_REUSE_EXISTING_SERVER = "true"
    $env:NEXT_PUBLIC_API_BASE_URL = $apiBaseUrl
    $env:API_BASE_URL = $apiBaseUrl
    npm.cmd --prefix frontend run test:e2e -- --retries=1
    if ($LASTEXITCODE -ne 0) {
      throw "Playwright smoke tests failed."
    }
  } finally {
    Remove-Item Env:PLAYWRIGHT_API_BASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:PLAYWRIGHT_FRONTEND_PORT -ErrorAction SilentlyContinue
    Remove-Item Env:PLAYWRIGHT_REUSE_EXISTING_SERVER -ErrorAction SilentlyContinue
    Remove-Item Env:NEXT_PUBLIC_API_BASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:API_BASE_URL -ErrorAction SilentlyContinue
    if ($null -eq $previousRuntimeRoot) {
      Remove-Item Env:AI_REPORT_BUILDER_RUNTIME_ROOT -ErrorAction SilentlyContinue
    } else {
      $env:AI_REPORT_BUILDER_RUNTIME_ROOT = $previousRuntimeRoot
    }
    if ($null -eq $previousWorkflowAcceptanceMode) {
      Remove-Item Env:WORKFLOW_ACCEPTANCE_MODE -ErrorAction SilentlyContinue
    } else {
      $env:WORKFLOW_ACCEPTANCE_MODE = $previousWorkflowAcceptanceMode
    }
    if ($null -eq $previousWorkflowAcceptanceSeed) {
      Remove-Item Env:WORKFLOW_ACCEPTANCE_SEED -ErrorAction SilentlyContinue
    } else {
      $env:WORKFLOW_ACCEPTANCE_SEED = $previousWorkflowAcceptanceSeed
    }
    if ($null -eq $previousPlaywrightWorkflowAcceptance) {
      Remove-Item Env:PLAYWRIGHT_WORKFLOW_ACCEPTANCE -ErrorAction SilentlyContinue
    } else {
      $env:PLAYWRIGHT_WORKFLOW_ACCEPTANCE = $previousPlaywrightWorkflowAcceptance
    }
    if ($backendProcess -and -not $backendProcess.HasExited) {
      Stop-Process -Id $backendProcess.Id -Force
    }
    if ($frontendProcess -and -not $frontendProcess.HasExited) {
      Stop-Process -Id $frontendProcess.Id -Force -ErrorAction SilentlyContinue
    }
    Stop-ManagedFrontendOnPort -Port $frontendPort | Out-Null
  }
} finally {
  if ($usingFixtureStrategist) {
    if ($null -eq $previousModule2TestMode) {
      Remove-Item Env:MODULE2_LLM_TEST_MODE -ErrorAction SilentlyContinue
    } else {
      $env:MODULE2_LLM_TEST_MODE = $previousModule2TestMode
    }
  }
  if ($usingFixtureReportContractPlanner) {
    if ($null -eq $previousModule3TestMode) {
      Remove-Item Env:MODULE3_LLM_TEST_MODE -ErrorAction SilentlyContinue
    } else {
      $env:MODULE3_LLM_TEST_MODE = $previousModule3TestMode
    }
  }
  if ($usingFixtureReportWriter) {
    if ($null -eq $previousModule4Provider) {
      Remove-Item Env:MODULE4_LLM_PROVIDER -ErrorAction SilentlyContinue
    } else {
      $env:MODULE4_LLM_PROVIDER = $previousModule4Provider
    }
  }
  Pop-Location
}
