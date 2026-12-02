param(
    [int]$Port = 8810,
    [int]$FrontendPort = 5210,
    [switch]$ReuseLatest
)

$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
$rehearsalDir = Join-Path $projectRoot 'tmp'

if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw 'Project virtualenv not found. Run the setup steps in docs/LOCAL_START.md first.'
}

foreach ($portEntry in @(
    @{ Name = 'backend'; Port = $Port },
    @{ Name = 'frontend'; Port = $FrontendPort }
)) {
    if ($portEntry.Port -lt 1 -or $portEntry.Port -gt 65535) {
        throw "The $($portEntry.Name) port must be between 1 and 65535."
    }
}

foreach ($checkedPort in @($Port, $FrontendPort | Select-Object -Unique)) {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $checkedPort -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($listener) {
        throw "Preview port $checkedPort is already in use by PID $($listener.OwningProcess). Leave that process running; choose free backend and frontend ports, then pass them as -Port and -FrontendPort."
    }
}

New-Item -ItemType Directory -Path $rehearsalDir -Force | Out-Null

if ($ReuseLatest) {
    $latestPreview = Get-ChildItem -LiteralPath $rehearsalDir -Filter 'video_preview_synthetic_*.db' -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $latestPreview) {
        throw 'No synthetic video preview database found in tmp. Start once without -ReuseLatest to create one.'
    }
    $previewDatabase = $latestPreview.FullName
    Write-Host "Повторно использую синтетическую SQLite-базу: $($latestPreview.Name)"
}
else {
    $previewDatabase = Join-Path $rehearsalDir ("video_preview_synthetic_{0}_{1}.db" -f (Get-Date -Format 'yyyyMMdd_HHmmss'), ([guid]::NewGuid().ToString('N').Substring(0, 8)))
}

$previewContextDirectory = Join-Path $rehearsalDir (
    "{0}_context_{1}" -f
    [IO.Path]::GetFileNameWithoutExtension($previewDatabase),
    [guid]::NewGuid().ToString('N').Substring(0, 8)
)
if (Test-Path -LiteralPath $previewContextDirectory) {
    throw 'A generated preview context path already exists; retry to keep the context isolated.'
}
New-Item -ItemType Directory -Path $previewContextDirectory -ErrorAction Stop | Out-Null
$previewContextFiles = @{
    'entropy_memory.md' = 'Синтетическая память для демонстрации Entropy. Не содержит личных данных.'
    'career_profile.md' = 'Синтетический профиль: Python, FastAPI, PostgreSQL. Вымышленные данные для демонстрации; это не профиль Kars.'
}
$previewEncoding = [System.Text.UTF8Encoding]::new($false)
foreach ($contextFile in $previewContextFiles.GetEnumerator()) {
    $contextFilePath = Join-Path $previewContextDirectory $contextFile.Key
    [System.IO.File]::WriteAllText($contextFilePath, $contextFile.Value, $previewEncoding)
}

# This preview is deliberately isolated: no Telegram polling, n8n dispatch or live model calls.
$environment = @{
    ENTROPY_DATABASE_URL = 'sqlite:///' + $previewDatabase.Replace('\', '/')
    ENTROPY_MODE = 'demo'
    ENTROPY_AUTH_ENABLED = '0'
    ENTROPY_AUTH_COOKIE_SECURE = '0'
    ENTROPY_HOST = '127.0.0.1'
    ENTROPY_PORT = [string]$Port
    ENTROPY_LOCAL_FRONTEND_PORT = [string]$FrontendPort
    ENTROPY_CONTEXT_DATA_DIR = $previewContextDirectory
    ENTROPY_TELEGRAM_POLLING = '0'
    ENTROPY_MINIAPP_PREVIEW = '1'
    OPENAI_API_KEY = 'disabled'
    TELEGRAM_BOT_TOKEN = 'disabled'
    TELEGRAM_MINIAPP_URL = 'disabled'
    ENTROPY_N8N_WEBHOOK_URL = 'disabled'
    ENTROPY_N8N_EVENT_TOKEN = 'disabled'
    ENTROPY_RAG_SEARCH_WEBHOOK_URL = 'disabled'
    ENTROPY_RAG_WEBHOOK_TOKEN = 'disabled'
}
$previousEnvironment = @{}
foreach ($name in $environment.Keys) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

Write-Host "Изолированный preview: http://127.0.0.1:$Port/"
Write-Host "Разрешённый origin локального UI: http://127.0.0.1:$FrontendPort"
Write-Host "Отдельная синтетическая SQLite: $([IO.Path]::GetFileName($previewDatabase))"
Write-Host "Контекст памяти и профиля — отдельный синтетический каталог: $([IO.Path]::GetFileName($previewContextDirectory))"
Write-Host 'Режим demo: ключи OpenAI/Telegram и webhook-и отключены; заказы сохраняются только в эту копию.'
Write-Host 'Локальный тестовый заказ сохраняется только в копии SQLite и появляется в Argus.'

try {
    foreach ($name in $environment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $environment[$name], 'Process')
    }
    Write-Host 'Создаю схему в отдельной пустой базе…'
    & $pythonPath -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not migrate the isolated rehearsal database copy.'
    }
    Write-Host 'Добавляю только вымышленные примеры в синтетическую preview-базу…'
    & $pythonPath (Join-Path $PSScriptRoot 'seed_video_preview.py') $previewDatabase
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not seed synthetic data in the isolated preview database.'
    }
    Write-Host 'Остановить preview: Ctrl+C.'
    & $pythonPath -u (Join-Path $projectRoot 'app.py')
}
finally {
    foreach ($name in $previousEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousEnvironment[$name], 'Process')
    }

}
