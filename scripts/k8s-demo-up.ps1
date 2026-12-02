param(
  [int]$LocalPort = 5174,
  [switch]$SkipPortForward
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$manifestRoot = Join-Path $projectRoot 'k8s\demo'
Set-Location $projectRoot

function Invoke-NativeCapture {
  param(
    [Parameter(Mandatory = $true)][string]$Command,
    [Parameter(Mandatory = $true)][string[]]$Arguments,
    [switch]$CaptureErrors
  )

  $previousErrorActionPreference = $ErrorActionPreference
  try {
    $ErrorActionPreference = 'Continue'
    if ($CaptureErrors) {
      $output = @(& $Command @Arguments 2>&1)
    } else {
      $output = @(& $Command @Arguments 2>$null)
    }
    $exitCode = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $previousErrorActionPreference
  }

  return [pscustomobject]@{ Output = @($output); ExitCode = $exitCode }
}

foreach ($tool in @('docker', 'kubectl')) {
  if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
    throw "'$tool' is not installed or is not available on PATH. Install/start Docker Desktop first."
  }
}

$contextResult = Invoke-NativeCapture -Command 'kubectl' -Arguments @('config', 'current-context')
$contextOutput = $contextResult.Output
$contextExitCode = $contextResult.ExitCode
$context = (@($contextOutput) -join [Environment]::NewLine).Trim()
if ($contextExitCode -ne 0 -or $context -ne 'docker-desktop') {
  throw "Kubernetes context is '$context'. In Docker Desktop, create/enable its local Kubernetes cluster, then retry when kubectl context is 'docker-desktop'."
}

$dockerInfoResult = Invoke-NativeCapture -Command 'docker' -Arguments @('info', '--format', '{{.OSType}}')
$containerOsOutput = $dockerInfoResult.Output
$dockerInfoExitCode = $dockerInfoResult.ExitCode
$containerOs = (@($containerOsOutput) -join [Environment]::NewLine).Trim()
if ($dockerInfoExitCode -ne 0 -or $containerOs -ne 'linux') {
  throw 'Docker Desktop must be running in Linux container mode.'
}

$clusterResult = Invoke-NativeCapture -Command 'kubectl' -Arguments @('get', 'nodes', '--no-headers')
$clusterOutput = $clusterResult.Output
$clusterExitCode = $clusterResult.ExitCode
if ($clusterExitCode -ne 0) {
  throw "Could not reach the Kubernetes API through context 'docker-desktop'. Start Docker Desktop Kubernetes, wait for it to become ready, then retry."
}
if (-not @($clusterOutput | Where-Object { $_ -match '\sReady\s' }).Count) {
  throw "Kubernetes API responded, but no node is Ready in context 'docker-desktop'. Wait for Docker Desktop Kubernetes to become ready, then retry."
}

$manifestResult = Invoke-NativeCapture -Command 'kubectl' -Arguments @('kustomize', $manifestRoot) -CaptureErrors
$manifestOutput = $manifestResult.Output
$manifestExitCode = $manifestResult.ExitCode
if ($manifestExitCode -ne 0 -or -not $manifestOutput.Count) {
  $manifestDetails = (@($manifestOutput | Select-Object -Last 8) -join [Environment]::NewLine).Trim()
  if (-not $manifestDetails) {
    $manifestDetails = 'kubectl returned no rendered resources.'
  }
  throw "Could not render the Kubernetes demo manifests before deployment: $manifestDetails"
}

if ($LocalPort -lt 1 -or $LocalPort -gt 65535) {
  throw 'LocalPort must be between 1 and 65535.'
}

if (-not $SkipPortForward) {
  $listener = Get-NetTCPConnection -State Listen -LocalPort $LocalPort -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($listener) {
    throw "Local port $LocalPort is busy. Stop the Vite frontend, or rerun with -LocalPort 5175."
  }
}

function Invoke-CheckedNative {
  param(
    [Parameter(Mandatory = $true)][string]$Command,
    [Parameter(Mandatory = $true)][string[]]$Arguments
  )

  $previousErrorActionPreference = $ErrorActionPreference
  try {
    $ErrorActionPreference = 'Continue'
    & $Command @Arguments
    $exitCode = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $previousErrorActionPreference
  }
  if ($exitCode -ne 0) {
    throw "$Command failed with exit code $exitCode."
  }
}

Invoke-CheckedNative -Command 'docker' -Arguments @('build', '-f', 'Dockerfile.backend', '-t', 'entropy/backend:local', '.')
Invoke-CheckedNative -Command 'docker' -Arguments @('build', '-f', 'Dockerfile.frontend', '-t', 'entropy/frontend:local', '.')

Invoke-CheckedNative -Command 'kubectl' -Arguments @('apply', '-f', (Join-Path $manifestRoot '00-namespace.yaml'))

$secretResult = Invoke-NativeCapture -Command 'kubectl' -Arguments @('get', 'secret', 'entropy-demo-db', '--namespace', 'entropy-demo')
if ($secretResult.ExitCode -ne 0) {
  $claimResult = Invoke-NativeCapture -Command 'kubectl' -Arguments @('get', 'pvc', 'postgres-data-postgres-0', '--namespace', 'entropy-demo', '--ignore-not-found', '--output=name')
  $existingClaim = $claimResult.Output
  if ($claimResult.ExitCode -ne 0) {
    throw 'Could not verify the demo PostgreSQL volume state. No database Secret was created.'
  }
  if ($existingClaim) {
    throw 'The entropy-demo-db Secret is missing while the PostgreSQL volume still exists. Restore the original Secret before starting the demo; generating a new password would not unlock this database.'
  }

  $randomBytes = New-Object byte[] 32
  $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  try {
    $random.GetBytes($randomBytes)
  } finally {
    $random.Dispose()
  }
  $password = -join ($randomBytes | ForEach-Object { $_.ToString('x2') })
  $secretJson = [ordered]@{
    apiVersion = 'v1'
    kind = 'Secret'
    metadata = @{
      name = 'entropy-demo-db'
      namespace = 'entropy-demo'
    }
    type = 'Opaque'
    data = @{
      username = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('entropy_demo'))
      password = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($password))
    }
  } | ConvertTo-Json -Depth 5 -Compress
  $previousErrorActionPreference = $ErrorActionPreference
  try {
    $ErrorActionPreference = 'Continue'
    $secretJson | & kubectl apply --filename -
    $secretApplyExitCode = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $previousErrorActionPreference
  }
  if ($secretApplyExitCode -ne 0) {
    throw 'Could not create the local demo database Secret.'
  }
  $secretJson = $null
  $password = $null
  $randomBytes = $null
}

Invoke-CheckedNative -Command 'kubectl' -Arguments @('apply', '-f', (Join-Path $manifestRoot '10-config.yaml'))
Invoke-CheckedNative -Command 'kubectl' -Arguments @('apply', '-f', (Join-Path $manifestRoot '20-postgres.yaml'))
Invoke-CheckedNative -Command 'kubectl' -Arguments @('rollout', 'status', 'statefulset/postgres', '--namespace', 'entropy-demo', '--timeout=240s')

Invoke-CheckedNative -Command 'kubectl' -Arguments @('delete', 'job', 'entropy-migrate', '--namespace', 'entropy-demo', '--ignore-not-found=true')
Invoke-CheckedNative -Command 'kubectl' -Arguments @('apply', '-f', (Join-Path $manifestRoot '30-migration-job.yaml'))
try {
  Invoke-CheckedNative -Command 'kubectl' -Arguments @('wait', '--for=condition=complete', 'job/entropy-migrate', '--namespace', 'entropy-demo', '--timeout=240s')
} catch {
  $waitError = $_
  Write-Warning 'The migration Job did not complete. Recent logs follow to help diagnose the failure:'
  $logsResult = Invoke-NativeCapture -Command 'kubectl' -Arguments @('logs', 'job/entropy-migrate', '--namespace', 'entropy-demo', '--all-containers=true', '--tail=100') -CaptureErrors
  $logsResult.Output | ForEach-Object { Write-Host $_ }
  if ($logsResult.ExitCode -ne 0) {
    Write-Warning 'Migration logs are not available yet; inspect the Job and its Pods with kubectl.'
  }
  throw $waitError
}

Invoke-CheckedNative -Command 'kubectl' -Arguments @('apply', '-f', (Join-Path $manifestRoot '40-backend.yaml'))
Invoke-CheckedNative -Command 'kubectl' -Arguments @('apply', '-f', (Join-Path $manifestRoot '50-frontend.yaml'))
Invoke-CheckedNative -Command 'kubectl' -Arguments @('rollout', 'restart', 'deployment/entropy-backend', '--namespace', 'entropy-demo')
Invoke-CheckedNative -Command 'kubectl' -Arguments @('rollout', 'restart', 'deployment/entropy-frontend', '--namespace', 'entropy-demo')
Invoke-CheckedNative -Command 'kubectl' -Arguments @('rollout', 'status', 'deployment/entropy-backend', '--namespace', 'entropy-demo', '--timeout=180s')
Invoke-CheckedNative -Command 'kubectl' -Arguments @('rollout', 'status', 'deployment/entropy-frontend', '--namespace', 'entropy-demo', '--timeout=180s')
Invoke-CheckedNative -Command 'kubectl' -Arguments @('get', 'pods,services', '--namespace', 'entropy-demo')

if ($SkipPortForward) {
  Write-Host 'Demo is deployed. To open it, run: kubectl port-forward -n entropy-demo svc/entropy-frontend 5174:80'
  return
}

Write-Host "Opening http://127.0.0.1:$LocalPort - press Ctrl+C to stop port-forwarding; the Kubernetes workloads will keep running."
$portForwardSpec = '{0}:80' -f $LocalPort
$previousErrorActionPreference = $ErrorActionPreference
try {
  $ErrorActionPreference = 'Continue'
  & kubectl port-forward --namespace entropy-demo svc/entropy-frontend $portForwardSpec
} finally {
  $ErrorActionPreference = $previousErrorActionPreference
}

