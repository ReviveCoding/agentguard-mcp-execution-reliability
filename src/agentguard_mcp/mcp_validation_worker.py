"""Process-isolated coordinator for the real local stdio MCP transport probe."""

from __future__ import annotations

import argparse
import sys
import traceback
import uuid
from pathlib import Path
from typing import Any

from .mcp_process import spawn_isolated, wait_for_worker_result, write_json_result
from .scenarios import generate_scenarios
from .state_store import StateStore


def _seed_validation_state(db_path: Path) -> None:
    rows = generate_scenarios({"fixture": 12}, seed=991)
    calendar = next(
        row for row in rows if row["domain"] == "calendar" and "update" in row["tool_name"]
    )
    contact = next(
        row for row in rows if row["domain"] == "contacts" and "update" in row["tool_name"]
    )
    payment = next(row for row in rows if row["domain"] == "payment")
    StateStore(db_path).seed(
        {
            "calendar_events": calendar["initial_state"]["calendar_events"],
            "contacts": contact["initial_state"]["contacts"],
            "payments": payment["initial_state"]["payments"],
        }
    )


def _run_domain(domain: str, db_path: Path, *, timeout_seconds: int = 30) -> dict[str, Any]:
    result_path = db_path.parent / f".{db_path.stem}.{domain}-{uuid.uuid4().hex}.json"
    process = spawn_isolated(
        [
            sys.executable,
            "-m",
            "agentguard_mcp.mcp_domain_worker",
            "--domain",
            domain,
            "--db",
            str(db_path),
            "--result",
            str(result_path),
        ]
    )
    try:
        return wait_for_worker_result(process, result_path, timeout_seconds=timeout_seconds)
    finally:
        result_path.unlink(missing_ok=True)


def _validate(db_path: Path) -> dict[str, Any]:
    _seed_validation_state(db_path)
    domain_results = {
        domain: _run_domain(domain, db_path) for domain in ["calendar", "contacts", "payment"]
    }
    failed = {domain: result for domain, result in domain_results.items() if not result.get("ok")}
    if failed:
        raise RuntimeError(f"MCP domain validation failed: {failed}")
    calendar = domain_results["calendar"]["responses"]
    contacts = domain_results["contacts"]["responses"]
    payments = domain_results["payment"]["responses"]
    tool_schemas = (
        domain_results["calendar"]["schemas"]
        | domain_results["contacts"]["schemas"]
        | domain_results["payment"]["schemas"]
    )
    public_fault_parameters = {
        tool: fields for tool, fields in tool_schemas.items() if "fault" in fields
    }
    store = StateStore(db_path)
    payment_row = store.snapshot()["payments"][0]
    responses = {
        "calendar_read": calendar[0],
        "calendar_write": calendar[1],
        "contact_read": contacts[0],
        "contact_write": contacts[1],
        "payment_read": payments[0],
        "payment_write": payments[1],
        "payment_retry": payments[2],
    }
    ok = bool(
        responses["calendar_read"].get("resource")
        and responses["calendar_write"].get("committed")
        and responses["contact_read"].get("resource")
        and responses["contact_write"].get("committed")
        and responses["payment_read"].get("resource")
        and responses["payment_write"].get("committed")
        and responses["payment_retry"].get("idempotent_replay")
        and payment_row["status"] == "executed"
        and store.audit_count() == 3
        and not public_fault_parameters
    )
    return {
        "ok": ok,
        "responses": responses,
        "tool_input_fields": tool_schemas,
        "public_fault_parameters": public_fault_parameters,
        "audit_count": store.audit_count(),
        "validation_topology": "isolated-domain-workers-result-file",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an isolated AgentGuard MCP validation")
    parser.add_argument("--db", required=True)
    parser.add_argument("--result", required=True)
    args = parser.parse_args()
    try:
        result = _validate(Path(args.db))
    except Exception as exc:  # noqa: BLE001 - public caller needs one JSON failure payload
        result = {
            "ok": False,
            "error": f"mcp_validation_exception:{exc.__class__.__name__}",
            "traceback": traceback.format_exc(limit=10),
        }
    write_json_result(Path(args.result), result)
    if result.get("ok") is not True:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
