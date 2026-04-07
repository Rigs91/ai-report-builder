[CmdletBinding()]
param(
  [string]$BackendHost = "127.0.0.1",
  [int]$BackendPort = 8000,
  [int]$FrontendPort = 3000,
  [switch]$NoBrowser
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
  $PSNativeCommandUseErrorActionPreference = $false
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$logDirectory = Join-Path $repoRoot "data\logs\launcher\$timestamp"
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null

$launcherLog = Join-Path $logDirectory "launcher.log"
$bootstrapLog = Join-Path $logDirectory "bootstrap.log"
$backendHealthUrl = "http://$BackendHost`:$BackendPort/api/health"
$demoDatasetsUrl = "http://$BackendHost`:$BackendPort/api/reference/demo-datasets"
$frontendUrl = "http://127.0.0.1:$FrontendPort"

function Write-LauncherLog {
  param(
    [string]$Message,
    [string]$Level = "INFO"
  )

  $line = "[{0}] [{1}] {2}" -f (Get-Date -Format "HH:mm:ss"), $Level, $Message
  Write-Host $line
  Add-Content -Path $launcherLog -Value $line
}

function Get-PortOwnerInfo {
  param([int]$Port)

  $connection = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $connection) {
    return $null
  }

  $process = Get-CimInstance Win32_Process -Filter ("ProcessId = {0}" -f $connection.OwningProcess) -ErrorAction SilentlyContinue
  return [pscustomobject]@{
    port = $Port
    pid = $connection.OwningProcess
    state = if ($connection.PSObject.Properties.Name -contains "State") { [string]$connection.State } else { "Unknown" }
    process_name = if ($process) { $process.Name } else { "unknown" }
    command_line = if ($process) { $process.CommandLine } else { $null }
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

function Test-BackendHealthy {
  try {
    $response = Invoke-RestMethod -Uri $backendHealthUrl -Method Get -TimeoutSec 3
    return $response.status -eq "ok"
  } catch {
    return $false
  }
}

function Test-BackendCompatible {
  try {
    $health = Invoke-RestMethod -Uri $backendHealthUrl -Method Get -TimeoutSec 3
    if ($health.status -ne "ok") {
      return $false
    }

    if ($health.PSObject.Properties.Name -notcontains "guided_flow") {
      return $false
    }
    if ($health.PSObject.Properties.Name -notcontains "demo_datasets") {
      return $false
    }

    $guidedFlow = @($health.guided_flow)
    if ($guidedFlow -notcontains "report") {
      return $false
    }
    if (-not $health.demo_datasets) {
      return $false
    }

    $datasets = Invoke-RestMethod -Uri $demoDatasetsUrl -Method Get -TimeoutSec 3
    return $null -ne $datasets
  } catch {
    return $false
  }
}

function Test-FrontendHealthy {
  try {
    $response = Invoke-WebRequest -Uri $frontendUrl -UseBasicParsing -TimeoutSec 3
    return $response.StatusCode -ge 200 -and $response.StatusCode -lt 400
  } catch {
    return $false
  }
}

function Find-FreePort {
  param([int[]]$Candidates)

  foreach ($candidate in $Candidates) {
    if (-not (Get-PortOwnerInfo -Port $candidate)) {
      return $candidate
    }
  }

  return $null
}

function Find-CompatibleBackendPort {
  param([int[]]$Candidates)

  foreach ($candidate in $Candidates) {
    $candidateHealthUrl = "http://$BackendHost`:$candidate/api/health"
    $candidateDatasetsUrl = "http://$BackendHost`:$candidate/api/reference/demo-datasets"

    try {
      $health = Invoke-RestMethod -Uri $candidateHealthUrl -Method Get -TimeoutSec 3
      if ($health.status -ne "ok") {
        continue
      }
      if ($health.PSObject.Properties.Name -notcontains "guided_flow") {
        continue
      }
      if ($health.PSObject.Properties.Name -notcontains "demo_datasets") {
        continue
      }

      $guidedFlow = @($health.guided_flow)
      if ($guidedFlow -notcontains "report" -or -not $health.demo_datasets) {
        continue
      }

      $datasets = Invoke-RestMethod -Uri $candidateDatasetsUrl -Method Get -TimeoutSec 3
      if ($null -ne $datasets) {
        return $candidate
      }
    } catch {
      continue
    }
  }

  return $null
}

function Wait-ForHealthyUrl {
  param(
    [string]$Name,
    [scriptblock]$Check,
    [int]$TimeoutSeconds,
    [string]$LogPath,
    [int]$ProcessId = 0
  )

  function Get-RecentLogOutput {
    param([string]$Path)

    $outputChunks = @()
    if (Test-Path $Path) {
      $outputChunks += "stdout:`n$((Get-Content $Path -Tail 20) -join [Environment]::NewLine)"
    }

    $stderrPath = [System.IO.Path]::ChangeExtension($Path, "stderr.log")
    if (Test-Path $stderrPath) {
      $outputChunks += "stderr:`n$((Get-Content $stderrPath -Tail 20) -join [Environment]::NewLine)"
    }

    if ($outputChunks.Count -eq 0) {
      return "No log file found yet."
    }

    return $outputChunks -join ([Environment]::NewLine + [Environment]::NewLine)
  }

  $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
  while ((Get-Date) -lt $deadline) {
    if (& $Check) {
      Write-LauncherLog ("{0} is healthy." -f $Name)
      return
    }

    if ($ProcessId -gt 0) {
      $process = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
      if (-not $process) {
        $tail = Get-RecentLogOutput -Path $LogPath
        throw "{0} launch process (PID {1}) exited before becoming healthy.`nLog: {2}`nRecent output:`n{3}" -f $Name, $ProcessId, $LogPath, $tail
      }
    }

    Start-Sleep -Seconds 2
  }

  $tail = Get-RecentLogOutput -Path $LogPath

  throw "{0} did not become healthy within {1} seconds.`nLog: {2}`nRecent output:`n{3}" -f $Name, $TimeoutSeconds, $LogPath, $tail
}

function Stop-ManagedProcessOnPort {
  param(
    [int]$Port,
    [string]$Label
  )

  $portOwner = Get-PortOwnerInfo -Port $Port
  if (-not $portOwner) {
    return $false
  }

  $commandLine = [string]$portOwner.command_line
  $isRepoManaged = $commandLine -like "*$repoRoot*" -and (
    $commandLine -like "*run-backend.ps1*" -or
    $commandLine -like "*app.main:app*" -or
    $commandLine -like "*uvicorn*" -or
    $commandLine -like "*run-frontend.ps1*" -or
    $commandLine -like "*next dev*" -or
    $commandLine -like "*start-server.js*" -or
    $commandLine -like "*frontend\\.next\\dev*" -or
    $commandLine -like "*frontend\\node_modules\\next*"
  )

  if (-not $isRepoManaged) {
    return $false
  }

  Stop-Process -Id $portOwner.pid -Force
  Start-Sleep -Seconds 2
  Write-LauncherLog ("Stopped stale repo-managed {0} on port {1}: {2}" -f $Label, $Port, (Format-PortOwner -PortOwner $portOwner))
  return $true
}

function Stop-ManagedFrontendProcesses {
  $candidates = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -in @("node.exe", "powershell.exe", "cmd.exe")
  }

  $stopped = @()
  foreach ($candidate in $candidates) {
    $commandLine = [string]$candidate.CommandLine
    $isRepoManagedFrontend = $commandLine -like "*$repoRoot*" -and (
      $commandLine -like "*run-frontend.ps1*" -or
      $commandLine -like "*next dev*" -or
      $commandLine -like "*--prefix frontend run dev*" -or
      $commandLine -like "*start-server.js*" -or
      $commandLine -like "*frontend\\.next\\dev*" -or
      $commandLine -like "*frontend\\node_modules\\next*"
    )

    if (-not $isRepoManagedFrontend) {
      continue
    }

    try {
      Stop-Process -Id $candidate.ProcessId -Force -ErrorAction Stop
      $stopped += [pscustomobject]@{
        pid = $candidate.ProcessId
        name = $candidate.Name
        command_line = $commandLine
      }
    } catch {
      continue
    }
  }

  if ($stopped.Count -gt 0) {
    Start-Sleep -Seconds 2
  }

  return $stopped
}

function Test-BootstrapNeeded {
  $checks = @(
    @{ Name = "backend virtual environment"; Path = "backend/.venv/Scripts/python.exe" },
    @{ Name = "frontend dependencies"; Path = "frontend/node_modules" },
    @{ Name = "contracts dependencies"; Path = "packages/contracts/node_modules" },
    @{ Name = "Playwright CLI"; Path = "frontend/node_modules/.bin/playwright.cmd" },
    @{ Name = "generated contracts"; Path = "packages/contracts/src/generated/SessionSnapshot.ts" }
  )

  $missing = @()
  foreach ($check in $checks) {
    $fullPath = Join-Path $repoRoot $check.Path
    if (-not (Test-Path $fullPath)) {
      $missing += $check.Name
    }
  }

  return $missing
}

function Invoke-BackendImportSanity {
  $backendPython = Join-Path $repoRoot "backend\.venv\Scripts\python.exe"
  $output = & $backendPython -c "import sys; sys.path.insert(0, 'backend'); from app.main import app; print(getattr(app, 'title', 'app'))" 2>&1
  if ($LASTEXITCODE -ne 0) {
    throw "Backend import sanity failed.`n$($output | Out-String)"
  }

  Write-LauncherLog ("Backend import sanity passed: {0}" -f (($output | Out-String).Trim()))
}

. (Join-Path $PSScriptRoot "module2-llm-preflight.ps1")
. (Join-Path $PSScriptRoot "launcher-ai-selection.ps1")
. (Join-Path $PSScriptRoot "setup-ollama-backup.ps1")

function Invoke-Module2StrategistPreflight {
  Write-LauncherLog "Running Module 2 strategist preflight..."
  $result = Invoke-Module2LlmPreflight -RepoRoot $repoRoot -FailureMode SoftFail -WriteLog {
    param([string]$Message, [string]$Level = "INFO")
    Write-LauncherLog $Message $Level
  }
  if ($result.status -eq "ready") {
    Write-LauncherLog ("Module 2 strategist preflight succeeded: provider={0}, model={1}, endpoint={2}" -f $result.provider, $result.model, $result.endpoint)
    if ($result.fallback_reason) {
      Write-LauncherLog ("Module 2 preferred {0}/{1} but used {2}/{3}. Reason: {4}" -f $result.preferred_provider, $result.preferred_model, $result.provider, $result.model, $result.fallback_reason) "WARN"
    }
  } else {
    Write-LauncherLog ("Module 2 strategist preflight is blocked: {0}" -f $result.message) "WARN"
    if ($result.retry_hint) {
      Write-LauncherLog $result.retry_hint "WARN"
    }
  }
  return $result
}

function Invoke-ContractsSanity {
  $backendPython = Join-Path $repoRoot "backend\.venv\Scripts\python.exe"
  Push-Location $repoRoot
  try {
    & $backendPython -m py_compile "backend/scripts/export_contracts.py"
    if ($LASTEXITCODE -ne 0) {
      throw "Contract export script failed Python compilation."
    }
  } finally {
    Pop-Location
  }

  $generatedContract = Join-Path $repoRoot "packages/contracts/src/generated/SessionSnapshot.ts"
  if (-not (Test-Path $generatedContract)) {
    throw "Generated contract file is missing: $generatedContract"
  }

  Write-LauncherLog "Contract generation sanity passed."
}

function Assert-CommandAvailable {
  param([string]$Name)

  $command = Get-Command $Name -ErrorAction SilentlyContinue
  if (-not $command) {
    throw "Required command '$Name' was not found on PATH."
  }

  Write-LauncherLog ("Found command {0}: {1}" -f $Name, $command.Source)
  return $command
}

function Show-FailureAndPause {
  param([string]$Message)

  Write-LauncherLog $Message "ERROR"
  Write-LauncherLog ("Launcher logs are in {0}" -f $logDirectory) "ERROR"
  Write-Host ""
  Write-Host $Message -ForegroundColor Red
  Write-Host ("Launcher logs: {0}" -f $logDirectory) -ForegroundColor Yellow
  if ([Environment]::UserInteractive) {
    Read-Host "Press Enter to close this window"
  }
}

function Show-Module2LauncherWarning {
  param($PreflightResult)

  if (-not $PreflightResult) {
    return
  }

  if ($PreflightResult.status -eq "ready" -and -not $PreflightResult.fallback_reason) {
    return
  }

  $setupScript = Join-Path $repoRoot "scripts\setup-openai.ps1"
  $warningMessage = if ($PreflightResult.fallback_reason) {
    "Module 2 preferred $($PreflightResult.preferred_provider)/$($PreflightResult.preferred_model), but used $($PreflightResult.provider)/$($PreflightResult.model) for this launch."
  } elseif ($PreflightResult.message) {
    [string]$PreflightResult.message
  } else {
    "The repair strategist is blocked."
  }
  Write-Host ""
  if ($PreflightResult.fallback_reason) {
    Write-Host "Module 2 AI auto-fell back for this launch." -ForegroundColor Yellow
  } else {
    Write-Host "Module 2 AI is not ready yet." -ForegroundColor Yellow
  }
  Write-Host $warningMessage -ForegroundColor Yellow
  if ($PreflightResult.fallback_reason) {
    Write-Host ([string]$PreflightResult.fallback_reason) -ForegroundColor Yellow
  }
  if ($PreflightResult.retry_hint) {
    Write-Host $PreflightResult.retry_hint -ForegroundColor Yellow
  }
  Write-Host ("One-time setup: powershell -ExecutionPolicy Bypass -File `"{0}`"" -f $setupScript) -ForegroundColor Yellow
  Write-Host ("Logs: {0}" -f $logDirectory) -ForegroundColor Yellow
}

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

function Invoke-BackendModuleResolutionProbe {
  param(
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey
  )

  $backendPython = Join-Path $repoRoot "backend\.venv\Scripts\python.exe"
  if (-not (Test-Path $backendPython)) {
    throw "Backend virtual environment not found at $backendPython. Run scripts/bootstrap.ps1 first."
  }

  $probeScript = Join-Path $repoRoot "backend\scripts\llm_probe.py"
  if (-not (Test-Path $probeScript)) {
    throw "Backend LLM probe is missing at $probeScript."
  }

  $previousErrorActionPreference = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  try {
    $output = & $backendPython $probeScript --module $ModuleKey --mode resolve 2>&1
    $exitCode = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $previousErrorActionPreference
  }

  $jsonText = (($output | ForEach-Object { $_.ToString() }) -join "`n").Trim()
  if ([string]::IsNullOrWhiteSpace($jsonText)) {
    throw "Backend LLM probe returned no JSON payload for $ModuleKey."
  }

  try {
    $payload = $jsonText | ConvertFrom-Json
  } catch {
    throw "Backend LLM probe returned invalid JSON for $ModuleKey.`nRaw response: $jsonText"
  }

  if ($exitCode -ne 0) {
    if ($payload.PSObject.Properties.Name -contains "fallback_reason" -and -not [string]::IsNullOrWhiteSpace([string]$payload.fallback_reason)) {
      throw ([string]$payload.fallback_reason)
    }
    throw "Backend LLM probe failed for $ModuleKey."
  }

  return $payload
}

function Resolve-ModuleSelectionRuntime {
  param(
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey,
    [object]$ModuleSelection,
    [bool]$AllowOllamaFallback = $true,
    [switch]$AllowBlockedResult
  )

  $envNames = switch ($ModuleKey) {
    "module2" { @("MODULE2_LLM_PROVIDER", "MODULE2_ALLOW_OLLAMA_FALLBACK", "OPENAI_MODEL", "OLLAMA_BASE_URL", "OLLAMA_MODEL") }
    "module3" { @("MODULE3_LLM_PROVIDER", "MODULE3_ALLOW_OLLAMA_FALLBACK", "MODULE3_OPENAI_MODEL", "MODULE3_OLLAMA_BASE_URL", "MODULE3_OLLAMA_MODEL") }
    default { @("MODULE4_LLM_PROVIDER", "MODULE4_ALLOW_OLLAMA_FALLBACK", "MODULE4_OPENAI_MODEL", "MODULE4_OLLAMA_BASE_URL", "MODULE4_OLLAMA_MODEL") }
  }

  $previousValues = @{}
  foreach ($name in $envNames) {
    $previousValues[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
  }

  try {
    $allowFallbackValue = if ($AllowOllamaFallback) { "true" } else { "false" }
    switch ($ModuleKey) {
      "module2" {
        Set-ScopedProcessEnvValue -Name "MODULE2_LLM_PROVIDER" -Value $ModuleSelection.provider
        Set-ScopedProcessEnvValue -Name "MODULE2_ALLOW_OLLAMA_FALLBACK" -Value $allowFallbackValue
        if ($ModuleSelection.provider -eq "openai") {
          Set-ScopedProcessEnvValue -Name "OPENAI_MODEL" -Value $ModuleSelection.model
          Set-ScopedProcessEnvValue -Name "OLLAMA_BASE_URL" -Value $null
          Set-ScopedProcessEnvValue -Name "OLLAMA_MODEL" -Value $null
        } else {
          $baseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
          if ([string]::IsNullOrWhiteSpace($baseUrl)) {
            $baseUrl = "http://127.0.0.1:11434"
          }
          Set-ScopedProcessEnvValue -Name "OPENAI_MODEL" -Value $null
          Set-ScopedProcessEnvValue -Name "OLLAMA_BASE_URL" -Value $baseUrl
          Set-ScopedProcessEnvValue -Name "OLLAMA_MODEL" -Value $ModuleSelection.model
        }
      }
      "module3" {
        Set-ScopedProcessEnvValue -Name "MODULE3_LLM_PROVIDER" -Value $ModuleSelection.provider
        Set-ScopedProcessEnvValue -Name "MODULE3_ALLOW_OLLAMA_FALLBACK" -Value $allowFallbackValue
        if ($ModuleSelection.provider -eq "openai") {
          Set-ScopedProcessEnvValue -Name "MODULE3_OPENAI_MODEL" -Value $ModuleSelection.model
          Set-ScopedProcessEnvValue -Name "MODULE3_OLLAMA_BASE_URL" -Value $null
          Set-ScopedProcessEnvValue -Name "MODULE3_OLLAMA_MODEL" -Value $null
        } else {
          $baseUrl = Get-ResolvedEnvValue -Name "MODULE3_OLLAMA_BASE_URL"
          if ([string]::IsNullOrWhiteSpace($baseUrl)) {
            $baseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
          }
          if ([string]::IsNullOrWhiteSpace($baseUrl)) {
            $baseUrl = "http://127.0.0.1:11434"
          }
          Set-ScopedProcessEnvValue -Name "MODULE3_OPENAI_MODEL" -Value $null
          Set-ScopedProcessEnvValue -Name "MODULE3_OLLAMA_BASE_URL" -Value $baseUrl
          Set-ScopedProcessEnvValue -Name "MODULE3_OLLAMA_MODEL" -Value $ModuleSelection.model
        }
      }
      "module4" {
        Set-ScopedProcessEnvValue -Name "MODULE4_LLM_PROVIDER" -Value $ModuleSelection.provider
        Set-ScopedProcessEnvValue -Name "MODULE4_ALLOW_OLLAMA_FALLBACK" -Value $allowFallbackValue
        if ($ModuleSelection.provider -eq "openai") {
          Set-ScopedProcessEnvValue -Name "MODULE4_OPENAI_MODEL" -Value $ModuleSelection.model
          Set-ScopedProcessEnvValue -Name "MODULE4_OLLAMA_BASE_URL" -Value $null
          Set-ScopedProcessEnvValue -Name "MODULE4_OLLAMA_MODEL" -Value $null
        } else {
          $baseUrl = Get-ResolvedEnvValue -Name "MODULE4_OLLAMA_BASE_URL"
          if ([string]::IsNullOrWhiteSpace($baseUrl)) {
            $baseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
          }
          if ([string]::IsNullOrWhiteSpace($baseUrl)) {
            $baseUrl = "http://127.0.0.1:11434"
          }
          Set-ScopedProcessEnvValue -Name "MODULE4_OPENAI_MODEL" -Value $null
          Set-ScopedProcessEnvValue -Name "MODULE4_OLLAMA_BASE_URL" -Value $baseUrl
          Set-ScopedProcessEnvValue -Name "MODULE4_OLLAMA_MODEL" -Value $ModuleSelection.model
        }
      }
    }

    $probe = Invoke-BackendModuleResolutionProbe -ModuleKey $ModuleKey
  } finally {
    foreach ($entry in $previousValues.GetEnumerator()) {
      Set-ScopedProcessEnvValue -Name $entry.Key -Value ([string]$entry.Value)
    }
  }

  if (-not $AllowBlockedResult -and [string]$probe.status -eq "blocked") {
    throw ([string]$probe.fallback_reason)
  }

  return [pscustomobject]@{
    provider = [string]$probe.effective_provider
    model = [string]$probe.effective_model
    desired_provider = if ([string]::IsNullOrWhiteSpace([string]$probe.desired_provider)) { [string]$ModuleSelection.provider } else { [string]$probe.desired_provider }
    desired_model = if ([string]::IsNullOrWhiteSpace([string]$probe.desired_model)) { [string]$ModuleSelection.model } else { [string]$probe.desired_model }
    status = [string]$probe.status
    fallback_reason = if ([string]::IsNullOrWhiteSpace([string]$probe.fallback_reason)) { $null } else { [string]$probe.fallback_reason }
    retry_hint = if ([string]::IsNullOrWhiteSpace([string]$probe.retry_hint)) { $null } else { [string]$probe.retry_hint }
  }
}

function Resolve-EffectiveLauncherSelection {
  param([object]$Selection)

  $resolvedModules = @{}
  $blockedOpenAiModules = @()
  $ollamaBackupSummary = @()

  foreach ($moduleKey in @("module2", "module3", "module4")) {
    $moduleSelection = $Selection.$moduleKey
    $resolved = Resolve-ModuleSelectionRuntime `
      -ModuleKey $moduleKey `
      -ModuleSelection $moduleSelection `
      -AllowOllamaFallback:($moduleSelection.provider -ne "openai") `
      -AllowBlockedResult

    if ($resolved.status -eq "blocked") {
      if ($moduleSelection.provider -eq "openai") {
        $blockedOpenAiModules += [pscustomobject]@{
          module_key = $moduleKey
          label = Get-LauncherModuleLabel -ModuleKey $moduleKey
          desired_provider = [string]$moduleSelection.provider
          desired_model = [string]$moduleSelection.model
          fallback_reason = [string]$resolved.fallback_reason
          retry_hint = [string]$resolved.retry_hint
        }
        continue
      }

      $blockedMessage = if (-not [string]::IsNullOrWhiteSpace([string]$resolved.fallback_reason)) {
        [string]$resolved.fallback_reason
      } else {
        "{0} could not resolve a live provider." -f (Get-LauncherModuleLabel -ModuleKey $moduleKey)
      }
      throw $blockedMessage
    }

    Add-Member -InputObject $resolved -NotePropertyName "fallback_confirmed" -NotePropertyValue $false -Force
    $resolvedModules[$moduleKey] = $resolved
  }

  if ($blockedOpenAiModules.Count -gt 0) {
    $choice = Confirm-LauncherOpenAiFallback -BlockedModules $blockedOpenAiModules
    if ($choice.index -eq 2) {
      return $null
    }

    $blockedModuleKeys = @($blockedOpenAiModules | ForEach-Object { [string]$_.module_key })
    $ollamaBackup = Invoke-OllamaBackupSetup -ResolvedRepoRoot $repoRoot -FailureMode HardFail -ModuleKeys $blockedModuleKeys
    $ollamaBackupSummary = @($ollamaBackup.summary)

    foreach ($blockedModule in $blockedOpenAiModules) {
      $fallbackSelection = [pscustomobject]@{
        provider = "ollama"
        model = Get-LauncherFastOllamaModel -ModuleKey ([string]$blockedModule.module_key)
      }
      $fallbackResolution = Resolve-ModuleSelectionRuntime `
        -ModuleKey ([string]$blockedModule.module_key) `
        -ModuleSelection $fallbackSelection `
        -AllowOllamaFallback:$true

      if ($fallbackResolution.status -eq "blocked" -or $fallbackResolution.provider -ne "ollama") {
        throw ("{0} could not switch to the Ollama backup path for this launch." -f [string]$blockedModule.label)
      }

      Add-Member -InputObject $fallbackResolution -NotePropertyName "desired_provider" -NotePropertyValue ([string]$blockedModule.desired_provider) -Force
      Add-Member -InputObject $fallbackResolution -NotePropertyName "desired_model" -NotePropertyValue ([string]$blockedModule.desired_model) -Force
      Add-Member -InputObject $fallbackResolution -NotePropertyName "fallback_reason" -NotePropertyValue ([string]$blockedModule.fallback_reason) -Force
      Add-Member -InputObject $fallbackResolution -NotePropertyName "retry_hint" -NotePropertyValue ([string]$blockedModule.retry_hint) -Force
      Add-Member -InputObject $fallbackResolution -NotePropertyName "status" -NotePropertyValue "fallback" -Force
      Add-Member -InputObject $fallbackResolution -NotePropertyName "fallback_confirmed" -NotePropertyValue $true -Force
      $resolvedModules[[string]$blockedModule.module_key] = $fallbackResolution
    }
  }

  return [pscustomobject]@{
    preset_key = $Selection.preset_key
    preset_label = $Selection.preset_label
    cost_note = $Selection.cost_note
    quality_note = $Selection.quality_note
    module2 = $resolvedModules["module2"]
    module3 = $resolvedModules["module3"]
    module4 = $resolvedModules["module4"]
    ollama_backup_summary = $ollamaBackupSummary
  }
}

function Read-MenuChoice {
  param(
    [string]$Title,
    [object[]]$Options,
    [int]$DefaultIndex = 1
  )

  Write-Host ""
  Write-Host $Title -ForegroundColor Cyan
  foreach ($option in $Options) {
    $suffix = if ($option.index -eq $DefaultIndex) { " [default]" } else { "" }
    Write-Host ("  {0}. {1}{2}" -f $option.index, $option.label, $suffix)
    if ($option.description) {
      Write-Host ("     {0}" -f $option.description) -ForegroundColor DarkGray
    }
  }

  while ($true) {
    $raw = Read-Host ("Choose 1-{0}" -f $Options.Count)
    if ([string]::IsNullOrWhiteSpace($raw)) {
      return $Options | Where-Object { $_.index -eq $DefaultIndex } | Select-Object -First 1
    }
    $selected = $Options | Where-Object { [string]$_.index -eq $raw.Trim() } | Select-Object -First 1
    if ($selected) {
      return $selected
    }
    Write-Host "Enter one of the listed numbers." -ForegroundColor Yellow
  }
}

function Get-OpenAiModelChoice {
  param(
    [string]$ModuleLabel,
    [string]$RecommendedModel
  )

  $defaultIndex = if ($RecommendedModel -eq "gpt-5.4") { 1 } else { 2 }
  $choice = Read-MenuChoice -Title ("{0} OpenAI model" -f $ModuleLabel) -DefaultIndex $defaultIndex -Options @(
    [pscustomobject]@{ index = 1; label = "gpt-5.4"; description = "Best quality for complex planning and report writing." },
    [pscustomobject]@{ index = 2; label = "gpt-5.4-mini"; description = "Lower cost for lighter drafting and planning." }
  )
  return [string]$choice.label
}

function Get-OllamaModelChoice {
  param(
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey,
    [string]$ModuleLabel,
    [string]$DefaultModel
  )

  $defaultChoiceIndex = if ([string]$DefaultModel -eq (Get-LauncherBestOllamaModel -ModuleKey $ModuleKey)) { 2 } else { 1 }
  $choice = Read-MenuChoice -Title ("{0} local model" -f $ModuleLabel) -DefaultIndex $defaultChoiceIndex -Options @(
    [pscustomobject]@{
      index = 1
      label = Get-LauncherFastOllamaModel -ModuleKey $ModuleKey
      description = "Fast local fallback tier."
    },
    [pscustomobject]@{
      index = 2
      label = Get-LauncherBestOllamaModel -ModuleKey $ModuleKey
      description = "Higher-quality local tier for stronger grounding and writing."
    }
  )
  return [string]$choice.label
}

function Get-ModuleSelection {
  param(
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey,
    [string]$ModuleLabel,
    [string]$DefaultProvider,
    [string]$DefaultOpenAiModel,
    [string]$DefaultOllamaModel = ""
  )

  $defaultProviderIndex = if ($DefaultProvider -eq "ollama") { 2 } else { 1 }
  $providerChoice = Read-MenuChoice -Title ("{0} provider" -f $ModuleLabel) -DefaultIndex $defaultProviderIndex -Options @(
    [pscustomobject]@{ index = 1; label = "OpenAI"; description = "Hosted quality path." },
    [pscustomobject]@{ index = 2; label = "Ollama"; description = "Local fast or best-quality tier." }
  )
  if ($providerChoice.label -eq "OpenAI") {
    return [pscustomobject]@{
      provider = "openai"
      model = Get-OpenAiModelChoice -ModuleLabel $ModuleLabel -RecommendedModel $DefaultOpenAiModel
    }
  }

  return [pscustomobject]@{
    provider = "ollama"
    model = Get-OllamaModelChoice `
      -ModuleKey $ModuleKey `
      -ModuleLabel $ModuleLabel `
      -DefaultModel $(if ([string]::IsNullOrWhiteSpace($DefaultOllamaModel)) { Get-LauncherFastOllamaModel -ModuleKey $ModuleKey } else { $DefaultOllamaModel })
  }
}

function Get-OllamaCommand {
  return Get-Command "ollama" -ErrorAction SilentlyContinue
}

function Test-OllamaModelInstalled {
  param([string]$ModelName)

  $ollamaCommand = Get-OllamaCommand
  if (-not $ollamaCommand) {
    return $false
  }

  $output = & $ollamaCommand.Source list 2>&1
  if ($LASTEXITCODE -ne 0) {
    return $false
  }

  $lines = @($output | ForEach-Object { $_.ToString().Trim() } | Where-Object { $_ })
  foreach ($line in $lines) {
    if ($line -match ("^{0}(?:\\s|:)" -f [Regex]::Escape($ModelName)) -or $line -like "$ModelName*") {
      return $true
    }
  }
  return $false
}

function Install-OllamaModel {
  param([string]$ModelName)

  $ollamaCommand = Get-OllamaCommand
  if (-not $ollamaCommand) {
    throw "Ollama is not installed or not on PATH. Install Ollama first, or choose an OpenAI preset."
  }

  Write-LauncherLog ("Installing Ollama model {0}..." -f $ModelName) "WARN"
  & $ollamaCommand.Source pull $ModelName
  if ($LASTEXITCODE -ne 0) {
    throw "Failed to install Ollama model '$ModelName'."
  }
  Write-LauncherLog ("Installed Ollama model {0}." -f $ModelName)
}

function Get-LauncherSelectionSummaryLines {
  param([object]$Selection)

  $lines = @()
  foreach ($moduleKey in @("module2", "module3", "module4")) {
    $label = Get-LauncherModuleLabel -ModuleKey $moduleKey
    $module = $Selection.$moduleKey
    $effective = if ([string]::IsNullOrWhiteSpace([string]$module.provider) -or [string]::IsNullOrWhiteSpace([string]$module.model)) {
      "blocked"
    } else {
      "{0} / {1}" -f $module.provider, $module.model
    }
    $desiredProvider = if ($module.PSObject.Properties.Name -contains "desired_provider") { [string]$module.desired_provider } else { [string]$module.provider }
    $desiredModel = if ($module.PSObject.Properties.Name -contains "desired_model") { [string]$module.desired_model } else { [string]$module.model }
    $desired = "{0} / {1}" -f $desiredProvider, $desiredModel
    if ($desired -ne $effective) {
      $lines += ("{0}: {1} (requested {2})" -f $label, $effective, $desired)
    } else {
      $lines += ("{0}: {1}" -f $label, $effective)
    }
    if ($module.PSObject.Properties.Name -contains "fallback_reason" -and -not [string]::IsNullOrWhiteSpace([string]$module.fallback_reason)) {
      $lines += ("{0} note: {1}" -f $label, [string]$module.fallback_reason)
    }
    if ($module.PSObject.Properties.Name -contains "fallback_confirmed" -and [bool]$module.fallback_confirmed) {
      $lines += ("{0} note: Ollama fallback was user-confirmed for this launch." -f $label)
    }
  }

  return $lines
}

function Confirm-LauncherOpenAiFallback {
  param([object[]]$BlockedModules)

  Write-Host ""
  Write-Host "OpenAI is unavailable for one or more requested modules." -ForegroundColor Yellow
  foreach ($module in @($BlockedModules)) {
    Write-Host ("  {0}: {1}" -f [string]$module.label, [string]$module.fallback_reason) -ForegroundColor Yellow
    if (-not [string]::IsNullOrWhiteSpace([string]$module.retry_hint)) {
      Write-Host ("     {0}" -f [string]$module.retry_hint) -ForegroundColor DarkGray
    }
  }

  return Read-MenuChoice -Title "Choose how to continue this launch" -DefaultIndex 1 -Options @(
    [pscustomobject]@{
      index = 1
      label = "Use Ollama for affected modules"
      description = "Keep the requested OpenAI runtime where it works, and switch only the blocked modules to the fast local fallback tier for this launch."
    },
    [pscustomobject]@{
      index = 2
      label = "Back to provider selection"
      description = "Return to the launcher menu without starting services."
    }
  )
}

function Apply-LauncherSelectionEnv {
  param([object]$Selection)

  foreach ($name in @(
    "LAUNCHER_AI_PRESET",
    "LAUNCHER_SELECTION_SOURCE",
    "LAUNCHER_COST_NOTE",
    "LAUNCHER_QUALITY_NOTE",
    "LAUNCHER_DESIRED_MODULE2_PROVIDER",
    "LAUNCHER_DESIRED_MODULE2_MODEL",
    "LAUNCHER_DESIRED_MODULE3_PROVIDER",
    "LAUNCHER_DESIRED_MODULE3_MODEL",
    "LAUNCHER_DESIRED_MODULE4_PROVIDER",
    "LAUNCHER_DESIRED_MODULE4_MODEL",
    "LAUNCHER_EFFECTIVE_MODULE2_PROVIDER",
    "LAUNCHER_EFFECTIVE_MODULE2_MODEL",
    "LAUNCHER_MODULE2_FALLBACK_REASON",
    "LAUNCHER_MODULE2_FALLBACK_CONFIRMED",
    "LAUNCHER_MODULE2_RETRY_HINT",
    "LAUNCHER_EFFECTIVE_MODULE3_PROVIDER",
    "LAUNCHER_EFFECTIVE_MODULE3_MODEL",
    "LAUNCHER_MODULE3_FALLBACK_REASON",
    "LAUNCHER_MODULE3_FALLBACK_CONFIRMED",
    "LAUNCHER_MODULE3_RETRY_HINT",
    "LAUNCHER_EFFECTIVE_MODULE4_PROVIDER",
    "LAUNCHER_EFFECTIVE_MODULE4_MODEL",
    "LAUNCHER_MODULE4_FALLBACK_REASON",
    "LAUNCHER_MODULE4_FALLBACK_CONFIRMED",
    "LAUNCHER_MODULE4_RETRY_HINT",
    "LAUNCHER_MODULE2_PROVIDER",
    "LAUNCHER_MODULE2_MODEL",
    "LAUNCHER_MODULE3_PROVIDER",
    "LAUNCHER_MODULE3_MODEL",
    "LAUNCHER_MODULE4_PROVIDER",
    "LAUNCHER_MODULE4_MODEL",
    "MODULE2_ALLOW_OLLAMA_FALLBACK",
    "MODULE3_ALLOW_OLLAMA_FALLBACK",
    "MODULE4_ALLOW_OLLAMA_FALLBACK",
    "MODULE2_LLM_PROVIDER",
    "MODULE3_LLM_PROVIDER",
    "MODULE4_LLM_PROVIDER",
    "OPENAI_MODEL",
    "MODULE3_OPENAI_MODEL",
    "MODULE4_OPENAI_MODEL",
    "OLLAMA_BASE_URL",
    "OLLAMA_MODEL",
    "MODULE3_OLLAMA_BASE_URL",
    "MODULE3_OLLAMA_MODEL",
    "MODULE4_OLLAMA_BASE_URL",
    "MODULE4_OLLAMA_MODEL"
  )) {
    Set-ScopedProcessEnvValue -Name $name -Value $null
  }

  Set-ScopedProcessEnvValue -Name "LAUNCHER_AI_PRESET" -Value $Selection.preset_key
  Set-ScopedProcessEnvValue -Name "LAUNCHER_SELECTION_SOURCE" -Value "launcher"
  Set-ScopedProcessEnvValue -Name "LAUNCHER_COST_NOTE" -Value $Selection.cost_note
  Set-ScopedProcessEnvValue -Name "LAUNCHER_QUALITY_NOTE" -Value $Selection.quality_note
  Set-ScopedProcessEnvValue -Name "LAUNCHER_DESIRED_MODULE2_PROVIDER" -Value ($(if ($Selection.module2.PSObject.Properties.Name -contains "desired_provider") { $Selection.module2.desired_provider } else { $Selection.module2.provider }))
  Set-ScopedProcessEnvValue -Name "LAUNCHER_DESIRED_MODULE2_MODEL" -Value ($(if ($Selection.module2.PSObject.Properties.Name -contains "desired_model") { $Selection.module2.desired_model } else { $Selection.module2.model }))
  Set-ScopedProcessEnvValue -Name "LAUNCHER_DESIRED_MODULE3_PROVIDER" -Value ($(if ($Selection.module3.PSObject.Properties.Name -contains "desired_provider") { $Selection.module3.desired_provider } else { $Selection.module3.provider }))
  Set-ScopedProcessEnvValue -Name "LAUNCHER_DESIRED_MODULE3_MODEL" -Value ($(if ($Selection.module3.PSObject.Properties.Name -contains "desired_model") { $Selection.module3.desired_model } else { $Selection.module3.model }))
  Set-ScopedProcessEnvValue -Name "LAUNCHER_DESIRED_MODULE4_PROVIDER" -Value ($(if ($Selection.module4.PSObject.Properties.Name -contains "desired_provider") { $Selection.module4.desired_provider } else { $Selection.module4.provider }))
  Set-ScopedProcessEnvValue -Name "LAUNCHER_DESIRED_MODULE4_MODEL" -Value ($(if ($Selection.module4.PSObject.Properties.Name -contains "desired_model") { $Selection.module4.desired_model } else { $Selection.module4.model }))
  Set-ScopedProcessEnvValue -Name "LAUNCHER_EFFECTIVE_MODULE2_PROVIDER" -Value $Selection.module2.provider
  Set-ScopedProcessEnvValue -Name "LAUNCHER_EFFECTIVE_MODULE2_MODEL" -Value $Selection.module2.model
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE2_FALLBACK_REASON" -Value $Selection.module2.fallback_reason
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE2_RETRY_HINT" -Value $Selection.module2.retry_hint
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE2_FALLBACK_CONFIRMED" -Value ($(if ($Selection.module2.PSObject.Properties.Name -contains "fallback_confirmed" -and [bool]$Selection.module2.fallback_confirmed) { "true" } else { $null }))
  Set-ScopedProcessEnvValue -Name "LAUNCHER_EFFECTIVE_MODULE3_PROVIDER" -Value $Selection.module3.provider
  Set-ScopedProcessEnvValue -Name "LAUNCHER_EFFECTIVE_MODULE3_MODEL" -Value $Selection.module3.model
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE3_FALLBACK_REASON" -Value $Selection.module3.fallback_reason
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE3_RETRY_HINT" -Value $Selection.module3.retry_hint
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE3_FALLBACK_CONFIRMED" -Value ($(if ($Selection.module3.PSObject.Properties.Name -contains "fallback_confirmed" -and [bool]$Selection.module3.fallback_confirmed) { "true" } else { $null }))
  Set-ScopedProcessEnvValue -Name "LAUNCHER_EFFECTIVE_MODULE4_PROVIDER" -Value $Selection.module4.provider
  Set-ScopedProcessEnvValue -Name "LAUNCHER_EFFECTIVE_MODULE4_MODEL" -Value $Selection.module4.model
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE4_FALLBACK_REASON" -Value $Selection.module4.fallback_reason
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE4_RETRY_HINT" -Value $Selection.module4.retry_hint
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE4_FALLBACK_CONFIRMED" -Value ($(if ($Selection.module4.PSObject.Properties.Name -contains "fallback_confirmed" -and [bool]$Selection.module4.fallback_confirmed) { "true" } else { $null }))
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE2_PROVIDER" -Value $Selection.module2.provider
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE2_MODEL" -Value $Selection.module2.model
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE3_PROVIDER" -Value $Selection.module3.provider
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE3_MODEL" -Value $Selection.module3.model
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE4_PROVIDER" -Value $Selection.module4.provider
  Set-ScopedProcessEnvValue -Name "LAUNCHER_MODULE4_MODEL" -Value $Selection.module4.model

  $module2RequestedProvider = if ($Selection.module2.PSObject.Properties.Name -contains "desired_provider") { [string]$Selection.module2.desired_provider } else { [string]$Selection.module2.provider }
  $module3RequestedProvider = if ($Selection.module3.PSObject.Properties.Name -contains "desired_provider") { [string]$Selection.module3.desired_provider } else { [string]$Selection.module3.provider }
  $module4RequestedProvider = if ($Selection.module4.PSObject.Properties.Name -contains "desired_provider") { [string]$Selection.module4.desired_provider } else { [string]$Selection.module4.provider }

  Set-ScopedProcessEnvValue -Name "MODULE2_ALLOW_OLLAMA_FALLBACK" -Value ($(if ($module2RequestedProvider -eq "openai" -and $Selection.module2.provider -eq "openai") { "false" } else { "true" }))
  Set-ScopedProcessEnvValue -Name "MODULE3_ALLOW_OLLAMA_FALLBACK" -Value ($(if ($module3RequestedProvider -eq "openai" -and $Selection.module3.provider -eq "openai") { "false" } else { "true" }))
  Set-ScopedProcessEnvValue -Name "MODULE4_ALLOW_OLLAMA_FALLBACK" -Value ($(if ($module4RequestedProvider -eq "openai" -and $Selection.module4.provider -eq "openai") { "false" } else { "true" }))

  Set-ScopedProcessEnvValue -Name "MODULE2_LLM_PROVIDER" -Value $Selection.module2.provider
  Set-ScopedProcessEnvValue -Name "MODULE3_LLM_PROVIDER" -Value $Selection.module3.provider
  Set-ScopedProcessEnvValue -Name "MODULE4_LLM_PROVIDER" -Value $Selection.module4.provider

  if ($Selection.module2.provider -eq "openai") {
    Set-ScopedProcessEnvValue -Name "OPENAI_MODEL" -Value $Selection.module2.model
  } else {
    Set-ScopedProcessEnvValue -Name "OLLAMA_MODEL" -Value $Selection.module2.model
    $module2BaseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
    if ([string]::IsNullOrWhiteSpace($module2BaseUrl)) {
      $module2BaseUrl = "http://127.0.0.1:11434"
    }
    Set-ScopedProcessEnvValue -Name "OLLAMA_BASE_URL" -Value $module2BaseUrl
  }

  if ($Selection.module3.provider -eq "openai") {
    Set-ScopedProcessEnvValue -Name "MODULE3_OPENAI_MODEL" -Value $Selection.module3.model
  } else {
    Set-ScopedProcessEnvValue -Name "MODULE3_OLLAMA_MODEL" -Value $Selection.module3.model
    $module3BaseUrl = Get-ResolvedEnvValue -Name "MODULE3_OLLAMA_BASE_URL"
    if ([string]::IsNullOrWhiteSpace($module3BaseUrl)) {
      $module3BaseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
    }
    if ([string]::IsNullOrWhiteSpace($module3BaseUrl)) {
      $module3BaseUrl = "http://127.0.0.1:11434"
    }
    Set-ScopedProcessEnvValue -Name "MODULE3_OLLAMA_BASE_URL" -Value $module3BaseUrl
  }

  if ($Selection.module4.provider -eq "openai") {
    Set-ScopedProcessEnvValue -Name "MODULE4_OPENAI_MODEL" -Value $Selection.module4.model
  } else {
    Set-ScopedProcessEnvValue -Name "MODULE4_OLLAMA_MODEL" -Value $Selection.module4.model
    $module4BaseUrl = Get-ResolvedEnvValue -Name "MODULE4_OLLAMA_BASE_URL"
    if ([string]::IsNullOrWhiteSpace($module4BaseUrl)) {
      $module4BaseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
    }
    if ([string]::IsNullOrWhiteSpace($module4BaseUrl)) {
      $module4BaseUrl = "http://127.0.0.1:11434"
    }
    Set-ScopedProcessEnvValue -Name "MODULE4_OLLAMA_BASE_URL" -Value $module4BaseUrl
  }
}

function Resolve-LauncherSelection {
  while ($true) {
    $presetChoice = Read-MenuChoice -Title "Choose the AI setup for this launch" -DefaultIndex 1 -Options @(
    [pscustomobject]@{ index = 1; label = "Recommended quality/cost"; description = "Module 2 and 3 on OpenAI gpt-5.4-mini, Module 4 on OpenAI gpt-5.4." },
    [pscustomobject]@{ index = 2; label = "Lower cost"; description = "All modules on OpenAI gpt-5.4-mini." },
    [pscustomobject]@{ index = 3; label = "Local fast fallback"; description = "All modules on Ollama phi4:14b for the fastest local path." },
    [pscustomobject]@{ index = 4; label = "Local best quality"; description = "Module 2 and 3 on qwen2.5:14b, Module 4 on qwen2.5:32b." },
    [pscustomobject]@{ index = 5; label = "Advanced"; description = "Choose provider and model per module." }
  )

    $selection = switch ($presetChoice.index) {
      1 { Get-LauncherPresetSelection -PresetKey "recommended_quality_cost" }
      2 { Get-LauncherPresetSelection -PresetKey "lower_cost" }
      3 { Get-LauncherPresetSelection -PresetKey "local_fast_fallback" }
      4 { Get-LauncherPresetSelection -PresetKey "local_best_quality" }
      default {
        New-AdvancedLauncherSelection `
          -Module2 (Get-ModuleSelection -ModuleKey "module2" -ModuleLabel "Module 2" -DefaultProvider "openai" -DefaultOpenAiModel "gpt-5.4-mini" -DefaultOllamaModel (Get-LauncherFastOllamaModel -ModuleKey "module2")) `
          -Module3 (Get-ModuleSelection -ModuleKey "module3" -ModuleLabel "Module 3" -DefaultProvider "openai" -DefaultOpenAiModel "gpt-5.4-mini" -DefaultOllamaModel (Get-LauncherBestOllamaModel -ModuleKey "module3")) `
          -Module4 (Get-ModuleSelection -ModuleKey "module4" -ModuleLabel "Module 4" -DefaultProvider "openai" -DefaultOpenAiModel "gpt-5.4" -DefaultOllamaModel (Get-LauncherBestOllamaModel -ModuleKey "module4"))
      }
    }

    Write-Host ""
    Write-Host ("Selected preset: {0}" -f $selection.preset_label) -ForegroundColor Green
    foreach ($line in (Get-LauncherSelectionSummaryLines -Selection $selection)) {
      Write-Host ("  {0}" -f $line)
    }
    Write-Host ("Cost note: {0}" -f $selection.cost_note) -ForegroundColor DarkGray
    Write-Host ("Quality note: {0}" -f $selection.quality_note) -ForegroundColor DarkGray

    $runnable = Ensure-LauncherSelectionIsRunnable -Selection $selection
    if ($runnable -eq $false) {
      continue
    }
    return $selection
  }
}

function Invoke-BackgroundFallbackLaunch {
  param(
    [switch]$StartBackend,
    [switch]$StartFrontend,
    [int]$EffectiveBackendPort,
    [int]$EffectiveFrontendPort
  )

  $fallbackJson = & (Join-Path $PSScriptRoot "start-dev.ps1") `
    -RepoRoot $repoRoot `
    -LogDirectory $logDirectory `
    -BackendHost $BackendHost `
      -BackendPort $EffectiveBackendPort `
      -FrontendPort $EffectiveFrontendPort `
      -ApiBaseUrl ("http://{0}:{1}" -f $BackendHost, $EffectiveBackendPort) `
      -SkipModule2LlmPreflight `
      -LaunchMode Background `
      -ReuseBackend:(-not $StartBackend) `
      -ReuseFrontend:(-not $StartFrontend)

  $fallback = $fallbackJson | ConvertFrom-Json
  if ($fallback.backend_started) {
    Write-LauncherLog ("Started backend background fallback with PID {0}. Log: {1}" -f $fallback.backend_pid, $fallback.backend_log_path) "WARN"
  }
  if ($fallback.frontend_started) {
    Write-LauncherLog ("Started frontend background fallback with PID {0}. Log: {1}" -f $fallback.frontend_pid, $fallback.frontend_log_path) "WARN"
  }
  return $fallback
}

if ($MyInvocation.InvocationName -ne ".") {
try {
  Write-LauncherLog ("Repo root: {0}" -f $repoRoot)
  Write-LauncherLog ("Launcher logs: {0}" -f $logDirectory)
  Write-LauncherLog "Running one-click startup preflight..."

  Assert-CommandAvailable -Name "python" | Out-Null
  Assert-CommandAvailable -Name "npm.cmd" | Out-Null

  $missingBootstrapItems = @(Test-BootstrapNeeded)
  if ($missingBootstrapItems.Count -gt 0) {
    Write-LauncherLog ("Bootstrap required because these items are missing: {0}" -f ($missingBootstrapItems -join ", "))
    & (Join-Path $PSScriptRoot "bootstrap.ps1") -RepoRoot $repoRoot -LogPath $bootstrapLog
    Write-LauncherLog ("Bootstrap finished. Log: {0}" -f $bootstrapLog)
  } else {
    Write-LauncherLog "Bootstrap prerequisites already satisfied."
  }

  $launcherSelection = $null
  while ($null -eq $launcherSelection) {
    $requestedLauncherSelection = Resolve-LauncherSelection
    $launcherSelection = Resolve-EffectiveLauncherSelection -Selection $requestedLauncherSelection
  }
  Apply-LauncherSelectionEnv -Selection $launcherSelection
  foreach ($line in @($launcherSelection.ollama_backup_summary)) {
    Write-LauncherLog $line
  }
  Write-LauncherLog ("Launcher preset selected: {0}" -f $launcherSelection.preset_label)
  foreach ($line in (Get-LauncherSelectionSummaryLines -Selection $launcherSelection)) {
    Write-LauncherLog $line
  }
  Write-LauncherLog $launcherSelection.cost_note
  Write-LauncherLog $launcherSelection.quality_note
  Write-Host ""
  Write-Host "Effective AI runtime for this launch" -ForegroundColor Green
  foreach ($line in (Get-LauncherSelectionSummaryLines -Selection $launcherSelection)) {
    Write-Host ("  {0}" -f $line)
  }

  $module2Preflight = Invoke-Module2StrategistPreflight
  Invoke-BackendImportSanity
  Invoke-ContractsSanity

  $playwrightCli = Join-Path $repoRoot "frontend\node_modules\.bin\playwright.cmd"
  if (-not (Test-Path $playwrightCli)) {
    throw "Playwright CLI is missing at $playwrightCli"
  }
  Write-LauncherLog "Frontend and Playwright dependency presence check passed."

  $reuseBackend = $false
  $reuseFrontend = $false
  $effectiveBackendPort = $BackendPort
  $effectiveFrontendPort = $FrontendPort

  $compatibleBackendPort = Find-CompatibleBackendPort -Candidates @($BackendPort, ($BackendPort + 10), ($BackendPort + 11), 8010, 8011, 8020)
  if ($null -ne $compatibleBackendPort) {
    $reuseBackend = $true
    $effectiveBackendPort = [int]$compatibleBackendPort
    $backendHealthUrl = "http://$BackendHost`:$effectiveBackendPort/api/health"
    $demoDatasetsUrl = "http://$BackendHost`:$effectiveBackendPort/api/reference/demo-datasets"
    Write-LauncherLog ("Reusing existing compatible backend at {0}" -f $backendHealthUrl)
  } else {
    $backendPortOwner = Get-PortOwnerInfo -Port $BackendPort
    if ($backendPortOwner) {
      if (-not (Stop-ManagedProcessOnPort -Port $BackendPort -Label "backend")) {
        $fallbackBackendPort = Find-FreePort -Candidates @(( $BackendPort + 10 ), ( $BackendPort + 11 ), 8010, 8011, 8020)
        if (-not $fallbackBackendPort) {
          throw "Port $BackendPort is already occupied, and no fallback backend port was available. Blocking process: $(Format-PortOwner -PortOwner $backendPortOwner)"
        }

        $effectiveBackendPort = $fallbackBackendPort
        $backendHealthUrl = "http://$BackendHost`:$effectiveBackendPort/api/health"
        $demoDatasetsUrl = "http://$BackendHost`:$effectiveBackendPort/api/reference/demo-datasets"
        Write-LauncherLog ("Preferred backend port {0} is occupied by a non-managed process. Using fallback backend port {1}." -f $BackendPort, $effectiveBackendPort)
      }
    }
  }

  $stoppedFrontends = @(Stop-ManagedFrontendProcesses)
  if ($stoppedFrontends.Count -gt 0) {
    Write-LauncherLog ("Stopped {0} stale repo-managed frontend process(es) before restart." -f $stoppedFrontends.Count)
  }

  $frontendPortOwner = Get-PortOwnerInfo -Port $FrontendPort
  if ($frontendPortOwner) {
    if (-not (Stop-ManagedProcessOnPort -Port $FrontendPort -Label "frontend")) {
      $fallbackFrontendPort = Find-FreePort -Candidates @(( $FrontendPort + 1 ), ( $FrontendPort + 10 ), 3001, 3002, 3010)
      if (-not $fallbackFrontendPort) {
        throw "Port $FrontendPort is already occupied, and no fallback frontend port was available. Blocking process: $(Format-PortOwner -PortOwner $frontendPortOwner)"
      }

      $effectiveFrontendPort = $fallbackFrontendPort
      $frontendUrl = "http://127.0.0.1:$effectiveFrontendPort"
      Write-LauncherLog ("Preferred frontend port {0} is occupied by a non-managed process. Using fallback frontend port {1}." -f $FrontendPort, $effectiveFrontendPort)
    }
  }

  $startupJson = & (Join-Path $PSScriptRoot "start-dev.ps1") `
    -RepoRoot $repoRoot `
    -LogDirectory $logDirectory `
    -BackendHost $BackendHost `
    -BackendPort $effectiveBackendPort `
    -FrontendPort $effectiveFrontendPort `
    -ApiBaseUrl ("http://{0}:{1}" -f $BackendHost, $effectiveBackendPort) `
    -SkipModule2LlmPreflight `
    -LaunchMode Background `
    -ReuseBackend:$reuseBackend `
    -ReuseFrontend:$reuseFrontend

  $startup = $startupJson | ConvertFrom-Json
  $backendLogPath = [string]$startup.backend_log_path
  $frontendLogPath = [string]$startup.frontend_log_path
  $backendPid = if ($startup.backend_pid) { [int]$startup.backend_pid } else { 0 }
  $frontendPid = if ($startup.frontend_pid) { [int]$startup.frontend_pid } else { 0 }
  $backendLaunchMode = if ($startup.PSObject.Properties.Name -contains "launch_mode") { [string]$startup.launch_mode } else { "Windowed" }
  $frontendLaunchMode = $backendLaunchMode

  if ($startup.backend_started) {
    Write-LauncherLog ("Started backend {0} launch with PID {1}. Log: {2}" -f $backendLaunchMode.ToLowerInvariant(), $backendPid, $backendLogPath)
  }
  if ($startup.frontend_started) {
    Write-LauncherLog ("Started frontend {0} launch with PID {1}. Log: {2}" -f $frontendLaunchMode.ToLowerInvariant(), $frontendPid, $frontendLogPath)
  }

  if (-not $reuseBackend) {
    try {
      Wait-ForHealthyUrl -Name "Backend" -Check ${function:Test-BackendCompatible} -TimeoutSeconds 90 -LogPath $backendLogPath -ProcessId $backendPid
    } catch {
      if ($backendLaunchMode -ne "Background") {
        Write-LauncherLog ("Backend {0} launch failed. Falling back to background start.`n{1}" -f $backendLaunchMode.ToLowerInvariant(), $_.Exception.Message) "WARN"
        $fallback = Invoke-BackgroundFallbackLaunch -StartBackend -EffectiveBackendPort $effectiveBackendPort -EffectiveFrontendPort $effectiveFrontendPort
        if (-not $fallback.backend_started) {
          throw
        }
        $backendLogPath = [string]$fallback.backend_log_path
        $backendPid = if ($fallback.backend_pid) { [int]$fallback.backend_pid } else { 0 }
        $backendLaunchMode = [string]$fallback.launch_mode
        Wait-ForHealthyUrl -Name "Backend" -Check ${function:Test-BackendCompatible} -TimeoutSeconds 90 -LogPath $backendLogPath -ProcessId $backendPid
      } else {
        throw
      }
    }
  }

  if (-not $reuseFrontend) {
    try {
      Wait-ForHealthyUrl -Name "Frontend" -Check ${function:Test-FrontendHealthy} -TimeoutSeconds 120 -LogPath $frontendLogPath -ProcessId $frontendPid
    } catch {
      if ($frontendLaunchMode -ne "Background") {
        Write-LauncherLog ("Frontend {0} launch failed. Falling back to background start.`n{1}" -f $frontendLaunchMode.ToLowerInvariant(), $_.Exception.Message) "WARN"
        $fallback = Invoke-BackgroundFallbackLaunch -StartFrontend -EffectiveBackendPort $effectiveBackendPort -EffectiveFrontendPort $effectiveFrontendPort
        if (-not $fallback.frontend_started) {
          throw
        }
        $frontendLogPath = [string]$fallback.frontend_log_path
        $frontendPid = if ($fallback.frontend_pid) { [int]$fallback.frontend_pid } else { 0 }
        $frontendLaunchMode = [string]$fallback.launch_mode
        Wait-ForHealthyUrl -Name "Frontend" -Check ${function:Test-FrontendHealthy} -TimeoutSeconds 120 -LogPath $frontendLogPath -ProcessId $frontendPid
      } else {
        throw
      }
    }
  }

  Write-LauncherLog "Both services are healthy."
  Write-LauncherLog ("Frontend URL: {0}" -f $frontendUrl)
  Write-LauncherLog ("Backend health URL: {0}" -f $backendHealthUrl)
  if ($module2Preflight.status -ne "ready") {
    Write-LauncherLog ("Module 2 AI remains blocked after startup: {0}" -f $module2Preflight.message) "WARN"
    if ($module2Preflight.retry_hint) {
      Write-LauncherLog $module2Preflight.retry_hint "WARN"
    }
  }

  if (-not $NoBrowser) {
    Start-Process $frontendUrl | Out-Null
    Write-LauncherLog "Opened the browser."
  } else {
    Write-LauncherLog "NoBrowser flag set. Skipping automatic browser launch."
  }

  Write-Host ""
  Write-Host "App is ready." -ForegroundColor Green
  Write-Host ("Frontend: {0}" -f $frontendUrl)
  Write-Host ("Backend health: {0}" -f $backendHealthUrl)
  Write-Host ("Logs: {0}" -f $logDirectory)
  Show-Module2LauncherWarning -PreflightResult $module2Preflight
} catch {
  Show-FailureAndPause -Message $_.Exception.Message
  exit 1
}
}
