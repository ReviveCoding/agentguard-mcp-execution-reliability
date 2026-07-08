from __future__ import annotations

import os
import subprocess
import sys


def test_reporting_import_forces_headless_backend_when_ambient_backend_is_unavailable() -> None:
    """CLI imports must not require an optional notebook frontend package."""

    env = os.environ | {"MPLBACKEND": "module://matplotlib_inline.backend_inline"}
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "from agentguard_mcp import reporting; print(reporting.plt.get_backend())",
        ],
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip().lower() == "agg"
