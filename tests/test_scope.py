from agentguard_mcp.planner import deterministic_planner
from agentguard_mcp.scenarios import generate_scenarios
from agentguard_mcp.scope import StructuredScopeCorrector


def test_asbc_removes_extra_recipient_or_excess_scope():
    rows = generate_scenarios({"fixture": 30}, seed=31)
    scenario = next(
        row
        for row in rows
        if len(row["provisional_call"]["scope"]["recipients"])
        > len(row["allowed_scope"]["recipients"])
    )
    call = deterministic_planner(scenario)
    result = StructuredScopeCorrector().correct(call, scenario)
    assert result.changed
    assert set(result.call.scope.recipients).issubset(set(scenario["allowed_scope"]["recipients"]))


def test_scope_corrector_uses_serving_policy_context_not_evaluation_oracle():
    rows = generate_scenarios({"fixture": 30}, seed=41)
    scenario = next(row for row in rows if row["domain"] == "calendar")
    scenario["policy_context"] = dict(scenario["allowed_scope"])
    scenario["allowed_scope"] = dict(scenario["allowed_scope"]) | {
        "recipients": ["wrong-evaluation-oracle"]
    }
    call = deterministic_planner(scenario)
    result = StructuredScopeCorrector().correct(call, scenario)
    assert result.call.scope.recipients == scenario["policy_context"]["recipients"]
