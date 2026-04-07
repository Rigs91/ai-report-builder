[CmdletBinding()]
param(
  [string[]]$ScenarioId = @(
    "hc_showcase_payer_balance_denial",
    "hc_upload_wait_by_patient_segment"
  )
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
  $PSNativeCommandUseErrorActionPreference = $false
}

$ExpectedDemoScenarioIds = @(
  "hc_showcase_payer_balance_denial",
  "hc_upload_wait_by_patient_segment"
)
$LocalBestQualityModels = [ordered]@{
  module2 = "qwen2.5:14b"
  module3 = "qwen2.5:14b"
  module4 = "qwen2.5:32b"
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$bundleRoot = Join-Path $repoRoot "output/demo-signoff/$timestamp"
$logsDir = Join-Path $bundleRoot "logs"
$fixtureBundleDir = Join-Path $bundleRoot "fixture-acceptance"
$liveBundleDir = Join-Path $bundleRoot "live-local-acceptance"
$demoLogPath = Join-Path $logsDir "demo-signoff.log"
$bundleSummaryPath = Join-Path $bundleRoot "demo-signoff-summary.json"

function Set-Or-ClearEnv {
  param(
    [string]$Name,
    [AllowNull()][string]$Value
  )

  if ([string]::IsNullOrWhiteSpace($Value)) {
    Remove-Item "Env:$Name" -ErrorAction SilentlyContinue
  } else {
    Set-Item "Env:$Name" $Value
  }
}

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

function Stop-ManagedProcessOnPort {
  param(
    [int]$Port,
    [ValidateSet("backend", "frontend")][string]$Label
  )

  $portOwner = Get-PortOwnerInfo -Port $Port
  if (-not $portOwner) {
    return $false
  }

  $commandLine = [string]$portOwner.command_line
  if ([string]::IsNullOrWhiteSpace($commandLine) -or $commandLine -notlike "*$repoRoot*") {
    return $false
  }

  $isRepoManaged = if ($Label -eq "backend") {
    $commandLine -like "*run-backend.ps1*" -or
    $commandLine -like "*app.main:app*" -or
    $commandLine -like "*uvicorn*"
  } else {
    Test-IsRepoManagedFrontendCommandLine -CommandLine $commandLine -or
    $commandLine -like "*start-dev.ps1*"
  }

  if (-not $isRepoManaged) {
    return $false
  }

  Write-Host ("Stopping stale repo-managed {0} on port {1} (PID {2})" -f $Label, $Port, $portOwner.pid) -ForegroundColor Yellow
  taskkill.exe /PID $portOwner.pid /T /F | Out-Null
  Stop-Process -Id $portOwner.pid -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 1
  return $true
}

function Remove-RepoArtifact {
  param([string]$Path)

  if (-not (Test-Path $Path)) {
    return
  }

  Write-Host ("Removing stale repo artifact {0}" -f $Path) -ForegroundColor Yellow
  $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
  if ($item -and $item.PSIsContainer) {
    Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction SilentlyContinue
  } else {
    Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
  }
}

function Stop-StaleRepoFrontendProcesses {
  $candidateProcesses = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    Test-IsRepoManagedFrontendCommandLine -CommandLine ([string]$_.CommandLine)
  }

  $stopped = 0
  foreach ($process in $candidateProcesses) {
    if ($process.ProcessId -and $process.ProcessId -ne 0) {
      Write-Host ("Stopping stale repo-managed frontend process {0}" -f $process.ProcessId) -ForegroundColor Yellow
      Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
      $stopped++
    }
  }

  if ($stopped -gt 0) {
    Start-Sleep -Seconds 2
  }
}

function Invoke-SignoffPreflightCleanup {
  Write-Host ""
  Write-Host "Cleaning stale repo-managed processes and frontend artifacts..." -ForegroundColor Cyan

  foreach ($port in @(8000, 8010, 8011, 8012, 8020, 8021, 8022, 8023, 8024, 8025, 8030)) {
    Stop-ManagedProcessOnPort -Port $port -Label "backend" | Out-Null
  }
  foreach ($port in @(3000, 3001, 3002, 3010, 3100, 3101, 3102, 3103, 3104, 3105, 3106, 3107, 3108, 3109, 3110, 3111, 3112, 3113, 3114, 3115, 3116, 3117, 3118, 3119, 3120)) {
    Stop-ManagedProcessOnPort -Port $port -Label "frontend" | Out-Null
  }
  Stop-StaleRepoFrontendProcesses

  foreach ($artifactPath in @(
    (Join-Path $repoRoot "frontend/.next/dev/lock"),
    (Join-Path $repoRoot "frontend/.next/dev/trace"),
    (Join-Path $repoRoot "frontend/.next/lock"),
    (Join-Path $repoRoot "frontend/.next/cache"),
    (Join-Path $repoRoot "frontend/tsconfig.tsbuildinfo")
  )) {
    Remove-RepoArtifact -Path $artifactPath
  }

  Cleanup-FrontendServerLogs
}

function Invoke-RepoScript {
  param(
    [string]$ScriptPath,
    [object[]]$Arguments = @()
  )

  $fullPath = Join-Path $repoRoot $ScriptPath
  if (-not (Test-Path $fullPath)) {
    throw "Script not found: $fullPath"
  }

  Write-Host ""
  Write-Host ("Running {0}" -f $ScriptPath) -ForegroundColor Cyan
  & $fullPath @Arguments
}

function Test-AnyTextContainsTerms {
  param(
    [string[]]$Terms,
    [string[]]$Text
  )

  foreach ($term in @($Terms)) {
    $normalizedTerm = [string]$term
    if ([string]::IsNullOrWhiteSpace($normalizedTerm)) {
      continue
    }

    $found = $false
    foreach ($line in @($Text)) {
      if (-not [string]::IsNullOrWhiteSpace($line) -and $line.ToLowerInvariant().Contains($normalizedTerm.ToLowerInvariant())) {
        $found = $true
        break
      }
    }

    if (-not $found) {
      return $false
    }
  }

  return $true
}

function Assert-AcceptanceSummary {
  param(
    [string]$SummaryPath,
    [pscustomobject]$ScenarioCheck
  )

  if (-not (Test-Path $SummaryPath)) {
    throw ("Missing acceptance summary for {0}: {1}" -f $ScenarioCheck.label, $SummaryPath)
  }

  $summary = Get-Content -Path $SummaryPath -Raw | ConvertFrom-Json
  $issues = New-Object System.Collections.Generic.List[string]

  if ($summary.status -ne "passed") {
    $issues.Add("status is '$($summary.status)' instead of 'passed'")
  }

  $primaryMetricId = [string]$summary.primary_metric_id
  if (@($ScenarioCheck.expected_primary_metric_ids).Count -gt 0 -and @($ScenarioCheck.expected_primary_metric_ids) -notcontains $primaryMetricId) {
    $issues.Add("primary_metric_id is '$primaryMetricId' instead of one of [$(@($ScenarioCheck.expected_primary_metric_ids) -join ', ')]")
  }

  if (@($ScenarioCheck.forbidden_primary_metric_ids) -contains $primaryMetricId) {
    $issues.Add("primary_metric_id '$primaryMetricId' is forbidden for this demo scenario")
  }

  $requiredSuggestionCount = if ($null -ne $ScenarioCheck.require_module3_suggestions_min) {
    [int]$ScenarioCheck.require_module3_suggestions_min
  } else {
    1
  }
  if (@($summary.module3_suggestions).Count -lt $requiredSuggestionCount) {
    $issues.Add("module3_suggestions count is $(@($summary.module3_suggestions).Count), below required minimum $requiredSuggestionCount")
  }

  if ([int]$summary.module3_visible_grounded_suggestions_count -lt $requiredSuggestionCount) {
    $issues.Add("module3_visible_grounded_suggestions_count is $($summary.module3_visible_grounded_suggestions_count), below required minimum $requiredSuggestionCount")
  }

  if ($ScenarioCheck.fail_on_narrative_warn -and $summary.narrative_quality -and [string]$summary.narrative_quality.quality_verdict -eq "warn") {
    $issues.Add("narrative_quality.quality_verdict is warn")
  }

  if ($ScenarioCheck.export_html -and $summary.exports.html.ok -ne $true) {
    $issues.Add("HTML export did not succeed")
  }

  if ($ScenarioCheck.export_pdf -and $summary.exports.pdf.ok -ne $true) {
    $issues.Add("PDF export did not succeed")
  }

  if ($summary.hard_failures -and @($summary.hard_failures).Count -gt 0) {
    $issues.Add("hard_failures contains entries")
  }

  $textProbe = @(
    [string]$summary.question
    [string]$summary.title
    [string]$summary.primary_section_text
    [string]$summary.narrative_quality.thesis_excerpt
    [string]$summary.narrative_quality.audience_excerpt
    [string]::Join(" ", @($summary.narrative_quality.section_excerpts))
  )
  if (@($ScenarioCheck.required_terms).Count -gt 0 -and -not (Test-AnyTextContainsTerms -Terms @($ScenarioCheck.required_terms) -Text $textProbe)) {
    $issues.Add("required topic terms were not present in the question or narrative excerpts")
  }

  if ($issues.Count -gt 0) {
    throw ("{0} failed demo signoff: {1}" -f $ScenarioCheck.label, ($issues -join "; "))
  }

  $question = if ($summary.question) { [string]$summary.question } else { "" }
  $metric = if ($summary.primary_metric_label) { [string]$summary.primary_metric_label } else { [string]$summary.primary_metric_id }
  Write-Host ("Validated {0}: metric={1}; question={2}" -f $ScenarioCheck.label, $metric, $question) -ForegroundColor Green
}

function Set-LocalDemoRuntimeEnv {
  Set-Or-ClearEnv -Name "MODULE2_LLM_TEST_MODE" -Value $null
  Set-Or-ClearEnv -Name "MODULE3_LLM_TEST_MODE" -Value $null
  Set-Or-ClearEnv -Name "MODULE4_LLM_TEST_MODE" -Value $null
  Set-Or-ClearEnv -Name "WORKFLOW_ACCEPTANCE_SEED" -Value "20260405"
  Set-Or-ClearEnv -Name "LAUNCHER_AI_PRESET" -Value "local_best_quality"
  Set-Or-ClearEnv -Name "MODULE2_LLM_PROVIDER" -Value "ollama"
  Set-Or-ClearEnv -Name "MODULE2_OLLAMA_MODEL" -Value $LocalBestQualityModels.module2
  Set-Or-ClearEnv -Name "MODULE2_ALLOW_OLLAMA_FALLBACK" -Value "false"
  Set-Or-ClearEnv -Name "MODULE3_LLM_PROVIDER" -Value "ollama"
  Set-Or-ClearEnv -Name "MODULE3_OLLAMA_MODEL" -Value $LocalBestQualityModels.module3
  Set-Or-ClearEnv -Name "MODULE3_ALLOW_OLLAMA_FALLBACK" -Value "false"
  Set-Or-ClearEnv -Name "MODULE4_LLM_PROVIDER" -Value "ollama"
  Set-Or-ClearEnv -Name "MODULE4_OLLAMA_MODEL" -Value $LocalBestQualityModels.module4
  Set-Or-ClearEnv -Name "MODULE4_ALLOW_OLLAMA_FALLBACK" -Value "false"
  Set-Or-ClearEnv -Name "OLLAMA_BASE_URL" -Value "http://127.0.0.1:11434"
  Set-Or-ClearEnv -Name "OLLAMA_MODEL" -Value $LocalBestQualityModels.module2
  Set-Or-ClearEnv -Name "MODULE3_OLLAMA_BASE_URL" -Value "http://127.0.0.1:11434"
  Set-Or-ClearEnv -Name "MODULE3_OLLAMA_MODEL" -Value $LocalBestQualityModels.module3
  Set-Or-ClearEnv -Name "MODULE4_OLLAMA_BASE_URL" -Value "http://127.0.0.1:11434"
  Set-Or-ClearEnv -Name "MODULE4_OLLAMA_MODEL" -Value $LocalBestQualityModels.module4
}

function Get-OllamaRuntimeSmokeOptions {
  param([string]$ModelName)

  $options = [ordered]@{
    temperature = 0
    num_predict = 16
    num_ctx = 2048
    top_k = 20
    top_p = 0.8
    repeat_penalty = 1.05
  }

  if ([string]$ModelName -eq $LocalBestQualityModels.module2) {
    $options["num_predict"] = 24
    $options["num_ctx"] = 4096
  }

  if ([string]$ModelName -eq $LocalBestQualityModels.module4) {
    $options["num_gpu"] = 0
    $options["num_batch"] = 64
    $options["num_thread"] = 16
  }

  return $options
}

function Get-WebExceptionBody {
  param([System.Exception]$Exception)

  if ($null -eq $Exception) {
    return $null
  }

  $response = $Exception.Response
  if ($null -eq $response) {
    return $null
  }

  try {
    $stream = $response.GetResponseStream()
    if ($null -eq $stream) {
      return $null
    }
    $reader = New-Object System.IO.StreamReader($stream)
    try {
      return $reader.ReadToEnd()
    } finally {
      $reader.Dispose()
      $stream.Dispose()
    }
  } catch {
    return $null
  }
}

function Assert-OllamaModelRunnable {
  param(
    [string]$BaseUrl,
    [string]$ModelName
  )

  $endpoint = $BaseUrl.TrimEnd("/") + "/api/chat"
  $payload = @{
    model = $ModelName
    stream = $false
    keep_alive = "15m"
    messages = @(
      @{
        role = "user"
        content = "Reply with ready."
      }
    )
    options = Get-OllamaRuntimeSmokeOptions -ModelName $ModelName
  }

  try {
    $null = Invoke-RestMethod -Uri $endpoint -Method Post -TimeoutSec 90 -ContentType "application/json" -Body ($payload | ConvertTo-Json -Depth 8)
  } catch {
    $detail = Get-WebExceptionBody -Exception $_.Exception
    if (-not [string]::IsNullOrWhiteSpace($detail)) {
      throw "Required local model '$ModelName' is installed but did not complete a chat smoke check at $endpoint. $detail"
    }
    throw "Required local model '$ModelName' is installed but did not complete a chat smoke check at $endpoint. $($_.Exception.Message)"
  }
}

function Assert-LocalOllamaReady {
  $ollamaCommand = Get-Command "ollama" -ErrorAction SilentlyContinue
  if (-not $ollamaCommand) {
    throw "Ollama is not installed or not on PATH."
  }

  $baseUrl = "http://127.0.0.1:11434"
  try {
    $tags = Invoke-RestMethod -Uri "$baseUrl/api/tags" -Method Get -TimeoutSec 5
  } catch {
    throw "Ollama is not reachable at $baseUrl. Start Ollama before running the live local acceptance pass."
  }

  $requiredModels = @(
    @($LocalBestQualityModels.Values) |
      ForEach-Object { [string]$_ } |
      Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
      Sort-Object -Unique
  )

  $installedModels = @($tags.models | ForEach-Object { [string]$_.name })
  foreach ($modelName in $requiredModels) {
    if ($installedModels -notcontains $modelName) {
      throw "Required local model '$modelName' is not installed in Ollama."
    }
  }

  foreach ($modelName in $requiredModels) {
    Assert-OllamaModelRunnable -BaseUrl $baseUrl -ModelName $modelName
  }

  Write-Host "Ollama local runtime is reachable and the required models passed a chat smoke check." -ForegroundColor Green
}

function Invoke-AcceptanceRun {
  param(
    [string]$Mode,
    [string[]]$ScenarioIds,
    [string]$OutputDir
  )

  $acceptanceScriptPath = Join-Path $repoRoot "scripts/run-workflow-acceptance.ps1"
  if (-not (Test-Path $acceptanceScriptPath)) {
    throw "Script not found: $acceptanceScriptPath"
  }

  $summaryPaths = @{}
  $selectedScenarioIds = @(
    @($ScenarioIds) |
      ForEach-Object { [string]$_ } |
      Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
  )

  foreach ($scenarioId in $selectedScenarioIds) {
    $scenarioOutputDir = Join-Path $OutputDir $scenarioId
    $rootSummaryPath = Join-Path $scenarioOutputDir "acceptance-summary.json"
    $scenarioSummaryPath = Join-Path $scenarioOutputDir (Join-Path $scenarioId "acceptance-summary.json")
    Set-Or-ClearEnv -Name "WORKFLOW_ACCEPTANCE_OUTPUT_DIR" -Value $scenarioOutputDir
    Set-Or-ClearEnv -Name "WORKFLOW_ACCEPTANCE_SCENARIO_IDS" -Value $scenarioId
    Set-Or-ClearEnv -Name "WORKFLOW_ACCEPTANCE_TARGET_SUGGESTIONS" -Value "4"

    Write-Host ""
    Write-Host ("Running scripts/run-workflow-acceptance.ps1 for {0}" -f $scenarioId) -ForegroundColor Cyan
    try {
      [void](& $acceptanceScriptPath -Mode $Mode -ScenarioId @($scenarioId))
    } catch {
      if (-not (Test-PassedAcceptanceSummary -SummaryPath $rootSummaryPath)) {
        throw
      }

      Write-Host ("Acceptance script surfaced an error after writing a passed summary for {0}. Continuing with the summary as source of truth." -f $scenarioId) -ForegroundColor Yellow
    }

    $summaryPaths[$scenarioId] = $scenarioSummaryPath
  }

  Write-Output -NoEnumerate $summaryPaths
}

function Cleanup-FrontendServerLogs {
  $logPatterns = @(
    (Join-Path $repoRoot "frontend-server.log"),
    (Join-Path $repoRoot "frontend-server*.log"),
    (Join-Path $repoRoot "frontend-server*.txt")
  )

  foreach ($pattern in $logPatterns) {
    foreach ($path in @(Get-ChildItem -Path $pattern -File -ErrorAction SilentlyContinue)) {
      Write-Host "Removing stale frontend server log $($path.FullName)"
      Remove-Item -Path $path.FullName -Force -ErrorAction SilentlyContinue
    }
  }
}

function Get-AcceptanceSummaryInfo {
  param([string]$SummaryPath)

  if (-not (Test-Path $SummaryPath)) {
    throw "Missing acceptance summary: $SummaryPath"
  }

  return Get-Content -Path $SummaryPath -Raw | ConvertFrom-Json
}

function ConvertTo-AcceptanceSummaryPathMap {
  param([object]$Value)

  $map = @{}
  foreach ($item in @($Value)) {
    if ($null -eq $item) {
      continue
    }

    if ($item -is [System.Collections.IDictionary]) {
      foreach ($key in @($item.Keys)) {
        $map[[string]$key] = [string]$item[$key]
      }
      continue
    }

    if ($item -is [System.Collections.DictionaryEntry]) {
      $map[[string]$item.Key] = [string]$item.Value
      continue
    }

    throw ("Unexpected acceptance summary path result type: {0}" -f $item.GetType().FullName)
  }

  return $map
}

function Test-PassedAcceptanceSummary {
  param([string]$SummaryPath)

  if (-not (Test-Path $SummaryPath)) {
    return $false
  }

  try {
    $summary = Get-AcceptanceSummaryInfo -SummaryPath $SummaryPath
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

function Get-ScenarioChecks {
  param([string[]]$ScenarioIds)

  $scenarioDir = Join-Path $repoRoot "fixtures/acceptance-scenarios"
  $checks = New-Object System.Collections.Generic.List[object]
  foreach ($scenario in @($ScenarioIds)) {
    $manifestPath = Join-Path $scenarioDir ("{0}.json" -f $scenario)
    if (-not (Test-Path $manifestPath)) {
      throw "Scenario manifest not found: $manifestPath"
    }

    $manifest = Get-Content -Path $manifestPath -Raw | ConvertFrom-Json
    $expected = $manifest.expected
    $forbiddenMetricProperty = $expected.PSObject.Properties["forbidden_primary_metric_ids"]
    $requiredTermsProperty = $expected.PSObject.Properties["expected_section_terms"]
    $module3SuggestionsProperty = $expected.PSObject.Properties["require_module3_suggestions_min"]
    $failOnNarrativeWarnProperty = $expected.PSObject.Properties["fail_on_narrative_warn"]
    $exportHtmlProperty = $expected.PSObject.Properties["export_html"]
    $exportPdfProperty = $expected.PSObject.Properties["export_pdf"]
    $expectedMetricIds = @($expected.expected_lead_metric_ids | ForEach-Object { [string]$_ } | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    if ($expectedMetricIds.Count -eq 0) {
      throw "Scenario manifest '$scenario' is missing expected.expected_lead_metric_ids."
    }

    $checks.Add([pscustomobject]@{
      scenario_id = [string]$manifest.scenario_id
      label = if ($manifest.title) { [string]$manifest.title } else { [string]$manifest.scenario_id }
      expected_primary_metric_ids = $expectedMetricIds
      forbidden_primary_metric_ids = @(
        @(if ($forbiddenMetricProperty) { $forbiddenMetricProperty.Value } else { @() }) |
          ForEach-Object { [string]$_ } |
          Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
      )
      required_terms = @(
        @(if ($requiredTermsProperty) { $requiredTermsProperty.Value } else { @() }) |
          ForEach-Object { [string]$_ } |
          Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
      )
      require_module3_suggestions_min = if ($module3SuggestionsProperty) { [int]$module3SuggestionsProperty.Value } else { 1 }
      fail_on_narrative_warn = ($failOnNarrativeWarnProperty -and $failOnNarrativeWarnProperty.Value -eq $true)
      export_html = (-not $exportHtmlProperty -or $exportHtmlProperty.Value -ne $false)
      export_pdf = (-not $exportPdfProperty -or $exportPdfProperty.Value -ne $false)
    })
  }

  return $checks.ToArray()
}

function Assert-DemoScenarioSelection {
  param([string[]]$ScenarioIds)

  $selected = @(
    @($ScenarioIds) |
      ForEach-Object { [string]$_ } |
      Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
      Sort-Object -Unique
  )
  $expected = @($ExpectedDemoScenarioIds | Sort-Object -Unique)

  if ($selected.Count -ne $expected.Count) {
    throw ("scripts/run-demo-signoff.ps1 is locked to the two demo scenarios only: {0}" -f ($ExpectedDemoScenarioIds -join ", "))
  }

  foreach ($scenario in $selected) {
    if ($expected -notcontains $scenario) {
      throw ("scripts/run-demo-signoff.ps1 is locked to the two demo scenarios only: {0}" -f ($ExpectedDemoScenarioIds -join ", "))
    }
  }
}

Assert-DemoScenarioSelection -ScenarioIds $ScenarioId
$scenarioChecks = Get-ScenarioChecks -ScenarioIds $ScenarioId

$previousEnv = @{}
$envNamesToRestore = @(
  "LAUNCHER_AI_PRESET",
  "MODULE2_LLM_PROVIDER",
  "MODULE2_OLLAMA_MODEL",
  "MODULE2_ALLOW_OLLAMA_FALLBACK",
  "MODULE3_LLM_PROVIDER",
  "MODULE3_OLLAMA_MODEL",
  "MODULE3_ALLOW_OLLAMA_FALLBACK",
  "MODULE4_LLM_PROVIDER",
  "MODULE4_OLLAMA_MODEL",
  "MODULE4_ALLOW_OLLAMA_FALLBACK",
  "OLLAMA_BASE_URL",
  "OLLAMA_MODEL",
  "MODULE3_OLLAMA_BASE_URL",
  "MODULE4_OLLAMA_BASE_URL",
  "WORKFLOW_ACCEPTANCE_SEED",
  "WORKFLOW_ACCEPTANCE_OUTPUT_DIR",
  "WORKFLOW_ACCEPTANCE_SCENARIO_IDS",
  "WORKFLOW_ACCEPTANCE_TARGET_SUGGESTIONS",
  "AI_REPORT_BUILDER_RUNTIME_ROOT"
)
foreach ($name in $envNamesToRestore) {
  $previousEnv[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}

New-Item -ItemType Directory -Path $logsDir -Force | Out-Null
New-Item -ItemType Directory -Path $fixtureBundleDir -Force | Out-Null
New-Item -ItemType Directory -Path $liveBundleDir -Force | Out-Null

$overallStatus = "passed"
$runTestsStatus = "not_started"
$fixtureStatus = "not_started"
$liveStatus = "not_started"
$fixtureSummary = $null
$liveSummary = $null

Start-Transcript -Path $demoLogPath -Force | Out-Null
try {
  Write-Host "Demo signoff bundle: $bundleRoot"
  Write-Host ("Scenarios: {0}" -f ($ScenarioId -join ", "))
  Write-Host ("Local best quality split: Module 2 = {0}; Module 3 = {1}; Module 4 = {2}" -f $LocalBestQualityModels.module2, $LocalBestQualityModels.module3, $LocalBestQualityModels.module4)

  Invoke-SignoffPreflightCleanup

  Write-Host ""
  Write-Host "Running deterministic repository QC..." -ForegroundColor Cyan
  Invoke-RepoScript -ScriptPath "scripts/run-tests.ps1"
  $runTestsStatus = "passed"
  Invoke-SignoffPreflightCleanup
  Cleanup-FrontendServerLogs

  Write-Host ""
  Write-Host "Running fixture acceptance for the demo scenarios..." -ForegroundColor Cyan
  $fixtureSummaryPaths = ConvertTo-AcceptanceSummaryPathMap -Value (Invoke-AcceptanceRun -Mode "fixture" -ScenarioIds $ScenarioId -OutputDir $fixtureBundleDir)
  foreach ($check in $scenarioChecks) {
    $scenarioSummaryPath = [string]$fixtureSummaryPaths[$check.scenario_id]
    Assert-AcceptanceSummary -SummaryPath $scenarioSummaryPath -ScenarioCheck $check
  }
  $fixtureSummary = [ordered]@{
    scenarios = @(
      foreach ($check in $scenarioChecks) {
        Get-AcceptanceSummaryInfo -SummaryPath ([string]$fixtureSummaryPaths[$check.scenario_id])
      }
    )
  }
  $fixtureStatus = "passed"
  Invoke-SignoffPreflightCleanup

  Write-Host ""
  Write-Host "Preparing local Ollama runtime for live demo acceptance..." -ForegroundColor Cyan
  Set-LocalDemoRuntimeEnv
  Assert-LocalOllamaReady

  Write-Host ""
  Write-Host "Running live local acceptance for the demo scenarios..." -ForegroundColor Cyan
  $liveSummaryPaths = ConvertTo-AcceptanceSummaryPathMap -Value (Invoke-AcceptanceRun -Mode "live" -ScenarioIds $ScenarioId -OutputDir $liveBundleDir)
  foreach ($check in $scenarioChecks) {
    $scenarioSummaryPath = [string]$liveSummaryPaths[$check.scenario_id]
    Assert-AcceptanceSummary -SummaryPath $scenarioSummaryPath -ScenarioCheck $check
  }
  $liveSummary = [ordered]@{
    scenarios = @(
      foreach ($check in $scenarioChecks) {
        Get-AcceptanceSummaryInfo -SummaryPath ([string]$liveSummaryPaths[$check.scenario_id])
      }
    )
  }
  $liveStatus = "passed"

  $summary = [ordered]@{
    generated_at = (Get-Date).ToString("o")
    bundle_root = $bundleRoot
    demo_scenarios = @($ExpectedDemoScenarioIds)
    live_local_preset = [ordered]@{
      preset = "local_best_quality"
      module2 = [string]$LocalBestQualityModels.module2
      module3 = [string]$LocalBestQualityModels.module3
      module4 = [string]$LocalBestQualityModels.module4
    }
    run_tests = [ordered]@{
      status = $runTestsStatus
      script = "scripts/run-tests.ps1"
    }
    fixture_acceptance = [ordered]@{
      status = $fixtureStatus
      output_dir = $fixtureBundleDir
      summary = $fixtureSummary
    }
    live_local_acceptance = [ordered]@{
      status = $liveStatus
      output_dir = $liveBundleDir
      summary = $liveSummary
    }
    verdict = "passed"
  }
  $summary | ConvertTo-Json -Depth 20 | Set-Content -Path $bundleSummaryPath -Encoding UTF8

  Write-Host ""
  Write-Host ("Demo signoff passed. Bundle: {0}" -f $bundleRoot) -ForegroundColor Green
} catch {
  $overallStatus = "failed"
  $summary = [ordered]@{
    generated_at = (Get-Date).ToString("o")
    bundle_root = $bundleRoot
    demo_scenarios = @($ExpectedDemoScenarioIds)
    live_local_preset = [ordered]@{
      preset = "local_best_quality"
      module2 = [string]$LocalBestQualityModels.module2
      module3 = [string]$LocalBestQualityModels.module3
      module4 = [string]$LocalBestQualityModels.module4
    }
    run_tests = [ordered]@{
      status = $runTestsStatus
      script = "scripts/run-tests.ps1"
    }
    fixture_acceptance = [ordered]@{
      status = $fixtureStatus
      output_dir = $fixtureBundleDir
      summary = $fixtureSummary
    }
    live_local_acceptance = [ordered]@{
      status = $liveStatus
      output_dir = $liveBundleDir
      summary = $liveSummary
    }
    verdict = "failed"
    error = $_.Exception.Message
  }
  $summary | ConvertTo-Json -Depth 20 | Set-Content -Path $bundleSummaryPath -Encoding UTF8
  throw
} finally {
  foreach ($entry in $previousEnv.GetEnumerator()) {
    Set-Or-ClearEnv -Name $entry.Key -Value $entry.Value
  }
  Cleanup-FrontendServerLogs
  Stop-Transcript | Out-Null
}
