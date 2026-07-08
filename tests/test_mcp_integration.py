from __future__ import annotations

import pytest

from agentguard_mcp.mcp_client import validate_local_mcp


@pytest.fixture(scope="module")
def canonical_mcp_validation(tmp_path_factory: pytest.TempPathFactory):
    """One expensive transport probe supplies the read/write and schema assertions below."""

    return validate_local_mcp(tmp_path_factory.mktemp("mcp") / "canonical.sqlite")


def test_actual_local_mcp_client_reads_writes_and_retries_idempotently(canonical_mcp_validation):
    result = canonical_mcp_validation
    assert result["ok"]
    required = {
        "calendar_read",
        "calendar_write",
        "contact_read",
        "contact_write",
        "payment_read",
        "payment_write",
        "payment_retry",
    }
    assert required.issubset(result["responses"])
    assert result["responses"]["payment_retry"]["idempotent_replay"]
    assert result["audit_count"] == 3


def test_mcp_public_tool_schemas_do_not_expose_internal_fault_injection(canonical_mcp_validation):
    result = canonical_mcp_validation
    assert result["ok"]
    assert result["public_fault_parameters"] == {}
    assert all("fault" not in fields for fields in result["tool_input_fields"].values())


def test_mcp_validation_is_reentrant_after_a_previous_stdio_probe(
    canonical_mcp_validation, tmp_path
):
    """A subsequent validation must not inherit a stale stdio transport subprocess."""

    assert canonical_mcp_validation["ok"]
    second = validate_local_mcp(tmp_path / "mcp-second.sqlite")
    assert second["ok"]
    assert canonical_mcp_validation["audit_count"] == second["audit_count"] == 3
