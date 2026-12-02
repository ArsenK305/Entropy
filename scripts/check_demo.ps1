param(
    [string]$BackendBaseUrl = '',
    [string]$FrontendBaseUrl = '',
    [string]$ComposeEnvFile = '',
    [string]$ComposeProjectName = '',
    [int]$UtcOffsetMinutes = 360,
    [ValidateRange(0, 120)][int]$BackendStartupGraceSec = 15,
    [switch]$CheckRagConnectivity
)

$ErrorActionPreference = 'Stop'

$script:ComposeEnvFilePath = $null
if (-not [string]::IsNullOrWhiteSpace($ComposeEnvFile)) {
    $composeEnvPath = Resolve-Path -LiteralPath $ComposeEnvFile -ErrorAction Stop
    $script:ComposeEnvFilePath = $composeEnvPath.ProviderPath
}
$script:ComposeProjectName = $ComposeProjectName
$script:ComposeTargetExplicit = (
    -not [string]::IsNullOrWhiteSpace($ComposeEnvFile) -or
    -not [string]::IsNullOrWhiteSpace($ComposeProjectName)
)

function Get-ComposePublishedPort {
    param(
        [Parameter(Mandatory = $true)][string]$Service,
        [Parameter(Mandatory = $true)][int]$ContainerPort
    )

    try {
        $composeArgs = @('compose')
        if (-not [string]::IsNullOrWhiteSpace($script:ComposeProjectName)) {
            $composeArgs += @('--project-name', $script:ComposeProjectName)
        }
        if (-not [string]::IsNullOrWhiteSpace($script:ComposeEnvFilePath)) {
            $composeArgs += @('--env-file', $script:ComposeEnvFilePath)
        }
        $composeArgs += @('port', $Service, [string]$ContainerPort)

        # `docker compose port` reads the selected project's published binding;
        # it does not start, stop, or recreate any service.
        $mapping = & docker @composeArgs 2>$null
        if ($LASTEXITCODE -ne 0) {
            return $null
        }

        foreach ($line in $mapping) {
            if ([string]$line -match ':(\d+)\s*$') {
                return [int]$Matches[1]
            }
        }
    }
    catch {
        return $null
    }

    return $null
}

function Write-ComposeRebuildHint {
    param(
        [Parameter(Mandatory = $true)][string]$ProjectRoot,
        [string[]]$Services = @('backend', 'frontend')
    )

    $serviceArguments = $Services -join ' '
    $composeCommand = 'docker compose'
    if (-not [string]::IsNullOrWhiteSpace($script:ComposeProjectName)) {
        $quotedProjectName = "'" + $script:ComposeProjectName.Replace("'", "''") + "'"
        $composeCommand += " --project-name $quotedProjectName"
    }
    if (-not [string]::IsNullOrWhiteSpace($script:ComposeEnvFilePath)) {
        $quotedEnvFile = "'" + $script:ComposeEnvFilePath.Replace("'", "''") + "'"
        $composeCommand += " --env-file $quotedEnvFile"
    }
    Write-Host '        Reuse the same Compose project and env-file options used for this check:' -ForegroundColor Cyan
    if ($Services.Count -eq 1 -and $Services[0] -eq 'frontend') {
        Write-Host "          Set-Location '$ProjectRoot'; $composeCommand build frontend; $composeCommand up -d --no-deps frontend" -ForegroundColor Cyan
        return
    }
    Write-Host "          Set-Location '$ProjectRoot'; $composeCommand up -d --build $serviceArguments" -ForegroundColor Cyan
}

if ([string]::IsNullOrWhiteSpace($BackendBaseUrl)) {
    $composeBackendPort = Get-ComposePublishedPort -Service 'backend' -ContainerPort 8765
    if ($composeBackendPort) {
        $BackendBaseUrl = "http://127.0.0.1:$composeBackendPort"
    }
    elseif ($script:ComposeTargetExplicit) {
        throw 'Could not resolve the backend port for the selected Compose project. Check that the project is running and that -ComposeEnvFile/-ComposeProjectName match its startup options.'
    }
    else {
        $BackendBaseUrl = 'http://127.0.0.1:8765'
    }
}

if ([string]::IsNullOrWhiteSpace($FrontendBaseUrl)) {
    $composeFrontendPort = Get-ComposePublishedPort -Service 'frontend' -ContainerPort 8080
    if ($composeFrontendPort) {
        $FrontendBaseUrl = "http://127.0.0.1:$composeFrontendPort"
    }
    elseif ($script:ComposeTargetExplicit) {
        throw 'Could not resolve the frontend port for the selected Compose project. Check that the project is running and that -ComposeEnvFile/-ComposeProjectName match its startup options.'
    }
    else {
        $FrontendBaseUrl = 'http://127.0.0.1:5174'
    }
}

$ExpectedApiContractVersion = 5
$ExpectedApiContractHeader = 'X-Entropy-API-Contract'
$script:Failures = [System.Collections.Generic.List[string]]::new()
$script:Warnings = [System.Collections.Generic.List[string]]::new()
$script:Passed = [System.Collections.Generic.List[string]]::new()
$script:Skipped = [System.Collections.Generic.List[string]]::new()
$fabricLockPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'frontend/package-lock.json'
if (Test-Path -LiteralPath $fabricLockPath) {
    try {
        $fabricLockText = Get-Content -LiteralPath $fabricLockPath -Raw
        $fabricVersionMatch = [regex]::Match(
            $fabricLockText,
            '(?m)^\s*"node_modules/fabric"\s*:\s*\{\s*\r?\n\s*"version"\s*:\s*"(?<version>\d+\.\d+\.\d+)"'
        )
        if (-not $fabricVersionMatch.Success) {
            throw 'the locked Fabric.js version could not be parsed'
        }
        $fabricVersion = [version]::Parse($fabricVersionMatch.Groups['version'].Value)
        if ($fabricVersion -lt [version]'7.4.0') {
            $script:Warnings.Add("Angel Paint Fabric.js $fabricVersion is below 7.4.0; public deployment remains blocked by known SVG serialization advisories. See docs/ANGEL_PAINT.md.")
        }
        else {
            $script:Passed.Add("Angel Paint Fabric.js $fabricVersion meets the patched minimum 7.4.0.")
        }
    }
    catch {
        $script:Warnings.Add('Could not verify the locked Angel Paint Fabric.js version; review docs/ANGEL_PAINT.md before public deployment.')
    }
}
else {
    $script:Warnings.Add('Could not find frontend/package-lock.json to verify the Angel Paint Fabric.js security gate; review docs/ANGEL_PAINT.md before public deployment.')
}
$script:BackendHealthy = $false
$script:FrontendHealthy = $false
$script:FrontendMode = 'unknown'
$script:AuthStatusChecked = $false
$script:AuthenticationEnabled = $false
$script:Authenticated = $false
$script:FrontendBundleMismatch = $null
$script:RagConnectivity = [System.Collections.Generic.List[object]]::new()

Write-Host "Backend: $BackendBaseUrl · Frontend: $FrontendBaseUrl"

function Invoke-Check {
    param(
        [string]$Name,
        [scriptblock]$Action
    )

    try {
        $result = & $Action
        $script:Passed.Add($Name)
        return $result
    }
    catch {
        $script:Failures.Add("${Name}: $($_.Exception.Message)")
        return $null
    }
}

function Invoke-BackendCheck {
    param(
        [string]$Name,
        [scriptblock]$Action
    )

    if (-not $script:BackendHealthy) {
        Add-SkippedCheck -Name $Name -Reason 'backend health check did not pass'
        return $null
    }
    if ($script:AuthStatusChecked -and $script:AuthenticationEnabled -and -not $script:Authenticated) {
        Add-SkippedCheck -Name $Name -Reason 'login required; checker does not submit credentials'
        return $null
    }

    Invoke-Check -Name $Name -Action $Action
}

function Get-HttpResponseHeaderValue {
    param(
        [Parameter(Mandatory = $false)][object]$Headers,
        [Parameter(Mandatory = $true)][string]$Name
    )

    if ($null -eq $Headers) {
        return $null
    }

    # PowerShell 7 exposes headers on HTTP error responses through
    # System.Net.Http.Headers.HttpResponseHeaders, while Windows PowerShell
    # 5.1 uses WebHeaderCollection. GetValues supports both implementations.
    try {
        $values = @($Headers.GetValues($Name))
        if ($values.Count -gt 0) {
            return $values -join ', '
        }
    }
    catch {
        # Fall through to the collection's indexer for alternate header types.
    }

    try {
        $value = $Headers[$Name]
        if ($null -ne $value) {
            return [string]$value
        }
    }
    catch {
        return $null
    }

    return $null
}

function Assert-PrivateRouteRequiresLogin {
    param([Parameter(Mandatory = $true)][string]$Route)

    $responseHeaders = $null
    try {
        $response = Invoke-WebRequest `
            -Uri "$BackendBaseUrl$Route" `
            -UseBasicParsing `
            -TimeoutSec 8
        $statusCode = [int]$response.StatusCode
        $responseHeaders = $response.Headers
    }
    catch {
        $errorResponse = $_.Exception.Response
        if ($null -eq $errorResponse -or $null -eq $errorResponse.StatusCode) {
            throw "Private endpoint '$Route' did not return an HTTP response."
        }
        $statusCode = [int]$errorResponse.StatusCode
        $responseHeaders = $errorResponse.Headers
    }

    if ($statusCode -ne 401) {
        throw "Private endpoint '$Route' returned HTTP $statusCode without a session; expected 401."
    }
    $headerVersion = Get-HttpResponseHeaderValue `
        -Headers $responseHeaders `
        -Name $ExpectedApiContractHeader
    if ([string]$headerVersion -ne [string]$ExpectedApiContractVersion) {
        throw "Private endpoint '$Route' has API contract header '${ExpectedApiContractHeader}'='$headerVersion'; expected '$ExpectedApiContractVersion'."
    }
}

function Invoke-FrontendCheck {
    param(
        [string]$Name,
        [scriptblock]$Action
    )

    if (-not $script:FrontendHealthy) {
        Add-SkippedCheck -Name $Name -Reason 'frontend health check did not pass'
        return $null
    }

    Invoke-Check -Name $Name -Action $Action
}

function Assert-CurrentApiContract {
    param(
        [Parameter(Mandatory = $true)]$Payload,
        [Parameter(Mandatory = $true)][string]$Endpoint
    )

    $property = $Payload.PSObject.Properties['api_contract_version']
    if ($null -eq $property -or $property.Value -ne $ExpectedApiContractVersion) {
        $actualVersion = if ($null -eq $property) { 'missing' } else { [string]$property.Value }
        throw "$Endpoint uses API contract '$actualVersion'; expected $ExpectedApiContractVersion. Restart the backend from this project checkout."
    }
}

function Invoke-CurrentBackendJson {
    param(
        [Parameter(Mandatory = $true)][string]$Uri,
        [Parameter(Mandatory = $true)][string]$Endpoint,
        [int]$TimeoutSec = 8
    )

    $response = Invoke-WebRequest -Uri $Uri -UseBasicParsing -TimeoutSec $TimeoutSec
    $headerVersion = $response.Headers[$ExpectedApiContractHeader]
    if ([string]$headerVersion -ne [string]$ExpectedApiContractVersion) {
        $actualVersion = if ($null -eq $headerVersion) { 'missing' } else { [string]$headerVersion }
        throw "$Endpoint has API contract header '${ExpectedApiContractHeader}'='$actualVersion'; expected '$ExpectedApiContractVersion'. Restart the backend from this project checkout."
    }

    try {
        $payload = ConvertFrom-Json -InputObject $response.Content -ErrorAction Stop
    }
    catch {
        throw "$Endpoint returned an invalid JSON response."
    }

    Assert-CurrentApiContract -Payload $payload -Endpoint $Endpoint
    return $payload
}

function Invoke-BackendHealthWithStartupGrace {
    param(
        [Parameter(Mandatory = $true)][string]$Uri,
        [ValidateRange(0, 120)][int]$GraceSec = 15
    )

    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    $lastError = 'backend did not become healthy'
    $hasAttempted = $false
    $hasReportedWait = $false

    while ($true) {
        $remainingMs = ($GraceSec * 1000) - $timer.ElapsedMilliseconds
        if ($hasAttempted -and $remainingMs -lt 1000) {
            throw "backend did not become healthy within ${GraceSec}s: $lastError"
        }

        # Invoke-WebRequest accepts whole-second timeouts. Keep each probe
        # within the remaining budget instead of letting a late probe add 3s.
        $attemptTimeoutSec = if ($GraceSec -eq 0) {
            1
        }
        else {
            [Math]::Min(3, [Math]::Max(1, [int][Math]::Floor($remainingMs / 1000)))
        }
        $hasAttempted = $true

        try {
            $response = Invoke-CurrentBackendJson -Uri $Uri -Endpoint 'Backend + database' -TimeoutSec $attemptTimeoutSec
            if ($response.status -eq 'ok' -and $response.database -eq 'ok') {
                return $response
            }

            $lastError = "health endpoint did not report status=ok and database=ok (received status='$($response.status)', database='$($response.database)')"
        }
        catch {
            $lastError = $_.Exception.Message

            # A stale checkout is a configuration problem, not a startup race.
            # Fail immediately so the existing API-contract diagnostic stays clear.
            if ($lastError -match 'API contract|invalid JSON') {
                throw
            }

            $statusCode = $null
            if ($null -ne $_.Exception.Response -and $null -ne $_.Exception.Response.StatusCode) {
                try { $statusCode = [int]$_.Exception.Response.StatusCode } catch { $statusCode = $null }
            }

            # Retry connection failures and gateway/service-unavailable responses
            # while Compose finishes starting. Other HTTP failures are actionable.
            if ($null -ne $statusCode -and $statusCode -notin @(502, 503, 504)) {
                throw
            }
        }

        $remainingMs = ($GraceSec * 1000) - $timer.ElapsedMilliseconds
        if ($remainingMs -le 0) {
            throw "backend did not become healthy within ${GraceSec}s: $lastError"
        }

        if (-not $hasReportedWait -and $GraceSec -gt 0) {
            Write-Host "  WAIT  Backend is starting; retrying health check for up to ${GraceSec}s." -ForegroundColor DarkYellow
            $hasReportedWait = $true
        }

        Start-Sleep -Milliseconds ([Math]::Min(500, $remainingMs))
    }
}

function Invoke-IntegratedCheck {
    param(
        [string]$Name,
        [scriptblock]$Action,
        [switch]$AllowAnonymous
    )

    if (-not $script:BackendHealthy -or -not $script:FrontendHealthy) {
        $reason = if (-not $script:BackendHealthy) {
            'backend health check did not pass'
        }
        else {
            'frontend health check did not pass'
        }
        Add-SkippedCheck -Name $Name -Reason $reason
        return $null
    }
    if (-not $AllowAnonymous -and $script:AuthStatusChecked -and $script:AuthenticationEnabled -and -not $script:Authenticated) {
        Add-SkippedCheck -Name $Name -Reason 'login required; checker does not submit credentials'
        return $null
    }

    Invoke-Check -Name $Name -Action $Action
}

function Add-SkippedCheck {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Reason
    )

    $script:Skipped.Add("$Name · $Reason")
}

function Invoke-RagConnectivityCheck {
    param([Parameter(Mandatory = $true)][string]$Scope)

    $question = if ($Scope -eq 'career') {
        'Что делать, если вакансия пришла без пояснений?'
    }
    else {
        'Какие цены и состав Entropy Box подтверждены?'
    }
    $body = @{ scope = $Scope; question = $question } | ConvertTo-Json -Compress

    try {
        $response = Invoke-WebRequest `
            -Uri "$BackendBaseUrl/api/rag/search" `
            -Method Post `
            -ContentType 'application/json; charset=utf-8' `
            -Body $body `
            -UseBasicParsing `
            -TimeoutSec 20
    }
    catch {
        $statusCode = $null
        if ($null -ne $_.Exception.Response -and $null -ne $_.Exception.Response.StatusCode) {
            try { $statusCode = [int]$_.Exception.Response.StatusCode } catch { $statusCode = $null }
        }
        $statusText = if ($null -eq $statusCode) { 'request failed' } else { "HTTP $statusCode" }
        throw "RAG $Scope connectivity returned $statusText. Inspect the latest n8n Executions entry and its first failed node; do not re-import or publish a workflow based only on this status."
    }

    $headerVersion = $response.Headers[$ExpectedApiContractHeader]
    if ([string]$headerVersion -ne [string]$ExpectedApiContractVersion) {
        throw "RAG $Scope response has API contract header '${ExpectedApiContractHeader}'='$headerVersion'; expected '$ExpectedApiContractVersion'. Restart the backend from this project checkout."
    }

    try {
        $payload = ConvertFrom-Json -InputObject $response.Content -ErrorAction Stop
    }
    catch {
        throw "RAG $Scope returned invalid JSON."
    }
    if ($payload.ok -ne $true -or $payload.scope -ne $Scope) {
        throw "RAG $Scope returned an invalid success flag or scope."
    }
    $resultsProperty = $payload.PSObject.Properties['results']
    if ($null -eq $resultsProperty -or $resultsProperty.Value -isnot [System.Collections.IEnumerable] -or $resultsProperty.Value -is [string]) {
        throw "RAG $Scope response is missing its results list."
    }
    $results = @($resultsProperty.Value)
    foreach ($result in $results) {
        if ($null -eq $result.PSObject.Properties['scope'] -or $result.scope -ne $Scope) {
            throw "RAG $Scope returned a result outside the requested scope."
        }
    }

    [pscustomobject]@{
        scope = $Scope
        result_count = $results.Count
    }
}

$health = Invoke-Check 'Backend + database' {
    Invoke-BackendHealthWithStartupGrace -Uri "$BackendBaseUrl/health" -GraceSec $BackendStartupGraceSec
}
$script:BackendHealthy = $null -ne $health

$authSession = Invoke-BackendCheck 'Authentication session API' {
    $response = Invoke-WebRequest -Uri "$BackendBaseUrl/api/auth/session" -UseBasicParsing -TimeoutSec 8
    $headerVersion = $response.Headers[$ExpectedApiContractHeader]
    if ([string]$headerVersion -ne [string]$ExpectedApiContractVersion) {
        throw "Authentication session API has API contract header '${ExpectedApiContractHeader}'='$headerVersion'; expected '$ExpectedApiContractVersion'."
    }
    try {
        $payload = ConvertFrom-Json -InputObject $response.Content -ErrorAction Stop
    }
    catch {
        throw 'Authentication session API returned invalid JSON.'
    }
    if ($payload.auth_enabled -isnot [bool] -or $payload.authenticated -isnot [bool]) {
        throw 'Authentication session API is missing auth_enabled or authenticated status.'
    }
    $payload
}
if ($null -ne $authSession) {
    $script:AuthStatusChecked = $true
    $script:AuthenticationEnabled = $authSession.auth_enabled
    $script:Authenticated = $authSession.authenticated
    if ($script:AuthenticationEnabled -and -not $script:Authenticated) {
        $script:Warnings.Add('Authentication is enabled; response-shape checks require credentials, which this checker does not submit.')
    }
    elseif (-not $script:AuthenticationEnabled) {
        $script:Warnings.Add('Authentication is disabled; local API requests need no session. The Cloudflare private-API guard remains active; enable authentication and verify proxy headers before using another public ingress.')
    }
}

if (
    $script:BackendHealthy -and
    $script:AuthStatusChecked -and
    $script:AuthenticationEnabled -and
    -not $script:Authenticated
) {
    $null = Invoke-Check 'Private API requires authentication' {
        foreach ($route in @(
            '/api/state',
            '/api/conversations/history?workspace=general',
            '/api/memory?workspace=career',
            '/api/career/applications'
        )) {
            Assert-PrivateRouteRequiresLogin -Route $route
        }
        'Four private endpoints require a session and report the current API contract.'
    }
}

$state = Invoke-BackendCheck 'Workspace API' {
    $response = Invoke-CurrentBackendJson -Uri "$BackendBaseUrl/api/state" -Endpoint 'Workspace API' -TimeoutSec 8
    if ($null -eq $response.conversations -or $null -eq $response.tasks) {
        throw 'workspace response is missing conversations or tasks'
    }
    $response
}

$conversationHistory = Invoke-BackendCheck 'Paginated conversation history API' {
    $historyByWorkspace = @{}
    foreach ($workspace in @('general', 'career')) {
        $response = Invoke-RestMethod -Uri "$BackendBaseUrl/api/conversations/history?workspace=$workspace" -TimeoutSec 8
        if ($null -eq $response.conversations -or $null -eq $response.has_more) {
            throw "conversation history for '$workspace' is missing its page metadata"
        }
        if ($response.has_more -and $null -eq $response.next_cursor) {
            throw "conversation history for '$workspace' says more results exist without a cursor"
        }
        $historyByWorkspace[$workspace] = @($response.conversations).Count
    }
    [pscustomobject]@{
        general_count = $historyByWorkspace.general
        career_count = $historyByWorkspace.career
    }
}

$memory = Invoke-BackendCheck 'Reviewable workspace memory' {
    $general = Invoke-RestMethod -Uri "$BackendBaseUrl/api/memory?workspace=general" -TimeoutSec 8
    $career = Invoke-RestMethod -Uri "$BackendBaseUrl/api/memory?workspace=career" -TimeoutSec 8
    if ($null -eq $general.sources -or $null -eq $career.sources) {
        throw 'memory response is missing its source list'
    }
    if ($null -eq $general.history_limit -or $general.history_limit -lt 1 -or $general.history_limit -gt 100) {
        throw 'memory response is missing a valid conversation history limit'
    }
    if ($career.history_limit -ne $general.history_limit) {
        throw 'general and career memory must report the same conversation history limit'
    }
    $historySource = @($general.dynamic_sources | Where-Object { $_.id -eq 'conversation-history' })
    if ($historySource.Count -ne 1 -or $historySource[0].description -notmatch [regex]::Escape([string]$general.history_limit)) {
        throw 'conversation history description does not match the API history limit'
    }
    $requiredSources = @('project-rules', 'project-charter', 'mvp-scope', 'learning-state', 'continuity-memory')
    foreach ($sourceId in $requiredSources) {
        $source = @($general.sources | Where-Object { $_.id -eq $sourceId -and $_.available -and $_.included })
        if ($source.Count -ne 1) {
            throw "general workspace is missing its packaged local context source '$sourceId'"
        }
    }
    $generalProfile = @($general.sources | Where-Object { $_.id -eq 'career-profile' })
    if ($generalProfile.Count -ne 1 -or -not $generalProfile[0].sensitive) {
        throw 'general workspace must show the career profile as a sensitive source'
    }
    if (-not $generalProfile[0].selected -and $generalProfile[0].included) {
        throw 'an unselected career profile must not enter the general workspace context'
    }
    $careerProfile = @($career.sources | Where-Object { $_.id -eq 'career-profile' })
    if ($careerProfile.Count -ne 1 -or -not $careerProfile[0].available -or -not $careerProfile[0].included) {
        throw 'career context is missing its read-only local career profile'
    }
    $careerRag = @($career.dynamic_sources | Where-Object { $_.id -eq 'career-rag' })
    if ($careerRag.Count -ne 1 -or $null -eq $careerRag[0].endpoint_configured -or $null -eq $careerRag[0].authentication_configured -or $careerRag[0].connection_verified -ne $false) {
        throw 'career RAG status must distinguish configured URL/token from an unverified connection'
    }
    if ([bool]$careerRag[0].enabled -ne ([bool]$careerRag[0].endpoint_configured -and [bool]$careerRag[0].authentication_configured)) {
        throw 'career RAG must be enabled only when both its URL and Header Auth token are configured'
    }
    [pscustomobject]@{
        general_source_count = @($general.sources).Count
        career_source_count = @($career.sources).Count
        history_limit = [int]$general.history_limit
        career_rag_enabled = [bool]$careerRag[0].enabled
        career_rag_endpoint_configured = [bool]$careerRag[0].endpoint_configured
        career_rag_authentication_configured = [bool]$careerRag[0].authentication_configured
    }
}

if ($CheckRagConnectivity) {
    if (-not $script:BackendHealthy) {
        Add-SkippedCheck -Name 'Live RAG connectivity' -Reason 'backend health check did not pass'
    }
    elseif ($null -eq $memory) {
        Add-SkippedCheck -Name 'Live RAG connectivity' -Reason 'memory configuration could not be read'
    }
    elseif (-not $memory.career_rag_enabled) {
        Add-SkippedCheck -Name 'Live RAG connectivity' -Reason 'URL and token are not both configured'
        $script:Warnings.Add('Live RAG connectivity was requested, but no n8n query was sent because the backend reports RAG as disabled.')
    }
    else {
        foreach ($scope in @('career', 'entropy_product')) {
            $probe = Invoke-BackendCheck "Live RAG connectivity ($scope)" {
                Invoke-RagConnectivityCheck -Scope $scope
            }
            if ($null -ne $probe) {
                $script:RagConnectivity.Add($probe)
                if ($probe.result_count -eq 0) {
                    $script:Warnings.Add("RAG $scope endpoint responded successfully but returned no matching sources; review the indexed corpus and scope filter.")
                }
            }
        }
    }
}

$careerApplications = Invoke-BackendCheck 'Career application tracker API' {
    $response = Invoke-RestMethod -Uri "$BackendBaseUrl/api/career/applications" -TimeoutSec 8
    if ($null -eq $response.applications) {
        throw 'tracker response is missing the applications list; the backend code or its database schema is out of date'
    }
    $response
}

$careerApplicationSummary = Invoke-BackendCheck 'Career application summary API' {
    $asOfDate = (Get-Date).ToString('yyyy-MM-dd')
    $response = Invoke-RestMethod -Uri "$BackendBaseUrl/api/career/applications/summary?as_of_date=$asOfDate" -TimeoutSec 8
    if ($response.as_of_date -ne $asOfDate) {
        throw 'summary response does not match the requested local date'
    }
    if ($null -eq $response.status_counts) {
        throw 'summary response is missing its status counts'
    }

    $statuses = @('saved', 'preparing', 'applied', 'interview', 'offer', 'rejected', 'no_response', 'withdrawn', 'archived')
    $statusTotal = [int64]0
    foreach ($status in $statuses) {
        $property = $response.status_counts.PSObject.Properties[$status]
        if ($null -eq $property) {
            throw "summary response is missing the '$status' count"
        }
        $count = [int64]0
        if (-not [int64]::TryParse([string]$property.Value, [ref]$count) -or $count -lt 0) {
            throw "summary response contains an invalid '$status' count"
        }
        $statusTotal += $count
    }

    $reportedTotal = [int64]0
    if (-not [int64]::TryParse([string]$response.total_count, [ref]$reportedTotal) -or $reportedTotal -lt 0) {
        throw 'summary response contains an invalid total count'
    }
    if ($reportedTotal -ne $statusTotal) {
        throw "summary total $reportedTotal does not match status total $statusTotal"
    }

    foreach ($countName in @('due_follow_up_count', 'upcoming_follow_up_count')) {
        $count = [int64]0
        if (-not [int64]::TryParse([string]$response.$countName, [ref]$count) -or $count -lt 0) {
            throw "summary response contains an invalid '$countName'"
        }
    }

    [pscustomobject]@{
        total_count = $reportedTotal
        status_counts = $response.status_counts
        due_follow_up_count = [int64]$response.due_follow_up_count
        upcoming_follow_up_count = [int64]$response.upcoming_follow_up_count
        as_of_date = $asOfDate
    }
}

$careerApplicationActivity = $null
if ($script:AuthStatusChecked -and $script:AuthenticationEnabled -and -not $script:Authenticated) {
    Add-SkippedCheck -Name 'Career application activity API' -Reason 'login required; checker does not submit credentials'
}
elseif ($null -eq $careerApplications) {
    Add-SkippedCheck -Name 'Career application activity API' -Reason 'application list is unavailable'
}
else {
    $knownApplications = @($careerApplications.applications)
    if ($knownApplications.Count -eq 0) {
        Add-SkippedCheck -Name 'Career application activity API' -Reason 'no saved applications'
        $script:Warnings.Add('No saved career applications; activity history was not checked and no test record was created.')
    }
    else {
        $careerApplicationActivity = Invoke-BackendCheck 'Career application activity API' {
            $applicationId = [string]$knownApplications[0].id
            if ([string]::IsNullOrWhiteSpace($applicationId)) {
                throw 'the first saved career application is missing its ID'
            }
            $escapedId = [Uri]::EscapeDataString($applicationId)
            $response = Invoke-RestMethod -Uri "$BackendBaseUrl/api/career/applications/$escapedId/activity" -TimeoutSec 8
            $eventsProperty = $response.PSObject.Properties['events']
            if ($null -eq $eventsProperty -or $eventsProperty.Value -isnot [System.Collections.IList]) {
                throw 'activity response is missing its events list'
            }
            [pscustomobject]@{
                available = $true
                event_count = $eventsProperty.Value.Count
            }
        }
    }
}

$careerCsvImport = Invoke-BackendCheck 'Career CSV import route' {
    $statusCode = $null
    try {
        $response = Invoke-WebRequest -Uri "$BackendBaseUrl/api/career/applications/import" -Method Post -ContentType 'application/json' -Body '{}' -UseBasicParsing -TimeoutSec 5
        $statusCode = [int]$response.StatusCode
    }
    catch {
        if ($null -eq $_.Exception.Response) {
            throw
        }
        $statusCode = [int]$_.Exception.Response.StatusCode
    }

    if ($statusCode -ne 400) {
        throw "empty validation probe returned HTTP $statusCode instead of 400; the CSV import route is missing or changed"
    }
    [pscustomobject]@{ available = $true }
}

$catalog = Invoke-BackendCheck 'Mini App catalog' {
    $response = Invoke-CurrentBackendJson -Uri "$BackendBaseUrl/api/miniapp/catalog" -Endpoint 'Mini App catalog' -TimeoutSec 8
    $expectedIds = @('entropy-box', 'career-module-candidate', 'knowledge-module-candidate')
    $actualIds = @($response.products | ForEach-Object { $_.id })
    if ($actualIds.Count -ne $expectedIds.Count -or (Compare-Object $expectedIds $actualIds)) {
        $actualDescription = if ($actualIds.Count -gt 0) { $actualIds -join ', ' } else { '<empty>' }
        throw "catalog is outdated or incomplete; expected [$($expectedIds -join ', ')], received [$actualDescription]"
    }
    foreach ($product in $response.products) {
        $propertyNames = @($product.PSObject.Properties.Name)
        if ($propertyNames -contains 'price' -or $propertyNames -contains 'price_cents') {
            throw "catalog product '$($product.id)' unexpectedly exposes an unapproved price"
        }
    }
    $response
}

$observability = Invoke-BackendCheck 'Argus event stream' {
    $response = Invoke-CurrentBackendJson -Uri "$BackendBaseUrl/api/observability/events?utc_offset=$UtcOffsetMinutes" -Endpoint 'Argus event stream' -TimeoutSec 8
    if ($null -eq $response.events -or $null -eq $response.summary.orders_today) {
        throw 'Argus response is missing events or the order count'
    }
    $requiredRuntimeStatusFields = @('runtime_mode', 'rag_configured')
    $missingRuntimeStatusFields = @(
        $requiredRuntimeStatusFields | Where-Object { $_ -notin $response.PSObject.Properties.Name }
    )
    if ($missingRuntimeStatusFields.Count -gt 0) {
        $script:Warnings.Add(
            "Argus runtime status is missing $($missingRuntimeStatusFields -join ', '); restart the Python backend to load the current API."
        )
    }
    $response
}

$frontendRoot = Invoke-Check 'Frontend /' {
    $response = Invoke-WebRequest -Uri "$FrontendBaseUrl/" -UseBasicParsing -TimeoutSec 5
    if ($response.StatusCode -ne 200 -or $response.Content -notmatch '<html') {
        throw "route returned HTTP $($response.StatusCode) or no HTML document"
    }
    $script:FrontendMode = if ($response.Content -match '(?i)/@vite/client') {
        'vite-development'
    }
    else {
        'production'
    }

    # Production Vite HTML references content-hashed assets; dev-server HTML
    # uses source modules and is intentionally exempt from the production policy.
    if (
        $script:FrontendMode -eq 'production' -and
        $response.Content -match '/assets/.+-[A-Za-z0-9_-]{8,}\.(?:js|css)'
    ) {
        $cacheControl = [string]$response.Headers['Cache-Control']
        if ($cacheControl -notmatch '(?i)no-store') {
            throw "production HTML must use Cache-Control: no-store; received '$cacheControl'"
        }
    }

    $expectedSecurityHeaders = [ordered]@{
        'X-Content-Type-Options' = 'nosniff'
        'Referrer-Policy' = 'strict-origin-when-cross-origin'
        'X-Frame-Options' = 'SAMEORIGIN'
        'Permissions-Policy' = 'camera=(self), microphone=(), geolocation=()'
    }
    if ($script:FrontendMode -eq 'production') {
        $expectedSecurityHeaders['Content-Security-Policy'] = "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; form-action 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; frame-src 'self'; worker-src 'self' blob:; media-src 'self' blob:"
    }
    foreach ($headerName in $expectedSecurityHeaders.Keys) {
        $actualValue = [string]$response.Headers[$headerName]
        if ($actualValue -ne $expectedSecurityHeaders[$headerName]) {
            throw "missing or unexpected '$headerName' response header"
        }
    }

    [pscustomobject]@{ available = $true }
}
$script:FrontendHealthy = $null -ne $frontendRoot

$careerProxyComparison = $null
if ($null -ne $careerApplications -and $null -ne $careerApplicationSummary) {
    $careerProxyComparison = Invoke-IntegratedCheck 'Frontend career API matches backend snapshot' {
        $proxyApplications = Invoke-RestMethod -Uri "$FrontendBaseUrl/api/career/applications" -TimeoutSec 8
        if ($null -eq $proxyApplications.applications -or $null -eq $proxyApplications.total_count) {
            throw 'frontend proxy response is missing the career application page or its total count'
        }

        $backendTotal = [int64]$careerApplications.total_count
        $proxyTotal = [int64]$proxyApplications.total_count
        $backendIds = @($careerApplications.applications | ForEach-Object { [string]$_.id } | Sort-Object)
        $proxyIds = @($proxyApplications.applications | ForEach-Object { [string]$_.id } | Sort-Object)
        if ($backendTotal -ne $proxyTotal -or (Compare-Object $backendIds $proxyIds)) {
            throw 'frontend and BackendBaseUrl returned different tracker snapshots (total count or first-page IDs). They may reach different databases, or records changed during this check; verify frontend/vite.config.ts or the Compose proxy and rerun.'
        }

        $proxySummary = Invoke-RestMethod -Uri "$FrontendBaseUrl/api/career/applications/summary?as_of_date=$($careerApplicationSummary.as_of_date)" -TimeoutSec 8
        if ($null -eq $proxySummary.status_counts -or [int64]$proxySummary.total_count -ne [int64]$careerApplicationSummary.total_count) {
            throw 'frontend proxy and BackendBaseUrl returned different tracker summary totals; verify frontend/vite.config.ts or the Compose proxy.'
        }

        foreach ($status in @('saved', 'preparing', 'applied', 'interview', 'offer', 'rejected', 'no_response', 'withdrawn', 'archived')) {
            $proxyStatus = $proxySummary.status_counts.PSObject.Properties[$status]
            $backendStatus = $careerApplicationSummary.status_counts.PSObject.Properties[$status]
            if ($null -eq $proxyStatus -or $null -eq $backendStatus -or [int64]$proxyStatus.Value -ne [int64]$backendStatus.Value) {
                throw "frontend proxy and BackendBaseUrl returned different '$status' counts; verify frontend/vite.config.ts or the Compose proxy."
            }
        }

        foreach ($countName in @('due_follow_up_count', 'upcoming_follow_up_count')) {
            if ([int64]$proxySummary.$countName -ne [int64]$careerApplicationSummary.$countName) {
                throw "frontend proxy and BackendBaseUrl returned different '$countName' counts; verify frontend/vite.config.ts or the Compose proxy."
            }
        }

        [pscustomobject]@{
            total_count = $backendTotal
            compared_first_page_ids = $backendIds.Count
            tracker_nonempty = $backendTotal -gt 0
        }
    }
}

$cloudflareBoundary = Invoke-IntegratedCheck -Name 'Private API blocked for Cloudflare requests' -AllowAnonymous -Action {
    foreach ($privateRoute in @('/api/state', '/api/memory?workspace=career')) {
        $statusCode = $null
        try {
            $response = Invoke-WebRequest -Uri "$FrontendBaseUrl$privateRoute" -Headers @{ 'CF-Ray' = 'local-demo-check' } -UseBasicParsing -TimeoutSec 5
            $statusCode = [int]$response.StatusCode
        }
        catch {
            if ($null -eq $_.Exception.Response) {
                throw
            }
            $statusCode = [int]$_.Exception.Response.StatusCode
        }

        if ($statusCode -ne 403) {
            throw "Cloudflare-tagged private route $privateRoute returned HTTP $statusCode instead of 403; rebuild the application services to load the tunnel privacy guard"
        }
    }
}

foreach ($route in @('/argus', '/miniapp?preview=1', '/angel-paint/app/')) {
    $null = Invoke-FrontendCheck "Frontend $route" {
        $response = Invoke-WebRequest -Uri "$FrontendBaseUrl$route" -UseBasicParsing -TimeoutSec 5
        if ($response.StatusCode -ne 200 -or $response.Content -notmatch '<html') {
            throw "route returned HTTP $($response.StatusCode) or no HTML document"
        }
        if ($route -eq '/angel-paint/app/' -and $response.Content -notmatch '<title>Angel Paint') {
            throw 'route returned HTML, but not the Angel Paint editor entry page'
        }
        if ($script:FrontendMode -eq 'production' -and $route -eq '/angel-paint/app/') {
            $expectedAngelPaintCsp = "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; form-action 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self' https://fonts.googleapis.com https://huggingface.co https://*.huggingface.co https://*.cdn.hf.co https://cas-bridge.xethub.hf.co https://cas-server.xethub.hf.co; frame-src 'self'; worker-src 'self' blob:; media-src 'self' blob:"
            $actualAngelPaintCsp = [string]$response.Headers['Content-Security-Policy']
            if ($actualAngelPaintCsp -ne $expectedAngelPaintCsp) {
                throw 'production Angel Paint HTML is missing its expected Content-Security-Policy'
            }
        }
        if (
            $script:FrontendMode -eq 'production' -and
            $route -eq '/angel-paint/app/' -and
            $response.Content -match '/angel-paint/app/assets/.+-[A-Za-z0-9_-]{8,}\.(?:js|css)'
        ) {
            $cacheControl = [string]$response.Headers['Cache-Control']
            if ($cacheControl -notmatch '(?i)no-store') {
                throw "production Angel Paint HTML must use Cache-Control: no-store; received '$cacheControl'"
            }
        }
    }
}

$null = Invoke-FrontendCheck 'Angel Paint drawing assets' {
    $catalogPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'frontend/modules/angel-paint/src/drawings.ts'
    if (-not (Test-Path -LiteralPath $catalogPath)) {
        throw 'the Angel Paint drawing catalog is missing from this checkout'
    }
    $catalog = Get-Content -LiteralPath $catalogPath -Raw
    $filenames = @(
        [regex]::Matches($catalog, "(?:color|outline):\s*'(?<name>[^']+)'" ) |
            ForEach-Object { $_.Groups['name'].Value } |
            Select-Object -Unique
    )
    if ($filenames.Count -eq 0) {
        throw 'the Angel Paint drawing catalog does not reference any color or outline assets'
    }

    foreach ($filename in $filenames) {
        $assetPath = '/angel-paint/drawings/' + [Uri]::EscapeDataString($filename)
        $assetUri = [Uri]::new([Uri]$FrontendBaseUrl, $assetPath)
        $asset = Invoke-WebRequest -Uri $assetUri.AbsoluteUri -UseBasicParsing -TimeoutSec 8
        if ($asset.StatusCode -ne 200 -or $asset.RawContentLength -le 8) {
            throw "drawing asset $filename returned HTTP $($asset.StatusCode) or an empty file"
        }
    }
}

$null = Invoke-FrontendCheck 'Angel Paint JavaScript and CSS assets' {
    $document = Invoke-WebRequest -Uri "$FrontendBaseUrl/angel-paint/app/" -UseBasicParsing -TimeoutSec 5
    $assetPattern = '(?:src|href)=["''](?<path>/[^"'']+\.(?:js|css)(?:\?[^"'']*)?)["'']'
    $assetPaths = @(
        [regex]::Matches($document.Content, $assetPattern) |
            ForEach-Object { $_.Groups['path'].Value } |
            Select-Object -Unique
    )
    if ($assetPaths.Count -eq 0) {
        throw 'the Angel Paint entry page did not reference local JavaScript or CSS assets'
    }

    foreach ($assetPath in $assetPaths) {
        $assetUri = [Uri]::new([Uri]$FrontendBaseUrl, $assetPath)
        $asset = Invoke-WebRequest -Uri $assetUri.AbsoluteUri -UseBasicParsing -TimeoutSec 8
        if ($asset.StatusCode -ne 200 -or [string]::IsNullOrWhiteSpace($asset.Content)) {
            throw "Angel Paint asset $assetPath returned HTTP $($asset.StatusCode) or an empty body"
        }
        if (
            $script:FrontendMode -eq 'production' -and
            $assetPath -match '^/angel-paint/app/assets/.+-[A-Za-z0-9_-]{8,}\.(?:js|css)(?:\?.*)?$'
        ) {
            $cacheControl = [string]$asset.Headers['Cache-Control']
            if ($cacheControl -notmatch '(?i)max-age=31536000' -or $cacheControl -notmatch '(?i)immutable') {
                throw "hashed Angel Paint asset $assetPath must be immutable for one year; received '$cacheControl'"
            }
        }
    }
}

$null = Invoke-FrontendCheck 'Frontend JavaScript and CSS assets' {
    $document = Invoke-WebRequest -Uri "$FrontendBaseUrl/" -UseBasicParsing -TimeoutSec 5
    # Production HTML points to hashed JS/CSS bundles; Vite dev HTML points to TS/TSX modules.
    $assetPattern = '(?:src|href)=["''](?<path>/[^"'']+\.(?:js|jsx|ts|tsx|css)(?:\?[^"'']*)?)["'']'
    $assetPaths = @(
        [regex]::Matches($document.Content, $assetPattern) |
            ForEach-Object { $_.Groups['path'].Value } |
            Select-Object -Unique
    )
    if ($assetPaths.Count -eq 0) {
        throw 'the page did not reference local JavaScript or CSS assets'
    }

    foreach ($assetPath in $assetPaths) {
        $assetUri = [Uri]::new([Uri]$FrontendBaseUrl, $assetPath)
        $asset = Invoke-WebRequest -Uri $assetUri.AbsoluteUri -UseBasicParsing -TimeoutSec 8
        if ($asset.StatusCode -ne 200 -or [string]::IsNullOrWhiteSpace($asset.Content)) {
            throw "asset $assetPath returned HTTP $($asset.StatusCode) or an empty body"
        }
        if (
            $script:FrontendMode -eq 'production' -and
            $assetPath -match '^/assets/.+-[A-Za-z0-9_-]{8,}\.(?:js|css)(?:\?.*)?$'
        ) {
            $cacheControl = [string]$asset.Headers['Cache-Control']
            if ($cacheControl -notmatch '(?i)max-age=31536000' -or $cacheControl -notmatch '(?i)immutable') {
                throw "hashed frontend asset $assetPath must be immutable for one year; received '$cacheControl'"
            }
        }
    }

    # Compare production Vite bundles when this checkout has a local build.
    # Dev-server module paths are intentionally ignored.
    $servedBundle = @($assetPaths | Where-Object { $_ -match '^/assets/index-[^/?]+\.js(?:\?.*)?$' }) | Select-Object -First 1
    $localDistHtml = Join-Path (Split-Path -Parent $PSScriptRoot) 'frontend/dist/index.html'
    if ($null -ne $servedBundle -and (Test-Path -LiteralPath $localDistHtml)) {
        $localDocument = Get-Content -LiteralPath $localDistHtml -Raw
        $localBundleMatch = [regex]::Match($localDocument, 'src="(?<path>/assets/index-[^"]+\.js(?:\?[^"]*)?)"')
        if ($localBundleMatch.Success -and $localBundleMatch.Groups['path'].Value -ne $servedBundle) {
            $servedBundleName = [IO.Path]::GetFileName(([string]$servedBundle -split '\?')[0])
            $localBundleName = [IO.Path]::GetFileName(([string]$localBundleMatch.Groups['path'].Value -split '\?')[0])
            $script:FrontendBundleMismatch = [pscustomobject]@{
                served = $servedBundleName
                local = $localBundleName
            }
            $script:Warnings.Add(('Production frontend serves JS bundle "{0}", while local frontend/dist contains "{1}". The served build may be stale.' -f $servedBundleName, $localBundleName))
        }
    }
}

if ($null -ne $catalog -and -not $catalog.telegram_configured) {
    $script:Warnings.Add('Telegram bot token is not configured; bot interactions cannot be verified locally.')
}
if ($null -ne $observability -and -not $observability.n8n_configured) {
    $script:Warnings.Add('Mini App order webhook URL is not configured; test orders will not be dispatched to n8n.')
}
if ($null -ne $observability -and $observability.n8n_configured -and $observability.n8n_event_token_configured -eq $false) {
    $script:Warnings.Add('n8n callback token is not loaded in this backend process; incoming workflow events will be rejected.')
}
if ($null -ne $observability -and $observability.n8n_configured -and $null -eq $observability.n8n_event_token_configured) {
    $script:Warnings.Add('This backend does not report callback-token status; restart it to load the current diagnostics.')
}
if ($null -ne $observability -and $observability.n8n_configured -and $observability.n8n_event_token_configured) {
    $script:Warnings.Add('Backend callback token is loaded; its value is not shown and the match with n8n credentials is not checked.')
}
if ($null -ne $memory) {
    if ($memory.career_rag_endpoint_configured -and $memory.career_rag_authentication_configured -and -not $CheckRagConnectivity) {
        $script:Warnings.Add('RAG URL and Header Auth token are loaded; n8n/Qdrant connectivity and credential match are not checked.')
    }
    elseif ($memory.career_rag_endpoint_configured) {
        $script:Warnings.Add('RAG URL is loaded but its required Header Auth token is missing; RAG search is disabled.')
    }
    elseif ($memory.career_rag_authentication_configured) {
        $script:Warnings.Add('RAG token is loaded but its URL is missing; RAG search is disabled.')
    }
    else {
        $script:Warnings.Add('RAG search is disabled; career answers use local context only.')
    }
}
if ($null -ne $catalog -and -not $catalog.preview_enabled) {
    $script:Warnings.Add('Mini App preview is disabled; Telegram initData is required to create a test order.')
}

Write-Host "ENTROPY local demo check — $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss zzz'))"
foreach ($item in $script:Passed) { Write-Host "  PASS  $item" -ForegroundColor Green }
foreach ($item in $script:Warnings) { Write-Host "  WARN  $item" -ForegroundColor Yellow }
foreach ($item in $script:Skipped) { Write-Host "  SKIP  $item" -ForegroundColor DarkGray }
foreach ($item in $script:Failures) { Write-Host "  FAIL  $item" -ForegroundColor Red }

$hasApiContractMismatch = @(
    $script:Failures | Where-Object { $_ -match 'API contract' }
).Count -gt 0

if (-not $hasApiContractMismatch) {
    if (-not $script:BackendHealthy -and -not $script:FrontendHealthy) {
        $projectRoot = Split-Path -Parent $PSScriptRoot
        Write-Host '  NEXT  Backend и frontend недоступны. Запусти Docker Desktop, подними сервисы и повтори проверку.' -ForegroundColor Cyan
        Write-ComposeRebuildHint -ProjectRoot $projectRoot
    }
    elseif (-not $script:BackendHealthy) {
        $projectRoot = Split-Path -Parent $PSScriptRoot
        Write-Host '  NEXT  Backend/database не прошёл health check. Запусти backend и повтори проверку.' -ForegroundColor Cyan
        Write-ComposeRebuildHint -ProjectRoot $projectRoot
    }
    elseif (-not $script:FrontendHealthy) {
        $projectRoot = Split-Path -Parent $PSScriptRoot
        Write-Host '  NEXT  Frontend не отвечает на базовый URL. Запусти frontend и повтори проверку.' -ForegroundColor Cyan
        $backendUri = [uri]$BackendBaseUrl
        if ($script:BackendHealthy -and $backendUri.IsLoopback -and $backendUri.Port -eq 8765) {
            Write-Host '        Backend уже отвечает на стандартном локальном порту; запусти к нему только Vite frontend:' -ForegroundColor Cyan
            Write-Host "        Команда: Set-Location '$projectRoot\frontend'; npm.cmd run dev -- --port 5174 --strictPort" -ForegroundColor Cyan
            Write-Host '        Для Compose останови прямой backend через Ctrl+C в его окне, затем выполни команду ниже.' -ForegroundColor Cyan
        }
        Write-ComposeRebuildHint -ProjectRoot $projectRoot
    }
}

$hasOutdatedCatalog = @(
    $script:Failures | Where-Object {
        $_ -like 'Mini App catalog:*catalog is outdated or incomplete*'
    }
).Count -gt 0
$hasMissingCareerTracker = @(
    $script:Failures | Where-Object { $_ -like 'Career application tracker API:*' }
).Count -gt 0
$hasMissingCareerSummary = @(
    $script:Failures | Where-Object { $_ -like 'Career application summary API:*' }
).Count -gt 0 -and $null -ne $careerApplications
$hasMissingCareerActivity = @(
    $script:Failures | Where-Object { $_ -like 'Career application activity API:*' }
).Count -gt 0
$hasCareerProxyMismatch = @(
    $script:Failures | Where-Object { $_ -like 'Frontend career API matches backend snapshot:*' }
).Count -gt 0
$hasMissingCareerCsvImport = @(
    $script:Failures | Where-Object { $_ -like 'Career CSV import route:*' }
).Count -gt 0
$hasMissingConversationHistory = @(
    $script:Failures | Where-Object { $_ -like 'Paginated conversation history API:*' }
).Count -gt 0
$hasMissingCloudflareGuard = @(
    $script:Failures | Where-Object {
        $_ -like 'Private API blocked for Cloudflare requests:*returned HTTP * instead of 403*'
    }
).Count -gt 0
if ($hasApiContractMismatch) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  At least one API response does not match the current contract.' -ForegroundColor Cyan
    Write-Host '        Do not start another backend on the same port. First inspect which terminal owns each listener:' -ForegroundColor Cyan
    Write-Host "        powershell.exe -NoProfile -ExecutionPolicy Bypass -File '$projectRoot\scripts\inspect_local_services.ps1'" -ForegroundColor Cyan
    Write-Host '        The inspector is read-only; stop the old process with Ctrl+C in its owning PowerShell/PyCharm window.' -ForegroundColor Cyan
    Write-Host '        For direct Python, restart it with:' -ForegroundColor Cyan
    Write-Host "        Set-Location '$projectRoot'; & .\.venv\Scripts\python.exe -u app.py" -ForegroundColor Cyan
    Write-ComposeRebuildHint -ProjectRoot $projectRoot
    Write-Host '        Rerun this check after restart; it does not stop processes or change application data.' -ForegroundColor Cyan
}
if ($hasOutdatedCatalog) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  The backend process on this URL started with older catalog code.' -ForegroundColor Cyan
    Write-Host '        In the PowerShell or PyCharm window that owns that backend, press Ctrl+C.' -ForegroundColor Cyan
    Write-Host "        Then run: Set-Location '$projectRoot'; & .\.venv\Scripts\python.exe app.py" -ForegroundColor Cyan
    Write-Host '        Rerun this check afterward; do not start another process on the same port.' -ForegroundColor Cyan
}
if ($hasMissingCareerTracker) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  The backend process does not serve the new tracker API, or its database is missing migration 0003.' -ForegroundColor Cyan
    Write-ComposeRebuildHint -ProjectRoot $projectRoot
    Write-Host '        For direct Python, run Alembic upgrade head with the same .env, then stop and restart the existing app.py process.' -ForegroundColor Cyan
    Write-Host "        Command: Set-Location '$projectRoot'; & .\.venv\Scripts\python.exe -m alembic upgrade head" -ForegroundColor Cyan
    Write-Host '        Do not start a second backend on the same port; rerun this check afterward.' -ForegroundColor Cyan
}
if ($hasMissingCareerSummary) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  The career summary API is unavailable or its counts do not match the saved tracker records.' -ForegroundColor Cyan
    Write-ComposeRebuildHint -ProjectRoot $projectRoot
    Write-Host '        For direct Python, stop the existing app.py process and start it again from the project root.' -ForegroundColor Cyan
    Write-Host "        Project: $projectRoot" -ForegroundColor Cyan
    Write-Host '        This check only read the summary; it did not create or update a vacancy.' -ForegroundColor Cyan
}
if ($hasMissingCareerActivity) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  A vacancy returned by the tracker could not load its activity history; the backend may be stale or using a different database.' -ForegroundColor Cyan
    Write-ComposeRebuildHint -ProjectRoot $projectRoot
    $backendUri = [uri]$BackendBaseUrl
    $frontendUri = [uri]$FrontendBaseUrl
    if (
        $backendUri.IsLoopback -and
        $backendUri.Port -ge 8800 -and
        $frontendUri.IsLoopback
    ) {
        Write-Host "        For isolated preview on port $($backendUri.Port), stop it with Ctrl+C in its owning window, then run:" -ForegroundColor Cyan
        Write-Host "        Set-Location '$projectRoot'; powershell.exe -NoProfile -ExecutionPolicy Bypass -File '$projectRoot\scripts\start_video_preview.ps1' -Port $($backendUri.Port) -FrontendPort $($frontendUri.Port) -ReuseLatest" -ForegroundColor Cyan
    }
    Write-Host '        For direct Python, stop the existing app.py process, then run:' -ForegroundColor Cyan
    Write-Host "        Set-Location '$projectRoot'; & .\.venv\Scripts\python.exe -u app.py" -ForegroundColor Cyan
    Write-Host '        This check only read the first saved vacancy and did not modify it.' -ForegroundColor Cyan
}
if ($hasCareerProxyMismatch) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  The frontend proxy and BackendBaseUrl do not show the same career tracker data.' -ForegroundColor Cyan
    Write-Host '        For Vite, check the proxy target in frontend/vite.config.ts; the documented direct-development pair is backend 8765 + Vite 5174.' -ForegroundColor Cyan
    Write-Host '        For Docker Compose, check the published ports and confirm frontend and backend belong to the same Compose project.' -ForegroundColor Cyan
    Write-Host '        Rerun with -BackendBaseUrl and -FrontendBaseUrl pointing to a matching pair.' -ForegroundColor Cyan
    Write-Host "        Project: $projectRoot" -ForegroundColor Cyan
}
if ($hasMissingCareerCsvImport) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  The backend process does not serve the new career CSV import endpoint yet.' -ForegroundColor Cyan
    Write-ComposeRebuildHint -ProjectRoot $projectRoot
    Write-Host '        For direct Python, stop the existing app.py process, then start it again from the project root.' -ForegroundColor Cyan
    Write-Host "        Project: $projectRoot" -ForegroundColor Cyan
    Write-Host '        The check sent an empty validation request only; it did not create any vacancy.' -ForegroundColor Cyan
}
if ($hasMissingConversationHistory) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  The backend process does not serve paginated conversation history yet.' -ForegroundColor Cyan
    Write-ComposeRebuildHint -ProjectRoot $projectRoot
    Write-Host '        For direct Python: stop the existing app.py process, then start it again from the project root.' -ForegroundColor Cyan
    Write-Host "        Project: $projectRoot" -ForegroundColor Cyan
    Write-Host '        Do not start a second backend on the same port; rerun this check afterward.' -ForegroundColor Cyan
}
if ($hasMissingCloudflareGuard) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  The backend/frontend process on this URL does not enforce the Cloudflare private-API boundary.' -ForegroundColor Cyan
    Write-ComposeRebuildHint -ProjectRoot $projectRoot
    Write-Host '        For direct Python/Vite, stop the existing processes and restart them from the updated project files.' -ForegroundColor Cyan
    Write-Host "        Project: $projectRoot" -ForegroundColor Cyan
    Write-Host '        Rerun this check afterward; do not start a second backend on the same port.' -ForegroundColor Cyan
}
if ($null -ne $script:FrontendBundleMismatch) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    Write-Host '  NEXT  The production frontend bundle differs from the local frontend/dist build.' -ForegroundColor Cyan
    Write-Host '        If this URL is served by Docker Compose, rebuild only the frontend using the same Compose project and env-file options used at startup:' -ForegroundColor Cyan
    Write-ComposeRebuildHint -ProjectRoot $projectRoot -Services @('frontend')
    Write-Host '        Then rerun the check. This is a warning because another build configuration can also produce a different bundle.' -ForegroundColor Cyan
    Write-Host "        Project: $projectRoot" -ForegroundColor Cyan
}

if ($null -ne $state) {
    $modeLabel = if ($state.mode -in @('demo', 'local-demo')) { 'demo · синтетические ответы' } else { [string]$state.mode }
    $modelLabel = if ([string]::IsNullOrWhiteSpace([string]$state.model)) { 'модель не указана' } else { [string]$state.model }
    Write-Host "  INFO  Режим: $modeLabel · модель: $modelLabel"
    Write-Host "  INFO  $(@($state.conversations).Count) conversations · $(@($state.tasks).Count) tasks"
}
if ($script:FrontendHealthy) {
    $frontendModeLabel = if ($script:FrontendMode -eq 'vite-development') {
        'Vite development server · production cache headers not applicable'
    }
    else {
        'production frontend'
    }
    Write-Host "  INFO  Frontend delivery: $frontendModeLabel"
}
if ($null -ne $conversationHistory) {
    Write-Host "  INFO  History pages: $($conversationHistory.general_count) general · $($conversationHistory.career_count) career"
}
if ($null -ne $memory) {
    Write-Host "  INFO  Контекст: $($memory.general_source_count) общих источника · $($memory.career_source_count) для поиска работы"
    Write-Host "  INFO  История диалога: до $($memory.history_limit) предыдущих сообщений в контексте"
    Write-Host "  INFO  RAG career: enabled=$($memory.career_rag_enabled) · URL=$($memory.career_rag_endpoint_configured) · token=$($memory.career_rag_authentication_configured)"
}
if ($null -ne $careerApplications) {
    Write-Host "  INFO  $(@($careerApplications.applications).Count) saved career applications"
}
if ($null -ne $careerProxyComparison) {
    if ($careerProxyComparison.tracker_nonempty) {
        Write-Host "  INFO  Frontend proxy matches backend tracker: $($careerProxyComparison.compared_first_page_ids) first-page IDs compared"
    }
    else {
        Write-Host '  INFO  Frontend proxy contract matches backend; tracker is empty, so record identity could not be compared'
    }
}
if ($null -ne $careerApplicationSummary) {
    $counts = $careerApplicationSummary.status_counts
    Write-Host "  INFO  Career tracker summary: $($careerApplicationSummary.total_count) total · $($counts.applied) applied · $($counts.interview) interviews · $($counts.offer) offers"
    Write-Host "  INFO  Follow-ups: $($careerApplicationSummary.due_follow_up_count) due · $($careerApplicationSummary.upcoming_follow_up_count) in the next 7 days"
}
if ($null -ne $careerApplicationActivity) {
    Write-Host "  INFO  Career activity history: $($careerApplicationActivity.event_count) events for an existing vacancy"
}
if ($null -ne $careerCsvImport) {
    Write-Host "  INFO  CSV import route: $($careerCsvImport.available)"
}
if ($null -ne $catalog) {
    Write-Host "  INFO  $(@($catalog.products).Count) products · preview=$($catalog.preview_enabled)"
}
if ($null -ne $observability) {
    Write-Host "  INFO  $(@($observability.events).Count) recent events · $($observability.summary.orders_today) orders today"
}
foreach ($probe in $script:RagConnectivity) {
    Write-Host "  INFO  RAG $($probe.scope): connected · $($probe.result_count) matching sources"
}

if ($script:Failures.Count -gt 0) { exit 1 }
