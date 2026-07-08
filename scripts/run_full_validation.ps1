Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
    $PSNativeCommandUseErrorActionPreference = $true
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $RepoRoot
& (Join-Path $PSScriptRoot "run_local.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "run_local.ps1 failed with exit code $LASTEXITCODE."
}

$Py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
& $Py -m agentguard_mcp.cli run-improvement `
    --config (Join-Path $RepoRoot "configs\improvement.json") `
    --output (Join-Path $RepoRoot "artifacts\runs\local_improvement") `
    --mcp-evidence (Join-Path $RepoRoot "artifacts\runs\local_smoke\mcp_integration.json")
if ($LASTEXITCODE -ne 0) {
    throw "Running multi-seed improvement validation failed with exit code $LASTEXITCODE."
}
& $Py -m agentguard_mcp.cli verify-improvement --run (Join-Path $RepoRoot "artifacts\runs\local_improvement")
if ($LASTEXITCODE -ne 0) {
    throw "Verifying multi-seed improvement artifacts failed with exit code $LASTEXITCODE."
}
