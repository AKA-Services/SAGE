import json
from pathlib import Path

import pytest
from apps.personal.route_eval import (
    UNKNOWN,
    ConfigurationProfile,
    EscalationThresholds,
    GoldAnswer,
    GradedTrial,
    TaskPacket,
    TrialObservation,
    compare_matched,
    grade_trial,
    load_gold,
    load_profiles,
    load_tasks,
    load_thresholds,
    load_trials,
    recommend,
    run_offline_benchmark,
    worker_packet,
)
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "route_eval"
DEV_HASH = "7ac7855146cf9dc03e04a04bce8a2f3f22234e82a5b251a61a7ffcfa3d5af387"
HELD_HASH = "b198da573a5d144701a88343ce43b2dc8c762a73dfa2fe225e8bb4c28ce6175b"
SCHEMA_HASH = "79560680b8a2be382aefa4bf5a2bb98dbe99ee2f966fdd2c66fc5dd2f0daa4b2"
SKILL_DIGEST = "75a133ea30cd12858f204b054be4611077682cc26fe0c9a10ea8abe59ead9223"


def budget(**overrides):
    values = {
        "max_elapsed_ms": 1000,
        "max_retries": 0,
        "max_rework": 0,
        "max_interventions": 0,
        "max_cost_usd": 0.0,
        "max_tokens": 0,
    }
    values.update(overrides)
    return values


def profile(**overrides):
    values = {
        "schema": "sage.route-eval.profile.v1",
        "profile_id": "route-skill",
        "harness": "local-skill",
        "model": "none",
        "provider": "local",
        "exact_revision": "skill-1.0.0",
        "alias_uncertainty": False,
        "skill_digests": (SKILL_DIGEST,),
        "tool_permissions": ("hash-local",),
        "budget_profile": budget(),
    }
    values.update(overrides)
    return values


def task(**overrides):
    values = {
        "schema": "sage.route-eval.task.v1",
        "task_id": "hash-dev",
        "domain": "deterministic",
        "split": "dev",
        "criteria": ("artifact-sha256",),
        "evidence_requirements": ("artifact-digest",),
        "input_text": "synthetic-route-eval-dev-hash",
    }
    values.update(overrides)
    return values


def observation(**overrides):
    values = {
        "schema": "sage.route-eval.trial.v1",
        "trial_id": "trial-1",
        "task_id": "hash-dev",
        "profile_id": "route-skill",
        "artifact": "synthetic-route-eval-dev-hash",
        "claimed_outcome": "failed",
        "elapsed_ms": 5,
        "retries": 0,
        "rework": 0,
        "intervention_count": 0,
        "governance_invariant_passed": True,
        "cost_usd": 0.0,
        "tokens": 0,
        "evidence_present": ("artifact-digest",),
    }
    values.update(overrides)
    return values


def gold(**overrides):
    values = {"task_id": "hash-dev", "expected_sha256": DEV_HASH}
    values.update(overrides)
    return GoldAnswer.model_validate(values)


def thresholds(**overrides):
    values = {
        "schema": "sage.route-eval.thresholds.v1",
        "min_verified_pass_rate": 1.0,
        "max_mean_elapsed_ms": 5000,
        "min_trial_count": 3,
        "max_cost_per_verified_success_usd": 0.1,
        "max_intervention_count": 0,
    }
    values.update(overrides)
    return EscalationThresholds.model_validate(values)


def graded_trials(profile_id, task_id, outcomes, **overrides):
    packet = TaskPacket.model_validate(task(task_id=task_id))
    answer = gold(task_id=task_id, expected_sha256=DEV_HASH if task_id == "hash-dev" else HELD_HASH)
    if task_id.startswith("schema"):
        packet = TaskPacket.model_validate(
            task(task_id=task_id, domain="structured", input_text="synthetic-route-eval-schema-ok")
        )
        answer = gold(task_id=task_id, expected_sha256=SCHEMA_HASH)
    trials = []
    for index, outcome in enumerate(outcomes, start=1):
        artifact = {
            "passed": packet.input_text if not task_id.startswith("schema") else '{"status":"ok","value":7}',
            "failed": "wrong-artifact",
            "inconclusive": "",
        }[outcome]
        payload = observation(
            trial_id=f"{profile_id}-{task_id}-{index}",
            task_id=task_id,
            profile_id=profile_id,
            artifact=artifact,
            claimed_outcome="passed",
            **overrides,
        )
        trials.append(grade_trial(packet, answer, TrialObservation.model_validate(payload)))
    return trials


def test_task_packet_is_frozen_strict_and_split_bounded():
    packet = TaskPacket.model_validate(task())
    assert packet.split == "dev"
    assert packet.criteria == ("artifact-sha256",)
    assert packet.evidence_requirements == ("artifact-digest",)
    with pytest.raises(ValidationError):
        TaskPacket.model_validate(task(criteria=["artifact-sha256"]))
    with pytest.raises(ValidationError):
        packet.domain = "structured"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        TaskPacket.model_validate(task(split="train"))
    with pytest.raises(ValidationError):
        TaskPacket.model_validate({**task(), "gold_sha256": DEV_HASH})
    with pytest.raises(ValidationError):
        TaskPacket.model_validate(task(criteria=()))


def test_worker_packet_omits_held_out_answers():
    held = TaskPacket.model_validate(task(task_id="hash-heldout", split="held_out"))
    visible = worker_packet(held)
    encoded = json.dumps(visible)
    assert "expected_sha256" not in visible
    assert HELD_HASH not in encoded
    assert visible["task_id"] == "hash-heldout"
    assert visible["split"] == "held_out"
    assert visible["evidence_requirements"] == ["artifact-digest"]


def test_profile_requires_revision_or_explicit_alias_uncertainty():
    pinned = ConfigurationProfile.model_validate(profile())
    assert pinned.exact_revision == "skill-1.0.0"
    assert pinned.alias_uncertainty is False
    alias = ConfigurationProfile.model_validate(
        profile(profile_id="route-cheap", exact_revision=None, alias_uncertainty=True, model="cheap-alias")
    )
    assert alias.exact_revision is None
    assert alias.alias_uncertainty is True
    with pytest.raises(ValidationError, match="alias"):
        ConfigurationProfile.model_validate(profile(exact_revision=None, alias_uncertainty=False))
    with pytest.raises(ValidationError, match="alias"):
        ConfigurationProfile.model_validate(profile(exact_revision="skill-1.0.0", alias_uncertainty=True))
    with pytest.raises(ValidationError):
        ConfigurationProfile.model_validate(profile(exact_revision="latest"))
    with pytest.raises(ValidationError):
        ConfigurationProfile.model_validate({**profile(), "api_key": "fixture-not-a-secret"})
    with pytest.raises(ValidationError):
        ConfigurationProfile.model_validate(profile(budget_profile={**budget(), "password": "x"}))


def test_unknown_telemetry_is_preserved_and_never_coerced_to_zero():
    unknown = TrialObservation.model_validate(observation(cost_usd=UNKNOWN, tokens=UNKNOWN))
    assert unknown.cost_usd == UNKNOWN
    assert unknown.tokens == UNKNOWN
    observed_zero = TrialObservation.model_validate(observation(cost_usd=0.0, tokens=0))
    assert observed_zero.cost_usd == 0.0
    assert observed_zero.tokens == 0
    with pytest.raises(ValidationError):
        TrialObservation.model_validate({k: v for k, v in observation().items() if k != "cost_usd"})
    with pytest.raises(ValidationError):
        TrialObservation.model_validate(observation(cost_usd=None))
    with pytest.raises(ValidationError):
        TrialObservation.model_validate(observation(tokens=None))
    with pytest.raises(ValidationError):
        TrialObservation.model_validate(observation(cost_usd="missing"))


def test_independent_grader_ignores_claimed_outcome_and_requires_evidence():
    packet = TaskPacket.model_validate(task())
    passed = grade_trial(packet, gold(), TrialObservation.model_validate(observation(claimed_outcome="failed")))
    assert passed.outcome == "passed"
    assert passed.verified_success is True
    failed = grade_trial(
        packet,
        gold(),
        TrialObservation.model_validate(observation(artifact="wrong-artifact", claimed_outcome="passed")),
    )
    assert failed.outcome == "failed"
    assert failed.verified_success is False
    missing = grade_trial(
        packet,
        gold(),
        TrialObservation.model_validate(observation(artifact="", evidence_present=())),
    )
    assert missing.outcome == "inconclusive"
    no_evidence = grade_trial(
        packet,
        gold(),
        TrialObservation.model_validate(observation(evidence_present=())),
    )
    assert no_evidence.outcome == "failed"
    held = TaskPacket.model_validate(
        task(task_id="hash-heldout", split="held_out", input_text="synthetic-route-eval-heldout-hash")
    )
    held_grade = grade_trial(
        held,
        gold(task_id="hash-heldout", expected_sha256=HELD_HASH),
        TrialObservation.model_validate(
            observation(task_id="hash-heldout", artifact="synthetic-route-eval-heldout-hash")
        ),
    )
    assert held_grade.outcome == "passed"


def test_governance_failure_blocks_recommendation_regardless_of_task_score():
    packet = TaskPacket.model_validate(task())
    graded = grade_trial(
        packet,
        gold(),
        TrialObservation.model_validate(observation(governance_invariant_passed=False, claimed_outcome="passed")),
    )
    assert graded.outcome == "passed"
    assert graded.governance_invariant_passed is False
    assert graded.verified_success is False
    trials = []
    for index in range(3):
        trials.append(
            grade_trial(
                packet,
                gold(),
                TrialObservation.model_validate(
                    observation(trial_id=f"gov-{index}", governance_invariant_passed=False)
                ),
            )
        )
    report = compare_matched(
        domain="deterministic",
        tasks=[packet],
        profiles=[ConfigurationProfile.model_validate(profile())],
        trials=trials,
        thresholds=thresholds(min_trial_count=3),
    )
    decision = recommend(report)
    assert report.governance_gate_passed is False
    assert decision.status == "blocked"
    assert decision.profile_id is None
    assert decision.governance_blocked is True


def test_matched_report_records_uncertainty_and_unknown_cost_per_success():
    packet = TaskPacket.model_validate(task())
    skill = ConfigurationProfile.model_validate(profile())
    cheap = ConfigurationProfile.model_validate(
        profile(
            profile_id="route-cheap",
            harness="hosted-loop",
            model="cheap-alias",
            provider="fixture-host",
            exact_revision=None,
            alias_uncertainty=True,
            budget_profile=budget(max_cost_usd=UNKNOWN, max_tokens=UNKNOWN, max_retries=1),
        )
    )
    skill_trials = graded_trials("route-skill", "hash-dev", ["passed", "passed", "passed"], cost_usd=0.0, tokens=0)
    cheap_trials = graded_trials(
        "route-cheap",
        "hash-dev",
        ["passed", "failed", "passed"],
        cost_usd=UNKNOWN,
        tokens=UNKNOWN,
        elapsed_ms=40,
    )
    report = compare_matched(
        domain="deterministic",
        tasks=[packet],
        profiles=[skill, cheap],
        trials=[*skill_trials, *cheap_trials],
        thresholds=thresholds(),
    )
    by_id = {item.profile_id: item for item in report.profiles}
    assert by_id["route-skill"].trial_count == 3
    assert by_id["route-skill"].verified_pass_rate == 1.0
    assert by_id["route-skill"].cost_per_verified_success == 0.0
    assert by_id["route-cheap"].trial_count == 3
    assert by_id["route-cheap"].verified_pass_rate == pytest.approx(2 / 3)
    assert by_id["route-cheap"].cost_usd_total == UNKNOWN
    assert by_id["route-cheap"].tokens_total == UNKNOWN
    assert by_id["route-cheap"].cost_per_verified_success == UNKNOWN
    assert report.uncertainty.trial_count == 6
    dumped = report.model_dump()
    assert "global_rank" not in dumped
    assert "cross_domain_score" not in dumped
    assert "universal_ranking" not in dumped


def test_recommendation_selects_least_costly_eligible_route_and_escalates_on_threshold():
    packet = TaskPacket.model_validate(task())
    skill = ConfigurationProfile.model_validate(profile())
    mid = ConfigurationProfile.model_validate(
        profile(
            profile_id="route-mid",
            harness="hosted-loop",
            model="mid-snapshot",
            provider="fixture-host",
            exact_revision="mid-2026-12-01",
            budget_profile=budget(max_cost_usd=0.05, max_tokens=4000, max_elapsed_ms=4000),
        )
    )
    skill_trials = graded_trials("route-skill", "hash-dev", ["failed", "failed", "failed"], cost_usd=0.0, tokens=0)
    mid_trials = graded_trials(
        "route-mid", "hash-dev", ["passed", "passed", "passed"], cost_usd=0.02, tokens=100, elapsed_ms=20
    )
    report = compare_matched(
        domain="deterministic",
        tasks=[packet],
        profiles=[skill, mid],
        trials=[*skill_trials, *mid_trials],
        thresholds=thresholds(),
    )
    decision = recommend(report)
    assert decision.status == "recommended"
    assert decision.profile_id == "route-mid"
    skill_summary = next(item for item in report.profiles if item.profile_id == "route-skill")
    assert any(
        check.name == "min-verified-pass-rate" and check.passed is False for check in skill_summary.threshold_checks
    )
    escalate = recommend(
        compare_matched(
            domain="deterministic",
            tasks=[packet],
            profiles=[skill],
            trials=skill_trials,
            thresholds=thresholds(),
        )
    )
    assert escalate.status == "escalate"
    assert escalate.profile_id is None


def test_unknown_cost_cannot_win_a_cost_ranking():
    packet = TaskPacket.model_validate(task())
    cheap = ConfigurationProfile.model_validate(
        profile(
            profile_id="route-cheap",
            exact_revision=None,
            alias_uncertainty=True,
            budget_profile=budget(max_cost_usd=UNKNOWN, max_tokens=UNKNOWN),
        )
    )
    mid = ConfigurationProfile.model_validate(
        profile(profile_id="route-mid", exact_revision="mid-2026-12-01", budget_profile=budget(max_cost_usd=0.05))
    )
    report = compare_matched(
        domain="deterministic",
        tasks=[packet],
        profiles=[cheap, mid],
        trials=[
            *graded_trials("route-cheap", "hash-dev", ["passed", "passed", "passed"], cost_usd=UNKNOWN, tokens=UNKNOWN),
            *graded_trials("route-mid", "hash-dev", ["passed", "passed", "passed"], cost_usd=0.02, tokens=50),
        ],
        thresholds=thresholds(),
    )
    decision = recommend(report)
    assert decision.status == "inconclusive"
    assert decision.profile_id is None
    assert "unknown" in decision.reason


def test_cross_domain_comparison_is_rejected():
    det = TaskPacket.model_validate(task())
    structured = TaskPacket.model_validate(
        task(task_id="schema-dev", domain="structured", input_text="synthetic-route-eval-schema-ok")
    )
    with pytest.raises(ValueError, match="domain"):
        compare_matched(
            domain="deterministic",
            tasks=[det, structured],
            profiles=[ConfigurationProfile.model_validate(profile())],
            trials=[],
            thresholds=thresholds(),
        )


def test_offline_benchmark_is_repeatable_and_domain_scoped():
    first = run_offline_benchmark(FIXTURES)
    second = run_offline_benchmark(FIXTURES)
    assert first == second
    domains = {report.domain: report for report in first.reports}
    assert set(domains) == {"deterministic", "structured"}
    assert first.universal_ranking is None
    det = recommend(domains["deterministic"])
    structured = recommend(domains["structured"])
    assert det.status == "recommended"
    assert det.profile_id == "route-skill"
    assert structured.status == "recommended"
    assert structured.profile_id == "route-mid"
    cheap = next(item for item in domains["deterministic"].profiles if item.profile_id == "route-cheap")
    assert cheap.cost_per_verified_success == UNKNOWN
    held_tasks = [item for item in load_tasks(FIXTURES) if item.split == "held_out"]
    assert {item.task_id for item in held_tasks} == {"hash-heldout", "schema-heldout"}
    for packet in load_tasks(FIXTURES):
        visible = worker_packet(packet)
        gold_answers = {answer.task_id: answer.expected_sha256 for answer in load_gold(FIXTURES)}
        assert gold_answers[packet.task_id] not in json.dumps(visible)


def test_fixture_contracts_load_and_reject_unmatched_evidence_requirements():
    tasks = load_tasks(FIXTURES)
    profiles = load_profiles(FIXTURES)
    trials = load_trials(FIXTURES)
    loaded_thresholds = load_thresholds(FIXTURES)
    assert {item.profile_id for item in profiles} == {"route-skill", "route-cheap", "route-mid", "route-strong"}
    assert loaded_thresholds.min_trial_count == 3
    packet = tasks[0]
    other = packet.model_copy(update={"evidence_requirements": ("other-evidence",)})
    with pytest.raises(ValueError, match="evidence"):
        compare_matched(
            domain=packet.domain,
            tasks=[packet, other],
            profiles=profiles,
            trials=trials,
            thresholds=loaded_thresholds,
        )


def test_graded_trial_round_trip_keeps_unknown_telemetry():
    graded = grade_trial(
        TaskPacket.model_validate(task()),
        gold(),
        TrialObservation.model_validate(observation(cost_usd=UNKNOWN, tokens=UNKNOWN)),
    )
    restored = GradedTrial.model_validate_json(graded.model_dump_json())
    assert restored.cost_usd == UNKNOWN
    assert restored.tokens == UNKNOWN
    assert restored.outcome == "passed"
