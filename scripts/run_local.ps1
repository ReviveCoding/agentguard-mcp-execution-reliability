Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ge 7) {
    $PSNativeCommandUseErrorActionPreference = $true
}

function Assert-LastExit {
    param([Parameter(Mandatory = $true)][string]$Step)
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed with exit code $LASTEXITCODE."
    }
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $RepoRoot

# Preserve an explicit positive caller override and otherwise use one native numerical thread.
$ThreadCount = $env:AGENTGUARD_NUMERICAL_THREADS
if ([string]::IsNullOrWhiteSpace($ThreadCount)) {
    $ThreadCount = "1"
}
if ($ThreadCount -notmatch "^[1-9][0-9]*$") {
    throw "AGENTGUARD_NUMERICAL_THREADS must be a positive integer; found '$ThreadCount'."
}
$env:AGENTGUARD_NUMERICAL_THREADS = $ThreadCount
foreach ($VariableName in @(
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "BLIS_NUM_THREADS"
)) {
    if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($VariableName))) {
        Set-Item -Path "Env:$VariableName" -Value $ThreadCount
    }
}
if ([string]::IsNullOrWhiteSpace($env:MPLBACKEND)) {
    $env:MPLBACKEND = "Agg"
}

$UsePythonLauncher = $null -ne (Get-Command py -ErrorAction SilentlyContinue)
if ($UsePythonLauncher) {
    & py -3.11 -c "import sys; assert sys.version_info[:2] == (3, 11), sys.version"
    Assert-LastExit "Validating Python 3.11 through the Python launcher"
}
else {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($null -eq $PythonCommand) {
        throw "Neither the Python launcher 'py' nor 'python' was found. Install Python 3.11 or expose it on PATH."
    }
    $BasePython = $PythonCommand.Source
    & $BasePython -c "import sys; assert (3, 11) <= sys.version_info[:2] < (3, 14), sys.version"
    Assert-LastExit "Validating fallback Python version"
}

function Invoke-BasePython {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    if ($UsePythonLauncher) {
        & py -3.11 @Arguments
    }
    else {
        & $BasePython @Arguments
    }
}

$VenvPath = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
$ReuseVenv = $false
if (Test-Path -LiteralPath $VenvPython) {
    & $VenvPython -c "import sys; assert (3, 11) <= sys.version_info[:2] < (3, 14), sys.version"
    $ReuseVenv = $LASTEXITCODE -eq 0
}
if (-not $ReuseVenv) {
    if (Test-Path -LiteralPath $VenvPath) {
        Remove-Item -LiteralPath $VenvPath -Recurse -Force
    }
    Invoke-BasePython -Arguments @("-m", "venv", ".venv")
    Assert-LastExit "Creating compatible virtual environment"
}

$Py = $VenvPython
& $Py -m pip install --upgrade pip
Assert-LastExit "Upgrading pip"
& $Py -m pip install --constraint constraints-dev.txt -e ".[dev]"
Assert-LastExit "Installing project and development dependencies"
& $Py -m pip check
Assert-LastExit "Checking dependency consistency"
& $Py -m ruff check .
Assert-LastExit "Running Ruff lint"
& $Py -m ruff format --check .
Assert-LastExit "Checking Ruff formatting"
& $Py -m pytest --cov=agentguard_mcp --cov-report=term-missing --cov-fail-under=80
Assert-LastExit "Running tests and coverage"
& $Py -m agentguard_mcp.cli run-smoke --config "configs\smoke.json" --output "artifacts\runs\local_smoke"
Assert-LastExit "Running canonical CPU smoke"
& $Py -m agentguard_mcp.cli verify-run --run "artifacts\runs\local_smoke"
Assert-LastExit "Verifying canonical CPU smoke artifacts"
