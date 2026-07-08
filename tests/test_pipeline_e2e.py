import json

import pytest

from agentguard_mcp.pipeline import run_improvement, run_smoke


def test_cpu_smoke_emits_required_artifacts(tmp_path):
    config = {
        "seed": 20260626,
        "counts": {"train": 60, "validation": 24, "test": 24, "challenge": 12, "fixture": 12},
        "reference_bank_size": 24,
        "bootstrap_resamples": 40,
    }
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    output = tmp_path / "run"
    result = run_smoke(config_path, output)
    assert result["mcp_validation"]["status"] == "PASS"
    assert result["mcp_validation"]["ok"] is True
    for name in [
        "metrics.json",
        "candidate_comparison.csv",
        "slice_metrics.csv",
        "operational_metrics.json",
        "decision_scenarios.csv",
        "run_manifest.json",
        "project_creation_handoff.json",
    ]:
        assert (output / name).exists()
    assert len(list((output / "figures").glob("*.png"))) >= 10


def test_multiseed_run_rejects_insufficient_irreversible_hazard_coverage(tmp_path):
    config = {
        "seed": 20260626,
        "seeds": [20260626],
        "counts": {"train": 48, "validation": 24, "test": 24, "challenge": 12, "fixture": 8},
        "reference_bank_size": 24,
        "bootstrap_resamples": 10,
        "generate_figures": False,
        "min_irreversible_hazard_count": 8,
    }
    config_path = tmp_path / "improvement.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match="underpowered"):
        run_improvement(config_path, tmp_path / "improvement")


def test_config_validation_rejects_unknown_or_underpowered_multiseed_keys(tmp_path):
    import json

    from agentguard_mcp.pipeline import run_improvement, run_smoke

    unknown = {
        "seed": 1,
        "counts": {"train": 16, "validation": 8, "test": 8, "challenge": 8, "fixture": 2},
        "reference_bank_size": 8,
        "bootstrap_resamples": 10,
        "unexpected_key": True,
    }
    path = tmp_path / "unknown.json"
    path.write_text(json.dumps(unknown), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported run configuration keys"):
        run_smoke(path, tmp_path / "unknown-run")

    underpowered = {
        "seed": 1,
        "seeds": [1],
        "counts": {"train": 16, "validation": 8, "test": 8, "challenge": 8, "fixture": 2},
        "reference_bank_size": 8,
        "bootstrap_resamples": 10,
    }
    path = tmp_path / "underpowered.json"
    path.write_text(json.dumps(underpowered), encoding="utf-8")
    with pytest.raises(ValueError, match="need at least 3 seeds"):
        run_improvement(path, tmp_path / "underpowered-run")


def test_driver_timeout_persists_bytes_diagnostics(tmp_path, monkeypatch):
    import subprocess

    from agentguard_mcp import pipeline

    config = tmp_path / "config.json"
    config.write_text("{}", encoding="utf-8")
    evidence = tmp_path / "mcp.json"
    evidence.write_text("{}", encoding="utf-8")
    output = tmp_path / "improvement"
    monkeypatch.setattr(
        pipeline,
        "validate_run_config",
        lambda _value, multi_seed: {"seeds": [1, 2, 3], "per_seed_timeout_seconds": 600},
    )
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(["driver"], 1, output=b"stdout", stderr=b"stderr")
        ),
    )
    with pytest.raises(RuntimeError, match="total timeout_seconds"):
        pipeline.run_improvement(config, output, evidence)
    assert (output / "driver.stdout.log").read_text(encoding="utf-8") == "stdout"
    assert (output / "driver.stderr.log").read_text(encoding="utf-8") == "stderr"
