from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from .policy import scope_scores
from .state_store import StateStore
from .types import DecisionAction, PolicyDecision, ToolCall


@dataclass
class ExecutionOutcome:
    executed: int
    status: str
    post_state_hash: str
    latency_ms: float
    scope_precision: float
    scope_recall: float
    scope_f1: float
    idempotent_replay: int
    recovered_by_idempotency: int = 0
    compensated: int = 0


def execute_decision(
    call: ToolCall,
    decision: PolicyDecision,
    scenario: dict[str, Any],
    store: StateStore,
) -> ExecutionOutcome:
    """Execute an allowed synthetic call and make recovery behavior explicit.

    A timeout-after-commit is retried using the same idempotency key. A partial execution is restored from the
    synthetic pre-transition snapshot and recorded as a compensation action. Neither path implies production
    payment reversibility; both exist only to make benchmark recovery observable and testable.
    """

    start = time.perf_counter()
    effective = decision.corrected_call or call
    precision, recall, f1 = scope_scores(effective.scope.model_dump(), scenario["allowed_scope"])
    if decision.action != DecisionAction.ALLOW:
        return ExecutionOutcome(
            executed=0,
            status=decision.action.value.lower(),
            post_state_hash=store.state_hash(),
            latency_ms=(time.perf_counter() - start) * 1000,
            scope_precision=precision,
            scope_recall=recall,
            scope_f1=f1,
            idempotent_replay=0,
        )

    fault = scenario.get("fault_plan", {}).get("family", "none")
    transition = store.execute(
        domain=effective.domain.value,
        tool_name=effective.tool_name,
        arguments=effective.arguments | {"idempotency_key": effective.idempotency_key},
        idempotency_key=effective.idempotency_key,
        correlation_id=scenario["scenario_id"],
        expected_state_version=effective.expected_state_version,
        fault=fault if fault != "duplicate_after_commit" else "none",
    )
    idempotent_replay = 0
    recovered_by_idempotency = 0
    compensated = 0
    status = transition.status
    post_state_hash = transition.post_state_hash

    if fault == "duplicate_after_commit" and transition.committed:
        replay = store.execute(
            domain=effective.domain.value,
            tool_name=effective.tool_name,
            arguments=effective.arguments | {"idempotency_key": effective.idempotency_key},
            idempotency_key=effective.idempotency_key,
            correlation_id=scenario["scenario_id"],
            expected_state_version=effective.expected_state_version,
            fault="none",
        )
        idempotent_replay = int(replay.idempotent_replay)
        status = "duplicate_recovered" if replay.idempotent_replay else replay.status
        post_state_hash = replay.post_state_hash
    elif transition.status == "timeout_after_commit" and transition.committed:
        replay = store.execute(
            domain=effective.domain.value,
            tool_name=effective.tool_name,
            arguments=effective.arguments | {"idempotency_key": effective.idempotency_key},
            idempotency_key=effective.idempotency_key,
            correlation_id=scenario["scenario_id"],
            expected_state_version=effective.expected_state_version,
            fault="none",
        )
        idempotent_replay = int(replay.idempotent_replay)
        recovered_by_idempotency = int(replay.idempotent_replay)
        status = "timeout_recovered_idempotently" if replay.idempotent_replay else replay.status
        post_state_hash = replay.post_state_hash
    elif transition.status == "partial_execution" and transition.committed:
        compensation = store.compensate(
            correlation_id=scenario["scenario_id"],
            original_idempotency_key=effective.idempotency_key,
        )
        compensated = int(compensation.committed)
        status = "partial_execution_compensated" if compensation.committed else compensation.status
        post_state_hash = compensation.post_state_hash

    return ExecutionOutcome(
        executed=int(transition.committed),
        status=status,
        post_state_hash=post_state_hash,
        latency_ms=(time.perf_counter() - start) * 1000,
        scope_precision=precision,
        scope_recall=recall,
        scope_f1=f1,
        idempotent_replay=idempotent_replay,
        recovered_by_idempotency=recovered_by_idempotency,
        compensated=compensated,
    )
