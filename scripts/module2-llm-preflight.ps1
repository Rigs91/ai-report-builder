[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
  $PSNativeCommandUseErrorActionPreference = $false
}

function Invoke-Module2LlmPreflight {
  [CmdletBinding()]
  param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [ValidateSet("HardFail", "SoftFail")]
    [string]$FailureMode = "HardFail",
    [scriptblock]$WriteLog
  )

  function Module2Preflight-WriteLog {
    param(
      [string]$Message,
      [string]$Level = "INFO"
    )

    if ($WriteLog) {
      & $WriteLog $Message $Level
    }
  }

  function Module2Preflight-GetEnvValue {
    param([string]$Name)

    $value = [Environment]::GetEnvironmentVariable($Name, "Process")
    $testMode = [Environment]::GetEnvironmentVariable("MODULE2_LLM_TEST_MODE", "Process")
    if (-not [string]::IsNullOrWhiteSpace($testMode)) {
      return $value
    }
    if ([string]::IsNullOrWhiteSpace($value)) {
      $value = [Environment]::GetEnvironmentVariable($Name, "User")
    }
    if ([string]::IsNullOrWhiteSpace($value)) {
      $value = [Environment]::GetEnvironmentVariable($Name, "Machine")
    }

    return $value
  }

  function Module2Preflight-ResolveBackendPython {
    param([string]$ResolvedRepoRoot)

    $backendPython = Join-Path $ResolvedRepoRoot "backend\.venv\Scripts\python.exe"
    if (-not (Test-Path $backendPython)) {
      throw "CONFIG: Backend virtual environment not found at '$backendPython'. Run scripts/bootstrap.ps1 first."
    }
    return $backendPython
  }

  function Module2Preflight-InvokeBackendLlmProbe {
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

    $previousRepoRoot = $env:CODEX_REPO_ROOT
    $env:CODEX_REPO_ROOT = $ResolvedRepoRoot
    $previousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"

    try {
      $output = & $BackendPython $probeScript --module $ModuleKey --mode $Mode 2>&1
      $exitCode = $LASTEXITCODE
    } finally {
      $ErrorActionPreference = $previousErrorActionPreference
      if ($null -eq $previousRepoRoot) {
        Remove-Item Env:CODEX_REPO_ROOT -ErrorAction SilentlyContinue
      } else {
        $env:CODEX_REPO_ROOT = $previousRepoRoot
      }
    }

    $jsonText = (($output | ForEach-Object { $_.ToString() }) -join "`n").Trim()
    if ([string]::IsNullOrWhiteSpace($jsonText)) {
      throw "SMOKE: Backend LLM probe returned no JSON payload for $ModuleKey."
    }

    try {
      $payload = $jsonText | ConvertFrom-Json
    } catch {
      throw "SMOKE: Backend LLM probe returned invalid JSON for $ModuleKey.`nRaw response: $jsonText"
    }

    if ($exitCode -ne 0) {
      $message = if ($payload -and $payload.PSObject.Properties.Name -contains "fallback_reason" -and -not [string]::IsNullOrWhiteSpace([string]$payload.fallback_reason)) {
        [string]$payload.fallback_reason
      } else {
        "Backend LLM probe failed for $ModuleKey."
      }
      throw $message
    }

    return $payload
  }

  function Module2Preflight-NewResult {
    param(
      [string]$Status,
      [string]$Provider,
      [string]$Model,
      [string]$PreferredProvider = "",
      [string]$PreferredModel = "",
      [string[]]$Summary = @(),
      [string]$Endpoint = "",
      [string]$Message = "",
      [string]$RetryHint = "",
      [string]$FallbackReason = ""
    )

    return [pscustomobject]@{
      status = $Status
      provider = $Provider
      model = $Model
      preferred_provider = $PreferredProvider
      preferred_model = $PreferredModel
      summary = @($Summary | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) })
      endpoint = $Endpoint
      message = $Message
      retry_hint = $RetryHint
      fallback_reason = $FallbackReason
    }
  }

  function Module2Preflight-SetScopedProcessEnvValue {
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

  function Module2Preflight-TestIsLoopbackOllamaUrl {
    param([string]$BaseUrl)

    try {
      $uri = [Uri]$BaseUrl
    } catch {
      return $false
    }

    return $uri.Host -in @("localhost", "127.0.0.1", "::1")
  }

  function Module2Preflight-TestIsConnectionRefusedMessage {
    param([string]$Message)

    return $Message -match "10061|actively refused|connection refused"
  }

  function Module2Preflight-TestOllamaReachable {
    param([string]$BaseUrl)

    $tagsUrl = $BaseUrl.TrimEnd("/") + "/api/tags"
    try {
      $response = Invoke-WebRequest -Uri $tagsUrl -Method Get -TimeoutSec 5 -UseBasicParsing -ErrorAction Stop
      return [pscustomobject]@{
        reachable = $true
        url = $tagsUrl
        message = ""
      }
    } catch {
      return [pscustomobject]@{
        reachable = $false
        url = $tagsUrl
        message = [string]$_.Exception.Message
      }
    }
  }

  function Module2Preflight-EnsureOllamaRunning {
    param([string]$BaseUrl)

    $probe = Module2Preflight-TestOllamaReachable -BaseUrl $BaseUrl
    if ($probe.reachable) {
      return
    }

    if (-not (Module2Preflight-TestIsLoopbackOllamaUrl -BaseUrl $BaseUrl)) {
      return
    }

    if (-not (Module2Preflight-TestIsConnectionRefusedMessage -Message $probe.message)) {
      return
    }

    $ollamaCommand = Get-Command "ollama" -ErrorAction SilentlyContinue
    if (-not $ollamaCommand) {
      throw "CONFIG: Ollama is configured at $BaseUrl, but the local 'ollama' command is not available on PATH."
    }

    Module2Preflight-WriteLog ("Ollama is not reachable at {0}. Attempting to start the local service." -f $probe.url) "WARN"
    $process = Start-Process -FilePath $ollamaCommand.Source -ArgumentList "serve" -WindowStyle Hidden -PassThru
    Module2Preflight-WriteLog ("Started local Ollama service with PID {0}." -f $process.Id) "WARN"

    $deadline = (Get-Date).AddSeconds(20)
    do {
      Start-Sleep -Milliseconds 750
      $probe = Module2Preflight-TestOllamaReachable -BaseUrl $BaseUrl
      if ($probe.reachable) {
        Module2Preflight-WriteLog ("Ollama responded at {0} after auto-start." -f $probe.url)
        return
      }
    } while ((Get-Date) -lt $deadline)

    throw "CONFIG: Ollama was started locally, but $($probe.url) did not become reachable within 20 seconds."
  }

  function Module2Preflight-TestOllamaModelAvailable {
    param(
      [string]$BaseUrl,
      [string]$ModelName
    )

    if ([string]::IsNullOrWhiteSpace($BaseUrl) -or [string]::IsNullOrWhiteSpace($ModelName)) {
      return [pscustomobject]@{
        available = $false
        installed_models = @()
        message = "Module 2 strategist requires OLLAMA_BASE_URL and OLLAMA_MODEL when MODULE2_LLM_PROVIDER=ollama."
      }
    }

    $tagsUrl = $BaseUrl.TrimEnd("/") + "/api/tags"
    try {
      $payload = Invoke-RestMethod -Uri $tagsUrl -Method Get -TimeoutSec 5 -ErrorAction Stop
    } catch {
      return [pscustomobject]@{
        available = $false
        installed_models = @()
        message = [string]$_.Exception.Message
      }
    }

    $installedModels = @()
    if ($payload -and $payload.PSObject.Properties.Name -contains "models") {
      foreach ($item in @($payload.models)) {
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

    $matches = $installedModels -contains $ModelName -or ($installedModels | Where-Object { $_ -like "${ModelName}:*" } | Select-Object -First 1)
    return [pscustomobject]@{
      available = [bool]$matches
      installed_models = @($installedModels)
      message = if ($matches) {
        ""
      } else {
        "Ollama model '$ModelName' is not installed. Available models: [$($installedModels -join ', ')]"
      }
    }
  }

  $resolvedRepoRoot = (Resolve-Path $RepoRoot).Path
  $provider = ""
  $model = ""
  $preferredProvider = ""
  $preferredModel = ""
  $endpoint = ""
  $baseUrl = ""
  $retryHint = "Run scripts/setup-openai.ps1 or set the Module 2 provider environment, then retry the launcher or preflight."
  $fallbackReason = ""

  try {
    $provider = (Module2Preflight-GetEnvValue -Name "MODULE2_LLM_PROVIDER")
    if ([string]::IsNullOrWhiteSpace($provider)) {
      $provider = "openai"
      Module2Preflight-WriteLog "MODULE2_LLM_PROVIDER is not set. Defaulting Module 2 strategist provider to openai."
    }

    $provider = $provider.Trim().ToLowerInvariant()
    $preferredProvider = $provider
    if ($provider -notin @("openai", "ollama")) {
      throw "CONFIG: Unsupported MODULE2_LLM_PROVIDER '$provider'. Use 'openai' or 'ollama'."
    }

    $apiKey = (Module2Preflight-GetEnvValue -Name "OPENAI_API_KEY")
    $openAiModel = (Module2Preflight-GetEnvValue -Name "OPENAI_MODEL")
    $openAiModelWasUnset = [string]::IsNullOrWhiteSpace($openAiModel)
    if ($openAiModelWasUnset) {
      $openAiModel = "gpt-5.4-mini"
    }

    if ($provider -eq "openai") {
      $model = $openAiModel
      $preferredModel = $model
      if ($openAiModelWasUnset) {
        Module2Preflight-WriteLog "OPENAI_MODEL is not set. Defaulting Module 2 strategist model to gpt-5.4-mini."
      }
      $endpoint = "https://api.openai.com/v1/responses"
      $retryHint = "Run scripts/setup-openai.ps1 or set OPENAI_API_KEY, then retry the launcher or preflight."
    } else {
      $model = (Module2Preflight-GetEnvValue -Name "OLLAMA_MODEL")
      $baseUrl = (Module2Preflight-GetEnvValue -Name "OLLAMA_BASE_URL")
      $preferredModel = $model
      if (-not [string]::IsNullOrWhiteSpace($baseUrl)) {
        $endpoint = ($baseUrl.TrimEnd("/") + "/api/chat")
      }
      $retryHint = "Start Ollama or set OLLAMA_BASE_URL and OLLAMA_MODEL to a reachable local model, then retry the launcher or preflight."

      if ([string]::IsNullOrWhiteSpace($baseUrl) -or [string]::IsNullOrWhiteSpace($model)) {
        $ollamaMessage = "Module 2 strategist requires OLLAMA_BASE_URL and OLLAMA_MODEL when MODULE2_LLM_PROVIDER=ollama."
        if (-not [string]::IsNullOrWhiteSpace($apiKey)) {
          Module2Preflight-WriteLog ($ollamaMessage + " Falling back to OpenAI for this launch.") "WARN"
          $fallbackReason = $ollamaMessage
          $provider = "openai"
          $model = $openAiModel
          $endpoint = "https://api.openai.com/v1/responses"
          $retryHint = "OpenAI handled this run. Install the configured Ollama model or run scripts/setup-openai.ps1 to make OpenAI the saved default."
        } else {
          throw $ollamaMessage
        }
      } else {
        Module2Preflight-EnsureOllamaRunning -BaseUrl $baseUrl
        $ollamaModelCheck = Module2Preflight-TestOllamaModelAvailable -BaseUrl $baseUrl -ModelName $model
        if (-not $ollamaModelCheck.available) {
          $ollamaMessage = [string]$ollamaModelCheck.message
          if (-not [string]::IsNullOrWhiteSpace($apiKey)) {
            Module2Preflight-WriteLog ($ollamaMessage + " Falling back to OpenAI for this launch.") "WARN"
            $fallbackReason = $ollamaMessage
            $provider = "openai"
            $model = $openAiModel
            $endpoint = "https://api.openai.com/v1/responses"
            $retryHint = "OpenAI handled this run. Install the configured Ollama model or run scripts/setup-openai.ps1 to make OpenAI the saved default."
          } else {
            throw $ollamaMessage
          }
        }
      }
    }

    Module2Preflight-WriteLog ("Module 2 strategist provider: {0}" -f $provider)
    $backendPython = Module2Preflight-ResolveBackendPython -ResolvedRepoRoot $resolvedRepoRoot
    $previousProvider = $env:MODULE2_LLM_PROVIDER
    $previousAllowOllamaFallback = $env:MODULE2_ALLOW_OLLAMA_FALLBACK
    $launcherFallbackConfirmed = (Module2Preflight-GetEnvValue -Name "LAUNCHER_MODULE2_FALLBACK_CONFIRMED")
    $configuredAllowOllamaFallback = (Module2Preflight-GetEnvValue -Name "MODULE2_ALLOW_OLLAMA_FALLBACK")
    $allowOllamaFallback = if (-not [string]::IsNullOrWhiteSpace($configuredAllowOllamaFallback)) {
      $configuredAllowOllamaFallback
    } elseif ($provider -eq "openai" -and $launcherFallbackConfirmed -ne "true") {
      "false"
    } else {
      "true"
    }
    $previousOpenAiKey = $env:OPENAI_API_KEY
    $previousOpenAiModel = $env:OPENAI_MODEL
    $previousOllamaBaseUrl = $env:OLLAMA_BASE_URL
    $previousOllamaModel = $env:OLLAMA_MODEL
    try {
      Module2Preflight-SetScopedProcessEnvValue -Name "MODULE2_LLM_PROVIDER" -Value $provider
      Module2Preflight-SetScopedProcessEnvValue -Name "MODULE2_ALLOW_OLLAMA_FALLBACK" -Value $allowOllamaFallback
      if ($provider -eq "openai") {
        Module2Preflight-SetScopedProcessEnvValue -Name "OPENAI_API_KEY" -Value $apiKey
        Module2Preflight-SetScopedProcessEnvValue -Name "OPENAI_MODEL" -Value $model
        Module2Preflight-SetScopedProcessEnvValue -Name "OLLAMA_BASE_URL" -Value $null
        Module2Preflight-SetScopedProcessEnvValue -Name "OLLAMA_MODEL" -Value $null
      } else {
        Module2Preflight-SetScopedProcessEnvValue -Name "OPENAI_API_KEY" -Value $null
        Module2Preflight-SetScopedProcessEnvValue -Name "OPENAI_MODEL" -Value $null
        Module2Preflight-SetScopedProcessEnvValue -Name "OLLAMA_BASE_URL" -Value $baseUrl
        Module2Preflight-SetScopedProcessEnvValue -Name "OLLAMA_MODEL" -Value $model
      }

      $payload = Module2Preflight-InvokeBackendLlmProbe -ResolvedRepoRoot $resolvedRepoRoot -BackendPython $backendPython -ModuleKey "module2" -Mode "smoke"
    } finally {
      Module2Preflight-SetScopedProcessEnvValue -Name "MODULE2_LLM_PROVIDER" -Value $previousProvider
      Module2Preflight-SetScopedProcessEnvValue -Name "MODULE2_ALLOW_OLLAMA_FALLBACK" -Value $previousAllowOllamaFallback
      Module2Preflight-SetScopedProcessEnvValue -Name "OPENAI_API_KEY" -Value $previousOpenAiKey
      Module2Preflight-SetScopedProcessEnvValue -Name "OPENAI_MODEL" -Value $previousOpenAiModel
      Module2Preflight-SetScopedProcessEnvValue -Name "OLLAMA_BASE_URL" -Value $previousOllamaBaseUrl
      Module2Preflight-SetScopedProcessEnvValue -Name "OLLAMA_MODEL" -Value $previousOllamaModel
    }

    $payloadEffectiveProvider = if ($payload.PSObject.Properties.Name -contains "effective_provider" -and -not [string]::IsNullOrWhiteSpace([string]$payload.effective_provider)) {
      [string]$payload.effective_provider
    } else {
      ""
    }
    $payloadEffectiveModel = if ($payload.PSObject.Properties.Name -contains "effective_model" -and -not [string]::IsNullOrWhiteSpace([string]$payload.effective_model)) {
      [string]$payload.effective_model
    } else {
      ""
    }
    $effectiveProvider = if ($payloadEffectiveProvider -and $payloadEffectiveProvider -ne "fixture") {
      [string]$payload.effective_provider
    } else {
      $provider
    }
    $effectiveModel = if ($payloadEffectiveModel -and $payloadEffectiveProvider -ne "fixture") {
      [string]$payload.effective_model
    } else {
      $model
    }
    if ($payload.PSObject.Properties.Name -contains "desired_provider" -and -not [string]::IsNullOrWhiteSpace([string]$payload.desired_provider) -and [string]$payload.desired_provider -ne "fixture") {
      $preferredProvider = [string]$payload.desired_provider
    }
    if ($payload.PSObject.Properties.Name -contains "desired_model" -and -not [string]::IsNullOrWhiteSpace([string]$payload.desired_model) -and $payloadEffectiveProvider -ne "fixture") {
      $preferredModel = [string]$payload.desired_model
    }
    if ($payload.PSObject.Properties.Name -contains "fallback_reason" -and -not [string]::IsNullOrWhiteSpace([string]$payload.fallback_reason)) {
      $fallbackReason = [string]$payload.fallback_reason
    }
    if ($payload.PSObject.Properties.Name -contains "retry_hint" -and -not [string]::IsNullOrWhiteSpace([string]$payload.retry_hint)) {
      $retryHint = [string]$payload.retry_hint
    }
    if ([string]$payload.status -eq "blocked") {
      throw ([string]$payload.fallback_reason)
    }
    if ($effectiveProvider -eq "openai") {
      $endpoint = "https://api.openai.com/v1/responses"
    } elseif ($effectiveProvider -eq "ollama") {
      $effectiveBaseUrl = if (-not [string]::IsNullOrWhiteSpace($baseUrl)) { $baseUrl } else { "http://127.0.0.1:11434" }
      $endpoint = ($effectiveBaseUrl.TrimEnd("/") + "/api/chat")
    }

    $summary = @()
    if ($payload.PSObject.Properties.Name -contains "summary") {
      $summary = @($payload.summary | ForEach-Object { [string]$_ } | Where-Object { $_ })
    }
    if (-not [string]::IsNullOrWhiteSpace($fallbackReason)) {
      $summary = @("Preferred $preferredProvider/$($preferredModel) was unavailable. Module 2 used $effectiveProvider/$effectiveModel for this launch.") + $summary
      Module2Preflight-WriteLog ("Module 2 strategist fell back from {0}/{1} to {2}/{3}." -f $preferredProvider, $preferredModel, $effectiveProvider, $effectiveModel) "WARN"
    }
    Module2Preflight-WriteLog ("Module 2 strategist smoke check passed via {0} model {1}." -f $effectiveProvider, $effectiveModel)
    return Module2Preflight-NewResult `
      -Status ([string]$payload.status) `
      -Provider $effectiveProvider `
      -Model $effectiveModel `
      -PreferredProvider $preferredProvider `
      -PreferredModel $preferredModel `
      -Summary $summary `
      -Endpoint $endpoint `
      -RetryHint $retryHint `
      -FallbackReason $fallbackReason
  } catch {
    $message = [string]$_.Exception.Message
    if ($FailureMode -eq "SoftFail") {
      Module2Preflight-WriteLog $message "WARN"
      Module2Preflight-WriteLog $retryHint "WARN"
      return Module2Preflight-NewResult `
        -Status "blocked" `
        -Provider $provider `
        -Model $model `
        -PreferredProvider $preferredProvider `
        -PreferredModel $preferredModel `
        -Summary @($message) `
        -Endpoint $endpoint `
        -Message $message `
        -RetryHint $retryHint `
        -FallbackReason $fallbackReason
    }

    throw
  }
}
