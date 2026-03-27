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
    "local_ollama" {
      return New-LauncherSelectionRecord `
        -PresetKey "local_ollama" `
        -PresetLabel "Local Ollama" `
        -Module2 ([pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }) `
        -Module3 ([pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }) `
        -Module4 ([pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }) `
        -CostNote "Local preset uses Ollama only, so OpenAI token cost is zero for this launch." `
        -QualityNote "This is the local path. Report quality and QC phrasing may be weaker than the recommended OpenAI path."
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
    throw "OpenAI is selected for this launch, but OPENAI_API_KEY is not configured. Run scripts/setup-openai.ps1 or choose Local Ollama."
  }

  $usesOllama = @(Get-LauncherModuleSelectionsByProvider -Selection $Selection -Provider "ollama")
  if ($usesOllama.Count -eq 0) {
    return $true
  }

  while (-not (Test-OllamaModelInstalled -ModelName "phi4:14b")) {
    $choice = Read-MenuChoice -Title "Local Ollama needs phi4:14b before launch" -DefaultIndex 1 -Options @(
      [pscustomobject]@{ index = 1; label = "Install phi4:14b now"; description = "Runs ollama pull phi4:14b for this machine." },
      [pscustomobject]@{ index = 2; label = "Back to provider selection"; description = "Return to the launcher choice menu." }
    )
    if ($choice.index -eq 2) {
      return $false
    }
    Install-OllamaModel -ModelName "phi4:14b"
  }

  return $true
}
