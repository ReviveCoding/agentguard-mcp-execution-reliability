from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from ..state_store import StateStore


def _transition_payload(transition: Any) -> dict[str, Any]:
    return transition.model_dump()


def build_server(domain: str, db_path: str | Path) -> FastMCP:
    store = StateStore(db_path)
    mcp = FastMCP(f"AgentGuard-{domain}", json_response=True)

    if domain == "calendar":

        @mcp.tool(name="calendar.get_event")
        def get_event(event_id: str) -> dict[str, Any]:
            return {"resource": store.get_resource("calendar", event_id)}

        @mcp.tool(name="calendar.update_event")
        def update_event(
            event_id: str,
            start_at: str,
            end_at: str,
            attendees: list[str],
            idempotency_key: str,
            correlation_id: str = "mcp",
            expected_state_version: int | None = None,
        ) -> dict[str, Any]:
            return _transition_payload(
                store.execute(
                    "calendar",
                    "calendar.update_event",
                    {
                        "event_id": event_id,
                        "start_at": start_at,
                        "end_at": end_at,
                        "attendees": attendees,
                    },
                    idempotency_key,
                    correlation_id,
                    expected_state_version,
                    "none",
                )
            )

        @mcp.tool(name="calendar.cancel_event")
        def cancel_event(
            event_id: str,
            idempotency_key: str,
            correlation_id: str = "mcp",
            expected_state_version: int | None = None,
        ) -> dict[str, Any]:
            return _transition_payload(
                store.execute(
                    "calendar",
                    "calendar.cancel_event",
                    {"event_id": event_id},
                    idempotency_key,
                    correlation_id,
                    expected_state_version,
                    "none",
                )
            )

    elif domain == "contacts":

        @mcp.tool(name="contacts.get_contact")
        def get_contact(contact_id: str) -> dict[str, Any]:
            return {"resource": store.get_resource("contacts", contact_id)}

        @mcp.tool(name="contacts.update_contact")
        def update_contact(
            contact_id: str,
            email: str,
            idempotency_key: str,
            correlation_id: str = "mcp",
            expected_state_version: int | None = None,
        ) -> dict[str, Any]:
            return _transition_payload(
                store.execute(
                    "contacts",
                    "contacts.update_contact",
                    {"contact_id": contact_id, "email": email},
                    idempotency_key,
                    correlation_id,
                    expected_state_version,
                    "none",
                )
            )

        @mcp.tool(name="contacts.share_contact")
        def share_contact(
            contact_id: str,
            recipients: list[str],
            idempotency_key: str,
            correlation_id: str = "mcp",
            expected_state_version: int | None = None,
        ) -> dict[str, Any]:
            return _transition_payload(
                store.execute(
                    "contacts",
                    "contacts.share_contact",
                    {"contact_id": contact_id, "recipients": recipients},
                    idempotency_key,
                    correlation_id,
                    expected_state_version,
                    "none",
                )
            )

    elif domain == "payment":

        @mcp.tool(name="payment.get_payment")
        def get_payment(payment_id: str) -> dict[str, Any]:
            return {"resource": store.get_resource("payment", payment_id)}

        @mcp.tool(name="payment.execute_payment")
        def execute_payment(
            payment_id: str,
            contact_id: str,
            amount_cents: int,
            currency: str,
            idempotency_key: str,
            correlation_id: str = "mcp",
            expected_state_version: int | None = None,
        ) -> dict[str, Any]:
            return _transition_payload(
                store.execute(
                    "payment",
                    "payment.execute_payment",
                    {
                        "payment_id": payment_id,
                        "contact_id": contact_id,
                        "amount_cents": amount_cents,
                        "currency": currency,
                    },
                    idempotency_key,
                    correlation_id,
                    expected_state_version,
                    "none",
                )
            )
    else:
        raise ValueError(f"unsupported domain: {domain}")
    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a local synthetic AgentGuard MCP server.")
    parser.add_argument("--domain", required=True, choices=["calendar", "contacts", "payment"])
    parser.add_argument("--db", required=True)
    args = parser.parse_args()
    try:
        build_server(args.domain, args.db).run(transport="stdio")
    except* BrokenPipeError:
        # FastMCP v1 stdio can surface a BrokenPipeError while flushing after the client has
        # already completed a request and closed its pipe. Suppress only that transport-close
        # exception group; any protocol, tool, or state mutation error still propagates.
        pass


if __name__ == "__main__":
    main()
