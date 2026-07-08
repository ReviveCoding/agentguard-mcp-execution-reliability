#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Keep the wrapper's post-smoke multi-seed phase under the same bounded native-thread
# policy as run_local.sh. The local runner executes as a child process, so its exports
# do not propagate back into this wrapper.
export AGENTGUARD_NUMERICAL_THREADS="${AGENTGUARD_NUMERICAL_THREADS:-1}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export MKL_NUM_THREADS="${MKL_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export NUMEXPR_NUM_THREADS="${NUMEXPR_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export VECLIB_MAXIMUM_THREADS="${VECLIB_MAXIMUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export BLIS_NUM_THREADS="${BLIS_NUM_THREADS:-$AGENTGUARD_NUMERICAL_THREADS}"
export MPLBACKEND="${MPLBACKEND:-Agg}"

bash "$ROOT/scripts/run_local.sh"

PYTHON="$ROOT/.venv/bin/python"
cd "$ROOT"
"$PYTHON" -m agentguard_mcp.cli run-improvement \
  --config configs/improvement.json \
  --output artifacts/runs/local_improvement \
  --mcp-evidence artifacts/runs/local_smoke/mcp_integration.json
"$PYTHON" -m agentguard_mcp.cli verify-improvement --run artifacts/runs/local_improvement
