param(
    [switch]$CheckConfig,
    [switch]$CheckModel,
    [switch]$SmokeModel,
    [switch]$Local
)

$ErrorActionPreference = 'Stop'

$selectedModes = @()
if ($CheckConfig) { $selectedModes += 'CheckConfig' }
if ($CheckModel) { $selectedModes += 'CheckModel' }
if ($SmokeModel) { $selectedModes += 'SmokeModel' }
if ($Local) { $selectedModes += 'Local' }
if ($selectedModes.Count -gt 1) {
    throw 'Choose only one of -CheckConfig, -CheckModel, -SmokeModel, or -Local.'
}

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw 'Project virtualenv not found. Create .venv and install requirements before starting the workspace agent.'
}

Push-Location -LiteralPath $projectRoot
try {
    $agentArguments = @()
    if ($CheckConfig) {
        $agentArguments += '--check-config'
    }
    if ($CheckModel) {
        $agentArguments += '--check-model'
    }
    if ($SmokeModel) {
        $agentArguments += '--smoke-model'
    }
    $module = 'entropy_app.workspace_agent_telegram'
    if ($Local) {
        $module = 'entropy_app.workspace_agent_cli'
    }
    $usesTelegram = -not ($CheckConfig -or $CheckModel -or $SmokeModel -or $Local)
    if ($usesTelegram) {
        Write-Host 'Checking the configured Ollama model before starting the Telegram agent...'
        & $pythonPath -m $module --check-model
        if ($LASTEXITCODE -ne 0) {
            throw 'The local model check failed. The Telegram agent was not started.'
        }
    }
    & $pythonPath -m $module @agentArguments
    $exitCode = $LASTEXITCODE
}
finally {
    Pop-Location
}

exit $exitCode
