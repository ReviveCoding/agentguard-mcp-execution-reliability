from __future__ import annotations

import os
import subprocess

import pytest

from agentguard_mcp.improvement_driver import (
    _driver_timeout_seconds,
    _seed_stage_timeout_seconds,
    _stage_popen_kwargs,
)


def test_stage_process_group_arguments_match_current_platform():
    kwargs = _stage_popen_kwargs()
    if os.name == "nt":
        assert kwargs == {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        assert kwargs == {"start_new_session": True}


def test_seed_timeout_terminates_the_isolated_process_tree(tmp_path, monkeypatch):
    """Timeout cleanup must not rely on a direct-child-only ``kill`` call."""

    import subprocess

    from agentguard_mcp import improvement_orchestrator as orchestrator

    class _Input:
        def write(self, _value: str) -> int:
            return 0

        def close(self) -> None:
            return None

    class _TimeoutProcess:
        def __init__(self) -> None:
            self.stdin = _Input()
            self.returncode = None
            self._calls = 0

        def communicate(self, *, timeout: int | None = None) -> tuple[str, str]:
            self._calls += 1
            if self._calls == 1:
                raise subprocess.TimeoutExpired(
                    cmd=["seed_worker"], timeout=timeout or 0, output="partial", stderr="timeout"
                )
            self.returncode = 0
            return "", ""

    process = _TimeoutProcess()
    terminated: list[_TimeoutProcess] = []
    monkeypatch.setattr(orchestrator, "_start_seed_worker", lambda _cfg, _out: process)
    monkeypatch.setattr(
        orchestrator, "terminate_process_tree", lambda item: terminated.append(item)
    )

    with pytest.raises(RuntimeError, match="seed=20260626 exceeded timeout_seconds=30"):
        orchestrator._seed_stage(
            tmp_path / "seed-output",
            {"seed": 20260626, "counts": {"train": 1}},
            [20260626],
            timeout=30,
        )

    assert terminated
    assert terminated[0] is process


def test_seed_parallelism_serializes_windows_and_keeps_posix_batching():
    from agentguard_mcp.improvement_orchestrator import _seed_parallelism

    assert _seed_parallelism("nt") == 1
    assert _seed_parallelism("posix") == 3


def test_windows_seed_scheduler_waits_before_starting_the_next_worker(tmp_path, monkeypatch):
    """Windows must not contend three full SQLite/model workers at once."""

    from agentguard_mcp import improvement_orchestrator as orchestrator

    events: list[str] = []

    class _Input:
        def write(self, _value: str) -> int:
            return 0

        def close(self) -> None:
            return None

    class _Process:
        def __init__(self, seed: int) -> None:
            self.seed = seed
            self.stdin = _Input()
            self.returncode: int | None = None

        def communicate(self, *, timeout: int | None = None) -> tuple[str, str]:
            events.append(f"wait:{self.seed}:{timeout}")
            self.returncode = 0
            return f'{{"event":"pipeline_run_complete","seed":{self.seed}}}\n', ""

    def start(cfg, _out):
        seed = int(cfg["seed"])
        events.append(f"start:{seed}")
        return _Process(seed)

    monkeypatch.setattr(orchestrator, "_seed_parallelism", lambda: 1)
    monkeypatch.setattr(orchestrator, "_start_seed_worker", start)
    monkeypatch.setattr(orchestrator, "terminate_process_tree", lambda _process: None)

    orchestrator._seed_stage(
        tmp_path / "seed-output",
        {"seed": 1, "counts": {"train": 1}},
        [1, 2, 3],
        timeout=600,
    )

    assert events == [
        "start:1",
        "wait:1:600",
        "start:2",
        "wait:2:600",
        "start:3",
        "wait:3:600",
    ]


def test_windows_sequential_seed_stage_timeout_budgets_every_seed() -> None:
    assert _seed_stage_timeout_seconds(600, 3, platform_name="nt") == 1920
    assert _driver_timeout_seconds(600, 3, platform_name="nt") == 2220


def test_posix_parallel_seed_stage_timeout_uses_one_batch() -> None:
    assert _seed_stage_timeout_seconds(600, 3, platform_name="posix") == 720
    assert _driver_timeout_seconds(600, 3, platform_name="posix") == 1020


def test_driver_preserves_scratch_stage_logs_after_failure(tmp_path, monkeypatch) -> None:
    from agentguard_mcp import improvement_driver as driver

    config = tmp_path / "config.json"
    config.write_text('{"seeds":[1,2,3],"per_seed_timeout_seconds":600}', encoding="utf-8")
    evidence = tmp_path / "mcp.json"
    evidence.write_text(
        '{"ok":true,"audit_count":3,"public_fault_parameters":{}}', encoding="utf-8"
    )
    output = tmp_path / "output"

    def fail_stage(_config, _output, logs, stage, _timeout):
        (logs / f"{stage}.stderr.log").write_text("root cause", encoding="utf-8")
        raise RuntimeError("stage failure")

    monkeypatch.setattr(driver, "_run_stage", fail_stage)
    import sys

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "driver",
            "--config",
            str(config),
            "--output",
            str(output),
            "--mcp-evidence",
            str(evidence),
        ],
    )
    with pytest.raises(RuntimeError, match="stage failure"):
        driver.main()
    assert (output / "orchestration_logs" / "seed.stderr.log").read_text(
        encoding="utf-8"
    ) == "root cause"
