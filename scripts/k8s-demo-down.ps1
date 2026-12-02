$ErrorActionPreference = 'Stop'

if (-not (Get-Command kubectl -ErrorAction SilentlyContinue)) {
  throw "'kubectl' is not installed or is not available on PATH."
}

$previousErrorActionPreference = $ErrorActionPreference
try {
  $ErrorActionPreference = 'Continue'
  $contextOutput = & kubectl config current-context 2>$null
  $contextExitCode = $LASTEXITCODE
} finally {
  $ErrorActionPreference = $previousErrorActionPreference
}
$context = (@($contextOutput) -join [Environment]::NewLine).Trim()
if ($contextExitCode -ne 0 -or $context -ne 'docker-desktop') {
  throw "Expected Docker Desktop Kubernetes context 'docker-desktop'; current context is '$context'."
}

$previousErrorActionPreference = $ErrorActionPreference
try {
  $ErrorActionPreference = 'Continue'
  & kubectl get nodes --no-headers *> $null
  $clusterExitCode = $LASTEXITCODE
} finally {
  $ErrorActionPreference = $previousErrorActionPreference
}
if ($clusterExitCode -ne 0) {
  throw "Could not reach the Kubernetes API through context 'docker-desktop'. Start Docker Desktop Kubernetes, then retry."
}

$previousErrorActionPreference = $ErrorActionPreference
try {
  $ErrorActionPreference = 'Continue'
  kubectl scale deployment/entropy-backend deployment/entropy-frontend statefulset/postgres --replicas=0 --namespace entropy-demo
  $scaleExitCode = $LASTEXITCODE
} finally {
  $ErrorActionPreference = $previousErrorActionPreference
}
if ($scaleExitCode -ne 0) {
  throw 'Could not scale down the Entropy demo workloads.'
}

Write-Host 'Entropy demo workloads are stopped. The namespace, Secret, and PostgreSQL PVC remain so demo data is preserved.'

