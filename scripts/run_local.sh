#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

export AGENTGUARD_NUMERICAL_THREADS="${AGENTGUARD_NUMERICAL_THREADS:-1}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export MKL_NUM_THREADS="${MKL_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export NUMEXPR_NUM_THREADS="${NUMEXPR_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export VECLIB_MAXIMUM_THREADS="${VECLIB_MAXIMUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export BLIS_NUM_THREADS="${BLIS_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export MPLBACKEND="${MPLBACKEND:-Agg}"

PYTHON_BIN="${PYTHON_BIN:-python3}"
BASE_PYTHON_MINOR="$($PYTHON_BIN - <<'PYTHON_VERSION'
import sys
if sys.version_info < (3, 11) or sys.version_info >= (3, 14):
    raise SystemExit(
        f"AgentGuard-MCP requires Python >=3.11,<3.14; found {sys.version.split()[0]}"
    )
print(f"{sys.version_info.major}.{sys.version_info.minor}")
PYTHON_VERSION
)"

VENV_DIR="$ROOT/.venv"
VENV_PYTHON="$VENV_DIR/bin/python"
RECREATE_VENV=true
if [[ -x "$VENV_PYTHON" ]]; then
  VENV_PYTHON_MINOR="$($VENV_PYTHON -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
  if [[ "$VENV_PYTHON_MINOR" == "$BASE_PYTHON_MINOR" ]]; then
    RECREATE_VENV=false
  fi
fi
if [[ "$RECREATE_VENV" == true ]]; then
  rm -rf "$VENV_DIR"
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

. "$VENV_DIR/bin/activate"
python -m pip install --upgrade pip
python -m pip install --constraint constraints-dev.txt -e '.[dev]'
python -m pip check
python -m ruff check .
python -m ruff format --check .
python -m pytest --cov=agentguard_mcp --cov-report=term-missing --cov-fail-under=80
agentguard run-smoke --config configs/smoke.json --output artifacts/runs/local_smoke
agentguard verify-run --run artifacts/runs/local_smoke
