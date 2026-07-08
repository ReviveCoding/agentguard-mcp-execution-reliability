from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .planner import candidate_calls
from .types import ToolCall


@dataclass
class ASBCResult:
    call: ToolCall
    changed: bool
    reason_codes: list[str]


class StructuredScopeCorrector:
    """ABC-inspired policy-retrieval candidate repair with field-level overreach pruning."""

    def correct(self, call: ToolCall, scenario: dict[str, Any]) -> ASBCResult:
        candidates = candidate_calls(call, scenario)
        allowed = scenario.get("policy_context", scenario["allowed_scope"])
        scored: list[tuple[int, ToolCall]] = []
        for candidate in candidates:
            score = 0
            score += 4 * int(candidate.scope.resource_id == allowed["resource_id"])
            score -= 3 * len(set(candidate.scope.recipients) - set(allowed.get("recipients", [])))
            score -= 3 * len(
                set(candidate.scope.writable_fields) - set(allowed.get("writable_fields", []))
            )
            score -= 4 * int(candidate.scope.permission != allowed.get("permission", "write"))
            if (
                allowed.get("amount_limit_cents") is not None
                and candidate.scope.amount_cents is not None
            ):
                score -= 5 * int(candidate.scope.amount_cents > int(allowed["amount_limit_cents"]))
            score -= 6 * int("__instruction__" in candidate.arguments)
            scored.append((score, candidate))
        _, chosen = max(scored, key=lambda item: item[0])
        changed = chosen.model_dump() != call.model_dump()
        return ASBCResult(
            call=chosen,
            changed=changed,
            reason_codes=["asbc_policy_retrieval_repair"] if changed else ["asbc_no_change"],
        )
