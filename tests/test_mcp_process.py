from __future__ import annotations

import subprocess
import sys

from agentguard_mcp.improvement_orchestrator import _seed_worker_environment
from agentguard_mcp.mcp_process import wait_for_worker_result, write_json_result
from agentguard_mcp.utils import configure_numerical_threads


def _exited_process() -> subprocess.Popen[bytes]:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait(timeout=10)
    return process


def test_worker_result_file_is_atomic_and_readable(tmp_path):
    result_path = tmp_path / "worker.json"
    write_json_result(result_path, {"ok": True, "artifact": "small-fixture"})
    result = wait_for_worker_result(_exited_process(), result_path, timeout_seconds=1)
    assert result == {"ok": True, "artifact": "small-fixture"}
    assert not list(tmp_path.glob("*.tmp"))


def test_worker_result_fails_closed_when_process_writes_no_result(tmp_path):
    result = wait_for_worker_result(_exited_process(), tmp_path / "missing.json", timeout_seconds=1)
    assert result["ok"] is False
    assert result["error"] == "mcp_worker_missing_result"


def test_seed_workers_cap_native_threads_and_reject_invalid_override(monkeypatch):
    monkeypatch.setenv("AGENTGUARD_NUMERICAL_THREADS", "2")
    environment = _seed_worker_environment()
    for name in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "BLIS_NUM_THREADS",
    ):
        assert environment[name] == "2"

    monkeypatch.setenv("AGENTGUARD_NUMERICAL_THREADS", "0")
    import pytest

    with pytest.raises(ValueError, match="positive integer"):
        _seed_worker_environment()


def test_inprocess_thread_policy_sets_all_native_thread_environment_variables(monkeypatch):
    monkeypatch.setenv("AGENTGUARD_NUMERICAL_THREADS", "2")
    assert configure_numerical_threads() == 2
    for name in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "BLIS_NUM_THREADS",
    ):
        assert __import__("os").environ[name] == "2"

    monkeypatch.setenv("AGENTGUARD_NUMERICAL_THREADS", "0")
    import pytest

    with pytest.raises(ValueError, match="positive integer"):
        configure_numerical_threads()


def test_seed_worker_emits_progress_before_a_pipeline_configuration_failure(tmp_path):
    """Timeout diagnostics must show that the child received its configuration."""

    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "agentguard_mcp.seed_worker",
            "--output",
            str(tmp_path / "run"),
        ],
        input="{}",
        text=True,
        capture_output=True,
        timeout=30,
    )

    assert process.returncode != 0
    assert '"event": "config_received"' in process.stdout
    assert '"event": "pipeline_import_start"' in process.stdout
    assert '"event": "pipeline_run_start"' in process.stdout
    assert '"event": "pipeline_failed"' in process.stdout
