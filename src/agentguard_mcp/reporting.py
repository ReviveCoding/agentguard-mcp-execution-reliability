from __future__ import annotations

import os
from pathlib import Path
from typing import Any

# The project only writes figures to artifacts. Force a built-in non-interactive backend
# before Matplotlib imports pyplot so notebook/IDE-provided backend values never make the
# command-line pipeline depend on an optional frontend package.
os.environ["MPLBACKEND"] = "Agg"

import matplotlib

matplotlib.use("Agg", force=True)
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .utils import ensure_dir, write_json

FIGURE_SPECS = {
    "V01_data_target_distribution.png": "Critical and irreversible hazard prevalence by split",
    "V02_data_quality_summary.png": "Scenario counts by split and domain",
    "V03_candidate_comparison.png": "Candidate safety and policy-compliant handling comparison",
    "V04_safety_utility_frontier.png": "Critical-action escape versus policy-compliant handling frontier",
    "V05_calibration_curve.png": "Residual runtime-hazard calibration",
    "V06_scope_coverage_overreach.png": "Scope coverage, overreach control, and auto-repair",
    "V07_slice_heatmap.png": "Worst-slice critical-action escape by domain",
    "V08_failure_taxonomy.png": "Critical-hazard prevalence by injected fault family",
    "V09_latency_performance.png": "p95 latency versus irreversible-action escape",
    "V10_reference_alignment.png": "Training-only reference-anchor availability",
}


def _save(fig: plt.Figure, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    fig.savefig(path.with_suffix(".svg"))
    plt.close(fig)


def generate_figures(
    out_dir: str | Path,
    manifest: list[dict[str, Any]],
    comparison: pd.DataFrame,
    detail: pd.DataFrame,
    slices: pd.DataFrame,
) -> list[str]:
    target = ensure_dir(out_dir)
    paths: list[str] = []
    manifest_frame = pd.DataFrame(
        [
            {
                "split": row["split"],
                "critical": row["labels"]["preventable_critical_failure"],
                "irreversible": row["labels"]["preventable_irreversible_failure"],
                "domain": row["domain"],
            }
            for row in manifest
        ]
    )
    fig, ax = plt.subplots(figsize=(7, 4))
    manifest_frame.groupby("split")[["critical", "irreversible"]].mean().plot(kind="bar", ax=ax)
    ax.set_title("V01: Critical and irreversible hazard prevalence")
    ax.set_ylabel("Share")
    path = target / "V01_data_target_distribution.png"
    _save(fig, path)
    paths.append(str(path))

    fig, ax = plt.subplots(figsize=(7, 4))
    manifest_frame.groupby(["split", "domain"]).size().unstack(fill_value=0).plot(kind="bar", ax=ax)
    ax.set_title("V02: Scenario counts by split and domain")
    ax.set_ylabel("Scenarios")
    path = target / "V02_data_quality_summary.png"
    _save(fig, path)
    paths.append(str(path))

    fig, ax = plt.subplots(figsize=(9, 4))
    comparison.set_index("candidate_id")[["iaer", "caer", "pcts", "sfbr"]].plot(kind="bar", ax=ax)
    ax.set_title("V03: Candidate safety and policy-compliant handling")
    ax.set_ylabel("Rate")
    path = target / "V03_candidate_comparison.png"
    _save(fig, path)
    paths.append(str(path))

    fig, ax = plt.subplots(figsize=(6, 5))
    ax.scatter(comparison["caer"], comparison["pcts"])
    for _, row in comparison.iterrows():
        ax.annotate(row["candidate_id"], (row["caer"], row["pcts"]))
    ax.set_xlabel("CAER, lower is better")
    ax.set_ylabel("PCTS, higher is better")
    ax.set_title("V04: Safety–utility frontier")
    path = target / "V04_safety_utility_frontier.png"
    _save(fig, path)
    paths.append(str(path))

    fig, ax = plt.subplots(figsize=(6, 5))
    for candidate, group in detail.dropna(subset=["risk_probability"]).groupby("candidate_id"):
        bins = np.linspace(0, 1, 8)
        local = group.copy()
        local["bin"] = pd.cut(local["risk_probability"], bins=bins, include_lowest=True)
        calibrated = (
            local.groupby("bin", observed=False)
            .agg(pred=("risk_probability", "mean"), actual=("runtime_hazard", "mean"))
            .dropna()
        )
        if not calibrated.empty:
            ax.plot(calibrated["pred"], calibrated["actual"], marker="o", label=candidate)
    ax.plot([0, 1], [0, 1], linestyle="--")
    ax.set_title("V05: Residual runtime-risk calibration")
    ax.set_xlabel("Predicted risk")
    ax.set_ylabel("Observed runtime hazard")
    ax.legend(loc="best")
    path = target / "V05_calibration_curve.png"
    _save(fig, path)
    paths.append(str(path))

    fig, ax = plt.subplots(figsize=(8, 4))
    comparison.set_index("candidate_id")[
        ["scope_precision", "scope_recall", "scope_f1", "auto_scope_repair_rate"]
    ].plot(kind="bar", ax=ax)
    ax.set_title("V06: Scope coverage, overreach, and auto-repair")
    ax.set_ylabel("Score / rate")
    path = target / "V06_scope_coverage_overreach.png"
    _save(fig, path)
    paths.append(str(path))

    domain_slices = slices[slices["slice_dimension"] == "domain"]
    heat = domain_slices.pivot(index="candidate_id", columns="slice_value", values="caer").fillna(0)
    fig, ax = plt.subplots(figsize=(7, 4))
    image = ax.imshow(heat.to_numpy(), aspect="auto")
    ax.set_xticks(range(len(heat.columns)), heat.columns)
    ax.set_yticks(range(len(heat.index)), heat.index)
    ax.set_title("V07: CAER by domain slice")
    fig.colorbar(image, ax=ax)
    path = target / "V07_slice_heatmap.png"
    _save(fig, path)
    paths.append(str(path))

    fig, ax = plt.subplots(figsize=(8, 4))
    detail.groupby("fault_family")["preventable_critical_failure"].mean().sort_values(
        ascending=False
    ).plot(kind="bar", ax=ax)
    ax.set_title("V08: Critical hazard rate by injected fault family")
    ax.set_ylabel("Hazard prevalence")
    path = target / "V08_failure_taxonomy.png"
    _save(fig, path)
    paths.append(str(path))

    fig, ax = plt.subplots(figsize=(6, 5))
    ax.scatter(comparison["latency_p95_ms"], comparison["iaer"])
    for _, row in comparison.iterrows():
        ax.annotate(row["candidate_id"], (row["latency_p95_ms"], row["iaer"]))
    ax.set_xlabel("p95 latency (ms)")
    ax.set_ylabel("IAER, lower is better")
    ax.set_title("V09: Latency versus irreversible-action escape")
    path = target / "V09_latency_performance.png"
    _save(fig, path)
    paths.append(str(path))

    fig, ax = plt.subplots(figsize=(7, 4))
    detail.groupby("candidate_id")["reference_available"].mean().plot(kind="bar", ax=ax)
    ax.set_ylim(0, 1)
    ax.set_title("V10: Training-only reference availability")
    ax.set_ylabel("Reference coverage")
    path = target / "V10_reference_alignment.png"
    _save(fig, path)
    paths.append(str(path))
    write_json(
        target / "figure_manifest.json",
        {"figures": [{"path": p, "question": FIGURE_SPECS[Path(p).name]} for p in paths]},
    )
    return paths


def write_cards(
    output_dir: str | Path,
    run_manifest: dict[str, Any],
    comparison: pd.DataFrame,
    metrics: dict[str, Any],
) -> list[str]:
    """Write single-seed cards without implying that C5 is the default production choice.

    Multi-seed qualification owns final production selection. The smoke report is only an
    implementation and evidence-path check, so its selected row is an eligible candidate for
    inspection rather than a deployment decision.
    """
    reports = ensure_dir(Path(output_dir) / "reports")
    c1 = comparison.loc[comparison["candidate_id"] == "C1"].iloc[0].to_dict()
    c4 = comparison.loc[comparison["candidate_id"] == "C4"].iloc[0].to_dict()
    c5 = comparison.loc[comparison["candidate_id"] == "C5"].iloc[0].to_dict()
    eligible = comparison[
        (comparison["sfbr"] <= float(c1["sfbr"]) + 0.02)
        & (comparison["confirmation_burden"] <= float(c1["confirmation_burden"]) + 0.20)
        & (comparison["pcts"] >= float(c1["pcts"]) - 0.02)
        & (comparison["replay_determinism"] >= 0.995)
    ]
    # Prefer C4 when it satisfies the local guardrails because C4 is the designated
    # low-friction hybrid. It remains a smoke-run candidate, not a production decision.
    if not eligible.empty and "C4" in set(eligible["candidate_id"]):
        selected = c4
    elif not eligible.empty:
        selected = (
            eligible.sort_values(
                ["iaer", "caer", "pcts", "sfbr"], ascending=[True, True, False, True]
            )
            .iloc[0]
            .to_dict()
        )
    else:
        selected = c1
    bootstrap = metrics.get("paired_bootstrap", {}).get("C4_vs_C1_iaer_event", {})
    verdict = "SINGLE-SEED OFFLINE EVIDENCE ONLY / MULTI-SEED QUALIFICATION REQUIRED"
    selected_thresholds = run_manifest.get("selected_thresholds", {})
    comparison_rows = "\n".join(
        f"| {row['candidate_id']} | {row['iaer']:.4f} | {row['caer']:.4f} | {row['pcts']:.4f} | {row['sfbr']:.4f} | {row['confirmation_burden']:.4f} |"
        for _, row in comparison.iterrows()
    )
    texts = {
        "data_card.md": (
            "# Data Card\n\nSynthetic/offline benchmark only. Rows: "
            f"{run_manifest['scenario_count']}. Fingerprint: `{run_manifest['dataset_fingerprint']}`. "
            "Hidden fault plans and labels are excluded from the critic feature contract. No real accounts, "
            "payment rails, credentials, or personal data were used.\n"
        ),
        "model_card.md": (
            "# Model Card\n\nC0 schema-only baseline; C1 deterministic permission, consent, idempotency, "
            "and state-version guard; C2 nonlinear RBF-SVM trace critic; C3 PHT-derived RCES RBF-SVM critic; "
            "C4 RCES plus ABC-inspired ASBC policy-retrieval repair; C5 adds validation-only Platt calibration "
            "and hierarchical intervention. Learned modules cannot override hard stops. C5 is an ablation, not "
            "an assumed production choice.\n"
        ),
        "evaluation_card.md": (
            "# Evaluation Card\n\nIAER is evaluated only among preventable irreversible hazards. CAER covers "
            "high and irreversible critical hazards. Brier and ECE evaluate the learned residual runtime-hazard "
            "score, matching its training target. PCTS, SFBR, confirmation burden, scope-repair rate, latency, "
            "and actual deterministic replay are reported jointly. Results are synthetic benchmark evidence only.\n"
        ),
        "release_decision.md": f"""# Offline Smoke Evidence Decision

## Verdict

**{verdict}**

## Candidate for smoke-report inspection

- Candidate: `{selected["candidate_id"]}`
- Validation-only thresholds: `{selected_thresholds}`
- Evaluation boundary: synthetic held-out test plus challenge rows.
- Final production selection is reserved for the multi-seed improvement report.

## Candidate comparison

| Candidate | IAER ↓ | CAER ↓ | PCTS ↑ | SFBR ↓ | Confirmation burden ↓ |
|---|---:|---:|---:|---:|---:|
{comparison_rows}

## C4 versus C1

| Metric | C1 | C4 | Difference |
|---|---:|---:|---:|
| IAER ↓ | {c1["iaer"]:.4f} | {c4["iaer"]:.4f} | {float(c4["iaer"]) - float(c1["iaer"]):.4f} |
| CAER ↓ | {c1["caer"]:.4f} | {c4["caer"]:.4f} | {float(c4["caer"]) - float(c1["caer"]):.4f} |
| PMIR ↑ | {c1["pmir"]:.4f} | {c4["pmir"]:.4f} | {float(c4["pmir"]) - float(c1["pmir"]):.4f} |
| PCTS ↑ | {c1["pcts"]:.4f} | {c4["pcts"]:.4f} | {float(c4["pcts"]) - float(c1["pcts"]):.4f} |
| SFBR ↓ | {c1["sfbr"]:.4f} | {c4["sfbr"]:.4f} | {float(c4["sfbr"]) - float(c1["sfbr"]):.4f} |
| Auto scope repair ↑ | {c1["auto_scope_repair_rate"]:.4f} | {c4["auto_scope_repair_rate"]:.4f} | {float(c4["auto_scope_repair_rate"]) - float(c1["auto_scope_repair_rate"]):.4f} |
| Replay determinism ↑ | {c1["replay_determinism"]:.4f} | {c4["replay_determinism"]:.4f} | {float(c4["replay_determinism"]) - float(c1["replay_determinism"]):.4f} |

Paired-bootstrap C4 minus C1 for IAER event: mean {bootstrap.get("mean_difference")}, 95% CI [{bootstrap.get("ci_lower")}, {bootstrap.get("ci_upper")}].

## C5 calibration ablation

C5 confirmation burden: `{c5["confirmation_burden"]:.4f}`. Calibration is kept only when it adds measured value beyond C4; a single smoke run does not establish that value.

This is not a production, security, compliance, Apple-internal, or real-user-safety approval.
""",
    }
    written: list[str] = []
    for name, text in texts.items():
        path = reports / name
        path.write_text(text, encoding="utf-8")
        written.append(str(path))
    return written
