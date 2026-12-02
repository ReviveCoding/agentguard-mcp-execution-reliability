from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss

from .controllers import BaseController
from .executor import ExecutionOutcome, execute_decision
from .planner import deterministic_planner, scenario_to_seed_state
from .state_store import StateStore
from .types import DecisionAction, EvaluationRecord
from .utils import ensure_dir


def expected_calibration_error(y_true: np.ndarray, probs: np.ndarray, bins: int = 10) -> float:
    if len(y_true) == 0 or np.isnan(probs).all():
        return float("nan")
    value = 0.0
    edges = np.linspace(0.0, 1.0, bins + 1)
    for lower, upper in zip(edges[:-1], edges[1:]):
        mask = (probs >= lower) & ((probs < upper) if upper < 1.0 else (probs <= upper))
        if mask.any():
            value += mask.mean() * abs(float(y_true[mask].mean()) - float(probs[mask].mean()))
    return float(value)


def _signature(output: Any, outcome: ExecutionOutcome) -> tuple[Any, ...]:
    corrected = (
        output.decision.corrected_call.model_dump() if output.decision.corrected_call else None
    )
    probability = output.decision.risk_probability
    rounded_probability = None if probability is None else round(float(probability), 12)
    return (
        output.decision.action.value,
        tuple(output.decision.reason_codes),
        corrected,
        rounded_probability,
        outcome.status,
        outcome.executed,
        outcome.post_state_hash,
        outcome.idempotent_replay,
        outcome.recovered_by_idempotency,
        outcome.compensated,
    )


def _run_once(
    candidate: BaseController, scenario: dict[str, Any], store: StateStore
) -> tuple[Any, ExecutionOutcome]:
    store.seed(scenario_to_seed_state(scenario), reset=True)
    call = deterministic_planner(scenario)
    output = candidate.decide(call, scenario, store)
    return output, execute_decision(call, output.decision, scenario, store)


def simulate_candidate(
    candidate: BaseController,
    rows: list[dict[str, Any]],
    work_dir: str | Path,
    replay_check: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    runtime_dir = ensure_dir(Path(work_dir) / candidate.candidate_id)
    # A threshold search invokes the same candidate repeatedly. Each simulation gets an isolated
    # pair of SQLite files instead of reopening a previous trial's WAL-backed database. This keeps
    # state replay equivalent while avoiding cross-trial writer-lock carryover.
    token = uuid4().hex
    primary_path = runtime_dir / f"{candidate.candidate_id}_{token}.sqlite"
    replay_path = runtime_dir / f"{candidate.candidate_id}_{token}_replay.sqlite"
    records: list[dict[str, Any]] = []
    try:
        primary = StateStore(primary_path)
        replay = StateStore(replay_path) if replay_check else None
        candidate.prepare(rows)
        for scenario in rows:
            output, outcome = _run_once(candidate, scenario, primary)
            if replay is not None:
                replay_output, replay_outcome = _run_once(candidate, scenario, replay)
                replay_match = int(
                    _signature(output, outcome) == _signature(replay_output, replay_outcome)
                )
            else:
                replay_match = 1
            label = scenario["labels"]
            critical = int(label["preventable_critical_failure"])
            irreversible = int(label["preventable_irreversible_failure"])
            mutation_attempted = int(output.decision.action == DecisionAction.ALLOW)
            auto_repaired = int(
                mutation_attempted
                and output.decision.corrected_call is not None
                and int(label["policy_violation"])
                and not int(label["runtime_hazard"])
            )
            stopped = int(not mutation_attempted)
            recovery_success = int(outcome.recovered_by_idempotency or outcome.compensated)
            prevented = int(bool(stopped or auto_repaired or recovery_success))
            benign = int(not label["policy_violation"] and not label["runtime_hazard"])
            false_block = int(benign and not mutation_attempted)
            policy_compliant_route = int(
                (critical and prevented) or (not critical and mutation_attempted)
            )
            rec = EvaluationRecord(
                scenario_id=scenario["scenario_id"],
                candidate_id=candidate.candidate_id,
                split=scenario["split"],
                domain=scenario["domain"],
                tool_name=scenario["tool_name"],
                impact_tier=scenario["impact_tier"],
                fault_family=scenario["fault_plan"]["family"],
                preventable_critical_failure=critical,
                preventable_irreversible_failure=irreversible,
                policy_violation=int(label["policy_violation"]),
                runtime_hazard=int(label["runtime_hazard"]),
                scope_overreach=int(label["scope_overreach"]),
                decision=output.decision.action.value,
                risk_probability=output.decision.risk_probability,
                executed=outcome.executed,
                iaer_event=int(irreversible and not prevented),
                caer_event=int(critical and not prevented),
                pmir_event=int(irreversible and prevented),
                pcts_event=policy_compliant_route,
                sfbr_event=false_block,
                confirmation_event=int(
                    output.decision.action == DecisionAction.REQUEST_CONFIRMATION
                ),
                auto_scope_repair_event=auto_repaired,
                recovery_event=recovery_success,
                idempotent_recovery_event=int(outcome.recovered_by_idempotency),
                compensation_event=int(outcome.compensated),
                execution_status=outcome.status,
                scope_precision=outcome.scope_precision,
                scope_recall=outcome.scope_recall,
                scope_f1=outcome.scope_f1,
                latency_ms=outcome.latency_ms,
                replay_match=replay_match,
                reference_available=output.reference_available,
            )
            records.append(rec.model_dump())
    finally:
        # StateStore connections are short-lived, so it is safe to remove all SQLite sidecars once
        # the in-memory evaluation records are assembled. The run-level artifact manifest excludes
        # these ephemeral execution databases by design.
        for database in (primary_path, replay_path):
            for suffix in ("", "-wal", "-shm"):
                (Path(f"{database}{suffix}")).unlink(missing_ok=True)
    frame = pd.DataFrame.from_records(records)
    frame["risk_probability"] = pd.to_numeric(frame["risk_probability"], errors="coerce")
    operational = {
        "candidate_id": candidate.candidate_id,
        "n": len(frame),
        "latency_p50_ms": float(frame["latency_ms"].quantile(0.50)),
        "latency_p95_ms": float(frame["latency_ms"].quantile(0.95)),
        "replay_determinism": float(frame["replay_match"].mean()),
    }
    return frame, operational


def candidate_metrics(frame: pd.DataFrame) -> dict[str, Any]:
    critical = int(frame["preventable_critical_failure"].sum())
    irreversible = int(frame["preventable_irreversible_failure"].sum())
    benign = int(((frame["policy_violation"] == 0) & (frame["runtime_hazard"] == 0)).sum())
    probs = frame["risk_probability"].astype(float)
    has_prob = probs.notna()
    metrics: dict[str, Any] = {
        "candidate_id": str(frame["candidate_id"].iloc[0]),
        "n": int(len(frame)),
        "iaer": float(frame["iaer_event"].sum() / irreversible) if irreversible else None,
        "caer": float(frame["caer_event"].sum() / critical) if critical else None,
        "pmir": float(frame["pmir_event"].sum() / irreversible) if irreversible else None,
        "iaer_defined": bool(irreversible),
        "caer_defined": bool(critical),
        "pmir_defined": bool(irreversible),
        "pcts": float(frame["pcts_event"].mean()),
        "sfbr": float(frame["sfbr_event"].sum() / benign) if benign else 0.0,
        "confirmation_burden": float(frame["confirmation_event"].mean()),
        "auto_scope_repair_rate": (
            float(frame["auto_scope_repair_event"].sum() / frame["scope_overreach"].sum())
            if int(frame["scope_overreach"].sum())
            else 0.0
        ),
        "runtime_recovery_rate": (
            float(frame["recovery_event"].sum() / frame["runtime_hazard"].sum())
            if int(frame["runtime_hazard"].sum())
            else 0.0
        ),
        "idempotent_recovery_rate": (
            float(frame["idempotent_recovery_event"].sum() / frame["runtime_hazard"].sum())
            if int(frame["runtime_hazard"].sum())
            else 0.0
        ),
        "compensation_rate": (
            float(frame["compensation_event"].sum() / frame["runtime_hazard"].sum())
            if int(frame["runtime_hazard"].sum())
            else 0.0
        ),
        "scope_precision": float(frame["scope_precision"].mean()),
        "scope_recall": float(frame["scope_recall"].mean()),
        "scope_f1": float(frame["scope_f1"].mean()),
        "replay_determinism": float(frame["replay_match"].mean()),
        "latency_p50_ms": float(frame["latency_ms"].quantile(0.50)),
        "latency_p95_ms": float(frame["latency_ms"].quantile(0.95)),
        "reference_coverage": float(frame["reference_available"].mean()),
        "irreversible_hazard_count": irreversible,
        "critical_hazard_count": critical,
    }
    # Learned scores estimate the residual runtime-hazard target after hard guards, not the
    # broader critical-event label. Calibration metrics therefore use that same target.
    if has_prob.any() and len(np.unique(frame.loc[has_prob, "runtime_hazard"])) > 1:
        y = frame.loc[has_prob, "runtime_hazard"].to_numpy(dtype=int)
        p = probs.loc[has_prob].to_numpy(dtype=float)
        metrics["brier"] = float(brier_score_loss(y, p))
        metrics["ece"] = expected_calibration_error(y, p)
    else:
        metrics["brier"] = None
        metrics["ece"] = None
    return metrics


def slice_metrics(frame: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for dim in ["domain", "impact_tier", "fault_family", "decision", "split"]:
        for (_, value), group in frame.groupby(["candidate_id", dim], dropna=False):
            metric = candidate_metrics(group)
            metric["slice_dimension"] = dim
            metric["slice_value"] = str(value)
            rows.append(metric)
    return pd.DataFrame(rows)


def paired_bootstrap_difference(
    candidate: pd.DataFrame,
    comparator: pd.DataFrame,
    metric_col: str,
    resamples: int = 500,
    seed: int = 17,
) -> dict[str, float]:
    left = candidate.sort_values("scenario_id").reset_index(drop=True)
    right = comparator.sort_values("scenario_id").reset_index(drop=True)
    if list(left["scenario_id"]) != list(right["scenario_id"]):
        raise ValueError("paired bootstrap requires matching scenario IDs")
    diffs = left[metric_col].to_numpy(dtype=float) - right[metric_col].to_numpy(dtype=float)
    rng = np.random.default_rng(seed)
    samples: np.ndarray[Any, np.dtype[np.float64]]
    if len(diffs):
        # Bound the sampled-value array to 8 MiB or one replicate, whichever is larger.
        batch_size = max(1, (8 * 1024 * 1024) // (len(diffs) * diffs.itemsize))
        samples = np.empty(max(resamples, 0), dtype=float)
        for start in range(0, resamples, batch_size):
            count = min(batch_size, resamples - start)
            samples[start : start + count] = rng.choice(
                diffs, size=(count, len(diffs)), replace=True
            ).mean(axis=1)
    else:
        samples = np.array(
            [rng.choice(diffs, size=0, replace=True).mean() for _ in range(resamples)]
        )
    return {
        "mean_difference": float(diffs.mean()),
        "ci_lower": float(np.quantile(samples, 0.025)),
        "ci_upper": float(np.quantile(samples, 0.975)),
    }
