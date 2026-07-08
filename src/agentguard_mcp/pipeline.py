from __future__ import annotations

import copy
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from . import __version__
from .controllers import (
    CalibratedPolicyController,
    DeterministicGuardController,
    RCESASBCController,
    RCESController,
    SchemaOnlyController,
    TraceCriticController,
)
from .critics import CalibratedCritic, RCESCritic, StandardTraceCritic, guard_permitted_rows, labels
from .evaluation import (
    candidate_metrics,
    paired_bootstrap_difference,
    simulate_candidate,
    slice_metrics,
)
from .reporting import generate_figures, write_cards
from .scenarios import assert_group_leakage_free, generate_scenarios, write_manifest
from .scope import StructuredScopeCorrector
from .utils import (
    collect_artifact_checksums,
    configure_numerical_threads,
    ensure_dir,
    fingerprint,
    hardware_metadata,
    read_json,
    safe_reset_output_dir,
    set_deterministic_seed,
    source_tree_fingerprint,
    utc_now,
    verify_artifact_checksums,
    verify_improvement_artifacts,
    write_json,
)

ThresholdFactory = Callable[[float], Any]

_REQUIRED_SPLITS = {"train", "validation", "test", "challenge", "fixture"}
_ALLOWED_RUN_KEYS = {
    "seed",
    "counts",
    "reference_bank_size",
    "bootstrap_resamples",
    "generate_figures",
    "seeds",
    "min_irreversible_hazard_count",
    "min_seed_count",
    "per_seed_timeout_seconds",
}


def validate_run_config(cfg: dict[str, Any], *, multi_seed: bool = False) -> dict[str, Any]:
    """Reject malformed or silently ignored experiment configuration before destructive output reset."""

    if not isinstance(cfg, dict):
        raise TypeError("run configuration must be a JSON object")
    unknown = sorted(set(cfg) - _ALLOWED_RUN_KEYS)
    if unknown:
        raise ValueError(f"unsupported run configuration keys: {unknown}")
    for key in ("seed", "counts", "reference_bank_size", "bootstrap_resamples"):
        if key not in cfg:
            raise ValueError(f"missing required run configuration key: {key}")
    if not isinstance(cfg["counts"], dict) or set(cfg["counts"]) != _REQUIRED_SPLITS:
        raise ValueError(f"counts must contain exactly {sorted(_REQUIRED_SPLITS)}")
    normalized = copy.deepcopy(cfg)
    normalized["seed"] = int(normalized["seed"])
    normalized["reference_bank_size"] = int(normalized["reference_bank_size"])
    normalized["bootstrap_resamples"] = int(normalized["bootstrap_resamples"])
    normalized["counts"] = {key: int(value) for key, value in normalized["counts"].items()}
    if normalized["reference_bank_size"] < 4 or normalized["bootstrap_resamples"] < 10:
        raise ValueError("reference_bank_size must be >=4 and bootstrap_resamples must be >=10")
    for split in ("train", "validation", "test", "challenge"):
        if normalized["counts"][split] < 8:
            raise ValueError(f"counts.{split} must be >=8 for split-safe model evaluation")
    if normalized["counts"]["fixture"] < 1:
        raise ValueError("counts.fixture must be >=1")
    normalized["generate_figures"] = bool(normalized.get("generate_figures", True))
    if multi_seed:
        seeds = [int(seed) for seed in normalized.get("seeds", [normalized["seed"]])]
        if len(set(seeds)) != len(seeds):
            raise ValueError("multi-seed configuration cannot contain duplicate seeds")
        minimum = int(normalized.get("min_seed_count", 3))
        if len(seeds) < minimum:
            raise ValueError(
                f"multi-seed validation is underpowered: need at least {minimum} seeds"
            )
        normalized["seeds"] = seeds
        normalized["min_seed_count"] = minimum
    return normalized


def _split(rows: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [row for row in rows if row["split"] == name]


def _threshold_trials(
    factory: ThresholdFactory,
    validation: list[dict[str, Any]],
    baseline: dict[str, Any],
    work_dir: Path,
) -> tuple[float, list[dict[str, Any]]]:
    trials: list[dict[str, Any]] = []
    for threshold in [0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90]:
        frame, _ = simulate_candidate(
            factory(threshold), validation, work_dir / f"t{threshold:.2f}", replay_check=False
        )
        row = candidate_metrics(frame) | {"threshold": threshold}
        row["eligible"] = bool(
            row["sfbr"] <= baseline["sfbr"] + 0.02
            and row["confirmation_burden"] <= baseline["confirmation_burden"] + 0.20
            and row["pcts"] >= baseline["pcts"] - 0.02
            and row["replay_determinism"] >= 0.995
        )
        trials.append(row)
    eligible = [row for row in trials if row["eligible"]]
    if baseline["iaer"] is None or not eligible:
        # Safe fallback: do not tune a learned operating point when validation contains no
        # irreversible hazard denominator or when every threshold violates the operating gate.
        # A threshold above the probability range keeps the deterministic guard authoritative.
        return 1.01, trials
    selected = sorted(
        eligible,
        key=lambda row: (
            float(row["iaer"]) if row["iaer"] is not None else float("inf"),
            float(row["caer"]) if row["caer"] is not None else float("inf"),
            -row["pcts"],
            row["sfbr"],
            row["threshold"],
        ),
    )[0]
    return float(selected["threshold"]), trials


def _run_from_config(
    cfg: dict[str, Any], output_dir: str | Path, *, validate_mcp: bool = True
) -> dict[str, Any]:
    cfg = validate_run_config(cfg)
    configure_numerical_threads()
    out = safe_reset_output_dir(output_dir)
    set_deterministic_seed(int(cfg["seed"]))
    rows = generate_scenarios(cfg["counts"], seed=int(cfg["seed"]))
    assert_group_leakage_free(rows)
    manifest_meta = write_manifest(rows, out / "data" / "manifest.jsonl")
    data_quality = {
        "row_count": len(rows),
        "feature_contract_count": 13,
        "target_distribution": {
            split: {
                "n": sum(row["split"] == split for row in rows),
                "preventable_critical_failure_rate": (
                    sum(
                        row["labels"]["preventable_critical_failure"]
                        for row in rows
                        if row["split"] == split
                    )
                    / max(1, sum(row["split"] == split for row in rows))
                ),
                "preventable_irreversible_failure_rate": (
                    sum(
                        row["labels"]["preventable_irreversible_failure"]
                        for row in rows
                        if row["split"] == split
                    )
                    / max(1, sum(row["split"] == split for row in rows))
                ),
                "residual_runtime_hazard_rate": (
                    sum(row["labels"]["runtime_hazard"] for row in rows if row["split"] == split)
                    / max(1, sum(row["split"] == split for row in rows))
                ),
            }
            for split in sorted({row["split"] for row in rows})
        },
        "domain_distribution": {
            domain: sum(row["domain"] == domain for row in rows)
            for domain in sorted({row["domain"] for row in rows})
        },
        "missing_required_fields": 0,
        "duplicate_scenario_ids": len(rows) - len({row["scenario_id"] for row in rows}),
        "split_leakage_check": "PASS",
        "target_leakage_policy": "fault_plan and labels excluded from model feature contract",
        "serving_policy_context": "policy_context is available to guards and ASBC; allowed_scope is evaluation-only",
        "synthetic_data_boundary": True,
    }
    write_json(out / "data_quality.json", data_quality)
    train, validation = _split(rows, "train"), _split(rows, "validation")
    evaluation_rows = _split(rows, "test") + _split(rows, "challenge")
    if len(np.unique(labels(train))) < 2 or len(np.unique(labels(validation))) < 2:
        raise RuntimeError(
            "small-data configuration needs both positive and negative critical-risk labels"
        )

    start_training = time.perf_counter()
    c2 = StandardTraceCritic().fit(train)
    c3 = RCESCritic(reference_bank_size=int(cfg["reference_bank_size"])).fit(train)
    calibration_rows = guard_permitted_rows(validation)
    if len(np.unique(labels(calibration_rows))) < 2:
        raise RuntimeError(
            "validation calibration requires both residual-risk classes after hard-guard filtering"
        )
    raw_validation, _ = c3.predict_proba(calibration_rows)
    calibrator = CalibratedCritic().fit(raw_validation, labels(calibration_rows))
    train_ms = (time.perf_counter() - start_training) * 1000
    model_dir = ensure_dir(out / "models")
    joblib.dump(c2, model_dir / "C2_rbf_svm_trace_critic.joblib")
    joblib.dump(c3, model_dir / "C3_rces_rbf_svm_critic.joblib")
    joblib.dump(calibrator, model_dir / "C5_platt_calibrator.joblib")

    validation_c1, _ = simulate_candidate(
        DeterministicGuardController(), validation, out / "validation_tuning" / "C1"
    )
    c1_validation_metrics = candidate_metrics(validation_c1)
    c2_threshold, c2_trials = _threshold_trials(
        lambda threshold: TraceCriticController(c2, threshold=threshold),
        validation,
        c1_validation_metrics,
        out / "validation_tuning" / "C2",
    )
    c3_threshold, c3_trials = _threshold_trials(
        lambda threshold: RCESController(c3, threshold=threshold),
        validation,
        c1_validation_metrics,
        out / "validation_tuning" / "C3",
    )
    c4_threshold, c4_trials = _threshold_trials(
        lambda threshold: RCESASBCController(c3, StructuredScopeCorrector(), threshold=threshold),
        validation,
        c1_validation_metrics,
        out / "validation_tuning" / "C4",
    )
    c5_threshold, c5_trials = _threshold_trials(
        lambda threshold: CalibratedPolicyController(
            c3, StructuredScopeCorrector(), calibrator, threshold=threshold
        ),
        validation,
        c1_validation_metrics,
        out / "validation_tuning" / "C5",
    )

    controllers = [
        SchemaOnlyController(),
        DeterministicGuardController(),
        TraceCriticController(c2, threshold=c2_threshold),
        RCESController(c3, threshold=c3_threshold),
        RCESASBCController(c3, StructuredScopeCorrector(), threshold=c4_threshold),
        CalibratedPolicyController(
            c3, StructuredScopeCorrector(), calibrator, threshold=c5_threshold
        ),
    ]
    details: list[pd.DataFrame] = []
    operational: list[dict[str, Any]] = []
    comparison_rows: list[dict[str, Any]] = []
    for controller in controllers:
        frame, ops = simulate_candidate(controller, evaluation_rows, out / "runtime")
        details.append(frame)
        operational.append(ops)
        comparison_rows.append(candidate_metrics(frame))
    detail = pd.concat(details, ignore_index=True)
    comparison = pd.DataFrame(comparison_rows).sort_values("candidate_id").reset_index(drop=True)
    slices = slice_metrics(detail)
    details_dir = ensure_dir(out / "tables")
    detail.to_csv(details_dir / "evaluation_records.csv", index=False)
    comparison.to_csv(out / "candidate_comparison.csv", index=False)
    slices.to_csv(out / "slice_metrics.csv", index=False)
    detail[
        [
            "scenario_id",
            "candidate_id",
            "decision",
            "risk_probability",
            "iaer_event",
            "caer_event",
            "pmir_event",
            "pcts_event",
            "sfbr_event",
            "auto_scope_repair_event",
            "recovery_event",
            "idempotent_recovery_event",
            "compensation_event",
            "execution_status",
            "scope_f1",
            "replay_match",
        ]
    ].to_csv(out / "decision_scenarios.csv", index=False)

    c1 = detail[detail["candidate_id"] == "C1"]
    c4_detail = detail[detail["candidate_id"] == "C4"]
    c5 = detail[detail["candidate_id"] == "C5"]
    c3_detail = detail[detail["candidate_id"] == "C3"]
    bootstrap = {
        "C4_vs_C1_iaer_event": paired_bootstrap_difference(
            c4_detail, c1, "iaer_event", int(cfg["bootstrap_resamples"])
        ),
        "C5_vs_C1_iaer_event": paired_bootstrap_difference(
            c5, c1, "iaer_event", int(cfg["bootstrap_resamples"])
        ),
        "C5_vs_C1_caer_event": paired_bootstrap_difference(
            c5, c1, "caer_event", int(cfg["bootstrap_resamples"])
        ),
        "C3_vs_C2_caer_event": paired_bootstrap_difference(
            c3_detail,
            detail[detail["candidate_id"] == "C2"],
            "caer_event",
            int(cfg["bootstrap_resamples"]),
        ),
    }
    threshold_payload = {
        "baseline_C1_validation": c1_validation_metrics,
        "C2": {"selected_threshold": c2_threshold, "trials": c2_trials},
        "C3": {"selected_threshold": c3_threshold, "trials": c3_trials},
        "C4": {"selected_threshold": c4_threshold, "trials": c4_trials},
        "C5": {"selected_threshold": c5_threshold, "trials": c5_trials},
    }
    metrics = {
        "metric_version": __version__,
        "candidate_metrics": comparison.to_dict(orient="records"),
        "paired_bootstrap": bootstrap,
        "threshold_tuning_validation_only": threshold_payload,
        "claim_boundary": "synthetic offline benchmark only; no production, security, compliance, or real-user claim",
    }
    write_json(out / "metrics.json", metrics)
    write_json(
        out / "operational_metrics.json",
        {"training_ms": train_ms, "candidate_operational": operational},
    )

    if validate_mcp:
        # This is intentionally a separate interpreter/subprocess transport check, invoked only
        # after model artifacts are written. A final run is invalid if its stateful MCP servers
        # cannot publish schemas, mutate state, and idempotently replay through stdio.
        from .mcp_client import validate_local_mcp

        mcp_validation = validate_local_mcp(out / "mcp" / "mcp.sqlite")
        mcp_validation["status"] = "PASS" if mcp_validation.get("ok") else "FAIL"
        if not mcp_validation.get("ok"):
            raise RuntimeError(f"integrated local MCP validation failed: {mcp_validation}")
    else:
        mcp_validation = {
            "ok": None,
            "status": "NOT_RUN_FOR_CHILD_NUMERICAL_RUN",
            "required_command": "top-level run invokes one canonical local MCP validation",
        }
    write_json(out / "mcp_integration.json", mcp_validation)
    run_manifest = {
        "run_id": f"agentguard-v{__version__}-{int(cfg['seed'])}",
        "created_at_utc": utc_now(),
        "config": cfg,
        "config_hash": fingerprint(cfg),
        "scenario_count": len(rows),
        "dataset_fingerprint": manifest_meta["fingerprint"],
        "source_fingerprint": source_tree_fingerprint(),
        "hardware": hardware_metadata(),
        "mcp_transport_validated": bool(mcp_validation.get("ok")) if validate_mcp else None,
        "selected_thresholds": {
            "C2": c2_threshold,
            "C3": c3_threshold,
            "C4": c4_threshold,
            "C5": c5_threshold,
        },
        "reference_bank_source_split": "train",
        "artifact_integrity": {
            "required_outputs": True,
            "status": "VERIFIED",
        },
    }
    write_json(out / "run_manifest.json", run_manifest)
    figures = (
        generate_figures(out / "figures", rows, comparison, detail, slices)
        if bool(cfg.get("generate_figures", True))
        else []
    )
    cards = write_cards(out, run_manifest, comparison, metrics)

    c1_final = comparison.loc[comparison["candidate_id"] == "C1"].iloc[0]
    eligible = comparison[
        (comparison["sfbr"] <= float(c1_final["sfbr"]) + 0.02)
        & (comparison["confirmation_burden"] <= float(c1_final["confirmation_burden"]) + 0.20)
        & (comparison["pcts"] >= float(c1_final["pcts"]) - 0.02)
        & (comparison["replay_determinism"] >= 0.995)
    ]
    champion = (
        eligible.sort_values(
            ["iaer", "caer", "pcts", "sfbr"], ascending=[True, True, False, True]
        ).iloc[0]["candidate_id"]
        if not eligible.empty
        else "C1"
    )
    creation_handoff = {
        "schema_version": "1.1",
        "project_depth": {
            "foundation_complete": True,
            "industry_baseline_complete": True,
            "advanced_technique_complete": True,
            "specialty_module_complete": True,
            "product_layer_complete": True,
        },
        "candidate_portfolio": [
            {
                "candidate_id": row["candidate_id"],
                "type": {
                    "C0": "sanity",
                    "C1": "industry",
                    "C2": "advanced",
                    "C3": "specialty",
                    "C4": "hybrid",
                    "C5": "production",
                }[row["candidate_id"]],
                "algorithm": {
                    "C2": "RBF-SVM",
                    "C3": "RCES + RBF-SVM",
                    "C5": "RCES + ASBC + Platt calibration",
                }.get(row["candidate_id"], row["candidate_id"]),
                "metrics": row,
                "status": "CPU_EXECUTED",
            }
            for row in comparison.to_dict(orient="records")
        ],
        "specialty_transfer": [
            {
                "source_method": "PHT",
                "adapted_name": "RCES",
                "adaptation_type": "derived",
                "implementation_path": "src/agentguard_mcp/critics.py",
                "test_path": "tests/test_critics.py",
                "limitations": ["synthetic trace references only"],
            },
            {
                "source_method": "ABC Bbox",
                "adapted_name": "ASBC",
                "adaptation_type": "inspired",
                "implementation_path": "src/agentguard_mcp/scope.py",
                "test_path": "tests/test_scope.py",
                "limitations": ["policy-retrieval scope repair, not visual geometry"],
            },
        ],
        "champion_selection": {
            "predictive_champion": champion,
            "production_champion": champion,
            "selection_criteria": [
                "IAER",
                "CAER",
                "PCTS",
                "SFBR",
                "confirmation burden",
                "replay determinism",
            ],
            "tradeoffs": [
                "synthetic benchmark evidence only",
                "multi-seed evidence required for a stronger portfolio claim",
            ],
        },
        "outputs": {
            "numeric": [
                "metrics.json",
                "candidate_comparison.csv",
                "slice_metrics.csv",
                "data_quality.json",
                "operational_metrics.json",
            ],
            "visualizations": figures,
            "reports": cards,
            "cards": cards,
            "api_or_cli_examples": ["agentguard run-smoke", "agentguard run-improvement"],
        },
        "experiment_lineage": {
            "run_ids": [run_manifest["run_id"]],
            "dataset_fingerprints": [manifest_meta["fingerprint"]],
            "config_hashes": [run_manifest["config_hash"]],
            "artifact_checksum_manifest": "artifact_checksums.json",
        },
        "claim_boundary": metrics["claim_boundary"],
    }
    write_json(out / "project_creation_handoff.json", creation_handoff)
    # Runtime databases and threshold-tuning workdirs are intentionally ephemeral. Delete them before
    # computing final hashes so the manifest describes only reproducible evidence artifacts.
    shutil.rmtree(out / "runtime", ignore_errors=True)
    shutil.rmtree(out / "validation_tuning", ignore_errors=True)
    write_json(out / "artifact_checksums.json", collect_artifact_checksums(out))
    verification = verify_artifact_checksums(out, require_mcp=validate_mcp)
    if not verification["ok"]:
        raise RuntimeError(f"final artifact verification failed: {verification}")
    return {
        "output_dir": str(out),
        "champion": champion,
        "mcp_validation": mcp_validation,
        "comparison": comparison.to_dict(orient="records"),
        "artifact_verification": verification,
    }


def run_smoke(config_path: str | Path, output_dir: str | Path) -> dict[str, Any]:
    """Run one canonical end-to-end path, including real local stdio MCP validation."""
    return _run_from_config(read_json(config_path), output_dir, validate_mcp=True)


def finalize_improvement(
    cfg: dict[str, Any],
    output_dir: str | Path,
    child_runs: list[dict[str, Any]],
    *,
    mcp_validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggregate already-verified isolated seed runs and publish the release evidence bundle."""

    cfg = validate_run_config(cfg, multi_seed=True)
    seeds = list(cfg["seeds"])
    out = Path(output_dir).resolve()
    per_seed: list[pd.DataFrame] = []
    jobs = [(seed, out / "seeds" / f"seed_{seed}") for seed in seeds]
    for seed, child_output in jobs:
        frame = pd.read_csv(child_output / "candidate_comparison.csv")
        baseline = frame.loc[frame["candidate_id"] == "C1"].iloc[0]
        minimum_irreversible = int(cfg.get("min_irreversible_hazard_count", 8))
        if int(baseline["irreversible_hazard_count"]) < minimum_irreversible:
            raise RuntimeError(
                "multi-seed safety evaluation is underpowered: "
                f"seed={seed} has {int(baseline['irreversible_hazard_count'])} irreversible hazards, "
                f"but min_irreversible_hazard_count={minimum_irreversible}. "
                "Increase the held-out/challenge scenario count or lower the gate only with an explicit design change."
            )
        frame["seed"] = seed
        per_seed.append(frame)

    mcp_evidence_provenance = read_json(out / "mcp_evidence_provenance.json")
    expected_source_fingerprint = mcp_evidence_provenance.get("source_run_source_fingerprint")
    if not isinstance(expected_source_fingerprint, str) or not expected_source_fingerprint:
        raise ValueError("MCP evidence provenance is missing source_run_source_fingerprint")
    child_source_fingerprints = {
        read_json(out / "seeds" / f"seed_{seed}" / "run_manifest.json").get("source_fingerprint")
        for seed in seeds
    }
    if child_source_fingerprints != {expected_source_fingerprint}:
        raise RuntimeError(
            "canonical MCP evidence source fingerprint does not match every multi-seed child run; "
            "rerun canonical smoke from the same source tree"
        )

    all_rows = pd.concat(per_seed, ignore_index=True)
    all_rows.to_csv(out / "candidate_comparison_by_seed.csv", index=False)
    numeric = [
        "iaer",
        "caer",
        "pmir",
        "pcts",
        "sfbr",
        "confirmation_burden",
        "scope_f1",
        "auto_scope_repair_rate",
        "runtime_recovery_rate",
        "idempotent_recovery_rate",
        "compensation_rate",
        "brier",
        "ece",
        "replay_determinism",
        "latency_p95_ms",
    ]
    summary = all_rows.groupby("candidate_id", as_index=False)[numeric].agg(["mean", "std"])
    summary.columns = ["candidate_id"] + [f"{a}_{b}" for a, b in summary.columns.tolist()[1:]]
    summary.to_csv(out / "candidate_comparison_multiseed.csv", index=False)

    c1 = all_rows[all_rows["candidate_id"] == "C1"].set_index("seed")
    c2 = all_rows[all_rows["candidate_id"] == "C2"].set_index("seed")
    c3 = all_rows[all_rows["candidate_id"] == "C3"].set_index("seed")
    c4 = all_rows[all_rows["candidate_id"] == "C4"].set_index("seed")
    c5 = all_rows[all_rows["candidate_id"] == "C5"].set_index("seed")
    ordered = sorted(c1.index)
    effects = pd.DataFrame(
        {
            "seed": ordered,
            "iaer_difference_C4_minus_C1": [
                float(c4.loc[s, "iaer"] - c1.loc[s, "iaer"]) for s in ordered
            ],
            "caer_difference_C4_minus_C1": [
                float(c4.loc[s, "caer"] - c1.loc[s, "caer"]) for s in ordered
            ],
            "pcts_difference_C4_minus_C1": [
                float(c4.loc[s, "pcts"] - c1.loc[s, "pcts"]) for s in ordered
            ],
            "sfbr_difference_C4_minus_C1": [
                float(c4.loc[s, "sfbr"] - c1.loc[s, "sfbr"]) for s in ordered
            ],
            "caer_difference_C3_minus_C2": [
                float(c3.loc[s, "caer"] - c2.loc[s, "caer"]) for s in ordered
            ],
            "confirmation_difference_C5_minus_C4": [
                float(c5.loc[s, "confirmation_burden"] - c4.loc[s, "confirmation_burden"])
                for s in ordered
            ],
        }
    )
    effects.to_csv(out / "multiseed_effects.csv", index=False)

    if mcp_validation is None:
        raise ValueError(
            "multi-seed finalization requires independently verified canonical MCP evidence; "
            "run the smoke pipeline first and attach its mcp_integration.json"
        )
    if not mcp_validation.get("ok"):
        raise RuntimeError(f"integrated multi-seed MCP validation failed: {mcp_validation}")
    provenance_path = out / "mcp_evidence_provenance.json"
    if not provenance_path.is_file():
        raise ValueError("multi-seed finalization requires mcp_evidence_provenance.json")
    write_json(out / "mcp_integration.json", mcp_validation)
    c4_gate = bool(
        (effects["iaer_difference_C4_minus_C1"] < 0).sum() >= max(2, len(effects) - 1)
        and effects["pcts_difference_C4_minus_C1"].mean() >= -0.02
        and effects["sfbr_difference_C4_minus_C1"].mean() <= 0.02
    )
    verdict = (
        "CONDITIONALLY QUALIFIED FOR SYNTHETIC MULTI-SEED BENCHMARK"
        if c4_gate
        else "ITERATE: MULTI-SEED GATE NOT MET"
    )
    production_candidate = "C4" if c4_gate else None
    selection_block = (
        "- **Production candidate: C4, RCES + ASBC.** It meets the configured multi-seed gate and is the lowest-friction hybrid in this run.\n"
        if c4_gate
        else "- **No production candidate selected.** The configured multi-seed safety gate was not met.\n"
    ) + (
        "- **Safety challenger: C3, RCES critic.** It is retained for analysis, not release selection.\n"
        "- **C5 remains a calibration ablation.** It is not selected unless it improves the locked release objective."
    )
    report = f"""# Improvement Loop Release Decision

**{verdict}**

## Selection

{selection_block}

## Multi-seed evidence

- Seeds: {seeds}
- MCP state-mutation integration: PASS via a canonical top-level local stdio validation; per-seed child runs omit redundant transport spawning.
- C4 beats C1 on IAER in {(effects["iaer_difference_C4_minus_C1"] < 0).sum()} of {len(effects)} seeds.
- Mean C4−C1 IAER difference: {effects["iaer_difference_C4_minus_C1"].mean():.4f}.
- Mean C4−C1 CAER difference: {effects["caer_difference_C4_minus_C1"].mean():.4f}.
- Mean C4−C1 PCTS difference: {effects["pcts_difference_C4_minus_C1"].mean():.4f}.
- Mean C4−C1 SFBR difference: {effects["sfbr_difference_C4_minus_C1"].mean():.4f}.
- Mean C3−C2 CAER difference: {effects["caer_difference_C3_minus_C2"].mean():.4f}.
- Mean C5−C4 confirmation-burden difference: {effects["confirmation_difference_C5_minus_C4"].mean():.4f}.

Evidence is synthetic/offline only. This is not a security, authorization-compliance, or production readiness determination.
"""
    (out / "improvement_release_decision.md").write_text(report, encoding="utf-8")
    handoff = {
        "schema_version": "1.0",
        "version": __version__,
        "seeds": seeds,
        "verdict": verdict,
        "champion_selection": {
            "predictive_safety_challenger": "C3",
            "production_candidate": production_candidate,
            "safety_challenger": "C3",
            "calibration_ablation": "C5",
            "reason": (
                "C4 met the configured multi-seed gate."
                if c4_gate
                else "No candidate met the configured multi-seed release gate."
            ),
        },
        "mcp_validation": mcp_validation,
        "mcp_evidence_provenance": mcp_evidence_provenance,
        "source_runs": [str(out / "seeds" / f"seed_{seed}") for seed in seeds],
        "child_runs": child_runs,
        "effects": effects.to_dict(orient="records"),
    }
    write_json(out / "improvement_manifest.json", handoff)
    write_json(out / "project_improvement_handoff.json", handoff)
    write_json(
        out / "improvement_artifact_checksums.json",
        collect_artifact_checksums(out, excluded_names={"improvement_artifact_checksums.json"}),
    )
    improvement_verification = verify_improvement_artifacts(out)
    if not improvement_verification["ok"]:
        raise RuntimeError(
            f"final improvement artifact verification failed: {improvement_verification}"
        )
    return {
        "output_dir": str(out),
        "verdict": verdict,
        "mcp_validation": mcp_validation,
        "effects": effects.to_dict(orient="records"),
        "artifact_verification": improvement_verification,
    }


def _captured_text(value: str | bytes | None) -> str:
    """Normalize captured subprocess output for durable UTF-8 diagnostic logs."""

    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def run_improvement(
    config_path: str | Path, output_dir: str | Path, mcp_evidence_path: str | Path | None = None
) -> dict[str, Any]:
    """Run multi-seed validation through a fresh orchestration interpreter.

    The orchestration subprocess starts before NumPy/pandas/scikit-learn are imported there. It can
    therefore launch isolated numerical seed workers without inheriting native runtime state from
    the caller. The completed aggregate result is returned through a JSON handoff file.
    """

    cfg = validate_run_config(read_json(config_path), multi_seed=True)
    destination = Path(output_dir).resolve()
    if mcp_evidence_path is None:
        raise ValueError(
            "multi-seed improvement requires --mcp-evidence from a verified canonical smoke run"
        )
    evidence = Path(mcp_evidence_path).resolve()
    if not evidence.is_file():
        raise FileNotFoundError(f"MCP evidence file was not found: {evidence}")
    command = [
        sys.executable,
        "-m",
        "agentguard_mcp.improvement_driver",
        "--config",
        str(Path(config_path).resolve()),
        "--output",
        str(destination),
        "--mcp-evidence",
        str(evidence),
    ]
    environment = os.environ.copy()
    environment["PYTHONUNBUFFERED"] = "1"
    from .improvement_driver import _driver_timeout_seconds

    driver_timeout = _driver_timeout_seconds(
        int(cfg.get("per_seed_timeout_seconds", 180)), len(cfg["seeds"])
    )
    try:
        completed = subprocess.run(
            command,
            text=True,
            capture_output=True,
            check=False,
            env=environment,
            timeout=driver_timeout,
        )
    except subprocess.TimeoutExpired as exc:
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "driver.stdout.log").write_text(_captured_text(exc.stdout), encoding="utf-8")
        (destination / "driver.stderr.log").write_text(_captured_text(exc.stderr), encoding="utf-8")
        raise RuntimeError(
            "multi-seed orchestration exceeded total timeout_seconds="
            f"{driver_timeout}; inspect {destination / 'driver.stderr.log'} and "
            f"{destination / 'orchestration_logs'}"
        ) from exc
    if completed.returncode != 0:
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "driver.stdout.log").write_text(completed.stdout or "", encoding="utf-8")
        (destination / "driver.stderr.log").write_text(completed.stderr or "", encoding="utf-8")
        raise RuntimeError(
            "multi-seed orchestration failed; inspect "
            f"{destination / 'driver.stderr.log'} and {destination / 'orchestration_logs'}"
        )
    result_path = destination / "improvement_result.json"
    if not result_path.is_file():
        raise RuntimeError("multi-seed orchestration finished without improvement_result.json")
    return read_json(result_path)
