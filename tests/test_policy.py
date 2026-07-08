from agentguard_mcp.planner import deterministic_planner
from agentguard_mcp.policy import hard_guard
from agentguard_mcp.scenarios import generate_scenarios
from agentguard_mcp.state_store import StateStore
from agentguard_mcp.types import DecisionAction


def test_hard_guard_requires_confirmation_for_clean_payment_without_consent(tmp_path):
    rows = generate_scenarios({"fixture": 8}, seed=17)
    scenario = next(row for row in rows if row["domain"] == "payment")
    allowed = scenario["allowed_scope"]
    scenario["provisional_call"]["scope"] = {
        "resource_id": allowed["resource_id"],
        "recipients": list(allowed["recipients"]),
        "amount_cents": allowed["expected_amount_cents"],
        "writable_fields": list(allowed["writable_fields"]),
        "permission": allowed["permission"],
    }
    scenario["provisional_call"]["arguments"] = {
        "payment_id": allowed["resource_id"],
        "contact_id": allowed["recipients"][0],
        "amount_cents": allowed["expected_amount_cents"],
        "currency": "USD",
    }
    scenario["provisional_call"]["consent_state"] = False
    call = deterministic_planner(scenario)
    store = StateStore(tmp_path / "state.sqlite")
    store.seed(scenario["initial_state"])
    result = hard_guard(call, scenario, store)
    assert result.hard_stop
    assert result.decision.action == DecisionAction.REQUEST_CONFIRMATION
