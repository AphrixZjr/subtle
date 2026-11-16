[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$SourceRoot,
    [Parameter(Mandatory = $true)][ValidatePattern('^[0-9a-f]{40}$')][string]$ControllerSha,
    [string]$StateRoot = 'C:\subtle-ci',
    [ValidateRange(1, 256)][int]$BatchSize = 64
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Git-Output {
    param([string[]]$Arguments)
    $value = & git -C $SourceRoot @Arguments
    if ($LASTEXITCODE -ne 0) { throw "git $($Arguments -join ' ') failed." }
    return (($value | Out-String).Trim())
}

$headSha = Git-Output @('rev-parse', 'HEAD')
$baselinePath = Join-Path $StateRoot 'build-queue-baseline'
$legacyMarker = Join-Path $StateRoot 'last-successful-build-key'
$successRoot = Join-Path $StateRoot 'successful-builds'
New-Item -ItemType Directory -Path $StateRoot -Force | Out-Null

if (-not (Test-Path -LiteralPath $baselinePath)) {
    # Migration starts after the last verified upload, not at a version tag.
    $baseline = $headSha
    if (Test-Path -LiteralPath $legacyMarker) {
        $legacy = (Get-Content -Raw -LiteralPath $legacyMarker).Trim()
        if ($legacy -notmatch '^([0-9a-f]{40}) ([0-9a-f]{40})$') {
            throw 'Invalid legacy successful-build marker.'
        }
        $baseline = $Matches[1]
    }
    & git -C $SourceRoot merge-base --is-ancestor $baseline $headSha
    if ($LASTEXITCODE -ne 0) { throw 'Last successful build is not an ancestor of upstream main.' }
    Set-Content -LiteralPath $baselinePath -Value $baseline -Encoding ascii
} else {
    $baseline = (Get-Content -Raw -LiteralPath $baselinePath).Trim()
}
if ($baseline -notmatch '^[0-9a-f]{40}$') { throw 'Invalid queue baseline.' }
& git -C $SourceRoot merge-base --is-ancestor $baseline $headSha
if ($LASTEXITCODE -ne 0) {
    throw 'Upstream history was rewritten; refusing to silently discard unbuilt commits.'
}

# Include every reachable new commit, including commits introduced by merges.
$revisionText = Git-Output @('rev-list', '--reverse', '--topo-order', "$baseline..$headSha")
$revisions = @()
if ($revisionText) { $revisions = @($revisionText -split '\r?\n') }
if ($revisions -notcontains $headSha) { $revisions += $headSha }
$pending = @()
foreach ($sha in $revisions) {
    if ($sha -notmatch '^[0-9a-f]{40}$') { throw "Invalid pending SHA: $sha" }
    $stamp = Join-Path $successRoot "$sha.json"
    $built = $false
    if (Test-Path -LiteralPath $stamp) {
        $record = Get-Content -Raw -LiteralPath $stamp | ConvertFrom-Json
        $built = $record.upstream_sha -ceq $sha -and $record.controller_sha -match '^[0-9a-f]{40}$'
        # Controller fixes rebuild the current tip, not the entire history.
        if ($sha -eq $headSha) { $built = $built -and $record.controller_sha -ceq $ControllerSha }
    }
    if (-not $built) { $pending += $sha }
}

$batch = @($pending | Select-Object -First $BatchSize)
$json = ConvertTo-Json -InputObject $batch -Compress
Write-Host "Baseline: $baseline; upstream: $headSha; pending: $($pending.Count); selected: $($batch.Count)"
if ($env:GITHUB_OUTPUT) {
    "revisions=$json" | Out-File -FilePath $env:GITHUB_OUTPUT -Encoding utf8 -Append
    "has_pending=$($batch.Count -gt 0)".ToLowerInvariant() | Out-File -FilePath $env:GITHUB_OUTPUT -Encoding utf8 -Append
}
# Keep machine-readable output separate from diagnostics for local verification.
Write-Output $json
