"""Isolated numerical worker used by the multi-seed improvement pipeline.

Each seed is executed in a fresh interpreter so native-library state, SQLite handles, and
transient global caches from one seed cannot affect the next seed. This module is intentionally
private to the orchestration layer rather than a user-facing product command.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any


def _status(event: str, **details: Any) -> None:
    """Emit unbuffered, machine-readable worker progress for parent timeout diagnostics."""

    print(
        json.dumps(
            {"event": event, "pid": os.getpid(), "time_monotonic": time.monotonic(), **details}
        ),
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one AgentGuard numerical child seed.")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        cfg = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"seed worker requires a JSON configuration on stdin: {exc}") from exc
    if not isinstance(cfg, dict):
        raise SystemExit("seed worker configuration must be a JSON object")
    _status("config_received", seed=cfg.get("seed"), output=str(Path(args.output).resolve()))
    try:
        _status("pipeline_import_start", seed=cfg.get("seed"))
        from .pipeline import _run_from_config

        _status("pipeline_run_start", seed=cfg.get("seed"))
        result = _run_from_config(cfg, Path(args.output), validate_mcp=False)
    except Exception:
        _status("pipeline_failed", seed=cfg.get("seed"))
        raise
    _status("pipeline_run_complete", seed=cfg.get("seed"))
    print(
        json.dumps({"status": "PASS", "output_dir": result["output_dir"]}, sort_keys=True),
        flush=True,
    )


if __name__ == "__main__":
    main()
