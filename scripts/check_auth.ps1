[CmdletBinding()]
param(
    [string]$BaseUrl = '',
    [string]$ComposeEnvFile = '',
    [string]$ComposeProjectName = '',
    [ValidateRange(0, 120)][int]$BackendStartupGraceSec = 15
)

$ErrorActionPreference = 'Stop'
$ExpectedApiContractHeader = 'X-Entropy-API-Contract'
$ExpectedApiContractVersion = 5

$composeTargetExplicit = (
    -not [string]::IsNullOrWhiteSpace($ComposeEnvFile) -or
    -not [string]::IsNullOrWhiteSpace($ComposeProjectName)
)
if (-not [string]::IsNullOrWhiteSpace($BaseUrl) -and $composeTargetExplicit) {
    throw 'Choose either -BaseUrl or Compose selection options, not both.'
}

if ([string]::IsNullOrWhiteSpace($BaseUrl)) {
    $composeArgs = @('compose')
    if (-not [string]::IsNullOrWhiteSpace($ComposeProjectName)) {
        $composeArgs += @('--project-name', $ComposeProjectName)
    }
    if (-not [string]::IsNullOrWhiteSpace($ComposeEnvFile)) {
        $resolvedEnvFile = Resolve-Path -LiteralPath $ComposeEnvFile -ErrorAction Stop
        $composeArgs += @('--env-file', $resolvedEnvFile.ProviderPath)
    }
    $composeArgs += @('port', 'frontend', '8080')

    $frontendPort = $null
    if (Get-Command docker -ErrorAction SilentlyContinue) {
        $mapping = @(& docker @composeArgs 2>$null)
        $composeExitCode = $LASTEXITCODE
        if ($composeExitCode -eq 0) {
            foreach ($line in $mapping) {
                if ([string]$line -match ':(\d+)\s*$') {
                    $candidatePort = [int]$Matches[1]
                    if ($candidatePort -ge 1 -and $candidatePort -le 65535) {
                        $frontendPort = $candidatePort
                        break
                    }
                }
            }
        }
    }

    if ($null -ne $frontendPort) {
        $BaseUrl = "http://127.0.0.1:$frontendPort"
        Write-Host "Using Compose frontend port $frontendPort."
    }
    elseif ($composeTargetExplicit) {
        throw 'Could not resolve the frontend port for the selected Compose project. Check that the project is running and that the env-file/project name match its startup options.'
    }
    else {
        $BaseUrl = 'http://127.0.0.1:5174'
        Write-Host 'No default Compose frontend found; trying direct Vite on port 5174.'
    }
}

try {
    $baseUri = [Uri]$BaseUrl
}
catch {
    throw 'BaseUrl must be a valid local HTTP or HTTPS origin.'
}

if (
    $baseUri.Scheme -notin @('http', 'https') -or
    -not $baseUri.IsLoopback -or
    -not [string]::IsNullOrEmpty($baseUri.UserInfo) -or
    -not [string]::IsNullOrEmpty($baseUri.Query) -or
    -not [string]::IsNullOrEmpty($baseUri.Fragment) -or
    $baseUri.AbsolutePath -ne '/'
) {
    throw 'Credentials are accepted only for a loopback HTTP/HTTPS origin such as http://127.0.0.1:8786.'
}

$script:SupportsNoProxy = $PSVersionTable.PSVersion -ge [Version]'6.0'
if (-not $script:SupportsNoProxy) {
    $defaultProxy = [System.Net.WebRequest]::DefaultWebProxy
    if ($null -ne $defaultProxy -and -not $defaultProxy.IsBypassed($baseUri)) {
        throw 'The configured system proxy does not bypass this loopback address. Use PowerShell 6+ or adjust the local proxy bypass before entering credentials.'
    }
}

$origin = $baseUri.GetLeftPart([UriPartial]::Authority)
$sessionUri = "$origin/api/auth/session"
$privateUri = "$origin/api/state"
$loginUri = "$origin/api/auth/login"
$logoutUri = "$origin/api/auth/logout"
$webSession = [Microsoft.PowerShell.Commands.WebRequestSession]::new()
Write-Host "Frontend target: $BaseUrl"

function Invoke-LoopbackWebRequest {
    param([Parameter(Mandatory = $true)][hashtable]$RequestParameters)

    $RequestParameters['MaximumRedirection'] = 0
    if ($script:SupportsNoProxy) {
        $RequestParameters['NoProxy'] = $true
    }
    Invoke-WebRequest @RequestParameters
}

function Convert-ResponseJson {
    param([Parameter(Mandatory = $true)]$Response)

    try {
        return ConvertFrom-Json -InputObject $Response.Content -ErrorAction Stop
    }
    catch {
        throw 'The authentication endpoint returned invalid JSON.'
    }
}

function Get-HttpErrorStatusCode {
    param([Parameter(Mandatory = $true)]$ErrorRecord)

    $response = $ErrorRecord.Exception.Response
    if ($null -eq $response -or $null -eq $response.StatusCode) {
        return $null
    }
    try {
        return [int]$response.StatusCode
    }
    catch {
        return $null
    }
}

function Invoke-AuthSessionWithStartupGrace {
    param(
        [Parameter(Mandatory = $true)][string]$Uri,
        [Parameter(Mandatory = $true)]$WebSession,
        [Parameter(Mandatory = $true)][ValidateRange(0, 120)][int]$GraceSec
    )

    $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
    $attempt = 0
    $hasAttempted = $false
    $hasReportedWait = $false
    while ($true) {
        $remainingMs = ($GraceSec * 1000) - $stopwatch.ElapsedMilliseconds
        if ($hasAttempted -and $GraceSec -gt 0 -and $remainingMs -lt 1000) {
            throw "Could not reach the local Entropy authentication endpoint within $GraceSec seconds. Start Compose or Vite and run this check again."
        }

        $attempt++
        $timeoutSec = if ($GraceSec -eq 0) { 8 } else { [Math]::Min(3, [Math]::Max(1, [int][Math]::Floor($remainingMs / 1000))) }
        $hasAttempted = $true

        try {
            return Invoke-LoopbackWebRequest -RequestParameters @{
                Uri = $Uri
                UseBasicParsing = $true
                TimeoutSec = [int]$timeoutSec
                WebSession = $WebSession
            }
        }
        catch {
            $status = Get-HttpErrorStatusCode -ErrorRecord $_
            $transientHttpFailure = $null -ne $status -and $status -in @(502, 503, 504)
            $connectionFailure = $null -eq $status
            if (-not $transientHttpFailure -and -not $connectionFailure) {
                if ($null -ne $status) {
                    throw "Authentication session endpoint returned HTTP $status."
                }
                throw "Could not reach the local Entropy frontend at $BaseUrl. Start Compose or Vite and run this check again."
            }

            $remainingMs = ($GraceSec * 1000) - $stopwatch.ElapsedMilliseconds
            if ($GraceSec -le 0 -or $remainingMs -lt 1000) {
                if ($transientHttpFailure) {
                    throw "Authentication session endpoint remained temporarily unavailable (HTTP $status) after $GraceSec seconds. Start Compose or Vite and run this check again."
                }
                throw "Could not reach the local Entropy frontend at $BaseUrl. Start Compose or Vite and run this check again."
            }

            if (-not $hasReportedWait) {
                Write-Host "WAIT Auth session endpoint is starting; retrying for up to $GraceSec seconds." -ForegroundColor DarkYellow
                $hasReportedWait = $true
            }
            Start-Sleep -Milliseconds ([Math]::Min(500, $remainingMs))
        }
    }
}

$initialResponse = Invoke-AuthSessionWithStartupGrace -Uri $sessionUri -WebSession $webSession -GraceSec $BackendStartupGraceSec
$contractVersion = [string]$initialResponse.Headers[$ExpectedApiContractHeader]
if ($contractVersion -ne [string]$ExpectedApiContractVersion) {
    throw "Authentication endpoint API contract is '$contractVersion'; expected '$ExpectedApiContractVersion'. Restart the backend from this checkout."
}
$initial = Convert-ResponseJson -Response $initialResponse
if ($initial.auth_enabled -isnot [bool] -or $initial.authenticated -isnot [bool]) {
    throw 'Authentication endpoint is missing its status fields.'
}
if (-not $initial.auth_enabled) {
    throw 'Password authentication is disabled on this backend. Enable it before running this check.'
}

try {
    $anonymousResponse = Invoke-LoopbackWebRequest -RequestParameters @{
        Uri = $privateUri
        UseBasicParsing = $true
        TimeoutSec = 8
        WebSession = $webSession
    }
    $anonymousStatus = [int]$anonymousResponse.StatusCode
}
catch {
    $anonymousStatus = Get-HttpErrorStatusCode -ErrorRecord $_
    if ($null -eq $anonymousStatus) {
        throw 'Could not verify that the private API rejects an anonymous request.'
    }
}
if ($anonymousStatus -ne 401) {
    throw "An unauthenticated request to the private API returned HTTP $anonymousStatus; expected 401."
}
Write-Host 'PASS Anonymous requests are rejected by the private API.' -ForegroundColor Green

$credential = Get-Credential -Message 'Enter a local Entropy account. The password is sent only to this loopback address.'
if ($null -eq $credential) {
    throw 'No credentials were entered.'
}

$loginBody = $null
$password = $null
$networkCredential = $null
$loginSucceeded = $false
try {
    $networkCredential = $credential.GetNetworkCredential()
    $password = $networkCredential.Password
    $loginBody = @{
        username = $credential.UserName
        password = $password
    } | ConvertTo-Json -Compress

    try {
        $loginResponse = Invoke-LoopbackWebRequest -RequestParameters @{
            Uri = $loginUri
            Method = 'Post'
            ContentType = 'application/json; charset=utf-8'
            Headers = @{ Origin = $origin }
            Body = $loginBody
            UseBasicParsing = $true
            TimeoutSec = 8
            WebSession = $webSession
        }
    }
    catch {
        $status = Get-HttpErrorStatusCode -ErrorRecord $_
        if ($status -eq 401) {
            throw 'Login was rejected. Check the username and password; repeated attempts may be rate limited.'
        }
        if ($status -eq 429) {
            throw 'Login is rate limited. Wait 15 minutes before trying again.'
        }
        if ($null -ne $status) {
            throw "The local login endpoint returned HTTP $status."
        }
        throw 'Could not reach the local login endpoint.'
    }

    $loginPayload = Convert-ResponseJson -Response $loginResponse
    if ($loginPayload.authenticated -isnot [bool] -or -not $loginPayload.authenticated -or $null -eq $loginPayload.user.id) {
        throw 'The login endpoint did not establish an authenticated session.'
    }
    $loginSucceeded = $true

    $cookieHeader = [string]$loginResponse.Headers['Set-Cookie']
    if ($cookieHeader -notmatch '(?i)(^|[,;\s])HttpOnly([,;\s]|$)' -or $cookieHeader -notmatch '(?i)SameSite=Strict') {
        throw 'The login cookie is missing HttpOnly or SameSite=Strict.'
    }
    if ($baseUri.Scheme -eq 'https' -and $cookieHeader -notmatch '(?i)(^|[,;\s])Secure([,;\s]|$)') {
        throw 'HTTPS login did not set the Secure cookie attribute.'
    }

    $authenticatedResponse = Invoke-LoopbackWebRequest -RequestParameters @{
        Uri = $sessionUri
        UseBasicParsing = $true
        TimeoutSec = 8
        WebSession = $webSession
    }
    $authenticatedPayload = Convert-ResponseJson -Response $authenticatedResponse
    if (-not $authenticatedPayload.authenticated -or $authenticatedPayload.user.id -ne $loginPayload.user.id) {
        throw 'The session cookie did not authenticate the same account that logged in.'
    }
    Write-Host 'PASS Login creates a protected, account-bound session.' -ForegroundColor Green

    $logoutResponse = Invoke-LoopbackWebRequest -RequestParameters @{
        Uri = $logoutUri
        Method = 'Post'
        Headers = @{ Origin = $origin }
        UseBasicParsing = $true
        TimeoutSec = 8
        WebSession = $webSession
    }
    $logoutPayload = Convert-ResponseJson -Response $logoutResponse
    if ($logoutPayload.authenticated -isnot [bool] -or $logoutPayload.authenticated) {
        throw 'Logout did not report an anonymous session.'
    }
    $loginSucceeded = $false

    $afterLogoutResponse = Invoke-LoopbackWebRequest -RequestParameters @{
        Uri = $sessionUri
        UseBasicParsing = $true
        TimeoutSec = 8
        WebSession = $webSession
    }
    $afterLogout = Convert-ResponseJson -Response $afterLogoutResponse
    if ($afterLogout.authenticated) {
        throw 'The session remained authenticated after logout.'
    }
    Write-Host 'PASS Logout revokes the session.' -ForegroundColor Green
    Write-Host 'Authentication smoke check passed. No workspace or career records were created or changed; the test session was revoked.' -ForegroundColor Green
}
finally {
    # Do not leave a session behind if an assertion after login fails.
    if ($loginSucceeded) {
        try {
            $null = Invoke-LoopbackWebRequest -RequestParameters @{
                Uri = $logoutUri
                Method = 'Post'
                Headers = @{ Origin = $origin }
                UseBasicParsing = $true
                TimeoutSec = 5
                WebSession = $webSession
            }
        }
        catch {
            Write-Warning 'Automatic logout could not be confirmed; treat the temporary session as valid until its configured expiry and log out explicitly when the service is reachable.'
        }
    }
    $loginBody = $null
    $password = $null
    $networkCredential = $null
    $credential = $null
    $webSession = $null
}
