[CmdletBinding()]
param(
  [string]$ApiKey,
  [string]$Model = "gpt-5.4-mini"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

. (Join-Path $PSScriptRoot "module2-llm-preflight.ps1")

function Write-SetupMessage {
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

function Read-SecretValue {
  param([string]$Prompt)

  $secureValue = Read-Host $Prompt -AsSecureString
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureValue)
  try {
    return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
  } finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
  }
}

function Get-ProcessEnvironmentValue {
  param([string]$Name)

  return [Environment]::GetEnvironmentVariable($Name, "Process")
}

function Set-ProcessEnvironmentValue {
  param(
    [string]$Name,
    [string]$Value
  )

  if ([string]::IsNullOrWhiteSpace($Value)) {
    Remove-Item ("Env:{0}" -f $Name) -ErrorAction SilentlyContinue
    [Environment]::SetEnvironmentVariable($Name, $null, "Process")
    return
  }

  Set-Item ("Env:{0}" -f $Name) -Value $Value
  [Environment]::SetEnvironmentVariable($Name, $Value, "Process")
}

function Restore-ProcessEnvironment {
  param([hashtable]$PreviousValues)

  foreach ($entry in $PreviousValues.GetEnumerator()) {
    Set-ProcessEnvironmentValue -Name $entry.Key -Value ([string]$entry.Value)
  }
}

function Publish-EnvironmentChange {
  if (-not ("CodexEnvironmentRefresh" -as [type])) {
    Add-Type @"
using System;
using System.Runtime.InteropServices;

public static class CodexEnvironmentRefresh {
  [DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Auto)]
  public static extern IntPtr SendMessageTimeout(
    IntPtr hWnd,
    int Msg,
    IntPtr wParam,
    string lParam,
    int fuFlags,
    int uTimeout,
    out IntPtr lpdwResult
  );
}
"@
  }

  $HWND_BROADCAST = [IntPtr]0xffff
  $WM_SETTINGCHANGE = 0x001A
  $SMTO_ABORTIFHUNG = 0x0002
  $result = [IntPtr]::Zero
  [void][CodexEnvironmentRefresh]::SendMessageTimeout(
    $HWND_BROADCAST,
    $WM_SETTINGCHANGE,
    [IntPtr]::Zero,
    "Environment",
    $SMTO_ABORTIFHUNG,
    5000,
    [ref]$result
  )
}

if ([string]::IsNullOrWhiteSpace($ApiKey)) {
  if (-not [Environment]::UserInteractive) {
    throw "OPENAI_API_KEY was not provided and the setup script is not running interactively."
  }
  $ApiKey = Read-SecretValue -Prompt "Enter your OpenAI API key"
}

if ([string]::IsNullOrWhiteSpace($ApiKey)) {
  throw "OPENAI_API_KEY cannot be blank."
}

if ($ApiKey -notlike "sk-*") {
  throw "OPENAI_API_KEY should look like an OpenAI API key starting with 'sk-'."
}

if ([string]::IsNullOrWhiteSpace($Model)) {
  $Model = "gpt-5.4-mini"
}

$previousValues = @{
  "MODULE2_LLM_PROVIDER" = Get-ProcessEnvironmentValue -Name "MODULE2_LLM_PROVIDER"
  "OPENAI_API_KEY" = Get-ProcessEnvironmentValue -Name "OPENAI_API_KEY"
  "OPENAI_MODEL" = Get-ProcessEnvironmentValue -Name "OPENAI_MODEL"
  "MODULE2_LLM_TEST_MODE" = Get-ProcessEnvironmentValue -Name "MODULE2_LLM_TEST_MODE"
}

try {
  Write-SetupMessage "Configuring Module 2 to use OpenAI."
  Set-ProcessEnvironmentValue -Name "MODULE2_LLM_PROVIDER" -Value "openai"
  Set-ProcessEnvironmentValue -Name "OPENAI_API_KEY" -Value $ApiKey
  Set-ProcessEnvironmentValue -Name "OPENAI_MODEL" -Value $Model
  Set-ProcessEnvironmentValue -Name "MODULE2_LLM_TEST_MODE" -Value $null

  Write-SetupMessage "Validating the strategist configuration before saving it..."
  $result = Invoke-Module2LlmPreflight -RepoRoot $repoRoot -FailureMode HardFail -WriteLog {
    param([string]$Message, [string]$Level = "INFO")
    Write-SetupMessage $Message $Level
  }

  $effectiveModel = if (-not [string]::IsNullOrWhiteSpace([string]$result.model)) {
    [string]$result.model
  } else {
    $Model
  }

  [Environment]::SetEnvironmentVariable("MODULE2_LLM_PROVIDER", "openai", "User")
  [Environment]::SetEnvironmentVariable("OPENAI_API_KEY", $ApiKey, "User")
  [Environment]::SetEnvironmentVariable("OPENAI_MODEL", $effectiveModel, "User")
  Publish-EnvironmentChange

  Write-Host ""
  Write-Host "OpenAI setup complete." -ForegroundColor Green
  Write-Host ("Preferred model: {0}" -f $Model)
  Write-Host ("Effective model: {0}" -f $effectiveModel)
  if (-not [string]::IsNullOrWhiteSpace([string]$result.fallback_reason)) {
    Write-Host ("Compatibility note: {0}" -f $result.fallback_reason) -ForegroundColor Yellow
  }
  Write-Host ("Next: powershell -ExecutionPolicy Bypass -File `"{0}`"" -f (Join-Path $repoRoot "scripts\run-me.ps1"))
} catch {
  Restore-ProcessEnvironment -PreviousValues $previousValues
  Write-SetupMessage $_.Exception.Message "ERROR"
  throw
}
