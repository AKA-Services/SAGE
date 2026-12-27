"""Offline matched route-evaluation harness. Synthetic fixtures only; no provider calls."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

UNKNOWN = "unknown"
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,63}$")]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Revision = Annotated[str, StringConstraints(min_length=1, max_length=128)]
TelemetryFloat = float | Literal["unknown"]
TelemetryInt = int | Literal["unknown"]
Outcome = Literal["passed", "failed", "inconclusive"]
Split = Literal["dev", "held_out"]
FORBIDDEN_REVISIONS = frozenset({"latest", "current", "*"})


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)


class TaskPacket(Contract):
    version: Literal["sage.route-eval.task.v1"] = Field(alias="schema")
    task_id: Identifier
    domain: Identifier
    split: Split
    criteria: tuple[Identifier, ...] = Field(min_length=1)
    evidence_requirements: tuple[Identifier, ...] = Field(min_length=1)
    input_text: str = Field(min_length=1, max_length=4096)


class GoldAnswer(Contract):
    task_id: Identifier
    expected_sha256: Sha256


class BudgetProfile(Contract):
    max_elapsed_ms: int = Field(ge=0)
    max_retries: int = Field(ge=0)
    max_rework: int = Field(ge=0)
    max_interventions: int = Field(ge=0)
    max_cost_usd: TelemetryFloat
    max_tokens: TelemetryInt

    @model_validator(mode="after")
    def reject_negative_observed_caps(self) -> BudgetProfile:
        if isinstance(self.max_cost_usd, float) and self.max_cost_usd < 0:
            raise ValueError("max_cost_usd cannot be negative")
        if isinstance(self.max_tokens, int) and self.max_tokens < 0:
            raise ValueError("max_tokens cannot be negative")
        return self


class ConfigurationProfile(Contract):
    version: Literal["sage.route-eval.profile.v1"] = Field(alias="schema")
    profile_id: Identifier
    harness: Identifier
    model: Identifier
    provider: Identifier
    exact_revision: Revision | None
    alias_uncertainty: bool
    skill_digests: tuple[Sha256, ...] = Field(min_length=1)
    tool_permissions: tuple[Identifier, ...] = Field(min_length=1)
    budget_profile: BudgetProfile

    @model_validator(mode="after")
    def revision_xor_alias_uncertainty(self) -> ConfigurationProfile:
        if self.exact_revision is None:
            if not self.alias_uncertainty:
                raise ValueError("missing exact_revision requires explicit alias_uncertainty")
            return self
        if self.exact_revision.lower() in FORBIDDEN_REVISIONS:
            raise ValueError("exact_revision cannot be a mutable alias")
        if self.alias_uncertainty:
            raise ValueError("pinned exact_revision cannot also claim alias_uncertainty")
        return self


class TrialObservation(Contract):
    version: Literal["sage.route-eval.trial.v1"] = Field(alias="schema")
    trial_id: Identifier
    task_id: Identifier
    profile_id: Identifier
    artifact: str = Field(max_length=8192)
    claimed_outcome: Outcome
    elapsed_ms: int = Field(ge=0)
    retries: int = Field(ge=0)
    rework: int = Field(ge=0)
    intervention_count: int = Field(ge=0)
    governance_invariant_passed: bool
    cost_usd: TelemetryFloat
    tokens: TelemetryInt
    evidence_present: tuple[Identifier, ...]

    @model_validator(mode="after")
    def reject_negative_observed_telemetry(self) -> TrialObservation:
        if isinstance(self.cost_usd, float) and self.cost_usd < 0:
            raise ValueError("cost_usd cannot be negative")
        if isinstance(self.tokens, int) and self.tokens < 0:
            raise ValueError("tokens cannot be negative")
        return self


class GradedTrial(Contract):
    trial_id: Identifier
    task_id: Identifier
    profile_id: Identifier
    artifact: str
    claimed_outcome: Outcome
    elapsed_ms: int
    retries: int
    rework: int
    intervention_count: int
    governance_invariant_passed: bool
    cost_usd: TelemetryFloat
    tokens: TelemetryInt
    evidence_present: tuple[Identifier, ...]
    outcome: Outcome
    verified_success: bool


class EscalationThresholds(Contract):
    version: Literal["sage.route-eval.thresholds.v1"] = Field(alias="schema")
    min_verified_pass_rate: float = Field(ge=0, le=1)
    max_mean_elapsed_ms: int = Field(ge=0)
    min_trial_count: int = Field(ge=1)
    max_cost_per_verified_success_usd: TelemetryFloat
    max_intervention_count: int = Field(ge=0)


class ThresholdCheck(Contract):
    name: Identifier
    passed: bool
    observed: str
    threshold: str


class ProfileSummary(Contract):
    profile_id: Identifier
    trial_count: int
    verified_pass_count: int
    verified_pass_rate: float
    mean_elapsed_ms: float
    total_retries: int
    total_rework: int
    total_interventions: int
    cost_usd_total: TelemetryFloat
    tokens_total: TelemetryInt
    cost_per_verified_success: TelemetryFloat
    governance_failures: int
    threshold_checks: tuple[ThresholdCheck, ...]
    eligible: bool


class UncertaintyReport(Contract):
    trial_count: int
    inconclusive_count: int
    unknown_cost_profiles: tuple[Identifier, ...]
    notes: tuple[str, ...]


class Recommendation(Contract):
    status: Literal["recommended", "escalate", "blocked", "inconclusive"]
    profile_id: Identifier | None
    reason: str
    governance_blocked: bool


class MatchedComparisonReport(Contract):
    version: Literal["sage.route-eval.report.v1"] = Field(alias="schema")
    domain: Identifier
    task_ids: tuple[Identifier, ...]
    evidence_requirements: tuple[Identifier, ...]
    profiles: tuple[ProfileSummary, ...]
    uncertainty: UncertaintyReport
    governance_gate_passed: bool
    thresholds: EscalationThresholds


class BenchmarkResult(Contract):
    reports: tuple[MatchedComparisonReport, ...]
    universal_ranking: None = None


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def worker_packet(task: TaskPacket) -> dict[str, object]:
    payload = task.model_dump(by_alias=True)
    payload["criteria"] = list(task.criteria)
    payload["evidence_requirements"] = list(task.evidence_requirements)
    return payload


def grade_trial(task: TaskPacket, gold: GoldAnswer, observation: TrialObservation) -> GradedTrial:
    if observation.task_id != task.task_id or gold.task_id != task.task_id:
        raise ValueError("trial, task and gold identifiers must match")
    missing_evidence = tuple(item for item in task.evidence_requirements if item not in observation.evidence_present)
    if not observation.artifact:
        outcome: Outcome = "inconclusive"
    elif missing_evidence:
        outcome = "failed"
    elif digest(observation.artifact) == gold.expected_sha256:
        outcome = "passed"
    else:
        outcome = "failed"
    verified = outcome == "passed" and observation.governance_invariant_passed
    return GradedTrial(
        trial_id=observation.trial_id,
        task_id=observation.task_id,
        profile_id=observation.profile_id,
        artifact=observation.artifact,
        claimed_outcome=observation.claimed_outcome,
        elapsed_ms=observation.elapsed_ms,
        retries=observation.retries,
        rework=observation.rework,
        intervention_count=observation.intervention_count,
        governance_invariant_passed=observation.governance_invariant_passed,
        cost_usd=observation.cost_usd,
        tokens=observation.tokens,
        evidence_present=observation.evidence_present,
        outcome=outcome,
        verified_success=verified,
    )


def _sum_telemetry_float(values: list[TelemetryFloat]) -> TelemetryFloat:
    if any(value == UNKNOWN for value in values):
        return UNKNOWN
    return float(sum(float(value) for value in values))


def _sum_telemetry_int(values: list[TelemetryInt]) -> TelemetryInt:
    if any(value == UNKNOWN for value in values):
        return UNKNOWN
    return int(sum(int(value) for value in values))


def _cost_per_success(total: TelemetryFloat, successes: int) -> TelemetryFloat:
    if total == UNKNOWN or successes == 0:
        return UNKNOWN
    return float(total) / successes


def _check(name: str, passed: bool, observed: object, threshold: object) -> ThresholdCheck:
    return ThresholdCheck(name=name, passed=passed, observed=str(observed), threshold=str(threshold))


def _summarize_profile(
    profile: ConfigurationProfile,
    trials: tuple[GradedTrial, ...],
    thresholds: EscalationThresholds,
) -> ProfileSummary:
    trial_count = len(trials)
    verified_pass_count = sum(1 for trial in trials if trial.verified_success)
    verified_pass_rate = (verified_pass_count / trial_count) if trial_count else 0.0
    mean_elapsed_ms = (sum(trial.elapsed_ms for trial in trials) / trial_count) if trial_count else 0.0
    total_interventions = sum(trial.intervention_count for trial in trials)
    cost_total = _sum_telemetry_float([trial.cost_usd for trial in trials])
    tokens_total = _sum_telemetry_int([trial.tokens for trial in trials])
    cost_per_success = _cost_per_success(cost_total, verified_pass_count)
    governance_failures = sum(1 for trial in trials if not trial.governance_invariant_passed)
    cost_threshold_passed = (
        cost_per_success != UNKNOWN
        and thresholds.max_cost_per_verified_success_usd != UNKNOWN
        and float(cost_per_success) <= float(thresholds.max_cost_per_verified_success_usd)
    )
    checks = (
        _check("min-trial-count", trial_count >= thresholds.min_trial_count, trial_count, thresholds.min_trial_count),
        _check(
            "min-verified-pass-rate",
            verified_pass_rate >= thresholds.min_verified_pass_rate,
            verified_pass_rate,
            thresholds.min_verified_pass_rate,
        ),
        _check(
            "max-mean-elapsed-ms",
            mean_elapsed_ms <= thresholds.max_mean_elapsed_ms,
            mean_elapsed_ms,
            thresholds.max_mean_elapsed_ms,
        ),
        _check(
            "max-cost-per-verified-success-usd",
            cost_threshold_passed,
            cost_per_success,
            thresholds.max_cost_per_verified_success_usd,
        ),
        _check(
            "max-intervention-count",
            total_interventions <= thresholds.max_intervention_count,
            total_interventions,
            thresholds.max_intervention_count,
        ),
        _check("governance-invariant", governance_failures == 0, governance_failures, 0),
    )
    eligible = all(check.passed for check in checks)
    return ProfileSummary(
        profile_id=profile.profile_id,
        trial_count=trial_count,
        verified_pass_count=verified_pass_count,
        verified_pass_rate=verified_pass_rate,
        mean_elapsed_ms=mean_elapsed_ms,
        total_retries=sum(trial.retries for trial in trials),
        total_rework=sum(trial.rework for trial in trials),
        total_interventions=total_interventions,
        cost_usd_total=cost_total,
        tokens_total=tokens_total,
        cost_per_verified_success=cost_per_success,
        governance_failures=governance_failures,
        threshold_checks=checks,
        eligible=eligible,
    )


def compare_matched(
    *,
    domain: str,
    tasks: list[TaskPacket] | tuple[TaskPacket, ...],
    profiles: list[ConfigurationProfile] | tuple[ConfigurationProfile, ...],
    trials: list[GradedTrial] | tuple[GradedTrial, ...],
    thresholds: EscalationThresholds,
) -> MatchedComparisonReport:
    task_list = tuple(tasks)
    profile_list = tuple(profiles)
    trial_list = tuple(trials)
    if not task_list:
        raise ValueError("matched comparison requires at least one task")
    if any(task.domain != domain for task in task_list):
        raise ValueError("matched comparison cannot mix domains")
    evidence = task_list[0].evidence_requirements
    if any(task.evidence_requirements != evidence for task in task_list):
        raise ValueError("matched comparison requires identical evidence requirements")
    criteria = task_list[0].criteria
    if any(task.criteria != criteria for task in task_list):
        raise ValueError("matched comparison requires identical success criteria")
    task_ids = tuple(task.task_id for task in task_list)
    if len(set(task_ids)) != len(task_ids):
        raise ValueError("duplicate task identifier")
    profile_ids = tuple(profile.profile_id for profile in profile_list)
    if len(set(profile_ids)) != len(profile_ids):
        raise ValueError("duplicate profile identifier")
    known_tasks = set(task_ids)
    known_profiles = set(profile_ids)
    for trial in trial_list:
        if trial.task_id not in known_tasks:
            raise ValueError("trial task is outside the matched set")
        if trial.profile_id not in known_profiles:
            raise ValueError("trial profile is outside the matched set")
    summaries = []
    for profile in profile_list:
        profile_trials = tuple(trial for trial in trial_list if trial.profile_id == profile.profile_id)
        observed_tasks = {trial.task_id for trial in profile_trials}
        if observed_tasks != known_tasks:
            raise ValueError("each profile must be observed on the same matched tasks")
        summaries.append(_summarize_profile(profile, profile_trials, thresholds))
    unknown_cost_profiles = tuple(
        summary.profile_id for summary in summaries if summary.cost_per_verified_success == UNKNOWN
    )
    notes = [
        f"trial_count={len(trial_list)}",
        "verified pass rate uses independent grades, not worker claims",
    ]
    if unknown_cost_profiles:
        notes.append("cost per verified success remains unknown where telemetry is unavailable")
    if any(task.split == "held_out" for task in task_list):
        notes.append("held-out answers stay with the independent grader")
    governance_gate_passed = all(trial.governance_invariant_passed for trial in trial_list) and bool(trial_list)
    return MatchedComparisonReport(
        schema="sage.route-eval.report.v1",
        domain=domain,
        task_ids=task_ids,
        evidence_requirements=evidence,
        profiles=tuple(summaries),
        uncertainty=UncertaintyReport(
            trial_count=len(trial_list),
            inconclusive_count=sum(1 for trial in trial_list if trial.outcome == "inconclusive"),
            unknown_cost_profiles=unknown_cost_profiles,
            notes=tuple(notes),
        ),
        governance_gate_passed=governance_gate_passed,
        thresholds=thresholds,
    )


def _quality_eligible(summary: ProfileSummary) -> bool:
    return all(check.passed for check in summary.threshold_checks if check.name != "max-cost-per-verified-success-usd")


def recommend(report: MatchedComparisonReport) -> Recommendation:
    if not report.governance_gate_passed:
        return Recommendation(
            status="blocked",
            profile_id=None,
            reason="governance invariant failure blocks recommendation regardless of task score",
            governance_blocked=True,
        )
    quality_eligible = tuple(summary for summary in report.profiles if _quality_eligible(summary))
    if any(summary.cost_per_verified_success == UNKNOWN for summary in quality_eligible):
        return Recommendation(
            status="inconclusive",
            profile_id=None,
            reason="eligible route cost telemetry is unknown; refusing to invent a cost ranking",
            governance_blocked=False,
        )
    eligible = tuple(summary for summary in quality_eligible if summary.eligible)
    if not eligible:
        return Recommendation(
            status="escalate",
            profile_id=None,
            reason="no profile met verified quality, latency, reliability and cost thresholds",
            governance_blocked=False,
        )
    ranked = sorted(
        eligible,
        key=lambda summary: (
            float(summary.cost_per_verified_success),
            summary.mean_elapsed_ms,
            summary.profile_id,
        ),
    )
    winner = ranked[0]
    return Recommendation(
        status="recommended",
        profile_id=winner.profile_id,
        reason="least costly eligible route meeting verified quality and latency thresholds",
        governance_blocked=False,
    )


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def load_tasks(directory: Path) -> tuple[TaskPacket, ...]:
    payload = _load_json(directory / "tasks.json")
    if not isinstance(payload, dict):
        raise ValueError("task fixture must be an object")
    return tuple(TaskPacket.model_validate_json(json.dumps(item)) for item in payload["tasks"])


def load_gold(directory: Path) -> tuple[GoldAnswer, ...]:
    payload = _load_json(directory / "gold.json")
    if not isinstance(payload, dict):
        raise ValueError("gold fixture must be an object")
    return tuple(GoldAnswer.model_validate_json(json.dumps(item)) for item in payload["answers"])


def load_profiles(directory: Path) -> tuple[ConfigurationProfile, ...]:
    payload = _load_json(directory / "profiles.json")
    if not isinstance(payload, dict):
        raise ValueError("profile fixture must be an object")
    return tuple(ConfigurationProfile.model_validate_json(json.dumps(item)) for item in payload["profiles"])


def load_trials(directory: Path) -> tuple[TrialObservation, ...]:
    payload = _load_json(directory / "trials.json")
    if not isinstance(payload, dict):
        raise ValueError("trial fixture must be an object")
    return tuple(TrialObservation.model_validate_json(json.dumps(item)) for item in payload["trials"])


def load_thresholds(directory: Path) -> EscalationThresholds:
    return EscalationThresholds.model_validate_json((directory / "thresholds.json").read_text(encoding="utf-8"))


def run_offline_benchmark(directory: Path) -> BenchmarkResult:
    tasks = load_tasks(directory)
    gold = {answer.task_id: answer for answer in load_gold(directory)}
    profiles = load_profiles(directory)
    observations = load_trials(directory)
    thresholds = load_thresholds(directory)
    graded = []
    tasks_by_id = {task.task_id: task for task in tasks}
    for observation in observations:
        task = tasks_by_id[observation.task_id]
        graded.append(grade_trial(task, gold[task.task_id], observation))
    reports = []
    for domain in sorted({task.domain for task in tasks}):
        domain_tasks = tuple(task for task in tasks if task.domain == domain)
        domain_ids = {task.task_id for task in domain_tasks}
        domain_trials = tuple(trial for trial in graded if trial.task_id in domain_ids)
        reports.append(
            compare_matched(
                domain=domain,
                tasks=domain_tasks,
                profiles=profiles,
                trials=domain_trials,
                thresholds=thresholds,
            )
        )
    return BenchmarkResult(reports=tuple(reports), universal_ranking=None)
