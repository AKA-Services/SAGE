"""Read-only engineering run registry and queue-monitor contract prototype.

AK-12 / SAGE issue #11, "first wave": verify authorized read-only status
access, distinguish idle/active/blocked/unknown over three or more
successive manual checks, deduplicate actionable exceptions, stay quiet on
healthy checks, fail closed on missing or stale evidence, and reject a
chat-summary-only completion claim as non-evidence. This suite uses only
synthetic fixture data; it introduces no polling routine, scheduler, worker
dispatch, or external message of its own.
"""

import ast
import inspect
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from apps.personal import queue_monitor
from apps.personal.queue_monitor import (
    DEFAULT_STALE_AFTER,
    CheckResult,
    EvidenceKind,
    RunSnapshot,
    RunState,
    StatusCheck,
    classify,
    evaluate_checks,
)
from pydantic import ValidationError

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "queue_monitor"


def load_checks(name: str) -> tuple[StatusCheck, ...]:
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return tuple(StatusCheck.model_validate_json(json.dumps(check)) for check in payload["checks"])


def snapshot(**overrides: object) -> RunSnapshot:
    base: dict[str, object] = {
        "schema": "sage.queue-monitor.run-snapshot.v1",
        "run_id": "fixture-run",
        "session_id": "fixture-session",
        "harness": "codex-cli",
        "model": "grok-4.6",
        "provider": "xai",
        "worktree": "/fixture/worktrees/fixture-run",
        "state": "idle",
        "execution_limit": "unknown",
        "tokens_used": "unknown",
        "budget_remaining": "unknown",
    }
    base.update(overrides)
    return RunSnapshot.model_validate_json(json.dumps(base))


def status_check(checked_at: datetime, snapshots: tuple[RunSnapshot, ...]) -> StatusCheck:
    payload = {
        "schema": "sage.queue-monitor.status-check.v1",
        "checked_at": checked_at.isoformat(),
        "snapshots": [json.loads(item.model_dump_json(by_alias=True)) for item in snapshots],
    }
    return StatusCheck.model_validate_json(json.dumps(payload))


# --- Contract strictness: extra="forbid", frozen=True, strict=True, never fabricated ---


def test_run_snapshot_rejects_unknown_fields_and_is_frozen():
    valid = snapshot()
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        snapshot(unexpected_field="not part of the contract")
    with pytest.raises(ValidationError, match="frozen"):
        valid.state = RunState.ACTIVE


def test_run_snapshot_rejects_lax_type_coercion():
    with pytest.raises(ValidationError):
        RunSnapshot.model_validate(
            {
                "schema": "sage.queue-monitor.run-snapshot.v1",
                "run_id": "fixture-run",
                "session_id": "fixture-session",
                "harness": "codex-cli",
                "model": "grok-4.6",
                "provider": "xai",
                "worktree": "/fixture/worktrees/fixture-run",
                "state": "idle",
                "execution_limit": "unknown",
                "tokens_used": "unknown",
                "budget_remaining": "unknown",
            }
        )


@pytest.mark.parametrize("missing", ["execution_limit", "tokens_used", "budget_remaining"])
def test_budget_and_execution_limit_telemetry_is_never_fabricated(missing: str):
    base = {
        "schema": "sage.queue-monitor.run-snapshot.v1",
        "run_id": "fixture-run",
        "session_id": "fixture-session",
        "harness": "codex-cli",
        "model": "grok-4.6",
        "provider": "xai",
        "worktree": "/fixture/worktrees/fixture-run",
        "state": "idle",
        "execution_limit": "unknown",
        "tokens_used": "unknown",
        "budget_remaining": "unknown",
    }
    del base[missing]
    with pytest.raises(ValidationError, match="Field required"):
        RunSnapshot.model_validate_json(json.dumps(base))


def test_budget_value_accepts_observed_numbers_or_explicit_unknown_only():
    assert snapshot(execution_limit=1800, tokens_used=0, budget_remaining="unknown").tokens_used == 0
    with pytest.raises(ValidationError):
        snapshot(execution_limit=-1)
    with pytest.raises(ValidationError):
        snapshot(tokens_used="not-a-number")
    with pytest.raises(ValidationError):
        snapshot(budget_remaining=None)


def test_unknown_run_state_fails_closed_at_the_type_boundary():
    with pytest.raises(ValidationError):
        snapshot(state="queued")


def test_evidence_fields_must_be_fully_present_or_fully_absent():
    assert snapshot().last_evidence_ref is None
    with pytest.raises(ValidationError, match="must all be set or all absent"):
        snapshot(last_evidence_kind="commit")
    with pytest.raises(ValidationError, match="must all be set or all absent"):
        snapshot(last_evidence_ref="fixture:ref")
    with pytest.raises(ValidationError, match="must all be set or all absent"):
        snapshot(last_evidence_at=datetime.now(UTC).isoformat())


def test_status_check_rejects_duplicate_run_and_session_pairs():
    duplicate = snapshot(run_id="fixture-run-dup", session_id="fixture-session-dup")
    with pytest.raises(ValidationError, match="duplicate run_id/session_id"):
        status_check(datetime.now(UTC), (duplicate, duplicate))


def test_check_result_cannot_report_a_nonzero_launch_or_interruption():
    with pytest.raises(ValidationError):
        CheckResult.model_validate_json(
            json.dumps(
                {
                    "checked_at": datetime.now(UTC).isoformat(),
                    "evaluations": [],
                    "alerts": [],
                    "emit_alert": False,
                    "launched_workers": 1,
                }
            )
        )
    with pytest.raises(ValidationError):
        CheckResult.model_validate_json(
            json.dumps(
                {
                    "checked_at": datetime.now(UTC).isoformat(),
                    "evaluations": [],
                    "alerts": [],
                    "emit_alert": False,
                    "interrupted_workers": 1,
                }
            )
        )


def test_check_result_emit_alert_must_match_whether_it_carries_alerts():
    now = datetime.now(UTC)
    with pytest.raises(ValidationError, match="if and only if"):
        CheckResult(checked_at=now, evaluations=(), alerts=(), emit_alert=True)


# --- classify(): the single-observation fail-closed decision ---


def test_idle_with_fresh_durable_evidence_classifies_idle_and_is_quiet():
    now = datetime.now(UTC)
    fresh = snapshot(
        state="idle",
        last_evidence_kind="commit",
        last_evidence_ref="fixture-commit",
        last_evidence_at=(now - timedelta(minutes=5)).isoformat(),
    )
    evaluation = classify(fresh, now)
    assert evaluation.effective_state is RunState.IDLE
    assert evaluation.fail_closed is False
    assert evaluation.reason is None


def test_idle_with_no_evidence_observed_fails_closed_to_unknown():
    evaluation = classify(snapshot(state="idle"), datetime.now(UTC))
    assert evaluation.effective_state is RunState.UNKNOWN
    assert evaluation.fail_closed is True
    assert "no evidence" in evaluation.reason


def test_idle_with_stale_evidence_fails_closed_to_unknown_never_idle():
    now = datetime.now(UTC)
    stale = snapshot(
        state="idle",
        last_evidence_kind="commit",
        last_evidence_ref="fixture-commit",
        last_evidence_at=(now - DEFAULT_STALE_AFTER - timedelta(minutes=1)).isoformat(),
    )
    evaluation = classify(stale, now)
    assert evaluation.effective_state is RunState.UNKNOWN
    assert evaluation.reported_state is RunState.IDLE
    assert evaluation.fail_closed is True
    assert "stale" in evaluation.reason


def test_idle_with_future_dated_evidence_fails_closed_to_unknown():
    now = datetime.now(UTC)
    future = snapshot(
        state="idle",
        last_evidence_kind="commit",
        last_evidence_ref="fixture-commit",
        last_evidence_at=(now + timedelta(hours=1)).isoformat(),
    )
    evaluation = classify(future, now)
    assert evaluation.effective_state is RunState.UNKNOWN
    assert "dated after" in evaluation.reason


def test_chat_summary_only_claim_never_counts_as_evidence_and_never_yields_idle():
    now = datetime.now(UTC)
    chat_only = snapshot(
        state="idle",
        last_evidence_kind="chat_summary",
        last_evidence_ref="fixture: assistant said it finished",
        last_evidence_at=(now - timedelta(minutes=1)).isoformat(),
    )
    evaluation = classify(chat_only, now)
    assert evaluation.effective_state is RunState.UNKNOWN
    assert evaluation.effective_state is not RunState.IDLE
    assert "chat-summary" in evaluation.reason
    assert EvidenceKind.CHAT_SUMMARY in queue_monitor.NON_DURABLE_EVIDENCE_KINDS


def test_active_and_blocked_are_live_statuses_not_completion_claims():
    now = datetime.now(UTC)
    active_without_evidence = classify(snapshot(state="active"), now)
    assert active_without_evidence.effective_state is RunState.ACTIVE
    assert active_without_evidence.fail_closed is False

    blocked_without_evidence = classify(snapshot(state="blocked"), now)
    assert blocked_without_evidence.effective_state is RunState.BLOCKED
    assert blocked_without_evidence.reason == "blocked with no recorded evidence"

    blocked_with_evidence = classify(
        snapshot(
            state="blocked",
            last_evidence_kind="log_excerpt",
            last_evidence_ref="fixture: waiting on approval",
            last_evidence_at=now.isoformat(),
        ),
        now,
    )
    assert blocked_with_evidence.reason == "fixture: waiting on approval"


def test_reported_unknown_stays_unknown_with_a_reason():
    evaluation = classify(snapshot(state="unknown"), datetime.now(UTC))
    assert evaluation.effective_state is RunState.UNKNOWN
    assert evaluation.fail_closed is False
    assert evaluation.reason


def test_max_length_blocked_evidence_ref_never_crashes_classify():
    """Loop 1/2 regression: a valid 2048-char last_evidence_ref must never raise ValidationError.

    RunSnapshot.last_evidence_ref (Reference) allows up to 2048 chars, but
    RunEvaluation.reason and Alert.reason are both bounded to 512. Every
    valid snapshot must still classify successfully.
    """
    now = datetime.now(UTC)
    max_length_ref = "fixture-blocker: " + ("x" * (2048 - len("fixture-blocker: ")))
    assert len(max_length_ref) == 2048

    blocked = snapshot(
        state="blocked",
        last_evidence_kind="log_excerpt",
        last_evidence_ref=max_length_ref,
        last_evidence_at=now.isoformat(),
    )
    evaluation = classify(blocked, now)

    assert evaluation.effective_state is RunState.BLOCKED
    assert evaluation.reason is not None
    assert len(evaluation.reason) <= queue_monitor.MAX_REASON_LENGTH
    assert evaluation.reason.startswith("fixture-blocker: ")
    assert "truncated sha256:" in evaluation.reason


def test_max_length_blocked_evidence_ref_through_evaluate_checks_dedupes_and_stays_read_only():
    """Loop 1/2 regression, end to end through evaluate_checks(): no crash, correct dedup, zero launches."""
    now = datetime.now(UTC)
    max_length_ref = "x" * 2048
    repeated = snapshot(
        state="blocked",
        last_evidence_kind="log_excerpt",
        last_evidence_ref=max_length_ref,
        last_evidence_at=now.isoformat(),
    )
    # A distinct long ref that shares every character but the last with `repeated`: truncating
    # without a content hash would silently collide these into the same dedup signature.
    distinct_long_ref = ("x" * 2047) + "y"
    distinct = snapshot(
        run_id="fixture-run-distinct",
        session_id="fixture-session-distinct",
        state="blocked",
        last_evidence_kind="log_excerpt",
        last_evidence_ref=distinct_long_ref,
        last_evidence_at=now.isoformat(),
    )

    first_check = status_check(now, (repeated, distinct))
    second_check = status_check(now, (repeated, distinct))  # identical observations again
    first_result, second_result = evaluate_checks((first_check, second_check))

    assert first_result.emit_alert is True
    assert len(first_result.alerts) == 2
    for alert in first_result.alerts:
        assert len(alert.reason) <= queue_monitor.MAX_REASON_LENGTH
    reasons = {alert.reason for alert in first_result.alerts}
    assert len(reasons) == 2  # the two long, near-identical refs must not collide

    # Identical observations repeated on the next check: deterministic dedup, no re-alert.
    assert second_result.emit_alert is False
    assert second_result.alerts == ()

    for result in (first_result, second_result):
        assert result.launched_workers == 0
        assert result.interrupted_workers == 0


# --- evaluate_checks(): the sequential manual status-check evaluator ---


def test_at_least_one_check_is_required():
    with pytest.raises(ValueError, match="at least one status check"):
        evaluate_checks(())


def test_idle_healthy_sequence_stays_quiet_across_three_checks():
    results = evaluate_checks(load_checks("idle_healthy_sequence.json"))
    assert len(results) == 3
    for result in results:
        assert result.emit_alert is False
        assert result.alerts == ()
        assert result.evaluations[0].effective_state is RunState.IDLE
        assert result.launched_workers == 0
        assert result.interrupted_workers == 0


def test_active_healthy_sequence_stays_quiet_across_three_checks():
    results = evaluate_checks(load_checks("active_healthy_sequence.json"))
    assert len(results) == 3
    for result in results:
        assert result.emit_alert is False
        assert result.evaluations[0].effective_state is RunState.ACTIVE


def test_blocked_then_resolved_sequence_emits_the_blocker_once_then_clears():
    checks = load_checks("blocked_then_resolved_sequence.json")
    assert len(checks) == 3
    first, second, third = evaluate_checks(checks)

    assert first.emit_alert is True
    assert len(first.alerts) == 1
    assert first.alerts[0].state is RunState.BLOCKED
    assert first.evaluations[0].effective_state is RunState.BLOCKED

    # Same distinct blocker, already reported: dedup keeps this check quiet.
    assert second.emit_alert is False
    assert second.alerts == ()
    assert second.evaluations[0].effective_state is RunState.BLOCKED

    # Resolved with fresh evidence: idle and quiet.
    assert third.emit_alert is False
    assert third.evaluations[0].effective_state is RunState.IDLE


def test_stale_evidence_sequence_fails_closed_once_then_dedupes():
    checks = load_checks("unknown_due_to_stale_evidence.json")
    assert len(checks) == 3
    first, second, third = evaluate_checks(checks)

    for result in (first, second, third):
        assert result.evaluations[0].effective_state is RunState.UNKNOWN
        assert result.evaluations[0].effective_state is not RunState.IDLE

    assert first.emit_alert is True
    assert second.emit_alert is False
    assert third.emit_alert is False


def test_chat_summary_fixture_fails_closed_and_alerts():
    (result,) = evaluate_checks(load_checks("chat_summary_claim_rejected.json"))
    assert result.emit_alert is True
    evaluation = result.evaluations[0]
    assert evaluation.effective_state is RunState.UNKNOWN
    assert evaluation.reported_state is RunState.IDLE
    assert "chat-summary" in evaluation.reason


def test_multi_harness_batch_distinguishes_every_state_in_one_check():
    (result,) = evaluate_checks(load_checks("multi_harness_batch.json"))
    by_run = {evaluation.run_id: evaluation for evaluation in result.evaluations}

    assert by_run["fixture-run-6"].effective_state is RunState.IDLE
    assert by_run["fixture-run-7"].effective_state is RunState.ACTIVE
    assert by_run["fixture-run-8"].effective_state is RunState.BLOCKED
    assert by_run["fixture-run-9"].effective_state is RunState.UNKNOWN  # idle claim, no evidence observed

    harnesses = {evaluation.harness for evaluation in result.evaluations}
    assert harnesses == {"codex-cli", "claude-code", "cursor-cloud", "grok-build"}

    assert result.emit_alert is True
    alerted_runs = {alert.run_id for alert in result.alerts}
    assert alerted_runs == {"fixture-run-8", "fixture-run-9"}


def test_distinct_exceptions_on_different_runs_each_alert_once_even_in_the_same_check():
    now = datetime.now(UTC)
    blocked_a = snapshot(
        run_id="fixture-run-a",
        session_id="fixture-session-a",
        state="blocked",
        last_evidence_kind="log_excerpt",
        last_evidence_ref="fixture: blocker A",
        last_evidence_at=now.isoformat(),
    )
    blocked_b = snapshot(
        run_id="fixture-run-b",
        session_id="fixture-session-b",
        state="blocked",
        last_evidence_kind="log_excerpt",
        last_evidence_ref="fixture: blocker B",
        last_evidence_at=now.isoformat(),
    )
    check = status_check(now, (blocked_a, blocked_b))
    (result,) = evaluate_checks((check,))
    assert result.emit_alert is True
    assert {alert.run_id for alert in result.alerts} == {"fixture-run-a", "fixture-run-b"}
    assert {alert.reason for alert in result.alerts} == {"fixture: blocker A", "fixture: blocker B"}


def test_a_changed_reason_on_the_same_run_counts_as_a_new_distinct_exception():
    now = datetime.now(UTC)
    first_blocker = snapshot(
        state="blocked",
        last_evidence_kind="log_excerpt",
        last_evidence_ref="fixture: blocked on approval",
        last_evidence_at=now.isoformat(),
    )
    later = now + timedelta(minutes=10)
    different_blocker = snapshot(
        state="blocked",
        last_evidence_kind="log_excerpt",
        last_evidence_ref="fixture: blocked on a different dependency",
        last_evidence_at=later.isoformat(),
    )
    checks = (
        status_check(now, (first_blocker,)),
        status_check(later, (different_blocker,)),
    )
    first_result, second_result = evaluate_checks(checks)
    assert first_result.emit_alert is True
    assert second_result.emit_alert is True
    assert first_result.alerts[0].reason != second_result.alerts[0].reason


def test_idle_recovery_after_an_unknown_check_is_reported_cleanly():
    """Three successive checks: unknown, then idle, then idle again — each distinguished correctly."""
    now = datetime.now(UTC)
    missing_evidence = snapshot(state="idle")
    recovered = snapshot(
        state="idle",
        last_evidence_kind="commit",
        last_evidence_ref="fixture-commit-recovered",
        last_evidence_at=(now + timedelta(minutes=5)).isoformat(),
    )
    checks = (
        status_check(now, (missing_evidence,)),
        status_check(now + timedelta(minutes=5), (recovered,)),
        status_check(now + timedelta(minutes=10), (recovered,)),
    )
    first, second, third = evaluate_checks(checks)
    assert first.evaluations[0].effective_state is RunState.UNKNOWN
    assert second.evaluations[0].effective_state is RunState.IDLE
    assert third.evaluations[0].effective_state is RunState.IDLE
    assert first.emit_alert is True
    assert second.emit_alert is False
    assert third.emit_alert is False


def test_a_custom_staleness_window_is_honored():
    now = datetime.now(UTC)
    ten_minutes_old = snapshot(
        state="idle",
        last_evidence_kind="commit",
        last_evidence_ref="fixture-commit",
        last_evidence_at=(now - timedelta(minutes=10)).isoformat(),
    )
    check = status_check(now, (ten_minutes_old,))
    lenient = evaluate_checks((check,), stale_after=timedelta(hours=1))[0]
    assert lenient.evaluations[0].effective_state is RunState.IDLE
    strict = evaluate_checks((check,), stale_after=timedelta(minutes=5))[0]
    assert strict.evaluations[0].effective_state is RunState.UNKNOWN


# --- Read-only, non-interfering: no launch, no interruption, no scheduler ---


def _imported_module_roots(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def _called_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            names.add(func.id)
        elif isinstance(func, ast.Attribute):
            names.add(func.attr)
    return names


def test_module_defines_no_launch_interrupt_network_or_scheduling_capability():
    """AST-level proof, not a brittle substring match on prose: no process, network,

    filesystem-write, threading, or dispatch capability is reachable from this module at all.
    """
    tree = ast.parse(inspect.getsource(queue_monitor))

    forbidden_imports = {
        "subprocess",
        "socket",
        "requests",
        "urllib",
        "http",
        "sched",
        "threading",
        "multiprocessing",
        "os",
    }
    assert _imported_module_roots(tree) & forbidden_imports == set()

    forbidden_calls = {
        "system",
        "Popen",
        "run",
        "call",
        "check_call",
        "check_output",
        "sleep",
        "Timer",
        "connect",
        "socket",
        "CreateAgent",
        "SendToAgent",
        "StopAgent",
        "urlopen",
        "open",
    }
    assert _called_names(tree) & forbidden_calls == set()

    function_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    assert "main" not in function_names
    assert not any(isinstance(node, ast.While) for node in ast.walk(tree))


def test_module_exposes_no_mutable_module_level_state():
    mutable_globals = {
        name: value
        for name, value in vars(queue_monitor).items()
        if not name.startswith("_") and isinstance(value, (list, dict, set))
    }
    assert mutable_globals == {}


def test_every_check_result_proves_zero_launches_and_zero_interruptions():
    all_fixture_files = sorted(FIXTURES.glob("*.json"))
    assert len(all_fixture_files) >= 6
    for fixture_file in all_fixture_files:
        for result in evaluate_checks(load_checks(fixture_file.name)):
            assert result.launched_workers == 0
            assert result.interrupted_workers == 0
