$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$smokeScript = Join-Path $projectRoot 'scripts\check_auth.ps1'
$mockNames = @('Get-Credential', 'Invoke-WebRequest', 'docker')
$previousFunctions = @{}
foreach ($name in $mockNames) {
    $previousFunctions[$name] = Get-Item "Function:\global:$name" -ErrorAction SilentlyContinue
}

$global:EntropyAuthSmoke = [pscustomobject]@{
    Enabled = $true
    Authenticated = $false
    RejectLogin = $false
    ApiUnavailable = $false
    TransientUnavailableResponses = 0
    TransientConnectionFailures = 0
    SessionStatusCode = 0
    ContractVersion = '5'
    PromptCount = 0
    RequestCount = 0
    ComposeLookupCalls = 0
    ComposeMapping = '127.0.0.1:5187'
    ExpectedComposeArgs = @('compose', 'port', 'frontend', '8080')
    RequestUris = [System.Collections.Generic.List[string]]::new()
    LoginBody = $null
    Origins = [System.Collections.Generic.List[string]]::new()
    NoProxyRequests = 0
    RedirectFollowingRequests = 0
}
$global:EntropyAuthSmokeCredential = [pscredential]::new(
    'qa-user',
    (ConvertTo-SecureString 'synthetic-only-passphrase' -AsPlainText -Force)
)

try {
    function global:Get-Credential {
        param([string]$Message)
        $global:EntropyAuthSmoke.PromptCount++
        return $global:EntropyAuthSmokeCredential
    }

    function global:docker {
        $global:EntropyAuthSmoke.ComposeLookupCalls++
        if (($args -join ' ') -ne ($global:EntropyAuthSmoke.ExpectedComposeArgs -join ' ')) {
            throw "Unexpected Docker command in auth smoke test: $args"
        }
        if ([string]::IsNullOrWhiteSpace($global:EntropyAuthSmoke.ComposeMapping)) {
            $global:LASTEXITCODE = 1
            return
        }
        $global:LASTEXITCODE = 0
        return $global:EntropyAuthSmoke.ComposeMapping
    }

    function global:Invoke-WebRequest {
        param(
            [string]$Uri,
            [string]$Method = 'Get',
            [string]$ContentType,
            [hashtable]$Headers,
            [string]$Body,
            [switch]$UseBasicParsing,
            [switch]$NoProxy,
            [int]$MaximumRedirection = 5,
            [int]$TimeoutSec,
            [Microsoft.PowerShell.Commands.WebRequestSession]$WebSession
        )

        $global:EntropyAuthSmoke.RequestCount++
        $global:EntropyAuthSmoke.RequestUris.Add($Uri)
        if ($NoProxy) {
            $global:EntropyAuthSmoke.NoProxyRequests++
        }
        if ($MaximumRedirection -ne 0) {
            $global:EntropyAuthSmoke.RedirectFollowingRequests++
        }
        if ($null -ne $Headers -and $Headers.ContainsKey('Origin')) {
            $global:EntropyAuthSmoke.Origins.Add([string]$Headers['Origin'])
        }

        if ($global:EntropyAuthSmoke.ApiUnavailable -and $Uri -match '/api/auth/session$') {
            throw 'Synthetic backend is offline.'
        }
        if ($Uri -match '/api/auth/session$' -and $global:EntropyAuthSmoke.TransientConnectionFailures -gt 0) {
            $global:EntropyAuthSmoke.TransientConnectionFailures--
            throw 'Synthetic temporary connection failure.'
        }
        if ($global:EntropyAuthSmoke.TransientUnavailableResponses -gt 0 -and $Uri -match '/api/auth/session$') {
            $global:EntropyAuthSmoke.TransientUnavailableResponses--
            $exception = [InvalidOperationException]::new('Synthetic temporary gateway response.')
            $exception | Add-Member -MemberType NoteProperty -Name Response -Value ([pscustomobject]@{ StatusCode = 503 })
            throw $exception
        }
        if ($Uri -match '/api/auth/session$' -and $global:EntropyAuthSmoke.SessionStatusCode -gt 0) {
            $exception = [InvalidOperationException]::new('Synthetic non-transient HTTP response.')
            $exception | Add-Member -MemberType NoteProperty -Name Response -Value ([pscustomobject]@{ StatusCode = $global:EntropyAuthSmoke.SessionStatusCode })
            throw $exception
        }

        $responseHeaders = @{ 'X-Entropy-API-Contract' = $global:EntropyAuthSmoke.ContractVersion }
        if ($Uri -match '/api/auth/session$') {
            $user = if ($global:EntropyAuthSmoke.Authenticated) {
                @{ id = 'synthetic-user'; username = 'qa-user'; is_admin = $true; skills = @() }
            }
            else { $null }
            $payload = @{
                auth_enabled = $global:EntropyAuthSmoke.Enabled
                authenticated = $global:EntropyAuthSmoke.Authenticated
                user = $user
            }
            return [pscustomobject]@{
                StatusCode = 200
                Headers = $responseHeaders
                Content = ConvertTo-Json -InputObject $payload -Compress
            }
        }

        if ($Uri -match '/api/state$') {
            $statusCode = if ($global:EntropyAuthSmoke.Authenticated) { 200 } else { 401 }
            return [pscustomobject]@{ StatusCode = $statusCode; Headers = $responseHeaders; Content = '{}' }
        }

        if ($Uri -match '/api/auth/login$' -and $Method -eq 'Post') {
            $global:EntropyAuthSmoke.LoginBody = ConvertFrom-Json -InputObject $Body
            if ($global:EntropyAuthSmoke.RejectLogin) {
                $exception = [InvalidOperationException]::new('Synthetic unauthorized response.')
                $exception | Add-Member -MemberType NoteProperty -Name Response -Value ([pscustomobject]@{ StatusCode = 401 })
                throw $exception
            }
            if ($global:EntropyAuthSmoke.LoginBody.password -ne 'synthetic-only-passphrase') {
                throw 'The synthetic request did not contain the expected test-only password.'
            }
            $global:EntropyAuthSmoke.Authenticated = $true
            $responseHeaders['Set-Cookie'] = 'entropy_session=synthetic; Path=/; HttpOnly; SameSite=Strict; Max-Age=604800'
            return [pscustomobject]@{
                StatusCode = 200
                Headers = $responseHeaders
                Content = '{"authenticated":true,"user":{"id":"synthetic-user","username":"qa-user"}}'
            }
        }

        if ($Uri -match '/api/auth/logout$' -and $Method -eq 'Post') {
            $global:EntropyAuthSmoke.Authenticated = $false
            return [pscustomobject]@{
                StatusCode = 200
                Headers = $responseHeaders
                Content = '{"authenticated":false}'
            }
        }

        throw "Unexpected synthetic request: $Method $Uri"
    }

    $output = (& $smokeScript *>&1 | Out-String)
    foreach ($expected in @(
        'PASS Anonymous requests are rejected',
        'PASS Login creates a protected, account-bound session',
        'PASS Logout revokes the session',
        'Authentication smoke check passed'
    )) {
        if ($output -notlike "*$expected*") {
            throw "Expected authentication smoke output to include '$expected'."
        }
    }
    if ($output -like '*synthetic-only-passphrase*' -or $global:EntropyAuthSmoke.PromptCount -ne 1) {
        throw 'The smoke check exposed the synthetic password or prompted an unexpected number of times.'
    }
    if ($global:EntropyAuthSmoke.LoginBody.username -ne 'qa-user') {
        throw 'The smoke check did not use the credential username.'
    }
    if ($global:EntropyAuthSmoke.ComposeLookupCalls -ne 1 -or @($global:EntropyAuthSmoke.RequestUris | Where-Object { $_ -notlike 'http://127.0.0.1:5187/*' }).Count -ne 0) {
        throw 'The smoke check did not automatically use the running Compose frontend port.'
    }
    if ($PSVersionTable.PSVersion -ge [Version]'6.0' -and $global:EntropyAuthSmoke.NoProxyRequests -ne $global:EntropyAuthSmoke.RequestCount) {
        throw 'PowerShell 6+ did not explicitly bypass the configured proxy for every request.'
    }
    if ($global:EntropyAuthSmoke.RedirectFollowingRequests -ne 0) {
        throw 'The local auth smoke check allowed a request to follow an HTTP redirect.'
    }
    if ($global:EntropyAuthSmoke.Origins.Count -ne 2 -or @($global:EntropyAuthSmoke.Origins | Select-Object -Unique).Count -ne 1) {
        throw 'Login and logout did not use the same local Origin.'
    }
    Write-Output 'PASS authentication smoke check covers anonymous access, login, cookie session, logout, and output redaction.'

    $beforeStartupPromptCount = $global:EntropyAuthSmoke.PromptCount
    $global:EntropyAuthSmoke.TransientUnavailableResponses = 2
    $startupOutput = (& $smokeScript -BaseUrl 'http://127.0.0.1:18888' *>&1 | Out-String)
    if ($startupOutput -notlike '*WAIT Auth session endpoint is starting*' -or $startupOutput -notlike '*Authentication smoke check passed*' -or $global:EntropyAuthSmoke.TransientUnavailableResponses -ne 0 -or $global:EntropyAuthSmoke.PromptCount -ne ($beforeStartupPromptCount + 1)) {
        throw 'The auth smoke check did not retry transient startup responses before prompting and completing the check.'
    }
    Write-Output 'PASS transient gateway responses during startup are retried before asking for credentials.'

    $beforeConnectionPromptCount = $global:EntropyAuthSmoke.PromptCount
    $global:EntropyAuthSmoke.TransientConnectionFailures = 2
    $connectionStartupOutput = (& $smokeScript -BaseUrl 'http://127.0.0.1:18888' *>&1 | Out-String)
    if ($connectionStartupOutput -notlike '*WAIT Auth session endpoint is starting*' -or $connectionStartupOutput -notlike '*Authentication smoke check passed*' -or $global:EntropyAuthSmoke.TransientConnectionFailures -ne 0 -or $global:EntropyAuthSmoke.PromptCount -ne ($beforeConnectionPromptCount + 1)) {
        throw 'The auth smoke check did not retry connection failures before prompting and completing the check.'
    }
    Write-Output 'PASS connection failures during startup are retried before asking for credentials.'

    $beforeBadStatusRequestCount = $global:EntropyAuthSmoke.RequestCount
    $beforeBadStatusPromptCount = $global:EntropyAuthSmoke.PromptCount
    $global:EntropyAuthSmoke.SessionStatusCode = 403
    $badSessionStatusMessage = ''
    try {
        $null = & $smokeScript -BaseUrl 'http://127.0.0.1:18888'
    }
    catch {
        $badSessionStatusMessage = $_.Exception.Message
    }
    $global:EntropyAuthSmoke.SessionStatusCode = 0
    if ($badSessionStatusMessage -notlike '*HTTP 403*' -or $global:EntropyAuthSmoke.RequestCount -ne ($beforeBadStatusRequestCount + 1) -or $global:EntropyAuthSmoke.PromptCount -ne $beforeBadStatusPromptCount) {
        throw 'A non-transient auth-session response was retried or reached the credential prompt.'
    }
    Write-Output 'PASS non-transient auth-session HTTP errors fail immediately before prompting.'

    $beforeOldContractRequestCount = $global:EntropyAuthSmoke.RequestCount
    $beforeOldContractPromptCount = $global:EntropyAuthSmoke.PromptCount
    $global:EntropyAuthSmoke.ContractVersion = '4'
    $oldContractMessage = ''
    try {
        $null = & $smokeScript -BaseUrl 'http://127.0.0.1:18888'
    }
    catch {
        $oldContractMessage = $_.Exception.Message
    }
    $global:EntropyAuthSmoke.ContractVersion = '5'
    if ($oldContractMessage -notlike '*API contract is*' -or $global:EntropyAuthSmoke.RequestCount -ne ($beforeOldContractRequestCount + 1) -or $global:EntropyAuthSmoke.PromptCount -ne $beforeOldContractPromptCount) {
        throw 'An outdated auth API contract was retried or reached the credential prompt.'
    }
    Write-Output 'PASS an outdated auth API contract fails immediately before prompting.'

    $customEnvFile = (Resolve-Path -LiteralPath '.env.docker.example').ProviderPath
    $global:EntropyAuthSmoke.ExpectedComposeArgs = @(
        'compose', '--project-name', 'auth-smoke-qa', '--env-file', $customEnvFile,
        'port', 'frontend', '8080'
    )
    $beforeCustomTargetRequestCount = $global:EntropyAuthSmoke.RequestCount
    $customTargetOutput = (& $smokeScript -ComposeProjectName 'auth-smoke-qa' -ComposeEnvFile '.env.docker.example' *>&1 | Out-String)
    $global:EntropyAuthSmoke.ExpectedComposeArgs = @('compose', 'port', 'frontend', '8080')
    if ($customTargetOutput -notlike '*Using Compose frontend port 5187*' -or @($global:EntropyAuthSmoke.RequestUris | Select-Object -Skip $beforeCustomTargetRequestCount | Where-Object { $_ -notlike 'http://127.0.0.1:5187/*' }).Count -ne 0) {
        throw 'The smoke check did not target the explicitly selected Compose project and env-file.'
    }
    Write-Output 'PASS explicit Compose project and env-file select the intended local frontend.'

    $global:EntropyAuthSmoke.ComposeMapping = ''
    $beforeViteRequestCount = $global:EntropyAuthSmoke.RequestCount
    $viteOutput = (& $smokeScript *>&1 | Out-String)
    if ($viteOutput -notlike '*direct Vite on port 5174*' -or @($global:EntropyAuthSmoke.RequestUris | Select-Object -Skip $beforeViteRequestCount | Where-Object { $_ -notlike 'http://127.0.0.1:5174/*' }).Count -ne 0) {
        throw 'The smoke check did not fall back to the documented direct Vite port when Compose was unavailable.'
    }
    $global:EntropyAuthSmoke.ComposeMapping = '127.0.0.1:5187'
    Write-Output 'PASS missing Compose mapping falls back to the direct Vite port.'

    $beforeRemoteRequestCount = $global:EntropyAuthSmoke.RequestCount
    $beforeRemotePromptCount = $global:EntropyAuthSmoke.PromptCount
    $remoteRejected = $false
    try {
        $null = & $smokeScript -BaseUrl 'https://example.invalid'
    }
    catch {
        $remoteRejected = $_.Exception.Message -like '*loopback*'
    }
    if (-not $remoteRejected -or $global:EntropyAuthSmoke.RequestCount -ne $beforeRemoteRequestCount -or $global:EntropyAuthSmoke.PromptCount -ne $beforeRemotePromptCount) {
        throw 'A remote URL was not rejected before credentials or HTTP requests were used.'
    }
    Write-Output 'PASS remote origins are rejected before any credential prompt or request.'

    $beforeOfflinePromptCount = $global:EntropyAuthSmoke.PromptCount
    $beforeOfflineRequestCount = $global:EntropyAuthSmoke.RequestCount
    $global:EntropyAuthSmoke.ApiUnavailable = $true
    $offlineRejected = $false
    try {
        $null = & $smokeScript -BaseUrl 'http://127.0.0.1:18888' -BackendStartupGraceSec 0
    }
    catch {
        $offlineRejected = $_.Exception.Message -like '*Could not reach the local Entropy frontend*'
    }
    $global:EntropyAuthSmoke.ApiUnavailable = $false
    if (-not $offlineRejected -or $global:EntropyAuthSmoke.PromptCount -ne $beforeOfflinePromptCount -or $global:EntropyAuthSmoke.RequestCount -ne ($beforeOfflineRequestCount + 1)) {
        throw 'The smoke check prompted for credentials before confirming the local auth endpoint is reachable.'
    }
    Write-Output 'PASS an unavailable local backend is detected before prompting for credentials.'

    $global:EntropyAuthSmoke.Enabled = $false
    $beforeDisabledPromptCount = $global:EntropyAuthSmoke.PromptCount
    $disabledRejected = $false
    try {
        $null = & $smokeScript -BaseUrl 'http://127.0.0.1:18888'
    }
    catch {
        $disabledRejected = $_.Exception.Message -like '*authentication is disabled*'
    }
    if (-not $disabledRejected -or $global:EntropyAuthSmoke.PromptCount -ne $beforeDisabledPromptCount) {
        throw 'Disabled authentication did not stop before prompting for credentials.'
    }
    Write-Output 'PASS disabled authentication is detected without asking for a password.'

    $global:EntropyAuthSmoke.Enabled = $true
    $global:EntropyAuthSmoke.RejectLogin = $true
    $beforeRejectedPromptCount = $global:EntropyAuthSmoke.PromptCount
    $badCredentialMessage = ''
    try {
        $null = & $smokeScript -BaseUrl 'http://127.0.0.1:18888'
    }
    catch {
        $badCredentialMessage = $_.Exception.Message
    }
    $global:EntropyAuthSmoke.RejectLogin = $false
    if ($badCredentialMessage -notlike '*Login was rejected*' -or $badCredentialMessage -like '*synthetic-only-passphrase*' -or $global:EntropyAuthSmoke.PromptCount -ne ($beforeRejectedPromptCount + 1)) {
        throw 'Rejected credentials were not handled with a safe, non-secret error.'
    }
    Write-Output 'PASS rejected credentials produce a safe error and no successful-login result.'
}
finally {
    foreach ($name in $mockNames) {
        if ($null -ne $previousFunctions[$name]) {
            Set-Item "Function:\global:$name" $previousFunctions[$name].ScriptBlock
        }
        else {
            Remove-Item "Function:\global:$name" -ErrorAction SilentlyContinue
        }
    }
    $global:EntropyAuthSmoke = $null
    $global:EntropyAuthSmokeCredential = $null
}
