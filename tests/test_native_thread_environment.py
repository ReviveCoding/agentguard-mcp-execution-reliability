from __future__ import annotations

import os
import subprocess
import sys

_NATIVE_THREAD_VARS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "BLIS_NUM_THREADS",
)


def test_invalid_inherited_native_thread_settings_are_normalized_before_numpy_import() -> None:
    """Import must not inherit an invalid BLAS/OpenMP setting into NumPy."""

    env = os.environ | {
        "AGENTGUARD_NUMERICAL_THREADS": "1",
        "OMP_NUM_THREADS": "not-a-number",
        "OPENBLAS_NUM_THREADS": "0",
        "MKL_NUM_THREADS": "-4",
        "NUMEXPR_NUM_THREADS": "nan",
        "VECLIB_MAXIMUM_THREADS": "0",
        "BLIS_NUM_THREADS": "-1",
    }
    code = (
        "import os; from agentguard_mcp.pipeline import run_smoke; "
        f"print(','.join(os.environ[name] for name in {list(_NATIVE_THREAD_VARS)!r}))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == ",".join("1" for _ in _NATIVE_THREAD_VARS)
