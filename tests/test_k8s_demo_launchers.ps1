$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$upScript = Join-Path $projectRoot 'scripts\k8s-demo-up.ps1'
$downScript = Join-Path $projectRoot 'scripts\k8s-demo-down.ps1'
$previousKubectlFunction = Get-Item Function:\global:kubectl -ErrorAction SilentlyContinue
$previousDockerFunction = Get-Item Function:\global:docker -ErrorAction SilentlyContinue

try {
$global:EntropyMockContextExitCode = 0
$global:EntropyMockDockerInfoExitCode = 0
$global:EntropyMockNodeExitCode = 0
$global:EntropyMockNodeOutput = @('docker-desktop Ready control-plane 1m v1.36')
$global:EntropyMockDockerBuildCalls = 0
$global:EntropyMockDockerBuildExitCode = 1
$global:EntropyMockScaleCalls = 0
$global:EntropyMockSecretLookupCalls = 0
$global:EntropyMockPvcLookupCalls = 0
$global:EntropyMockSecretApplyCalls = 0
$global:EntropyMockSecretExists = $false
$global:EntropyMockPvcExists = $false
$global:EntropyMockPvcLookupExitCode = 0
$global:EntropyMockKustomizeExitCode = 0
$global:EntropyMockKustomizeCalls = 0

function global:kubectl {
  if ($args[0] -eq 'config') {
    if ($global:EntropyMockContextExitCode -eq 0) {
      'docker-desktop'
    }
    $global:LASTEXITCODE = $global:EntropyMockContextExitCode
    return
  }

  if ($args[0] -eq 'get') {
    if ($args[1] -eq 'secret') {
      $global:EntropyMockSecretLookupCalls++
      if ($global:EntropyMockSecretExists) {
        'secret/entropy-demo-db'
        $global:LASTEXITCODE = 0
      } else {
        Write-Error 'Mock demo Secret does not exist yet.'
        $global:LASTEXITCODE = 1
      }
      return
    }
    if ($args[1] -eq 'pvc') {
      $global:EntropyMockPvcLookupCalls++
      if ($global:EntropyMockPvcLookupExitCode -ne 0) {
        Write-Error 'Mock PVC lookup failed.'
      } elseif ($global:EntropyMockPvcExists) {
        'persistentvolumeclaim/postgres-data-postgres-0'
      }
      $global:LASTEXITCODE = $global:EntropyMockPvcLookupExitCode
      return
    }
    if ($args[1] -eq 'nodes' -and $global:EntropyMockNodeExitCode -ne 0) {
      Write-Error 'Mock Kubernetes API is unavailable.'
    }
    $global:EntropyMockNodeOutput
    $global:LASTEXITCODE = $global:EntropyMockNodeExitCode
    return
  }

  if ($args[0] -eq 'kustomize') {
    $global:EntropyMockKustomizeCalls++
    if ($global:EntropyMockKustomizeExitCode -eq 0) {
      'apiVersion: v1'
    } else {
      Write-Error 'Mock Kustomize rendering failed.'
    }
    $global:LASTEXITCODE = $global:EntropyMockKustomizeExitCode
    return
  }

  if ($args[0] -eq 'scale') {
    $global:EntropyMockScaleCalls++
    $global:LASTEXITCODE = 0
    return
  }

  if ($args[0] -eq 'apply') {
    if ($args -contains '--filename') {
      $global:EntropyMockSecretApplyCalls++
    }
    $global:LASTEXITCODE = 0
    return
  }

  if ($args[0] -in @('delete', 'rollout', 'wait')) {
    $global:LASTEXITCODE = 0
    return
  }

  throw "Unexpected kubectl call in launcher test: $args"
}

function global:docker {
  if ($args[0] -eq 'info') {
    if ($global:EntropyMockDockerInfoExitCode -eq 0) {
      'linux'
    } else {
      Write-Error 'Mock Docker daemon is unavailable.'
    }
    $global:LASTEXITCODE = $global:EntropyMockDockerInfoExitCode
    return
  }

  if ($args[0] -eq 'build') {
    $global:EntropyMockDockerBuildCalls++
    if ($global:EntropyMockDockerBuildExitCode -ne 0) {
      throw 'Reached mocked image build.'
    }
    $global:LASTEXITCODE = 0
    return
  }

  throw "Unexpected Docker call in launcher test: $args"
}

function Assert-ErrorContains {
  param(
    [Parameter(Mandatory = $true)][string]$Message,
    [Parameter(Mandatory = $true)][string]$ExpectedText
  )

  if ($Message -notlike "*$ExpectedText*") {
    throw "Expected error containing '$ExpectedText'; received '$Message'."
  }
}

$global:EntropyMockNodeExitCode = 1
$global:EntropyMockNodeOutput = @()
$global:EntropyMockDockerBuildCalls = 0
$global:EntropyMockContextExitCode = 1
$errorMessage = ''
try {
  & $upScript -SkipPortForward -LocalPort 65530
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'Kubernetes context is'
if ($global:EntropyMockDockerBuildCalls -ne 0) {
  throw 'The up launcher started an image build when no Kubernetes context was selected.'
}
Write-Output 'PASS up launcher reports a missing context before image builds.'

$errorMessage = ''
try {
  & $downScript
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'Expected Docker Desktop Kubernetes context'
if ($global:EntropyMockScaleCalls -ne 0) {
  throw 'The down launcher tried to scale workloads when no Kubernetes context was selected.'
}
Write-Output 'PASS down launcher reports a missing context before scaling workloads.'

$global:EntropyMockContextExitCode = 0
$global:EntropyMockNodeExitCode = 0
$global:EntropyMockNodeOutput = @('docker-desktop Ready control-plane 1m v1.36')
$global:EntropyMockDockerInfoExitCode = 1
$global:EntropyMockDockerBuildCalls = 0
$errorMessage = ''
try {
  & $upScript -SkipPortForward -LocalPort 65530
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'Docker Desktop must be running'
if ($global:EntropyMockDockerBuildCalls -ne 0) {
  throw 'The up launcher started an image build after Docker info failed.'
}
Write-Output 'PASS up launcher reports a Docker daemon failure before image builds.'

$global:EntropyMockDockerInfoExitCode = 0
$global:EntropyMockNodeExitCode = 1
$global:EntropyMockNodeOutput = @()
$errorMessage = ''
try {
  & $upScript -SkipPortForward -LocalPort 65530
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'Could not reach the Kubernetes API'
if ($global:EntropyMockDockerBuildCalls -ne 0) {
  throw 'The up launcher started an image build while the Kubernetes API was unavailable.'
}
Write-Output 'PASS up launcher stops before image builds when the Kubernetes API is unavailable.'

$global:EntropyMockNodeExitCode = 0
$global:EntropyMockNodeOutput = @('docker-desktop NotReady control-plane 1m v1.36')
$errorMessage = ''
try {
  & $upScript -SkipPortForward -LocalPort 65530
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'no node is Ready'
if ($global:EntropyMockDockerBuildCalls -ne 0) {
  throw 'The up launcher started an image build before any Kubernetes node was Ready.'
}
Write-Output 'PASS up launcher stops before image builds when no Kubernetes node is Ready.'

$global:EntropyMockNodeOutput = @('docker-desktop Ready control-plane 1m v1.36')
$global:EntropyMockKustomizeExitCode = 1
$global:EntropyMockKustomizeCalls = 0
$errorMessage = ''
try {
  & $upScript -SkipPortForward -LocalPort 65530
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'Could not render the Kubernetes demo manifests'
if ($global:EntropyMockDockerBuildCalls -ne 0) {
  throw 'The up launcher built images before validating the Kubernetes manifests.'
}
if ($global:EntropyMockKustomizeCalls -ne 1) {
  throw 'The up launcher did not validate the manifests exactly once before image builds.'
}
Write-Output 'PASS up launcher stops before image builds when Kustomize cannot render the manifests.'

$global:EntropyMockKustomizeExitCode = 0
$global:EntropyMockKustomizeCalls = 0
$global:EntropyMockNodeOutput = @('docker-desktop Ready control-plane 1m v1.36')
$errorMessage = ''
try {
  & $upScript -SkipPortForward -LocalPort 65530
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'Reached mocked image build.'
if ($global:EntropyMockDockerBuildCalls -ne 1) {
  throw 'The up launcher did not continue to the image build after a Ready node was confirmed.'
}
if ($global:EntropyMockKustomizeCalls -ne 1) {
  throw 'The up launcher did not validate the manifests before continuing to the image build.'
}
Write-Output 'PASS up launcher proceeds after confirming a Ready Kubernetes node.'

$global:EntropyMockDockerBuildExitCode = 0
$global:EntropyMockDockerBuildCalls = 0
$global:EntropyMockSecretLookupCalls = 0
$global:EntropyMockPvcLookupCalls = 0
$global:EntropyMockSecretApplyCalls = 0
$global:EntropyMockSecretExists = $false
$global:EntropyMockPvcExists = $false
$global:EntropyMockPvcLookupExitCode = 0
& $upScript -SkipPortForward -LocalPort 65530 | Out-Null
if ($global:EntropyMockSecretLookupCalls -ne 1 -or $global:EntropyMockPvcLookupCalls -ne 1) {
  throw 'The up launcher did not handle a missing Secret and verify the PVC state.'
}
if ($global:EntropyMockSecretApplyCalls -ne 1) {
  throw 'The up launcher did not create the local Secret after confirming that no PVC existed.'
}
Write-Output 'PASS up launcher tolerates expected missing Secret stderr and creates it only without an existing PVC.'
$global:EntropyMockDockerBuildExitCode = 1

$global:EntropyMockDockerBuildExitCode = 0
$global:EntropyMockSecretLookupCalls = 0
$global:EntropyMockPvcLookupCalls = 0
$global:EntropyMockSecretApplyCalls = 0
$global:EntropyMockPvcExists = $true
$errorMessage = ''
try {
  & $upScript -SkipPortForward -LocalPort 65530
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'PostgreSQL volume still exists'
if ($global:EntropyMockSecretApplyCalls -ne 0) {
  throw 'The up launcher created a new database Secret while the PostgreSQL volume already existed.'
}
Write-Output 'PASS up launcher preserves an existing PostgreSQL volume when its Secret is missing.'

$global:EntropyMockPvcExists = $false
$global:EntropyMockPvcLookupExitCode = 1
$global:EntropyMockSecretApplyCalls = 0
$errorMessage = ''
try {
  & $upScript -SkipPortForward -LocalPort 65530
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'Could not verify the demo PostgreSQL volume state'
if ($global:EntropyMockSecretApplyCalls -ne 0) {
  throw 'The up launcher created a database Secret without verifying the PVC state.'
}
Write-Output 'PASS up launcher refuses to create a Secret when it cannot verify the PVC state.'
$global:EntropyMockPvcLookupExitCode = 0

$global:EntropyMockSecretExists = $true
$global:EntropyMockSecretLookupCalls = 0
$global:EntropyMockPvcLookupCalls = 0
$global:EntropyMockSecretApplyCalls = 0
& $upScript -SkipPortForward -LocalPort 65530 | Out-Null
if ($global:EntropyMockSecretLookupCalls -ne 1 -or $global:EntropyMockPvcLookupCalls -ne 0) {
  throw 'The up launcher did not preserve the existing Secret without an unnecessary PVC lookup.'
}
if ($global:EntropyMockSecretApplyCalls -ne 0) {
  throw 'The up launcher replaced an existing database Secret.'
}
Write-Output 'PASS up launcher preserves an existing database Secret.'
$global:EntropyMockSecretExists = $false
$global:EntropyMockDockerBuildExitCode = 1

$global:EntropyMockNodeExitCode = 1
$global:EntropyMockNodeOutput = @()
$global:EntropyMockScaleCalls = 0
$errorMessage = ''
try {
  & $downScript
} catch {
  $errorMessage = $_.Exception.Message
}
Assert-ErrorContains -Message $errorMessage -ExpectedText 'Could not reach the Kubernetes API'
if ($global:EntropyMockScaleCalls -ne 0) {
  throw 'The down launcher tried to scale workloads while the Kubernetes API was unavailable.'
}
Write-Output 'PASS down launcher stops before scaling when the Kubernetes API is unavailable.'

$global:EntropyMockNodeExitCode = 0
$global:EntropyMockNodeOutput = @('docker-desktop NotReady control-plane 1m v1.36')
& $downScript | Out-Null
if ($global:EntropyMockScaleCalls -ne 1) {
  throw 'The down launcher did not scale the local workloads when the Kubernetes API was available.'
}
Write-Output 'PASS down launcher scales workloads after confirming the Kubernetes API is available.'
} finally {
  if ($null -eq $previousKubectlFunction) {
    Remove-Item Function:\global:kubectl -ErrorAction SilentlyContinue
  } else {
    Set-Item Function:\global:kubectl -Value $previousKubectlFunction.ScriptBlock
  }
  if ($null -eq $previousDockerFunction) {
    Remove-Item Function:\global:docker -ErrorAction SilentlyContinue
  } else {
    Set-Item Function:\global:docker -Value $previousDockerFunction.ScriptBlock
  }
  Remove-Variable -Name EntropyMockContextExitCode, EntropyMockDockerInfoExitCode, EntropyMockNodeExitCode, `
    EntropyMockNodeOutput, EntropyMockDockerBuildCalls, EntropyMockDockerBuildExitCode, EntropyMockScaleCalls, `
    EntropyMockSecretLookupCalls, EntropyMockPvcLookupCalls, EntropyMockSecretApplyCalls, EntropyMockSecretExists, `
    EntropyMockPvcExists, EntropyMockPvcLookupExitCode, `
    EntropyMockKustomizeExitCode, EntropyMockKustomizeCalls `
    -Scope Global -ErrorAction SilentlyContinue
}
