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
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$bundleDir = Join-Path $repoRoot "output/acceptance/$timestamp"
$backendLog = Join-Path $bundleDir "backend.log"
$backendErrorLog = Join-Path $bundleDir "backend.stderr.log"
$fixtureEvalPath = Join-Path $bundleDir "fixture-evaluation.json"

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
    $inUse = Get-NetTCPConnection -LocalPort $candidate -ErrorAction SilentlyContinue | Select-Object -First 1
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

Push-Location $repoRoot
$backendProcess = $null
$previousEnv = $null
try {
  if (-not (Test-Path $backendPython)) {
    throw "Backend virtual environment not found. Run scripts/bootstrap.ps1 first."
  }

  New-Item -ItemType Directory -Path $bundleDir -Force | Out-Null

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
    PLAYWRIGHT_FRONTEND_PORT = $env:PLAYWRIGHT_FRONTEND_PORT
    PLAYWRIGHT_API_BASE_URL = $env:PLAYWRIGHT_API_BASE_URL
    PLAYWRIGHT_REUSE_EXISTING_SERVER = $env:PLAYWRIGHT_REUSE_EXISTING_SERVER
    WORKFLOW_ACCEPTANCE_MODE = $env:WORKFLOW_ACCEPTANCE_MODE
    WORKFLOW_ACCEPTANCE_OUTPUT_DIR = $env:WORKFLOW_ACCEPTANCE_OUTPUT_DIR
    WORKFLOW_ACCEPTANCE_SCENARIO_IDS = $env:WORKFLOW_ACCEPTANCE_SCENARIO_IDS
    WORKFLOW_ACCEPTANCE_TARGET_SUGGESTIONS = $env:WORKFLOW_ACCEPTANCE_TARGET_SUGGESTIONS
    WORKFLOW_ACCEPTANCE_MODE_DIVERGENCE_SCENARIO_ID = $env:WORKFLOW_ACCEPTANCE_MODE_DIVERGENCE_SCENARIO_ID
  }

  if ($Mode -eq "fixture") {
    $env:MODULE2_LLM_TEST_MODE = "fixture"
    $env:MODULE3_LLM_TEST_MODE = "fixture"
    $env:MODULE4_LLM_PROVIDER = "fixture"
  } elseif ([string]::IsNullOrWhiteSpace($env:OPENAI_API_KEY)) {
    throw "Live acceptance requires OPENAI_API_KEY. Use fixture mode for deterministic local acceptance."
  }

  $env:PLAYWRIGHT_FRONTEND_PORT = "$frontendPort"
  $env:PLAYWRIGHT_API_BASE_URL = $apiBaseUrl
  $env:PLAYWRIGHT_REUSE_EXISTING_SERVER = "false"
  $env:WORKFLOW_ACCEPTANCE_MODE = $Mode
  $env:WORKFLOW_ACCEPTANCE_OUTPUT_DIR = $bundleDir
  $env:WORKFLOW_ACCEPTANCE_SCENARIO_IDS = ($ScenarioId | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }) -join ","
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
  & npm.cmd --prefix frontend run build
  if ($LASTEXITCODE -ne 0) {
    throw "Frontend build failed before workflow acceptance."
  }

  $playwrightArgs = @(
    "--prefix", "frontend",
    "run", "test:e2e", "--",
    "--workers=1",
    "e2e/workflow-acceptance.spec.ts"
  )

  $playwrightExitCode = 0
  try {
    & npm.cmd @playwrightArgs
    $playwrightExitCode = $LASTEXITCODE
  } finally {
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

  if ($playwrightExitCode -ne 0) {
    throw "Workflow acceptance failed. Review artifacts under $bundleDir."
  }
  if ($fixtureEvaluationFailed) {
    throw "$fixtureEvaluationMessage Review artifacts under $bundleDir."
  }

  Write-Host "Workflow acceptance artifacts written to $bundleDir"
} finally {
  if ($backendProcess -and -not $backendProcess.HasExited) {
    Stop-Process -Id $backendProcess.Id -Force -ErrorAction SilentlyContinue
  }

  if ($previousEnv) {
    foreach ($entry in $previousEnv.GetEnumerator()) {
      Set-Or-ClearEnv -Name $entry.Key -Value $entry.Value
    }
  }

  Pop-Location
}
