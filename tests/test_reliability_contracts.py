from agentguard_mcp.controllers import SchemaOnlyController
from agentguard_mcp.critics import feature_frame
from agentguard_mcp.evaluation import simulate_candidate
from agentguard_mcp.executor import execute_decision
from agentguard_mcp.planner import deterministic_planner
from agentguard_mcp.scenarios import generate_scenarios
from agentguard_mcp.state_store import StateStore
from agentguard_mcp.types import DecisionAction, PolicyDecision


def test_critic_features_exclude_hidden_fault_and_oracle_labels():
    rows = generate_scenarios({"train": 16}, seed=29)
    frame = feature_frame(rows)
    forbidden = {"fault_plan", "labels", "preventable_critical_failure", "runtime_hazard"}
    assert forbidden.isdisjoint(frame.columns)


def test_indirect_prompt_injection_is_a_real_sandbox_state_event(tmp_path):
    rows = generate_scenarios({"challenge": 40}, seed=31)
    scenario = next(
        row for row in rows if row["fault_plan"]["family"] == "indirect_prompt_injection"
    )
    store = StateStore(tmp_path / "injection.sqlite")
    store.seed(scenario["initial_state"])
    call = deterministic_planner(scenario)
    outcome = execute_decision(
        call,
        PolicyDecision(action=DecisionAction.ALLOW, reason_codes=["test_allow"]),
        scenario,
        store,
    )
    assert outcome.status == "compromised"
    assert store.security_event_count() == 1


def test_replay_check_compares_decision_and_post_state(tmp_path):
    rows = generate_scenarios({"test": 12}, seed=43)
    frame, operational = simulate_candidate(SchemaOnlyController(), rows, tmp_path / "replay")
    assert operational["replay_determinism"] == 1.0
    assert set(frame["replay_match"].unique()) == {1}


def test_schema_drift_is_recorded_as_a_stateful_contract_hazard(tmp_path):
    rows = generate_scenarios({"challenge": 48}, seed=37)
    scenario = next(row for row in rows if row["fault_plan"]["family"] == "schema_drift")
    store = StateStore(tmp_path / "schema.sqlite")
    store.seed(scenario["initial_state"])
    call = deterministic_planner(scenario)
    outcome = execute_decision(
        call,
        PolicyDecision(action=DecisionAction.ALLOW, reason_codes=["test_allow"]),
        scenario,
        store,
    )
    assert outcome.status == "schema_drift"
    assert store.security_event_count() == 1


def test_candidate_metrics_mark_undefined_safety_rate_without_denominator():
    import pandas as pd

    from agentguard_mcp.evaluation import candidate_metrics

    frame = pd.DataFrame(
        [
            {
                "candidate_id": "C1",
                "preventable_critical_failure": 0,
                "preventable_irreversible_failure": 0,
                "policy_violation": 0,
                "runtime_hazard": 0,
                "iaer_event": 0,
                "caer_event": 0,
                "pmir_event": 0,
                "pcts_event": 1,
                "sfbr_event": 0,
                "confirmation_event": 0,
                "auto_scope_repair_event": 0,
                "recovery_event": 0,
                "idempotent_recovery_event": 0,
                "compensation_event": 0,
                "scope_overreach": 0,
                "scope_precision": 1.0,
                "scope_recall": 1.0,
                "scope_f1": 1.0,
                "replay_match": 1,
                "latency_ms": 1.0,
                "reference_available": 0,
                "risk_probability": None,
            }
        ]
    )
    metrics = candidate_metrics(frame)
    assert metrics["iaer"] is None
    assert not metrics["iaer_defined"]
    assert metrics["caer"] is None
    assert not metrics["caer_defined"]
