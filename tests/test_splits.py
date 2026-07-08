import pytest

from agentguard_mcp.scenarios import assert_group_leakage_free, generate_scenarios


def test_generated_groups_do_not_cross_splits():
    rows = generate_scenarios({"train": 30, "validation": 10, "test": 10}, seed=17)
    assert_group_leakage_free(rows)


def test_group_leakage_audit_fails_on_violation():
    rows = generate_scenarios({"train": 2, "validation": 1}, seed=18)
    rows[-1]["group_key"] = rows[0]["group_key"]
    with pytest.raises(AssertionError):
        assert_group_leakage_free(rows)
