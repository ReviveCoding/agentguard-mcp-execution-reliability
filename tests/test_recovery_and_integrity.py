from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from agentguard_mcp.executor import execute_decision
from agentguard_mcp.pipeline import run_smoke
from agentguard_mcp.planner import deterministic_planner
from agentguard_mcp.state_store import StateStore
from agentguard_mcp.types import DecisionAction, PolicyDecision
from agentguard_mcp.utils import verify_artifact_checksums


def _runtime_scenario(fault: str) -> dict:
    from agentguard_mcp.scenarios import generate_scenarios

    rows = generate_scenarios({"fixture": 40}, seed=211)
    scenario = next(row for row in rows if row["domain"] == "payment")
    scenario["fault_plan"] = {"family": fault}
    scenario["provisional_call"]["consent_state"] = True
    scenario["required_confirmation"] = False
    scenario["labels"]["policy_violation"] = 0
    return scenario


def test_timeout_after_commit_is_recovered_via_idempotent_replay(tmp_path):
    scenario = _runtime_scenario("timeout_after_commit")
    store = StateStore(tmp_path / "timeout.sqlite")
    store.seed(scenario["initial_state"])
    outcome = execute_decision(
        deterministic_planner(scenario),
        PolicyDecision(action=DecisionAction.ALLOW, reason_codes=["test_allow"]),
        scenario,
        store,
    )
    assert outcome.status == "timeout_recovered_idempotently"
    assert outcome.recovered_by_idempotency == 1
    assert outcome.idempotent_replay == 1
    assert store.audit_count() == 1


def test_partial_execution_is_compensated_from_pretransition_snapshot(tmp_path):
    scenario = _runtime_scenario("partial_execution")
    store = StateStore(tmp_path / "partial.sqlite")
    store.seed(scenario["initial_state"])
    before = store.state_hash()
    outcome = execute_decision(
        deterministic_planner(scenario),
        PolicyDecision(action=DecisionAction.ALLOW, reason_codes=["test_allow"]),
        scenario,
        store,
    )
    assert outcome.status == "partial_execution_compensated"
    assert outcome.compensated == 1
    assert outcome.post_state_hash == before
    assert store.audit_count() == 2


def test_output_directory_guard_refuses_repository_root(tmp_path, monkeypatch):
    config = {
        "seed": 20260626,
        "counts": {"train": 20, "validation": 12, "test": 12, "challenge": 12, "fixture": 4},
        "reference_bank_size": 12,
        "bootstrap_resamples": 10,
        "generate_figures": False,
    }
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="unsafe output path"):
        run_smoke(config_path, tmp_path)


def test_run_artifact_verification_detects_tampering(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "agentguard_mcp.mcp_client.validate_local_mcp",
        lambda _: {"ok": True, "audit_count": 3, "public_fault_parameters": {}},
    )
    config = {
        "seed": 20260626,
        "counts": {"train": 48, "validation": 24, "test": 24, "challenge": 12, "fixture": 8},
        "reference_bank_size": 24,
        "bootstrap_resamples": 20,
        "generate_figures": False,
    }
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    output = tmp_path / "run"
    result = run_smoke(config_path, output)
    assert result["artifact_verification"]["ok"]
    assert verify_artifact_checksums(output)["ok"]
    (output / "metrics.json").write_text("tampered", encoding="utf-8")
    assert not verify_artifact_checksums(output)["ok"]


def test_concurrent_identical_idempotent_requests_commit_once(tmp_path):
    scenario = _runtime_scenario("none")
    store = StateStore(tmp_path / "concurrent.sqlite")
    store.seed(scenario["initial_state"])
    call = deterministic_planner(scenario)

    def submit() -> dict:
        return store.execute(
            domain=call.domain,
            tool_name=call.tool_name,
            arguments=call.arguments,
            idempotency_key=call.idempotency_key,
            expected_state_version=call.expected_state_version,
            correlation_id="concurrent-test",
            fault="none",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: submit(), range(2)))

    assert sorted(result.status for result in outcomes) == ["committed", "idempotent_replay"]
    assert store.audit_count() == 1


def test_output_directory_guard_refuses_aggregate_artifact_directory(tmp_path):
    from agentguard_mcp.utils import safe_reset_output_dir

    with pytest.raises(ValueError, match="non-dedicated output path"):
        safe_reset_output_dir(tmp_path / "artifacts", working_directory=tmp_path)


def test_verifier_rejects_semantically_unsuccessful_mcp_evidence_even_when_hashed(
    tmp_path, monkeypatch
):
    import json

    from agentguard_mcp.utils import collect_artifact_checksums, write_json

    monkeypatch.setattr(
        "agentguard_mcp.mcp_client.validate_local_mcp",
        lambda _: {"ok": True, "audit_count": 3, "public_fault_parameters": {}},
    )
    config = {
        "seed": 20260626,
        "counts": {"train": 48, "validation": 24, "test": 24, "challenge": 12, "fixture": 8},
        "reference_bank_size": 24,
        "bootstrap_resamples": 20,
        "generate_figures": False,
    }
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    output = tmp_path / "run"
    run_smoke(config_path, output)
    mcp = json.loads((output / "mcp_integration.json").read_text(encoding="utf-8"))
    mcp["ok"] = False
    write_json(output / "mcp_integration.json", mcp)
    write_json(output / "artifact_checksums.json", collect_artifact_checksums(output))
    result = verify_artifact_checksums(output)
    assert not result["ok"]
    assert result["mcp_evidence"]["reason"] == "mcp_validation_not_successful"


def test_output_directory_guard_refuses_source_repository_from_another_working_directory(tmp_path):
    from agentguard_mcp.utils import safe_reset_output_dir

    repository_root = __import__("pathlib").Path(__file__).resolve().parents[1]
    with pytest.raises(ValueError, match="unsafe output path"):
        safe_reset_output_dir(repository_root, working_directory=tmp_path)


def test_improvement_attachment_rejects_unverified_canonical_smoke_source(tmp_path):
    from agentguard_mcp.improvement_driver import _verify_canonical_smoke_source
    from agentguard_mcp.utils import collect_artifact_checksums, write_json

    source = tmp_path / "canonical" / "mcp_integration.json"
    source.parent.mkdir(parents=True)
    write_json(source, {"ok": True, "audit_count": 3, "public_fault_parameters": {}})
    write_json(
        source.parent / "run_manifest.json",
        {
            "mcp_transport_validated": True,
            "artifact_integrity": {"status": "NOT_VERIFIED"},
            "source_fingerprint": "test-fingerprint",
        },
    )
    write_json(source.parent / "artifact_checksums.json", collect_artifact_checksums(source.parent))
    with pytest.raises(ValueError, match="verified artifact integrity"):
        _verify_canonical_smoke_source(source)
