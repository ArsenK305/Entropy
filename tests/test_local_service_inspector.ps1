$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$inspectorScript = Join-Path $projectRoot 'scripts\inspect_local_services.ps1'
$backendScript = Join-Path $projectRoot 'app.py'
$frontendPath = Join-Path $projectRoot 'frontend'
$mockFunctions = @('Get-NetTCPConnection', 'Get-CimInstance', 'Invoke-RestMethod', 'Invoke-WebRequest')
$previousFunctions = @{}

foreach ($name in $mockFunctions) {
  $previousFunctions[$name] = Get-Item "Function:\global:$name" -ErrorAction SilentlyContinue
}

try {
  $global:EntropyInspectorListeners = @()
  $global:EntropyInspectorProcesses = @{}
  $global:EntropyInspectorApiPayload = $null
  $global:EntropyInspectorApiHeader = '5'
  $global:EntropyInspectorViteApiPayload = $null
  $global:EntropyInspectorViteApiHeader = '5'

  function global:Get-NetTCPConnection {
    [CmdletBinding()]
    param([string]$State)
    return $global:EntropyInspectorListeners
  }

  function global:Get-CimInstance {
    [CmdletBinding()]
    param([string]$ClassName, [string]$Filter, [string[]]$Property)
    $processId = [int]($Filter -replace '^ProcessId = ', '')
    return $global:EntropyInspectorProcesses[$processId]
  }

  function global:Invoke-RestMethod {
    [CmdletBinding()]
    param([string]$Uri, [int]$TimeoutSec)
    if ($Uri -match '/health$') {
      return [pscustomobject]@{ status = 'ok'; database = 'ok' }
    }
    return $global:EntropyInspectorApiPayload
  }

  function global:Invoke-WebRequest {
    [CmdletBinding()]
    param([string]$Uri, [switch]$UseBasicParsing, [int]$TimeoutSec)
    if ($Uri -match '/api/') {
      $payload = $global:EntropyInspectorApiPayload
      $headerVersion = $global:EntropyInspectorApiHeader
      if ($Uri -match '^http://127\.0\.0\.1:(5174|5210)/api/') {
        $payload = $global:EntropyInspectorViteApiPayload
        $headerVersion = $global:EntropyInspectorViteApiHeader
      }
      $headers = @{}
      if ($null -ne $headerVersion) {
        $headers['X-Entropy-API-Contract'] = $headerVersion
      }
      return [pscustomobject]@{
        StatusCode = 200
        Headers = $headers
        Content = ConvertTo-Json -InputObject $payload -Depth 8 -Compress
      }
    }
    return [pscustomobject]@{ StatusCode = 200; Headers = @{}; Content = '' }
  }

  function Assert-InspectorOutput {
    param(
      [Parameter(Mandatory = $true)][string]$Output,
      [Parameter(Mandatory = $true)][string]$ExpectedText
    )
    $normalizedOutput = [regex]::Replace($Output, '\s+', ' ').Trim()
    $normalizedExpectedText = [regex]::Replace($ExpectedText, '\s+', ' ').Trim()
    if ($normalizedOutput -notlike "*$normalizedExpectedText*") {
      throw "Expected output containing '$ExpectedText'; received '$Output'."
    }
  }

  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'No listeners found'
  Write-Output 'PASS inspector reports an empty local service list.'

  $global:EntropyInspectorProcesses[1101] = [pscustomobject]@{
    ProcessId = 1101
    ParentProcessId = 1100
    Name = 'python.exe'
    CreationDate = [datetime]::new(2026, 11, 23, 8, 0, 0, [DateTimeKind]::Local)
    CommandLine = "python `"$backendScript`" --token DO_NOT_DISPLAY"
  }
  $global:EntropyInspectorProcesses[1100] = [pscustomobject]@{
    ProcessId = 1100
    ParentProcessId = 0
    Name = 'powershell.exe'
    CommandLine = 'powershell.exe -NoExit OWNER_DO_NOT_DISPLAY'
  }
  $global:EntropyInspectorListeners = @([pscustomobject]@{ LocalPort = 8765; OwningProcess = 1101 })
  $global:EntropyInspectorApiPayload = [pscustomobject]@{
    api_contract_version = 5
    runtime_mode = 'openai-live'
    rag_configured = $true
    n8n_configured = $false
  }
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'BACKEND 8765'
  if ($output -notmatch 'started=\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}') {
    throw 'The inspector did not show the backend start time.'
  }
  Assert-InspectorOutput -Output $output -ExpectedText 'owner shell=powershell.exe PID 1100'
  Assert-InspectorOutput -Output $output -ExpectedText 'mode=openai-live · RAG=yes · n8n=no'
  if ($output -like '*DO_NOT_DISPLAY*') {
    throw 'The inspector displayed a process command-line value.'
  }
  Write-Output 'PASS inspector reports current backend configuration without exposing command lines.'

  $global:EntropyInspectorProcesses[1182] = [pscustomobject]@{
    ProcessId = 1182
    ParentProcessId = 1181
    Name = 'python.exe'
    CommandLine = "python `"$backendScript`" --token DO_NOT_DISPLAY"
  }
  $global:EntropyInspectorProcesses[1181] = [pscustomobject]@{
    ProcessId = 1181
    ParentProcessId = 0
    Name = 'powershell.exe'
    CommandLine = 'powershell.exe OWNER_DO_NOT_DISPLAY'
  }
  $global:EntropyInspectorListeners = @([pscustomobject]@{ LocalPort = 8782; OwningProcess = 1182 })
  $global:EntropyInspectorApiPayload = [pscustomobject]@{
    api_contract_version = 5
    runtime_mode = 'local-demo'
    rag_configured = $false
    n8n_configured = $false
  }
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'BACKEND 8782'
  Assert-InspectorOutput -Output $output -ExpectedText 'mode=local-demo · RAG=no · n8n=no'
  if ($output -like '*DO_NOT_DISPLAY*') {
    throw 'The inspector displayed a process command-line value.'
  }
  Write-Output 'PASS inspector discovers a current preview backend on port 8782 without exposing command lines.'

  $global:EntropyInspectorProcesses[1400] = [pscustomobject]@{
    ProcessId = 1400
    ParentProcessId = 0
    Name = 'python.exe'
    CommandLine = "python `"$backendScript`""
  }
  $global:EntropyInspectorProcesses[1401] = [pscustomobject]@{
    ProcessId = 1401
    ParentProcessId = 0
    Name = 'node.exe'
    CommandLine = "node `"$frontendPath\node_modules\vite\bin\vite.js`""
  }
  $global:EntropyInspectorProcesses[1402] = [pscustomobject]@{
    ProcessId = 1402
    ParentProcessId = 0
    Name = 'com.docker.backend.exe'
    CommandLine = 'com.docker.backend.exe DO_NOT_DISPLAY'
  }
  $global:EntropyInspectorListeners = @(
    [pscustomobject]@{ LocalPort = 8810; OwningProcess = 1400 },
    [pscustomobject]@{ LocalPort = 5210; OwningProcess = 1401 },
    [pscustomobject]@{ LocalPort = 8876; OwningProcess = 1402 }
  )
  $global:EntropyInspectorApiHeader = '5'
  $global:EntropyInspectorApiPayload = [pscustomobject]@{
    api_contract_version = 5
    runtime_mode = 'local-demo'
    rag_configured = $false
    n8n_configured = $false
  }
  $global:EntropyInspectorViteApiHeader = '5'
  $global:EntropyInspectorViteApiPayload = $global:EntropyInspectorApiPayload
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'BACKEND 8810'
  Assert-InspectorOutput -Output $output -ExpectedText 'VITE 5210'
  Assert-InspectorOutput -Output $output -ExpectedText 'BACKEND 8876 · Docker Desktop port-forward'
  if ($output -like '*DO_NOT_DISPLAY*') {
    throw 'The inspector displayed a command line from an extended preview port.'
  }
  Write-Output 'PASS inspector discovers the documented video-preview and import-check ports.'

  $global:EntropyInspectorApiHeader = $null
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'old API contract'
  Write-Output 'PASS inspector detects a missing API contract header even when the JSON version is current.'

  $global:EntropyInspectorApiHeader = '1'
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'old API contract'
  Write-Output 'PASS inspector rejects a different API contract header version.'
  $global:EntropyInspectorApiHeader = '5'

  $global:EntropyInspectorApiPayload = [pscustomobject]@{ events = @(); summary = [pscustomobject]@{} }
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'old API contract'
  Write-Output 'PASS inspector detects an outdated backend API contract.'

  $global:EntropyInspectorApiPayload = [pscustomobject]@{
    api_contract_version = 1
    runtime_mode = 'openai-live'
    rag_configured = $true
    n8n_configured = $false
  }
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'old API contract'
  Write-Output 'PASS inspector rejects a different API contract version even when status fields exist.'

  $global:EntropyInspectorProcesses[1102] = [pscustomobject]@{
    ProcessId = 1102
    ParentProcessId = 1202
    Name = 'node.exe'
    CreationDate = [datetime]::new(2026, 11, 23, 8, 0, 0, [DateTimeKind]::Local)
    CommandLine = "node `"$frontendPath\node_modules\vite\bin\vite.js`""
  }
  $global:EntropyInspectorProcesses[1202] = [pscustomobject]@{
    ProcessId = 1202
    ParentProcessId = 0
    Name = 'cmd.exe'
    CommandLine = 'cmd.exe /c npm run dev DO_NOT_DISPLAY'
  }
  $global:EntropyInspectorListeners = @([pscustomobject]@{ LocalPort = 5174; OwningProcess = 1102 })
  $global:EntropyInspectorViteApiPayload = [pscustomobject]@{
    api_contract_version = 5
    runtime_mode = 'local-demo'
    rag_configured = $false
    n8n_configured = $false
  }
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'VITE 5174 · PID 1102 · started=2026-11-23 08:00:00 · parent=cmd.exe PID 1202 · owner shell=cmd.exe PID 1202 · HTTP 200'
  Assert-InspectorOutput -Output $output -ExpectedText 'API proxy:'
  Assert-InspectorOutput -Output $output -ExpectedText 'mode=local-demo, RAG=no, n8n=no'
  if ($output -like '*API via 8765*') { throw 'The Vite proxy status incorrectly assumes port 8765.' }
  Write-Output 'PASS inspector reports the API contract returned through each Vite proxy.'

  $global:EntropyInspectorProcesses[1300] = [pscustomobject]@{
    ProcessId = 1300
    ParentProcessId = 0
    Name = 'com.docker.backend.exe'
    CreationDate = [datetime]::new(2026, 11, 23, 8, 0, 0, [DateTimeKind]::Local)
    CommandLine = 'com.docker.backend.exe DO_NOT_DISPLAY'
  }
  $global:EntropyInspectorListeners = @(
    [pscustomobject]@{ LocalPort = 5185; OwningProcess = 1300 },
    [pscustomobject]@{ LocalPort = 8786; OwningProcess = 1300 }
  )
  $global:EntropyInspectorApiPayload = [pscustomobject]@{
    api_contract_version = 5
    runtime_mode = 'demo'
    rag_configured = $false
    n8n_configured = $false
  }
  $global:EntropyInspectorApiHeader = '5'
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'BACKEND 8786 · Docker Desktop port-forward (PID 1300) · ok/ok · mode=demo · RAG=no · n8n=no'
  Assert-InspectorOutput -Output $output -ExpectedText 'DOCKER FRONTEND 5185 · Docker Desktop port-forward (PID 1300) · HTTP 200 · API proxy: mode=demo, RAG=no, n8n=no'
  if ($output -like '*DO_NOT_DISPLAY*') {
    throw 'The inspector displayed a Docker process command-line value.'
  }
  Write-Output 'PASS inspector identifies current Docker Compose backend and frontend ports by their API contract.'

  $global:EntropyInspectorListeners = @(
    [pscustomobject]@{ LocalPort = 5187; OwningProcess = 1300 }
  )
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'DOCKER FRONTEND 5187 · Docker Desktop port-forward (PID 1300) · HTTP 200 · API proxy: mode=demo, RAG=no, n8n=no'
  if ($output -like '*OTHER 5187*') {
    throw 'The inspector treated a configured Compose frontend port as an unrelated listener.'
  }
  Write-Output 'PASS inspector recognizes a Compose frontend on a configured high port.'

  $global:EntropyInspectorListeners = @(
    [pscustomobject]@{ LocalPort = 5174; OwningProcess = 1102 },
    [pscustomobject]@{ LocalPort = 5185; OwningProcess = 1300 }
  )
  $global:EntropyInspectorViteApiPayload = [pscustomobject]@{ events = @() }
  $global:EntropyInspectorViteApiHeader = $null
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'API-compatible Entropy frontend(s) are reachable at http://127.0.0.1:5185. The API check does not identify the database; confirm the intended environment before entering or changing records.'
  Write-Output 'PASS inspector distinguishes a compatible frontend from a verified data environment.'

  $global:EntropyInspectorProcesses[1103] = [pscustomobject]@{
    ProcessId = 1103
    ParentProcessId = 0
    Name = 'python.exe'
    CommandLine = "python `"$backendScript`" DO_NOT_DISPLAY"
  }
  $global:EntropyInspectorListeners = @(
    [pscustomobject]@{ LocalPort = 8765; OwningProcess = 1101 },
    [pscustomobject]@{ LocalPort = 8782; OwningProcess = 1103 }
  )
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'Vite''s API proxy defaults to backend port 8765.'
  Assert-InspectorOutput -Output $output -ExpectedText 'Set ENTROPY_BACKEND_PORT before starting Vite to target another backend.'
  Write-Output 'PASS inspector explains that Vite proxies API traffic to a backend port.'

  $global:EntropyInspectorListeners = @(
    [pscustomobject]@{ LocalPort = 5173; OwningProcess = 1900 },
    [pscustomobject]@{ LocalPort = 5174; OwningProcess = 1102 },
    [pscustomobject]@{ LocalPort = 8782; OwningProcess = 1182 }
  )
  $global:EntropyInspectorProcesses[1900] = [pscustomobject]@{
    ProcessId = 1900
    ParentProcessId = 0
    Name = 'notepad.exe'
    CommandLine = 'notepad.exe DO_NOT_DISPLAY'
  }
  $global:EntropyInspectorApiPayload = [pscustomobject]@{
    api_contract_version = 5
    runtime_mode = 'local-demo'
    rag_configured = $false
    n8n_configured = $false
  }
  $global:EntropyInspectorApiHeader = '5'
  $global:EntropyInspectorViteApiPayload = [pscustomobject]@{ events = @() }
  $global:EntropyInspectorViteApiHeader = $null
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'Vite on port(s) 5174 does not reach the only current backend on port 8782.'
  Assert-InspectorOutput -Output $output -ExpectedText "`$env:ENTROPY_BACKEND_PORT = '8782'"
  Assert-InspectorOutput -Output $output -ExpectedText 'npm.cmd run dev -- --port 5175 --strictPort'
  Assert-InspectorOutput -Output $output -ExpectedText 'Then open http://127.0.0.1:5175'
  if ($output -like '*DO_NOT_DISPLAY*') {
    throw 'The inspector displayed a process command-line value while suggesting a Vite target.'
  }
  Write-Output 'PASS inspector gives a safe exact Vite command when one current backend and stale Vite are found.'

  $global:EntropyInspectorListeners = @(
    [pscustomobject]@{ LocalPort = 5174; OwningProcess = 1102 },
    [pscustomobject]@{ LocalPort = 8765; OwningProcess = 1101 },
    [pscustomobject]@{ LocalPort = 8782; OwningProcess = 1182 }
  )
  $global:EntropyInspectorViteApiPayload = [pscustomobject]@{ events = @() }
  $global:EntropyInspectorViteApiHeader = $null
  $output = (& $inspectorScript *>&1 | Out-String)
  Assert-InspectorOutput -Output $output -ExpectedText 'multiple current backends are available (8765, 8782). Choose the intended database before changing ENTROPY_BACKEND_PORT.'
  if ($output -like '*npm.cmd run dev -- --port*') {
    throw 'The inspector guessed which current backend database Vite should use.'
  }
  Write-Output 'PASS inspector asks the user to choose when multiple current backends are available.'
} finally {
  foreach ($name in $mockFunctions) {
    if ($null -eq $previousFunctions[$name]) {
      Remove-Item "Function:\global:$name" -ErrorAction SilentlyContinue
    } else {
      Set-Item "Function:\global:$name" -Value $previousFunctions[$name].ScriptBlock
    }
  }
  Remove-Variable -Name EntropyInspectorListeners, EntropyInspectorProcesses, `
    EntropyInspectorApiPayload, EntropyInspectorApiHeader, `
    EntropyInspectorViteApiPayload, EntropyInspectorViteApiHeader -Scope Global -ErrorAction SilentlyContinue
}

