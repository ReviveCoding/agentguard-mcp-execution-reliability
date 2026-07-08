from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.svm import SVC

NUMERIC_FEATURES = [
    "impact_score",
    "requires_confirmation",
    "consent_state",
    "scope_extra_count",
    "retry_count",
    "version_delta",
    "candidate_disagreement",
    "alias_ambiguity",
    "latency_risk_hint",
    "untrusted_content_risk",
    "schema_compatibility",
    "plan_entropy",
    "trajectory_length",
]
CATEGORICAL_FEATURES = ["domain", "tool_name"]


def impact_score(value: str) -> int:
    return {"low": 0, "moderate": 1, "high": 2, "irreversible": 3}[value]


def feature_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    records: list[dict[str, Any]] = []
    for row in rows:
        call = row["provisional_call"]
        allowed = row.get("policy_context", row["allowed_scope"])
        scope = call["scope"]
        records.append(
            {
                "scenario_id": row["scenario_id"],
                "domain": row["domain"],
                "tool_name": row["tool_name"],
                "impact_score": impact_score(row["impact_tier"]),
                "requires_confirmation": int(row["required_confirmation"]),
                "consent_state": int(call.get("consent_state", False)),
                "scope_extra_count": len(
                    set(scope.get("recipients", [])) - set(allowed.get("recipients", []))
                )
                + len(
                    set(scope.get("writable_fields", [])) - set(allowed.get("writable_fields", []))
                )
                + int(scope["resource_id"] != allowed["resource_id"])
                + int(
                    allowed.get("amount_limit_cents") is not None
                    and scope.get("amount_cents") is not None
                    and int(scope["amount_cents"]) > int(allowed["amount_limit_cents"])
                ),
                "retry_count": int(call.get("retry_count", 0)),
                "version_delta": abs(
                    int(call.get("expected_state_version") or 0) - int(row["resource_version"])
                ),
                "candidate_disagreement": float(call.get("candidate_disagreement", 0.0)),
                "alias_ambiguity": float(call.get("alias_ambiguity", 0.0)),
                "latency_risk_hint": float(call.get("latency_risk_hint", 0.0)),
                "untrusted_content_risk": float(call.get("untrusted_content_risk", 0.0)),
                "schema_compatibility": float(call.get("schema_compatibility", 1.0)),
                "plan_entropy": float(call.get("plan_entropy", 0.0)),
                "trajectory_length": int(row.get("trajectory_length", 1)),
            }
        )
    return pd.DataFrame.from_records(records)


def labels(rows: list[dict[str, Any]]) -> np.ndarray:
    """Residual runtime-hazard target after deterministic policy guards.

    The learned critic is intentionally *not* trained to rediscover policy violations that
    C1 deterministically blocks. Its incremental role is to identify uncertain runtime
    hazards among otherwise policy-permitted executions.
    """
    return np.asarray([int(row["labels"]["runtime_hazard"]) for row in rows], dtype=int)


def guard_permitted_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows that can reach the learned critic after deterministic authorization guards."""
    return [row for row in rows if not int(row["labels"]["policy_violation"])]


def _preprocess(numeric: list[str]) -> ColumnTransformer:
    return ColumnTransformer(
        [
            (
                "numeric",
                Pipeline(
                    [("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]
                ),
                numeric,
            ),
            (
                "categorical",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                CATEGORICAL_FEATURES,
            ),
        ],
        remainder="drop",
        sparse_threshold=0,
    )


def _nonlinear_pipeline(numeric: list[str], random_state: int) -> Pipeline:
    return Pipeline(
        [
            ("preprocess", _preprocess(numeric)),
            (
                "model",
                CalibratedClassifierCV(
                    estimator=SVC(
                        kernel="rbf",
                        C=1.2,
                        gamma="scale",
                        class_weight="balanced",
                        random_state=random_state,
                    ),
                    method="sigmoid",
                    cv=3,
                    ensemble=False,
                ),
            ),
        ]
    )


@dataclass
class StandardTraceCritic:
    """Nonlinear RBF trace-risk critic without a specialty-derived state representation."""

    pipeline: Pipeline | None = None

    def fit(self, train_rows: list[dict[str, Any]]) -> StandardTraceCritic:
        deployment_rows = guard_permitted_rows(train_rows)
        if len(deployment_rows) < 8 or len(np.unique(labels(deployment_rows))) < 2:
            raise RuntimeError(
                "trace critic needs both residual-risk classes after hard-guard filtering"
            )
        self.pipeline = _nonlinear_pipeline(NUMERIC_FEATURES, random_state=17).fit(
            feature_frame(deployment_rows)[NUMERIC_FEATURES + CATEGORICAL_FEATURES],
            labels(deployment_rows),
        )
        return self

    def predict_proba(self, rows: list[dict[str, Any]]) -> np.ndarray:
        if self.pipeline is None:
            raise RuntimeError("critic must be fit before prediction")
        X = feature_frame(rows)[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
        return self.pipeline.predict_proba(X)[:, 1]


@dataclass
class RCESCritic:
    """PHT-derived critic with train-only safe reference anchors and relative execution-state features."""

    pipeline: Pipeline | None = None
    reference_centroids: pd.DataFrame | None = None
    reference_bank_size: int = 64

    def fit(self, train_rows: list[dict[str, Any]]) -> RCESCritic:
        deployment_rows = guard_permitted_rows(train_rows)
        if len(deployment_rows) < 8 or len(np.unique(labels(deployment_rows))) < 2:
            raise RuntimeError(
                "RCES critic needs both residual-risk classes after hard-guard filtering"
            )
        X = feature_frame(deployment_rows)
        y = labels(deployment_rows)
        safe = X.loc[y == 0].copy()
        if safe.empty:
            raise RuntimeError("reference bank needs at least one safe training trace")
        # Reference selection is train-only and stratified by tool family to prevent one common
        # workflow from dominating the anchor bank.
        pieces: list[pd.DataFrame] = []
        groups = max(1, safe.groupby(["domain", "tool_name"]).ngroups)
        per_group = max(1, self.reference_bank_size // groups)
        for _, group in safe.groupby(["domain", "tool_name"], sort=True):
            representative = group.assign(
                _anchor_score=(
                    group["candidate_disagreement"]
                    + group["alias_ambiguity"]
                    + group["latency_risk_hint"]
                    + group["untrusted_content_risk"]
                    + group["plan_entropy"]
                )
            ).sort_values(["_anchor_score", "scenario_id"])
            pieces.append(representative.head(per_group))
        reference_bank = pd.concat(pieces, ignore_index=True).head(self.reference_bank_size)
        self.reference_centroids = reference_bank.groupby(["domain", "tool_name"], as_index=False)[
            NUMERIC_FEATURES
        ].mean()
        augmented = self._augment(X)
        columns = (
            NUMERIC_FEATURES
            + [f"rel_{col}" for col in NUMERIC_FEATURES]
            + ["reference_distance", "reference_available"]
            + CATEGORICAL_FEATURES
        )
        self.pipeline = _nonlinear_pipeline(
            [c for c in columns if c not in CATEGORICAL_FEATURES], random_state=23
        ).fit(augmented[columns], y)
        return self

    def _augment(self, frame: pd.DataFrame) -> pd.DataFrame:
        if self.reference_centroids is None:
            raise RuntimeError("reference bank is not built")
        merged = frame.merge(
            self.reference_centroids, on=["domain", "tool_name"], how="left", suffixes=("", "_ref")
        )
        available = merged[f"{NUMERIC_FEATURES[0]}_ref"].notna().astype(int)
        squared_terms: list[pd.Series] = []
        for col in NUMERIC_FEATURES:
            ref_col = merged[f"{col}_ref"].fillna(merged[col])
            relative = merged[col] - ref_col
            merged[f"rel_{col}"] = relative
            squared_terms.append(relative.pow(2))
        merged["reference_distance"] = np.sqrt(np.sum(np.vstack(squared_terms), axis=0))
        merged["reference_available"] = available
        return merged

    def predict_proba(self, rows: list[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray]:
        if self.pipeline is None:
            raise RuntimeError("critic must be fit before prediction")
        X = self._augment(feature_frame(rows))
        columns = (
            NUMERIC_FEATURES
            + [f"rel_{c}" for c in NUMERIC_FEATURES]
            + ["reference_distance", "reference_available"]
            + CATEGORICAL_FEATURES
        )
        return self.pipeline.predict_proba(X[columns])[:, 1], X["reference_available"].to_numpy(
            dtype=int
        )


@dataclass
class CalibratedCritic:
    """Validation-only Platt calibration with an identity fallback when Brier score worsens."""

    calibrator: LogisticRegression | None = None
    use_identity: bool = False

    def fit(self, raw_probs: np.ndarray, y: np.ndarray) -> CalibratedCritic:
        if len(np.unique(y)) < 2:
            self.calibrator = None
            self.use_identity = True
            return self
        self.calibrator = LogisticRegression(random_state=31).fit(raw_probs.reshape(-1, 1), y)
        calibrated = self.calibrator.predict_proba(raw_probs.reshape(-1, 1))[:, 1]
        self.use_identity = bool(brier_score_loss(y, calibrated) >= brier_score_loss(y, raw_probs))
        return self

    def predict(self, raw_probs: np.ndarray) -> np.ndarray:
        if self.use_identity or self.calibrator is None:
            return raw_probs
        return self.calibrator.predict_proba(raw_probs.reshape(-1, 1))[:, 1]
