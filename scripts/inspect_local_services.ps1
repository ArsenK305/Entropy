$ErrorActionPreference = 'Stop'

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path.TrimEnd('\')
$backendScript = Join-Path $projectRoot 'app.py'
$expectedApiContractVersion = 5
$expectedApiContractHeader = 'X-Entropy-API-Contract'
$backendPorts = @(8765..8799) + @(8810, 8876)
$frontendPorts = @(5173..5199) + @(5210)
$backendPortLabel = '8765-8799, 8810, 8876'
$frontendPortLabel = '5173-5199, 5210'

function Get-ConfigFlag {
    param(
        [Parameter(Mandatory = $true)]$Payload,
        [Parameter(Mandatory = $true)][string]$Name
    )

    $property = $Payload.PSObject.Properties[$Name]
    if ($null -eq $property) { return 'unknown' }
    if ([bool]$property.Value) { return 'yes' }
    return 'no'
}

function Test-CurrentApiContract {
    param(
        [Parameter(Mandatory = $true)]$Payload,
        [Parameter(Mandatory = $true)][AllowNull()][AllowEmptyString()][string]$HeaderVersion
    )

    if ($HeaderVersion -ne [string]$expectedApiContractVersion) { return $false }
    $property = $Payload.PSObject.Properties['api_contract_version']
    if ($null -eq $property) { return $false }
    try {
        return [int]$property.Value -eq $expectedApiContractVersion
    }
    catch {
        return $false
    }
}

function Get-ProcessStartLabel {
    param([Parameter(Mandatory = $true)]$Process)

    $creationDate = $Process.PSObject.Properties['CreationDate']
    if ($null -eq $creationDate -or $null -eq $creationDate.Value) {
        return 'start unknown'
    }
    try {
        return ([datetime]$creationDate.Value).ToLocalTime().ToString('yyyy-MM-dd HH:mm:ss')
    }
    catch {
        return 'start unknown'
    }
}

function Get-ProcessOriginSummary {
    param([Parameter(Mandatory = $true)]$Process)

    $parentId = [int]$Process.ParentProcessId
    $parentSummary = 'parent unavailable'
    $shellSummary = $null
    for ($depth = 0; $depth -lt 6 -and $parentId -gt 0; $depth++) {
        $ancestor = Get-CimInstance Win32_Process -Filter "ProcessId = $parentId" -ErrorAction SilentlyContinue
        if (-not $ancestor) { break }
        if ($depth -eq 0) {
            $parentSummary = "$($ancestor.Name) PID $($ancestor.ProcessId)"
        }
        if (@('powershell.exe', 'pwsh.exe', 'cmd.exe') -contains $ancestor.Name) {
            $shellSummary = "$($ancestor.Name) PID $($ancestor.ProcessId)"
            break
        }
        $parentId = [int]$ancestor.ParentProcessId
    }

    if ($shellSummary) {
        return "parent=$parentSummary · owner shell=$shellSummary"
    }
    return "parent=$parentSummary"
}

try {
    $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop)
}
catch {
    throw "Cannot inspect local TCP listeners: $($_.Exception.Message)"
}

$knownListeners = @(
    $listeners |
        Where-Object { $_.LocalPort -in $backendPorts -or $_.LocalPort -in $frontendPorts } |
        Group-Object LocalPort, OwningProcess |
        ForEach-Object { $_.Group[0] } |
        Sort-Object LocalPort, OwningProcess
)

Write-Host 'Entropy local services (read-only)'
Write-Host 'No process is stopped, no database is changed, and process command lines are never displayed.'

if (-not $knownListeners.Count) {
    Write-Host "No listeners found in the usual Vite/Compose frontend ($frontendPortLabel) or Entropy ($backendPortLabel) ports."
    return
}

$backendCount = 0
$staleBackendCount = 0
$frontendCount = 0
$currentBackendPorts = @()
$currentFrontendPorts = @()
$staleFrontendPorts = @()

foreach ($listener in $knownListeners) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $($listener.OwningProcess)" -ErrorAction SilentlyContinue
    if (-not $process) {
        Write-Host "PORT $($listener.LocalPort) · PID $($listener.OwningProcess) · process details unavailable"
        continue
    }

    $commandLine = [string]$process.CommandLine
    $isPythonBackend = @('python.exe', 'pythonw.exe') -contains $process.Name -and
        $commandLine.IndexOf($backendScript, [StringComparison]::OrdinalIgnoreCase) -ge 0
    $isDockerPortForwarder = $process.Name -eq 'com.docker.backend.exe'
    $isDockerBackend = $isDockerPortForwarder -and $listener.LocalPort -in $backendPorts
    $isDockerFrontend = $isDockerPortForwarder -and $listener.LocalPort -in $frontendPorts
    $isBackend = $isPythonBackend -or $isDockerBackend
    $isVite = $process.Name -eq 'node.exe' -and
        $commandLine.IndexOf((Join-Path $projectRoot 'frontend'), [StringComparison]::OrdinalIgnoreCase) -ge 0 -and
        $commandLine.IndexOf('vite', [StringComparison]::OrdinalIgnoreCase) -ge 0
    $isFrontend = $isVite -or $isDockerFrontend

    if ($isBackend) {
        $backendCount += 1
        $baseUrl = "http://127.0.0.1:$($listener.LocalPort)"
        try {
            $health = Invoke-RestMethod -Uri "$baseUrl/health" -TimeoutSec 3
            $observabilityResponse = Invoke-WebRequest -Uri "$baseUrl/api/observability/events?utc_offset=360" -UseBasicParsing -TimeoutSec 3
            $observability = ConvertFrom-Json -InputObject $observabilityResponse.Content -ErrorAction Stop
            $headerVersion = [string]$observabilityResponse.Headers[$expectedApiContractHeader]
            $contractIsCurrent = Test-CurrentApiContract $observability $headerVersion
            $runtimeProperty = $observability.PSObject.Properties['runtime_mode']
            $ragProperty = $observability.PSObject.Properties['rag_configured']
            $backendIsCurrent = $contractIsCurrent -and $null -ne $runtimeProperty -and $null -ne $ragProperty
            if (-not $backendIsCurrent) {
                $staleBackendCount += 1
                $mode = 'unknown (old API contract)'
            }
            else {
                $currentBackendPorts += [int]$listener.LocalPort
                $mode = [string]$runtimeProperty.Value
                if ([string]::IsNullOrWhiteSpace($mode)) { $mode = 'unknown' }
            }

            if ($isDockerBackend) {
                $processSummary = "Docker Desktop port-forward (PID $($process.ProcessId))"
            }
            else {
                $origin = Get-ProcessOriginSummary $process
                $startedAt = Get-ProcessStartLabel $process
                $processSummary = "PID $($process.ProcessId) · started=$startedAt · $origin"
            }
            Write-Host "BACKEND $($listener.LocalPort) · $processSummary · $($health.status)/$($health.database) · mode=$mode · RAG=$(Get-ConfigFlag $observability 'rag_configured') · n8n=$(Get-ConfigFlag $observability 'n8n_configured')"
            if (-not $backendIsCurrent) {
                Write-Host '  Hint: this process does not satisfy the current API contract. Stop it from its owning terminal, then start the backend again to load current code.'
            }
        }
        catch {
            Write-Host "BACKEND $($listener.LocalPort) · PID $($process.ProcessId) · HTTP check failed: $($_.Exception.Message)"
        }
        continue
    }

    if ($isFrontend) {
        $frontendCount += 1
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:$($listener.LocalPort)/" -UseBasicParsing -TimeoutSec 3
            $apiUrl = "http://127.0.0.1:$($listener.LocalPort)/api/observability/events?limit=1&utc_offset=360"
            $apiStatus = 'unavailable'
            try {
                $apiResponse = Invoke-WebRequest -Uri $apiUrl -UseBasicParsing -TimeoutSec 3
                $api = ConvertFrom-Json -InputObject $apiResponse.Content -ErrorAction Stop
                $headerVersion = [string]$apiResponse.Headers[$expectedApiContractHeader]
                $contractIsCurrent = Test-CurrentApiContract $api $headerVersion
                $runtimeProperty = $api.PSObject.Properties['runtime_mode']
                $ragProperty = $api.PSObject.Properties['rag_configured']
                if (-not $contractIsCurrent -or $null -eq $runtimeProperty -or $null -eq $ragProperty) {
                    $apiStatus = 'old API contract'
                }
                else {
                    $apiStatus = "mode=$($runtimeProperty.Value), RAG=$(Get-ConfigFlag $api 'rag_configured'), n8n=$(Get-ConfigFlag $api 'n8n_configured')"
                }
            }
            catch {
                $apiStatus = 'proxy check failed'
            }
            if ($apiStatus -in @('old API contract', 'proxy check failed')) {
                $staleFrontendPorts += [int]$listener.LocalPort
            }
            else {
                $currentFrontendPorts += [int]$listener.LocalPort
            }
            if ($isDockerFrontend) {
                $frontendLabel = 'DOCKER FRONTEND'
                $processSummary = "Docker Desktop port-forward (PID $($process.ProcessId))"
            }
            else {
                $frontendLabel = 'VITE'
                $origin = Get-ProcessOriginSummary $process
                $startedAt = Get-ProcessStartLabel $process
                $processSummary = "PID $($process.ProcessId) · started=$startedAt · $origin"
            }
            Write-Host "$frontendLabel $($listener.LocalPort) · $processSummary · HTTP $($response.StatusCode) · API proxy: $apiStatus"
        }
        catch {
            Write-Host "VITE $($listener.LocalPort) · PID $($process.ProcessId) · HTTP check failed: $($_.Exception.Message)"
        }
        continue
    }

    Write-Host "OTHER $($listener.LocalPort) · PID $($process.ProcessId) · $($process.Name)"
}

if ($backendCount -gt 1) {
    Write-Host "WARNING: $backendCount Entropy backend instances are listening."
    Write-Host "  Vite's API proxy defaults to backend port 8765."
    Write-Host '  Set ENTROPY_BACKEND_PORT before starting Vite to target another backend.'
}
if ($frontendCount -eq 0) {
    Write-Host 'INFO: no Vite development server is listening in the scanned port range.'
}
if ($staleBackendCount -gt 0) {
    Write-Host "WARNING: $staleBackendCount backend instance(s) do not satisfy the current API contract (JSON version and response header)."
}
if ($staleFrontendPorts.Count -gt 0 -and $currentFrontendPorts.Count -gt 0) {
    $compatibleFrontendUrls = ($currentFrontendPorts | Sort-Object -Unique | ForEach-Object { "http://127.0.0.1:$_" }) -join ', '
    Write-Host "INFO: API-compatible Entropy frontend(s) are reachable at $compatibleFrontendUrls. The API check does not identify the database; confirm the intended environment before entering or changing records."
}
if ($staleFrontendPorts.Count -gt 0 -and $currentBackendPorts.Count -eq 1) {
    $backendPort = $currentBackendPorts[0]
    $staleViteList = ($staleFrontendPorts | Sort-Object -Unique) -join ', '
    $occupiedPorts = @($listeners | ForEach-Object { [int]$_.LocalPort })
    $freeFrontendPort = $frontendPorts | Where-Object { $_ -notin $occupiedPorts } | Select-Object -First 1
    Write-Host "INFO: Vite on port(s) $staleViteList does not reach the only current backend on port $backendPort."
    if ($freeFrontendPort) {
        Write-Host '  To open a fresh frontend without stopping existing processes, run in a new PowerShell window:'
        Write-Host "  `$env:ENTROPY_BACKEND_PORT = '$backendPort'"
        Write-Host "  Set-Location '$projectRoot\frontend'"
        Write-Host "  npm.cmd run dev -- --port $freeFrontendPort --strictPort"
        Write-Host "  Then open http://127.0.0.1:$freeFrontendPort"
    }
    else {
        Write-Host '  All scanned Vite ports are occupied. Stop an old Vite from its owning terminal before starting a fresh frontend.'
    }
}
elseif ($staleFrontendPorts.Count -gt 0 -and $currentBackendPorts.Count -gt 1) {
    $currentBackendList = ($currentBackendPorts | Sort-Object -Unique) -join ', '
    Write-Host "INFO: Vite on port(s) $(($staleFrontendPorts | Sort-Object -Unique) -join ', ') is stale, but multiple current backends are available ($currentBackendList). Choose the intended database before changing ENTROPY_BACKEND_PORT."
}
