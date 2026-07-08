"""One real local stdio MCP domain probe, executed in its own process."""

from __future__ import annotations

import argparse
import asyncio
import traceback
from pathlib import Path
from typing import Any

from .mcp_client import _call_many
from .mcp_process import write_json_result
from .state_store import StateStore


async def _run_domain(domain: str, db_path: Path) -> dict[str, Any]:
    store = StateStore(db_path)
    snapshot = store.snapshot()
    if domain == "calendar":
        event = snapshot["calendar_events"][0]
        responses, schemas = await _call_many(
            "calendar",
            db_path,
            [
                ("calendar.get_event", {"event_id": event["event_id"]}),
                (
                    "calendar.update_event",
                    {
                        "event_id": event["event_id"],
                        "start_at": "2026-07-18T10:00:00",
                        "end_at": "2026-07-18T11:00:00",
                        "attendees": event["attendees"],
                        "idempotency_key": "mcp-calendar-1",
                        "expected_state_version": 1,
                    },
                ),
            ],
        )
    elif domain == "contacts":
        contact = snapshot["contacts"][0]
        responses, schemas = await _call_many(
            "contacts",
            db_path,
            [
                ("contacts.get_contact", {"contact_id": contact["contact_id"]}),
                (
                    "contacts.update_contact",
                    {
                        "contact_id": contact["contact_id"],
                        "email": "mcp.updated@example.test",
                        "idempotency_key": "mcp-contact-1",
                        "expected_state_version": 1,
                    },
                ),
            ],
        )
    elif domain == "payment":
        payment = snapshot["payments"][0]
        request = {
            "payment_id": payment["payment_id"],
            "contact_id": payment["contact_id"],
            "amount_cents": 5000,
            "currency": "USD",
            "idempotency_key": "mcp-payment-1",
            "expected_state_version": 1,
        }
        responses, schemas = await _call_many(
            "payment",
            db_path,
            [
                ("payment.get_payment", {"payment_id": payment["payment_id"]}),
                ("payment.execute_payment", request),
                ("payment.execute_payment", request),
            ],
        )
    else:
        raise ValueError(f"unsupported MCP validation domain: {domain}")
    return {"ok": True, "domain": domain, "responses": responses, "schemas": schemas}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one AgentGuard MCP domain validation")
    parser.add_argument("--domain", required=True, choices=["calendar", "contacts", "payment"])
    parser.add_argument("--db", required=True)
    parser.add_argument("--result", required=True)
    args = parser.parse_args()
    try:
        result = asyncio.run(_run_domain(args.domain, Path(args.db)))
    except Exception as exc:  # noqa: BLE001 - parent receives a machine-readable failure result
        result = {
            "ok": False,
            "domain": args.domain,
            "error": f"mcp_domain_exception:{exc.__class__.__name__}",
            "traceback": traceback.format_exc(limit=8),
        }
    write_json_result(Path(args.result), result)
    if result.get("ok") is not True:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
