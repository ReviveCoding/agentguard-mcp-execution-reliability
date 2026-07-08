"""Isolated numerical-seed and aggregation stages for AgentGuard multi-seed evidence.

The canonical smoke pipeline owns actual MCP transport validation. This module only launches
parallel numerical seed workers and finalizes their aggregate evidence after a verified canonical
MCP artifact has been attached by ``improvement_driver``.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path
from typing import Any

from .mcp_process import terminate_process_tree
from .path_safety import safe_reset_output_dir


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")


def _validate_config(cfg: dict[str, Any]) -> tuple[list[int], int]:
    raw = cfg.get("seeds")
    if not isinstance(raw, list) or len(raw) < 3:
        raise ValueError("multi-seed improvement requires at least three seeds")
    seeds = [int(seed) for seed in raw]
    if len(set(seeds)) != len(seeds):
        raise ValueError("multi-seed improvement seeds must be unique")
    timeout = int(cfg.get("per_seed_timeout_seconds", 180))
    if timeout < 30:
        raise ValueError("per_seed_timeout_seconds must be at least 30")
    return seeds, timeout


def _seed_worker_environment() -> dict[str, str]:
    """Return a bounded native-thread environment for parallel small-data seed workers.

    Each seed is intentionally process-isolated.  Without a cap, three concurrent NumPy/scikit-learn
    workers can each open an entire BLAS thread pool, creating oversubscription and CI runtime variance.
    A caller may raise the cap explicitly with ``AGENTGUARD_NUMERICAL_THREADS`` for larger workloads.
    """

    environment = {**os.environ, "PYTHONUNBUFFERED": "1"}
    requested = environment.get("AGENTGUARD_NUMERICAL_THREADS", "1")
    try:
        workers = int(requested)
    except ValueError as exc:
        raise ValueError("AGENTGUARD_NUMERICAL_THREADS must be a positive integer") from exc
    if workers < 1:
        raise ValueError("AGENTGUARD_NUMERICAL_THREADS must be a positive integer")
    thread_count = str(workers)
    for variable in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "BLIS_NUM_THREADS",
    ):
        environment[variable] = thread_count
    return environment


def _start_seed_worker(cfg: dict[str, Any], output: Path) -> subprocess.Popen[str]:
    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "env": _seed_worker_environment(),
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True
    return subprocess.Popen(
        [sys.executable, "-m", "agentguard_mcp.seed_worker", "--output", str(output)],
        **popen_kwargs,
    )


def _terminate(processes: list[subprocess.Popen[str]]) -> None:
    """Terminate every outstanding seed process together with any descendants."""

    for process in processes:
        terminate_process_tree(process)


def _seed_parallelism(platform_name: str | None = None) -> int:
    """Return the safe worker concurrency for the current operating system.

    A full seed evaluates many SQLite-backed controller replays.  On Windows, running all
    seeds at once can contend on CPU, filesystem, antivirus scanning, and native numerical
    initialization long enough to trip a per-seed watchdog even when no worker has failed.
    Keep Windows execution deterministic and one-worker-at-a-time; POSIX retains the small
    parallel batch used by local Linux/CI validation.
    """

    return 1 if (platform_name or os.name) == "nt" else 3


def _seed_stage(output: Path, cfg: dict[str, Any], seeds: list[int], timeout: int) -> None:
    out = safe_reset_output_dir(output)
    logs_dir = out / "seed_logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    processes: list[tuple[int, subprocess.Popen[str]]] = []
    child_runs: list[dict[str, Any]] = []

    def start_seed(seed: int) -> tuple[int, subprocess.Popen[str]]:
        child_cfg = dict(cfg)
        child_cfg["seed"] = seed
        child_cfg.pop("seeds", None)
        child_cfg["generate_figures"] = False
        (logs_dir / f"seed_{seed}.config.json").write_text(
            json.dumps(child_cfg, sort_keys=True), encoding="utf-8"
        )
        process = _start_seed_worker(child_cfg, out / "seeds" / f"seed_{seed}")
        assert process.stdin is not None
        process.stdin.write(json.dumps(child_cfg, sort_keys=True))
        process.stdin.close()
        process.stdin = None
        processes.append((seed, process))
        return seed, process

    def await_seed(seed: int, process: subprocess.Popen[str]) -> dict[str, Any]:
        stdout_path = logs_dir / f"seed_{seed}.stdout.log"
        stderr_path = logs_dir / f"seed_{seed}.stderr.log"
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            # Persist all progress emitted before the watchdog fires.  The worker uses
            # unbuffered JSON-line status records, so Windows diagnosis does not depend
            # on a successful end-of-run print.
            terminate_process_tree(process)
            stdout, stderr = process.communicate()
            stdout_path.write_text((exc.stdout or "") + (stdout or ""), encoding="utf-8")
            stderr_path.write_text((exc.stderr or "") + (stderr or ""), encoding="utf-8")
            raise RuntimeError(
                f"seed={seed} exceeded timeout_seconds={timeout}; inspect {stdout_path} and {stderr_path}"
            ) from exc
        stdout_path.write_text(stdout or "", encoding="utf-8")
        stderr_path.write_text(stderr or "", encoding="utf-8")
        if process.returncode != 0:
            raise RuntimeError(f"seed={seed} worker failed; inspect {stderr_path}")
        return {
            "seed": seed,
            "stdout_log": str(stdout_path),
            "stderr_log": str(stderr_path),
            "timeout_seconds": timeout,
        }

    try:
        if _seed_parallelism() == 1:
            # Windows: execute one full seed before creating the next process.
            for seed in seeds:
                child_runs.append(await_seed(*start_seed(seed)))
        else:
            # POSIX/CI: preserve the bounded parallel execution established by the
            # original reliability benchmark.
            for seed in seeds:
                start_seed(seed)
            for seed, process in processes:
                child_runs.append(await_seed(seed, process))
        _write_json(out / "orchestration_state.json", {"child_runs": child_runs})
    except Exception:
        _terminate([process for _seed, process in processes])
        raise


def _finalize_stage(output: Path, cfg: dict[str, Any], seeds: list[int]) -> None:
    out = output.resolve()
    state = _read_json(out / "orchestration_state.json")
    mcp_validation = _read_json(out / "mcp_integration.json")
    from .pipeline import finalize_improvement
    from .utils import (
        collect_artifact_checksums,
        verify_artifact_checksums,
        verify_improvement_artifacts,
        write_json,
    )

    child_runs: list[dict[str, Any]] = []
    for entry in state.get("child_runs", []):
        seed = int(entry["seed"])
        verification = verify_artifact_checksums(out / "seeds" / f"seed_{seed}", require_mcp=False)
        if not verification["ok"]:
            raise RuntimeError(
                f"child artifact verification failed for seed={seed}: {verification}"
            )
        child_runs.append({**entry, "artifact_verification": verification})
    if sorted(int(row["seed"]) for row in child_runs) != sorted(seeds):
        raise RuntimeError("not all seed child runs completed")
    result = finalize_improvement(cfg, out, child_runs, mcp_validation=mcp_validation)
    write_json(out / "improvement_result.json", result)
    (out / "orchestrator.stdout.log").write_text(
        json.dumps({"status": "PASS", "result": result}, indent=2, sort_keys=True), encoding="utf-8"
    )
    (out / "orchestrator.stderr.log").write_text("", encoding="utf-8")
    # Final-stage files appear after aggregation. Refresh checksums so diagnostic result and
    # orchestrator artifacts are integrity-protected before this stage reports success.
    write_json(
        out / "improvement_artifact_checksums.json",
        collect_artifact_checksums(out, excluded_names={"improvement_artifact_checksums.json"}),
    )
    verification = verify_improvement_artifacts(out)
    if not verification["ok"]:
        raise RuntimeError(f"post-finalization integrity verification failed: {verification}")
    print(json.dumps({"status": "PASS", "output_dir": str(out), "verdict": result["verdict"]}))


def main() -> None:
    parser = argparse.ArgumentParser(description="AgentGuard isolated multi-seed stage runner")
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--stage", choices=["seed", "finalize"], default="seed")
    args = parser.parse_args()
    config = Path(args.config).resolve()
    output = Path(args.output).resolve()
    try:
        cfg = _read_json(config)
        seeds, timeout = _validate_config(cfg)
        if args.stage == "seed":
            _seed_stage(output, cfg, seeds, timeout)
        else:
            _finalize_stage(output, cfg, seeds)
    except Exception:
        try:
            output.mkdir(parents=True, exist_ok=True)
            (output / "orchestrator.stderr.log").write_text(
                traceback.format_exc(), encoding="utf-8"
            )
        finally:
            raise


if __name__ == "__main__":
    main()
