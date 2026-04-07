param(
  [ValidateSet("fixture", "live", "extended")]
  [string]$Mode = "fixture",
  [string[]]$ScenarioId = @(),
  [switch]$OpenIndex
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
  $PSNativeCommandUseErrorActionPreference = $false
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$backendPython = Join-Path $repoRoot "backend/.venv/Scripts/python.exe"
$nodeExe = (Get-Command "node" -ErrorAction Stop).Source
$playwrightCli = Join-Path $repoRoot "frontend/node_modules/@playwright/test/cli.js"
$nextCli = Join-Path $repoRoot "frontend/node_modules/next/dist/bin/next"
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$bundleDir = if ([string]::IsNullOrWhiteSpace($env:WORKFLOW_ACCEPTANCE_OUTPUT_DIR)) {
  Join-Path $repoRoot "output/acceptance/$timestamp"
} else {
  [System.IO.Path]::GetFullPath($env:WORKFLOW_ACCEPTANCE_OUTPUT_DIR)
}
$backendLog = Join-Path $bundleDir "backend.log"
$backendErrorLog = Join-Path $bundleDir "backend.stderr.log"
$frontendLog = Join-Path $bundleDir "frontend.log"
$frontendErrorLog = Join-Path $bundleDir "frontend.stderr.log"
$playwrightLog = Join-Path $bundleDir "playwright.log"
$playwrightErrorLog = Join-Path $bundleDir "playwright.stderr.log"
$fixtureEvalPath = Join-Path $bundleDir "fixture-evaluation.json"
$acceptanceRuntimeRoot = Join-Path $bundleDir "runtime"

function Get-SelectedScenarioManifests {
  param(
    [string]$ScenarioDir,
    [string]$Mode,
    [string[]]$ScenarioIds
  )

  $selectedScenarioIds = @($ScenarioIds | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
  $manifests = Get-ChildItem -Path $ScenarioDir -Filter *.json -File -ErrorAction Stop
  $scopedManifests = @(
    foreach ($manifest in $manifests) {
      $payload = Get-Content -Path $manifest.FullName -Raw | ConvertFrom-Json
      $packs = @($payload.packs | ForEach-Object { [string]$_ })
      if ($packs -contains $Mode) {
        $payload
      }
    }
  )

  if ($selectedScenarioIds.Count -eq 0) {
    return $scopedManifests
  }

  return @(
    $scopedManifests | Where-Object { $selectedScenarioIds -contains [string]$_.scenario_id }
  )
}

function Get-FixtureEvaluationPlan {
  param(
    [Object[]]$ScenarioManifests
  )

  if (-not $ScenarioManifests -or $ScenarioManifests.Count -eq 0) {
    return @{
      ShouldRun = $false
      DatasetIds = @()
      Reason = "No acceptance scenarios were selected for this pack."
    }
  }

  $demoDatasetIds = @(
    $ScenarioManifests |
      Where-Object { $_.source.mode -eq "demo" } |
      ForEach-Object { [string]$_.source.dataset_id } |
      Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
      Sort-Object -Unique
  )

  if ($demoDatasetIds.Count -eq 0) {
    return @{
      ShouldRun = $false
      DatasetIds = @()
      Reason = "Selected acceptance scenarios are upload-only, so fixture dataset evaluation was skipped."
    }
  }

  return @{
    ShouldRun = $true
    DatasetIds = $demoDatasetIds
    Reason = "Scoped fixture evaluation to acceptance demo datasets."
  }
}

function Write-FixtureEvaluationSkipSummary {
  param(
    [string]$OutputPath,
    [string]$Reason
  )

  $payload = [ordered]@{
    title = "EvaluationResults"
    suite_name = "fixture_report_runtime"
    generated_at = [DateTimeOffset]::UtcNow.ToString("o")
    outcomes = @()
    summary = @($Reason)
  }
  $payload | ConvertTo-Json -Depth 8 | Set-Content -Path $OutputPath -Encoding UTF8
}

function Test-PassedAcceptanceSummary {
  param([string]$SummaryPath)

  if (-not (Test-Path $SummaryPath)) {
    return $false
  }

  try {
    $summary = Get-Content -Path $SummaryPath -Raw | ConvertFrom-Json
  } catch {
    return $false
  }

  if ($null -eq $summary) {
    return $false
  }

  $scenarioCount = if ($null -ne $summary.scenario_count) { [int]$summary.scenario_count } else { @($summary.scenarios).Count }
  $passedCount = if ($null -ne $summary.passed_count) { [int]$summary.passed_count } else { 0 }
  $blockedCount = if ($null -ne $summary.blocked_count) { [int]$summary.blocked_count } else { 0 }
  $failedCount = if ($null -ne $summary.failed_count) { [int]$summary.failed_count } else { 0 }

  return ($scenarioCount -gt 0 -and $passedCount -eq $scenarioCount -and $blockedCount -eq 0 -and $failedCount -eq 0)
}

function Get-ScenarioDatasetFilter {
  param(
    [Object[]]$ScenarioManifests
  )

  if (-not $ScenarioManifests -or $ScenarioManifests.Count -eq 0) {
    return @()
  }

  return @(
    $ScenarioManifests |
      Where-Object { $_.source.mode -eq "demo" } |
      ForEach-Object { [string]$_.source.dataset_id } |
      Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
      Sort-Object -Unique
  )
}

function Get-FreeTcpPort {
  param([int[]]$CandidatePorts)

  foreach ($candidate in $CandidatePorts) {
    $inUse = Get-NetTCPConnection -LocalPort $candidate -ErrorAction SilentlyContinue | Where-Object {
      $_.OwningProcess -gt 0
    } | Select-Object -First 1
    if (-not $inUse) {
      return $candidate
    }
  }

  throw "No free TCP port was available from: $($CandidatePorts -join ', ')"
}

function Set-Or-ClearEnv {
  param(
    [string]$Name,
    [AllowNull()][string]$Value
  )

  if ([string]::IsNullOrEmpty($Value)) {
    Remove-Item "Env:$Name" -ErrorAction SilentlyContinue
  } else {
    Set-Item "Env:$Name" $Value
  }
}

function Test-HttpUrlAvailable {
  param(
    [string]$Url,
    [int]$TimeoutSeconds = 3
  )

  $uri = [System.Uri]$Url
  $client = [System.Net.Sockets.TcpClient]::new()
  try {
    $connectResult = $client.BeginConnect($uri.Host, $uri.Port, $null, $null)
    if (-not $connectResult.AsyncWaitHandle.WaitOne([TimeSpan]::FromSeconds($TimeoutSeconds))) {
      return [pscustomobject]@{
        ok = $false
        status_code = $null
        error = "Timed out connecting to $($uri.Host):$($uri.Port)."
      }
    }
    $client.EndConnect($connectResult) | Out-Null
    return [pscustomobject]@{
      ok = $client.Connected
      status_code = if ($client.Connected) { 200 } else { $null }
    }
  } catch {
    return [pscustomobject]@{
      ok = $false
      status_code = $null
      error = $_.Exception.Message
    }
  } finally {
    $client.Dispose()
  }
}

function Remove-RepoArtifact {
  param([string]$Path)

  if (-not (Test-Path $Path)) {
    return
  }

  $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
  if ($item -and $item.PSIsContainer) {
    Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction SilentlyContinue
  } else {
    Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
  }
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

function Stop-ManagedProcessOnPort {
  param(
    [int]$Port,
    [string]$Label
  )

  $connection = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue | Where-Object {
    $_.OwningProcess -gt 0
  } | Select-Object -First 1
  if (-not $connection) {
    return $false
  }

  $process = Get-CimInstance Win32_Process -Filter ("ProcessId = {0}" -f $connection.OwningProcess) -ErrorAction SilentlyContinue
  $commandLine = if ($process) { [string]$process.CommandLine } else { "" }
  $matchesRepoManagedCommand = $commandLine -like "*$repoRoot*" -and (
    $commandLine -like "*run-backend.ps1*" -or
    $commandLine -like "*app.main:app*" -or
    $commandLine -like "*uvicorn*" -or
    (Test-IsRepoManagedFrontendCommandLine -CommandLine $commandLine)
  )
  $matchesAcceptanceBackend = $Label -eq "backend" -and $Port -ge 8010 -and $Port -le 8025 -and (
    $commandLine -like "*app.main:app*" -or
    $commandLine -like "*uvicorn*"
  )
  $isRepoManaged = $matchesRepoManagedCommand -or $matchesAcceptanceBackend

  if (-not $isRepoManaged) {
    return $false
  }

  Stop-Process -Id $connection.OwningProcess -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 2
  Write-Host ("Stopped stale repo-managed {0} on port {1}: {2}" -f $Label, $Port, (Format-PortOwner -PortOwner ([pscustomobject]@{
    pid = $connection.OwningProcess
    process_name = if ($process) { $process.Name } else { "unknown" }
    command_line = $commandLine
  })))
  return $true
}

function Stop-StaleRepoBackendProcesses {
  $stopped = 0
  foreach ($candidatePort in ((@(8000) + (8010..8025) + @(8030)) | Select-Object -Unique)) {
    if (Stop-ManagedProcessOnPort -Port $candidatePort -Label "backend") {
      $stopped++
    }
  }

  $candidateProcesses = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $commandLine = [string]$_.CommandLine
    $commandLine -like "*$repoRoot*" -and (
      $commandLine -like "*run-backend.ps1*" -or
      $commandLine -like "*app.main:app*" -or
      $commandLine -like "*uvicorn*"
    )
  }

  foreach ($process in $candidateProcesses) {
    if ($process.ProcessId -and $process.ProcessId -ne 0) {
      Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
      $stopped++
    }
  }

  if ($stopped -gt 0) {
    Start-Sleep -Seconds 2
    Write-Host "Stopped $stopped stale repo-managed backend process(es) before acceptance startup."
  }
}

function Stop-StaleRepoFrontendProcesses {
  $candidateProcesses = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $commandLine = [string]$_.CommandLine
    if ($_.Name -eq "cmd.exe") {
      return $commandLine -like "*next build*" -or
        $commandLine -like "*next dev*" -or
        $commandLine -like "*next start*" -or
        $commandLine -like "*run build*" -or
        $commandLine -like "*start-server.js*"
    }

    Test-IsRepoManagedFrontendCommandLine -CommandLine $commandLine
  }

  $stopped = 0
  foreach ($process in $candidateProcesses) {
    if ($process.ProcessId -and $process.ProcessId -ne 0) {
      Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
      $stopped++
    }
  }

  if ($stopped -gt 0) {
    Start-Sleep -Seconds 2
    Write-Host "Stopped $stopped stale repo-managed frontend process(es) before acceptance startup."
  }
}

function Stop-StaleRepoAcceptanceProcesses {
  $candidateProcesses = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $commandLine = [string]$_.CommandLine
    if ($_.Name -eq "node.exe") {
      return (
        $commandLine -like "*@playwright\\test\\cli.js*" -or
        $commandLine -like "*playwright\\lib\\common\\process.js*" -or
        $commandLine -like "*workflow-acceptance.spec.ts*"
      )
    }

    if ($_.Name -eq "cmd.exe") {
      return $commandLine -like "*run test:e2e*" -or
        $commandLine -like "*playwright test*" -or
        $commandLine -like "*workflow-acceptance.spec.ts*"
    }

    if ($_.Name -eq "chrome-headless-shell.exe") {
      return $commandLine -like "*playwright_chromiumdev_profile-*"
    }

    return $false
  }

  $stopped = 0
  foreach ($process in $candidateProcesses) {
    if ($process.ProcessId -and $process.ProcessId -ne 0) {
      Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
      $stopped++
    }
  }

  if ($stopped -gt 0) {
    Start-Sleep -Seconds 2
    Write-Host "Stopped $stopped stale repo-managed acceptance process(es) before acceptance startup."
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
  $buildRoot = Join-Path $repoRoot "frontend/.next"
  if (Test-Path $buildRoot) {
    Write-Host "Removing stale frontend build artifact $buildRoot"
    Remove-Item -Path $buildRoot -Recurse -Force -ErrorAction SilentlyContinue
  }
  $buildLock = Join-Path $repoRoot "frontend/.next/lock"
  if (Test-Path $buildLock) {
    Write-Host "Removing stale frontend build lock $buildLock"
    Remove-Item -Path $buildLock -Force -ErrorAction SilentlyContinue
  }
}

function Cleanup-FrontendTypecheckState {
  $path = Join-Path $repoRoot "frontend/tsconfig.tsbuildinfo"
  if (Test-Path $path) {
    Write-Host "Removing stale frontend typecheck cache $path"
    Remove-Item -Path $path -Force -ErrorAction SilentlyContinue
  }
}

function Invoke-AcceptanceFrontendBuild {
  for ($attempt = 1; $attempt -le 2; $attempt++) {
    Cleanup-FrontendTypecheckState
    & npm.cmd --prefix frontend run build
    if ($LASTEXITCODE -eq 0) {
      return
    }

    if ($attempt -ge 2) {
      throw "Frontend build failed before workflow acceptance."
    }

    Write-Host "Frontend build failed before workflow acceptance. Retrying once after frontend cleanup..." -ForegroundColor Yellow
    Stop-StaleRepoAcceptanceProcesses
    Stop-StaleRepoFrontendProcesses
    Cleanup-FrontendBuildState
    Cleanup-FrontendTypecheckState
    Start-Sleep -Seconds 2
  }
}

function Get-ScenarioRunList {
  param([string[]]$ScenarioIds)

  $selected = @(
    @($ScenarioIds) |
      ForEach-Object { [string]$_ } |
      ForEach-Object { $_ -split "," } |
      ForEach-Object { $_.Trim() } |
      Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
  )

  if ($selected.Count -gt 0) {
    return $selected
  }

  return @("")
}

function Test-LocalDemoRuntimeRequested {
  $preset = if ([string]::IsNullOrWhiteSpace($env:LAUNCHER_AI_PRESET)) { "" } else { $env:LAUNCHER_AI_PRESET.Trim().ToLowerInvariant() }
  if ($preset -in @("local_fast_fallback", "local_best_quality", "local_ollama")) {
    return $true
  }

  $providers = @(
    @(
      $env:MODULE2_LLM_PROVIDER,
      $env:MODULE3_LLM_PROVIDER,
      $env:MODULE4_LLM_PROVIDER
    ) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
  )

  if ($providers.Count -eq 0) {
    return $false
  }

  foreach ($provider in $providers) {
    if ([string]$provider.Trim().ToLowerInvariant() -ne "ollama") {
      return $false
    }
  }

  return $true
}

Push-Location $repoRoot
$backendProcess = $null
$frontendProcess = $null
$playwrightProcess = $null
$previousEnv = $null
try {
  if (-not (Test-Path $backendPython)) {
    throw "Backend virtual environment not found. Run scripts/bootstrap.ps1 first."
  }
  if (-not (Test-Path $playwrightCli)) {
    throw "Playwright CLI not found. Run scripts/bootstrap.ps1 first."
  }
  if (-not (Test-Path $nextCli)) {
    throw "Next.js CLI not found. Run scripts/bootstrap.ps1 first."
  }

  Remove-RepoArtifact -Path $bundleDir
  New-Item -ItemType Directory -Path $bundleDir -Force | Out-Null
  Remove-RepoArtifact -Path $acceptanceRuntimeRoot
  New-Item -ItemType Directory -Path $acceptanceRuntimeRoot -Force | Out-Null

  Stop-StaleRepoBackendProcesses
  Stop-StaleRepoFrontendProcesses
  Stop-StaleRepoAcceptanceProcesses
  Cleanup-FrontendDevState
  Cleanup-FrontendBuildState
  Cleanup-FrontendTypecheckState

  $backendPort = Get-FreeTcpPort -CandidatePorts (8012..8025)
  $frontendPort = Get-FreeTcpPort -CandidatePorts (3102..3120)
  $apiBaseUrl = "http://127.0.0.1:$backendPort"
  $scenarioDir = Join-Path $repoRoot "fixtures/acceptance-scenarios"
  $selectedScenarioManifests = Get-SelectedScenarioManifests -ScenarioDir $scenarioDir -Mode $Mode -ScenarioIds $ScenarioId
  $fixtureEvalPlan = Get-FixtureEvaluationPlan -ScenarioManifests $selectedScenarioManifests
  $fixtureDatasetFilter = Get-ScenarioDatasetFilter -ScenarioManifests $selectedScenarioManifests
  $fixtureEvaluationFailed = $false
  $fixtureEvaluationMessage = $null
  $playwrightExitCode = 0

  $previousEnv = @{
    MODULE2_LLM_TEST_MODE = $env:MODULE2_LLM_TEST_MODE
    MODULE3_LLM_TEST_MODE = $env:MODULE3_LLM_TEST_MODE
    MODULE4_LLM_PROVIDER = $env:MODULE4_LLM_PROVIDER
    API_BASE_URL = $env:API_BASE_URL
    NEXT_PUBLIC_API_BASE_URL = $env:NEXT_PUBLIC_API_BASE_URL
    PORT = $env:PORT
    PLAYWRIGHT_FRONTEND_PORT = $env:PLAYWRIGHT_FRONTEND_PORT
    PLAYWRIGHT_API_BASE_URL = $env:PLAYWRIGHT_API_BASE_URL
    PLAYWRIGHT_REUSE_EXISTING_SERVER = $env:PLAYWRIGHT_REUSE_EXISTING_SERVER
    WORKFLOW_ACCEPTANCE_MODE = $env:WORKFLOW_ACCEPTANCE_MODE
    WORKFLOW_ACCEPTANCE_SEED = $env:WORKFLOW_ACCEPTANCE_SEED
    WORKFLOW_ACCEPTANCE_OUTPUT_DIR = $env:WORKFLOW_ACCEPTANCE_OUTPUT_DIR
    WORKFLOW_ACCEPTANCE_SCENARIO_IDS = $env:WORKFLOW_ACCEPTANCE_SCENARIO_IDS
    WORKFLOW_ACCEPTANCE_TARGET_SUGGESTIONS = $env:WORKFLOW_ACCEPTANCE_TARGET_SUGGESTIONS
    WORKFLOW_ACCEPTANCE_MODE_DIVERGENCE_SCENARIO_ID = $env:WORKFLOW_ACCEPTANCE_MODE_DIVERGENCE_SCENARIO_ID
    AI_REPORT_BUILDER_RUNTIME_ROOT = $env:AI_REPORT_BUILDER_RUNTIME_ROOT
  }

  if ($Mode -eq "fixture") {
    $env:MODULE2_LLM_TEST_MODE = "fixture"
    $env:MODULE3_LLM_TEST_MODE = "fixture"
    $env:MODULE4_LLM_PROVIDER = "fixture"
  } elseif (-not (Test-LocalDemoRuntimeRequested) -and [string]::IsNullOrWhiteSpace($env:OPENAI_API_KEY)) {
    throw "Live acceptance requires OPENAI_API_KEY unless the launch preset is a local Ollama runtime."
  }

  $env:PLAYWRIGHT_FRONTEND_PORT = "$frontendPort"
  $env:PLAYWRIGHT_API_BASE_URL = $apiBaseUrl
  $env:PLAYWRIGHT_REUSE_EXISTING_SERVER = "true"
  $env:API_BASE_URL = $apiBaseUrl
  $env:NEXT_PUBLIC_API_BASE_URL = $apiBaseUrl
  $env:PORT = "$frontendPort"
  $env:WORKFLOW_ACCEPTANCE_MODE = $Mode
  if ([string]::IsNullOrWhiteSpace($env:WORKFLOW_ACCEPTANCE_SEED)) {
    $env:WORKFLOW_ACCEPTANCE_SEED = "20260405"
  }
  $env:WORKFLOW_ACCEPTANCE_OUTPUT_DIR = $bundleDir
  $env:WORKFLOW_ACCEPTANCE_SCENARIO_IDS = ($ScenarioId | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }) -join ","
  $env:AI_REPORT_BUILDER_RUNTIME_ROOT = $acceptanceRuntimeRoot
  if ([string]::IsNullOrWhiteSpace($env:WORKFLOW_ACCEPTANCE_TARGET_SUGGESTIONS)) {
    $env:WORKFLOW_ACCEPTANCE_TARGET_SUGGESTIONS = "4"
  }
  if ([string]::IsNullOrWhiteSpace($env:WORKFLOW_ACCEPTANCE_MODE_DIVERGENCE_SCENARIO_ID)) {
    $env:WORKFLOW_ACCEPTANCE_MODE_DIVERGENCE_SCENARIO_ID = "finance_demo_budget_variance"
  }

  Write-Host "Starting isolated backend on $apiBaseUrl"
  $backendProcess = Start-Process `
    -FilePath $backendPython `
    -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$backendPort") `
    -WorkingDirectory (Join-Path $repoRoot "backend") `
    -RedirectStandardOutput $backendLog `
    -RedirectStandardError $backendErrorLog `
    -PassThru

  $healthUrl = "$apiBaseUrl/api/health"
  $backendReady = $false
  foreach ($attempt in 1..80) {
    Start-Sleep -Milliseconds 750
    try {
      $health = Invoke-RestMethod -Uri $healthUrl -Method Get -TimeoutSec 2
      if ($health.status -eq "ok") {
        $backendReady = $true
        break
      }
    } catch {
      if ($backendProcess.HasExited) {
        break
      }
    }
  }
  if (-not $backendReady) {
    if ($backendProcess.HasExited) {
      throw "Acceptance backend exited before becoming healthy. See $backendLog and $backendErrorLog."
    }
    throw "Acceptance backend did not become healthy in time. See $backendLog and $backendErrorLog."
  }

  if ($Mode -eq "fixture") {
    if (-not $fixtureEvalPlan.ShouldRun) {
      Write-FixtureEvaluationSkipSummary -OutputPath $fixtureEvalPath -Reason $fixtureEvalPlan.Reason
    } else {
      $fixtureArgs = @(".\backend\scripts\run_fixture_evaluation.py", "--output", $fixtureEvalPath)
      foreach ($datasetId in $fixtureEvalPlan.DatasetIds) {
        $fixtureArgs += @("--dataset-id", $datasetId)
      }
      & $backendPython @fixtureArgs
      $fixtureEvalExitCode = $LASTEXITCODE
      if ($fixtureEvalExitCode -ne 0) {
        $fixtureEvaluationFailed = $true
        $fixtureEvaluationMessage = "Fixture evaluation export failed before results could be written."
      } elseif (Test-Path $fixtureEvalPath) {
        try {
          $fixtureEval = Get-Content -Path $fixtureEvalPath -Raw | ConvertFrom-Json
          $failedOutcomes = @($fixtureEval.outcomes | Where-Object { -not $_.passed })
          if ($failedOutcomes.Count -gt 0) {
            $fixtureEvaluationFailed = $true
            $fixtureEvaluationMessage = "Fixture evaluation reported failures for: $(@($failedOutcomes | ForEach-Object { $_.case_id }) -join ', ')"
          }
        } catch {
          $fixtureEvaluationFailed = $true
          $fixtureEvaluationMessage = "Fixture evaluation wrote an unreadable JSON payload."
        }
      } else {
        $fixtureEvaluationFailed = $true
        $fixtureEvaluationMessage = "Fixture evaluation did not produce $fixtureEvalPath."
      }
    }
  }

  Write-Host "Building frontend production bundle for acceptance"
  Invoke-AcceptanceFrontendBuild

  Write-Host "Starting isolated frontend on http://127.0.0.1:$frontendPort"
  $frontendProcess = Start-Process `
    -FilePath $nodeExe `
    -ArgumentList @(('"{0}"' -f $nextCli), "start", "--hostname", "127.0.0.1", "--port", "$frontendPort") `
    -WorkingDirectory (Join-Path $repoRoot "frontend") `
    -RedirectStandardOutput $frontendLog `
    -RedirectStandardError $frontendErrorLog `
    -PassThru

  $frontendReady = $false
  $frontendUrl = "http://127.0.0.1:$frontendPort"
  $frontendHealthUrl = "$frontendUrl/reference"
  foreach ($attempt in 1..80) {
    Start-Sleep -Milliseconds 750
    $frontendProbe = Test-HttpUrlAvailable -Url $frontendHealthUrl -TimeoutSeconds 3
    if ($frontendProbe.ok) {
      $frontendReady = $true
      break
    }
    if ($frontendProcess.HasExited) {
      break
    }
  }
  if (-not $frontendReady) {
    if ($frontendProcess.HasExited) {
      throw "Acceptance frontend exited before becoming healthy. See $frontendLog and $frontendErrorLog."
    }
    throw "Acceptance frontend did not become healthy in time. See $frontendLog and $frontendErrorLog."
  }

  $playwrightScenarioRuns = @(Get-ScenarioRunList -ScenarioIds $ScenarioId)

  $playwrightExitCode = 0
  try {
    Remove-RepoArtifact -Path $playwrightLog
    Remove-RepoArtifact -Path $playwrightErrorLog
    Set-Content -Path $playwrightLog -Value "" -Encoding UTF8
    Set-Content -Path $playwrightErrorLog -Value "" -Encoding UTF8

    foreach ($scenarioRunId in $playwrightScenarioRuns) {
      $scenarioLabel = if ([string]::IsNullOrWhiteSpace($scenarioRunId)) { "all-scenarios" } else { $scenarioRunId }
      $scenarioStdoutLog = if ($playwrightScenarioRuns.Count -eq 1 -and $scenarioLabel -eq "all-scenarios") {
        $playwrightLog
      } else {
        Join-Path $bundleDir ("playwright-{0}.log" -f $scenarioLabel)
      }
      $scenarioStderrLog = if ($playwrightScenarioRuns.Count -eq 1 -and $scenarioLabel -eq "all-scenarios") {
        $playwrightErrorLog
      } else {
        Join-Path $bundleDir ("playwright-{0}.stderr.log" -f $scenarioLabel)
      }

      Remove-RepoArtifact -Path $scenarioStdoutLog
      Remove-RepoArtifact -Path $scenarioStderrLog
      if ([string]::IsNullOrWhiteSpace($scenarioRunId)) {
        Remove-Item Env:WORKFLOW_ACCEPTANCE_SCENARIO_IDS -ErrorAction SilentlyContinue
      } else {
        $env:WORKFLOW_ACCEPTANCE_SCENARIO_IDS = $scenarioRunId
      }

      Write-Host ("Running Playwright acceptance with the local CLI for {0}" -f $scenarioLabel)
      $playwrightProcess = Start-Process `
        -FilePath $nodeExe `
        -ArgumentList @(('"{0}"' -f $playwrightCli), "test", "--workers=1", "e2e/workflow-acceptance.spec.ts") `
        -WorkingDirectory (Join-Path $repoRoot "frontend") `
        -RedirectStandardOutput $scenarioStdoutLog `
        -RedirectStandardError $scenarioStderrLog `
        -PassThru
      $playwrightProcess.WaitForExit()
      $playwrightExitCode = $playwrightProcess.ExitCode

      if ($scenarioStdoutLog -ne $playwrightLog) {
        Add-Content -Path $playwrightLog -Value ("=== {0} ===" -f $scenarioLabel) -Encoding UTF8
        if (Test-Path $scenarioStdoutLog) {
          Get-Content -Path $scenarioStdoutLog | Add-Content -Path $playwrightLog -Encoding UTF8
        }
      }
      if ($scenarioStderrLog -ne $playwrightErrorLog) {
        Add-Content -Path $playwrightErrorLog -Value ("=== {0} ===" -f $scenarioLabel) -Encoding UTF8
        if (Test-Path $scenarioStderrLog) {
          Get-Content -Path $scenarioStderrLog | Add-Content -Path $playwrightErrorLog -Encoding UTF8
        }
      }

      if ($playwrightExitCode -ne 0) {
        break
      }
    }
  } finally {
    $env:WORKFLOW_ACCEPTANCE_SCENARIO_IDS = ($ScenarioId | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }) -join ","
    & $backendPython ".\scripts\build_acceptance_index.py" $bundleDir
    if ($LASTEXITCODE -ne 0) {
      throw "Acceptance index generation failed."
    }
  }

  if ($OpenIndex) {
    $indexPath = Join-Path $bundleDir "index.html"
    if (Test-Path $indexPath) {
      Start-Process $indexPath | Out-Null
    }
  }

  $acceptanceSummaryPath = Join-Path $bundleDir "acceptance-summary.json"
  if ($playwrightExitCode -ne 0 -and (Test-PassedAcceptanceSummary -SummaryPath $acceptanceSummaryPath)) {
    Write-Host "Playwright exited non-zero, but the acceptance summary is passed. Continuing with the written summary as source of truth." -ForegroundColor Yellow
    $playwrightExitCode = 0
  }

  if ($playwrightExitCode -ne 0) {
    throw "Workflow acceptance failed. Review artifacts under $bundleDir."
  }
  if ($fixtureEvaluationFailed) {
    throw "$fixtureEvaluationMessage Review artifacts under $bundleDir."
  }

  Write-Host "Workflow acceptance artifacts written to $bundleDir"
} finally {
  Stop-StaleRepoAcceptanceProcesses
  Stop-StaleRepoFrontendProcesses
  if ($frontendProcess -and -not $frontendProcess.HasExited) {
    Stop-Process -Id $frontendProcess.Id -Force -ErrorAction SilentlyContinue
  }
  if ($backendProcess -and -not $backendProcess.HasExited) {
    Stop-Process -Id $backendProcess.Id -Force -ErrorAction SilentlyContinue
  }
  if ($playwrightProcess -and -not $playwrightProcess.HasExited) {
    Stop-Process -Id $playwrightProcess.Id -Force -ErrorAction SilentlyContinue
  }

  if ($previousEnv) {
    foreach ($entry in $previousEnv.GetEnumerator()) {
      Set-Or-ClearEnv -Name $entry.Key -Value $entry.Value
    }
  }

  Pop-Location
}
