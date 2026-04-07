[CmdletBinding()]
param(
  [string]$RepoRoot,
  [ValidateSet("HardFail", "SoftFail")]
  [string]$FailureMode = "HardFail",
  [switch]$SkipInstallPrompt
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
  $PSNativeCommandUseErrorActionPreference = $false
}

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
  $scriptRoot = if (-not [string]::IsNullOrWhiteSpace($PSScriptRoot)) {
    $PSScriptRoot
  } elseif ($MyInvocation.MyCommand.Path) {
    Split-Path -Parent $MyInvocation.MyCommand.Path
  } else {
    (Get-Location).Path
  }
  $RepoRoot = (Resolve-Path (Join-Path $scriptRoot "..")).Path
}

function Backup-WriteMessage {
  param(
    [string]$Message,
    [string]$Level = "INFO"
  )

  $color = switch ($Level) {
    "WARN" { "Yellow" }
    "ERROR" { "Red" }
    default { "Cyan" }
  }

  Write-Host ("[{0}] {1}" -f $Level, $Message) -ForegroundColor $color
}

function Backup-GetOllamaCommand {
  return Get-Command "ollama" -ErrorAction SilentlyContinue
}

function Backup-ResolveBackendPython {
  param([string]$ResolvedRepoRoot)

  $backendPython = Join-Path $ResolvedRepoRoot "backend\.venv\Scripts\python.exe"
  if (-not (Test-Path $backendPython)) {
    throw "CONFIG: Backend virtual environment not found at '$backendPython'. Run scripts/bootstrap.ps1 first."
  }
  return $backendPython
}

function Backup-SetScopedProcessEnvValue {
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

function Backup-InvokeBackendLlmProbe {
  param(
    [string]$ResolvedRepoRoot,
    [string]$BackendPython,
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey,
    [ValidateSet("resolve", "smoke")]
    [string]$Mode = "resolve"
  )

  $probeScript = Join-Path $ResolvedRepoRoot "backend\scripts\llm_probe.py"
  if (-not (Test-Path $probeScript)) {
    throw "CONFIG: Backend LLM probe is missing at '$probeScript'."
  }

  $output = & $BackendPython $probeScript --module $ModuleKey --mode $Mode 2>&1
  if ($LASTEXITCODE -ne 0) {
    throw ("Backend LLM probe failed for {0}.`n{1}" -f $ModuleKey, (($output | ForEach-Object { $_.ToString() }) -join "`n"))
  }

  $jsonText = (($output | ForEach-Object { $_.ToString() }) -join "`n").Trim()
  if ([string]::IsNullOrWhiteSpace($jsonText)) {
    throw "Backend LLM probe returned no JSON payload for $ModuleKey."
  }

  try {
    return $jsonText | ConvertFrom-Json
  } catch {
    throw "Backend LLM probe returned invalid JSON for $ModuleKey.`nRaw response: $jsonText"
  }
}

function Backup-TestOllamaReachable {
  param([string]$BaseUrl)

  $tagsUrl = $BaseUrl.TrimEnd("/") + "/api/tags"
  try {
    $payload = Invoke-RestMethod -Uri $tagsUrl -Method Get -TimeoutSec 5 -ErrorAction Stop
    return [pscustomobject]@{
      reachable = $true
      url = $tagsUrl
      payload = $payload
      message = ""
    }
  } catch {
    return [pscustomobject]@{
      reachable = $false
      url = $tagsUrl
      payload = $null
      message = [string]$_.Exception.Message
    }
  }
}

function Backup-TestIsLoopbackOllamaUrl {
  param([string]$BaseUrl)

  try {
    $uri = [Uri]$BaseUrl
  } catch {
    return $false
  }

  return $uri.Host -in @("localhost", "127.0.0.1", "::1")
}

function Backup-TestIsConnectionRefusedMessage {
  param([string]$Message)

  return $Message -match "10061|actively refused|connection refused"
}

function Backup-EnsureOllamaRunning {
  param([string]$BaseUrl)

  $probe = Backup-TestOllamaReachable -BaseUrl $BaseUrl
  if ($probe.reachable) {
    return $probe
  }

  if (-not (Backup-TestIsLoopbackOllamaUrl -BaseUrl $BaseUrl)) {
    throw "Ollama is unavailable at $($probe.url). $($probe.message)"
  }

  if (-not (Backup-TestIsConnectionRefusedMessage -Message $probe.message)) {
    throw "Ollama is unavailable at $($probe.url). $($probe.message)"
  }

  $ollamaCommand = Backup-GetOllamaCommand
  if (-not $ollamaCommand) {
    throw "Ollama is not installed or not on PATH. Install Ollama before preparing the local backup path."
  }

  Backup-WriteMessage ("Ollama is not reachable at {0}. Attempting to start the local service." -f $probe.url) "WARN"
  $process = Start-Process -FilePath $ollamaCommand.Source -ArgumentList "serve" -WindowStyle Hidden -PassThru
  Backup-WriteMessage ("Started local Ollama service with PID {0}." -f $process.Id) "WARN"

  $deadline = (Get-Date).AddSeconds(20)
  do {
    Start-Sleep -Milliseconds 750
    $probe = Backup-TestOllamaReachable -BaseUrl $BaseUrl
    if ($probe.reachable) {
      Backup-WriteMessage ("Ollama responded at {0} after auto-start." -f $probe.url)
      return $probe
    }
  } while ((Get-Date) -lt $deadline)

  throw "Ollama was started locally, but $($probe.url) did not become reachable within 20 seconds."
}

function Backup-GetInstalledOllamaModels {
  param([object]$Payload)

  $installedModels = @()
  if ($Payload -and $Payload.PSObject.Properties.Name -contains "models") {
    foreach ($item in @($Payload.models)) {
      $name = ""
      if ($item -and $item.PSObject.Properties.Name -contains "name") {
        $name = [string]$item.name
      } elseif ($item -and $item.PSObject.Properties.Name -contains "model") {
        $name = [string]$item.model
      }
      if (-not [string]::IsNullOrWhiteSpace($name)) {
        $installedModels += $name.Trim()
      }
    }
  }
  return @($installedModels)
}

function Backup-TestOllamaModelInstalled {
  param(
    [string]$BaseUrl,
    [string]$ModelName
  )

  $probe = Backup-EnsureOllamaRunning -BaseUrl $BaseUrl
  $installedModels = @(Backup-GetInstalledOllamaModels -Payload $probe.payload)
  $matches = $installedModels -contains $ModelName -or ($installedModels | Where-Object { $_ -like "${ModelName}:*" } | Select-Object -First 1)
  return [pscustomobject]@{
    installed = [bool]$matches
    installed_models = $installedModels
    message = if ($matches) {
      ""
    } else {
      "Ollama model '$ModelName' is not installed. Available models: [$($installedModels -join ', ')]"
    }
  }
}

function Backup-ReadChoice {
  while ($true) {
    Write-Host ""
    Write-Host "Local fallback model phi4:14b is required for the fast local fallback tier."
    Write-Host "  1. Install phi4:14b now"
    Write-Host "  2. Cancel"
    $choice = Read-Host "Choose 1-2"
    if ($choice -in @("", "1")) {
      return 1
    }
    if ($choice -eq "2") {
      return 2
    }
  }
}

function Backup-InstallOllamaModel {
  param([string]$ModelName)

  $ollamaCommand = Backup-GetOllamaCommand
  if (-not $ollamaCommand) {
    throw "Ollama is not installed or not on PATH. Install Ollama before preparing the local backup path."
  }

  Backup-WriteMessage ("Installing Ollama model {0}..." -f $ModelName) "WARN"
  & $ollamaCommand.Source pull $ModelName
  if ($LASTEXITCODE -ne 0) {
    throw "Failed to install Ollama model '$ModelName'."
  }
  Backup-WriteMessage ("Installed Ollama model {0}." -f $ModelName)
}

function Backup-AssertModelStatusShape {
  param([object]$ModelStatus)

  $propertyNames = @()
  if ($null -ne $ModelStatus -and $null -ne $ModelStatus.PSObject) {
    $propertyNames = @($ModelStatus.PSObject.Properties | ForEach-Object { [string]$_.Name })
  }

  $missing = @()
  foreach ($name in @("installed", "installed_models", "message")) {
    if ($propertyNames -notcontains $name) {
      $missing += $name
    }
  }

  if ($missing.Count -gt 0) {
    $actualType = if ($null -eq $ModelStatus) { "<null>" } else { $ModelStatus.GetType().FullName }
    throw (
      "Launcher integration error: backup helper returned an invalid shape " +
      "(possible script helper collision). Missing properties: [{0}]. Actual type: {1}." -f
      ($missing -join ", "),
      $actualType
    )
  }
}

function Invoke-OllamaBackupSetup {
  [CmdletBinding()]
  param(
    [string]$ResolvedRepoRoot = (Resolve-Path $RepoRoot).Path,
    [ValidateSet("HardFail", "SoftFail")]
    [string]$FailureMode = "HardFail",
    [switch]$SkipInstallPrompt,
    [string[]]$ModuleKeys = @("module2", "module3", "module4")
  )

  $baseUrl = [Environment]::GetEnvironmentVariable("OLLAMA_BASE_URL", "Process")
  if ([string]::IsNullOrWhiteSpace($baseUrl)) {
    $baseUrl = [Environment]::GetEnvironmentVariable("OLLAMA_BASE_URL", "User")
  }
  if ([string]::IsNullOrWhiteSpace($baseUrl)) {
    $baseUrl = "http://127.0.0.1:11434"
  }
  $modelName = "phi4:14b"
  $backendPython = Backup-ResolveBackendPython -ResolvedRepoRoot $ResolvedRepoRoot
  $normalizedModuleKeys = @(
    $ModuleKeys |
      Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) } |
      ForEach-Object { [string]$_.Trim().ToLowerInvariant() } |
      Select-Object -Unique
  )
  if ($normalizedModuleKeys.Count -eq 0) {
    $normalizedModuleKeys = @("module2", "module3", "module4")
  }
  $invalidModuleKeys = @($normalizedModuleKeys | Where-Object { $_ -notin @("module2", "module3", "module4") })
  if ($invalidModuleKeys.Count -gt 0) {
    throw ("Unsupported module keys for Ollama backup setup: {0}" -f ($invalidModuleKeys -join ", "))
  }

  try {
    $ollamaCommand = Backup-GetOllamaCommand
    if (-not $ollamaCommand) {
      throw "Ollama is not installed or not on PATH. Install Ollama before relying on the fast local fallback tier."
    }

    $modelStatus = Backup-TestOllamaModelInstalled -BaseUrl $baseUrl -ModelName $modelName
    Backup-AssertModelStatusShape -ModelStatus $modelStatus
    if (-not $modelStatus.installed) {
      if ($SkipInstallPrompt) {
        throw ([string]$modelStatus.message)
      }
      $choice = Backup-ReadChoice
      if ($choice -ne 1) {
        throw "phi4:14b is required for the fast local fallback tier."
      }
      Backup-InstallOllamaModel -ModelName $modelName
      $modelStatus = Backup-TestOllamaModelInstalled -BaseUrl $baseUrl -ModelName $modelName
      Backup-AssertModelStatusShape -ModelStatus $modelStatus
      if (-not $modelStatus.installed) {
        throw ([string]$modelStatus.message)
      }
    }

    $previousValues = @{}
    foreach ($name in @(
      "MODULE2_LLM_PROVIDER",
      "MODULE3_LLM_PROVIDER",
      "MODULE4_LLM_PROVIDER",
      "OLLAMA_BASE_URL",
      "OLLAMA_MODEL",
      "MODULE3_OLLAMA_BASE_URL",
      "MODULE3_OLLAMA_MODEL",
      "MODULE4_OLLAMA_BASE_URL",
      "MODULE4_OLLAMA_MODEL"
    )) {
      $previousValues[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
    }

    try {
      foreach ($moduleKey in $normalizedModuleKeys) {
        switch ($moduleKey) {
          "module2" {
            Backup-SetScopedProcessEnvValue -Name "MODULE2_LLM_PROVIDER" -Value "ollama"
            Backup-SetScopedProcessEnvValue -Name "OLLAMA_BASE_URL" -Value $baseUrl
            Backup-SetScopedProcessEnvValue -Name "OLLAMA_MODEL" -Value $modelName
          }
          "module3" {
            Backup-SetScopedProcessEnvValue -Name "MODULE3_LLM_PROVIDER" -Value "ollama"
            Backup-SetScopedProcessEnvValue -Name "MODULE3_OLLAMA_BASE_URL" -Value $baseUrl
            Backup-SetScopedProcessEnvValue -Name "MODULE3_OLLAMA_MODEL" -Value $modelName
          }
          "module4" {
            Backup-SetScopedProcessEnvValue -Name "MODULE4_LLM_PROVIDER" -Value "ollama"
            Backup-SetScopedProcessEnvValue -Name "MODULE4_OLLAMA_BASE_URL" -Value $baseUrl
            Backup-SetScopedProcessEnvValue -Name "MODULE4_OLLAMA_MODEL" -Value $modelName
          }
        }
      }

      $moduleResults = foreach ($moduleKey in $normalizedModuleKeys) {
        Backup-InvokeBackendLlmProbe -ResolvedRepoRoot $ResolvedRepoRoot -BackendPython $backendPython -ModuleKey $moduleKey -Mode "smoke"
      }
    } finally {
      foreach ($entry in $previousValues.GetEnumerator()) {
        Backup-SetScopedProcessEnvValue -Name $entry.Key -Value ([string]$entry.Value)
      }
    }

    $blocked = @($moduleResults | Where-Object { [string]$_.status -eq "blocked" })
    if ($blocked.Count -gt 0) {
      $messages = @($blocked | ForEach-Object {
        $reason = if ($_.PSObject.Properties.Name -contains "fallback_reason" -and -not [string]::IsNullOrWhiteSpace([string]$_.fallback_reason)) {
          [string]$_.fallback_reason
        } else {
          "blocked"
        }
        "{0}: {1}" -f $_.module, $reason
      })
      throw ("Ollama backup smoke checks failed. " + ($messages -join " | "))
    }

    $summary = @(
      "Ollama CLI found on PATH.",
      "Ollama service responded at $baseUrl.",
      "Model $modelName is installed."
    )
    foreach ($moduleResult in @($moduleResults)) {
      $moduleLabel = switch ([string]$moduleResult.module) {
        "module2" { "Module 2" }
        "module3" { "Module 3" }
        default { "Module 4" }
      }
      $summary += ("{0} smoke: {1} / {2}." -f $moduleLabel, $moduleResult.effective_provider, $moduleResult.effective_model)
    }

    return [pscustomobject]@{
      status = "ready"
      provider = "ollama"
      model = $modelName
      base_url = $baseUrl
      summary = $summary
      module_results = $moduleResults
    }
  } catch {
    $message = [string]$_.Exception.Message
    if ($FailureMode -eq "SoftFail") {
      Backup-WriteMessage $message "WARN"
      return [pscustomobject]@{
        status = "blocked"
        provider = "ollama"
        model = "phi4:14b"
        base_url = $baseUrl
        summary = @($message)
        module_results = @()
      }
    }
    throw
  }
}

if ($MyInvocation.InvocationName -ne ".") {
  $result = Invoke-OllamaBackupSetup -ResolvedRepoRoot $RepoRoot -FailureMode $FailureMode -SkipInstallPrompt:$SkipInstallPrompt
  if ($result.status -eq "ready") {
    Write-Host ""
    Write-Host "Ollama backup ready." -ForegroundColor Green
    foreach ($line in @($result.summary)) {
      Write-Host ("- {0}" -f $line)
    }
  } else {
    Backup-WriteMessage ($result.summary -join " ") "WARN"
  }
}
