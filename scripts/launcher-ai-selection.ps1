function Get-LauncherModuleSelections {
  param([object]$Selection)

  if ($null -eq $Selection) {
    return @()
  }

  return @(
    $Selection.module2,
    $Selection.module3,
    $Selection.module4
  ) | Where-Object { $null -ne $_ }
}

function Get-LauncherModuleLabel {
  param(
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey
  )

  switch ($ModuleKey) {
    "module2" { return "Module 2" }
    "module3" { return "Module 3" }
    default { return "Module 4" }
  }
}

function Get-LauncherFastOllamaModel {
  param(
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey
  )

  return "phi4:14b"
}

function Get-LauncherBestOllamaModel {
  param(
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey
  )

  switch ($ModuleKey) {
    "module2" { return "qwen2.5:14b" }
    "module3" { return "qwen2.5:14b" }
    default { return "qwen2.5:32b" }
  }
}

function Get-LauncherRequiredOllamaModels {
  param([object]$Selection)

  return @(
    Get-LauncherModuleSelections -Selection $Selection |
      Where-Object {
        $moduleProvider = if ($null -eq $_ -or $null -eq $_.provider) {
          ""
        } else {
          [string]$_.provider
        }
        $moduleProvider.Trim().ToLowerInvariant() -eq "ollama"
      } |
      ForEach-Object {
        if ($null -ne $_ -and -not [string]::IsNullOrWhiteSpace([string]$_.model)) {
          [string]$_.model.Trim()
        }
      } |
      Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) } |
      Select-Object -Unique
  )
}

function Get-LauncherOllamaBaseUrl {
  param(
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey
  )

  switch ($ModuleKey) {
    "module2" {
      $baseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
    }
    "module3" {
      $baseUrl = Get-ResolvedEnvValue -Name "MODULE3_OLLAMA_BASE_URL"
      if ([string]::IsNullOrWhiteSpace($baseUrl)) {
        $baseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
      }
    }
    default {
      $baseUrl = Get-ResolvedEnvValue -Name "MODULE4_OLLAMA_BASE_URL"
      if ([string]::IsNullOrWhiteSpace($baseUrl)) {
        $baseUrl = Get-ResolvedEnvValue -Name "OLLAMA_BASE_URL"
      }
    }
  }

  if ([string]::IsNullOrWhiteSpace($baseUrl)) {
    return "http://127.0.0.1:11434"
  }
  return [string]$baseUrl
}

function Get-LauncherOllamaRuntimeOptions {
  param([string]$ModelName)

  $options = [ordered]@{
    temperature = 0
    num_predict = 16
    num_ctx = 2048
    top_k = 20
    top_p = 0.8
    repeat_penalty = 1.05
  }

  if ([string]$ModelName -eq "qwen2.5:14b") {
    $options["num_predict"] = 24
    $options["num_ctx"] = 4096
  }

  if ([string]$ModelName -eq "qwen2.5:32b") {
    $options["num_gpu"] = 0
    $options["num_batch"] = 64
    $options["num_thread"] = 16
  }

  return $options
}

function Get-LauncherWebExceptionBody {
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

function Test-LauncherOllamaRuntimeReady {
  param(
    [ValidateSet("module2", "module3", "module4")]
    [string]$ModuleKey,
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
    options = Get-LauncherOllamaRuntimeOptions -ModelName $ModelName
  }

  try {
    $null = Invoke-RestMethod -Uri $endpoint -Method Post -TimeoutSec 90 -ContentType "application/json" -Body ($payload | ConvertTo-Json -Depth 8)
    return [pscustomobject]@{
      available = $true
      message = $null
      retry_hint = $null
    }
  } catch {
    $detail = Get-LauncherWebExceptionBody -Exception $_.Exception
    $message = if (-not [string]::IsNullOrWhiteSpace($detail)) {
      "Ollama model '$ModelName' is installed but did not complete a chat smoke check at $endpoint. $detail"
    } else {
      "Ollama model '$ModelName' is installed but did not complete a chat smoke check at $endpoint. $($_.Exception.Message)"
    }
    return [pscustomobject]@{
      available = $false
      message = $message
      retry_hint = "Retry after Ollama is responsive, or choose a different local tier before startup."
    }
  }
}

function New-LauncherSelectionRecord {
  param(
    [string]$PresetKey,
    [string]$PresetLabel,
    [object]$Module2,
    [object]$Module3,
    [object]$Module4,
    [string]$CostNote,
    [string]$QualityNote
  )

  return [pscustomobject]@{
    preset_key = $PresetKey
    preset_label = $PresetLabel
    module2 = $Module2
    module3 = $Module3
    module4 = $Module4
    cost_note = $CostNote
    quality_note = $QualityNote
  }
}

function Get-LauncherPresetSelection {
  param([string]$PresetKey)

  switch ($PresetKey) {
    "recommended_quality_cost" {
      return New-LauncherSelectionRecord `
        -PresetKey "recommended_quality_cost" `
        -PresetLabel "Recommended quality/cost" `
        -Module2 ([pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }) `
        -Module3 ([pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }) `
        -Module4 ([pscustomobject]@{ provider = "openai"; model = "gpt-5.4" }) `
        -CostNote 'Benchmark workbook estimate: about $0.018 without Module 4 revision or about $0.029 with one revision for the ED wait-time flow. Compound executive prompts are about $0.028 without revision or about $0.049 with one revision.' `
        -QualityNote "Module 4 report writing and QC are strongest on OpenAI, so the recommended preset keeps Module 4 on gpt-5.4."
    }
    "lower_cost" {
      return New-LauncherSelectionRecord `
        -PresetKey "lower_cost" `
        -PresetLabel "Lower cost" `
        -Module2 ([pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }) `
        -Module3 ([pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }) `
        -Module4 ([pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }) `
        -CostNote 'Benchmark workbook estimate: about $0.014 with one Module 4 revision for the ED wait-time flow, or about $0.021 for the compound executive flow.' `
        -QualityNote "This keeps cost down, but Module 4 narrative quality may be weaker than the recommended preset."
    }
    "local_fast_fallback" {
      return New-LauncherSelectionRecord `
        -PresetKey "local_fast_fallback" `
        -PresetLabel "Local fast fallback" `
        -Module2 ([pscustomobject]@{ provider = "ollama"; model = (Get-LauncherFastOllamaModel -ModuleKey "module2") }) `
        -Module3 ([pscustomobject]@{ provider = "ollama"; model = (Get-LauncherFastOllamaModel -ModuleKey "module3") }) `
        -Module4 ([pscustomobject]@{ provider = "ollama"; model = (Get-LauncherFastOllamaModel -ModuleKey "module4") }) `
        -CostNote "Fast local preset uses Ollama only, so OpenAI token cost is zero for this launch." `
        -QualityNote "This is the fastest local tier. It is useful for outage recovery and lighter drafts, but report quality may trail the recommended OpenAI path."
    }
    "local_best_quality" {
      return New-LauncherSelectionRecord `
        -PresetKey "local_best_quality" `
        -PresetLabel "Local best quality" `
        -Module2 ([pscustomobject]@{ provider = "ollama"; model = (Get-LauncherBestOllamaModel -ModuleKey "module2") }) `
        -Module3 ([pscustomobject]@{ provider = "ollama"; model = (Get-LauncherBestOllamaModel -ModuleKey "module3") }) `
        -Module4 ([pscustomobject]@{ provider = "ollama"; model = (Get-LauncherBestOllamaModel -ModuleKey "module4") }) `
        -CostNote "Best-quality local preset uses Ollama only, so OpenAI token cost is zero for this launch." `
        -QualityNote "This is the strongest local tier. Module 2 and Module 3 use qwen2.5:14b for compact grounding and contract planning, while Module 4 uses qwen2.5:32b for the deeper report writeup."
    }
    "local_ollama" {
      return Get-LauncherPresetSelection -PresetKey "local_fast_fallback"
    }
    default {
      throw "Unsupported launcher preset '$PresetKey'."
    }
  }
}

function New-AdvancedLauncherSelection {
  param(
    [object]$Module2,
    [object]$Module3,
    [object]$Module4
  )

  return New-LauncherSelectionRecord `
    -PresetKey "advanced" `
    -PresetLabel "Advanced" `
    -Module2 $Module2 `
    -Module3 $Module3 `
    -Module4 $Module4 `
    -CostNote "Advanced mode uses the selected provider/model per module. Benchmark estimates in the launcher are only exact for the preset paths." `
    -QualityNote "Module 4 generally benefits the most from the stronger OpenAI model."
}

function Get-LauncherModuleSelectionsByProvider {
  param(
    [object]$Selection,
    [string]$Provider
  )

  $normalizedProvider = if ([string]::IsNullOrWhiteSpace($Provider)) {
    ""
  } else {
    $Provider.Trim().ToLowerInvariant()
  }

  return @(
    Get-LauncherModuleSelections -Selection $Selection | Where-Object {
      $moduleProvider = if ($null -eq $_ -or $null -eq $_.provider) {
        ""
      } else {
        [string]$_.provider
      }
      $moduleProvider.Trim().ToLowerInvariant() -eq $normalizedProvider
    }
  )
}

function Ensure-LauncherSelectionIsRunnable {
  param([object]$Selection)

  $usesOpenAi = @(Get-LauncherModuleSelectionsByProvider -Selection $Selection -Provider "openai")
  if ($usesOpenAi.Count -gt 0 -and [string]::IsNullOrWhiteSpace((Get-ResolvedEnvValue -Name "OPENAI_API_KEY"))) {
    throw "OpenAI is selected for this launch, but OPENAI_API_KEY is not configured. Run scripts/setup-openai.ps1 or choose a local Ollama preset."
  }

  $usesOllama = @(Get-LauncherModuleSelectionsByProvider -Selection $Selection -Provider "ollama")
  if ($usesOllama.Count -eq 0) {
    return $true
  }

  $selectionLabel = if ($null -ne $Selection -and -not [string]::IsNullOrWhiteSpace([string]$Selection.preset_label)) {
    [string]$Selection.preset_label
  } else {
    "This launch"
  }

  while ($true) {
    $missingModel = @(
      Get-LauncherRequiredOllamaModels -Selection $Selection |
        Where-Object { -not (Test-OllamaModelInstalled -ModelName ([string]$_)) }
    ) | Select-Object -First 1
    if ([string]::IsNullOrWhiteSpace([string]$missingModel)) {
      break
    }

    $choice = Read-MenuChoice -Title ("{0} needs Ollama model {1} before launch" -f $selectionLabel, $missingModel) -DefaultIndex 1 -Options @(
      [pscustomobject]@{ index = 1; label = ("Install {0} now" -f $missingModel); description = ("Runs ollama pull {0} for this machine." -f $missingModel) },
      [pscustomobject]@{ index = 2; label = "Back to provider selection"; description = "Return to the launcher choice menu." }
    )
    if ($choice.index -eq 2) {
      return $false
    }
    Install-OllamaModel -ModelName ([string]$missingModel)
  }

  $runtimeChecked = @{}
  foreach ($moduleRuntime in @(
    [pscustomobject]@{ module_key = "module2"; label = "Module 2"; selection = $Selection.module2 },
    [pscustomobject]@{ module_key = "module3"; label = "Module 3"; selection = $Selection.module3 },
    [pscustomobject]@{ module_key = "module4"; label = "Module 4"; selection = $Selection.module4 }
  )) {
    $moduleProvider = if ($null -eq $moduleRuntime.selection -or $null -eq $moduleRuntime.selection.provider) {
      ""
    } else {
      [string]$moduleRuntime.selection.provider
    }
    if ($moduleProvider.Trim().ToLowerInvariant() -ne "ollama") {
      continue
    }

    $baseUrl = Get-LauncherOllamaBaseUrl -ModuleKey ([string]$moduleRuntime.module_key)
    $runtimeKey = "{0}|{1}" -f $baseUrl.Trim().ToLowerInvariant(), [string]$moduleRuntime.selection.model
    if ($runtimeChecked.ContainsKey($runtimeKey)) {
      continue
    }

    while ($true) {
      $runtimeProbe = Test-LauncherOllamaRuntimeReady `
        -ModuleKey ([string]$moduleRuntime.module_key) `
        -BaseUrl $baseUrl `
        -ModelName ([string]$moduleRuntime.selection.model)
      if ($runtimeProbe.available) {
        $runtimeChecked[$runtimeKey] = $true
        break
      }

      if ($runtimeProbe.message) {
        Write-Host ""
        Write-Host $runtimeProbe.message -ForegroundColor Yellow
      }
      if ($runtimeProbe.retry_hint) {
        Write-Host $runtimeProbe.retry_hint -ForegroundColor DarkGray
      }

      $runtimeChoice = Read-MenuChoice -Title ("{0} could not start Ollama model {1}" -f [string]$moduleRuntime.label, [string]$moduleRuntime.selection.model) -DefaultIndex 1 -Options @(
        [pscustomobject]@{ index = 1; label = "Retry runtime check"; description = "Retry the local chat smoke check for this model." },
        [pscustomobject]@{ index = 2; label = "Back to provider selection"; description = "Return to the launcher menu without starting services." }
      )
      if ($runtimeChoice.index -eq 2) {
        return $false
      }
    }
  }

  return $true
}
