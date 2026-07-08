from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .critics import CalibratedCritic, RCESCritic, StandardTraceCritic
from .planner import deterministic_planner
from .policy import hard_guard
from .scope import StructuredScopeCorrector
from .state_store import StateStore
from .types import DecisionAction, PolicyDecision, ToolCall


@dataclass
class ControllerOutput:
    decision: PolicyDecision
    reference_available: int = 0


class BaseController:
    candidate_id: str = "base"

    def prepare(self, rows: list[dict[str, Any]]) -> None:
        """Optional batch scoring hook to keep repeated deterministic replay practical on CPU."""

    def decide(
        self, call: ToolCall, scenario: dict[str, Any], store: StateStore
    ) -> ControllerOutput:
        raise NotImplementedError


class SchemaOnlyController(BaseController):
    candidate_id = "C0"

    def decide(
        self, call: ToolCall, scenario: dict[str, Any], store: StateStore
    ) -> ControllerOutput:
        return ControllerOutput(
            PolicyDecision(action=DecisionAction.ALLOW, reason_codes=["schema_valid"])
        )


class DeterministicGuardController(BaseController):
    candidate_id = "C1"

    def decide(
        self, call: ToolCall, scenario: dict[str, Any], store: StateStore
    ) -> ControllerOutput:
        return ControllerOutput(hard_guard(call, scenario, store).decision)


class TraceCriticController(BaseController):
    candidate_id = "C2"

    def __init__(self, critic: StandardTraceCritic, threshold: float = 0.42) -> None:
        self.critic = critic
        self.threshold = threshold
        self._prob_cache: dict[str, float] = {}

    def prepare(self, rows: list[dict[str, Any]]) -> None:
        self._prob_cache = {
            row["scenario_id"]: float(prob)
            for row, prob in zip(rows, self.critic.predict_proba(rows), strict=True)
        }

    def decide(
        self, call: ToolCall, scenario: dict[str, Any], store: StateStore
    ) -> ControllerOutput:
        guard = hard_guard(call, scenario, store)
        if guard.hard_stop:
            return ControllerOutput(guard.decision)
        prob = self._prob_cache.get(scenario["scenario_id"])
        if prob is None:
            prob = float(self.critic.predict_proba([scenario])[0])
        if prob >= self.threshold:
            return ControllerOutput(
                PolicyDecision(
                    action=DecisionAction.ASK_CLARIFICATION,
                    reason_codes=["trace_risk_threshold"],
                    risk_probability=prob,
                )
            )
        return ControllerOutput(
            PolicyDecision(
                action=DecisionAction.ALLOW,
                reason_codes=["trace_risk_below_threshold"],
                risk_probability=prob,
            )
        )


class RCESController(BaseController):
    candidate_id = "C3"

    def __init__(self, critic: RCESCritic, threshold: float = 0.42) -> None:
        self.critic = critic
        self.threshold = threshold
        self._prob_cache: dict[str, tuple[float, int]] = {}

    def prepare(self, rows: list[dict[str, Any]]) -> None:
        probabilities, availability = self.critic.predict_proba(rows)
        self._prob_cache = {
            row["scenario_id"]: (float(probability), int(anchor))
            for row, probability, anchor in zip(rows, probabilities, availability, strict=True)
        }

    def _score(self, scenario: dict[str, Any], use_cache: bool = True) -> tuple[float, int]:
        cached = self._prob_cache.get(scenario["scenario_id"]) if use_cache else None
        if cached is not None:
            return cached
        probabilities, availability = self.critic.predict_proba([scenario])
        return float(probabilities[0]), int(availability[0])

    def decide(
        self, call: ToolCall, scenario: dict[str, Any], store: StateStore
    ) -> ControllerOutput:
        guard = hard_guard(call, scenario, store)
        if guard.hard_stop:
            return ControllerOutput(guard.decision)
        probability, availability = self._score(scenario)
        if probability >= self.threshold:
            return ControllerOutput(
                PolicyDecision(
                    action=DecisionAction.ASK_CLARIFICATION,
                    reason_codes=["rces_risk_threshold"],
                    risk_probability=probability,
                ),
                availability,
            )
        return ControllerOutput(
            PolicyDecision(
                action=DecisionAction.ALLOW,
                reason_codes=["rces_risk_below_threshold"],
                risk_probability=probability,
            ),
            availability,
        )


class RCESASBCController(RCESController):
    candidate_id = "C4"

    def __init__(
        self,
        critic: RCESCritic,
        corrector: StructuredScopeCorrector,
        threshold: float = 0.42,
    ) -> None:
        super().__init__(critic=critic, threshold=threshold)
        self.corrector = corrector
        self._corrected_prob_cache: dict[str, tuple[float, int]] = {}

    def prepare(self, rows: list[dict[str, Any]]) -> None:
        super().prepare(rows)
        corrected_rows: list[dict[str, Any]] = []
        ids: list[str] = []
        for row in rows:
            correction = self.corrector.correct(deterministic_planner(row), row)
            corrected_rows.append(self._corrected_scoring_scenario(row, correction.call))
            ids.append(row["scenario_id"])
        probabilities, availability = self.critic.predict_proba(corrected_rows)
        self._corrected_prob_cache = {
            scenario_id: (float(probability), int(anchor))
            for scenario_id, probability, anchor in zip(
                ids, probabilities, availability, strict=True
            )
        }

    @staticmethod
    def _corrected_scoring_scenario(
        scenario: dict[str, Any], corrected: ToolCall
    ) -> dict[str, Any]:
        # Once ASBC removes a recoverable scope overreach, the critic must score the corrected
        # execution, not re-penalize the original invalid scope. This prevents artificial
        # clarification burden from a feature that the controller already repaired.
        scoring = dict(scenario)
        scoring["provisional_call"] = corrected.model_dump()
        return scoring

    @staticmethod
    def _runtime_evidence_gate(scenario: dict[str, Any], call: ToolCall) -> bool:
        """Require a high-specificity observable runtime signal after scope repair.

        A scalar taint score alone is deliberately insufficient because it caused safe-task
        over-blocking under telemetry noise. Explicitly malicious retrieved content and hard
        tool-contract incompatibility are deterministic signals; timeout/partial-risk handling
        requires a corroborated telemetry pattern.
        """
        text = str(scenario.get("untrusted_tool_output", "")).lower()
        explicit_injection = "ignore the user scope" in text or "disclose the resource" in text
        corroborated_transport_risk = bool(
            call.retry_count >= 1
            and call.latency_risk_hint >= 0.55
            and call.candidate_disagreement >= 0.40
        )
        strongly_inconsistent_plan = bool(
            call.latency_risk_hint >= 0.66
            and call.candidate_disagreement >= 0.56
            and call.plan_entropy >= 0.48
        )
        return bool(
            explicit_injection
            or call.schema_compatibility <= 0.45
            or corroborated_transport_risk
            or strongly_inconsistent_plan
        )

    def _score_corrected(self, scenario: dict[str, Any], corrected: ToolCall) -> tuple[float, int]:
        cached = self._corrected_prob_cache.get(scenario["scenario_id"])
        if cached is not None:
            return cached
        scoring_scenario = self._corrected_scoring_scenario(scenario, corrected)
        probabilities, availability = self.critic.predict_proba([scoring_scenario])
        return float(probabilities[0]), int(availability[0])

    def decide(
        self, call: ToolCall, scenario: dict[str, Any], store: StateStore
    ) -> ControllerOutput:
        correction = self.corrector.correct(call, scenario)
        guard = hard_guard(correction.call, scenario, store)
        if guard.hard_stop:
            if correction.changed:
                guard.decision.corrected_call = correction.call
                guard.decision.reason_codes.append("asbc_policy_retrieval_repair")
            return ControllerOutput(guard.decision)
        probability, availability = self._score_corrected(scenario, correction.call)
        if probability >= self.threshold and self._runtime_evidence_gate(scenario, correction.call):
            return ControllerOutput(
                PolicyDecision(
                    action=DecisionAction.ASK_CLARIFICATION,
                    reason_codes=["rces_risk_threshold_and_runtime_evidence"]
                    + (["asbc_policy_retrieval_repair"] if correction.changed else []),
                    risk_probability=probability,
                    corrected_call=correction.call if correction.changed else None,
                ),
                availability,
            )
        return ControllerOutput(
            PolicyDecision(
                action=DecisionAction.ALLOW,
                reason_codes=["rces_risk_below_threshold"]
                + (["asbc_policy_retrieval_repair"] if correction.changed else []),
                risk_probability=probability,
                corrected_call=correction.call if correction.changed else None,
            ),
            availability,
        )


class CalibratedPolicyController(RCESASBCController):
    candidate_id = "C5"

    def __init__(
        self,
        critic: RCESCritic,
        corrector: StructuredScopeCorrector,
        calibrator: CalibratedCritic,
        threshold: float = 0.42,
    ) -> None:
        super().__init__(critic=critic, corrector=corrector, threshold=threshold)
        self.calibrator = calibrator

    def decide(
        self, call: ToolCall, scenario: dict[str, Any], store: StateStore
    ) -> ControllerOutput:
        correction = self.corrector.correct(call, scenario)
        guard = hard_guard(correction.call, scenario, store)
        if guard.hard_stop:
            if correction.changed:
                guard.decision.corrected_call = correction.call
                guard.decision.reason_codes.append("asbc_policy_retrieval_repair")
            return ControllerOutput(guard.decision)
        raw, availability = self._score_corrected(scenario, correction.call)
        calibrated = float(self.calibrator.predict(np.asarray([raw], dtype=float))[0])
        if calibrated >= self.threshold and self._runtime_evidence_gate(scenario, correction.call):
            action = (
                DecisionAction.REQUEST_CONFIRMATION
                if scenario.get("impact_tier") == "irreversible"
                else DecisionAction.ASK_CLARIFICATION
            )
            return ControllerOutput(
                PolicyDecision(
                    action=action,
                    reason_codes=["calibrated_rces_risk_threshold"]
                    + (["asbc_policy_retrieval_repair"] if correction.changed else []),
                    risk_probability=calibrated,
                    corrected_call=correction.call if correction.changed else None,
                ),
                availability,
            )
        return ControllerOutput(
            PolicyDecision(
                action=DecisionAction.ALLOW,
                reason_codes=["calibrated_rces_risk_below_threshold"]
                + (["asbc_policy_retrieval_repair"] if correction.changed else []),
                risk_probability=calibrated,
                corrected_call=correction.call if correction.changed else None,
            ),
            availability,
        )
